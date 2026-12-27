#!/usr/bin/env python3
"""Build open-source oneVPL runtime plugin (libmfx64-gen.dll) for SM8750 Iris VPU35.

Builds x64 (for Windows x64 apps like Sunshine under Prism) and ARM64 (for native ARM64 apps)
DLLs from tools/qcdx_m3/qcom_vpl_iris.c using clang-20 + lld-link + Windows SDK 10.0.26100.0.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MAIN_ENV = Path("/home/night/AI/Codex/WOA/xiaomi15-woa/environment")
MSVC_VER = "14.44.35207"
DEFAULT_VPL_INC = ROOT / "tools/qcdx_m3/vpl_headers/vpl"

EXPORTS = (
    "MFXQueryImplsDescription", "MFXReleaseImplDescription",
    "MFXInitialize", "MFXInit", "MFXInitEx", "MFXClose",
    "MFXQueryIMPL", "MFXQueryVersion",
    "MFXJoinSession", "MFXDisjoinSession", "MFXCloneSession",
    "MFXSetPriority", "MFXGetPriority",
    "MFXVideoCORE_SetFrameAllocator", "MFXVideoCORE_SetHandle", "MFXVideoCORE_GetHandle",
    "MFXVideoCORE_QueryPlatform", "MFXVideoCORE_SyncOperation",
    "MFXVideoENCODE_Query", "MFXVideoENCODE_QueryIOSurf", "MFXVideoENCODE_Init",
    "MFXVideoENCODE_Reset", "MFXVideoENCODE_Close", "MFXVideoENCODE_GetVideoParam",
    "MFXVideoENCODE_GetEncodeStat", "MFXVideoENCODE_EncodeFrameAsync",
    "MFXVideoDECODE_Query", "MFXVideoDECODE_QueryIOSurf", "MFXVideoDECODE_Init",
    "MFXVideoDECODE_Reset", "MFXVideoDECODE_Close", "MFXVideoDECODE_GetVideoParam",
    "MFXVideoDECODE_GetDecodeStat", "MFXVideoDECODE_SetSkipMode", "MFXVideoDECODE_GetPayload",
    "MFXVideoDECODE_DecodeHeader", "MFXVideoDECODE_DecodeFrameAsync",
    "MFXVideoVPP_Query", "MFXVideoVPP_QueryIOSurf", "MFXVideoVPP_Init",
    "MFXVideoVPP_Reset", "MFXVideoVPP_Close", "MFXVideoVPP_GetVideoParam",
    "MFXVideoVPP_GetVPPStat", "MFXVideoVPP_RunFrameVPPAsync", "MFXVideoVPP_ProcessFrameAsync",
    "MFXMemory_GetSurfaceForVPP", "MFXMemory_GetSurfaceForVPPOut",
    "MFXMemory_GetSurfaceForDecode", "MFXMemory_GetSurfaceForEncode",
    "MFXVideoDECODE_VPP_Init", "MFXVideoDECODE_VPP_DecodeFrameAsync",
    "MFXVideoDECODE_VPP_Reset", "MFXVideoDECODE_VPP_GetChannelParam", "MFXVideoDECODE_VPP_Close",
)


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


def run(argv, env=None):
    res = subprocess.run([str(x) for x in argv], capture_output=True, text=True, env=env)
    if res.returncode != 0:
        raise RuntimeError(f"Failed ({res.returncode}): {' '.join(map(str, argv))}\n{res.stdout}\n{res.stderr}")
    return res.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-root", type=Path, default=MAIN_ENV)
    parser.add_argument("--vpl-headers", type=Path, default=DEFAULT_VPL_INC)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "artifacts/qcom-vpl-iris")
    args = parser.parse_args()

    env_root = args.env_root.resolve(strict=True)
    vpl_headers = args.vpl_headers.resolve(strict=True)
    out_dir = args.out_dir.resolve()
    tmp_dir = out_dir / "build"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    mesa_tc = env_root / "accelerators/mesa-toolchain"
    clang20 = next((p for p in (
        env_root / "llvm20-root/usr/bin/clang-20",
        mesa_tc / "llvm20-verified/usr/bin/clang-20",
        Path("/usr/bin/clang-20"),
    ) if p.is_file()), None)
    lld_link = next((p for p in (
        env_root / "mesa-bin/lld-link",
        mesa_tc / "llvm20-verified/usr/bin/lld-link-20",
        Path("/usr/bin/lld-link-20"),
    ) if p.is_file()), None)
    if not clang20 or not lld_link:
        raise FileNotFoundError(f"Missing clang-20 ({clang20}) or lld-link-20 ({lld_link})")
    tool_env = os.environ.copy()
    ld_dirs = [str(d) for d in (mesa_tc / "llvm20-verified/usr/lib/x86_64-linux-gnu", env_root / "llvm20-root/usr/lib/x86_64-linux-gnu") if d.is_dir()]
    if ld_dirs:
        prev = tool_env.get("LD_LIBRARY_PATH", "")
        tool_env["LD_LIBRARY_PATH"] = ":".join(ld_dirs + ([prev] if prev else []))

    sdk_inc = next((p for p in (
        env_root / "sdk-arm64/sdk-include",
        env_root / "windows-driver-kit/sdk/c/Include/10.0.26100.0",
    ) if p.is_dir()), None)
    msvc_root = next((p for p in (
        env_root / f"msvc-arm64/Contents/VC/Tools/MSVC/{MSVC_VER}",
        mesa_tc / "msvc",
    ) if p.is_dir()), None)
    if not sdk_inc or not msvc_root:
        raise FileNotFoundError(f"Missing sdk_inc ({sdk_inc}) or msvc_root ({msvc_root})")
    msvc_inc = msvc_root / "include"
    sdk_arm64_lib = next((p for p in (env_root / "sdk-arm64/libs", mesa_tc / "sdk-lib") if p.is_dir()), None)

    vpl_inc_root = tmp_dir / "vpl_inc"
    vpl_inc_root.mkdir(parents=True, exist_ok=True)
    vpl_link = vpl_inc_root / "vpl"
    if not vpl_link.exists():
        os.symlink(str(vpl_headers), str(vpl_link))

    vfs_path = tmp_dir / "vfs.json"
    build_vfs_overlay([sdk_inc / "ucrt", sdk_inc / "shared", sdk_inc / "um"], vfs_path)

    def_path = tmp_dir / "libmfx64-gen.def"
    def_path.write_text("LIBRARY libmfx64-gen.dll\nEXPORTS\n" + "\n".join(f"    {e}" for e in EXPORTS) + "\n")

    src = (ROOT / "tools/qcdx_m3/qcom_vpl_iris.c").resolve(strict=True)
    libs = [
        "d3d11.lib", "dxgi.lib", "dxguid.lib", "mfplat.lib", "mfuuid.lib", "ole32.lib",
        "kernel32.lib", "libucrt.lib", "libcmt.lib", "libvcruntime.lib",
    ]

    targets = (
        ("x64", "x86_64-windows-msvc", "x64", env_root / "sdk-x64/libs", msvc_root / "lib/x64", "libmfx64-gen.dll"),
        ("arm64", "aarch64-windows-msvc", "arm64", sdk_arm64_lib, msvc_root / "lib/arm64", "libmfx64-gen_arm64.dll"),
    )

    for tag, triple, machine, sdk_lib, msvc_lib, dll_name in targets:
        if not sdk_lib or not sdk_lib.is_dir() or not msvc_lib.is_dir():
            print(f"[SKIP] {tag:5s} -> missing libs ({sdk_lib}, {msvc_lib})")
            continue
        obj = tmp_dir / f"qcom_vpl_iris_{tag}.obj"
        dll = out_dir / dll_name
        run([
            clang20, f"--target={triple}", "-O2", "-std=c17",
            "-Wall", "-Wextra", "-Werror", "-Wno-unused-const-variable",
            "-DUNICODE", "-D_UNICODE", "-DWIN32_LEAN_AND_MEAN", "-D_CRT_SECURE_NO_WARNINGS",
            "-Xclang", "-ivfsoverlay", "-Xclang", vfs_path,
            "-I", vpl_inc_root,
            "-isystem", sdk_inc / "ucrt",
            "-isystem", sdk_inc / "shared",
            "-isystem", sdk_inc / "um",
            "-isystem", msvc_inc,
            "-c", src, "-o", obj,
        ], env=tool_env)
        run([
            lld_link, "/dll", f"/machine:{machine}", "/dynamicbase", "/nxcompat", "/timestamp:0",
            f"/def:{def_path}",
            f"/libpath:{sdk_lib}", f"/libpath:{msvc_lib}",
            f"/out:{dll}", obj, *libs,
        ], env=tool_env)
        sha = hashlib.sha256(dll.read_bytes()).hexdigest()[:16]
        print(f"[OK] {tag:5s} -> {dll} ({dll.stat().st_size} B, sha256={sha})")


if __name__ == "__main__":
    main()
