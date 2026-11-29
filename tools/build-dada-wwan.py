"""Build Xiaomi 15 (dada) ARM64 NetAdapterCx 2.5 cellular adapter driver (dada_wwan.sys)."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
from native_kernel_imports import kernel_import_definition, kernel_import_types

ROOT = Path(__file__).resolve().parent.parent


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kit', type=Path, required=True, help='Windows Kits/10 directory with ARM64 kernel libs')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    wwan_src = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-wwan'
    modem_src = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-modem'
    include = kit / 'Include/10.0.26100.0'
    sdk = ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0'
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

    overlay = output / 'sdk-overlay.json'
    overlay.write_text(json.dumps({
        'version': 0,
        'case-sensitive': False,
        'roots': [vfs_directory(p) for p in (sdk, include, wdf_include)],
    }) + '\n')

    def run(argv):
        res = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': res.returncode,
                         'output': res.stdout + res.stderr})
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if res.returncode:
            raise RuntimeError(res.stdout + res.stderr)

    km_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-Wno-duplicate-decl-specifier',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
        '-DNET_VERSION_MAJOR=2', '-DNET_VERSION_MINOR=5',
        '-DMBB_VERSION_MAJOR=1', '-DMBB_VERSION_MINOR=0',
        '-isystem', builtin,
        '-isystem', str(sdk / 'shared'),
        '-isystem', str(include / 'shared'),
        '-isystem', str(include / 'km'),
        '-isystem', str(include / 'km/crt'),
        '-isystem', str(wdf_include),
        '-isystem', str(include / 'netcx/shared/1.0'),
        '-isystem', str(sdk / 'shared/netcx/shared/1.0'),
        '-isystem', str(include / 'km/netcx/kmdf/adapter/2.5'),
        '-isystem', str(include / 'km/mbbcx/1.0'),
    ]

    km_objs = []
    for name, src_path in [('dada_wwan', wwan_src / 'dada_wwan.c'), ('proto', modem_src / 'proto.c')]:
        obj = output / f'km_{name}.obj'
        run(km_common + ['-c', src_path, '-o', obj])
        km_objs.append(obj)
        print(f'km {name} ARM64 compile passed', flush=True)

    sec_seen = set()
    for archive, sym in [
        (kernel / 'ntoskrnl.lib', '__GSHandlerCheck'),
        (kernel / 'libcntpr.lib', '__security_push_cookie'),
        (kernel / 'libcntpr.lib', '__security_pop_cookie'),
    ]:
        syms = subprocess.check_output(['/usr/bin/llvm-nm-18', '-A', '--defined-only', str(archive)], text=True)
        matches = re.findall(r'^' + re.escape(str(archive)) + r':(.+): [0-9a-fA-F]+ T ' + re.escape(sym) + r'$', syms, re.MULTILINE)
        if len(matches) != 1:
            raise ValueError('Require one ARM64 helper: ' + sym)
        ident = (str(archive), matches[0])
        if ident in sec_seen:
            continue
        sec_seen.add(ident)
        raw = output / f'{sym}.raw.obj'
        raw.write_bytes(subprocess.check_output(['/usr/bin/llvm-ar-18', 'p', str(archive), matches[0]]))
        obj = output / f'{sym}.obj'
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', raw, obj])
        km_objs.append(obj)

    export_source = ROOT / 'artifacts/dada-touch-pe-r35/before/ntoskrnl.exe'
    nt_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(export_source)], text=True)
    export_names = re.findall(r'^  Name: (.+)$', nt_exports, re.MULTILINE)
    nt_def = output / 'ntoskrnl.def'
    nt_def.write_text(kernel_import_definition(export_names, kernel / 'ntoskrnl.lib'))
    nt_lib = output / 'ntoskrnl-native.lib'
    run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', nt_def, '-l', nt_lib])
    native_types = kernel_import_types(nt_lib)
    ref_types = kernel_import_types(kernel / 'ntoskrnl.lib')
    if any(native_types[n] != ref_types[n] for n in export_names if n in ref_types):
        raise ValueError('Kernel import ABI mismatch')

    km_libs = [
        nt_lib,
        kernel / 'hal.lib',
        kernel / 'BufferOverflowFastFailK.lib',
        wdf_lib / 'wdfdriverentry.lib',
        wdf_lib / 'wdfldr.lib',
        kernel / 'netcx/kmdf/adapter/2.5/netadaptercxstub.lib',
        kernel / 'mbbcx/1.0/mbbcxstub.lib',
    ]
    for i, lib in enumerate(km_libs):
        if lib == nt_lib or b'.impcall' not in lib.read_bytes():
            continue
        filtered = output / lib.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', lib, filtered])
        km_libs[i] = filtered

    driver = output / 'dada_wwan.sys'
    run([
        linker, *km_objs, *km_libs,
        '/entry:DadaWwanEntry', '/machine:ARM64', '/subsystem:native,10.0',
        '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck',
        '/release', '/tsaware:no', '/opt:ref', '/timestamp:0',
        '/out:' + str(driver),
    ])

    data = driver.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, pe + 4)[0] != 0xaa64:
        raise ValueError('dada_wwan.sys is not ARM64 PE')
    if struct.unpack_from('<H', data, pe + 24 + 70)[0] & 0x8000:
        raise ValueError('dada_wwan.sys must not set TSAWARE')

    shutil.copyfile(wwan_src / 'dada_wwan.inf', output / 'dada_wwan.inf')

    repo = wwan_src.parent.parent
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'kmdfVersion': '1.33',
        'netAdapterCxVersion': '2.5',
        'sourceCommit': subprocess.check_output(['git', '-C', repo, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repo, 'status', '--porcelain'], text=True).strip()),
        'entrySymbol': 'DadaWwanEntry -> FxDriverEntry',
        'hardwareId': 'ROOT\\DADAWWAN',
        'binaries': {
            p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)}
            for p in (driver, output / 'dada_wwan.inf')
        },
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        'driver': str(driver),
        'driverSha256': sha(driver),
    }, indent=2))


if __name__ == '__main__':
    main()
