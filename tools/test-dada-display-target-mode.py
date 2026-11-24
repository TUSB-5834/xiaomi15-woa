"""Run the V1 target-mode ABI regression against real SDK types on a Windows x64 host via WSL."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True, help='Native display build with build-log.json and SDK overlay')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build = args.build.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-display/tests/target_mode_test.c'
    log = json.loads((build / 'build-log.json').read_text())
    arm64 = next(item['argv'] for item in log if item['argv'][0] == '/usr/bin/clang-18')
    # Reuse the build's actual SDK/WDK types and case-insensitive VFS. The
    # executable tests data structures only and imports no kernel functions.
    common = [arg.replace('aarch64-windows-msvc', 'x86_64-windows-msvc').replace('-D_ARM64_=1', '-D_AMD64_=1')
              for arg in arm64[:arm64.index('-c')] if arg != '-fstack-protector-strong']
    obj = output / 'target-mode-test.obj'
    exe = output / 'target-mode-test.exe'
    definition = output / 'kernel32.def'
    library = output / 'kernel32.lib'
    definition.write_text('LIBRARY KERNEL32.dll\nEXPORTS\nExitProcess\n')
    steps = [common + ['-fno-stack-protector', '-c', str(source), '-o', str(obj)],
             ['/usr/bin/llvm-dlltool-18', '-m', 'i386:x86-64', '-d', str(definition), '-l', str(library)],
             ['/usr/bin/lld-link-18', str(obj), str(library), '/entry:TestEntry', '/subsystem:console',
              '/machine:x64', '/nodefaultlib', '/out:' + str(exe)],
             [str(exe)]]
    results = []
    for argv in steps:
        result = subprocess.run(argv, capture_output=True, text=True)
        results.append({'argv': argv, 'returncode': result.returncode, 'output': result.stdout + result.stderr})
        (output / 'commands.json').write_text(json.dumps(results, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(f'Target-mode test failed ({result.returncode}): {result.stdout}{result.stderr}')
    receipt = {'host': 'Windows x64 via WSL', 'actualSdkTypes': True,
               'v1FactoryTailAndIdPreserved': True, 'guardCanariesPreserved': True,
               'crashAndWithdrawnCandidateInputsRejected': True, 'hardwareAcceptance': False,
               'sources': {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                           for path in (source, source.parent.parent / 'dod/target-mode.h')}}
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print('V1 target-mode SDK regression passed (factory tail, canaries, crash replay).')


if __name__ == '__main__':
    main()
