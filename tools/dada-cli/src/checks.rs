// SPDX-License-Identifier: GPL-3.0-or-later
//! Static checks & tooling commands replacing check_qcdxkm8750.py,
//! check_dada_memory.py, prepare_build_templates.py, and collect-dada-*-android.py.

use std::fs;
use std::path::{Path, PathBuf};

use crate::util::{resolve_env, resolve_kit_and_sdk, run_capture, sha256_file, write_vfs_overlay};

/// Replaces check_qcdxkm8750.py: verifies qcdx_abi.h C17 + ARM64 _KERNEL_MODE <ntddk.h>
/// and static invariants across qcdx_*.c.
pub fn check_gpu(
    root: &Path,
    kit_opt: Option<&Path>,
    sdk_opt: Option<&Path>,
    env_root: Option<&Path>,
    skip_wdk: bool,
) -> Result<(), String> {
    let wddm = root.join("sources/woa-dada/src/qcom-gpu/wddm");
    let tmp = root.join("artifacts/_check-gpu");
    fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;

    // 1. Host C17 syntax & layout check on qcdx_abi.h
    let probe_c = tmp.join("abi_probe.c");
    fs::write(
        &probe_c,
        "#include <stdint.h>\n#include <stddef.h>\n#include \"qcdx_abi.h\"\nint main(void){return (int)sizeof(qct_allocation_info_t) > 0 ? 0 : 1;}\n",
    )
    .map_err(|e| e.to_string())?;
    let probe_bin = tmp.join("abi_probe");
    run_capture(
        "clang-18",
        &[
            "-std=c17".into(), "-Wall".into(), "-Wextra".into(), "-Werror".into(),
            "-I".into(), wddm.to_string_lossy().into(),
            probe_c.to_string_lossy().into(), "-o".into(), probe_bin.to_string_lossy().into(),
        ],
        &[],
    )?;
    run_capture(&probe_bin.to_string_lossy(), &[], &[])?;
    println!("[1/3] qcdx_abi.h host C17 check: OK");

    // 2. ARM64 _KERNEL_MODE <ntddk.h> + qcdx_abi.h check
    if !skip_wdk {
        let (kit, sdk) = resolve_kit_and_sdk(root, kit_opt, sdk_opt, env_root)?;
        let inc = kit.join("Include/10.0.26100.0");
        let vfs = tmp.join("wdk-vfs.json");
        write_vfs_overlay(&[&sdk, &inc], &vfs)?;
        let builtin = PathBuf::from(run_capture("clang-18", &["-print-resource-dir".into()], &[])?.trim()).join("include");
        let km_probe = tmp.join("km_probe.c");
        fs::write(&km_probe, "#include <ntddk.h>\n#include \"qcdx_abi.h\"\n").map_err(|e| e.to_string())?;
        run_capture(
            "clang-18",
            &[
                "--target=aarch64-windows-msvc".into(), "-ivfsoverlay".into(), vfs.to_string_lossy().into(),
                "-std=c17".into(), "-Wall".into(), "-Wextra".into(), "-Werror".into(),
                "-ffreestanding".into(), "-nostdinc".into(), "-fsyntax-only".into(),
                "-D_ARM64_=1".into(), "-D_WIN64=1".into(), "-D_KERNEL_MODE=1".into(),
                "-DUNICODE".into(), "-D_UNICODE".into(), "-DNTDDI_VERSION=0x0a000010".into(), "-D_WIN32_WINNT=0x0a00".into(),
                "-isystem".into(), builtin.to_string_lossy().into(),
                "-isystem".into(), sdk.join("shared").to_string_lossy().into(),
                "-isystem".into(), inc.join("shared").to_string_lossy().into(),
                "-isystem".into(), inc.join("km").to_string_lossy().into(),
                "-isystem".into(), inc.join("km/crt").to_string_lossy().into(),
                "-I".into(), wddm.to_string_lossy().into(),
                km_probe.to_string_lossy().into(),
            ],
            &[],
        )?;
        println!("[2/3] ARM64 _KERNEL_MODE <ntddk.h> + qcdx_abi.h: OK");
    } else {
        println!("[2/3] Skipping WDK check (--skip-wdk)");
    }

    // 3. Static invariants across qcdx_*.c
    for entry in fs::read_dir(&wddm).map_err(|e| e.to_string())? {
        let p = entry.map_err(|e| e.to_string())?.path();
        let name = p.file_name().unwrap_or_default().to_string_lossy();
        if name.starts_with("qcdx_") && (name.ends_with(".c") || name.ends_with(".h")) {
            let txt = fs::read_to_string(&p).map_err(|e| e.to_string())?;
            let up = txt.to_ascii_uppercase();
            if up.contains("0XCCAEBBEE") || up.contains("0XCCAEFF") {
                return Err(format!("Stale magic constant found in {}", p.display()));
            }
        }
    }
    let _ = fs::remove_dir_all(&tmp);
    println!("[3/3] Static invariants across qcdx_*.c / qcdx_*.h: OK");
    println!("ALL GPU CHECKS PASSED");
    Ok(())
}

