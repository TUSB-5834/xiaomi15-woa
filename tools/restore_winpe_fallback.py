"""Back up the changed ESP fallback and restore the verified Microsoft file."""
import hashlib
import json
import shlex
import shutil
import subprocess
from pathlib import Path

adb = shutil.which('adb')
serial = '9dea5b0e'
source = Path('artifacts/winpe-arm64-26100/media/EFI/Boot/bootaa64.efi')
after = '6a5aa7f0bcd53267ae551ebe0b667b4a60eb02535b52b53480173f0c2eb8c332'
audit = json.loads(Path('logs/restart-winpe-audit/audit.json').read_text())
before = audit['files']['EFI/Boot/bootaa64.efi']['device_sha256']
backup = Path('backups/EXP-20261120-R6')
mount = '/data/local/tmp/dada-woa-r6-media-esp'
upload = '/data/local/tmp/dada-woa-r6-bootaa64.efi'
destination = mount+'/EFI/Boot/bootaa64.efi'
if not adb or hashlib.sha256(source.read_bytes()).hexdigest() != after:
    raise SystemExit('ADB or baseline unavailable')
if backup.exists():
    raise SystemExit('Backup directory already exists; preserve it')
backup.mkdir(parents=True)


def root(command, service='shell'):
    r = subprocess.run([adb, '-s', serial, service, 'su -c '+shlex.quote(command)],
                       capture_output=True, timeout=30)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors='replace'))
    return r.stdout


if mount.encode() in root('cat /proc/mounts'):
    raise SystemExit('Dedicated media mount already in use')
subprocess.run([adb, '-s', serial, 'push', str(source), upload], check=True, capture_output=True, timeout=30)
if root('sha256sum '+upload).decode().split()[0] != after:
    raise SystemExit('Uploaded file hash mismatch')
root('mkdir -p '+mount)
root('mount -t vfat -o rw /dev/block/by-name/esp '+mount)
try:
    old = root('cat '+destination, 'exec-out')
    if hashlib.sha256(old).hexdigest() != before:
        raise ValueError('ESP changed since read-only audit; leaving file intact')
    saved = backup/'bootaa64-before.efi'
    saved.write_bytes(old)
    if hashlib.sha256(saved.read_bytes()).hexdigest() != before:
        raise ValueError('Backup verification failed')
    root('cp '+upload+' '+destination)
    root('sync')
    if root('sha256sum '+destination).decode().split()[0] != after:
        raise ValueError('Fallback restore readback failed; backup retained')
finally:
    root('umount '+mount)
receipt = {'file': 'EFI/Boot/bootaa64.efi', 'before_sha256': before, 'after_sha256': after,
           'backup': str(saved), 'readback_verified': True, 'other_media_files_changed': False}
Path('logs/restart-winpe-audit/fallback-restore.json').write_text(json.dumps(receipt, indent=2)+'\n')
print(json.dumps(receipt, indent=2))
