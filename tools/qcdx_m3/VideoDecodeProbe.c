/*
 * VideoDecodeProbe.exe — Standalone ARM64 D3D11 Video Decode & Iris VPU probe for SM8750.
 *
 * 1) Queries D3DKMTQueryAdapterInfo (KMTQAITYPE_UMDRIVERPRIVATE, KMTQAITYPE_NODEMETADATA)
 *    and QCT_ESCAPE_DADA_IRIS_INFO (0x0000DD8B) to inspect EnableIrisVpu, activeEngineMask
 *    (verifying bit 4 Compute), Node 4 = Compute, Node 3 = VIDEO_DECODE, Node 6 = VIDEO_ENCODE,
 *    UMDRIVERPRIVATE +0x35C/+0x358/+0x5AC, and +0x1A0..+0x317 (_QCTVIDEOINFO2).
 * 2) Exercises VedEscape (0x13002001 SessionCreate -> 0x13002003 SetProperty ->
 *    0x13002004 GetProperty [0x1001 & 0x4002] -> 0x13002006 GetNextEvt ->
 *    0x13001003 EncGetExtCaps -> 0x13002002 SessionDestroy) using the 64-byte
 *    qct_escape_header_t, gracefully skipping when EnableIrisVpu < 2.
 * 3) Enumerates ID3D11VideoDevice decode profiles (H.264, HEVC, VP9, AV1) and checks
 *    DXGI_FORMAT_NV12 support; when EnableIrisVpu >= 2 (or H.264 VLD profile is exposed),
 *    performs end-to-end D3D11 hardware decode of a built-in minimal valid 128x128
 *    H.264 Constrained Baseline IDR bitstream, copies output NV12 to a staging texture,
 *    and verifies Y/UV pixels are non-all-zero and non-all-black.
 */

#ifndef COBJMACROS
#define COBJMACROS
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>
#include <dxgi1_4.h>
#include <d3d11.h>
#include <dxva.h>
#ifndef _NTDEF_
typedef LONG NTSTATUS;
#endif
#include <d3dkmthk.h>

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* =========================================================================
 * Local ABI / VedEscape Definitions (docs/QCDX181_IRIS_VED_PROTOCOL.md)
 * ========================================================================= */

#define QCT_UMDRIVERPRIVATE_SIZE_VAL 1840u
#define QCT_ENGINE_COUNT             8u

#define QCT_ESCAPE_HEADER_SIZE       0x40u
#define QCT_ESCAPE_VERSION           3u
#define QCT_ESCAPE_SUBSYS_VED        9u
#define QCT_ESCAPE_SUBCMD_VED        4u
#define QCT_ESCAPE_DADA_IRIS_INFO    0x0000DD8Bu

#define VED_ESC_SET_DBG_INFO         0x13001001u
#define VED_ESC_SET_TIMESTAMP_STORE  0x13001002u
#define VED_ESC_ENC_GET_EXT_CAPS     0x13001003u
#define VED_ESC_SESSION_CREATE       0x13002001u
#define VED_ESC_SESSION_DESTROY      0x13002002u
#define VED_ESC_SESSION_SET_PROP     0x13002003u
#define VED_ESC_SESSION_GET_PROP     0x13002004u
#define VED_ESC_SESSION_SET_DBG_INFO 0x13002005u
#define VED_ESC_GET_NEXT_EVT         0x13002006u
#define VED_ESC_SESSION_POWER_IND    0x13002007u

#define VED_PROP_BUFFER_REQMT        0x1001u
#define VED_PROP_DEC_SESSION_DESC    0x2001u
#define VED_PROP_DEC_DPB_INFO        0x2002u
#define VED_PROP_DEC_OPB_CONFIG      0x2003u
#define VED_PROP_ENC_SESSION_DESC    0x4001u
#define VED_PROP_ENC_FULL_REQMT      0x4002u

#pragma pack(push, 1)
typedef struct qct_probe_engine {
    uint32_t chipFamily;
    uint32_t chipId;
    uint32_t chipRevId;
    uint32_t engineFlags;
    uint8_t  reservedEngine[32];
} qct_probe_engine_t;

typedef struct qct_video_common_caps {
    uint16_t maxWidthMb;
    uint16_t maxHeightMb;
    uint8_t  minWidthMb;
    uint8_t  minHeightMb;
    uint16_t maxBitrateMbps;
    uint32_t maxMbPerSec;
    uint16_t maxHeightMbForFrameArea;
    uint8_t  maxBFramesOrDepth;
    uint8_t  reserved;
} qct_video_common_caps_t;

typedef struct qct_video_info2 {
    uint32_t version;
    uint32_t hwVersion;
    uint32_t decCodecMask;
    uint32_t decColorMask;
    uint32_t encCodecMask;
    uint32_t encColorMask;
    qct_video_common_caps_t vc1Mpeg2DecCaps;
    qct_video_common_caps_t mpeg2H263EncCaps;
    qct_video_common_caps_t h264DecCaps;
    qct_video_common_caps_t h264EncCaps;
    uint8_t  h264EncExtCaps[36];
    qct_video_common_caps_t vc1DecCaps;
    qct_video_common_caps_t hevcDecCaps;
    uint8_t  hevcDecExtCaps[24];
    qct_video_common_caps_t hevcEncCaps;
    uint8_t  hevcEncExtCaps[32];
    qct_video_common_caps_t vp8DecCaps;
    qct_video_common_caps_t vp9DecCaps;
    uint8_t  vp9ExtEncMiscCaps[48];
    qct_video_common_caps_t av1EncCaps;
    qct_video_common_caps_t av1DecCaps;
    uint8_t  av1DecExtCaps[32];
    uint32_t trailingZero;
} qct_video_info2_t;

typedef struct qct_probe_umdriverprivate {
    uint32_t size;                      /* +0x000: 1840 */
    uint32_t abiMajor;                  /* +0x004 */
    uint32_t abiMinor;                  /* +0x008 */
    qct_probe_engine_t engines[QCT_ENGINE_COUNT]; /* +0x00C..+0x18B */
    uint32_t adapterStructVersion;      /* +0x18C */
    uint32_t gmemSizeBytes;             /* +0x190 */
    uint32_t systemMemSizeMb;           /* +0x194 */
    uint32_t activeEngineMask;          /* +0x198 */
    uint16_t sqeUcodeVer;               /* +0x19C */
    uint16_t meUcodeVer;                /* +0x19E */
    qct_video_info2_t videoInfo;        /* +0x1A0..+0x317 */
    uint32_t displayCaps;               /* +0x318 */
    uint8_t  reserved31c[60];           /* +0x31C..+0x357 */
    uint32_t chipRevision;              /* +0x358 */
    uint32_t chipId;                    /* +0x35C */
    uint8_t  mid360[0x5ACu - 0x360u];   /* +0x360..+0x5AB */
    uint32_t featureFlags;              /* +0x5AC */
    uint8_t  tail5b0[QCT_UMDRIVERPRIVATE_SIZE_VAL - 0x5B0u];
} qct_probe_umdriverprivate_t;

typedef struct qct_escape_header {
    uint32_t headerSize;    /* +0x00: 0x40 */
    uint32_t version;       /* +0x04: 3 */
    uint32_t subsystem;     /* +0x08: 9 for VED */
    uint32_t escapeCode;    /* +0x0C */
    uint32_t subCommand;    /* +0x10: 4 for VED */
    uint32_t status;        /* +0x14: 0 on success */
    uint8_t  reserved[40];  /* +0x18..+0x3F */
} qct_escape_header_t;

