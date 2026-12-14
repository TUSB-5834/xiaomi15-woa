/*
 * QcdxVirtDisp.exe — Native KMD Virtual DisplayPort (Target 1) hotplug & status CLI.
 *
 * Usage:
 *   QcdxVirtDisp.exe [status]                     Show Target 1 virtual display & OLED panel status
 *   QcdxVirtDisp.exe on [width height [hz]]       Hotplug-connect Target 1 (optional preferred custom mode)
 *   QcdxVirtDisp.exe off                          Unplug Target 1 virtual display
 *   QcdxVirtDisp.exe stream [width height [hz]]   Connect Target 1 + switch to Second Screen Only (OLED off)
 *   QcdxVirtDisp.exe extend [width height [hz]]   Connect Target 1 + switch to Extended desktop
 *   QcdxVirtDisp.exe restore                      Switch back to Internal Only (OLED on) + unplug Target 1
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
    uint32_t Type;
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

static void zero_mem(void *dst, size_t n) {
    uint8_t *p = (uint8_t *)dst;
    for (size_t i = 0; i < n; i++) p[i] = 0;
}

static void copy_mem(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
}

static void out_str(const char *s) {
    DWORD len = 0;
    while (s[len]) len++;
    DWORD w = 0;
    WriteFile(g_out, s, len, &w, NULL);
}

static void out_u64(uint64_t v) {
    char buf[24];
    int i = 0;
    if (v == 0) {
        buf[i++] = '0';
    } else {
        char rev[24];
        int r = 0;
        while (v > 0 && r < 22) {
            rev[r++] = (char)('0' + (v % 10ULL));
            v /= 10ULL;
        }
        while (r > 0) buf[i++] = rev[--r];
    }
    buf[i] = '\0';
    out_str(buf);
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

static uint32_t parse_u32(const char *s) {
    uint32_t v = 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10u + (uint32_t)(*s - '0');
        s++;
    }
    return v;
}

static const char *next_arg(const char **pp, char *dst, size_t cap) {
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
            if (n + 1 < cap) dst[n++] = *p;
            p++;
        }
        if (*p == '"') p++;
    } else {
        while (*p && *p != ' ' && *p != '\t') {
            if (n + 1 < cap) dst[n++] = *p;
            p++;
        }
    }
    dst[n] = '\0';
    *pp = p;
    return dst;
}

typedef LONG (WINAPI *PFN_SetDisplayConfig)(
    UINT32 numPathArrayElements,
    const void *pathArray,
    UINT32 numModeInfoArrayElements,
    const void *modeInfoArray,
    UINT32 flags);

static LONG set_display_topology(uint32_t topoFlag) {
    HMODULE u32 = LoadLibraryW(L"user32.dll");
    if (!u32) return -1;
    PFN_SetDisplayConfig fn = (PFN_SetDisplayConfig)(void *)GetProcAddress(u32, "SetDisplayConfig");
    if (!fn) return -2;
    /* SDC_APPLY = 0x80 */
    return fn(0u, NULL, 0u, NULL, topoFlag | 0x00000080u);
}

