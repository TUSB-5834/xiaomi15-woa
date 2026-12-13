/*
 * qcdx12_proxy.c — Open-source thin OpenAdapter12 proxy for Qualcomm 32.0.181.0
 * qcdx12arm64xum.dll on Xiaomi 15 (SM8750 / Adreno 830, ChipId 0x70D500).
 *
 * Problem solved (without modifying any closed-source Qualcomm binary):
 *   Qualcomm 32.0.181.0 qcdx12arm64xum.dll retains complete Adreno 830 (0x70D500)
 *   UBWC 5.0 code across all runtime/layout/NC_MODE_CNTL paths (38 chipId checks
 *   and all 9 sub_180328540 IsUbwc60 predicates), but removed 0x70D500 from the
 *   single 8-entry whitelist in A8xSettings::InitChipOverrides (0x1800d9ae0 /
 *   ARM64EC 0x18032a690), causing E_NOTIMPL -> NULL deref at OpenAdapter12+0x220.
 *
 * How this proxy works (zero closed-source binary patching):
 *   1. Official untouched qcdx12arm64xum.dll is preserved as qcdx12arm64xum_qcom.dll.
 *   2. During OpenAdapter12(), we temporarily intercept QueryAdapterInfoCb/Cb2:
 *      when KMD returns UMDRIVERPRIVATE with chipFamily=8 (A8x) and chipId=0x70D500,
 *      we present 0x70D600 to qcdx12arm64xum_qcom.dll so A8xSettings::InitChipOverrides
 *      succeeds cleanly.
 *   3. Immediately upon OpenAdapter12() returning S_OK, we:
 *      - Restore the caller's original 32-byte D3DDDI_ADAPTERCALLBACKS at adapter+0x928
 *        (so all subsequent runtime callbacks incur zero proxy overhead),
 *      - Switch adapter->chipId (+0x188) back to 0x70D500 (Adreno 830), and
 *      - Apply the exact 6 A8xSettings bit differences between 0x70D600 (UBWC 6.0)
 *        and 0x70D500 (UBWC 5.0) verified against 32.0.181.0 ARM64 & ARM64EC views.
 *   4. Paired with qcgpu_proxy (maps QCC_OPT_ASIC_CHIP_ID 0 -> 0x44050001), all
 *      DX11, DX12, Vulkan, OpenCL, and DPU 12.0 paths run native Adreno 830 UBWC 5.0.
 */

#include <stddef.h>
#include <stdint.h>

typedef void *HANDLE;
typedef void *HMODULE;
typedef void *HINSTANCE;
typedef void *LPVOID;
typedef const char *LPCSTR;
typedef const uint16_t *LPCWSTR;
typedef uint16_t WCHAR;
typedef uint32_t DWORD;
typedef uint32_t UINT;
typedef int32_t LONG;
typedef int32_t HRESULT;
typedef int BOOL;
typedef intptr_t (*FARPROC)(void);

#define WINAPI __stdcall
#define TRUE 1
#define FALSE 0
#define DLL_PROCESS_ATTACH 1
#define DLL_PROCESS_DETACH 0
#define MAX_PATH 260
#define TLS_OUT_OF_INDEXES 0xFFFFFFFFu
#define E_FAIL ((HRESULT)0x80004005u)
#define SUCCEEDED(hr) (((HRESULT)(hr)) >= 0)
#define GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT 0x00000002u
#define GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS       0x00000004u
#define LOAD_WITH_ALTERED_SEARCH_PATH                0x00000008u

