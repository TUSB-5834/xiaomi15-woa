/*
 * Host unit tests for Adreno 830 multi-ring scheduling (RB0..RB3) and preemption protocol.
 * Build & run with:
 *   gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined -DQCDX_KM_8750 \
 *       tools/qcdx_preempt_test.c -o /tmp/qcdx_preempt_test && /tmp/qcdx_preempt_test
 */
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../sources/woa-oneplus-ace5-pro/src/qcom-gpu/preempt-protocol.h"
#include "../sources/woa-oneplus-ace5-pro/src/qcom-gpu/context-protocol.h"

static void test_struct_layouts(void) {
    assert(sizeof(GPU_PREEMPT_RECORD) == 64u);
    assert(offsetof(GPU_PREEMPT_RECORD, Magic) == 0x00u);
    assert(offsetof(GPU_PREEMPT_RECORD, Info) == 0x04u);
    assert(offsetof(GPU_PREEMPT_RECORD, Errno) == 0x08u);
    assert(offsetof(GPU_PREEMPT_RECORD, Data) == 0x0Cu);
    assert(offsetof(GPU_PREEMPT_RECORD, Cntl) == 0x10u);
    assert(offsetof(GPU_PREEMPT_RECORD, Rptr) == 0x14u);
    assert(offsetof(GPU_PREEMPT_RECORD, Wptr) == 0x18u);
    assert(offsetof(GPU_PREEMPT_RECORD, RptrAddr) == 0x20u);
    assert(offsetof(GPU_PREEMPT_RECORD, Rbase) == 0x28u);
    assert(offsetof(GPU_PREEMPT_RECORD, Counter) == 0x30u);
    assert(offsetof(GPU_PREEMPT_RECORD, BvRptrAddr) == 0x38u);

    assert(sizeof(GPU_SMMU_INFO) == 32u);
    assert(offsetof(GPU_SMMU_INFO, Magic) == 0x00u);
    assert(offsetof(GPU_SMMU_INFO, Ttbr0) == 0x08u);
    assert(offsetof(GPU_SMMU_INFO, Asid) == 0x10u);
    assert(offsetof(GPU_SMMU_INFO, ContextIdr) == 0x14u);
    assert(offsetof(GPU_SMMU_INFO, ContextBank) == 0x18u);

    assert(sizeof(GPU_PWRUP_REGLIST_HDR) == 16u);
    assert(offsetof(GPU_PWRUP_REGLIST_HDR, IfpcListLen) == 12u);
    assert(offsetof(GPU_PWRUP_REGLIST_HDR, PreemptionListLen) == 13u);
    assert(offsetof(GPU_PWRUP_REGLIST_HDR, DynamicListLen) == 14u);
    assert(GPU_PWRUP_REGLIST_VA + GPU_PWRUP_REGLIST_SIZE <= GPU_PREEMPT_RECORD_VA_BASE);
}

static void test_va_layout_and_memstore(void) {
    /* All privileged kernel buffers must stay strictly below 0x44000000 (mmu.c AP[1]=0 boundary) */
    uint64_t lastRingEnd = GPU_RING_VA_BASE + (GPU_MAX_RINGS - 1u) * GPU_RING_VA_STRIDE + GPU_RING_BYTES;
    uint64_t lastSmmuEnd = GPU_SMMU_INFO_VA_BASE + (GPU_MAX_RINGS - 1u) * GPU_SMMU_INFO_VA_STRIDE + GPU_SMMU_INFO_SIZE;
    uint64_t postEnd = GPU_PREEMPT_POSTAMBLE_VA + GPU_PREEMPT_POSTAMBLE_SIZE;
    uint64_t lastRecEnd = GPU_PREEMPT_RECORD_VA_BASE + (GPU_MAX_RINGS - 1u) * GPU_PREEMPT_RECORD_VA_STRIDE + GPU_PREEMPT_RECORD_ALLOC_SIZE;

    assert(lastRingEnd <= GPU_SMMU_INFO_VA_BASE);
    assert(lastSmmuEnd <= GPU_PREEMPT_POSTAMBLE_VA);
    assert(postEnd <= GPU_PREEMPT_RECORD_VA_BASE);
    assert(lastRecEnd < 0x44000000ULL);
    assert(GPU_PREEMPT_RECORD_ALLOC_SIZE < 15u * 1024u * 1024u); /* Fits under 32 KiB Windows MDL limit */

    /* Ring 0 legacy memstore compatibility + non-overlapping per-ring slots inside 4 KiB page */
    assert(GpuRingFenceOff(0u) == 0u);
    assert(GpuRingBvFenceOff(0u) == 8u);
    assert(GpuRingRptrOff(0u) == 64u);
    assert(GpuRingBvRptrOff(0u) == 68u);
    for (uint32_t r = 0u; r < GPU_MAX_RINGS; r++) {
        assert(GpuRingTtbr0Off(r) >= 0x800u);
        assert(GpuRingCtxIdrOff(r) + 4u <= 4096u);
        if (r > 0u) {
            assert(GpuRingFenceOff(r) >= 0x800u);
            assert(GpuRingBvRptrOff(r) < GpuRingTtbr0Off(r));
        }
    }
}

