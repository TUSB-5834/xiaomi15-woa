"""Run portable Xiaomi 15 (dada) modem QRTR/RMTFS/PD-Mapper/TQFTP/QMI host tests under ASan/UBSan."""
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
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/dada-modem-host-tests')
    args = parser.parse_args()
    compiler = shutil.which(args.cc)
    if not compiler:
        raise ValueError('Install Clang 18 or pass --cc with a compatible compiler')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src/dada-modem'

    env = dict(os.environ)
    env.setdefault('ASAN_OPTIONS', 'detect_leaks=0')
    env.setdefault('UBSAN_OPTIONS', 'halt_on_error=1')

    binary = output / 'dada_modem_test'
    argv = [
        compiler, '-std=c17', '-Wall', '-Wextra', '-Werror',
        '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
        str(source / 'proto.c'),
        str(source / 'qtee_proto.c'),
        str(source / 'ims_dcm.c'),
        str(source / 'wms.c'),
        str(source / 'voice.c'),
        str(source / 'phone_ipc_proto.c'),
        str(source / 'voice_audio_proto.c'),
        str(source / 'mbim.c'),
        str(source / 'tests/dada_modem_test.c'),
        '-o', str(binary),
    ]
    results = []
    for phase, command in [('compile', argv), ('run', [str(binary)])]:
        result = subprocess.run(command, capture_output=True, text=True, env=env)
        entry = {
            'test': 'dada_modem',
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
        'passed': ['dada_modem'],
        'hardwareAcceptance': False,
        'sourceHashes': {
            str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(source.rglob('*')) if p.is_file()
        },
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')


if __name__ == '__main__':
    main()
