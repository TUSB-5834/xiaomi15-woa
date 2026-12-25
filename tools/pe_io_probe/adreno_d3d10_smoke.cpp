// Native D3D10 clear, copy and readback on the physical Xiaomi 15 render adapter.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winternl.h>
#include <d3d10.h>
#include <dxgi.h>
#include <d3dkmthk.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <string>
#include "abi.h"

template<typename T>
struct Com {
    T *ptr = nullptr;
    Com() = default;
    Com(const Com &) = delete;
    Com &operator=(const Com &) = delete;
    ~Com() { if (ptr) ptr->Release(); }
    T *operator->() const { return ptr; }
};

struct Module {
    HMODULE handle;
    explicit Module(const wchar_t *name, DWORD flags = LOAD_LIBRARY_SEARCH_SYSTEM32)
        : handle(LoadLibraryExW(name, nullptr, flags)) {}
    ~Module() { if (handle) FreeLibrary(handle); }
    Module(const Module &) = delete;
    Module &operator=(const Module &) = delete;
};

template<typename T>
static T entry(HMODULE module, const char *name)
{
    FARPROC proc = GetProcAddress(module, name);
    if (!proc) printf("FAIL=missing_export name=%s win32=%lu\n", name, GetLastError());
    static_assert(sizeof(T) == sizeof(proc));
    T typed;
    memcpy(&typed, &proc, sizeof(typed));
    return typed;
}

static std::string utf8(const wchar_t *value)
{
    int len = WideCharToMultiByte(CP_UTF8, 0, value, -1, nullptr, 0, nullptr, nullptr);
    if (len <= 0) return "<invalid UTF-16>";
    std::string converted(static_cast<size_t>(len), '\0');
    WideCharToMultiByte(CP_UTF8, 0, value, -1, converted.data(), len, nullptr, nullptr);
    converted.pop_back();
    return converted;
}

static DWORD WINAPI watchdog(void *event)
{
    if (WaitForSingleObject(event, 30000) == WAIT_TIMEOUT) {
        static const char message[] = "FAIL=watchdog_timeout milliseconds=30000\r\n";
        DWORD written;
        WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), message, sizeof(message) - 1, &written, nullptr);
        TerminateProcess(GetCurrentProcess(), 4);
    }
    return 0;
}

static bool hr_ok(const char *stage, HRESULT hr)
{
    printf("%s=%s hr=0x%08lx\n", SUCCEEDED(hr) ? "OK" : "FAIL", stage, static_cast<DWORD>(hr));
    return SUCCEEDED(hr);
}

static int check_umd(const wchar_t *directory)
{
    std::wstring path(directory);
    if (!((path.size() >= 3 && path[1] == L':' && (path[2] == L'\\' || path[2] == L'/'))
          || (path.size() >= 2 && path[0] == L'\\' && path[1] == L'\\'))) {
        puts("FAIL=expected_absolute_driver_directory");
        return 2;
    }
    if (path.back() != L'\\' && path.back() != L'/') path += L'\\';
    const DWORD flags = LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32;
    std::wstring backend_path = path + L"a830_umd_arm64.dll";
    printf("STAGE=load_backend path=%s\n", utf8(backend_path.c_str()).c_str());
    Module backend(backend_path.c_str(), flags);
    if (!backend.handle) {
        printf("FAIL=load_backend win32=%lu\n", GetLastError());
        return 1;
    }
    std::wstring shim_path = path + L"a830_umd.dll";
    printf("STAGE=load_forwarder path=%s\n", utf8(shim_path.c_str()).c_str());
    Module shim(shim_path.c_str(), flags);
    if (!shim.handle) {
        printf("FAIL=load_forwarder win32=%lu\n", GetLastError());
        return 1;
    }
    for (const char *name : {"OpenAdapter10", "OpenAdapter10_2"}) {
        FARPROC implementation = entry<FARPROC>(backend.handle, name);
        FARPROC forwarded = entry<FARPROC>(shim.handle, name);
        if (!implementation || !forwarded) return 1;
        if (implementation != forwarded) {
            printf("FAIL=unexpected_export_target export=%s\n", name);
            return 1;
        }
        printf("UMD_FORWARD_OK=%s\n", name);
    }
    return 0;
}

