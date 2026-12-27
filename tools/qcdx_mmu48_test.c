/*
 * Host unit tests for Adreno 830 39-bit (3-level) & 48-bit (4-level) SMMUv2 page tables
 * and CB0_TCR selection (Coherent HTW + LLCC + T0SZ=16/25).
 * Build & run with:
 *   clang-18 -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined \
 *       tools/qcdx_mmu48_test.c -o /tmp/qcdx_mmu48_test && /tmp/qcdx_mmu48_test
 */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t ULONG;
typedef uint64_t ULONGLONG;
typedef ULONGLONG *PULONGLONG;
typedef unsigned char *PUCHAR;
typedef int BOOLEAN;
#define TRUE 1
#define FALSE 0
#define __forceinline inline

typedef struct {
    PUCHAR Cpu;
    ULONGLONG Physical;
    ULONG Size;
} GPU_BO;

typedef struct {
    GPU_BO Tables;
    ULONG Used;
} GPU_VM;

#include "../sources/woa-oneplus-ace5-pro/src/qcom-gpu/mmu-table.h"

static void test_tcr_selection(void) {
    ULONG coh = 99u;
    /* 39-bit (T0SZ=25 = 0x19) */
    assert(GpuSelectTcrPure(0u, 0x4C017E18u, 0u, 0u, &coh) == 0x00803019u && coh == 0u);
    assert(GpuSelectTcrPure(1u, 0x4C017E18u, 0u, 0u, &coh) == 0x00803419u && coh == 0u);
    assert(GpuSelectTcrPure(1u, 0x4C017E18u, 1u, 0u, &coh) == 0x00803519u && coh == 1u);
    assert(GpuSelectTcrPure(1u, 0x4C017E18u, 2u, 0u, &coh) == 0x00802519u && coh == 2u);
    /* CTTW=0 forces non-coherent even if EnableCoherentHtw=1 */
    assert(GpuSelectTcrPure(1u, 0x4C013E18u, 1u, 0u, &coh) == 0x00803419u && coh == 0u);

    /* 48-bit (T0SZ=16 = 0x10) */
    assert(GpuSelectTcrPure(0u, 0x4C017E18u, 0u, 1u, &coh) == 0x00803010u && coh == 0u);
    assert(GpuSelectTcrPure(1u, 0x4C017E18u, 0u, 1u, &coh) == 0x00803410u && coh == 0u);
    assert(GpuSelectTcrPure(1u, 0x4C017E18u, 1u, 1u, &coh) == 0x00803510u && coh == 1u);
    assert(GpuSelectTcrPure(1u, 0x4C017E18u, 2u, 1u, &coh) == 0x00802510u && coh == 2u);
    assert(GpuSelectTcrPure(1u, 0x4C013E18u, 1u, 1u, &coh) == 0x00803410u && coh == 0u);
}

static void test_3level_vs_4level_walk(void) {
    const ULONG poolBytes = 64u * 4096u;
    PUCHAR buf39 = (PUCHAR)calloc(1, poolBytes);
    PUCHAR buf48 = (PUCHAR)calloc(1, poolBytes);
    assert(buf39 && buf48);

    GPU_VM vm39 = { { buf39, 0x100000000ULL, poolBytes }, 1u };
    GPU_VM vm48 = { { buf48, 0x200000000ULL, poolBytes }, 1u };

    /* Map kernel ring VA 0x40040000 in 39-bit mode (L1[1] -> L2[0] -> L3[0x40]) */
    PULONGLONG pte39 = EntryEx(&vm39, 0x40040000ULL, TRUE, FALSE);
    assert(pte39 != NULL);
    *pte39 = 0x80000000ULL | 0xE03ULL;
    assert(vm39.Used == 3u); /* root(L1) + L2 + L3 */
    assert((((PULONGLONG)buf39)[0]) == 0ULL);
    assert((((PULONGLONG)buf39)[1] & 3ULL) == 3ULL);
    assert(EntryEx(&vm39, 0x40040000ULL, FALSE, FALSE) == pte39);

    /* Map kernel ring VA 0x40040000 in 48-bit mode (L0[0] -> L1[1] -> L2[0] -> L3[0x40]) */
    PULONGLONG pte48 = EntryEx(&vm48, 0x40040000ULL, TRUE, TRUE);
    assert(pte48 != NULL);
    *pte48 = 0x80000000ULL | 0xE03ULL;
    assert(vm48.Used == 4u); /* root(L0) + L1 + L2 + L3 */
    ULONGLONG l0e = ((PULONGLONG)buf48)[0];
    assert((l0e & 3ULL) == 3ULL);
    ULONGLONG l1Off = (l0e & 0xFFFFFFFFF000ULL) - vm48.Tables.Physical;
    assert(l1Off == 4096ULL);
    PULONGLONG l1 = (PULONGLONG)(buf48 + l1Off);
    assert(l1[0] == 0ULL);
    assert((l1[1] & 3ULL) == 3ULL);
    assert(EntryEx(&vm48, 0x40040000ULL, FALSE, TRUE) == pte48);

    /* Map high 48-bit VAs above 512 GiB (L0[256] and L0[511]) */
    ULONGLONG hiVa1 = 0x0000800000001000ULL; /* 128 TiB + 4 KiB */
    ULONGLONG hiVa2 = 0x0000FFFF00002000ULL; /* near 256 TiB */
    PULONGLONG pHi1 = EntryEx(&vm48, hiVa1, TRUE, TRUE);
    PULONGLONG pHi2 = EntryEx(&vm48, hiVa2, TRUE, TRUE);
    assert(pHi1 != NULL && pHi2 != NULL && pHi1 != pHi2);
    *pHi1 = 0x90001000ULL | 0xE47ULL;
    *pHi2 = 0x90002000ULL | 0xE47ULL;
    assert((((PULONGLONG)buf48)[256] & 3ULL) == 3ULL);
    assert((((PULONGLONG)buf48)[511] & 3ULL) == 3ULL);
    assert(*EntryEx(&vm48, hiVa1, FALSE, TRUE) == (0x90001000ULL | 0xE47ULL));
    assert(*EntryEx(&vm48, hiVa2, FALSE, TRUE) == (0x90002000ULL | 0xE47ULL));
    /* Kernel L0[0] -> L1[1] untouched */
    assert(*EntryEx(&vm48, 0x40040000ULL, FALSE, TRUE) == (0x80000000ULL | 0xE03ULL));

    free(buf39);
    free(buf48);
}

int main(void) {
    test_tcr_selection();
    test_3level_vs_4level_walk();
    printf("qcdx_mmu48_test: ALL PASS\n");
    return 0;
}