static int run_vdisp_escape(uint32_t action, uint32_t reqW, uint32_t reqH, uint32_t reqHz,
                            qct_escape_dada_vdisp_ctl_t *outCtl) {
    D3DKMT_ADAPTERINFO adapters[16];
    zero_mem(adapters, sizeof(adapters));
    D3DKMT_ENUMADAPTERS2 ea;
    zero_mem(&ea, sizeof(ea));
    ea.NumAdapters = 16;
    ea.pAdapters = adapters;
    if (D3DKMTEnumAdapters2(&ea) < 0 || ea.NumAdapters == 0) {
        out_str("ERROR: D3DKMTEnumAdapters2 failed\r\n");
        return -2;
    }

    int found = 0;
    for (uint32_t i = 0; i < ea.NumAdapters && i < 16; i++) {
        D3DKMT_HANDLE h = adapters[i].hAdapter;
        D3DKMT_QUERY_DEVICE_IDS ids;
        zero_mem(&ids, sizeof(ids));
        D3DKMT_QUERYADAPTERINFO q;
        zero_mem(&q, sizeof(q));
        q.hAdapter = h;
        q.Type = 31; /* KMTQAITYPE_PHYSICALADAPTERDEVICEIDS */
        q.pPrivateDriverData = &ids;
        q.PrivateDriverDataSize = sizeof(ids);
        if (D3DKMTQueryAdapterInfo(&q) >= 0 && ids.VendorID == 0x4D4F4351u) {
            qct_escape_dada_vdisp_ctl_t ctl;
            zero_mem(&ctl, sizeof(ctl));
            ctl.hdr.headerSize = sizeof(qct_escape_header_t);
            ctl.hdr.escapeCode = QCT_ESCAPE_DADA_VDISP_CTL;
            ctl.hdr.status = 0xFFFFFFFFu;
            ctl.action = action;
            ctl.reqWidth = reqW;
            ctl.reqHeight = reqH;
            ctl.reqHz = reqHz;

            D3DKMT_ESCAPE esc;
            zero_mem(&esc, sizeof(esc));
            esc.hAdapter = h;
            esc.Type = 0;
            esc.pPrivateDriverData = &ctl;
            esc.PrivateDriverDataSize = sizeof(ctl);
            int32_t rc = D3DKMTEscape(&esc);
            if (rc >= 0 && ctl.hdr.status == 0u) {
                found = 1;
                if (outCtl) copy_mem(outCtl, &ctl, sizeof(ctl));
            } else {
                out_str("ERROR: QCT_ESCAPE_DADA_VDISP_CTL failed (rc=");
                out_u64((uint32_t)rc);
                out_str(" status="); out_u64(ctl.hdr.status);
                out_str(")\r\n");
            }
        }
        D3DKMT_CLOSEADAPTER ca;
        ca.hAdapter = h;
        D3DKMTCloseAdapter(&ca);
    }
    return found ? 0 : -3;
}

static void print_ctl(const qct_escape_dada_vdisp_ctl_t *ctl) {
    uint32_t r0 = ctl->reserved0;
    uint32_t physDp   = (r0 >> 2) & 1u;
    uint32_t dpActive = (r0 >> 3) & 1u;
    uint32_t edidOk   = (r0 >> 4) & 1u;
    uint32_t dpuIntf0 = (r0 >> 5) & 1u;
    uint32_t pipeAtt  = (r0 >> 6) & 1u;
    uint32_t lanes    = (r0 >> 8) & 0xFu;
    uint32_t rateCode = (r0 >> 12) & 0xFu;
    uint32_t frames   = (r0 >> 16) & 0xFFFFu;
    uint32_t rateMbps = (rateCode == 4u) ? 8100u : (rateCode == 3u) ? 5400u :
                        (rateCode == 2u) ? 2700u : (rateCode == 1u) ? 1620u : 0u;

    out_str("VDISP: enabled="); out_u64(ctl->enabled);
    out_str(" connected="); out_u64(ctl->connected);
    out_str(" active="); out_u64(ctl->active);
    out_str(" visible="); out_u64(ctl->visible);
    out_str(" hdr="); out_u64(ctl->hdrActive);
    out_str(" vsync="); out_u64(ctl->vsyncEnabled);
    out_str(" panelOn="); out_u64(r0 & 1u);
    out_str(" oledBlank="); out_u64((r0 >> 1) & 1u);
    out_str("\r\n");
    out_str("       mode="); out_u64(ctl->width); out_str("x"); out_u64(ctl->height);
    out_str("@"); out_u64(ctl->refreshHz); out_str("Hz");
    out_str(" flips="); out_u64(ctl->flipCount);
    out_str(" vsyncs="); out_u64(ctl->vsyncCount);
    out_str(" presentId="); out_u64(ctl->lastPresentId);
    out_str("\r\n");
    if (physDp || dpActive || dpuIntf0) {
        out_str("PHYDP: mode="); out_u64(physDp);
        out_str(" active="); out_u64(dpActive);
        out_str(" edid="); out_u64(edidOk);
        out_str(" dpuIntf0="); out_u64(dpuIntf0);
        out_str(" dma2Pipe="); out_u64(pipeAtt);
        out_str(" link="); out_u64(rateMbps); out_str("Mbpsx"); out_u64(lanes);
        out_str(" intfFrames="); out_u64(frames);
        out_str("\r\n");
    }
}

