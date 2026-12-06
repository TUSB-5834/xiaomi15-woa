/*
 * QcdxPanelCtl.exe — Lightweight CLI panel HBM / DC-dimming / DPU12 DSPP color control tool.
 *
 * Speaks the Xiaomi15Display protocol (C:\ProgramData\Xiaomi15Display\config.bin &
 * status.bin) implemented by qcdxkm8750.sys (31.0.8750.79+) and dada_adreno.
 *
 * Usage:
 *   QcdxPanelCtl.exe [status]         Show live panel & hardware color status
 *   QcdxPanelCtl.exe dc on|off        Toggle DC dimming (0x6c bit 1)
 *   QcdxPanelCtl.exe hbm <0..100>     Set HBM boost % (0=OFF, 1..100=ON)
 *   QcdxPanelCtl.exe cct <3000..8000> Set color temperature in Kelvin (6500=neutral)
 *   QcdxPanelCtl.exe sat <0..150>     Set saturation % (0=B&W, 100=neutral, 150=vivid)
 *   QcdxPanelCtl.exe dither on|off    Toggle DPU12 PingPong 8-bit hardware dither
 *   QcdxPanelCtl.exe reset            Reset color matrix/LUT/HBM to neutral (keeps DC)
 */

#include <stddef.h>
#include <stdint.h>

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

void *memset(void *dst, int c, size_t n) {
    uint8_t *p = (uint8_t *)dst;
    for (size_t i = 0; i < n; i++) p[i] = (uint8_t)c;
    return dst;
}

#include "color-config.h"

static HANDLE g_out = NULL;
static char g_buf[2048];
static DWORD g_len = 0;
static DADA_COLOR_CONFIG g_cfg;
static DADA_COLOR_STATUS g_st;

static const char *kDirPath = "C:\\ProgramData\\Xiaomi15Display";
static const char *kCfgPath = "C:\\ProgramData\\Xiaomi15Display\\config.bin";
static const char *kStPath  = "C:\\ProgramData\\Xiaomi15Display\\status.bin";

static void flush_out(void) {
    if (g_len > 0) {
        DWORD w = 0;
        WriteFile(g_out, g_buf, g_len, &w, NULL);
        g_len = 0;
    }
}

static void put_ch(char c) {
    if (g_len + 1 < sizeof(g_buf)) g_buf[g_len++] = c;
}

static void put_str(const char *s) {
    while (*s) put_ch(*s++);
}

