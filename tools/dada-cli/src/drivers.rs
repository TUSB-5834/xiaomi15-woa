// SPDX-License-Identifier: GPL-3.0-or-later
//! Declarative ARM64 cross-compiler for all Xiaomi 15 (dada) drivers,
//! GPU (qcdxkm8750), NPU (dada_cdsp / dada_npu_mcdm), native ARM64 dada-setup.exe,
//! oneVPL Iris plugin, and all host ASan/UBSan regression tests.

use std::fs;
use std::path::{Path, PathBuf};

use crate::util::{
    build_ntoskrnl_import_lib, check_arm64_pe, json_escape, make_dll_import_lib,
    resolve_kernel, resolve_kit_and_sdk, run_capture, sha256_file, write_vfs_overlay,
};

pub const ALL_DRIVERS: &[&str] = &[
    "smmu", "touch", "wlan", "bluetooth", "battery", "power", "keys", "cpupwr",
    "sensors", "audio", "haptics", "nfc", "ir", "modem", "wwan", "fp", "isp",
    "qcdxkm8750", "dada_cdsp", "dada_npu_mcdm", "winufs",
];

pub const ALL_TESTS: &[&str] = &[
    "audio", "fp", "haptics", "ir", "isp", "keys", "modem", "nfc", "sensors", "smmu",
    "touch", "amu-auto", "qcdx-mmu48", "qcdx-va-escape",
];

fn clang_builtin_inc() -> Result<PathBuf, String> {
    let dir = run_capture("clang-18", &["-print-resource-dir".into()], &[])?;
    Ok(PathBuf::from(dir.trim()).join("include"))
}

fn strip_impcall(lib: &Path, out_dir: &Path) -> Result<PathBuf, String> {
    let raw = fs::read(lib).map_err(|e| format!("read {}: {e}", lib.display()))?;
    if !raw.windows(8).any(|w| w == b".impcall") {
        return Ok(lib.to_path_buf());
    }
    let dst = out_dir.join(lib.file_name().unwrap());
    run_capture(
        "llvm-objcopy-18",
        &[
            "--remove-section=.impcall".into(),
            lib.to_string_lossy().into(),
            dst.to_string_lossy().into(),
        ],
        &[],
    )?;
    Ok(dst)
}

fn extract_archive_symbol_obj(archive: &Path, symbol: &str, out_dir: &Path) -> Result<PathBuf, String> {
    let nm = run_capture("llvm-nm-18", &["-A".into(), "--defined-only".into(), archive.to_string_lossy().into()], &[])?;
    let prefix = format!("{}:", archive.to_string_lossy());
    let suffix = format!(" T {symbol}");
    let mut member = None;
    for line in nm.lines() {
        if let Some(rest) = line.strip_prefix(&prefix) {
            if let Some(idx) = rest.rfind(": ") {
                let m = &rest[..idx];
                if rest[idx + 2..].ends_with(&suffix) {
                    member = Some(m.to_string());
                    break;
                }
            }
        }
    }
    let member = member.ok_or_else(|| format!("Symbol {symbol} not found in {}", archive.display()))?;
    let raw_obj = out_dir.join(format!("{symbol}.raw.obj"));
    let out = std::process::Command::new("llvm-ar-18")
        .args(["p", &archive.to_string_lossy(), &member])
        .output()
        .map_err(|e| format!("llvm-ar-18: {e}"))?;
    if !out.status.success() {
        return Err(format!("llvm-ar-18 failed extracting {member}"));
    }
    fs::write(&raw_obj, &out.stdout).map_err(|e| e.to_string())?;
    let clean_obj = out_dir.join(format!("{symbol}.obj"));
    run_capture(
        "llvm-objcopy-18",
        &["--remove-section=.impcall".into(), raw_obj.to_string_lossy().into(), clean_obj.to_string_lossy().into()],
        &[],
    )?;
    Ok(clean_obj)
}

fn extract_driver_ver(inf_bytes: &[u8]) -> Result<String, String> {
    let txt = if inf_bytes.starts_with(&[0xff, 0xfe]) {
        let u16s: Vec<u16> = inf_bytes[2..].chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        String::from_utf16_lossy(&u16s)
    } else {
        String::from_utf8_lossy(inf_bytes).into_owned()
    };
    for line in txt.lines() {
        let t = line.trim();
        if t.len() > 10 && t[..9].eq_ignore_ascii_case("DriverVer") {
            if let Some((_, rhs)) = t.split_once('=') {
                if let Some((_, ver)) = rhs.split_once(',') {
                    let v = ver.trim();
                    if v.split('.').count() == 4 {
                        return Ok(v.to_string());
                    }
                }
            }
        }
    }
    Err("Could not parse DriverVer from INF".into())
}

fn compile_version_rc(
    board_dir: &Path,
    sdk: &Path,
    name: &str,
    version: &str,
    description: &str,
    out_dir: &Path,
) -> Result<PathBuf, String> {
    let rc_pp = out_dir.join("driver-version.rc");
    let res = out_dir.join("driver-version.res");
    let obj = out_dir.join("driver-version.obj");
    run_capture(
        "clang-18",
        &[
            "-E".into(), "-P".into(), "-x".into(), "c".into(), "-DRC_INVOKED".into(),
            "-I".into(), sdk.join("um").to_string_lossy().into(),
            "-I".into(), sdk.join("shared").to_string_lossy().into(),
            format!("-DDADA_FILE_VERSION={}", version.replace('.', ",")),
            format!("-DDADA_VERSION_TEXT=\"{version}\""),
            format!("-DDADA_FILENAME=\"{name}.sys\""),
            format!("-DDADA_DESCRIPTION=\"{description}\""),
            board_dir.join("driver-version.rc").to_string_lossy().into(),
            "-o".into(), rc_pp.to_string_lossy().into(),
        ],
        &[],
    )?;
    run_capture("llvm-rc-18", &["/no-preprocess".into(), "/fo".into(), res.to_string_lossy().into(), rc_pp.to_string_lossy().into()], &[])?;
    run_capture("llvm-cvtres-18", &["/machine:arm64".into(), "/timestamp:0".into(), format!("/out:{}", obj.display()), res.to_string_lossy().into()], &[])?;
    Ok(obj)
}

