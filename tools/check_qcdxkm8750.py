#!/usr/bin/env python3
"""Regression & Gate 1 verification checks for qcdx_abi.h and qcdxkm8750."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SUBMODULE = ROOT / "sources/woa-oneplus-ace5-pro"
WDDM_DIR = SUBMODULE / "src/qcom-gpu/wddm"
SPEC_DOC = ROOT / "docs/QCOM_ADRENO_KMD_UMD_ABI.md"
KIT_VER = "10.0.26100.0"

DEFAULT_KIT = Path("/mnt/d/Windows Kits/10")
DEFAULT_SDK_FALLBACKS = (
    ROOT / "environment/windows-driver-kit/sdk",
    Path("/home/night/AI/Codex/WOA/xiaomi15-woa/environment/windows-driver-kit/sdk"),
)

DADA_ADRENO_PROTECTED = (
    "src/qcom-gpu/wddm/miniport.c",
    "src/qcom-gpu/wddm/adapter-info.c",
    "src/qcom-gpu/wddm/memory.c",
    "src/qcom-gpu/wddm/scheduler.c",
    "src/qcom-gpu/wddm/bridge.c",
    "src/qcom-gpu/wddm/present.c",
    "src/qcom-gpu/wddm/shared-memory.c",
    "src/qcom-gpu/wddm/abi.h",
    "src/qcom-gpu/wddm/adapter.h",
    "src/dada-accelerators/dada_adreno.inf",
)

C17_REGRESSION_SRC = r"""
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "qcdx_abi.h"

static uint32_t compute_alloc_crc(const uint8_t *raw, uint32_t total_size) {
    assert(total_size >= sizeof(qct_allocation_info_t));
    assert((total_size & 3u) == 0u);
    uint8_t *copy = (uint8_t *)malloc(total_size);
    assert(copy != NULL);
    memcpy(copy, raw, total_size);
    memset(copy + QCT_ALLOC_CRC_ZERO_OFF_0, 0, QCT_ALLOC_CRC_ZERO_SIZE_0);
    memset(copy + QCT_ALLOC_CRC_ZERO_OFF_1, 0, QCT_ALLOC_CRC_ZERO_SIZE_1);
    memset(copy + QCT_ALLOC_CRC_ZERO_OFF_2, 0, QCT_ALLOC_CRC_ZERO_SIZE_2);
    memset(copy + QCT_ALLOC_CRC_ZERO_OFF_3, 0, QCT_ALLOC_CRC_ZERO_SIZE_3);

    uint32_t crc = QCT_ALLOC_CRC_SEED;
    for (uint32_t off = 0; off < total_size; off += 4u) {
        uint32_t w = 0;
        memcpy(&w, copy + off, sizeof(w));
        crc = (QCT_ALLOC_CRC_POLY * (crc >> 31)) ^ (crc << 1) ^ w;
    }
    free(copy);
    return crc;
}

static void test_multi_subresource_alloc(uint32_t num_subres) {
    uint32_t total_size = QCT_ALLOC_HEADER_SIZE + num_subres * QCT_ALLOC_SUBRESOURCE_SIZE;
    if (num_subres == 2u) {
        assert(total_size == 380u);
    } else if (num_subres == 64u) {
        assert(total_size == 5092u);
        assert(total_size > 4096u);
    }

    uint8_t *buf = (uint8_t *)calloc(1u, total_size);
    assert(buf != NULL);

    qct_allocation_info_t *info = (qct_allocation_info_t *)buf;
    info->size = QCT_ALLOC_MIN_SIZE; /* Always 304 even when numSubresources > 1 */
    info->allocationSize = 0x100000ULL;
    info->alignment = 4096u;
    info->numSubresources = num_subres;
    info->apiCacheMode = 3u;
    info->allocMetadata = 0x1122334455667788ULL;
    info->cpuMemFlags = QCT_CPUMEM_FLAG_GPUVA_RESIDENT;

    qct_subresource_info_t *subs = (qct_subresource_info_t *)(buf + QCT_ALLOC_HEADER_SIZE);
    for (uint32_t i = 0; i < num_subres; i++) {
        subs[i].width = 128u + i;
        subs[i].height = 64u + i;
        subs[i].depth = 1u;
        subs[i].pitchBytes = 512u;
        subs[i].offsetBytes = i * 4096u;
    }

    uint32_t crc = compute_alloc_crc(buf, total_size);
    info->crc32 = crc;
    assert(info->size == 304u);
    assert(compute_alloc_crc(buf, total_size) == crc);

    /* Mutating transient CRC-zeroed ranges must preserve the CRC */
    info->reserved_020 = 0xDEADBEEFCAFEBABEULL;
    info->sharedPrivateHandle = 0x123456789ABCDEF0ULL;
    info->totalMultiChunkSize = 0x80000000ULL;
    memset(info->reserved_0b8, 0xAA, sizeof(info->reserved_0b8));
    info->crcTransient_0d8 = 0xFEEDFACE12345678ULL;
    assert(compute_alloc_crc(buf, total_size) == crc);

    /* Mutating allocMetadata (+0xC8) or the last subresource must alter the CRC */
    info->allocMetadata ^= 1ULL;
    assert(compute_alloc_crc(buf, total_size) != crc);
    info->allocMetadata ^= 1ULL;
    assert(compute_alloc_crc(buf, total_size) == crc);

    subs[num_subres - 1u].offsetBytes += 4u;
    assert(compute_alloc_crc(buf, total_size) != crc);

    free(buf);
}