void mainCRTStartup(void) {
    g_out = GetStdHandle(STD_OUTPUT_HANDLE);

    const char *cmd = GetCommandLineA();
    char tok[64];
    next_arg(&cmd, tok, sizeof(tok)); /* skip exe name */

    uint32_t action = 0u;
    uint32_t reqW = 0u, reqH = 0u, reqHz = 0u;
    int switchMode = 0; /* 1=stream(/external), 2=extend(/extend), 3=restore(/internal + off) */
    if (next_arg(&cmd, tok, sizeof(tok))) {
        if (eq_ci(tok, "on") || eq_ci(tok, "connect")) {
            action = 1u;
            if (next_arg(&cmd, tok, sizeof(tok))) reqW = parse_u32(tok);
            if (next_arg(&cmd, tok, sizeof(tok))) reqH = parse_u32(tok);
            if (next_arg(&cmd, tok, sizeof(tok))) reqHz = parse_u32(tok);
        } else if (eq_ci(tok, "stream")) {
            action = 1u;
            switchMode = 1;
            if (next_arg(&cmd, tok, sizeof(tok))) reqW = parse_u32(tok);
            if (next_arg(&cmd, tok, sizeof(tok))) reqH = parse_u32(tok);
            if (next_arg(&cmd, tok, sizeof(tok))) reqHz = parse_u32(tok);
        } else if (eq_ci(tok, "extend")) {
            action = 1u;
            switchMode = 2;
            if (next_arg(&cmd, tok, sizeof(tok))) reqW = parse_u32(tok);
            if (next_arg(&cmd, tok, sizeof(tok))) reqH = parse_u32(tok);
            if (next_arg(&cmd, tok, sizeof(tok))) reqHz = parse_u32(tok);
        } else if (eq_ci(tok, "dp") || eq_ci(tok, "dpon")) {
            action = 3u;
        } else if (eq_ci(tok, "dpextend")) {
            action = 3u;
            switchMode = 2;
        } else if (eq_ci(tok, "dpstream")) {
            action = 3u;
            switchMode = 1;
        } else if (eq_ci(tok, "dpoff")) {
            action = 4u;
            switchMode = 3;
        } else if (eq_ci(tok, "restore")) {
            action = 2u;
            switchMode = 3;
        } else if (eq_ci(tok, "off") || eq_ci(tok, "disconnect")) {
            action = 2u;
        } else if (!eq_ci(tok, "status")) {
            out_str("Usage: QcdxVirtDisp.exe [status | on [W H [Hz]] | off | stream [W H [Hz]] | extend [W H [Hz]] | restore | dp | dpextend | dpstream | dpoff]\r\n");
            ExitProcess(1);
        }
    }

    qct_escape_dada_vdisp_ctl_t ctl;
    zero_mem(&ctl, sizeof(ctl));

    if (switchMode == 3) {
        (void)set_display_topology(0x00000001u); /* SDC_TOPOLOGY_INTERNAL */
        Sleep(800);
    }

    int rc = run_vdisp_escape(action, reqW, reqH, reqHz, &ctl);
    if (rc != 0) {
        if (rc == -3) {
            out_str("ERROR: qcdxkm8750 adapter not found or escape unsupported\r\n");
        }
        ExitProcess((UINT)(-rc));
    }

    if (switchMode == 1 || switchMode == 2) {
        Sleep(1200);
        /* SDC_TOPOLOGY_EXTERNAL = 0x8, SDC_TOPOLOGY_EXTEND = 0x4 */
        (void)set_display_topology(switchMode == 1 ? 0x00000008u : 0x00000004u);
        Sleep(800);
        (void)run_vdisp_escape(0u, 0u, 0u, 0u, &ctl);
    }

    print_ctl(&ctl);
    ExitProcess(0);
}
