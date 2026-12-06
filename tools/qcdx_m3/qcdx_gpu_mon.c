/*
 * QcdxGpuMon.exe — Lightweight CLI real-time GPU monitor for qcdxkm8750.sys (Adreno 830).
 *
 * Queries hardware static capabilities & live sensors directly from qcdxkm8750.sys via
 * D3DKMTQueryAdapterInfo (UMDRIVERPRIVATE, PHYSICALADAPTERDEVICEIDS, NODEPERFDATA,
 * ADAPTERPERFDATA, ADAPTERPERFDATA_CAPS) and D3DKMTEscape (GPU_STATIC_INFO,
 * GPU_FREQUENCY, DADA_DUMP_TRACE, DADA_DPU_INFO) without submitting GPU work or
 * waking DWM/LTPO.
 *
 * Usage:
 *   QcdxGpuMon.exe [-i <ms>] [-n <count>] [-1] [-q] [-h]
 *     -i <ms>     Sampling interval in milliseconds (default: 1000, range: 100..60000)
 *     -n <count>  Number of samples before exit (default: 0 = continuous until Ctrl+C)
 *     -1          Print static GPU info + single live sample and exit
 *     -q          Quiet header (stream telemetry table only)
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

typedef struct {
    uint32_t PhysicalAdapterIndex;
    uint32_t VendorID;
    uint32_t DeviceID;
    uint32_t SubVendorID;
    uint32_t SubSystemID;
    uint32_t RevisionID;
    uint32_t BusType;
} D3DKMT_QUERY_DEVICE_IDS_LOCAL;

typedef struct {
    uint32_t NodeOrdinal;
    uint32_t PhysicalAdapterIndex;
    uint64_t Frequency;
    uint64_t MaxFrequency;
    uint64_t MaxFrequencyOC;
    uint32_t Voltage;
    uint32_t VoltageMax;
    uint32_t VoltageMaxOC;
    uint32_t Pad0;
    uint64_t MaxTransitionLatency;
} D3DKMT_NODE_PERFDATA_LOCAL;

typedef struct {
    uint32_t PhysicalAdapterIndex;
    uint32_t Pad0;
    uint64_t MemoryFrequency;
    uint64_t MaxMemoryFrequency;
    uint64_t MaxMemoryFrequencyOC;
    uint64_t MemoryBandwidth;
    uint64_t PCIEBandwidth;
    uint32_t FanRPM;
    uint32_t Power;
    uint32_t Temperature; /* deci-Celsius (1 = 0.1 C) */
    uint8_t PowerStateOverride;
    uint8_t Pad1[3];
} D3DKMT_ADAPTER_PERFDATA_LOCAL;

typedef struct {
    uint32_t PhysicalAdapterIndex;
    uint32_t Pad0;
    uint64_t MaxMemoryBandwidth;
    uint64_t MaxPCIEBandwidth;
    uint32_t MaxFanRPM;
    uint32_t TemperatureMax;
    uint32_t TemperatureWarning;
    uint32_t Pad1;
} D3DKMT_ADAPTER_PERFDATACAPS_LOCAL;

#define KMTQAITYPE_UMDRIVERPRIVATE_LOCAL        0u
#define KMTQAITYPE_PHYSICALADAPTERDEVICEIDS_LOC 31u
#define KMTQAITYPE_NODEPERFDATA_LOCAL           61u
#define KMTQAITYPE_ADAPTERPERFDATA_LOCAL        62u
#define KMTQAITYPE_ADAPTERPERFDATA_CAPS_LOCAL   63u

extern int32_t WINAPI D3DKMTEnumAdapters2(D3DKMT_ENUMADAPTERS2 *pData);
extern int32_t WINAPI D3DKMTQueryAdapterInfo(const D3DKMT_QUERYADAPTERINFO *pData);
extern int32_t WINAPI D3DKMTEscape(const D3DKMT_ESCAPE *pData);
extern int32_t WINAPI D3DKMTCloseAdapter(const D3DKMT_CLOSEADAPTER *pData);