typedef struct qct_escape_dada_iris_info {
    qct_escape_header_t hdr;           /* +0x000 */
    uint32_t            action;        /* +0x040 */
    uint32_t            enabled;       /* +0x044 */
    uint32_t            state;         /* +0x048 */
    uint32_t            lastStep;      /* +0x04C */
    int32_t             initStatus;    /* +0x050 */
    int32_t             scmStatus;     /* +0x054 */
    uint64_t            scmResult;     /* +0x058 */
    uint32_t            ctrlStatus;    /* +0x060 */
    uint32_t            intrStatus;    /* +0x064 */
    uint32_t            corePowerSt;   /* +0x068 */
    uint32_t            pllMode;       /* +0x06C */
    uint32_t            mvs0cGdscr;    /* +0x070 */
    uint32_t            mvs0Gdscr;     /* +0x074 */
    uint32_t            smmuSlots[2];  /* +0x078 */
    uint32_t            smmuReason;    /* +0x080 */
    uint32_t            hfiInitOk;     /* +0x084 */
    uint32_t            hfiMsgCount;   /* +0x088 */
    uint32_t            hfiDbgCount;   /* +0x08C */
    uint32_t            lastMsgType;   /* +0x090 */
    uint32_t            lastMsgFlags;  /* +0x094 */
    uint64_t            queuePhys;     /* +0x098 */
    uint32_t            fwBytes;       /* +0x0A0 */
    uint32_t            fwPhNum;       /* +0x0A4 */
    char                fwVersion[96]; /* +0x0A8 */
    char                sfrText[64];   /* +0x108 */
} qct_escape_dada_iris_info_t;

typedef struct dx_ved_escape_preamble {
    uint64_t sessionHandle;       /* +0x40 */
    uint32_t reserved48;          /* +0x48 */
    uint32_t majorVersion;        /* +0x4C: 9 */
    uint32_t minorVersion;        /* +0x50: 0x0D */
    uint32_t reserved54;          /* +0x54 */
    uint32_t recommendedEngineId; /* +0x58 */
    uint32_t flags;               /* +0x5C */
    uint8_t  reserved60[32];      /* +0x60..+0x7F */
} dx_ved_escape_preamble_t;

typedef struct ved_esc_session_cmd {
    qct_escape_header_t      hdr;      /* +0x00..+0x3F */
    dx_ved_escape_preamble_t pre;      /* +0x40..+0x7F */
    uint8_t                  body[64]; /* +0x80..+0xBF */
} ved_esc_session_cmd_t;               /* 0xC0 = 192 B */

typedef struct ved_esc_set_prop_dec {
    qct_escape_header_t      hdr;              /* +0x00 */
    dx_ved_escape_preamble_t pre;              /* +0x40 */
    uint32_t                 propId;           /* +0x80 */
    uint32_t                 reserved84;       /* +0x84 */
    uint32_t                 codecType;        /* +0x88 */
    uint32_t                 width;            /* +0x8C */
    uint32_t                 height;           /* +0x90 */
    uint32_t                 pixelFormat;      /* +0x94 */
    uint32_t                 profileOrBitrate; /* +0x98 */
    uint32_t                 propFlags;        /* +0x9C */
    uint8_t                  ext[0x68];        /* +0xA0..+0x107 */
} ved_esc_set_prop_dec_t;                      /* 0x108 = 264 B */

typedef struct ved_esc_set_prop_opb {
    qct_escape_header_t      hdr;              /* +0x00 */
    dx_ved_escape_preamble_t pre;              /* +0x40 */
    uint32_t                 propId;           /* +0x80: 0x2003 */
    uint32_t                 reserved84;       /* +0x84 */
    uint32_t                 pixelFormat;      /* +0x88 */
    uint32_t                 compressedOrUbwc; /* +0x8C */
    uint32_t                 width;            /* +0x90 */
    uint32_t                 height;           /* +0x94 */
    uint8_t                  ext[0x58];        /* +0x98..+0xEF */
} ved_esc_set_prop_opb_t;                      /* 0xF0 = 240 B */

typedef struct dx_ved_buffer_reqmt {
    uint32_t pixelFormat;   /* +0x00 */
    uint32_t alignment[2];  /* +0x04..+0x08 */
    uint32_t size[2];       /* +0x0C..+0x10 */
    uint32_t height[2];     /* +0x14..+0x18 */
    uint32_t stride[2];     /* +0x1C..+0x20 */
    uint32_t bufferCount;   /* +0x24 */
    uint32_t flags;         /* +0x28 */
    uint8_t  ext[0x54];     /* +0x2C..+0x7F */
} dx_ved_buffer_reqmt_t;    /* 0x80 = 128 B */

typedef struct ved_esc_get_prop_reqmt {
    qct_escape_header_t      hdr;        /* +0x00 */
    dx_ved_escape_preamble_t pre;        /* +0x40 */
    uint32_t                 propId;     /* +0x80: 0x1001 */
    uint32_t                 reserved84; /* +0x84 */
    dx_ved_buffer_reqmt_t    reqmt;      /* +0x88..+0x107 */
} ved_esc_get_prop_reqmt_t;              /* 0x108 = 264 B */

typedef struct ved_esc_get_prop_full {
    qct_escape_header_t      hdr;        /* +0x00 */
    dx_ved_escape_preamble_t pre;        /* +0x40 */
    uint32_t                 propId;     /* +0x80: 0x4002 */
    uint32_t                 reserved84; /* +0x84 */
    uint8_t                  body[0x808];/* +0x88..+0x88F */
} ved_esc_get_prop_full_t;               /* 0x890 = 2192 B */

typedef struct ved_esc_get_next_evt {
    qct_escape_header_t      hdr;        /* +0x00 */
    dx_ved_escape_preamble_t pre;        /* +0x40 */
    uint32_t                 evtType;    /* +0x80 */
    uint32_t                 reserved84; /* +0x84 */
    uint8_t                  payload[0x280]; /* +0x88..+0x307 */
} ved_esc_get_next_evt_t;                /* 0x308 = 776 B */

typedef struct ved_esc_enc_get_ext_caps {
    qct_escape_header_t      hdr;        /* +0x00 */
    dx_ved_escape_preamble_t pre;        /* +0x40 */
    uint32_t                 width;      /* +0x80 */
    uint32_t                 height;     /* +0x84 */
    uint32_t                 codec;      /* +0x88 */
    uint8_t                  inRest[0x78]; /* +0x8C..+0x103 */
    uint32_t                 maxMbCount; /* +0x104 */
    uint32_t                 minQp;      /* +0x108 */
    uint32_t                 maxQp;      /* +0x10C */
    uint32_t                 maxTilesOrRate; /* +0x110 */
    uint32_t                 bframeSupport;  /* +0x114 */
    uint32_t                 sliceFlags; /* +0x118 */
    uint32_t                 extCaps0;   /* +0x11C */
    uint32_t                 extCaps1;   /* +0x120 */
    uint32_t                 extStatus;  /* +0x124 */
    uint8_t                  tail[0x100];/* +0x128..+0x227 */
} ved_esc_enc_get_ext_caps_t;            /* 0x228 = 552 B */
#pragma pack(pop)

_Static_assert(sizeof(qct_video_common_caps_t) == 16u, "QCTVIDEOCOMMONCAPS size");
_Static_assert(sizeof(qct_video_info2_t) == 376u, "_QCTVIDEOINFO2 size");
_Static_assert(sizeof(qct_probe_umdriverprivate_t) == 1840u, "UMDRIVERPRIVATE size");
_Static_assert(offsetof(qct_probe_umdriverprivate_t, videoInfo) == 0x1A0u, "videoInfo offset");
_Static_assert(offsetof(qct_probe_umdriverprivate_t, chipRevision) == 0x358u, "chipRevision offset");
_Static_assert(offsetof(qct_probe_umdriverprivate_t, chipId) == 0x35Cu, "chipId offset");
_Static_assert(offsetof(qct_probe_umdriverprivate_t, featureFlags) == 0x5ACu, "featureFlags offset");
_Static_assert(sizeof(qct_escape_header_t) == 0x40u, "qct_escape_header_t size");
_Static_assert(sizeof(qct_escape_dada_iris_info_t) == 328u, "qct_escape_dada_iris_info_t size");
_Static_assert(sizeof(ved_esc_session_cmd_t) == 0xC0u, "VedEscSessionCreate/Destroy size");
_Static_assert(sizeof(ved_esc_set_prop_dec_t) == 0x108u, "VedEscSetProperty(0x2001) size");
_Static_assert(sizeof(ved_esc_set_prop_opb_t) == 0xF0u, "VedEscSetProperty(0x2003) size");
_Static_assert(sizeof(ved_esc_get_prop_reqmt_t) == 0x108u, "VedEscGetProperty(0x1001) size");
_Static_assert(sizeof(ved_esc_get_prop_full_t) == 0x890u, "VedEscGetProperty(0x4002) size");
_Static_assert(sizeof(ved_esc_get_next_evt_t) == 0x308u, "VedEscGetNextEvt size");
_Static_assert(sizeof(ved_esc_enc_get_ext_caps_t) == 0x228u, "VedEscEncGetExtCaps size");

