#!/usr/bin/env python3
"""Build, sign, and stage the M3 qcdxkm8750 + 181.0 Adreno proxies, UMDs, probes & scripts bundle.

All closed-source Qualcomm user-mode files are extracted at packaging time from
the user's local official Qualcomm_Adreno_Driver-v2026.10.1.exe (or payload.zip)
directly into artifacts/ (gitignored) — nothing closed-source is ever modified or committed.
"""

import argparse
import datetime
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LEGACY_MAIN_ROOT = Path("/home/night/AI/Codex/WOA/xiaomi15-woa")


def _default_path(rel: str) -> Path:
    local = ROOT / rel
    if local.exists():
        return local
    fallback = LEGACY_MAIN_ROOT / rel
    return fallback if fallback.exists() else local


MAIN_ENV = _default_path("environment")
KIT_VER = "10.0.26100.0"
MSVC_VER = "14.44.35207"

OFFICIAL_VULKAN_FILES = (
    ("qcdx8480\\qcvkarm64xum.dll", "qcvkarm64xum.dll"),
    ("qcdx8480\\qcvkarm64xcompiler.dll", "qcvkarm64xcompiler.dll"),
    ("qcdx8480\\qcgpuarm64xcompilercore.DLL", "qcgpuarm64xcompilercore_qcom.DLL"),
    ("qcdx8480\\adreno_utils.dll", "adreno_utils.dll"),
    ("qcdx8480\\libgsluser.dll", "libgsluser_qcom.dll"),
    ("qcdx8480\\qcvk_icd_arm64x.json", "qcvk_icd_arm64x.json"),
    ("qcdx8480\\vulkan-1.dll", "vulkan-1.dll"),
    ("qcdx8480\\vulkaninfo.exe", "vulkaninfo.exe"),
)

OFFICIAL_OPENCL_FILES = (
    ("qcdx8480\\CB.dll", "CB.dll"),
    ("qcdx8480\\OpenCL.dll", "OpenCL.dll"),
    ("qcdx8480\\OpenCL_adreno.dll", "OpenCL_adreno.dll"),
    ("qcdx8480\\kcl.dll", "kcl.dll"),
    ("qcdx8480\\kernelmanager.dll", "kernelmanager.dll"),
    ("qcdx8480\\qcclarm64xcompiler.dll", "qcclarm64xcompiler.dll"),
    ("qcdx8480\\qcclarm64xcompilercore.dll", "qcclarm64xcompilercore.dll"),
)

OFFICIAL_SYSTEM32_FILES = (
    ("qcdx8480\\qcdx11arm64xum.dll", "qcdx11arm64xum.dll"),
    ("qcdx8480\\qcdx12arm64xum.dll", "qcdx12arm64xum_qcom.dll"),
    ("qcdx8480\\qcdxdmlarm64x.dll", "qcdxdmlarm64x_qcom.dll"),
    ("qcdx8480\\qcdxsdarm64x.dll", "qcdxsdarm64x_qcom.dll"),
    ("qcdx8480\\qcgpuarm64xcompilercore.DLL", "qcgpuarm64xcompilercore_qcom.DLL"),
    ("qcdx8480\\libgsluser.dll", "libgsluser_qcom.dll"),
    ("qcdx8480\\qcegparm64x.dll", "qcegparm64x.dll"),
    ("qcdx8480\\qcvidencarm64xum.DLL", "qcvidencarm64xum.DLL"),
    ("qcdx8480\\qcvidencarm64xmfth2648480.DLL", "qcvidencarm64xmfth2648480.DLL"),
    ("qcdx8480\\qcvidencarm64xmfthevc8480.DLL", "qcvidencarm64xmfthevc8480.DLL"),
    ("qcdx8480\\OpenCL.dll", "OpenCL.dll"),
    ("qcdx8480\\vulkan-1.dll", "vulkan-1.dll"),
    ("qcdx8480\\vulkaninfo.exe", "vulkaninfo.exe"),
)

# Matching 32-bit x86 (SysWOW64) and CHPE (SyChpe32) D3D11/D3D12/DML/SD/EGP UMDs from the same
# official Qualcomm qcdx8480 release (renamed in SyChpe32 per qcdx8480.inf).
OFFICIAL_WOW64_FILES = (
    ("qcdx8480\\qcdx11x86um.dll", "syswow64/qcdx11x86um.dll"),
    ("qcdx8480\\qcdx12x86um.dll", "syswow64/qcdx12x86um.dll"),
    ("qcdx8480\\qcgpux86compilercore.DLL", "syswow64/qcgpux86compilercore.DLL"),
    ("qcdx8480\\qcdxdmlx86.dll", "syswow64/qcdxdmlx86.dll"),
    ("qcdx8480\\qcdxsdx86.dll", "syswow64/qcdxsdx86.dll"),
    ("qcdx8480\\qcegpx86.dll", "syswow64/qcegpx86.dll"),
    ("qcdx8480\\qcdx11chpeum.dll", "sychpe32/qcdx11x86um.dll"),
    ("qcdx8480\\qcdx12chpeum.dll", "sychpe32/qcdx12x86um.dll"),
    ("qcdx8480\\qcgpuchpecompilercore.dll", "sychpe32/qcgpux86compilercore.DLL"),
    ("qcdx8480\\qcdxdmlchpe.dll", "sychpe32/qcdxdmlx86.dll"),
    ("qcdx8480\\qcdxsdchpe.dll", "sychpe32/qcdxsdx86.dll"),
    ("qcdx8480\\qcegpchpe.dll", "sychpe32/qcegpx86.dll"),
)

WINDOWS_M3_SCRIPTS = (
    "m3_cleanup_stale_bins.ps1",
    "m3_ab_vulkan_bench.ps1",
    "m3_feature_toggle.ps1",
    "m3_register_qcom_enc_mft.ps1",
)