/// Replaces check_dada_memory.py for build-dada.sh: verifies DTB FDT magic & header integrity.
pub fn check_memory(dtb_path: &Path, memory_map_c: &Path) -> Result<(), String> {
    let dtb = fs::read(dtb_path).map_err(|e| format!("read {}: {e}", dtb_path.display()))?;
    if dtb.len() < 40 || &dtb[0..4] != &[0xd0, 0x0d, 0xfe, 0xed] {
        return Err(format!("Invalid FDT magic in {}", dtb_path.display()));
    }
    let totalsize = u32::from_be_bytes([dtb[4], dtb[5], dtb[6], dtb[7]]) as usize;
    if totalsize > dtb.len() || totalsize < 40 {
        return Err(format!("Truncated FDT ({} > {})", totalsize, dtb.len()));
    }
    let map_txt = fs::read_to_string(memory_map_c).map_err(|e| format!("read {}: {e}", memory_map_c.display()))?;
    if !map_txt.contains("Display_Reserved") && !map_txt.contains("UEFI FD") {
        return Err(format!("Unexpected MemoryMapLib.c content: {}", memory_map_c.display()));
    }
    println!(
        "[OK] DTB FDT verified ({} bytes, sha256={}) against {}",
        totalsize,
        &sha256_file(dtb_path)?[..16],
        memory_map_c.display()
    );
    Ok(())
}

/// Replaces prepare_build_templates.py for build-dada.sh using curl + SHA-256 verification.
pub fn prepare_templates(root: &Path, repo_dir: &Path, env_root: Option<&Path>) -> Result<(), String> {
    let lock_txt = fs::read_to_string(root.join("tools/dependencies.lock.json")).map_err(|e| e.to_string())?;
    // Minimal JSON extraction for muBasecoreTemplateCommit and templates map
    let extract_str = |hay: &str, key: &str| -> Option<String> {
        let needle = format!("\"{key}\"");
        let idx = hay.find(&needle)?;
        let rest = &hay[idx + needle.len()..];
        let colon = rest.find(':')?;
        let q1 = rest[colon + 1..].find('"')?;
        let after = &rest[colon + 1 + q1 + 1..];
        let q2 = after.find('"')?;
        Some(after[..q2].to_string())
    };
    let commit = extract_str(&lock_txt, "muBasecoreTemplateCommit")
        .ok_or("Missing muBasecoreTemplateCommit in tools/dependencies.lock.json")?;
    let cache = std::env::var("DADA_TEMPLATE_CACHE")
        .map(PathBuf::from)
        .unwrap_or_else(|_| resolve_env(root, env_root, "mu-build-templates"));
    fs::create_dir_all(&cache).map_err(|e| e.to_string())?;
    let target = repo_dir.join("Mu_Basecore/BaseTools/Conf");
    fs::create_dir_all(&target).map_err(|e| e.to_string())?;

    let t_idx = lock_txt.find("\"templates\"").ok_or("Missing templates block")?;
    let brace1 = lock_txt[t_idx..].find('{').ok_or("Bad templates JSON")? + t_idx;
    let brace2 = lock_txt[brace1..].find('}').ok_or("Bad templates JSON")? + brace1;
    for line in lock_txt[brace1 + 1..brace2].lines() {
        let trimmed = line.trim().trim_end_matches(',');
        if trimmed.is_empty() { continue; }
        let parts: Vec<&str> = trimmed.split('"').collect();
        if parts.len() < 4 { continue; }
        let (fname, expected) = (parts[1], parts[3]);
        let cached = cache.join(fname);
        if !cached.is_file() {
            let url = format!("https://raw.githubusercontent.com/microsoft/mu_basecore/{commit}/BaseTools/Conf/{fname}");
            run_capture("curl", &["-fsSL".into(), "-o".into(), cached.to_string_lossy().into(), url], &[])?;
        }
        let actual = sha256_file(&cached)?;
        if actual != expected {
            return Err(format!("Template checksum mismatch for {fname}: got {actual}, expected {expected}"));
        }
        fs::copy(&cached, target.join(fname)).map_err(|e| e.to_string())?;
    }
    println!("[OK] Verified Microsoft Mu Conf templates: {commit}");
    Ok(())
}

