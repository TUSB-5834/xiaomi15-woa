/*
 * PreemptProbe.c — Standalone ARM64 D3D12 Multi-Ring (RB0..RB3) Preemption Latency & Integrity Probe.
 *
 * Tests Adreno 830 hardware multi-ring scheduling and fine-grained preemption:
 *   Case A: Heavy background Compute queue (Node 4 -> RB3) preempted mid-flight by High Direct queue (RB1)
 *   Case B: Heavy Normal Direct queue (Node 0 -> RB2) preempted mid-flight by High Direct queue (RB1)
 *   Case C (optional --realtime): Heavy Normal Direct (RB2) preempted by Global Realtime Direct queue (RB0)
 *
 * For every iteration, verifies:
 *   1. Urgent queue turnaround latency (p50/p95/max ms) vs remaining Heavy job duration.
 *   2. Exact bitwise output integrity of BOTH the preempted Heavy buffer AND the Urgent buffer.
 *   3. Live KMD telemetry delta via QCT_ESCAPE_DADA_PREEMPT_STATS (0x0000DD8C).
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

#include "../../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_abi.h"

static double g_qpc_to_ms = 0.0;

static double NowMs(void) {
    LARGE_INTEGER li;
    QueryPerformanceCounter(&li);
    return (double)li.QuadPart * g_qpc_to_ms;
}

static int CmpDouble(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da < db) ? -1 : (da > db ? 1 : 0);
}

static int QueryPreemptStats(qct_escape_dada_preempt_stats_t *out) {
    memset(out, 0, sizeof(*out));
    D3DKMT_ENUMADAPTERS2 ea;
    memset(&ea, 0, sizeof(ea));
    if (D3DKMTEnumAdapters2(&ea) < 0 || ea.NumAdapters == 0) return -1;
    D3DKMT_ADAPTERINFO *list = (D3DKMT_ADAPTERINFO *)calloc(ea.NumAdapters, sizeof(D3DKMT_ADAPTERINFO));
    if (!list) return -1;
    ea.pAdapters = list;
    if (D3DKMTEnumAdapters2(&ea) < 0) { free(list); return -1; }

    int ok = -1;
    for (ULONG i = 0; i < ea.NumAdapters; i++) {
        D3DKMT_HANDLE h = list[i].hAdapter;
        qct_escape_dada_preempt_stats_t ps;
        memset(&ps, 0, sizeof(ps));
        ps.hdr.headerSize = sizeof(qct_escape_header_t);
        ps.hdr.escapeCode = QCT_ESCAPE_DADA_PREEMPT_STATS;
        ps.hdr.status = 0xFFFFFFFFu;
        D3DKMT_ESCAPE esc;
        memset(&esc, 0, sizeof(esc));
        esc.hAdapter = h;
        esc.Type = D3DKMT_ESCAPE_DRIVERPRIVATE;
        esc.pPrivateDriverData = &ps;
        esc.PrivateDriverDataSize = sizeof(ps);
        if (D3DKMTEscape(&esc) >= 0 && ps.hdr.status == 0u) {
            *out = ps;
            ok = 0;
        }
        D3DKMT_CLOSEADAPTER ca = { h };
        D3DKMTCloseAdapter(&ca);
        if (ok == 0) break;
    }
    free(list);
    return ok;
}

static int CreateBuffer(ID3D12Device *dev, UINT64 bytes, D3D12_HEAP_TYPE heapType,
                        D3D12_RESOURCE_FLAGS flags, D3D12_RESOURCE_STATES state,
                        ID3D12Resource **outRes) {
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
        printf("[FAIL] CreateCommittedResource(heap=%d) hr=0x%08lX\n", (int)heapType, (unsigned long)hr);
        return -1;
    }
    return 0;
}

static int WaitFence(ID3D12Fence *fence, HANDLE ev, uint64_t val, DWORD timeoutMs) {
    if (ID3D12Fence_GetCompletedValue(fence) >= val) return 0;
    HRESULT hr = ID3D12Fence_SetEventOnCompletion(fence, val, ev);
    if (FAILED(hr)) return -1;
    return (WaitForSingleObject(ev, timeoutMs) == WAIT_OBJECT_0) ? 0 : -2;
}

typedef struct {
    ID3D12CommandQueue *queue;
    ID3D12CommandAllocator *alloc;
    ID3D12GraphicsCommandList *list;
    ID3D12Fence *fence;
    HANDLE ev;
    uint64_t fenceVal;
    ID3D12Resource *uavBuf;
    ID3D12Resource *rbBuf;
    UINT numElements;
} QueueRunner;

static int InitRunner(ID3D12Device *dev, D3D12_COMMAND_LIST_TYPE type, INT priority,
                      UINT numElements, QueueRunner *r) {
    memset(r, 0, sizeof(*r));
    r->numElements = numElements;

    D3D12_COMMAND_QUEUE_DESC qd;
    memset(&qd, 0, sizeof(qd));
    qd.Type = type;
    qd.Priority = priority;
    qd.Flags = D3D12_COMMAND_QUEUE_FLAG_NONE;
    qd.NodeMask = 0;

    HRESULT hr = ID3D12Device_CreateCommandQueue(dev, &qd, &IID_ID3D12CommandQueue, (void **)&r->queue);
    if (FAILED(hr)) return -1;
    hr = ID3D12Device_CreateCommandAllocator(dev, type, &IID_ID3D12CommandAllocator, (void **)&r->alloc);
    if (FAILED(hr)) return -2;
    hr = ID3D12Device_CreateCommandList(dev, 0, type, r->alloc, NULL,
                                        &IID_ID3D12GraphicsCommandList, (void **)&r->list);
    if (FAILED(hr)) return -3;
    ID3D12GraphicsCommandList_Close(r->list);
    hr = ID3D12Device_CreateFence(dev, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&r->fence);
    if (FAILED(hr)) return -4;
    r->ev = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!r->ev) return -5;

    UINT64 bytes = (UINT64)numElements * sizeof(uint32_t);
    if (CreateBuffer(dev, bytes, D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                     D3D12_RESOURCE_STATE_COMMON, &r->uavBuf) != 0) return -6;
    if (CreateBuffer(dev, bytes, D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_FLAG_NONE,
                     D3D12_RESOURCE_STATE_COPY_DEST, &r->rbBuf) != 0) return -7;
    return 0;
}

static void DestroyRunner(QueueRunner *r) {
    if (r->rbBuf) ID3D12Resource_Release(r->rbBuf);
    if (r->uavBuf) ID3D12Resource_Release(r->uavBuf);
    if (r->ev) CloseHandle(r->ev);
    if (r->fence) ID3D12Fence_Release(r->fence);
    if (r->list) ID3D12GraphicsCommandList_Release(r->list);
    if (r->alloc) ID3D12CommandAllocator_Release(r->alloc);
    if (r->queue) ID3D12CommandQueue_Release(r->queue);
    memset(r, 0, sizeof(*r));
}

static int RecordCompute(QueueRunner *r, ID3D12RootSignature *rs, ID3D12PipelineState *pso,
                         uint32_t seed, uint32_t innerIters, uint32_t numDispatches) {
    HRESULT hr = ID3D12CommandAllocator_Reset(r->alloc);
    if (FAILED(hr)) return -1;
    hr = ID3D12GraphicsCommandList_Reset(r->list, r->alloc, pso);
    if (FAILED(hr)) return -2;

    ID3D12GraphicsCommandList_SetComputeRootSignature(r->list, rs);
    ID3D12GraphicsCommandList_SetComputeRootUnorderedAccessView(
        r->list, 0, ID3D12Resource_GetGPUVirtualAddress(r->uavBuf));

    UINT groups = (r->numElements + 63u) / 64u;
    for (uint32_t d = 0; d < numDispatches; d++) {
        uint32_t c[4] = { seed, innerIters, d, numDispatches };
        ID3D12GraphicsCommandList_SetComputeRoot32BitConstants(r->list, 1, 4, c, 0);
        ID3D12GraphicsCommandList_Dispatch(r->list, groups, 1, 1);

        D3D12_RESOURCE_BARRIER uavBar;
        memset(&uavBar, 0, sizeof(uavBar));
        uavBar.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
        uavBar.UAV.pResource = r->uavBuf;
        ID3D12GraphicsCommandList_ResourceBarrier(r->list, 1, &uavBar);
    }

    D3D12_RESOURCE_BARRIER bar;
    memset(&bar, 0, sizeof(bar));
    bar.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    bar.Transition.pResource = r->uavBuf;
    bar.Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    bar.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    bar.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    ID3D12GraphicsCommandList_ResourceBarrier(r->list, 1, &bar);

    ID3D12GraphicsCommandList_CopyBufferRegion(
        r->list, r->rbBuf, 0, r->uavBuf, 0, (UINT64)r->numElements * sizeof(uint32_t));

    bar.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    bar.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    ID3D12GraphicsCommandList_ResourceBarrier(r->list, 1, &bar);

    hr = ID3D12GraphicsCommandList_Close(r->list);
    return FAILED(hr) ? -3 : 0;
}

static uint32_t ExpectedValue(uint32_t idx, uint32_t seed, uint32_t innerIters, uint32_t lastDispatch) {
    uint32_t x = seed ^ (idx * 2654435761u) ^ (lastDispatch * 0x9E3779B9u);
    for (uint32_t k = 0; k < innerIters; k++) {
        x = (x * 1664525u) + 1013904223u;
    }
    return x;
}

static int VerifyReadback(QueueRunner *r, uint32_t seed, uint32_t innerIters, uint32_t numDispatches) {
    D3D12_RANGE range = { 0, (SIZE_T)r->numElements * sizeof(uint32_t) };
    void *ptr = NULL;
    HRESULT hr = ID3D12Resource_Map(r->rbBuf, 0, &range, &ptr);
    if (FAILED(hr) || !ptr) return -1;
    const uint32_t *data = (const uint32_t *)ptr;
    uint32_t lastD = numDispatches - 1u;
    int mismatches = 0;
    for (UINT i = 0; i < r->numElements; i += (r->numElements > 256u ? r->numElements / 256u : 1u)) {
        uint32_t exp = ExpectedValue(i, seed, innerIters, lastD);
        if (data[i] != exp) {
            if (mismatches < 4) {
                printf("  [MISMATCH] idx=%u got=0x%08X exp=0x%08X\n", i, data[i], exp);
            }
            mismatches++;
        }
    }
    D3D12_RANGE empty = { 0, 0 };
    ID3D12Resource_Unmap(r->rbBuf, 0, &empty);
    return mismatches;
}

static int RunPreemptCase(const char *label, QueueRunner *heavy, QueueRunner *urgent,
                          ID3D12RootSignature *rs, ID3D12PipelineState *pso,
                          uint32_t heavyIters, uint32_t heavyDispatches, int trials) {
    printf("\n--- Case: %s ---\n", label);

    /* Calibrate solo heavy and solo urgent */
    if (RecordCompute(heavy, rs, pso, 0x1001u, heavyIters, heavyDispatches) != 0) return -1;
    if (RecordCompute(urgent, rs, pso, 0x2001u, 16u, 1u) != 0) return -1;

    ID3D12CommandList *hl = (ID3D12CommandList *)heavy->list;
    ID3D12CommandList *ul = (ID3D12CommandList *)urgent->list;

    double t0 = NowMs();
    ID3D12CommandQueue_ExecuteCommandLists(heavy->queue, 1, &hl);
    heavy->fenceVal++;
    ID3D12CommandQueue_Signal(heavy->queue, heavy->fence, heavy->fenceVal);
    if (WaitFence(heavy->fence, heavy->ev, heavy->fenceVal, 15000) != 0) {
        printf("[FAIL] Solo heavy wait timed out!\n");
        return -1;
    }
    double soloHeavyMs = NowMs() - t0;
    if (VerifyReadback(heavy, 0x1001u, heavyIters, heavyDispatches) != 0) {
        printf("[FAIL] Solo heavy readback mismatch!\n");
        return -1;
    }

    t0 = NowMs();
    ID3D12CommandQueue_ExecuteCommandLists(urgent->queue, 1, &ul);
    urgent->fenceVal++;
    ID3D12CommandQueue_Signal(urgent->queue, urgent->fence, urgent->fenceVal);
    if (WaitFence(urgent->fence, urgent->ev, urgent->fenceVal, 15000) != 0) {
        printf("[FAIL] Solo urgent wait timed out!\n");
        return -1;
    }
    double soloUrgentMs = NowMs() - t0;
    if (VerifyReadback(urgent, 0x2001u, 16u, 1u) != 0) {
        printf("[FAIL] Solo urgent readback mismatch!\n");
        return -1;
    }

    printf("  Solo Heavy : %.2f ms (dispatches=%u, innerIters=%u)\n", soloHeavyMs, heavyDispatches, heavyIters);
    printf("  Solo Urgent: %.3f ms\n", soloUrgentMs);

    double *urgentLat = (double *)calloc((size_t)trials, sizeof(double));
    double *heavyRem = (double *)calloc((size_t)trials, sizeof(double));
    int preemptedCount = 0;

    for (int t = 0; t < trials; t++) {
        uint32_t hSeed = 0x3000u + (uint32_t)t;
        uint32_t uSeed = 0x7000u + (uint32_t)t;
        if (RecordCompute(heavy, rs, pso, hSeed, heavyIters, heavyDispatches) != 0 ||
            RecordCompute(urgent, rs, pso, uSeed, 16u, 1u) != 0) {
            free(urgentLat); free(heavyRem);
            return -1;
        }

        /* Launch heavy background job */
        ID3D12CommandQueue_ExecuteCommandLists(heavy->queue, 1, &hl);
        heavy->fenceVal++;
        ID3D12CommandQueue_Signal(heavy->queue, heavy->fence, heavy->fenceVal);

        /* Wait 5 ms so heavy job is actively executing mid-batch on the GPU */
        Sleep(5);

        /* Launch urgent job and time its turnaround while heavy is in flight */
        double tu0 = NowMs();
        ID3D12CommandQueue_ExecuteCommandLists(urgent->queue, 1, &ul);
        urgent->fenceVal++;
        ID3D12CommandQueue_Signal(urgent->queue, urgent->fence, urgent->fenceVal);
        if (WaitFence(urgent->fence, urgent->ev, urgent->fenceVal, 15000) != 0) {
            printf("[FAIL] Trial %d urgent wait timed out!\n", t);
            free(urgentLat); free(heavyRem);
            return -1;
        }
        double tu1 = NowMs();
        int heavyAlreadyDone = (ID3D12Fence_GetCompletedValue(heavy->fence) >= heavy->fenceVal);

        if (WaitFence(heavy->fence, heavy->ev, heavy->fenceVal, 15000) != 0) {
            printf("[FAIL] Trial %d heavy wait timed out!\n", t);
            free(urgentLat); free(heavyRem);
            return -1;
        }
        double th1 = NowMs();

        urgentLat[t] = tu1 - tu0;
        heavyRem[t] = th1 - tu0;
        if (!heavyAlreadyDone && (tu1 < th1)) preemptedCount++;

        int hm = VerifyReadback(heavy, hSeed, heavyIters, heavyDispatches);
        int um = VerifyReadback(urgent, uSeed, 16u, 1u);
        if (hm != 0 || um != 0) {
            printf("[FAIL] Trial %d data corruption! heavyMismatch=%d urgentMismatch=%d\n", t, hm, um);
            free(urgentLat); free(heavyRem);
            return -1;
        }
    }

    qsort(urgentLat, (size_t)trials, sizeof(double), CmpDouble);
    qsort(heavyRem, (size_t)trials, sizeof(double), CmpDouble);
    double uP50 = urgentLat[trials / 2];
    double uP95 = urgentLat[(trials * 95) / 100];
    double uMax = urgentLat[trials - 1];
    double hP50 = heavyRem[trials / 2];

    printf("  Concurrent (%d trials): Urgent p50=%.3f ms p95=%.3f ms max=%.3f ms | HeavyRemaining p50=%.2f ms | Preempted=%d/%d | DataIntegrity=PASS\n",
           trials, uP50, uP95, uMax, hP50, preemptedCount, trials);

    free(urgentLat);
    free(heavyRem);
    return 0;
}

