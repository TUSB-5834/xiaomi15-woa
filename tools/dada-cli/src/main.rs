// SPDX-License-Identifier: GPL-3.0-or-later
//! dada-cli — Zero-dependency Rust build, test, signing, and verification CLI
//! for Xiaomi 15 (dada / SM8750-AB) Windows 11 ARM64.

mod checks;
mod drivers;
mod fp;
mod winvdisks;
mod sign;
mod util;

use std::env;
use std::path::PathBuf;
use std::process::ExitCode;

use crate::drivers::{build_driver, run_host_test, BuildOpts, ALL_DRIVERS, ALL_TESTS};
use crate::sign::{sign_driver, SIGN_SPECS};
use crate::util::repo_root;

fn usage() {
    eprintln!(
        "dada-cli — Xiaomi 15 (dada) Native Rust Build / Sign / Test / Check Tool\n\
         \n\
         USAGE:\n\
           dada-cli list\n\
           dada-cli build <driver|all> [--output <dir>] [--kit <wdk>] [--sdk <sdk>] [--kernel <ntoskrnl.exe>] [--stock-zap <mbn>] [--env-root <env>]\n\
           dada-cli build winvdisks --src <checkout> [--writers <ARM64-objects>] [--output <dir>] [--skip-ctl]\n\
           dada-cli sign <driver> --build <dir> --output <dir> [--env-root <env>]\n\
           dada-cli test <name|all>\n\
           dada-cli check-gpu [--skip-wdk] [--kit <wdk>] [--sdk <sdk>] [--env-root <env>]\n\
           dada-cli check-memory <live.dtb> <MemoryMapLib.c>\n\
           dada-cli prepare-templates <uefi-repo-dir> [--env-root <env>]\n\
           dada-cli collect --output <dir> [--serial <adb-serial>]\n"
    );
}

fn flag_val(args: &[String], name: &str) -> Option<String> {
    args.windows(2).find(|w| w[0] == name).map(|w| w[1].clone())
}

fn has_flag(args: &[String], name: &str) -> bool {
    args.iter().any(|a| a == name)
}

fn run() -> Result<(), String> {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() || has_flag(&args, "-h") || has_flag(&args, "--help") {
        usage();
        return Ok(());
    }
    let root = repo_root()?;
    let kit = flag_val(&args, "--kit").map(PathBuf::from);
    let sdk = flag_val(&args, "--sdk").map(PathBuf::from);
    let kernel = flag_val(&args, "--kernel").map(PathBuf::from);
    let env_root = flag_val(&args, "--env-root").map(PathBuf::from);
    let stock_zap = flag_val(&args, "--stock-zap").map(PathBuf::from);
    let fastrpc_import = flag_val(&args, "--fastrpc-import").map(PathBuf::from);

    match args[0].as_str() {
        "list" => {
            println!("Drivers ({}):", ALL_DRIVERS.len());
            println!("  {}", ALL_DRIVERS.join(", "));
            println!("Sign targets ({}):", SIGN_SPECS.len());
            println!("  {}", SIGN_SPECS.iter().map(|s| s.name).collect::<Vec<_>>().join(", "));
            println!("Host tests ({}):", ALL_TESTS.len());
            println!("  {}", ALL_TESTS.join(", "));
            Ok(())
        }
        "build" => {
            let target = args.get(1).ok_or("Missing driver name (or `all`)")?;
            let opts = BuildOpts {
                kit: kit.as_deref(),
                sdk: sdk.as_deref(),
                kernel: kernel.as_deref(),
                env_root: env_root.as_deref(),
                stock_zap: stock_zap.as_deref(),
                fastrpc_import: fastrpc_import.as_deref(),
            };
            if target == "winvdisks" {
                let src = flag_val(&args, "--src").map(PathBuf::from)
                    .ok_or("winvdisks requires --src <AuxiliaryOS/winvdisks checkout>")?;
                let out = flag_val(&args, "--output").map(PathBuf::from)
                    .unwrap_or_else(|| root.join("artifacts/build-winvdisks"));
                let writers = flag_val(&args, "--writers").map(PathBuf::from);
                return winvdisks::build(&root, &src, &out, writers.as_deref(), has_flag(&args, "--skip-ctl"), &opts);
            }
            if target == "all" {
                let base = flag_val(&args, "--output")
                    .map(PathBuf::from)
                    .unwrap_or_else(|| root.join("artifacts/build-all"));
                for &d in ALL_DRIVERS {
                    build_driver(&root, d, &base.join(d), &opts)?;
                }
                Ok(())
            } else {
                let out = flag_val(&args, "--output")
                    .map(PathBuf::from)
                    .unwrap_or_else(|| root.join("artifacts").join(format!("build-{target}")));
                build_driver(&root, target, &out, &opts)
            }
        }
        "sign" => {
            let target = args.get(1).ok_or("Missing driver name to sign")?;
            let build = flag_val(&args, "--build")
                .or_else(|| flag_val(&args, "--package-dir"))
                .map(PathBuf::from)
                .ok_or("Missing --build <dir>")?;
            let out = flag_val(&args, "--output")
                .map(PathBuf::from)
                .ok_or("Missing --output <dir>")?;
            sign_driver(&root, target, &build, &out, env_root.as_deref())
        }
        "test" => {
            let target = args.get(1).map(|s| s.as_str()).unwrap_or("all");
            if target == "all" {
                for &t in ALL_TESTS {
                    run_host_test(&root, t)?;
                }
                println!("ALL {} HOST TESTS PASSED!", ALL_TESTS.len());
                Ok(())
            } else {
                run_host_test(&root, target)
            }
        }
        "check-gpu" => checks::check_gpu(&root, kit.as_deref(), sdk.as_deref(), env_root.as_deref(), has_flag(&args, "--skip-wdk")),
        "check-memory" => {
            let dtb = PathBuf::from(args.get(1).ok_or("Missing <live.dtb>")?);
            let mem = PathBuf::from(args.get(2).ok_or("Missing <MemoryMapLib.c>")?);
            checks::check_memory(&dtb, &mem)
        }
        "prepare-templates" => {
            let repo = PathBuf::from(args.get(1).ok_or("Missing <uefi-repo-dir>")?);
            checks::prepare_templates(&root, &repo, env_root.as_deref())
        }
        "collect" => {
            let out = flag_val(&args, "--output")
                .map(PathBuf::from)
                .unwrap_or_else(|| root.join("artifacts/device-firmware"));
            let serial = flag_val(&args, "--serial");
            checks::collect_firmware(&out, serial.as_deref())
        }
        other => Err(format!("Unknown subcommand: {other} (run `dada-cli --help`)")),
    }
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("error: {e}");
            ExitCode::FAILURE
        }
    }
}
