// SPDX-License-Identifier: GPL-3.0-or-later
//! Fingerprint CLI, FOD overlay, and WinBio adapter companions.
use crate::util::{check_arm64_pe, make_dll_import_lib, run_capture};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

pub fn build(
    src: &Path,
    sdk: &Path,
    inc: &Path,
    builtin: &Path,
    vfs: &Path,
    out: &Path,
    gs: &Path,
) -> Result<(), String> {
    let imports: &[(&str, &[&str])] = &[
        (
            "kernel32",
            &[
                "CancelIoEx",
                "CloseHandle",
                "CopyFileW",
                "CreateDirectoryW",
                "CreateEventW",
                "CreateFileW",
                "CreateThread",
                "DebugBreak",
                "DeleteFileW",
                "DeviceIoControl",
                "DisableThreadLibraryCalls",
                "EnterCriticalSection",
                "ExitProcess",
                "FindClose",
                "FindFirstFileW",
                "FindNextFileW",
                "FlushFileBuffers",
                "FormatMessageW",
                "FreeLibrary",
                "GetCommandLineW",
                "GetCurrentProcess",
                "GetCurrentProcessId",
                "GetCurrentThreadId",
                "GetEnvironmentVariableW",
                "GetFileAttributesExW",
                "GetFileAttributesW",
                "GetFileSizeEx",
                "GetLastError",
                "GetModuleFileNameW",
                "GetModuleHandleW",
                "GetModuleHandleExW",
                "GetOverlappedResult",
                "GetProcAddress",
                "GetProcessHeap",
                "GetStdHandle",
                "GetSystemTimeAsFileTime",
                "GetTickCount",
                "GetTickCount64",
                "HeapAlloc",
                "HeapFree",
                "InitializeCriticalSection",
                "DeleteCriticalSection",
                "LeaveCriticalSection",
                "LoadLibraryW",
                "LocalAlloc",
                "LocalFree",
                "MultiByteToWideChar",
                "OutputDebugStringA",
                "OutputDebugStringW",
                "QueryPerformanceCounter",
                "QueryPerformanceFrequency",
                "ReadFile",
                "ResetEvent",
                "SetEvent",
                "SetFilePointerEx",
                "SetLastError",
                "Sleep",
                "TerminateProcess",
                "VirtualAlloc",
                "VirtualFree",
                "WaitForMultipleObjects",
                "WaitForSingleObject",
                "WideCharToMultiByte",
                "WriteFile",
                "WTSGetActiveConsoleSessionId",
            ],
        ),
        (
            "ucrtbase",
            &[
                "atoi",
                "memchr",
                "memcmp",
                "memcpy",
                "memmove",
                "memset",
                "snprintf",
                "strcmp",
                "strlen",
                "strncmp",
                "strnlen",
                "strtol",
                "strtoul",
                "strtoull",
                "_vsnprintf",
                "wcscmp",
                "_wcsicmp",
                "wcslen",
                "wcsncmp",
            ],
        ),
        (
            "setupapi",
            &[
                "SetupDiDestroyDeviceInfoList",
                "SetupDiEnumDeviceInterfaces",
                "SetupDiGetClassDevsW",
                "SetupDiGetDeviceInterfaceDetailW",
                "SetupDiGetDeviceRegistryPropertyW",
            ],
        ),
        (
            "cfgmgr32",
            &[
                "CM_Get_DevNode_Status",
                "CM_Get_Device_Interface_ListW",
                "CM_Get_Device_Interface_List_SizeW",
                "CM_Locate_DevNodeW",
            ],
        ),
        (
            "winbio",
            &[
                "WinBioAcquireFocus",
                "WinBioAsyncEnumBiometricUnits",
                "WinBioAsyncEnumDatabases",
                "WinBioAsyncEnumServiceProviders",
                "WinBioAsyncMonitorFrameworkChanges",
                "WinBioAsyncOpenFramework",
                "WinBioAsyncOpenSession",
                "WinBioCancel",
                "WinBioCaptureSample",
                "WinBioCaptureSampleWithCallback",
                "WinBioCloseFramework",
                "WinBioCloseSession",
                "WinBioControlUnit",
                "WinBioControlUnitPrivileged",
                "WinBioDeleteTemplate",
                "WinBioEnrollBegin",
                "WinBioEnrollCapture",
                "WinBioEnrollCaptureWithCallback",
                "WinBioEnrollCommit",
                "WinBioEnrollDiscard",
                "WinBioEnrollSelect",
                "WinBioEnumBiometricUnits",
                "WinBioEnumDatabases",
                "WinBioEnumEnrollments",
                "WinBioEnumServiceProviders",
                "WinBioFree",
                "WinBioGetCredentialState",
                "WinBioGetCredentialWithTicket",
                "WinBioGetDomainLogonSetting",
                "WinBioGetEnabledSetting",
                "WinBioGetEnrolledFactors",
                "WinBioGetLogonSetting",
                "WinBioGetProperty",
                "WinBioIdentify",
                "WinBioIdentifyAndReleaseTicket",
                "WinBioIdentifyWithCallback",
                "WinBioImproveBegin",
                "WinBioImproveEnd",
                "WinBioIsESSCapable",
                "WinBioLocateSensor",
                "WinBioLocateSensorWithCallback",
                "WinBioLockUnit",
                "WinBioLogonIdentifiedUser",
                "WinBioMonitorPresence",
                "WinBioOpenSession",
                "WinBioProtectData",
                "WinBioRegisterEventMonitor",
                "WinBioRegisterServiceMonitor",
                "WinBioReleaseFocus",
                "WinBioRemoveAllCredentials",
                "WinBioRemoveAllDomainCredentials",
                "WinBioRemoveCredential",
                "WinBioSetCredential",
                "WinBioSetMSACredential",
                "WinBioSetProperty",
                "WinBioUnlockUnit",
                "WinBioUnprotectData",
                "WinBioUnregisterEventMonitor",
                "WinBioUnregisterServiceMonitor",
                "WinBioVerify",
                "WinBioVerifyAndReleaseTicket",
                "WinBioVerifyWithCallback",
                "WinBioWait",
            ],
        ),
        (
            "advapi32",
            &[
                "CloseServiceHandle",
                "CreateProcessAsUserW",
                "DuplicateTokenEx",
                "OpenProcessToken",
                "OpenSCManagerW",
                "OpenServiceW",
                "QueryServiceStatus",
                "RegCloseKey",
                "RegOpenKeyExW",
                "RegQueryValueExW",
                "RegisterServiceCtrlHandlerW",
                "SetServiceStatus",
                "SetTokenInformation",
                "StartServiceCtrlDispatcherW",
            ],
        ),
        (
            "user32",
            &[
                "CreateWindowExW",
                "DefWindowProcW",
                "DispatchMessageW",
                "EnumDisplaySettingsW",
                "GetDC",
                "GetMessageW",
                "PostQuitMessage",
                "RegisterClassExW",
                "ReleaseDC",
                "SetTimer",
                "SetWindowPos",
                "ShowWindow",
                "TranslateMessage",
                "UpdateLayeredWindow",
            ],
        ),
        (
            "gdi32",
            &[
                "CreateCompatibleDC",
                "CreateDIBSection",
                "DeleteDC",
                "DeleteObject",
                "SelectObject",
            ],
        ),
    ];
    let mut libs = BTreeMap::new();
    for (dll, exports) in imports {
        libs.insert(*dll, make_dll_import_lib(dll, exports, out)?);
    }
    let mut flags: Vec<String> = [
        "--target=aarch64-windows-msvc",
        "-std=c17",
        "-Os",
        "-ffreestanding",
        "-fno-builtin",
        "-nostdinc",
        "-fno-stack-protector",
        "-mno-stack-arg-probe",
        "-D_ARM64_=1",
        "-D_WIN64=1",
        "-DUNICODE",
        "-D_UNICODE",
        "-D_WIN32_WINNT=0x0a00",
    ]
    .iter()
    .map(|s| (*s).into())
    .collect();
    flags.extend(["-ivfsoverlay".into(), vfs.to_string_lossy().into()]);
    for p in [
        builtin.to_path_buf(),
        sdk.join("shared"),
        sdk.join("um"),
        inc.join("shared"),
        inc.join("um"),
        inc.join("km/crt"),
    ] {
        flags.extend(["-isystem".into(), p.to_string_lossy().into()]);
    }
    let compile = |unit: &str, obj: &str, extra: &[String]| -> Result<PathBuf, String> {
        let path = out.join(format!("um_{obj}.obj"));
        let mut args = flags.clone();
        args.extend_from_slice(extra);
        args.extend([
            "-c".into(),
            src.join(format!("{unit}.c")).to_string_lossy().into(),
            "-o".into(),
            path.to_string_lossy().into(),
        ]);
        run_capture("clang-18", &args, &[])?;
        Ok(path)
    };
    for unit in [
        "fp_proto",
        "fp_wbdi_codec",
        "fp_state",
        "fp_client",
        "dada_fp_cli",
        "dada_fp_overlay",
    ] {
        compile(unit, unit, &[])?;
    }
    let link = |name: &str,
                units: &[&str],
                dlls: &[&str],
                extra: &[String],
                subsystem: u16|
     -> Result<(), String> {
        let mut args: Vec<String> = units
            .iter()
            .map(|u| out.join(format!("um_{u}.obj")).to_string_lossy().into())
            .collect();
        args.extend(dlls.iter().map(|d| libs[d].to_string_lossy().into_owned()));
        args.extend_from_slice(extra);
        args.extend([
            "/machine:ARM64".into(),
            format!(
                "/subsystem:{}",
                if subsystem == 3 { "console" } else { "windows" }
            ),
            "/nodefaultlib".into(),
            "/merge:.idata=.idat".into(),
            "/dynamicbase".into(),
            "/nxcompat".into(),
            "/opt:ref".into(),
            "/timestamp:0".into(),
            format!("/out:{}", out.join(name).display()),
        ]);
        run_capture("lld-link-18", &args, &[])?;
        check_arm64_pe(&out.join(name), subsystem, false)?;
        Ok(())
    };
    link(
        "dada_fp_cli.exe",
        &["dada_fp_cli", "fp_proto", "fp_wbdi_codec", "fp_state"],
        &[
            "kernel32", "ucrtbase", "setupapi", "cfgmgr32", "winbio", "advapi32",
        ],
        &["/entry:mainCRTStartup".into()],
        3,
    )?;
    link(
        "dada_fp_overlay.exe",
        &["dada_fp_overlay", "fp_proto", "fp_client"],
        &["kernel32", "ucrtbase", "advapi32", "user32", "gdi32"],
        &["/entry:WinMainCRTStartup".into()],
        2,
    )?;
    let shim = out.join("um_gs_shim.c");
    fs::write(&shim, "typedef unsigned long long uintptr_t;\nuintptr_t __security_cookie=0x00002B992DDFA232ULL;\nvoid __security_check_cookie(uintptr_t c){if(c!=__security_cookie)__builtin_trap();}\n").map_err(|e| e.to_string())?;
    run_capture(
        "clang-18",
        &[
            "--target=aarch64-windows-msvc".into(),
            "-std=c17".into(),
            "-Os".into(),
            "-fno-stack-protector".into(),
            "-c".into(),
            shim.to_string_lossy().into(),
            "-o".into(),
            out.join("um_gs_shim.obj").to_string_lossy().into(),
        ],
        &[],
    )?;
    for (role, id, export) in [
        ("sensor", 1, "WbioQuerySensorInterface"),
        ("engine", 2, "WbioQueryEngineInterface"),
        ("storage", 3, "WbioQueryStorageInterface"),
    ] {
        let obj_name = format!("adapter_{role}");
        compile(
            "dada_fp_adapters",
            &obj_name,
            &[format!("-DDADA_FP_ADAPTER_ROLE={id}")],
        )?;
        let name = format!("dada_fp_{role}.dll");
        link(
            &name,
            &[
                &obj_name,
                "fp_wbdi_codec",
                "fp_proto",
                "fp_client",
                "gs_shim",
            ],
            &["kernel32", "ucrtbase", "advapi32"],
            &[
                gs.to_string_lossy().into(),
                "/dll".into(),
                "/entry:_DllMainCRTStartup".into(),
                format!("/def:{}", src.join(format!("dada_fp_{role}.def")).display()),
                "/merge:.edata=.edat".into(),
                "/integritycheck".into(),
                "/release".into(),
            ],
            2,
        )?;
        let exports = run_capture(
            "llvm-readobj-18",
            &[
                "--coff-exports".into(),
                out.join(&name).to_string_lossy().into(),
            ],
            &[],
        )?;
        if !exports.contains(&format!("Name: {export}")) {
            return Err(format!("Missing {export} export in {name}"));
        }
    }
    Ok(())
}
