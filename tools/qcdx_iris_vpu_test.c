/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * Host C17 unit & regression tests calling the ACTUAL shared KMD pure-C helpers
 * in qcdx_abi.h and qcdx_iris_vpu.h (zero Sim* re-implementations).
 *
 * Compile & run:
 *   clang-18 -std=c17 -Wall -Wextra -Werror -Wpadded \
 *       -Isources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm \
 *       tools/qcdx_iris_vpu_test.c -o /tmp/qcdx_iris_vpu_test && /tmp/qcdx_iris_vpu_test
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define QCDX_HOST_TEST 1
#include "qcdx_iris_vpu.h"
#include "qcdx_iris_bs_synth.h"
#include "qcdx_iris_av1_synth.h"

#define TEST_ASSERT(cond) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
        return 1; \
    } \
} while (0)

/* ---- 1. ABI Layout & Offset Verification ---- */
static int TestAbiLayouts(void) {
    TEST_ASSERT(sizeof(qct_umdriverprivate_t) == 0x730u);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, videoAdapterInfo) == 0x1A0u);
    TEST_ASSERT(sizeof(((qct_umdriverprivate_t *)0)->videoAdapterInfo) +
                sizeof(((qct_umdriverprivate_t *)0)->videoTrailingZero) == sizeof(qct_video_info2_t));
    TEST_ASSERT(sizeof(qct_video_info2_t) == 376u);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, videoAdapterInfo) + sizeof(qct_video_info2_t) == 0x318u);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, gmemBaseAddr) == 0x358u);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, cuSimdInfo) == 0x35Cu);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, memCfgCaps) == 0x360u);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, activeEngineMask) == 0x198u);
    TEST_ASSERT(offsetof(qct_umdriverprivate_t, featureFlags) == 0x5ACu);

    TEST_ASSERT(sizeof(qct_a8x_ib1_chaining_block_t) == 104u);
    TEST_ASSERT(offsetof(qct_a8x_ib1_chaining_block_t, numCmdBuffers) == 0x28u);
    TEST_ASSERT(offsetof(qct_a8x_ib1_chaining_block_t, entries) == 0x50u);
    TEST_ASSERT(sizeof(qct_ib1_cmdbuf_entry_t) == 24u);

    TEST_ASSERT(sizeof(qct_video_common_caps_t) == 16u);
    TEST_ASSERT(sizeof(dx_ved_escape_preamble_t) == 64u);
    TEST_ASSERT(sizeof(dx_ved_buffer_reqmt_t) == 128u);
    TEST_ASSERT(sizeof(dx_ved_esc_set_dbg_info_t) == 0x100u);
    TEST_ASSERT(sizeof(dx_ved_esc_set_timestamp_store_t) == 0x100u);
    TEST_ASSERT(sizeof(dx_ved_esc_enc_get_ext_caps_t) == 0x228u);
    TEST_ASSERT(sizeof(dx_ved_esc_session_create_t) == 0xC0u);
    TEST_ASSERT(sizeof(dx_ved_esc_session_destroy_t) == 0xC0u);
    TEST_ASSERT(sizeof(dx_ved_esc_prop_buf_reqmt_t) == 0x108u);
    TEST_ASSERT(sizeof(dx_ved_esc_dec_session_desc_t) == 0x108u);
    TEST_ASSERT(sizeof(dx_ved_esc_dec_dpb_info_t) == 0x520u);
    TEST_ASSERT(sizeof(dx_ved_esc_dec_yuv_config_t) == 0xF0u);
    TEST_ASSERT(sizeof(dx_ved_esc_enc_session_desc_t) == 0x158u);
    TEST_ASSERT(sizeof(dx_ved_esc_enc_full_config_t) == 0x890u);
    TEST_ASSERT(sizeof(dx_ved_esc_session_set_dbg_info_t) == 0x280u);
    TEST_ASSERT(sizeof(dx_ved_esc_get_next_evt_t) == 0x308u);
    TEST_ASSERT(sizeof(dx_ved_evt_encode_done_t) == 0x190u);
    TEST_ASSERT(sizeof(dx_ved_esc_session_power_ind_t) == 0xC0u);
    TEST_ASSERT(sizeof(dx_ved_buf_desc_t) == 24u);
    TEST_ASSERT(sizeof(ved_cmd_hdr_t) == 32u);
    return 0;
}

/* ---- 2. Real KMD Node Topology & UMDRIVERPRIVATE Tests ---- */
static int TestRealKmdTopologyAndCaps(void) {
    qct_umdriverprivate_t um;
    qct_video_info2_t vi;
    uint32_t engType = 0u, ctxSched = 0u;
    const char *name = NULL;

    /* EnableIrisVpu = 0, EnableMultiNode = 1 => exact 5-node layout preserved */
    TEST_ASSERT(QcdxIrisGetActiveNodesPure(0u, 1u) == 5u);
    TEST_ASSERT(QcdxIrisGetPagingNodePure(0u) == 1u);
    memset(&um, 0, sizeof(um));
    QcdxIrisPopulateAdapterEnginesAndCapsPure(0u, 1u, QCT_CHIP_ID_ADRENO_830,
                                              QCT_REVID_ADRENO_830_R1, 1u, &um);
    TEST_ASSERT(um.activeEngineMask == 0x11u);
    TEST_ASSERT(um.cuSimdInfo == 0x00001803u);
    TEST_ASSERT(um.gmemBaseAddr == 0u);
    TEST_ASSERT(QcdxIrisGetNodeMetaPure(0u, 1u, 4u, &engType, &ctxSched, &name) == 1);
    TEST_ASSERT(engType == QCDX_ENGINE_TYPE_OTHER && ctxSched == 1u && strcmp(name, "Compute") == 0);
    TEST_ASSERT(QcdxIrisGetNodeMetaPure(0u, 1u, 5u, &engType, &ctxSched, &name) == 0);

    /* EnableIrisVpu = 2 => 8-node layout preserving Node 1 Paging & Node 4 Compute */
    TEST_ASSERT(QcdxIrisGetActiveNodesPure(2u, 1u) == 8u);
    TEST_ASSERT(QcdxIrisGetPagingNodePure(2u) == 1u);
    memset(&um, 0, sizeof(um));
    QcdxIrisPopulateAdapterEnginesAndCapsPure(2u, 1u, QCT_CHIP_ID_ADRENO_830,
                                              QCT_REVID_ADRENO_830_R1, 1u, &um);
    TEST_ASSERT(um.activeEngineMask == 0x59u);
    TEST_ASSERT((um.activeEngineMask & (1u << 0)) != 0u); /* 3D Core */
    TEST_ASSERT((um.activeEngineMask & (1u << 1)) == 0u); /* Paging (non-HwSched) */
    TEST_ASSERT((um.activeEngineMask & (1u << 2)) == 0u); /* HW Rotator off */
    TEST_ASSERT((um.activeEngineMask & (1u << 3)) != 0u); /* Video Engine 1 Decode */
    TEST_ASSERT((um.activeEngineMask & (1u << 4)) != 0u); /* Compute preserved! */
    TEST_ASSERT((um.activeEngineMask & (1u << 5)) == 0u); /* Decryption off */
    TEST_ASSERT((um.activeEngineMask & (1u << 6)) != 0u); /* Video Engine 2 Encode */
    TEST_ASSERT((um.activeEngineMask & (1u << 7)) == 0u); /* Video Engine 3 inactive */

    TEST_ASSERT(QcdxIrisGetNodeMetaPure(2u, 1u, 1u, &engType, &ctxSched, &name) == 1);
    TEST_ASSERT(engType == QCDX_ENGINE_TYPE_OTHER && ctxSched == 0u && strcmp(name, "Paging") == 0);
    TEST_ASSERT(QcdxIrisGetNodeMetaPure(2u, 1u, 3u, &engType, &ctxSched, &name) == 1);
    TEST_ASSERT(engType == QCDX_ENGINE_TYPE_VIDEO_DECODE && strcmp(name, "Video Engine 1") == 0);
    TEST_ASSERT(QcdxIrisGetNodeMetaPure(2u, 1u, 4u, &engType, &ctxSched, &name) == 1);
    TEST_ASSERT(engType == QCDX_ENGINE_TYPE_OTHER && ctxSched == 1u && strcmp(name, "Compute") == 0);
    TEST_ASSERT(QcdxIrisGetNodeMetaPure(2u, 1u, 6u, &engType, &ctxSched, &name) == 1);
    TEST_ASSERT(engType == QCDX_ENGINE_TYPE_VIDEO_ENCODE && strcmp(name, "Video Engine 2") == 0);

    TEST_ASSERT(um.gmemBaseAddr == 0x154u);
    TEST_ASSERT(um.cuSimdInfo == 0x57u);
    TEST_ASSERT(um.memCfgCaps == 0u);
    TEST_ASSERT((um.featureFlags & (QCT_ADAPTER_FEATURE_BIT19 |
                                    QCT_ADAPTER_FEATURE_BIT20)) == 0u);

    memset(&vi, 0, sizeof(vi));
    memcpy(&vi, um.videoAdapterInfo, sizeof(um.videoAdapterInfo));
    vi.trailingZero = um.videoTrailingZero;
    TEST_ASSERT(vi.version == 1u);
    TEST_ASSERT(vi.hwVersion == QCT_VID_HW_VERSION_IRIS_VPU35);
    TEST_ASSERT((vi.decCodecMask & QCT_VID_DEC_AV1_PROFILE0) != 0u);
    TEST_ASSERT((vi.encCodecMask & (1u << 10)) == 0u); /* No AV1 encode */
    TEST_ASSERT(vi.encCodecMask == (QCT_VID_ENC_H264 | QCT_VID_ENC_HEVC));
    TEST_ASSERT(vi.trailingZero == 0u);
    return 0;
}

