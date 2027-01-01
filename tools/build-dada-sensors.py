"""Build dada's ARM64 ADSP sensor driver, FastRPC VFS service, and diagnostic collector with native Linux LLVM."""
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


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_pe(binary, expect_native):
    data = binary.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0xaa64:
        raise ValueError(f'{binary.name} is not ARM64 PE')
    opt = pe + 24
    subsys = struct.unpack_from('<H', data, opt + 68)[0]
    dll_chars = struct.unpack_from('<H', data, opt + 70)[0]
    if expect_native:
        if subsys != 1 or (dll_chars & 0x8000):
            raise ValueError(f'{binary.name}: native kernel image must have subsystem=1 and no TSAWARE flag')
    else:
        if subsys != 3:
            raise ValueError(f'{binary.name}: user-mode helper must have console subsystem=3')
    sections = opt + struct.unpack_from('<H', data, pe + 20)[0]
    for i in range(struct.unpack_from('<H', data, pe + 6)[0]):
        off = sections + 40 * i
        if data[off:off + 8].rstrip(b'\0') == b'.impcall':
            raise ValueError(f'{binary.name}: unprocessed .impcall section remains')
        if not (struct.unpack_from('<I', data, off + 36)[0] & 0xe0000000):
            raise ValueError(f'{binary.name}: mapped section lacks memory permissions')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kit', type=Path, required=True, help='Windows Kits/10 directory with ARM64 kernel libraries')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    source = ROOT / 'sources/woa-dada/src/dada-sensors'
    include = kit / 'Include/10.0.26100.0'
    sdk = ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0'
    if not (sdk / 'shared/specstrings.h').is_file():
        raise ValueError('Prepare the official 26100 SDK shared headers in environment/windows-driver-kit/sdk')
    kernel = kit / 'Lib/10.0.26100.0/km/arm64'
    wdf_include = kit / 'Include/wdf/kmdf/1.33'
    wdf_lib = kit / 'Lib/wdf/kmdf/arm64/1.33'
    clang, linker = '/usr/bin/clang-18', '/usr/bin/lld-link-18'
    builtin = subprocess.check_output([clang, '-print-resource-dir'], text=True).strip() + '/include'
    commands = []

    def vfs_directory(path):
        entries = []
        for item in sorted(path.iterdir()):
            if item.is_dir():
                node = vfs_directory(item)
                node['name'] = item.name
            else:
                node = {'type': 'file', 'name': item.name, 'external-contents': str(item)}
            entries.append(node)
        return {'type': 'directory', 'name': str(path), 'contents': entries}

    overlay = output / 'sdk-overlay.json'
    overlay.write_text(json.dumps({
        'version': 0,
        'case-sensitive': False,
        'roots': [vfs_directory(p) for p in (sdk, include, wdf_include)],
    }) + '\n')

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    # 1. Build kernel driver dada_sensors.sys
    km_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
        '-isystem', builtin, '-isystem', str(sdk / 'shared'), '-isystem', str(include / 'shared'),
        '-isystem', str(include / 'km'), '-isystem', str(include / 'km/crt'), '-isystem', str(wdf_include),
    ]
    km_objects = []
    for unit in ('driver', 'transport', 'proto', 'als_cal', 'adsp_pas', 'audio_glink', 'pmic_glink'):
        obj = output / f'km_{unit}.obj'
        run(km_common + ['-c', source / f'{unit}.c', '-o', obj])
        km_objects.append(obj)
        print(f'km {unit} ARM64 compile passed', flush=True)

    security_members = set()
    for archive, symbol in [(kernel / 'ntoskrnl.lib', '__GSHandlerCheck'),
                            (kernel / 'libcntpr.lib', '__security_push_cookie'),
                            (kernel / 'libcntpr.lib', '__security_pop_cookie')]:
        symbols = subprocess.check_output(['/usr/bin/llvm-nm-18', '-A', '--defined-only', str(archive)], text=True)
        matches = re.findall(r'^' + re.escape(str(archive)) + r':(.+): [0-9a-fA-F]+ T ' + re.escape(symbol) + r'$',
                             symbols, re.MULTILINE)
        if len(matches) != 1:
            raise ValueError('Require one native ARM64 security helper: ' + symbol)
        identity = (str(archive), matches[0])
        if identity in security_members:
            continue
        security_members.add(identity)
        raw = output / (symbol + '.raw.obj')
        raw.write_bytes(subprocess.check_output(['/usr/bin/llvm-ar-18', 'p', str(archive), matches[0]]))
        obj = output / (symbol + '.obj')
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', raw, obj])
        km_objects.append(obj)

    export_source = ROOT / 'artifacts/dada-touch-pe-r35/before/ntoskrnl.exe'
    if sha(export_source) != 'db0c8b367c1927eb4d39d922cb54da4621e9b3c241e2655d33c5ecd46719aa13':
        raise ValueError('Kernel export source differs from the fixed working PE')
    nt_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(export_source)], text=True)
    export_names = re.findall(r'^  Name: (.+)$', nt_exports, re.MULTILINE)
    if not {'memcpy', 'memset', 'memcmp', 'memmove'}.issubset(export_names):
        raise ValueError('Working PE kernel does not supply the required memory helpers')
    definition = output / 'ntoskrnl.def'
    definition.write_text(kernel_import_definition(export_names, kernel / 'ntoskrnl.lib'))
    import_library = output / 'ntoskrnl-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', definition, '-l', import_library])

    libraries = [import_library, kernel / 'hal.lib', kernel / 'BufferOverflowFastFailK.lib',
                 wdf_lib / 'wdfdriverentry.lib', wdf_lib / 'wdfldr.lib']
    original_libraries = list(libraries) + [kernel / 'ntoskrnl.lib', kernel / 'libcntpr.lib']
    for idx, lib in enumerate(libraries):
        if lib.name not in ('wdfdriverentry.lib', 'BufferOverflowFastFailK.lib'):
            continue
        filtered = output / lib.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', lib, filtered])
        libraries[idx] = filtered

    driver_bin = output / 'dada_sensors.sys'
    run([
        linker, *km_objects, *libraries, '/entry:DadaSensorsEntry', '/machine:ARM64',
        '/subsystem:native,10.0', '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat',
        '/integritycheck', '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver_bin),
    ])
    verify_pe(driver_bin, expect_native=True)

    # 2. Build freestanding user-mode service (dada_sensors_service.exe) and collector (dada_sensors_collector.exe)
    for dll_name, exports in {
        'kernel32': [
            'ExitProcess', 'GetStdHandle', 'WriteFile', 'ReadFile', 'FlushFileBuffers',
            'CreateFileW', 'CloseHandle', 'GetLastError', 'DeviceIoControl', 'GetFileSizeEx',
            'SetFilePointerEx', 'GetFileAttributesW', 'GetFileAttributesExW', 'CreateDirectoryW',
            'RemoveDirectoryW', 'DeleteFileW', 'MoveFileExW', 'CopyFileW',
            'FindFirstFileW', 'FindNextFileW', 'FindClose', 'GetEnvironmentVariableW', 'GetModuleFileNameW',
            'CreateEventW', 'SetEvent', 'WaitForSingleObject', 'WaitForMultipleObjects',
            'GetOverlappedResult', 'CancelIoEx', 'CreateThread', 'GetCurrentProcessId',
            'GetCommandLineW', 'Sleep',
        ],
        'advapi32': [
            'RegisterServiceCtrlHandlerW', 'SetServiceStatus', 'StartServiceCtrlDispatcherW',
            'RegOpenKeyExW', 'RegQueryValueExW', 'RegCloseKey',
        ],
        'ucrtbase': [
            'memcpy', 'memset', 'memcmp', 'memchr', 'strlen', 'strcmp', 'strncmp', 'strstr',
        ],
    }.items():
        def_path = output / f'{dll_name}.def'
        def_path.write_text(f'LIBRARY {dll_name}.dll\nEXPORTS\n' + '\n'.join(exports) + '\n')
        run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', def_path, '-l', output / f'{dll_name}.lib'])

    um_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fno-stack-protector',
        '-mno-stack-arg-probe',
        '-D_ARM64_=1', '-D_WIN64=1', '-DUNICODE', '-D_UNICODE', '-D_WIN32_WINNT=0x0a00',
        '-isystem', builtin, '-isystem', str(sdk / 'shared'), '-isystem', str(sdk / 'um'),
        '-isystem', str(include / 'km/crt'),
    ]
    vfs_obj = output / 'um_vfs_core.obj'
    als_obj = output / 'um_als_cal.obj'
    svc_obj = output / 'um_service.obj'
    col_obj = output / 'um_collector.obj'
    run(um_common + ['-c', source / 'vfs_core.c', '-o', vfs_obj])
    run(um_common + ['-c', source / 'als_cal.c', '-o', als_obj])
    run(um_common + ['-c', source / 'service.c', '-o', svc_obj])
    run(um_common + ['-c', source / 'collector.c', '-o', col_obj])

    service_bin = output / 'dada_sensors_service.exe'
    collector_bin = output / 'dada_sensors_collector.exe'
    run([
        linker, svc_obj, vfs_obj, als_obj,
        output / 'kernel32.lib', output / 'advapi32.lib', output / 'ucrtbase.lib',
        '/machine:ARM64', '/entry:mainCRTStartup', '/subsystem:console', '/nodefaultlib',
        '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(service_bin),
    ])
    run([
        linker, col_obj,
        output / 'kernel32.lib', output / 'ucrtbase.lib',
        '/machine:ARM64', '/entry:mainCRTStartup', '/subsystem:console', '/nodefaultlib',
        '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(collector_bin),
    ])
    verify_pe(service_bin, expect_native=False)
    verify_pe(collector_bin, expect_native=False)

    inf_out = output / 'dada_sensors.inf'
    shutil.copyfile(source / 'dada_sensors.inf', inf_out)

    repository = source.parent.parent
    binaries = (driver_bin, service_bin, collector_bin, inf_out)
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'kmdfVersion': '1.33',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
        'entrySymbol': 'DadaSensorsEntry -> FxDriverEntry',
        'hardwareId': 'ROOT\\DADASENSORS',
        'hardwareIds': ['ROOT\\DADASENSORS'],
        'resourceContract': {
            'smem': '0x81d00000/0x200000',
            'tcsrMutex3': '0x01f43000/0x1000',
            'ipccLpass': '0x00406000/0x1000',
            'fastrpcContextBank': 3,
            'fastrpcSids': ['0x80801003', '0x80201043'],
            'smmuBrokerTarget': '\\Device\\DadaTouchDiag',
        },
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'sharedSourceFiles': {'src/dada-smmu/abi.h': sha(source.parent / 'dada-smmu/abi.h')},
        'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in binaries},
        'toolHashes': {p: sha(p) for p in (clang, linker)},
        'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', include / 'km/hidport.h', wdf_include / 'wdf.h')},
        'libraryHashes': {str(p): sha(p) for p in libraries},
        'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver_bin), 'service': str(service_bin), 'collector': str(collector_bin),
                      'driverSha256': sha(driver_bin)}, indent=2))


if __name__ == '__main__':
    main()