__declspec(dllimport) BOOL WINAPI GetModuleHandleExW(DWORD flags, LPCWSTR name, HMODULE *out);
__declspec(dllimport) DWORD WINAPI GetModuleFileNameW(HMODULE mod, WCHAR *buf, DWORD size);
__declspec(dllimport) HMODULE WINAPI LoadLibraryW(LPCWSTR path);
__declspec(dllimport) HMODULE WINAPI LoadLibraryExW(LPCWSTR path, HANDLE file, DWORD flags);
__declspec(dllimport) FARPROC WINAPI GetProcAddress(HMODULE mod, LPCSTR name);
__declspec(dllimport) DWORD WINAPI TlsAlloc(void);
__declspec(dllimport) BOOL WINAPI TlsFree(DWORD idx);
__declspec(dllimport) LPVOID WINAPI TlsGetValue(DWORD idx);
__declspec(dllimport) BOOL WINAPI TlsSetValue(DWORD idx, LPVOID val);
__declspec(dllimport) void WINAPI Sleep(DWORD ms);

static LONG atomic_cmpxchg(volatile LONG *dst, LONG exch, LONG cmp) {
    return __sync_val_compare_and_swap(dst, cmp, exch);
}
static LONG atomic_xchg(volatile LONG *dst, LONG val) {
    return __sync_lock_test_and_set(dst, val);
}
#define InterlockedCompareExchange(p, e, c) atomic_cmpxchg((p), (e), (c))
#define InterlockedExchange(p, v) atomic_xchg((p), (v))

#define QCT_CHIP_FAMILY_A7X     7u
#define QCT_CHIP_FAMILY_A8X     8u
#define QCT_CHIP_ID_ADRENO_830  0x0070D500u
#define QCT_CHIP_ID_ADRENO_8440 0x0070D600u
#define QCT_UMDRIVERPRIVATE_SZ  0x00000730u

static int is_a7x_a8x_family(uint32_t f) {
    return (f == QCT_CHIP_FAMILY_A7X || f == QCT_CHIP_FAMILY_A8X);
}

/* 64-bit WDDM / D3D12 DDI ABI structures */
typedef struct {
    void *pPrivateDriverData;
    UINT  PrivateDriverDataSize;
} D3DDDICB_QUERYADAPTERINFO_MINI;

typedef struct {
    UINT  QueryType;
    UINT  _pad;
    void *pPrivateDriverData;
    UINT  PrivateDriverDataSize;
    UINT  _pad2;
} D3DDDICB_QUERYADAPTERINFO2_MINI;

typedef HRESULT (WINAPI *PFN_QUERYADAPTERINFOCB)(HANDLE hAdapter, const D3DDDICB_QUERYADAPTERINFO_MINI *pData);
typedef HRESULT (WINAPI *PFN_QUERYADAPTERINFOCB2)(HANDLE hAdapter, const D3DDDICB_QUERYADAPTERINFO2_MINI *pData);

typedef struct {
    PFN_QUERYADAPTERINFOCB  pfnQueryAdapterInfoCb;
    void                   *pfnGetMultisampleMethodListCb;
    PFN_QUERYADAPTERINFOCB2 pfnQueryAdapterInfoCb2;
    void                   *pfnReserved;
} D3DDDI_ADAPTERCALLBACKS_MINI;

typedef struct {
    HANDLE                              hRTAdapter;
    HANDLE                              hAdapter;
    const D3DDDI_ADAPTERCALLBACKS_MINI *pAdapterCallbacks;
    void                               *pAdapterFuncs;
} D3D12DDIARG_OPENADAPTER_MINI;

typedef struct {
    HANDLE hRTCompiler;
    HANDLE hCompiler;
    void  *pCompilerFuncs;
} D3D12DDIARG_OPENCOMPILER_MINI;

typedef HRESULT (WINAPI *PFN_OPENADAPTER12)(D3D12DDIARG_OPENADAPTER_MINI *pOpenAdapter);
typedef HRESULT (WINAPI *PFN_D3D12OPENCOMPILERDDI)(D3D12DDIARG_OPENCOMPILER_MINI *pArgs);

typedef struct {
    PFN_QUERYADAPTERINFOCB  orig_cb1;
    PFN_QUERYADAPTERINFOCB2 orig_cb2;
    int                     was_830;
} OPEN12_TLS;

static HMODULE                  g_real_mod = NULL;
static PFN_OPENADAPTER12        g_real_open12 = NULL;
static PFN_D3D12OPENCOMPILERDDI g_real_open_compiler = NULL;
static DWORD                    g_tls_idx = TLS_OUT_OF_INDEXES;
static volatile LONG            g_init_state = 0;

