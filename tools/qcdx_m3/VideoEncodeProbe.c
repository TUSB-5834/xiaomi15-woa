/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * Standalone ARM64 Media Foundation Hardware Video Encode Probe for SM8750 Iris VPU35.
 * Enumerates MFT_CATEGORY_VIDEO_ENCODER hardware MFTs and runs live D3D11 NV12/P010 ->
 * H.264 / HEVC hardware encoding via Qualcomm's untouched HW-MFTs + open-source qcdxkm8750.sys.
 */
#define COBJMACROS
#define CINTERFACE
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mferror.h>
#include <mftransform.h>
#include <icodecapi.h>
#include <codecapi.h>
#include <objbase.h>
#include <propvarutil.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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
static const GUID kMfSampleDecodeTs = { 0x73d1072d, 0x1870, 0x4174, { 0xa0, 0x63, 0x29, 0xff, 0x4f, 0xf6, 0xc1, 0x1e } };

typedef struct enc_opts {
    int32_t  bframes;   /* -1 = default */
    int32_t  rcMode;    /* -1 = default, 0=CBR, 1=PeakVBR, 2=VBR, 3=Quality(CQP) */
    int32_t  qp;        /* -1 = default */
    int32_t  minQp;     /* -1 = default */
    int32_t  maxQp;     /* -1 = default */
    int32_t  gop;       /* -1 = default */
    uint32_t dynBitrateKbps; /* 0 = disabled; >0 = switch bitrate at frame N/2 */
} enc_opts_t;

typedef struct nal_stats {
    uint32_t sps;
    uint32_t pps;
    uint32_t vps;
    uint32_t sei;
    uint32_t idr;
    uint32_t nonIdr;
    uint32_t other;
    uint32_t sliceI;
    uint32_t sliceP;
    uint32_t sliceB;
} nal_stats_t;

typedef struct rbsp_br {
    const uint8_t *p;
    uint32_t len;
    uint32_t bitPos;
} rbsp_br_t;

static uint32_t RbspReadBit(rbsp_br_t *br) {
    if (br->bitPos >= br->len * 8u) return 0u;
    uint32_t b = (br->p[br->bitPos >> 3] >> (7u - (br->bitPos & 7u))) & 1u;
    br->bitPos++;
    return b;
}

static uint32_t RbspReadUe(rbsp_br_t *br) {
    uint32_t zeros = 0u;
    while (zeros < 24u && br->bitPos < br->len * 8u && RbspReadBit(br) == 0u) zeros++;
    uint32_t val = 0u;
    for (uint32_t i = 0u; i < zeros; i++) val = (val << 1) | RbspReadBit(br);
    return ((1u << zeros) - 1u) + val;
}

static uint32_t StripEp3(const uint8_t *src, uint32_t maxSrc, uint8_t *dst, uint32_t maxDst) {
    uint32_t out = 0u, z = 0u;
    for (uint32_t i = 0u; i < maxSrc && out < maxDst; i++) {
        uint8_t b = src[i];
        if (z == 2u && b == 3u) { z = 0u; continue; }
        dst[out++] = b;
        z = (b == 0u) ? (z + 1u) : 0u;
    }
    return out;
}

static void CountAnnexBNals(const uint8_t *buf, uint32_t len, int isHevc, nal_stats_t *st) {
    uint32_t pos = 0u;
    while (pos + 4u <= len) {
        uint32_t sc = 0u;
        if (buf[pos] == 0u && buf[pos + 1u] == 0u && buf[pos + 2u] == 0u && buf[pos + 3u] == 1u) {
            sc = 4u;
        } else if (buf[pos] == 0u && buf[pos + 1u] == 0u && buf[pos + 2u] == 1u) {
            sc = 3u;
        } else {
            pos++;
            continue;
        }
        uint32_t nal = pos + sc;
        if (nal >= len) break;
        uint32_t nextSc = len;
        for (uint32_t q = nal + 1u; q + 3u <= len; q++) {
            if (buf[q] == 0u && buf[q + 1u] == 0u && (buf[q + 2u] == 1u || (q + 3u < len && buf[q + 2u] == 0u && buf[q + 3u] == 1u))) {
                nextSc = q;
                break;
            }
        }
        if (isHevc) {
            uint8_t nt = (uint8_t)((buf[nal] >> 1) & 0x3Fu);
            if (nt == 32u) st->vps++;
            else if (nt == 33u) st->sps++;
            else if (nt == 34u) st->pps++;
            else if (nt == 39u || nt == 40u) st->sei++;
            else if (nt == 19u || nt == 20u || nt == 21u) { st->idr++; st->sliceI++; }
            else if (nt <= 9u) {
                st->nonIdr++;
                if (nal + 2u < nextSc) {
                    uint8_t rbsp[16];
                    uint32_t rlen = StripEp3(buf + nal + 2u, nextSc - (nal + 2u), rbsp, sizeof(rbsp));
                    rbsp_br_t br = { rbsp, rlen, 0u };
                    uint32_t firstSlice = RbspReadBit(&br);
                    if (firstSlice) {
                        (void)RbspReadUe(&br); /* slice_pic_parameter_set_id */
                        uint32_t stype = RbspReadUe(&br);
                        if (stype == 0u) st->sliceB++;
                        else if (stype == 1u) st->sliceP++;
                        else if (stype == 2u) st->sliceI++;
                    }
                }
            }
            else st->other++;
        } else {
            uint8_t nt = (uint8_t)(buf[nal] & 0x1Fu);
            if (nt == 7u) st->sps++;
            else if (nt == 8u) st->pps++;
            else if (nt == 6u) st->sei++;
            else if (nt == 5u) { st->idr++; st->sliceI++; }
            else if (nt == 1u) {
                st->nonIdr++;
                if (nal + 1u < nextSc) {
                    uint8_t rbsp[16];
                    uint32_t rlen = StripEp3(buf + nal + 1u, nextSc - (nal + 1u), rbsp, sizeof(rbsp));
                    rbsp_br_t br = { rbsp, rlen, 0u };
                    (void)RbspReadUe(&br); /* first_mb_in_slice */
                    uint32_t stype = RbspReadUe(&br) % 5u;
                    if (stype == 0u) st->sliceP++;
                    else if (stype == 1u) st->sliceB++;
                    else if (stype == 2u) st->sliceI++;
                }
            }
            else st->other++;
        }
        pos = nal + 1u;
    }
}

