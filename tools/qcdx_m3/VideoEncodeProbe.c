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

typedef struct nal_stats {
    uint32_t sps;
    uint32_t pps;
    uint32_t vps;
    uint32_t sei;
    uint32_t idr;
    uint32_t nonIdr;
    uint32_t other;
} nal_stats_t;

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
        if (isHevc) {
            uint8_t nt = (uint8_t)((buf[nal] >> 1) & 0x3Fu);
            if (nt == 32u) st->vps++;
            else if (nt == 33u) st->sps++;
            else if (nt == 34u) st->pps++;
            else if (nt == 39u || nt == 40u) st->sei++;
            else if (nt == 19u || nt == 20u || nt == 21u) st->idr++;
            else if (nt <= 9u) st->nonIdr++;
            else st->other++;
        } else {
            uint8_t nt = (uint8_t)(buf[nal] & 0x1Fu);
            if (nt == 7u) st->sps++;
            else if (nt == 8u) st->pps++;
            else if (nt == 6u) st->sei++;
            else if (nt == 5u) st->idr++;
            else if (nt == 1u) st->nonIdr++;
            else st->other++;
        }
        pos = nal + 1u;
    }
}

static void FillColorBarNv12(uint8_t *dst, uint32_t pitch, uint32_t w, uint32_t h, uint32_t frameIdx) {
    static const uint8_t kY[8] = { 235, 210, 170, 145, 106,  81,  41,  16 };
    static const uint8_t kU[8] = { 128,  16, 166,  54, 202,  90, 240, 128 };
    static const uint8_t kV[8] = { 128, 146,  16,  34, 222, 240, 110, 128 };
    uint32_t shift = (frameIdx * 16u) % w;

    for (uint32_t y = 0u; y < h; y++) {
        uint8_t *row = dst + (size_t)y * pitch;
        for (uint32_t x = 0u; x < w; x++) {
            uint32_t sx = (x + shift) % w;
            uint32_t bar = (sx * 8u) / w;
            if (bar > 7u) bar = 7u;
            row[x] = kY[bar];
        }
    }
    uint8_t *uvBase = dst + (size_t)h * pitch;
    for (uint32_t y = 0u; y < h / 2u; y++) {
        uint8_t *row = uvBase + (size_t)y * pitch;
        for (uint32_t x = 0u; x < w; x += 2u) {
            uint32_t sx = (x + shift) % w;
            uint32_t bar = (sx * 8u) / w;
            if (bar > 7u) bar = 7u;
            row[x] = kU[bar];
            row[x + 1u] = kV[bar];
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

static int RunEncodeTest(ID3D11Device *dev, ID3D11DeviceContext *ctx,
                         IMFDXGIDeviceManager *dxgiMgr,
                         int isHevc, int is10Bit, int isHdr10,
                         uint32_t width, uint32_t height,
                         uint32_t numFrames, uint32_t bitrateKbps,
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
        IMFTransform_Release(mft);
        return 1;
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
        IMFTransform_Release(mft);
        return 1;
    }

    IMFMediaEventGenerator *evGen = NULL;
    hr = IMFTransform_QueryInterface(mft, &IID_IMFMediaEventGenerator, (void **)&evGen);
    if (FAILED(hr) || !evGen) {
        printf("  FAIL: QueryInterface(IMFMediaEventGenerator) hr=0x%08lX\n", (unsigned long)hr);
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

    uint32_t fed = 0u, got = 0u, drainSent = 0u, errors = 0u;
    uint64_t totalBytes = 0ULL;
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
    IMFMediaEventGenerator_Release(evGen);
    IMFTransform_Release(mft);
    for (uint32_t pi = 0u; pi < poolCount; pi++) {
        if (texPool[pi]) ID3D11Texture2D_Release(texPool[pi]);
    }

    double elapsedSec = (double)(tEnd.QuadPart - tStart.QuadPart) / (double)qpf.QuadPart;
    double fps = (elapsedSec > 0.0) ? ((double)got / elapsedSec) : 0.0;
    double actualKbps = (got > 0u) ? ((double)totalBytes * 8.0 * 30.0 / (double)got / 1000.0) : 0.0;

    int pass = (errors == 0u && got >= numFrames && totalBytes > 1024ULL &&
                nals.sps > 0u && nals.pps > 0u && nals.idr > 0u && (!isHevc || nals.vps > 0u));

    printf("  RESULT: %s | fed=%u got=%u bytes=%llu | FPS=%.2f (%.2f ms/f) | bitrate=%.1f kbps\n",
           pass ? "PASS" : "FAIL",
           fed, got, (unsigned long long)totalBytes,
           fps, (got > 0u ? (elapsedSec * 1000.0 / (double)got) : 0.0), actualKbps);
    printf("  NALs: VPS=%u SPS=%u PPS=%u SEI=%u IDR=%u NonIDR=%u Other=%u%s%s\n",
           nals.vps, nals.sps, nals.pps, nals.sei, nals.idr, nals.nonIdr, nals.other,
           (savePath && savePath[0]) ? " | saved=" : "",
           (savePath && savePath[0]) ? savePath : "");
    return pass ? 0 : 1;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);
    const char *mode = (argc > 1) ? argv[1] : "both";
    uint32_t width = (argc > 2) ? (uint32_t)strtoul(argv[2], NULL, 10) : 1920u;
    uint32_t height = (argc > 3) ? (uint32_t)strtoul(argv[3], NULL, 10) : 1080u;
    uint32_t frames = (argc > 4) ? (uint32_t)strtoul(argv[4], NULL, 10) : 60u;
    uint32_t bitrate = (argc > 5) ? (uint32_t)strtoul(argv[5], NULL, 10) : 8000u;
    const char *savePrefix = (argc > 6) ? argv[6] : NULL;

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
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 0, 0, 0, width, height, frames, bitrate,
                            savePrefix ? pathBuf : NULL);
    }
    if (strcmp(mode, "hevc") == 0 || strcmp(mode, "both") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_hevc.hevc", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 1, 0, 0, width, height, frames, bitrate,
                            savePrefix ? pathBuf : NULL);
    }
    if (strcmp(mode, "hevc10") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_hevc10.hevc", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 1, 1, 0, width, height, frames, bitrate,
                            savePrefix ? pathBuf : NULL);
    }
    if (strcmp(mode, "hdr10") == 0 || strcmp(mode, "all") == 0) {
        if (savePrefix) snprintf(pathBuf, sizeof(pathBuf), "%s_hdr10.hevc", savePrefix);
        rc |= RunEncodeTest(dev, ctx, dxgiMgr, 1, 1, 1, width, height, frames, bitrate,
                            savePrefix ? pathBuf : NULL);
    }

    IMFDXGIDeviceManager_Release(dxgiMgr);
    ID3D11DeviceContext_Release(ctx);
    ID3D11Device_Release(dev);
    MFShutdown();
    CoUninitialize();
    return rc;
}
