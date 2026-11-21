"""Read the new UEFI log over root ADB using a temporary read-only ESP mount."""
import argparse
import datetime
import json
import shlex
import shutil
import subprocess
import re
from pathlib import Path
from dada_platform_tools import platform_tool

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--filename', default='BASELINE-R1.TXT')
args = parser.parse_args()
if not re.fullmatch(r'BASELINE-R[0-9]+\.TXT', args.filename):
    raise SystemExit('Expected a baseline log filename, for example BASELINE-R2.TXT')
adb = platform_tool('adb')
if not adb:
    raise SystemExit('adb is not available')
mount_point = '/data/local/tmp/dada-woa-r1-esp'

def root(command, service='shell'):
    result = subprocess.run([adb, '-s', args.serial, service, 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=20, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace') or result.stdout.decode(errors='replace'))
    return result.stdout

if mount_point.encode() in root('cat /proc/mounts'):
    raise SystemExit('Dedicated ESP mount point is already mounted; leaving it intact')
root(f'mkdir -p {mount_point}')
root(f'mount -t vfat -o ro /dev/block/by-name/esp {mount_point}')
try:
    source = f'{mount_point}/EFI/DADA/{args.filename}'
    exists = root(f'if test -f {source}; then echo present; else echo absent; fi', 'exec-out').strip()
    if exists == b'absent':
        status_path = args.output.with_suffix('.read-status.json')
        assert not status_path.exists(), 'Preserve the previous missing-log receipt'
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(json.dumps(dict(time=datetime.datetime.now().astimezone().isoformat(),
            filename=args.filename, state='file absent on read-only ESP mount',
            firmware_result='unknown; expected application log not generated'), indent=2) + '\n')
        raise FileNotFoundError(f'{args.filename} absent; status saved to {status_path}')
    if exists != b'present':
        raise RuntimeError('Unexpected file-existence response; no log saved')
    data = root(f'cat {mount_point}/EFI/DADA/{args.filename}', 'exec-out')
    marker = args.filename.removeprefix('BASELINE-').removesuffix('.TXT')
    if f'DADA WoA baseline {marker} begin'.encode() not in data:
        raise ValueError('New baseline marker missing')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(f'Saved complete baseline log: {len(data)} bytes -> {args.output}')
finally:
    root(f'umount {mount_point}')
