/*
 * ComputeNodeProbe.exe — Standalone ARM64 multi-engine / Compute Node probe for SM8750.
 *
 * 1) Queries D3DKMTQueryAdapterInfo for:
 *    - KMTQAITYPE_PHYSICALADAPTERDEVICEIDS (0x5143)
 *    - KMTQAITYPE_ADAPTERTYPE
 *    - KMTQAITYPE_UMDRIVERPRIVATE (activeEngineMask, engines[0..7] chipId/engineFlags)
 *    - KMTQAITYPE_NODEMETADATA (WDDM node 0..N EngineType & FriendlyName)
 * 2) Dispatches concurrent D3D12_COMMAND_LIST_TYPE_DIRECT (3D RTV clear + copy) and
 *    D3D12_COMMAND_LIST_TYPE_COMPUTE (UAV compute shader) queues with cross-queue
 *    ID3D12Fence synchronization (Direct -> Compute -> Direct) and verifies readback
 *    of both the Compute UAV output buffer and the 3D render target texture.
 */

#ifndef COBJMACROS
#define COBJMACROS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>
#include <dxgi1_4.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#ifndef _NTDEF_
typedef LONG NTSTATUS;
#endif
#include <d3dkmthk.h>

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Subset of qct_umdriverprivate_t matching qcdx_abi.h (1840 bytes) */
#define QCT_UMDRIVERPRIVATE_SIZE_VAL 1840u
#define QCT_ENGINE_COUNT 8u

#pragma pack(push, 1)
typedef struct qct_probe_engine {
    uint32_t chipFamily;
    uint32_t chipId;
    uint32_t chipRevId;
    uint32_t engineFlags;
    uint8_t  reservedEngine[32];
} qct_probe_engine_t;

typedef struct qct_probe_umdriverprivate {
    uint32_t size;                      /* +0x000: 1840 */
    uint32_t abiMajor;                  /* +0x004 */
    uint32_t abiMinor;                  /* +0x008 */
    qct_probe_engine_t engines[QCT_ENGINE_COUNT]; /* +0x00C..+0x18B */
    uint32_t adapterStructVersion;      /* +0x18C */
    uint32_t gmemSizeBytes;             /* +0x190 */
    uint32_t systemMemSizeMb;           /* +0x194 */
    uint32_t activeEngineMask;          /* +0x198 */
    uint8_t  tail[QCT_UMDRIVERPRIVATE_SIZE_VAL - 0x19Cu];
} qct_probe_umdriverprivate_t;
#pragma pack(pop)

static const char *EngineTypeName(DXGK_ENGINE_TYPE t) {
    switch (t) {
    case DXGK_ENGINE_TYPE_OTHER:            return "OTHER";
    case DXGK_ENGINE_TYPE_3D:               return "3D";
    case DXGK_ENGINE_TYPE_VIDEO_DECODE:     return "VIDEO_DECODE";
    case DXGK_ENGINE_TYPE_VIDEO_ENCODE:     return "VIDEO_ENCODE";
    case DXGK_ENGINE_TYPE_VIDEO_PROCESSING: return "VIDEO_PROCESSING";
    case DXGK_ENGINE_TYPE_SCENE_ASSEMBLY:   return "SCENE_ASSEMBLY";
    case DXGK_ENGINE_TYPE_COPY:             return "COPY";
    case DXGK_ENGINE_TYPE_OVERLAY:          return "OVERLAY";
    case DXGK_ENGINE_TYPE_CRYPTO:           return "CRYPTO";
    case DXGK_ENGINE_TYPE_VIDEO_CODEC:      return "VIDEO_CODEC";
    default:                                return "UNKNOWN";
    }
}