/* =========================================================================
 * Built-in Minimal Valid 128x128 H.264 Constrained Baseline IDR Bitstream
 *
 * Verified bit-for-bit against ITU-T H.264:
 *   - SPS (12 B, offset 0): 128x128 (8x8 MBs), profile_idc=66, constraint=0xC0,
 *     level=30, POC type=2, max_num_ref_frames=1, frame_mbs_only=1.
 *   - PPS (9 B, offset 12): CAVLC (entropy_coding_mode_flag=0), QP=44 (+18).
 *   - IDR Slice (83 B, offset 21): slice_type=7 (I), 64 I_16x16 DC macroblocks.
 *     MB0 encodes Intra16x16DCLevel[0]=+8, ChromaDC Cb=-64, Cr=+64; MB1..63 copy
 *     DC prediction -> uniform non-zero, non-black frame (Y=180, U=0, V=255).
 * ========================================================================= */

static const uint8_t g_h264Idr128x128[] = {
    /* SPS (12 bytes @ +0) */
    0x00, 0x00, 0x00, 0x01, 0x67, 0x42, 0xC0, 0x1E, 0xDA, 0x08, 0x11, 0x90,
    /* PPS (9 bytes @ +12) */
    0x00, 0x00, 0x00, 0x01, 0x68, 0xCE, 0x01, 0x26, 0x20,
    /* IDR Slice (83 bytes @ +21) */
    0x00, 0x00, 0x00, 0x01, 0x65, 0x88, 0x84, 0x88, 0xC5, 0x00, 0x0C, 0x70,
    0x00, 0x10, 0x5F, 0x8E, 0x00, 0x02, 0x0B, 0xD2, 0x72, 0x72, 0x72, 0x72,
    0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72,
    0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72,
    0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72,
    0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72,
    0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x72, 0x78
};
static const UINT g_h264IdrSliceOffset = 21u;
static const UINT g_h264IdrSliceSize = 83u;
static const UINT g_h264Width = 128u;
static const UINT g_h264Height = 128u;

typedef struct KmtDiagResult {
    D3DKMT_HANDLE hAdapter;
    uint32_t enableIrisVpu;
    uint32_t activeEngineMask;
    uint32_t decCodecMask;
    uint32_t decColorMask;
    uint32_t encCodecMask;
    uint32_t hwVersion;
    uint32_t chipId;
    uint32_t chipRevision;
    uint32_t featureFlags;
    UINT     totalNodes;
    int      hasNode3Decode;
    int      hasNode4Compute;
    int      hasNode6Encode;
} KmtDiagResult;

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

static const GUID LOCAL_DECODER_PROFILE_HEVC_VLD_MAIN_444 = {
    0x4008018f, 0xf537, 0x4b36, { 0x98, 0xcf, 0x61, 0xaf, 0x8a, 0x2c, 0x1a, 0x33 }
};
static const GUID LOCAL_DECODER_PROFILE_HEVC_VLD_MAIN10_EXT = {
    0x9cc55490, 0xe37c, 0x4932, { 0x86, 0x84, 0x49, 0x20, 0xf9, 0xf6, 0x40, 0x9c }
};

static const char *ProfileName(const GUID *g) {
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_H264_VLD_NOFGT))              return "H264_VLD_NOFGT";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_H264_VLD_FGT))                return "H264_VLD_FGT";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_H264_VLD_WITHFMOASO_NOFGT))   return "H264_VLD_WITHFMOASO_NOFGT";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_HEVC_VLD_MAIN))               return "HEVC_VLD_MAIN";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_HEVC_VLD_MAIN10))             return "HEVC_VLD_MAIN10";
    if (IsEqualGUID(g, &LOCAL_DECODER_PROFILE_HEVC_VLD_MAIN_444))           return "HEVC_VLD_MAIN_444";
    if (IsEqualGUID(g, &LOCAL_DECODER_PROFILE_HEVC_VLD_MAIN10_EXT))         return "HEVC_VLD_MAIN10_EXT";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_VP9_VLD_PROFILE0))            return "VP9_VLD_PROFILE0";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_VP9_VLD_10BIT_PROFILE2))      return "VP9_VLD_10BIT_PROFILE2";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_VP8_VLD))                     return "VP8_VLD";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_AV1_VLD_PROFILE0))            return "AV1_VLD_PROFILE0";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_AV1_VLD_PROFILE1))            return "AV1_VLD_PROFILE1";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_AV1_VLD_PROFILE2))            return "AV1_VLD_PROFILE2";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_VC1_VLD))                     return "VC1_VLD";
    if (IsEqualGUID(g, &D3D11_DECODER_PROFILE_MPEG2_VLD))                   return "MPEG2_VLD";
    return "OTHER";
}

static void InitEscHeader(qct_escape_header_t *hdr, uint32_t subsys, uint32_t code, uint32_t subCmd) {
    memset(hdr, 0, sizeof(*hdr));
    hdr->headerSize = QCT_ESCAPE_HEADER_SIZE;
    hdr->version = QCT_ESCAPE_VERSION;
    hdr->subsystem = subsys;
    hdr->escapeCode = code;
    hdr->subCommand = subCmd;
    hdr->status = 0xFFFFFFFFu;
}

static void InitVedPreamble(dx_ved_escape_preamble_t *pre, uint64_t sess, uint32_t engineId) {
    memset(pre, 0, sizeof(*pre));
    pre->sessionHandle = sess;
    pre->majorVersion = 9u;
    pre->minorVersion = 0x0Du;
    pre->recommendedEngineId = engineId;
}

static NTSTATUS CallEscape(D3DKMT_HANDLE hAdapter, void *buf, UINT size) {
    D3DKMT_ESCAPE esc;
    memset(&esc, 0, sizeof(esc));
    esc.hAdapter = hAdapter;
    esc.Type = D3DKMT_ESCAPE_DRIVERPRIVATE;
    esc.pPrivateDriverData = buf;
    esc.PrivateDriverDataSize = size;
    return D3DKMTEscape(&esc);
}

static int QueryIrisInfo(D3DKMT_HANDLE hAdapter, uint32_t action, qct_escape_dada_iris_info_t *out) {
    memset(out, 0, sizeof(*out));
    InitEscHeader(&out->hdr, 0u, QCT_ESCAPE_DADA_IRIS_INFO, 0u);
    out->action = action;
    NTSTATUS st = CallEscape(hAdapter, out, sizeof(*out));
    if (st < 0 || out->hdr.status != 0u) {
        return -1;
    }
    return 0;
}

