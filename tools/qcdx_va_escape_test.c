/*
 * Host ASan/UBSan unit test for qcdxkm8750.sys 32.0.8750.227:
 *  - QcdxCopyPteRangePure() (overlap forward/backward, PTE_CONT bit 52 stripping,
 *    partial 16-slot PTE_CONT Break-Before-Make detection + sibling clearing, bounds rejection)
 *  - QcdxComputePresentDurationPure() (LTPO refresh rates, exact hits, bracket bounds, extremes)
 *  - Escape ABI struct sizes & offsets (0x0000000C PRESENTINFO2, 0x20000002 CHECKPRESENTDURATION)
 */

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "qcdx_abi.h"

#define PTE_VALID_4K(pfn)  (((uint64_t)(pfn) << 12) | 0x647ULL)
#define PTE_CONT_BIT       0x0010000000000000ULL

static void test_abi_layouts(void) {
    assert(sizeof(qct_escape_present_info2_t) == 1252u);
    assert(offsetof(qct_escape_present_info2_t, inStructSize) == 0x40u);
    assert(offsetof(qct_escape_present_info2_t, vidPnSourceId) == 0x44u);
    assert(offsetof(qct_escape_present_info2_t, numLayers) == 0x48u);

    assert(sizeof(qct_escape_display_check_present_duration_t) == 160u);
    assert(offsetof(qct_escape_display_check_present_duration_t, inStructSize) == 0x88u);
    assert(offsetof(qct_escape_display_check_present_duration_t, vidPnSourceId) == 0x8Cu);
    assert(offsetof(qct_escape_display_check_present_duration_t, desiredDuration100ns) == 0x90u);
    assert(offsetof(qct_escape_display_check_present_duration_t, outStructSize) == 0x94u);
    assert(offsetof(qct_escape_display_check_present_duration_t, closestSmaller100ns) == 0x98u);
    assert(offsetof(qct_escape_display_check_present_duration_t, closestLarger100ns) == 0x9Cu);
}

static void test_present_duration(void) {
    const uint32_t ltpo[] = { 120u, 90u, 60u, 40u, 30u, 24u, 10u };
    uint32_t sm = 0, lg = 0;

    /* Exact match: 60 Hz -> 166666 (100ns) */
    QcdxComputePresentDurationPure(ltpo, 7u, 10000000u / 60u, &sm, &lg);
    assert(sm == 166666u && lg == 166666u);

    /* Exact match: 24 Hz -> 416666 */
    QcdxComputePresentDurationPure(ltpo, 7u, 10000000u / 24u, &sm, &lg);
    assert(sm == 416666u && lg == 416666u);

    /* Exact match: 120 Hz -> 83333 */
    QcdxComputePresentDurationPure(ltpo, 7u, 10000000u / 120u, &sm, &lg);
    assert(sm == 83333u && lg == 83333u);

    /* Between 60 Hz (166666) and 40 Hz (250000): desired = 50 Hz (200000) */
    QcdxComputePresentDurationPure(ltpo, 7u, 200000u, &sm, &lg);
    assert(sm == 166666u && lg == 250000u);

    /* Faster than 120 Hz (e.g. 240 Hz -> 41666): no smaller, larger = 120 Hz (83333) */
    QcdxComputePresentDurationPure(ltpo, 7u, 41666u, &sm, &lg);
    assert(sm == 0u && lg == 83333u);

    /* Slower than 10 Hz (e.g. 5 Hz -> 2000000): smaller = 10 Hz (1000000), no larger */
    QcdxComputePresentDurationPure(ltpo, 7u, 2000000u, &sm, &lg);
    assert(sm == 1000000u && lg == 0u);

    /* Single rate (external DP 60 Hz) + zero entries resilience */
    const uint32_t dp60[] = { 0u, 60u, 0u };
    QcdxComputePresentDurationPure(dp60, 3u, 200000u, &sm, &lg);
    assert(sm == 166666u && lg == 0u);
    QcdxComputePresentDurationPure(dp60, 3u, 100000u, &sm, &lg);
    assert(sm == 0u && lg == 166666u);

    /* Empty list */
    QcdxComputePresentDurationPure(NULL, 0u, 166666u, &sm, &lg);
    assert(sm == 0u && lg == 0u);
}

