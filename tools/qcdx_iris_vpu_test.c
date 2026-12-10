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
    ved_cmd_hdr_t *sub = (ved_cmd_hdr_t *)(batchCmd + 0x44u);
    sub->major = QCT_VED_API_MAJOR;
    sub->minor = QCT_VED_API_MINOR;
    sub->cmdId = VED_CMD_START_SESSION;
    sub->cmdSize = sizeof(ved_cmd_hdr_t);
    sub->sessionHandle = 1u;

    uint32_t outNum = 0u, outFirst = 0u, outEnd = 0u;
    TEST_ASSERT(QcdxIrisParseBatchHeaderPure(batchCmd, sizeof(batchCmd), &outNum, &outFirst, &outEnd) == 1);
    TEST_ASSERT(outNum == 1u && outFirst == 0x44u && outEnd == 0x44u + sizeof(ved_cmd_hdr_t));
    const ved_cmd_hdr_t *subAtOff = (const ved_cmd_hdr_t *)(batchCmd + outFirst);
    TEST_ASSERT(subAtOff->major == QCT_VED_API_MAJOR && subAtOff->cmdId == VED_CMD_START_SESSION);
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
    TEST_ASSERT(count == 4u && types[3] == IRIS_HFI_BUF_PERSIST_1 && sizes[3] == 0x100000u);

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
    TEST_ASSERT(count == 3u && sizes[0] >= 0x180000u);
    return 0;
}

int main(void) {
    if (TestAbiLayouts() != 0) return 1;
    if (TestRealKmdTopologyAndCaps() != 0) return 1;
    if (TestRealKmdVedEscapeSupport() != 0) return 1;
    if (TestRealCommandFramingRegressions() != 0) return 1;
    if (TestRealKmdDma32AndIntBufBounds() != 0) return 1;
    printf("qcdx_iris_vpu_test: ALL TESTS PASSED\n");
    return 0;
}