static HANDLE g_out = NULL;
static D3DKMT_ADAPTERINFO g_adapters[32];
static qct_umdriverprivate_t g_umd_priv;
static qct_escape_dada_dump_trace_t g_trace;
static qct_escape_dada_dpu_info_t g_dpu;
static uint8_t g_static_buf[sizeof(qct_escape_gpu_static_info_t) + 64u * sizeof(uint64_t)];
static char g_line[1024];
static DWORD g_line_len = 0;

static void zero_mem(void *p, size_t n) {
    uint8_t *b = (uint8_t *)p;
    for (size_t i = 0; i < n; i++) b[i] = 0;
}

static void flush_line(void) {
    if (g_line_len > 0) {
        DWORD written = 0;
        WriteFile(g_out, g_line, g_line_len, &written, NULL);
        g_line_len = 0;
    }
}

static void put_ch(char c) {
    if (g_line_len + 1 < sizeof(g_line)) {
        g_line[g_line_len++] = c;
    }
}

static void put_str(const char *s) {
    while (*s) put_ch(*s++);
}

static void put_pad(const char *s, int width) {
    int len = 0;
    while (s[len]) len++;
    for (int i = len; i < width; i++) put_ch(' ');
    put_str(s);
}

static void put_u64_width(uint64_t v, int width) {
    char tmp[32];
    int n = 0;
    if (v == 0) {
        tmp[n++] = '0';
    } else {
        char rev[32];
        int r = 0;
        while (v > 0) {
            rev[r++] = (char)('0' + (v % 10ULL));
            v /= 10ULL;
        }
        while (r > 0) tmp[n++] = rev[--r];
    }
    tmp[n] = '\0';
    put_pad(tmp, width);
}

static void put_u32_2digit(uint32_t v) {
    put_ch((char)('0' + ((v / 10u) % 10u)));
    put_ch((char)('0' + (v % 10u)));
}

static void put_fixed(uint64_t scaled, int frac_digits, int width) {
    uint64_t div = (frac_digits == 2) ? 100ULL : 10ULL;
    uint64_t whole = scaled / div;
    uint64_t frac = scaled % div;
    char buf[32];
    int n = 0;
    if (whole == 0) {
        buf[n++] = '0';
    } else {
        char rev[24];
        int r = 0;
        while (whole > 0) {
            rev[r++] = (char)('0' + (whole % 10ULL));
            whole /= 10ULL;
        }
        while (r > 0) buf[n++] = rev[--r];
    }
    buf[n++] = '.';
    if (frac_digits == 2) {
        buf[n++] = (char)('0' + ((frac / 10ULL) % 10ULL));
        buf[n++] = (char)('0' + (frac % 10ULL));
    } else {
        buf[n++] = (char)('0' + (frac % 10ULL));
    }
    buf[n] = '\0';
    put_pad(buf, width);
}

static void put_hex32(uint32_t v) {
    static const char hex[] = "0123456789ABCDEF";
    put_str("0x");
    for (int i = 0; i < 8; i++) {
        put_ch(hex[(v >> (28 - i * 4)) & 0xFu]);
    }
}

static int query_adapter_info(D3DKMT_HANDLE h, uint32_t type, void *buf, uint32_t size) {
    D3DKMT_QUERYADAPTERINFO q;
    zero_mem(&q, sizeof(q));
    q.hAdapter = h;
    q.Type = type;
    q.pPrivateDriverData = buf;
    q.PrivateDriverDataSize = size;
    return (D3DKMTQueryAdapterInfo(&q) >= 0) ? 1 : 0;
}

static int query_trace(D3DKMT_HANDLE h, qct_escape_dada_dump_trace_t *out) {
    zero_mem(out, sizeof(*out));
    out->hdr.headerSize = sizeof(qct_escape_header_t);
    out->hdr.escapeCode = QCT_ESCAPE_DADA_DUMP_TRACE;
    out->hdr.status = 0xFFFFFFFFu;
    D3DKMT_ESCAPE esc;
    zero_mem(&esc, sizeof(esc));
    esc.hAdapter = h;
    esc.Type = 0;
    esc.pPrivateDriverData = out;
    esc.PrivateDriverDataSize = sizeof(*out);
    int32_t rc = D3DKMTEscape(&esc);
    return (rc >= 0 && out->hdr.status == 0u) ? 1 : 0;
}

