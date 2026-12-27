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
    parser.add_argument(
        '--regblob-dir',
        type=Path,
        default=ROOT / 'artifacts/dada-isp-gate1-regblobs',
        help='Optional directory containing exported DSR2 sensor register blobs',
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
        '-I', str(source), '-DDADA_ISP_TEST_EXTENDED',
        str(source / 'hfi_proto.c'),
        str(source / 'sensor_desc.c'),
        str(source / 'aaa_ctrl.c'),
        str(source / 'tests/dada_isp_test.c'),
        '-lm',
        '-o', str(binary),
    ]

    run_argv = [str(binary)]
    fw_candidates = [
        args.fw_dir,
        ROOT / 'artifacts/isp-android-baseline-20261128/ro/firmware/odm/firmware',
        ROOT / 'artifacts/dada-isp-stage-v1/firmware',
    ]
    real_mdts_tested = []
    for fw_dir in fw_candidates:
        icp0_mdt = fw_dir / 'CAMERA_ICP.mdt'
        icp1_mdt = fw_dir / 'CAMERA_ICP_1.mdt'
        if icp0_mdt.is_file() and icp1_mdt.is_file():
            run_argv.extend([str(icp0_mdt), str(icp1_mdt)])
            real_mdts_tested = [str(icp0_mdt.relative_to(ROOT)) if icp0_mdt.is_relative_to(ROOT) else icp0_mdt.name,
                                str(icp1_mdt.relative_to(ROOT)) if icp1_mdt.is_relative_to(ROOT) else icp1_mdt.name]
            break

    regblobs_tested = []
    regblob_names = ['s5kjn1_4080x3072_30fps.bin', 's5kjn1_3456x2160_30fps.bin']
    if args.regblob_dir.is_dir():
        found_blobs = [args.regblob_dir / name for name in regblob_names if (args.regblob_dir / name).is_file()]
        if found_blobs:
            if not real_mdts_tested:
                run_argv.extend(['', ''])
            for blob_path in found_blobs:
                run_argv.append(str(blob_path))
                regblobs_tested.append(str(blob_path.relative_to(ROOT)) if blob_path.is_relative_to(ROOT) else blob_path.name)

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
        'realRegBlobsValidated': regblobs_tested,
        'hardwareAcceptance': False,
        'sourceHashes': {
            str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(source.rglob('*')) if p.is_file()
        },
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
