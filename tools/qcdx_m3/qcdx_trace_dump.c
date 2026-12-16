/*
 * QcdxTraceDump.exe — ARM64 freestanding diagnostic tool for qcdxkm8750.sys.
 *
 * Enumerates WDDM adapters via gdi32!D3DKMTEnumAdapters2, prints PnP VendorID/
 * DeviceID & AdapterType, and queries QCT_ESCAPE_DADA_DUMP_TRACE (0x0000DD87)
 * to dump the in-memory KMD ring buffer for M3 live bring-up debugging.
 */

#include <stddef.h>
#include <stdint.h>

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "qcdx_abi.h"

typedef uint32_t D3DKMT_HANDLE;

typedef struct {
    D3DKMT_HANDLE hAdapter;
    LUID AdapterLuid;
    uint32_t NumOfSources;
    int32_t bPresentMoveRegionsPreferred;
} D3DKMT_ADAPTERINFO;

typedef struct {
    uint32_t NumAdapters;
    D3DKMT_ADAPTERINFO *pAdapters;
} D3DKMT_ENUMADAPTERS2;

typedef struct {
    D3DKMT_HANDLE hAdapter;
    uint32_t Type;
    void *pPrivateDriverData;
    uint32_t PrivateDriverDataSize;
} D3DKMT_QUERYADAPTERINFO;

typedef struct {
    uint32_t PhysicalAdapterIndex;
    uint32_t VendorID;
    uint32_t DeviceID;
    uint32_t SubVendorID;
    uint32_t SubSystemID;
    uint32_t RevisionID;
    uint32_t BusType;
} D3DKMT_QUERY_DEVICE_IDS;

typedef struct {
    D3DKMT_HANDLE hAdapter;
    D3DKMT_HANDLE hDevice;
    uint32_t Type; /* 0 = D3DKMT_ESCAPE_DRIVERPRIVATE */
    uint32_t Flags;
    void *pPrivateDriverData;
    uint32_t PrivateDriverDataSize;
    D3DKMT_HANDLE hContext;
} D3DKMT_ESCAPE;

typedef struct {
    D3DKMT_HANDLE hAdapter;
} D3DKMT_CLOSEADAPTER;

extern int32_t WINAPI D3DKMTEnumAdapters2(D3DKMT_ENUMADAPTERS2 *pData);
extern int32_t WINAPI D3DKMTQueryAdapterInfo(const D3DKMT_QUERYADAPTERINFO *pData);
extern int32_t WINAPI D3DKMTEscape(const D3DKMT_ESCAPE *pData);
extern int32_t WINAPI D3DKMTCloseAdapter(const D3DKMT_CLOSEADAPTER *pData);

static HANDLE g_out = NULL;

static void out_str(const char *s) {
    DWORD len = 0;
    while (s[len]) len++;
    DWORD written = 0;
    WriteFile(g_out, s, len, &written, NULL);
}

static void out_hex32(uint32_t v) {
    static const char hex[] = "0123456789ABCDEF";
    char buf[11];
    buf[0] = '0';
    buf[1] = 'x';
    for (int i = 0; i < 8; i++) {
        buf[2 + i] = hex[(v >> (28 - i * 4)) & 0xFu];
    }
    buf[10] = '\0';
    out_str(buf);
}

static void out_dec(uint32_t v) {
    char buf[16];
    int i = 0;
    if (v == 0) {
        buf[i++] = '0';
    } else {
        char rev[16];
        int r = 0;
        while (v > 0) {
            rev[r++] = (char)('0' + (v % 10u));
            v /= 10u;
        }
        while (r > 0) buf[i++] = rev[--r];
    }
    buf[i] = '\0';
    out_str(buf);
}

static const char *event_name(uint32_t ev) {
    switch (ev) {
    case QCT_TRACE_START_DEVICE:  return "START_DEVICE ";
    case QCT_TRACE_QUERY_ADAPTER: return "QUERY_ADAPTER";
    case QCT_TRACE_ESCAPE:        return "ESCAPE       ";
    case QCT_TRACE_CREATE_ALLOC:  return "CREATE_ALLOC ";
    case QCT_TRACE_CREATE_CTX:    return "CREATE_CTX   ";
    case QCT_TRACE_SUBMIT_VIRT:   return "SUBMIT_VIRT  ";
    case QCT_TRACE_SUBMIT_LEGACY: return "SUBMIT_LEGACY";
    case QCT_TRACE_GPU_FAULT:     return "GPU_FAULT    ";
    case QCT_TRACE_SET_ROOT_PT:   return "SET_ROOT_PT  ";
    default:                      return "UNKNOWN      ";
    }
}

