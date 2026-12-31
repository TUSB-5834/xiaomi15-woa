"""Build dada's ARM64 fingerprint KMDF driver, CLI, and WinBio adapter DLLs with native Linux LLVM."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
from native_kernel_imports import kernel_import_definition

ROOT = Path(__file__).resolve().parent.parent
ENV_FALLBACK = ROOT.parent / 'xiaomi15-woa' / 'environment'
ART_FALLBACK = ROOT.parent / 'xiaomi15-woa' / 'artifacts'
NTOSKRNL_REF_SHA256 = 'db0c8b367c1927eb4d39d922cb54da4621e9b3c241e2655d33c5ecd46719aa13'


def resolve_env(rel: str) -> Path:
    p = ROOT / 'environment' / rel
    if p.exists():
        return p
    return ENV_FALLBACK / rel


def resolve_art(rel: str) -> Path:
    p = ROOT / 'artifacts' / rel
    if p.exists():
        return p
    return ART_FALLBACK / rel


def default_kit_path() -> Path:
    local_kit = Path('/mnt/d/Windows Kits/10')
    if local_kit.exists():
        return local_kit
    return resolve_env('windows-driver-kit')


def sha(path: Path) -> str:
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_arm64_pe(path: Path, expected_subsystem: int, forbid_tsaware: bool, require_force_integrity: bool):
    data = Path(path).read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0xaa64:
        raise ValueError(f'{path} is not ARM64 PE')
    opt = pe + 24
    subsys = struct.unpack_from('<H', data, opt + 68)[0]
    dll_chars = struct.unpack_from('<H', data, opt + 70)[0]
    if subsys != expected_subsystem:
        raise ValueError(f'{path} has unexpected subsystem {subsys} (expected {expected_subsystem})')
    if forbid_tsaware and (dll_chars & 0x8000):
        raise ValueError(f'{path} has forbidden TSAWARE flag')
    if require_force_integrity and not (dll_chars & 0x0080):
        raise ValueError(f'{path} lacks IMAGE_DLLCHARACTERISTICS_FORCE_INTEGRITY')
    sections = opt + struct.unpack_from('<H', data, pe + 20)[0]
    # Windows ARM64 loader rejects unaligned export/import/IAT directory RVAs.
    for index, name in ((0, 'export'), (1, 'import'), (12, 'IAT')):
        rva = struct.unpack_from('<I', data, opt + 112 + 8 * index)[0]
        if rva % 4:
            raise ValueError(f'{path} has unaligned {name} directory RVA 0x{rva:x}')
    for i in range(struct.unpack_from('<H', data, pe + 6)[0]):
        off = sections + 40 * i
        if data[off:off + 8].rstrip(b'\0') == b'.impcall':
            raise ValueError(f'{path} still contains .impcall metadata')
        if not (struct.unpack_from('<I', data, off + 36)[0] & 0xe0000000):
            raise ValueError(f'{path} has a mapped section without memory permissions')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--kit',
        type=Path,
        default=default_kit_path(),
        help='Windows Kits/10 directory with ARM64 kernel libraries',
    )
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    source = ROOT / 'sources/woa-dada/src/dada-fp'
    if not source.is_dir():
        raise FileNotFoundError(f'Missing fingerprint source directory: {source}')

    include = kit / 'Include/10.0.26100.0'
    sdk = resolve_env('windows-driver-kit/sdk/c/Include/10.0.26100.0').resolve(strict=True)
    if not (sdk / 'shared/specstrings.h').is_file():
        raise ValueError('Prepare the official 26100 SDK shared headers in environment/windows-driver-kit/sdk')

    kernel = kit / 'Lib/10.0.26100.0/km/arm64'
    wdf_include = kit / 'Include/wdf/kmdf/1.33'
    wdf_lib = kit / 'Lib/wdf/kmdf/arm64/1.33'

    clang, linker = '/usr/bin/clang-18', '/usr/bin/lld-link-18'
    builtin = subprocess.check_output([clang, '-print-resource-dir'], text=True).strip() + '/include'
    commands = []

    def vfs_directory(path: Path):
        entries = []
        for item in sorted(path.iterdir()):
            if item.is_dir():
                node = vfs_directory(item)
                node['name'] = item.name
            else:
                node = {'type': 'file', 'name': item.name, 'external-contents': str(item)}
            entries.append(node)
        return {'type': 'directory', 'name': str(path), 'contents': entries}

    km_overlay = output / 'sdk-km-overlay.json'
    km_overlay.write_text(json.dumps({
        'version': 0,
        'case-sensitive': False,
        'roots': [vfs_directory(p) for p in (sdk, include, wdf_include)],
    }) + '\n')

    um_overlay = output / 'sdk-um-overlay.json'
    um_overlay.write_text(json.dumps({
        'version': 0,
        'case-sensitive': False,
        'roots': [vfs_directory(p) for p in (sdk, include)],
    }) + '\n')

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({
            'argv': list(map(str, argv)),
            'returncode': result.returncode,
            'output': result.stdout + result.stderr,
        })
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    # 1. Build kernel driver dada_fp.sys
    km_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(km_overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
        '-isystem', builtin,
        '-isystem', str(sdk / 'shared'),
        '-isystem', str(include / 'shared'),
        '-isystem', str(include / 'km'),
        '-isystem', str(include / 'km/crt'),
        '-isystem', str(wdf_include),
    ]

    km_units = ('driver', 'hw', 'qtee_fp', 'wbdi', 'fp_proto', 'fp_wbdi_codec', 'fp_state')
    km_objects = []
    for unit in km_units:
        obj = output / f'km_{unit}.obj'
        run(km_common + ['-c', source / f'{unit}.c', '-o', obj])
        km_objects.append(obj)
        print(f'km {unit} ARM64 compile passed', flush=True)

    security_members = set()
    gs_handler_obj = None
    for archive, symbol in (
        (kernel / 'ntoskrnl.lib', '__GSHandlerCheck'),
        (kernel / 'libcntpr.lib', '__security_push_cookie'),
        (kernel / 'libcntpr.lib', '__security_pop_cookie'),
    ):
        symbols = subprocess.check_output(['/usr/bin/llvm-nm-18', '-A', '--defined-only', str(archive)], text=True)
        matches = [
            m for m in re.findall(
                r'^' + re.escape(str(archive)) + r':(.+): [0-9a-fA-F]+ T ' + re.escape(symbol) + r'$',
                symbols,
                re.MULTILINE,
            )
            if 'arm64ec' not in m.lower()
        ]
        if len(matches) != 1:
            raise ValueError('Require one native ARM64 security helper: ' + symbol)
        identity = (str(archive), matches[0])
        if identity in security_members:
            continue
        security_members.add(identity)
        raw = output / f'{symbol}.raw.obj'
        raw.write_bytes(subprocess.check_output(['/usr/bin/llvm-ar-18', 'p', str(archive), matches[0]]))
        obj = output / f'{symbol}.obj'
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', raw, obj])
        km_objects.append(obj)
        if symbol == '__GSHandlerCheck':
            gs_handler_obj = obj

    export_source = resolve_art('dada-touch-pe-r35/before/ntoskrnl.exe').resolve(strict=True)
    if sha(export_source) != NTOSKRNL_REF_SHA256:
        raise ValueError('Kernel export source differs from the fixed working PE')
    nt_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(export_source)], text=True)
    export_names = re.findall(r'^  Name: (.+)$', nt_exports, re.MULTILINE)
    if not {'memcpy', 'memset', 'memcmp', 'memmove'}.issubset(export_names):
        raise ValueError('Working PE kernel does not supply the required memory helpers')
    definition = output / 'ntoskrnl.def'
    definition.write_text(kernel_import_definition(export_names, kernel / 'ntoskrnl.lib'))
    import_library = output / 'ntoskrnl-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', definition, '-l', import_library])

    km_libraries = [
        import_library,
        kernel / 'hal.lib',
        kernel / 'BufferOverflowFastFailK.lib',
        wdf_lib / 'wdfdriverentry.lib',
        wdf_lib / 'wdfldr.lib',
    ]
    original_libraries = list(km_libraries) + [kernel / 'ntoskrnl.lib', kernel / 'libcntpr.lib']
    for idx, lib in enumerate(km_libraries):
        if lib.name not in ('wdfdriverentry.lib', 'BufferOverflowFastFailK.lib'):
            continue
        filtered = output / lib.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', lib, filtered])
        km_libraries[idx] = filtered

    driver_bin = output / 'dada_fp.sys'
    run([
        linker, *km_objects, *km_libraries,
        '/entry:DadaFpEntry', '/machine:ARM64', '/subsystem:native,10.0',
        '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat',
        '/integritycheck', '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver_bin),
    ])
    check_arm64_pe(driver_bin, expected_subsystem=1, forbid_tsaware=True, require_force_integrity=True)
    print('dada_fp.sys link passed', flush=True)

    # 2. Generate clean native ARM64 user-mode import libraries (NEVER link hybrid WinBio.lib directly!)
    um_defs = {
        'kernel32': [
            'CancelIoEx', 'CloseHandle', 'CopyFileW', 'CreateDirectoryW', 'CreateEventW',
            'CreateFileW', 'CreateThread', 'DebugBreak', 'DeleteFileW',
            'DeviceIoControl', 'DisableThreadLibraryCalls', 'EnterCriticalSection',
            'ExitProcess', 'FindClose', 'FindFirstFileW', 'FindNextFileW',
            'FlushFileBuffers', 'FormatMessageW', 'FreeLibrary',
            'GetCommandLineW', 'GetCurrentProcess', 'GetCurrentProcessId',
            'GetCurrentThreadId', 'GetEnvironmentVariableW', 'GetFileAttributesExW',
            'GetFileAttributesW', 'GetFileSizeEx', 'GetLastError', 'GetModuleFileNameW', 'GetModuleHandleW', 'GetModuleHandleExW',
            'GetOverlappedResult', 'GetProcAddress', 'GetProcessHeap', 'GetStdHandle',
            'GetSystemTimeAsFileTime', 'GetTickCount', 'GetTickCount64',
            'HeapAlloc', 'HeapFree', 'InitializeCriticalSection',
            'DeleteCriticalSection', 'LeaveCriticalSection', 'LoadLibraryW',
            'LocalAlloc', 'LocalFree', 'MultiByteToWideChar', 'OutputDebugStringA',
            'OutputDebugStringW', 'QueryPerformanceCounter', 'QueryPerformanceFrequency',
            'ReadFile', 'ResetEvent', 'SetEvent', 'SetFilePointerEx', 'SetLastError',
            'Sleep', 'TerminateProcess', 'VirtualAlloc', 'VirtualFree', 'WaitForMultipleObjects',
            'WaitForSingleObject', 'WideCharToMultiByte', 'WriteFile',
            'WTSGetActiveConsoleSessionId',
        ],
        'ucrtbase': [
            'atoi', 'memchr', 'memcmp', 'memcpy', 'memmove', 'memset',
            'snprintf', 'strcmp', 'strlen', 'strncmp', 'strnlen',
            'strtol', 'strtoul', 'strtoull', '_vsnprintf', 'wcscmp',
            '_wcsicmp', 'wcslen', 'wcsncmp',
        ],
        'setupapi': [
            'SetupDiDestroyDeviceInfoList',
            'SetupDiEnumDeviceInterfaces',
            'SetupDiGetClassDevsW',
            'SetupDiGetDeviceInterfaceDetailW',
            'SetupDiGetDeviceRegistryPropertyW',
        ],
        'cfgmgr32': [
            'CM_Get_DevNode_Status',
            'CM_Get_Device_Interface_ListW',
            'CM_Get_Device_Interface_List_SizeW',
            'CM_Locate_DevNodeW',
        ],
        'winbio': [
            'WinBioAcquireFocus', 'WinBioAsyncEnumBiometricUnits', 'WinBioAsyncEnumDatabases',
            'WinBioAsyncEnumServiceProviders', 'WinBioAsyncMonitorFrameworkChanges',
            'WinBioAsyncOpenFramework', 'WinBioAsyncOpenSession', 'WinBioCancel',
            'WinBioCaptureSample', 'WinBioCaptureSampleWithCallback', 'WinBioCloseFramework',
            'WinBioCloseSession', 'WinBioControlUnit', 'WinBioControlUnitPrivileged',
            'WinBioDeleteTemplate', 'WinBioEnrollBegin', 'WinBioEnrollCapture',
            'WinBioEnrollCaptureWithCallback', 'WinBioEnrollCommit', 'WinBioEnrollDiscard',
            'WinBioEnrollSelect', 'WinBioEnumBiometricUnits', 'WinBioEnumDatabases',
            'WinBioEnumEnrollments', 'WinBioEnumServiceProviders', 'WinBioFree',
            'WinBioGetCredentialState', 'WinBioGetCredentialWithTicket',
            'WinBioGetDomainLogonSetting', 'WinBioGetEnabledSetting',
            'WinBioGetEnrolledFactors', 'WinBioGetLogonSetting', 'WinBioGetProperty',
            'WinBioIdentify', 'WinBioIdentifyAndReleaseTicket',
            'WinBioIdentifyWithCallback', 'WinBioImproveBegin', 'WinBioImproveEnd',
            'WinBioIsESSCapable', 'WinBioLocateSensor', 'WinBioLocateSensorWithCallback',
            'WinBioLockUnit', 'WinBioLogonIdentifiedUser', 'WinBioMonitorPresence',
            'WinBioOpenSession', 'WinBioProtectData', 'WinBioRegisterEventMonitor',
            'WinBioRegisterServiceMonitor', 'WinBioReleaseFocus',
            'WinBioRemoveAllCredentials', 'WinBioRemoveAllDomainCredentials',
            'WinBioRemoveCredential', 'WinBioSetCredential', 'WinBioSetMSACredential',
            'WinBioSetProperty', 'WinBioUnlockUnit', 'WinBioUnprotectData',
            'WinBioUnregisterEventMonitor', 'WinBioUnregisterServiceMonitor',
            'WinBioVerify', 'WinBioVerifyAndReleaseTicket', 'WinBioVerifyWithCallback',
            'WinBioWait',
        ],
        'advapi32': [
            'CloseServiceHandle', 'CreateProcessAsUserW', 'DuplicateTokenEx',
            'OpenProcessToken', 'OpenSCManagerW', 'OpenServiceW', 'QueryServiceStatus',
            'RegCloseKey', 'RegOpenKeyExW', 'RegQueryValueExW',
            'RegisterServiceCtrlHandlerW', 'SetServiceStatus', 'SetTokenInformation',
            'StartServiceCtrlDispatcherW',
        ],
        'user32': [
            'CreateWindowExW', 'DefWindowProcW', 'DispatchMessageW', 'EnumDisplaySettingsW',
            'GetDC', 'GetMessageW', 'PostQuitMessage', 'RegisterClassExW', 'ReleaseDC',
            'SetTimer', 'SetWindowPos', 'ShowWindow', 'TranslateMessage', 'UpdateLayeredWindow',
        ],
        'gdi32': [
            'CreateCompatibleDC', 'CreateDIBSection', 'DeleteDC', 'DeleteObject', 'SelectObject',
        ],
    }
    um_import_libs = {}
    for dll_base, exports in um_defs.items():
        def_path = output / f'{dll_base}-import.def'
        def_path.write_text(f'LIBRARY {dll_base}.dll\nEXPORTS\n' + '\n'.join(exports) + '\n')
        lib_path = output / f'{dll_base}-native.lib'
        run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', def_path, '-l', lib_path])
        um_import_libs[dll_base] = lib_path

    um_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(um_overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fno-stack-protector',
        '-mno-stack-arg-probe',
        '-D_ARM64_=1', '-D_WIN64=1', '-DUNICODE', '-D_UNICODE', '-D_WIN32_WINNT=0x0a00',
        '-isystem', builtin,
        '-isystem', str(sdk / 'shared'),
        '-isystem', str(sdk / 'um'),
        '-isystem', str(include / 'shared'),
        '-isystem', str(include / 'um'),
        '-isystem', str(include / 'km/crt'),
    ]

    # Compile shared user-mode pure C units
    um_proto_obj = output / 'um_fp_proto.obj'
    um_codec_obj = output / 'um_fp_wbdi_codec.obj'
    um_state_obj = output / 'um_fp_state.obj'
    um_client_obj = output / 'um_fp_client.obj'
    um_cli_obj = output / 'um_dada_fp_cli.obj'
    run(um_common + ['-c', source / 'fp_proto.c', '-o', um_proto_obj])
    run(um_common + ['-c', source / 'fp_wbdi_codec.c', '-o', um_codec_obj])
    run(um_common + ['-c', source / 'fp_state.c', '-o', um_state_obj])
    run(um_common + ['-c', source / 'fp_client.c', '-o', um_client_obj])
    run(um_common + ['-c', source / 'dada_fp_cli.c', '-o', um_cli_obj])

    # 3. Link dada_fp_cli.exe
    cli_bin = output / 'dada_fp_cli.exe'
    run([
        linker,
        um_cli_obj, um_proto_obj, um_codec_obj, um_state_obj,
        um_import_libs['kernel32'], um_import_libs['ucrtbase'],
        um_import_libs['setupapi'], um_import_libs['cfgmgr32'],
        um_import_libs['winbio'], um_import_libs['advapi32'],
        '/machine:ARM64', '/entry:mainCRTStartup', '/subsystem:console', '/nodefaultlib',
        '/merge:.idata=.idat',
        '/dynamicbase', '/nxcompat', '/opt:ref', '/timestamp:0',
        '/out:' + str(cli_bin),
    ])
    check_arm64_pe(cli_bin, expected_subsystem=3, forbid_tsaware=False, require_force_integrity=False)
    print('dada_fp_cli.exe link passed', flush=True)

    # 3b. Build FOD visual indicator overlay service/UI (dada_fp_overlay.exe)
    um_overlay_obj = output / 'um_dada_fp_overlay.obj'
    run(um_common + ['-c', source / 'dada_fp_overlay.c', '-o', um_overlay_obj])
    overlay_bin = output / 'dada_fp_overlay.exe'
    run([
        linker,
        um_overlay_obj, um_proto_obj, um_client_obj,
        um_import_libs['kernel32'], um_import_libs['ucrtbase'],
        um_import_libs['advapi32'], um_import_libs['user32'], um_import_libs['gdi32'],
        '/machine:ARM64', '/entry:WinMainCRTStartup', '/subsystem:windows', '/nodefaultlib',
        '/merge:.idata=.idat',
        '/dynamicbase', '/nxcompat', '/opt:ref', '/timestamp:0',
        '/out:' + str(overlay_bin),
    ])
    check_arm64_pe(overlay_bin, expected_subsystem=2, forbid_tsaware=False, require_force_integrity=False)
    print('dada_fp_overlay.exe link passed', flush=True)

    # 4. Build WinBio Adapter DLLs: dada_fp_sensor.dll, dada_fp_engine.dll, dada_fp_storage.dll
    um_gs_src = output / 'um_gs_shim.c'
    um_gs_src.write_text(
        'typedef unsigned long long uintptr_t;\n'
        'uintptr_t __security_cookie = 0x00002B992DDFA232ULL;\n'
        'void __security_check_cookie(uintptr_t c) {\n'
        '    if (c != __security_cookie) __builtin_trap();\n'
        '}\n'
    )
    um_gs_obj = output / 'um_gs_shim.obj'
    run([clang, '--target=aarch64-windows-msvc', '-std=c17', '-Os', '-fno-stack-protector',
         '-c', um_gs_src, '-o', um_gs_obj])

    adapter_specs = (
        ('sensor', 1, 'dada_fp_sensor.dll', 'dada_fp_sensor.def', 'WbioQuerySensorInterface'),
        ('engine', 2, 'dada_fp_engine.dll', 'dada_fp_engine.def', 'WbioQueryEngineInterface'),
        ('storage', 3, 'dada_fp_storage.dll', 'dada_fp_storage.def', 'WbioQueryStorageInterface'),
    )
    adapter_bins = []
    for role_name, role_id, dll_name, def_name, export_sym in adapter_specs:
        role_obj = output / f'um_adapter_{role_name}.obj'
        run(um_common + [
            f'-DDADA_FP_ADAPTER_ROLE={role_id}',
            '-c', source / 'dada_fp_adapters.c',
            '-o', role_obj,
        ])
        dll_path = output / dll_name
        link_inputs = [role_obj, um_codec_obj, um_proto_obj, um_client_obj, um_gs_obj]
        if gs_handler_obj is not None:
            link_inputs.append(gs_handler_obj)
        run([
            linker,
            *link_inputs,
            um_import_libs['kernel32'], um_import_libs['ucrtbase'], um_import_libs['advapi32'],
            '/dll', '/entry:_DllMainCRTStartup',
            '/def:' + str(source / def_name),
            '/merge:.edata=.edat',
            '/merge:.idata=.idat',
            # Do NOT append ",10.0" to /subsystem:windows for ARM64 DLLs.
            '/machine:ARM64', '/subsystem:windows',
            '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck',
            '/release', '/opt:ref', '/timestamp:0',
            '/out:' + str(dll_path),
        ])
        check_arm64_pe(dll_path, expected_subsystem=2, forbid_tsaware=False, require_force_integrity=True)
        dll_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(dll_path)], text=True)
        if f'Name: {export_sym}' not in dll_exports:
            raise ValueError(f'{dll_name} does not export {export_sym}')
        adapter_bins.append(dll_path)
        print(f'{dll_name} link passed', flush=True)

    inf_out = output / 'dada_fp.inf'
    shutil.copyfile(source / 'dada_fp.inf', inf_out)

    repository = source.parent.parent
    binaries = (driver_bin, cli_bin, overlay_bin, *adapter_bins, inf_out)
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'kmdfVersion': '1.33',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
        'entrySymbol': 'DadaFpEntry -> FxDriverEntry',
        'hardwareId': 'ROOT\\DADAFP',
        'hardwareIds': ['ROOT\\DADAFP'],
        'resourceContract': {
            'pmicLdo': 'ldob9 (3300 mV via Apps RSC + CmdDB)',
            'tlmmPages': [
                '0x0f14c000/0x1000 (GPIO 76 vreg1v8)',
                '0x0f155000/0x1000 (GPIO 85 qbt_ipc IRQ/poll)',
                '0x0f16f000/0x1000 (GPIO 111 intr2/reset idle LOW)',
            ],
            'qteeTa': 'CAppLoader UID 122, fpapp split-ELF, QSEECom_send_cmd op=0 counts=0x0424',
            'deviceInterfaces': [
                'GUID_DEVINTERFACE_BIOMETRIC_READER {E2B5183A-99EA-4CC3-AD6B-80CA8D715B80}',
                '\\Device\\DadaFpDiag',
            ],
        },
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in binaries},
        'toolHashes': {p: sha(p) for p in (clang, linker)},
        'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', wdf_include / 'wdf.h', sdk / 'shared/winbio_ioctl.h', sdk / 'um/winbio_adapter.h')},
        'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'winbioAdaptersExportsVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        'driver': str(driver_bin),
        'cli': str(cli_bin),
        'adapters': [str(p) for p in adapter_bins],
        'driverSha256': sha(driver_bin),
        'sourceDirty': receipt['sourceDirty'],
    }, indent=2))


if __name__ == '__main__':
    main()