/* ---- 3. Real KMD VedEscape Support & Protocol Gate Tests ---- */
static int TestRealKmdVedEscapeSupport(void) {
    /* Off by default when EnableIrisVpu < 2 */
    TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(0u, 0x13002001u) == 0);
    TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(1u, 0x16002001u) == 0);
    TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(0u, QCT_ESCAPE_DADA_IRIS_INFO) == 1);

    /* Enabled for Node 3 (0x13...) and Node 6 (0x16...) when EnableIrisVpu >= 2 */
    static const uint32_t kSubCodes[10] = {
        0x1001u, 0x1002u, 0x1003u, 0x2001u, 0x2002u, 0x2003u, 0x2004u, 0x2005u, 0x2006u, 0x2007u
    };
    for (size_t i = 0; i < 10u; i++) {
        TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(2u, 0x13000000u | kSubCodes[i]) == 1);
        TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(2u, 0x16000000u | kSubCodes[i]) == 1);
        TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(2u, 0x14000000u | kSubCodes[i]) == 0); /* Compute */
        TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(2u, 0x10000000u | kSubCodes[i]) == 0); /* 3D */
    }
    TEST_ASSERT(QcdxIrisIsVedEscapeSupportedPure(2u, 0x13002099u) == 0);
    return 0;
}

/* ---- 4. BUG-1..BUG-3 Real Wire Framing Regression Tests ---- */
static int TestRealCommandFramingRegressions(void) {
    /* BUG-1: Real qcdx11/qcdx12 0xCCCC0001 IB1 chaining block (+0x28 count, +0x50 entries) */
    uint8_t ib1Buf[sizeof(qct_a8x_ib1_chaining_block_t)];
    memset(ib1Buf, 0, sizeof(ib1Buf));
    qct_a8x_ib1_chaining_block_t *chain = (qct_a8x_ib1_chaining_block_t *)ib1Buf;
    chain->hdr.blockId = QCT_A8X_BLOCK_IB1_CHAINING;
    chain->hdr.blockSize = sizeof(qct_a8x_ib1_chaining_block_t);
    chain->flags = QCT_IB1_CHAIN_FLAG_PACKED_OFFSET;
    chain->numCmdBuffers = 1u;
    chain->entries[0].gpuVaLo = 0x80001000u;
    chain->entries[0].gpuVaHi = 0x00000001u;
    chain->entries[0].numDwordsOrPacked = (2u << 20) | 0x538u; /* offset 8 bytes, 0x538 DWORDs */

    uint64_t outVAs[4] = {0};
    uint32_t outWords[4] = {0};
    uint32_t outCnt = 0u;
    TEST_ASSERT(QcdxIrisParseIb1ChainingBlockPure(ib1Buf, sizeof(ib1Buf), 4u,
                                                  outVAs, outWords, &outCnt) == 1);
    TEST_ASSERT(outCnt == 1u);
    TEST_ASSERT(outVAs[0] == 0x180001008ULL);
    TEST_ASSERT(outWords[0] == 0x538u);

    /* Reject malformed numCmdBuffers overflow */
    chain->numCmdBuffers = 0xFFFFFFFFu;
    TEST_ASSERT(QcdxIrisParseIb1ChainingBlockPure(ib1Buf, sizeof(ib1Buf), 4u,
                                                  outVAs, outWords, &outCnt) == 0);

    /* BUG-2: Real Decode 0x1003 (0x14E0 B) has bitstream @ +0x2D8/+0x2F8 and OPB YUV @ +0x1360 */
    static uint8_t decCmd[DX_VED_PROCESS_FRAME_DEC_SIZE];
    memset(decCmd, 0, sizeof(decCmd));
    ved_cmd_hdr_t *dh = (ved_cmd_hdr_t *)decCmd;
    dh->major = QCT_VED_API_MAJOR;
    dh->minor = QCT_VED_API_MINOR;
    dh->cmdId = VED_CMD_PROCESS_FRAME;
    dh->cmdSize = DX_VED_PROCESS_FRAME_DEC_SIZE;
    dh->sessionHandle = 1u;

    uint16_t mbsMinus1 = 7u; /* (7 + 1) * 16 = 128 px */
    memcpy(decCmd + DX_VED_DEC_MBS_W_MINUS1_OFF, &mbsMinus1, sizeof(mbsMinus1));
    memcpy(decCmd + DX_VED_DEC_MBS_H_MINUS1_OFF, &mbsMinus1, sizeof(mbsMinus1));
    decCmd[DX_VED_DEC_CURR_PIC_IDX_OFF] = 3u;
    uint32_t ppValid = 1u;
    memcpy(decCmd + DX_VED_DEC_PIC_PARAMS_VALID_OFF, &ppValid, sizeof(ppValid));

    dx_ved_buf_desc_t bsDesc = { 0x180000000ULL, 0u, 4096u, 0u, 0u };
    dx_ved_buf_desc_t opbDesc = { 0x200000000ULL, 0x100u, 24576u, 1u, 0u };
    uint32_t filled = 104u;
    memcpy(decCmd + DX_VED_DEC_BS_DESC_OFF, &bsDesc, sizeof(bsDesc));
    memcpy(decCmd + DX_VED_DEC_BS_FILLED_OFF, &filled, sizeof(filled));
    memcpy(decCmd + DX_VED_DEC_OPB_DESC_OFF, &opbDesc, sizeof(opbDesc));

    dx_ved_buf_desc_t parsedIn = {0}, parsedOut = {0};
    uint32_t wPx = 0u, hPx = 0u, outPp = 0u;
    uint8_t picIdx = 0u;
    TEST_ASSERT(QcdxIrisExtractDecode0x1003Pure(decCmd, sizeof(decCmd), &parsedIn, &parsedOut,
                                                &wPx, &hPx, &picIdx, &outPp) == 1);
    TEST_ASSERT(parsedIn.gpuVa == 0x180000000ULL);
    TEST_ASSERT(parsedIn.size == 104u);
    TEST_ASSERT(parsedOut.gpuVa == 0x200000000ULL);
    TEST_ASSERT(parsedOut.gpuVa != parsedIn.gpuVa); /* NEVER overwrite input bitstream! */
    TEST_ASSERT(parsedOut.offset == 0x100u && parsedOut.size == 24576u);
    TEST_ASSERT(wPx == 128u && hPx == 128u && picIdx == 3u && outPp == 1u);

    /* Missing OPB and DPB output VA must fail cleanly (never fall back to out = in) */
    memset(decCmd + DX_VED_DEC_OPB_DESC_OFF, 0, sizeof(opbDesc));
    TEST_ASSERT(QcdxIrisExtractDecode0x1003Pure(decCmd, sizeof(decCmd), &parsedIn, &parsedOut,
                                                &wPx, &hPx, &picIdx, &outPp) == 0);

    /* D3D11 single-output linear NV12 path: OPB=0, DPB slot[currPic] @ +0x360 + currPic*0x40,
     * bitstream allocSize @ +0x2F8, dataSize @ +0x2FC, dataOffset @ +0x300 */
    {
        uint32_t bsAllocSz = 0xB000u, bsDataSz = 104u, bsDataOff = 16u;
        uint64_t dpbVa = 0x40020000ULL;
        uint32_t dpbLumaOff = 0u, dpbChromaOff = 0x4000u;
        uint32_t slotOff = DX_VED_DEC_PIC_PARAMS_OFF + 3u * 0x40u;
        memcpy(decCmd + DX_VED_DEC_BS_FILLED_OFF, &bsAllocSz, 4u);
        memcpy(decCmd + DX_VED_DEC_BS_FILLED_OFF + 4u, &bsDataSz, 4u);
        memcpy(decCmd + DX_VED_DEC_BS_FILLED_OFF + 8u, &bsDataOff, 4u);
        memcpy(decCmd + slotOff, &dpbVa, 8u);
        memcpy(decCmd + slotOff + 0x08u, &dpbLumaOff, 4u);
        memcpy(decCmd + slotOff + 0x20u, &dpbVa, 8u);
        memcpy(decCmd + slotOff + 0x28u, &dpbChromaOff, 4u);

        memset(&parsedIn, 0, sizeof(parsedIn));
        memset(&parsedOut, 0, sizeof(parsedOut));
        TEST_ASSERT(QcdxIrisExtractDecode0x1003Pure(decCmd, sizeof(decCmd), &parsedIn, &parsedOut,
                                                    &wPx, &hPx, &picIdx, &outPp) == 1);
        TEST_ASSERT(parsedIn.gpuVa == 0x180000000ULL && parsedIn.offset == 16u && parsedIn.size == 104u);
        TEST_ASSERT(parsedOut.gpuVa == 0x40020000ULL && parsedOut.offset == 0u && parsedOut.size == 0x6000u);
    }

    /* BUG-3: Real qcdx12 VED_CMD_BATCH (0x1008) places first subcommand at +0x44 */
    uint8_t batchCmd[0x48u + sizeof(ved_cmd_hdr_t)];
    memset(batchCmd, 0, sizeof(batchCmd));
    ved_cmd_hdr_t *bh = (ved_cmd_hdr_t *)batchCmd;
    bh->major = QCT_VED_API_MAJOR;
    bh->minor = QCT_VED_API_MINOR;
    bh->cmdId = VED_CMD_BATCH;
    bh->cmdSize = 0x44u + sizeof(ved_cmd_hdr_t);
    uint32_t numBatch = 1u;
    memcpy(batchCmd + 0x40u, &numBatch, sizeof(numBatch));
    ved_cmd_hdr_t sub = {0};
    sub.major = QCT_VED_API_MAJOR;
    sub.minor = QCT_VED_API_MINOR;
    sub.cmdId = VED_CMD_START_SESSION;
    sub.cmdSize = sizeof(ved_cmd_hdr_t);
    sub.sessionHandle = 1u;
    memcpy(batchCmd + 0x44u, &sub, sizeof(sub));

    uint32_t outNum = 0u, outFirst = 0u, outEnd = 0u;
    TEST_ASSERT(QcdxIrisParseBatchHeaderPure(batchCmd, sizeof(batchCmd), &outNum, &outFirst, &outEnd) == 1);
    TEST_ASSERT(outNum == 1u && outFirst == 0x44u && outEnd == 0x44u + sizeof(ved_cmd_hdr_t));
    ved_cmd_hdr_t subAtOff = {0};
    memcpy(&subAtOff, batchCmd + outFirst, sizeof(subAtOff));
    TEST_ASSERT(subAtOff.major == QCT_VED_API_MAJOR && subAtOff.cmdId == VED_CMD_START_SESSION);
    return 0;
}

