"""Run portable Xiaomi 15 (dada) hardware ISP HFI/ELF/CCI host tests under ASan/UBSan."""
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
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/dada-isp-host-tests-v1')
    parser.add_argument(
        '--fw-dir',
        type=Path,
        default=ROOT / 'artifacts/isp-android-baseline-20261128/ro/firmware/odm/firmware',
        help='Optional directory containing stock CAMERA_ICP.mdt and CAMERA_ICP_1.mdt',
    )
    args = parser.parse_args()

    compiler = shutil.which(args.cc)
    if not compiler:
        raise ValueError('Install Clang 18 or pass --cc with a compatible compiler')

    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-isp'

    env = dict(os.environ)
    env.setdefault('ASAN_OPTIONS', 'detect_leaks=0')
    env.setdefault('UBSAN_OPTIONS', 'halt_on_error=1')

    binary = output / 'dada_isp_test'
    compile_argv = [
        compiler, '-std=c17', '-Wall', '-Wextra', '-Werror',
        '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
        str(source / 'hfi_proto.c'),
        str(source / 'tests/dada_isp_test.c'),
        '-o', str(binary),
    ]

    run_argv = [str(binary)]
    icp0_mdt = args.fw_dir / 'CAMERA_ICP.mdt'
    icp1_mdt = args.fw_dir / 'CAMERA_ICP_1.mdt'
    real_mdts_tested = []
    if icp0_mdt.is_file() and icp1_mdt.is_file():
        run_argv.extend([str(icp0_mdt), str(icp1_mdt)])
        real_mdts_tested = [icp0_mdt.name, icp1_mdt.name]

    results = []
    for phase, command in [('compile', compile_argv), ('run', run_argv)]:
        result = subprocess.run(command, capture_output=True, text=True, env=env)
        entry = {
            'test': 'dada_isp',
            'phase': phase,
            'argv': command,
            'returncode': result.returncode,
            'output': result.stdout + result.stderr,
        }
        results.append(entry)
        (output / 'commands.json').write_text(json.dumps(results, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(entry['output'])
    print(results[-1]['output'].strip(), flush=True)

    repository = source.parent.parent
    receipt = {
        'verifiedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceCommit': subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip(),
        'compiler': compiler,
        'sanitizers': ['AddressSanitizer', 'UndefinedBehaviorSanitizer'],
        'passed': ['dada_isp'],
        'realStockMdtsValidated': real_mdts_tested,
        'hardwareAcceptance': False,
        'sourceHashes': {
            str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(source.rglob('*')) if p.is_file()
        },
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