static void proxy_memcpy(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
}

static int proxy_memcmp(const void *a, const void *b, size_t n) {
    const uint8_t *pa = (const uint8_t *)a;
    const uint8_t *pb = (const uint8_t *)b;
    for (size_t i = 0; i < n; i++) {
        if (pa[i] != pb[i]) return 1;
    }
    return 0;
}

static void ensure_real_loaded(void) {
    if (g_init_state == 2) return;
    if (InterlockedCompareExchange(&g_init_state, 1, 0) == 0) {
        HMODULE self_mod = NULL;
        WCHAR path[MAX_PATH];
        HMODULE mod = NULL;

        if (GetModuleHandleExW(
                GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                (LPCWSTR)(const void *)&ensure_real_loaded,
                &self_mod) && self_mod) {
            DWORD len = GetModuleFileNameW(self_mod, path, MAX_PATH);
            if (len > 0 && len < MAX_PATH - 32) {
                DWORD slash = len;
                while (slash > 0 && path[slash - 1] != L'\\' && path[slash - 1] != L'/') {
                    slash--;
                }
                static const WCHAR kRealName[] = L"qcdx12arm64xum_qcom.dll";
                for (DWORD i = 0; i < (DWORD)(sizeof(kRealName) / sizeof(WCHAR)); i++) {
                    path[slash + i] = kRealName[i];
                }
                mod = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
                if (!mod) mod = LoadLibraryW(path);
            }
        }
        if (!mod) {
            mod = LoadLibraryW(L"qcdx12arm64xum_qcom.dll");
        }
        if (mod) {
            g_real_mod = mod;
            g_real_open12 = (PFN_OPENADAPTER12)(void *)GetProcAddress(mod, "OpenAdapter12");
            g_real_open_compiler = (PFN_D3D12OPENCOMPILERDDI)(void *)GetProcAddress(mod, "D3D12OpenCompilerDDI");
        }
        InterlockedExchange(&g_init_state, 2);
    } else {
        while (g_init_state != 2) {
            Sleep(0);
        }
    }
}

static void maybe_spoof_830_to_8440(void *buf, UINT size, OPEN12_TLS *tls) {
    if (!buf || size < QCT_UMDRIVERPRIVATE_SZ || !tls) return;
    uint8_t *b = (uint8_t *)buf;
    uint32_t struct_sz = *(uint32_t *)(b + 0x00);
    uint32_t family    = *(uint32_t *)(b + 0x0C);
    uint32_t chip_id   = *(uint32_t *)(b + 0x10);
    if (struct_sz >= QCT_UMDRIVERPRIVATE_SZ &&
        is_a7x_a8x_family(family) &&
        chip_id == QCT_CHIP_ID_ADRENO_830) {
        *(uint32_t *)(b + 0x10) = QCT_CHIP_ID_ADRENO_8440;
        tls->was_830 = 1;
    }
}

static HRESULT WINAPI proxy_QueryAdapterInfoCb(HANDLE hAdapter, const D3DDDICB_QUERYADAPTERINFO_MINI *pData) {
    OPEN12_TLS *tls = (g_tls_idx != TLS_OUT_OF_INDEXES) ? (OPEN12_TLS *)TlsGetValue(g_tls_idx) : NULL;
    if (!tls || !tls->orig_cb1) return E_FAIL;
    HRESULT hr = tls->orig_cb1(hAdapter, pData);
    if (SUCCEEDED(hr) && pData) {
        maybe_spoof_830_to_8440(pData->pPrivateDriverData, pData->PrivateDriverDataSize, tls);
    }
    return hr;
}