struct Kmt {
    decltype(&D3DKMTOpenAdapterFromLuid) open;
    decltype(&D3DKMTQueryAdapterInfo) query;
    decltype(&D3DKMTCloseAdapter) close;
};

template<typename T>
static NTSTATUS query_adapter(const Kmt &kmt, D3DKMT_HANDLE handle,
                              KMTQUERYADAPTERINFOTYPE type, T &out)
{
    D3DKMT_QUERYADAPTERINFO q{};
    q.hAdapter = handle;
    q.Type = type;
    q.pPrivateDriverData = &out;
    q.PrivateDriverDataSize = sizeof(out);
    return kmt.query(&q);
}

static bool target_adapter(const Kmt &kmt, const DXGI_ADAPTER_DESC1 &desc)
{
    if (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) {
        puts("SKIP=dxgi_software");
        return false;
    }
    D3DKMT_OPENADAPTERFROMLUID opened{};
    opened.AdapterLuid = desc.AdapterLuid;
    NTSTATUS status = kmt.open(&opened);
    if (status < 0) {
        printf("SKIP=open_luid ntstatus=0x%08lx\n", static_cast<DWORD>(status));
        return false;
    }
    D3DKMT_ADAPTERTYPE type{};
    NTSTATUS type_status = query_adapter(kmt, opened.hAdapter, KMTQAITYPE_ADAPTERTYPE, type);
    printf("KMT_TYPE=0x%08lx render=%u display=%u software=%u\n", static_cast<DWORD>(type_status),
           static_cast<UINT>(type.RenderSupported), static_cast<UINT>(type.DisplaySupported),
           static_cast<UINT>(type.SoftwareDevice));
    bool match = false;
    if (type_status >= 0 && type.RenderSupported && !type.SoftwareDevice) {
        A830_ADAPTER_INFO info{};
        status = query_adapter(kmt, opened.hAdapter, KMTQAITYPE_UMDRIVERPRIVATE, info);
        printf("KMT_PRIVATE=0x%08lx abi=%u flags=0x%08x chip=0x%08x status=0x%08x\n",
               static_cast<DWORD>(status), info.Version, info.Flags, info.Chip, info.Status);
        // AdapterQuery returns this board's exact ABI signature and silicon ID.
        match = status >= 0 && info.Version == A830_ABI_VERSION && (info.Flags & 3) == 3
                && info.Chip == 0x44050001;
        D3DKMT_UMDFILENAMEINFO umd{};
        umd.Version = KMTUMDVERSION_DX10;
        status = query_adapter(kmt, opened.hAdapter, KMTQAITYPE_UMDRIVERNAME, umd);
        umd.UmdFileName[ARRAYSIZE(umd.UmdFileName) - 1] = 0;
        printf("KMT_DX10_UMD=0x%08lx name=%s\n", static_cast<DWORD>(status),
               utf8(umd.UmdFileName).c_str());
    }
    D3DKMT_CLOSEADAPTER close{opened.hAdapter};
    kmt.close(&close);
    return match;
}

static bool select_adapter(IDXGIFactory1 *factory, const Kmt &kmt,
                           Com<IDXGIAdapter1> &selected, LUID &luid)
{
    for (UINT index = 0; ; ++index) {
        Com<IDXGIAdapter1> next;
        HRESULT hr = factory->EnumAdapters1(index, &next.ptr);
        if (hr == DXGI_ERROR_NOT_FOUND) break;
        if (!hr_ok("enum_adapter", hr)) return false;
        DXGI_ADAPTER_DESC1 desc{};
        if (!hr_ok("adapter_description", next->GetDesc1(&desc))) return false;
        printf("DXGI_ADAPTER=%u description=%s vendor=0x%04x device=0x%04x flags=0x%x "
               "luid=%08lx:%08lx\n", index, utf8(desc.Description).c_str(), desc.VendorId,
               desc.DeviceId, desc.Flags, static_cast<DWORD>(desc.AdapterLuid.HighPart),
               desc.AdapterLuid.LowPart);
        if (target_adapter(kmt, desc)) {
            if (selected.ptr) {
                puts("FAIL=ambiguous_adreno830");
                return false;
            }
            selected.ptr = next.ptr;
            next.ptr = nullptr;
            luid = desc.AdapterLuid;
        }
    }
    if (!selected.ptr) puts("FAIL=no_adreno830_hardware_render_adapter");
    return selected.ptr != nullptr;
}