static void test_copy_pte_range(void) {
    uint64_t src[512];
    uint64_t dst[512];
    memset(src, 0, sizeof(src));
    memset(dst, 0, sizeof(dst));

    int replaced = -1, broke = -1;

    /* Bounds & null validation */
    assert(QcdxCopyPteRangePure(NULL, 0, dst, 0, 1, 0, &replaced, &broke) == 0);
    assert(QcdxCopyPteRangePure(src, 0, NULL, 0, 1, 0, &replaced, &broke) == 0);
    assert(QcdxCopyPteRangePure(src, 0, dst, 0, 0, 0, &replaced, &broke) == 0);
    assert(QcdxCopyPteRangePure(src, 512, dst, 0, 1, 0, &replaced, &broke) == 0);
    assert(QcdxCopyPteRangePure(src, 500, dst, 0, 13, 0, &replaced, &broke) == 0);
    assert(QcdxCopyPteRangePure(src, 0, dst, 500, 13, 0, &replaced, &broke) == 0);

    /* Copy into empty slots: replaced=0, broke=0, PTE_CONT bit 52 stripped on copy */
    for (uint32_t i = 0; i < 16u; i++) {
        src[16u + i] = PTE_VALID_4K(0x1000u + i) | PTE_CONT_BIT;
    }
    assert(QcdxCopyPteRangePure(src, 16u, dst, 32u, 16u, 0, &replaced, &broke) == 1);
    assert(replaced == 0 && broke == 0);
    assert(QcdxCopyPteRangePure(src, 16u, dst, 32u, 16u, 1, &replaced, &broke) == 1);
    for (uint32_t i = 0; i < 16u; i++) {
        assert(dst[32u + i] == PTE_VALID_4K(0x1000u + i));
        assert((dst[32u + i] & PTE_CONT_BIT) == 0ULL);
    }

    /* Partial overwrite of an active 16-slot PTE_CONT group: replaced=1, broke=1, siblings cleared */
    for (uint32_t i = 0; i < 16u; i++) {
        dst[64u + i] = PTE_VALID_4K(0x2000u + i) | PTE_CONT_BIT;
    }
    assert(QcdxCopyPteRangePure(src, 16u, dst, 68u, 4u, 0, &replaced, &broke) == 1);
    assert(replaced == 1 && broke == 1);
    /* Dry-run must NOT mutate dst */
    assert((dst[64u] & PTE_CONT_BIT) == PTE_CONT_BIT);
    assert(dst[68u] == (PTE_VALID_4K(0x2004u) | PTE_CONT_BIT));

    /* Commit must clear PTE_CONT on all siblings [64..67] and [72..79], and copy [68..71] */
    assert(QcdxCopyPteRangePure(src, 16u, dst, 68u, 4u, 1, &replaced, &broke) == 1);
    for (uint32_t i = 0; i < 16u; i++) {
        assert((dst[64u + i] & PTE_CONT_BIT) == 0ULL);
        if (i >= 4u && i < 8u) {
            assert(dst[64u + i] == PTE_VALID_4K(0x1000u + (i - 4u)));
        } else {
            assert(dst[64u + i] == PTE_VALID_4K(0x2000u + i));
        }
    }

    /* Full 16-slot aligned overwrite of an active PTE_CONT group: replaced=1, broke=0 */
    for (uint32_t i = 0; i < 16u; i++) {
        dst[96u + i] = PTE_VALID_4K(0x3000u + i) | PTE_CONT_BIT;
    }
    assert(QcdxCopyPteRangePure(src, 16u, dst, 96u, 16u, 0, &replaced, &broke) == 1);
    assert(replaced == 1 && broke == 0);

    /* Same-table overlapping forward copy (dstStart > srcStart) */
    uint64_t tbl[512];
    memset(tbl, 0, sizeof(tbl));
    for (uint32_t i = 0; i < 10u; i++) {
        tbl[10u + i] = PTE_VALID_4K(0x4000u + i);
    }
    assert(QcdxCopyPteRangePure(tbl, 10u, tbl, 14u, 10u, 1, &replaced, &broke) == 1);
    assert(replaced == 1 && broke == 0);
    for (uint32_t i = 0; i < 10u; i++) {
        assert(tbl[14u + i] == PTE_VALID_4K(0x4000u + i));
    }

    /* Same-table overlapping backward copy (dstStart < srcStart) */
    memset(tbl, 0, sizeof(tbl));
    for (uint32_t i = 0; i < 10u; i++) {
        tbl[20u + i] = PTE_VALID_4K(0x5000u + i);
    }
    assert(QcdxCopyPteRangePure(tbl, 20u, tbl, 16u, 10u, 1, &replaced, &broke) == 1);
    assert(replaced == 1 && broke == 0);
    for (uint32_t i = 0; i < 10u; i++) {
        assert(tbl[16u + i] == PTE_VALID_4K(0x5000u + i));
    }
}

int main(void) {
    test_abi_layouts();
    test_present_duration();
    test_copy_pte_range();
    printf("PASS: qcdx_va_escape_test (ABI layouts + PresentDuration + CopyPteRange)\n");
    return 0;
}
