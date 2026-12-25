/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * Open-source Intel oneVPL (QSV) Runtime Plugin for Qualcomm SM8750 Iris VPU35.
 *
 * Bridges standard oneVPL 2.x D3D11 encode sessions (e.g., unmodified Sunshine,
 * FFmpeg h264_qsv / hevc_qsv, OBS) directly to Qualcomm's ARM64X Media Foundation
 * Hardware Encoder MFTs (qcvidencarm64xmfth2648480.DLL / qcvidencarm64xmfthevc8480.DLL)
 * backed by open-source qcdxkm8750.sys Iris VPU35 — with zero CPU pixel copy and
 * zero DXGI/KMD VendorId spoofing.
 */

#define COBJMACROS
#define CINTERFACE
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef _CRT_SECURE_NO_WARNINGS
#define _CRT_SECURE_NO_WARNINGS
#endif

#include <windows.h>
#include <d3d11.h>
#include <d3d11_4.h>
#include <dxgi.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mferror.h>
#include <mftransform.h>
#include <icodecapi.h>
#include <codecapi.h>
#include <objbase.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MFX_DEPRECATED_OFF
#include "vpl/mfx.h"

/* ---- Qualcomm SM8750 Hardware Encoder MFT CLSIDs & MF/ICodecAPI GUIDs ---- */

static const GUID kClsidQcH264Enc = {
    0x7790EE16, 0x08E3, 0x426D, { 0xAA, 0xDA, 0xF9, 0x67, 0x74, 0x30, 0x8E, 0xA1 }
};
static const GUID kClsidQcHevcEnc = {
    0x5AAFFE75, 0x4EA4, 0x424C, { 0x89, 0xE3, 0x4A, 0x1E, 0x3F, 0x9A, 0x57, 0x0D }
};
static const GUID kMfTransformAsyncUnlock = {
    0xE5666D6B, 0x3422, 0x4EB6, { 0xA4, 0x21, 0xDA, 0x7D, 0xB1, 0xF8, 0xE2, 0x07 }
};
static const GUID kMfTransformAsync = {
    0xF81A699A, 0x649A, 0x497D, { 0x8C, 0x73, 0x29, 0xF8, 0xFE, 0xD6, 0xAD, 0x7A }
};
static const GUID kIidICodecAPI = {
    0x901DB4C7, 0x31CE, 0x41A2, { 0x85, 0xDC, 0x8F, 0xA0, 0xBF, 0x41, 0xB8, 0xDA }
};
static const GUID kApiRcMode        = { 0x1c0608e9, 0x370c, 0x4710, { 0x8a, 0x58, 0xcb, 0x61, 0x81, 0xc4, 0x24, 0x23 } };
static const GUID kApiMeanBitRate   = { 0xf7222374, 0x2144, 0x4815, { 0xb5, 0x50, 0xa3, 0x7f, 0x8e, 0x12, 0xee, 0x52 } };
static const GUID kApiMaxBitRate    = { 0x9651eae4, 0x39b9, 0x4ebf, { 0x85, 0xef, 0xd7, 0xf4, 0x44, 0xec, 0x74, 0x65 } };
static const GUID kApiEncodeQP      = { 0x2cb5696b, 0x23fb, 0x4ce1, { 0xa0, 0xf9, 0xef, 0x5b, 0x90, 0xfd, 0x55, 0xca } };
static const GUID kApiFrameTypeQP   = { 0xaa70b610, 0xe03f, 0x450c, { 0xad, 0x07, 0x07, 0x31, 0x4e, 0x63, 0x9c, 0xe7 } };
static const GUID kApiMinQP         = { 0x0ee22c6a, 0xa37c, 0x4568, { 0xb5, 0xf1, 0x9d, 0x4c, 0x2b, 0x3a, 0xb8, 0x86 } };
static const GUID kApiMaxQP         = { 0x3daf6f66, 0xa6a7, 0x45e0, { 0xa8, 0xe5, 0xf2, 0x74, 0x3f, 0x46, 0xa3, 0xa2 } };
static const GUID kApiGopSize       = { 0x95f31b26, 0x95a4, 0x41aa, { 0x93, 0x03, 0x24, 0x6a, 0x7f, 0xc6, 0xee, 0xf1 } };
static const GUID kApiBFrames       = { 0x8d390aac, 0xdc5c, 0x4200, { 0xb5, 0x7f, 0x81, 0x4d, 0x04, 0xba, 0xba, 0xb2 } };
static const GUID kApiLowLatency    = { 0x9d3ecd55, 0x89e8, 0x490a, { 0x97, 0x0a, 0x0c, 0x95, 0x48, 0xd5, 0xa5, 0x6e } };
static const GUID kApiForceKeyFrame = { 0x398c1b98, 0x8353, 0x475a, { 0x9e, 0xf2, 0x8f, 0x26, 0x5d, 0x26, 0x03, 0x45 } };
static const GUID kApiRepeatHeader  = { 0x07222374, 0x2144, 0x4815, { 0xb5, 0x50, 0xa3, 0x7f, 0x8e, 0x12, 0xee, 0x52 } }; /* unused placeholder */

/* ---- Optional Diagnostic Logger (disabled unless QCOM_VPL_LOG is set) ---- */

static CRITICAL_SECTION g_logLock;
static int g_logInited = 0;
static FILE *g_logFile = NULL;
static int g_logEnabled = 0;

static void VplLogInit(void) {
    if (g_logInited) return;
    g_logInited = 1;
    char env[MAX_PATH] = {0};
    DWORD n = GetEnvironmentVariableA("QCOM_VPL_LOG", env, sizeof(env));
    if (n == 0 || n >= sizeof(env) || env[0] == '0') {
        g_logEnabled = 0;
        return;
    }
    g_logEnabled = 1;
    if (strcmp(env, "1") == 0 || strcmp(env, "stderr") == 0) {
        g_logFile = stderr;
    } else if (strcmp(env, "stdout") == 0) {
        g_logFile = stdout;
    } else {
        g_logFile = fopen(env, "a");
        if (!g_logFile) g_logFile = stderr;
    }
}

static void VplLog(const char *fmt, ...) {
    if (!g_logInited) VplLogInit();
    if (!g_logEnabled || !g_logFile) return;
    EnterCriticalSection(&g_logLock);
    va_list ap;
    va_start(ap, fmt);
    fprintf(g_logFile, "[qcom-vpl tid=%lu] ", (unsigned long)GetCurrentThreadId());
    vfprintf(g_logFile, fmt, ap);
    fprintf(g_logFile, "\n");
    fflush(g_logFile);
    va_end(ap);
    LeaveCriticalSection(&g_logLock);
}

/* Zero-overhead error-only logger: only opens C:\SunshineMF\vpl-errors.log if an actual error occurs. */
static void VplLogError(const char *fmt, ...) {
    char msg[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof(msg), fmt, ap);
    va_end(ap);
    msg[sizeof(msg) - 1] = '\0';

    VplLog("ERR: %s", msg);

    DWORD attr = GetFileAttributesA("C:\\SunshineMF");
    if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) {
        SYSTEMTIME st;
        GetLocalTime(&st);
        EnterCriticalSection(&g_logLock);
        FILE *ef = fopen("C:\\SunshineMF\\vpl-errors.log", "a");
        if (ef) {
            fprintf(ef, "[%04u-%02u-%02u %02u:%02u:%02u.%03u tid=%lu] %s\n",
                    st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond, st.wMilliseconds,
                    (unsigned long)GetCurrentThreadId(), msg);
            fclose(ef);
        }
        LeaveCriticalSection(&g_logLock);
    }
}

/* ---- Implementation Capabilities Description (oneVPL 2.5) ---- */

static CRITICAL_SECTION g_capsLock;
static int g_capsInited = 0;
static mfxImplDescription g_implDesc;
static mfxExtendedDeviceId g_extDevId;
static mfxAccelerationMode g_accelModes[1] = { MFX_ACCEL_MODE_VIA_D3D11 };
static mfxU32 g_avcColorFmts[1] = { MFX_FOURCC_NV12 };
static mfxU32 g_hevcColorFmts[2] = { MFX_FOURCC_NV12, MFX_FOURCC_P010 };
static struct encmemdesc g_avcMemDesc[1] = {{
    MFX_RESOURCE_DX11_TEXTURE, { 128, 8192, 2 }, { 128, 8192, 2 }, {0}, 1, g_avcColorFmts
}};
static struct encmemdesc g_hevcMemDesc[1] = {{
    MFX_RESOURCE_DX11_TEXTURE, { 128, 8192, 2 }, { 128, 8192, 2 }, {0}, 2, g_hevcColorFmts
}};
static struct encprofile g_avcProfiles[3] = {
    { MFX_PROFILE_AVC_BASELINE, {0}, 1, g_avcMemDesc },
    { MFX_PROFILE_AVC_MAIN,     {0}, 1, g_avcMemDesc },
    { MFX_PROFILE_AVC_HIGH,     {0}, 1, g_avcMemDesc },
};
static struct encprofile g_hevcProfiles[2] = {
    { MFX_PROFILE_HEVC_MAIN,   {0}, 1, g_hevcMemDesc },
    { MFX_PROFILE_HEVC_MAIN10, {0}, 1, g_hevcMemDesc },
};
static struct encoder g_encCodecs[2] = {
    { MFX_CODEC_AVC,  MFX_LEVEL_AVC_52,  0, {0}, 3, g_avcProfiles },
    { MFX_CODEC_HEVC, MFX_LEVEL_HEVC_52, 0, {0}, 2, g_hevcProfiles },
};
static mfxChar *g_funcNames[] = {
    (mfxChar *)"MFXInitialize", (mfxChar *)"MFXInit", (mfxChar *)"MFXInitEx",
    (mfxChar *)"MFXClose", (mfxChar *)"MFXQueryIMPL", (mfxChar *)"MFXQueryVersion",
    (mfxChar *)"MFXJoinSession", (mfxChar *)"MFXDisjoinSession", (mfxChar *)"MFXCloneSession",
    (mfxChar *)"MFXSetPriority", (mfxChar *)"MFXGetPriority",
    (mfxChar *)"MFXVideoCORE_SetFrameAllocator", (mfxChar *)"MFXVideoCORE_SetHandle",
    (mfxChar *)"MFXVideoCORE_GetHandle", (mfxChar *)"MFXVideoCORE_QueryPlatform",
    (mfxChar *)"MFXVideoCORE_SyncOperation",
    (mfxChar *)"MFXVideoENCODE_Query", (mfxChar *)"MFXVideoENCODE_QueryIOSurf",
    (mfxChar *)"MFXVideoENCODE_Init", (mfxChar *)"MFXVideoENCODE_Reset",
    (mfxChar *)"MFXVideoENCODE_Close", (mfxChar *)"MFXVideoENCODE_GetVideoParam",
    (mfxChar *)"MFXVideoENCODE_GetEncodeStat", (mfxChar *)"MFXVideoENCODE_EncodeFrameAsync",
};
static mfxImplementedFunctions g_implFuncs = {
    (mfxU16)(sizeof(g_funcNames) / sizeof(g_funcNames[0])),
    g_funcNames
};
static mfxHDL g_descArr[1]  = { &g_implDesc };
static mfxHDL g_extArr[1]   = { &g_extDevId };
static mfxHDL g_funcsArr[1] = { &g_implFuncs };

