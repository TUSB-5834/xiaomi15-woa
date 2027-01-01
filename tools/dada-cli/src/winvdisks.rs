// SPDX-License-Identifier: GPL-3.0-or-later
//! Native ARM64 build of the external AuxiliaryOS/winvdisks source tree.
//! The source checkout and prebuilt filesystem writer objects remain external.

use crate::drivers::BuildOpts;
use crate::util::{
    build_ntoskrnl_import_lib, check_arm64_pe, json_escape, resolve_env, resolve_kernel,
    resolve_kit_and_sdk, run_capture, sha256_file, write_vfs_overlay,
};
use std::fs;
use std::path::{Path, PathBuf};

fn text(p: &Path) -> String {
    p.to_string_lossy().into_owned()
}
fn files(dir: &Path, ext: &str) -> Result<Vec<PathBuf>, String> {
    let mut paths = fs::read_dir(dir)
        .map_err(|e| format!("{}: {e}", dir.display()))?
        .map(|e| e.map(|x| x.path()).map_err(|e| e.to_string()))
        .collect::<Result<Vec<_>, _>>()?;
    paths.retain(|p| p.is_file() && p.extension().is_some_and(|x| x == ext));
    paths.sort();
    Ok(paths)
}
fn compile(clang: &str, flags: &[String], src: &Path, obj: &Path) -> Result<(), String> {
    let mut args = flags.to_vec();
    args.extend(["-c".into(), text(src), "-o".into(), text(obj)]);
    run_capture(clang, &args, &[])?;
    Ok(())
}
fn resource(
    clang: &str,
    rc: &str,
    src: &Path,
    rel: &str,
    dir: &Path,
    shim: &Path,
) -> Result<PathBuf, String> {
    let pp = dir.join("version.rc.i");
    let res = dir.join("version.res");
    run_capture(
        clang,
        &[
            "-E".into(),
            "-xc".into(),
            "-DRC_INVOKED=1".into(),
            "-I".into(),
            text(shim),
            "-I".into(),
            text(&src.join("include")),
            text(&src.join(rel)),
            "-o".into(),
            text(&pp),
        ],
        &[],
    )?;
    run_capture(
        rc,
        &["/no-preprocess".into(), "/fo".into(), text(&res), text(&pp)],
        &[],
    )?;
    Ok(res)
}

