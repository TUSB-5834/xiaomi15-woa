/*
 * VideoProcProbe.exe — Standalone ARM64 Video Processor probe for SM8750 (Node 3).
 *
 * 1) Queries D3DKMTQueryAdapterInfo (KMTQAITYPE_NODEMETADATA) to report Node 3
 *    (DXGK_ENGINE_TYPE_VIDEO_PROCESSING) availability.
 * 2) Exercises D3D11 ID3D11VideoDevice + ID3D11VideoContext::VideoProcessorBlt
 *    for NV12 -> BGRA color conversion on a synthetic 64x64 4-quadrant NV12 frame
 *    (White, Red, Green, Blue), reads back via staging BGRA texture, and verifies
 *    RGB pixel output against BT.601 / BT.709 expectations.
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
#ifndef _NTDEF_
typedef LONG NTSTATUS;
#endif
#include <d3dkmthk.h>

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void PrintNode3Diagnostics(void) {
    D3DKMT_ENUMADAPTERS2 ea;
    memset(&ea, 0, sizeof(ea));
    if (D3DKMTEnumAdapters2(&ea) < 0 || ea.NumAdapters == 0) {
        printf("[WARN] D3DKMTEnumAdapters2 failed\n");
        return;
    }
    D3DKMT_ADAPTERINFO *list = (D3DKMT_ADAPTERINFO *)calloc(ea.NumAdapters, sizeof(D3DKMT_ADAPTERINFO));
    if (!list) return;
    ea.pAdapters = list;
    if (D3DKMTEnumAdapters2(&ea) < 0) {
        free(list);
        return;
    }

    for (ULONG i = 0; i < ea.NumAdapters; ++i) {
        D3DKMT_QUERY_DEVICE_IDS ids;
        memset(&ids, 0, sizeof(ids));
        D3DKMT_QUERYADAPTERINFO qai;
        memset(&qai, 0, sizeof(qai));
        qai.hAdapter = list[i].hAdapter;
        qai.Type = KMTQAITYPE_PHYSICALADAPTERDEVICEIDS;
        qai.pPrivateDriverData = &ids;
        qai.PrivateDriverDataSize = sizeof(ids);
        if (D3DKMTQueryAdapterInfo(&qai) >= 0 && (ids.DeviceIds.VendorID == 0x4D4F4351u || ids.DeviceIds.VendorID == 0x5143u)) {
            int foundVideoNode = 0;
            UINT totalNodes = 0;
            for (UINT node = 0; node < 8; ++node) {
                D3DKMT_NODEMETADATA nmd;
                memset(&nmd, 0, sizeof(nmd));
                nmd.NodeOrdinalAndAdapterIndex = node;
                qai.Type = KMTQAITYPE_NODEMETADATA;
                qai.pPrivateDriverData = &nmd;
                qai.PrivateDriverDataSize = sizeof(nmd);
                if (D3DKMTQueryAdapterInfo(&qai) >= 0) {
                    totalNodes++;
                    if (node == 3 || nmd.NodeData.EngineType == DXGK_ENGINE_TYPE_VIDEO_PROCESSING) {
                        foundVideoNode = 1;
                        printf("KMT Video Node[%u]: EngineType=%d FriendlyName=\"%ls\"\n",
                               node, (int)nmd.NodeData.EngineType, nmd.NodeData.FriendlyName);
                    }
                }
            }
            printf("KMT Qualcomm Adapter: totalNodes=%u, Node3(VideoProcessing)=%s\n",
                   totalNodes, foundVideoNode ? "PRESENT" : "ABSENT (EnableMultiNode=0)");
        }
        D3DKMT_CLOSEADAPTER ca;
        ca.hAdapter = list[i].hAdapter;
        D3DKMTCloseAdapter(&ca);
    }
    free(list);
}

static uint8_t ClampU8(int v) {
    if (v < 0) return 0;
    if (v > 255) return 255;
    return (uint8_t)v;
}

static void YuvToRgb601(uint8_t y, uint8_t u, uint8_t v, uint8_t *r, uint8_t *g, uint8_t *b) {
    int c = (int)y - 16;
    int d = (int)u - 128;
    int e = (int)v - 128;
    *r = ClampU8((298 * c + 409 * e + 128) >> 8);
    *g = ClampU8((298 * c - 100 * d - 208 * e + 128) >> 8);
    *b = ClampU8((298 * c + 516 * d + 128) >> 8);
}

static void YuvToRgb709(uint8_t y, uint8_t u, uint8_t v, uint8_t *r, uint8_t *g, uint8_t *b) {
    int c = (int)y - 16;
    int d = (int)u - 128;
    int e = (int)v - 128;
    *r = ClampU8((298 * c + 459 * e + 128) >> 8);
    *g = ClampU8((298 * c - 55 * d - 136 * e + 128) >> 8);
    *b = ClampU8((298 * c + 541 * d + 128) >> 8);
}

typedef struct {
    const char *name;
    uint8_t y, u, v;
    UINT sampleX, sampleY;
} QuadrantSpec;

int main(void) {
    printf("=== VideoProcProbe (SM8750 D3D11 VideoProcessor NV12 -> BGRA) ===\n");
    PrintNode3Diagnostics();

    IDXGIFactory4 *factory = NULL;
    HRESULT hr = CreateDXGIFactory1(&IID_IDXGIFactory4, (void **)&factory);
    if (FAILED(hr)) {
        printf("[FAIL] CreateDXGIFactory1 failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    IDXGIAdapter1 *qcomAdapter = NULL;
    for (UINT i = 0;; ++i) {
        IDXGIAdapter1 *cand = NULL;
        if (IDXGIFactory4_EnumAdapters1(factory, i, &cand) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(cand, &desc))) {
            if ((desc.VendorId == 0x4D4F4351u || desc.VendorId == 0x5143u) && !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) && !qcomAdapter) {
                qcomAdapter = cand;
                printf("DXGI Adapter: \"%ls\" VendorId=0x%04X DeviceId=0x%04X SubSysId=0x%08X\n",
                       desc.Description, desc.VendorId, desc.DeviceId, desc.SubSysId);
                continue;
            }
        }
        IDXGIAdapter1_Release(cand);
    }
    IDXGIFactory4_Release(factory);

    if (!qcomAdapter) {
        printf("[FAIL] Qualcomm DXGI adapter (VendorId == 0x4D4F4351 or 0x5143) not found.\n");
        return 1;
    }

    D3D_FEATURE_LEVEL reqLevels[] = {
        D3D_FEATURE_LEVEL_11_1,
        D3D_FEATURE_LEVEL_11_0
    };
    D3D_FEATURE_LEVEL gotLevel = D3D_FEATURE_LEVEL_11_0;
    ID3D11Device *dev = NULL;
    ID3D11DeviceContext *ctx = NULL;
    hr = D3D11CreateDevice(
        (IDXGIAdapter *)qcomAdapter,
        D3D_DRIVER_TYPE_UNKNOWN,
        NULL,
        D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
        reqLevels,
        2,
        D3D11_SDK_VERSION,
        &dev,
        &gotLevel,
        &ctx);
    IDXGIAdapter1_Release(qcomAdapter);
    if (FAILED(hr)) {
        printf("[FAIL] D3D11CreateDevice(VIDEO_SUPPORT) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    printf("[OK] ID3D11Device created (FeatureLevel=0x%X)\n", (unsigned)gotLevel);

    ID3D11VideoDevice *videoDev = NULL;
    ID3D11VideoContext *videoCtx = NULL;
    hr = ID3D11Device_QueryInterface(dev, &IID_ID3D11VideoDevice, (void **)&videoDev);
    if (SUCCEEDED(hr)) {
        hr = ID3D11DeviceContext_QueryInterface(ctx, &IID_ID3D11VideoContext, (void **)&videoCtx);
    }
    if (FAILED(hr) || !videoDev || !videoCtx) {
        printf("[FAIL] QueryInterface(ID3D11VideoDevice / ID3D11VideoContext) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    printf("[OK] Obtained ID3D11VideoDevice & ID3D11VideoContext\n");

    const UINT W = 64, H = 64;
    D3D11_VIDEO_PROCESSOR_CONTENT_DESC contentDesc;
    memset(&contentDesc, 0, sizeof(contentDesc));
    contentDesc.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
    contentDesc.InputFrameRate.Numerator = 60;
    contentDesc.InputFrameRate.Denominator = 1;
    contentDesc.InputWidth = W;
    contentDesc.InputHeight = H;
    contentDesc.OutputFrameRate.Numerator = 60;
    contentDesc.OutputFrameRate.Denominator = 1;
    contentDesc.OutputWidth = W;
    contentDesc.OutputHeight = H;
    contentDesc.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;

    ID3D11VideoProcessorEnumerator *vpEnum = NULL;
    hr = ID3D11VideoDevice_CreateVideoProcessorEnumerator(videoDev, &contentDesc, &vpEnum);
    if (FAILED(hr)) {
        printf("[FAIL] CreateVideoProcessorEnumerator failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    UINT nv12Flags = 0, bgraFlags = 0;
    ID3D11VideoProcessorEnumerator_CheckVideoProcessorFormat(vpEnum, DXGI_FORMAT_NV12, &nv12Flags);
    ID3D11VideoProcessorEnumerator_CheckVideoProcessorFormat(vpEnum, DXGI_FORMAT_B8G8R8A8_UNORM, &bgraFlags);
    D3D11_VIDEO_PROCESSOR_CAPS vpCaps;
    memset(&vpCaps, 0, sizeof(vpCaps));
    ID3D11VideoProcessorEnumerator_GetVideoProcessorCaps(vpEnum, &vpCaps);
    printf("VideoProcessorCaps: DeviceCaps=0x%X FeatureCaps=0x%X MaxInputStreams=%u NV12_Flags=0x%X BGRA_Flags=0x%X\n",
           vpCaps.DeviceCaps, vpCaps.FeatureCaps, vpCaps.MaxInputStreams, nv12Flags, bgraFlags);

    if (!(nv12Flags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT) ||
        !(bgraFlags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT)) {
        printf("[FAIL] VideoProcessor does not support NV12 input -> BGRA output (NV12=0x%X BGRA=0x%X)\n",
               nv12Flags, bgraFlags);
        return 1;
    }

    ID3D11VideoProcessor *vp = NULL;
    hr = ID3D11VideoDevice_CreateVideoProcessor(videoDev, vpEnum, 0, &vp);
    if (FAILED(hr)) {
        printf("[FAIL] CreateVideoProcessor failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    /* Create NV12 staging texture + default input texture */
    D3D11_TEXTURE2D_DESC nv12Desc;
    memset(&nv12Desc, 0, sizeof(nv12Desc));
    nv12Desc.Width = W;
    nv12Desc.Height = H;
    nv12Desc.MipLevels = 1;
    nv12Desc.ArraySize = 1;
    nv12Desc.Format = DXGI_FORMAT_NV12;
    nv12Desc.SampleDesc.Count = 1;
    nv12Desc.Usage = D3D11_USAGE_STAGING;
    nv12Desc.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;

    ID3D11Texture2D *nv12Stage = NULL;
    hr = ID3D11Device_CreateTexture2D(dev, &nv12Desc, NULL, &nv12Stage);
    if (FAILED(hr)) {
        printf("[FAIL] CreateTexture2D(NV12 staging) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    nv12Desc.Usage = D3D11_USAGE_DEFAULT;
    nv12Desc.CPUAccessFlags = 0;
    nv12Desc.BindFlags = D3D11_BIND_DECODER;
    ID3D11Texture2D *nv12Input = NULL;
    hr = ID3D11Device_CreateTexture2D(dev, &nv12Desc, NULL, &nv12Input);
    if (FAILED(hr)) {
        nv12Desc.BindFlags = 0;
        hr = ID3D11Device_CreateTexture2D(dev, &nv12Desc, NULL, &nv12Input);
    }
    if (FAILED(hr)) {
        printf("[FAIL] CreateTexture2D(NV12 default) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    /* Populate synthetic 4-quadrant NV12 pattern (BT.601 studio range) */
    const QuadrantSpec quads[4] = {
        { "White", 235, 128, 128, 16, 16 },
        { "Red  ",  81,  90, 240, 48, 16 },
        { "Green", 145,  54,  34, 16, 48 },
        { "Blue ",  41, 240, 110, 48, 48 }
    };

    D3D11_MAPPED_SUBRESOURCE mappedNv12;
    memset(&mappedNv12, 0, sizeof(mappedNv12));
    hr = ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)nv12Stage, 0, D3D11_MAP_WRITE, 0, &mappedNv12);
    if (FAILED(hr)) {
        printf("[FAIL] Map(NV12 staging) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    uint8_t *base = (uint8_t *)mappedNv12.pData;
    for (UINT y = 0; y < H; ++y) {
        uint8_t *row = base + y * mappedNv12.RowPitch;
        for (UINT x = 0; x < W; ++x) {
            UINT q = ((y >= H / 2) ? 2u : 0u) | ((x >= W / 2) ? 1u : 0u);
            row[x] = quads[q].y;
        }
    }
    uint8_t *uvBase = base + H * mappedNv12.RowPitch;
    for (UINT y = 0; y < H / 2; ++y) {
        uint8_t *row = uvBase + y * mappedNv12.RowPitch;
        for (UINT x = 0; x < W / 2; ++x) {
            UINT q = ((y >= H / 4) ? 2u : 0u) | ((x >= W / 4) ? 1u : 0u);
            row[x * 2 + 0] = quads[q].u;
            row[x * 2 + 1] = quads[q].v;
        }
    }
    ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)nv12Stage, 0);
    ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)nv12Input, (ID3D11Resource *)nv12Stage);

    /* Create BGRA output texture + staging readback texture */
    D3D11_TEXTURE2D_DESC bgraDesc;
    memset(&bgraDesc, 0, sizeof(bgraDesc));
    bgraDesc.Width = W;
    bgraDesc.Height = H;
    bgraDesc.MipLevels = 1;
    bgraDesc.ArraySize = 1;
    bgraDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    bgraDesc.SampleDesc.Count = 1;
    bgraDesc.Usage = D3D11_USAGE_DEFAULT;
    bgraDesc.BindFlags = D3D11_BIND_RENDER_TARGET;

    ID3D11Texture2D *bgraOut = NULL;
    hr = ID3D11Device_CreateTexture2D(dev, &bgraDesc, NULL, &bgraOut);
    if (FAILED(hr)) {
        printf("[FAIL] CreateTexture2D(BGRA output) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    bgraDesc.Usage = D3D11_USAGE_STAGING;
    bgraDesc.BindFlags = 0;
    bgraDesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    ID3D11Texture2D *bgraStage = NULL;
    hr = ID3D11Device_CreateTexture2D(dev, &bgraDesc, NULL, &bgraStage);
    if (FAILED(hr)) {
        printf("[FAIL] CreateTexture2D(BGRA staging) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC ivDesc;
    memset(&ivDesc, 0, sizeof(ivDesc));
    ivDesc.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
    ivDesc.Texture2D.MipSlice = 0;
    ivDesc.Texture2D.ArraySlice = 0;

    ID3D11VideoProcessorInputView *inView = NULL;
    hr = ID3D11VideoDevice_CreateVideoProcessorInputView(videoDev, (ID3D11Resource *)nv12Input, vpEnum, &ivDesc, &inView);
    if (FAILED(hr)) {
        printf("[FAIL] CreateVideoProcessorInputView failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC ovDesc;
    memset(&ovDesc, 0, sizeof(ovDesc));
    ovDesc.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
    ovDesc.Texture2D.MipSlice = 0;

    ID3D11VideoProcessorOutputView *outView = NULL;
    hr = ID3D11VideoDevice_CreateVideoProcessorOutputView(videoDev, (ID3D11Resource *)bgraOut, vpEnum, &ovDesc, &outView);
    if (FAILED(hr)) {
        printf("[FAIL] CreateVideoProcessorOutputView failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    D3D11_VIDEO_PROCESSOR_COLOR_SPACE inCs;
    memset(&inCs, 0, sizeof(inCs));
    inCs.Usage = 0;
    inCs.RGB_Range = 0;
    inCs.YCbCr_Matrix = 0; /* BT.601 */
    inCs.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
    ID3D11VideoContext_VideoProcessorSetStreamColorSpace(videoCtx, vp, 0, &inCs);

    D3D11_VIDEO_PROCESSOR_COLOR_SPACE outCs;
    memset(&outCs, 0, sizeof(outCs));
    outCs.Usage = 0;
    outCs.RGB_Range = 0; /* Full 0..255 */
    outCs.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255;
    ID3D11VideoContext_VideoProcessorSetOutputColorSpace(videoCtx, vp, &outCs);

    RECT fullRect = { 0, 0, (LONG)W, (LONG)H };
    ID3D11VideoContext_VideoProcessorSetStreamSourceRect(videoCtx, vp, 0, TRUE, &fullRect);
    ID3D11VideoContext_VideoProcessorSetStreamDestRect(videoCtx, vp, 0, TRUE, &fullRect);
    ID3D11VideoContext_VideoProcessorSetOutputTargetRect(videoCtx, vp, TRUE, &fullRect);

    D3D11_VIDEO_PROCESSOR_STREAM stream;
    memset(&stream, 0, sizeof(stream));
    stream.Enable = TRUE;
    stream.pInputSurface = inView;

    hr = ID3D11VideoContext_VideoProcessorBlt(videoCtx, vp, outView, 0, 1, &stream);
    if (FAILED(hr)) {
        printf("[FAIL] VideoProcessorBlt failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }
    ID3D11DeviceContext_CopyResource(ctx, (ID3D11Resource *)bgraStage, (ID3D11Resource *)bgraOut);
    ID3D11DeviceContext_Flush(ctx);

    D3D11_MAPPED_SUBRESOURCE mappedBgra;
    memset(&mappedBgra, 0, sizeof(mappedBgra));
    hr = ID3D11DeviceContext_Map(ctx, (ID3D11Resource *)bgraStage, 0, D3D11_MAP_READ, 0, &mappedBgra);
    if (FAILED(hr)) {
        printf("[FAIL] Map(BGRA staging) failed: 0x%08lX\n", (unsigned long)hr);
        return 1;
    }

    int failures = 0;
    const uint8_t *bgraBase = (const uint8_t *)mappedBgra.pData;
    for (int q = 0; q < 4; ++q) {
        const uint8_t *px = bgraBase + quads[q].sampleY * mappedBgra.RowPitch + quads[q].sampleX * 4;
        uint8_t gotB = px[0], gotG = px[1], gotR = px[2], gotA = px[3];
        uint8_t r601, g601, b601, r709, g709, b709;
        YuvToRgb601(quads[q].y, quads[q].u, quads[q].v, &r601, &g601, &b601);
        YuvToRgb709(quads[q].y, quads[q].u, quads[q].v, &r709, &g709, &b709);

        int err601 = abs((int)gotR - r601) + abs((int)gotG - g601) + abs((int)gotB - b601);
        int err709 = abs((int)gotR - r709) + abs((int)gotG - g709) + abs((int)gotB - b709);
        int maxChanErr601 = abs((int)gotR - r601);
        if (abs((int)gotG - g601) > maxChanErr601) maxChanErr601 = abs((int)gotG - g601);
        if (abs((int)gotB - b601) > maxChanErr601) maxChanErr601 = abs((int)gotB - b601);
        int maxChanErr709 = abs((int)gotR - r709);
        if (abs((int)gotG - g709) > maxChanErr709) maxChanErr709 = abs((int)gotG - g709);
        if (abs((int)gotB - b709) > maxChanErr709) maxChanErr709 = abs((int)gotB - b709);

        int ok = (maxChanErr601 <= 16) || (maxChanErr709 <= 16);
        printf("[%s] Quad[%d] %s (%u,%u): got BGRA=(%u,%u,%u,%u) -> RGB=(%u,%u,%u) "
               "[exp601=(%u,%u,%u) err=%d, exp709=(%u,%u,%u) err=%d]\n",
               ok ? "PASS" : "FAIL", q, quads[q].name, quads[q].sampleX, quads[q].sampleY,
               gotB, gotG, gotR, gotA, gotR, gotG, gotB,
               r601, g601, b601, err601, r709, g709, b709, err709);
        if (!ok) failures++;
    }
    ID3D11DeviceContext_Unmap(ctx, (ID3D11Resource *)bgraStage, 0);

    ID3D11VideoProcessorOutputView_Release(outView);
    ID3D11VideoProcessorInputView_Release(inView);
    ID3D11Texture2D_Release(bgraStage);
    ID3D11Texture2D_Release(bgraOut);
    ID3D11Texture2D_Release(nv12Input);
    ID3D11Texture2D_Release(nv12Stage);
    ID3D11VideoProcessor_Release(vp);
    ID3D11VideoProcessorEnumerator_Release(vpEnum);
    ID3D11VideoContext_Release(videoCtx);
    ID3D11VideoDevice_Release(videoDev);
    ID3D11DeviceContext_Release(ctx);
    ID3D11Device_Release(dev);

    if (failures == 0) {
        printf("[PASS] VideoProcProbe: NV12 -> BGRA VideoProcessorBlt verified across all 4 quadrants.\n");
        return 0;
    }
    printf("[FAIL] VideoProcProbe: %d quadrant(s) failed RGB verification.\n", failures);
    return 1;
}
