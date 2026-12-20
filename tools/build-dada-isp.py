"""Build dada's ARM64 full hardware ISP driver (dada_isp.sys), AVStream driver (dada_cam_avstream.sys), and collector (dada_isp_collector.exe) with native Linux LLVM."""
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
DEFAULT_KS_SYS = Path('/mnt/c/Windows/System32/drivers/ks.sys')
FALLBACK_KS_EXPORTS = (
    'KsAcquireControl',
    'KsAddItemToObjectBag',
    'KsCreateFilterFactory',
    'KsFilterGetFirstChildPin',
    'KsGetDevice',
    'KsGetFilterFromIrp',
    'KsInitializeDriver',
    'KsPinAttemptProcessing',
    'KsPinGetLeadingEdgeStreamPointer',
    'KsPinGetParentFilter',
    'KsReleaseControl',
    'KsStreamPointerAdvanceOffsetsAndUnlock',
    'KsStreamPointerSetStatusCode',
    'KsStreamPointerUnlock',
    '_KsEdit',
)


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
    parser.add_argument('--kit', type=Path, required=True, help='Windows Kits/10 (or wdk/c) directory with ARM64 kernel libs')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ks-sys', type=Path, default=DEFAULT_KS_SYS,
                        help='Optional ks.sys PE image to cross-check unmangled Ks* exports')
    args = parser.parse_args()

    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-isp'
    include = kit / 'Include/10.0.26100.0'
    sdk = (ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0').resolve(strict=True)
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

    # 1. Build kernel driver dada_isp.sys
    km_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
        '-isystem', builtin, '-isystem', str(sdk / 'shared'), '-isystem', str(include / 'shared'),
        '-isystem', str(include / 'km'), '-isystem', str(include / 'km/crt'), '-isystem', str(wdf_include),
        '-I', str(source),
    ]
    km_objects = []
    for unit in ('driver', 'hfi_proto', 'icp_pas', 'sensor_desc', 'sensor_bus', 'aaa_ctrl', 'actuator_ois_flash'):
        obj = output / f'km_{unit}.obj'
        run(km_common + ['-c', source / f'{unit}.c', '-o', obj])
        km_objects.append(obj)
        print(f'km {unit} ARM64 compile passed', flush=True)

    security_members = set()
    security_objects = []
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
        security_objects.append(obj)
    km_objects.extend(security_objects)

    export_source = ROOT / 'artifacts/dada-touch-pe-r35/before/ntoskrnl.exe'
    if sha(export_source) != 'db0c8b367c1927eb4d39d922cb54da4621e9b3c241e2655d33c5ecd46719aa13':
        raise ValueError('Kernel export source differs from the fixed working PE')
    nt_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(export_source)], text=True)
    export_names = re.findall(r'^  Name: (.+)$', nt_exports, re.MULTILINE)
    definition = output / 'ntoskrnl.def'
    definition.write_text(kernel_import_definition(export_names, kernel / 'ntoskrnl.lib'))
    import_library = output / 'ntoskrnl-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', definition, '-l', import_library])

    libraries = [import_library, kernel / 'hal.lib', kernel / 'BufferOverflowFastFailK.lib',
                 wdf_lib / 'wdfdriverentry.lib', wdf_lib / 'wdfldr.lib']
    for idx, lib in enumerate(libraries):
        if lib.name not in ('wdfdriverentry.lib', 'BufferOverflowFastFailK.lib'):
            continue
        filtered = output / lib.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', lib, filtered])
        libraries[idx] = filtered
    bof_filtered = output / 'BufferOverflowFastFailK.lib'

    driver_bin = output / 'dada_isp.sys'
    run([
        linker, *km_objects, *libraries, '/entry:DadaIspEntry', '/machine:ARM64',
        '/subsystem:native,10.0', '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat',
        '/integritycheck', '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver_bin),
    ])
    verify_pe(driver_bin, expect_native=True)

    # 2. Build AVStream camera minidriver dada_cam_avstream.sys
    av_obj = output / 'avstream.obj'
    run(km_common + ['-c', source / 'avstream/avstream.c', '-o', av_obj])
    print('km avstream ARM64 compile passed', flush=True)

    av_undef_out = subprocess.check_output(['/usr/bin/llvm-nm-18', '-u', str(av_obj)], text=True)
    needed_ks = sorted({
        m.group(1)
        for m in re.finditer(r'^\s*U\s+__imp_((?:Ks|_Ks|Ko)[A-Za-z0-9_]+)$', av_undef_out, re.MULTILINE)
    })
    if not needed_ks:
        raise ValueError('Expected Ks* undefined imports in avstream.obj')

    ks_sys_path = args.ks_sys.resolve() if args.ks_sys else None
    if ks_sys_path and ks_sys_path.is_file():
        ks_readobj = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(ks_sys_path)], text=True)
        ks_exports = sorted({
            name for name in re.findall(r'^  Name: (.+)$', ks_readobj, re.MULTILINE)
            if name.startswith(('Ks', '_Ks', 'Ko')) and '@' not in name and '?' not in name
        })
        ks_export_source = str(ks_sys_path)
    else:
        ks_exports = sorted(set(FALLBACK_KS_EXPORTS) | set(needed_ks))
        ks_export_source = 'builtin-verified-ks-exports'

    missing_ks = [sym for sym in needed_ks if sym not in ks_exports]
    if missing_ks:
        raise ValueError(f'avstream.obj requires Ks* exports missing from {ks_export_source}: {missing_ks}')

    ks_def = output / 'ks.def'
    ks_def.write_text('LIBRARY ks.sys\nEXPORTS\n' + '\n'.join(ks_exports) + '\n')
    ks_import_lib = output / 'ks-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', ks_def, '-l', ks_import_lib])

    avstream_bin = output / 'dada_cam_avstream.sys'
    run([
        linker, av_obj, *security_objects,
        import_library, kernel / 'hal.lib', bof_filtered, kernel / 'ksguid.lib', ks_import_lib,
        '/entry:DadaCamEntry', '/machine:ARM64',
        '/subsystem:native,10.0', '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat',
        '/integritycheck', '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(avstream_bin),
    ])
    verify_pe(avstream_bin, expect_native=True)

    # 3. Build freestanding user-mode CLI collector dada_isp_collector.exe
    for dll_name, exports in {
        'kernel32': [
            'ExitProcess', 'GetStdHandle', 'WriteFile', 'CreateFileW',
            'CloseHandle', 'GetLastError', 'DeviceIoControl', 'GetCommandLineW',
            'VirtualAlloc', 'VirtualFree',
        ],
        'ucrtbase': [
            'memcpy', 'memset',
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
        '-isystem', str(include / 'km/crt'), '-I', str(source),
    ]
    col_obj = output / 'um_collector.obj'
    run(um_common + ['-c', source / 'collector.c', '-o', col_obj])

    collector_bin = output / 'dada_isp_collector.exe'
    run([
        linker, col_obj,
        output / 'kernel32.lib', output / 'ucrtbase.lib',
        '/machine:ARM64', '/entry:mainCRTStartup', '/subsystem:console', '/nodefaultlib',
        '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(collector_bin),
    ])
    verify_pe(collector_bin, expect_native=False)

    inf_out = output / 'dada_isp.inf'
    shutil.copyfile(source / 'dada_isp.inf', inf_out)
    av_inf_out = output / 'dada_cam_avstream.inf'
    shutil.copyfile(source / 'avstream/dada_cam_avstream.inf', av_inf_out)

    repository = source.parent.parent
    binaries = (driver_bin, collector_bin, inf_out, avstream_bin, av_inf_out)
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'kmdfVersion': '1.33',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain', '--', 'src/dada-isp'], text=True).strip()),
        'entrySymbol': 'DadaIspEntry -> FxDriverEntry',
        'avstreamEntrySymbol': 'DadaCamEntry -> KsInitializeDriver',
        'hardwareId': 'ROOT\\DADAISP',
        'hardwareIds': ['ROOT\\DADAISP', 'ROOT\\DADACAM_AVSTREAM'],
        'resourceContract': {
            'icp0': '0x0AC06000/0x1000 CSR, PAS=0x21, carveout=0x9B300000/8MiB',
            'icp1': '0x0AC16000/0x1000 CSR, PAS=0x32, carveout=0x9BB00000/8MiB',
            'camcc': '0x0ADE0000/0x20000 (titan_top_gdsc=0x1134C, ipe0=0x1017C, ofe=0x100C8)',
            'mclkcc': '0x01760000/0x6000',
            'cci0': '0x0AC7B000/0x1000 (M1 -> Wide OVX9100 0x10)',
            'cci1': '0x0AC7C000/0x1000 (M0 -> Tele3x S5KJN5 0x2D)',
            'qup2_se0': '0x00880000/0x4000 (Ultra S5KJN1 0x3D)',
            'qup2_se1': '0x00884000/0x4000 (Front OV32B40 0x10)',
            'appsSmmu': '0x15000000/0x2000 (read-only audit; write ownership stays with dada-touch / dada-smmu)',
        },
        'ksNeededImports': needed_ks,
        'ksExportSource': ks_export_source,
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in binaries},
        'toolHashes': {p: sha(p) for p in (clang, linker)},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        'driver': str(driver_bin),
        'avstream': str(avstream_bin),
        'collector': str(collector_bin),
        'driverSha256': sha(driver_bin),
        'avstreamSha256': sha(avstream_bin),
        'collectorSha256': sha(collector_bin),
    }, indent=2))


if __name__ == '__main__':
    main()