static int OpenQcomKmtAdapter(KmtDiagResult *res) {
    memset(res, 0, sizeof(*res));

    D3DKMT_ENUMADAPTERS2 ea;
    memset(&ea, 0, sizeof(ea));
    NTSTATUS st = D3DKMTEnumAdapters2(&ea);
    if (st < 0 || ea.NumAdapters == 0) {
        printf("[WARN] D3DKMTEnumAdapters2 failed: 0x%08lX\n", (unsigned long)st);
        return -1;
    }
    D3DKMT_ADAPTERINFO *list = (D3DKMT_ADAPTERINFO *)calloc(ea.NumAdapters, sizeof(D3DKMT_ADAPTERINFO));
    if (!list) return -1;
    ea.pAdapters = list;
    st = D3DKMTEnumAdapters2(&ea);
    if (st < 0) {
        free(list);
        return -1;
    }

    for (ULONG i = 0; i < ea.NumAdapters; ++i) {
        D3DKMT_HANDLE h = list[i].hAdapter;
        D3DKMT_QUERY_DEVICE_IDS ids;
        memset(&ids, 0, sizeof(ids));
        D3DKMT_QUERYADAPTERINFO qai;
        memset(&qai, 0, sizeof(qai));
        qai.hAdapter = h;
        qai.Type = KMTQAITYPE_PHYSICALADAPTERDEVICEIDS;
        qai.pPrivateDriverData = &ids;
        qai.PrivateDriverDataSize = sizeof(ids);
        if (D3DKMTQueryAdapterInfo(&qai) >= 0 &&
            (ids.DeviceIds.VendorID == 0x4D4F4351u || ids.DeviceIds.VendorID == 0x5143u) &&
            !res->hAdapter) {
            res->hAdapter = h;
            printf("KMT Qualcomm Adapter: VendorID=0x%04X DeviceID=0x%04X SubSysID=0x%08X\n",
                   ids.DeviceIds.VendorID, ids.DeviceIds.DeviceID, ids.DeviceIds.SubSystemID);
        } else {
            D3DKMT_CLOSEADAPTER ca = { h };
            D3DKMTCloseAdapter(&ca);
        }
    }
    free(list);

    if (!res->hAdapter) {
        printf("[FAIL] Qualcomm KMT adapter not found.\n");
        return -1;
    }

    qct_probe_umdriverprivate_t umd;
    memset(&umd, 0, sizeof(umd));
    D3DKMT_QUERYADAPTERINFO qai;
    memset(&qai, 0, sizeof(qai));
    qai.hAdapter = res->hAdapter;
    qai.Type = KMTQAITYPE_UMDRIVERPRIVATE;
    qai.pPrivateDriverData = &umd;
    qai.PrivateDriverDataSize = sizeof(umd);
    if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
        res->activeEngineMask = umd.activeEngineMask;
        res->hwVersion = umd.videoInfo.hwVersion;
        res->decCodecMask = umd.videoInfo.decCodecMask;
        res->decColorMask = umd.videoInfo.decColorMask;
        res->encCodecMask = umd.videoInfo.encCodecMask;
        res->chipRevision = umd.chipRevision;
        res->chipId = umd.chipId;
        res->featureFlags = umd.featureFlags;
        printf("UMDRIVERPRIVATE: size=%u activeEngineMask=0x%08X (ComputeBit4=%u DecBit3=%u EncBit6=%u)\n",
               umd.size, umd.activeEngineMask,
               (umd.activeEngineMask >> 4) & 1u,
               (umd.activeEngineMask >> 3) & 1u,
               (umd.activeEngineMask >> 6) & 1u);
        printf("  chipId(+0x35C)=0x%X chipRevision(+0x358)=0x%X featureFlags(+0x5AC)=0x%08X\n",
               umd.chipId, umd.chipRevision, umd.featureFlags);
        printf("  _QCTVIDEOINFO2: ver=%u hwVer=0x%08X decCodec=0x%04X decColor=0x%02X encCodec=0x%04X encColor=0x%02X\n",
               umd.videoInfo.version, umd.videoInfo.hwVersion,
               umd.videoInfo.decCodecMask, umd.videoInfo.decColorMask,
               umd.videoInfo.encCodecMask, umd.videoInfo.encColorMask);
        if (umd.videoInfo.h264DecCaps.maxWidthMb) {
            printf("  H264 DecCaps: min=%ux%u max=%ux%u maxMb/s=%u\n",
                   (unsigned)umd.videoInfo.h264DecCaps.minWidthMb * 16u,
                   (unsigned)umd.videoInfo.h264DecCaps.minHeightMb * 16u,
                   (unsigned)umd.videoInfo.h264DecCaps.maxWidthMb * 16u,
                   (unsigned)umd.videoInfo.h264DecCaps.maxHeightMb * 16u,
                   umd.videoInfo.h264DecCaps.maxMbPerSec);
        }
    } else {
        printf("[WARN] KMTQAITYPE_UMDRIVERPRIVATE failed\n");
    }

    for (UINT node = 0; node < 8; ++node) {
        D3DKMT_NODEMETADATA nmd;
        memset(&nmd, 0, sizeof(nmd));
        nmd.NodeOrdinalAndAdapterIndex = node;
        memset(&qai, 0, sizeof(qai));
        qai.hAdapter = res->hAdapter;
        qai.Type = KMTQAITYPE_NODEMETADATA;
        qai.pPrivateDriverData = &nmd;
        qai.PrivateDriverDataSize = sizeof(nmd);
        if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
            res->totalNodes++;
            if (node == 3 && nmd.NodeData.EngineType == DXGK_ENGINE_TYPE_VIDEO_DECODE) res->hasNode3Decode = 1;
            if (node == 4) res->hasNode4Compute = 1;
            if (node == 6 && nmd.NodeData.EngineType == DXGK_ENGINE_TYPE_VIDEO_ENCODE) res->hasNode6Encode = 1;
            printf("  Node[%u]: EngineType=%s(%d) FriendlyName=\"%ls\"\n",
                   node, EngineTypeName(nmd.NodeData.EngineType), (int)nmd.NodeData.EngineType,
                   nmd.NodeData.FriendlyName);
        }
    }
    printf("WDDM Nodes: total=%u Node3(VIDEO_DECODE)=%s Node4(Compute)=%s Node6(VIDEO_ENCODE)=%s\n",
           res->totalNodes,
           res->hasNode3Decode ? "YES" : "NO",
           res->hasNode4Compute ? "YES" : "NO",
           res->hasNode6Encode ? "YES" : "NO");

    qct_escape_dada_iris_info_t iris;
    if (QueryIrisInfo(res->hAdapter, 0u, &iris) == 0) {
        res->enableIrisVpu = iris.enabled;
        printf("0xDD8B Iris Info: EnableIrisVpu=%u state=%u lastStep=%u initSt=0x%08X hfiInitOk=%u fw=\"%s\"\n",
               iris.enabled, iris.state, iris.lastStep, (unsigned)iris.initStatus,
               iris.hfiInitOk, iris.fwVersion[0] ? iris.fwVersion : "(none)");
    } else {
        printf("0xDD8B Iris Info: escape not supported or failed\n");
    }

    return 0;
}