static void InitCapsOnce(void) {
    EnterCriticalSection(&g_capsLock);
    if (g_capsInited) {
        LeaveCriticalSection(&g_capsLock);
        return;
    }

    memset(&g_implDesc, 0, sizeof(g_implDesc));
    memset(&g_extDevId, 0, sizeof(g_extDevId));

    DXGI_ADAPTER_DESC1 ad;
    memset(&ad, 0, sizeof(ad));
    IDXGIFactory1 *fac = NULL;
    if (SUCCEEDED(CreateDXGIFactory1(&IID_IDXGIFactory1, (void **)&fac)) && fac) {
        IDXGIAdapter1 *adp = NULL;
        for (UINT i = 0; IDXGIFactory1_EnumAdapters1(fac, i, &adp) != DXGI_ERROR_NOT_FOUND; i++) {
            DXGI_ADAPTER_DESC1 d1;
            if (SUCCEEDED(IDXGIAdapter1_GetDesc1(adp, &d1))) {
                if ((d1.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0) {
                    ad = d1;
                    IDXGIAdapter1_Release(adp);
                    break;
                }
            }
            IDXGIAdapter1_Release(adp);
        }
        IDXGIFactory1_Release(fac);
    }

    g_implDesc.Version.Version = MFX_IMPLDESCRIPTION_VERSION;
    g_implDesc.Impl = MFX_IMPL_TYPE_HARDWARE;
    g_implDesc.AccelerationMode = MFX_ACCEL_MODE_VIA_D3D11;
    g_implDesc.ApiVersion.Major = 2;
    g_implDesc.ApiVersion.Minor = 5;
    strcpy(g_implDesc.ImplName, "qcom-iris-vpu35");
    strcpy(g_implDesc.License, "BSD-2-Clause-Patent");
    strcpy(g_implDesc.Keywords, "QSV,VPL,Iris,VPU35");
    g_implDesc.VendorID = 0x8086; /* Required by FFmpeg hwcontext_qsv.c oneVPL filter */
    g_implDesc.VendorImplID = 0;

    g_implDesc.Dev.Version.Version = MFX_DEVICEDESCRIPTION_VERSION;
    g_implDesc.Dev.MediaAdapterType = MFX_MEDIA_INTEGRATED;
    snprintf(g_implDesc.Dev.DeviceID, sizeof(g_implDesc.Dev.DeviceID),
             "%x/0", (unsigned)(ad.DeviceId & 0xFFFF));

    g_implDesc.Dec.Version.Version = MFX_DECODERDESCRIPTION_VERSION;
    g_implDesc.Enc.Version.Version = MFX_ENCODERDESCRIPTION_VERSION;
    g_implDesc.Enc.NumCodecs = 2;
    g_implDesc.Enc.Codecs = g_encCodecs;
    g_implDesc.VPP.Version.Version = MFX_VPPDESCRIPTION_VERSION;
    g_implDesc.AccelerationModeDescription.Version.Version = MFX_ACCELERATIONMODESCRIPTION_VERSION;
    g_implDesc.AccelerationModeDescription.NumAccelerationModes = 1;
    g_implDesc.AccelerationModeDescription.Mode = g_accelModes;
    g_implDesc.PoolPolicies.Version.Version = MFX_POOLPOLICYDESCRIPTION_VERSION;

    g_extDevId.Version.Version = MFX_EXTENDEDDEVICEID_VERSION;
    g_extDevId.VendorID = 0x8086;
    g_extDevId.DeviceID = (mfxU16)(ad.DeviceId & 0xFFFF);
    g_extDevId.RevisionID = (mfxU16)(ad.Revision & 0xFFFF);
    memcpy(g_extDevId.DeviceLUID, &ad.AdapterLuid, 8);
    g_extDevId.LUIDDeviceNodeMask = 1;
    g_extDevId.LUIDValid = 1;
    strcpy(g_extDevId.DeviceName, "Qualcomm Adreno 830 Iris VPU35");

    VplLog("InitCapsOnce: DXGI Vendor=0x%04X Dev=0x%04X LUID=%08lX:%08lX",
           ad.VendorId, ad.DeviceId,
           (unsigned long)ad.AdapterLuid.HighPart, (unsigned long)ad.AdapterLuid.LowPart);

    g_capsInited = 1;
    LeaveCriticalSection(&g_capsLock);
}

/* ---- Session & Encoder State ---- */

#define COPY_POOL_SIZE 4
#define MAX_HDR_BUF    1024
#define TS_QUEUE_CAP   16

static uint64_t QpcNowUs(void) {
    static LARGE_INTEGER s_freq = { 0 };
    if (s_freq.QuadPart == 0) {
        QueryPerformanceFrequency(&s_freq);
    }
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    return s_freq.QuadPart ? (uint64_t)((now.QuadPart * 1000000ULL) / (uint64_t)s_freq.QuadPart) : 0ULL;
}

typedef struct vpl_encoder {
    mfxVideoParam params;
    mfxExtVideoSignalInfo signalInfo;
    int hasSignalInfo;

    int isHevc;
    int is10Bit;
    int isHdr10;
    uint32_t width;
    uint32_t height;
    uint32_t fpsNum;
    uint32_t fpsDen;
    uint32_t bitrateBps;
    uint32_t maxBitrateBps;
    uint32_t gopSize;
    uint32_t rcMode; /* 0=CBR, 1=PeakVBR, 2=VBR, 3=Quality(CQP) */
    uint32_t qp;

    ID3D11Device *d3dDev;
    ID3D11DeviceContext *d3dCtx;
    IMFDXGIDeviceManager *dxgiMgr;
    UINT dxgiToken;
    IMFTransform *mft;
    IMFMediaEventGenerator *evGen;
    ICodecAPI *codecApi;
    HANDLE waitTimer; /* High-resolution waitable timer (0.5ms, 0% spin, bounded wait) */
    int mftOwnedDevice;
    uint32_t kmtAdapter; /* Cached QCOM D3DKMT_HANDLE for direct Iris ForceIDR/GOP escape */
    int kmtProbed;

    /* GPU-only copy ring used when input texture dimensions differ from CropW/CropH
     * (e.g., FFmpeg 1920x1088 aligned texture -> 1920x1080 MFT) or for sysmem upload. */
    ID3D11Texture2D *copyPool[COPY_POOL_SIZE];
    uint32_t copyPoolIdx;
    ID3D11Texture2D *stagingTex;

    int needInputCount;
    int haveOutputCount;
    int inFlight;
    int draining;
    int drainDone;
    int forceNextIdr;
    uint64_t submittedCount;
    uint64_t frameCount;

    mfxU64 tsQueue[TS_QUEUE_CAP];
    uint32_t tsHead;
    uint32_t tsTail;

    /* Cached Annex-B parameter sets extracted on first GetVideoParam(SPSPPS) or frame 0 */
    uint8_t vpsBuf[MAX_HDR_BUF];
    uint32_t vpsLen;
    uint8_t spsBuf[MAX_HDR_BUF];
    uint32_t spsLen;
    uint8_t ppsBuf[MAX_HDR_BUF];
    uint32_t ppsLen;
    int headersCached;
} vpl_encoder_t;

typedef struct vpl_session {
    CRITICAL_SECTION lock;
    mfxPriority priority;
    struct vpl_session *parent;
    ID3D11Device *d3dDev;
    mfxFrameAllocator alloc;
    int hasAlloc;
    int comInited;
    int mfStarted;
    vpl_encoder_t *enc;
} vpl_session_t;

static ID3D11Device *SessionGetD3D11(vpl_session_t *s) {
    if (!s) return NULL;
    if (s->d3dDev) return s->d3dDev;
    if (s->parent && s->parent->d3dDev) return s->parent->d3dDev;
    return NULL;
}

static mfxFrameAllocator *SessionGetAllocator(vpl_session_t *s) {
    if (!s) return NULL;
    if (s->hasAlloc) return &s->alloc;
    if (s->parent && s->parent->hasAlloc) return &s->parent->alloc;
    return NULL;
}

static mfxExtBuffer *FindExtBuffer(mfxExtBuffer **extParam, mfxU16 numExt, mfxU32 id) {
    if (!extParam) return NULL;
    for (mfxU16 i = 0; i < numExt; i++) {
        if (extParam[i] && extParam[i]->BufferId == id) {
            return extParam[i];
        }
    }
    return NULL;
}

/* ---- CodecAPI & MediaType Helpers ---- */

static HRESULT CodecApiSetUi4(ICodecAPI *api, const GUID *key, uint32_t val) {
    VARIANT v;
    memset(&v, 0, sizeof(v));
    v.vt = VT_UI4;
    v.ulVal = val;
    return ICodecAPI_SetValue(api, key, &v);
}

static HRESULT CodecApiSetUi8(ICodecAPI *api, const GUID *key, uint64_t val) {
    VARIANT v;
    memset(&v, 0, sizeof(v));
    v.vt = VT_UI8;
    v.ullVal = val;
    return ICodecAPI_SetValue(api, key, &v);
}

static HRESULT CodecApiSetBool(ICodecAPI *api, const GUID *key, BOOL val) {
    VARIANT v;
    memset(&v, 0, sizeof(v));
    v.vt = VT_BOOL;
    v.boolVal = val ? VARIANT_TRUE : VARIANT_FALSE;
    return ICodecAPI_SetValue(api, key, &v);
}

/* ---- Direct KMD Iris VPU35 Escape Helper (Guaranteed On-Demand IDR & GOP) ---- */

typedef struct {
    uint32_t hAdapter;
    LUID AdapterLuid;
    uint32_t NumOfSources;
    int32_t bPresentMoveRegionsPreferred;
} vpl_kmt_adapterinfo_t;

typedef struct {
    uint32_t NumAdapters;
    vpl_kmt_adapterinfo_t *pAdapters;
} vpl_kmt_enumadapters2_t;

typedef struct {
    uint32_t hAdapter;
    uint32_t Type;
    void *pPrivateDriverData;
    uint32_t PrivateDriverDataSize;
} vpl_kmt_queryadapterinfo_t;

typedef struct {
    uint32_t PhysicalAdapterIndex;
    uint32_t VendorID;
    uint32_t DeviceID;
    uint32_t SubVendorID;
    uint32_t SubSystemID;
    uint32_t RevisionID;
    uint32_t BusType;
} vpl_kmt_deviceids_t;

typedef struct {
    uint32_t hAdapter;
    uint32_t hDevice;
    uint32_t Type;
    uint32_t Flags;
    void *pPrivateDriverData;
    uint32_t PrivateDriverDataSize;
    uint32_t hContext;
} vpl_kmt_escape_t;

typedef struct {
    uint32_t hAdapter;
} vpl_kmt_closeadapter_t;

typedef int32_t (WINAPI *pfn_kmt_enum2_t)(vpl_kmt_enumadapters2_t *);
typedef int32_t (WINAPI *pfn_kmt_query_t)(const vpl_kmt_queryadapterinfo_t *);
typedef int32_t (WINAPI *pfn_kmt_escape_t)(const vpl_kmt_escape_t *);
typedef int32_t (WINAPI *pfn_kmt_close_t)(const vpl_kmt_closeadapter_t *);

static HMODULE IrisKmdLoadDll(void) {
    HMODULE h = GetModuleHandleA("gdi32.dll");
    if (!h) h = LoadLibraryA("gdi32.dll");
    if (h && GetProcAddress(h, "D3DKMTEnumAdapters2") && GetProcAddress(h, "D3DKMTEscape")) {
        return h;
    }
    HMODULE w = GetModuleHandleA("win32u.dll");
    if (!w) w = LoadLibraryA("win32u.dll");
    return w ? w : h;
}

static void IrisKmdCloseAdapter(vpl_encoder_t *enc) {
    if (!enc || !enc->kmtAdapter) return;
    HMODULE gdi = IrisKmdLoadDll();
    if (gdi) {
        pfn_kmt_close_t fnClose = (pfn_kmt_close_t)(void *)GetProcAddress(gdi, "D3DKMTCloseAdapter");
        if (fnClose) {
            vpl_kmt_closeadapter_t ca = { enc->kmtAdapter };
            (void)fnClose(&ca);
        }
    }
    enc->kmtAdapter = 0;
    enc->kmtProbed = 0;
}

static void IrisKmdEnsureAdapter(vpl_encoder_t *enc) {
    if (!enc || enc->kmtProbed) return;
    enc->kmtProbed = 1;
    HMODULE gdi = IrisKmdLoadDll();
    if (!gdi) {
        VplLog("IrisKmdEnsureAdapter: failed to load gdi32/win32u");
        return;
    }
    pfn_kmt_enum2_t fnEnum = (pfn_kmt_enum2_t)(void *)GetProcAddress(gdi, "D3DKMTEnumAdapters2");
    pfn_kmt_query_t fnQuery = (pfn_kmt_query_t)(void *)GetProcAddress(gdi, "D3DKMTQueryAdapterInfo");
    pfn_kmt_close_t fnClose = (pfn_kmt_close_t)(void *)GetProcAddress(gdi, "D3DKMTCloseAdapter");
    if (!fnEnum || !fnQuery || !fnClose) {
        VplLog("IrisKmdEnsureAdapter: missing D3DKMT exports (%p,%p,%p)", (void *)fnEnum, (void *)fnQuery, (void *)fnClose);
        return;
    }

    vpl_kmt_adapterinfo_t adapters[16];
    memset(adapters, 0, sizeof(adapters));
    vpl_kmt_enumadapters2_t ea;
    ea.NumAdapters = 16;
    ea.pAdapters = adapters;
    int32_t rcEnum = fnEnum(&ea);
    if (rcEnum < 0 || ea.NumAdapters == 0) {
        VplLog("IrisKmdEnsureAdapter: EnumAdapters2 rc=0x%08X num=%u", (unsigned)rcEnum, (unsigned)ea.NumAdapters);
        return;
    }

    for (uint32_t i = 0; i < ea.NumAdapters && i < 16; i++) {
        uint32_t h = adapters[i].hAdapter;
        vpl_kmt_deviceids_t ids;
        memset(&ids, 0, sizeof(ids));
        vpl_kmt_queryadapterinfo_t q;
        memset(&q, 0, sizeof(q));
        q.hAdapter = h;
        q.Type = 31u; /* KMTQAITYPE_PHYSICALADAPTERDEVICEIDS */
        q.pPrivateDriverData = &ids;
        q.PrivateDriverDataSize = sizeof(ids);
        int32_t rcQ = fnQuery(&q);
        VplLog("IrisKmdEnsureAdapter: [%u] h=0x%08X rcQ=0x%08X vendor=0x%08X dev=0x%08X",
               i, h, (unsigned)rcQ, ids.VendorID, ids.DeviceID);
        if (!enc->kmtAdapter && rcQ >= 0 &&
            (ids.VendorID == 0x4D4F4351u || ids.VendorID == 0x5143u)) {
            enc->kmtAdapter = h;
        } else {
            vpl_kmt_closeadapter_t ca = { h };
            (void)fnClose(&ca);
        }
    }
}

static void IrisKmdEscapeAction(vpl_encoder_t *enc, uint32_t action, uint32_t param) {
    if (!enc) return;
    IrisKmdEnsureAdapter(enc);
    if (!enc->kmtAdapter) return;
    HMODULE gdi = IrisKmdLoadDll();
    if (!gdi) return;
    pfn_kmt_escape_t fnEsc = (pfn_kmt_escape_t)(void *)GetProcAddress(gdi, "D3DKMTEscape");
    if (!fnEsc) return;

    uint8_t buf[328]; /* sizeof(qct_escape_dada_iris_info_t) */
    memset(buf, 0, sizeof(buf));
    *(uint32_t *)(buf + 0x00u) = 64u;           /* hdr.headerSize */
    *(uint32_t *)(buf + 0x0Cu) = 0x0000DD8Bu;   /* QCT_ESCAPE_DADA_IRIS_INFO */
    *(uint32_t *)(buf + 0x14u) = 0xFFFFFFFFu;   /* hdr.status */
    *(uint32_t *)(buf + 0x40u) = action;        /* 3 = ForceIDR, 4 = SetGop */
    *(uint32_t *)(buf + 0x44u) = param;         /* GOP value for action=4 */

    vpl_kmt_escape_t esc;
    memset(&esc, 0, sizeof(esc));
    esc.hAdapter = enc->kmtAdapter;
    esc.Type = 0u; /* D3DKMT_ESCAPE_DRIVERPRIVATE */
    esc.pPrivateDriverData = buf;
    esc.PrivateDriverDataSize = (uint32_t)sizeof(buf);
    int32_t rc = fnEsc(&esc);
    VplLog("IrisKmdEscapeAction(act=%u, param=%u): rc=0x%08X hdrSt=0x%08X state=%u",
           action, param, (unsigned)rc, *(uint32_t *)(buf + 0x14u), *(uint32_t *)(buf + 0x48u));
}

static void VplDumpHangDiagnostics(vpl_encoder_t *enc) {
    if (!enc) return;
    int d3dEventDone = -1;
    HRESULT rem = enc->d3dDev ? ID3D11Device_GetDeviceRemovedReason(enc->d3dDev) : S_OK;
    if (enc->d3dDev && enc->d3dCtx) {
        D3D11_QUERY_DESC qd = { D3D11_QUERY_EVENT, 0 };
        ID3D11Query *q = NULL;
        if (SUCCEEDED(ID3D11Device_CreateQuery(enc->d3dDev, &qd, &q)) && q) {
            ID3D11DeviceContext_End(enc->d3dCtx, (ID3D11Asynchronous *)q);
            ID3D11DeviceContext_Flush(enc->d3dCtx);
            d3dEventDone = 0;
            for (int i = 0; i < 50; i++) {
                BOOL done = FALSE;
                HRESULT ghr = ID3D11DeviceContext_GetData(enc->d3dCtx, (ID3D11Asynchronous *)q, &done, sizeof(done), 0);
                if (ghr == S_OK && done) { d3dEventDone = 1; break; }
                if (FAILED(ghr)) { d3dEventDone = -2; break; }
                Sleep(1);
            }
            ID3D11Query_Release(q);
        }
    }
    IrisKmdEnsureAdapter(enc);
    HMODULE gdi = IrisKmdLoadDll();
    pfn_kmt_escape_t fnEsc = gdi ? (pfn_kmt_escape_t)(void *)GetProcAddress(gdi, "D3DKMTEscape") : NULL;
    if (enc->kmtAdapter && fnEsc) {
        uint8_t pbuf[224]; /* sizeof(qct_escape_dada_preempt_stats_t) = 224 */
        memset(pbuf, 0, sizeof(pbuf));
        *(uint32_t *)(pbuf + 0x00u) = 64u;
        *(uint32_t *)(pbuf + 0x0Cu) = 0x0000DD8Cu; /* PREEMPT_STATS */
        *(uint32_t *)(pbuf + 0x14u) = 0xFFFFFFFFu;
        vpl_kmt_escape_t esc;
        memset(&esc, 0, sizeof(esc));
        esc.hAdapter = enc->kmtAdapter;
        esc.pPrivateDriverData = pbuf;
        esc.PrivateDriverDataSize = (uint32_t)sizeof(pbuf);
        int32_t rcP = fnEsc(&esc);
        uint8_t ibuf[328];
        memset(ibuf, 0, sizeof(ibuf));
        *(uint32_t *)(ibuf + 0x00u) = 64u;
        *(uint32_t *)(ibuf + 0x0Cu) = 0x0000DD8Bu; /* IRIS_INFO query */
        *(uint32_t *)(ibuf + 0x14u) = 0xFFFFFFFFu;
        *(uint32_t *)(ibuf + 0x40u) = 5u;          /* action=5: query + active encode diag in sfrText */
        esc.pPrivateDriverData = ibuf;
        esc.PrivateDriverDataSize = (uint32_t)sizeof(ibuf);
        int32_t rcI = fnEsc(&esc);
        const uint32_t *ed = (const uint32_t *)(ibuf + 0x108u);
        VplLogError("HangDiag: d3dEv=%d devRem=0x%08lX | PREEMPT(rc=%d st=%u curR=%u pSt=%u sub=[%llu,%llu,%llu] done=[%llu,%llu,%llu] trig=%llu comp=%llu to=%llu) | IRIS(rc=%d st=%u state=%u ctrl=0x%08X msg=%u lastT=0x%08X enc=[magic=0x%X sub=%u comp=%u pipe=%u evt=%u pend=%u len=%u lastSt=0x%X fl=0x%X esub=%u efail=%u eto=%u])",
                    d3dEventDone, (unsigned long)rem,
                    rcP, *(uint32_t *)(pbuf + 0x14u),
                    *(uint32_t *)(pbuf + 0x4Cu), *(uint32_t *)(pbuf + 0x50u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0x60u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0x68u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0x70u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0x80u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0x88u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0x90u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0xA0u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0xA8u),
                    (unsigned long long)*(uint64_t *)(pbuf + 0xB8u),
                    rcI, *(uint32_t *)(ibuf + 0x14u),
                    *(uint32_t *)(ibuf + 0x48u), *(uint32_t *)(ibuf + 0x60u),
                    *(uint32_t *)(ibuf + 0x88u), *(uint32_t *)(ibuf + 0x90u),
                    ed[0], ed[1], ed[2], ed[3], ed[4], ed[5], ed[6], ed[7], ed[8], ed[9], ed[10], ed[11]);
    } else {
        VplLogError("HangDiag: d3dEv=%d devRem=0x%08lX (no kmt)", d3dEventDone, (unsigned long)rem);
    }
}

static void ApplyColorAttrs(IMFMediaType *mt, const vpl_encoder_t *enc) {
    UINT32 range = MFNominalRange_16_235;
    UINT32 prim  = MFVideoPrimaries_BT709;
    UINT32 trc   = MFVideoTransFunc_709;
    UINT32 mtx   = MFVideoTransferMatrix_BT709;

    if (enc->hasSignalInfo) {
        if (enc->signalInfo.VideoFullRange) {
            range = MFNominalRange_0_255;
        }
        if (enc->signalInfo.ColourDescriptionPresent) {
            switch (enc->signalInfo.ColourPrimaries) {
                case 1: prim = MFVideoPrimaries_BT709; break;
                case 5: prim = MFVideoPrimaries_BT470_2_SysBG; break;
                case 6: prim = MFVideoPrimaries_SMPTE170M; break;
                case 9: prim = MFVideoPrimaries_BT2020; break;
                default: break;
            }
            switch (enc->signalInfo.TransferCharacteristics) {
                case 1:  trc = MFVideoTransFunc_709; break;
                case 6:  trc = MFVideoTransFunc_709; break;
                case 13: trc = MFVideoTransFunc_sRGB; break;
                case 14: trc = MFVideoTransFunc_2020; break;
                case 15: trc = MFVideoTransFunc_2020; break;
                case 16: trc = MFVideoTransFunc_2084; break;
                case 18: trc = MFVideoTransFunc_HLG; break;
                default: break;
            }
            switch (enc->signalInfo.MatrixCoefficients) {
                case 1: mtx = MFVideoTransferMatrix_BT709; break;
                case 5:
                case 6: mtx = MFVideoTransferMatrix_BT601; break;
                case 9: mtx = MFVideoTransferMatrix_BT2020_10; break;
                default: break;
            }
        }
    } else if (enc->isHdr10) {
        prim = MFVideoPrimaries_BT2020;
        trc  = MFVideoTransFunc_2084;
        mtx  = MFVideoTransferMatrix_BT2020_10;
    }

    IMFMediaType_SetUINT32(mt, &MF_MT_VIDEO_NOMINAL_RANGE, range);
    IMFMediaType_SetUINT32(mt, &MF_MT_VIDEO_PRIMARIES, prim);
    IMFMediaType_SetUINT32(mt, &MF_MT_TRANSFER_FUNCTION, trc);
    IMFMediaType_SetUINT32(mt, &MF_MT_YUV_MATRIX, mtx);

    if (enc->isHdr10) {
        MT_CUSTOM_VIDEO_PRIMARIES p3 = {
            0.680f, 0.320f,
            0.265f, 0.690f,
            0.150f, 0.060f,
            0.3127f, 0.3290f
        };
        IMFMediaType_SetBlob(mt, &MF_MT_CUSTOM_VIDEO_PRIMARIES, (const UINT8 *)&p3, sizeof(p3));
        IMFMediaType_SetUINT32(mt, &MF_MT_MAX_MASTERING_LUMINANCE, 1000u);
        IMFMediaType_SetUINT32(mt, &MF_MT_MIN_MASTERING_LUMINANCE, 50u);
        IMFMediaType_SetUINT32(mt, &MF_MT_MAX_LUMINANCE_LEVEL, 1000u);
        IMFMediaType_SetUINT32(mt, &MF_MT_MAX_FRAME_AVERAGE_LUMINANCE_LEVEL, 400u);
    }
}

/* ---- Annex-B NAL Scanner (extract VPS/SPS/PPS and classify IDR/I/P) ---- */

static uint16_t InspectAndCacheNals(vpl_encoder_t *enc, const uint8_t *buf, uint32_t len) {
    int hasIdr = 0;
    int hasI = 0;
    uint32_t pos = 0;

    while (pos + 4 <= len) {
        uint32_t sc = 0;
        if (buf[pos] == 0 && buf[pos + 1] == 0 && buf[pos + 2] == 0 && buf[pos + 3] == 1) {
            sc = 4;
        } else if (buf[pos] == 0 && buf[pos + 1] == 0 && buf[pos + 2] == 1) {
            sc = 3;
        } else {
            pos++;
            continue;
        }

        uint32_t nalStart = pos + sc;
        if (nalStart >= len) break;

        uint32_t nextSc = len;
        for (uint32_t q = nalStart + 1; q + 3 <= len; q++) {
            if (buf[q] == 0 && buf[q + 1] == 0 &&
                (buf[q + 2] == 1 || (q + 3 < len && buf[q + 2] == 0 && buf[q + 3] == 1))) {
                nextSc = q;
                break;
            }
        }
        uint32_t totalLen = nextSc - pos;

        if (enc->isHevc) {
            uint8_t nt = (uint8_t)((buf[nalStart] >> 1) & 0x3Fu);
            if (nt == 32 && totalLen <= MAX_HDR_BUF) {
                memcpy(enc->vpsBuf, buf + pos, totalLen);
                enc->vpsLen = totalLen;
            } else if (nt == 33 && totalLen <= MAX_HDR_BUF) {
                memcpy(enc->spsBuf, buf + pos, totalLen);
                enc->spsLen = totalLen;
            } else if (nt == 34 && totalLen <= MAX_HDR_BUF) {
                memcpy(enc->ppsBuf, buf + pos, totalLen);
                enc->ppsLen = totalLen;
            } else if (nt == 19 || nt == 20 || nt == 21) {
                hasIdr = 1;
                hasI = 1;
            }
        } else {
            uint8_t nt = (uint8_t)(buf[nalStart] & 0x1Fu);
            if (nt == 7 && totalLen <= MAX_HDR_BUF) {
                memcpy(enc->spsBuf, buf + pos, totalLen);
                enc->spsLen = totalLen;
            } else if (nt == 8 && totalLen <= MAX_HDR_BUF) {
                memcpy(enc->ppsBuf, buf + pos, totalLen);
                enc->ppsLen = totalLen;
            } else if (nt == 5) {
                hasIdr = 1;
                hasI = 1;
            }
        }
        pos = nextSc;
    }

    if (enc->spsLen > 0 && enc->ppsLen > 0 && (!enc->isHevc || enc->vpsLen > 0)) {
        enc->headersCached = 1;
    }

    if (hasIdr) return (uint16_t)(MFX_FRAMETYPE_I | MFX_FRAMETYPE_IDR | MFX_FRAMETYPE_REF);
    if (hasI)   return (uint16_t)(MFX_FRAMETYPE_I | MFX_FRAMETYPE_REF);
    return (uint16_t)(MFX_FRAMETYPE_P | MFX_FRAMETYPE_REF);
}

/* ---- Parameter Validation ---- */

static mfxStatus ValidateEncodeParams(const mfxVideoParam *par) {
    if (!par) return MFX_ERR_NULL_PTR;

    mfxU32 codec = par->mfx.CodecId;
    if (codec != MFX_CODEC_AVC && codec != MFX_CODEC_HEVC) {
        VplLog("Validate: unsupported CodecId=0x%08X", (unsigned)codec);
        return MFX_ERR_UNSUPPORTED;
    }

    mfxU32 fourcc = par->mfx.FrameInfo.FourCC;
    mfxU16 chroma = par->mfx.FrameInfo.ChromaFormat;
    mfxU16 bdl    = par->mfx.FrameInfo.BitDepthLuma;
    mfxU16 prof   = par->mfx.CodecProfile;

    /* Reject YUV444 everywhere (SM8750 Iris VPU35 is 4:2:0 only) */
    if (chroma != 0 && chroma != MFX_CHROMAFORMAT_YUV420) {
        VplLog("Validate: unsupported ChromaFormat=%u", (unsigned)chroma);
        return MFX_ERR_UNSUPPORTED;
    }
    if (fourcc == MFX_FOURCC_AYUV || fourcc == MFX_FOURCC_Y410 ||
        fourcc == MFX_FOURCC_YUY2 || fourcc == MFX_FOURCC_RGB4) {
        VplLog("Validate: unsupported FourCC=0x%08X", (unsigned)fourcc);
        return MFX_ERR_UNSUPPORTED;
    }

    if (codec == MFX_CODEC_AVC) {
        if (fourcc != 0 && fourcc != MFX_FOURCC_NV12) {
            VplLog("Validate: AVC unsupported FourCC=0x%08X", (unsigned)fourcc);
            return MFX_ERR_UNSUPPORTED;
        }
        if (bdl != 0 && bdl != 8) {
            VplLog("Validate: AVC unsupported BitDepth=%u", (unsigned)bdl);
            return MFX_ERR_UNSUPPORTED;
        }
        if (prof == 244 || prof == MFX_PROFILE_AVC_HIGH10 ||
            prof == MFX_PROFILE_AVC_HIGH_422) {
            VplLog("Validate: AVC unsupported Profile=%u", (unsigned)prof);
            return MFX_ERR_UNSUPPORTED;
        }
    } else {
        if (fourcc != 0 && fourcc != MFX_FOURCC_NV12 && fourcc != MFX_FOURCC_P010) {
            VplLog("Validate: HEVC unsupported FourCC=0x%08X", (unsigned)fourcc);
            return MFX_ERR_UNSUPPORTED;
        }
        if (prof == MFX_PROFILE_HEVC_REXT || prof == MFX_PROFILE_HEVC_SCC) {
            VplLog("Validate: HEVC unsupported Profile=%u", (unsigned)prof);
            return MFX_ERR_UNSUPPORTED;
        }
    }

    uint32_t w = par->mfx.FrameInfo.CropW ? par->mfx.FrameInfo.CropW : par->mfx.FrameInfo.Width;
    uint32_t h = par->mfx.FrameInfo.CropH ? par->mfx.FrameInfo.CropH : par->mfx.FrameInfo.Height;
    if (w < 128 || h < 128 || w > 8192 || h > 8192) {
        VplLog("Validate: invalid dimensions %ux%u", w, h);
        return MFX_ERR_INVALID_VIDEO_PARAM;
    }

    return MFX_ERR_NONE;
}

/* ---- MFT Lifecycle ---- */

static void EncoderDestroyMft(vpl_encoder_t *enc) {
    if (!enc) return;
    if (enc->mft) {
        IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_NOTIFY_END_STREAMING, 0);
    }
    if (enc->codecApi) { ICodecAPI_Release(enc->codecApi); enc->codecApi = NULL; }
    if (enc->evGen)    { IMFMediaEventGenerator_Release(enc->evGen); enc->evGen = NULL; }
    if (enc->mft)      { IMFTransform_Release(enc->mft); enc->mft = NULL; }
    if (enc->waitTimer){ CloseHandle(enc->waitTimer); enc->waitTimer = NULL; }
    if (enc->dxgiMgr)  { IMFDXGIDeviceManager_Release(enc->dxgiMgr); enc->dxgiMgr = NULL; }
    for (int i = 0; i < COPY_POOL_SIZE; i++) {
        if (enc->copyPool[i]) { ID3D11Texture2D_Release(enc->copyPool[i]); enc->copyPool[i] = NULL; }
    }
    if (enc->stagingTex) { ID3D11Texture2D_Release(enc->stagingTex); enc->stagingTex = NULL; }
    if (enc->d3dCtx)     { ID3D11DeviceContext_Release(enc->d3dCtx); enc->d3dCtx = NULL; }
    if (enc->d3dDev)     { ID3D11Device_Release(enc->d3dDev); enc->d3dDev = NULL; }
    IrisKmdCloseAdapter(enc);
    enc->needInputCount = 0;
    enc->haveOutputCount = 0;
    enc->inFlight = 0;
    enc->draining = 0;
    enc->drainDone = 0;
    enc->tsHead = enc->tsTail = 0;
}