/* ---- 5. Real KMD DMA32 Window & Integer Overflow Bounds Tests ---- */
static int TestRealKmdDma32AndIntBufBounds(void) {
    /* [0x80000000, 0xDFFFFFFF] exact window boundaries */
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(0x7FFFFFFFULL, 4096ULL) == 0);
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(0x80000000ULL, 0ULL) == 0);
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(0x80000000ULL, 4096ULL) == 1);
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(0xDFFFF000ULL, 4096ULL) == 1);
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(0xDFFFF000ULL, 8192ULL) == 0);
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(0xE0000000ULL, 4096ULL) == 0);
    TEST_ASSERT(QcdxIrisDmaWindowValidPure(UINT64_MAX - 1024ULL, 4096ULL) == 0);

    /* Internal buffer sizing & 32-bit integer overflow guard */
    uint32_t types[4] = {0}, sizes[4] = {0}, count = 0u;
    TEST_ASSERT(QcdxIrisCalcDecIntBufSizesPure(1280u, 720u, DX_VED_CODEC_H264, 17u,
                                               types, sizes, &count) == 1);
    TEST_ASSERT(count == 3u && sizes[0] > 0u && sizes[1] > 0u && sizes[2] >= 0x159000u);

    TEST_ASSERT(QcdxIrisCalcDecIntBufSizesPure(3840u, 2160u, DX_VED_CODEC_AV1, 11u,
                                               types, sizes, &count) == 1);
    TEST_ASSERT(count == 3u && types[0] == IRIS_HFI_BUF_SCRATCH_1 && types[1] == IRIS_HFI_BUF_PERSIST &&
                types[2] == IRIS_HFI_BUF_SCRATCH && sizes[1] >= 0x1D0000u);

    TEST_ASSERT(QcdxIrisCalcDecIntBufSizesPure(8192u, 4320u, DX_VED_CODEC_HEVC_10BIT, 17u,
                                               types, sizes, &count) == 1);
    for (uint32_t i = 0u; i < count; i++) {
        TEST_ASSERT(sizes[i] > 0u && sizes[i] <= QCDX_IRIS_MAX_DMA_ALLOC_BYTES);
    }
    TEST_ASSERT(QcdxIrisCalcDecIntBufSizesPure(8192u, 8192u, DX_VED_CODEC_H264, 8u,
                                               types, sizes, &count) == 1);
    TEST_ASSERT(QcdxIrisCalcDecIntBufSizesPure(0x10000u, 0x10000u, DX_VED_CODEC_H264, 17u,
                                               types, sizes, &count) == 0);
    TEST_ASSERT(QcdxIrisCalcEncIntBufSizesPure(0x10000u, 0x10000u,
                                               types, sizes, &count) == 0);
    TEST_ASSERT(QcdxIrisCalcEncIntBufSizesPure(1920u, 1080u,
                                               types, sizes, &count) == 1);
    TEST_ASSERT(count == 4u &&
                types[0] == IRIS_HFI_BUF_ARP && sizes[0] >= 0x40000u &&
                types[1] == IRIS_HFI_BUF_SCRATCH && sizes[1] >= 0x1000000u &&
                types[2] == IRIS_HFI_BUF_SCRATCH_1 && sizes[2] >= 0x100000u &&
                types[3] == IRIS_HFI_BUF_PERSIST_1 && sizes[3] >= 0x400000u);
    TEST_ASSERT(QcdxIrisCalcEncIntBufSizesExPure(3840u, 2160u, DX_VED_CODEC_HEVC_10BIT, 3u,
                                                 types, sizes, &count) == 1);
    TEST_ASSERT(count == 4u &&
                types[1] == IRIS_HFI_BUF_SCRATCH && sizes[1] >= 0x4000000u &&
                sizes[1] <= 0xA000000u);
    TEST_ASSERT(QcdxIrisCalcEncIntBufSizesExPure(7680u, 4320u, DX_VED_CODEC_HEVC_10BIT, 2u,
                                                 types, sizes, &count) == 1);
    TEST_ASSERT(count == 4u && types[1] == IRIS_HFI_BUF_SCRATCH && sizes[1] <= 0xA000000u);
    TEST_ASSERT(QcdxIrisCalcEncLineBytesPure(1920u, 1080u, DX_VED_CODEC_H264, 0) >= 0x300000u);
    TEST_ASSERT(QcdxIrisCalcEncLineBytesPure(7680u, 4320u, DX_VED_CODEC_HEVC_10BIT, 1) >= 0xC00000u);
    TEST_ASSERT(QcdxIrisCalcEncDpbBytesPure(1920u, 1080u, 0, 3u) >= 0x900000u);
    TEST_ASSERT(QcdxIrisCalcEncDpbBytesPure(3840u, 2160u, 1, 3u) >= 0x2000000u);
    TEST_ASSERT(QcdxIrisCalcEncDpbBytesPure(7680u, 4320u, 1, 2u) <= QCDX_IRIS_MAX_DMA_ALLOC_BYTES);
    TEST_ASSERT(QcdxIrisMapVedEncLevelPure(DX_VED_CODEC_HEVC_10BIT, 0u, 7680u, 4320u) == 11u);
    TEST_ASSERT(QcdxIrisPackColorInfoPure(1u, 1u, 1u, 0) == 0x35010101u);
    TEST_ASSERT(QcdxIrisPackColorInfoPure(6u, 6u, 6u, 0) == 0x35060606u);
    TEST_ASSERT(QcdxIrisPackColorInfoPure(9u, 16u, 9u, 0) == 0x35091009u);

    /* Stage 3 Encode 0x1003 parser & Annex-B SPS/PPS/VPS extractor */
    {
        uint8_t encCmd[0x408];
        memset(encCmd, 0, sizeof(encCmd));
        uint64_t ts = 0x123456789ABCDEF0ULL;
        uint64_t inCookie = 0xCAFEBABE11223344ULL;
        uint64_t inYVa = 0x8000100000ULL;
        uint32_t inYOff = 0x1000u;
        uint32_t inUvOff = 0x1FA000u;
        uint64_t outBsVa = 0x8000800000ULL;
        uint32_t outBsSz = 0x200000u;
        uint32_t encW = 1920u, encH = 1080u;
        memcpy(encCmd + 0x40u, &ts, 8u);
        memcpy(encCmd + 0x48u, &inYVa, 8u);
        memcpy(encCmd + 0x50u, &inYOff, 4u);
        memcpy(encCmd + 0x68u, &inYVa, 8u);
        memcpy(encCmd + 0x70u, &inUvOff, 4u);
        memcpy(encCmd + 0x88u, &encW, 4u);
        memcpy(encCmd + 0x8Cu, &encH, 4u);
        memcpy(encCmd + 0x98u, &outBsVa, 8u);
        memcpy(encCmd + 0xB8u, &outBsSz, 4u);
        memcpy(encCmd + 0x118u, &inCookie, 8u);
        encCmd[0x368u] = 1u;

        qcdx_iris_enc_0x1003_info_t ei;
        TEST_ASSERT(QcdxIrisExtractEnc0x1003Pure(encCmd, sizeof(encCmd), &ei) == 1);
        TEST_ASSERT(ei.timestamp == ts);
        TEST_ASSERT(ei.inputCookie == inCookie);
        TEST_ASSERT(ei.inYuv.gpuVa == inYVa && ei.inYuv.offset == inYOff);
        TEST_ASSERT(ei.chromaDelta == (inUvOff - inYOff));
        TEST_ASSERT(ei.outBs.gpuVa == outBsVa && ei.outBs.offset == 0u && ei.outBs.size == outBsSz);
        TEST_ASSERT(ei.width == 1920u && ei.height == 1080u && ei.frameType == 1u);

        const uint8_t h264Idr[] = {
            0,0,0,1, 0x67, 0x64, 0x00, 0x28,
            0,0,0,1, 0x68, 0xEE, 0x3C, 0x80,
            0,0,0,1, 0x65, 0x88, 0x84, 0x21
        };
        uint8_t seqOut[64] = {0};
        uint32_t seqLen = QcdxIrisExtractAnnexBSeqHdrPure(h264Idr, sizeof(h264Idr), 0, seqOut, sizeof(seqOut));
        TEST_ASSERT(seqLen == 16u && seqOut[4] == 0x67u && seqOut[12] == 0x68u);

        const uint8_t hevcIdr[] = {
            0,0,0,1, 0x40, 0x01, 0x0C,
            0,0,0,1, 0x42, 0x01, 0x01,
            0,0,0,1, 0x44, 0x01, 0xC1,
            0,0,0,1, 0x26, 0x01, 0xAF
        };
        seqLen = QcdxIrisExtractAnnexBSeqHdrPure(hevcIdr, sizeof(hevcIdr), 1, seqOut, sizeof(seqOut));
        TEST_ASSERT(seqLen == 21u && seqOut[4] == 0x40u && seqOut[11] == 0x42u && seqOut[18] == 0x44u);

        uint8_t slot[0x108];
        QcdxIrisFillQctBufReqmt108Pure(slot, 0x300000u, 4096u, 4u, 16u, 4u, 1u);
        TEST_ASSERT(QcdxIrisReadU32(slot + 0x8Cu) == 0x300000u);
        TEST_ASSERT(QcdxIrisReadU32(slot + 0x94u) == 4096u);
        TEST_ASSERT(QcdxIrisReadU32(slot + 0xA4u) == 4u);
        TEST_ASSERT(QcdxIrisReadU32(slot + 0xACu) == 1u);
        TEST_ASSERT(QcdxIrisMapVedEncProfilePure(DX_VED_CODEC_H264, 3u, 0) == 4u);
        TEST_ASSERT(QcdxIrisMapVedEncProfilePure(DX_VED_CODEC_H264, 4u, 0) == 4u);
        TEST_ASSERT(QcdxIrisMapVedEncProfilePure(DX_VED_CODEC_HEVC_8BIT, 1u, 0) == 0u);
        TEST_ASSERT(QcdxIrisMapVedEncProfilePure(DX_VED_CODEC_HEVC_10BIT, 2u, 1) == 2u);
        TEST_ASSERT(QcdxIrisMapVedEncRcModePure(1u) == 1u);
        TEST_ASSERT(QcdxIrisMapVedEncRcModePure(2u) == 0u);
        TEST_ASSERT(QcdxIrisMapVedEncRcModePure(3u) == 0u);
        TEST_ASSERT(QcdxIrisMapVedEncRcModePure(4u) == 3u);
    }
    return 0;
}

