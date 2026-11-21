"""Read boot files and hives from the completed offline NTFS image, never a device."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
workspace = Path(__file__).resolve().parent.parent
output = a.output if a.output.is_absolute() else workspace / a.output
if output.exists():
    raise SystemExit('Preserve earlier extraction')
mount = Path('/mnt/dada-media-g')
mount.mkdir(exist_ok=True)
if subprocess.run(['mountpoint', '-q', str(mount)]).returncode:
    subprocess.run(['mount', '-t', 'drvfs', 'G:', str(mount), '-o', 'ro'], check=True)
image = mount / 'dada-woa-media/windows-pro-26300-9457/Windows-NTFS.img'
receipt = json.loads((workspace / 'logs/full-windows-ntfs-preparation/receipt.json').read_text())
assert image.is_file() and image.stat().st_size == receipt['bytes'] == 62807605248
assert receipt['package_roundtrip_verified'] and not receipt['device_installed']
output.mkdir(parents=True)
files = {}


def child(parent, wanted):
    result = subprocess.run(['/usr/bin/ntfsls', '-p', parent, str(image)], capture_output=True, check=True)
    names = result.stdout.decode().splitlines()
    matches = [name for name in names if name.casefold() == wanted.casefold()]
    assert len(matches) == 1, f'Expected one {wanted} in {parent}'
    return parent.rstrip('/') + '/' + matches[0]


config = child('/Windows/System32', 'config')
for name, source in (
    ('BCD-Template', child(config, 'BCD-Template')),
    ('SYSTEM.private', child(config, 'SYSTEM')),
    ('ntoskrnl.exe', '/Windows/System32/ntoskrnl.exe'),
    ('bootmgfw.efi', '/Windows/Boot/EFI/bootmgfw.efi'),
):
    result = subprocess.run(['/usr/bin/ntfscat', '-f', str(image), source], capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    data = result.stdout
    expected_magic = b'regf' if name in ('BCD-Template', 'SYSTEM.private') else b'MZ'
    assert data.startswith(expected_magic), 'Invalid extracted file: ' + name
    digest = hashlib.sha256(data).hexdigest()
    if name in receipt['boot_binary_sha256']:
        assert digest == receipt['boot_binary_sha256'][name]
    (output / name).write_bytes(data)
    files[name] = dict(source=source, bytes=len(data), sha256=digest)
manifest = dict(operation='read-only extraction from completed offline NTFS file',
                image=str(image), files=files, phone_operations=False,
                windows_boot_result='not-tested')
(output / 'extraction.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps(manifest, indent=2), flush=True)