static void ParseVideoParamsIntoEncoder(vpl_encoder_t *enc, const mfxVideoParam *par) {
    enc->params = *par;
    enc->params.ExtParam = NULL;
    enc->params.NumExtParam = 0;

    enc->isHevc = (par->mfx.CodecId == MFX_CODEC_HEVC) ? 1 : 0;
    enc->is10Bit = (par->mfx.FrameInfo.FourCC == MFX_FOURCC_P010 ||
                    par->mfx.FrameInfo.BitDepthLuma == 10 ||
                    (enc->isHevc && par->mfx.CodecProfile == MFX_PROFILE_HEVC_MAIN10)) ? 1 : 0;

    enc->width  = par->mfx.FrameInfo.CropW ? par->mfx.FrameInfo.CropW : par->mfx.FrameInfo.Width;
    enc->height = par->mfx.FrameInfo.CropH ? par->mfx.FrameInfo.CropH : par->mfx.FrameInfo.Height;
    /* Ensure even dimensions for 4:2:0 */
    enc->width  &= ~1u;
    enc->height &= ~1u;

    enc->fpsNum = par->mfx.FrameInfo.FrameRateExtN ? par->mfx.FrameInfo.FrameRateExtN : 60u;
    enc->fpsDen = par->mfx.FrameInfo.FrameRateExtD ? par->mfx.FrameInfo.FrameRateExtD : 1u;
    if (enc->fpsNum > 240u * enc->fpsDen) {
        enc->fpsNum = 60u;
        enc->fpsDen = 1u;
    }

    uint32_t mult = par->mfx.BRCParamMultiplier ? par->mfx.BRCParamMultiplier : 1u;
    uint32_t tkbps = par->mfx.TargetKbps * mult;
    uint32_t mkbps = par->mfx.MaxKbps * mult;
    if (tkbps == 0) tkbps = 8000u;
    if (tkbps < 200u) tkbps = 200u;
    if (tkbps > 200000u) tkbps = 200000u;
    if (mkbps < tkbps) mkbps = tkbps;

    enc->bitrateBps    = tkbps * 1000u;
    enc->maxBitrateBps = mkbps * 1000u;

    switch (par->mfx.RateControlMethod) {
        case MFX_RATECONTROL_CQP:
            enc->rcMode = 3u;
            enc->qp = par->mfx.QPP ? par->mfx.QPP : (par->mfx.QPI ? par->mfx.QPI : 24u);
            break;
        case MFX_RATECONTROL_CBR:
            enc->rcMode = 0u;
            break;
        case MFX_RATECONTROL_VBR:
        case MFX_RATECONTROL_VCM:
        case MFX_RATECONTROL_QVBR:
        default:
            /* For real-time 0-B-frame low-latency streaming (AsyncDepth <= 1, GopRefDist <= 1,
             * e.g. Sunshine + ABR where MaxKbps may exceed TargetKbps), ALWAYS use CBR (rc=0,
             * STAGE_1) to guarantee true 0-frame firmware lookahead, peak Iris VPU35 clock boost,
             * and exact-frame on-demand ForceIDR. Use PeakVBR (rc=1) only for non-realtime VBR. */
            if ((par->AsyncDepth <= 1u && par->mfx.GopRefDist <= 1u) ||
                mkbps <= tkbps + (tkbps / 10u) + 100u) {
                enc->rcMode = 0u;
            } else {
                enc->rcMode = 1u;
            }
            break;
    }

    /* Sunshine requests huge GopPicSize (0x7FFF / 0xFFFF) and drives IDR via forced_idr */
    uint32_t gop = par->mfx.GopPicSize;
    if (gop == 0 || gop > 65535u) gop = 65535u;
    enc->gopSize = gop;

    enc->hasSignalInfo = 0;
    enc->isHdr10 = 0;
    mfxExtVideoSignalInfo *vsi = (mfxExtVideoSignalInfo *)FindExtBuffer(
        par->ExtParam, par->NumExtParam, MFX_EXTBUFF_VIDEO_SIGNAL_INFO);
    if (vsi) {
        enc->signalInfo = *vsi;
        enc->hasSignalInfo = 1;
        if (enc->isHevc && enc->is10Bit &&
            vsi->ColourDescriptionPresent &&
            vsi->TransferCharacteristics == 16) {
            enc->isHdr10 = 1;
        }
    }
}