SWITCH_PS1 = r"""param(
    [switch]$SkipVulkanInfo,
    [switch]$DeployUserMode
)
$ErrorActionPreference = 'Stop'
$Base = Split-Path -Parent $MyInvocation.MyCommand.Path
$DriverInf = Join-Path $Base 'driver\qcdxkm8750.inf'
$VulkanDir = Join-Path $Base 'vulkan'
$System32Src = Join-Path $Base 'system32'
$Wow64Src = Join-Path $Base 'wow64'
$TraceExe = Join-Path $VulkanDir 'QcdxTraceDump.exe'
$VulkanInfo = Join-Path $VulkanDir 'vulkaninfo.exe'
$IcdJson = Join-Path $VulkanDir 'qcvk_icd_arm64x.json'

if ($DeployUserMode) {
    $Stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    $BackupRoot = Join-Path $Base "backup_sys\$Stamp"
    $DeployPairs = @(
        @{ Src = $System32Src; Dst = "$env:SystemRoot\System32"; Tag = 'System32' },
        @{ Src = (Join-Path $Wow64Src 'syswow64'); Dst = "$env:SystemRoot\SysWOW64"; Tag = 'SysWOW64' },
        @{ Src = (Join-Path $Wow64Src 'sychpe32'); Dst = "$env:SystemRoot\SyChpe32"; Tag = 'SyChpe32' }
    )
    Write-Host "[0/4] Backing up and deploying 181.0 proxies + UMDs (incl. qcdxdmlarm64x*, qcdxsdarm64x*, qcegp*)..."
    foreach ($pair in $DeployPairs) {
        if (-not (Test-Path $pair.Src)) { continue }
        $bkDir = Join-Path $BackupRoot $pair.Tag
        New-Item -ItemType Directory -Force -Path $bkDir | Out-Null
        Get-ChildItem -Path $pair.Src -File | ForEach-Object {
            $dstFile = Join-Path $pair.Dst $_.Name
            if (Test-Path $dstFile) {
                Copy-Item -Path $dstFile -Destination (Join-Path $bkDir $_.Name) -Force
            }
            Copy-Item -Path $_.FullName -Destination $dstFile -Force
        }
    }
}

Write-Host '[1/4] Staging qcdxkm8750.inf into DriverStore...'
pnputil /add-driver $DriverInf /install | Out-Host

Write-Host '[2/4] Current Display PnP devices:'
Get-PnpDevice -Class Display | Format-Table Status,InstanceId,FriendlyName -AutoSize | Out-Host

Write-Host '[3/4] Running QcdxTraceDump (pre-vulkaninfo)...'
& $TraceExe | Out-Host

if (-not $SkipVulkanInfo) {
    Write-Host '[4/4] Running process-scoped official Vulkan ICD test (VK_DRIVER_FILES)...'
    $oldDriverFiles = $env:VK_DRIVER_FILES
    $oldIcd = $env:VK_ICD_FILENAMES
    try {
        $env:VK_DRIVER_FILES = $IcdJson
        $env:VK_ICD_FILENAMES = $IcdJson
        $env:PATH = "$VulkanDir;$env:PATH"
        & $VulkanInfo --summary | Out-Host
    } finally {
        $env:VK_DRIVER_FILES = $oldDriverFiles
        $env:VK_ICD_FILENAMES = $oldIcd
    }
    Write-Host '[Post] Running QcdxTraceDump (post-vulkaninfo)...'
    & $TraceExe | Out-Host
}
"""

ROLLBACK_PS1 = r"""$ErrorActionPreference = 'Continue'
Write-Host '[Rollback] Removing qcdxkm8750.inf from DriverStore (locale-safe) and restoring dada_adreno...'
$qcdxDrivers = Get-WindowsDriver -Online -All | Where-Object { $_.OriginalFileName -like '*qcdxkm8750.inf' }
foreach ($d in $qcdxDrivers) {
    Write-Host "Deleting $($d.Driver) ($($d.OriginalFileName))..."
    pnputil /delete-driver $d.Driver /uninstall /force | Out-Host
}
$reinstallInf = Get-ChildItem -Path 'C:\Dada\ReinstallAll' -Filter 'dada_adreno.inf' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if ($reinstallInf) {
    Write-Host "Ensuring $($reinstallInf.FullName) is installed..."
    pnputil /add-driver $reinstallInf.FullName /install | Out-Host
}
pnputil /scan-devices | Out-Host
Get-PnpDevice -Class Display | Format-Table Status,InstanceId,FriendlyName -AutoSize | Out-Host
"""


def run(argv, env=None):
    res = subprocess.run([str(x) for x in argv], capture_output=True, text=True, env=env)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(map(str, argv))}\n{res.stdout}\n{res.stderr}")
    return res.stdout


def resolve_llvm20_toolchain(env_root: Path):
    """Locate clang-20, lld-link (LLVM 20), llvm-lib, SDK/MSVC dirs, and required LD_LIBRARY_PATH."""
    mesa_tc = env_root / "accelerators/mesa-toolchain"
    clang20_candidates = [
        env_root / "llvm20-root/usr/bin/clang-20",
        mesa_tc / "llvm20-verified/usr/bin/clang-20",
        Path("/usr/bin/clang-20"),
    ]
    lld_candidates = [
        env_root / "mesa-bin/lld-link",
        mesa_tc / "llvm20-verified/usr/bin/lld-link-20",
        Path("/usr/bin/lld-link-20"),
    ]
    llvm_lib_candidates = [
        env_root / "mesa-bin/llvm-lib",
        mesa_tc / "llvm20-verified/usr/bin/llvm-lib-20",
        Path("/usr/bin/llvm-lib"),
        Path("/usr/bin/llvm-lib-18"),
    ]
    clang20 = next((p for p in clang20_candidates if p.is_file()), None)
    lld_link = next((p for p in lld_candidates if p.is_file()), None)
    llvm_lib = next((p for p in llvm_lib_candidates if p.is_file()), None)
    for label, p in (("clang-20", clang20), ("lld-link-20", lld_link), ("llvm-lib", llvm_lib)):
        if p is None:
            raise FileNotFoundError(f"Required toolchain binary not found: {label}")

    ld_dirs = [
        mesa_tc / "llvm20-verified/usr/lib/x86_64-linux-gnu",
        env_root / "llvm20-root/usr/lib/x86_64-linux-gnu",
    ]
    tool_env = os.environ.copy()
    existing_ld = [str(d) for d in ld_dirs if d.is_dir()]
    if existing_ld:
        prev = tool_env.get("LD_LIBRARY_PATH", "")
        tool_env["LD_LIBRARY_PATH"] = ":".join(existing_ld + ([prev] if prev else []))

    sdk_libs = next(
        (p for p in (env_root / "sdk-arm64/libs", mesa_tc / "sdk-lib") if p.is_dir()),
        None,
    )
    sdk_inc = next(
        (p for p in (
            env_root / "sdk-arm64/sdk-include",
            env_root / "windows-driver-kit/sdk/c/Include" / KIT_VER,
        ) if p.is_dir()),
        None,
    )
    msvc_root = next(
        (p for p in (
            env_root / f"msvc-arm64/Contents/VC/Tools/MSVC/{MSVC_VER}",
            mesa_tc / "msvc",
        ) if p.is_dir()),
        None,
    )
    if not sdk_libs or not sdk_inc or not msvc_root:
        raise FileNotFoundError(f"Missing SDK/MSVC ARM64 dirs under {env_root} (sdk_libs={sdk_libs}, sdk_inc={sdk_inc}, msvc_root={msvc_root})")
    return clang20, lld_link, llvm_lib, sdk_inc.resolve(), sdk_libs.resolve(), msvc_root.resolve(), tool_env


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_vfs_overlay(paths, out_path: Path):
    def walk(p: Path):
        if p.is_file():
            return {"type": "file", "name": p.name, "external-contents": str(p)}
        return {"type": "directory", "name": p.name, "contents": [walk(c) for c in sorted(p.iterdir())]}

    roots = []
    for p in paths:
        item = walk(p)
        item["name"] = str(p)
        roots.append(item)
    out_path.write_text(json.dumps({"version": 0, "case-sensitive": False, "roots": roots}))


