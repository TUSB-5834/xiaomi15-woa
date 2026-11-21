"""Package only the completed offline NTFS file and verify a full gzip round trip."""
import datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct

w = Path(__file__).resolve().parent.parent
logdir = w / 'logs/full-windows-ntfs-preparation'
receipt_path = logdir / 'receipt.json'
receipt = json.loads(receipt_path.read_text())
assert receipt['state'] == 'offline Windows image applied and boot files verified'
assert receipt['device_installed'] is False and receipt['ntfs_geometry_verified'] is True
image = Path('G:/dada-woa-media/windows-pro-26300-9457/Windows-NTFS.img')
package = image.with_suffix('.img.gz')
partial = image.with_suffix('.img.gz.partial')
manifest = logdir / 'package.json'
assert image.is_file() and not image.with_suffix('.img.partial').exists()
assert not package.exists() and not partial.exists() and not manifest.exists(), 'Preserve earlier package'
assert image.stat().st_size == receipt['bytes'] == 62807605248
assert shutil.disk_usage(image.parent).free > image.stat().st_size + 1024**3
with image.open('rb') as f:
    main = f.read(4096)
    assert main[3:11] == b'NTFS    ' and struct.unpack_from('<H', main, 11)[0] == 4096
    assert struct.unpack_from('<HHI', main, 24) == (63, 255, 113285376)
    assert struct.unpack_from('<Q', main, 40)[0] == image.stat().st_size // 4096 - 1
    f.seek(image.stat().st_size - 4096)
    assert f.read(4096)[:512] == main[:512]

state = dict(operation='offline NTFS file gzip packaging and full round-trip verification',
             started=datetime.datetime.now().astimezone().isoformat(), source=str(image),
             package=str(package), source_bytes=image.stat().st_size, state='compressing',
             device_installed=False, phone_operations=False)
def save():
    manifest.write_text(json.dumps(state, indent=2) + '\n')
save()
digest = hashlib.sha256()
total = 0
progress = 0
with image.open('rb') as source, partial.open('xb') as target:
    with gzip.GzipFile(fileobj=target, mode='wb', compresslevel=1, filename='', mtime=0) as gz:
        while chunk := source.read(8 * 1024**2):
            digest.update(chunk)
            gz.write(chunk)
            total += len(chunk)
            if total // 1024**3 > progress:
                progress = total // 1024**3
                print(f'Packaging: {progress} GiB / {image.stat().st_size // 1024**3} GiB', flush=True)
    target.flush()
    os.fsync(target.fileno())
assert total == state['source_bytes']
state.update(state='verifying gzip round trip', image_sha256=digest.hexdigest(),
             package_bytes=partial.stat().st_size)
save()
roundtrip = hashlib.sha256()
verified = 0
with gzip.open(partial, 'rb') as source:
    while chunk := source.read(8 * 1024**2):
        roundtrip.update(chunk)
        verified += len(chunk)
assert verified == total and roundtrip.hexdigest() == digest.hexdigest(), 'Retain partial on mismatch'
with partial.open('rb') as source:
    compressed_sha = hashlib.file_digest(source, 'sha256').hexdigest()
partial.rename(package)
state.update(state='gzip package and full round trip verified', package_sha256=compressed_sha,
             roundtrip_bytes=verified, roundtrip_sha256=roundtrip.hexdigest(),
             ended=datetime.datetime.now().astimezone().isoformat())
save()
receipt.update(image_sha256=digest.hexdigest(), package_manifest=str(manifest),
               package_sha256=compressed_sha, package_bytes=package.stat().st_size,
               package_roundtrip_verified=True)
receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(state, indent=2), flush=True)