static mfxStatus EncoderCreateMft(vpl_session_t *s, vpl_encoder_t *enc) {
    ID3D11Device *dev = SessionGetD3D11(s);
    if (dev) {
        ID3D11Device_AddRef(dev);
        enc->d3dDev = dev;
        enc->mftOwnedDevice = 0;
    } else {
        D3D_FEATURE_LEVEL fl = D3D_FEATURE_LEVEL_11_0;
        HRESULT hrD = D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL,
                                        D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
                                        NULL, 0, D3D11_SDK_VERSION,
                                        &enc->d3dDev, &fl, NULL);
        if (FAILED(hrD) || !enc->d3dDev) {
            VplLog("EncoderCreateMft: fallback D3D11CreateDevice failed hr=0x%08lX", (unsigned long)hrD);
            return MFX_ERR_DEVICE_FAILED;
        }
        enc->mftOwnedDevice = 1;
    }

    /* Ensure multithread protection on D3D11 device (required by Media Foundation + Sunshine) */
    ID3D11Multithread *mt = NULL;
    if (SUCCEEDED(ID3D11Device_QueryInterface(enc->d3dDev, &IID_ID3D11Multithread, (void **)&mt)) && mt) {
        ID3D11Multithread_SetMultithreadProtected(mt, TRUE);
        ID3D11Multithread_Release(mt);
    }

    ID3D11Device_GetImmediateContext(enc->d3dDev, &enc->d3dCtx);

    HRESULT hr = MFCreateDXGIDeviceManager(&enc->dxgiToken, &enc->dxgiMgr);
    if (FAILED(hr) || !enc->dxgiMgr) {
        VplLog("EncoderCreateMft: MFCreateDXGIDeviceManager failed hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }
    hr = IMFDXGIDeviceManager_ResetDevice(enc->dxgiMgr, (IUnknown *)enc->d3dDev, enc->dxgiToken);
    if (FAILED(hr)) {
        VplLog("EncoderCreateMft: ResetDevice failed hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }

    const GUID *clsid = enc->isHevc ? &kClsidQcHevcEnc : &kClsidQcH264Enc;
    hr = CoCreateInstance(clsid, NULL, CLSCTX_INPROC_SERVER, &IID_IMFTransform, (void **)&enc->mft);
    if (FAILED(hr) || !enc->mft) {
        VplLog("EncoderCreateMft: CoCreateInstance(%s) failed hr=0x%08lX",
               enc->isHevc ? "HEVC" : "H264", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }

    IMFAttributes *attrs = NULL;
    if (SUCCEEDED(IMFTransform_GetAttributes(enc->mft, &attrs)) && attrs) {
        UINT32 isAsync = 0;
        IMFAttributes_GetUINT32(attrs, &kMfTransformAsync, &isAsync);
        if (isAsync) {
            IMFAttributes_SetUINT32(attrs, &kMfTransformAsyncUnlock, 1);
        }
        IMFAttributes_Release(attrs);
    }

    hr = IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_SET_D3D_MANAGER, (ULONG_PTR)enc->dxgiMgr);
    if (FAILED(hr)) {
        VplLog("EncoderCreateMft: SET_D3D_MANAGER failed hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }

    /* Pre-SetOutputType ICodecAPI properties (Qualcomm MFT consumes RC mode, QP, LowLatency, GOP & BFrames here) */
    if (SUCCEEDED(IMFTransform_QueryInterface(enc->mft, &kIidICodecAPI, (void **)&enc->codecApi)) && enc->codecApi) {
        (void)CodecApiSetUi4(enc->codecApi, &kApiRcMode, enc->rcMode);
        (void)CodecApiSetBool(enc->codecApi, &kApiLowLatency, TRUE);
        (void)CodecApiSetUi4(enc->codecApi, &kApiBFrames, 0u);
        HRESULT hrGopPre = CodecApiSetUi4(enc->codecApi, &kApiGopSize, enc->gopSize);
        if (FAILED(hrGopPre) && enc->gopSize > 3600u) {
            hrGopPre = CodecApiSetUi4(enc->codecApi, &kApiGopSize, 3600u);
        }
        VplLog("EncoderCreateMft: Pre.GopSize(%u) hr=0x%08lX", enc->gopSize, (unsigned long)hrGopPre);
        if (enc->rcMode == 3u) {
            uint64_t q = enc->qp;
            uint64_t packed = q | (q << 16) | (q << 32);
            (void)CodecApiSetUi8(enc->codecApi, &kApiEncodeQP, q);
            (void)CodecApiSetUi8(enc->codecApi, &kApiFrameTypeQP, packed);
        } else {
            (void)CodecApiSetUi4(enc->codecApi, &kApiMeanBitRate, enc->bitrateBps);
            if (enc->rcMode == 1u) {
                (void)CodecApiSetUi4(enc->codecApi, &kApiMaxBitRate, enc->maxBitrateBps);
            }
        }
    }

    /* SetOutputType (try with full color VUI attrs first; fall back to minimal attrs if
     * Qualcomm HEVC MFT rejects Rec.601 / Full-Range combinations with E_INVALIDARG). */
    for (int attempt = 0; attempt < 2; attempt++) {
        IMFMediaType *outType = NULL;
        hr = MFCreateMediaType(&outType);
        if (FAILED(hr) || !outType) return MFX_ERR_MEMORY_ALLOC;
        IMFMediaType_SetGUID(outType, &MF_MT_MAJOR_TYPE, &MFMediaType_Video);
        IMFMediaType_SetGUID(outType, &MF_MT_SUBTYPE, enc->isHevc ? &MFVideoFormat_HEVC : &MFVideoFormat_H264);
        IMFMediaType_SetUINT32(outType, &MF_MT_AVG_BITRATE, enc->bitrateBps);
        IMFMediaType_SetUINT32(outType, &MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        IMFMediaType_SetUINT64(outType, &MF_MT_FRAME_SIZE, ((UINT64)enc->width << 32) | enc->height);
        IMFMediaType_SetUINT64(outType, &MF_MT_FRAME_RATE, ((UINT64)enc->fpsNum << 32) | enc->fpsDen);
        IMFMediaType_SetUINT64(outType, &MF_MT_PIXEL_ASPECT_RATIO, ((UINT64)1u << 32) | 1u);
        if (!enc->isHevc) {
            UINT32 h264Prof = eAVEncH264VProfile_High;
            if (enc->params.mfx.CodecProfile == MFX_PROFILE_AVC_BASELINE) h264Prof = eAVEncH264VProfile_Base;
            else if (enc->params.mfx.CodecProfile == MFX_PROFILE_AVC_MAIN) h264Prof = eAVEncH264VProfile_Main;
            IMFMediaType_SetUINT32(outType, &MF_MT_MPEG2_PROFILE, h264Prof);
        } else {
            IMFMediaType_SetUINT32(outType, &MF_MT_MPEG2_PROFILE, enc->is10Bit ? 2u : 1u);
        }
        if (attempt == 0) {
            ApplyColorAttrs(outType, enc);
        } else if (enc->isHdr10) {
            /* Keep standard HDR10 BT.2020/PQ limited-range attrs on fallback */
            IMFMediaType_SetUINT32(outType, &MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT2020);
            IMFMediaType_SetUINT32(outType, &MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_2084);
            IMFMediaType_SetUINT32(outType, &MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT2020_10);
            IMFMediaType_SetUINT32(outType, &MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235);
        }
        hr = IMFTransform_SetOutputType(enc->mft, 0, outType, 0);
        IMFMediaType_Release(outType);
        if (SUCCEEDED(hr)) break;
        VplLog("EncoderCreateMft: SetOutputType attempt=%d hr=0x%08lX (%s %ux%u 10b=%d)",
               attempt, (unsigned long)hr, enc->isHevc ? "HEVC" : "H264", enc->width, enc->height, enc->is10Bit);
    }
    if (FAILED(hr)) {
        return MFX_ERR_INVALID_VIDEO_PARAM;
    }

    /* Post-SetOutputType ICodecAPI: strictly 0 B-frames, low-latency, GOP */
    if (enc->codecApi) {
        (void)CodecApiSetBool(enc->codecApi, &kApiLowLatency, TRUE);
        (void)CodecApiSetUi4(enc->codecApi, &kApiBFrames, 0u);
        HRESULT hrGopPost = CodecApiSetUi4(enc->codecApi, &kApiGopSize, enc->gopSize);
        if (FAILED(hrGopPost) && enc->gopSize > 3600u) {
            hrGopPost = CodecApiSetUi4(enc->codecApi, &kApiGopSize, 3600u);
        }
        VplLog("EncoderCreateMft: Post.GopSize(%u) hr=0x%08lX", enc->gopSize, (unsigned long)hrGopPost);
    }

    /* SetInputType (same fallback if optional color attrs are rejected) */
    for (int attempt = 0; attempt < 2; attempt++) {
        IMFMediaType *inType = NULL;
        hr = MFCreateMediaType(&inType);
        if (FAILED(hr) || !inType) return MFX_ERR_MEMORY_ALLOC;
        IMFMediaType_SetGUID(inType, &MF_MT_MAJOR_TYPE, &MFMediaType_Video);
        IMFMediaType_SetGUID(inType, &MF_MT_SUBTYPE, enc->is10Bit ? &MFVideoFormat_P010 : &MFVideoFormat_NV12);
        IMFMediaType_SetUINT32(inType, &MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        IMFMediaType_SetUINT64(inType, &MF_MT_FRAME_SIZE, ((UINT64)enc->width << 32) | enc->height);
        IMFMediaType_SetUINT64(inType, &MF_MT_FRAME_RATE, ((UINT64)enc->fpsNum << 32) | enc->fpsDen);
        IMFMediaType_SetUINT64(inType, &MF_MT_PIXEL_ASPECT_RATIO, ((UINT64)1u << 32) | 1u);
        if (attempt == 0) {
            ApplyColorAttrs(inType, enc);
        } else if (enc->isHdr10) {
            IMFMediaType_SetUINT32(inType, &MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT2020);
            IMFMediaType_SetUINT32(inType, &MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_2084);
            IMFMediaType_SetUINT32(inType, &MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT2020_10);
            IMFMediaType_SetUINT32(inType, &MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235);
        }
        hr = IMFTransform_SetInputType(enc->mft, 0, inType, 0);
        IMFMediaType_Release(inType);
        if (SUCCEEDED(hr)) break;
        VplLog("EncoderCreateMft: SetInputType attempt=%d hr=0x%08lX", attempt, (unsigned long)hr);
    }
    if (FAILED(hr)) {
        return MFX_ERR_INVALID_VIDEO_PARAM;
    }

    hr = IMFTransform_QueryInterface(enc->mft, &IID_IMFMediaEventGenerator, (void **)&enc->evGen);
    if (FAILED(hr) || !enc->evGen) {
        VplLog("EncoderCreateMft: QI(IMFMediaEventGenerator) failed hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }
    if (!enc->waitTimer) {
        enc->waitTimer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
    }

    hr = IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0);
    if (FAILED(hr)) {
        VplLog("EncoderCreateMft: BEGIN_STREAMING failed hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }
    hr = IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0);
    if (FAILED(hr)) {
        VplLog("EncoderCreateMft: START_OF_STREAM failed hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }

    enc->needInputCount = 0;
    enc->haveOutputCount = 0;
    enc->inFlight = 0;
    enc->draining = 0;
    enc->drainDone = 0;
    enc->forceNextIdr = 1;
    enc->submittedCount = 0;
    enc->frameCount = 0;
    enc->tsHead = enc->tsTail = 0;

    VplLog("EncoderCreateMft OK: %s %ux%u @ %u/%u fps, %u kbps, 10b=%d hdr10=%d rc=%u gop=%u",
           enc->isHevc ? "HEVC" : "H264", enc->width, enc->height,
           enc->fpsNum, enc->fpsDen, enc->bitrateBps / 1000u,
           enc->is10Bit, enc->isHdr10, enc->rcMode, enc->gopSize);
    return MFX_ERR_NONE;
}

/* ---- GPU Copy Pool & Sample Construction ---- */

static ID3D11Texture2D *AcquireCopyPoolTexture(vpl_encoder_t *enc) {
    uint32_t idx = enc->copyPoolIdx % COPY_POOL_SIZE;
    enc->copyPoolIdx++;
    if (!enc->copyPool[idx]) {
        D3D11_TEXTURE2D_DESC td;
        memset(&td, 0, sizeof(td));
        td.Width = enc->width;
        td.Height = enc->height;
        td.MipLevels = 1;
        td.ArraySize = 1;
        td.Format = enc->is10Bit ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
        td.SampleDesc.Count = 1;
        td.Usage = D3D11_USAGE_DEFAULT;
        td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        HRESULT hr = ID3D11Device_CreateTexture2D(enc->d3dDev, &td, NULL, &enc->copyPool[idx]);
        if (FAILED(hr)) {
            VplLog("AcquireCopyPoolTexture failed hr=0x%08lX", (unsigned long)hr);
            return NULL;
        }
    }
    return enc->copyPool[idx];
}

static HRESULT WrapTextureAsSample(ID3D11Texture2D *tex, UINT subres,
                                   LONGLONG pts100ns, LONGLONG dur100ns,
                                   IMFSample **outSample) {
    IMFMediaBuffer *mb = NULL;
    HRESULT hr = MFCreateDXGISurfaceBuffer(&IID_ID3D11Texture2D, (IUnknown *)tex, subres, FALSE, &mb);
    if (FAILED(hr) || !mb) return hr;

    IMF2DBuffer *b2d = NULL;
    if (SUCCEEDED(IMFMediaBuffer_QueryInterface(mb, &IID_IMF2DBuffer, (void **)&b2d)) && b2d) {
        DWORD len2d = 0;
        if (SUCCEEDED(IMF2DBuffer_GetContiguousLength(b2d, &len2d))) {
            IMFMediaBuffer_SetCurrentLength(mb, len2d);
        }
        IMF2DBuffer_Release(b2d);
    }

    IMFSample *samp = NULL;
    hr = MFCreateSample(&samp);
    if (SUCCEEDED(hr) && samp) {
        IMFSample_AddBuffer(samp, mb);
        IMFSample_SetSampleTime(samp, pts100ns);
        IMFSample_SetSampleDuration(samp, dur100ns);
        *outSample = samp;
    }
    IMFMediaBuffer_Release(mb);
    return hr;
}

static HRESULT BuildSampleFromSurface(vpl_session_t *s, vpl_encoder_t *enc,
                                      mfxFrameSurface1 *surface,
                                      LONGLONG pts100ns, LONGLONG dur100ns,
                                      IMFSample **outSample) {
    ID3D11Texture2D *srcTex = NULL;
    UINT srcSubres = 0;

    if (surface->Data.MemId) {
        mfxHDLPair pair = { NULL, NULL };
        mfxFrameAllocator *alloc = SessionGetAllocator(s);
        if (alloc && alloc->GetHDL) {
            mfxStatus st = alloc->GetHDL(alloc->pthis, surface->Data.MemId, (mfxHDL *)&pair);
            if (st != MFX_ERR_NONE) {
                VplLog("BuildSample: GetHDL failed st=%d", st);
                return E_FAIL;
            }
        } else {
            pair = *(mfxHDLPair *)surface->Data.MemId;
        }
        srcTex = (ID3D11Texture2D *)pair.first;
        srcSubres = (UINT)(uintptr_t)pair.second;
    }

    if (srcTex) {
        D3D11_TEXTURE2D_DESC td;
        ID3D11Texture2D_GetDesc(srcTex, &td);

        /* Fast zero-copy path if texture matches exact MFT dimensions and is non-array (or subres 0) */
        if (td.Width == enc->width && td.Height == enc->height && srcSubres == 0) {
            ID3D11DeviceContext_Flush(enc->d3dCtx);
            return WrapTextureAsSample(srcTex, 0, pts100ns, dur100ns, outSample);
        }

        /* GPU-only VRAM-to-VRAM crop/slice copy (e.g. FFmpeg 1920x1088 aligned -> 1920x1080 MFT).
         * Zero CPU touch, <0.05 ms on Adreno 830. */
        ID3D11Texture2D *dstTex = AcquireCopyPoolTexture(enc);
        if (!dstTex) return E_OUTOFMEMORY;

        D3D11_BOX box;
        box.left   = 0;
        box.top    = 0;
        box.front  = 0;
        box.right  = (td.Width < enc->width) ? td.Width : enc->width;
        box.bottom = (td.Height < enc->height) ? td.Height : enc->height;
        box.back   = 1;
        ID3D11DeviceContext_CopySubresourceRegion(
            enc->d3dCtx, (ID3D11Resource *)dstTex, 0, 0, 0, 0,
            (ID3D11Resource *)srcTex, srcSubres, &box);
        ID3D11DeviceContext_Flush(enc->d3dCtx);
        return WrapTextureAsSample(dstTex, 0, pts100ns, dur100ns, outSample);
    }

    /* System-memory fallback (surface->Data.Y / Data.UV) */
    if (!surface->Data.Y) return E_INVALIDARG;

    if (!enc->stagingTex) {
        D3D11_TEXTURE2D_DESC td;
        memset(&td, 0, sizeof(td));
        td.Width = enc->width;
        td.Height = enc->height;
        td.MipLevels = 1;
        td.ArraySize = 1;
        td.Format = enc->is10Bit ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
        td.SampleDesc.Count = 1;
        td.Usage = D3D11_USAGE_STAGING;
        td.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        HRESULT hr = ID3D11Device_CreateTexture2D(enc->d3dDev, &td, NULL, &enc->stagingTex);
        if (FAILED(hr)) return hr;
    }

    D3D11_MAPPED_SUBRESOURCE map;
    HRESULT hr = ID3D11DeviceContext_Map(enc->d3dCtx, (ID3D11Resource *)enc->stagingTex, 0, D3D11_MAP_WRITE, 0, &map);
    if (FAILED(hr)) return hr;

    uint32_t srcPitch = surface->Data.PitchLow ? surface->Data.PitchLow : surface->Data.Pitch;
    if (srcPitch == 0) srcPitch = enc->is10Bit ? (enc->width * 2u) : enc->width;
    uint32_t rowBytes = enc->is10Bit ? (enc->width * 2u) : enc->width;

    const uint8_t *srcY = surface->Data.Y;
    const uint8_t *srcUV = surface->Data.UV ? surface->Data.UV : (srcY + (size_t)srcPitch * enc->height);
    uint8_t *dstY = (uint8_t *)map.pData;
    uint8_t *dstUV = dstY + (size_t)map.RowPitch * enc->height;

    for (uint32_t y = 0; y < enc->height; y++) {
        memcpy(dstY + (size_t)y * map.RowPitch, srcY + (size_t)y * srcPitch, rowBytes);
    }
    for (uint32_t y = 0; y < enc->height / 2u; y++) {
        memcpy(dstUV + (size_t)y * map.RowPitch, srcUV + (size_t)y * srcPitch, rowBytes);
    }
    ID3D11DeviceContext_Unmap(enc->d3dCtx, (ID3D11Resource *)enc->stagingTex, 0);

    ID3D11Texture2D *dstTex = AcquireCopyPoolTexture(enc);
    if (!dstTex) return E_OUTOFMEMORY;
    ID3D11DeviceContext_CopyResource(enc->d3dCtx, (ID3D11Resource *)dstTex, (ID3D11Resource *)enc->stagingTex);
    ID3D11DeviceContext_Flush(enc->d3dCtx);
    return WrapTextureAsSample(dstTex, 0, pts100ns, dur100ns, outSample);
}

/* ---- Core Async MFT Pump ---- */

static mfxStatus ReadOneOutputFromMft(vpl_encoder_t *enc, mfxBitstream *bs) {
    MFT_OUTPUT_DATA_BUFFER odb;
    memset(&odb, 0, sizeof(odb));
    MFT_OUTPUT_STREAM_INFO osi;
    memset(&osi, 0, sizeof(osi));
    IMFTransform_GetOutputStreamInfo(enc->mft, 0, &osi);
    int allocByCaller = ((osi.dwFlags & (MFT_OUTPUT_STREAM_PROVIDES_SAMPLES |
                                         MFT_OUTPUT_STREAM_CAN_PROVIDE_SAMPLES)) == 0);
    if (allocByCaller) {
        IMFSample *outS = NULL;
        IMFMediaBuffer *outB = NULL;
        DWORD sz = osi.cbSize ? osi.cbSize : (enc->width * enc->height * 2u);
        if (SUCCEEDED(MFCreateSample(&outS)) && SUCCEEDED(MFCreateMemoryBuffer(sz, &outB))) {
            IMFSample_AddBuffer(outS, outB);
            odb.pSample = outS;
        }
        if (outB) IMFMediaBuffer_Release(outB);
    }

    DWORD status = 0;
    HRESULT hr = IMFTransform_ProcessOutput(enc->mft, 0, 1, &odb, &status);
    if (odb.pEvents) IMFCollection_Release(odb.pEvents);
    if (FAILED(hr) || !odb.pSample) {
        if (odb.pSample) IMFSample_Release(odb.pSample);
        if (hr == MF_E_TRANSFORM_NEED_MORE_INPUT) return MFX_ERR_MORE_DATA;
        if (hr == MF_E_TRANSFORM_STREAM_CHANGE) return MFX_ERR_MORE_DATA;
        HRESULT rem = enc->d3dDev ? ID3D11Device_GetDeviceRemovedReason(enc->d3dDev) : S_OK;
        VplLogError("ReadOneOutput: ProcessOutput hr=0x%08lX status=0x%08lX devRem=0x%08lX sub=%llu inFlight=%d",
                    (unsigned long)hr, (unsigned long)status, (unsigned long)rem,
                    (unsigned long long)enc->submittedCount, enc->inFlight);
        return MFX_ERR_DEVICE_FAILED;
    }

    if (enc->inFlight > 0) enc->inFlight--;

    mfxU64 outTs = (mfxU64)MFX_TIMESTAMP_UNKNOWN;
    if (enc->tsHead != enc->tsTail) {
        outTs = enc->tsQueue[enc->tsHead % TS_QUEUE_CAP];
        enc->tsHead++;
    }

    IMFMediaBuffer *contig = NULL;
    mfxStatus res = MFX_ERR_NONE;
    if (SUCCEEDED(IMFSample_ConvertToContiguousBuffer(odb.pSample, &contig)) && contig) {
        BYTE *ptr = NULL;
        DWORD curLen = 0, maxLen = 0;
        if (SUCCEEDED(IMFMediaBuffer_Lock(contig, &ptr, &maxLen, &curLen)) && ptr && curLen > 0) {
            uint16_t ftype = InspectAndCacheNals(enc, ptr, curLen);
            if (enc->frameCount == 0 && bs) {
                VplLog("Frame 0 out: %lu B, ftype=0x%X, head=%02X %02X %02X %02X %02X %02X %02X %02X",
                       (unsigned long)curLen, (unsigned)ftype,
                       curLen > 0 ? ptr[0] : 0, curLen > 1 ? ptr[1] : 0,
                       curLen > 2 ? ptr[2] : 0, curLen > 3 ? ptr[3] : 0,
                       curLen > 4 ? ptr[4] : 0, curLen > 5 ? ptr[5] : 0,
                       curLen > 6 ? ptr[6] : 0, curLen > 7 ? ptr[7] : 0);
            }
            if (bs) {
                uint32_t avail = (bs->MaxLength > bs->DataOffset + bs->DataLength)
                                     ? (bs->MaxLength - bs->DataOffset - bs->DataLength)
                                     : 0u;
                if (curLen > avail) {
                    VplLog("ReadOneOutput: bitstream too small (%u > %u)", (unsigned)curLen, (unsigned)avail);
                    res = MFX_ERR_NOT_ENOUGH_BUFFER;
                } else {
                    memcpy(bs->Data + bs->DataOffset + bs->DataLength, ptr, curLen);
                    bs->DataLength += curLen;
                    bs->TimeStamp = outTs;
                    bs->DecodeTimeStamp = (mfxI64)outTs;
                    bs->FrameType = ftype;
                    bs->PicStruct = MFX_PICSTRUCT_PROGRESSIVE;
                    bs->DataFlag = MFX_BITSTREAM_COMPLETE_FRAME;
                }
            }
            IMFMediaBuffer_Unlock(contig);
        }
        IMFMediaBuffer_Release(contig);
    }
    IMFSample_Release(odb.pSample);
    return res;
}

static void VplSleepUs(vpl_encoder_t *enc, uint32_t us) {
    if (enc && enc->waitTimer) {
        LARGE_INTEGER due;
        due.QuadPart = -(LONGLONG)us * 10LL;
        if (SetWaitableTimer(enc->waitTimer, &due, 0, NULL, NULL, FALSE)) {
            WaitForSingleObject(enc->waitTimer, 10u);
            return;
        }
    }
    SwitchToThread();
}

/* Bounded MF event fetch using high-resolution waitable timer (~0.5ms step, 0% CPU spin,
 * fast exit on D3D11 device reset, hard timeout so Sunshine's 10s watchdog can never trip).
 * Returns: 1 = event received, 0 = timed out, -1 = fatal/device-removed error. */
static int VplGetEventBounded(vpl_encoder_t *enc, int maxWaitMs, MediaEventType *outMet, HRESULT *outSt) {
    uint64_t budgetUs = (maxWaitMs < 0) ? 1000000ULL : ((uint64_t)maxWaitMs * 1000ULL);
    uint64_t startUs = QpcNowUs();
    for (;;) {
        IMFMediaEvent *ev = NULL;
        HRESULT hr = IMFMediaEventGenerator_GetEvent(enc->evGen, MF_EVENT_FLAG_NO_WAIT, &ev);
        if (hr == MF_E_NO_EVENTS_AVAILABLE) {
            uint64_t elapsedUs = QpcNowUs() - startUs;
            if (elapsedUs >= budgetUs) {
                return 0;
            }
            if (elapsedUs >= 20000ULL && enc->d3dDev) {
                HRESULT rem = ID3D11Device_GetDeviceRemovedReason(enc->d3dDev);
                if (FAILED(rem)) {
                    VplLogError("VplGetEventBounded: D3D11 device removed hr=0x%08lX sub=%llu inFlight=%d needIn=%d haveOut=%d",
                                (unsigned long)rem, (unsigned long long)enc->submittedCount,
                                enc->inFlight, enc->needInputCount, enc->haveOutputCount);
                    return -1;
                }
            }
            VplSleepUs(enc, (elapsedUs < 10000ULL) ? 400u : 1000u);
            continue;
        }
        if (FAILED(hr) || !ev) {
            HRESULT rem = enc->d3dDev ? ID3D11Device_GetDeviceRemovedReason(enc->d3dDev) : S_OK;
            VplLogError("VplGetEventBounded: GetEvent failed hr=0x%08lX devRem=0x%08lX sub=%llu",
                        (unsigned long)hr, (unsigned long)rem, (unsigned long long)enc->submittedCount);
            return -1;
        }
        MediaEventType met = MEUnknown;
        HRESULT evSt = S_OK;
        IMFMediaEvent_GetType(ev, &met);
        IMFMediaEvent_GetStatus(ev, &evSt);
        IMFMediaEvent_Release(ev);
        *outMet = met;
        *outSt = evSt;
        return 1;
    }
}

static mfxStatus PollForOutput(vpl_encoder_t *enc, mfxBitstream *bs, int maxWaitMs) {
    /* Consume any METransformHaveOutput that arrived while waiting for METransformNeedInput */
    if (enc->haveOutputCount > 0) {
        enc->haveOutputCount--;
        return ReadOneOutputFromMft(enc, bs);
    }

    int budgetMs = (maxWaitMs < 0) ? 1000 : maxWaitMs;
    uint64_t deadlineUs = QpcNowUs() + (uint64_t)budgetMs * 1000ULL;
    for (int iter = 0; iter < 64; iter++) {
        int remMs = 0;
        if (budgetMs > 0) {
            uint64_t nowUs = QpcNowUs();
            if (nowUs >= deadlineUs) {
                if (maxWaitMs < 0) {
                    VplLogError("PollForOutput: timed out(deadline) after %d ms (sub=%llu inFlight=%d needIn=%d haveOut=%d)",
                                budgetMs, (unsigned long long)enc->submittedCount,
                                enc->inFlight, enc->needInputCount, enc->haveOutputCount);
                    VplDumpHangDiagnostics(enc);
                    return MFX_ERR_DEVICE_FAILED;
                }
                return MFX_ERR_MORE_DATA;
            }
            remMs = (int)((deadlineUs - nowUs + 999ULL) / 1000ULL);
        }
        MediaEventType met = MEUnknown;
        HRESULT evSt = S_OK;
        int got = VplGetEventBounded(enc, remMs, &met, &evSt);
        if (got == 0) {
            if (maxWaitMs < 0) {
                VplLogError("PollForOutput: timed out after %d ms (sub=%llu inFlight=%d needIn=%d haveOut=%d)",
                            budgetMs, (unsigned long long)enc->submittedCount,
                            enc->inFlight, enc->needInputCount, enc->haveOutputCount);
                VplDumpHangDiagnostics(enc);
                return MFX_ERR_DEVICE_FAILED;
            }
            return MFX_ERR_MORE_DATA;
        }
        if (got < 0) return MFX_ERR_DEVICE_FAILED;
        if (FAILED(evSt)) {
            VplLogError("PollForOutput: event met=%lu failed status=0x%08lX sub=%llu inFlight=%d",
                        (unsigned long)met, (unsigned long)evSt,
                        (unsigned long long)enc->submittedCount, enc->inFlight);
            return MFX_ERR_DEVICE_FAILED;
        }

        if (met == METransformNeedInput) {
            enc->needInputCount++;
            continue;
        } else if (met == METransformHaveOutput) {
            return ReadOneOutputFromMft(enc, bs);
        } else if (met == METransformDrainComplete) {
            enc->drainDone = 1;
            return MFX_ERR_MORE_DATA;
        }
    }
    return MFX_ERR_MORE_DATA;
}

static mfxStatus WarmupAndCacheHeaders(vpl_session_t *s, vpl_encoder_t *enc) {
    if (enc->headersCached) return MFX_ERR_NONE;

    ID3D11Texture2D *tex = AcquireCopyPoolTexture(enc);
    if (!tex) return MFX_ERR_MEMORY_ALLOC;

    /* Submit 1 blank frame + COMMAND_DRAIN so Qualcomm MFT flushes VPS/SPS/PPS immediately (~3ms) */
    while (enc->needInputCount <= 0) {
        MediaEventType met = MEUnknown;
        HRESULT evSt = S_OK;
        if (VplGetEventBounded(enc, 1000, &met, &evSt) <= 0 || FAILED(evSt)) return MFX_ERR_DEVICE_FAILED;
        if (met == METransformNeedInput) enc->needInputCount++;
        else if (met == METransformHaveOutput) enc->haveOutputCount++;
    }

    LONGLONG dur100ns = (LONGLONG)((10000000ULL * enc->fpsDen) / (enc->fpsNum ? enc->fpsNum : 60u));
    IMFSample *samp = NULL;
    HRESULT hr = WrapTextureAsSample(tex, 0, 0, dur100ns, &samp);
    if (FAILED(hr) || !samp) return MFX_ERR_DEVICE_FAILED;

    if (enc->codecApi) {
        (void)CodecApiSetUi4(enc->codecApi, &kApiForceKeyFrame, 1u);
    }
    hr = IMFTransform_ProcessInput(enc->mft, 0, samp, 0);
    IMFSample_Release(samp);
    if (FAILED(hr)) {
        VplLog("WarmupAndCacheHeaders: ProcessInput hr=0x%08lX", (unsigned long)hr);
        return MFX_ERR_DEVICE_FAILED;
    }
    enc->needInputCount--;
    enc->inFlight++;

    /* Trigger drain so single frame outputs immediately despite 1-frame MFT pipeline lookahead */
    IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_COMMAND_DRAIN, 0);
    mfxStatus st = PollForOutput(enc, NULL, -1);

    /* Wait for DrainComplete via bounded high-res poll */
    for (int i = 0; i < 16 && !enc->drainDone; i++) {
        MediaEventType met = MEUnknown;
        HRESULT evSt = S_OK;
        if (VplGetEventBounded(enc, 500, &met, &evSt) <= 0 || FAILED(evSt)) break;
        if (met == METransformDrainComplete) {
            enc->drainDone = 1;
            break;
        } else if (met == METransformHaveOutput) {
            (void)ReadOneOutputFromMft(enc, NULL);
        }
    }

    /* Recreate clean MFT stream after drain (guarantees zero stale MFT state on real frame 0) */
    EncoderDestroyMft(enc);
    mfxStatus reSt = EncoderCreateMft(s, enc);
    VplLog("WarmupAndCacheHeaders: st=%d reSt=%d vps=%u sps=%u pps=%u",
           st, reSt, enc->vpsLen, enc->spsLen, enc->ppsLen);
    return (reSt == MFX_ERR_NONE && enc->headersCached) ? MFX_ERR_NONE : reSt;
}

/* ============================================================================
 * Exported oneVPL / MFX Runtime Plugin API
 * ============================================================================ */

mfxHDL* MFX_CDECL MFXQueryImplsDescription(mfxImplCapsDeliveryFormat format, mfxU32 *num_impls) {
    InitCapsOnce();
    if (!num_impls) return NULL;
    if (format == MFX_IMPLCAPS_IMPLDESCSTRUCTURE) {
        *num_impls = 1;
        return g_descArr;
    }
    if (format == MFX_IMPLCAPS_IMPLEMENTEDFUNCTIONS) {
        *num_impls = 1;
        return g_funcsArr;
    }
    if (format == MFX_IMPLCAPS_DEVICE_ID_EXTENDED) {
        *num_impls = 1;
        return g_extArr;
    }
    *num_impls = 0;
    return NULL;
}

mfxStatus MFX_CDECL MFXReleaseImplDescription(mfxHDL hdl) {
    (void)hdl;
    return MFX_ERR_NONE;
}

static mfxStatus CreateSessionInternal(mfxSession *session) {
    if (!session) return MFX_ERR_NULL_PTR;
    vpl_session_t *s = (vpl_session_t *)calloc(1, sizeof(vpl_session_t));
    if (!s) return MFX_ERR_MEMORY_ALLOC;
    InitializeCriticalSection(&s->lock);
    s->priority = MFX_PRIORITY_NORMAL;

    HRESULT hrCom = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    if (SUCCEEDED(hrCom)) s->comInited = 1;
    if (SUCCEEDED(MFStartup(MF_VERSION, MFSTARTUP_NOSOCKET))) s->mfStarted = 1;

    *session = (mfxSession)s;
    VplLog("CreateSession -> %p", (void *)s);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXInitialize(mfxInitializationParam par, mfxSession *session) {
    (void)par;
    return CreateSessionInternal(session);
}

mfxStatus MFX_CDECL MFXInit(mfxIMPL impl, mfxVersion *ver, mfxSession *session) {
    (void)impl; (void)ver;
    return CreateSessionInternal(session);
}

mfxStatus MFX_CDECL MFXInitEx(mfxInitParam par, mfxSession *session) {
    (void)par;
    return CreateSessionInternal(session);
}

mfxStatus MFX_CDECL MFXClose(mfxSession session) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    vpl_session_t *s = (vpl_session_t *)session;
    VplLog("MFXClose(%p)", (void *)s);
    EnterCriticalSection(&s->lock);
    if (s->enc) {
        EncoderDestroyMft(s->enc);
        free(s->enc);
        s->enc = NULL;
    }
    if (s->d3dDev) {
        ID3D11Device_Release(s->d3dDev);
        s->d3dDev = NULL;
    }
    LeaveCriticalSection(&s->lock);
    DeleteCriticalSection(&s->lock);
    if (s->mfStarted) MFShutdown();
    if (s->comInited) CoUninitialize();
    free(s);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXQueryIMPL(mfxSession session, mfxIMPL *impl) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!impl) return MFX_ERR_NULL_PTR;
    *impl = MFX_IMPL_HARDWARE | MFX_IMPL_VIA_D3D11;
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXQueryVersion(mfxSession session, mfxVersion *version) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!version) return MFX_ERR_NULL_PTR;
    version->Major = 2;
    version->Minor = 5;
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXJoinSession(mfxSession session, mfxSession child) {
    if (!session || !child) return MFX_ERR_INVALID_HANDLE;
    vpl_session_t *p = (vpl_session_t *)session;
    vpl_session_t *c = (vpl_session_t *)child;
    EnterCriticalSection(&c->lock);
    c->parent = p;
    LeaveCriticalSection(&c->lock);
    VplLog("MFXJoinSession(parent=%p, child=%p)", (void *)p, (void *)c);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXDisjoinSession(mfxSession child) {
    if (!child) return MFX_ERR_INVALID_HANDLE;
    vpl_session_t *c = (vpl_session_t *)child;
    EnterCriticalSection(&c->lock);
    c->parent = NULL;
    LeaveCriticalSection(&c->lock);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXCloneSession(mfxSession session, mfxSession *clone) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!clone) return MFX_ERR_NULL_PTR;
    mfxStatus st = CreateSessionInternal(clone);
    if (st == MFX_ERR_NONE) {
        MFXJoinSession(session, *clone);
    }
    return st;
}

mfxStatus MFX_CDECL MFXSetPriority(mfxSession session, mfxPriority priority) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    ((vpl_session_t *)session)->priority = priority;
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXGetPriority(mfxSession session, mfxPriority *priority) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!priority) return MFX_ERR_NULL_PTR;
    *priority = ((vpl_session_t *)session)->priority;
    return MFX_ERR_NONE;
}

/* ---- VideoCORE ---- */

mfxStatus MFX_CDECL MFXVideoCORE_SetFrameAllocator(mfxSession session, mfxFrameAllocator *allocator) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    vpl_session_t *s = (vpl_session_t *)session;
    EnterCriticalSection(&s->lock);
    if (allocator) {
        s->alloc = *allocator;
        s->hasAlloc = 1;
    } else {
        memset(&s->alloc, 0, sizeof(s->alloc));
        s->hasAlloc = 0;
    }
    LeaveCriticalSection(&s->lock);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoCORE_SetHandle(mfxSession session, mfxHandleType type, mfxHDL hdl) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!hdl) return MFX_ERR_NULL_PTR;
    vpl_session_t *s = (vpl_session_t *)session;
    if (type == MFX_HANDLE_D3D11_DEVICE) {
        EnterCriticalSection(&s->lock);
        if (s->d3dDev) ID3D11Device_Release(s->d3dDev);
        s->d3dDev = (ID3D11Device *)hdl;
        ID3D11Device_AddRef(s->d3dDev);
        LeaveCriticalSection(&s->lock);
        VplLog("SetHandle(session=%p, D3D11_DEVICE=%p)", (void *)s, hdl);
        return MFX_ERR_NONE;
    }
    return MFX_ERR_UNSUPPORTED;
}

mfxStatus MFX_CDECL MFXVideoCORE_GetHandle(mfxSession session, mfxHandleType type, mfxHDL *hdl) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!hdl) return MFX_ERR_NULL_PTR;
    vpl_session_t *s = (vpl_session_t *)session;
    if (type == MFX_HANDLE_D3D11_DEVICE) {
        ID3D11Device *dev = SessionGetD3D11(s);
        if (!dev) return MFX_ERR_UNDEFINED_BEHAVIOR;
        *hdl = (mfxHDL)dev;
        return MFX_ERR_NONE;
    }
    return MFX_ERR_UNDEFINED_BEHAVIOR;
}

mfxStatus MFX_CDECL MFXVideoCORE_QueryPlatform(mfxSession session, mfxPlatform *platform) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!platform) return MFX_ERR_NULL_PTR;
    InitCapsOnce();
    memset(platform, 0, sizeof(*platform));
    platform->CodeName = MFX_PLATFORM_MAXIMUM;
    platform->DeviceId = g_extDevId.DeviceID;
    platform->MediaAdapterType = MFX_MEDIA_INTEGRATED;
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoCORE_SyncOperation(mfxSession session, mfxSyncPoint syncp, mfxU32 wait) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!syncp) return MFX_ERR_NULL_PTR;
    (void)wait;
    return MFX_ERR_NONE;
}

