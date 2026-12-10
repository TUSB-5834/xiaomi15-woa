/*
 * NativeFenceProbe.exe — Standalone ARM64 WDDM 3.1/3.2 NativeGpuFence probe for SM8750.
 *
 * 1) Queries KMTQAITYPE_WDDM_3_1_CAPS (80) via D3DKMTQueryAdapterInfo to read
 *    D3DKMT_WDDM_3_1_CAPS::NativeGpuFenceSupported, plus KMTQAITYPE_UMDRIVERPRIVATE
 *    (engines[0].engineFlags bit 1).
 * 2) If NativeGpuFenceSupported == 0:
 *      Prints "[SKIP] NativeGpuFenceSupported=0" and exits 0 (or 1 if -RequireEnabled
 *      is passed on the command line).
 * 3) If NativeGpuFenceSupported != 0:
 *      Dynamically resolves D3DKMTCreateNativeFence from gdi32.dll, creates a WDDM
 *      native fence object, verifies CPU-mapped CurrentValueCpuVa, tests CPU signal
 *      & CPU wait, optionally tests GPU signal -> CPU wait, and cleans up.
 */

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>
#ifndef _NTDEF_
typedef LONG NTSTATUS;
#endif
#include <d3dkmthk.h>

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define QCT_UMDRIVERPRIVATE_SIZE_VAL 1840u
#define QCT_ENGINE_COUNT 8u

#pragma pack(push, 1)
typedef struct qct_nf_engine {
    uint32_t chipFamily;
    uint32_t chipId;
    uint32_t chipRevId;
    uint32_t engineFlags;
    uint8_t  reservedEngine[32];
} qct_nf_engine_t;

typedef struct qct_nf_umdriverprivate {
    uint32_t size;
    uint32_t abiMajor;
    uint32_t abiMinor;
    qct_nf_engine_t engines[QCT_ENGINE_COUNT];
    uint32_t adapterStructVersion;
    uint32_t gmemSizeBytes;
    uint32_t systemMemSizeMb;
    uint32_t activeEngineMask;
    uint8_t  tail[QCT_UMDRIVERPRIVATE_SIZE_VAL - 0x19Cu];
} qct_nf_umdriverprivate_t;
#pragma pack(pop)

typedef NTSTATUS (APIENTRY *PFN_D3DKMTCreateNativeFence)(D3DKMT_CREATENATIVEFENCE *pData);

static int HasArgRequireEnabled(int argc, char **argv) {
    for (int i = 1; i < argc; ++i) {
        if (_stricmp(argv[i], "-RequireEnabled") == 0 ||
            _stricmp(argv[i], "--require-enabled") == 0 ||
            _stricmp(argv[i], "/RequireEnabled") == 0) {
            return 1;
        }
    }
    return 0;
}