static int query_dpu(D3DKMT_HANDLE h, qct_escape_dada_dpu_info_t *out) {
    zero_mem(out, sizeof(*out));
    out->hdr.headerSize = sizeof(qct_escape_header_t);
    out->hdr.escapeCode = QCT_ESCAPE_DADA_DPU_INFO;
    out->hdr.status = 0xFFFFFFFFu;
    D3DKMT_ESCAPE esc;
    zero_mem(&esc, sizeof(esc));
    esc.hAdapter = h;
    esc.Type = 0;
    esc.pPrivateDriverData = out;
    esc.PrivateDriverDataSize = sizeof(*out);
    int32_t rc = D3DKMTEscape(&esc);
    return (rc >= 0 && out->hdr.status == 0u) ? 1 : 0;
}

static int query_gpu_freq_khz(D3DKMT_HANDLE h, uint32_t *curKhz, uint32_t *maxKhz) {
    qct_escape_gpu_frequency_t f;
    zero_mem(&f, sizeof(f));
    f.header.headerSize = sizeof(qct_escape_header_t);
    f.header.escapeCode = QCT_ESCAPE_GET_GPU_FREQUENCY;
    f.header.status = 0xFFFFFFFFu;
    f.inStructSize = 12u;
    f.outStructSize = 16u;
    D3DKMT_ESCAPE esc;
    zero_mem(&esc, sizeof(esc));
    esc.hAdapter = h;
    esc.Type = 0;
    esc.pPrivateDriverData = &f;
    esc.PrivateDriverDataSize = sizeof(f);
    if (D3DKMTEscape(&esc) >= 0 && f.header.status == 0u && f.curFreqKhz > 0ULL) {
        if (curKhz) *curKhz = (uint32_t)f.curFreqKhz;
        if (maxKhz && f.maxOrLastFreqKhz > 0ULL) *maxKhz = (uint32_t)f.maxOrLastFreqKhz;
        return 1;
    }

    D3DKMT_NODE_PERFDATA_LOCAL np;
    zero_mem(&np, sizeof(np));
    np.NodeOrdinal = 0u;
    np.PhysicalAdapterIndex = 0u;
    if (query_adapter_info(h, KMTQAITYPE_NODEPERFDATA_LOCAL, &np, sizeof(np)) && np.Frequency > 0ULL) {
        if (curKhz) *curKhz = (uint32_t)(np.Frequency / 1000ULL);
        if (maxKhz && np.MaxFrequency > 0ULL) *maxKhz = (uint32_t)(np.MaxFrequency / 1000ULL);
        return 1;
    }
    return 0;
}

static uint32_t query_gpu_opp_table(D3DKMT_HANDLE h, uint32_t *levelsKhz, uint32_t cap,
                                    uint32_t *minKhzOut, uint32_t *maxKhzOut) {
    zero_mem(g_static_buf, sizeof(g_static_buf));
    qct_escape_gpu_static_info_t *s = (qct_escape_gpu_static_info_t *)g_static_buf;
    s->header.headerSize = sizeof(qct_escape_header_t);
    s->header.escapeCode = QCT_ESCAPE_GET_GPU_STATIC_INFO;
    s->header.status = 0xFFFFFFFFu;
    s->numLevels = 0u;

    D3DKMT_ESCAPE esc;
    zero_mem(&esc, sizeof(esc));
    esc.hAdapter = h;
    esc.Type = 0;
    esc.pPrivateDriverData = s;
    esc.PrivateDriverDataSize = sizeof(qct_escape_gpu_static_info_t);
    if (D3DKMTEscape(&esc) < 0 || s->header.status != 0u) return 0u;

    if (minKhzOut) *minKhzOut = s->minFreqKhz;
    if (maxKhzOut) *maxKhzOut = s->maxFreqKhz;
    uint32_t count = (uint32_t)s->freqKhz[0];
    if (count == 0u || count > 64u) return 0u;

    zero_mem(g_static_buf, sizeof(g_static_buf));
    s->header.headerSize = sizeof(qct_escape_header_t);
    s->header.escapeCode = QCT_ESCAPE_GET_GPU_STATIC_INFO;
    s->header.status = 0xFFFFFFFFu;
    s->numLevels = count;

    uint32_t reqSize = (uint32_t)(offsetof(qct_escape_gpu_static_info_t, freqKhz) +
                                  count * sizeof(uint64_t));
    if (reqSize > sizeof(g_static_buf)) return 0u;
    esc.PrivateDriverDataSize = reqSize;
    if (D3DKMTEscape(&esc) < 0 || s->header.status != 0u) return 0u;

    uint32_t n = (s->outNumLevels < cap) ? s->outNumLevels : cap;
    for (uint32_t i = 0; i < n; i++) {
        levelsKhz[i] = (uint32_t)s->freqKhz[i];
    }
    return n;
}