/* ---- VideoENCODE ---- */

mfxStatus MFX_CDECL MFXVideoENCODE_Query(mfxSession session, mfxVideoParam *in, mfxVideoParam *out) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!out) return MFX_ERR_NULL_PTR;
    if (!in) return MFX_ERR_NONE;

    mfxStatus st = ValidateEncodeParams(in);
    if (st != MFX_ERR_NONE) return st;

    mfxExtBuffer **savedOutExt = out->ExtParam;
    mfxU16 savedOutNumExt = out->NumExtParam;
    *out = *in;
    out->ExtParam = savedOutExt;
    out->NumExtParam = savedOutNumExt;

    /* Copy matching ext buffers if both in and out carry them */
    if (in->ExtParam && out->ExtParam) {
        for (mfxU16 i = 0; i < out->NumExtParam; i++) {
            if (!out->ExtParam[i]) continue;
            mfxExtBuffer *src = FindExtBuffer(in->ExtParam, in->NumExtParam, out->ExtParam[i]->BufferId);
            if (src && src->BufferSz == out->ExtParam[i]->BufferSz) {
                memcpy(out->ExtParam[i], src, src->BufferSz);
            }
        }
    }

    /* Low-latency 0 B-frames normalization */
    if (out->mfx.GopRefDist > 1) out->mfx.GopRefDist = 1;
    if (out->AsyncDepth == 0) out->AsyncDepth = 1;
    if (out->mfx.NumRefFrame == 0) out->mfx.NumRefFrame = 1;
    if (out->mfx.BufferSizeInKB == 0) {
        uint32_t w = out->mfx.FrameInfo.Width ? out->mfx.FrameInfo.Width : 1920u;
        uint32_t h = out->mfx.FrameInfo.Height ? out->mfx.FrameInfo.Height : 1080u;
        uint32_t kb = (w * h) / 512u;
        if (kb < 2048u) kb = 2048u;
        out->mfx.BufferSizeInKB = (mfxU16)(kb > 65000u ? 65000u : kb);
    }
    if (out->mfx.BRCParamMultiplier == 0) out->mfx.BRCParamMultiplier = 1;
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoENCODE_QueryIOSurf(mfxSession session, mfxVideoParam *par, mfxFrameAllocRequest *request) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!par || !request) return MFX_ERR_NULL_PTR;

    mfxStatus st = ValidateEncodeParams(par);
    if (st != MFX_ERR_NONE) return st;

    memset(request, 0, sizeof(*request));
    request->Info = par->mfx.FrameInfo;
    request->NumFrameMin = 2;
    request->NumFrameSuggested = 4;
    if (par->IOPattern & MFX_IOPATTERN_IN_SYSTEM_MEMORY) {
        request->Type = MFX_MEMTYPE_SYSTEM_MEMORY | MFX_MEMTYPE_FROM_ENCODE;
    } else {
        request->Type = MFX_MEMTYPE_DXVA2_PROCESSOR_TARGET | MFX_MEMTYPE_FROM_ENCODE;
    }
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoENCODE_Init(mfxSession session, mfxVideoParam *par) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!par) return MFX_ERR_NULL_PTR;

    mfxStatus st = ValidateEncodeParams(par);
    if (st != MFX_ERR_NONE) return st;

    vpl_session_t *s = (vpl_session_t *)session;
    EnterCriticalSection(&s->lock);
    if (s->enc) {
        EncoderDestroyMft(s->enc);
        free(s->enc);
        s->enc = NULL;
    }

    vpl_encoder_t *enc = (vpl_encoder_t *)calloc(1, sizeof(vpl_encoder_t));
    if (!enc) {
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_MEMORY_ALLOC;
    }

    ParseVideoParamsIntoEncoder(enc, par);
    st = EncoderCreateMft(s, enc);
    if (st != MFX_ERR_NONE) {
        EncoderDestroyMft(enc);
        free(enc);
        LeaveCriticalSection(&s->lock);
        return st;
    }

    s->enc = enc;
    LeaveCriticalSection(&s->lock);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoENCODE_Reset(mfxSession session, mfxVideoParam *par) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!par) return MFX_ERR_NULL_PTR;

    mfxStatus st = ValidateEncodeParams(par);
    if (st != MFX_ERR_NONE) return st;

    vpl_session_t *s = (vpl_session_t *)session;
    EnterCriticalSection(&s->lock);
    vpl_encoder_t *enc = s->enc;
    if (!enc) {
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_NOT_INITIALIZED;
    }

    uint32_t newW = (par->mfx.FrameInfo.CropW ? par->mfx.FrameInfo.CropW : par->mfx.FrameInfo.Width) & ~1u;
    uint32_t newH = (par->mfx.FrameInfo.CropH ? par->mfx.FrameInfo.CropH : par->mfx.FrameInfo.Height) & ~1u;
    int newHevc = (par->mfx.CodecId == MFX_CODEC_HEVC) ? 1 : 0;
    int new10b  = (par->mfx.FrameInfo.FourCC == MFX_FOURCC_P010 ||
                   par->mfx.FrameInfo.BitDepthLuma == 10) ? 1 : 0;

    if (!enc->draining && !enc->drainDone &&
        newW == enc->width && newH == enc->height && newHevc == enc->isHevc && new10b == enc->is10Bit) {
        /* Hot dynamic bitrate / QP update without recreating the Iris VPU session */
        uint32_t mult = par->mfx.BRCParamMultiplier ? par->mfx.BRCParamMultiplier : 1u;
        uint32_t tkbps = par->mfx.TargetKbps * mult;
        uint32_t mkbps = par->mfx.MaxKbps * mult;
        if (tkbps >= 200u && tkbps <= 200000u) {
            enc->bitrateBps = tkbps * 1000u;
            enc->maxBitrateBps = (mkbps >= tkbps ? mkbps : tkbps) * 1000u;
            if (enc->codecApi) {
                HRESULT hrB = CodecApiSetUi4(enc->codecApi, &kApiMeanBitRate, enc->bitrateBps);
                if (enc->rcMode == 1u) {
                    (void)CodecApiSetUi4(enc->codecApi, &kApiMaxBitRate, enc->maxBitrateBps);
                }
                VplLog("Reset(hot): bitrate=%u kbps hr=0x%08lX", tkbps, (unsigned long)hrB);
            }
        }
        enc->params = *par;
        enc->params.ExtParam = NULL;
        enc->params.NumExtParam = 0;
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_NONE;
    }

    /* Full reinit for geometry/codec change */
    EncoderDestroyMft(enc);
    enc->headersCached = 0;
    enc->vpsLen = enc->spsLen = enc->ppsLen = 0;
    ParseVideoParamsIntoEncoder(enc, par);
    st = EncoderCreateMft(s, enc);
    LeaveCriticalSection(&s->lock);
    return st;
}

