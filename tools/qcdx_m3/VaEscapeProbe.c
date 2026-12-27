/*
 * VaEscapeProbe.exe — Standalone ARM64 live verification probe for qcdxkm8750.sys 32.0.8750.227+.
 *
 * Exercises end-to-end on the live Xiaomi 15 WDDM adapter:
 *  1) QCT_ESCAPE_GET_SUPPORTED_ESC (0x00000008) for 0x0000000C & 0x20000002
 *  2) QCT_ESCAPE_DISPLIB_2 (0x20000002 CHECKPRESENTDURATION): exact 60/24/120Hz, 50Hz bracket, invalid reject
 *  3) QCT_ESCAPE_PRESENTINFO2 (0x0000000C): valid 1252B packet + invalid numLayers>10 reject
 *  4) D3DKMTReserveGpuVirtualAddress + D3DKMTUpdateGpuVirtualAddress(UNMAP Zero=1 -> ZeroInPte, COPY -> CopyPageTableEntries)
 *  5) D3DKMTCreateContextVirtual + D3DKMTSetContextSchedulingPriority (-> NotifyContextPriorityChange)
 *  6) QCT_ESCAPE_DADA_SCHED_STATS (+48B extended counters) before/after delta check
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

#include "qcdx_abi.h"

typedef struct {
    qct_escape_dada_sched_stats_t base;
    uint32_t ext[12];
} sched_stats_ext_t;

static int query_sched_stats(D3DKMT_HANDLE hAdapter, sched_stats_ext_t *out) {
    memset(out, 0, sizeof(*out));
    out->base.hdr.headerSize = sizeof(qct_escape_header_t);
    out->base.hdr.escapeCode = QCT_ESCAPE_DADA_SCHED_STATS;
    out->base.hdr.status = 0xFFFFFFFFu;
    D3DKMT_ESCAPE esc;
    memset(&esc, 0, sizeof(esc));
    esc.hAdapter = hAdapter;
    esc.Type = D3DKMT_ESCAPE_DRIVERPRIVATE;
    esc.pPrivateDriverData = out;
    esc.PrivateDriverDataSize = sizeof(*out);
    NTSTATUS st = D3DKMTEscape(&esc);
    return (st >= 0 && out->base.hdr.status == 0u) ? 1 : 0;
}

static int run_escape(D3DKMT_HANDLE hAdapter, void *buf, uint32_t size, NTSTATUS *stOut) {
    D3DKMT_ESCAPE esc;
    memset(&esc, 0, sizeof(esc));
    esc.hAdapter = hAdapter;
    esc.Type = D3DKMT_ESCAPE_DRIVERPRIVATE;
    esc.pPrivateDriverData = buf;
    esc.PrivateDriverDataSize = size;
    NTSTATUS st = D3DKMTEscape(&esc);
    if (stOut) *stOut = st;
    return (st >= 0);
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    int fails = 0;
    printf("=== VaEscapeProbe (qcdxkm8750 32.0.8750.227+ live verification) ===\n");

    D3DKMT_ENUMADAPTERS2 ea;
    memset(&ea, 0, sizeof(ea));
    NTSTATUS st = D3DKMTEnumAdapters2(&ea);
    if (st < 0 || ea.NumAdapters == 0) {
        printf("[FAIL] D3DKMTEnumAdapters2 rc=0x%08lX count=%lu\n", (unsigned long)st, (unsigned long)ea.NumAdapters);
        return 1;
    }
    D3DKMT_ADAPTERINFO *adapters = (D3DKMT_ADAPTERINFO *)calloc(ea.NumAdapters, sizeof(D3DKMT_ADAPTERINFO));
    if (!adapters) return 1;
    ea.pAdapters = adapters;
    st = D3DKMTEnumAdapters2(&ea);
    if (st < 0) {
        printf("[FAIL] D3DKMTEnumAdapters2(fill) rc=0x%08lX\n", (unsigned long)st);
        free(adapters);
        return 1;
    }

    D3DKMT_HANDLE hAdapter = 0;
    sched_stats_ext_t before, after;
    for (UINT i = 0; i < ea.NumAdapters; i++) {
        if (query_sched_stats(adapters[i].hAdapter, &before)) {
            hAdapter = adapters[i].hAdapter;
            printf("[INFO] Found qcdxkm8750 adapter[%u] h=0x%08X\n", i, (unsigned)hAdapter);
            break;
        }
    }
    if (!hAdapter) {
        printf("[FAIL] No active qcdxkm8750 adapter found\n");
        free(adapters);
        return 1;
    }

    printf("[BEFORE] updPt=%u copyPt=%u copyEnt=%u zeroPte=%u valAlloc=%u presDur=%u presInfo2=%u\n",
           before.base.updatePtCnt, before.ext[6], before.ext[7], before.ext[8],
           before.ext[9], before.ext[10], before.ext[11]);

    /* 1. GET_SUPPORTED_ESC (0x00000008) */
    {
        qct_escape_get_supported_esc_t sup;
        memset(&sup, 0, sizeof(sup));
        sup.header.headerSize = sizeof(qct_escape_header_t);
        sup.header.escapeCode = QCT_ESCAPE_GET_SUPPORTED_ESC;
        sup.header.status = 0xFFFFFFFFu;
        sup.inStructSize = (uint32_t)(offsetof(qct_escape_get_supported_esc_t, inReserved) -
                                      offsetof(qct_escape_get_supported_esc_t, inStructSize));
        sup.outStructSize = (uint32_t)(offsetof(qct_escape_get_supported_esc_t, outReserved) -
                                       offsetof(qct_escape_get_supported_esc_t, outStructSize));
        sup.numEscapes = 2u;
        sup.escapeCodes[0] = QCT_ESCAPE_PRESENTINFO2;
        sup.escapeCodes[1] = QCT_ESCAPE_DISPLIB_2;
        NTSTATUS rc = 0;
        if (run_escape(hAdapter, &sup, sizeof(sup), &rc) && sup.header.status == 0u &&
            sup.supported[0] == 1u && sup.supported[1] == 1u) {
            printf("[PASS] GET_SUPPORTED_ESC: 0x0000000C=1, 0x20000002=1\n");
        } else {
            printf("[FAIL] GET_SUPPORTED_ESC: rc=0x%08lX st=%u sup=[%u,%u]\n",
                   (unsigned long)rc, sup.header.status, sup.supported[0], sup.supported[1]);
            fails++;
        }
    }

    /* 2. CHECKPRESENTDURATION (0x20000002) */
    {
        struct { uint32_t desired; uint32_t expSm; uint32_t expLg; const char *label; } cases[] = {
            { 166666u, 166666u, 166666u, "60Hz exact" },
            { 416666u, 416666u, 416666u, "24Hz exact" },
            {  83333u,  83333u,  83333u, "120Hz exact" },
            { 200000u, 166666u, 250000u, "50Hz bracket (60/40Hz)" },
        };
        for (size_t c = 0; c < sizeof(cases) / sizeof(cases[0]); c++) {
            qct_escape_display_check_present_duration_t cpd;
            memset(&cpd, 0, sizeof(cpd));
            cpd.header.headerSize = sizeof(qct_escape_header_t);
            cpd.header.escapeCode = QCT_ESCAPE_DISPLIB_2;
            cpd.header.status = 0xFFFFFFFFu;
            cpd.inStructSize = 8u;
            cpd.vidPnSourceId = 0u;
            cpd.desiredDuration100ns = cases[c].desired;
            cpd.outStructSize = 8u;
            NTSTATUS rc = 0;
            if (run_escape(hAdapter, &cpd, sizeof(cpd), &rc) && cpd.header.status == 0u &&
                cpd.closestSmaller100ns == cases[c].expSm && cpd.closestLarger100ns == cases[c].expLg) {
                printf("[PASS] CHECKPRESENTDURATION (%s): sm=%u lg=%u\n",
                       cases[c].label, cpd.closestSmaller100ns, cpd.closestLarger100ns);
            } else {
                printf("[FAIL] CHECKPRESENTDURATION (%s): rc=0x%08lX st=%u sm=%u(exp %u) lg=%u(exp %u)\n",
                       cases[c].label, (unsigned long)rc, cpd.header.status,
                       cpd.closestSmaller100ns, cases[c].expSm, cpd.closestLarger100ns, cases[c].expLg);
                fails++;
            }
        }
        /* Negative test: invalid source 9 */
        qct_escape_display_check_present_duration_t bad;
        memset(&bad, 0, sizeof(bad));
        bad.header.headerSize = sizeof(qct_escape_header_t);
        bad.header.escapeCode = QCT_ESCAPE_DISPLIB_2;
        bad.inStructSize = 8u;
        bad.vidPnSourceId = 9u;
        bad.desiredDuration100ns = 166666u;
        bad.outStructSize = 8u;
        NTSTATUS rc = 0;
        if (run_escape(hAdapter, &bad, sizeof(bad), &rc) && bad.header.status != 0u) {
            printf("[PASS] CHECKPRESENTDURATION negative (bad source rejected, hdr.status=%u)\n", bad.header.status);
        } else {
            printf("[FAIL] CHECKPRESENTDURATION negative: rc=0x%08lX st=%u\n", (unsigned long)rc, bad.header.status);
            fails++;
        }
    }

    /* 3. PRESENTINFO2 (0x0000000C) */
    {
        qct_escape_present_info2_t pi2;
        memset(&pi2, 0, sizeof(pi2));
        pi2.header.headerSize = sizeof(qct_escape_header_t);
        pi2.header.escapeCode = QCT_ESCAPE_PRESENTINFO2;
        pi2.header.status = 0xFFFFFFFFu;
        pi2.inStructSize = QCT_ESCAPE_PRESENTINFO2_IN_SIZE;
        pi2.vidPnSourceId = 0u;
        pi2.numLayers = 2u;
        NTSTATUS rc = 0;
        if (run_escape(hAdapter, &pi2, sizeof(pi2), &rc) && pi2.header.status == 0u) {
            printf("[PASS] PRESENTINFO2 valid (1252B, numLayers=2)\n");
        } else {
            printf("[FAIL] PRESENTINFO2 valid: rc=0x%08lX st=%u\n", (unsigned long)rc, pi2.header.status);
            fails++;
        }
        pi2.numLayers = 11u;
        pi2.header.status = 0xFFFFFFFFu;
        if (run_escape(hAdapter, &pi2, sizeof(pi2), &rc) && pi2.header.status != 0u) {
            printf("[PASS] PRESENTINFO2 negative (numLayers=11 rejected, hdr.status=%u)\n", pi2.header.status);
        } else {
            printf("[FAIL] PRESENTINFO2 negative: rc=0x%08lX st=%u\n", (unsigned long)rc, pi2.header.status);
            fails++;
        }
    }

    /* 4. Create Device + PagingQueue + Reserve/UpdateGpuVirtualAddress (ZeroInPte + COPY) + UpdateAllocationProperty + PriorityChange */
    D3DKMT_CREATEDEVICE cdev;
    memset(&cdev, 0, sizeof(cdev));
    cdev.hAdapter = hAdapter;
    st = D3DKMTCreateDevice(&cdev);
    if (st < 0 || !cdev.hDevice) {
        printf("[FAIL] D3DKMTCreateDevice rc=0x%08lX\n", (unsigned long)st);
        fails++;
    } else {
        /* Create non-HwQueue virtual context on Node 2 (or fallback Node 0) for UpdateGpuVirtualAddress + PriorityChange */
        qct_create_context_privdata_t ctxData;
        memset(&ctxData, 0, sizeof(ctxData));
        ctxData.umdApiType = 1u;
        ctxData.dmaBufferSize = 4096u;
        ctxData.allocationListSize = 64u;
        ctxData.patchLocationListSize = 64u;
        ctxData.dmaBufferPrivateDataSize = 1024u;
        D3DKMT_CREATECONTEXTVIRTUAL ccv;
        memset(&ccv, 0, sizeof(ccv));
        ccv.hDevice = cdev.hDevice;
        ccv.NodeOrdinal = 2u;
        ccv.EngineAffinity = 1u;
        ccv.pPrivateDriverData = &ctxData;
        ccv.PrivateDriverDataSize = sizeof(ctxData);
        ccv.ClientHint = D3DKMT_CLIENTHINT_DX11;
        NTSTATUS stCtx = D3DKMTCreateContextVirtual(&ccv);
        if (stCtx < 0 || !ccv.hContext) {
            memset(&ccv, 0, sizeof(ccv));
            ccv.hDevice = cdev.hDevice;
            ccv.NodeOrdinal = 0u;
            ccv.EngineAffinity = 1u;
            ccv.Flags.HwQueueSupported = 1u;
            ccv.pPrivateDriverData = &ctxData;
            ccv.PrivateDriverDataSize = sizeof(ctxData);
            ccv.ClientHint = D3DKMT_CLIENTHINT_DX11;
            stCtx = D3DKMTCreateContextVirtual(&ccv);
        }
        if (stCtx < 0 || !ccv.hContext) {
            printf("[FAIL] D3DKMTCreateContextVirtual rc=0x%08lX\n", (unsigned long)stCtx);
            fails++;
        } else {
            printf("[PASS] D3DKMTCreateContextVirtual node=%u hwq=%u hCtx=0x%08X\n",
                   ccv.NodeOrdinal, ccv.Flags.HwQueueSupported, (unsigned)ccv.hContext);
            D3DKMT_SETCONTEXTSCHEDULINGPRIORITY sp;
            memset(&sp, 0, sizeof(sp));
            sp.hContext = ccv.hContext;
            sp.Priority = 2;
            NTSTATUS stp = D3DKMTSetContextSchedulingPriority(&sp);
            printf("[INFO] D3DKMTSetContextSchedulingPriority rc=0x%08lX\n", (unsigned long)stp);
        }

        D3DKMT_CREATEPAGINGQUEUE cpq;
        memset(&cpq, 0, sizeof(cpq));
        cpq.hDevice = cdev.hDevice;
        cpq.Priority = D3DDDI_PAGINGQUEUE_PRIORITY_NORMAL;
        st = D3DKMTCreatePagingQueue(&cpq);
        if (st < 0 || !cpq.hPagingQueue) {
            printf("[FAIL] D3DKMTCreatePagingQueue rc=0x%08lX\n", (unsigned long)st);
            fails++;
        } else {
            /* 4a. CreateAllocation2 (64KB) first so we can map real PTEs and COPY them + test UpdateAllocationProperty */
            qct_allocation_info_t ainfo;
            memset(&ainfo, 0, sizeof(ainfo));
            ainfo.size = QCT_ALLOC_MIN_SIZE;
            ainfo.allocationSize = 64u * 1024u;
            ainfo.alignment = 4096u;
            ainfo.numSubresources = 1u;
            ainfo.cpuMemFlags = QCT_CPUMEM_FLAG_GPUVA_RESIDENT;
            ainfo.subresources[0].width = 16384u;
            ainfo.subresources[0].height = 1u;
            ainfo.subresources[0].pitchBytes = 16384u;
            ainfo.crc32 = 0u; /* KMD accepts 0 (exempt) or QCT_ALLOC_CRC_SEED-masked CRC */

            D3DDDI_ALLOCATIONINFO2 allocInfo2;
            memset(&allocInfo2, 0, sizeof(allocInfo2));
            allocInfo2.pPrivateDriverData = &ainfo;
            allocInfo2.PrivateDriverDataSize = sizeof(ainfo);

            D3DKMT_CREATEALLOCATION ca;
            memset(&ca, 0, sizeof(ca));
            ca.hDevice = cdev.hDevice;
            ca.NumAllocations = 1u;
            ca.pAllocationInfo2 = &allocInfo2;
            NTSTATUS stAlloc = D3DKMTCreateAllocation2(&ca);
            if (stAlloc < 0 || !allocInfo2.hAllocation) {
                printf("[FAIL] D3DKMTCreateAllocation2 rc=0x%08lX\n", (unsigned long)stAlloc);
                fails++;
            } else {
                printf("[PASS] D3DKMTCreateAllocation2 hAlloc=0x%08X\n", (unsigned)allocInfo2.hAllocation);

                /* Make allocation resident so dxgmms2 populates L0 PTEs */
                D3DDDI_MAKERESIDENT mr;
                memset(&mr, 0, sizeof(mr));
                mr.hPagingQueue = cpq.hPagingQueue;
                mr.NumAllocations = 1u;
                mr.AllocationList = &allocInfo2.hAllocation;
                NTSTATUS stRes = D3DKMTMakeResident(&mr);
                printf("[INFO] D3DKMTMakeResident rc=0x%08lX fence=%llu\n",
                       (unsigned long)stRes, (unsigned long long)mr.PagingFenceValue);
                if (stRes >= 0 && mr.PagingFenceValue) {
                    HANDLE hEv = CreateEventA(NULL, FALSE, FALSE, NULL);
                    D3DKMT_WAITFORSYNCHRONIZATIONOBJECTFROMCPU w;
                    memset(&w, 0, sizeof(w));
                    w.hDevice = cdev.hDevice;
                    w.ObjectCount = 1u;
                    w.ObjectHandleArray = &cpq.hSyncObject;
                    w.FenceValueArray = &mr.PagingFenceValue;
                    w.hAsyncEvent = hEv;
                    if (D3DKMTWaitForSynchronizationObjectFromCpu(&w) >= 0 && hEv) {
                        WaitForSingleObject(hEv, 3000u);
                    }
                    if (hEv) CloseHandle(hEv);
                }

                /* UpdateAllocationProperty -> exercises DxgkDdiValidateUpdateAllocationProperty */
                D3DDDI_UPDATEALLOCPROPERTY uap;
                memset(&uap, 0, sizeof(uap));
                uap.hPagingQueue = cpq.hPagingQueue;
                uap.hAllocation = allocInfo2.hAllocation;
                uap.Flags.AccessedPhysically = 1u;
                uap.SetAccessedPhysically = 1u;
                st = D3DKMTUpdateAllocationProperty(&uap);
                if (st >= 0) {
                    printf("[PASS] D3DKMTUpdateAllocationProperty(SetAccessedPhysically=1) rc=0x%08lX\n",
                           (unsigned long)st);
                } else {
                    printf("[FAIL] D3DKMTUpdateAllocationProperty rc=0x%08lX\n", (unsigned long)st);
                    fails++;
                }
            }

            /* Reserve 256 KB VA range */
            D3DDDI_RESERVEGPUVIRTUALADDRESS rsv;
            memset(&rsv, 0, sizeof(rsv));
            rsv.hPagingQueue = cpq.hPagingQueue;
            rsv.Size = 256u * 1024u;
            rsv.ReservationType = D3DDDIGPUVIRTUALADDRESS_RESERVE_NO_ACCESS;
            st = D3DKMTReserveGpuVirtualAddress(&rsv);
            if (st < 0 || !rsv.VirtualAddress) {
                printf("[FAIL] D3DKMTReserveGpuVirtualAddress rc=0x%08lX\n", (unsigned long)st);
                fails++;
            } else {
                printf("[INFO] Reserved 256KB GPU VA @ 0x%016llX\n", (unsigned long long)rsv.VirtualAddress);

                /* Create a monitored fence object for UpdateGpuVirtualAddress */
                D3DKMT_CREATESYNCHRONIZATIONOBJECT2 cso;
                memset(&cso, 0, sizeof(cso));
                cso.hDevice = cdev.hDevice;
                cso.Info.Type = D3DDDI_MONITORED_FENCE;
                cso.Info.MonitoredFence.InitialFenceValue = 0ULL;
                NTSTATUS stFence = D3DKMTCreateSynchronizationObject2(&cso);
                if (stFence < 0 || !cso.hSyncObject) {
                    printf("[FAIL] D3DKMTCreateSynchronizationObject2 rc=0x%08lX\n", (unsigned long)stFence);
                    fails++;
                } else {
                    /* 4b. Call #1: MAP 64KB allocation at rsv+0 + UNMAP_ZERO rsv+64KB, wait for commit */
                    D3DDDI_UPDATEGPUVIRTUALADDRESS_OPERATION ops1[2];
                    memset(ops1, 0, sizeof(ops1));
                    ops1[0].OperationType = D3DDDI_UPDATEGPUVIRTUALADDRESS_MAP;
                    ops1[0].Map.BaseAddress = rsv.VirtualAddress;
                    ops1[0].Map.SizeInBytes = 64u * 1024u;
                    ops1[0].Map.hAllocation = allocInfo2.hAllocation;
                    ops1[0].Map.AllocationOffsetInBytes = 0ULL;
                    ops1[0].Map.AllocationSizeInBytes = 64u * 1024u;

                    ops1[1].OperationType = D3DDDI_UPDATEGPUVIRTUALADDRESS_UNMAP;
                    ops1[1].Unmap.BaseAddress = rsv.VirtualAddress + 64u * 1024u;
                    ops1[1].Unmap.SizeInBytes = 64u * 1024u;
                    ops1[1].Unmap.Protection.Zero = 1u;

                    D3DKMT_UPDATEGPUVIRTUALADDRESS upd;
                    memset(&upd, 0, sizeof(upd));
                    upd.hDevice = cdev.hDevice;
                    upd.hContext = ccv.hContext;
                    upd.hFenceObject = cso.hSyncObject;
                    upd.NumOperations = 2u;
                    upd.Operations = ops1;
                    upd.FenceValue = 1ULL;
                    upd.Flags.DoNotWait = 1u;
                    st = D3DKMTUpdateGpuVirtualAddress(&upd);
                    if (st >= 0) {
                        HANDLE hEv = CreateEventA(NULL, FALSE, FALSE, NULL);
                        D3DKMT_WAITFORSYNCHRONIZATIONOBJECTFROMCPU wait;
                        memset(&wait, 0, sizeof(wait));
                        wait.hDevice = cdev.hDevice;
                        wait.ObjectCount = 1u;
                        wait.ObjectHandleArray = &cso.hSyncObject;
                        UINT64 waitVal = upd.FenceValue;
                        wait.FenceValueArray = &waitVal;
                        wait.hAsyncEvent = hEv;
                        if (D3DKMTWaitForSynchronizationObjectFromCpu(&wait) >= 0 && hEv) {
                            WaitForSingleObject(hEv, 3000u);
                        }
                        if (hEv) CloseHandle(hEv);
                        printf("[PASS] D3DKMTUpdateGpuVirtualAddress #1 (MAP 64KB + UNMAP_ZERO 64KB) rc=0x%08lX\n",
                               (unsigned long)st);
                    } else {
                        printf("[FAIL] D3DKMTUpdateGpuVirtualAddress #1 rc=0x%08lX\n", (unsigned long)st);
                        fails++;
                    }

                    /* 4c. Call #2: COPY mixed 128KB [MAP+ZERO] rsv+0 -> rsv+128KB */
                    D3DDDI_UPDATEGPUVIRTUALADDRESS_OPERATION opCopy;
                    memset(&opCopy, 0, sizeof(opCopy));
                    opCopy.OperationType = D3DDDI_UPDATEGPUVIRTUALADDRESS_COPY;
                    opCopy.Copy.SourceAddress = rsv.VirtualAddress;
                    opCopy.Copy.SizeInBytes = 128u * 1024u;
                    opCopy.Copy.DestAddress = rsv.VirtualAddress + 128u * 1024u;

                    memset(&upd, 0, sizeof(upd));
                    upd.hDevice = cdev.hDevice;
                    upd.hContext = ccv.hContext;
                    upd.hFenceObject = cso.hSyncObject;
                    upd.NumOperations = 1u;
                    upd.Operations = &opCopy;
                    upd.FenceValue = 2ULL;
                    upd.Flags.DoNotWait = 1u;
                    st = D3DKMTUpdateGpuVirtualAddress(&upd);
                    if (st >= 0) {
                        HANDLE hEv = CreateEventA(NULL, FALSE, FALSE, NULL);
                        D3DKMT_WAITFORSYNCHRONIZATIONOBJECTFROMCPU wait;
                        memset(&wait, 0, sizeof(wait));
                        wait.hDevice = cdev.hDevice;
                        wait.ObjectCount = 1u;
                        wait.ObjectHandleArray = &cso.hSyncObject;
                        UINT64 waitVal = upd.FenceValue;
                        wait.FenceValueArray = &waitVal;
                        wait.hAsyncEvent = hEv;
                        NTSTATUS stW = D3DKMTWaitForSynchronizationObjectFromCpu(&wait);
                        DWORD wr = (stW >= 0 && hEv) ? WaitForSingleObject(hEv, 3000u) : WAIT_FAILED;
                        if (hEv) CloseHandle(hEv);
                        printf("[PASS] D3DKMTUpdateGpuVirtualAddress #2 (COPY 128KB [MAP+ZERO]) rc=0x%08lX wr=%lu\n",
                               (unsigned long)st, (unsigned long)wr);
                    } else {
                        printf("[FAIL] D3DKMTUpdateGpuVirtualAddress #2 (COPY) rc=0x%08lX\n", (unsigned long)st);
                        fails++;
                    }

                    D3DKMT_DESTROYSYNCHRONIZATIONOBJECT dso;
                    memset(&dso, 0, sizeof(dso));
                    dso.hSyncObject = cso.hSyncObject;
                    (void)D3DKMTDestroySynchronizationObject(&dso);
                }

                D3DKMT_FREEGPUVIRTUALADDRESS fgva;
                memset(&fgva, 0, sizeof(fgva));
                fgva.hAdapter = hAdapter;
                fgva.BaseAddress = rsv.VirtualAddress;
                fgva.Size = 256u * 1024u;
                (void)D3DKMTFreeGpuVirtualAddress(&fgva);
            }

            if (allocInfo2.hAllocation) {
                D3DKMT_EVICT ev;
                memset(&ev, 0, sizeof(ev));
                ev.hDevice = cdev.hDevice;
                ev.NumAllocations = 1u;
                ev.AllocationList = &allocInfo2.hAllocation;
                (void)D3DKMTEvict(&ev);

                D3DKMT_DESTROYALLOCATION2 da;
                memset(&da, 0, sizeof(da));
                da.hDevice = cdev.hDevice;
                da.phAllocationList = &allocInfo2.hAllocation;
                da.AllocationCount = 1u;
                (void)D3DKMTDestroyAllocation2(&da);
            }

            D3DDDI_DESTROYPAGINGQUEUE dpq;
            memset(&dpq, 0, sizeof(dpq));
            dpq.hPagingQueue = cpq.hPagingQueue;
            (void)D3DKMTDestroyPagingQueue(&dpq);
        }

        if (ccv.hContext) {
            D3DKMT_DESTROYCONTEXT dc;
            memset(&dc, 0, sizeof(dc));
            dc.hContext = ccv.hContext;
            (void)D3DKMTDestroyContext(&dc);
        }

        D3DKMT_DESTROYDEVICE dd;
        memset(&dd, 0, sizeof(dd));
        dd.hDevice = cdev.hDevice;
        (void)D3DKMTDestroyDevice(&dd);
    }

    if (query_sched_stats(hAdapter, &after)) {
        uint32_t dCopyPt = after.ext[6] - before.ext[6];
        uint32_t dCopyEnt = after.ext[7] - before.ext[7];
        uint32_t dZeroPte = after.ext[8] - before.ext[8];
        uint32_t dValAlloc = after.ext[9] - before.ext[9];
        uint32_t dPresDur = after.ext[10] - before.ext[10];
        uint32_t dPresInfo2 = after.ext[11] - before.ext[11];
        printf("[AFTER ] updPt=%u copyPt=%u(+%u) copyEnt=%u(+%u) zeroPte=%u(+%u) valAlloc=%u(+%u) presDur=%u(+%u) presInfo2=%u(+%u)\n",
               after.base.updatePtCnt,
               after.ext[6], dCopyPt,
               after.ext[7], dCopyEnt,
               after.ext[8], dZeroPte,
               after.ext[9], dValAlloc,
               after.ext[10], dPresDur,
               after.ext[11], dPresInfo2);
        if (dZeroPte < 32u || dValAlloc == 0u || dPresDur < 4u || dPresInfo2 < 1u) {
            printf("[FAIL] One or more expected KMD telemetry deltas were below threshold! (zeroPte=%u>=32, valAlloc=%u>=1, presDur=%u>=4, presInfo2=%u>=1)\n",
                   dZeroPte, dValAlloc, dPresDur, dPresInfo2);
            fails++;
        } else {
            printf("[PASS] Live KMD telemetry deltas verified (zeroPte=+%u proves UNMAP_ZERO+COPY, valAlloc=+%u, presDur=+%u, presInfo2=+%u, copyPt=+%u)!\n",
                   dZeroPte, dValAlloc, dPresDur, dPresInfo2, dCopyPt);
        }
    } else {
        printf("[FAIL] Failed to query post-test SCHED_STATS\n");
        fails++;
    }

    for (UINT i = 0; i < ea.NumAdapters; i++) {
        D3DKMT_CLOSEADAPTER cl = { adapters[i].hAdapter };
        (void)D3DKMTCloseAdapter(&cl);
    }
    free(adapters);
    printf("=== VaEscapeProbe RESULT: %s (fails=%d) ===\n", fails ? "FAIL" : "PASS", fails);
    return fails ? 1 : 0;
}