static void FillColorBarNv12(uint8_t *dst, uint32_t pitch, uint32_t w, uint32_t h, uint32_t frameIdx) {
    /* High-entropy moving textured pattern (color bars + deterministic fine luma/chroma detail)
     * so rate control (VBR/CBR/CQP/MinMaxQP/DynBitrate) and B-frame bidirectional prediction
     * produce realistic multi-Mbps bitrates instead of collapsing to ~180 kbps on flat bars. */
    static const uint8_t kY[8] = { 215, 190, 160, 138, 108,  86,  56,  36 };
    static const uint8_t kU[8] = { 128,  36, 166,  64, 192,  90, 220, 128 };
    static const uint8_t kV[8] = { 128, 146,  36,  54, 212, 220, 110, 128 };
    uint32_t shiftX = (frameIdx * 6u) % w;
    uint32_t shiftY = (frameIdx * 4u) % h;

    for (uint32_t y = 0u; y < h; y++) {
        uint8_t *row = dst + (size_t)y * pitch;
        uint32_t sy = (y + shiftY) % h;
        for (uint32_t x = 0u; x < w; x++) {
            uint32_t sx = (x + shiftX) % w;
            uint32_t bar = (sx * 8u) / w;
            if (bar > 7u) bar = 7u;
            /* Deterministic moving texture + fine grain */
            uint32_t hval = ((sx * 2654435761u) ^ (sy * 2246822519u) ^ ((sx >> 2) * 3266489917u));
            hval ^= hval >> 13;
            int32_t delta = (int32_t)(hval & 0x3Fu) - 32;
            int32_t yv = (int32_t)kY[bar] + delta + (((sx ^ sy) & 16u) ? 14 : -14);
            if (yv < 16) yv = 16;
            if (yv > 235) yv = 235;
            row[x] = (uint8_t)yv;
        }
    }
    uint8_t *uvBase = dst + (size_t)h * pitch;
    for (uint32_t y = 0u; y < h / 2u; y++) {
        uint8_t *row = uvBase + (size_t)y * pitch;
        uint32_t sy = (y * 2u + shiftY) % h;
        for (uint32_t x = 0u; x < w; x += 2u) {
            uint32_t sx = (x + shiftX) % w;
            uint32_t bar = (sx * 8u) / w;
            if (bar > 7u) bar = 7u;
            int32_t cdelta = (int32_t)(((sx + sy) & 31u)) - 16;
            int32_t uv = (int32_t)kU[bar] + cdelta;
            int32_t vv = (int32_t)kV[bar] - cdelta;
            if (uv < 16) uv = 16;
            if (uv > 240) uv = 240;
            if (vv < 16) vv = 16;
            if (vv > 240) vv = 240;
            row[x] = (uint8_t)uv;
            row[x + 1u] = (uint8_t)vv;
        }
    }
}

static void FillColorBarP010(uint8_t *dst, uint32_t pitch, uint32_t w, uint32_t h, uint32_t frameIdx) {
    static const uint8_t kY[8] = { 235, 210, 170, 145, 106,  81,  41,  16 };
    static const uint8_t kU[8] = { 128,  16, 166,  54, 202,  90, 240, 128 };
    static const uint8_t kV[8] = { 128, 146,  16,  34, 222, 240, 110, 128 };
    uint32_t shift = (frameIdx * 16u) % w;

    for (uint32_t y = 0u; y < h; y++) {
        uint16_t *row = (uint16_t *)(dst + (size_t)y * pitch);
        for (uint32_t x = 0u; x < w; x++) {
            uint32_t sx = (x + shift) % w;
            uint32_t bar = (sx * 8u) / w;
            if (bar > 7u) bar = 7u;
            row[x] = (uint16_t)((uint16_t)kY[bar] << 8);
        }
    }
    uint8_t *uvBase = dst + (size_t)h * pitch;
    for (uint32_t y = 0u; y < h / 2u; y++) {
        uint16_t *row = (uint16_t *)(uvBase + (size_t)y * pitch);
        for (uint32_t x = 0u; x < w; x += 2u) {
            uint32_t sx = (x + shift) % w;
            uint32_t bar = (sx * 8u) / w;
            if (bar > 7u) bar = 7u;
            row[x] = (uint16_t)((uint16_t)kU[bar] << 8);
            row[x + 1u] = (uint16_t)((uint16_t)kV[bar] << 8);
        }
    }
}