pub fn build(
    root: &Path,
    src: &Path,
    out: &Path,
    writers: Option<&Path>,
    skip_ctl: bool,
    opts: &BuildOpts<'_>,
) -> Result<(), String> {
    let src =
        fs::canonicalize(src).map_err(|e| format!("winvdisks --src {}: {e}", src.display()))?;
    for rel in [
        "drivers/wvdufs/wvdufs.inf",
        "drivers/wvdhide/wvdhide.inf",
        "drivers/winvdisks/winvdisks.inf",
    ] {
        if !src.join(rel).is_file() {
            return Err(format!("Invalid winvdisks source checkout: missing {rel}"));
        }
    }
    let writers = writers
        .map(PathBuf::from)
        .unwrap_or_else(|| src.join("fs/arm64"));
    let writer_objects = files(&writers, "obj").map_err(|_| {
        format!(
        "Missing ARM64 filesystem writers at {}. Run bash {}/fs/mkkm.sh {} or pass --writers <dir>",
        writers.display(), src.display(), writers.display())
    })?;
    if writer_objects.is_empty() {
        return Err("No ARM64 filesystem writer .obj files; build fs/mkkm.sh first".into());
    }
    run_capture(
        "bash",
        &[text(&src.join("fs/mkkm.sh")), "-c".into(), text(&writers)],
        &[],
    )?;
    for obj in &writer_objects {
        let raw = fs::read(obj).map_err(|e| e.to_string())?;
        if raw.len() < 2 || raw[..2] != [0x64, 0xaa] {
            return Err(format!("Not a native ARM64 COFF writer: {}", obj.display()));
        }
    }
    let (kit, sdk) = resolve_kit_and_sdk(root, opts.kit, opts.sdk, opts.env_root)?;
    let kernel = resolve_kernel(root, opts.kernel)?;
    let inc = kit.join("Include/10.0.26100.0");
    let libs = kit.join("Lib/10.0.26100.0/km/arm64");
    // Prefer LLVM 21 as upstream does, and use the established LLVM 18 toolchain otherwise.
    let version = if run_capture("clang-21", &["--version".into()], &[]).is_ok() {
        "21"
    } else {
        "18"
    };
    let clang = format!("clang-{version}");
    let linker = format!("lld-link-{version}");
    let rc = format!("llvm-rc-{version}");
    let builtin = PathBuf::from(run_capture(&clang, &["-print-resource-dir".into()], &[])?.trim())
        .join("include");
    // Refuse to erase existing files or a source checkout supplied as --output.
    fs::create_dir_all(out).map_err(|e| e.to_string())?;
    let out = fs::canonicalize(out).map_err(|e| e.to_string())?;
    if src.starts_with(&out) || out.starts_with(&src) {
        return Err("winvdisks output must be outside its source checkout".into());
    }
    let obj_root = out.join("obj");
    if obj_root.exists() {
        return Err(format!(
            "Output already contains obj/: use a fresh --output ({})",
            out.display()
        ));
    }
    fs::create_dir(&obj_root).map_err(|e| e.to_string())?;
    let vfs = obj_root.join("sdk-overlay.json");
    write_vfs_overlay(&[&sdk, &inc], &vfs)?;
    let nt = build_ntoskrnl_import_lib(&kernel, &libs.join("ntoskrnl.lib"), &obj_root)?;
    let bo = obj_root.join("BufferOverflowFastFailK.lib");
    run_capture(
        "llvm-objcopy-18",
        &[
            "--remove-section=.impcall".into(),
            text(&libs.join("BufferOverflowFastFailK.lib")),
            text(&bo),
        ],
        &[],
    )?;
    let mut common = vec![
        "--target=aarch64-pc-windows-msvc".into(),
        "-ivfsoverlay".into(),
        text(&vfs),
        "-O2".into(),
        "-ffreestanding".into(),
        "-fno-builtin".into(),
        "-nostdinc".into(),
        "-Wno-pragma-pack".into(),
        "-Wno-unknown-pragmas".into(),
        "-Wno-ignored-attributes".into(),
        "-Wno-microsoft-enum-forward-reference".into(),
        "-Wno-visibility".into(),
        "-Wno-cast-align".into(),
        "-Wno-unused-parameter".into(),
        "-D_ARM64_=1".into(),
        "-DARM64=1".into(),
        "-D_WIN64=1".into(),
        "-D_KERNEL_MODE=1".into(),
        "-DUNICODE".into(),
        "-D_UNICODE".into(),
        "-D_WIN32_WINNT=0x0A00".into(),
        "-DNTDDI_VERSION=0x0A00000C".into(),
        "-DNDEBUG".into(),
        "-I".into(),
        text(&src.join("include")),
    ];
    for dir in [
        &builtin,
        &sdk.join("shared"),
        &inc.join("shared"),
        &inc.join("km"),
        &inc.join("km/crt"),
        &inc.join("ucrt"),
    ] {
        common.extend(["-isystem".into(), text(dir)]);
    }
    let link_common: Vec<String> = [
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
    .iter()
    .map(|s| (*s).into())
    .collect();
    let shim = obj_root.join("rc_inc");
    fs::create_dir(&shim).map_err(|e| e.to_string())?;
    fs::write(shim.join("winver.h"), "#pragma once\n#define VS_VERSION_INFO 1\n#define VS_FFI_FILEFLAGSMASK 0x3FL\n#define VOS_NT_WINDOWS32 0x40004L\n#define VFT_APP 1L\n#define VFT_DRV 3L\n#define VFT2_UNKNOWN 0L\n").map_err(|e| e.to_string())?;
    for name in ["wvdufs", "wvdhide", "winvdisks"] {
        let dir = obj_root.join(name);
        let pkg = out.join(name);
        fs::create_dir(&dir).map_err(|e| e.to_string())?;
        fs::create_dir(&pkg).map_err(|e| e.to_string())?;
        let mut objects = Vec::new();
        let mut units: Vec<(PathBuf, String, Vec<String>)> = Vec::new();
        let mut dep = Vec::new();
        let entry;
        if name == "wvdufs" {
            let extra = vec![
                "-std=c11".into(),
                "-fno-stack-protector".into(),
                "-mno-stack-arg-probe".into(),
                "-DUKE_KERNEL_BUILD=1".into(),
                "-I".into(),
                text(&src.join("external/winufs/src")),
                "-I".into(),
                text(&src.join("external/winufs/include")),
            ];
            for path in files(&src.join("external/winufs/src"), "c")?
                .into_iter()
                .filter(|p| {
                    !["uke_ufs_storport.c", "uke_ufs_hwinit.c"]
                        .iter()
                        .any(|n| p.file_name().unwrap() == *n)
                })
            {
                units.push((path, "ufs_".into(), extra.clone()));
            }
            for path in files(&src.join("drivers/wvdufs"), "c")?
                .into_iter()
                .filter(|p| p.file_name().unwrap() != "smc.c")
            {
                units.push((path, "drv_".into(), extra.clone()));
            }
            dep.push(libs.join("storport.lib"));
            entry = "DriverEntry";
        } else if name == "wvdhide" {
            for unit in ["wvdhide", "lun"] {
                units.push((
                    src.join(format!("drivers/wvdhide/{unit}.c")),
                    String::new(),
                    vec!["-std=c17".into(), "-fstack-protector-strong".into()],
                ));
            }
            dep.extend([
                bo.clone(),
                nt.clone(),
                libs.join("hal.lib"),
                libs.join("libcntpr.lib"),
            ]);
            entry = "GsDriverEntry";
        } else {
            let zdefs = vec![
                "-DZ_SOLO".into(),
                "-DNO_GZIP".into(),
                "-DHAVE_MEMCPY".into(),
                "-I".into(),
                text(&src.join("external/zlib")),
                "-I".into(),
                text(&src.join("external/zstd/lib")),
            ];
            for path in files(&src.join("core"), "c")? {
                let mut f = vec!["-std=c17".into(), "-fstack-protector-strong".into()];
                f.extend(zdefs.clone());
                units.push((path, "core_".into(), f));
            }
            for unit in ["adler32", "inffast", "inflate", "inftrees"] {
                let mut f = vec![
                    "-std=c11".into(),
                    "-fstack-protector-strong".into(),
                    "-include".into(),
                    "string.h".into(),
                ];
                f.extend(zdefs.clone());
                units.push((
                    src.join(format!("external/zlib/{unit}.c")),
                    "zlib_".into(),
                    f,
                ));
            }
            for unit in [
                "common/entropy_common",
                "common/error_private",
                "common/fse_decompress",
                "common/xxhash",
                "common/zstd_common",
                "decompress/huf_decompress",
                "decompress/zstd_ddict",
                "decompress/zstd_decompress",
                "decompress/zstd_decompress_block",
            ] {
                let mut f = vec![
                    "-std=c11".into(),
                    "-fstack-protector-strong".into(),
                    "-include".into(),
                    text(&src.join("core/zstd_port.h")),
                    "-DZSTD_LEGACY_SUPPORT=0".into(),
                    "-DDEBUGLEVEL=0".into(),
                    "-DXXH_NAMESPACE=ZSTD_".into(),
                    "-DXXH_NO_STDLIB".into(),
                    "-include".into(),
                    "intrin.h".into(),
                ];
                f.extend(zdefs.clone());
                units.push((
                    src.join(format!("external/zstd/lib/{unit}.c")),
                    "zstd_".into(),
                    f,
                ));
            }
            for path in files(&src.join("drivers/winvdisks"), "c")? {
                units.push((
                    path,
                    "drv_".into(),
                    vec![
                        "-std=c17".into(),
                        "-fstack-protector-strong".into(),
                        "-D_NO_CRT_STDIO_INLINE".into(),
                        "-I".into(),
                        text(&src.join("core")),
                    ],
                ));
            }
            // Keep the WDK SDDL constants, while calling the native
            // kernel IoCreateDeviceSecure export instead of MSVC wrapper code.
            let wdmsec = libs.join("wdmsec.lib");
            let members = run_capture("llvm-ar-18", &["t".into(), text(&wdmsec)], &[])?;
            let member = members
                .lines()
                .find(|m| m.ends_with("iosddl.obj"))
                .ok_or("WDK wdmsec.lib has no iosddl.obj constants")?;
            let data = std::process::Command::new("llvm-ar-18")
                .args(["p", &text(&wdmsec), member])
                .output()
                .map_err(|e| e.to_string())?;
            if !data.status.success() {
                return Err("Cannot extract WDK SDDL constants".into());
            }
            let sddl = dir.join("iosddl.obj");
            fs::write(&sddl, data.stdout).map_err(|e| e.to_string())?;
            let clean_sddl = dir.join("iosddl-clean.obj");
            run_capture(
                "llvm-objcopy-18",
                &[
                    "--remove-section=.impcall".into(),
                    text(&sddl),
                    text(&clean_sddl),
                ],
                &[],
            )?;
            objects.push(clean_sddl);
            let bswap = dir.join("bswap_shim.c");
            fs::write(&bswap, "unsigned long _byteswap_ulong(unsigned long v){return __builtin_bswap32(v);}\nunsigned long long _byteswap_uint64(unsigned long long v){return __builtin_bswap64(v);}\n").map_err(|e| e.to_string())?;
            units.push((
                bswap,
                String::new(),
                vec!["-std=c11".into(), "-fno-stack-protector".into()],
            ));
            objects.extend(writer_objects.clone());
            dep.extend([
                bo.clone(),
                nt.clone(),
                libs.join("hal.lib"),
                libs.join("libcntpr.lib"),
            ]);
            entry = "GsDriverEntry";
        }
        for (source, prefix, flags) in units {
            let obj = dir.join(format!(
                "{prefix}{}.obj",
                source.file_stem().unwrap().to_string_lossy()
            ));
            let mut f = common.clone();
            f.extend(flags);
            compile(&clang, &f, &source, &obj)?;
            objects.push(obj);
        }
        objects.push(resource(
            &clang,
            &rc,
            &src,
            &format!("drivers/{name}/{name}.rc"),
            &dir,
            &shim,
        )?);
        let binary = pkg.join(format!("{name}.sys"));
        let mut args = link_common.clone();
        if name == "winvdisks" {
            args.push("/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure".into());
        }
        args.extend([
            format!("/entry:{entry}"),
            format!("/out:{}", binary.display()),
        ]);
        for lib in &mut dep {
            let raw = fs::read(&lib).map_err(|e| e.to_string())?;
            if raw.windows(8).any(|w| w == b".impcall") {
                let clean = obj_root.join(format!(
                    "clean-{}",
                    lib.file_name().unwrap().to_string_lossy()
                ));
                run_capture(
                    "llvm-objcopy-18",
                    &["--remove-section=.impcall".into(), text(lib), text(&clean)],
                    &[],
                )?;
                *lib = clean;
            }
        }
        args.extend(dep.iter().chain(objects.iter()).map(|p| text(p)));
        run_capture(&linker, &args, &[])?;
        check_arm64_pe(&binary, 1, true)?;
        fs::copy(
            src.join(format!("drivers/{name}/{name}.inf")),
            pkg.join(format!("{name}.inf")),
        )
        .map_err(|e| e.to_string())?;
        println!("[OK] Built {name}: {}", binary.display());
    }
    if !skip_ctl {
        build_ctl(
            root, &src, &out, &obj_root, &sdk, &inc, &builtin, &clang, &linker, &rc, &shim, opts,
        )?;
    }
    let source_commit = run_capture(
        "git",
        &["-C".into(), text(&src), "rev-parse".into(), "HEAD".into()],
        &[],
    )?;
    let source_dirty = !run_capture(
        "git",
        &[
            "-C".into(),
            text(&src),
            "status".into(),
            "--porcelain".into(),
            "--untracked-files=no".into(),
        ],
        &[],
    )?
    .trim()
    .is_empty();
    let mut inputs = String::new();
    for (i, obj) in writer_objects.iter().enumerate() {
        if i > 0 {
            inputs.push(',');
        }
        inputs.push_str(&format!(
            "{}:{}",
            json_escape(&text(obj)),
            json_escape(&sha256_file(obj)?)
        ));
    }
    fs::write(out.join("build.json"), format!("{{\"target\":\"ARM64\",\"sourceCommit\":{},\"sourceDirty\":{},\"writerHashes\":{{{}}}}}\n", json_escape(source_commit.trim()), source_dirty, inputs)).map_err(|e| e.to_string())?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn build_ctl(
    root: &Path,
    src: &Path,
    out: &Path,
    obj_root: &Path,
    sdk: &Path,
    inc: &Path,
    builtin: &Path,
    clang: &str,
    linker: &str,
    rc: &str,
    shim: &Path,
    opts: &BuildOpts<'_>,
) -> Result<(), String> {
    let msvc = resolve_env(
        root,
        opts.env_root,
        "msvc-arm64/Contents/VC/Tools/MSVC/14.44.35207",
    );
    let um = resolve_env(root, opts.env_root, "sdk-arm64");
    if !msvc.join("include").is_dir() || !um.join("libs").is_dir() {
        return Err(format!("wvdctl requires MSVC ARM64 and SDK libraries under --env-root (missing {} or {}). Driver binaries are complete in {}", msvc.display(), um.display(), out.display()));
    }
    let dir = obj_root.join("wvdctl");
    fs::create_dir(&dir).map_err(|e| e.to_string())?;
    let vfs = dir.join("um-overlay.json");
    let mi = msvc.join("include");
    let um_sdk = um.join("sdk-include");
    let um_shared = um.join("wdk-shared");
    let um_headers = um.join("wdk-um");
    let sdk = if um_sdk.is_dir() {
        um_sdk.as_path()
    } else {
        sdk
    };
    let shared_fallback = inc.join("shared");
    let headers_fallback = inc.join("um");
    let shared = if um_shared.is_dir() {
        &um_shared
    } else {
        &shared_fallback
    };
    let headers = if um_headers.is_dir() {
        &um_headers
    } else {
        &headers_fallback
    };
    write_vfs_overlay(&[&mi, sdk, shared, headers], &vfs)?;
    let mut flags = vec![
        "--target=aarch64-pc-windows-msvc".into(),
        "-ivfsoverlay".into(),
        text(&vfs),
        "-O2".into(),
        "-std=c17".into(),
        "-nostdinc".into(),
        "-Wno-pragma-pack".into(),
        "-Wno-ignored-attributes".into(),
        "-D_ARM64_=1".into(),
        "-DARM64=1".into(),
        "-D_WIN64=1".into(),
        "-DUNICODE".into(),
        "-D_UNICODE".into(),
        "-D_WIN32_WINNT=0x0A00".into(),
        "-I".into(),
        text(&src.join("include")),
        "-I".into(),
        text(&src.join("core")),
    ];
    for p in [
        builtin,
        &mi,
        &sdk.join("ucrt"),
        &sdk.join("shared"),
        &sdk.join("um"),
        shared,
        headers,
    ] {
        flags.extend(["-isystem".into(), text(p)]);
    }
    let mut objects = Vec::new();
    for rel in ["tools/wvdctl/wvdctl.c", "core/strerror.c"] {
        let source = src.join(rel);
        let obj = dir.join(format!(
            "{}.obj",
            source.file_stem().unwrap().to_string_lossy()
        ));
        compile(clang, &flags, &source, &obj)?;
        objects.push(obj);
    }
    objects.push(resource(
        clang,
        rc,
        src,
        "tools/wvdctl/wvdctl.rc",
        &dir,
        shim,
    )?);
    let binary = out.join("wvdctl.exe");
    let mut args: Vec<String> = [
        "/machine:arm64",
        "/subsystem:console",
        "/opt:ref",
        "/opt:icf",
        "/timestamp:0",
    ]
    .iter()
    .map(|s| (*s).into())
    .collect();
    args.extend([
        format!("/libpath:{}", um.join("libs").display()),
        format!("/libpath:{}", msvc.join("lib/arm64").display()),
        format!("/out:{}", binary.display()),
    ]);
    args.extend(objects.iter().map(|p| text(p)));
    args.extend(
        [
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
        .iter()
        .map(|s| (*s).into()),
    );
    run_capture(linker, &args, &[])?;
    check_arm64_pe(&binary, 3, false)?;
    println!("[OK] Built wvdctl.exe");
    Ok(())
}