static int ExerciseVedEscapes(const KmtDiagResult *diag) {
    printf("\n--- VedEscape Protocol Probe (0x13001003 / 0x13002001..2006) ---\n");
    if (diag->enableIrisVpu < 2u) {
        ved_esc_session_cmd_t probe;
        memset(&probe, 0, sizeof(probe));
        InitEscHeader(&probe.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_CREATE, QCT_ESCAPE_SUBCMD_VED);
        InitVedPreamble(&probe.pre, 0ULL, 3u);
        NTSTATUS st = CallEscape(diag->hAdapter, &probe, sizeof(probe));
        printf("[SKIP] EnableIrisVpu=%u (<2): VedEscape(0x13002001) probe returned st=0x%08lX hdrStatus=0x%X (gracefully skipped)\n",
               diag->enableIrisVpu, (unsigned long)st, probe.hdr.status);
        return 0;
    }

    int failures = 0;

    /* 1. 0x13002001 VedEscSessionCreate */
    ved_esc_session_cmd_t createCmd;
    memset(&createCmd, 0, sizeof(createCmd));
    InitEscHeader(&createCmd.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_CREATE, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&createCmd.pre, 0ULL, 3u);
    NTSTATUS st = CallEscape(diag->hAdapter, &createCmd, sizeof(createCmd));
    uint64_t sess = createCmd.pre.sessionHandle;
    if (st < 0 || createCmd.hdr.status != 0u || sess == 0ULL) {
        printf("[FAIL] VedEscSessionCreate(0x13002001) failed: st=0x%08lX hdrStatus=0x%X sess=%llu\n",
               (unsigned long)st, createCmd.hdr.status, (unsigned long long)sess);
        return 1;
    }
    printf("[OK] VedEscSessionCreate(0x13002001): sessionHandle=%llu\n", (unsigned long long)sess);

    /* Observe lazy VPU35 boot via 0xDD8B */
    qct_escape_dada_iris_info_t irisAfter;
    if (QueryIrisInfo(diag->hAdapter, 0u, &irisAfter) == 0) {
        printf("  Post-SessionCreate 0xDD8B: state=%u hfiInitOk=%u ctrlSt=0x%08X fw=\"%s\"\n",
               irisAfter.state, irisAfter.hfiInitOk, irisAfter.ctrlStatus,
               irisAfter.fwVersion[0] ? irisAfter.fwVersion : "(none)");
    }

    /* 2. 0x13002003 VedEscSessionSetProperty (0x2001 H.264 128x128 NV12 + 0x2003 OPB) */
    ved_esc_set_prop_dec_t setDec;
    memset(&setDec, 0, sizeof(setDec));
    InitEscHeader(&setDec.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_SET_PROP, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&setDec.pre, sess, 3u);
    setDec.propId = VED_PROP_DEC_SESSION_DESC;
    setDec.codecType = 0u; /* H264 */
    setDec.width = g_h264Width;
    setDec.height = g_h264Height;
    setDec.pixelFormat = 1u; /* NV12 */
    setDec.profileOrBitrate = 66u;
    st = CallEscape(diag->hAdapter, &setDec, sizeof(setDec));
    if (st < 0 || setDec.hdr.status != 0u) {
        printf("[FAIL] VedEscSessionSetProperty(0x2001) failed: st=0x%08lX hdrStatus=0x%X\n",
               (unsigned long)st, setDec.hdr.status);
        failures++;
    } else {
        printf("[OK] VedEscSessionSetProperty(0x2001 H264 %ux%u NV12)\n", g_h264Width, g_h264Height);
    }

    ved_esc_set_prop_opb_t setOpb;
    memset(&setOpb, 0, sizeof(setOpb));
    InitEscHeader(&setOpb.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_SET_PROP, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&setOpb.pre, sess, 3u);
    setOpb.propId = VED_PROP_DEC_OPB_CONFIG;
    setOpb.pixelFormat = 1u;
    setOpb.compressedOrUbwc = 0u;
    setOpb.width = g_h264Width;
    setOpb.height = g_h264Height;
    st = CallEscape(diag->hAdapter, &setOpb, sizeof(setOpb));
    if (st < 0 || setOpb.hdr.status != 0u) {
        printf("[WARN] VedEscSessionSetProperty(0x2003) returned st=0x%08lX hdrStatus=0x%X\n",
               (unsigned long)st, setOpb.hdr.status);
    } else {
        printf("[OK] VedEscSessionSetProperty(0x2003 OPB %ux%u NV12)\n", g_h264Width, g_h264Height);
    }

    /* 3. 0x13002004 VedEscSessionGetProperty (0x1001 & 0x4002) */
    ved_esc_get_prop_reqmt_t getReq;
    memset(&getReq, 0, sizeof(getReq));
    InitEscHeader(&getReq.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_GET_PROP, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&getReq.pre, sess, 3u);
    getReq.propId = VED_PROP_BUFFER_REQMT;
    getReq.reqmt.pixelFormat = 1u; /* NV12 output port */
    st = CallEscape(diag->hAdapter, &getReq, sizeof(getReq));
    if (st < 0 || getReq.hdr.status != 0u) {
        printf("[FAIL] VedEscSessionGetProperty(0x1001) failed: st=0x%08lX hdrStatus=0x%X\n",
               (unsigned long)st, getReq.hdr.status);
        failures++;
    } else {
        printf("[OK] VedEscSessionGetProperty(0x1001): stride=%u height=%u size=%u bufCnt=%u\n",
               getReq.reqmt.stride[0], getReq.reqmt.height[0],
               getReq.reqmt.size[0], getReq.reqmt.bufferCount);
    }

    /* Also exercise 0x13002004 propId=0x4002 (0x890 B BUFFER_REQMT) */
    ved_esc_get_prop_full_t getFull;
    memset(&getFull, 0, sizeof(getFull));
    InitEscHeader(&getFull.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_GET_PROP, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&getFull.pre, sess, 3u);
    getFull.propId = VED_PROP_ENC_FULL_REQMT;
    st = CallEscape(diag->hAdapter, &getFull, sizeof(getFull));
    printf("[%s] VedEscSessionGetProperty(0x4002, 0x890B): st=0x%08lX hdrStatus=0x%X\n",
           (st >= 0 && getFull.hdr.status == 0u) ? "OK" : "INFO",
           (unsigned long)st, getFull.hdr.status);

    /* 4. 0x13002006 VedEscGetNextEvt */
    ved_esc_get_next_evt_t getEvt;
    memset(&getEvt, 0, sizeof(getEvt));
    InitEscHeader(&getEvt.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_GET_NEXT_EVT, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&getEvt.pre, sess, 3u);
    st = CallEscape(diag->hAdapter, &getEvt, sizeof(getEvt));
    if (st < 0 || getEvt.hdr.status != 0u) {
        printf("[FAIL] VedEscGetNextEvt(0x13002006) failed: st=0x%08lX hdrStatus=0x%X\n",
               (unsigned long)st, getEvt.hdr.status);
        failures++;
    } else {
        printf("[OK] VedEscGetNextEvt(0x13002006): evtType=%u\n", getEvt.evtType);
    }

    /* 5. 0x13001003 VedEscEncGetExtCaps */
    ved_esc_enc_get_ext_caps_t encCaps;
    memset(&encCaps, 0, sizeof(encCaps));
    InitEscHeader(&encCaps.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_ENC_GET_EXT_CAPS, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&encCaps.pre, sess, 6u);
    encCaps.width = 1920u;
    encCaps.height = 1080u;
    encCaps.codec = 0u; /* H264 */
    st = CallEscape(diag->hAdapter, &encCaps, sizeof(encCaps));
    if (st < 0 || encCaps.hdr.status != 0u) {
        printf("[FAIL] VedEscEncGetExtCaps(0x13001003) failed: st=0x%08lX hdrStatus=0x%X\n",
               (unsigned long)st, encCaps.hdr.status);
        failures++;
    } else {
        printf("[OK] VedEscEncGetExtCaps(0x13001003): maxMb=%u minQp=0x%X maxQp=0x%X bframe=%u sliceFlags=0x%X\n",
               encCaps.maxMbCount, encCaps.minQp, encCaps.maxQp,
               encCaps.bframeSupport, encCaps.sliceFlags);
    }

    /* 6. 0x13002002 VedEscSessionDestroy */
    ved_esc_session_cmd_t destroyCmd;
    memset(&destroyCmd, 0, sizeof(destroyCmd));
    InitEscHeader(&destroyCmd.hdr, QCT_ESCAPE_SUBSYS_VED, VED_ESC_SESSION_DESTROY, QCT_ESCAPE_SUBCMD_VED);
    InitVedPreamble(&destroyCmd.pre, sess, 3u);
    st = CallEscape(diag->hAdapter, &destroyCmd, sizeof(destroyCmd));
    if (st < 0 || destroyCmd.hdr.status != 0u) {
        printf("[FAIL] VedEscSessionDestroy(0x13002002) failed: st=0x%08lX hdrStatus=0x%X\n",
               (unsigned long)st, destroyCmd.hdr.status);
        failures++;
    } else {
        printf("[OK] VedEscSessionDestroy(0x13002002): sessionHandle=%llu closed\n",
               (unsigned long long)sess);
    }

    return failures ? 1 : 0;
}

