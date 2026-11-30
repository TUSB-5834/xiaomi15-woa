"""Build dada's ARM64 Type-C, Power, Fast Charging & DisplayPort KMDF driver and CLI with native Linux LLVM."""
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
            raise ValueError(f'{binary.name}: user-mode CLI must have console subsystem=3')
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

    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-power'
    mca_source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-usb-power'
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

    # 1. Build kernel driver dada_power.sys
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
    km_units = [
        ('driver', source / 'driver.c'),
        ('buck_policy', source / 'buck_policy.c'),
        ('dp_edid', source / 'dp_edid.c'),
        ('dp_phy_ctrl', source / 'dp_phy_ctrl.c'),
        ('dp_wcd939x', source / 'dp_wcd939x.c'),
        ('fastchg', source / 'fastchg.c'),
        ('i2c_gpio', source / 'i2c_gpio.c'),
        ('nu1652', source / 'nu1652.c'),
        ('pmic_client', source / 'pmic_client.c'),
        ('sc8585', source / 'sc8585.c'),
        ('spmi_v7', source / 'spmi_v7.c'),
        ('usb_typec', source / 'usb_typec.c'),
        ('mca_wire', mca_source / 'mca_wire.c'),
    ]
    km_objects = []
    for name, cfile in km_units:
        obj = output / f'km_{name}.obj'
        run(km_common + ['-c', cfile, '-o', obj])
        km_objects.append(obj)
        print(f'km {name} ARM64 compile passed', flush=True)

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

    driver_bin = output / 'dada_power.sys'
    run([
        linker, *km_objects, *libraries, '/entry:DadaPowerEntry', '/machine:ARM64',
        '/subsystem:native,10.0', '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat',
        '/integritycheck', '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver_bin),
    ])
    verify_pe(driver_bin, expect_native=True)

    # 2. Build freestanding user-mode CLI dada_power_cli.exe
    for dll_name, exports in {
        'kernel32': [
            'ExitProcess', 'GetStdHandle', 'WriteFile', 'CreateFileW',
            'CloseHandle', 'GetLastError', 'DeviceIoControl', 'GetCommandLineW', 'Sleep',
        ],
        'ucrtbase': [
            'memcpy', 'memset', 'memcmp', 'strlen',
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
    cli_obj = output / 'um_dada_power_cli.obj'
    run(um_common + ['-c', source / 'dada_power_cli.c', '-o', cli_obj])

    cli_bin = output / 'dada_power_cli.exe'
    run([
        linker, cli_obj, output / 'kernel32.lib', output / 'ucrtbase.lib',
        '/machine:ARM64', '/entry:mainCRTStartup', '/subsystem:console', '/nodefaultlib',
        '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(cli_bin),
    ])
    verify_pe(cli_bin, expect_native=False)

    inf_out = output / 'dada_power.inf'
    shutil.copyfile(source / 'dada_power.inf', inf_out)

    repository = source.parent.parent
    binaries = (driver_bin, cli_bin, inf_out)
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'kmdfVersion': '1.33',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
        'entrySymbol': 'DadaPowerEntry -> FxDriverEntry',
        'hardwareId': 'ROOT\\DADAPOWER',
        'hardwareIds': ['ROOT\\DADAPOWER'],
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'sharedSourceFiles': {
            'src/dada-usb-power/mca_wire.c': sha(mca_source / 'mca_wire.c'),
            'src/dada-usb-power/mca_wire.h': sha(mca_source / 'mca_wire.h'),
            'src/dada-sensors/abi.h': sha(source.parent / 'dada-sensors/abi.h'),
            'src/dada-battery/gauge.h': sha(source.parent / 'dada-battery/gauge.h'),
        },
        'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in binaries},
        'toolHashes': {p: sha(p) for p in (clang, linker)},
        'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', wdf_include / 'wdf.h')},
        'libraryHashes': {str(p): sha(p) for p in libraries},
        'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver_bin), 'cli': str(cli_bin),
                      'driverSha256': sha(driver_bin)}, indent=2))


if __name__ == '__main__':
    main()