static bool device_luid_matches(ID3D10Device *device, LUID expected)
{
    Com<IDXGIDevice> dxgi_device;
    Com<IDXGIAdapter> adapter;
    DXGI_ADAPTER_DESC desc{};
    if (!hr_ok("device_to_dxgi", device->QueryInterface(IID_PPV_ARGS(&dxgi_device.ptr)))
        || !hr_ok("device_adapter", dxgi_device->GetAdapter(&adapter.ptr))
        || !hr_ok("device_adapter_description", adapter->GetDesc(&desc))) return false;
    printf("D3D_DEVICE_LUID=%08lx:%08lx\n", static_cast<DWORD>(desc.AdapterLuid.HighPart),
           desc.AdapterLuid.LowPart);
    if (expected.HighPart != desc.AdapterLuid.HighPart || expected.LowPart != desc.AdapterLuid.LowPart) {
        puts("FAIL=unexpected_device_luid");
        return false;
    }
    return true;
}

static bool clear_and_read(ID3D10Device *device)
{
    constexpr UINT width = 16, height = 16;
    D3D10_TEXTURE2D_DESC desc{};
    desc.Width = width;
    desc.Height = height;
    desc.MipLevels = 1;
    desc.ArraySize = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1;
    desc.Usage = D3D10_USAGE_DEFAULT;
    desc.BindFlags = D3D10_BIND_RENDER_TARGET;
    Com<ID3D10Texture2D> render, staging;
    Com<ID3D10RenderTargetView> view;
    if (!hr_ok("create_render_texture", device->CreateTexture2D(&desc, nullptr, &render.ptr))
        || !hr_ok("create_rtv", device->CreateRenderTargetView(render.ptr, nullptr, &view.ptr))) return false;
    desc.Usage = D3D10_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D10_CPU_ACCESS_READ;
    if (!hr_ok("create_staging_texture", device->CreateTexture2D(&desc, nullptr, &staging.ptr))) return false;

    constexpr BYTE patterns[][4] = {{255, 0, 255, 255}, {0, 255, 0, 0}};
    for (UINT i = 0; i < ARRAYSIZE(patterns); ++i) {
        const BYTE *rgba = patterns[i];
        const FLOAT color[] = {rgba[0]/255.0f, rgba[1]/255.0f, rgba[2]/255.0f, rgba[3]/255.0f};
        printf("STAGE=clear_copy_flush round=%u rgba=%02x%02x%02x%02x\n", i + 1,
               rgba[0], rgba[1], rgba[2], rgba[3]);
        device->ClearRenderTargetView(view.ptr, color);
        device->CopyResource(staging.ptr, render.ptr);
        device->Flush();
        puts("STAGE=map_gpu_readback");
        D3D10_MAPPED_TEXTURE2D mapping{};
        if (!hr_ok("map_gpu_readback", staging->Map(0, D3D10_MAP_READ, 0, &mapping))) return false;
        bool valid = mapping.pData && mapping.RowPitch >= width * 4;
        if (!valid) printf("FAIL=invalid_mapping round=%u pitch=%u\n", i + 1, mapping.RowPitch);
        for (UINT y = 0; valid && y < height; ++y) {
            const BYTE *row = static_cast<const BYTE *>(mapping.pData) + size_t(y) * mapping.RowPitch;
            for (UINT x = 0; x < width; ++x) {
                const BYTE *p = row + x * 4;
                if (memcmp(p, rgba, 4) != 0) {
                    printf("FAIL=pixel_mismatch round=%u x=%u y=%u actual=%02x%02x%02x%02x\n",
                           i + 1, x, y, p[0], p[1], p[2], p[3]);
                    valid = false;
                    break;
                }
            }
        }
        staging->Unmap(0);
        if (!valid) return false;
        printf("READBACK_OK round=%u pixels=%u pitch=%u\n", i + 1, width * height, mapping.RowPitch);
    }
    return hr_ok("device_removed_reason", device->GetDeviceRemovedReason());
}

