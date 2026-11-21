"""Preserve a captured ESP baseline before another boot of the same firmware."""
import argparse
import hashlib
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--filename', required=True)
parser.add_argument('--experiment', required=True)
parser.add_argument('--captured', type=Path, required=True)
args = parser.parse_args()
assert re.fullmatch(r'BASELINE-R\d+\.TXT', args.filename)
assert re.fullmatch(r'EXP-\d{8}-R\d+', args.experiment)
workspace = Path(__file__).resolve().parent.parent
backup = workspace / 'backups' / args.experiment / (args.filename + '.before')
receipt = workspace / 'logs' / args.experiment / 'archive-baseline.json'
assert not backup.exists() and not receipt.exists(), 'Preserve prior experiment files'
expected_data = args.captured.read_bytes()
expected = hashlib.sha256(expected_data).hexdigest()
marker = args.filename.removeprefix('BASELINE-').removesuffix('.TXT')
assert ('DADA WoA baseline ' + marker + ' begin').encode() in expected_data
adb = shutil.which('adb')
assert adb is not None
mount = '/data/local/tmp/dada-woa-log-archive'
source = mount + '/EFI/DADA/' + args.filename
archive_name = args.filename.removesuffix('.TXT') + '-BEFORE-' + args.experiment.rsplit('-', 1)[1] + '.TXT'
destination = mount + '/EFI/DADA/' + archive_name


def root(command, service='shell'):
    result = subprocess.run([adb, '-s', args.serial, service, 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace') or result.stdout.decode(errors='replace'))
    return result.stdout


assert mount.encode() not in root('cat /proc/mounts'), 'Dedicated mount already in use'
root('mkdir -p ' + mount)
root('mount -t vfat -o rw /dev/block/by-name/esp ' + mount)
try:
    data = root('cat ' + source, 'exec-out')
    assert data == expected_data, 'Device log differs from the saved capture'
    assert root('if test -e ' + destination + '; then echo exists; else echo absent; fi').strip() == b'absent'
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(data)
    root('mv ' + source + ' ' + destination)
    root('sync')
    assert hashlib.sha256(root('cat ' + destination, 'exec-out')).hexdigest() == expected
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(dict(operation='archive before repeat boot', bytes=len(data),
                                      sha256=expected, device_archive=archive_name,
                                      backup=str(backup)), indent=2) + '\n')
    print('Saved prior baseline on host and ESP; readback verified')
finally:
    root('umount ' + mount)
