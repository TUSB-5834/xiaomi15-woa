"""Build dada's ARM64 WiFiCx WLAN driver with native Linux LLVM and a local SDK/WDK."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import re
from native_kernel_imports import kernel_import_definition, kernel_import_types

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kit', type=Path, required=True, help='Windows Kits/10 directory with ARM64 kernel libraries')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--audit-only', action='store_true', help='Probe PCIe/SMMU without firmware or endpoint DMA')
    args = parser.parse_args()
    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/qcom-wlan'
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
    # MSVC accepts a fixed-underlying forward enum followed by an untyped
    # definition; Clang requires the definition to repeat the same type.
    # Patch only an ignored local header copy, keeping the kit unchanged.
    request_original = wdf_include / 'wdfrequest.h'
    request_header = output / 'wdfrequest-clang.h'
    request_text = request_original.read_text()
    request_text = request_text.replace('typedef enum _WDF_REQUEST_TYPE {',
        'typedef enum _WDF_REQUEST_TYPE\n#ifdef __cplusplus\n: int\n#endif\n{')
    request_header.write_text(request_text)
    original_vfs_directory = vfs_directory
    def vfs_directory(path):
        node = original_vfs_directory(path)
        if path == wdf_include:
            for child in node['contents']:
                if child['name'].lower() == 'wdfrequest.h':
                    child['external-contents'] = str(request_header)
        return node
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

    common = [clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay), '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-unused-but-set-variable',
              '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
              '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DDADA_WLAN=1', '-DUNICODE', '-D_UNICODE',
              '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
              '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33', '-DNET_VERSION_MAJOR=2', '-DNET_VERSION_MINOR=5', '-DWIFI_VERSION_MAJOR=1', '-DWIFI_VERSION_MINOR=2', '-Wno-duplicate-decl-specifier', '-Wno-misleading-indentation',
              '-isystem', builtin, '-isystem', str(sdk / 'shared'), '-isystem', str(include / 'shared'), '-isystem', str(include / 'km'),
              '-isystem', str(include / 'km/crt'), '-isystem', str(wdf_include)]
    common += ['-isystem', str(include / 'netcx/shared/1.0'), '-isystem', str(sdk / 'shared/netcx/shared/1.0'), '-isystem', str(include / 'km/netcx/kmdf/adapter/2.5'), '-isystem', str(include / 'km/wificx/1.2'), '-isystem', str(include / 'km/wlan/2.0')]
    if args.audit_only:
        common += ['-DDADA_WLAN_AUDIT_ONLY=1']
    objects = []
    units = sorted(source.glob('*.c')) + sorted(source.glob('*.cpp'))
    units += [source.parent / 'dada-wlan/diag.c', source.parent / 'dada-wlan/resource_contract.c',
              source.parent / 'dada-wlan/wmi_ready.c', source.parent / 'dada-touch/drv/entry_trace.c',
              source.parent / 'dada-touch/drv/smmu_snapshot.c']
    for unit_path in units:
        unit = unit_path.stem
        obj = output / (unit + '.obj')
        flags = list(common)
        if unit_path.suffix == '.cpp':
            flags = [f for f in flags if f != '-std=c17'] + ['-std=c++17', '-fno-exceptions', '-fno-rtti']
        run(flags + ['-c', unit_path, '-o', obj])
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
    driver = output / 'dada_wlan.sys'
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
    native_types = kernel_import_types(import_library)
    reference_types = kernel_import_types(kernel / 'ntoskrnl.lib')
    if any(native_types[name] != reference_types[name] for name in export_names if name in reference_types):
        raise ValueError('Native kernel import ABI differs from the WDK')
    libraries = [import_library, kernel / 'hal.lib', kernel / 'BufferOverflowFastFailK.lib']
    libraries += [wdf_lib / name for name in ('wdfdriverentry.lib', 'wdfldr.lib')]
    libraries += [kernel / 'Cng.lib', kernel / 'wificx/1.2/wificxstub.lib', kernel / 'wlan/2.0/WificxTLVGenParse.lib', kernel / 'netcx/kmdf/adapter/2.5/netadaptercxstub.lib']
    original_libraries = list(libraries) + [kernel / 'ntoskrnl.lib', kernel / 'libcntpr.lib']
    # .impcall is compiler/linker bookkeeping, with no mapped permissions or
    # relocations. Native LLD does not consume it. Strip only that metadata
    # from local copies; retain WDF entry, GS checks, and original kit files.
    for index, library in enumerate(libraries):
        if library == import_library or b'.impcall' not in library.read_bytes():
            continue
        filtered = output / library.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', library, filtered])
        libraries[index] = filtered
    run([linker, *objects, *libraries, '/entry:DadaWlanImageEntry', '/machine:ARM64', '/subsystem:native',
         '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck', '/release',
         '/tsaware:no',
         '/subsystem:native,10.0',
         '/opt:ref', '/timestamp:0', '/map:' + str(output / 'dada_wlan.map'), '/out:' + str(driver)])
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
    shutil.copyfile(source.parent / 'dada-wlan/dada_wlan.inf', output / 'dada_wlan.inf')
    repository = source.parent.parent
    receipt = {'builtAt': datetime.datetime.now().astimezone().isoformat(), 'target': 'ARM64', 'kmdfVersion': '1.33',
               'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
               'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
               'entrySymbol': 'DadaWlanImageEntry -> FxDriverEntry', 'hardwareId': 'ACPI\\DADW7861',
               'sourceFiles': {str(p.relative_to(repository)): sha(p) for folder in (source, source.parent / 'dada-wlan') for p in folder.rglob('*') if p.is_file()},
               'sharedSourceFiles': {str(p.relative_to(repository)): sha(p) for p in [source.parent / 'platform/lock.h', source.parent / 'dada-smmu/abi.h', *[source.parent / 'dada-touch/drv' / n for n in ('entry_trace.c', 'entry_trace.h', 'trace_path.h', 'smmu_snapshot.c', 'smmu_snapshot.h')]]},
               'binaries': {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in (driver, output / 'dada_wlan.inf')},
               'toolHashes': {p: sha(p) for p in (clang, linker)},
               'headers': {str(p): sha(p) for p in (include / 'km/ntddk.h', include / 'km/hidport.h', wdf_include / 'wdf.h')},
               'libraryHashes': {str(p): sha(p) for p in libraries},
               'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
               'kernelExportSourceSha256': sha(ROOT / 'artifacts/dada-touch-pe-r35/before/ntoskrnl.exe'),
               'kernelImportAbiVerified': True, 'kernelDataImportTypes': {name: kind for name, kind in native_types.items() if kind},
               'nativeTsAwareFlagAbsentVerified': True,
               'driverSigned': False, 'hardwareTested': False, 'touchVerified': False, 'auditOnly': args.audit_only}
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'driver': str(driver), 'sha256': sha(driver), 'signed': False}, indent=2))


if __name__ == '__main__':
    main()