static HRESULT WINAPI proxy_QueryAdapterInfoCb2(HANDLE hAdapter, const D3DDDICB_QUERYADAPTERINFO2_MINI *pData) {
    OPEN12_TLS *tls = (g_tls_idx != TLS_OUT_OF_INDEXES) ? (OPEN12_TLS *)TlsGetValue(g_tls_idx) : NULL;
    if (!tls || !tls->orig_cb2) return E_FAIL;
    HRESULT hr = tls->orig_cb2(hAdapter, pData);
    if (SUCCEEDED(hr) && pData && pData->QueryType == 0u) {
        maybe_spoof_830_to_8440(pData->pPrivateDriverData, pData->PrivateDriverDataSize, tls);
    }
    return hr;
}

static void apply_830_ubwc50_fixup(uint8_t *adapter,
                                   const D3DDDI_ADAPTERCALLBACKS_MINI *wrapped_cbs,
                                   const D3DDDI_ADAPTERCALLBACKS_MINI *orig_cbs,
                                   int was_830) {
    if (!adapter) return;

    /* Restore original 32-byte callback table inside Qcdx12Adapter (+0x928)
       so post-init queries bypass this proxy completely with zero overhead. */
    if (wrapped_cbs && orig_cbs &&
        proxy_memcmp(adapter + 0x928, wrapped_cbs, sizeof(D3DDDI_ADAPTERCALLBACKS_MINI)) == 0) {
        proxy_memcpy(adapter + 0x928, orig_cbs, sizeof(D3DDDI_ADAPTERCALLBACKS_MINI));
    }

    if (!was_830) return;

    /* Strict invariant verification before touching adapter/A8xSettings fields. */
    uint32_t family  = *(uint32_t *)(adapter + 0x184);
    uint32_t chip_id = *(uint32_t *)(adapter + 0x188);
    if (!is_a7x_a8x_family(family) || chip_id != QCT_CHIP_ID_ADRENO_8440) {
        return;
    }

    uint8_t *settings = *(uint8_t **)(adapter + 0x8b0);
    if (!settings) return;
    /* A8xSettings::settingsStruct (+0x10) always points to A8xSettings + 0xc8 */
    if (*(uint8_t **)(settings + 0x10) != (settings + 0xc8)) {
        return;
    }

    /* Switch adapter chipId back to real Adreno 830 (0x70D500) so all runtime
       sub_180328540 / layout / NC_MODE_CNTL paths execute native UBWC 5.0. */
    *(uint32_t *)(adapter + 0x188) = QCT_CHIP_ID_ADRENO_830;

    /* Apply the exact 6 A8xSettings bit differences between 0x70D600 (UBWC 6.0)
       and 0x70D500 (UBWC 5.0) verified in both ARM64 & ARM64EC views of 32.0.181.0:
         1. +0x00e4 bit 15 = 1  (sub_1803286a0(0x70D500) == 1)
         2. +0x00e4 bit 22 = 0  (ValidateSettings 0x1800d86ec: sub_180328540 == 0)
         3. +0x00e8 bit 11 = 0  (ValidateSettings 0x1800d85e8: sub_180328540 == 0)
         4. +0x00ec bit 10 = 0  (ValidateSettings 0x1800d8988)
         5. +0x1e94 bit 17 = 0  (ValidateSettings 0x1800d9994)
         6. +0x1e98 bit 11 = 0  (InitChipOverrides 0x1800d9df0: UBWC 5.0 vs 6.0) */
    *(uint32_t *)(settings + 0x00e4) |=  (1u << 15);
    *(uint32_t *)(settings + 0x00e4) &= ~(1u << 22);
    *(uint32_t *)(settings + 0x00e8) &= ~(1u << 11);
    *(uint32_t *)(settings + 0x00ec) &= ~(1u << 10);
    *(uint32_t *)(settings + 0x1e94) &= ~(1u << 17);
    *(uint32_t *)(settings + 0x1e98) &= ~(1u << 11);
}