static int query_gpu_temp_deci_c(D3DKMT_HANDLE h, uint32_t *deciC) {
    D3DKMT_ADAPTER_PERFDATA_LOCAL ap;
    zero_mem(&ap, sizeof(ap));
    ap.PhysicalAdapterIndex = 0u;
    if (query_adapter_info(h, KMTQAITYPE_ADAPTERPERFDATA_LOCAL, &ap, sizeof(ap))) {
        if (deciC) *deciC = ap.Temperature;
        return 1;
    }
    return 0;
}

static D3DKMT_HANDLE find_qcdx_adapter(void) {
    D3DKMT_ENUMADAPTERS2 en;
    zero_mem(&en, sizeof(en));
    if (D3DKMTEnumAdapters2(&en) < 0 || en.NumAdapters == 0) {
        return 0;
    }
    if (en.NumAdapters > 32) en.NumAdapters = 32;
    en.pAdapters = g_adapters;
    if (D3DKMTEnumAdapters2(&en) < 0) {
        return 0;
    }
    D3DKMT_HANDLE found = 0;
    for (uint32_t i = 0; i < en.NumAdapters; i++) {
        D3DKMT_HANDLE h = g_adapters[i].hAdapter;
        if (!found && query_trace(h, &g_trace)) {
            found = h;
        } else {
            D3DKMT_CLOSEADAPTER cl = { h };
            D3DKMTCloseAdapter(&cl);
        }
    }
    return found;
}

static uint32_t parse_u32(const char **pp) {
    const char *p = *pp;
    while (*p == ' ' || *p == '\t') p++;
    uint32_t v = 0;
    while (*p >= '0' && *p <= '9') {
        v = v * 10u + (uint32_t)(*p - '0');
        p++;
    }
    *pp = p;
    return v;
}

static const char *mode_name(uint32_t enabled, uint32_t mode) {
    if (!enabled) return "GOP  ";
    switch (mode) {
    case 2:  return "UBWC5";
    case 3:  return "TILE ";
    case 1:  return "LIN  ";
    default: return "GOP  ";
    }
}

static void print_usage(void) {
    put_str("QcdxGpuMon - Xiaomi 15 Adreno 830 Real-Time GPU Monitor (CLI)\r\n");
    put_str("Usage: QcdxGpuMon.exe [-i <ms>] [-n <count>] [-1] [-q] [-h]\r\n");
    put_str("  -i <ms>     Sampling interval in ms (default 1000, range 100..60000)\r\n");
    put_str("  -n <count>  Number of samples before exit (default 0 = infinite)\r\n");
    put_str("  -1          Show static GPU info + 1 live sample and exit\r\n");
    put_str("  -q          Quiet static header (stream live table only)\r\n");
    flush_line();
}