static int QueryKmtDiagnostics(void) {
    D3DKMT_ENUMADAPTERS2 enumAdapters;
    memset(&enumAdapters, 0, sizeof(enumAdapters));
    NTSTATUS st = D3DKMTEnumAdapters2(&enumAdapters);
    if (st < 0 || enumAdapters.NumAdapters == 0) {
        printf("[WARN] D3DKMTEnumAdapters2 failed: 0x%08lX (NumAdapters=%lu)\n",
               (unsigned long)st, (unsigned long)enumAdapters.NumAdapters);
        return -1;
    }

    D3DKMT_ADAPTERINFO *adapters = (D3DKMT_ADAPTERINFO *)calloc(enumAdapters.NumAdapters, sizeof(D3DKMT_ADAPTERINFO));
    if (!adapters) return -1;
    enumAdapters.pAdapters = adapters;
    st = D3DKMTEnumAdapters2(&enumAdapters);
    if (st < 0) {
        printf("[WARN] D3DKMTEnumAdapters2(list) failed: 0x%08lX\n", (unsigned long)st);
        free(adapters);
        return -1;
    }

    int foundQcom = 0;
    for (ULONG i = 0; i < enumAdapters.NumAdapters; ++i) {
        D3DKMT_HANDLE hAdapter = adapters[i].hAdapter;

        D3DKMT_QUERY_DEVICE_IDS devIds;
        memset(&devIds, 0, sizeof(devIds));
        D3DKMT_QUERYADAPTERINFO qai;
        memset(&qai, 0, sizeof(qai));
        qai.hAdapter = hAdapter;
        qai.Type = KMTQAITYPE_PHYSICALADAPTERDEVICEIDS;
        qai.pPrivateDriverData = &devIds;
        qai.PrivateDriverDataSize = sizeof(devIds);
        if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
            printf("KMT Adapter[%lu]: VendorID=0x%04X DeviceID=0x%04X SubSysID=0x%08X Sources=%lu\n",
                   (unsigned long)i, devIds.DeviceIds.VendorID, devIds.DeviceIds.DeviceID,
                   devIds.DeviceIds.SubSystemID, (unsigned long)adapters[i].NumOfSources);
            if (devIds.DeviceIds.VendorID == 0x4D4F4351u || devIds.DeviceIds.VendorID == 0x5143u) {
                foundQcom = 1;

                D3DKMT_ADAPTERTYPE atype;
                memset(&atype, 0, sizeof(atype));
                qai.Type = KMTQAITYPE_ADAPTERTYPE;
                qai.pPrivateDriverData = &atype;
                qai.PrivateDriverDataSize = sizeof(atype);
                if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
                    printf("  KMTQAITYPE_ADAPTERTYPE: Value=0x%08X Render=%u Display=%u ComputeOnly=%u HybridIntegrated=%u\n",
                           atype.Value, atype.RenderSupported, atype.DisplaySupported,
                           atype.ComputeOnly, atype.HybridIntegrated);
                }

                qct_probe_umdriverprivate_t umd;
                memset(&umd, 0, sizeof(umd));
                qai.Type = KMTQAITYPE_UMDRIVERPRIVATE;
                qai.pPrivateDriverData = &umd;
                qai.PrivateDriverDataSize = sizeof(umd);
                if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
                    printf("  UMDRIVERPRIVATE: size=%u abi=%u.%u activeEngineMask=0x%08X gmem=%uB sysMem=%uMB\n",
                           umd.size, umd.abiMajor, umd.abiMinor, umd.activeEngineMask,
                           umd.gmemSizeBytes, umd.systemMemSizeMb);
                    for (uint32_t e = 0; e < QCT_ENGINE_COUNT; ++e) {
                        if (umd.engines[e].chipId != 0 || umd.engines[e].engineFlags != 0) {
                            printf("    Engine[%u]: chipFamily=0x%X chipId=0x%X chipRevId=0x%08X engineFlags=0x%X\n",
                                   e, umd.engines[e].chipFamily, umd.engines[e].chipId,
                                   umd.engines[e].chipRevId, umd.engines[e].engineFlags);
                        }
                    }
                } else {
                    printf("  [WARN] KMTQAITYPE_UMDRIVERPRIVATE query failed\n");
                }

                UINT activeNodes = 0;
                for (UINT node = 0; node < 8; ++node) {
                    D3DKMT_NODEMETADATA nmd;
                    memset(&nmd, 0, sizeof(nmd));
                    nmd.NodeOrdinalAndAdapterIndex = node;
                    qai.Type = KMTQAITYPE_NODEMETADATA;
                    qai.pPrivateDriverData = &nmd;
                    qai.PrivateDriverDataSize = sizeof(nmd);
                    if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
                        activeNodes++;
                        printf("  Node[%u]: EngineType=%s(%d) FriendlyName=\"%ls\" GpuMmu=%u\n",
                               node, EngineTypeName(nmd.NodeData.EngineType), (int)nmd.NodeData.EngineType,
                               nmd.NodeData.FriendlyName, (unsigned)nmd.NodeData.GpuMmuSupported);
                    }
                }
                printf("  Reported WDDM active node count: %u\n", activeNodes);
            }
        }

        D3DKMT_CLOSEADAPTER closeData;
        closeData.hAdapter = hAdapter;
        D3DKMTCloseAdapter(&closeData);
    }

    free(adapters);
    return foundQcom ? 0 : -1;
}

