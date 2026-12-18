"""Build dada's ARM64 physical-button HID source with native Linux LLVM and a local SDK/WDK."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import re
from native_kernel_imports import kernel_import_definition

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kit', type=Path, required=True, help='Windows Kits/10 directory with ARM64 kernel libraries')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-keys'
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

    # Windows SDK include spellings assume a case-insensitive filesystem.
    # Preserve original files and expose their names through LLVM's VFS.
    def vfs_directory(path):
        entries = []
        for item in sorted(path.iterdir()):
            if item.is_dir():
                node = vfs_directory(item); node['name'] = item.name
            else:
                node = {'type': 'file', 'name': item.name, 'external-contents': str(item)}
            entries.append(node)
        return {'type': 'directory', 'name': str(path), 'contents': entries}
    overlay = output / 'sdk-overlay.json'
    overlay.write_text(json.dumps({'version': 0, 'case-sensitive': False,
                                   'roots': [vfs_directory(p) for p in (sdk, include, wdf_include)]}) + '\n')

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    common = [clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay), '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
              '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
              '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
              '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
              '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
              '-isystem', builtin, '-isystem', str(sdk / 'shared'), '-isystem', str(include / 'shared'), '-isystem', str(include / 'km'),
              '-isystem', str(include / 'km/crt'), '-isystem', str(wdf_include)]
    objects = []
    for unit in ('driver', 'hardware', 'core', 'feedback', 'compat'):
        obj = output / (unit + '.obj')
        run(common + ['-c', source / (unit + '.c'), '-o', obj])
        objects.append(obj)
        print(unit + ' ARM64 compile passed', flush=True)
    # Retain Microsoft's kernel GS unwind and ARM64 push/pop-cookie support.
    # Import-only ntoskrnl-native.lib intentionally excludes these static CRT objects.
    security_members = set()
    for archive, symbol in [(kernel / 'ntoskrnl.lib', '__GSHandlerCheck'),
                            (kernel / 'libcntpr.lib', '__security_push_cookie'),
                            (kernel / 'libcntpr.lib', '__security_pop_cookie')]:
        symbols = subprocess.check_output(['/usr/bin/llvm-nm-18', '-A', '--defined-only', str(archive)], text=True)
        matches = re.findall(r'^' + re.escape(str(archive)) + r':(.+): [0-9a-fA-F]+ T ' + re.escape(symbol) + r'$', symbols, re.MULTILINE)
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
    driver = output / 'dada_keys.sys'
    # The WDK ntoskrnl archive also contains MSVC memory routines with
    # linker-specific .impcall metadata. Import the existing kernel exports
    # instead so native LLD emits an ordinary PE import table.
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
    libraries = [import_library, kernel / 'hal.lib', kernel / 'BufferOverflowFastFailK.lib']
    libraries += [kernel / 'vhfkm.lib']
    libraries += [wdf_lib / name for name in ('wdfdriverentry.lib', 'wdfldr.lib')]
    original_libraries = list(libraries) + [kernel / 'ntoskrnl.lib', kernel / 'libcntpr.lib']
    # .impcall is compiler/linker bookkeeping, with no mapped permissions or
    # relocations. Native LLD does not consume it. Strip only that metadata
    # from local copies; retain WDF entry, GS checks, and original kit files.
    for index, library in enumerate(libraries):
        if library.name not in ('wdfdriverentry.lib', 'BufferOverflowFastFailK.lib', 'vhfkm.lib'):
            continue
        filtered = output / library.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', library, filtered])
        libraries[index] = filtered
    run([linker, *objects, *libraries, '/entry:DadaKeysEntry', '/machine:ARM64', '/subsystem:native',
         '/alternatename:_InterlockedCompareExchange=DadaInterlockedCompareExchange',
         '/alternatename:_InterlockedExchange=DadaInterlockedExchange',
         '/alternatename:_InterlockedDecrement=DadaInterlockedDecrement',
         '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck', '/release',
         '/tsaware:no',
         '/subsystem:native,10.0',
         '/opt:ref', '/timestamp:0', '/out:' + str(driver)])
    data = driver.read_bytes(); pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0xaa64:
        raise ValueError('Driver is not ARM64 PE')
    # MiObtainSectionForDriver in ARM64 26100.9457 rejects Native images with
    # TERMINAL_SERVER_AWARE (0x8000), returning STATUS_CONFLICTING_ADDRESSES.
    for binary in (driver,):
        image = binary.read_bytes(); offset = struct.unpack_from('<I', image, 0x3c)[0] + 24
        if struct.unpack_from('<H', image, offset + 68)[0] != 1 or struct.unpack_from('<H', image, offset + 70)[0] & 0x8000:
            raise ValueError('Native kernel image has the application-only TSAWARE flag')
    sections = pe + 24 + struct.unpack_from('<H', data, pe + 20)[0]
    for i in range(struct.unpack_from('<H', data, pe + 6)[0]):
        offset = sections + 40 * i
        if data[offset:offset + 8].rstrip(b'\0') == b'.impcall':
            raise ValueError('Unprocessed MSVC import-call metadata remains')
        if not struct.unpack_from('<I', data, offset + 36)[0] & 0xe0000000:
            raise ValueError('A mapped section has no memory permissions')
    shutil.copyfile(source / 'dada_keys.inf', output / 'dada_keys.inf')
    repository = source.parent.parent
    receipt = {'builtAt': datetime.datetime.now().astimezone().isoformat(), 'target': 'ARM64', 'kmdfVersion': '1.33',
               'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
               'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
               'entrySymbol': 'DadaKeysEntry -> FxDriverEntry', 'hardwareId': 'ROOT\\DADAKEYS',
               'hardwareIds': ['ACPI\\DADK0001', 'ROOT\\DADAKEYS'],
               'sourceFiles': {str(p.relative_to(source)): sha(p) for p in source.rglob('*') if p.is_file()},
               'sharedSourceFiles': {'src/dada-haptics/abi.h': sha(source.parent / 'dada-haptics/abi.h')},
               'resourceContract': {'spmiVersion': 'v7', 'keyPpids': ['0x013', '0x18d'], 'interruptsModified': True, 'gsiv': 778},
               'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in (driver, output / 'dada_keys.inf')},
               'toolHashes': {p: sha(p) for p in (clang, linker)},
               'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', include / 'km/hidport.h', wdf_include / 'wdf.h')},
               'libraryHashes': {str(p): sha(p) for p in libraries},
               'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
               'kernelExportSourceSha256': sha(ROOT / 'artifacts/dada-touch-pe-r35/before/ntoskrnl.exe'),
               'nativeTsAwareFlagAbsentVerified': True,
               'driverSigned': False, 'hardwareTested': False, 'touchVerified': False}
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver), 'sha256': sha(driver), 'signed': False}, indent=2))


if __name__ == '__main__':
    main()