/* ---- 6. Multi-Codec 0x1003 Extraction + DPB[64] Cache + Annex-B Synthesis ---- */
static int TestMultiCodecAndBsSynth(void) {
    /* Verify packed DXVA struct sizes match Windows SDK <dxva.h> */
    TEST_ASSERT(sizeof(qcdx_dxva_picparams_h264_t) == 0xE6u);
    TEST_ASSERT(sizeof(qcdx_dxva_qmatrix_h264_t) == 0xE0u);
    TEST_ASSERT(sizeof(qcdx_dxva_picparams_hevc_t) == 0xE8u);
    TEST_ASSERT(sizeof(qcdx_dxva_qmatrix_hevc_t) == 0x3E8u);

    /* 6a. VP9 0x1368 decode command + Frame 1 cached DPB lookup (dpbValid == 0) */
    uint8_t vp9Cmd[DX_VED_PROCESS_FRAME_DEC_VP9_SIZE];
    memset(vp9Cmd, 0, sizeof(vp9Cmd));
    ved_cmd_hdr_t *vh = (ved_cmd_hdr_t *)vp9Cmd;
    vh->major = QCT_VED_API_MAJOR;
    vh->minor = QCT_VED_API_MINOR;
    vh->cmdId = VED_CMD_PROCESS_FRAME;
    vh->cmdSize = DX_VED_PROCESS_FRAME_DEC_VP9_SIZE;
    vh->sessionHandle = 1u;
    vp9Cmd[0x40u] = 3u; /* currPic = 3 */
    uint32_t w = 1920u, h = 1080u;
    memcpy(vp9Cmd + 0x44u, &w, 4u);
    memcpy(vp9Cmd + 0x48u, &h, 4u);
    uint64_t bsVa = 0x20001000ULL;
    uint32_t bsSz = 4096u, bsOff = 16u;
    memcpy(vp9Cmd + 0x160u, &bsVa, 8u);
    memcpy(vp9Cmd + 0x160u + 0x24u, &bsSz, 4u);
    memcpy(vp9Cmd + 0x160u + 0x28u, &bsOff, 4u);
    uint32_t dpbValid = 1u;
    memcpy(vp9Cmd + 0x1E0u, &dpbValid, 4u);
    uint64_t dpbBase = 0x50000000ULL;
    uint32_t lumaOff = 0x300000u, chromaOff = 0x501000u;
    memcpy(vp9Cmd + 0x1E8u + 3u * 0x40u + 0x00u, &dpbBase, 8u);
    memcpy(vp9Cmd + 0x1E8u + 3u * 0x40u + 0x08u, &lumaOff, 4u);
    memcpy(vp9Cmd + 0x1E8u + 3u * 0x40u + 0x28u, &chromaOff, 4u);

    uint64_t dpbCache[64] = {0};
    uint32_t chromaCache[64] = {0};
    qcdx_iris_dec_0x1003_info_t info;
    TEST_ASSERT(QcdxIrisExtractDecode0x1003ExPure(vp9Cmd, sizeof(vp9Cmd), DX_VED_CODEC_VP9_8BIT,
                                                  dpbCache, chromaCache, &info) == 1);
    TEST_ASSERT(info.codec == DX_VED_CODEC_VP9_8BIT);
    TEST_ASSERT(info.widthPx == 1920u && info.heightPx == 1080u);
    TEST_ASSERT(info.inBs.gpuVa == bsVa && info.inBs.offset == 16u && info.inBs.size == 4096u);
    TEST_ASSERT(info.outYuv.gpuVa == dpbBase && info.outYuv.offset == lumaOff);
    TEST_ASSERT(info.chromaDelta == (chromaOff - lumaOff));
    TEST_ASSERT(dpbCache[3] == dpbBase + lumaOff);

    /* Frame 1: UMD clears dpbValid=0 and zeroes DPB[64]; KMD must resolve from dpbCache[3]! */
    memset(vp9Cmd + 0x1E0u, 0, 0x1008u);
    TEST_ASSERT(QcdxIrisExtractDecode0x1003ExPure(vp9Cmd, sizeof(vp9Cmd), DX_VED_CODEC_VP9_8BIT,
                                                  dpbCache, chromaCache, &info) == 1);
    TEST_ASSERT(info.outYuv.gpuVa == dpbBase + lumaOff && info.outYuv.offset == 0u);
    TEST_ASSERT(info.chromaDelta == (chromaOff - lumaOff));

    /* 6b. HEVC 0x1728 decode command extraction */
    uint8_t hevcCmd[DX_VED_PROCESS_FRAME_DEC_HEVC_SIZE];
    memset(hevcCmd, 0, sizeof(hevcCmd));
    vh = (ved_cmd_hdr_t *)hevcCmd;
    vh->major = QCT_VED_API_MAJOR;
    vh->minor = QCT_VED_API_MINOR;
    vh->cmdId = VED_CMD_PROCESS_FRAME;
    vh->cmdSize = DX_VED_PROCESS_FRAME_DEC_HEVC_SIZE;
    vh->sessionHandle = 2u;
    uint16_t minCbW = 240u, minCbH = 135u; /* 1920x1080 with minCB=8 (minus3=0) */
    memcpy(hevcCmd + 0x40u, &minCbW, 2u);
    memcpy(hevcCmd + 0x42u, &minCbH, 2u);
    hevcCmd[0x46u] = 2u; /* currPic = 2 */
    memcpy(hevcCmd + 0x520u, &bsVa, 8u);
    memcpy(hevcCmd + 0x520u + 0x24u, &bsSz, 4u);
    memcpy(hevcCmd + 0x5A0u, &dpbValid, 4u);
    memcpy(hevcCmd + 0x5A8u + 2u * 0x40u, &dpbBase, 8u);
    TEST_ASSERT(QcdxIrisExtractDecode0x1003ExPure(hevcCmd, sizeof(hevcCmd), DX_VED_CODEC_HEVC_8BIT,
                                                  NULL, NULL, &info) == 1);
    TEST_ASSERT(info.codec == DX_VED_CODEC_HEVC_8BIT);
    TEST_ASSERT(info.widthPx == 1920u && info.heightPx == 1080u);
    TEST_ASSERT(info.qmatrixOff == 0x128u && info.qmatrixLen == 0x3E8u);

    /* 6c. H.264 Annex-B header synthesis + scanner + slice pps_id */
    qcdx_dxva_picparams_h264_t hpp;
    memset(&hpp, 0, sizeof(hpp));
    hpp.wFrameWidthInMbsMinus1 = 119u;  /* 1920 */
    hpp.wFrameHeightInMbsMinus1 = 67u;  /* 1088 */
    hpp.num_ref_frames = 4u;
    hpp.wBitFields = (1u << 4) | (1u << 12) | (1u << 13); /* 4:2:0, frame_mbs_only, 8x8 */
    hpp.entropy_coding_mode_flag = 1u;  /* CABAC */
    hpp.direct_8x8_inference_flag = 1u;
    hpp.deblocking_filter_control_present_flag = 1u;

    /* Minimal H.264 IDR slice with first_mb=0 (ue=1), slice_type=7 (ue=0001000), pps_id=3 (ue=00100) */
    uint8_t sliceOnly[16] = { 0x00, 0x00, 0x00, 0x01, 0x65, 0x88, 0x40, 0x00 };
    int hasSps = 1, hasPps = 1;
    QcdxIrisH264ScanHeadersPure(sliceOnly, 8u, &hasSps, &hasPps);
    TEST_ASSERT(!hasSps && !hasPps);
    uint32_t parsedPps = 99u;
    /* Encode slice header explicitly with writer so pps_id=3 is exact */
    uint8_t slRbsp[8] = {0};
    qcdx_bs_writer_t sw;
    QcdxBsWriterInit(&sw, slRbsp, sizeof(slRbsp));
    QcdxBsWriteUe(&sw, 0u); /* first_mb */
    QcdxBsWriteUe(&sw, 7u); /* slice_type = I */
    QcdxBsWriteUe(&sw, 3u); /* pps_id = 3 */
    QcdxBsWriteRbspTrailing(&sw);
    uint32_t slRbspLen = QcdxBsWriterFinishBytes(&sw);
    uint8_t slNal[16];
    const uint8_t idrHdr = 0x65u;
    uint32_t slNalLen = QcdxBsWrapAnnexBNal(slNal, sizeof(slNal), &idrHdr, 1u, slRbsp, slRbspLen);
    TEST_ASSERT(slNalLen > 5u);
    TEST_ASSERT(QcdxIrisH264ParseSlicePpsIdPure(slNal, slNalLen, &parsedPps) == 1 && parsedPps == 3u);

    uint8_t synthH264[512];
    uint32_t synthH264Len = QcdxIrisH264SynthHeadersPure((const uint8_t *)&hpp, sizeof(hpp),
                                                         NULL, 0u, parsedPps, synthH264, sizeof(synthH264));
    TEST_ASSERT(synthH264Len >= 20u);
    QcdxIrisH264ScanHeadersPure(synthH264, synthH264Len, &hasSps, &hasPps);
    TEST_ASSERT(hasSps && hasPps);

    /* 6d. HEVC VPS+SPS+PPS synthesis + non-IDR slice RPS rewrite */
    qcdx_dxva_picparams_hevc_t hevcPp;
    memset(&hevcPp, 0, sizeof(hevcPp));
    hevcPp.PicWidthInMinCbsY = 240u;
    hevcPp.PicHeightInMinCbsY = 135u;
    hevcPp.wFormatAndSequenceInfoFlags = 1u | (4u << 9); /* 4:2:0, log2_max_poc_lsb_minus4=4 (8-bit POC) */
    hevcPp.sps_max_dec_pic_buffering_minus1 = 3u;
    hevcPp.log2_diff_max_min_luma_coding_block_size = 3u; /* 64x64 CTB */
    hevcPp.num_short_term_ref_pic_sets = 4u;
    hevcPp.CurrPicOrderCntVal = 2;
    memset(hevcPp.RefPicList, 0xFF, sizeof(hevcPp.RefPicList));
    hevcPp.RefPicList[0] = 0u; /* short-term ref at slot 0 */
    hevcPp.PicOrderCntValList[0] = 0;
    memset(hevcPp.RefPicSetStCurrBefore, 0xFF, sizeof(hevcPp.RefPicSetStCurrBefore));
    memset(hevcPp.RefPicSetStCurrAfter, 0xFF, sizeof(hevcPp.RefPicSetStCurrAfter));
    memset(hevcPp.RefPicSetLtCurr, 0xFF, sizeof(hevcPp.RefPicSetLtCurr));
    hevcPp.RefPicSetStCurrBefore[0] = 0u;

    uint8_t synthHevc[1024];
    uint32_t synthHevcLen = QcdxIrisHevcSynthHeadersPure((const uint8_t *)&hevcPp, sizeof(hevcPp),
                                                         NULL, 0u, 2u, synthHevc, sizeof(synthHevc));
    TEST_ASSERT(synthHevcLen >= 40u);
    int hasVps = 0;
    hasSps = 0;
    hasPps = 0;
    QcdxIrisHevcScanHeadersPure(synthHevc, synthHevcLen, &hasVps, &hasSps, &hasPps);
    TEST_ASSERT(hasVps && hasSps && hasPps);

    /* Build a minimal non-IDR TRAIL_R P-slice referencing SPS RPS idx 1 + 4 CABAC bytes */
    uint8_t hSliceRbsp[32] = {0};
    QcdxBsWriterInit(&sw, hSliceRbsp, sizeof(hSliceRbsp));
    QcdxBsWriteBit(&sw, 1u);       /* first_slice_segment_in_pic_flag = 1 */
    QcdxBsWriteUe(&sw, 2u);        /* pps_id = 2 */
    QcdxBsWriteUe(&sw, 1u);        /* slice_type = P (1) */
    QcdxBsWriteBits(&sw, 2u, 8u);  /* slice_pic_order_cnt_lsb = 2 */
    QcdxBsWriteBit(&sw, 1u);       /* short_term_ref_pic_set_sps_flag = 1 */
    QcdxBsWriteBits(&sw, 1u, 2u);  /* short_term_ref_pic_set_idx = 1 (ceil(log2(4))=2 bits) */
    QcdxBsWriteBit(&sw, 0u);       /* num_ref_idx_active_override_flag = 0 */
    QcdxBsWriteUe(&sw, 0u);        /* five_minus_max_num_merge_cand = 0 */
    QcdxBsWriteSe(&sw, 0);         /* slice_qp_delta = 0 */
    QcdxBsWriteRbspTrailing(&sw);  /* byte_alignment() */
    uint32_t hHdrLen = QcdxBsWriterFinishBytes(&sw);
    TEST_ASSERT(hHdrLen > 0u && hHdrLen + 4u <= sizeof(hSliceRbsp));
    hSliceRbsp[hHdrLen + 0u] = 0xDEu;
    hSliceRbsp[hHdrLen + 1u] = 0xADu;
    hSliceRbsp[hHdrLen + 2u] = 0xBEu;
    hSliceRbsp[hHdrLen + 3u] = 0xEFu;
    uint8_t hSliceNal[64];
    const uint8_t trailRHdr[2] = { 0x02u, 0x01u }; /* NAL type 1 (TRAIL_R) */
    uint32_t hSliceNalLen = QcdxBsWrapAnnexBNal(hSliceNal, sizeof(hSliceNal), trailRHdr, 2u, hSliceRbsp, hHdrLen + 4u);
    TEST_ASSERT(QcdxIrisHevcParseSlicePpsIdPure(hSliceNal, hSliceNalLen, &parsedPps) == 1 && parsedPps == 2u);

    uint8_t rwHevc[128];
    uint32_t rwLen = QcdxIrisHevcRewriteSlicesPure((const uint8_t *)&hevcPp, sizeof(hevcPp),
                                                   hSliceNal, hSliceNalLen, rwHevc, sizeof(rwHevc));
    TEST_ASSERT(rwLen > 10u);
    /* Verify rewritten slice ends with verbatim CABAC payload DE AD BE EF */
    TEST_ASSERT(rwHevc[rwLen - 4u] == 0xDEu && rwHevc[rwLen - 3u] == 0xADu &&
                rwHevc[rwLen - 2u] == 0xBEu && rwHevc[rwLen - 1u] == 0xEFu);
    return 0;
}

