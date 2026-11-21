"""Preserve the R8 ESP log before reusing the identical firmware in R9."""
import hashlib
import argparse
import json
import shlex
import re
import shutil
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--experiment', default='EXP-20261120-R9')
args = parser.parse_args()
if not re.fullmatch(r'EXP-\d{8}-R\d+', args.experiment):
    raise SystemExit('Expected experiment EXP-YYYYMMDD-RN')
marker = args.experiment.rsplit('-', 1)[1]
workspace = Path(__file__).resolve().parent.parent
adb = shutil.which('adb')
serial = '9dea5b0e'
mount = '/data/local/tmp/dada-woa-r9-log-archive'
source = mount + '/EFI/DADA/BASELINE-R8.TXT'
archive_name = 'EFI/DADA/BASELINE-R8-BEFORE-' + marker + '.TXT'
destination = mount + '/' + archive_name
expected = '730d551797ab4be2daab31a5bcd7ef1a2d2c807074af62e3462e3f47986d883c'
backup = workspace / 'backups' / args.experiment / 'BASELINE-R8-before.txt'
if not adb or backup.exists():
    raise SystemExit('ADB unavailable or prior archive exists; preserve prior run')


def root(command, service='shell'):
    result = subprocess.run([adb, '-s', serial, service, 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace') or result.stdout.decode(errors='replace'))
    return result.stdout


assert mount.encode() not in root('cat /proc/mounts'), 'Dedicated mount already in use'
root('mkdir -p ' + mount)
root('mount -t vfat -o rw /dev/block/by-name/esp ' + mount)
try:
    data = root('cat ' + source, 'exec-out')
    assert hashlib.sha256(data).hexdigest() == expected, 'R8 device log differs from recorded capture'
    assert root('if test -e ' + destination + '; then echo exists; else echo absent; fi').strip() == b'absent'
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(data)
    root('mv ' + source + ' ' + destination)
    root('sync')
    assert hashlib.sha256(root('cat ' + destination, 'exec-out')).hexdigest() == expected
    receipt = dict(operation='archive R8 before ' + marker, bytes=len(data), sha256=expected,
                   device_archive=archive_name, host_backup=str(backup))
    output = workspace / 'logs' / args.experiment / 'archive-r8-log.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2) + '\n')
    print('Prior log archived and verified; next boot will create a fresh BASELINE-R8.TXT')
finally:
    root('umount ' + mount)