static void print_static_info(D3DKMT_HANDLE h, uint32_t *maxKhzOut) {
    D3DKMT_QUERY_DEVICE_IDS_LOCAL ids;
    zero_mem(&ids, sizeof(ids));
    int has_ids = query_adapter_info(h, KMTQAITYPE_PHYSICALADAPTERDEVICEIDS_LOC, &ids, sizeof(ids));

    zero_mem(&g_umd_priv, sizeof(g_umd_priv));
    int has_priv = query_adapter_info(h, KMTQAITYPE_UMDRIVERPRIVATE_LOCAL, &g_umd_priv, sizeof(g_umd_priv));

    D3DKMT_ADAPTER_PERFDATACAPS_LOCAL pcaps;
    zero_mem(&pcaps, sizeof(pcaps));
    int has_pcaps = query_adapter_info(h, KMTQAITYPE_ADAPTERPERFDATA_CAPS_LOCAL, &pcaps, sizeof(pcaps));

    uint32_t opp[64];
    uint32_t oppMin = 0u, oppMax = 0u;
    uint32_t oppCount = query_gpu_opp_table(h, opp, 64u, &oppMin, &oppMax);

    int has_dpu = query_dpu(h, &g_dpu);

    uint32_t maxKhz = oppMax;
    if (!maxKhz && has_priv && g_umd_priv.gpuMaxFreqKhz) maxKhz = g_umd_priv.gpuMaxFreqKhz;
    if (!maxKhz) maxKhz = 1100000u;
    if (maxKhzOut) *maxKhzOut = maxKhz;

    put_str("================ Xiaomi 15 Adreno 830 GPU Monitor (qcdxkm8750) ================\r\n");
    put_str("GPU     : Qualcomm Adreno 830 (SM8750-AB) | ");
    if (has_ids) {
        put_str("Vendor="); put_hex32(ids.VendorID);
        put_str(" Dev="); put_hex32(ids.DeviceID);
    } else {
        put_str("Vendor=QCOM");
    }
    put_str("\r\n");
    flush_line();

    if (has_priv) {
        put_str("Silicon : ChipId="); put_hex32(g_umd_priv.engines[0].chipId);
        put_str(" RevId="); put_hex32(g_umd_priv.engines[0].chipRevId);
        put_str(" | Pipes="); put_u64_width(g_umd_priv.numShaderPipes, 1);
        put_str(" CoreMask="); put_hex32(g_umd_priv.shaderCoreMask);
        put_str(" | HBB="); put_u64_width(g_umd_priv.highestBankBit, 1);
        put_str("\r\n");
        flush_line();

        put_str("Memory  : GMEM="); put_u64_width(g_umd_priv.gmemSizeBytes / (1024u * 1024u), 1);
        put_str(" MiB | SysRAM="); put_u64_width(g_umd_priv.systemMemSizeMb, 1);
        put_str(" MiB | GPUVA=39-bit SMMUv2 | WDDM=");
        put_u64_width(g_umd_priv.wddmVersion / 100u, 1);
        put_ch('.');
        put_u64_width((g_umd_priv.wddmVersion % 100u) / 10u, 1);
        put_str("\r\n");
        flush_line();
    }

    if (oppCount > 0u) {
        put_str("Clocks  : ");
        put_u64_width(oppMin / 1000u, 1);
        put_str(" - ");
        put_u64_width(oppMax / 1000u, 1);
        put_str(" MHz (");
        put_u64_width(oppCount, 1);
        put_str(" OPPs:");
        for (uint32_t i = 0; i < oppCount; i++) {
            put_ch(' ');
            put_u64_width(opp[i] / 1000u, 1);
        }
        put_str(")\r\n");
        flush_line();
    }

    if (has_pcaps || has_dpu) {
        put_str("Limits  : ");
        if (has_pcaps) {
            put_str("TempWarn="); put_fixed(pcaps.TemperatureWarning, 1, 1);
            put_str("C TempMax="); put_fixed(pcaps.TemperatureMax, 1, 1);
            put_str("C");
        }
        if (has_dpu) {
            if (has_pcaps) put_str(" | ");
            put_str("DPU="); put_hex32(g_dpu.hwVersion);
            put_str(" UBWC="); put_str(g_dpu.dpuUbwcEnabled ? "5.0" : "OFF");
            put_str(" Seg1="); put_u64_width(g_dpu.segmentSize / (1024ULL * 1024ULL), 1);
            put_str("MiB");
        }
        put_str("\r\n");
        flush_line();
    }
}