static void test_preempt_cntl_and_postamble(void) {
    /* Level 0: STOP | LEVEL(0) | SKIP_SAVE_RESTORE (no USES_GMEM) */
    assert(GpuBuildPreemptCntl(0u, 1, 1) == (GPU_CTX_SW_CNTL_STOP | GPU_CTX_SW_CNTL_SKIP_SAVE_RESTORE));
    /* Level 1: STOP | LEVEL(1) | USES_GMEM | SKIP_SAVE_RESTORE */
    assert(GpuBuildPreemptCntl(1u, 1, 1) == (0x1u | (1u << 6) | (1u << 8) | (1u << 9)));
    /* Level 2: STOP | LEVEL(2) | USES_GMEM | SKIP_SAVE_RESTORE */
    assert(GpuBuildPreemptCntl(2u, 1, 1) == (0x1u | (2u << 6) | (1u << 8) | (1u << 9)));
    /* Out-of-range clamps to 2 */
    assert(GpuBuildPreemptCntl(99u, 1, 1) == GpuBuildPreemptCntl(2u, 1, 1));
    /* Non-skip-save-restore true Gen8 L1 (0x141) / L2 (0x181) / L0 (0x001) */
    assert(GpuBuildPreemptCntl(0u, 1, 0) == 0x0001u);
    assert(GpuBuildPreemptCntl(1u, 1, 0) == 0x0141u);
    assert(GpuBuildPreemptCntl(2u, 1, 0) == 0x0181u);

    /* Gen8 CP_SET_MARKER constants (adreno_pm4.xml + qcdxkm8480.sys 181.0) */
    assert(GPU_MARKER_IB1LIST_START == 0x00Du);
    assert(GPU_MARKER_IB1LIST_END == 0x00Eu);
    assert(GPU_MARKER_RM8_PGMEM_OFF == 0x024u);
    assert(GPU_MARKER_IFPC_ENABLE == 0x100u);
    assert(GPU_MARKER_IFPC_DISABLE == 0x101u);

    /* PreemptLevel 0/1/2/3 per-ring effective level selection */
    for (GPU_U32 r = 0u; r < GPU_MAX_RINGS; r++) {
        assert(GpuSelectPreemptLevelPure(0u, r) == 0u);
        assert(GpuSelectPreemptLevelPure(1u, r) == 1u);
        assert(GpuSelectPreemptLevelPure(2u, r) == 2u);
        assert(GpuSelectPreemptLevelPure(3u, r) == (r == 3u ? 1u : 0u));
        assert(GpuSelectPreemptLevelPure(99u, r) == 0u);
    }

    /* EnableIb1ListMarker 0/1/2 x PreemptLevel 0/1/2/3 x ring 0..3 */
    for (GPU_U32 r = 0u; r < GPU_MAX_RINGS; r++) {
        assert(GpuUseIb1ListMarkerPure(0u, 1u, r) == 0);
        assert(GpuUseIb1ListMarkerPure(1u, 0u, r) == 0);
        assert(GpuUseIb1ListMarkerPure(1u, 1u, r) == 1);
        assert(GpuUseIb1ListMarkerPure(1u, 2u, r) == 1);
        assert(GpuUseIb1ListMarkerPure(1u, 3u, r) == (r == 3u ? 1 : 0));
        assert(GpuUseIb1ListMarkerPure(2u, 1u, r) == (r == 3u ? 1 : 0));
        assert(GpuUseIb1ListMarkerPure(2u, 2u, r) == (r == 3u ? 1 : 0));
    }

    GPU_U32 buf[16];
    memset(buf, 0, sizeof(buf));
    GPU_U32 n = GpuBuildPreemptPostamble(buf, 16u, 1);
    assert(n == GPU_PREEMPT_POSTAMBLE_DWORDS);
    assert(buf[0] == GpuPreemptPkt7(0x21u, 3u));
    assert(buf[1] == 0x0449u);
    assert(buf[4] == GpuPreemptPkt7(0x3Cu, 6u));
    assert(buf[6] == 0x019Fu);

    n = GpuBuildPreemptPostamble(buf, 16u, 0);
    assert(n == GPU_PREEMPT_POSTAMBLE_DWORDS);
    assert(buf[0] == GpuPreemptPkt7(0x10u, GPU_PREEMPT_POSTAMBLE_DWORDS - 1u));
}