static void FillPicParamsH264(DXVA_PicParams_H264 *pp) {
    memset(pp, 0, sizeof(*pp));
    pp->wFrameWidthInMbsMinus1 = (USHORT)((g_h264Width / 16u) - 1u);
    pp->wFrameHeightInMbsMinus1 = (USHORT)((g_h264Height / 16u) - 1u);
    pp->CurrPic.Index7Bits = 0u;
    pp->CurrPic.AssociatedFlag = 0u;
    pp->num_ref_frames = 1u;

    pp->chroma_format_idc = 1u;   /* 4:2:0 */
    pp->RefPicFlag = 1u;          /* IDR nal_ref_idc=3 */
    pp->MbsConsecutiveFlag = 1u;
    pp->frame_mbs_only_flag = 1u;
    pp->IntraPicFlag = 1u;

    pp->StatusReportFeedbackNumber = 1u;
    for (UINT i = 0; i < 16u; ++i) {
        pp->RefFrameList[i].bPicEntry = 0xFFu;
    }
    pp->ContinuationFlag = 1u;
    pp->pic_init_qp_minus26 = 18; /* QP = 44 matching PPS */
    pp->pic_order_cnt_type = 2u;
    pp->direct_8x8_inference_flag = 1u;
}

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
    printf("=== VideoDecodeProbe (SM8750 D3D11 Hardware Video Decode + Iris VPU) ===\n");

    KmtDiagResult kmt;
    if (OpenQcomKmtAdapter(&kmt) != 0) {
        return 1;
    }

    int failures = 0;

    /* Verify Compute node bit 4 preservation unconditionally */
    if ((kmt.activeEngineMask & 0x10u) == 0u || !kmt.hasNode4Compute) {
        printf("[FAIL] Compute node regression detected: activeEngineMask=0x%08X Node4Compute=%d\n",
               kmt.activeEngineMask, kmt.hasNode4Compute);
        failures++;
    } else {
        printf("[OK] Compute node preserved (Node 4 + activeEngineMask bit 4 = 1)\n");
    }

    if (kmt.enableIrisVpu >= 2u) {
        if (!kmt.hasNode3Decode || (kmt.activeEngineMask & 0x08u) == 0u) {
            printf("[FAIL] EnableIrisVpu=%u but Node 3 VIDEO_DECODE / activeEngineMask bit 3 missing\n",
                   kmt.enableIrisVpu);
            failures++;
        }
        if (!kmt.hasNode6Encode || (kmt.activeEngineMask & 0x40u) == 0u) {
            printf("[WARN] EnableIrisVpu=%u: Node 6 VIDEO_ENCODE / bit 6 missing (mask=0x%08X)\n",
                   kmt.enableIrisVpu, kmt.activeEngineMask);
        }
    }

    if (ExerciseVedEscapes(&kmt) != 0) {
        failures++;
    }

    /* D3D11 Device + ID3D11VideoDevice + ID3D11VideoContext */
    printf("\n--- D3D11 Video Decoder Profile Enumeration & H.264 IDR Decode ---\n");
    IDXGIFactory4 *factory = NULL;
    HRESULT hr = CreateDXGIFactory1(&IID_IDXGIFactory4, (void **)&factory);
    if (FAILED(hr)) {
        printf("[FAIL] CreateDXGIFactory1 failed: 0x%08lX\n", (unsigned long)hr);
        D3DKMT_CLOSEADAPTER ca = { kmt.hAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    IDXGIAdapter1 *qcomAdapter = NULL;
    for (UINT i = 0;; ++i) {
        IDXGIAdapter1 *cand = NULL;
        if (IDXGIFactory4_EnumAdapters1(factory, i, &cand) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(cand, &desc))) {
            if ((desc.VendorId == 0x4D4F4351u || desc.VendorId == 0x5143u) &&
                !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) && !qcomAdapter) {
                qcomAdapter = cand;
                printf("DXGI Adapter: \"%ls\" VendorId=0x%04X DeviceId=0x%04X\n",
                       desc.Description, desc.VendorId, desc.DeviceId);
                continue;
            }
        }
        IDXGIAdapter1_Release(cand);
    }
    IDXGIFactory4_Release(factory);

    if (!qcomAdapter) {
        printf("[FAIL] Qualcomm DXGI adapter not found.\n");
        D3DKMT_CLOSEADAPTER ca = { kmt.hAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    D3D_FEATURE_LEVEL reqLevels[] = { D3D_FEATURE_LEVEL_11_1, D3D_FEATURE_LEVEL_11_0 };
    D3D_FEATURE_LEVEL gotLevel = D3D_FEATURE_LEVEL_11_0;
    ID3D11Device *dev = NULL;
    ID3D11DeviceContext *ctx = NULL;
    hr = D3D11CreateDevice(
        (IDXGIAdapter *)qcomAdapter, D3D_DRIVER_TYPE_UNKNOWN, NULL,
        D3D11_CREATE_DEVICE_VIDEO_SUPPORT, reqLevels, 2, D3D11_SDK_VERSION,
        &dev, &gotLevel, &ctx);
    IDXGIAdapter1_Release(qcomAdapter);
    if (FAILED(hr)) {
        printf("[FAIL] D3D11CreateDevice(VIDEO_SUPPORT) failed: 0x%08lX\n", (unsigned long)hr);
        D3DKMT_CLOSEADAPTER ca = { kmt.hAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    ID3D11VideoDevice *videoDev = NULL;
    ID3D11VideoContext *videoCtx = NULL;
    hr = ID3D11Device_QueryInterface(dev, &IID_ID3D11VideoDevice, (void **)&videoDev);
    if (SUCCEEDED(hr)) {
        hr = ID3D11DeviceContext_QueryInterface(ctx, &IID_ID3D11VideoContext, (void **)&videoCtx);
    }
    if (FAILED(hr) || !videoDev || !videoCtx) {
        printf("[FAIL] QueryInterface(ID3D11VideoDevice/Context) failed: 0x%08lX\n", (unsigned long)hr);
        if (videoCtx) ID3D11VideoContext_Release(videoCtx);
        if (videoDev) ID3D11VideoDevice_Release(videoDev);
        ID3D11DeviceContext_Release(ctx);
        ID3D11Device_Release(dev);
        D3DKMT_CLOSEADAPTER ca = { kmt.hAdapter };
        D3DKMTCloseAdapter(&ca);
        return 1;
    }

    UINT profileCount = ID3D11VideoDevice_GetVideoDecoderProfileCount(videoDev);
    printf("ID3D11VideoDevice Decode Profile Count: %u\n", profileCount);

    int hasH264 = 0, hasHevc = 0, hasVp9 = 0, hasAv1 = 0, h264Nv12Ok = 0;
    GUID h264Profile = D3D11_DECODER_PROFILE_H264_VLD_NOFGT;

    for (UINT i = 0; i < profileCount; ++i) {
        GUID prof;
        memset(&prof, 0, sizeof(prof));
        if (SUCCEEDED(ID3D11VideoDevice_GetVideoDecoderProfile(videoDev, i, &prof))) {
            BOOL nv12Sup = FALSE;
            ID3D11VideoDevice_CheckVideoDecoderFormat(videoDev, &prof, DXGI_FORMAT_NV12, &nv12Sup);
            const char *name = ProfileName(&prof);
            printf("  [%2u] %-28s {%08lX-%04X-%04X-%02X%02X-%02X%02X%02X%02X%02X%02X} NV12=%s\n",
                   i, name,
                   (unsigned long)prof.Data1, prof.Data2, prof.Data3,
                   prof.Data4[0], prof.Data4[1], prof.Data4[2], prof.Data4[3],
                   prof.Data4[4], prof.Data4[5], prof.Data4[6], prof.Data4[7],
                   nv12Sup ? "YES" : "NO");
            if (IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_H264_VLD_NOFGT)) {
                hasH264 = 1;
                h264Nv12Ok = nv12Sup ? 1 : 0;
            } else if (IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_HEVC_VLD_MAIN) ||
                       IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_HEVC_VLD_MAIN10)) {
                hasHevc = 1;
            } else if (IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_VP9_VLD_PROFILE0) ||
                       IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_VP9_VLD_10BIT_PROFILE2)) {
                hasVp9 = 1;
            } else if (IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_AV1_VLD_PROFILE0) ||
                       IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_AV1_VLD_PROFILE1) ||
                       IsEqualGUID(&prof, &D3D11_DECODER_PROFILE_AV1_VLD_PROFILE2)) {
                hasAv1 = 1;
            }
        }
    }
    printf("Codec Summary: H264=%s HEVC=%s VP9=%s AV1=%s (H264_NV12=%s)\n",
           hasH264 ? "YES" : "NO", hasHevc ? "YES" : "NO",
           hasVp9 ? "YES" : "NO", hasAv1 ? "YES" : "NO",
           h264Nv12Ok ? "YES" : "NO");

    if (kmt.enableIrisVpu < 2u && !hasH264) {
        printf("[SKIP] EnableIrisVpu=%u (<2) and no D3D11 decode profiles exposed; skipping hardware H.264 decode.\n",
               kmt.enableIrisVpu);
        ID3D11VideoContext_Release(videoCtx);
        ID3D11VideoDevice_Release(videoDev);
        ID3D11DeviceContext_Release(ctx);
        ID3D11Device_Release(dev);
        D3DKMT_CLOSEADAPTER ca = { kmt.hAdapter };
        D3DKMTCloseAdapter(&ca);
        if (failures != 0 || requireEnabled) return 1;
        return 0;
    }

    if (!hasH264 || !hasHevc || !hasVp9 || !hasAv1) {
        printf("[WARN] Missing one or more expected decode profiles (H264=%d HEVC=%d VP9=%d AV1=%d)\n",
               hasH264, hasHevc, hasVp9, hasAv1);
        if (!hasH264 || !h264Nv12Ok) {
            printf("[FAIL] H264_VLD_NOFGT with DXGI_FORMAT_NV12 is required for hardware decode.\n");
            failures++;
        }
    }

    if (hasH264 && h264Nv12Ok) {
        D3D11_VIDEO_DECODER_DESC decDesc;
        memset(&decDesc, 0, sizeof(decDesc));
        decDesc.Guid = h264Profile;
        decDesc.SampleWidth = g_h264Width;
        decDesc.SampleHeight = g_h264Height;
        decDesc.OutputFormat = DXGI_FORMAT_NV12;

        UINT cfgCount = 0;
        hr = ID3D11VideoDevice_GetVideoDecoderConfigCount(videoDev, &decDesc, &cfgCount);
        if (FAILED(hr) || cfgCount == 0) {
            printf("[FAIL] GetVideoDecoderConfigCount failed: hr=0x%08lX count=%u\n",
                   (unsigned long)hr, cfgCount);
            failures++;
        } else {
            D3D11_VIDEO_DECODER_CONFIG chosenCfg;
            memset(&chosenCfg, 0, sizeof(chosenCfg));
            int foundCfg = 0;
            for (UINT c = 0; c < cfgCount; ++c) {
                D3D11_VIDEO_DECODER_CONFIG cand;
                if (SUCCEEDED(ID3D11VideoDevice_GetVideoDecoderConfig(videoDev, &decDesc, c, &cand))) {
                    if (!foundCfg || cand.ConfigBitstreamRaw == 2u) {
                        chosenCfg = cand;
                        foundCfg = 1;
                        if (cand.ConfigBitstreamRaw == 2u) break;
                    }
                }
            }
            printf("[OK] Selected H.264 decoder config (count=%u ConfigBitstreamRaw=%u MinRT=%u)\n",
                   cfgCount, chosenCfg.ConfigBitstreamRaw, chosenCfg.ConfigMinRenderTargetBuffCount);

            ID3D11VideoDecoder *decoder = NULL;
            hr = ID3D11VideoDevice_CreateVideoDecoder(videoDev, &decDesc, &chosenCfg, &decoder);
            if (FAILED(hr) || !decoder) {
                printf("[FAIL] CreateVideoDecoder failed: 0x%08lX\n", (unsigned long)hr);
                failures++;
            } else {
                printf("[OK] CreateVideoDecoder(H264 %ux%u NV12) succeeded\n", g_h264Width, g_h264Height);

                D3D11_TEXTURE2D_DESC td;
                memset(&td, 0, sizeof(td));
                td.Width = g_h264Width;
                td.Height = g_h264Height;
                td.MipLevels = 1;
                td.ArraySize = 1;
                td.Format = DXGI_FORMAT_NV12;
                td.SampleDesc.Count = 1;
                td.Usage = D3D11_USAGE_DEFAULT;
                td.BindFlags = D3D11_BIND_DECODER;

                ID3D11Texture2D *decTex = NULL;
                ID3D11Texture2D *stageTex = NULL;
                hr = ID3D11Device_CreateTexture2D(dev, &td, NULL, &decTex);
                if (SUCCEEDED(hr)) {
                    td.Usage = D3D11_USAGE_STAGING;
                    td.BindFlags = 0;
                    td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                    hr = ID3D11Device_CreateTexture2D(dev, &td, NULL, &stageTex);
                }

                ID3D11VideoDecoderOutputView *vdov = NULL;
                if (SUCCEEDED(hr)) {
                    D3D11_VIDEO_DECODER_OUTPUT_VIEW_DESC vdovDesc;
                    memset(&vdovDesc, 0, sizeof(vdovDesc));
                    vdovDesc.DecodeProfile = h264Profile;
                    vdovDesc.ViewDimension = D3D11_VDOV_DIMENSION_TEXTURE2D;
                    vdovDesc.Texture2D.ArraySlice = 0;
                    hr = ID3D11VideoDevice_CreateVideoDecoderOutputView(
                        videoDev, (ID3D11Resource *)decTex, &vdovDesc, &vdov);
                }

                if (FAILED(hr) || !vdov) {
                    printf("[FAIL] CreateTexture2D/CreateVideoDecoderOutputView failed: 0x%08lX\n",
                           (unsigned long)hr);
                    failures++;
                } else {
                    hr = ID3D11VideoContext_DecoderBeginFrame(videoCtx, decoder, vdov, 0, NULL);
                    if (FAILED(hr)) {
                        printf("[FAIL] DecoderBeginFrame failed: 0x%08lX\n", (unsigned long)hr);
                        failures++;
                    } else {
                        void *pPic = NULL, *pQm = NULL, *pBs = NULL, *pSl = NULL;
                        UINT szPic = 0, szQm = 0, szBs = 0, szSl = 0;

                        HRESULT hr1 = ID3D11VideoContext_GetDecoderBuffer(
                            videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_PICTURE_PARAMETERS, &szPic, &pPic);
                        HRESULT hr2 = ID3D11VideoContext_GetDecoderBuffer(
                            videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_INVERSE_QUANTIZATION_MATRIX, &szQm, &pQm);
                        HRESULT hr3 = ID3D11VideoContext_GetDecoderBuffer(
                            videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_BITSTREAM, &szBs, &pBs);
                        HRESULT hr4 = ID3D11VideoContext_GetDecoderBuffer(
                            videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_SLICE_CONTROL, &szSl, &pSl);

                        if (FAILED(hr1) || FAILED(hr2) || FAILED(hr3) || FAILED(hr4) ||
                            szPic < sizeof(DXVA_PicParams_H264) ||
                            szQm < sizeof(DXVA_Qmatrix_H264) ||
                            szBs < sizeof(g_h264Idr128x128)) {
                            printf("[FAIL] GetDecoderBuffer failed (hr=0x%lX/0x%lX/0x%lX/0x%lX sz=%u/%u/%u/%u)\n",
                                   (unsigned long)hr1, (unsigned long)hr2, (unsigned long)hr3, (unsigned long)hr4,
                                   szPic, szQm, szBs, szSl);
                            failures++;
                        } else {
                            FillPicParamsH264((DXVA_PicParams_H264 *)pPic);
                            memset(pQm, 0x10, sizeof(DXVA_Qmatrix_H264));

                            UINT bsPad = sizeof(g_h264Idr128x128) + 128u;
                            if (bsPad > szBs) bsPad = szBs;
                            memset(pBs, 0, bsPad);
                            memcpy(pBs, g_h264Idr128x128, sizeof(g_h264Idr128x128));

                            UINT sliceCtrlBytes = 0;
                            if (chosenCfg.ConfigBitstreamRaw == 1u && szSl >= sizeof(DXVA_Slice_H264_Long)) {
                                DXVA_Slice_H264_Long *sl = (DXVA_Slice_H264_Long *)pSl;
                                memset(sl, 0, sizeof(*sl));
                                sl->BSNALunitDataLocation = g_h264IdrSliceOffset;
                                sl->SliceBytesInBuffer = g_h264IdrSliceSize;
                                sl->wBadSliceChopping = 0;
                                sl->first_mb_in_slice = 0;
                                sl->NumMbsForSlice = (USHORT)((g_h264Width / 16u) * (g_h264Height / 16u));
                                sl->BitOffsetToSliceData = 25u;
                                sl->slice_type = 7u;
                                sl->slice_alpha_c0_offset_div2 = 0;
                                sl->slice_beta_offset_div2 = 0;
                                for (UINT r = 0; r < 32u; ++r) {
                                    sl->RefPicList[0][r].bPicEntry = 0xFFu;
                                    sl->RefPicList[1][r].bPicEntry = 0xFFu;
                                }
                                sliceCtrlBytes = sizeof(DXVA_Slice_H264_Long);
                            } else if (szSl >= sizeof(DXVA_Slice_H264_Short)) {
                                DXVA_Slice_H264_Short *sl = (DXVA_Slice_H264_Short *)pSl;
                                memset(sl, 0, sizeof(*sl));
                                sl->BSNALunitDataLocation = g_h264IdrSliceOffset;
                                sl->SliceBytesInBuffer = g_h264IdrSliceSize;
                                sl->wBadSliceChopping = 0;
                                sliceCtrlBytes = sizeof(DXVA_Slice_H264_Short);
                            } else {
                                printf("[FAIL] Slice control buffer too small: %u\n", szSl);
                                failures++;
                            }

                            ID3D11VideoContext_ReleaseDecoderBuffer(videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_PICTURE_PARAMETERS);
                            ID3D11VideoContext_ReleaseDecoderBuffer(videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_INVERSE_QUANTIZATION_MATRIX);
                            ID3D11VideoContext_ReleaseDecoderBuffer(videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_BITSTREAM);
                            ID3D11VideoContext_ReleaseDecoderBuffer(videoCtx, decoder, D3D11_VIDEO_DECODER_BUFFER_SLICE_CONTROL);

                            if (sliceCtrlBytes > 0) {
                                D3D11_VIDEO_DECODER_BUFFER_DESC bds[4];
                                memset(bds, 0, sizeof(bds));
                                bds[0].BufferType = D3D11_VIDEO_DECODER_BUFFER_PICTURE_PARAMETERS;
                                bds[0].DataSize = sizeof(DXVA_PicParams_H264);
                                bds[1].BufferType = D3D11_VIDEO_DECODER_BUFFER_INVERSE_QUANTIZATION_MATRIX;
                                bds[1].DataSize = sizeof(DXVA_Qmatrix_H264);
                                bds[2].BufferType = D3D11_VIDEO_DECODER_BUFFER_BITSTREAM;
                                bds[2].DataSize = (UINT)sizeof(g_h264Idr128x128);
                                bds[2].NumMBsInBuffer = (g_h264Width / 16u) * (g_h264Height / 16u);
                                bds[3].BufferType = D3D11_VIDEO_DECODER_BUFFER_SLICE_CONTROL;
                                bds[3].DataSize = sliceCtrlBytes;
                                bds[3].NumMBsInBuffer = (g_h264Width / 16u) * (g_h264Height / 16u);

                                hr = ID3D11VideoContext_SubmitDecoderBuffers(videoCtx, decoder, 4, bds);
                                if (FAILED(hr)) {
                                    printf("[FAIL] SubmitDecoderBuffers failed: 0x%08lX\n", (unsigned long)hr);
                                    failures++;
                                } else {
                                    printf("[OK] SubmitDecoderBuffers(4 buffers) succeeded\n");
                                }
                            }
                        }

                        hr = ID3D11VideoContext_DecoderEndFrame(videoCtx, decoder);
                        if (FAILED(hr)) {
                            printf("[FAIL] DecoderEndFrame failed: 0x%08lX\n", (unsigned long)hr);
                            failures++;
                        } else {
                            printf("[OK] DecoderEndFrame succeeded\n");
                        }
                    }

                    ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)stageTex, (ID3D11Resource *)decTex);
                    ID3D11DeviceContext_Flush(ctx);

                    D3D11_MAPPED_SUBRESOURCE mapped;
                    memset(&mapped, 0, sizeof(mapped));
                    hr = ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)stageTex, 0, D3D11_MAP_READ, 0, &mapped);
                    if (FAILED(hr) || !mapped.pData) {
                        printf("[FAIL] Map(NV12 staging) failed: 0x%08lX\n", (unsigned long)hr);
                        failures++;
                    } else {
                        const uint8_t *base = (const uint8_t *)mapped.pData;
                        uint8_t minY = 255, maxY = 0;
                        uint64_t sumY = 0, nonZeroY = 0, nonBlackY = 0;
                        for (UINT y = 0; y < g_h264Height; ++y) {
                            const uint8_t *row = base + y * mapped.RowPitch;
                            for (UINT x = 0; x < g_h264Width; ++x) {
                                uint8_t v = row[x];
                                if (v < minY) minY = v;
                                if (v > maxY) maxY = v;
                                sumY += v;
                                if (v != 0u) nonZeroY++;
                                if (v != 0u && v != 0x10u) nonBlackY++;
                            }
                        }

                        const uint8_t *uvBase = base + g_h264Height * mapped.RowPitch;
                        uint8_t minU = 255, maxU = 0, minV = 255, maxV = 0;
                        uint64_t sumU = 0, sumV = 0, uvNonZero = 0;
                        UINT uvCount = (g_h264Width / 2u) * (g_h264Height / 2u);
                        for (UINT y = 0; y < g_h264Height / 2u; ++y) {
                            const uint8_t *row = uvBase + y * mapped.RowPitch;
                            for (UINT x = 0; x < g_h264Width / 2u; ++x) {
                                uint8_t u = row[x * 2 + 0];
                                uint8_t v = row[x * 2 + 1];
                                if (u < minU) minU = u;
                                if (u > maxU) maxU = u;
                                if (v < minV) minV = v;
                                if (v > maxV) maxV = v;
                                sumU += u;
                                sumV += v;
                                if (u != 0u || v != 0u) uvNonZero++;
                            }
                        }

                        UINT yCount = g_h264Width * g_h264Height;
                        double avgY = (double)sumY / (double)yCount;
                        double avgU = (double)sumU / (double)uvCount;
                        double avgV = (double)sumV / (double)uvCount;

                        printf("Decoded NV12 Readback (RowPitch=%u):\n", mapped.RowPitch);
                        printf("  Y  plane: min=%u max=%u avg=%.2f nonZero=%llu/%u nonBlack=%llu/%u\n",
                               minY, maxY, avgY, (unsigned long long)nonZeroY, yCount,
                               (unsigned long long)nonBlackY, yCount);
                        printf("  UV plane: U=[%u..%u avg=%.2f] V=[%u..%u avg=%.2f] nonZero=%llu/%u\n",
                               minU, maxU, avgU, minV, maxV, avgV,
                               (unsigned long long)uvNonZero, uvCount);
                        printf("  Y[0..7]:  %02X %02X %02X %02X %02X %02X %02X %02X\n",
                               base[0], base[1], base[2], base[3], base[4], base[5], base[6], base[7]);
                        printf("  UV[0..7]: %02X %02X %02X %02X %02X %02X %02X %02X\n",
                               uvBase[0], uvBase[1], uvBase[2], uvBase[3],
                               uvBase[4], uvBase[5], uvBase[6], uvBase[7]);

                        ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)stageTex, 0);

                        if (nonZeroY == 0 || nonBlackY == 0 || uvNonZero == 0) {
                            printf("[FAIL] Decoded NV12 surface is all-zero or all-black!\n");
                            failures++;
                        } else {
                            printf("[PASS] Decoded NV12 surface verified non-all-zero and non-all-black.\n");
                        }
                    }
                    ID3D11VideoDecoderOutputView_Release(vdov);
                }
                if (stageTex) ID3D11Texture2D_Release(stageTex);
                if (decTex) ID3D11Texture2D_Release(decTex);
                ID3D11VideoDecoder_Release(decoder);
            }
        }
    }

    ID3D11VideoContext_Release(videoCtx);
    ID3D11VideoDevice_Release(videoDev);
    ID3D11DeviceContext_Release(ctx);
    ID3D11Device_Release(dev);
    D3DKMT_CLOSEADAPTER ca = { kmt.hAdapter };
    D3DKMTCloseAdapter(&ca);

    if (failures == 0) {
        printf("\n[PASS] VideoDecodeProbe completed successfully.\n");
        return 0;
    }
    printf("\n[FAIL] VideoDecodeProbe detected %d failure(s).\n", failures);
    return 1;
}