fn parse_stock_zap_to_header(zap_path: &Path, out_hdr: &Path) -> Result<(), String> {
    let zap = fs::read(zap_path).map_err(|e| format!("read {}: {e}", zap_path.display()))?;
    if zap.len() < 128 || &zap[0..5] != b"\x7fELF\x01" {
        return Err("Expected ELF32 signed gen80000_zap.mbn".into());
    }
    let phoff = u32::from_le_bytes([zap[28], zap[29], zap[30], zap[31]]) as usize;
    let rd32 = |off: usize| u32::from_le_bytes([zap[off], zap[off + 1], zap[off + 2], zap[off + 3]]) as usize;
    let hdr_filesz = rd32(phoff + 16);
    let sh_off = rd32(phoff + 32 + 4);
    let sh_filesz = rd32(phoff + 32 + 16);
    let hash_off = rd32(phoff + 64 + 4);
    let hash_filesz = rd32(phoff + 64 + 16);
    let mut meta = Vec::with_capacity(hdr_filesz + hash_filesz);
    meta.extend_from_slice(&zap[..hdr_filesz]);
    meta.extend_from_slice(&zap[hash_off..hash_off + hash_filesz]);
    let shader = &zap[sh_off..sh_off + sh_filesz];

    let fmt_arr = |name: &str, bytes: &[u8]| {
        let mut s = format!("static const UCHAR {name}[] = {{");
        for (i, b) in bytes.iter().enumerate() {
            if i > 0 {
                s.push(',');
            }
            use std::fmt::Write;
            let _ = write!(&mut s, "0x{:02x}", b);
        }
        s.push_str("};\n");
        s
    };
    let content = format!("{}{}", fmt_arr("DadaZapMetadata", &meta), fmt_arr("DadaZapShader", shader));
    fs::write(out_hdr, content).map_err(|e| e.to_string())
}

// ---- Unified ARM64 driver builder ----
pub struct BuildOpts<'a> {
    pub kit: Option<&'a Path>,
    pub sdk: Option<&'a Path>,
    pub kernel: Option<&'a Path>,
    pub env_root: Option<&'a Path>,
    pub stock_zap: Option<&'a Path>,
    pub fastrpc_import: Option<&'a Path>,
}

