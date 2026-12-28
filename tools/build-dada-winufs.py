"""Build dada's standalone ARM64 Boot-Start UFS+ICE Storport driver with native Linux LLVM."""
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
DEFAULT_KIT = Path('/mnt/d/Windows Kits/10')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kit', type=Path, default=DEFAULT_KIT,
                        help='Windows Kits/10 directory with ARM64 kernel libraries')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    source = ROOT / 'sources/woa-dada/src/dada-winufs'
    include = kit / 'Include/10.0.26100.0'
    sdk = ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0'
    if not (sdk / 'shared/specstrings.h').is_file():
        raise ValueError('Prepare the official 26100 SDK shared headers in environment/windows-driver-kit/sdk')
    if not (include / 'km/storport.h').is_file():
        raise ValueError('storport.h not found under ' + str(include / 'km'))
    kernel = kit / 'Lib/10.0.26100.0/km/arm64'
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

    common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000000', '-D_WIN32_WINNT=0x0a00',
        '-isystem', builtin,
        '-isystem', str(sdk / 'shared'),
        '-isystem', str(include / 'shared'),
        '-isystem', str(include / 'km'),
        '-isystem', str(include / 'km/crt'),
    ]

    units = [
        ('qcom_scm_ice', source / 'qcom_scm_ice.c'),
        ('fscrypt_lite', source / 'fscrypt_lite.c'),
        ('f2fs_vhdx_ro', source / 'f2fs_vhdx_ro.c'),
        ('vdisk_scsi', source / 'vdisk_scsi.c'),
        ('ufs_hw', source / 'ufs_hw.c'),
        ('driver', source / 'driver.c'),
    ]
    objects = []
    for name, path in units:
        obj = output / (name + '.obj')
        run(common + ['-c', path, '-o', obj])
        objects.append(obj)
        print(name + ' ARM64 compile passed', flush=True)

    driver = output / 'dada_winufs.sys'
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
        kernel / 'storport.lib',
        kernel / 'hal.lib',
        kernel / 'BufferOverflowFastFailK.lib',
    ]
    original_libraries = list(libraries)
    for index, library in enumerate(libraries):
        if library.name != 'BufferOverflowFastFailK.lib':
            continue
        filtered = output / library.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', library, filtered])
        libraries[index] = filtered

    run([
        linker, *objects, *libraries,
        '/entry:GsDriverEntry', '/machine:ARM64', '/subsystem:native,10.0',
        '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck',
        '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver),
    ])

    data = driver.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0xaa64:
        raise ValueError('Driver is not ARM64 PE')
    opt = pe + 24
    if struct.unpack_from('<H', data, opt + 68)[0] != 1 or struct.unpack_from('<H', data, opt + 70)[0] & 0x8000:
        raise ValueError('Native kernel image has the application-only TSAWARE flag')
    sections = pe + 24 + struct.unpack_from('<H', data, pe + 20)[0]
    for i in range(struct.unpack_from('<H', data, pe + 6)[0]):
        offset = sections + 40 * i
        if data[offset:offset + 8].rstrip(b'\0') == b'.impcall':
            raise ValueError('Unprocessed MSVC import-call metadata remains')
        if not struct.unpack_from('<I', data, offset + 36)[0] & 0xe0000000:
            raise ValueError('A mapped section has no memory permissions')

    shutil.copyfile(source / 'dada_winufs.inf', output / 'dada_winufs.inf')
    repository = source.parent.parent
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'driverModel': 'Storport',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
        'entrySymbol': 'GsDriverEntry -> DriverEntry',
        'hardwareId': 'ACPI\\CLFN8750',
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in (driver, output / 'dada_winufs.inf')},
        'toolHashes': {p: sha(p) for p in (clang, linker)},
        'headers': {str(p): sha(p) for p in (include / 'km/storport.h', include / 'km/srbhelper.h')},
        'libraryHashes': {str(p): sha(p) for p in libraries},
        'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver), 'sha256': sha(driver), 'signed': False}, indent=2))


if __name__ == '__main__':
    main()