static int TestVcmAndAv1Synth(void) {
    /* 7a. VCM IOVA allocator ([0x25800000..0xFFE00000) = 3,494 MiB, 4 KiB guard) */
    qcdx_iris_vcm_alloc_t vcm;
    QcdxIrisVcmInitPure(&vcm);
    TEST_ASSERT(vcm.freeCount == 1u);
    TEST_ASSERT(vcm.freeList[0].base == QCDX_IRIS_VCM_IOVA_BASE);

    uint32_t qIova = QcdxIrisVcmAllocPure(&vcm, 0x100000u); /* 1 MiB HFI queue */
    TEST_ASSERT(qIova == 0x25800000u);
    uint32_t bin8k = QcdxIrisVcmAllocPure(&vcm, 200u * 1024u * 1024u);
    uint32_t comv8k = QcdxIrisVcmAllocPure(&vcm, 128u * 1024u * 1024u);
    TEST_ASSERT(bin8k >= 0x25901000u && comv8k >= bin8k + 200u * 1024u * 1024u + 4096u);

    /* Allocate 16x 53 MiB 8K DPB + 3x 100 MiB 8K P010 StagingOut (~1.5 GiB total) */
    uint32_t dpbs[16];
    for (uint32_t i = 0u; i < 16u; i++) {
        dpbs[i] = QcdxIrisVcmAllocPure(&vcm, 53u * 1024u * 1024u);
        TEST_ASSERT(dpbs[i] >= QCDX_IRIS_VCM_IOVA_BASE && dpbs[i] < QCDX_IRIS_VCM_IOVA_END);
    }
    uint32_t outs[3];
    for (uint32_t i = 0u; i < 3u; i++) {
        outs[i] = QcdxIrisVcmAllocPure(&vcm, 100u * 1024u * 1024u);
        TEST_ASSERT(outs[i] >= QCDX_IRIS_VCM_IOVA_BASE && outs[i] < QCDX_IRIS_VCM_IOVA_END);
    }
    /* Free out of order and verify full coalescing back to 1 free range */
    for (uint32_t i = 0u; i < 3u; i++) {
        TEST_ASSERT(QcdxIrisVcmFreePure(&vcm, outs[i], 100u * 1024u * 1024u) == 1);
    }
    for (int i = 15; i >= 0; i--) {
        TEST_ASSERT(QcdxIrisVcmFreePure(&vcm, dpbs[i], 53u * 1024u * 1024u) == 1);
    }
    TEST_ASSERT(QcdxIrisVcmFreePure(&vcm, comv8k, 128u * 1024u * 1024u) == 1);
    TEST_ASSERT(QcdxIrisVcmFreePure(&vcm, bin8k, 200u * 1024u * 1024u) == 1);
    TEST_ASSERT(QcdxIrisVcmFreePure(&vcm, qIova, 0x100000u) == 1);
    TEST_ASSERT(vcm.freeCount == 1u && vcm.usedBytes == 0u);
    TEST_ASSERT(vcm.freeList[0].base == QCDX_IRIS_VCM_IOVA_BASE &&
                vcm.freeList[0].size == (QCDX_IRIS_VCM_IOVA_END - QCDX_IRIS_VCM_IOVA_BASE));

    /* 7b. 8K AV1 internal buffer sizing (3 bufs: COMV + PERSIST + BIN, NO NON_COMV) */
    uint32_t types[4] = {0}, sizes[4] = {0}, cnt = 0u;
    TEST_ASSERT(QcdxIrisCalcDecIntBufSizesPure(7680u, 4320u, DX_VED_CODEC_AV1, 11u, types, sizes, &cnt) == 1);
    TEST_ASSERT(cnt == 3u && types[0] == IRIS_HFI_BUF_SCRATCH_1 && types[1] == IRIS_HFI_BUF_PERSIST && types[2] == IRIS_HFI_BUF_SCRATCH);
    TEST_ASSERT(sizes[0] > 100u * 1024u * 1024u && sizes[2] > 180u * 1024u * 1024u);
    TEST_ASSERT(QcdxIrisCalcDecNonComvBytesPure(7680u, 4320u, DX_VED_CODEC_AV1) == 0u);

    /* 7c. AV1 OBU synthesizer: 8K sb64 (Level 5.1 = 13) vs sb128 (Level 6.1 = 17) Patch 22 + Patch 25d */
    qcdx_iris_av1_state_t av1St;
    QcdxIrisAv1StateInitPure(&av1St);

    qcdx_dxva_picparams_av1_t pic;
    memset(&pic, 0, sizeof(pic));
    pic.width = 7680u;
    pic.height = 4320u;
    pic.max_width = 7680u;
    pic.max_height = 4320u;
    pic.CurrPicTextureIndex = 0u;
    pic.bitdepth = 8u;
    pic.seq_profile = 0u;
    pic.tile_cols = 2u;
    pic.tile_rows = 1u;
    pic.tile_widths[0] = 60u;  /* 7680 / 64 = 120 sb64 cols -> 60 + 60 */
    pic.tile_widths[1] = 60u;
    pic.tile_heights[0] = 68u; /* ceil(4320 / 64) = 68 sb64 rows */
    pic.coding = (1u << 9) | (1u << 10); /* sb64 (bit0=0), cdef, restoration */
    pic.format = 0u | (1u << 2) | (1u << 3) | (1u << 4) | (1u << 5); /* keyframe, show=1, 4:2:0 */
    pic.order_hint_bits = 8u;
    pic.primary_ref_frame = 7u;
    pic.q_base_qindex = 64u;
    pic.q_qm_y = 0xFFu;
    memset(pic.RefFrameMapTextureIndex, 0xFF, sizeof(pic.RefFrameMapTextureIndex));

    qcdx_dxva_tile_av1_t tiles[2];
    memset(tiles, 0, sizeof(tiles));
    tiles[0].DataOffset = 0u;  tiles[0].DataSize = 12u;
    tiles[1].DataOffset = 12u; tiles[1].DataSize = 16u;
    uint8_t rawTileData[28];
    for (uint32_t i = 0u; i < sizeof(rawTileData); i++) rawTileData[i] = (uint8_t)(0xA0u + i);

    uint8_t obuOut[2048];
    uint8_t showFrame = 0u, dualFbd = 0u;
    uint32_t obuLen = QcdxIrisAv1SynthFramePure(&av1St, &pic, tiles, 2u, rawTileData, sizeof(rawTileData),
                                                obuOut, sizeof(obuOut), &showFrame, &dualFbd);
    TEST_ASSERT(obuLen > 40u && showFrame == 1u && dualFbd == 0u);
    /* Verify TD OBU (0x12 0x00) + SEQ_HDR OBU (0x0A) */
    TEST_ASSERT(obuOut[0] == 0x12u && obuOut[1] == 0x00u && obuOut[2] == 0x0Au);
    /* Verify Patch 22: seq_level_idx[0] at bit offset 3+1+1+1+1+5+12=24 inside seqHdr payload -> byte[3] >> 3 == 13 (sb64) */
    uint32_t seqPayloadOff = 4u;
    uint32_t lvlSb64 = (uint32_t)(obuOut[seqPayloadOff + 3u] >> 3) & 0x1Fu;
    TEST_ASSERT(lvlSb64 == 13u);

    /* Now test sb128 at 8K -> must emit Level 6.1 (17) */
    QcdxIrisAv1StateInitPure(&av1St);
    pic.coding |= 1u; /* use_128x128_superblock = 1 */
    pic.tile_widths[0] = 30u;
    pic.tile_widths[1] = 30u;
    pic.tile_heights[0] = 34u;
    obuLen = QcdxIrisAv1SynthFramePure(&av1St, &pic, tiles, 2u, rawTileData, sizeof(rawTileData),
                                       obuOut, sizeof(obuOut), &showFrame, &dualFbd);
    TEST_ASSERT(obuLen > 40u);
    uint32_t lvlSb128 = (uint32_t)(obuOut[seqPayloadOff + 3u] >> 3) & 0x1Fu;
    TEST_ASSERT(lvlSb128 == 17u);

    /* Next frame: hidden inter frame (frame_type=1, show_frame=0, showable_frame=1) -> must append show_existing_frame OBU & set dualFbd=1 (Patch 25d) */
    pic.CurrPicTextureIndex = 1u;
    pic.format = 1u | (1u << 3) | (1u << 4) | (1u << 5); /* INTER, show=0, showable=1 */
    pic.order_hint = 2u;
    pic.RefFrameMapTextureIndex[0] = 0u;
    for (uint32_t r = 0u; r < 7u; r++) pic.frame_refs[r].Index = 0u;
    obuLen = QcdxIrisAv1SynthFramePure(&av1St, &pic, tiles, 2u, rawTileData, sizeof(rawTileData),
                                       obuOut, sizeof(obuOut), &showFrame, &dualFbd);
    TEST_ASSERT(obuLen > 30u && showFrame == 1u && dualFbd == 1u);
    /* Trailing OBU_FRAME_HEADER (type=3 -> 0x1A, len=1, byte = 0x88 | (slot<<4)) */
    TEST_ASSERT(obuOut[obuLen - 3u] == 0x1Au && obuOut[obuLen - 2u] == 0x01u && (obuOut[obuLen - 1u] & 0x8Fu) == 0x88u);

    /* 7d. AV1 VED_CMD_PROCESS_FRAME (0x1003) extractor (32-bit width/height + tile list at 0x15D4/0x15D8) */
    uint8_t av1Cmd[0x1600];
    memset(av1Cmd, 0, sizeof(av1Cmd));
    ved_cmd_hdr_t *ch = (ved_cmd_hdr_t *)av1Cmd;
    ch->major = QCT_VED_API_MAJOR;
    ch->minor = QCT_VED_API_MINOR;
    ch->cmdSize = 0x15F8u;
    ch->cmdId = VED_CMD_PROCESS_FRAME;
    ch->sessionHandle = 1u;
    uint32_t aw = 7680u, ah = 4320u, nTiles = 2u;
    uint64_t bsVa = 0x0000010000001000ULL, yuvVa = 0x0000010002000000ULL;
    memcpy(av1Cmd + 0x40u, &aw, 4u);
    memcpy(av1Cmd + 0x44u, &ah, 4u);
    memcpy(av1Cmd + 0x3D0u, &bsVa, 8u);
    uint32_t bsSz = 4096u;
    memcpy(av1Cmd + 0x3F0u, &bsSz, 4u);
    memcpy(av1Cmd + 0x1458u, &yuvVa, 8u);
    memcpy(av1Cmd + 0x15D4u, &nTiles, 4u);
    qcdx_iris_dec_0x1003_info_t info;
    TEST_ASSERT(QcdxIrisExtractDecode0x1003ExPure(av1Cmd, sizeof(av1Cmd), DX_VED_CODEC_AV1, NULL, NULL, &info) == 1);

    /* 7e. AV1 HFI_BUFFER_PARTIAL_DATA (IBC) & UBWC DPB exact SM8750 sizing */
    TEST_ASSERT(IRIS_HFI_BUF_PARTIAL_DATA == 5u);
    TEST_ASSERT(QcdxIrisCalcAv1PartialBytesPure(1920u, 1088u) == 0x404000u);
    TEST_ASSERT(QcdxIrisCalcAv1PartialBytesPure(3840u, 2160u) == 0xFF6000u);
    TEST_ASSERT(QcdxIrisCalcAv1PartialBytesPure(7680u, 4320u) == 0x3F95000u);
    TEST_ASSERT(QcdxIrisCalcUbwcPlaneBytesPure(7680u, 4320u, 0) < QcdxIrisCalcUbwcPlaneBytesPure(7680u, 4320u, 1));
    TEST_ASSERT(QcdxIrisCalcUbwcPlaneBytesPure(7680u, 4320u, 1) == 0x3F95000u);
    TEST_ASSERT(info.widthPx == 7680u && info.heightPx == 4320u);
    TEST_ASSERT(info.av1TilesOff == 0x15D8u && info.av1NumTiles == 2u);

    /* 7f. AV1 deferred reference slot eviction (vpufix16 FN_22b000 + FN_22c9c8 + mode=1/2) */
    for (uint32_t s = 0u; s < 8u; s++) av1St.slotTexIdx[s] = (uint8_t)(10u + s);
    for (uint32_t i = 0u; i < 8u; i++) pic.RefFrameMapTextureIndex[i] = (uint8_t)(10u + i);
    pic.CurrPicTextureIndex = 20u;
    pic.format = 1u | (1u << 2) | (1u << 4) | (1u << 5); /* INTER, show=1 */
    uint8_t rf = 0xAAu;
    /* All 8 slots occupied -> must defer (return 0, rf=0) instead of clobbering slot 0 */
    TEST_ASSERT(QcdxAv1ComputeRefreshFlagsEx(&av1St, &pic, NULL, &rf) == 0 && rf == 0u);
    /* Pass 1: mode=1, refreshFlags=0 -> visible decode, slots untouched */
    obuLen = QcdxIrisAv1SynthFrameModePure(&av1St, &pic, 0u, 1u, tiles, 2u, rawTileData, sizeof(rawTileData),
                                           obuOut, sizeof(obuOut), &showFrame, &dualFbd);
    TEST_ASSERT(obuLen > 30u && showFrame == 1u && dualFbd == 0u);
    TEST_ASSERT(av1St.slotTexIdx[0] == 10u && av1St.slotTexIdx[5] == 15u);
    /* Next frame replaces texture 15 with 20 -> must resolve exact evicted slot 5 (bit 5 = 0x20) */
    uint8_t nextMap[8] = { 10u, 11u, 12u, 13u, 14u, 20u, 16u, 17u };
    TEST_ASSERT(QcdxAv1ComputeRefreshFlagsEx(&av1St, &pic, nextMap, &rf) == 1 && rf == (1u << 5));
    /* Pass 2: mode=2, refreshFlags=0x20 -> hidden DPB update (show=0, dualFbd=0) updates slot 5 */
    obuLen = QcdxIrisAv1SynthFrameModePure(&av1St, &pic, rf, 2u, tiles, 2u, rawTileData, sizeof(rawTileData),
                                           obuOut, sizeof(obuOut), &showFrame, &dualFbd);
    TEST_ASSERT(obuLen > 30u && showFrame == 0u && dualFbd == 0u);
    TEST_ASSERT(av1St.slotTexIdx[5] == 20u && av1St.slotTexIdx[0] == 10u);

    /* 7g. Encode Quality & Pro Features pure helpers (B-frames bitfield, CQP, Min/MaxQP) */
    TEST_ASSERT(QcdxIrisDecodeVedBFramesPure(0u) == 0u);
    TEST_ASSERT(QcdxIrisDecodeVedBFramesPure(1u) == 0u); /* bit0 is unrelated flag, bits[31:1]=0 */
    TEST_ASSERT(QcdxIrisDecodeVedBFramesPure((1u << 1) | 1u) == 1u);
    TEST_ASSERT(QcdxIrisDecodeVedBFramesPure(2u << 1) == 2u);
    TEST_ASSERT(QcdxIrisDecodeVedBFramesPure(5u << 1) == 5u);
    /* B-frame clamping: only STAGE_2 (VBR/CQP), <= 4K, non-Baseline H.264 */
    TEST_ASSERT(QcdxIrisClampEncBFramesPure(2u, 2u, 0, 2u, 1920u, 1080u) == 2u); /* H.264 High STAGE_2 */
    TEST_ASSERT(QcdxIrisClampEncBFramesPure(2u, 2u, 0, 0u, 1920u, 1080u) == 0u); /* H.264 Baseline */
    TEST_ASSERT(QcdxIrisClampEncBFramesPure(2u, 1u, 0, 2u, 1920u, 1080u) == 0u); /* CBR/STAGE_1 */
    TEST_ASSERT(QcdxIrisClampEncBFramesPure(2u, 2u, 1, 0u, 3840u, 2160u) == 2u); /* 4K HEVC Main STAGE_2 */
    TEST_ASSERT(QcdxIrisClampEncBFramesPure(2u, 2u, 1, 0u, 7680u, 4320u) == 0u); /* 8K disallowed */
    TEST_ASSERT(QcdxIrisClampEncBFramesPure(5u, 2u, 1, 0u, 1920u, 1080u) == 2u); /* clamped to 2 */
    /* CQP & Min/Max QP packing */
    TEST_ASSERT(QcdxIrisPackCqpPure(0u) == ((0x7u << 24) | (20u << 16) | (20u << 8) | 20u));
    TEST_ASSERT(QcdxIrisPackCqpPure(18u) == ((0x7u << 24) | (18u << 16) | (18u << 8) | 18u));
    TEST_ASSERT(QcdxIrisPackCqpPure((26u << 16) | (22u << 8) | 18u) == ((0x7u << 24) | (26u << 16) | (22u << 8) | 18u));
    TEST_ASSERT(QcdxIrisPackCqpPure(99u) == ((0x7u << 24) | (51u << 16) | (51u << 8) | 51u));
    TEST_ASSERT(QcdxIrisPackMinMaxQpPure(0u) == 0u);
    TEST_ASSERT(QcdxIrisPackMinMaxQpPure(10u) == ((10u << 16) | (10u << 8) | 10u));
    TEST_ASSERT(QcdxIrisPackMinMaxQpPure(60u) == ((51u << 16) | (51u << 8) | 51u));
    /* Verified live RC mode mapping (MFT 0=CBR->1, 1=PeakVBR->2, 2=VBR->3, 3=Quality/CQP->4) */
    TEST_ASSERT(QcdxIrisMapVedEncRcModePure(0u) == 3u);
    TEST_ASSERT(QcdxIrisMapVedEncRcModePure(1u) == 1u);
    TEST_ASSERT(QcdxIrisMapVedEncRcModePure(2u) == 0u);
    TEST_ASSERT(QcdxIrisMapVedEncRcModePure(3u) == 0u);
    TEST_ASSERT(QcdxIrisMapVedEncRcModePure(4u) == 3u);

    /* 7h. Dynamic 7-step DVFS & Adaptive Polling pure helpers */
    /* 1080p60 SDR (124.4 Mpx/s) -> 720 MHz, 0 BW boost */
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(1920ULL * 1080ULL * 60ULL, 1890u) == 720u);
    TEST_ASSERT(QcdxIrisComputeTargetBwBytesPure(720u) == 0ULL);
    /* 4K30 SDR (248.8 Mpx/s) -> 1014 MHz, 2.5 GB/s */
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(3840ULL * 2160ULL * 30ULL, 1890u) == 1014u);
    TEST_ASSERT(QcdxIrisComputeTargetBwBytesPure(1014u) == 2500000000ULL);
    /* 4K60 SDR (497.7 Mpx/s) -> 1332 MHz, 4.0 GB/s */
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(3840ULL * 2160ULL * 60ULL, 1890u) == 1332u);
    TEST_ASSERT(QcdxIrisComputeTargetBwBytesPure(1332u) == 4000000000ULL);
    /* 4K60 10-bit/AV1 (622.1 Mpx/s) -> 1600 MHz, 6.0 GB/s */
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure((3840ULL * 2160ULL * 60ULL * 125ULL) / 100ULL, 1890u) == 1600u);
    TEST_ASSERT(QcdxIrisComputeTargetBwBytesPure(1600u) == 6000000000ULL);
    /* 8K30 SDR (995.3 Mpx/s) -> 1710 MHz, 7.0 GB/s */
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(7680ULL * 4320ULL * 30ULL, 1890u) == 1710u);
    TEST_ASSERT(QcdxIrisComputeTargetBwBytesPure(1710u) == 7000000000ULL);
    /* 8K60 (1990.6 Mpx/s) -> 1890 MHz, 8.0 GB/s; respects maxPllMhz cap */
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(7680ULL * 4320ULL * 60ULL, 1890u) == 1890u);
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(7680ULL * 4320ULL * 60ULL, 1332u) == 1332u);
    TEST_ASSERT(QcdxIrisComputeTargetPllMhzPure(7680ULL * 4320ULL * 60ULL, 720u) == 720u);
    TEST_ASSERT(QcdxIrisComputeTargetBwBytesPure(1890u) == 8000000000ULL);
    /* Adaptive polling: 0 us busy-spin for <= 1600 MHz, 60 us only on first poll for >= 1710 MHz */
    uint32_t spinUs = 999u;
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(720u, 0u, &spinUs) == 500u && spinUs == 0u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(720u, 2u, &spinUs) == 1000u && spinUs == 0u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(720u, 5u, &spinUs) == 1500u && spinUs == 0u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(1332u, 0u, &spinUs) == 250u && spinUs == 0u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(1600u, 3u, &spinUs) == 800u && spinUs == 0u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(1890u, 0u, &spinUs) == 120u && spinUs == 60u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(1890u, 1u, &spinUs) == 250u && spinUs == 0u);
    TEST_ASSERT(QcdxIrisComputePollDelayUsPure(1890u, 4u, &spinUs) == 500u && spinUs == 0u);
    return 0;
}

int main(void) {
    if (TestAbiLayouts() != 0) return 1;
    if (TestRealKmdTopologyAndCaps() != 0) return 1;
    if (TestRealKmdVedEscapeSupport() != 0) return 1;
    if (TestRealCommandFramingRegressions() != 0) return 1;
    if (TestRealKmdDma32AndIntBufBounds() != 0) return 1;
    if (TestMultiCodecAndBsSynth() != 0) return 1;
    if (TestVcmAndAv1Synth() != 0) return 1;
    printf("qcdx_iris_vpu_test: ALL TESTS PASSED\n");
    return 0;
}