static void EnumerateHwEncoders(void) {
    IMFActivate **acts = NULL;
    UINT32 count = 0;
    HRESULT hr = MFTEnumEx(MFT_CATEGORY_VIDEO_ENCODER,
                           MFT_ENUM_FLAG_HARDWARE | MFT_ENUM_FLAG_SORTANDFILTER,
                           NULL, NULL, &acts, &count);
    printf("[Enum] MFTEnumEx(VIDEO_ENCODER, HARDWARE) hr=0x%08lX count=%u\n",
           (unsigned long)hr, (unsigned)count);
    if (SUCCEEDED(hr) && acts) {
        for (UINT32 i = 0; i < count; i++) {
            WCHAR name[256] = {0};
            UINT32 len = 0;
            GUID clsid = {0};
            IMFActivate_GetString(acts[i], &MFT_FRIENDLY_NAME_Attribute, name, 256, &len);
            IMFActivate_GetGUID(acts[i], &MFT_TRANSFORM_CLSID_Attribute, &clsid);
            printf("  [%u] %ls  CLSID={%08lX-%04X-%04X-%02X%02X-%02X%02X%02X%02X%02X%02X}\n",
                   (unsigned)i, name,
                   (unsigned long)clsid.Data1, clsid.Data2, clsid.Data3,
                   clsid.Data4[0], clsid.Data4[1], clsid.Data4[2], clsid.Data4[3],
                   clsid.Data4[4], clsid.Data4[5], clsid.Data4[6], clsid.Data4[7]);
            IMFActivate_Release(acts[i]);
        }
        CoTaskMemFree(acts);
    }
}

static HRESULT CreateD3D11Nv12OrP010Sample(ID3D11Device *dev, ID3D11DeviceContext *ctx,
                                           uint32_t w, uint32_t h, int is10Bit,
                                           uint32_t frameIdx, LONGLONG pts100ns,
                                           LONGLONG dur100ns, IMFSample **outSample) {
    D3D11_TEXTURE2D_DESC td;
    memset(&td, 0, sizeof(td));
    td.Width = w;
    td.Height = h;
    td.MipLevels = 1;
    td.ArraySize = 1;
    td.Format = is10Bit ? DXGI_FORMAT_P010 : DXGI_FORMAT_NV12;
    td.SampleDesc.Count = 1;
    td.Usage = D3D11_USAGE_STAGING;
    td.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;

    ID3D11Texture2D *stg = NULL;
    HRESULT hr = ID3D11Device_CreateTexture2D(dev, &td, NULL, &stg);
    if (FAILED(hr)) return hr;

    D3D11_MAPPED_SUBRESOURCE map;
    hr = ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)stg, 0, D3D11_MAP_WRITE, 0, &map);
    if (SUCCEEDED(hr)) {
        if (is10Bit) FillColorBarP010((uint8_t *)map.pData, map.RowPitch, w, h, frameIdx);
        else         FillColorBarNv12((uint8_t *)map.pData, map.RowPitch, w, h, frameIdx);
        ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)stg, 0);
    }

    td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    td.CPUAccessFlags = 0;
    ID3D11Texture2D *gpuTex = NULL;
    if (SUCCEEDED(hr)) {
        hr = ID3D11Device_CreateTexture2D(dev, &td, NULL, &gpuTex);
    }
    if (SUCCEEDED(hr)) {
        ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)gpuTex, (ID3D11Resource *)stg);
        ID3D11DeviceContext_Flush(ctx);
    }
    ID3D11Texture2D_Release(stg);
    if (FAILED(hr)) return hr;

    IMFMediaBuffer *mb = NULL;
    hr = MFCreateDXGISurfaceBuffer(&IID_ID3D11Texture2D, (IUnknown *)gpuTex, 0, FALSE, &mb);
    ID3D11Texture2D_Release(gpuTex);
    if (FAILED(hr)) return hr;

    IMF2DBuffer *b2d = NULL;
    if (SUCCEEDED(IMFMediaBuffer_QueryInterface(mb, &IID_IMF2DBuffer, (void **)&b2d))) {
        DWORD len2d = 0;
        if (SUCCEEDED(IMF2DBuffer_GetContiguousLength(b2d, &len2d))) {
            IMFMediaBuffer_SetCurrentLength(mb, len2d);
        }
        IMF2DBuffer_Release(b2d);
    }

    IMFSample *samp = NULL;
    hr = MFCreateSample(&samp);
    if (SUCCEEDED(hr)) {
        IMFSample_AddBuffer(samp, mb);
        IMFSample_SetSampleTime(samp, pts100ns);
        IMFSample_SetSampleDuration(samp, dur100ns);
        *outSample = samp;
    }
    IMFMediaBuffer_Release(mb);
    return hr;
}

static void SetHdr10MediaTypeAttrs(IMFMediaType *mt) {
    MT_CUSTOM_VIDEO_PRIMARIES p3 = {
        0.680f, 0.320f,
        0.265f, 0.690f,
        0.150f, 0.060f,
        0.3127f, 0.3290f
    };
    IMFMediaType_SetUINT32(mt, &MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT2020);
    IMFMediaType_SetUINT32(mt, &MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_2084);
    IMFMediaType_SetUINT32(mt, &MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT2020_10);
    IMFMediaType_SetUINT32(mt, &MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235);
    IMFMediaType_SetBlob(mt, &MF_MT_CUSTOM_VIDEO_PRIMARIES, (const UINT8 *)&p3, sizeof(p3));
    IMFMediaType_SetUINT32(mt, &MF_MT_MAX_MASTERING_LUMINANCE, 1600u);
    IMFMediaType_SetUINT32(mt, &MF_MT_MIN_MASTERING_LUMINANCE, 50u);
    IMFMediaType_SetUINT32(mt, &MF_MT_MAX_LUMINANCE_LEVEL, 1600u);
    IMFMediaType_SetUINT32(mt, &MF_MT_MAX_FRAME_AVERAGE_LUMINANCE_LEVEL, 400u);
}