int main(void) {
    /* 1. Wire magic & TLV block IDs */
    assert(QCT_PRIVDATA_MAGIC == 0xCCAABBEEu);
    assert(QCT_PRIVDATA_HEADER_SIZE == 52u);
    assert(QCT_PRIVDATA_BLOCK_END == 0xFADCAB00u);
    assert(QCT_PRIVDATA_BLOCK_METADATA == 0xFADCAB01u);
    assert(QCT_PRIVDATA_BLOCK_HWL == 0xFADCAB02u);
    assert(sizeof(qct_privdata_header_t) == 52u);
    assert(sizeof(qct_privdata_block_header_t) == 8u);
    assert(sizeof(qct_privdata_metadata_block_t) == 52u);

    /* 2. UMDRIVERPRIVATE gpuVaMode (+0x3C0), aperture info (+0x3B0), rev_id, PnP vendor ID */
    assert(QCT_UMDRIVERPRIVATE_SIZE == 0x730u);
    assert(offsetof(qct_umdriverprivate_t, gpuVaApertureInfoLo) == 0x3B0u);
    assert(offsetof(qct_umdriverprivate_t, gpuVaApertureInfoHi) == 0x3B4u);
    assert(offsetof(qct_umdriverprivate_t, gpuVaRangeSize) == 0x3B8u);
    assert(offsetof(qct_umdriverprivate_t, gpuVaMode) == 0x3C0u);
    assert(QCT_GPUVA_MODE_39BIT_DEFAULT == 0u);
    assert(QCT_GPUVA_MODE_SKIP_RESERVE == 2u);
    assert(QCT_GPUVA_MODE_47BIT == 47u);
    assert(QCT_GPUVA_MODE_48BIT == 48u);
    assert(QCT_REVID_ADRENO_830_R1 == 0xD5000014u);
    assert(QCT_GSL_CHIP_ID_ADRENO_830 == 0x44050001u);
    assert(QCT_PNP_VENDOR_ID_QCOM == 0x4D4F4351u);

    qct_umdriverprivate_t umd;
    memset(&umd, 0, sizeof(umd));
    umd.size = QCT_UMDRIVERPRIVATE_SIZE;
    umd.abiMajor = QCT_ABI_MAJOR;
    umd.abiMinor = QCT_ABI_MINOR;
    umd.engines[0].chipFamily = QCT_CHIP_FAMILY_A8X;
    umd.engines[0].chipId = QCT_CHIP_ID_ADRENO_830;
    umd.engines[0].chipRevId = QCT_REVID_ADRENO_830_R1;
    umd.gpuVaMode = QCT_GPUVA_MODE_39BIT_DEFAULT;
    assert(umd.gpuVaMode == 0u);

    /* 3. QCTALLOCATIONINFO multi-subresource + CRC32 zeroed ranges */
    assert(QCT_ALLOC_CRC_ZERO_OFF_0 == 0x004u && QCT_ALLOC_CRC_ZERO_SIZE_0 == 4u);
    assert(QCT_ALLOC_CRC_ZERO_OFF_1 == 0x020u && QCT_ALLOC_CRC_ZERO_SIZE_1 == 24u);
    assert(QCT_ALLOC_CRC_ZERO_OFF_2 == 0x0B8u && QCT_ALLOC_CRC_ZERO_SIZE_2 == 16u);
    assert(QCT_ALLOC_CRC_ZERO_OFF_3 == 0x0D8u && QCT_ALLOC_CRC_ZERO_SIZE_3 == 8u);
    test_multi_subresource_alloc(2u);
    test_multi_subresource_alloc(64u);

    /* 4. IB1 packed offset on container flags */
    assert(QCT_IB1_CHAIN_FLAG_PACKED_OFFSET == (1u << 2));
    qct_a8x_ib1_chaining_block_t chain;
    memset(&chain, 0, sizeof(chain));
    chain.hdr.blockId = QCT_A8X_BLOCK_IB1_CHAINING;
    chain.hdr.blockSize = sizeof(chain);
    chain.flags = QCT_IB1_CHAIN_FLAG_PACKED_OFFSET;
    chain.numCmdBuffers = 1u;
    chain.entries[0].numDwordsOrPacked = QCT_IB1_PACK_OFFSET_DWORDS(0x123u, 0x45678u);
    assert((chain.flags & QCT_IB1_CHAIN_FLAG_PACKED_OFFSET) != 0u);
    assert((chain.entries[0].numDwordsOrPacked >> 20) == 0x123u);
    assert((chain.entries[0].numDwordsOrPacked & 0xFFFFFu) == 0x45678u);
    assert(QCT_IB1_PACK_OFFSET_DWORDS(0xFFFu, 0xFFFFFu) == 0xFFFFFFFFu);

    /* 5. Escape 0x1000000B..0x10000010 structs */
    assert(QCT_ESCAPE_READ_CALIBRATED_TIMESTAMPS == 0x1000000Bu);
    assert(QCT_ESCAPE_GET_GPU_STATIC_INFO == 0x1000000Cu);
    assert(QCT_ESCAPE_GET_GPU_FREQUENCY == 0x1000000Du);
    assert(QCT_ESCAPE_GET_GPU_FREQUENCY_INFO == 0x1000000Eu);
    assert(QCT_ESCAPE_GET_GPU_POWER_INFO == 0x1000000Fu);
    assert(QCT_ESCAPE_GET_GPU_STATIC_INFO_V2 == 0x10000010u);

    assert(sizeof(qct_escape_read_calibrated_timestamps_t) == 224u);
    assert(offsetof(qct_escape_read_calibrated_timestamps_t, gpuAlwaysOnTimestamp) == 0x88u);
    assert(offsetof(qct_escape_read_calibrated_timestamps_t, cpuQpc) == 0x90u);
    assert(offsetof(qct_escape_read_calibrated_timestamps_t, qpcDelta) == 0x98u);

    assert(sizeof(qct_escape_gpu_static_info_t) == 104u);
    assert(sizeof(qct_escape_gpu_frequency_t) == 112u);
    assert(sizeof(qct_escape_gpu_frequency_info_t) == 104u);
    assert(sizeof(qct_gpu_power_state_entry_t) == 16u);
    assert(sizeof(qct_escape_gpu_power_info_t) == 160u);
    assert(sizeof(qct_escape_gpu_static_info_v2_t) == 200u);

    /* 6. TLB flush block allowed API */
    assert(QCT_A8X_TLB_FLUSH_ALLOWED_API == QCT_UMD_API_INTERNAL);
    assert(QCT_A8X_TLB_FLUSH_ALLOWED_API == 0);
    assert(sizeof(qct_a8x_tlb_flush_block_t) == 32u);

    printf("check_qcdxkm8750 C17 regression: ALL CHECKS PASSED\n");
    return 0;
}
"""


def run_cmd(cmd, *, input_text=None):
    return subprocess.run(
        [str(c) for c in cmd],
        input=input_text,
        text=True,
        capture_output=True,
        check=True,
    )


def build_vfs_overlay(paths, out_path):
    def walk(path: Path):
        if path.is_file():
            return {"type": "file", "name": path.name, "external-contents": str(path)}
        return {"type": "directory", "name": path.name, "contents": [walk(p) for p in sorted(path.iterdir())]}

    roots = []
    for p in paths:
        item = walk(p)
        item["name"] = str(p)
        roots.append(item)
    out_path.write_text(json.dumps({"version": 0, "case-sensitive": False, "roots": roots}))


def check_c17_and_wdk(kit: Path, sdk: Path, skip_wdk: bool):
    print("[1/4] Checking qcdx_abi.h host C17 (-Wpadded) & compiled regression tests...")
    run_cmd(
        ["clang-18", "-std=c17", "-Wall", "-Wextra", "-Werror", "-Wpadded", "-fsyntax-only",
         f"-I{WDDM_DIR}", "-x", "c", "-"],
        input_text='#include "qcdx_abi.h"\n',
    )

    with tempfile.TemporaryDirectory(prefix="qcdx_abi_test_") as tmp:
        tmp_dir = Path(tmp)
        c_file = tmp_dir / "regression.c"
        exe_file = tmp_dir / "regression"
        c_file.write_text(C17_REGRESSION_SRC)
        run_cmd(["clang-18", "-std=c17", "-Wall", "-Wextra", "-Werror", f"-I{WDDM_DIR}", c_file, "-o", exe_file])
        res = run_cmd([exe_file])
        print("   ", res.stdout.strip())

        if not skip_wdk:
            print("[2/4] Checking qcdx_abi.h ARM64 Windows _KERNEL_MODE C17 with <ntddk.h>...")
            sdk_inc = (sdk / "c/Include" / KIT_VER).resolve(strict=True)
            kit_inc = (kit / "Include" / KIT_VER).resolve(strict=True)
            vfs_path = tmp_dir / "vfs.json"
            build_vfs_overlay([sdk_inc, kit_inc], vfs_path)
            res_dir = run_cmd(["clang-18", "-print-resource-dir"]).stdout.strip()
            run_cmd(
                [
                    "clang-18", "--target=aarch64-windows-msvc", "-ivfsoverlay", vfs_path,
                    "-std=c17", "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-nostdinc", "-fsyntax-only",
                    "-D_ARM64_=1", "-D_WIN64=1", "-D_KERNEL_MODE=1", "-DUNICODE", "-D_UNICODE",
                    "-DNTDDI_VERSION=0x0a000010", "-D_WIN32_WINNT=0x0a00",
                    "-isystem", f"{res_dir}/include",
                    "-isystem", sdk_inc / "shared",
                    "-isystem", kit_inc / "shared",
                    "-isystem", kit_inc / "km",
                    "-isystem", kit_inc / "km/crt",
                    f"-I{WDDM_DIR}",
                    "-x", "c", "-",
                ],
                input_text='#include <ntddk.h>\n#include "qcdx_abi.h"\n',
            )
            print("    ARM64 _KERNEL_MODE <ntddk.h> + qcdx_abi.h: OK")
        else:
            print("[2/4] Skipping WDK check (--skip-wdk)")


def extract_c_function_body(source_text: str, fn_signature: str) -> str:
    idx = source_text.find(fn_signature)
    if idx < 0:
        raise AssertionError(f"Function signature not found: {fn_signature}")
    brace_start = source_text.find("{", idx)
    if brace_start < 0:
        raise AssertionError(f"Opening brace not found for: {fn_signature}")
    depth = 0
    for pos in range(brace_start, len(source_text)):
        ch = source_text[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source_text[brace_start : pos + 1]
    raise AssertionError(f"Unbalanced braces in: {fn_signature}")


def strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def check_static_invariants():
    print("[3/4] Checking static invariants across qcdx_*.c, qcdx_abi.h, spec, and dada_adreno...")
    mem_src = (WDDM_DIR / "qcdx_memory.c").read_text()
    if re.search(r"copy\s*\[\s*4096\s*\]", mem_src):
        raise AssertionError("qcdx_memory.c must not allocate a 4 KiB stack copy[4096] buffer")
    if re.search(r"CpuVisible\s*=.*\?\s*1\s*:\s*1\s*;", mem_src):
        raise AssertionError("qcdx_memory.c CpuVisible must not be hardcoded to always-1")

    files_to_scan = [
        SPEC_DOC,
        WDDM_DIR / "qcdx_abi.h",
        WDDM_DIR / "qcdx_adapter.h",
        *sorted(WDDM_DIR.glob("qcdx_*.c")),
    ]
    for path in files_to_scan:
        txt = path.read_text()
        if re.search(r"0xCCAEBBEE|0xCCAEFF", txt, re.IGNORECASE):
            raise AssertionError(f"Stale magic constant 0xCCAEBBEE/0xCCAEFF found in {path}")

    sched_src = strip_c_comments((WDDM_DIR / "qcdx_scheduler.c").read_text())
    for fn in ("NTSTATUS APIENTRY QcdxSubmitCommand(", "NTSTATUS APIENTRY QcdxSubmitCommandVirtual("):
        body = extract_c_function_body(sched_src, fn)
        returns = re.findall(r"\breturn\s+([^;]+);", body)
        if not returns:
            raise AssertionError(f"No return statements found in {fn}")
        bad = [r for r in returns if r.strip() != "STATUS_SUCCESS"]
        if bad:
            raise AssertionError(f"{fn} must only return STATUS_SUCCESS, found: {bad}")

    changed = run_cmd(["git", "-C", SUBMODULE, "diff", "--name-only"]).stdout.splitlines()
    touched_protected = [p for p in changed if p in DADA_ADRENO_PROTECTED]
    if touched_protected:
        raise AssertionError(f"Protected dada_adreno files were modified: {touched_protected}")
    print("    All static & dada_adreno preservation invariants: OK")


def check_artifact(artifact_dir: Path):
    print(f"[4/4] Checking built artifact directory: {artifact_dir}")
    artifact_dir = artifact_dir.resolve(strict=True)
    required = ("qcdxkm8750.sys", "qcdxkm8750.inf", "gen80000_gmu.bin", "gen80000_sqe.fw", "gen80000_aqe.fw", "build.json")
    for name in required:
        p = artifact_dir / name
        if not p.is_file() or p.stat().st_size == 0:
            raise AssertionError(f"Missing or empty artifact file: {p}")

    for p in artifact_dir.iterdir():
        lname = p.name.lower()
        if "qcdx8750" in lname or lname.endswith((".dll", ".exe")):
            raise AssertionError(f"Forbidden closed-source/unofficial binary in artifact dir: {p}")

    inf_lines = [line.split(";", 1)[0] for line in (artifact_dir / "qcdxkm8750.inf").read_text().splitlines()]
    inf_text = "\n".join(inf_lines)
    if re.search(r"\.(dll|exe)\b", inf_text, re.IGNORECASE):
        raise AssertionError("qcdxkm8750.inf references a DLL or EXE")

    ro = run_cmd(["llvm-readobj-18", "--file-headers", "--coff-imports", artifact_dir / "qcdxkm8750.sys"]).stdout
    if "Machine: IMAGE_FILE_MACHINE_ARM64 (0xAA64)" not in ro:
        raise AssertionError("qcdxkm8750.sys is not IMAGE_FILE_MACHINE_ARM64 (0xAA64)")
    if "Subsystem: IMAGE_SUBSYSTEM_NATIVE (0x1)" not in ro:
        raise AssertionError("qcdxkm8750.sys is not IMAGE_SUBSYSTEM_NATIVE (0x1)")
    imports = re.findall(r"^\s*Name:\s*(.+)$", ro, re.M)
    if imports != ["ntoskrnl.exe"]:
        raise AssertionError(f"Unexpected PE imports in qcdxkm8750.sys: {imports}")
    print("    PE/COFF ARM64 & open-source package verification: OK")


def resolve_sdk(explicit_sdk):
    if explicit_sdk is not None:
        return explicit_sdk
    for candidate in DEFAULT_SDK_FALLBACKS:
        if candidate.is_dir():
            return candidate
    return DEFAULT_SDK_FALLBACKS[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, default=DEFAULT_KIT, help="Path to Windows Kits 10 root")
    parser.add_argument("--sdk", type=Path, default=None, help="Path to portable Windows SDK root")
    parser.add_argument("--skip-wdk", action="store_true", help="Skip ARM64 _KERNEL_MODE <ntddk.h> check")
    parser.add_argument("--artifact", type=Path, default=None, help="Verify built qcdxkm8750 artifact directory")
    args = parser.parse_args()

    sdk = resolve_sdk(args.sdk)
    check_c17_and_wdk(args.kit, sdk, args.skip_wdk)
    check_static_invariants()
    if args.artifact is not None:
        check_artifact(args.artifact)
    else:
        print("[4/4] Skipping artifact check (--artifact not provided)")
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