def list_pe_exports(path: Path):
    data = path.read_bytes()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    magic = struct.unpack_from("<H", data, pe_off + 24)[0]
    nsects = struct.unpack_from("<H", data, pe_off + 6)[0]
    opthdr = struct.unpack_from("<H", data, pe_off + 20)[0]
    sec_off = pe_off + 24 + opthdr
    sects = []
    for i in range(nsects):
        s = sec_off + i * 40
        vsize, vaddr, rsize, roff = struct.unpack_from("<IIII", data, s + 8)
        sects.append((vaddr, vsize, roff, rsize))

    def rva2off(rva):
        for va, vs, ro, rs in sects:
            if va <= rva < va + max(vs, rs):
                return ro + (rva - va)
        return None

    exp_rva = struct.unpack_from("<I", data, pe_off + 24 + (112 if magic == 0x20B else 96))[0]
    exp_off = rva2off(exp_rva)
    nfuncs, nnames = struct.unpack_from("<II", data, exp_off + 20)
    ord_base = struct.unpack_from("<I", data, exp_off + 16)[0]
    _funcs_rva, names_rva, ords_rva = struct.unpack_from("<III", data, exp_off + 28)
    names_off, ords_off = rva2off(names_rva), rva2off(ords_rva)

    exports = []
    for i in range(nnames):
        nrva = struct.unpack_from("<I", data, names_off + 4 * i)[0]
        noff = rva2off(nrva)
        nm = data[noff:data.index(b"\x00", noff)].decode("ascii")
        oi = struct.unpack_from("<H", data, ords_off + 2 * i)[0]
        exports.append((oi + ord_base, nm))
    exports.sort(key=lambda x: x[0])
    return nfuncs, exports


def verify_arm64x_pe(path: Path):
    ro = run(["llvm-readobj-18", "--file-headers", "--coff-imports", path])
    if "Format: COFF-ARM64X" not in ro or "Machine: IMAGE_FILE_MACHINE_ARM64X (0xA64E)" not in ro:
        raise RuntimeError(f"Proxy {path.name} is not true ARM64X (COFF-ARM64X / 0xA64E):\n{ro}")
    imports = []
    for line in ro.splitlines():
        line = line.strip()
        if line.startswith("Name: "):
            imports.append(line.split("Name: ", 1)[1].strip().lower())
    if imports != ["kernel32.dll"]:
        raise RuntimeError(f"Proxy {path.name} must import kernel32.dll only, got: {imports}")


def read_pe_machine(path: Path) -> int:
    data = path.read_bytes()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    return struct.unpack_from("<H", data, pe_off + 4)[0]


def open_official_zip(source_path: Path) -> zipfile.ZipFile:
    raw = source_path.read_bytes()
    if source_path.suffix.lower() == ".zip":
        zf_bytes = raw
    else:
        # Locate embedded RT_RCDATA ZIP payload inside Qualcomm_Adreno_Driver-*.exe
        # and trim trailing PE Authenticode certificate bytes past the ZIP EOCD.
        start = raw.find(b"PK\x03\x04")
        if start < 0:
            raise ValueError(f"Could not find embedded ZIP payload inside {source_path}")
        eocd = raw.rfind(b"PK\x05\x06")
        if eocd < start or eocd + 22 > len(raw):
            raise ValueError(f"Could not find ZIP EOCD inside {source_path}")
        comment_len = struct.unpack_from("<H", raw, eocd + 20)[0]
        zf_bytes = raw[start:eocd + 22 + comment_len]
    return zipfile.ZipFile(io.BytesIO(zf_bytes))


OPTIONAL_OFFICIAL_MEMBERS = {
    "qcdx8480\\qcclarm64xcompilercore.dll",  # folded into qcclarm64xcompiler/qcgpu in 32.0.187.1+
}


def extract_from_zip(zf: zipfile.ZipFile, lookup: dict, source_path: Path, dst_dir: Path, file_map):
    dst_dir.mkdir(parents=True, exist_ok=True)
    extracted = {}
    for member_key, out_rel in file_map:
        real_member = lookup.get(member_key.lower())
        if not real_member:
            if member_key.lower() in OPTIONAL_OFFICIAL_MEMBERS:
                print(f"  [note] Optional member absent in {source_path.name}: {member_key}")
                continue
            raise KeyError(f"Missing official member {member_key} in {source_path}")
        out_path = dst_dir / out_rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(zf.read(real_member))
        extracted[out_rel] = sha256_file(out_path)
    return extracted


def extract_official_bundle(source_path: Path, vulkan_dir: Path, system32_dir: Path, wow64_dir: Path):
    with open_official_zip(source_path) as zf:
        lookup = {m.lower().replace("/", "\\"): m for m in zf.namelist()}
        vulkan_hashes = extract_from_zip(zf, lookup, source_path, vulkan_dir, OFFICIAL_VULKAN_FILES)
        opencl_hashes = extract_from_zip(zf, lookup, source_path, vulkan_dir, OFFICIAL_OPENCL_FILES)
        system32_hashes = extract_from_zip(zf, lookup, source_path, system32_dir, OFFICIAL_SYSTEM32_FILES)
        wow64_hashes = extract_from_zip(zf, lookup, source_path, wow64_dir, OFFICIAL_WOW64_FILES)
    return vulkan_hashes, opencl_hashes, system32_hashes, wow64_hashes


UMD_DIR_OVERRIDE_VULKAN = (
    ("qcvkarm64xum.dll", "qcvkarm64xum.dll"),
    ("qcvkarm64xcompiler.dll", "qcvkarm64xcompiler.dll"),
    ("qcgpuarm64xcompilercore.dll", "qcgpuarm64xcompilercore_qcom.DLL"),
    ("adreno_utils.dll", "adreno_utils.dll"),
    ("libgsluser.dll", "libgsluser_qcom.dll"),
)

UMD_DIR_OVERRIDE_SYSTEM32 = (
    ("qcdx11arm64xum.dll", "qcdx11arm64xum.dll"),
    ("qcdx12arm64xum.dll", "qcdx12arm64xum_qcom.dll"),
    ("qcdxdmlarm64x.dll", "qcdxdmlarm64x_qcom.dll"),
    ("qcdxsdarm64x.dll", "qcdxsdarm64x_qcom.dll"),
    ("qcgpuarm64xcompilercore.dll", "qcgpuarm64xcompilercore_qcom.DLL"),
    ("libgsluser.dll", "libgsluser_qcom.dll"),
    ("qcegparm64x.dll", "qcegparm64x.dll"),
    ("qcvidencarm64xum.dll", "qcvidencarm64xum.DLL"),
    ("qcvidencarm64xmfth2648480.dll", "qcvidencarm64xmfth2648480.DLL"),
    ("qcvidencarm64xmfthevc8480.dll", "qcvidencarm64xmfthevc8480.DLL"),
)


def override_umd_from_dir(umd_dir: Path, vulkan_dir: Path, system32_dir: Path = None, wow64_dir: Path = None):
    """Replace the user-mode bundle with one consistent local release.

    Files are copied byte-for-byte into artifacts/ (gitignored); nothing closed-source is committed.
    """
    lookup = {p.name.lower(): p for p in umd_dir.iterdir() if p.is_file()}
    copied = {}
    for src_name, out_name in UMD_DIR_OVERRIDE_VULKAN:
        src = lookup.get(src_name.lower())
        if src is None:
            raise FileNotFoundError(f"Missing {src_name} in --umd-dir {umd_dir}")
        for stale in vulkan_dir.iterdir():
            if stale.name.lower() == out_name.lower():
                stale.unlink()
        out_path = vulkan_dir / out_name
        shutil.copyfile(src, out_path)
        copied[f"vulkan/{out_name}"] = sha256_file(out_path)
    if system32_dir is not None:
        for src_name, out_name in UMD_DIR_OVERRIDE_SYSTEM32:
            src = lookup.get(src_name.lower())
            if src is None:
                continue
            for stale in system32_dir.iterdir():
                if stale.name.lower() == out_name.lower():
                    stale.unlink()
            out_path = system32_dir / out_name
            shutil.copyfile(src, out_path)
            copied[f"system32/{out_name}"] = sha256_file(out_path)
    if wow64_dir is not None:
        for member_path, out_rel in OFFICIAL_WOW64_FILES:
            base_name = member_path.split("\\")[-1].lower()
            src = lookup.get(base_name)
            if src is None:
                continue
            out_path = wow64_dir / out_rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out_path)
            copied[f"wow64/{out_rel}"] = sha256_file(out_path)
    return copied