static int render()
{
    puts("STAGE=load_dxgi");
    Module dxgi(L"dxgi.dll");
    if (!dxgi.handle) { printf("FAIL=load_dxgi win32=%lu\n", GetLastError()); return 1; }
    Module gdi(L"gdi32.dll");
    if (!gdi.handle) { printf("FAIL=load_gdi32 win32=%lu\n", GetLastError()); return 1; }
    auto factory_fn = entry<decltype(&CreateDXGIFactory1)>(dxgi.handle, "CreateDXGIFactory1");
    Kmt kmt{
        entry<decltype(Kmt::open)>(gdi.handle, "D3DKMTOpenAdapterFromLuid"),
        entry<decltype(Kmt::query)>(gdi.handle, "D3DKMTQueryAdapterInfo"),
        entry<decltype(Kmt::close)>(gdi.handle, "D3DKMTCloseAdapter")
    };
    if (!factory_fn || !kmt.open || !kmt.query || !kmt.close) return 1;
    Com<IDXGIFactory1> factory;
    puts("STAGE=create_dxgi_factory");
    if (!hr_ok("create_dxgi_factory", factory_fn(IID_PPV_ARGS(&factory.ptr)))) return 1;
    Com<IDXGIAdapter1> adapter;
    LUID luid{};
    if (!select_adapter(factory.ptr, kmt, adapter, luid)) return 1;
    printf("SELECTED=adreno830_render luid=%08lx:%08lx\n", static_cast<DWORD>(luid.HighPart), luid.LowPart);
    Module d3d10(L"d3d10.dll");
    if (!d3d10.handle) { printf("FAIL=load_d3d10 win32=%lu\n", GetLastError()); return 1; }
    auto create = entry<decltype(&D3D10CreateDevice)>(d3d10.handle, "D3D10CreateDevice");
    if (!create) return 1;
    Com<ID3D10Device> device;
    puts("STAGE=create_d3d10_hardware_device");
    if (!hr_ok("create_d3d10_hardware_device", create(adapter.ptr, D3D10_DRIVER_TYPE_HARDWARE,
                                                    nullptr, 0, D3D10_SDK_VERSION, &device.ptr))) return 1;
    if (!device_luid_matches(device.ptr, luid) || !clear_and_read(device.ptr)) return 1;
    puts("STAGE=release_d3d10_objects");
    return 0;
}

int wmain(int argc, wchar_t **argv)
{
    setvbuf(stdout, nullptr, _IONBF, 0);
    bool check = argc == 3 && wcscmp(argv[1], L"--check-umd") == 0;
    if (argc != 1 && !check) {
        puts("Usage: DadaD3d10Smoke.exe [--check-umd <absolute driver package directory>]");
        return 2;
    }
    HANDLE done = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    HANDLE timer = done ? CreateThread(nullptr, 0, watchdog, done, 0, nullptr) : nullptr;
    if (!timer) {
        printf("FAIL=watchdog_start win32=%lu\n", GetLastError());
        if (done) CloseHandle(done);
        return 1;
    }
    int rc = check ? check_umd(argv[2]) : render();
    SetEvent(done);
    WaitForSingleObject(timer, INFINITE);
    CloseHandle(timer);
    CloseHandle(done);
    if (rc == 0) puts(check ? "PASS=umd_forwarded_exports" : "PASS=adreno830_d3d10_clear_copy_readback");
    return rc;
}