__declspec(dllexport)
HRESULT WINAPI OpenAdapter12(D3D12DDIARG_OPENADAPTER_MINI *pOpenAdapter) {
    ensure_real_loaded();
    if (!g_real_open12) return E_FAIL;
    if (!pOpenAdapter || !pOpenAdapter->pAdapterCallbacks || g_tls_idx == TLS_OUT_OF_INDEXES) {
        return g_real_open12(pOpenAdapter);
    }

    D3DDDI_ADAPTERCALLBACKS_MINI orig_cbs;
    D3DDDI_ADAPTERCALLBACKS_MINI wrapped_cbs;
    proxy_memcpy(&orig_cbs, pOpenAdapter->pAdapterCallbacks, sizeof(orig_cbs));
    proxy_memcpy(&wrapped_cbs, &orig_cbs, sizeof(wrapped_cbs));

    if (wrapped_cbs.pfnQueryAdapterInfoCb) {
        wrapped_cbs.pfnQueryAdapterInfoCb = proxy_QueryAdapterInfoCb;
    }
    if (wrapped_cbs.pfnQueryAdapterInfoCb2) {
        wrapped_cbs.pfnQueryAdapterInfoCb2 = proxy_QueryAdapterInfoCb2;
    }

    D3D12DDIARG_OPENADAPTER_MINI local_args;
    proxy_memcpy(&local_args, pOpenAdapter, sizeof(local_args));
    local_args.pAdapterCallbacks = &wrapped_cbs;

    OPEN12_TLS tls;
    tls.orig_cb1 = orig_cbs.pfnQueryAdapterInfoCb;
    tls.orig_cb2 = orig_cbs.pfnQueryAdapterInfoCb2;
    tls.was_830  = 0;

    void *prev_tls = TlsGetValue(g_tls_idx);
    TlsSetValue(g_tls_idx, &tls);
    HRESULT hr = g_real_open12(&local_args);
    TlsSetValue(g_tls_idx, prev_tls);

    pOpenAdapter->hAdapter = local_args.hAdapter;
    if (SUCCEEDED(hr) && local_args.hAdapter) {
        apply_830_ubwc50_fixup((uint8_t *)local_args.hAdapter, &wrapped_cbs, &orig_cbs, tls.was_830);
    }
    return hr;
}

__declspec(dllexport)
HRESULT WINAPI D3D12OpenCompilerDDI(D3D12DDIARG_OPENCOMPILER_MINI *pArgs) {
    ensure_real_loaded();
    if (!g_real_open_compiler) return E_FAIL;
    HRESULT hr = g_real_open_compiler(pArgs);
    if (SUCCEEDED(hr) && pArgs && pArgs->hCompiler) {
        /*
         * Qualcomm 32.0.181.0 D3D12OpenCompilerDDI (0x180015870) initializes its
         * standalone DxCompilerPlugin from a hardcoded 0x70D600 / 0xD600030A (Adreno X2 /
         * UBWC 6.0) profile at 0x180534940 without querying KMD. Re-target the plugin
         * back to native Adreno 830 R1 (0x70D500 / 0xD5000014 / UBWC 5.0) so offline
         * PSO/shader compiles emit Adreno 830 ISA via qcgpu_proxy (0x44050001).
         */
        uint8_t *wrapper = (uint8_t *)pArgs->hCompiler;
        uint8_t *plugin = *(uint8_t **)(wrapper + 0x30);
        if (plugin) {
            uint32_t before_chip = *(uint32_t *)(plugin + 0x188);
            apply_830_ubwc50_fixup(plugin, NULL, NULL, 1);
            if (before_chip == QCT_CHIP_ID_ADRENO_8440 &&
                *(uint32_t *)(plugin + 0x188) == QCT_CHIP_ID_ADRENO_830) {
                *(uint32_t *)(plugin + 0x18C) = 0xD5000014u;
            }
        }
    }
    return hr;
}

BOOL WINAPI DllMain(HINSTANCE hInst, DWORD reason, LPVOID reserved) {
    (void)hInst;
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_tls_idx = TlsAlloc();
    } else if (reason == DLL_PROCESS_DETACH) {
        if (g_tls_idx != TLS_OUT_OF_INDEXES) {
            TlsFree(g_tls_idx);
            g_tls_idx = TLS_OUT_OF_INDEXES;
        }
    }
    return TRUE;
}
