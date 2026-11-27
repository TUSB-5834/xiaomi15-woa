"""Run portable Xiaomi 15 physical-button & tactile-feedback unit tests under Clang 18 ASan + UBSan."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default='clang-18')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    compiler = shutil.which(args.cc)
    if not compiler:
        raise ValueError('Install Clang 18 or pass --cc with a compatible compiler')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-keys'
    env = dict(os.environ)
    env.setdefault('ASAN_OPTIONS', 'detect_leaks=0')
    env.setdefault('UBSAN_OPTIONS', 'halt_on_error=1')

    cases = [
        ('core', [str(source / 'core.c'), str(source / 'feedback.c'), str(source / 'tests/core_test.c')], []),
        ('compat', [str(source / 'compat.c'), str(source / 'tests/compat_test.c')], ['-pthread']),
    ]
    results = []
    for name, files, extra in cases:
        if not Path(files[-1]).is_file():
            continue
        binary = output / f'{name}_test'
        compile_argv = [
            compiler, '-std=c17', '-Wall', '-Wextra', '-Werror',
            '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
            *extra, *files, '-o', str(binary),
        ]
        for phase, cmd in (('compile', compile_argv), ('run', [str(binary)])):
            res = subprocess.run(cmd, capture_output=True, text=True, env=env)
            entry = {'test': name, 'phase': phase, 'argv': cmd,
                     'returncode': res.returncode, 'output': res.stdout + res.stderr}
            results.append(entry)
            (output / 'commands.json').write_text(json.dumps(results, indent=2) + '\n')
            if res.returncode:
                raise RuntimeError(entry['output'])
        print(f'{name} passed', flush=True)

    repo = source.parent.parent
    receipt = {
        'verifiedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceCommit': subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip(),
        'compiler': compiler,
        'sanitizers': ['AddressSanitizer', 'UndefinedBehaviorSanitizer'],
        'passed': [name for name, files, _ in cases if Path(files[-1]).is_file()],
        'hardwareAcceptance': False,
        'sourceHashes': {
            str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(source.rglob('*')) if p.is_file()
        },
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
