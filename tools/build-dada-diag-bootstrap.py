"""Build the ARM64 PE-only certificate helper and test its desktop rejection."""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / 'environment/windows-driver-kit'


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--signed-package', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    signed = args.signed_package.resolve()
    verification = json.loads((signed / 'signature-verification.json').read_text(encoding='utf-8'))
    certificate = signed / 'dada-test.cer'
    if not verification['catalogSignatureVerified'] or sha(certificate) != verification['certificateSha256']:
        raise RuntimeError('Require the verified public diagnostic test certificate')
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-usb-power/diag_pe_bootstrap.c'
    public = certificate.read_bytes()
    header = output / 'diag_bootstrap_cert.h'
    header.write_text('static const unsigned char DADA_DIAG_PUBLIC_CERT[] = {\n' +
                      ','.join('0x%02x' % value for value in public) + '\n};\n', encoding='ascii')
    zig_manifest = json.loads((KIT / 'zig/manifest.json').read_text(encoding='utf-8'))
    compiler = KIT / 'zig/zig-x86_64-windows-0.17.1/zig.exe'
    if sha(compiler) != zig_manifest['executableSha256'] or not zig_manifest['wholeArchiveVerified']:
        raise RuntimeError('Portable compiler provenance differs')
    linker = KIT / 'vs-linker/Contents/VC/Tools/Llvm/x64/bin/lld-link.exe'
    env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(KIT / 'zig-cache'), ZIG_LOCAL_CACHE_DIR=str(output / 'zig-cache'))
    include = KIT / 'sdk/c/Include/10.0.26100.0'
    libraries = KIT / 'sdk-arm64/c/um/arm64'
    obj, binary = output / 'diag_pe_bootstrap.obj', output / 'DadaDiagBootstrap.exe'
    commands = []

    def run(argv, expected=0):
        process = subprocess.run(list(map(str, argv)), capture_output=True, timeout=60, env=env)
        commands.append({'argv': list(map(str, argv)), 'returncode': process.returncode,
                         'output': (process.stdout + process.stderr).decode(errors='replace')})
        (output / 'build-commands.json').write_text(json.dumps(commands, indent=2) + '\n', encoding='utf-8')
        if process.returncode != expected:
            raise RuntimeError(commands[-1]['output'])
        return process

    run([compiler, 'cc', '-target', 'aarch64-windows-msvc', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
         '-nostdlib', '-nostdinc', '-ffreestanding', '-fno-stack-protector', '-ffunction-sections',
         '-D_ARM64_=1', '-D_WIN64=1', '-DUNICODE', '-D_UNICODE', '-D_WIN32_WINNT=0x0a00',
         '-I', output, '-isystem', compiler.parent / 'lib/include', '-isystem', include / 'shared',
         '-isystem', include / 'um', '-isystem', KIT / 'wdk/c/Include/10.0.26100.0/km/crt',
         '-c', source, '-o', obj])
    run([linker, obj, libraries / 'kernel32.lib', libraries / 'advapi32.lib', libraries / 'crypt32.lib',
         '/machine:ARM64', '/entry:mainCRTStartup', '/subsystem:console', '/nodefaultlib',
         '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(binary)])
    verifier_spec = importlib.util.spec_from_file_location('diag_pe_check', ROOT / 'tools/verify-dada-usb-diag.py')
    verifier = importlib.util.module_from_spec(verifier_spec)
    verifier_spec.loader.exec_module(verifier)
    pe = verifier.inspect(binary, 3, expected_imports={'kernel32.dll', 'advapi32.dll', 'crypt32.dll'})
    host_binary = output / 'BootstrapHostGuard.exe'
    host_obj = output / 'BootstrapHostGuard.obj'
    run([compiler, 'cc', '-target', 'x86_64-windows-msvc', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
         '-nostdlib', '-nostdinc', '-ffreestanding', '-fno-stack-protector', '-ffunction-sections',
         '-D_AMD64_=1', '-D_WIN64=1', '-DUNICODE', '-D_UNICODE', '-D_WIN32_WINNT=0x0a00',
         '-I', output, '-isystem', compiler.parent / 'lib/include', '-isystem', include / 'shared',
         '-isystem', include / 'um', '-isystem', KIT / 'wdk/c/Include/10.0.26100.0/km/crt',
         '-c', source, '-o', host_obj])
    host_libraries = []
    for name, symbols in {
        'kernel32': ['ExitProcess', 'GetStdHandle', 'WriteFile', 'FlushFileBuffers', 'GetWindowsDirectoryW'],
        'advapi32': ['RegOpenKeyExW', 'RegCloseKey'],
        'crypt32': ['CertCreateCertificateContext', 'CertOpenStore', 'CertAddCertificateContextToStore',
                    'CertCloseStore', 'CertFreeCertificateContext'],
    }.items():
        definition = output / (name + '-host.def')
        definition.write_text('LIBRARY ' + name + '.dll\nEXPORTS\n' + '\n'.join(symbols) + '\n', encoding='ascii')
        library = output / (name + '-host.lib')
        run([linker, '/lib', '/def:' + str(definition), '/machine:X64', '/out:' + str(library)])
        host_libraries.append(library)
    run([linker, host_obj, *host_libraries, '/machine:X64', '/entry:mainCRTStartup', '/subsystem:console',
         '/nodefaultlib', '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(host_binary)])
    host_result = run([host_binary], expected=10)
    host_json = json.loads(host_result.stdout)
    if host_json != {'stage': 'pe-guard', 'allowed': False, 'certificateStoresModified': False}:
        raise RuntimeError('Desktop PE guard rejection was not verified')
    repository = source.parents[2]
    commit = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip()
    dirty = bool(subprocess.check_output(['git', '-C', str(repository), 'status', '--porcelain'], text=True))
    receipt = {'time': datetime.datetime.now().astimezone().isoformat(), 'sourceCommit': commit, 'sourceDirty': dirty,
               'sourceSha256': sha(source), 'publicCertificateSha256': sha(certificate),
               'generatedHeaderSha256': sha(header), 'binarySha256': sha(binary), 'pe': pe,
               'desktopGuardTestPassed': True, 'hostCertificateStoreModified': False,
               'hostCompilerSha256': sha(compiler), 'compilerSha256': sha(compiler), 'linkerSha256': sha(linker),
               'hardwareTested': False, 'windowsVerified': False}
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
