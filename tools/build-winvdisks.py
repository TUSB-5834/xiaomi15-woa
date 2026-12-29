#!/usr/bin/env python3
"""Cross-compile and test-sign AuxiliaryOS/winvdisks ARM64 drivers + wvdctl.exe on Linux."""
import argparse
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = Path("/home/night/AI/Codex/WOA/winvdisks")
DEFAULT_KIT = Path("/mnt/d/Windows Kits/10")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def der(tag: int, data: bytes) -> bytes:
    n = len(data)
    if n < 128:
        prefix = bytes([n])
    else:
        enc = n.to_bytes((n.bit_length() + 7) // 8, "big")
        prefix = bytes([0x80 | len(enc)]) + enc
    return bytes([tag]) + prefix + data


def vfs_directory(path: Path) -> dict:
    entries = []
    for item in sorted(path.iterdir()):
        if item.is_dir():
            node = vfs_directory(item)
            node["name"] = item.name
        else:
            node = {"type": "file", "name": item.name, "external-contents": str(item)}
        entries.append(node)
    return {"type": "directory", "name": str(path), "contents": entries}


def verify_arm64_pe(pe_path: Path, is_kernel: bool):
    data = pe_path.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe : pe + 4] != b"PE\0\0" or struct.unpack_from("<H", data, pe + 4)[0] != 0xAA64:
        raise ValueError(f"{pe_path.name} is not ARM64 PE")
    opt = pe + 24
    if is_kernel:
        if struct.unpack_from("<H", data, opt + 68)[0] != 1:
            raise ValueError(f"{pe_path.name} subsystem is not NATIVE")
        if struct.unpack_from("<H", data, opt + 70)[0] & 0x8000:
            raise ValueError(f"{pe_path.name} has TSAWARE flag set")
    sections = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
    for i in range(struct.unpack_from("<H", data, pe + 6)[0]):
        off = sections + 40 * i
        name = data[off : off + 8].rstrip(b"\0")
        if name == b".impcall":
            raise ValueError(f"{pe_path.name} still contains .impcall section")
        if not (struct.unpack_from("<I", data, off + 36)[0] & 0xE0000000):
            raise ValueError(f"{pe_path.name} section {name!r} has no memory permissions")