def build_arm64x_proxies(
    env_root: Path,
    vulkan_dir: Path,
    vulkan_x64_dir: Path,
    system32_dir: Path,
    build_tmp: Path,
):
    """Build all 5 true ARM64X (0xA64E) proxies using LLVM 20 + lld-link-20."""
    clang20, lld_link, llvm_lib, _sdk_inc, sdk_libs, msvc_root, tool_env = resolve_llvm20_toolchain(env_root)
    msvc_libs = (msvc_root / "lib/arm64").resolve(strict=True)
    clang20_res = Path(run([clang20, "-print-resource-dir"], env=tool_env).strip()) / "include"

    arm64rt_lib = (sdk_libs / "arm64rt.lib").resolve(strict=True)
    softintrin_lib = (sdk_libs / "softintrin.lib").resolve(strict=True)
    libcmt_lib = (msvc_libs / "libcmt.lib").resolve(strict=True)

    proxy_tmp = build_tmp / "arm64x"
    proxy_tmp.mkdir(parents=True, exist_ok=True)

    # ARM64 native _load_config_used (Size=328) + ARM64EC stub symbols
    lc_c = proxy_tmp / "lc_arm64.c"
    lc_c.write_text(
        "#include <stdint.h>\n"
        "const struct { uint32_t Size; uint8_t pad[324]; } _load_config_used = { 328, {0} };\n"
    )
    lc_obj = proxy_tmp / "lc_arm64.obj"
    run([clang20, "--target=aarch64-windows-msvc", "-Os", "-c", lc_c, "-o", lc_obj], env=tool_env)

    ec_stub_c = proxy_tmp / "ec_stub.c"
    ec_stub_c.write_text(
        "const void *__volatile_metadata = 0;\n"
        "const void *__guard_memcpy_fptr = 0;\n"
    )
    ec_stub_obj = proxy_tmp / "ec_stub.obj"
    run([clang20, "--target=arm64ec-windows-msvc", "-Os", "-c", ec_stub_c, "-o", ec_stub_obj], env=tool_env)

    k32_def = proxy_tmp / "kernel32.def"
    k32_def.write_text(
        "LIBRARY kernel32.dll\nEXPORTS\n"
        "CloseHandle\n"
        "CreateEventA\n"
        "DisableThreadLibraryCalls\n"
        "GetEnvironmentVariableW\n"
        "GetModuleFileNameW\n"
        "GetModuleHandleExW\n"
        "GetModuleHandleW\n"
        "GetProcAddress\n"
        "LoadLibraryExW\n"
        "LoadLibraryW\n"
        "ResetEvent\n"
        "Sleep\n"
        "TlsAlloc\n"
        "TlsFree\n"
        "TlsGetValue\n"
        "TlsSetValue\n"
        "VirtualProtect\n"
        "WaitForSingleObject\n"
    )
    k32_arm64 = proxy_tmp / "k32_arm64.lib"
    k32_ec = proxy_tmp / "k32_ec.lib"
    run([llvm_lib, "/machine:arm64", f"/def:{k32_def}", f"/out:{k32_arm64}"], env=tool_env)
    run([llvm_lib, "/machine:arm64ec", f"/def:{k32_def}", f"/out:{k32_ec}"], env=tool_env)

    cc_flags = [
        "-std=c17", "-Os", "-Wall", "-Wextra", "-Werror",
        "-ffreestanding", "-fno-builtin", "-nostdinc", "-fno-stack-protector",
        "-isystem", clang20_res,
    ]

    # Exact export tables derived from untouched 181.0 *_qcom.* binaries
    gsl_qcom = vulkan_dir / "libgsluser_qcom.dll"
    gsl_nfuncs, gsl_exports = list_pe_exports(gsl_qcom)
    gsl_intercepted = {"gsl_library_open", "gsl_device_getinfo", "gsl_device_getinfo_ext"}
    gsl_def_lines = ["LIBRARY libgsluser.dll", "EXPORTS"]
    for _ordv, name in gsl_exports:
        if name in gsl_intercepted:
            gsl_def_lines.append(f"    {name}")
        else:
            gsl_def_lines.append(f"    {name}=libgsluser_qcom.{name}")
    gsl_def = proxy_tmp / "libgsluser.def"
    gsl_def.write_text("\n".join(gsl_def_lines) + "\n")

    proxy_specs = [
        {
            "key": "libgsluser.dll",
            "src": ROOT / "tools/qcdx_m3/gsl_proxy.c",
            "qcom": gsl_qcom,
            "def": gsl_def,
            "expected_exports": gsl_exports,
            "expected_nfuncs": gsl_nfuncs,
            "targets": [
                vulkan_dir / "libgsluser.dll",
                vulkan_x64_dir / "libgsluser.dll",
                system32_dir / "libgsluser.dll",
            ],
        },
        {
            "key": "qcgpuarm64xcompilercore.DLL",
            "src": ROOT / "tools/qcdx_m3/qcgpu_proxy.c",
            "qcom": system32_dir / "qcgpuarm64xcompilercore_qcom.DLL",
            "targets": [
                vulkan_dir / "qcgpuarm64xcompilercore.DLL",
                vulkan_x64_dir / "qcgpuarm64xcompilercore.DLL",
                system32_dir / "qcgpuarm64xcompilercore.DLL",
            ],
        },
        {
            "key": "qcdx12arm64xum.dll",
            "src": ROOT / "tools/qcdx_m3/qcdx12_proxy.c",
            "qcom": system32_dir / "qcdx12arm64xum_qcom.dll",
            "targets": [
                system32_dir / "qcdx12arm64xum.dll",
            ],
        },
        {
            "key": "qcdxdmlarm64x.dll",
            "src": ROOT / "tools/qcdx_m3/qcdxdml_proxy.c",
            "qcom": system32_dir / "qcdxdmlarm64x_qcom.dll",
            "targets": [
                system32_dir / "qcdxdmlarm64x.dll",
            ],
        },
        {
            "key": "qcdxsdarm64x.dll",
            "src": ROOT / "tools/qcdx_m3/qcdxsd_proxy.c",
            "qcom": system32_dir / "qcdxsdarm64x_qcom.dll",
            "targets": [
                system32_dir / "qcdxsdarm64x.dll",
            ],
        },
    ]

    out_root = vulkan_dir.parent
    proxies_manifest = {}
    gsl_export_count = len(gsl_exports)

    for spec in proxy_specs:
        dll_name = spec["key"]
        src = spec["src"].resolve(strict=True)
        qcom_path = spec["qcom"].resolve(strict=True)
        if "def" in spec:
            def_path = spec["def"]
            exp_nfuncs, expected_exports = spec["expected_nfuncs"], spec["expected_exports"]
        else:
            exp_nfuncs, expected_exports = list_pe_exports(qcom_path)
            def_path = proxy_tmp / f"{src.stem}.def"
            def_lines = [f"LIBRARY {dll_name}", "EXPORTS"] + [f"    {nm}" for _ordv, nm in expected_exports]
            def_path.write_text("\n".join(def_lines) + "\n")

        obj_arm64 = proxy_tmp / f"{src.stem}_arm64.obj"
        obj_ec = proxy_tmp / f"{src.stem}_ec.obj"
        run([clang20, "--target=aarch64-windows-msvc", *cc_flags, "-c", src, "-o", obj_arm64], env=tool_env)
        run([clang20, "--target=arm64ec-windows-msvc", *cc_flags, "-c", src, "-o", obj_ec], env=tool_env)

        built_dll = proxy_tmp / dll_name
        implib_tmp = proxy_tmp / f"{src.stem}.lib"
        # CRITICAL LINK ORDER: libcmt.lib MUST precede arm64rt.lib to avoid duplicate __os_arm64x_dispatch_* symbols
        run([
            lld_link, "/dll", "/machine:arm64x", "/nodefaultlib", "/entry:DllMain",
            "/subsystem:windows", "/dynamicbase", "/nxcompat", "/timestamp:0",
            f"/out:{built_dll}", f"/implib:{implib_tmp}",
            f"/def:{def_path}", f"/defarm64native:{def_path}",
            obj_arm64, lc_obj, obj_ec, ec_stub_obj,
            k32_arm64, k32_ec,
            libcmt_lib, arm64rt_lib, softintrin_lib,
        ], env=tool_env)

        verify_arm64x_pe(built_dll)
        out_nfuncs, out_exports = list_pe_exports(built_dll)
        if out_exports != expected_exports:
            raise RuntimeError(
                f"Proxy export mismatch for {dll_name}: {len(out_exports)} vs {len(expected_exports)} "
                f"(nfuncs={exp_nfuncs}/{out_nfuncs})"
            )

        digest = sha256_file(built_dll)
        for target_path in spec["targets"]:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(built_dll, target_path)
            rel = target_path.relative_to(out_root).as_posix()
            proxies_manifest[rel] = {
                "sha256": digest,
                "source": src.relative_to(ROOT).as_posix(),
                "exports": len(out_exports),
                "machine": "ARM64X",
            }

    return proxies_manifest, gsl_export_count