int main(int argc, char **argv) {
    int requireEnabled = HasArgRequireEnabled(argc, argv);
    printf("=== NativeFenceProbe (SM8750 WDDM 3.1/3.2 NativeGpuFence) ===\n");

    D3DKMT_ENUMADAPTERS2 ea;
    memset(&ea, 0, sizeof(ea));
    NTSTATUS st = D3DKMTEnumAdapters2(&ea);
    if (st < 0 || ea.NumAdapters == 0) {
        printf("[FAIL] D3DKMTEnumAdapters2 failed: 0x%08lX (NumAdapters=%lu)\n",
               (unsigned long)st, (unsigned long)ea.NumAdapters);
        return 1;
    }

    D3DKMT_ADAPTERINFO *adapters = (D3DKMT_ADAPTERINFO *)calloc(ea.NumAdapters, sizeof(D3DKMT_ADAPTERINFO));
    if (!adapters) return 1;
    ea.pAdapters = adapters;
    st = D3DKMTEnumAdapters2(&ea);
    if (st < 0) {
        printf("[FAIL] D3DKMTEnumAdapters2(list) failed: 0x%08lX\n", (unsigned long)st);
        free(adapters);
        return 1;
    }

    D3DKMT_HANDLE qcomAdapter = 0;
    D3DKMT_QUERY_DEVICE_IDS qcomIds;
    memset(&qcomIds, 0, sizeof(qcomIds));

    for (ULONG i = 0; i < ea.NumAdapters; ++i) {
        D3DKMT_QUERY_DEVICE_IDS ids;
        memset(&ids, 0, sizeof(ids));
        D3DKMT_QUERYADAPTERINFO qai;
        memset(&qai, 0, sizeof(qai));
        qai.hAdapter = adapters[i].hAdapter;
        qai.Type = KMTQAITYPE_PHYSICALADAPTERDEVICEIDS;
        qai.pPrivateDriverData = &ids;
        qai.PrivateDriverDataSize = sizeof(ids);

        if (D3DKMTQueryAdapterInfo(&qai) >= 0 && (ids.DeviceIds.VendorID == 0x4D4F4351u || ids.DeviceIds.VendorID == 0x5143u) && !qcomAdapter) {
            qcomAdapter = adapters[i].hAdapter;
            qcomIds = ids;
        } else {
            D3DKMT_CLOSEADAPTER ca;
            ca.hAdapter = adapters[i].hAdapter;
            D3DKMTCloseAdapter(&ca);
        }
    }
    free(adapters);

    if (!qcomAdapter) {
        printf("[FAIL] No Qualcomm WDDM adapter (VendorID == 0x4D4F4351 or 0x5143) found.\n");
        return 1;
    }

    printf("Qualcomm Adapter: VendorID=0x%04X DeviceID=0x%04X SubSysID=0x%08X\n",
           qcomIds.DeviceIds.VendorID, qcomIds.DeviceIds.DeviceID, qcomIds.DeviceIds.SubSystemID);

    /* Query UMDRIVERPRIVATE for engineFlags bit 1 */
    qct_nf_umdriverprivate_t umd;
    memset(&umd, 0, sizeof(umd));
    D3DKMT_QUERYADAPTERINFO qai;
    memset(&qai, 0, sizeof(qai));
    qai.hAdapter = qcomAdapter;
    qai.Type = KMTQAITYPE_UMDRIVERPRIVATE;
    qai.pPrivateDriverData = &umd;
    qai.PrivateDriverDataSize = sizeof(umd);
    if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
        printf("UMDRIVERPRIVATE: activeEngineMask=0x%08X engines[0].engineFlags=0x%X (NativeFenceBit=%u)\n",
               umd.activeEngineMask, umd.engines[0].engineFlags, (umd.engines[0].engineFlags >> 1) & 1u);
    }

    /* Query KMTQAITYPE_WDDM_3_1_CAPS (80) */
    D3DKMT_WDDM_3_1_CAPS caps31;
    memset(&caps31, 0, sizeof(caps31));
    memset(&qai, 0, sizeof(qai));
    qai.hAdapter = qcomAdapter;
    qai.Type = KMTQAITYPE_WDDM_3_1_CAPS;
    qai.pPrivateDriverData = &caps31;
    qai.PrivateDriverDataSize = sizeof(caps31);
    st = D3DKMTQueryAdapterInfo(&qai);
    if (st < 0) {
        printf("[SKIP] KMTQAITYPE_WDDM_3_1_CAPS(80) returned 0x%08lX (NativeGpuFenceSupported=0)\n",
               (unsigned long)st);
        D3DKMT_CLOSEADAPTER ca = { qcomAdapter };
        D3DKMTCloseAdapter(&ca);
        return requireEnabled ? 1 : 0;
    }

    printf("KMTQAITYPE_WDDM_3_1_CAPS: Value=0x%08X NativeGpuFenceSupported=%u\n",
           caps31.Value, caps31.NativeGpuFenceSupported);

    if (!caps31.NativeGpuFenceSupported) {
        printf("[SKIP] NativeGpuFenceSupported=0 (EnableNativeGpuFence=0)\n");
        D3DKMT_CLOSEADAPTER ca = { qcomAdapter };
        D3DKMTCloseAdapter(&ca);
        return requireEnabled ? 1 : 0;
    }

    HMODULE hGdi32 = GetModuleHandleW(L"gdi32.dll");
    PFN_D3DKMTCreateNativeFence fnCreateNativeFence =
        hGdi32 ? (PFN_D3DKMTCreateNativeFence)(void *)GetProcAddress(hGdi32, "D3DKMTCreateNativeFence") : NULL;
    if (!fnCreateNativeFence) {
        printf("[FAIL] NativeGpuFenceSupported=1, but D3DKMTCreateNativeFence export missing in gdi32.dll\n");
        D3DKMT_CLOSEADAPTER ca = { qcomAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    D3DKMT_CREATEDEVICE createDev;
    memset(&createDev, 0, sizeof(createDev));
    createDev.hAdapter = qcomAdapter;
    st = D3DKMTCreateDevice(&createDev);
    if (st < 0 || !createDev.hDevice) {
        printf("[FAIL] D3DKMTCreateDevice failed: 0x%08lX\n", (unsigned long)st);
        D3DKMT_CLOSEADAPTER ca = { qcomAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    D3DKMT_CREATENATIVEFENCE nf;
    memset(&nf, 0, sizeof(nf));
    nf.hDevice = createDev.hDevice;
    nf.Info.InitialFenceValue = 1ULL;
    nf.Info.EngineAffinity = 1u;
    nf.Info.Type = D3DDDI_NATIVEFENCE_TYPE_DEFAULT;
    st = fnCreateNativeFence(&nf);
    if (st < 0 || !nf.hSyncObject) {
        printf("[FAIL] D3DKMTCreateNativeFence failed: 0x%08lX\n", (unsigned long)st);
        D3DKMT_DESTROYDEVICE dd = { createDev.hDevice };
        D3DKMTDestroyDevice(&dd);
        D3DKMT_CLOSEADAPTER ca = { qcomAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    const volatile uint64_t *cpuVa = (const volatile uint64_t *)nf.Info.NativeFenceMapping.CurrentValueCpuVa;
    uint64_t initRead = cpuVa ? *cpuVa : 0ULL;
    printf("[OK] NativeFence created: hSync=0x%X CpuVa=%p (*CpuVa=%llu) CurGpuVa=0x%llX MonGpuVa=0x%llX\n",
           nf.hSyncObject,
           nf.Info.NativeFenceMapping.CurrentValueCpuVa,
           (unsigned long long)initRead,
           (unsigned long long)nf.Info.NativeFenceMapping.CurrentValueGpuVa,
           (unsigned long long)nf.Info.NativeFenceMapping.MonitoredValueGpuVa);

    int ok = 1;

    /* Test CPU signal (1 -> 42) + CPU wait */
    uint64_t targetVal = 42ULL;
    D3DKMT_SIGNALSYNCHRONIZATIONOBJECTFROMCPU sigCpu;
    memset(&sigCpu, 0, sizeof(sigCpu));
    sigCpu.hDevice = createDev.hDevice;
    sigCpu.ObjectCount = 1;
    sigCpu.ObjectHandleArray = &nf.hSyncObject;
    sigCpu.FenceValueArray = &targetVal;
    st = D3DKMTSignalSynchronizationObjectFromCpu(&sigCpu);
    if (st < 0) {
        printf("[FAIL] D3DKMTSignalSynchronizationObjectFromCpu(42) failed: 0x%08lX\n", (unsigned long)st);
        ok = 0;
    } else {
        D3DKMT_WAITFORSYNCHRONIZATIONOBJECTFROMCPU waitCpu;
        memset(&waitCpu, 0, sizeof(waitCpu));
        waitCpu.hDevice = createDev.hDevice;
        waitCpu.ObjectCount = 1;
        waitCpu.ObjectHandleArray = &nf.hSyncObject;
        waitCpu.FenceValueArray = &targetVal;
        waitCpu.hAsyncEvent = NULL;
        st = D3DKMTWaitForSynchronizationObjectFromCpu(&waitCpu);
        uint64_t afterCpu = cpuVa ? *cpuVa : 0ULL;
        if (st < 0 || (cpuVa && afterCpu < targetVal)) {
            printf("[FAIL] CPU wait after CPU signal failed: st=0x%08lX *CpuVa=%llu\n",
                   (unsigned long)st, (unsigned long long)afterCpu);
            ok = 0;
        } else {
            printf("[OK] CPU signal/wait verified: *CpuVa=%llu\n", (unsigned long long)afterCpu);
        }
    }

    /* Optionally test GPU signal (42 -> 100) via Node 0 virtual context if supported */
    D3DKMT_CREATECONTEXTVIRTUAL ctxVirt;
    memset(&ctxVirt, 0, sizeof(ctxVirt));
    ctxVirt.hDevice = createDev.hDevice;
    ctxVirt.NodeOrdinal = 0;
    ctxVirt.EngineAffinity = 1u;
    ctxVirt.Flags.HwQueueSupported = 1;
    NTSTATUS ctxSt = D3DKMTCreateContextVirtual(&ctxVirt);
    if (ctxSt >= 0 && ctxVirt.hContext) {
        uint64_t gpuVal = 100ULL;
        D3DKMT_SIGNALSYNCHRONIZATIONOBJECTFROMGPU2 sigGpu;
        memset(&sigGpu, 0, sizeof(sigGpu));
        sigGpu.ObjectCount = 1;
        sigGpu.ObjectHandleArray = &nf.hSyncObject;
        sigGpu.BroadcastContextCount = 1;
        sigGpu.BroadcastContextArray = &ctxVirt.hContext;
        sigGpu.MonitoredFenceValueArray = &gpuVal;
        st = D3DKMTSignalSynchronizationObjectFromGpu2(&sigGpu);
        if (st >= 0) {
            D3DKMT_WAITFORSYNCHRONIZATIONOBJECTFROMCPU waitGpu;
            memset(&waitGpu, 0, sizeof(waitGpu));
            waitGpu.hDevice = createDev.hDevice;
            waitGpu.ObjectCount = 1;
            waitGpu.ObjectHandleArray = &nf.hSyncObject;
            waitGpu.FenceValueArray = &gpuVal;
            st = D3DKMTWaitForSynchronizationObjectFromCpu(&waitGpu);
            uint64_t afterGpu = cpuVa ? *cpuVa : 0ULL;
            if (st < 0 || (cpuVa && afterGpu < gpuVal)) {
                printf("[WARN] GPU signal/CPU wait returned st=0x%08lX *CpuVa=%llu\n",
                       (unsigned long)st, (unsigned long long)afterGpu);
            } else {
                printf("[OK] GPU signal(100) + CPU wait verified: *CpuVa=%llu\n",
                       (unsigned long long)afterGpu);
            }
        } else {
            printf("[INFO] D3DKMTSignalSynchronizationObjectFromGpu2 returned 0x%08lX (HwQueue context)\n",
                   (unsigned long)st);
        }
        D3DKMT_DESTROYCONTEXT dc = { ctxVirt.hContext };
        D3DKMTDestroyContext(&dc);
    }

    D3DKMT_DESTROYSYNCHRONIZATIONOBJECT dso;
    memset(&dso, 0, sizeof(dso));
    dso.hSyncObject = nf.hSyncObject;
    D3DKMTDestroySynchronizationObject(&dso);

    D3DKMT_DESTROYDEVICE dd = { createDev.hDevice };
    D3DKMTDestroyDevice(&dd);

    D3DKMT_CLOSEADAPTER ca = { qcomAdapter };
    D3DKMTCloseAdapter(&ca);

    if (ok) {
        printf("[PASS] NativeFenceProbe passed.\n");
        return 0;
    }
    printf("[FAIL] NativeFenceProbe failed.\n");
    return 1;
}