static HRESULT CodecApiSetUi4(ICodecAPI *api, const GUID *key, uint32_t val, const char *name) {
    VARIANT v;
    memset(&v, 0, sizeof(v));
    v.vt = VT_UI4;
    v.ulVal = val;
    HRESULT hr = ICodecAPI_SetValue(api, key, &v);
    printf("  ICodecAPI(%s=%u) hr=0x%08lX\n", name, (unsigned)val, (unsigned long)hr);
    return hr;
}

static HRESULT CodecApiSetUi8(ICodecAPI *api, const GUID *key, uint64_t val, const char *name) {
    VARIANT v;
    memset(&v, 0, sizeof(v));
    v.vt = VT_UI8;
    v.ullVal = val;
    HRESULT hr = ICodecAPI_SetValue(api, key, &v);
    printf("  ICodecAPI(%s=0x%llX) hr=0x%08lX\n", name, (unsigned long long)val, (unsigned long)hr);
    return hr;
}

static int RunEncodeTest(ID3D11Device *dev, ID3D11DeviceContext *ctx,
                         IMFDXGIDeviceManager *dxgiMgr,
                         int isHevc, int is10Bit, int isHdr10,
                         uint32_t width, uint32_t height,
                         uint32_t numFrames, uint32_t bitrateKbps,
                         const enc_opts_t *opts,
                         const char *savePath) {
    const char *label = isHevc
        ? (isHdr10 ? "HEVC-HDR10(P010+PQ)" : (is10Bit ? "HEVC-10b(P010)" : "HEVC-8b(NV12)"))
        : "H.264(NV12)";
    printf("\n=== Encode Test: %s %ux%u %u frames @ %u kbps ===\n",
           label, width, height, numFrames, bitrateKbps);

    const GUID *clsid = isHevc ? &kClsidQcHevcEnc : &kClsidQcH264Enc;
    IMFTransform *mft = NULL;
    HRESULT hr = CoCreateInstance(clsid, NULL, CLSCTX_INPROC_SERVER, &IID_IMFTransform, (void **)&mft);
    if (FAILED(hr) || !mft) {
        printf("  FAIL: CoCreateInstance(MFT) hr=0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    IMFAttributes *mftAttrs = NULL;
    UINT32 isAsync = 0;
    if (SUCCEEDED(IMFTransform_GetAttributes(mft, &mftAttrs)) && mftAttrs) {
        IMFAttributes_GetUINT32(mftAttrs, &kMfTransformAsync, &isAsync);
        if (isAsync) {
            IMFAttributes_SetUINT32(mftAttrs, &kMfTransformAsyncUnlock, 1);
        }
        IMFAttributes_Release(mftAttrs);
    }
    printf("  MFT created (async=%u)\n", (unsigned)isAsync);

    hr = IMFTransform_ProcessMessage(mft, MFT_MESSAGE_SET_D3D_MANAGER, (ULONG_PTR)dxgiMgr);
    printf("  SET_D3D_MANAGER hr=0x%08lX\n", (unsigned long)hr);
    if (FAILED(hr)) {
        IMFTransform_Release(mft);
        return 1;
    }

    /* Qualcomm HW MFT reads ICodecAPI properties during SetOutputType; set them BEFORE SetOutputType! */
    ICodecAPI *codecApi = NULL;
    if (opts && SUCCEEDED(IMFTransform_QueryInterface(mft, &kIidICodecAPI, (void **)&codecApi)) && codecApi) {
        if (opts->rcMode >= 0) {
            (void)CodecApiSetUi4(codecApi, &kApiRcMode, (uint32_t)opts->rcMode, "Pre.RateControlMode");
        }
        if (opts->minQp >= 0) {
            (void)CodecApiSetUi4(codecApi, &kApiMinQP, (uint32_t)opts->minQp, "Pre.VideoMinQP");
        }
        if (opts->maxQp >= 0) {
            (void)CodecApiSetUi4(codecApi, &kApiMaxQP, (uint32_t)opts->maxQp, "Pre.VideoMaxQP");
        }
        if (opts->qp >= 0) {
            uint64_t q = (uint64_t)(uint32_t)opts->qp;
            uint64_t packed = q | (q << 16) | (q << 32);
            (void)CodecApiSetUi8(codecApi, &kApiEncodeQP, q, "Pre.VideoEncodeQP");
            (void)CodecApiSetUi8(codecApi, &kApiFrameTypeQP, packed, "Pre.VideoEncodeFrameTypeQP");
        }
        if (opts->rcMode == 1) {
            (void)CodecApiSetUi4(codecApi, &kApiMeanBitRate, bitrateKbps * 1000u, "Pre.MeanBitRate");
            (void)CodecApiSetUi4(codecApi, &kApiMaxBitRate, bitrateKbps * 1500u, "Pre.MaxBitRate");
        } else if (opts->rcMode == 2) {
            (void)CodecApiSetUi4(codecApi, &kApiMeanBitRate, bitrateKbps * 1000u, "Pre.MeanBitRate");
        }
    }

    IMFMediaType *outType = NULL;
    hr = MFCreateMediaType(&outType);
    if (SUCCEEDED(hr)) {
        IMFMediaType_SetGUID(outType, &MF_MT_MAJOR_TYPE, &MFMediaType_Video);
        IMFMediaType_SetGUID(outType, &MF_MT_SUBTYPE, isHevc ? &MFVideoFormat_HEVC : &MFVideoFormat_H264);
        IMFMediaType_SetUINT32(outType, &MF_MT_AVG_BITRATE, bitrateKbps * 1000u);
        IMFMediaType_SetUINT32(outType, &MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        IMFMediaType_SetUINT64(outType, &MF_MT_FRAME_SIZE, ((UINT64)width << 32) | height);
        IMFMediaType_SetUINT64(outType, &MF_MT_FRAME_RATE, ((UINT64)30u << 32) | 1u);
        IMFMediaType_SetUINT64(outType, &MF_MT_PIXEL_ASPECT_RATIO, ((UINT64)1u << 32) | 1u);
        if (!isHevc) {
            IMFMediaType_SetUINT32(outType, &MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_High);
        } else {
            IMFMediaType_SetUINT32(outType, &MF_MT_MPEG2_PROFILE, is10Bit ? 2u : 1u);
            if (isHdr10) SetHdr10MediaTypeAttrs(outType);
        }
        hr = IMFTransform_SetOutputType(mft, 0, outType, 0);
        printf("  SetOutputType hr=0x%08lX\n", (unsigned long)hr);
        IMFMediaType_Release(outType);
    }
    if (FAILED(hr)) {
        if (codecApi) ICodecAPI_Release(codecApi);
        IMFTransform_Release(mft);
        return 1;
    }

    if (opts && codecApi) {
        if (opts->bframes > 0) {
            VARIANT vb;
            memset(&vb, 0, sizeof(vb));
            vb.vt = VT_BOOL;
            vb.boolVal = VARIANT_FALSE;
            HRESULT hrL = ICodecAPI_SetValue(codecApi, &kApiLowLatency, &vb);
            printf("  ICodecAPI(PostOut.LowLatency=FALSE) hr=0x%08lX\n", (unsigned long)hrL);
        }
        if (opts->gop >= 0) {
            (void)CodecApiSetUi4(codecApi, &kApiGopSize, (uint32_t)opts->gop, "PostOut.MPVGOPSize");
        }
        if (opts->bframes >= 0) {
            (void)CodecApiSetUi4(codecApi, &kApiBFrames, (uint32_t)opts->bframes, "PostOut.DefaultBPictureCount");
            VARIANT vg;
            memset(&vg, 0, sizeof(vg));
            HRESULT hrG = ICodecAPI_GetValue(codecApi, &kApiBFrames, &vg);
            printf("  ICodecAPI(Get.DefaultBPictureCount) hr=0x%08lX vt=%u val=%u\n",
                   (unsigned long)hrG, (unsigned)vg.vt, (unsigned)vg.ulVal);
        }
    }

    IMFMediaType *inType = NULL;
    hr = MFCreateMediaType(&inType);
    if (SUCCEEDED(hr)) {
        IMFMediaType_SetGUID(inType, &MF_MT_MAJOR_TYPE, &MFMediaType_Video);
        IMFMediaType_SetGUID(inType, &MF_MT_SUBTYPE, is10Bit ? &MFVideoFormat_P010 : &MFVideoFormat_NV12);
        IMFMediaType_SetUINT32(inType, &MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        IMFMediaType_SetUINT64(inType, &MF_MT_FRAME_SIZE, ((UINT64)width << 32) | height);
        IMFMediaType_SetUINT64(inType, &MF_MT_FRAME_RATE, ((UINT64)30u << 32) | 1u);
        IMFMediaType_SetUINT64(inType, &MF_MT_PIXEL_ASPECT_RATIO, ((UINT64)1u << 32) | 1u);
        if (isHdr10) SetHdr10MediaTypeAttrs(inType);
        hr = IMFTransform_SetInputType(mft, 0, inType, 0);
        printf("  SetInputType hr=0x%08lX\n", (unsigned long)hr);
        IMFMediaType_Release(inType);
    }
    if (FAILED(hr)) {
        if (codecApi) ICodecAPI_Release(codecApi);
        IMFTransform_Release(mft);
        return 1;
    }

    IMFMediaEventGenerator *evGen = NULL;
    hr = IMFTransform_QueryInterface(mft, &IID_IMFMediaEventGenerator, (void **)&evGen);
    if (FAILED(hr) || !evGen) {
        printf("  FAIL: QueryInterface(IMFMediaEventGenerator) hr=0x%08lX\n", (unsigned long)hr);
        if (codecApi) ICodecAPI_Release(codecApi);
        IMFTransform_Release(mft);
        return 1;
    }

    hr = IMFTransform_ProcessMessage(mft, MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0);
    printf("  BEGIN_STREAMING hr=0x%08lX\n", (unsigned long)hr);
    hr = IMFTransform_ProcessMessage(mft, MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0);
    printf("  START_OF_STREAM hr=0x%08lX\n", (unsigned long)hr);
    if (FAILED(hr)) {
        IMFMediaEventGenerator_Release(evGen);
        IMFTransform_Release(mft);
        return 1;
    }

    FILE *fp = NULL;
    if (savePath && savePath[0]) {
        if (fopen_s(&fp, savePath, "wb") != 0) fp = NULL;
    }

    /* Pre-populate a 4-texture GPU ring BEFORE starting the encode timer so 4K/8K
     * benchmarks measure actual GPU->VPU hardware encode throughput instead of CPU
     * 100 MiB test-pattern generation and per-frame CreateTexture2D overhead. */
    ID3D11Texture2D *texPool[4] = { NULL, NULL, NULL, NULL };
    uint32_t poolCount = (numFrames < 4u) ? numFrames : 4u;
    if (poolCount == 0u) poolCount = 1u;
    for (uint32_t pi = 0u; pi < poolCount; pi++) {
        IMFSample *tmpS = NULL;
        hr = CreateD3D11Nv12OrP010Sample(dev, ctx, width, height, is10Bit, pi, 0, 333333LL, &tmpS);
        if (SUCCEEDED(hr) && tmpS) {
            IMFMediaBuffer *mb = NULL;
            if (SUCCEEDED(IMFSample_GetBufferByIndex(tmpS, 0, &mb)) && mb) {
                IMFDXGIBuffer *dxb = NULL;
                if (SUCCEEDED(IMFMediaBuffer_QueryInterface(mb, &IID_IMFDXGIBuffer, (void **)&dxb)) && dxb) {
                    IMFDXGIBuffer_GetResource(dxb, &IID_ID3D11Texture2D, (void **)&texPool[pi]);
                    IMFDXGIBuffer_Release(dxb);
                }
                IMFMediaBuffer_Release(mb);
            }
            IMFSample_Release(tmpS);
        }
        if (!texPool[pi]) {
            printf("  FAIL: prealloc GPU texture pool[%u] hr=0x%08lX\n", pi, (unsigned long)hr);
            for (uint32_t j = 0u; j < pi; j++) ID3D11Texture2D_Release(texPool[j]);
            if (fp) fclose(fp);
            IMFMediaEventGenerator_Release(evGen);
            IMFTransform_Release(mft);
            return 1;
        }
    }
    ID3D11DeviceContext_Flush(ctx);

    LARGE_INTEGER qpf, tStart, tEnd;
    QueryPerformanceFrequency(&qpf);
    QueryPerformanceCounter(&tStart);

    uint32_t fed = 0u, got = 0u, drainSent = 0u, errors = 0u, dynApplied = 0u;
    uint32_t ptsReordered = 0u, dtsNonMono = 0u;
    LONGLONG prevPts = -1LL, prevDts = -1LL;
    uint64_t totalBytes = 0ULL, firstHalfBytes = 0ULL, secondHalfBytes = 0ULL;
    uint32_t firstHalfFrames = 0u, secondHalfFrames = 0u;
    nal_stats_t nals;
    memset(&nals, 0, sizeof(nals));
    const LONGLONG dur100ns = 333333LL; /* 30 fps */

    for (uint32_t iter = 0u; iter < numFrames * 8u + 64u; iter++) {
        IMFMediaEvent *ev = NULL;
        hr = IMFMediaEventGenerator_GetEvent(evGen, 0, &ev);
        if (FAILED(hr) || !ev) {
            printf("  FAIL: GetEvent hr=0x%08lX\n", (unsigned long)hr);
            errors++;
            break;
        }
        MediaEventType met = MEUnknown;
        HRESULT evSt = S_OK;
        IMFMediaEvent_GetType(ev, &met);
        IMFMediaEvent_GetStatus(ev, &evSt);
        IMFMediaEvent_Release(ev);

        if (FAILED(evSt)) {
            printf("  FAIL: Event met=%lu status=0x%08lX\n", (unsigned long)met, (unsigned long)evSt);
            errors++;
            break;
        }
        if (met == METransformNeedInput) {
            if (opts && opts->dynBitrateKbps > 0u && !dynApplied && fed >= numFrames / 2u && codecApi) {
                (void)CodecApiSetUi4(codecApi, &kApiMeanBitRate, opts->dynBitrateKbps * 1000u, "DynMeanBitRate");
                dynApplied = 1u;
            }
            if (fed < numFrames) {
                IMFSample *inSamp = NULL;
                IMFMediaBuffer *inBuf = NULL;
                hr = MFCreateDXGISurfaceBuffer(&IID_ID3D11Texture2D, (IUnknown *)texPool[fed % poolCount],
                                               0, FALSE, &inBuf);
                if (SUCCEEDED(hr) && inBuf) {
                    hr = MFCreateSample(&inSamp);
                    if (SUCCEEDED(hr) && inSamp) {
                        IMFSample_AddBuffer(inSamp, inBuf);
                        IMFSample_SetSampleTime(inSamp, (LONGLONG)fed * dur100ns);
                        IMFSample_SetSampleDuration(inSamp, dur100ns);
                    }
                    IMFMediaBuffer_Release(inBuf);
                }
                if (FAILED(hr) || !inSamp) {
                    printf("  FAIL: CreateSample frame=%u hr=0x%08lX\n", fed, (unsigned long)hr);
                    errors++;
                    break;
                }
                hr = IMFTransform_ProcessInput(mft, 0, inSamp, 0);
                IMFSample_Release(inSamp);
                if (FAILED(hr)) {
                    printf("  FAIL: ProcessInput frame=%u hr=0x%08lX\n", fed, (unsigned long)hr);
                    errors++;
                    break;
                }
                fed++;
            } else if (!drainSent) {
                IMFTransform_ProcessMessage(mft, MFT_MESSAGE_NOTIFY_END_OF_STREAM, 0);
                IMFTransform_ProcessMessage(mft, MFT_MESSAGE_COMMAND_DRAIN, 0);
                drainSent = 1u;
            }
        } else if (met == METransformHaveOutput) {
            MFT_OUTPUT_DATA_BUFFER odb;
            memset(&odb, 0, sizeof(odb));
            MFT_OUTPUT_STREAM_INFO osi;
            memset(&osi, 0, sizeof(osi));
            IMFTransform_GetOutputStreamInfo(mft, 0, &osi);
            int allocByCaller = ((osi.dwFlags & (MFT_OUTPUT_STREAM_PROVIDES_SAMPLES |
                                                 MFT_OUTPUT_STREAM_CAN_PROVIDE_SAMPLES)) == 0);
            if (allocByCaller) {
                IMFSample *outS = NULL;
                IMFMediaBuffer *outB = NULL;
                DWORD sz = osi.cbSize ? osi.cbSize : (width * height * 2u);
                if (SUCCEEDED(MFCreateSample(&outS)) && SUCCEEDED(MFCreateMemoryBuffer(sz, &outB))) {
                    IMFSample_AddBuffer(outS, outB);
                    odb.pSample = outS;
                }
                if (outB) IMFMediaBuffer_Release(outB);
            }
            DWORD status = 0;
            hr = IMFTransform_ProcessOutput(mft, 0, 1, &odb, &status);
            if (odb.pEvents) IMFCollection_Release(odb.pEvents);
            if (SUCCEEDED(hr) && odb.pSample) {
                IMFMediaBuffer *contig = NULL;
                if (SUCCEEDED(IMFSample_ConvertToContiguousBuffer(odb.pSample, &contig)) && contig) {
                    BYTE *ptr = NULL;
                    DWORD curLen = 0, maxLen = 0;
                    if (SUCCEEDED(IMFMediaBuffer_Lock(contig, &ptr, &maxLen, &curLen)) && ptr && curLen > 0) {
                        totalBytes += curLen;
                        if (got < numFrames / 2u) { firstHalfBytes += curLen; firstHalfFrames++; }
                        else                      { secondHalfBytes += curLen; secondHalfFrames++; }
                        CountAnnexBNals(ptr, curLen, isHevc, &nals);
                        if (fp) fwrite(ptr, 1, curLen, fp);
                        if (got == 0u) {
                            printf("  Frame 0 head (%lu B):", (unsigned long)curLen);
                            for (DWORD k = 0; k < curLen && k < 16u; k++) printf(" %02X", ptr[k]);
                            printf("\n");
                        }
                        IMFMediaBuffer_Unlock(contig);
                    }
                    IMFMediaBuffer_Release(contig);
                }
                LONGLONG outPts = -1LL;
                UINT64 outDtsU = 0ULL;
                if (SUCCEEDED(IMFSample_GetSampleTime(odb.pSample, &outPts))) {
                    if (prevPts >= 0LL && outPts < prevPts) ptsReordered++;
                    prevPts = outPts;
                }
                if (SUCCEEDED(IMFSample_GetUINT64(odb.pSample, &kMfSampleDecodeTs, &outDtsU))) {
                    LONGLONG outDts = (LONGLONG)outDtsU;
                    if (prevDts >= 0LL && outDts < prevDts) dtsNonMono++;
                    prevDts = outDts;
                }
                got++;
            } else if (hr != MF_E_TRANSFORM_NEED_MORE_INPUT && hr != MF_E_TRANSFORM_STREAM_CHANGE) {
                printf("  WARN: ProcessOutput hr=0x%08lX status=0x%08lX\n",
                       (unsigned long)hr, (unsigned long)status);
            }
            if (odb.pSample) IMFSample_Release(odb.pSample);
        } else if (met == METransformDrainComplete) {
            break;
        }
    }

    QueryPerformanceCounter(&tEnd);
    if (fp) fclose(fp);

    IMFTransform_ProcessMessage(mft, MFT_MESSAGE_NOTIFY_END_STREAMING, 0);
    if (codecApi) ICodecAPI_Release(codecApi);
    IMFMediaEventGenerator_Release(evGen);
    IMFTransform_Release(mft);
    for (uint32_t pi = 0u; pi < poolCount; pi++) {
        if (texPool[pi]) ID3D11Texture2D_Release(texPool[pi]);
    }

    double elapsedSec = (double)(tEnd.QuadPart - tStart.QuadPart) / (double)qpf.QuadPart;
    double fps = (elapsedSec > 0.0) ? ((double)got / elapsedSec) : 0.0;
    double actualKbps = (got > 0u) ? ((double)totalBytes * 8.0 * 30.0 / (double)got / 1000.0) : 0.0;
    double half1Kbps = (firstHalfFrames > 0u) ? ((double)firstHalfBytes * 8.0 * 30.0 / (double)firstHalfFrames / 1000.0) : 0.0;
    double half2Kbps = (secondHalfFrames > 0u) ? ((double)secondHalfBytes * 8.0 * 30.0 / (double)secondHalfFrames / 1000.0) : 0.0;

    int pass = (errors == 0u && got >= numFrames && totalBytes > 1024ULL &&
                nals.sps > 0u && nals.pps > 0u && nals.idr > 0u && (!isHevc || nals.vps > 0u));

    printf("  RESULT: %s | fed=%u got=%u bytes=%llu | FPS=%.2f (%.2f ms/f) | bitrate=%.1f kbps (H1=%.1f H2=%.1f)\n",
           pass ? "PASS" : "FAIL",
           fed, got, (unsigned long long)totalBytes,
           fps, (got > 0u ? (elapsedSec * 1000.0 / (double)got) : 0.0), actualKbps, half1Kbps, half2Kbps);
    printf("  NALs: VPS=%u SPS=%u PPS=%u SEI=%u IDR=%u NonIDR=%u Other=%u | Slices: I=%u P=%u B=%u | ptsReord=%u dtsNonMono=%u%s%s\n",
           nals.vps, nals.sps, nals.pps, nals.sei, nals.idr, nals.nonIdr, nals.other,
           nals.sliceI, nals.sliceP, nals.sliceB, ptsReordered, dtsNonMono,
           (savePath && savePath[0]) ? " | saved=" : "",
           (savePath && savePath[0]) ? savePath : "");
    return pass ? 0 : 1;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);
    const char *mode = "both";
    uint32_t width = 1920u, height = 1080u, frames = 60u, bitrate = 8000u;
    const char *savePrefix = NULL;
    enc_opts_t opts = { -1, -1, -1, -1, -1, -1, 0u };
    int posIdx = 0;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--bframes") == 0 && i + 1 < argc) {
            opts.bframes = (int32_t)strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--rc") == 0 && i + 1 < argc) {
            const char *rc = argv[++i];
            if (strcmp(rc, "cbr") == 0) opts.rcMode = 0;
            else if (strcmp(rc, "peakvbr") == 0) opts.rcMode = 1;
            else if (strcmp(rc, "vbr") == 0) opts.rcMode = 2;
            else if (strcmp(rc, "cqp") == 0 || strcmp(rc, "quality") == 0) opts.rcMode = 3;
            else opts.rcMode = (int32_t)strtol(rc, NULL, 10);
        } else if (strcmp(argv[i], "--qp") == 0 && i + 1 < argc) {
            opts.qp = (int32_t)strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--minqp") == 0 && i + 1 < argc) {
            opts.minQp = (int32_t)strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--maxqp") == 0 && i + 1 < argc) {
            opts.maxQp = (int32_t)strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--gop") == 0 && i + 1 < argc) {
            opts.gop = (int32_t)strtol(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--dynbr") == 0 && i + 1 < argc) {
            opts.dynBitrateKbps = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else {
            if (posIdx == 0) mode = argv[i];
            else if (posIdx == 1) width = (uint32_t)strtoul(argv[i], NULL, 10);
            else if (posIdx == 2) height = (uint32_t)strtoul(argv[i], NULL, 10);
            else if (posIdx == 3) frames = (uint32_t)strtoul(argv[i], NULL, 10);
            else if (posIdx == 4) bitrate = (uint32_t)strtoul(argv[i], NULL, 10);
            else if (posIdx == 5) savePrefix = argv[i];
            posIdx++;
        }
    }

    HRESULT hr = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    if (FAILED(hr)) {
        printf("FAIL: CoInitializeEx hr=0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    hr = MFStartup(MF_VERSION, MFSTARTUP_FULL);
    if (FAILED(hr)) {
        printf("FAIL: MFStartup hr=0x%08lX\n", (unsigned long)hr);
        CoUninitialize();
        return 1;
    }

    EnumerateHwEncoders();

    D3D_FEATURE_LEVEL flOut = D3D_FEATURE_LEVEL_11_0;
    ID3D11Device *dev = NULL;
    ID3D11DeviceContext *ctx = NULL;
    hr = D3D11CreateDevice(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL,
                           D3D11_CREATE_DEVICE_VIDEO_SUPPORT | D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                           NULL, 0, D3D11_SDK_VERSION, &dev, &flOut, &ctx);
    if (FAILED(hr) || !dev) {
        printf("FAIL: D3D11CreateDevice hr=0x%08lX\n", (unsigned long)hr);
        MFShutdown();
        CoUninitialize();
        return 1;
    }

    ID3D10Multithread *mt = NULL;
    if (SUCCEEDED(ID3D11Device_QueryInterface(dev, &IID_ID3D10Multithread, (void **)&mt)) && mt) {
        ID3D10Multithread_SetMultithreadProtected(mt, TRUE);
        ID3D10Multithread_Release(mt);
    }

    UINT resetToken = 0;
    IMFDXGIDeviceManager *dxgiMgr = NULL;
    hr = MFCreateDXGIDeviceManager(&resetToken, &dxgiMgr);
    if (SUCCEEDED(hr) && dxgiMgr) {
        hr = IMFDXGIDeviceManager_ResetDevice(dxgiMgr, (IUnknown *)dev, resetToken);
    }
    if (FAILED(hr) || !dxgiMgr) {
        printf("FAIL: MFCreateDXGIDeviceManager hr=0x%08lX\n", (unsigned long)hr);
        ID3D11DeviceContext_Release(ctx);
        ID3D11Device_Release(dev);
        MFShutdown();
        CoUninitialize();
        return 1;
    }

    int rc = 0;
    char pathBuf[512];
    if (strcmp(mode, "h264") == 0 || strcmp(mode, "both") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_h264.h264", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 0, 0, 0, width, height, frames, bitrate, &opts,
                            savePrefix ? pathBuf : NULL);
    }
    if (strcmp(mode, "hevc") == 0 || strcmp(mode, "both") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_hevc.hevc", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 1, 0, 0, width, height, frames, bitrate, &opts,
                            savePrefix ? pathBuf : NULL);
    }
    if (strcmp(mode, "hevc10") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_hevc10.hevc", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 1, 1, 0, width, height, frames, bitrate, &opts,
                            savePrefix ? pathBuf : NULL);
    }
    if (strcmp(mode, "hdr10") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_hdr10.hevc", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 1, 1, 1, width, height, frames, bitrate, &opts,
                            savePrefix ? pathBuf : NULL);
    }

    IMFDXGIDeviceManager_Release(dxgiMgr);
    ID3D11DeviceContext_Release(ctx);
    ID3D11Device_Release(dev);
    MFShutdown();
    CoUninitialize();
    return rc;
}