static void zero_mem(void *p, size_t n) {
    uint8_t *b = (uint8_t *)p;
    for (size_t i = 0; i < n; i++) b[i] = 0;
}

static qct_escape_dada_dump_trace_t g_dump;
static qct_escape_dada_dpu_info_t g_dpu;
static qct_escape_dada_iris_info_t g_iris;
static qct_escape_dada_preempt_stats_t g_preempt;
static struct {
    qct_escape_dada_sched_stats_t base;
    uint32_t ext[20];
} g_sched;
static D3DKMT_ADAPTERINFO g_adapters[32];

static int str_contains(const char *hay, const char *needle) {
    if (!hay || !needle || !*needle) return 0;
    for (; *hay; hay++) {
        const char *h = hay;
        const char *n = needle;
        while (*h && *n && *h == *n) {
            h++;
            n++;
        }
        if (!*n) return 1;
    }
    return 0;
}

static void out_hex64(uint64_t v) {
    out_hex32((uint32_t)(v >> 32));
    static const char hex[] = "0123456789ABCDEF";
    char buf[9];
    uint32_t lo = (uint32_t)v;
    for (int i = 0; i < 8; i++) {
        buf[i] = hex[(lo >> (28 - i * 4)) & 0xFu];
    }
    buf[8] = '\0';
    out_str(buf);
}

