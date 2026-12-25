/*
 * QcdxTeMon.exe — Lightweight CLI physical TE refresh-rate monitor for qcdxkm8750.sys.
 *
 * Queries QCT_ESCAPE_DADA_DPU_INFO (0x0000DD89) directly via D3DKMTEscape without
 * submitting GPU work or waking DWM/LTPO, and streams live hardware TE frequency
 * (both delta TE edges/sec and instantaneous TE period) to stdout for SSH monitoring.
 *
 * Usage:
 *   QcdxTeMon.exe [-i <ms>] [-n <count>] [-h]
 *     -i <ms>     Sampling interval in milliseconds (default: 1000, range: 100..60000)
 *     -n <count>  Number of samples before exit (default: 0 = continuous until Ctrl+C)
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
extern int32_t WINAPI D3DKMTEscape(const D3DKMT_ESCAPE *pData);
extern int32_t WINAPI D3DKMTCloseAdapter(const D3DKMT_CLOSEADAPTER *pData);

static HANDLE g_out = NULL;
static D3DKMT_ADAPTERINFO g_adapters[32];
static qct_escape_dada_dpu_info_t g_dpu;
static char g_line[512];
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

/* Format fixed-point integer scaled by 10^frac_digits (frac_digits = 1 or 2) */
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
        if (!found && query_dpu(h, &g_dpu)) {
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

static void print_usage(void) {
    put_str("QcdxTeMon - Xiaomi 15 Physical TE Refresh Rate Monitor (CLI)\r\n");
    put_str("Usage: QcdxTeMon.exe [-i <ms>] [-n <count>] [-h]\r\n");
    put_str("  -i <ms>     Sampling interval in ms (default 1000, range 100..60000)\r\n");
    put_str("  -n <count>  Number of samples before exit (default 0 = infinite)\r\n");
    flush_line();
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

void mainCRTStartup(void) {
    g_out = GetStdHandle(STD_OUTPUT_HANDLE);

    uint32_t interval_ms = 1000u;
    uint32_t max_count = 0u;

    const char *cmd = GetCommandLineA();
    if (cmd) {
        /* Skip argv[0] */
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

    LARGE_INTEGER qpf, t_prev, t_now;
    QueryPerformanceFrequency(&qpf);
    QueryPerformanceCounter(&t_prev);
    uint64_t prev_edges = g_dpu.teEdges;
    uint64_t prev_flips = g_dpu.appliedFlips;

    put_str("TIME       TE_EDGE_HZ  TE_PERIOD_HZ  PERIOD_MS   FLIPS/S  MODE   FALLBACK  UBWC_ERR\r\n");
    flush_line();

    uint32_t sample = 0;
    while (max_count == 0u || sample < max_count) {
        Sleep(interval_ms);
        if (!query_dpu(hAdapter, &g_dpu)) {
            put_str("ERROR: D3DKMTEscape(DPU_INFO) failed\r\n");
            flush_line();
            break;
        }
        QueryPerformanceCounter(&t_now);
        uint64_t dt_ticks = (uint64_t)(t_now.QuadPart - t_prev.QuadPart);
        if (dt_ticks == 0) dt_ticks = 1;

        uint64_t d_edges = (g_dpu.teEdges >= prev_edges) ? (g_dpu.teEdges - prev_edges) : 0ULL;
        uint64_t d_flips = (g_dpu.appliedFlips >= prev_flips) ? (g_dpu.appliedFlips - prev_flips) : 0ULL;

        /* Scaled by 10 for 1 decimal place: (delta * 10 * freq + dt/2) / dt */
        uint64_t freq = (uint64_t)qpf.QuadPart;
        uint64_t edge_hz_x10 = (d_edges * 10ULL * freq + dt_ticks / 2ULL) / dt_ticks;
        uint64_t flip_hz_x10 = (d_flips * 10ULL * freq + dt_ticks / 2ULL) / dt_ticks;

        /* Instantaneous period Hz scaled by 100: 1,000,000,000 / tePeriod100ns */
        uint64_t per_hz_x100 = 0;
        uint64_t per_ms_x100 = 0;
        if (g_dpu.tePeriod100ns > 0) {
            per_hz_x100 = (1000000000ULL + g_dpu.tePeriod100ns / 2u) / g_dpu.tePeriod100ns;
            per_ms_x100 = ((uint64_t)g_dpu.tePeriod100ns + 50ULL) / 100ULL;
        }

        SYSTEMTIME st;
        GetLocalTime(&st);
        put_u32_2digit(st.wHour); put_ch(':');
        put_u32_2digit(st.wMinute); put_ch(':');
        put_u32_2digit(st.wSecond);
        put_str("   ");
        put_fixed(edge_hz_x10, 1, 10);
        put_str("  ");
        put_fixed(per_hz_x100, 2, 12);
        put_str("  ");
        put_fixed(per_ms_x100, 2, 9);
        put_str("  ");
        put_fixed(flip_hz_x10, 1, 8);
        put_str("  ");
        put_str(mode_name(g_dpu.dpuEnabled, g_dpu.lastFlipMode));
        put_str("  ");
        put_u64_width(g_dpu.gopFallbacks, 8);
        put_str("  ");
        put_hex32(g_dpu.ubwcErrStatus);
        put_str("\r\n");
        flush_line();

        t_prev = t_now;
        prev_edges = g_dpu.teEdges;
        prev_flips = g_dpu.appliedFlips;
        sample++;
    }

    D3DKMT_CLOSEADAPTER cl = { hAdapter };
    D3DKMTCloseAdapter(&cl);
    ExitProcess(0);
}