static void test_ring_selection_and_priority_mapping(void) {
    /* Single-ring fallback & legacy non-HwQueue always route to RB0 */
    assert(QcdxSelectHardwareRingPure(1u, 1, 0u, -1, 4u) == 0u);
    assert(QcdxSelectHardwareRingPure(4u, 0, 1u, 0, 0u) == 0u);
    assert(QcdxSelectHardwareRingPure(4u, 0, 0u, -1, 4u) == 0u);

    /* Multi-ring HwQueue mapping */
    assert(QcdxSelectHardwareRingPure(4u, 1, 3u, 0, 0u) == 0u);   /* REALTIME -> RB0 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 2u, 1, 0u) == 0u);   /* FOCUS + High -> RB0 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 2u, 0, 0u) == 1u);   /* FOCUS 3D -> RB1 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 2u, 0, 4u) == 3u);   /* FOCUS Compute -> RB3 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 2u, -1, 0u) == 2u);  /* FOCUS Low 3D -> RB2 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 1u, 1, 0u) == 1u);   /* NORMAL + High -> RB1 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 1u, 0, 0u) == 2u);   /* NORMAL 3D -> RB2 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 1u, 0, 4u) == 3u);   /* NORMAL Compute -> RB3 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 1u, -1, 0u) == 3u);  /* NORMAL + Low -> RB3 */
    assert(QcdxSelectHardwareRingPure(4u, 1, 0u, 0, 0u) == 3u);   /* IDLE -> RB3 */

    /* Next-ring arbitration */
    GPU_U64 memFence[4] = { 5, 2, 10, 7 };
    GPU_U64 submitted[4] = { 5, 2, 10, 7 };
    GPU_U32 rptr[4] = { 100, 200, 300, 400 };
    GPU_U32 wptr[4] = { 100, 200, 300, 400 };
    assert(GpuSelectNextRingPure(4u, 0u, memFence, submitted, rptr, wptr) == 4u); /* all idle */

    /* RB3 has work while cur=RB0 -> pick RB3 */
    submitted[3] = 8; wptr[3] = 420;
    assert(GpuSelectNextRingPure(4u, 0u, memFence, submitted, rptr, wptr) == 3u);

    /* RB1 arrives while cur=RB3 -> preempt to RB1 */
    submitted[1] = 3; wptr[1] = 240;
    assert(GpuSelectNextRingPure(4u, 3u, memFence, submitted, rptr, wptr) == 1u);

    /* RB3 was preempted mid-IB1 (rptr == wptr, but memFence < submitted); RB1 finishes -> resume RB3! */
    memFence[1] = 3; rptr[1] = 236; /* RB1 fence done, trailing YIELD still 4 dwords from wptr */
    rptr[3] = wptr[3];              /* RB3 CP already prefetched up to wptr before preemption! */
    assert(GpuSelectNextRingPure(4u, 1u, memFence, submitted, rptr, wptr) == 3u);
}

static void test_pagetable_preamble_ttbr_store(void) {
    GPU_U32 words[GPU_PAGETABLE_PREAMBLE_MAX_WORDS];
    memset(words, 0, sizeof(words));
    GPU_U64 root = 0x123456000ULL;
    GPU_U64 storeVa = 0x40000860ULL;
    unsigned n = GpuBuildPageTablePreambleFull(words, GPU_PAGETABLE_PREAMBLE_MAX_WORDS,
                                               0x40000840ULL, 7u, root, 1, storeVa, 0xCAFEu);
    assert(n > 0u && n <= GPU_PAGETABLE_PREAMBLE_MAX_WORDS);
    /* Verify CP_SMMU_TABLE_UPDATE (0x53) is immediately followed by CP_MEM_WRITE (0x3D) storing root + ctxIdr */
    int found = 0;
    for (unsigned i = 0; i + 10u < n; i++) {
        if (words[i] == GpuContextPacket(0x53u, 4u)) {
            assert(words[i + 5u] == GpuContextPacket(0x3Du, 5u));
            assert(words[i + 6u] == (GPU_U32)storeVa);
            assert(words[i + 7u] == (GPU_U32)(storeVa >> 32));
            assert(words[i + 8u] == (GPU_U32)root);
            assert(words[i + 9u] == (GPU_U32)(root >> 32));
            assert(words[i + 10u] == 0xCAFEu);
            found = 1;
            break;
        }
    }
    assert(found == 1);
}

int main(void) {
    test_struct_layouts();
    test_va_layout_and_memstore();
    test_preempt_cntl_and_postamble();
    test_ring_selection_and_priority_mapping();
    test_pagetable_preamble_ttbr_store();
    printf("qcdx_preempt_test: ALL PASS\n");
    return 0;
}