void mainCRTStartup(void) {
    g_out = GetStdHandle(STD_OUTPUT_HANDLE);
    const char *cmd = GetCommandLineA();
    uint32_t iris_action = 0u;
    if (str_contains(cmd, "--iris-boot")) {
        iris_action = 1u;
    } else if (str_contains(cmd, "--iris-stop")) {
        iris_action = 2u;
    }

    D3DKMT_ENUMADAPTERS2 en;
    zero_mem(&en, sizeof(en));
    int32_t rc = D3DKMTEnumAdapters2(&en);
    out_str("EnumAdapters2 rc=");
    out_hex32((uint32_t)rc);
    out_str(" count=");
    out_dec(en.NumAdapters);
    out_str("\r\n");

    if (rc < 0 || en.NumAdapters == 0) {
        ExitProcess(1);
    }
    if (en.NumAdapters > 32) en.NumAdapters = 32;
    en.pAdapters = g_adapters;
    rc = D3DKMTEnumAdapters2(&en);
    if (rc < 0) {
        out_str("EnumAdapters2(fill) failed rc=");
        out_hex32((uint32_t)rc);
        out_str("\r\n");
        ExitProcess(1);
    }

    int found = 0;
    for (uint32_t i = 0; i < en.NumAdapters; i++) {
        D3DKMT_HANDLE h = g_adapters[i].hAdapter;

        D3DKMT_QUERY_DEVICE_IDS ids;
        zero_mem(&ids, sizeof(ids));
        D3DKMT_QUERYADAPTERINFO q1 = { h, 0x1Fu, &ids, sizeof(ids) };
        int32_t r1 = D3DKMTQueryAdapterInfo(&q1);

        uint32_t atype = 0;
        D3DKMT_QUERYADAPTERINFO q2 = { h, 0x0Fu, &atype, sizeof(atype) };
        int32_t r2 = D3DKMTQueryAdapterInfo(&q2);

        out_str("Adapter[");
        out_dec(i);
        out_str("] h=");
        out_hex32(h);
        out_str(" Vendor=");
        out_hex32(ids.VendorID);
        out_str(" Dev=");
        out_hex32(ids.DeviceID);
        out_str(" Type=");
        out_hex32(atype);
        out_str(" r1=");
        out_hex32((uint32_t)r1);
        out_str(" r2=");
        out_hex32((uint32_t)r2);
        out_str("\r\n");

        zero_mem(&g_dump, sizeof(g_dump));
        g_dump.hdr.headerSize = sizeof(qct_escape_header_t);
        g_dump.hdr.escapeCode = QCT_ESCAPE_DADA_DUMP_TRACE;
        g_dump.hdr.status = 0xFFFFFFFFu;

        D3DKMT_ESCAPE esc;
        zero_mem(&esc, sizeof(esc));
        esc.hAdapter = h;
        esc.Type = 0; /* D3DKMT_ESCAPE_DRIVERPRIVATE */
        esc.pPrivateDriverData = &g_dump;
        esc.PrivateDriverDataSize = sizeof(g_dump);

        int32_t re = D3DKMTEscape(&esc);
        if (re >= 0 && g_dump.hdr.status == 0u) {
            found = 1;
            qct_escape_gpu_frequency_t freq_esc;
            zero_mem(&freq_esc, sizeof(freq_esc));
            freq_esc.header.headerSize = sizeof(qct_escape_header_t);
            freq_esc.header.escapeCode = QCT_ESCAPE_GET_GPU_FREQUENCY;
            freq_esc.header.status = 0xFFFFFFFFu;
            D3DKMT_ESCAPE fesc;
            zero_mem(&fesc, sizeof(fesc));
            fesc.hAdapter = h;
            fesc.Type = 0;
            fesc.pPrivateDriverData = &freq_esc;
            fesc.PrivateDriverDataSize = sizeof(freq_esc);
            (void)D3DKMTEscape(&fesc);

            out_str("  ==> qcdxkm8750 TRACE DUMP OK:\r\n");
            out_str("      gpuOnline="); out_dec(g_dump.gpuOnline);
            out_str(" gpuFreqMHz="); out_dec((uint32_t)(freq_esc.curFreqKhz / 1000ULL));
            out_str(" activeChipRevId="); out_hex32(g_dump.activeChipRevId);
            out_str(" lastFailed="); out_hex32((uint32_t)g_dump.lastFailedStatus);
            out_str(" gpuFault="); out_hex32(g_dump.gpuFaultStatus);
            out_str("\r\n");
            out_str("      counts: total="); out_dec(g_dump.totalEvents);
            out_str(" query="); out_dec(g_dump.queryCount);
            out_str(" escape="); out_dec(g_dump.escapeCount);
            out_str(" alloc="); out_dec(g_dump.allocCount);
            out_str(" ctx="); out_dec(g_dump.ctxCount);
            out_str(" submit="); out_dec(g_dump.submitCount);
            out_str(" fault="); out_dec(g_dump.faultCount);
            out_str("\r\n");

            zero_mem(&g_preempt, sizeof(g_preempt));
            g_preempt.hdr.headerSize = sizeof(qct_escape_header_t);
            g_preempt.hdr.escapeCode = QCT_ESCAPE_DADA_PREEMPT_STATS;
            g_preempt.hdr.status = 0xFFFFFFFFu;
            D3DKMT_ESCAPE pesc;
            zero_mem(&pesc, sizeof(pesc));
            pesc.hAdapter = h;
            pesc.Type = 0;
            pesc.pPrivateDriverData = &g_preempt;
            pesc.PrivateDriverDataSize = sizeof(g_preempt);
            if (D3DKMTEscape(&pesc) >= 0 && g_preempt.hdr.status == 0u) {
                out_str("      PREEMPT: multiRing="); out_dec(g_preempt.enableMultiRing);
                out_str(" nrRings="); out_dec(g_preempt.nrRings);
                out_str(" level="); out_dec(g_preempt.preemptLevel);
                out_str(" curRing="); out_dec(g_preempt.curRing);
                out_str(" state="); out_dec(g_preempt.preemptState);
                out_str(" gfxGran="); out_dec(g_preempt.gfxPreemptGranularity);
                out_str(" cmpGran="); out_dec(g_preempt.computePreemptGranularity);
                out_str("\r\n");
                out_str("      RINGS sub=[");
                out_dec((uint32_t)g_preempt.ringSubmitCount[0]); out_str(",");
                out_dec((uint32_t)g_preempt.ringSubmitCount[1]); out_str(",");
                out_dec((uint32_t)g_preempt.ringSubmitCount[2]); out_str(",");
                out_dec((uint32_t)g_preempt.ringSubmitCount[3]); out_str("] done=[");
                out_dec((uint32_t)g_preempt.ringCompletedFence[0]); out_str(",");
                out_dec((uint32_t)g_preempt.ringCompletedFence[1]); out_str(",");
                out_dec((uint32_t)g_preempt.ringCompletedFence[2]); out_str(",");
                out_dec((uint32_t)g_preempt.ringCompletedFence[3]); out_str("]\r\n");
                uint32_t avgUs = g_preempt.preemptCompleteCount
                                 ? (uint32_t)(g_preempt.preemptTotalUs / g_preempt.preemptCompleteCount) : 0u;
                out_str("      PREEMPT cnt: trig="); out_dec((uint32_t)g_preempt.preemptTriggerCount);
                out_str(" done="); out_dec((uint32_t)g_preempt.preemptCompleteCount);
                out_str(" fault="); out_dec((uint32_t)g_preempt.preemptFaultCount);
                out_str(" timeout="); out_dec((uint32_t)g_preempt.preemptTimeoutCount);
                out_str(" avgUs="); out_dec(avgUs);
                out_str(" maxUs="); out_dec((uint32_t)g_preempt.preemptMaxUs);
                out_str(" lastUs="); out_dec((uint32_t)g_preempt.lastPreemptUs);
                out_str("\r\n");
            }

            zero_mem(&g_sched, sizeof(g_sched));
            g_sched.base.hdr.headerSize = sizeof(qct_escape_header_t);
            g_sched.base.hdr.escapeCode = QCT_ESCAPE_DADA_SCHED_STATS;
            g_sched.base.hdr.status = 0xFFFFFFFFu;
            D3DKMT_ESCAPE sesc;
            zero_mem(&sesc, sizeof(sesc));
            sesc.hAdapter = h;
            sesc.Type = 0;
            sesc.pPrivateDriverData = &g_sched;
            sesc.PrivateDriverDataSize = sizeof(g_sched);
            if (D3DKMTEscape(&sesc) >= 0 && g_sched.base.hdr.status == 0u) {
                out_str("      SCHED: updPt="); out_dec(g_sched.base.updatePtCnt);
                out_str(" repl="); out_dec(g_sched.base.updatePtReplaceCnt);
                out_str(" tlbFlush="); out_dec(g_sched.base.tlbFlushCnt);
                out_str(" unmapDrain="); out_dec(g_sched.base.unmapDrainCnt);
                out_str(" resets="); out_dec(g_sched.ext[0]);
                out_str("\r\n");
                out_str("      VA/ESC: copyPt="); out_dec(g_sched.ext[6]);
                out_str(" copyEnt="); out_dec(g_sched.ext[7]);
                out_str(" zeroPte="); out_dec(g_sched.ext[8]);
                out_str(" valAlloc="); out_dec(g_sched.ext[9]);
                out_str(" presDur="); out_dec(g_sched.ext[10]);
                out_str(" presInfo2="); out_dec(g_sched.ext[11]);
                out_str("\r\n");
                if (g_sched.ext[12] || g_sched.ext[15]) {
                    uint32_t idr0 = g_sched.ext[12];
                    uint32_t idr2 = g_sched.ext[14];
                    uint32_t flags = g_sched.ext[17];
                    out_str("      GPU-SMMU: idr0="); out_hex32(idr0);
                    out_str(" cttw="); out_dec((idr0 >> 14) & 1u);
                    out_str(" idr1="); out_hex32(g_sched.ext[13]);
                    out_str(" idr2="); out_hex32(idr2);
                    out_str(" (ias="); out_dec(idr2 & 0xFu);
                    out_str(" oas="); out_dec((idr2 >> 4) & 0xFu);
                    out_str(" ubs="); out_dec((idr2 >> 8) & 0xFu);
                    out_str(" 4k="); out_dec((idr2 >> 12) & 1u);
                    out_str(")\r\n");
                    out_str("      GPU-HTW : tcr="); out_hex32(g_sched.ext[15]);
                    out_str(" actlr="); out_hex32(g_sched.ext[16]);
                    out_str(" cohHtw="); out_dec(flags & 0xFFu);
                    out_str(" skipFlush="); out_dec((flags >> 8) & 0xFFu);
                    out_str(" dline="); out_dec((flags >> 16) & 0xFFFFu);
                    out_str(" skipCnt="); out_dec(g_sched.ext[18]);
                    out_str(" flushLines="); out_dec(g_sched.ext[19]);
                    out_str("\r\n");
                }
            }

            zero_mem(&g_dpu, sizeof(g_dpu));
            g_dpu.hdr.headerSize = sizeof(qct_escape_header_t);
            g_dpu.hdr.escapeCode = QCT_ESCAPE_DADA_DPU_INFO;
            g_dpu.hdr.status = 0xFFFFFFFFu;
            D3DKMT_ESCAPE desc;
            zero_mem(&desc, sizeof(desc));
            desc.hAdapter = h;
            desc.Type = 0;
            desc.pPrivateDriverData = &g_dpu;
            desc.PrivateDriverDataSize = sizeof(g_dpu);
            if (D3DKMTEscape(&desc) >= 0 && g_dpu.hdr.status == 0u) {
                out_str("      DPU: enabled="); out_dec(g_dpu.dpuEnabled);
                out_str(" ubwc="); out_dec(g_dpu.dpuUbwcEnabled);
                out_str(" initSt="); out_hex32((uint32_t)g_dpu.dpuInitStatus);
                out_str(" proof="); out_hex32(g_dpu.dpuProofMask);
                out_str(" mode="); out_dec(g_dpu.lastFlipMode);
                out_str(" tile="); out_hex32(g_dpu.lastTileFlags);
                out_str(" fmt="); out_dec(g_dpu.lastFormat);
                out_str(" pitch="); out_dec(g_dpu.lastPitch);
                out_str(" mpitch="); out_dec(g_dpu.lastMetaPitch);
                out_str(" ubwcErr="); out_hex32(g_dpu.ubwcErrStatus);
                out_str("\r\n");
                out_str("      DPU segPhys="); out_hex64(g_dpu.segmentPhys);
                out_str(" segSize="); out_hex64(g_dpu.segmentSize);
                out_str(" hwVer="); out_hex32(g_dpu.hwVersion);
                out_str(" mdssUbwc="); out_hex32(g_dpu.mdssUbwcStatic);
                out_str(" ctrl2="); out_hex32(g_dpu.mdssUbwcCtrl2);
                out_str(" bwc="); out_hex32(g_dpu.mdssBwc);
                out_str("\r\n");
                out_str("      DPU flips: queued="); out_dec((uint32_t)g_dpu.queuedFlips);
                out_str(" applied="); out_dec((uint32_t)g_dpu.appliedFlips);
                out_str(" directFlips="); out_dec((uint32_t)g_dpu.directFlips);
                out_str(" mpoFlips="); out_dec((uint32_t)g_dpu.mpoFlips);
                out_str(" ubwcFlips="); out_dec((uint32_t)g_dpu.ubwcFlips);
                out_str(" gopFallbacks="); out_dec((uint32_t)g_dpu.gopFallbacks);
                out_str(" teEdges="); out_dec((uint32_t)g_dpu.teEdges);
                out_str(" tePeriod="); out_dec(g_dpu.tePeriod100ns);
                out_str("\r\n");
                out_str("      SMMU: smr0="); out_hex32(g_dpu.smmuSmr[0]);
                out_str(" s2cr0="); out_hex32(g_dpu.smmuS2cr[0]);
                out_str(" smr1="); out_hex32(g_dpu.smmuSmr[1]);
                out_str(" s2cr1="); out_hex32(g_dpu.smmuS2cr[1]);
                out_str("\r\n");
                uint32_t pc = g_dpu.pipeCount;
                if (pc > QCT_DADA_DPU_MAX_PIPES) pc = QCT_DADA_DPU_MAX_PIPES;
                for (uint32_t p = 0; p < pc; p++) {
                    const qct_dada_dpu_pipe_info_t *pi = &g_dpu.pipes[p];
                    out_str("      Pipe["); out_dec(p);
                    out_str("] base="); out_hex32(pi->base);
                    out_str(" off="); out_dec(pi->offset);
                    out_str(" srcSz="); out_hex32(pi->origSrcSize);
                    out_str(" imgSz="); out_hex32(pi->origImgSize);
                    out_str(" srcXy="); out_hex32(pi->origSrcXy);
                    out_str(" fmt="); out_hex32(pi->origFormat);
                    out_str(" unpk="); out_hex32(pi->origUnpack);
                    out_str(" op="); out_hex32(pi->origOpMode);
                    out_str(" u44="); out_hex32(pi->origUbwcStatic44);
                    out_str(" f48="); out_hex32(pi->origFetchConfig48);
                    out_str("\r\n");
                }
            }

            zero_mem(&g_iris, sizeof(g_iris));
            g_iris.hdr.headerSize = sizeof(qct_escape_header_t);
            g_iris.hdr.escapeCode = QCT_ESCAPE_DADA_IRIS_INFO;
            g_iris.hdr.status = 0xFFFFFFFFu;
            g_iris.action = iris_action;
            D3DKMT_ESCAPE iesc;
            zero_mem(&iesc, sizeof(iesc));
            iesc.hAdapter = h;
            iesc.Type = 0;
            iesc.pPrivateDriverData = &g_iris;
            iesc.PrivateDriverDataSize = sizeof(g_iris);
            if (D3DKMTEscape(&iesc) >= 0 && g_iris.hdr.status == 0u &&
                (iris_action != 0u || g_iris.enabled != 0u)) {
                out_str("      IRIS VPU: enabled="); out_dec(g_iris.enabled);
                out_str(" state="); out_dec(g_iris.state);
                out_str(" step="); out_dec(g_iris.lastStep);
                out_str(" initSt="); out_hex32((uint32_t)g_iris.initStatus);
                out_str(" scmSt="); out_hex32((uint32_t)g_iris.scmStatus);
                out_str(" scmRes="); out_hex64(g_iris.scmResult);
                out_str("\r\n");
                out_str("      IRIS HW:  ctrlSt="); out_hex32(g_iris.ctrlStatus);
                out_str(" intrSt="); out_hex32(g_iris.intrStatus);
                out_str(" pwrSt="); out_hex32(g_iris.corePowerSt);
                out_str(" pll="); out_hex32(g_iris.pllMode);
                out_str(" mvs0c="); out_hex32(g_iris.mvs0cGdscr);
                out_str(" mvs0="); out_hex32(g_iris.mvs0Gdscr);
                out_str("\r\n");
                out_str("      IRIS HFI: initOk="); out_dec(g_iris.hfiInitOk);
                out_str(" msg="); out_dec(g_iris.hfiMsgCount);
                out_str(" dbg="); out_dec(g_iris.hfiDbgCount);
                out_str(" lastType="); out_hex32(g_iris.lastMsgType);
                out_str(" lastFlags="); out_hex32(g_iris.lastMsgFlags);
                out_str(" smmu=("); out_dec(g_iris.smmuSlots[0]);
                out_str(","); out_dec(g_iris.smmuSlots[1]);
                out_str(" r="); out_dec(g_iris.smmuReason); out_str(")");
                out_str("\r\n");
                out_str("      IRIS MEM: qPhys="); out_hex64(g_iris.queuePhys);
                out_str(" fwBytes="); out_dec(g_iris.fwBytes);
                out_str(" phNum="); out_dec(g_iris.fwPhNum);
                if (g_iris.fwVersion[0]) {
                    out_str(" fwVer=\""); out_str(g_iris.fwVersion); out_str("\"");
                }
                if (g_iris.sfrText[0]) {
                    out_str(" sfr=\""); out_str(g_iris.sfrText); out_str("\"");
                }
                out_str("\r\n");
            }

            uint32_t n = g_dump.returnedCount;
            if (n > QCT_DADA_TRACE_CAPACITY) n = QCT_DADA_TRACE_CAPACITY;
            for (uint32_t j = 0; j < n; j++) {
                const qct_dada_trace_entry_t *e = &g_dump.entries[j];
                out_str("      #"); out_dec(e->seq);
                out_str(" "); out_str(event_name(e->event));
                out_str(" a0="); out_hex32(e->arg0);
                out_str(" a1="); out_hex32(e->arg1);
                out_str(" a2="); out_hex32(e->arg2);
                out_str(" st="); out_hex32((uint32_t)e->status);
                out_str("\r\n");
            }
        }

        D3DKMT_CLOSEADAPTER cl = { h };
        D3DKMTCloseAdapter(&cl);
    }

    if (!found) {
        out_str("(No active qcdxkm8750 adapter responded to 0x0000DD87)\r\n");
    }
    FlushFileBuffers(g_out);
    ExitProcess(0);
}
