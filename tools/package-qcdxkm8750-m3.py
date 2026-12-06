#!/usr/bin/env python3
"""Build, sign, and stage the M3 qcdxkm8750 + official Adreno Vulkan test bundle.

All closed-source Qualcomm user-mode files are extracted at packaging time from
the user's local official Qualcomm_Adreno_Driver-v2026.10.1.exe (or payload.zip)
directly into artifacts/ (gitignored) — nothing closed-source is ever committed.
"""

import argparse
import datetime
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MAIN_ENV = Path("/home/night/AI/Codex/WOA/xiaomi15-woa/environment")
KIT_VER = "10.0.26100.0"

OFFICIAL_VULKAN_FILES = (
    ("qcdx8480\\qcvkarm64xum.dll", "qcvkarm64xum.dll"),
    ("qcdx8480\\qcvkarm64xcompiler.dll", "qcvkarm64xcompiler.dll"),
    ("qcdx8480\\qcgpuarm64xcompilercore.DLL", "qcgpuarm64xcompilercore.DLL"),
    ("qcdx8480\\adreno_utils.dll", "adreno_utils.dll"),
    ("qcdx8480\\libgsluser.dll", "libgsluser_qcom.dll"),
    ("qcdx8480\\qcvk_icd_arm64x.json", "qcvk_icd_arm64x.json"),
    ("qcdx8480\\vulkan-1.dll", "vulkan-1.dll"),
    ("qcdx8480\\vulkaninfo.exe", "vulkaninfo.exe"),
)

# Matching 32-bit x86 (SysWOW64) and CHPE (SyChpe32) D3D11/D3D12 UMDs from the same
# official Qualcomm qcdx8480 release (renamed in SyChpe32 per qcdx8480.inf lines 655-660).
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

