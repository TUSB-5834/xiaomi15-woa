"""Audit preserved WinPE inputs and the ESP without executing legacy tools."""
import hashlib
import json
import shlex
import shutil
import struct
import subprocess
from pathlib import Path

SERIAL = '9dea5b0e'
OUTPUT = Path('logs/restart-winpe-audit')
MEDIA = Path('artifacts/winpe-arm64-26100/media')
FILES = ('Boot/boot.sdi', 'EFI/Boot/bootaa64.efi',
         'EFI/Microsoft/Boot/BCD', 'EFI/Microsoft/Boot/bootmgfw.efi', 'sources/boot.wim')
MOUNT = '/data/local/tmp/dada-woa-media-audit-esp'
adb = shutil.which('adb')
if not adb:
    raise SystemExit('ADB unavailable')
if OUTPUT.exists():
    raise SystemExit('Audit output already exists; preserve it and choose a new run directory')
OUTPUT.mkdir(parents=True)


def root(command, service='shell'):
    result = subprocess.run([adb, '-s', SERIAL, service, 'su -c '+shlex.quote(command)],
                            capture_output=True, timeout=35)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout


manifest = json.loads(Path('artifacts/winpe-arm64-26100/media.json').read_text())
result = {'winpe_build': manifest['winpe_build'], 'serial': SERIAL, 'files': {}}
for name in FILES:
    data = (MEDIA/name).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    expected = manifest['files'][name]
    if digest != expected['sha256'] or len(data) != expected['bytes']:
        raise ValueError('Preserved media changed: '+name)
    entry = {'bytes': len(data), 'host_sha256': digest}
    if name.endswith('.efi'):
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        if data[pe:pe+4] != b'PE\0\0' or struct.unpack_from('<H', data, pe+4)[0] != 0xaa64:
            raise ValueError('Expected ARM64 PE: '+name)
        entry['machine'] = 'arm64'
    result['files'][name] = entry

if MOUNT.encode() in root('cat /proc/mounts'):
    raise SystemExit('Dedicated audit mount already in use')
root('mkdir -p '+MOUNT)
root('mount -t vfat -o ro /dev/block/by-name/esp '+MOUNT)
try:
    for name in FILES:
        digest = root('sha256sum '+shlex.quote(MOUNT+'/'+name)).decode().split()[0]
        result['files'][name]['device_sha256'] = digest
        result['files'][name]['matches_baseline'] = digest == result['files'][name]['host_sha256']
    # Preserve current BCD as private raw data; never print its elements/key.
    (OUTPUT/'device-BCD.private').write_bytes(root('cat '+MOUNT+'/EFI/Microsoft/Boot/BCD', 'exec-out'))
finally:
    root('umount '+MOUNT)
(OUTPUT/'audit.json').write_text(json.dumps(result, indent=2)+'\n')
print(json.dumps(result, indent=2))