def run_cmd(argv, cwd=None):
    res = subprocess.run([str(a) for a in argv], cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed ({res.returncode}): {' '.join(map(str, argv))}\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res


def sign_driver_pkg(
    pkg_dir: Path,
    inf_name: str,
    sys_name: str,
    cat_name: str,
    ossl: Path,
    public: Path,
    private: Path,
    certificate,
    verifier,
):
    from asn1crypto import algos, core

    unsigned_sys = pkg_dir / (sys_name + ".unsigned")
    signed_sys = pkg_dir / sys_name
    shutil.move(signed_sys, unsigned_sys)
    run_cmd([ossl, "sign", "-certs", public, "-key", private, "-h", "sha256",
             "-in", unsigned_sys, "-out", signed_sys])
    unsigned_sys.unlink()

    encoded, driver_digest = verifier.pe_signature(signed_sys.read_bytes())
    _, indirect = verifier.verify_signed_data(encoded, certificate)
    digest_info = algos.DigestInfo.load(indirect[1].dump())
    if digest_info["digest"].native != driver_digest:
        raise ValueError(f"Authenticode digest mismatch on {sys_name}")

    inf_path = pkg_dir / inf_name
    inf_digest = hashlib.sha256(inf_path.read_bytes()).digest()
    driver_sha1 = verifier.pe_signature(signed_sys.read_bytes(), "sha1")[1]
    inf_sha1 = hashlib.sha1(inf_path.read_bytes()).digest()

    def oid_der(val):
        return core.ObjectIdentifier(val).dump()

    def attr(val, data):
        return der(0x30, oid_der(val) + der(0x31, data))

    def name_value(name, val):
        data = (
            core.BMPString(name).dump()
            + core.Integer(0x10010001).dump()
            + core.OctetString((val + "\0").encode("utf-16le")).dump()
        )
        return attr("1.3.6.1.4.1.311.12.2.1", der(0x30, data))

    def member(name, digest, indirect_data, pe_image):
        values = [
            name_value("File", name),
            name_value("OSAttr", "2:10.0"),
            attr("1.3.6.1.4.1.311.12.2.3", bytes([0x80 if pe_image else 0x82, 0])),
            attr("1.3.6.1.4.1.311.2.1.4", indirect_data),
        ]
        return der(0x30, core.OctetString(digest).dump() + der(0x31, b"".join(sorted(values))))

    flat_data = der(0x30, oid_der("1.3.6.1.4.1.311.2.1.25") + bytes.fromhex("a2028000"))
    pe_data = der(
        0x30,
        oid_der("1.3.6.1.4.1.311.2.1.15")
        + der(0x30, bytes.fromhex("03020000a004a2028000")),
    )

    def sip_indirect(data, alg, digest):
        return der(
            0x30,
            data
            + algos.DigestInfo(
                {
                    "digest_algorithm": {"algorithm": alg, "parameters": core.Null()},
                    "digest": digest,
                }
            ).dump(),
        )

    members = []
    for alg, i_h, s_h in (("sha1", inf_sha1, driver_sha1), ("sha256", inf_digest, driver_digest)):
        members += [
            (i_h, member(inf_name, i_h, sip_indirect(flat_data, alg, i_h), False)),
            (s_h, member(sys_name, s_h, sip_indirect(pe_data, alg, s_h), True)),
        ]
    members.sort()
    ctl = der(
        0x30,
        der(0x30, oid_der("1.3.6.1.4.1.311.12.1.1"))
        + core.OctetString(uuid.uuid4().bytes_le).dump()
        + core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump()
        + der(0x30, oid_der("1.3.6.1.4.1.311.12.1.3") + core.Null().dump())
        + der(0x30, b"".join(m for _, m in members)),
    )
    encap = der(0x30, oid_der("1.3.6.1.4.1.311.10.1") + der(0xA0, ctl))
    signed_data = der(0x30, core.Integer(1).dump() + der(0x31, b"") + encap + der(0x31, b""))
    unsigned_cat = pkg_dir / (cat_name + ".unsigned")
    unsigned_cat.write_bytes(der(0x30, oid_der("1.2.840.113549.1.7.2") + der(0xA0, signed_data)))

    cat_path = pkg_dir / cat_name
    run_cmd([ossl, "sign", "-certs", public, "-key", private, "-h", "sha256",
             "-in", unsigned_cat, "-out", cat_path])
    unsigned_cat.unlink()

    cat_oid, cat = verifier.verify_signed_data(cat_path.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != "1.3.6.1.4.1.311.10.1" or sorted(actual) != sorted(
        [inf_digest, driver_digest, inf_sha1, driver_sha1]
    ):
        raise ValueError(f"Catalog membership mismatch for {cat_name}")

    run_cmd([ossl, "verify", "-CAfile", public, "-in", signed_sys])
    run_cmd([ossl, "verify", "-CAfile", public, "-in", cat_path])
    run_cmd([ossl, "verify", "-CAfile", public, "-catalog", cat_path, "-in", signed_sys])
    print(f"[SIGNED & VERIFIED] {pkg_dir.name}: {sys_name} + {cat_name} + {inf_name}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--kit", type=Path, default=DEFAULT_KIT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    src = args.src.resolve(strict=True)
    kit = args.kit.resolve(strict=True)
    out = args.output.resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    obj_root = out / "obj"
    obj_root.mkdir()

    include = kit / "Include/10.0.26100.0"
    sdk_inc = ROOT / "environment/windows-driver-kit/sdk/c/Include/10.0.26100.0"
    km_lib = kit / "Lib/10.0.26100.0/km/arm64"
    um_sdk = ROOT / "environment/sdk-arm64"

    clang = "/usr/bin/clang-21"
    linker = "/usr/bin/lld-link-21"
    objcopy = "/usr/bin/llvm-objcopy-18"
    dlltool = "/usr/bin/llvm-dlltool-21"
    readobj = "/usr/bin/llvm-readobj-18"
    rc_tool = "/usr/bin/llvm-rc-21"
    builtin_inc = subprocess.check_output([clang, "-print-resource-dir"], text=True).strip() + "/include"

    overlay = obj_root / "sdk-overlay.json"
    overlay.write_text(
        json.dumps(
            {
                "version": 0,
                "case-sensitive": False,
                "roots": [vfs_directory(p) for p in (sdk_inc, include)],
            }
        )
        + "\n"
    )

    # Native ntoskrnl import library & cleaned BufferOverflowFastFailK.lib
    sys.path.insert(0, str(ROOT / "tools"))
    from native_kernel_imports import kernel_import_definition

    export_source = ROOT / "artifacts/dada-windows-update-20261124/ntoskrnl.exe"
    if not export_source.is_file():
        export_source = ROOT / "artifacts/dada-touch-pe-r35/before/ntoskrnl.exe"
    nt_exports = subprocess.check_output([readobj, "--coff-exports", str(export_source)], text=True)
    export_names = re.findall(r"^  Name: (.+)$", nt_exports, re.MULTILINE)
    nt_def = obj_root / "ntoskrnl.def"
    nt_def.write_text(kernel_import_definition(export_names, km_lib / "ntoskrnl.lib"))
    nt_lib = obj_root / "ntoskrnl-native.lib"
    run_cmd([dlltool, "-m", "arm64", "-d", nt_def, "-l", nt_lib])

    bo_lib = obj_root / "BufferOverflowFastFailK.lib"
    run_cmd([objcopy, "--remove-section=.impcall", km_lib / "BufferOverflowFastFailK.lib", bo_lib])

    km_common = [
        clang,
        "--target=aarch64-pc-windows-msvc",
        "-ivfsoverlay",
        str(overlay),
        "-O2",
        "-ffreestanding",
        "-fno-builtin",
        "-nostdinc",
        "-Wno-pragma-pack",
        "-Wno-unknown-pragmas",
        "-Wno-ignored-attributes",
        "-Wno-microsoft-enum-forward-reference",
        "-Wno-visibility",
        "-Wno-cast-align",
        "-Wno-unused-parameter",
        "-D_ARM64_=1",
        "-DARM64=1",
        "-D_WIN64=1",
        "-D_KERNEL_MODE=1",
        "-DUNICODE",
        "-D_UNICODE",
        "-D_WIN32_WINNT=0x0A00",
        "-DNTDDI_VERSION=0x0A00000C",
        "-DNDEBUG",
        "-I",
        str(src / "include"),
        "-isystem",
        builtin_inc,
        "-isystem",
        str(sdk_inc / "shared"),
        "-isystem",
        str(include / "shared"),
        "-isystem",
        str(include / "km"),
        "-isystem",
        str(include / "km/crt"),
        "-isystem",
        str(include / "ucrt"),
    ]

    km_link_common = [
        linker,
        "/machine:arm64",
        "/subsystem:native,10.0",
        "/driver",
        "/nodefaultlib",
        "/dynamicbase",
        "/nxcompat",
        "/integritycheck",
        "/release",
        "/tsaware:no",
        "/opt:ref",
        "/opt:icf",
        "/timestamp:0",
    ]

    rc_inc = obj_root / "rc_inc"
    rc_inc.mkdir()
    (rc_inc / "winver.h").write_text(
        "#pragma once\n"
        "#define VS_VERSION_INFO 1\n"
        "#define VS_FFI_FILEFLAGSMASK 0x0000003FL\n"
        "#define VOS_NT_WINDOWS32 0x00040004L\n"
        "#define VFT_APP 0x00000001L\n"
        "#define VFT_DRV 0x00000003L\n"
        "#define VFT2_UNKNOWN 0x00000000L\n"
    )

    def compile_rc(rc_rel: str, target_dir: Path) -> Path:
        pp_path = target_dir / (Path(rc_rel).stem + ".rc.i")
        res_path = target_dir / (Path(rc_rel).stem + ".res")
        run_cmd(
            [
                clang,
                "-E",
                "-xc",
                "-DRC_INVOKED=1",
                "-I",
                str(rc_inc),
                "-I",
                str(src / "include"),
                str(src / rc_rel),
                "-o",
                str(pp_path),
            ]
        )
        run_cmd([rc_tool, "/no-preprocess", "/fo", str(res_path), str(pp_path)])
        return res_path

    # 1. Build wvdufs.sys (Storport miniport, imports only storport.sys, no stack cookies)
    print("=== Building wvdufs.sys ===", flush=True)
    wvdufs_obj = obj_root / "wvdufs"
    wvdufs_obj.mkdir()
    wvdufs_pkg = out / "wvdufs"
    wvdufs_pkg.mkdir()
    winufs_skip = {"uke_ufs_storport.c", "uke_ufs_hwinit.c"}  # keep uke_ufs_smc.c (clang asm!)
    wvdufs_srcs = [
        p for p in sorted((src / "external/winufs/src").glob("*.c")) if p.name not in winufs_skip
    ] + [
        p for p in sorted((src / "drivers/wvdufs").glob("*.c")) if p.name != "smc.c"
    ]
    wvdufs_objs = []
    for s in wvdufs_srcs:
        o = wvdufs_obj / (s.stem + ".obj")
        run_cmd(
            km_common
            + [
                "-std=c11",
                "-fno-stack-protector",
                "-mno-stack-arg-probe",
                "-DUKE_KERNEL_BUILD=1",
                "-I",
                str(src / "external/winufs/src"),
                "-I",
                str(src / "external/winufs/include"),
                "-c",
                s,
                "-o",
                o,
            ]
        )
        wvdufs_objs.append(o)
    wvdufs_res = compile_rc("drivers/wvdufs/wvdufs.rc", wvdufs_obj)
    wvdufs_sys = wvdufs_pkg / "wvdufs.sys"
    run_cmd(
        km_link_common
        + [
            "/entry:DriverEntry",
            f"/out:{wvdufs_sys}",
            km_lib / "storport.lib",
            *wvdufs_objs,
            wvdufs_res,
        ]
    )
    verify_arm64_pe(wvdufs_sys, True)
    shutil.copyfile(src / "drivers/wvdufs/wvdufs.inf", wvdufs_pkg / "wvdufs.inf")
    print(f"[BUILT] wvdufs.sys ({wvdufs_sys.stat().st_size} bytes)", flush=True)

    # 2. Build wvdhide.sys
    print("=== Building wvdhide.sys ===", flush=True)
    wvdhide_obj = obj_root / "wvdhide"
    wvdhide_obj.mkdir()
    wvdhide_pkg = out / "wvdhide"
    wvdhide_pkg.mkdir()
    wvdhide_objs = []
    for name in ("wvdhide.c", "lun.c"):
        s = src / "drivers/wvdhide" / name
        o = wvdhide_obj / (s.stem + ".obj")
        run_cmd(km_common + ["-std=c17", "-fstack-protector-strong", "-c", s, "-o", o])
        wvdhide_objs.append(o)
    wvdhide_res = compile_rc("drivers/wvdhide/wvdhide.rc", wvdhide_obj)
    wvdhide_sys = wvdhide_pkg / "wvdhide.sys"
    run_cmd(
        km_link_common
        + [
            "/entry:GsDriverEntry",
            f"/out:{wvdhide_sys}",
            bo_lib,
            nt_lib,
            km_lib / "hal.lib",
            km_lib / "libcntpr.lib",
            *wvdhide_objs,
            wvdhide_res,
        ]
    )
    verify_arm64_pe(wvdhide_sys, True)
    shutil.copyfile(src / "drivers/wvdhide/wvdhide.inf", wvdhide_pkg / "wvdhide.inf")
    print(f"[BUILT] wvdhide.sys ({wvdhide_sys.stat().st_size} bytes)", flush=True)

    # 3. Build winvdisks.sys (core + zlib + zstd + drivers/winvdisks + fs/arm64/*.obj)
    print("=== Building winvdisks.sys ===", flush=True)
    writers = sorted((src / "fs/arm64").glob("*.obj"))
    if not writers:
        raise RuntimeError("No fs/arm64/*.obj writers found; run fs/mkkm.sh fs/arm64 first")
    wvd_obj = obj_root / "winvdisks"
    wvd_obj.mkdir()
    wvd_pkg = out / "winvdisks"
    wvd_pkg.mkdir()
    wvd_objs = []

    zdefs = [
        "-DZ_SOLO",
        "-DNO_GZIP",
        "-DHAVE_MEMCPY",
        "-I",
        str(src / "external/zlib"),
        "-I",
        str(src / "external/zstd/lib"),
    ]
    for s in sorted((src / "core").glob("*.c")):
        o = wvd_obj / ("core_" + s.stem + ".obj")
        run_cmd(km_common + ["-std=c17", "-fstack-protector-strong"] + zdefs + ["-c", s, "-o", o])
        wvd_objs.append(o)
    for name in ("adler32", "inffast", "inflate", "inftrees"):
        s = src / "external/zlib" / f"{name}.c"
        o = wvd_obj / ("zlib_" + name + ".obj")
        run_cmd(km_common + ["-std=c11", "-fstack-protector-strong", "-include", "string.h"] + zdefs + ["-c", s, "-o", o])
        wvd_objs.append(o)
    zstd_list = [
        "common/entropy_common",
        "common/error_private",
        "common/fse_decompress",
        "common/xxhash",
        "common/zstd_common",
        "decompress/huf_decompress",
        "decompress/zstd_ddict",
        "decompress/zstd_decompress",
        "decompress/zstd_decompress_block",
    ]
    for rel in zstd_list:
        s = src / "external/zstd/lib" / f"{rel}.c"
        o = wvd_obj / ("zstd_" + Path(rel).name + ".obj")
        run_cmd(
            km_common
            + [
                "-std=c11",
                "-fstack-protector-strong",
                "-include",
                str(src / "core/zstd_port.h"),
                "-DZSTD_LEGACY_SUPPORT=0",
                "-DDEBUGLEVEL=0",
                "-DXXH_NAMESPACE=ZSTD_",
                "-DXXH_NO_STDLIB",
                "-include",
                "intrin.h",
            ]
            + zdefs
            + ["-c", s, "-o", o]
        )
        wvd_objs.append(o)
    for s in sorted((src / "drivers/winvdisks").glob("*.c")):
        o = wvd_obj / ("drv_" + s.stem + ".obj")
        run_cmd(
            km_common
            + ["-std=c17", "-fstack-protector-strong", "-D_NO_CRT_STDIO_INLINE", "-I", str(src / "core"), "-c", s, "-o", o]
        )
        wvd_objs.append(o)

    bswap_src = wvd_obj / "bswap_shim.c"
    bswap_src.write_text(
        "unsigned long _byteswap_ulong(unsigned long v) { return __builtin_bswap32(v); }\n"
        "unsigned long long _byteswap_uint64(unsigned long long v) { return __builtin_bswap64(v); }\n"
    )
    bswap_obj = wvd_obj / "bswap_shim.obj"
    run_cmd(km_common + ["-std=c11", "-fno-stack-protector", "-c", bswap_src, "-o", bswap_obj])
    wvd_objs.append(bswap_obj)

    wvd_res = compile_rc("drivers/winvdisks/winvdisks.rc", wvd_obj)
    wvd_sys = wvd_pkg / "winvdisks.sys"
    run_cmd(
        km_link_common
        + [
            "/entry:GsDriverEntry",
            f"/out:{wvd_sys}",
            bo_lib,
            nt_lib,
            km_lib / "hal.lib",
            km_lib / "wdmsec.lib",
            km_lib / "libcntpr.lib",
            *wvd_objs,
            *writers,
            wvd_res,
        ]
    )
    verify_arm64_pe(wvd_sys, True)
    shutil.copyfile(src / "drivers/winvdisks/winvdisks.inf", wvd_pkg / "winvdisks.inf")
    print(f"[BUILT] winvdisks.sys ({wvd_sys.stat().st_size} bytes)", flush=True)

    # 4. Build wvdctl.exe (ARM64 user-mode CLI using environment/sdk-arm64 + msvc-arm64)
    wvdctl_exe = out / "wvdctl.exe"
    try:
        print("=== Building wvdctl.exe ===", flush=True)
        ctl_obj = obj_root / "wvdctl"
        ctl_obj.mkdir()
        msvc_root = ROOT / "environment/msvc-arm64/Contents/VC/Tools/MSVC/14.44.35207"
        msvc_inc = msvc_root / "include"
        msvc_lib = msvc_root / "lib/arm64"
        um_overlay = ctl_obj / "um-overlay.json"
        um_overlay.write_text(
            json.dumps(
                {
                    "version": 0,
                    "case-sensitive": False,
                    "roots": [
                        vfs_directory(msvc_inc),
                        vfs_directory(um_sdk / "sdk-include"),
                        vfs_directory(um_sdk / "wdk-shared"),
                        vfs_directory(um_sdk / "wdk-um"),
                    ],
                }
            )
            + "\n"
        )
        um_common = [
            clang,
            "--target=aarch64-pc-windows-msvc",
            "-ivfsoverlay",
            str(um_overlay),
            "-O2",
            "-std=c17",
            "-nostdinc",
            "-Wno-pragma-pack",
            "-Wno-ignored-attributes",
            "-D_ARM64_=1",
            "-DARM64=1",
            "-D_WIN64=1",
            "-DUNICODE",
            "-D_UNICODE",
            "-D_WIN32_WINNT=0x0A00",
            "-I",
            str(src / "include"),
            "-I",
            str(src / "core"),
            "-isystem",
            builtin_inc,
            "-isystem",
            str(msvc_inc),
            "-isystem",
            str(um_sdk / "sdk-include/ucrt"),
            "-isystem",
            str(um_sdk / "sdk-include/shared"),
            "-isystem",
            str(um_sdk / "sdk-include/um"),
            "-isystem",
            str(um_sdk / "wdk-shared"),
            "-isystem",
            str(um_sdk / "wdk-um"),
        ]
        ctl_objs = []
        for s in (src / "tools/wvdctl/wvdctl.c", src / "core/strerror.c"):
            o = ctl_obj / (s.stem + ".obj")
            run_cmd(um_common + ["-c", s, "-o", o])
            ctl_objs.append(o)
        ctl_res = compile_rc("tools/wvdctl/wvdctl.rc", ctl_obj)
        um_libs = um_sdk / "libs"
        run_cmd(
            [
                linker,
                "/machine:arm64",
                "/subsystem:console",
                "/opt:ref",
                "/opt:icf",
                f"/libpath:{um_libs}",
                f"/libpath:{msvc_lib}",
                f"/out:{wvdctl_exe}",
                *ctl_objs,
                ctl_res,
                "ole32.lib",
                "setupapi.lib",
                "newdev.lib",
                "advapi32.lib",
                "cfgmgr32.lib",
                "kernel32.lib",
                "libucrt.lib",
                "libvcruntime.lib",
                "libcmt.lib",
            ]
        )
        verify_arm64_pe(wvdctl_exe, False)
        print(f"[BUILT] wvdctl.exe ({wvdctl_exe.stat().st_size} bytes)", flush=True)
    except Exception as exc:
        print(f"[WARN] wvdctl.exe build skipped/failed (drivers still complete): {exc}", flush=True)

    # 5. Sign all 3 drivers + catalogs with dada-test cert
    signer = load_module("diag_signer", ROOT / "tools/sign-dada-usb-diag.py")
    verifier = load_module("diag_verifier", ROOT / "tools/verify-dada-test-signatures.py")
    pfx, cer, certificate = signer.local_certificate()
    key, _, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    private = pfx.parent / "dada-test-key.pem"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    private.chmod(0o600)
    public = pfx.parent / "dada-test.pem"
    public.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    ossl = ROOT / "environment/native-signing/usr/bin/osslsigncode"

    sign_driver_pkg(wvdufs_pkg, "wvdufs.inf", "wvdufs.sys", "wvdufs.cat", ossl, public, private, certificate, verifier)
    sign_driver_pkg(wvdhide_pkg, "wvdhide.inf", "wvdhide.sys", "wvdhide.cat", ossl, public, private, certificate, verifier)
    sign_driver_pkg(wvd_pkg, "winvdisks.inf", "winvdisks.sys", "winvdisks.cat", ossl, public, private, certificate, verifier)

    if wvdctl_exe.is_file():
        u = out / "wvdctl.exe.unsigned"
        shutil.move(wvdctl_exe, u)
        run_cmd([ossl, "sign", "-certs", public, "-key", private, "-h", "sha256", "-in", u, "-out", wvdctl_exe])
        u.unlink()
        run_cmd([ossl, "verify", "-CAfile", public, "-in", wvdctl_exe])
        print("[SIGNED & VERIFIED] wvdctl.exe", flush=True)

    # Create certificates/ + SHA256SUMS (compatible with AuxOS Loader App windowsDiskDrivers format!)
    cert_dir = out / "certificates"
    cert_dir.mkdir()
    shutil.copyfile(cer, cert_dir / "dada-test.cer")
    sums = []
    for p in sorted(out.rglob("*")):
        if p.is_file() and obj_root not in p.parents and p.name != "SHA256SUMS":
            rel = p.relative_to(out).as_posix()
            sums.append(f"{sha256(p)}  {rel}")
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    shutil.rmtree(obj_root)
    print(f"\nALL DONE -> {out}", flush=True)


if __name__ == "__main__":
    main()