int main(int argc, char **argv) {
    int trials = 15;
    uint32_t heavyIters = 1200u;
    uint32_t heavyDispatches = 32u;
    int tryRealtime = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--trials") == 0 && i + 1 < argc) trials = atoi(argv[++i]);
        else if (strcmp(argv[i], "--iters") == 0 && i + 1 < argc) heavyIters = (uint32_t)atoi(argv[++i]);
        else if (strcmp(argv[i], "--dispatches") == 0 && i + 1 < argc) heavyDispatches = (uint32_t)atoi(argv[++i]);
        else if (strcmp(argv[i], "--realtime") == 0) tryRealtime = 1;
    }

    LARGE_INTEGER freq;
    QueryPerformanceFrequency(&freq);
    g_qpc_to_ms = 1000.0 / (double)freq.QuadPart;

    printf("=== PreemptProbe (Adreno 830 Multi-Ring RB0..RB3 Preemption Latency & Integrity) ===\n");

    qct_escape_dada_preempt_stats_t before, after;
    int hasStats = (QueryPreemptStats(&before) == 0);
    if (hasStats) {
        printf("KMD PreemptStats BEFORE: multiRing=%u nrRings=%u level=%u curRing=%u gfxGran=%u cmpGran=%u\n",
               before.enableMultiRing, before.nrRings, before.preemptLevel, before.curRing,
               before.gfxPreemptGranularity, before.computePreemptGranularity);
        printf("  rings sub=[%llu,%llu,%llu,%llu] trig=%llu done=%llu fault=%llu timeout=%llu maxUs=%llu\n",
               (unsigned long long)before.ringSubmitCount[0],
               (unsigned long long)before.ringSubmitCount[1],
               (unsigned long long)before.ringSubmitCount[2],
               (unsigned long long)before.ringSubmitCount[3],
               (unsigned long long)before.preemptTriggerCount,
               (unsigned long long)before.preemptCompleteCount,
               (unsigned long long)before.preemptFaultCount,
               (unsigned long long)before.preemptTimeoutCount,
               (unsigned long long)before.preemptMaxUs);
    } else {
        printf("[WARN] QCT_ESCAPE_DADA_PREEMPT_STATS unavailable\n");
    }

    HMODULE hComp = LoadLibraryW(L"d3dcompiler_47.dll");
    if (!hComp) { printf("[FAIL] d3dcompiler_47.dll not found\n"); return 1; }
    pD3DCompile fnCompile = (pD3DCompile)(void *)GetProcAddress(hComp, "D3DCompile");
    if (!fnCompile) { printf("[FAIL] D3DCompile not found\n"); return 1; }

    IDXGIFactory4 *factory = NULL;
    if (FAILED(CreateDXGIFactory1(&IID_IDXGIFactory4, (void **)&factory))) return 1;
    IDXGIAdapter1 *adapter = NULL;
    for (UINT i = 0;; i++) {
        IDXGIAdapter1 *cand = NULL;
        if (IDXGIFactory4_EnumAdapters1(factory, i, &cand) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(cand, &desc))) {
            if ((desc.VendorId == 0x4D4F4351u || desc.VendorId == 0x5143u) &&
                !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) {
                adapter = cand;
                printf("Adapter: \"%ls\"\n", desc.Description);
                break;
            }
        }
        IDXGIAdapter1_Release(cand);
    }
    IDXGIFactory4_Release(factory);
    if (!adapter) { printf("[FAIL] Qualcomm DXGI adapter not found\n"); return 1; }

    ID3D12Device *dev = NULL;
    HRESULT hr = D3D12CreateDevice((IUnknown *)adapter, D3D_FEATURE_LEVEL_12_0,
                                   &IID_ID3D12Device, (void **)&dev);
    IDXGIAdapter1_Release(adapter);
    if (FAILED(hr)) { printf("[FAIL] D3D12CreateDevice hr=0x%08lX\n", (unsigned long)hr); return 1; }

    static const char csSrc[] =
        "RWStructuredBuffer<uint> g_out : register(u0);\n"
        "cbuffer Params : register(b0) { uint seed; uint iters; uint dispIdx; uint totalDisp; };\n"
        "[numthreads(64, 1, 1)]\n"
        "void CSMain(uint3 tid : SV_DispatchThreadID) {\n"
        "    uint i = tid.x;\n"
        "    uint x = seed ^ (i * 2654435761u) ^ (dispIdx * 0x9E3779B9u);\n"
        "    [loop]\n"
        "    for (uint k = 0u; k < iters; k++) {\n"
        "        x = (x * 1664525u) + 1013904223u;\n"
        "    }\n"
        "    g_out[i] = x;\n"
        "}\n";

    ID3DBlob *csBlob = NULL, *errBlob = NULL;
    hr = fnCompile(csSrc, sizeof(csSrc) - 1, "PreemptProbe.hlsl", NULL, NULL,
                   "CSMain", "cs_5_0", D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &csBlob, &errBlob);
    if (FAILED(hr)) {
        printf("[FAIL] D3DCompile hr=0x%08lX: %s\n", (unsigned long)hr,
               errBlob ? (const char *)ID3D10Blob_GetBufferPointer(errBlob) : "");
        return 1;
    }
    if (errBlob) ID3D10Blob_Release(errBlob);

    D3D12_ROOT_PARAMETER params[2];
    memset(params, 0, sizeof(params));
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    params[0].Descriptor.ShaderRegister = 0;
    params[0].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[1].Constants.ShaderRegister = 0;
    params[1].Constants.Num32BitValues = 4;
    params[1].ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;

    D3D12_ROOT_SIGNATURE_DESC rsDesc;
    memset(&rsDesc, 0, sizeof(rsDesc));
    rsDesc.NumParameters = 2;
    rsDesc.pParameters = params;

    ID3DBlob *sigBlob = NULL;
    hr = D3D12SerializeRootSignature(&rsDesc, D3D_ROOT_SIGNATURE_VERSION_1, &sigBlob, &errBlob);
    if (FAILED(hr)) return 1;
    ID3D12RootSignature *rs = NULL;
    hr = ID3D12Device_CreateRootSignature(dev, 0, ID3D10Blob_GetBufferPointer(sigBlob),
                                          ID3D10Blob_GetBufferSize(sigBlob),
                                          &IID_ID3D12RootSignature, (void **)&rs);
    ID3D10Blob_Release(sigBlob);
    if (FAILED(hr)) return 1;

    D3D12_COMPUTE_PIPELINE_STATE_DESC psoDesc;
    memset(&psoDesc, 0, sizeof(psoDesc));
    psoDesc.pRootSignature = rs;
    psoDesc.CS.pShaderBytecode = ID3D10Blob_GetBufferPointer(csBlob);
    psoDesc.CS.BytecodeLength = ID3D10Blob_GetBufferSize(csBlob);

    ID3D12PipelineState *pso = NULL;
    hr = ID3D12Device_CreateComputePipelineState(dev, &psoDesc, &IID_ID3D12PipelineState, (void **)&pso);
    ID3D10Blob_Release(csBlob);
    if (FAILED(hr)) { printf("[FAIL] CreateComputePipelineState hr=0x%08lX\n", (unsigned long)hr); return 1; }

    QueueRunner qCompute, qDirectNorm, qDirectHigh, qDirectRt;
    int rc = 0;
    if (InitRunner(dev, D3D12_COMMAND_LIST_TYPE_COMPUTE, D3D12_COMMAND_QUEUE_PRIORITY_NORMAL, 65536u, &qCompute) != 0 ||
        InitRunner(dev, D3D12_COMMAND_LIST_TYPE_DIRECT, D3D12_COMMAND_QUEUE_PRIORITY_NORMAL, 65536u, &qDirectNorm) != 0 ||
        InitRunner(dev, D3D12_COMMAND_LIST_TYPE_DIRECT, D3D12_COMMAND_QUEUE_PRIORITY_HIGH, 4096u, &qDirectHigh) != 0) {
        printf("[FAIL] QueueRunner initialization failed\n");
        return 1;
    }

    if (RunPreemptCase("COMPUTE(RB3) preempted by DIRECT_HIGH(RB1)",
                       &qCompute, &qDirectHigh, rs, pso, heavyIters, heavyDispatches, trials) != 0) {
        rc = 1;
    }
    if (rc == 0 && RunPreemptCase("DIRECT_NORMAL(RB2) preempted by DIRECT_HIGH(RB1)",
                                  &qDirectNorm, &qDirectHigh, rs, pso, heavyIters, heavyDispatches, trials) != 0) {
        rc = 1;
    }

    if (rc == 0 && tryRealtime) {
        if (InitRunner(dev, D3D12_COMMAND_LIST_TYPE_DIRECT, D3D12_COMMAND_QUEUE_PRIORITY_GLOBAL_REALTIME,
                       4096u, &qDirectRt) == 0) {
            if (RunPreemptCase("DIRECT_NORMAL(RB2) preempted by GLOBAL_REALTIME(RB0)",
                               &qDirectNorm, &qDirectRt, rs, pso, heavyIters, heavyDispatches, trials) != 0) {
                rc = 1;
            }
            DestroyRunner(&qDirectRt);
        } else {
            printf("\n[INFO] GLOBAL_REALTIME queue requires SeIncreaseBasePriorityPrivilege; skipped.\n");
        }
    }

    DestroyRunner(&qDirectHigh);
    DestroyRunner(&qDirectNorm);
    DestroyRunner(&qCompute);
    ID3D12PipelineState_Release(pso);
    ID3D12RootSignature_Release(rs);
    ID3D12Device_Release(dev);

    if (hasStats && QueryPreemptStats(&after) == 0) {
        uint64_t dTrig = after.preemptTriggerCount - before.preemptTriggerCount;
        uint64_t dDone = after.preemptCompleteCount - before.preemptCompleteCount;
        uint64_t dFault = after.preemptFaultCount - before.preemptFaultCount;
        uint64_t dTo = after.preemptTimeoutCount - before.preemptTimeoutCount;
        uint64_t dUs = after.preemptTotalUs - before.preemptTotalUs;
        printf("\nKMD PreemptStats DELTA: trig=+%llu done=+%llu fault=+%llu timeout=+%llu avgPreemptUs=%llu maxUs=%llu\n",
               (unsigned long long)dTrig, (unsigned long long)dDone,
               (unsigned long long)dFault, (unsigned long long)dTo,
               (unsigned long long)(dDone ? (dUs / dDone) : 0ULL),
               (unsigned long long)after.preemptMaxUs);
        printf("  rings sub DELTA=[+%llu, +%llu, +%llu, +%llu]\n",
               (unsigned long long)(after.ringSubmitCount[0] - before.ringSubmitCount[0]),
               (unsigned long long)(after.ringSubmitCount[1] - before.ringSubmitCount[1]),
               (unsigned long long)(after.ringSubmitCount[2] - before.ringSubmitCount[2]),
               (unsigned long long)(after.ringSubmitCount[3] - before.ringSubmitCount[3]));
        if (dFault > 0 || dTo > 0) {
            printf("[FAIL] Preemption faults/timeouts detected!\n");
            rc = 1;
        }
    }

    printf("\n=== PreemptProbe: %s ===\n", rc == 0 ? "PASS" : "FAIL");
    return rc;
}
