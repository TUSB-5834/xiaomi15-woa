"""Run the portable dada touch regression tests without accessing a device."""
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
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/dada-touch-host-tests')
    args = parser.parse_args()
    compiler = shutil.which(args.cc)
    if not compiler:
        raise ValueError('Install Clang 18 or pass --cc with a compatible compiler')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-touch'
    cases = {
        'tcm': ['tcm', 'report_format'],
        'report_format': ['report_format'],
        'tap_haptics': ['tap_haptics'],
        'smmu_snapshot': ['smmu_snapshot'],
        'smmu_broker': ['smmu_broker', 'smmu_snapshot'],
        'spi_fifo': ['spi_fifo'],
        'trace_path': [],
    }
    results = []
    env = dict(os.environ)
    # Tests allocate no heap storage. LeakSanitizer is unavailable under ptrace;
    # address and undefined-behavior checks remain enabled.
    env.setdefault('ASAN_OPTIONS', 'detect_leaks=0')
    env.setdefault('UBSAN_OPTIONS', 'halt_on_error=1')
    for name, units in cases.items():
        binary = output / (name + '_test')
        argv = [compiler, '-std=c11', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', '-fno-omit-frame-pointer']
        argv += [str(source / 'drv' / (unit + '.c')) for unit in units]
        argv += [str(source / 'tests' / (name + '_test.c')), '-o', str(binary)]
        for phase, command in [('compile', argv), ('run', [str(binary)])]:
            result = subprocess.run(command, capture_output=True, text=True, env=env)
            entry = {'test': name, 'phase': phase, 'argv': command,
                     'returncode': result.returncode, 'output': result.stdout + result.stderr}
            results.append(entry)
            (output / 'commands.json').write_text(json.dumps(results, indent=2) + '\n')
            if result.returncode:
                raise RuntimeError(entry['output'])
        print(name + ' passed', flush=True)
    repository = source.parent.parent
    receipt = {
        'verifiedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceCommit': subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip(),
        'compiler': compiler,
        'sanitizers': ['AddressSanitizer', 'UndefinedBehaviorSanitizer'],
        'passed': list(cases), 'hardwareAcceptance': False,
        'sourceHashes': {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
                         for group in ['drv', 'tests'] for p in (source / group).glob('*') if p.is_file()},
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