mfxStatus MFX_CDECL MFXVideoENCODE_Close(mfxSession session) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    vpl_session_t *s = (vpl_session_t *)session;
    EnterCriticalSection(&s->lock);
    if (s->enc) {
        VplLog("ENCODE_Close: frames=%llu", (unsigned long long)s->enc->frameCount);
        EncoderDestroyMft(s->enc);
        free(s->enc);
        s->enc = NULL;
    }
    LeaveCriticalSection(&s->lock);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoENCODE_GetVideoParam(mfxSession session, mfxVideoParam *par) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!par) return MFX_ERR_NULL_PTR;

    vpl_session_t *s = (vpl_session_t *)session;
    EnterCriticalSection(&s->lock);
    vpl_encoder_t *enc = s->enc;
    if (!enc) {
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_NOT_INITIALIZED;
    }

    mfxExtBuffer **savedExt = par->ExtParam;
    mfxU16 savedNumExt = par->NumExtParam;
    *par = enc->params;
    par->ExtParam = savedExt;
    par->NumExtParam = savedNumExt;

    /* Ensure non-zero BufferSizeInKB so FFmpeg allocates a large enough output packet */
    uint32_t kb = (enc->width * enc->height) / 512u;
    if (kb < 2048u) kb = 2048u;
    if (kb > 65000u) kb = 65000u;
    par->mfx.BufferSizeInKB = (mfxU16)kb;
    par->mfx.BRCParamMultiplier = 1;
    par->mfx.TargetKbps = (mfxU16)((enc->bitrateBps / 1000u) > 65000u ? 65000u : (enc->bitrateBps / 1000u));
    par->mfx.MaxKbps = (mfxU16)((enc->maxBitrateBps / 1000u) > 65000u ? 65000u : (enc->maxBitrateBps / 1000u));
    par->mfx.GopRefDist = 1;
    par->mfx.NumRefFrame = 1;
    if (par->AsyncDepth == 0) par->AsyncDepth = 1;

    mfxExtCodingOptionSPSPPS *spspps = (mfxExtCodingOptionSPSPPS *)FindExtBuffer(
        par->ExtParam, par->NumExtParam, MFX_EXTBUFF_CODING_OPTION_SPSPPS);
    mfxExtCodingOptionVPS *vps = (mfxExtCodingOptionVPS *)FindExtBuffer(
        par->ExtParam, par->NumExtParam, MFX_EXTBUFF_CODING_OPTION_VPS);

    if (spspps || vps) {
        if (!enc->headersCached) {
            (void)WarmupAndCacheHeaders(s, enc);
        }
        if (spspps) {
            if (spspps->SPSBuffer && spspps->SPSBufSize >= enc->spsLen && enc->spsLen > 0) {
                memcpy(spspps->SPSBuffer, enc->spsBuf, enc->spsLen);
                spspps->SPSBufSize = (mfxU16)enc->spsLen;
            } else {
                spspps->SPSBufSize = (mfxU16)enc->spsLen;
            }
            if (spspps->PPSBuffer && spspps->PPSBufSize >= enc->ppsLen && enc->ppsLen > 0) {
                memcpy(spspps->PPSBuffer, enc->ppsBuf, enc->ppsLen);
                spspps->PPSBufSize = (mfxU16)enc->ppsLen;
            } else {
                spspps->PPSBufSize = (mfxU16)enc->ppsLen;
            }
        }
        if (vps) {
            if (vps->VPSBuffer && vps->VPSBufSize >= enc->vpsLen && enc->vpsLen > 0) {
                memcpy(vps->VPSBuffer, enc->vpsBuf, enc->vpsLen);
                vps->VPSBufSize = (mfxU16)enc->vpsLen;
            } else {
                vps->VPSBufSize = (mfxU16)enc->vpsLen;
            }
        }
    }

    LeaveCriticalSection(&s->lock);
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoENCODE_GetEncodeStat(mfxSession session, mfxEncodeStat *stat) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!stat) return MFX_ERR_NULL_PTR;
    vpl_session_t *s = (vpl_session_t *)session;
    memset(stat, 0, sizeof(*stat));
    if (s->enc) stat->NumFrame = (mfxU32)s->enc->frameCount;
    return MFX_ERR_NONE;
}