SWITCH_PS1 = r"""param(
    [switch]$SkipVulkanInfo
)
$ErrorActionPreference = 'Stop'
$Base = Split-Path -Parent $MyInvocation.MyCommand.Path
$DriverInf = Join-Path $Base 'driver\qcdxkm8750.inf'
$VulkanDir = Join-Path $Base 'vulkan'
$TraceExe = Join-Path $VulkanDir 'QcdxTraceDump.exe'
$VulkanInfo = Join-Path $VulkanDir 'vulkaninfo.exe'
$IcdJson = Join-Path $VulkanDir 'qcvk_icd_arm64x.json'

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


def run(argv):
    res = subprocess.run([str(x) for x in argv], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(map(str, argv))}\n{res.stdout}\n{res.stderr}")
    return res.stdout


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
    funcs_rva, names_rva, ords_rva = struct.unpack_from("<III", data, exp_off + 28)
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


def extract_official_files(source_path: Path, dst_dir: Path, file_map):
    dst_dir.mkdir(parents=True, exist_ok=True)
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
    extracted = {}
    with zipfile.ZipFile(io.BytesIO(zf_bytes)) as zf:
        lookup = {m.lower().replace("/", "\\"): m for m in zf.namelist()}
        for member_key, out_rel in file_map:
            real_member = lookup.get(member_key.lower())
            if not real_member:
                raise KeyError(f"Missing official member {member_key} in {source_path}")
            out_path = dst_dir / out_rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(zf.read(real_member))
            extracted[out_rel] = sha256_file(out_path)
    return extracted


def extract_official_vulkan(source_path: Path, dst_dir: Path):
    return extract_official_files(source_path, dst_dir, OFFICIAL_VULKAN_FILES)


def extract_official_wow64(source_path: Path, dst_dir: Path):
    return extract_official_files(source_path, dst_dir, OFFICIAL_WOW64_FILES)


UMD_DIR_OVERRIDE_FILES = (
    ("qcvkarm64xum.dll", "qcvkarm64xum.dll"),
    ("qcvkarm64xcompiler.dll", "qcvkarm64xcompiler.dll"),
    ("qcgpuarm64xcompilercore.dll", "qcgpuarm64xcompilercore.DLL"),
    ("adreno_utils.dll", "adreno_utils.dll"),
    ("libgsluser.dll", "libgsluser_qcom.dll"),
    ("qcdx11arm64xum.dll", "qcdx11arm64xum.dll"),
    ("qcdx12arm64xum.dll", "qcdx12arm64xum.dll"),
)


def override_umd_from_dir(umd_dir: Path, dst_dir: Path, wow64_dir: Path = None):
    """Replace the user-mode bundle with one consistent local release (e.g. SM8750 32.0.141.366).

    Files are copied byte-for-byte into artifacts/ (gitignored); nothing closed-source is committed.
    """
    lookup = {p.name.lower(): p for p in umd_dir.iterdir() if p.is_file()}
    copied = {}
    for src_name, out_name in UMD_DIR_OVERRIDE_FILES:
        src = lookup.get(src_name.lower())
        if src is None:
            raise FileNotFoundError(f"Missing {src_name} in --umd-dir {umd_dir}")
        for stale in dst_dir.iterdir():
            if stale.name.lower() == out_name.lower():
                stale.unlink()
        out_path = dst_dir / out_name
        shutil.copyfile(src, out_path)
        copied[out_name] = sha256_file(out_path)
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

    # 2. Generate exact 228-export forwarding .def from official libgsluser_qcom.dll
    nfuncs, exports = list_pe_exports(vulkan_dir / "libgsluser_qcom.dll")
    intercepted = {"gsl_library_open", "gsl_device_getinfo", "gsl_device_getinfo_ext"}
    def_lines = ["LIBRARY libgsluser.dll", "EXPORTS"]
    for _ordv, name in exports:
        if name in intercepted:
            def_lines.append(f"    {name}")
        else:
            def_lines.append(f"    {name}=libgsluser_qcom.{name}")
    proxy_def = build_tmp / "libgsluser_proxy.def"
    proxy_def.write_text("\n".join(def_lines) + "\n")

    # 3. Compile & link ARM64 + x64 libgsluser.dll forwarding proxies and Vulkan compat layers
    proxy_src = ROOT / "tools/qcdx_m3/gsl_proxy.c"
    layer_src = ROOT / "tools/qcdx_m3/qcdx_vk_layer.c"
    vulkan_x64_dir = vulkan_dir.parent / "vulkan_x64"
    vulkan_x64_dir.mkdir(parents=True, exist_ok=True)
    for fn in ("qcvkarm64xum.dll", "qcvkarm64xcompiler.dll", "qcgpuarm64xcompilercore.DLL",
               "adreno_utils.dll", "libgsluser_qcom.dll", "vulkan-1.dll"):
        shutil.copyfile(vulkan_dir / fn, vulkan_x64_dir / fn)

    proxy_dll = vulkan_dir / "libgsluser.dll"
    for target, machine, k32_lib, dst_dir, arch_tag in (
        ("aarch64-windows-msvc", "arm64", build_tmp / "kernel32.lib", vulkan_dir, "arm64"),
        ("x86_64-windows-msvc", "x64", build_tmp / "kernel32_x64.lib", vulkan_x64_dir, "x64"),
    ):
        p_obj = build_tmp / f"gsl_proxy_{arch_tag}.obj"
        p_dll = dst_dir / "libgsluser.dll"
        run(["clang-18", f"--target={target}"] + freestanding_cc + ["-c", proxy_src, "-o", p_obj])
        run([
            "lld-link-18", p_obj, k32_lib,
            f"/def:{proxy_def}", "/dll", "/entry:DllMain", "/subsystem:windows",
            "/nodefaultlib", f"/machine:{machine}", "/dynamicbase", "/nxcompat",
            "/timestamp:0", f"/implib:{build_tmp / f'libgsluser_proxy_{arch_tag}.lib'}",
            f"/out:{p_dll}",
        ])
        out_nfuncs, out_exports = list_pe_exports(p_dll)
        if out_exports != exports:
            raise RuntimeError(f"Proxy export mismatch ({arch_tag}): {len(out_exports)} vs {len(exports)} (nfuncs={nfuncs}/{out_nfuncs})")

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
        (dst_dir / f"qcdx_vk_layer_{arch_tag}.json").write_text(json.dumps({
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

    (vulkan_x64_dir / "qcvk_icd_x64.json").write_text(json.dumps({
        "file_format_version": "1.0.0",
        "ICD": {
            "library_path": r"C:\Dada\M3\vulkan_x64\qcvkarm64xum.dll",
            "api_version": "1.4.351",
        },
    }, indent=2) + "\n")

    # 4. Compile & link ARM64 QcdxTraceDump.exe & QcdxTeMon.exe
    trace_src = ROOT / "tools/qcdx_m3/qcdx_trace_dump.c"
    trace_obj = build_tmp / "qcdx_trace_dump.obj"
    trace_exe = vulkan_dir / "QcdxTraceDump.exe"
    wddm_inc = ROOT / "sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm"
    run(common_cc + [f"-I{wddm_inc}", "-c", trace_src, "-o", trace_obj])
    run([
        "lld-link-18", trace_obj, build_tmp / "kernel32.lib", build_tmp / "gdi32.lib",
        "/entry:mainCRTStartup", "/subsystem:console",
        "/nodefaultlib", "/machine:arm64", "/dynamicbase", "/nxcompat",
        "/timestamp:0", f"/out:{trace_exe}",
    ])

    temon_src = ROOT / "tools/qcdx_m3/qcdx_te_mon.c"
    temon_obj = build_tmp / "qcdx_te_mon.obj"
    temon_exe = vulkan_dir / "QcdxTeMon.exe"
    run(common_cc + [f"-I{wddm_inc}", "-c", temon_src, "-o", temon_obj])
    run([
        "lld-link-18", temon_obj, build_tmp / "kernel32.lib", build_tmp / "gdi32.lib",
        "/entry:mainCRTStartup", "/subsystem:console",
        "/nodefaultlib", "/machine:arm64", "/dynamicbase", "/nxcompat",
        "/timestamp:0", f"/out:{temon_exe}",
    ])

    pctl_src = ROOT / "tools/qcdx_m3/qcdx_panel_ctl.c"
    pctl_obj = build_tmp / "qcdx_panel_ctl.obj"
    pctl_exe = vulkan_dir / "QcdxPanelCtl.exe"
    run(common_cc + [f"-I{wddm_inc}", "-c", pctl_src, "-o", pctl_obj])
    run([
        "lld-link-18", pctl_obj, build_tmp / "kernel32.lib",
        "/entry:mainCRTStartup", "/subsystem:console",
        "/nodefaultlib", "/machine:arm64", "/dynamicbase", "/nxcompat",
        "/timestamp:0", f"/out:{pctl_exe}",
    ])

    gmon_src = ROOT / "tools/qcdx_m3/qcdx_gpu_mon.c"
    gmon_obj = build_tmp / "qcdx_gpu_mon.obj"
    gmon_exe = vulkan_dir / "QcdxGpuMon.exe"
    run(common_cc + [f"-I{wddm_inc}", "-c", gmon_src, "-o", gmon_obj])
    run([
        "lld-link-18", gmon_obj, build_tmp / "kernel32.lib", build_tmp / "gdi32.lib",
        "/entry:mainCRTStartup", "/subsystem:console",
        "/nodefaultlib", "/machine:arm64", "/dynamicbase", "/nxcompat",
        "/timestamp:0", f"/out:{gmon_exe}",
    ])
    return proxy_dll, trace_exe, len(out_exports)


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

    # Clean up temporary private key copy
    priv_pem.unlink(missing_ok=True)
    return {
        "qcdxkm8750.sys": sha256_file(dst_driver_dir / "qcdxkm8750.sys"),
        "qcdxkm8750.cat": sha256_file(catalog),
        "qcdxkm8750.inf": sha256_file(dst_driver_dir / "qcdxkm8750.inf"),
        "dada-test.cer": sha256_file(dst_driver_dir / "dada-test.cer"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, default=Path("/mnt/d/Windows Kits/10"))
    parser.add_argument("--sdk", type=Path, default=MAIN_ENV / "windows-driver-kit/sdk")
    parser.add_argument("--env-root", type=Path, default=MAIN_ENV)
    parser.add_argument("--kernel", type=Path,
                        default=Path("/home/night/AI/Codex/WOA/xiaomi15-woa/artifacts/dada-windows-update-20261124/ntoskrnl.exe"))
    parser.add_argument("--stock-zap", type=Path,
                        default=Path("/home/night/AI/Codex/WOA/xiaomi15-woa/reference/dada_linux/firmware/qcom/gen80000_zap.mbn"))
    parser.add_argument("--official-driver", type=Path,
                        default=Path("/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/Qualcomm_Adreno_Driver-v2026.10.1.exe"))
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
    tmp_dir.mkdir()

    print("[1/4] Building open-source qcdxkm8750.sys...")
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
        print("[2/4] Copying unsigned qcdxkm8750 driver files (--skip-sign)...")
        driver_dir.mkdir(parents=True)
        signed_hashes = {}
        for fn in ("qcdxkm8750.sys", "qcdxkm8750.inf", "gen80000_gmu.bin", "gen80000_sqe.fw", "gen80000_aqe.fw"):
            shutil.copyfile(kmd_build / fn, driver_dir / fn)
            signed_hashes[fn] = sha256_file(driver_dir / fn)
    else:
        print("[2/4] Test-signing qcdxkm8750.sys and generating qcdxkm8750.cat...")
        signed_hashes = sign_qcdxkm8750_package(kmd_build, driver_dir, tmp_dir / "sign", args.env_root)
    shutil.copyfile(kmd_build / "build.json", driver_dir / "build.json")

    print(f"[3/4] Extracting {len(OFFICIAL_VULKAN_FILES)} official Qualcomm Vulkan files + {len(OFFICIAL_WOW64_FILES)} WoW64 x86/CHPE files (untouched)...")
    official_hashes = extract_official_vulkan(args.official_driver, vulkan_dir)
    wow64_hashes = extract_official_wow64(args.official_driver, out / "wow64")
    umd_hashes = {}
    if args.umd_dir is not None:
        print(f"[3b/4] Overriding user-mode bundle from {args.umd_dir}...")
        umd_hashes = override_umd_from_dir(args.umd_dir.resolve(strict=True), vulkan_dir, out / "wow64")

    print("[4/4] Building ARM64 libgsluser.dll A830 forwarding proxy & QcdxTraceDump.exe...")
    proxy_dll, trace_exe, export_count = build_user_tools(args.sdk, args.kit, vulkan_dir, tmp_dir)

    (out / "switch_to_qcdxkm8750.ps1").write_text(SWITCH_PS1, encoding="utf-8")
    (out / "rollback_to_dada_adreno.ps1").write_text(ROLLBACK_PS1, encoding="utf-8")

    # Remove intermediate build/tmp directories so stage folder is clean for scp to C:\Dada\M3\
    shutil.rmtree(kmd_build)
    shutil.rmtree(tmp_dir)

    manifest = {
        "driver": signed_hashes,
        "officialVulkan": official_hashes,
        "officialWow64": wow64_hashes,
        "umdDirOverride": {"source": str(args.umd_dir) if args.umd_dir else None, "files": umd_hashes},
        "proxy": {
            "libgsluser.dll": sha256_file(proxy_dll),
            "forwardedExports": export_count,
            "targetChipId": "0x44050001",
            "targetGmemBytes": "0x00C00000",
        },
        "tools": {
            "QcdxTraceDump.exe": sha256_file(trace_exe),
        },
    }
    (out / "stage_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"OK: M3 staging bundle ready at {out} ({export_count} libgsluser exports forwarded)")


if __name__ == "__main__":
    main()