def build_user_tools(sdk_root: Path, kit_root: Path, vulkan_dir: Path, build_tmp: Path):
    sdk_inc = (sdk_root / "c/Include" / KIT_VER).resolve(strict=True)
    wdk_inc = (kit_root / "Include" / KIT_VER).resolve(strict=True)
    vf = build_tmp / "user_vfs.json"
    build_vfs_overlay([sdk_inc, wdk_inc], vf)
    clang_res = Path(run(["clang-18", "-print-resource-dir"]).strip()) / "include"

    # 1. Build kernel32.lib + gdi32.lib import stubs (ARM64 + x64)
    k32_def = build_tmp / "kernel32.def"
    k32_def.write_text(
        "LIBRARY kernel32.dll\nEXPORTS\n"
        "CloseHandle\n"
        "CreateDirectoryA\n"
        "CreateFileA\n"
        "CreateFileW\n"
        "DeviceIoControl\n"
        "DisableThreadLibraryCalls\n"
        "ExitProcess\n"
        "FlushFileBuffers\n"
        "GetCommandLineA\n"
        "GetEnvironmentVariableW\n"
        "GetLocalTime\n"
        "GetModuleFileNameW\n"
        "GetModuleHandleExW\n"
        "GetModuleHandleW\n"
        "GetProcAddress\n"
        "GetStdHandle\n"
        "LoadLibraryExW\n"
        "LoadLibraryW\n"
        "QueryPerformanceCounter\n"
        "QueryPerformanceFrequency\n"
        "ReadFile\n"
        "Sleep\n"
        "VirtualProtect\n"
        "WriteFile\n"
    )
    run(["llvm-dlltool-18", "-m", "arm64", "-d", k32_def, "-l", build_tmp / "kernel32.lib"])
    run(["llvm-dlltool-18", "-m", "i386:x86-64", "-d", k32_def, "-l", build_tmp / "kernel32_x64.lib"])

    gdi_def = build_tmp / "gdi32.def"
    gdi_def.write_text(
        "LIBRARY gdi32.dll\nEXPORTS\n"
        "D3DKMTCloseAdapter\n"
        "D3DKMTEnumAdapters2\n"
        "D3DKMTEscape\n"
        "D3DKMTQueryAdapterInfo\n"
    )
    run(["llvm-dlltool-18", "-m", "arm64", "-d", gdi_def, "-l", build_tmp / "gdi32.lib"])

    common_cc = [
        "clang-18", "--target=aarch64-windows-msvc", "-ivfsoverlay", vf,
        "-std=c17", "-Os", "-Wall", "-Wextra", "-Werror",
        "-ffreestanding", "-fno-builtin", "-nostdinc", "-fno-stack-protector",
        "-D_WIN64=1", "-D_ARM64_=1", "-DUNICODE", "-D_UNICODE", "-D_WIN32_WINNT=0x0a00",
        "-isystem", clang_res,
        "-isystem", sdk_inc / "um",
        "-isystem", sdk_inc / "shared",
        "-isystem", wdk_inc / "km/crt",
    ]
    freestanding_cc = [
        "-std=c17", "-Os", "-Wall", "-Wextra", "-Werror",
        "-ffreestanding", "-fno-builtin", "-nostdinc", "-fno-stack-protector",
        "-isystem", clang_res,
    ]

    # 2. Populate vulkan_x64 companions & compile ARM64 + x64 Vulkan compat layers
    layer_src = ROOT / "tools/qcdx_m3/qcdx_vk_layer.c"
    vulkan_x64_dir = vulkan_dir.parent / "vulkan_x64"
    vulkan_x64_dir.mkdir(parents=True, exist_ok=True)
    for fn in ("qcvkarm64xum.dll", "qcvkarm64xcompiler.dll", "qcgpuarm64xcompilercore_qcom.DLL",
               "adreno_utils.dll", "libgsluser_qcom.dll", "vulkan-1.dll"):
        shutil.copyfile(vulkan_dir / fn, vulkan_x64_dir / fn)

    vulkan_extra = {}
    vulkan_x64_extra = {}
    for target, machine, dst_dir, arch_tag, extra_map in (
        ("aarch64-windows-msvc", "arm64", vulkan_dir, "arm64", vulkan_extra),
        ("x86_64-windows-msvc", "x64", vulkan_x64_dir, "x64", vulkan_x64_extra),
    ):
        l_obj = build_tmp / f"qcdx_vk_layer_{arch_tag}.obj"
        l_dll = dst_dir / f"qcdx_vk_layer_{arch_tag}.dll"
        run(["clang-18", f"--target={target}"] + freestanding_cc + ["-c", layer_src, "-o", l_obj])
        run([
            "lld-link-18", l_obj,
            "/dll", "/entry:DllMain", "/subsystem:windows",
            "/nodefaultlib", f"/machine:{machine}", "/dynamicbase", "/nxcompat",
            "/timestamp:0", f"/out:{l_dll}",
        ])
        win_dir = r"C:\Dada\M3\vulkan" if arch_tag == "arm64" else r"C:\Dada\M3\vulkan_x64"
        l_json = dst_dir / f"qcdx_vk_layer_{arch_tag}.json"
        l_json.write_text(json.dumps({
            "file_format_version": "1.1.2",
            "layer": {
                "name": f"VK_LAYER_QCDX_adreno_compat_{arch_tag}",
                "type": "GLOBAL",
                "library_path": f"{win_dir}\\qcdx_vk_layer_{arch_tag}.dll",
                "api_version": "1.4.351",
                "implementation_version": "1",
                "description": "Adreno 830 Vulkan compat & deduplication layer",
                "disable_environment": {"DISABLE_VK_LAYER_QCDX_ADRENO_COMPAT": "1"},
            },
        }, indent=2) + "\n")
        extra_map[l_dll.name] = sha256_file(l_dll)
        extra_map[l_json.name] = sha256_file(l_json)
        l_lib = dst_dir / f"qcdx_vk_layer_{arch_tag}.lib"
        if l_lib.is_file():
            extra_map[l_lib.name] = sha256_file(l_lib)

    x64_icd = vulkan_x64_dir / "qcvk_icd_x64.json"
    x64_icd.write_text(json.dumps({
        "file_format_version": "1.0.0",
        "ICD": {
            "library_path": r"C:\Dada\M3\vulkan_x64\qcvkarm64xum.dll",
            "api_version": "1.4.351",
        },
    }, indent=2) + "\n")
    for fn in ("qcvkarm64xum.dll", "qcvkarm64xcompiler.dll", "qcgpuarm64xcompilercore_qcom.DLL",
               "adreno_utils.dll", "libgsluser_qcom.dll", "vulkan-1.dll", "qcvk_icd_x64.json"):
        vulkan_x64_extra[fn] = sha256_file(vulkan_x64_dir / fn)

    # 3. Compile & link ARM64 QcdxTraceDump.exe, QcdxTeMon.exe, QcdxPanelCtl.exe, QcdxGpuMon.exe
    wddm_inc = ROOT / "sources/woa-dada/src/qcom-gpu/wddm"
    tools_manifest = {}
    tool_specs = (
        ("qcdx_trace_dump.c", "QcdxTraceDump.exe", True),
        ("qcdx_te_mon.c", "QcdxTeMon.exe", True),
        ("qcdx_panel_ctl.c", "QcdxPanelCtl.exe", False),
        ("qcdx_gpu_mon.c", "QcdxGpuMon.exe", True),
        ("qcdx_vdisp_ctl.c", "QcdxVirtDisp.exe", True),
    )
    for src_name, exe_name, needs_gdi in tool_specs:
        src = ROOT / "tools/qcdx_m3" / src_name
        obj = build_tmp / f"{src.stem}.obj"
        exe = vulkan_dir / exe_name
        run(common_cc + [f"-I{wddm_inc}", "-c", src, "-o", obj])
        libs = [build_tmp / "kernel32.lib"]
        if needs_gdi:
            libs.append(build_tmp / "gdi32.lib")
        run([
            "lld-link-18", obj, *libs,
            "/entry:mainCRTStartup", "/subsystem:console",
            "/nodefaultlib", "/machine:arm64", "/dynamicbase", "/nxcompat",
            "/timestamp:0", f"/out:{exe}",
        ])
        tools_manifest[exe_name] = sha256_file(exe)

    return vulkan_x64_dir, vulkan_extra, vulkan_x64_extra, tools_manifest


