"""Build dada's ARM64 PortCls WaveRT audio driver (CS35L43 stereo speakers + WCD9395 mic) with native Linux LLVM."""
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


def verify_pe(binary):
    data = binary.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0xaa64:
        raise ValueError(f'{binary.name} is not ARM64 PE')
    opt = pe + 24
    subsys = struct.unpack_from('<H', data, opt + 68)[0]
    dll_chars = struct.unpack_from('<H', data, opt + 70)[0]
    if subsys != 1 or (dll_chars & 0x8000):
        raise ValueError(f'{binary.name}: native kernel image must have subsystem=1 and no TSAWARE flag')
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

    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-audio'
    include = kit / 'Include/10.0.26100.0'
    sdk = ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0'
    if not (sdk / 'shared/specstrings.h').is_file():
        raise ValueError('Prepare the official 26100 SDK shared headers in environment/windows-driver-kit/sdk')
    kernel = kit / 'Lib/10.0.26100.0/km/arm64'
    clang, clangxx, linker = '/usr/bin/clang-18', '/usr/bin/clang++-18', '/usr/bin/lld-link-18'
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
        'roots': [vfs_directory(p) for p in (sdk, include)],
    }) + '\n')

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    common_flags = [
        '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay),
        '-Os', '-Wall', '-Wextra', '-Werror',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-isystem', builtin, '-isystem', str(sdk / 'shared'), '-isystem', str(sdk / 'um'),
        '-isystem', str(include / 'shared'), '-isystem', str(include / 'km'),
        '-isystem', str(include / 'km/crt'),
    ]

    objects = []
    for unit in ('audioreach_pkt', 'i2c_cs35l43', 'mic_wcd9395', 'audio_engine'):
        obj = output / f'km_{unit}.obj'
        run([clang, '-std=c17', *common_flags, '-c', source / f'{unit}.c', '-o', obj])
        objects.append(obj)
        print(f'km {unit} ARM64 compile passed', flush=True)

    for cpp_unit in ('wavert', 'bth_hfp'):
        cpp_obj = output / f'km_{cpp_unit}.obj'
        run([
            clangxx, '-std=c++17', '-fno-exceptions', '-fno-rtti', '-fno-threadsafe-statics',
            *common_flags, '-Wno-non-virtual-dtor', '-Wno-missing-braces',
            '-c', source / f'{cpp_unit}.cpp', '-o', cpp_obj,
        ])
        objects.append(cpp_obj)
        print(f'km {cpp_unit} ARM64 compile passed', flush=True)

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
        objects.append(obj)

    export_source = ROOT / 'artifacts/dada-touch-pe-r35/before/ntoskrnl.exe'
    if sha(export_source) != 'db0c8b367c1927eb4d39d922cb54da4621e9b3c241e2655d33c5ecd46719aa13':
        raise ValueError('Kernel export source differs from the fixed working PE')
    nt_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(export_source)], text=True)
    export_names = re.findall(r'^  Name: (.+)$', nt_exports, re.MULTILINE)
    definition = output / 'ntoskrnl.def'
    definition.write_text(kernel_import_definition(export_names, kernel / 'ntoskrnl.lib'))
    import_library = output / 'ntoskrnl-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', definition, '-l', import_library])

    libraries = [
        import_library,
        kernel / 'hal.lib',
        kernel / 'portcls.lib',
        kernel / 'ksguid.lib',
        kernel / 'BufferOverflowFastFailK.lib',
    ]
    original_libraries = list(libraries) + [kernel / 'ntoskrnl.lib', kernel / 'libcntpr.lib']
    for idx, lib in enumerate(libraries):
        if lib.name != 'BufferOverflowFastFailK.lib':
            continue
        filtered = output / lib.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', lib, filtered])
        libraries[idx] = filtered

    driver_bin = output / 'dada_audio.sys'
    run([
        linker, *objects, *libraries,
        '/entry:DadaAudioEntry', '/machine:ARM64',
        '/subsystem:native,10.0', '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat',
        '/integritycheck', '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver_bin),
    ])
    verify_pe(driver_bin)

    inf_out = output / 'dada_audio.inf'
    shutil.copyfile(source / 'dada_audio.inf', inf_out)

    repository = source.parent.parent
    binaries = (driver_bin, inf_out)
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'driverModel': 'PortCls WaveRT',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
        'entrySymbol': 'DadaAudioEntry -> PcInitializeAdapterDriver',
        'hardwareId': 'ROOT\\DADAAUDIO',
        'hardwareIds': ['ROOT\\DADAAUDIO'],
        'resourceContract': {
            'gcc': '0x00100000/0x60000 (S0_RCG=0x17008, vote=0x52008 bits 7,8,10)',
            'i2cHub0Se0': '0x00980000/0x4000 (gpio64/gpio65)',
            'cs35l43Speakers': ['0x40 (Bottom/Left, rst=gpio107, irq=gpio84)', '0x42 (Top/Right, rst=gpio108, irq=gpio66)'],
            'secondaryMi2sSd1': ['gpio121 (SCK)', 'gpio123 (WS)', 'gpio124 (SD1)'],
            'wcd9395Capture': 'swr2=0x07630000, tx=0x06ae0000, va=0x07660000, rst=gpio101, AMIC4->ADC2 (ADC1 disabled)',
            'smmuBrokerTarget': '\\Device\\DadaTouchDiag (cb@1 SID=1 0x80801001/0x80201041)',
            'glinkBrokerTarget': '\\Device\\DadaSensorsRpc (adsp_apps LCID=1)',
            'safeAmpGainDb': 10,
        },
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'sharedSourceFiles': {
            'src/dada-smmu/abi.h': sha(source.parent / 'dada-smmu/abi.h'),
            'src/dada-sensors/abi.h': sha(source.parent / 'dada-sensors/abi.h'),
            'src/dada-haptics/abi.h': sha(source.parent / 'dada-haptics/abi.h'),
            'src/platform/lock.h': sha(source.parent / 'platform/lock.h'),
        },
        'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in binaries},
        'toolHashes': {p: sha(p) for p in (clang, clangxx, linker)},
        'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', include / 'km/portcls.h')},
        'libraryHashes': {str(p): sha(p) for p in libraries},
        'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver_bin), 'driverSha256': sha(driver_bin)}, indent=2))


if __name__ == '__main__':
    main()