void mainCRTStartup(void) {
    g_out = GetStdHandle(STD_OUTPUT_HANDLE);

    uint32_t interval_ms = 1000u;
    uint32_t max_count = 0u;
    int quiet = 0;

    const char *cmd = GetCommandLineA();
    if (cmd) {
        if (*cmd == '"') {
            cmd++;
            while (*cmd && *cmd != '"') cmd++;
            if (*cmd == '"') cmd++;
        } else {
            while (*cmd && *cmd != ' ' && *cmd != '\t') cmd++;
        }
        while (*cmd) {
            while (*cmd == ' ' || *cmd == '\t') cmd++;
            if (!*cmd) break;
            if (cmd[0] == '-' && (cmd[1] == 'h' || cmd[1] == '?')) {
                print_usage();
                ExitProcess(0);
            } else if (cmd[0] == '-' && cmd[1] == '-' && cmd[2] == 'h') {
                print_usage();
                ExitProcess(0);
            } else if (cmd[0] == '-' && cmd[1] == '1' && (cmd[2] == '\0' || cmd[2] == ' ' || cmd[2] == '\t')) {
                cmd += 2;
                max_count = 1u;
                interval_ms = 250u;
            } else if (cmd[0] == '-' && cmd[1] == 'q' && (cmd[2] == '\0' || cmd[2] == ' ' || cmd[2] == '\t')) {
                cmd += 2;
                quiet = 1;
            } else if (cmd[0] == '-' && cmd[1] == 'i' && (cmd[2] == ' ' || cmd[2] == '\t' || (cmd[2] >= '0' && cmd[2] <= '9'))) {
                cmd += 2;
                interval_ms = parse_u32(&cmd);
            } else if (cmd[0] == '-' && cmd[1] == 'n' && (cmd[2] == ' ' || cmd[2] == '\t' || (cmd[2] >= '0' && cmd[2] <= '9'))) {
                cmd += 2;
                max_count = parse_u32(&cmd);
            } else {
                while (*cmd && *cmd != ' ' && *cmd != '\t') cmd++;
            }
        }
    }
    if (interval_ms < 100u) interval_ms = 100u;
    if (interval_ms > 60000u) interval_ms = 60000u;

    D3DKMT_HANDLE hAdapter = find_qcdx_adapter();
    if (!hAdapter) {
        put_str("ERROR: qcdxkm8750 adapter not found (is qcdxkm8750.sys running?)\r\n");
        flush_line();
        ExitProcess(1);
    }

    uint32_t maxKhz = 1100000u;
    if (!quiet) {
        print_static_info(hAdapter, &maxKhz);
    } else {
        uint32_t opp[64], oMin = 0u, oMax = 0u;
        if (query_gpu_opp_table(hAdapter, opp, 64u, &oMin, &oMax) && oMax > 0u) {
            maxKhz = oMax;
        }
    }

    LARGE_INTEGER qpf, t_prev, t_now;
    QueryPerformanceFrequency(&qpf);
    QueryPerformanceCounter(&t_prev);

    (VOID)query_trace(hAdapter, &g_trace);
    int has_dpu = query_dpu(hAdapter, &g_dpu);

    uint32_t prev_submit = g_trace.submitCount;
    uint32_t prev_alloc = g_trace.allocCount;
    uint64_t prev_flips = has_dpu ? g_dpu.appliedFlips : 0ULL;
    uint64_t prev_edges = has_dpu ? g_dpu.teEdges : 0ULL;

    put_str("Time      State   Clock   Clk%    Temp   Sub/s  Alc/s   Flp/s    TE_Hz   Mode  Flt  UErr\r\n");
    put_str("--------  -----  -------  ----  ------  ------  -----  ------  -------  -----  ---  ----\r\n");
    flush_line();

    uint32_t sample = 0u;
    while (max_count == 0u || sample < max_count) {
        Sleep(interval_ms);
        QueryPerformanceCounter(&t_now);
        uint64_t dt_us = 0ULL;
        if (qpf.QuadPart > 0 && t_now.QuadPart > t_prev.QuadPart) {
            dt_us = ((uint64_t)(t_now.QuadPart - t_prev.QuadPart) * 1000000ULL) / (uint64_t)qpf.QuadPart;
        }
        if (dt_us == 0ULL) dt_us = (uint64_t)interval_ms * 1000ULL;

        if (!query_trace(hAdapter, &g_trace)) {
            put_str("ERROR: D3DKMTEscape(DUMP_TRACE) failed\r\n");
            flush_line();
            break;
        }
        has_dpu = query_dpu(hAdapter, &g_dpu);

        uint32_t curKhz = 0u, liveMaxKhz = maxKhz;
        (VOID)query_gpu_freq_khz(hAdapter, &curKhz, &liveMaxKhz);
        if (liveMaxKhz > maxKhz) maxKhz = liveMaxKhz;

        uint32_t tempDeciC = 0u;
        int has_temp = query_gpu_temp_deci_c(hAdapter, &tempDeciC);

        uint32_t d_submit = (g_trace.submitCount >= prev_submit) ? (g_trace.submitCount - prev_submit) : 0u;
        uint32_t d_alloc = (g_trace.allocCount >= prev_alloc) ? (g_trace.allocCount - prev_alloc) : 0u;
        uint64_t d_flips = (has_dpu && g_dpu.appliedFlips >= prev_flips) ? (g_dpu.appliedFlips - prev_flips) : 0ULL;
        uint64_t d_edges = (has_dpu && g_dpu.teEdges >= prev_edges) ? (g_dpu.teEdges - prev_edges) : 0ULL;

        uint64_t sub_per_s = ((uint64_t)d_submit * 1000000ULL + dt_us / 2ULL) / dt_us;
        uint64_t alc_per_s = ((uint64_t)d_alloc * 1000000ULL + dt_us / 2ULL) / dt_us;
        uint64_t flp_x10 = (d_flips * 10000000ULL + dt_us / 2ULL) / dt_us;
        uint64_t te_x10 = (d_edges * 10000000ULL + dt_us / 2ULL) / dt_us;
        uint64_t clk_pct = (maxKhz > 0u) ? (((uint64_t)curKhz * 100ULL + maxKhz / 2u) / maxKhz) : 0ULL;
        if (clk_pct > 100ULL) clk_pct = 100ULL;

        SYSTEMTIME st;
        GetLocalTime(&st);
        put_u32_2digit(st.wHour);
        put_ch(':');
        put_u32_2digit(st.wMinute);
        put_ch(':');
        put_u32_2digit(st.wSecond);

        put_str("  ");
        put_str(g_trace.gpuOnline ? "ON   " : "OFF  ");

        put_str("  ");
        put_u64_width(curKhz / 1000u, 4);
        put_str("MHz");

        put_str("  ");
        put_u64_width(clk_pct, 3);
        put_ch('%');

        put_str("  ");
        if (has_temp && tempDeciC > 0u && tempDeciC < 2000u) {
            put_fixed(tempDeciC, 1, 5);
            put_ch('C');
        } else {
            put_str("   N/A");
        }

        put_str("  ");
        put_u64_width(sub_per_s, 6);

        put_str("  ");
        put_u64_width(alc_per_s, 5);

        put_str("  ");
        put_fixed(flp_x10, 1, 6);

        put_str("  ");
        if (has_dpu) {
            put_fixed(te_x10, 1, 7);
        } else {
            put_str("    N/A");
        }

        put_str("  ");
        put_str(has_dpu ? mode_name(g_dpu.dpuEnabled, g_dpu.lastFlipMode) : "N/A  ");

        put_str("  ");
        put_u64_width(g_trace.faultCount, 3);

        put_str("  ");
        if (has_dpu) {
            put_u64_width(g_dpu.ubwcErrStatus, 4);
        } else {
            put_str("   0");
        }

        put_str("\r\n");
        flush_line();

        t_prev = t_now;
        prev_submit = g_trace.submitCount;
        prev_alloc = g_trace.allocCount;
        if (has_dpu) {
            prev_flips = g_dpu.appliedFlips;
            prev_edges = g_dpu.teEdges;
        }
        sample++;
    }

    D3DKMT_CLOSEADAPTER cl = { hAdapter };
    D3DKMTCloseAdapter(&cl);
    ExitProcess(0);
}