mfxStatus MFX_CDECL MFXVideoENCODE_EncodeFrameAsync(mfxSession session,
                                                    mfxEncodeCtrl *ctrl,
                                                    mfxFrameSurface1 *surface,
                                                    mfxBitstream *bs,
                                                    mfxSyncPoint *syncp) {
    if (!session) return MFX_ERR_INVALID_HANDLE;
    if (!bs || !syncp) return MFX_ERR_NULL_PTR;
    *syncp = NULL;

    vpl_session_t *s = (vpl_session_t *)session;
    EnterCriticalSection(&s->lock);
    vpl_encoder_t *enc = s->enc;
    if (!enc || !enc->mft || !enc->evGen) {
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_NOT_INITIALIZED;
    }

    /* EOF / Drain path (surface == NULL)
     * FFmpeg qsvenc drains the encoder with surface==NULL before calling MFXVideoENCODE_Reset
     * on every dynamic bitrate / ABR change! In 1-in-1-out mode (inFlight == 0 && haveOutputCount == 0),
     * there is nothing buffered to drain: return MFX_ERR_MORE_DATA immediately WITHOUT sending
     * MFT_MESSAGE_NOTIFY_END_OF_STREAM / COMMAND_DRAIN so Qualcomm's MFT stays live for hot Reset(). */
    if (!surface) {
        if (enc->inFlight <= 0 && enc->haveOutputCount <= 0) {
            LeaveCriticalSection(&s->lock);
            return MFX_ERR_MORE_DATA;
        }
        if (enc->drainDone) {
            LeaveCriticalSection(&s->lock);
            return MFX_ERR_MORE_DATA;
        }
        if (!enc->draining) {
            enc->draining = 1;
            IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_NOTIFY_END_OF_STREAM, 0);
            IMFTransform_ProcessMessage(enc->mft, MFT_MESSAGE_COMMAND_DRAIN, 0);
        }
        mfxStatus ds = PollForOutput(enc, bs, -1);
        if (ds == MFX_ERR_NONE) {
            *syncp = (mfxSyncPoint)(uintptr_t)1;
        }
        LeaveCriticalSection(&s->lock);
        return ds;
    }

    /* Wait for an input credit if we don't already have one.
     * Uses high-resolution waitable timer + D3D11 device-removed check: never hangs on GPU reset. */
    uint64_t t0 = QpcNowUs();
    while (enc->needInputCount <= 0) {
        MediaEventType met = MEUnknown;
        HRESULT evSt = S_OK;
        int got = VplGetEventBounded(enc, 1000, &met, &evSt);
        if (got <= 0 || FAILED(evSt)) {
            VplLogError("EncodeFrameAsync: NeedInput failed got=%d met=%lu evSt=0x%08lX sub=%llu inFlight=%d needIn=%d haveOut=%d",
                        got, (unsigned long)met, (unsigned long)evSt,
                        (unsigned long long)enc->submittedCount, enc->inFlight,
                        enc->needInputCount, enc->haveOutputCount);
            LeaveCriticalSection(&s->lock);
            return MFX_ERR_DEVICE_FAILED;
        }
        if (met == METransformNeedInput) {
            enc->needInputCount++;
        } else if (met == METransformHaveOutput) {
            enc->haveOutputCount++;
        } else if (met == METransformDrainComplete) {
            enc->drainDone = 1;
        }
    }
    uint64_t t1 = QpcNowUs();

    /* Force IDR if requested by caller (Sunshine forced_idr) after frame 0.
     * Frame 0 is always an IDR natively; toggling 0->1 handles MFTs that ignore repeated
     * identical SetValue(AVEncVideoForceKeyFrame, 1) calls. */
    int wantIdr = 0;
    if (enc->submittedCount > 0) {
        if (enc->forceNextIdr || (ctrl && (ctrl->FrameType & (MFX_FRAMETYPE_IDR | MFX_FRAMETYPE_I)))) {
            wantIdr = 1;
        }
    }
    enc->forceNextIdr = 0;
    if (enc->submittedCount == 0 || enc->submittedCount == 1) {
        /* Guarantee requested GOP reaches Iris VPU35 even if MFT ignored AVEncMPVGOPSize
         * or lazily created its KMD encode session during ProcessInput(0). */
        IrisKmdEscapeAction(enc, 4u, enc->gopSize);
    }
    if (wantIdr) {
        if (enc->codecApi) {
            (void)CodecApiSetUi4(enc->codecApi, &kApiForceKeyFrame, 0u);
            HRESULT hrK = CodecApiSetUi4(enc->codecApi, &kApiForceKeyFrame, 1u);
            VplLog("ForceKeyFrame(sub=%llu) hr=0x%08lX", (unsigned long long)enc->submittedCount, (unsigned long)hrK);
        }
        /* Direct KMD Iris ForceIDR escape guarantees immediate HFI_PROP_REQUEST_SYNC_FRAME(2) */
        IrisKmdEscapeAction(enc, 3u, 1u);
    }

    LONGLONG dur100ns = (LONGLONG)((10000000ULL * enc->fpsDen) / (enc->fpsNum ? enc->fpsNum : 60u));
    /* Always supply strictly monotonic PTS to Qualcomm MFT (callers like Sunshine's
     * validate_config may submit repeated frames with identical TimeStamp). Caller
     * TimeStamps are preserved 1:1 via enc->tsQueue. */
    LONGLONG pts100ns = (LONGLONG)enc->submittedCount * dur100ns;

    IMFSample *inSamp = NULL;
    HRESULT hr = BuildSampleFromSurface(s, enc, surface, pts100ns, dur100ns, &inSamp);
    if (FAILED(hr) || !inSamp) {
        VplLogError("EncodeFrameAsync: BuildSampleFromSurface failed hr=0x%08lX sub=%llu",
                    (unsigned long)hr, (unsigned long long)enc->submittedCount);
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_DEVICE_FAILED;
    }
    if (wantIdr) {
        IMFSample_SetUINT32(inSamp, &MFSampleExtension_CleanPoint, 1u);
    }

    uint64_t t2 = QpcNowUs();
    hr = IMFTransform_ProcessInput(enc->mft, 0, inSamp, 0);
    IMFSample_Release(inSamp);
    if (FAILED(hr)) {
        HRESULT rem = enc->d3dDev ? ID3D11Device_GetDeviceRemovedReason(enc->d3dDev) : S_OK;
        VplLogError("EncodeFrameAsync: ProcessInput failed hr=0x%08lX devRem=0x%08lX sub=%llu inFlight=%d draining=%d",
                    (unsigned long)hr, (unsigned long)rem, (unsigned long long)enc->submittedCount,
                    enc->inFlight, enc->draining);
        LeaveCriticalSection(&s->lock);
        return MFX_ERR_DEVICE_FAILED;
    }
    uint64_t t3 = QpcNowUs();
    enc->needInputCount--;
    enc->inFlight++;
    enc->submittedCount++;
    enc->tsQueue[enc->tsTail % TS_QUEUE_CAP] = surface->Data.TimeStamp;
    enc->tsTail++;

    /* STAGE_1 (CBR, rcMode == 0) on qcdxkm8750 .210+ runs with TRUE 0-frame lookahead
     * (strict 1-in-1-out): Frame 0 outputs immediately without waiting for Frame 1, eliminating
     * a full frame interval of streaming latency (-8.33 ms @ 120fps / -16.67 ms @ 60fps).
     * STAGE_2 (VBR/CQP, rcMode != 0) primes with 1 frame in flight before blocking GetEvent(0). */
    int minInFlight = (enc->rcMode == 0u) ? 1 : 2;
    int waitMs = (enc->inFlight < minInFlight) ? 0 : -1;
    mfxStatus outSt = PollForOutput(enc, bs, waitMs);
    uint64_t t4 = QpcNowUs();
    if (enc->submittedCount <= 5 || enc->submittedCount == 100) {
        VplLog("EncodeFrameAsync sub=%llu inFlight=%d outSt=%d bsLen=%u ftype=0x%X us[waitIn=%llu build=%llu procIn=%llu pollOut=%llu]",
               (unsigned long long)enc->submittedCount, enc->inFlight, (int)outSt,
               (unsigned)bs->DataLength, (unsigned)bs->FrameType,
               (unsigned long long)(t1 - t0), (unsigned long long)(t2 - t1),
               (unsigned long long)(t3 - t2), (unsigned long long)(t4 - t3));
    }
    if (outSt == MFX_ERR_NONE) {
        enc->frameCount++;
        *syncp = (mfxSyncPoint)(uintptr_t)1;
    }
    LeaveCriticalSection(&s->lock);
    return outSt;
}