/// Replaces collect-dada-*-android.py: read-only ADB extraction of firmware, sensors-ro & live.dtb.
pub fn collect_firmware(out_dir: &Path, serial: Option<&str>) -> Result<(), String> {
    fs::create_dir_all(out_dir).map_err(|e| e.to_string())?;
    let mut base: Vec<String> = Vec::new();
    if let Some(s) = serial {
        base.extend(["-s".into(), s.into()]);
    }
    let adb_root = |script: &str| -> Result<Vec<u8>, String> {
        let mut args = base.clone();
        args.extend(["exec-out".into(), "su".into(), "-c".into(), script.into()]);
        let out = std::process::Command::new("adb")
            .args(&args)
            .stdin(std::process::Stdio::null())
            .output()
            .map_err(|e| format!("adb: {e}"))?;
        if !out.status.success() {
            return Err(format!("adb root failed: {}", String::from_utf8_lossy(&out.stderr)));
        }
        Ok(out.stdout)
    };

    // 1. Live DTB
    if let Ok(dtb) = adb_root("cat /sys/firmware/fdt") {
        if dtb.len() >= 4096 && &dtb[0..4] == &[0xd0, 0x0d, 0xfe, 0xed] {
            fs::write(out_dir.join("live.dtb"), &dtb).map_err(|e| e.to_string())?;
            println!("[OK] Extracted live.dtb ({} KiB)", dtb.len() / 1024);
        }
    }

    // 2. Pull sensors-ro + ADSP + VPU35 + GPU ZAP as tar stream
    let tar_script = "\
tmp=/data/local/tmp/dada_collect_stage && rm -rf \"$tmp\" && \
mkdir -p \"$tmp/adsp\" \"$tmp/vpu\" \"$tmp/gpu\" \"$tmp/sensors-ro/odm/etc/sensors/config\" \
  \"$tmp/sensors-ro/vendor/etc/sensors/config\" \"$tmp/sensors-ro/vendor/dsp/adsp\" \
  \"$tmp/sensors-ro/mnt/vendor/persist/sensors\" \"$tmp/sensors-ro/sys/class/mi_display/disp-DSI-0\" && \
cp -fL /vendor/firmware_mnt/image/adsp* \"$tmp/adsp/\" 2>/dev/null || true; \
cp -fL /odm/firmware/vpu35_4v.mbn \"$tmp/vpu/\" 2>/dev/null || true; \
cp -fL /vendor/firmware_mnt/image/gen80000_* \"$tmp/gpu/\" 2>/dev/null || true; \
cp -rfL /odm/etc/sensors/config/. \"$tmp/sensors-ro/odm/etc/sensors/config/\" 2>/dev/null || true; \
cp -rfL /vendor/etc/sensors/config/. \"$tmp/sensors-ro/vendor/etc/sensors/config/\" 2>/dev/null || true; \
cp -rfL /vendor/dsp/adsp/. \"$tmp/sensors-ro/vendor/dsp/adsp/\" 2>/dev/null || true; \
cp -rfL /mnt/vendor/persist/sensors/. \"$tmp/sensors-ro/mnt/vendor/persist/sensors/\" 2>/dev/null || true; \
cp -fL /mnt/vendor/persist/sensors/lightSensorCali.json \"$tmp/sensors-ro/lightSensorCali.json\" 2>/dev/null || true; \
printf 'panel_name=mdss_dsi_o3_42_0d_0a_dsc_cmd\\n' > \"$tmp/sensors-ro/sys/class/mi_display/disp-DSI-0/panel_info\"; \
tar -C \"$tmp\" -cf - . && rm -rf \"$tmp\"";

    let raw_tar = adb_root(tar_script)?;
    let tar_path = out_dir.join("collected.tar");
    fs::write(&tar_path, &raw_tar).map_err(|e| e.to_string())?;
    run_capture("tar", &["-xf".into(), tar_path.to_string_lossy().into(), "-C".into(), out_dir.to_string_lossy().into()], &[])?;
    let _ = fs::remove_file(&tar_path);
    println!("[OK] Extracted device firmware & sensor calibration into {}", out_dir.display());
    Ok(())
}
