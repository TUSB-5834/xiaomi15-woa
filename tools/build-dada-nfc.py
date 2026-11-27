"""Build dada's ARM64 ST54L NFC transport (KMDF 1.33) and NfcCx client (UMDF 2.33) drivers with native Linux LLVM."""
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


def check_arm64_pe(path, expected_subsystem, forbid_tsaware):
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
    if not (dll_chars & 0x0080):
        raise ValueError(f'{path} lacks IMAGE_DLLCHARACTERISTICS_FORCE_INTEGRITY')
    sections = opt + struct.unpack_from('<H', data, pe + 20)[0]
    # Windows loader rejects unaligned export/import directories with ERROR_BAD_EXE_FORMAT.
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


def extract_native_arm64_objs(archive, out_dir, prefix, run_fn):
    listing = subprocess.check_output(['/usr/bin/llvm-ar-18', 't', str(archive)], text=True).splitlines()
    extracted = []
    idx = 0
    for member in listing:
        member = member.strip()
        if not member or 'arm64ec' in member.lower() or not member.lower().endswith('.obj'):
            continue
        raw = out_dir / f'{prefix}_{idx}.raw.obj'
        raw.write_bytes(subprocess.check_output(['/usr/bin/llvm-ar-18', 'p', str(archive), member]))
        machine = struct.unpack_from('<H', raw.read_bytes(), 0)[0]
        if machine != 0xaa64:
            continue
        clean = out_dir / f'{prefix}_{idx}.obj'
        run_fn(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', raw, clean])
        extracted.append(clean)
        idx += 1
    if not extracted:
        raise ValueError(f'No native ARM64 COFF objects found in {archive}')
    return extracted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit', type=Path, required=True, help='Windows Kits/10 directory with ARM64 KMDF/UMDF/NfcCx libraries')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    kit = args.kit.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-nfc'
    include = kit / 'Include/10.0.26100.0'
    sdk = ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0'
    if not (sdk / 'shared/specstrings.h').is_file():
        raise ValueError('Prepare the official 26100 SDK shared headers in environment/windows-driver-kit/sdk')

    kernel = kit / 'Lib/10.0.26100.0/km/arm64'
    um_lib = kit / 'Lib/10.0.26100.0/um/arm64'
    kmdf_include = kit / 'Include/wdf/kmdf/1.33'
    kmdf_lib = kit / 'Lib/wdf/kmdf/arm64/1.33'
    umdf_include = kit / 'Include/wdf/umdf/2.33'
    umdf_lib = kit / 'Lib/wdf/umdf/arm64/2.33'
    nfccx_include = include / 'um/nfc/1.0'
    nfccx_lib = um_lib / 'nfc/1.0/nfccxstub.lib'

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

    km_overlay = output / 'sdk-km-overlay.json'
    km_overlay.write_text(json.dumps({
        'version': 0,
        'case-sensitive': False,
        'roots': [vfs_directory(p) for p in (sdk, include, kmdf_include)],
    }) + '\n')

    um_overlay = output / 'sdk-um-overlay.json'
    um_overlay.write_text(json.dumps({
        'version': 0,
        'case-sensitive': False,
        'roots': [vfs_directory(p) for p in (sdk, include, umdf_include)],
    }) + '\n')

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    # 1. Build KMDF 1.33 ST54L hardware transport driver (dada_nfc_hw.sys)
    km_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(km_overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fstack-protector-strong',
        '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
        '-isystem', builtin, '-isystem', str(sdk / 'shared'),
        '-isystem', str(include / 'shared'), '-isystem', str(include / 'km'),
        '-isystem', str(include / 'km/crt'), '-isystem', str(kmdf_include),
    ]

    km_objects = []
    for unit in ('km_driver', 'km_hardware', 'core', 'compat'):
        obj = output / f'{unit}.obj'
        run(km_common + ['-c', source / f'{unit}.c', '-o', obj])
        km_objects.append(obj)
        print(f'{unit} ARM64 KMDF compile passed', flush=True)

    security_members = set()
    gs_handler_obj = None
    for archive, symbol in [(kernel / 'ntoskrnl.lib', '__GSHandlerCheck'),
                            (kernel / 'libcntpr.lib', '__security_push_cookie'),
                            (kernel / 'libcntpr.lib', '__security_pop_cookie')]:
        symbols = subprocess.check_output(['/usr/bin/llvm-nm-18', '-A', '--defined-only', str(archive)], text=True)
        matches = [
            m for m in re.findall(r'^' + re.escape(str(archive)) + r':(.+): [0-9a-fA-F]+ T ' + re.escape(symbol) + r'$',
                                  symbols, re.MULTILINE)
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

    km_libraries = [
        import_library,
        kernel / 'hal.lib',
        kernel / 'BufferOverflowFastFailK.lib',
        kmdf_lib / 'wdfdriverentry.lib',
        kmdf_lib / 'wdfldr.lib',
    ]
    original_libraries = list(km_libraries) + [
        kernel / 'ntoskrnl.lib',
        kernel / 'libcntpr.lib',
        umdf_lib / 'WdfDriverStubUm.lib',
        nfccx_lib,
    ]
    for index, library in enumerate(km_libraries):
        if library.name not in ('wdfdriverentry.lib', 'BufferOverflowFastFailK.lib'):
            continue
        filtered = output / library.name
        run(['/usr/bin/llvm-objcopy-18', '--remove-section=.impcall', library, filtered])
        km_libraries[index] = filtered

    interlocked_alts = [
        '/alternatename:_InterlockedCompareExchange=DadaNfcInterlockedCompareExchange',
        '/alternatename:_InterlockedExchange=DadaNfcInterlockedExchange',
        '/alternatename:_InterlockedIncrement=DadaNfcInterlockedIncrement',
        '/alternatename:_InterlockedDecrement=DadaNfcInterlockedDecrement',
    ]

    hw_driver = output / 'dada_nfc_hw.sys'
    run([
        linker, *km_objects, *km_libraries,
        '/entry:DadaNfcHwEntry', '/machine:ARM64',
        *interlocked_alts,
        '/driver', '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck', '/release',
        '/tsaware:no', '/subsystem:native,10.0', '/opt:ref', '/timestamp:0',
        '/out:' + str(hw_driver),
    ])
    check_arm64_pe(hw_driver, expected_subsystem=1, forbid_tsaware=True)
    print('dada_nfc_hw.sys link passed', flush=True)

    # 2. Build UMDF 2.33 + NfcCx0102 client driver (dada_nfc.dll)
    um_common = [
        clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(um_overlay),
        '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
        '-ffreestanding', '-fno-builtin', '-nostdinc', '-fno-stack-protector',
        '-mno-stack-arg-probe',
        '-D_ARM64_=1', '-D_WIN64=1', '-DUNICODE', '-D_UNICODE',
        '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
        '-DUMDF_VERSION_MAJOR=2', '-DUMDF_VERSION_MINOR=33', '-DUMDF_USING_NTSTATUS=1',
        '-isystem', builtin,
        '-isystem', str(sdk / 'shared'), '-isystem', str(sdk / 'um'),
        '-isystem', str(include / 'shared'), '-isystem', str(include / 'um'),
        '-isystem', str(nfccx_include), '-isystem', str(include / 'km/crt'),
        '-isystem', str(include / 'ucrt'), '-isystem', str(umdf_include),
    ]

    um_obj = output / 'um_driver.obj'
    run(um_common + ['-c', source / 'um_driver.c', '-o', um_obj])
    print('um_driver ARM64 UMDF compile passed', flush=True)

    # Minimal GS cookie helper in case WdfDriverStubUm.lib / nfccxstub.lib reference __security_check_cookie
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

    wdf_um_objs = extract_native_arm64_objs(umdf_lib / 'WdfDriverStubUm.lib', output, 'wdfum', run)
    nfccx_objs = extract_native_arm64_objs(nfccx_lib, output, 'nfccx', run)

    # Generate clean ARM64 import libraries for kernel32.dll, ntdll.dll, and ucrtbase.dll
    um_defs = {
        'kernel32': [
            'CancelIoEx',
            'CloseHandle',
            'CreateEventW',
            'CreateFileW',
            'CreateThread',
            'DebugBreak',
            'DeviceIoControl',
            'DisableThreadLibraryCalls',
            'GetCurrentProcess',
            'GetCurrentProcessId',
            'GetCurrentThreadId',
            'GetLastError',
            'GetModuleHandleW',
            'GetOverlappedResult',
            'GetProcAddress',
            'GetSystemTimeAsFileTime',
            'IsDebuggerPresent',
            'OutputDebugStringA',
            'OutputDebugStringW',
            'QueryPerformanceCounter',
            'RaiseException',
            'ResetEvent',
            'SetEvent',
            'SetUnhandledExceptionFilter',
            'Sleep',
            'TerminateProcess',
            'UnhandledExceptionFilter',
            'WaitForMultipleObjects',
            'WaitForSingleObject',
        ],
        'ntdll': [
            'DbgPrintEx',
            'RtlCaptureContext',
            'RtlInitUnicodeString',
            'RtlLookupFunctionEntry',
            'RtlNtStatusToDosError',
            'RtlVirtualUnwind',
        ],
        'ucrtbase': [
            'memcmp',
            'memcpy',
            'memmove',
            'memset',
            'wcscmp',
            '_wcsicmp',
        ],
    }
    um_import_libs = []
    for dll_base, exports in um_defs.items():
        def_path = output / f'{dll_base}.def'
        def_path.write_text(f'LIBRARY {dll_base}.dll\nEXPORTS\n' + '\n'.join(exports) + '\n')
        lib_path = output / f'{dll_base}-native.lib'
        run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', def_path, '-l', lib_path])
        um_import_libs.append(lib_path)

    um_dll = output / 'dada_nfc.dll'
    um_link_inputs = [um_obj, output / 'compat.obj', um_gs_obj, *wdf_um_objs, *nfccx_objs]
    if gs_handler_obj is not None:
        um_link_inputs.append(gs_handler_obj)

    run([
        linker, *um_link_inputs, *um_import_libs,
        '/dll', '/entry:_DllMainCRTStartup', '/export:FxDriverEntryUm',
        '/merge:.edata=.edat',
        # An explicit ",10.0" subsystem version makes the ARM64 user-mode loader
        # reject the DLL with STATUS_INVALID_IMAGE_FORMAT (verified on device).
        '/machine:ARM64', '/subsystem:windows',
        *interlocked_alts,
        '/nodefaultlib', '/dynamicbase', '/nxcompat', '/integritycheck', '/release',
        '/opt:ref', '/timestamp:0',
        '/out:' + str(um_dll),
    ])
    check_arm64_pe(um_dll, expected_subsystem=2, forbid_tsaware=False)
    um_exports = subprocess.check_output(['/usr/bin/llvm-readobj-18', '--coff-exports', str(um_dll)], text=True)
    if 'Name: FxDriverEntryUm' not in um_exports:
        raise ValueError('dada_nfc.dll does not export FxDriverEntryUm')
    print('dada_nfc.dll link passed', flush=True)

    inf_hw_out = output / 'dada_nfc_hw.inf'
    inf_um_out = output / 'dada_nfc.inf'
    shutil.copyfile(source / 'dada_nfc_hw.inf', inf_hw_out)
    shutil.copyfile(source / 'dada_nfc.inf', inf_um_out)

    repository = source.parent.parent
    receipt = {
        'builtAt': datetime.datetime.now().astimezone().isoformat(),
        'target': 'ARM64',
        'kmdfVersion': '1.33',
        'umdfVersion': '2.33.0',
        'nfcCxVersion': '1.2 (NfcCx0102)',
        'driverModel': 'Two-tier ROOT\\DADANFCHW (KMDF 1.33 ST54L open-drain I2C + TLMM CLKREQ) + ROOT\\DADANFC (UMDF 2.33 NfcCx0102)',
        'sourceCommit': subprocess.check_output(['git', '-C', repository, 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceDirty': bool(subprocess.check_output(['git', '-C', repository, 'status', '--porcelain'], text=True).strip()),
        'hardwareIds': ['ROOT\\DADANFCHW', 'ROOT\\DADANFC'],
        'resourceContract': {
            'controller': 'STMicroelectronics ST54L (raw NCI 2.0)',
            'mmioPages': ['0x0f120000/0x4000 (GPIO 32..35)', '0x0f14b000/0x1000 (GPIO 75)'],
            'i2cBus': '100 kHz open-drain on TLMM GPIO_32 (SDA) / GPIO_33 (SCL), slave 0x08',
            'gpios': {
                'sda': 'GPIO_32 (open-drain pull-up, Apps eGPIO claim)',
                'scl': 'GPIO_33 (open-drain pull-up, Apps eGPIO claim)',
                'reset': 'GPIO_34 (output high, 20ms/10ms/20ms/80ms pulse, kept high on close)',
                'clkreq': 'GPIO_35 TLMM INTR_CFG WAKEUP_ENABLE (BIT(7)) forwarding to MPM/PDC XO',
                'irq': 'GPIO_75 (input, pull-down, active-high NCI frame ready)',
            },
            'controlDevices': ['\\Device\\DadaNfcHw', '\\DosDevices\\DadaNfcHw'],
        },
        'sourceFiles': {str(p.relative_to(source)): sha(p) for p in sorted(source.rglob('*')) if p.is_file()},
        'binaries': {
            p.name: {'bytes': p.stat().st_size, 'sha256': sha(p)}
            for p in (hw_driver, inf_hw_out, um_dll, inf_um_out)
        },
        'toolHashes': {p: sha(p) for p in (clang, linker)},
        'headers': {
            str(p): sha(p)
            for p in (include / 'km/ntddk.h', kmdf_include / 'wdf.h', umdf_include / 'wdf.h', nfccx_include / 'nfccx.h')
        },
        'originalLibraryHashes': {str(p): sha(p) for p in original_libraries},
        'kernelExportSourceSha256': sha(export_source),
        'nativeTsAwareFlagAbsentVerified': True,
        'umdfExportFxDriverEntryUmVerified': True,
        'driverSigned': False,
        'hardwareTested': False,
    }
    (output / 'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        'hwDriver': str(hw_driver),
        'hwSha256': sha(hw_driver),
        'umDll': str(um_dll),
        'umSha256': sha(um_dll),
        'sourceDirty': receipt['sourceDirty'],
    }, indent=2))


if __name__ == '__main__':
    main()