static int CreateBuf(
    ID3D12Device *dev,
    uint64_t bytes,
    D3D12_HEAP_TYPE heapType,
    D3D12_RESOURCE_FLAGS flags,
    D3D12_RESOURCE_STATES state,
    ID3D12Resource **outRes)
{
    D3D12_HEAP_PROPERTIES hp;
    memset(&hp, 0, sizeof(hp));
    hp.Type = heapType;
    hp.CreationNodeMask = 1;
    hp.VisibleNodeMask = 1;

    D3D12_RESOURCE_DESC rd;
    memset(&rd, 0, sizeof(rd));
    rd.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    rd.Width = (bytes + 255ULL) & ~255ULL;
    rd.Height = 1;
    rd.DepthOrArraySize = 1;
    rd.MipLevels = 1;
    rd.Format = DXGI_FORMAT_UNKNOWN;
    rd.SampleDesc.Count = 1;
    rd.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    rd.Flags = flags;

    HRESULT hr = ID3D12Device_CreateCommittedResource(
        dev, &hp, D3D12_HEAP_FLAG_NONE, &rd, state, NULL, &IID_ID3D12Resource, (void **)outRes);
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommittedResource(buffer, heap=%d) failed: 0x%08lX\n",
               (int)heapType, (unsigned long)hr);
        return -1;
    }
    return 0;
}

static int WaitFenceCpu(ID3D12Fence *fence, HANDLE ev, uint64_t target) {
    if (ID3D12Fence_GetCompletedValue(fence) < target) {
        HRESULT hr = ID3D12Fence_SetEventOnCompletion(fence, target, ev);
        if (FAILED(hr)) {
            printf("[FAIL] ID3D12Fence_SetEventOnCompletion failed: 0x%08lX\n", (unsigned long)hr);
            return -1;
        }
        DWORD wr = WaitForSingleObject(ev, 15000);
        if (wr != WAIT_OBJECT_0) {
            printf("[FAIL] WaitForSingleObject failed/timeout: %lu\n", (unsigned long)wr);
            return -1;
        }
    }
    return 0;
}