def build_arm64_probes(env_root: Path, kit_root: Path, tools_dir: Path, build_tmp: Path):
    """Compile & link all 5 standalone ARM64 (0xAA64) verification probes into tools/."""
    clang20, lld_link, _llvm_lib, sdk_inc, sdk_libs, msvc_root, tool_env = resolve_llvm20_toolchain(env_root)
    msvc_inc = msvc_root / "include"
    msvc_libs = msvc_root / "lib/arm64"

    dml_lib_dir = next(
        (p for p in (
            sdk_libs,
            kit_root / "Lib/10.0.22621.0/um/arm64",
            Path("/mnt/d/Windows Kits/10/Lib/10.0.22621.0/um/arm64"),
        ) if (p / "directml.lib").is_file()),
        None,
    )
    if dml_lib_dir is None:
        raise FileNotFoundError(f"directml.lib not found under {sdk_libs} or {kit_root}")
    dml_lib_dir = dml_lib_dir.resolve(strict=True)

    tools_dir.mkdir(parents=True, exist_ok=True)
    probe_tmp = build_tmp / "probes"
    probe_tmp.mkdir(parents=True, exist_ok=True)
    vfs_path = probe_tmp / "probe_vfs.json"
    build_vfs_overlay([sdk_inc / "ucrt", sdk_inc / "shared", sdk_inc / "um"], vfs_path)

    common_flags = [
        "--target=aarch64-windows-msvc", "-O2",
        "-DUNICODE", "-D_UNICODE", "-DWIN32_LEAN_AND_MEAN",
        "-Xclang", "-ivfsoverlay", "-Xclang", vfs_path,
        "-isystem", sdk_inc / "ucrt",
        "-isystem", sdk_inc / "shared",
        "-isystem", sdk_inc / "um",
        "-isystem", msvc_inc,
    ]
    common_link = [
        lld_link, "/machine:arm64", "/subsystem:console", "/dynamicbase", "/nxcompat", "/timestamp:0",
        f"/libpath:{sdk_libs}", f"/libpath:{msvc_libs}", f"/libpath:{dml_lib_dir}",
    ]

    probe_specs = [
        (
            "DirectMLProbe.cpp",
            "DirectMLProbe.exe",
            [],
            ["d3d12.lib", "dxgi.lib", "directml.lib", "dxguid.lib", "ole32.lib",
             "kernel32.lib", "libucrt.lib", "libcmt.lib", "libcpmt.lib", "libvcruntime.lib"],
        ),
        (
            "ComputeNodeProbe.c",
            "ComputeNodeProbe.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["d3d12.lib", "d3dcompiler.lib", "dxgi.lib", "dxguid.lib", "gdi32.lib",
             "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
        (
            "VideoProcProbe.c",
            "VideoProcProbe.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["d3d11.lib", "dxgi.lib", "dxguid.lib", "gdi32.lib",
             "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
        (
            "VideoDecodeProbe.c",
            "VideoDecodeProbe.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["d3d11.lib", "dxgi.lib", "dxguid.lib", "gdi32.lib",
             "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
        (
            "VideoEncodeProbe.c",
            "VideoEncodeProbe.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["d3d11.lib", "dxgi.lib", "dxguid.lib", "mfplat.lib", "mfuuid.lib", "ole32.lib",
             "gdi32.lib", "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
        (
            "NativeFenceProbe.c",
            "NativeFenceProbe.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["gdi32.lib", "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
        (
            "HwQueueBench.c",
            "HwQueueBench.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["d3d12.lib", "dxgi.lib", "dxguid.lib", "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
        (
            "PreemptProbe.c",
            "PreemptProbe.exe",
            ["-std=c17", "-Wall", "-Wextra", "-Werror"],
            ["d3d12.lib", "dxgi.lib", "dxguid.lib", "gdi32.lib", "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib"],
        ),
    ]

    probes_manifest = {}
    for src_name, exe_name, extra_cc, libs in probe_specs:
        src = (ROOT / "tools/qcdx_m3" / src_name).resolve(strict=True)
        obj = probe_tmp / f"{src.stem}.obj"
        exe = tools_dir / exe_name
        run([clang20, *common_flags, *extra_cc, "-c", src, "-o", obj], env=tool_env)
        run([*common_link, f"/out:{exe}", obj, *libs], env=tool_env)
        machine = read_pe_machine(exe)
        if machine != 0xAA64:
            raise RuntimeError(f"Probe {exe_name} is not ARM64 (0xAA64), got 0x{machine:04X}")
        probes_manifest[exe_name] = sha256_file(exe)
    return probes_manifest


def stage_windows_scripts(scripts_dir: Path):
    scripts_dir.mkdir(parents=True, exist_ok=True)
    staged = {}
    for name in WINDOWS_M3_SCRIPTS:
        src = (ROOT / "tools/windows11" / name).resolve(strict=True)
        dst = scripts_dir / name
        shutil.copyfile(src, dst)
        staged[f"scripts/{name}"] = sha256_file(dst)
    return staged


def der(tag: int, data: bytes) -> bytes:
    length = len(data)
    if length < 128:
        prefix = bytes([length])
    else:
        encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
        prefix = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + prefix + data


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sign_qcdxkm8750_package(build_dir: Path, dst_driver_dir: Path, sign_tmp: Path, env_root: Path):
    wheel = env_root / "diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl"
    if str(wheel) not in sys.path:
        sys.path.insert(0, str(wheel))
    from asn1crypto import algos, core
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12

    dst_driver_dir.mkdir(parents=True, exist_ok=True)
    sign_tmp.mkdir(parents=True, exist_ok=True)

    # Locate local test signing cert & osslsigncode (reuse existing dada-test cert!)
    diag_signing = env_root / "diag-signing"
    pfx = diag_signing / "dada-test.pfx"
    cer = diag_signing / "dada-test.cer"
    ossl = env_root / "native-signing/usr/bin/osslsigncode"
    if not pfx.is_file() or not cer.is_file() or not ossl.is_file():
        raise FileNotFoundError(f"Signing tools/cert not found under {env_root}")

    verifier_path = (ROOT / "tools/verify-dada-test-signatures.py"
                     if (ROOT / "environment/diag-packaging").is_dir()
                     else env_root.parent / "tools/verify-dada-test-signatures.py")
    verifier = load_module("diag_verifier", verifier_path)
    key, certificate, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    priv_pem = sign_tmp / "dada-test-key.pem"
    pub_pem = sign_tmp / "dada-test.pem"
    priv_pem.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    priv_pem.chmod(0o600)
    pub_pem.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    shutil.copyfile(cer, dst_driver_dir / "dada-test.cer")

    flat_files = ["qcdxkm8750.inf", "gen80000_gmu.bin", "gen80000_sqe.fw", "gen80000_aqe.fw"]
    pe_files = ["qcdxkm8750.sys"]

    for name in flat_files:
        shutil.copyfile(build_dir / name, dst_driver_dir / name)

    pe_digests = {}
    for name in pe_files:
        target = dst_driver_dir / name
        run([ossl, "sign", "-certs", pub_pem, "-key", priv_pem, "-h", "sha256",
             "-in", build_dir / name, "-out", target])
        data = target.read_bytes()
        encoded, sha256_digest = verifier.pe_signature(data, "sha256")
        _, indirect = verifier.verify_signed_data(encoded, certificate)
        if algos.DigestInfo.load(indirect[1].dump())["digest"].native != sha256_digest:
            raise ValueError("Signed PE Authenticode digest mismatch: " + name)
        sha1_digest = verifier.pe_signature(data, "sha1")[1]
        pe_digests[name] = (sha1_digest, sha256_digest)

    def oid_der(value):
        return core.ObjectIdentifier(value).dump()

    def attr(value, data):
        return der(0x30, oid_der(value) + der(0x31, data))

    def name_value(name, value):
        data = (core.BMPString(name).dump() + core.Integer(0x10010001).dump() +
                core.OctetString((value + "\0").encode("utf-16le")).dump())
        return attr("1.3.6.1.4.1.311.12.2.1", der(0x30, data))

    def member(name, digest, indirect_data, pe_image):
        values = [name_value("File", name), name_value("OSAttr", "2:10.0"),
                  attr("1.3.6.1.4.1.311.12.2.3", bytes([0x80 if pe_image else 0x82, 0])),
                  attr("1.3.6.1.4.1.311.2.1.4", indirect_data)]
        return der(0x30, core.OctetString(digest).dump() + der(0x31, b"".join(sorted(values))))

    flat_data = der(0x30, oid_der("1.3.6.1.4.1.311.2.1.25") + bytes.fromhex("a2028000"))
    pe_data = der(0x30, oid_der("1.3.6.1.4.1.311.2.1.15") +
                  der(0x30, bytes.fromhex("03020000a004a2028000")))

    def sip_indirect(data, algorithm, digest):
        return der(0x30, data + algos.DigestInfo({
            "digest_algorithm": {"algorithm": algorithm, "parameters": core.Null()},
            "digest": digest}).dump())

    members = []
    expected_digests = []
    for name in flat_files:
        raw = (dst_driver_dir / name).read_bytes()
        for algorithm, digest in (("sha1", hashlib.sha1(raw).digest()), ("sha256", hashlib.sha256(raw).digest())):
            members.append((digest, member(name, digest, sip_indirect(flat_data, algorithm, digest), False)))
            expected_digests.append(digest)
    for name in pe_files:
        sha1_digest, sha256_digest = pe_digests[name]
        for algorithm, digest in (("sha1", sha1_digest), ("sha256", sha256_digest)):
            members.append((digest, member(name, digest, sip_indirect(pe_data, algorithm, digest), True)))
            expected_digests.append(digest)

    members.sort()
    ctl = der(0x30,
              der(0x30, oid_der("1.3.6.1.4.1.311.12.1.1")) +
              core.OctetString(uuid.uuid4().bytes_le).dump() +
              core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump() +
              der(0x30, oid_der("1.3.6.1.4.1.311.12.1.3") + core.Null().dump()) +
              der(0x30, b"".join(encoded for _, encoded in members)))
    unsigned = sign_tmp / "qcdxkm8750-unsigned.cat"
    encapsulated = der(0x30, oid_der("1.3.6.1.4.1.311.10.1") + der(0xA0, ctl))
    signed = der(0x30, core.Integer(1).dump() + der(0x31, b"") + encapsulated + der(0x31, b""))
    unsigned.write_bytes(der(0x30, oid_der("1.2.840.113549.1.7.2") + der(0xA0, signed)))

    catalog = dst_driver_dir / "qcdxkm8750.cat"
    run([ossl, "sign", "-certs", pub_pem, "-key", priv_pem, "-h", "sha256", "-in", unsigned, "-out", catalog])

    cat_oid, cat = verifier.verify_signed_data(catalog.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != "1.3.6.1.4.1.311.10.1" or sorted(actual) != sorted(expected_digests):
        raise ValueError("Catalog membership verification failed for qcdxkm8750.cat")

    priv_pem.unlink(missing_ok=True)
    result = {
        "qcdxkm8750.sys": sha256_file(dst_driver_dir / "qcdxkm8750.sys"),
        "qcdxkm8750.cat": sha256_file(catalog),
        "qcdxkm8750.inf": sha256_file(dst_driver_dir / "qcdxkm8750.inf"),
        "dada-test.cer": sha256_file(dst_driver_dir / "dada-test.cer"),
    }
    for fw_name in ("gen80000_gmu.bin", "gen80000_sqe.fw", "gen80000_aqe.fw"):
        result[fw_name] = sha256_file(dst_driver_dir / fw_name)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, default=Path("/mnt/d/Windows Kits/10"))
    parser.add_argument("--sdk", type=Path, default=MAIN_ENV / "windows-driver-kit/sdk")
    parser.add_argument("--env-root", type=Path, default=MAIN_ENV)
    parser.add_argument("--kernel", type=Path,
                        default=_default_path("artifacts/dada-windows-update-20261124/ntoskrnl.exe"))
    parser.add_argument("--stock-zap", type=Path,
                        default=_default_path("reference/dada_linux/firmware/qcom/gen80000_zap.mbn"))
    parser.add_argument("--official-driver", type=Path,
                        default=_default_path("reference/Qualcomm_Adreno_DriVer/Qualcomm_Adreno_Driver-v2026.10.1.exe"))
    parser.add_argument("--umd-dir", type=Path, default=None,
                        help="Use a complete local user-mode release directory (qcdx11/12, qcvk, compiler, "
                             "adreno_utils, libgsluser) instead of the qcdx8480 files from --official-driver")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/m3-qcdxkm8750-stage")
    parser.add_argument("--skip-sign", action="store_true", help="Skip Authenticode/catalog signing")
    args = parser.parse_args()

    out = args.output.resolve()
    out.relative_to(ROOT / "artifacts")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    kmd_build = out / "_kmd_build"
    tmp_dir = out / "_tmp"
    driver_dir = out / "driver"
    vulkan_dir = out / "vulkan"
    system32_dir = out / "system32"
    wow64_dir = out / "wow64"
    tools_dir = out / "tools"
    scripts_dir = out / "scripts"
    tmp_dir.mkdir()

    print("[1/6] Building open-source qcdxkm8750.sys (.98+)...")
    run([
        sys.executable, ROOT / "tools/build-dada-accelerators.py",
        "--kit", args.kit,
        "--sdk", args.sdk,
        "--kernel", args.kernel,
        "--stock-zap", args.stock_zap,
        "--allow-device-stock-firmware",
        "--output", kmd_build,
        "qcdxkm8750",
    ])

    if args.skip_sign:
        print("[2/6] Copying unsigned qcdxkm8750 driver files (--skip-sign)...")
        driver_dir.mkdir(parents=True)
        signed_hashes = {}
        for fn in ("qcdxkm8750.sys", "qcdxkm8750.inf", "gen80000_gmu.bin", "gen80000_sqe.fw", "gen80000_aqe.fw"):
            shutil.copyfile(kmd_build / fn, driver_dir / fn)
            signed_hashes[fn] = sha256_file(driver_dir / fn)
    else:
        print("[2/6] Test-signing qcdxkm8750.sys and generating qcdxkm8750.cat...")
        signed_hashes = sign_qcdxkm8750_package(kmd_build, driver_dir, tmp_dir / "sign", args.env_root)
    shutil.copyfile(kmd_build / "build.json", driver_dir / "build.json")
    signed_hashes["build.json"] = sha256_file(driver_dir / "build.json")

    print("[3/6] Extracting untouched 181.0 Vulkan, OpenCL, System32 UMDs (*_qcom.*) & WoW64 files...")
    official_vulkan_hashes, official_opencl_hashes, system32_hashes, wow64_hashes = extract_official_bundle(
        args.official_driver, vulkan_dir, system32_dir, wow64_dir
    )
    umd_hashes = {}
    if args.umd_dir is not None:
        print(f"[3b/6] Overriding user-mode bundle from {args.umd_dir}...")
        umd_hashes = override_umd_from_dir(args.umd_dir.resolve(strict=True), vulkan_dir, system32_dir, wow64_dir)

    print("[4/6] Building Vulkan compat layers & diagnostic tools (QcdxTraceDump/TeMon/PanelCtl/GpuMon)...")
    vulkan_x64_dir, vulkan_extra_hashes, vulkan_x64_hashes, tools_hashes = build_user_tools(
        args.sdk, args.kit, vulkan_dir, tmp_dir
    )

    print("[5/6] Building all 5 true ARM64X proxies (libgsluser, qcgpu, qcdx12, qcdxdml, qcdxsd)...")
    proxies_manifest, gsl_export_count = build_arm64x_proxies(
        args.env_root, vulkan_dir, vulkan_x64_dir, system32_dir, tmp_dir
    )

    print("[5b/6] Building open-source oneVPL Iris VPU35 encoder plugin (libmfx64-gen.dll)...")
    vpl_out = tmp_dir / "qcom-vpl-iris"
    run([
        sys.executable, ROOT / "tools/build-qcom-vpl-iris.py",
        "--env-root", args.env_root,
        "--out-dir", vpl_out,
    ])
    for vpl_name in ("libmfx64-gen.dll", "libmfx64-gen_arm64.dll"):
        vpl_dll = vpl_out / vpl_name
        if vpl_dll.is_file():
            shutil.copyfile(vpl_dll, system32_dir / vpl_name)
            system32_hashes[vpl_name] = sha256_file(system32_dir / vpl_name)

    print("[6/6] Building 5 standalone ARM64 probes & staging Windows M3 scripts...")
    probes_hashes = build_arm64_probes(args.env_root, args.kit, tools_dir, tmp_dir)
    scripts_hashes = stage_windows_scripts(scripts_dir)

    (out / "switch_to_qcdxkm8750.ps1").write_text(SWITCH_PS1, encoding="utf-8")
    (out / "rollback_to_dada_adreno.ps1").write_text(ROLLBACK_PS1, encoding="utf-8")

    # Remove intermediate build/tmp directories so stage folder is clean for scp to C:\Dada\M3\
    shutil.rmtree(kmd_build)
    shutil.rmtree(tmp_dir)

    manifest = {
        "driver": signed_hashes,
        "officialVulkan": official_vulkan_hashes,
        "officialOpenCL": official_opencl_hashes,
        "officialWow64": wow64_hashes,
        "system32": system32_hashes,
        "vulkan": vulkan_extra_hashes,
        "vulkan_x64": vulkan_x64_hashes,
        "umdDirOverride": {"source": str(args.umd_dir) if args.umd_dir else None, "files": umd_hashes},
        "proxy": {
            "libgsluser.dll": proxies_manifest["vulkan/libgsluser.dll"]["sha256"],
            "forwardedExports": gsl_export_count,
            "targetChipId": "0x44050001",
            "targetGmemBytes": "0x00C00000",
        },
        "proxies": proxies_manifest,
        "tools": tools_hashes,
        "probes": probes_hashes,
        "scripts": scripts_hashes,
    }
    (out / "stage_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"OK: M3 staging bundle ready at {out} (5 ARM64X proxies, {gsl_export_count} libgsluser exports, 5 ARM64 probes, 3 scripts)")


if __name__ == "__main__":
    main()
