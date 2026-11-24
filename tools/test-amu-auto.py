"""Test the actual signature matcher against mapped kernels and malformed views."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kernel', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    compiler = shutil.which('clang-18') or shutil.which('cc')
    if not compiler:
        raise RuntimeError('Require a native C compiler with ASan/UBSan')
    executable = output / 'amu-auto-test'
    records = []

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        records.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                        'output': result.stdout + result.stderr})
        (output / 'commands.json').write_text(json.dumps(records, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    run([compiler, '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
         ROOT / 'sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg/Tests/AmuAutoTest.c',
         '-o', executable])
    kernels = []
    for path in args.kernel:
        path = path.resolve(strict=True)
        run([executable, path])
        kernels.append({'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        print('Passed: ' + str(path))
    (output / 'test.json').write_text(json.dumps({
        'kernels': kernels, 'asanUbsanPassed': True, 'versionFieldsAndFunctionRvaMayChange': True,
        'rawCopiesDuplicatesUnreadablePagesMalformedMetadataRejected': True,
        'allChangedSignatureBytesRejected': True, 'deviceBootVerified': False,
    }, indent=2) + '\n')


if __name__ == '__main__':
    main()