pub fn build_driver(root: &Path, driver: &str, out_dir: &Path, opts: &BuildOpts<'_>) -> Result<(), String> {

    let (kit, sdk) = resolve_kit_and_sdk(root, opts.kit, opts.sdk, opts.env_root)?;
    let kernel_exe = resolve_kernel(root, opts.kernel)?;
    let inc = kit.join("Include/10.0.26100.0");
    let km_lib = kit.join("Lib/10.0.26100.0/km/arm64");
    let kmdf_inc = kit.join("Include/wdf/kmdf/1.33");
    let kmdf_lib = kit.join("Lib/wdf/kmdf/arm64/1.33");
    let umdf_inc = kit.join("Include/wdf/umdf/2.33");
    let _umdf_lib = kit.join("Lib/wdf/umdf/arm64/2.33");
    let builtin = clang_builtin_inc()?;
    let drv_root = root.join("sources/woa-dada/src");

    if out_dir.exists() {
        fs::remove_dir_all(out_dir).map_err(|e| e.to_string())?;
    }
    fs::create_dir_all(out_dir).map_err(|e| e.to_string())?;

    let vfs = out_dir.join("sdk-overlay.json");
    let mut vfs_roots: Vec<&Path> = vec![&sdk, &inc, &kmdf_inc];
    if driver == "nfc" && umdf_inc.is_dir() {
        vfs_roots.push(&umdf_inc);
    }
    write_vfs_overlay(&vfs_roots, &vfs)?;

    let nt_lib = build_ntoskrnl_import_lib(&kernel_exe, &km_lib.join("ntoskrnl.lib"), out_dir)?;
    let bof_lib = strip_impcall(&km_lib.join("BufferOverflowFastFailK.lib"), out_dir)?;
    let wdf_entry = strip_impcall(&kmdf_lib.join("wdfdriverentry.lib"), out_dir)?;
    let wdf_ldr = strip_impcall(&kmdf_lib.join("wdfldr.lib"), out_dir)?;
    let hal_lib = km_lib.join("hal.lib");

    let mut km_flags: Vec<String> = vec![
        "--target=aarch64-windows-msvc".into(), "-ivfsoverlay".into(), vfs.to_string_lossy().into(),
        "-std=c17".into(), "-Os".into(), "-ffreestanding".into(), "-fno-builtin".into(),
        "-nostdinc".into(), "-fstack-protector-strong".into(),
        "-D_ARM64_=1".into(), "-D_WIN64=1".into(), "-D_KERNEL_MODE=1".into(),
        "-DUNICODE".into(), "-D_UNICODE".into(),
        "-DNTDDI_VERSION=0x0a000010".into(), "-D_WIN32_WINNT=0x0a00".into(),
        "-DKMDF_VERSION_MAJOR=1".into(), "-DKMDF_VERSION_MINOR=33".into(),
        "-Wno-sizeof-array-div".into(), "-Werror=implicit-function-declaration".into(),
        "-Werror=incompatible-pointer-types".into(),
        "-isystem".into(), builtin.to_string_lossy().into(),
        "-isystem".into(), sdk.join("shared").to_string_lossy().into(),
        "-isystem".into(), inc.join("shared").to_string_lossy().into(),
        "-isystem".into(), inc.join("km").to_string_lossy().into(),
        "-isystem".into(), inc.join("km/crt").to_string_lossy().into(),
        "-isystem".into(), kmdf_inc.to_string_lossy().into(),
    ];

    let mut c_units: Vec<PathBuf> = Vec::new();
    let mut cpp_units: Vec<PathBuf> = Vec::new();
    let mut extra_objs: Vec<PathBuf> = Vec::new();
    let mut libs: Vec<PathBuf> = vec![nt_lib.clone(), hal_lib.clone(), bof_lib.clone()];
    let mut extra_link_flags: Vec<String> = Vec::new();
    let (sys_name, inf_src, entry, hwid): (&str, PathBuf, &str, &str);

    match driver {
        "smmu" => {
            let s = drv_root.join("dada-smmu");
            c_units.extend([s.join("core.c"), s.join("driver.c"), drv_root.join("dada-touch/drv/smmu_snapshot.c")]);
            libs.extend([wdf_entry.clone(), wdf_ldr.clone()]);
            (sys_name, inf_src, entry, hwid) = ("dada_smmu", s.join("dada_smmu.inf"), "DadaSmmuEntry", "ROOT\\DADASMMU");
        }
        "touch" => {
            let s = drv_root.join("dada-touch");
            for u in ["driver", "entry_trace", "hummer_spi", "hummer_rpmh", "smmu_snapshot", "report_format", "tcm", "tap_haptics"] {
                c_units.push(s.join("drv").join(format!("{u}.c")));
            }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone()]);
            (sys_name, inf_src, entry, hwid) = ("dada_touch", s.join("dada_touch.inf"), "DadaImageEntry", "ACPI\\DAD3910");
        }
        "wlan" => {
            // Patch a local copy of wdfrequest.h in out_dir for Clang C++ fixed-underlying enum compatibility
            let req_orig = kmdf_inc.join("wdfrequest.h");
            let req_patched = out_dir.join("wdfrequest-clang.h");
            let req_txt = fs::read_to_string(&req_orig).map_err(|e| e.to_string())?.replace(
                "typedef enum _WDF_REQUEST_TYPE {",
                "typedef enum _WDF_REQUEST_TYPE\n#ifdef __cplusplus\n: int\n#endif\n{",
            );
            fs::write(&req_patched, req_txt).map_err(|e| e.to_string())?;
            let vfs_txt = fs::read_to_string(&vfs).map_err(|e| e.to_string())?;
            let orig_abs = fs::canonicalize(&req_orig).unwrap_or(req_orig);
            let patch_abs = fs::canonicalize(&req_patched).unwrap_or(req_patched);
            let patched_vfs = vfs_txt.replace(&orig_abs.to_string_lossy().to_string(), &patch_abs.to_string_lossy().to_string());
            fs::write(&vfs, patched_vfs).map_err(|e| e.to_string())?;

            let s = drv_root.join("qcom-wlan");
            km_flags.extend([
                "-DDADA_WLAN=1".into(), "-DNET_VERSION_MAJOR=2".into(), "-DNET_VERSION_MINOR=5".into(),
                "-DWIFI_VERSION_MAJOR=1".into(), "-DWIFI_VERSION_MINOR=2".into(),
                "-isystem".into(), inc.join("netcx/shared/1.0").to_string_lossy().into(),
                "-isystem".into(), sdk.join("shared/netcx/shared/1.0").to_string_lossy().into(),
                "-isystem".into(), inc.join("km/netcx/kmdf/adapter/2.5").to_string_lossy().into(),
                "-isystem".into(), inc.join("km/wificx/1.2").to_string_lossy().into(),
                "-isystem".into(), inc.join("km/wlan/2.0").to_string_lossy().into(),
            ]);
            let mut entries: Vec<PathBuf> = fs::read_dir(&s).map_err(|e| e.to_string())?.filter_map(|e| e.ok().map(|x| x.path())).collect();
            entries.sort();
            for p in entries {
                if p.extension().and_then(|x| x.to_str()) == Some("c") { c_units.push(p); }
                else if p.extension().and_then(|x| x.to_str()) == Some("cpp") { cpp_units.push(p); }
            }
            c_units.extend([
                drv_root.join("dada-wlan/diag.c"), drv_root.join("dada-wlan/resource_contract.c"),
                drv_root.join("dada-wlan/wmi_ready.c"), drv_root.join("dada-touch/drv/entry_trace.c"),
                drv_root.join("dada-touch/drv/smmu_snapshot.c"),
            ]);
            for (arc, sym) in [
                (km_lib.join("ntoskrnl.lib"), "__GSHandlerCheck"),
                (km_lib.join("libcntpr.lib"), "__security_push_cookie"),
            ] {
                extra_objs.push(extract_archive_symbol_obj(&arc, sym, out_dir)?);
            }
            libs.extend([
                wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib"), km_lib.join("cng.lib"),
                strip_impcall(&km_lib.join("netcx/kmdf/adapter/2.5/netadaptercxstub.lib"), out_dir)?,
                strip_impcall(&km_lib.join("wificx/1.2/wificxstub.lib"), out_dir)?,
                strip_impcall(&km_lib.join("wlan/2.0/WificxTLVGenParse.lib"), out_dir)?,
            ]);
            (sys_name, inf_src, entry, hwid) = ("dada_wlan", drv_root.join("dada-wlan/dada_wlan.inf"), "DadaWlanImageEntry", "ACPI\\DADW7861");
        }
        "bluetooth" => {
            let s = drv_root.join("dada-bluetooth");
            for u in ["driver", "uart", "firmware", "diagnostic"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone()]);
            (sys_name, inf_src, entry, hwid) = ("dada_bluetooth", s.join("dada_bluetooth.inf"), "DadaBluetoothEntry", "ROOT\\DADABLUETOOTH");
        }
        "battery" => {
            let s = drv_root.join("dada-battery");
            for u in ["driver", "gauge"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("battc.lib"), km_lib.join("wmilib.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_battery", s.join("dada_battery.inf"), "DadaBatteryEntry", "ROOT\\DADABATTERY");
        }
        "power" => {
            let s = drv_root.join("dada-power");
            for u in ["driver", "buck_policy", "dp_edid", "dp_phy_ctrl", "dp_wcd939x", "fastchg", "i2c_gpio", "nu1652", "pmic_client", "sc8585", "spmi_v7", "usb_typec"] {
                c_units.push(s.join(format!("{u}.c")));
            }
            c_units.push(drv_root.join("dada-usb-power/mca_wire.c"));
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_power", s.join("dada_power.inf"), "DadaPowerEntry", "ROOT\\DADAPOWER");
        }
        "keys" => {
            let s = drv_root.join("dada-keys");
            for u in ["driver", "hardware", "core", "feedback", "compat"] { c_units.push(s.join(format!("{u}.c"))); }
            for (arc, sym) in [
                (km_lib.join("ntoskrnl.lib"), "__GSHandlerCheck"),
                (km_lib.join("libcntpr.lib"), "__security_push_cookie"),
            ] {
                extra_objs.push(extract_archive_symbol_obj(&arc, sym, out_dir)?);
            }
            libs.extend([
                strip_impcall(&km_lib.join("vhfkm.lib"), out_dir)?,
                wdf_entry.clone(), wdf_ldr.clone(),
            ]);
            extra_link_flags.extend([
                "/alternatename:_InterlockedCompareExchange=DadaInterlockedCompareExchange".into(),
                "/alternatename:_InterlockedExchange=DadaInterlockedExchange".into(),
                "/alternatename:_InterlockedDecrement=DadaInterlockedDecrement".into(),
            ]);
            (sys_name, inf_src, entry, hwid) = ("dada_keys", s.join("dada_keys.inf"), "DadaKeysEntry", "ROOT\\DADAKEYS");
        }
        "cpupwr" => {
            let s = drv_root.join("dada-cpupwr");
            for u in ["power", "pep", "scmi", "thermal", "diagnostic", "ddr"] { c_units.push(s.join(format!("{u}.c"))); }
            extra_link_flags.push("/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure".into());
            (sys_name, inf_src, entry, hwid) = ("dada_cpupwr", s.join("dada_cpupwr.inf"), "DadaCpuPowerEntry", "ACPI\\ACPI0007");
        }
        "sensors" => {
            let s = drv_root.join("dada-sensors");
            for u in ["driver", "transport", "proto", "als_cal", "adsp_pas", "audio_glink", "pmic_glink"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_sensors", s.join("dada_sensors.inf"), "DadaSensorsEntry", "ROOT\\DADASENSORS");
        }
        "audio" => {
            let s = drv_root.join("dada-audio");
            for u in ["audioreach_pkt", "i2c_cs35l43", "mic_wcd9395", "audio_engine"] { c_units.push(s.join(format!("{u}.c"))); }
            for u in ["wavert", "bth_hfp"] { cpp_units.push(s.join(format!("{u}.cpp"))); }
            libs.extend([km_lib.join("portcls.lib"), km_lib.join("ksguid.lib"), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_audio", s.join("dada_audio.inf"), "DadaAudioEntry", "ROOT\\DADAAUDIO");
        }
        "haptics" => {
            let s = drv_root.join("dada-haptics");
            for u in ["driver", "hardware", "core", "compat"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_haptics", s.join("dada_haptics.inf"), "DadaHapticsEntry", "ROOT\\DADAHAPTICS");
        }
        "nfc" => {
            let s = drv_root.join("dada-nfc");
            for u in ["km_driver", "km_hardware", "core", "compat"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_nfc_hw", s.join("dada_nfc_hw.inf"), "DadaNfcHwEntry", "ROOT\\DADANFCHW");
        }
        "ir" => {
            let s = drv_root.join("dada-ir");
            for u in ["core", "hardware", "driver"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone()]);
            (sys_name, inf_src, entry, hwid) = ("dada_ir", s.join("dada_ir.inf"), "DadaIrEntry", "ROOT\\DADAIR");
        }
        "modem" => {
            let s = drv_root.join("dada-modem");
            for u in ["driver", "transport", "mpss_pas", "ipa", "qtee"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_modem", s.join("dada_modem.inf"), "DadaModemEntry", "ROOT\\DADAMODEM");
        }
        "wwan" => {
            let s = drv_root.join("dada-wwan");
            km_flags.extend([
                "-DNET_VERSION_MAJOR=2".into(), "-DNET_VERSION_MINOR=5".into(),
                "-DMBB_VERSION_MAJOR=1".into(), "-DMBB_VERSION_MINOR=0".into(),
                "-isystem".into(), inc.join("netcx/shared/1.0").to_string_lossy().into(),
                "-isystem".into(), sdk.join("shared/netcx/shared/1.0").to_string_lossy().into(),
                "-isystem".into(), inc.join("km/netcx/kmdf/adapter/2.5").to_string_lossy().into(),
                "-isystem".into(), inc.join("km/mbbcx/1.0").to_string_lossy().into(),
            ]);
            c_units.extend([s.join("dada_wwan.c"), drv_root.join("dada-modem/proto.c")]);
            libs.extend([
                wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib"),
                strip_impcall(&km_lib.join("netcx/kmdf/adapter/2.5/netadaptercxstub.lib"), out_dir)?,
                strip_impcall(&km_lib.join("mbbcx/1.0/mbbcxstub.lib"), out_dir)?,
            ]);
            (sys_name, inf_src, entry, hwid) = ("dada_wwan", s.join("dada_wwan.inf"), "DadaWwanEntry", "ROOT\\DADAWWAN");
        }
        "fp" => {
            let s = drv_root.join("dada-fp");
            for u in ["driver", "hw", "qtee_fp", "wbdi", "fp_proto", "fp_wbdi_codec", "fp_state"] { c_units.push(s.join(format!("{u}.c"))); }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_fp", s.join("dada_fp.inf"), "DadaFpEntry", "ROOT\\DADAFP");
        }
        "isp" => {
            let s = drv_root.join("dada-isp");
            for u in ["driver", "hfi_proto", "icp_pas", "sensor_desc", "sensor_bus", "aaa_ctrl", "actuator_ois_flash"] {
                c_units.push(s.join(format!("{u}.c")));
            }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("libcntpr.lib")]);
            (sys_name, inf_src, entry, hwid) = ("dada_isp", s.join("dada_isp.inf"), "DadaIspEntry", "ROOT\\DADAISP");
        }
        "winufs" => {
            let s = drv_root.join("dada-winufs");
            for unit in ["qcom_scm_ice", "fscrypt_lite", "f2fs_vhdx_ro", "vdisk_scsi", "ufs_hw", "driver"] {
                c_units.push(s.join(format!("{unit}.c")));
            }
            libs.push(km_lib.join("storport.lib"));
            (sys_name, inf_src, entry, hwid) = ("dada_winufs", s.join("dada_winufs.inf"), "GsDriverEntry", "ACPI\\CLFN8750");
        }
        "qcdxkm8750" => {
            let board = drv_root.join("dada-accelerators");
            let gpu = drv_root.join("qcom-gpu");
            let zap = opts.stock_zap.map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("/mnt/g/dada-woa-media/gpu-npu-dada-20261128/hardware/gpu/gen80000_zap.mbn"));
            if !zap.is_file() {
                return Err(format!("Missing gen80000_zap.mbn (pass --stock-zap <path>): {}", zap.display()));
            }
            parse_stock_zap_to_header(&zap, &out_dir.join("stock-zap.h"))?;
            km_flags.extend(["-DQCDX_KM_8750".into(), "-I".into(), out_dir.to_string_lossy().into()]);
            c_units.push(board.join("entry.c"));
            for u in ["hardware", "power", "mmu", "gmu", "gpu"] { c_units.push(gpu.join(format!("{u}.c"))); }
            for u in ["qcdx_miniport", "qcdx_display", "qcdx_dpu", "qcdx_iris_vpu", "qcdx_adapter_info", "qcdx_memory", "qcdx_escape", "qcdx_scheduler"] {
                c_units.push(gpu.join("wddm").join(format!("{u}.c")));
            }
            c_units.extend([
                drv_root.join("dada-display/command.c"), drv_root.join("dada-display/te.c"),
                board.join("gpu-render.c"), board.join("gpu-pas.c"), board.join("gpu-trace.c"),
            ]);
            let smc_obj = out_dir.join("smc.obj");
            run_capture("clang-18", &["--target=aarch64-windows-msvc".into(), "-c".into(), board.join("gpu-smc.S").to_string_lossy().into(), "-o".into(), smc_obj.to_string_lossy().into()], &[])?;
            extra_objs.push(smc_obj);
            for (arc, sym) in [
                (km_lib.join("ntoskrnl.lib"), "__GSHandlerCheck"),
                (km_lib.join("libcntpr.lib"), "__security_push_cookie"),
            ] {
                extra_objs.push(extract_archive_symbol_obj(&arc, sym, out_dir)?);
            }
            let inf_bytes = fs::read(board.join("qcdxkm8750.inf")).map_err(|e| e.to_string())?;
            let ver = extract_driver_ver(&inf_bytes)?;
            extra_objs.push(compile_version_rc(&board, &sdk, "qcdxkm8750", &ver, "Qualcomm Adreno 830", out_dir)?);
            libs.push(strip_impcall(&km_lib.join("displib.lib"), out_dir)?);
            extra_link_flags.push("/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure".into());
            (sys_name, inf_src, entry, hwid) = ("qcdxkm8750", board.join("qcdxkm8750.inf"), "DadaAcceleratorEntry", "ACPI\\QCOM0F36");
        }
        "dada_cdsp" => {
            let board = drv_root.join("dada-accelerators");
            let npu = drv_root.join("qcom-npu");
            km_flags.extend(["-DDADA_KMDF".into(), "-DDADA_CDSP".into()]);
            c_units.push(board.join("entry.c"));
            for u in ["driver", "client", "link", "memory", "iommu", "rpc", "heap", "scheduler", "dada-cdsp-stage", "dada-cdsp-pas"] {
                c_units.push(npu.join(format!("{u}.c")));
            }
            libs.extend([wdf_entry.clone(), wdf_ldr.clone(), km_lib.join("cng.lib")]);
            extra_link_flags.push("/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure".into());
            (sys_name, inf_src, entry, hwid) = ("dada_cdsp", board.join("dada_cdsp.inf"), "DadaAcceleratorEntry", "ACPI\\DADN8750");
        }
        "dada_npu_mcdm" => {
            let board = drv_root.join("dada-accelerators");
            let npu = drv_root.join("qcom-npu");
            c_units.extend([board.join("entry.c"), npu.join("mcdm/miniport.c")]);
            for (arc, sym) in [
                (km_lib.join("ntoskrnl.lib"), "__GSHandlerCheck"),
                (km_lib.join("libcntpr.lib"), "__security_push_cookie"),
            ] {
                extra_objs.push(extract_archive_symbol_obj(&arc, sym, out_dir)?);
            }
            let inf_bytes = fs::read(board.join("dada_npu_mcdm.inf")).map_err(|e| e.to_string())?;
            let ver = extract_driver_ver(&inf_bytes)?;
            extra_objs.push(compile_version_rc(&board, &sdk, "dada_npu_mcdm", &ver, "Qualcomm Hexagon Compute", out_dir)?);
            libs.push(strip_impcall(&km_lib.join("displib.lib"), out_dir)?);
            let prov = opts.fastrpc_import.map(|p| p.to_path_buf()).unwrap_or_else(|| out_dir.parent().unwrap().join("dada_cdsp/dada_cdsp.lib"));
            if prov.is_file() { libs.push(prov); }
            extra_link_flags.push("/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure".into());
            (sys_name, inf_src, entry, hwid) = ("dada_npu_mcdm", board.join("dada_npu_mcdm.inf"), "DadaAcceleratorEntry", "ROOT\\DADANPU");
        }
        _ => return Err(format!("Unknown driver target: {driver} (run `dada-cli list`)")),
    }

    let mut objs = extra_objs;
    for src in &c_units {
        let stem = format!("{}_{}", src.parent().unwrap().file_name().unwrap().to_string_lossy(), src.file_stem().unwrap().to_string_lossy());
        let obj = out_dir.join(format!("{stem}.obj"));
        let mut args = km_flags.clone();
        args.extend(["-c".into(), src.to_string_lossy().into(), "-o".into(), obj.to_string_lossy().into()]);
        run_capture("clang-18", &args, &[])?;
        objs.push(obj);
    }
    for src in &cpp_units {
        let stem = format!("cpp_{}", src.file_stem().unwrap().to_string_lossy());
        let obj = out_dir.join(format!("{stem}.obj"));
        let mut args: Vec<String> = km_flags.iter().filter(|f| *f != "-std=c17").cloned().collect();
        args.extend([
            "-std=c++17".into(), "-fno-exceptions".into(), "-fno-rtti".into(),
            "-Wno-elaborated-enum-base".into(),
            "-c".into(), src.to_string_lossy().into(), "-o".into(), obj.to_string_lossy().into(),
        ]);
        run_capture("clang-18", &args, &[])?;
        objs.push(obj);
    }

    let sys_out = out_dir.join(format!("{sys_name}.sys"));
    let mut link_args: Vec<String> = objs.iter().map(|p| p.to_string_lossy().into()).collect();
    link_args.extend(libs.iter().map(|p| p.to_string_lossy().into()));
    link_args.extend(extra_link_flags);
    link_args.extend([
        format!("/entry:{entry}"), "/machine:ARM64".into(), "/subsystem:native,10.0".into(),
        "/driver".into(), "/nodefaultlib".into(), "/dynamicbase".into(), "/nxcompat".into(),
        "/integritycheck".into(), "/release".into(), "/tsaware:no".into(), "/opt:ref".into(),
        "/timestamp:0".into(), format!("/out:{}", sys_out.display()),
    ]);
    run_capture("lld-link-18", &link_args, &[])?;
    check_arm64_pe(&sys_out, 1, true)?;

    let inf_name = inf_src.file_name().unwrap().to_string_lossy().into_owned();
    let inf_out = out_dir.join(&inf_name);
    fs::copy(&inf_src, &inf_out).map_err(|e| format!("copy {}: {e}", inf_src.display()))?;

    // Optional user-mode companion binaries for sensors / power / modem
    if driver == "fp" {
        let gs = extract_archive_symbol_obj(&km_lib.join("ntoskrnl.lib"), "__GSHandlerCheck", out_dir)?;
        crate::fp::build(&drv_root.join("dada-fp"), &sdk, &inc, &builtin, &vfs, out_dir, &gs)?;
    } else if driver == "power" {
        let s = drv_root.join("dada-power");
        let k32 = make_dll_import_lib("kernel32", &["ExitProcess","GetStdHandle","WriteFile","CreateFileW","CloseHandle","GetLastError","DeviceIoControl","GetCommandLineW","Sleep"], out_dir)?;
        let ucrt = make_dll_import_lib("ucrtbase", &["memcpy","memset","memcmp","strlen"], out_dir)?;
        let um_flags: Vec<String> = vec![
            "--target=aarch64-windows-msvc".into(), "-ivfsoverlay".into(), vfs.to_string_lossy().into(),
            "-std=c17".into(), "-Os".into(), "-ffreestanding".into(), "-fno-builtin".into(),
            "-nostdinc".into(), "-fno-stack-protector".into(), "-mno-stack-arg-probe".into(),
            "-D_ARM64_=1".into(), "-D_WIN64=1".into(), "-DUNICODE".into(), "-D_UNICODE".into(),
            "-D_WIN32_WINNT=0x0a00".into(), "-isystem".into(), builtin.to_string_lossy().into(),
            "-isystem".into(), sdk.join("shared").to_string_lossy().into(),
            "-isystem".into(), sdk.join("um").to_string_lossy().into(),
            "-isystem".into(), inc.join("km/crt").to_string_lossy().into(),
        ];
        let mut a = um_flags;
        a.extend(["-c".into(), s.join("dada_power_cli.c").to_string_lossy().into(), "-o".into(), out_dir.join("um_cli.obj").to_string_lossy().into()]);
        run_capture("clang-18", &a, &[])?;
        run_capture("lld-link-18", &[
            out_dir.join("um_cli.obj").to_string_lossy().into(),
            k32.to_string_lossy().into(), ucrt.to_string_lossy().into(),
            "/machine:ARM64".into(), "/entry:mainCRTStartup".into(), "/subsystem:console".into(),
            "/nodefaultlib".into(), "/dynamicbase".into(), "/nxcompat".into(), "/opt:ref".into(), "/timestamp:0".into(),
            format!("/out:{}", out_dir.join("dada_power_cli.exe").display()),
        ], &[])?;
        check_arm64_pe(&out_dir.join("dada_power_cli.exe"), 3, false)?;
    } else if driver == "modem" {
        let s = drv_root.join("dada-modem");
        let k32 = make_dll_import_lib("kernel32", &["ExitProcess","GetStdHandle","WriteFile","ReadFile","FlushFileBuffers","CreateFileW","CloseHandle","GetLastError","DeviceIoControl","SetFilePointerEx","GetFileAttributesW","GetFileAttributesExW","GetModuleFileNameW","CreateDirectoryW","RemoveDirectoryW","CopyFileW","DeleteFileW","MoveFileExW","SetFilePointer","GetFileSizeEx","GetSystemTimeAsFileTime","GetSystemTime","FindFirstFileW","FindNextFileW","FindClose","CreateEventW","SetEvent","ResetEvent","WaitForSingleObject","WaitForMultipleObjects","GetCommandLineW","Sleep","CreateThread","VirtualAlloc","VirtualFree","LocalFree","CreateNamedPipeW","ConnectNamedPipe","DisconnectNamedPipe","GetOverlappedResult","CancelIoEx","InitializeCriticalSection","DeleteCriticalSection","EnterCriticalSection","LeaveCriticalSection","GetTickCount","GetCurrentProcess"], out_dir)?;
        let adv = make_dll_import_lib("advapi32", &["RegisterServiceCtrlHandlerW","SetServiceStatus","StartServiceCtrlDispatcherW","OpenSCManagerW","OpenServiceW","ControlService","StartServiceW","QueryServiceStatus","CloseServiceHandle","ConvertStringSecurityDescriptorToSecurityDescriptorW","OpenProcessToken","AdjustTokenPrivileges","RegOpenKeyExW","RegQueryValueExW","RegCloseKey"], out_dir)?;
        let ucrt = make_dll_import_lib("ucrtbase", &["memcpy","memset","memmove","memcmp","memchr","strlen","strcmp","strncmp"], out_dir)?;
        let winmm = make_dll_import_lib("winmm", &["waveOutGetNumDevs","waveOutGetDevCapsW","waveOutMessage","waveOutOpen","waveOutPrepareHeader","waveOutWrite","waveOutUnprepareHeader","waveOutReset","waveOutClose","waveInGetNumDevs","waveInGetDevCapsW","waveInMessage","waveInOpen","waveInPrepareHeader","waveInAddBuffer","waveInStart","waveInStop","waveInReset","waveInUnprepareHeader","waveInClose"], out_dir)?;
        let um_flags: Vec<String> = vec![
            "--target=aarch64-windows-msvc".into(), "-ivfsoverlay".into(), vfs.to_string_lossy().into(),
            "-std=c17".into(), "-Os".into(), "-ffreestanding".into(), "-fno-builtin".into(),
            "-nostdinc".into(), "-fno-stack-protector".into(), "-mno-stack-arg-probe".into(),
            "-D_ARM64_=1".into(), "-D_WIN64=1".into(), "-DUNICODE".into(), "-D_UNICODE".into(),
            "-D_WIN32_WINNT=0x0a00".into(), "-isystem".into(), builtin.to_string_lossy().into(),
            "-isystem".into(), sdk.join("shared").to_string_lossy().into(),
            "-isystem".into(), sdk.join("um").to_string_lossy().into(),
            "-isystem".into(), inc.join("km/crt").to_string_lossy().into(),
        ];
        let svc_units = ["proto","qtee_proto","qtee_svc","ims_dcm","ims_dcm_svc","wms","voice","phone_ipc_proto","phone_ipc","voice_audio_proto","voice_audio","mbim","mbim_bridge","service"];
        for u in svc_units.iter().chain(["collector"].iter()) {
            let mut a = um_flags.clone();
            a.extend(["-c".into(), s.join(format!("{u}.c")).to_string_lossy().into(), "-o".into(), out_dir.join(format!("um_{u}.obj")).to_string_lossy().into()]);
            run_capture("clang-18", &a, &[])?;
        }
        let mut la: Vec<String> = svc_units.iter().map(|u| out_dir.join(format!("um_{u}.obj")).to_string_lossy().into()).collect();
        la.extend([k32.to_string_lossy().into(), adv.to_string_lossy().into(), ucrt.to_string_lossy().into(), winmm.to_string_lossy().into()]);
        la.extend(["/machine:ARM64".into(), "/entry:mainCRTStartup".into(), "/subsystem:console".into(), "/nodefaultlib".into(), "/dynamicbase".into(), "/nxcompat".into(), "/opt:ref".into(), "/timestamp:0".into(), format!("/out:{}", out_dir.join("dada_modem_service.exe").display())]);
        run_capture("lld-link-18", &la, &[])?;
        check_arm64_pe(&out_dir.join("dada_modem_service.exe"), 3, false)?;
        run_capture("lld-link-18", &[
            out_dir.join("um_collector.obj").to_string_lossy().into(),
            out_dir.join("um_proto.obj").to_string_lossy().into(),
            out_dir.join("um_qtee_proto.obj").to_string_lossy().into(),
            out_dir.join("um_qtee_svc.obj").to_string_lossy().into(),
            k32.to_string_lossy().into(), adv.to_string_lossy().into(), ucrt.to_string_lossy().into(),
            "/machine:ARM64".into(), "/entry:mainCRTStartup".into(), "/subsystem:console".into(),
            "/nodefaultlib".into(), "/dynamicbase".into(), "/nxcompat".into(), "/opt:ref".into(), "/timestamp:0".into(),
            format!("/out:{}", out_dir.join("dada_modem_collector.exe").display()),
        ], &[])?;
        check_arm64_pe(&out_dir.join("dada_modem_collector.exe"), 3, false)?;
    } else if driver == "sensors" {
        let s = drv_root.join("dada-sensors");
        let k32 = make_dll_import_lib("kernel32", &["ExitProcess","GetStdHandle","WriteFile","ReadFile","FlushFileBuffers","CreateFileW","CloseHandle","GetLastError","DeviceIoControl","GetFileSizeEx","SetFilePointerEx","GetFileAttributesW","GetFileAttributesExW","GetModuleFileNameW","CreateDirectoryW","RemoveDirectoryW","DeleteFileW","MoveFileExW","CopyFileW","FindFirstFileW","FindNextFileW","FindClose","GetEnvironmentVariableW","CreateEventW","SetEvent","WaitForSingleObject","WaitForMultipleObjects","GetOverlappedResult","CancelIoEx","CreateThread","GetCurrentProcessId","GetCommandLineW","Sleep"], out_dir)?;
        let adv = make_dll_import_lib("advapi32", &["RegisterServiceCtrlHandlerW","SetServiceStatus","StartServiceCtrlDispatcherW","RegOpenKeyExW","RegQueryValueExW","RegCloseKey"], out_dir)?;
        let ucrt = make_dll_import_lib("ucrtbase", &["memcpy","memset","memcmp","memchr","strlen","strcmp","strncmp","strstr"], out_dir)?;
        let um_flags: Vec<String> = vec![
            "--target=aarch64-windows-msvc".into(), "-ivfsoverlay".into(), vfs.to_string_lossy().into(),
            "-std=c17".into(), "-Os".into(), "-ffreestanding".into(), "-fno-builtin".into(),
            "-nostdinc".into(), "-fno-stack-protector".into(), "-mno-stack-arg-probe".into(),
            "-D_ARM64_=1".into(), "-D_WIN64=1".into(), "-DUNICODE".into(), "-D_UNICODE".into(),
            "-D_WIN32_WINNT=0x0a00".into(), "-isystem".into(), builtin.to_string_lossy().into(),
            "-isystem".into(), sdk.join("shared").to_string_lossy().into(),
            "-isystem".into(), sdk.join("um").to_string_lossy().into(),
            "-isystem".into(), inc.join("km/crt").to_string_lossy().into(),
        ];
        for u in ["vfs_core", "als_cal", "service", "collector"] {
            let mut a = um_flags.clone();
            a.extend(["-c".into(), s.join(format!("{u}.c")).to_string_lossy().into(), "-o".into(), out_dir.join(format!("um_{u}.obj")).to_string_lossy().into()]);
            run_capture("clang-18", &a, &[])?;
        }
        for (exe, objs_u, extra_lib) in [
            ("dada_sensors_service.exe", vec!["um_vfs_core.obj", "um_als_cal.obj", "um_service.obj"], Some(&adv)),
            ("dada_sensors_collector.exe", vec!["um_collector.obj"], Some(&adv)),
        ] {
            let mut la: Vec<String> = objs_u.iter().map(|o| out_dir.join(o).to_string_lossy().into()).collect();
            la.push(k32.to_string_lossy().into());
            if let Some(al) = extra_lib { la.push(al.to_string_lossy().into()); }
            la.push(ucrt.to_string_lossy().into());
            la.extend(["/machine:ARM64".into(), "/entry:mainCRTStartup".into(), "/subsystem:console".into(), "/nodefaultlib".into(), "/dynamicbase".into(), "/nxcompat".into(), "/opt:ref".into(), "/timestamp:0".into(), format!("/out:{}", out_dir.join(exe).display())]);
            run_capture("lld-link-18", &la, &[])?;
            check_arm64_pe(&out_dir.join(exe), 3, false)?;
        }
    }

    let receipt = format!(
        "{{\n  \"target\": \"ARM64\",\n  \"driver\": {},\n  \"hardwareId\": {},\n  \"sys\": {},\n  \"sha256\": {}\n}}\n",
        json_escape(driver),
        json_escape(hwid),
        json_escape(&format!("{sys_name}.sys")),
        json_escape(&sha256_file(&sys_out)?),
    );
    fs::write(out_dir.join("build.json"), receipt).map_err(|e| e.to_string())?;
    println!("[OK] Built {driver:14} -> {} (sha256={})", sys_out.display(), &sha256_file(&sys_out)?[..16]);
    Ok(())
}

// ---- Host ASan/UBSan Regression Test Runner ----
pub fn run_host_test(root: &Path, name: &str) -> Result<(), String> {
    let drv = root.join("sources/woa-dada/src");
    let tmp = root.join("artifacts/_host-tests");
    fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
    let bin = tmp.join(format!("test_{name}"));

    let mut flags: Vec<String> = vec![
        "-std=c17".into(), "-O1".into(), "-g".into(),
        "-fsanitize=address,undefined".into(), "-fno-omit-frame-pointer".into(),
        "-Wall".into(), "-Wextra".into(),
    ];
    let mut srcs: Vec<PathBuf> = Vec::new();
    match name {
        "audio" => {
            let s = drv.join("dada-audio");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("audioreach_pkt.c"), s.join("tests/dada_audio_test.c")]);
        }
        "fp" => {
            let s = drv.join("dada-fp");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("fp_proto.c"), s.join("fp_state.c"), s.join("fp_wbdi_codec.c"), s.join("tests/test_fp_core.c")]);
        }
        "haptics" => {
            let s = drv.join("dada-haptics");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("compat.c"), s.join("core.c"), s.join("tests/haptics_test.c")]);
        }
        "ir" => {
            let s = drv.join("dada-ir");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("core.c"), s.join("tests/dada_ir_test.c")]);
        }
        "isp" => {
            let s = drv.join("dada-isp");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("aaa_ctrl.c"), s.join("hfi_proto.c"), s.join("sensor_desc.c"), s.join("tests/dada_isp_test.c")]);
        }
        "keys" => {
            let s = drv.join("dada-keys");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            for (sub, unit) in [("core", vec!["core.c", "feedback.c", "tests/core_test.c"]), ("compat", vec!["compat.c", "tests/compat_test.c"])] {
                let b = tmp.join(format!("test_keys_{sub}"));
                let mut a = flags.clone();
                for u in unit { a.push(s.join(u).to_string_lossy().into()); }
                a.extend(["-o".into(), b.to_string_lossy().into()]);
                run_capture("clang-18", &a, &[])?;
                run_capture(&b.to_string_lossy(), &[], &[])?;
            }
            println!("[PASS] test {name}");
            return Ok(());
        }
        "modem" => {
            let s = drv.join("dada-modem");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            for u in ["ims_dcm.c", "mbim.c", "phone_ipc_proto.c", "proto.c", "qtee_proto.c", "voice.c", "voice_audio_proto.c", "wms.c", "tests/dada_modem_test.c"] {
                srcs.push(s.join(u));
            }
        }
        "nfc" => {
            let s = drv.join("dada-nfc");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("compat.c"), s.join("core.c"), s.join("tests/nfc_test.c")]);
        }
        "sensors" => {
            let s = drv.join("dada-sensors");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("als_cal.c"), s.join("audio_glink.c"), s.join("proto.c"), s.join("vfs_core.c"), s.join("tests/dada_sensors_test.c")]);
        }
        "smmu" => {
            let s = drv.join("dada-smmu");
            flags.extend(["-I".into(), s.to_string_lossy().into()]);
            srcs.extend([s.join("core.c"), drv.join("dada-touch/drv/smmu_snapshot.c"), s.join("tests/dada_smmu_test.c")]);
        }
        "touch" => {
            let s = drv.join("dada-touch");
            flags.extend(["-I".into(), s.join("drv").to_string_lossy().into()]);
            let cases: &[(&str, &[&str])] = &[
                ("report_format", &["report_format"]),
                ("tcm", &["tcm", "report_format"]),
                ("smmu_snapshot", &["smmu_snapshot"]),
            ];
            for (tname, units) in cases {
                let test_src = s.join("tests").join(format!("{tname}_test.c"));
                if !test_src.is_file() { continue; }
                let b = tmp.join(format!("test_touch_{tname}"));
                let mut a = flags.clone();
                for u in *units { a.push(s.join("drv").join(format!("{u}.c")).to_string_lossy().into()); }
                a.push(test_src.to_string_lossy().into());
                a.extend(["-o".into(), b.to_string_lossy().into()]);
                run_capture("clang-18", &a, &[])?;
                run_capture(&b.to_string_lossy(), &[], &[])?;
            }
            println!("[PASS] test {name}");
            return Ok(());
        }
        "amu-auto" => {
            let s = root.join("sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg");
            let mut a = flags;
            a.extend(["-I".into(), s.join("Include").to_string_lossy().into(), s.join("Tests/AmuAutoTest.c").to_string_lossy().into(), "-o".into(), bin.to_string_lossy().into()]);
            run_capture("clang-18", &a, &[])?;
            if let Ok(k) = resolve_kernel(root, None) {
                run_capture(&bin.to_string_lossy(), &[k.to_string_lossy().into()], &[])?;
                println!("[PASS] test {name}");
            } else {
                println!("[SKIP] test {name} (compiled OK; provide local ntoskrnl.exe to execute)");
            }
            return Ok(());
        }
        "qcdx-mmu48" => {
            flags.extend(["-I".into(), drv.join("qcom-gpu/wddm").to_string_lossy().into()]);
            srcs.push(root.join("tools/qcdx_mmu48_test.c"));
        }
        "qcdx-va-escape" => {
            flags.extend(["-I".into(), drv.join("qcom-gpu/wddm").to_string_lossy().into()]);
            srcs.push(root.join("tools/qcdx_va_escape_test.c"));
        }
        _ => return Err(format!("Unknown test target: {name}")),
    }

    let mut args = flags;
    for s in srcs {
        args.push(s.to_string_lossy().into());
    }
    args.extend(["-o".into(), bin.to_string_lossy().into(), "-lm".into()]);
    run_capture("clang-18", &args, &[])?;
    run_capture(&bin.to_string_lossy(), &[], &[])?;
    println!("[PASS] test {name}");
    Ok(())
}