/* ---- Unsupported DECODE / VPP / Memory Stubs Required by oneVPL Dispatcher Table ---- */

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunused-parameter"
#define UNSUP_STUB(fn, ...) mfxStatus MFX_CDECL fn(__VA_ARGS__) { return MFX_ERR_UNSUPPORTED; }

UNSUP_STUB(MFXVideoDECODE_Query, mfxSession s, mfxVideoParam *in, mfxVideoParam *out)
UNSUP_STUB(MFXVideoDECODE_QueryIOSurf, mfxSession s, mfxVideoParam *p, mfxFrameAllocRequest *r)
UNSUP_STUB(MFXVideoDECODE_Init, mfxSession s, mfxVideoParam *p)
UNSUP_STUB(MFXVideoDECODE_Reset, mfxSession s, mfxVideoParam *p)
UNSUP_STUB(MFXVideoDECODE_Close, mfxSession s)
UNSUP_STUB(MFXVideoDECODE_GetVideoParam, mfxSession s, mfxVideoParam *p)
UNSUP_STUB(MFXVideoDECODE_GetDecodeStat, mfxSession s, mfxDecodeStat *st)
UNSUP_STUB(MFXVideoDECODE_SetSkipMode, mfxSession s, mfxSkipMode m)
UNSUP_STUB(MFXVideoDECODE_GetPayload, mfxSession s, mfxU64 *ts, mfxPayload *pl)
UNSUP_STUB(MFXVideoDECODE_DecodeHeader, mfxSession s, mfxBitstream *bs, mfxVideoParam *p)
UNSUP_STUB(MFXVideoDECODE_DecodeFrameAsync, mfxSession s, mfxBitstream *bs, mfxFrameSurface1 *w, mfxFrameSurface1 **o, mfxSyncPoint *sp)

UNSUP_STUB(MFXVideoVPP_Query, mfxSession s, mfxVideoParam *in, mfxVideoParam *out)
UNSUP_STUB(MFXVideoVPP_QueryIOSurf, mfxSession s, mfxVideoParam *p, mfxFrameAllocRequest r[2])
UNSUP_STUB(MFXVideoVPP_Init, mfxSession s, mfxVideoParam *p)
UNSUP_STUB(MFXVideoVPP_Reset, mfxSession s, mfxVideoParam *p)
UNSUP_STUB(MFXVideoVPP_Close, mfxSession s)
UNSUP_STUB(MFXVideoVPP_GetVideoParam, mfxSession s, mfxVideoParam *p)
UNSUP_STUB(MFXVideoVPP_GetVPPStat, mfxSession s, mfxVPPStat *st)
UNSUP_STUB(MFXVideoVPP_RunFrameVPPAsync, mfxSession s, mfxFrameSurface1 *in, mfxFrameSurface1 *out, mfxExtVppAuxData *a, mfxSyncPoint *sp)
UNSUP_STUB(MFXVideoVPP_ProcessFrameAsync, mfxSession s, mfxFrameSurface1 *in, mfxFrameSurface1 **out)

UNSUP_STUB(MFXMemory_GetSurfaceForVPP, mfxSession s, mfxFrameSurface1 **sf)
UNSUP_STUB(MFXMemory_GetSurfaceForVPPOut, mfxSession s, mfxFrameSurface1 **sf)
UNSUP_STUB(MFXMemory_GetSurfaceForDecode, mfxSession s, mfxFrameSurface1 **sf)
UNSUP_STUB(MFXMemory_GetSurfaceForEncode, mfxSession s, mfxFrameSurface1 **sf)

UNSUP_STUB(MFXVideoDECODE_VPP_Init, mfxSession s, mfxVideoParam *dp, mfxVideoChannelParam **vp, mfxU32 n)
UNSUP_STUB(MFXVideoDECODE_VPP_DecodeFrameAsync, mfxSession s, mfxBitstream *bs, mfxU32 *sk, mfxU32 n, mfxSurfaceArray **o)
UNSUP_STUB(MFXVideoDECODE_VPP_Reset, mfxSession s, mfxVideoParam *dp, mfxVideoChannelParam **vp, mfxU32 n)
UNSUP_STUB(MFXVideoDECODE_VPP_GetChannelParam, mfxSession s, mfxVideoChannelParam *p, mfxU32 id)
UNSUP_STUB(MFXVideoDECODE_VPP_Close, mfxSession s)
#pragma clang diagnostic pop

/* ---- DLL Entry ---- */

BOOL WINAPI DllMain(HINSTANCE hInst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hInst);
        InitializeCriticalSection(&g_logLock);
        InitializeCriticalSection(&g_capsLock);
    } else if (reason == DLL_PROCESS_DETACH) {
        if (g_logFile && g_logFile != stdout && g_logFile != stderr) {
            fclose(g_logFile);
            g_logFile = NULL;
        }
        DeleteCriticalSection(&g_capsLock);
        DeleteCriticalSection(&g_logLock);
    }
    return TRUE;
}