static void put_u32(uint32_t v) {
    char tmp[16];
    int n = 0;
    if (v == 0) {
        put_ch('0');
        return;
    }
    while (v > 0) {
        tmp[n++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (n--) put_ch(tmp[n]);
}

static void put_hex32(uint32_t v) {
    static const char hex[] = "0123456789ABCDEF";
    put_str("0x");
    for (int i = 0; i < 8; i++) put_ch(hex[(v >> (28 - i * 4)) & 0xFu]);
}

static uint32_t float_bits(float f) {
    union { float f; uint32_t u; } v;
    v.f = f;
    return v.u;
}

static int read_file_exact(const char *path, void *dst, DWORD size) {
    HANDLE h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    DWORD got = 0;
    BOOL ok = ReadFile(h, dst, size, &got, NULL);
    CloseHandle(h);
    return (ok && got == size) ? 1 : 0;
}

static int write_file_exact(const char *path, const void *src, DWORD size) {
    CreateDirectoryA(kDirPath, NULL);
    HANDLE h = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    DWORD put = 0;
    BOOL ok = WriteFile(h, src, size, &put, NULL);
    CloseHandle(h);
    return (ok && put == size) ? 1 : 0;
}

static int eq_ci(const char *a, const char *b) {
    while (*a && *b) {
        char ca = (*a >= 'A' && *a <= 'Z') ? (char)(*a + 32) : *a;
        char cb = (*b >= 'A' && *b <= 'Z') ? (char)(*b + 32) : *b;
        if (ca != cb) return 0;
        a++; b++;
    }
    return (*a == '\0' && *b == '\0');
}

static const char *next_tok(const char **pp, char *dst, size_t max_len) {
    const char *p = *pp;
    while (*p == ' ' || *p == '\t') p++;
    if (!*p) {
        *pp = p;
        return NULL;
    }
    size_t n = 0;
    if (*p == '"') {
        p++;
        while (*p && *p != '"') {
            if (n + 1 < max_len) dst[n++] = *p;
            p++;
        }
        if (*p == '"') p++;
    } else {
        while (*p && *p != ' ' && *p != '\t') {
            if (n + 1 < max_len) dst[n++] = *p;
            p++;
        }
    }
    dst[n] = '\0';
    *pp = p;
    return dst;
}

static int parse_u32_strict(const char *s, uint32_t *out) {
    if (!s || !*s) return 0;
    uint32_t v = 0;
    while (*s) {
        if (*s < '0' || *s > '9') return 0;
        v = v * 10u + (uint32_t)(*s - '0');
        s++;
    }
    *out = v;
    return 1;
}

/* Smooth CCT sRGB-domain RGB gains for 3000K..8000K (6500K = 1.0, 1.0, 1.0) */
static void compute_cct_gains(uint32_t k, float *gr, float *gg, float *gb) {
    static const struct { uint32_t k; float r, g, b; } tbl[] = {
        { 3000u, 1.000f, 0.810f, 0.560f },
        { 4000u, 1.000f, 0.880f, 0.720f },
        { 5000u, 1.000f, 0.938f, 0.855f },
        { 6500u, 1.000f, 1.000f, 1.000f },
        { 7500u, 0.955f, 0.985f, 1.000f },
        { 8000u, 0.930f, 0.975f, 1.000f },
    };
    if (k <= 3000u) { *gr = tbl[0].r; *gg = tbl[0].g; *gb = tbl[0].b; return; }
    if (k >= 8000u) { *gr = tbl[5].r; *gg = tbl[5].g; *gb = tbl[5].b; return; }
    for (int i = 0; i < 5; i++) {
        if (k >= tbl[i].k && k <= tbl[i + 1].k) {
            float t = (float)(k - tbl[i].k) / (float)(tbl[i + 1].k - tbl[i].k);
            *gr = tbl[i].r + (tbl[i + 1].r - tbl[i].r) * t;
            *gg = tbl[i].g + (tbl[i + 1].g - tbl[i].g) * t;
            *gb = tbl[i].b + (tbl[i + 1].b - tbl[i].b) * t;
            return;
        }
    }
    *gr = 1.0f; *gg = 1.0f; *gb = 1.0f;
}

static void rebuild_sdr_matrix(DADA_COLOR_CONFIG *cfg) {
    uint32_t k = cfg->ColorTempK ? cfg->ColorTempK : 6500u;
    uint32_t satPct = cfg->SaturationPct;
    if (satPct > 150u) satPct = 150u;
    float gr, gg, gb;
    compute_cct_gains(k, &gr, &gg, &gb);
    float sat = (float)satPct * 0.01f;
    float lr = 0.2126f * (1.0f - sat);
    float lg = 0.7152f * (1.0f - sat);
    float lb = 0.0722f * (1.0f - sat);

    cfg->SdrMatrix[0]  = float_bits(gr * (lr + sat));
    cfg->SdrMatrix[1]  = float_bits(gr * lg);
    cfg->SdrMatrix[2]  = float_bits(gr * lb);
    cfg->SdrMatrix[3]  = 0u;
    cfg->SdrMatrix[4]  = float_bits(gg * lr);
    cfg->SdrMatrix[5]  = float_bits(gg * (lg + sat));
    cfg->SdrMatrix[6]  = float_bits(gg * lb);
    cfg->SdrMatrix[7]  = 0u;
    cfg->SdrMatrix[8]  = float_bits(gb * lr);
    cfg->SdrMatrix[9]  = float_bits(gb * lg);
    cfg->SdrMatrix[10] = float_bits(gb * (lb + sat));
    cfg->SdrMatrix[11] = 0u;

    if (k != 6500u || satPct != 100u) {
        cfg->Flags |= DADA_COLOR_FLAG_MATRIX;
    } else {
        cfg->Flags &= ~DADA_COLOR_FLAG_MATRIX;
    }
}

static void print_status(void) {
    int has_st = read_file_exact(kStPath, &g_st, sizeof(g_st)) &&
                 g_st.Magic == DADA_STATUS_MAGIC && g_st.Version == DADA_COLOR_VERSION;
    int has_cfg = read_file_exact(kCfgPath, &g_cfg, sizeof(g_cfg)) &&
                  g_cfg.Magic == DADA_COLOR_MAGIC && g_cfg.Version == DADA_COLOR_VERSION;

    if (has_st) {
        put_str("PanelStatus: Brightness="); put_u32(g_st.BrightnessPct); put_str("%");
        put_str(" DBV="); put_u32(g_st.PanelDbv);
        put_str(" PeakNits="); put_u32(g_st.EffectivePeakNits);
        put_str(" HBM="); put_str(g_st.HbmActive ? "ON" : "OFF");
        put_str(" DC="); put_str(g_st.DcDimmingActive ? "ON" : "OFF");
        put_str(" DpuColor="); put_str(g_st.ComputeActive ? "ON" : "OFF");
        put_str(" AppliedGen="); put_u32(g_st.AppliedGeneration);
        put_str(" Flags="); put_hex32(g_st.ActiveFlags);
        put_str("\r\n");
    } else {
        put_str("PanelStatus: status.bin not available yet (wait ~15s after boot)\r\n");
    }

    if (has_cfg) {
        put_str("PanelConfig: Gen="); put_u32(g_cfg.Generation);
        put_str(" CCT="); put_u32(g_cfg.ColorTempK); put_str("K");
        put_str(" Sat="); put_u32(g_cfg.SaturationPct); put_str("%");
        put_str(" VideoHBM="); put_str((g_cfg.Flags & DADA_COLOR_FLAG_VIDEO_HBM) ? "ON" : "OFF");
        put_str(" VideoBoost="); put_u32(g_cfg.VideoBoostPct); put_str("%");
        put_str(" DC="); put_str((g_cfg.Flags & DADA_COLOR_FLAG_DC_DIM) ? "ON" : "OFF");
        put_str(" Dither="); put_str((g_cfg.Flags & DADA_COLOR_FLAG_DITHER) ? "ON" : "OFF");
        put_str(" Flags="); put_hex32(g_cfg.Flags);
        put_str("\r\n");
    } else {
        put_str("PanelConfig: config.bin not present\r\n");
    }
    flush_out();
}

static void print_usage(void) {
    put_str("QcdxPanelCtl - Xiaomi 15 Panel HBM, DC-Dimming & DPU12 Hardware Color CLI\r\n");
    put_str("Usage:\r\n");
    put_str("  QcdxPanelCtl.exe [status]         Show live panel & hardware color status\r\n");
    put_str("  QcdxPanelCtl.exe dc on|off        Toggle DC dimming (0x6c bit 1)\r\n");
    put_str("  QcdxPanelCtl.exe hbm <0..100>     Set HBM boost % (0=OFF, 1..100=ON)\r\n");
    put_str("  QcdxPanelCtl.exe cct <3000..8000> Set color temperature K (6500=neutral)\r\n");
    put_str("  QcdxPanelCtl.exe sat <0..150>     Set saturation % (0=B&W, 100=neutral)\r\n");
    put_str("  QcdxPanelCtl.exe dither on|off    Toggle DPU12 PP 8-bit hardware dither\r\n");
    put_str("  QcdxPanelCtl.exe reset            Reset color/HBM to neutral (keeps DC)\r\n");
    flush_out();
}

static void load_or_init_cfg(void) {
    if (!read_file_exact(kCfgPath, &g_cfg, sizeof(g_cfg)) ||
        g_cfg.Magic != DADA_COLOR_MAGIC || g_cfg.Version != DADA_COLOR_VERSION) {
        DadaColorInitDefault(&g_cfg);
        g_cfg.Flags |= DADA_COLOR_FLAG_DC_DIM;
        g_cfg.Generation = 1u;
    }
}

static void commit_and_wait(void) {
    g_cfg.Generation++;
    if (!write_file_exact(kCfgPath, &g_cfg, sizeof(g_cfg))) {
        put_str("ERROR: failed to write config.bin\r\n");
        flush_out();
        ExitProcess(1);
    }
    for (int i = 0; i < 20; i++) {
        Sleep(100);
        if (read_file_exact(kStPath, &g_st, sizeof(g_st)) &&
            g_st.Magic == DADA_STATUS_MAGIC && g_st.AppliedGeneration == g_cfg.Generation) {
            break;
        }
    }
    print_status();
}

void mainCRTStartup(void) {
    g_out = GetStdHandle(STD_OUTPUT_HANDLE);
    const char *p = GetCommandLineA();
    char tok0[128], tok1[64], tok2[64];
    (void)next_tok(&p, tok0, sizeof(tok0));
    const char *a1 = next_tok(&p, tok1, sizeof(tok1));
    const char *a2 = next_tok(&p, tok2, sizeof(tok2));

    if (!a1 || eq_ci(a1, "status")) {
        print_status();
        ExitProcess(0);
    }
    if (eq_ci(a1, "-h") || eq_ci(a1, "--help") || eq_ci(a1, "help")) {
        print_usage();
        ExitProcess(0);
    }

    if (eq_ci(a1, "reset")) {
        load_or_init_cfg();
        uint32_t keepDc = g_cfg.Flags & DADA_COLOR_FLAG_DC_DIM;
        uint32_t prevGen = g_cfg.Generation;
        DadaColorInitDefault(&g_cfg);
        g_cfg.Flags |= keepDc;
        g_cfg.Generation = prevGen;
        commit_and_wait();
        ExitProcess(0);
    }

    if (eq_ci(a1, "dc") && a2) {
        int en = -1;
        if (eq_ci(a2, "on") || eq_ci(a2, "1")) en = 1;
        else if (eq_ci(a2, "off") || eq_ci(a2, "0")) en = 0;
        if (en < 0) { print_usage(); ExitProcess(1); }
        load_or_init_cfg();
        if (en) g_cfg.Flags |= DADA_COLOR_FLAG_DC_DIM;
        else g_cfg.Flags &= ~DADA_COLOR_FLAG_DC_DIM;
        commit_and_wait();
        ExitProcess(0);
    }

    if (eq_ci(a1, "dither") && a2) {
        int en = -1;
        if (eq_ci(a2, "on") || eq_ci(a2, "1")) en = 1;
        else if (eq_ci(a2, "off") || eq_ci(a2, "0")) en = 0;
        if (en < 0) { print_usage(); ExitProcess(1); }
        load_or_init_cfg();
        if (en) g_cfg.Flags |= DADA_COLOR_FLAG_DITHER;
        else g_cfg.Flags &= ~DADA_COLOR_FLAG_DITHER;
        commit_and_wait();
        ExitProcess(0);
    }

    if (eq_ci(a1, "hbm") && a2) {
        uint32_t pct = 0;
        if (eq_ci(a2, "off")) pct = 0;
        else if (!parse_u32_strict(a2, &pct) || pct > 100u) { print_usage(); ExitProcess(1); }
        load_or_init_cfg();
        if (pct > 0u) {
            g_cfg.Flags |= DADA_COLOR_FLAG_VIDEO_HBM;
            g_cfg.VideoBoostPct = pct;
        } else {
            g_cfg.Flags &= ~DADA_COLOR_FLAG_VIDEO_HBM;
            g_cfg.VideoBoostPct = 0u;
        }
        commit_and_wait();
        ExitProcess(0);
    }

    if (eq_ci(a1, "cct") && a2) {
        uint32_t k = 6500u;
        if (!parse_u32_strict(a2, &k) || k < 3000u || k > 8000u) { print_usage(); ExitProcess(1); }
        load_or_init_cfg();
        g_cfg.ColorTempK = k;
        rebuild_sdr_matrix(&g_cfg);
        commit_and_wait();
        ExitProcess(0);
    }

    if (eq_ci(a1, "sat") && a2) {
        uint32_t s = 100u;
        if (!parse_u32_strict(a2, &s) || s > 150u) { print_usage(); ExitProcess(1); }
        load_or_init_cfg();
        g_cfg.SaturationPct = s;
        rebuild_sdr_matrix(&g_cfg);
        commit_and_wait();
        ExitProcess(0);
    }

    print_usage();
    ExitProcess(1);
}