int main(void) {
    printf("=== ComputeNodeProbe (SM8750 3D + Compute Concurrent Queues) ===\n");

    if (QueryKmtDiagnostics() != 0) {
        printf("[WARN] Qualcomm KMT adapter diagnostics incomplete.\n");
    }

    HMODULE hCompiler = LoadLibraryW(L"d3dcompiler_47.dll");
    if (!hCompiler) {
        printf("[FAIL] LoadLibraryW(d3dcompiler_47.dll) failed: %lu\n", (unsigned long)GetLastError());
        return 1;
    }
    pD3DCompile fnD3DCompile = (pD3DCompile)(void *)GetProcAddress(hCompiler, "D3DCompile");
    if (!fnD3DCompile) {
        printf("[FAIL] GetProcAddress(D3DCompile) failed\n");
        return 1;
    }

    IDXGIFactory4 *factory = NULL;
    HRESULT hr = CreateDXGIFactory1(&IID_IDXGIFactory4, (void **)&factory);
    if (FAILED(hr)) {
        printf("[FAIL] CreateDXGIFactory1 failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    IDXGIAdapter1 *qcomAdapter = NULL;
    for (UINT i = 0;; ++i) {
        IDXGIAdapter1 *cand = NULL;
        if (IDXGIFactory4_EnumAdapters1(factory, i, &cand) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(cand, &desc))) {
            if ((desc.VendorId == 0x4D4F4351u || desc.VendorId == 0x5143u) && !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) && !qcomAdapter) {
                qcomAdapter = cand;
                printf("DXGI Adapter: \"%ls\" VendorId=0x%04X DeviceId=0x%04X SubSysId=0x%08X\n",
                       desc.Description, desc.VendorId, desc.DeviceId, desc.SubSysId);
                continue;
            }
        }
        IDXGIAdapter1_Release(cand);
    }
    IDXGIFactory4_Release(factory);

    if (!qcomAdapter) {
        printf("[FAIL] Qualcomm DXGI adapter (VendorId == 0x4D4F4351 or 0x5143) not found.\n");
        return 1;
    }

    ID3D12Device *dev = NULL;
    hr = D3D12CreateDevice((IUnknown *)qcomAdapter, D3D_FEATURE_LEVEL_12_0, &IID_ID3D12Device, (void **)&dev);
    IDXGIAdapter1_Release(qcomAdapter);
    if (FAILED(hr)) {
        printf("[FAIL] D3D12CreateDevice(FL_12_0) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    /* Compile HLSL compute shader */
    static const char csSource[] =
        "RWStructuredBuffer<uint> g_in  : register(u0);\n"
        "RWStructuredBuffer<uint> g_out : register(u1);\n"
        "[numthreads(64, 1, 1)]\n"
        "void CSMain(uint3 tid : SV_DispatchThreadID) {\n"
        "    uint i = tid.x;\n"
        "    g_out[i] = (g_in[i] ^ 0xA5A50000u) + (i * 17u + 3u);\n"
        "}\n";

    ID3DBlob *csBlob = NULL;
    ID3DBlob *errBlob = NULL;
    hr = fnD3DCompile(csSource, sizeof(csSource) - 1, "ComputeNodeProbe.hlsl", NULL, NULL,
                      "CSMain", "cs_5_0", 0, 0, &csBlob, &errBlob);
    if (FAILED(hr)) {
        printf("[FAIL] D3DCompile failed: 0x%08lX (%s)\n", (unsigned long)hr,
               errBlob ? (const char *)ID3D10Blob_GetBufferPointer(errBlob) : "");
        if (errBlob) ID3D10Blob_Release(errBlob);
        return 1;
    }
    if (errBlob) ID3D10Blob_Release(errBlob);

    /* Create Root Signature with 2 root UAV descriptors (u0, u1) */
    D3D12_ROOT_PARAMETER params[2];
    memset(params, 0, sizeof(params));
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[0].Descriptor.ShaderRegister = 0;
    params[0].Descriptor.RegisterSpace = 0;
    params[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[1].Descriptor.ShaderRegister = 1;
    params[1].Descriptor.RegisterSpace = 0;
    params[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;

    D3D12_ROOT_SIGNATURE_DESC rsDesc;
    memset(&rsDesc, 0, sizeof(rsDesc));
    rsDesc.NumParameters = 2;
    rsDesc.pParameters = params;
    rsDesc.Flags = D3D12_ROOT_SIGNATURE_FLAG_NONE;

    ID3DBlob *sigBlob = NULL;
    hr = D3D12SerializeRootSignature(&rsDesc, D3D_ROOT_SIGNATURE_VERSION_1, &sigBlob, &errBlob);
    if (FAILED(hr)) {
        printf("[FAIL] D3D12SerializeRootSignature failed: 0x%08lX (%s)\n", (unsigned long)hr,
               errBlob ? (const char *)ID3D10Blob_GetBufferPointer(errBlob) : "");
        if (errBlob) ID3D10Blob_Release(errBlob);
        return 1;
    }
    if (errBlob) ID3D10Blob_Release(errBlob);

    ID3D12RootSignature *rootSig = NULL;
    hr = ID3D12Device_CreateRootSignature(
        dev, 0, ID3D10Blob_GetBufferPointer(sigBlob), ID3D10Blob_GetBufferSize(sigBlob),
        &IID_ID3D12RootSignature, (void **)&rootSig);
    ID3D10Blob_Release(sigBlob);
    if (FAILED(hr)) {
        printf("[FAIL] CreateRootSignature failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    D3D12_COMPUTE_PIPELINE_STATE_DESC psoDesc;
    memset(&psoDesc, 0, sizeof(psoDesc));
    psoDesc.pRootSignature = rootSig;
    psoDesc.CS.pShaderBytecode = ID3D10Blob_GetBufferPointer(csBlob);
    psoDesc.CS.BytecodeLength = ID3D10Blob_GetBufferSize(csBlob);
    ID3D12PipelineState *pso = NULL;
    hr = ID3D12Device_CreateComputePipelineState(dev, &psoDesc, &IID_ID3D12PipelineState, (void **)&pso);
    ID3D10Blob_Release(csBlob);
    if (FAILED(hr)) {
        printf("[FAIL] CreateComputePipelineState failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    /* Create DIRECT (3D) and COMPUTE command queues */
    D3D12_COMMAND_QUEUE_DESC qd;
    memset(&qd, 0, sizeof(qd));
    qd.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    ID3D12CommandQueue *directQueue = NULL;
    hr = ID3D12Device_CreateCommandQueue(dev, &qd, &IID_ID3D12CommandQueue, (void **)&directQueue);
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommandQueue(DIRECT) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    qd.Type = D3D12_COMMAND_LIST_TYPE_COMPUTE;
    ID3D12CommandQueue *computeQueue = NULL;
    hr = ID3D12Device_CreateCommandQueue(dev, &qd, &IID_ID3D12CommandQueue, (void **)&computeQueue);
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommandQueue(COMPUTE) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    printf("[OK] Created D3D12_COMMAND_LIST_TYPE_DIRECT + D3D12_COMMAND_LIST_TYPE_COMPUTE queues\n");

    /* Create command allocators and command lists for both queues */
    ID3D12CommandAllocator *directAllocUpload = NULL, *directAllocRead = NULL, *computeAlloc = NULL;
    ID3D12GraphicsCommandList *directListUpload = NULL, *directListRead = NULL, *computeList = NULL;

    hr = ID3D12Device_CreateCommandAllocator(dev, D3D12_COMMAND_LIST_TYPE_DIRECT, &IID_ID3D12CommandAllocator, (void **)&directAllocUpload);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateCommandAllocator(dev, D3D12_COMMAND_LIST_TYPE_DIRECT, &IID_ID3D12CommandAllocator, (void **)&directAllocRead);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateCommandAllocator(dev, D3D12_COMMAND_LIST_TYPE_COMPUTE, &IID_ID3D12CommandAllocator, (void **)&computeAlloc);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateCommandList(dev, 0, D3D12_COMMAND_LIST_TYPE_DIRECT, directAllocUpload, NULL, &IID_ID3D12GraphicsCommandList, (void **)&directListUpload);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateCommandList(dev, 0, D3D12_COMMAND_LIST_TYPE_DIRECT, directAllocRead, NULL, &IID_ID3D12GraphicsCommandList, (void **)&directListRead);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateCommandList(dev, 0, D3D12_COMMAND_LIST_TYPE_COMPUTE, computeAlloc, pso, &IID_ID3D12GraphicsCommandList, (void **)&computeList);
    if (FAILED(hr)) {
        printf("[FAIL] CommandAllocator/CommandList creation failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    /* Create buffers (4096 uint32_t elements) */
    const UINT numElems = 4096u;
    const uint64_t bufBytes = (uint64_t)numElems * sizeof(uint32_t);
    ID3D12Resource *inUpload = NULL, *inBuf = NULL, *outBuf = NULL, *outReadback = NULL;
    if (CreateBuf(dev, bufBytes, D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_FLAG_NONE, D3D12_RESOURCE_STATE_GENERIC_READ, &inUpload) != 0 ||
        CreateBuf(dev, bufBytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_DEST, &inBuf) != 0 ||
        CreateBuf(dev, bufBytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, &outBuf) != 0 ||
        CreateBuf(dev, bufBytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_FLAG_NONE, D3D12_RESOURCE_STATE_COPY_DEST, &outReadback) != 0) {
        return 1;
    }

    uint32_t *upPtr = NULL;
    hr = ID3D12Resource_Map(inUpload, 0, NULL, (void **)&upPtr);
    if (FAILED(hr)) {
        printf("[FAIL] Map upload buffer failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    for (UINT i = 0; i < numElems; ++i) {
        upPtr[i] = 0x10000000u + i * 0x0101u;
    }
    ID3D12Resource_Unmap(inUpload, 0, NULL);

    /* Create 64x64 RGBA8 RenderTarget on 3D Direct queue + readback buffer */
    D3D12_HEAP_PROPERTIES hpDef;
    memset(&hpDef, 0, sizeof(hpDef));
    hpDef.Type = D3D12_HEAP_TYPE_DEFAULT;
    hpDef.CreationNodeMask = 1;
    hpDef.VisibleNodeMask = 1;

    D3D12_RESOURCE_DESC rtDesc;
    memset(&rtDesc, 0, sizeof(rtDesc));
    rtDesc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    rtDesc.Width = 64;
    rtDesc.Height = 64;
    rtDesc.DepthOrArraySize = 1;
    rtDesc.MipLevels = 1;
    rtDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    rtDesc.SampleDesc.Count = 1;
    rtDesc.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;

    ID3D12Resource *rtTex = NULL;
    hr = ID3D12Device_CreateCommittedResource(
        dev, &hpDef, D3D12_HEAP_FLAG_NONE, &rtDesc,
        D3D12_RESOURCE_STATE_RENDER_TARGET, NULL, &IID_ID3D12Resource, (void **)&rtTex);
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommittedResource(RT texture) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    D3D12_PLACED_SUBRESOURCE_FOOTPRINT rtFootprint;
    UINT rtRows = 0;
    UINT64 rtRowBytes = 0, rtTotalBytes = 0;
    ID3D12Device_GetCopyableFootprints(dev, &rtDesc, 0, 1, 0, &rtFootprint, &rtRows, &rtRowBytes, &rtTotalBytes);
    ID3D12Resource *rtReadback = NULL;
    if (CreateBuf(dev, rtTotalBytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_FLAG_NONE, D3D12_RESOURCE_STATE_COPY_DEST, &rtReadback) != 0) {
        return 1;
    }

    D3D12_DESCRIPTOR_HEAP_DESC rtvHeapDesc;
    memset(&rtvHeapDesc, 0, sizeof(rtvHeapDesc));
    rtvHeapDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
    rtvHeapDesc.NumDescriptors = 1;
    ID3D12DescriptorHeap *rtvHeap = NULL;
    hr = ID3D12Device_CreateDescriptorHeap(dev, &rtvHeapDesc, &IID_ID3D12DescriptorHeap, (void **)&rtvHeap);
    if (FAILED(hr)) {
        printf("[FAIL] CreateDescriptorHeap(RTV) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    D3D12_CPU_DESCRIPTOR_HANDLE rtvHandle;
    ID3D12DescriptorHeap_GetCPUDescriptorHandleForHeapStart(rtvHeap, &rtvHandle);
    ID3D12Device_CreateRenderTargetView(dev, rtTex, NULL, rtvHandle);

    /* Create cross-queue fences */
    ID3D12Fence *fenceD2C = NULL, *fenceC2D = NULL, *fenceDone = NULL;
    hr = ID3D12Device_CreateFence(dev, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&fenceD2C);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateFence(dev, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&fenceC2D);
    if (SUCCEEDED(hr)) hr = ID3D12Device_CreateFence(dev, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&fenceDone);
    HANDLE doneEvent = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (FAILED(hr) || !doneEvent) {
        printf("[FAIL] CreateFence/CreateEventW failed\n");
        return 1;
    }

    /* List 1 (Direct): upload input buffer -> UAV state */
    ID3D12GraphicsCommandList_CopyBufferRegion(directListUpload, inBuf, 0, inUpload, 0, bufBytes);
    D3D12_RESOURCE_BARRIER bIn;
    memset(&bIn, 0, sizeof(bIn));
    bIn.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    bIn.Transition.pResource = inBuf;
    bIn.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    bIn.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
    bIn.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    ID3D12GraphicsCommandList_ResourceBarrier(directListUpload, 1, &bIn);
    ID3D12GraphicsCommandList_Close(directListUpload);

    /* List 2 (Compute): dispatch UAV compute shader */
    ID3D12GraphicsCommandList_SetComputeRootSignature(computeList, rootSig);
    ID3D12GraphicsCommandList_SetComputeRootUnorderedAccessView(computeList, 0, ID3D12Resource_GetGPUVirtualAddress(inBuf));
    ID3D12GraphicsCommandList_SetComputeRootUnorderedAccessView(computeList, 1, ID3D12Resource_GetGPUVirtualAddress(outBuf));
    ID3D12GraphicsCommandList_Dispatch(computeList, numElems / 64u, 1, 1);
    D3D12_RESOURCE_BARRIER bUav;
    memset(&bUav, 0, sizeof(bUav));
    bUav.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    bUav.UAV.pResource = outBuf;
    ID3D12GraphicsCommandList_ResourceBarrier(computeList, 1, &bUav);
    ID3D12GraphicsCommandList_Close(computeList);

    /* List 3 (Direct): ClearRenderTargetView (3D work) + copy RT & Compute output to readback */
    const float clearRgba[4] = { 0.25f, 0.50f, 0.75f, 1.0f };
    ID3D12GraphicsCommandList_ClearRenderTargetView(directListRead, rtvHandle, clearRgba, 0, NULL);

    D3D12_RESOURCE_BARRIER bRead[2];
    memset(bRead, 0, sizeof(bRead));
    bRead[0].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    bRead[0].Transition.pResource = outBuf;
    bRead[0].Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    bRead[0].Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    bRead[0].Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    bRead[1].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    bRead[1].Transition.pResource = rtTex;
    bRead[1].Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    bRead[1].Transition.StateBefore = D3D12_RESOURCE_STATE_RENDER_TARGET;
    bRead[1].Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    ID3D12GraphicsCommandList_ResourceBarrier(directListRead, 2, bRead);

    ID3D12GraphicsCommandList_CopyBufferRegion(directListRead, outReadback, 0, outBuf, 0, bufBytes);

    D3D12_TEXTURE_COPY_LOCATION dstLoc, srcLoc;
    memset(&dstLoc, 0, sizeof(dstLoc));
    dstLoc.pResource = rtReadback;
    dstLoc.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    dstLoc.PlacedFootprint = rtFootprint;
    memset(&srcLoc, 0, sizeof(srcLoc));
    srcLoc.pResource = rtTex;
    srcLoc.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    srcLoc.SubresourceIndex = 0;
    ID3D12GraphicsCommandList_CopyTextureRegion(directListRead, &dstLoc, 0, 0, 0, &srcLoc, NULL);
    ID3D12GraphicsCommandList_Close(directListRead);

    /* Submit concurrently with cross-queue GPU fence chaining:
       Direct(upload) -> Signal(D2C=1) -> Compute(Wait D2C=1, Dispatch, Signal C2D=1)
       -> Direct(Wait C2D=1, 3D RTV clear + readback copy, Signal Done=1) */
    ID3D12CommandList *cl1 = (ID3D12CommandList *)directListUpload;
    ID3D12CommandList *cl2 = (ID3D12CommandList *)computeList;
    ID3D12CommandList *cl3 = (ID3D12CommandList *)directListRead;

    ID3D12CommandQueue_ExecuteCommandLists(directQueue, 1, &cl1);
    ID3D12CommandQueue_Signal(directQueue, fenceD2C, 1);

    ID3D12CommandQueue_Wait(computeQueue, fenceD2C, 1);
    ID3D12CommandQueue_ExecuteCommandLists(computeQueue, 1, &cl2);
    ID3D12CommandQueue_Signal(computeQueue, fenceC2D, 1);

    ID3D12CommandQueue_Wait(directQueue, fenceC2D, 1);
    ID3D12CommandQueue_ExecuteCommandLists(directQueue, 1, &cl3);
    ID3D12CommandQueue_Signal(directQueue, fenceDone, 1);

    if (WaitFenceCpu(fenceDone, doneEvent, 1) != 0) {
        return 1;
    }
    printf("[OK] Cross-queue Direct <-> Compute execution completed (D2C=%llu C2D=%llu Done=%llu)\n",
           (unsigned long long)ID3D12Fence_GetCompletedValue(fenceD2C),
           (unsigned long long)ID3D12Fence_GetCompletedValue(fenceC2D),
           (unsigned long long)ID3D12Fence_GetCompletedValue(fenceDone));

    /* Verify Compute UAV output */
    const uint32_t *gotCompute = NULL;
    D3D12_RANGE rr = { 0, (SIZE_T)bufBytes };
    hr = ID3D12Resource_Map(outReadback, 0, &rr, (void **)&gotCompute);
    if (FAILED(hr)) {
        printf("[FAIL] Map compute readback failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    UINT computeMismatches = 0;
    for (UINT i = 0; i < numElems; ++i) {
        uint32_t inVal = 0x10000000u + i * 0x0101u;
        uint32_t expVal = (inVal ^ 0xA5A50000u) + (i * 17u + 3u);
        if (gotCompute[i] != expVal) {
            if (computeMismatches < 5) {
                printf("[FAIL] Compute mismatch[%u]: got=0x%08X expected=0x%08X\n", i, gotCompute[i], expVal);
            }
            computeMismatches++;
        }
    }
    D3D12_RANGE emptyR = { 0, 0 };
    ID3D12Resource_Unmap(outReadback, 0, &emptyR);

    /* Verify 3D RenderTarget output */
    const uint8_t *gotRt = NULL;
    D3D12_RANGE rrRt = { 0, (SIZE_T)rtTotalBytes };
    hr = ID3D12Resource_Map(rtReadback, 0, &rrRt, (void **)&gotRt);
    if (FAILED(hr)) {
        printf("[FAIL] Map RT readback failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    UINT rtMismatches = 0;
    for (UINT y = 0; y < 64; ++y) {
        const uint8_t *row = gotRt + y * rtFootprint.Footprint.RowPitch;
        for (UINT x = 0; x < 64; ++x) {
            const uint8_t *px = row + x * 4;
            if (abs((int)px[0] - 64) > 2 || abs((int)px[1] - 128) > 2 ||
                abs((int)px[2] - 191) > 2 || abs((int)px[3] - 255) > 2) {
                if (rtMismatches < 5) {
                    printf("[FAIL] 3D RT mismatch(%u,%u): got=(%u,%u,%u,%u)\n", x, y, px[0], px[1], px[2], px[3]);
                }
                rtMismatches++;
            }
        }
    }
    ID3D12Resource_Unmap(rtReadback, 0, &emptyR);

    CloseHandle(doneEvent);
    ID3D12Fence_Release(fenceDone);
    ID3D12Fence_Release(fenceC2D);
    ID3D12Fence_Release(fenceD2C);
    ID3D12DescriptorHeap_Release(rtvHeap);
    ID3D12Resource_Release(rtReadback);
    ID3D12Resource_Release(rtTex);
    ID3D12Resource_Release(outReadback);
    ID3D12Resource_Release(outBuf);
    ID3D12Resource_Release(inBuf);
    ID3D12Resource_Release(inUpload);
    ID3D12GraphicsCommandList_Release(computeList);
    ID3D12GraphicsCommandList_Release(directListRead);
    ID3D12GraphicsCommandList_Release(directListUpload);
    ID3D12CommandAllocator_Release(computeAlloc);
    ID3D12CommandAllocator_Release(directAllocRead);
    ID3D12CommandAllocator_Release(directAllocUpload);
    ID3D12CommandQueue_Release(computeQueue);
    ID3D12CommandQueue_Release(directQueue);
    ID3D12PipelineState_Release(pso);
    ID3D12RootSignature_Release(rootSig);
    ID3D12Device_Release(dev);

    if (computeMismatches == 0 && rtMismatches == 0) {
        printf("[PASS] ComputeNodeProbe: 4096 UAV compute elements + 64x64 3D RTV clear verified.\n");
        return 0;
    }
    printf("[FAIL] ComputeNodeProbe: computeMismatches=%u rtMismatches=%u\n", computeMismatches, rtMismatches);
    return 1;
}
