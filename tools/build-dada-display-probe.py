"""Build dada's ARM64 display-state probe driver with native Linux LLVM and a local SDK/WDK."""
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
    parser.add_argument('--kernel', type=Path, required=True, help='Audited current ARM64 ntoskrnl.exe; imports use exported names, never RVAs')
    parser.add_argument('--display-only', action='store_true', help='Build the WDDM display-only miniport instead of the diagnostic service')
    args = parser.parse_args()
    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-display'
    binary_name = 'dada_display' if args.display_only else 'dada_display_probe'
    entry = 'DadaDisplayEntry' if args.display_only else 'DadaDisplayProbeEntry'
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
    units = ('dod/miniport', 'dod/modes', 'dod/vsync', 'dod/present', 'dod/trace', 'command', 'te') if args.display_only else ('probe', 'command', 'te')
    for unit in units:
        obj = output / (unit.replace('/', '-') + '.obj')
        run(common + ['-c', source / (unit + '.c'), '-o', obj])
        objects.append(obj)
        print(unit + ' ARM64 compile passed', flush=True)
    file_version = None
    if args.display_only:
        # dxgkrnl compares the SYS version resource to INF DriverVer before
        # StartDevice. A missing resource reads as 0.0.0.0 and fails Code 31.
        inf_text = (source / 'dada_display.inf').read_text()
        match = re.search(r'^DriverVer\s*=\s*[^,\r\n]+,\s*(\d+)\.(\d+)\.(\d+)\.(\d+)\s*$', inf_text, re.MULTILINE)
        if not match or any(int(v) > 65535 for v in match.groups()):
            raise ValueError('Require a four-part INF version within WORD bounds')
        file_version = tuple(map(int, match.groups()))
        version = '.'.join(map(str, file_version))
        (output / 'dada-display-version.h').write_text(
            '#define DADA_FILE_VERSION ' + ','.join(map(str, file_version)) + '\n' +
            '#define DADA_FILE_VERSION_STRING "' + version + '\\0"\n')
        resource = output / 'dada_display.res'
        obj = output / 'dada_display.resource.obj'
        run(['/usr/bin/llvm-rc-18', '/I', output, '/fo', resource, source / 'dada_display.rc'])
        run(['/usr/bin/llvm-cvtres-18', '/machine:ARM64', '/timestamp:0', '/out:' + str(obj), resource])
        objects.append(obj)
    if args.display_only:
        # displib's ARM64 unwind paths need the real WDK GS helpers. Keep
        # their implementation; the generated named-import library excludes
        # static CRT objects intentionally.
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
    driver = output / (binary_name + '.sys')
    # The WDK ntoskrnl archive also contains MSVC memory routines with
    # linker-specific .impcall metadata. Import the existing kernel exports
    # instead so native LLD emits an ordinary PE import table.
    export_source = args.kernel.resolve(strict=True)
    kernel_bytes = export_source.read_bytes()
    kernel_pe = struct.unpack_from('<I', kernel_bytes, 0x3c)[0]
    if kernel_bytes[kernel_pe:kernel_pe + 4] != b'PE\0\0' or struct.unpack_from('<H', kernel_bytes, kernel_pe + 4)[0] != 0xaa64:
        raise ValueError('Require an ARM64 kernel export source')
    nt_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(export_source)], text=True)
    export_names = re.findall(r'^  Name: (.+)$', nt_exports, re.MULTILINE)
    if not {'memcpy', 'memset', 'memcmp', 'memmove', 'IoCreateDeviceSecure'}.issubset(export_names):
        raise ValueError('Working PE kernel does not supply the required memory helpers')
    definition = output / 'ntoskrnl.def'
    definition.write_text(kernel_import_definition(export_names, kernel / 'ntoskrnl.lib'))
    import_library = output / 'ntoskrnl-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', definition, '-l', import_library])
    libraries = [import_library, kernel / 'hal.lib', kernel / 'BufferOverflowFastFailK.lib']
    if args.display_only:
        libraries.append(kernel / 'displib.lib')
    original_libraries = list(libraries)
    # .impcall is compiler/linker bookkeeping, with no mapped permissions or
    # relocations. Native LLD does not consume it. Strip only that metadata
    # from local copies; retain WDF entry, GS checks, and original kit files.
    for index, library in enumerate(libraries):
        if library == import_library or b'.impcall' not in library.read_bytes():
            continue
        filtered = output / library.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', library, filtered])
        libraries[index] = filtered
    run([linker, *objects, *libraries, '/entry:' + entry, '/machine:ARM64', '/subsystem:native',
         '/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure',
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
    if file_version is not None:
        resource_sections = []
        for i in range(struct.unpack_from('<H', data, pe + 6)[0]):
            offset = sections + 40 * i
            if data[offset:offset + 8].rstrip(b'\0') == b'.rsrc':
                size, raw = struct.unpack_from('<II', data, offset + 16)
                resource_sections.append(data[raw:raw + size])
        expected = struct.pack('<IIII', 0xfeef04bd, 0x10000,
                               file_version[0] << 16 | file_version[1],
                               file_version[2] << 16 | file_version[3])
        if len(resource_sections) != 1 or resource_sections[0].count(expected) != 1:
            raise ValueError('SYS fixed version resource differs from INF DriverVer')
    shutil.copyfile(source / (binary_name + '.inf'), output / (binary_name + '.inf'))
    repository = source.parent.parent
    receipt = {'builtAt': datetime.datetime.now().astimezone().isoformat(), 'target': 'ARM64', 'driverModel': 'WDDM display-only' if args.display_only else 'WDM panel diagnostics',
               'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
               'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
               'entrySymbol': entry + ' -> DriverEntry', 'hardwareId': 'ACPI\\DADG8750' if args.display_only else None, 'component': 'dada-display' if args.display_only else 'dada-display-probe',
               'hardwareIds': ['ACPI\\DADG8750'] if args.display_only else [],
               'sourceFiles': {str(p.relative_to(source)): sha(p) for p in source.rglob('*') if p.is_file()},
               'resourceContract': {'displayClock': '0xaf08000/0x2000', 'dsi0': '0xae94000/0x1000', 'mdss': '0xae00000/0x1000', 'mdp': '0xae01000/0x90000', 'panelSettingWritesEnabled': True, 'brightnessDbvRange': [25, 2731], 'panelReadRequestsSupported': True, 'ahbDebugClockLeaseSupported': True},
               'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in (driver, output / (binary_name + '.inf'))},
               'toolHashes': {p: sha(p) for p in (clang, linker)},
               'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', include / 'km/hidport.h', wdf_include / 'wdf.h')},
               'libraryHashes': {str(p): sha(p) for p in libraries},
               'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
               'kernelExportSourceSha256': sha(export_source),
               'nativeTsAwareFlagAbsentVerified': True,
               'driverSigned': False, 'hardwareTested': False, 'displayStateVerified': False}
    if file_version is not None:
        receipt['driverFileVersion'] = '.'.join(map(str, file_version))
        receipt['fileVersionMatchesInfVerified'] = True
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver), 'sha256': sha(driver), 'signed': False}, indent=2))


if __name__ == '__main__':
    main()
