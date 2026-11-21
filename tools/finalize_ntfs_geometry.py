"""Correct only the two geometry words in a completed offline NTFS file."""
import datetime
import hashlib
import json
import os
import struct
from pathlib import Path

w = Path(__file__).resolve().parent.parent
folder = w / 'logs/full-windows-ntfs-preparation'
receipt_path = folder / 'receipt.json'
receipt = json.loads(receipt_path.read_text())
assert receipt['state'] == 'offline Windows image applied and boot files verified'
assert receipt['device_installed'] is False
image = Path('G:/dada-woa-media/windows-pro-26300-9457/Windows-NTFS.img')
assert image.is_file() and not image.with_suffix('.img.partial').exists()
assert image.stat().st_size == receipt['bytes'] == 62807605248
output = folder / 'ntfs-geometry.json'
assert not output.exists(), 'Preserve the previous geometry receipt'

with image.open('r+b') as f:
    main = f.read(4096)
    assert main[3:11] == b'NTFS    ' and main[510:512] == b'\x55\xaa'
    assert struct.unpack_from('<H', main, 11)[0] == 4096
    assert struct.unpack_from('<I', main, 28)[0] == 113285376
    sectors = struct.unpack_from('<Q', main, 40)[0]
    assert sectors == image.stat().st_size // 4096 - 1
    backup_offset = sectors * 4096
    f.seek(backup_offset)
    backup = f.read(4096)
    assert backup[:512] == main[:512], 'Primary/backup BPB differ; inspect before changing'
    before = struct.unpack_from('<HH', main, 24)
    assert before in ((0, 0), (63, 255))
    changed = []
    for offset, original in ((0, main), (backup_offset, backup)):
        corrected = bytearray(original)
        struct.pack_into('<HH', corrected, 24, 63, 255)
        assert corrected[:24] == original[:24] and corrected[28:] == original[28:]
        if corrected != original:
            changed.append(offset)
            f.seek(offset)
            f.write(corrected)
    f.flush()
    os.fsync(f.fileno())
    for offset in (0, backup_offset):
        f.seek(offset)
        current = f.read(4096)
        assert struct.unpack_from('<HH', current, 24) == (63, 255)
        assert current[:24] == main[:24] and current[28:512] == main[28:512]

result = dict(operation='offline NTFS file BPB geometry correction only',
              time=datetime.datetime.now().astimezone().isoformat(),
              image=str(image), bytes=image.stat().st_size,
              before_sectors_per_track=before[0], before_heads=before[1],
              sectors_per_track=63, heads=255, sector_bytes=4096,
              hidden_sectors=113285376, backup_offset=backup_offset,
              changed_sector_offsets=changed,
              primary_before_sha256=hashlib.sha256(main).hexdigest(),
              backup_before_sha256=hashlib.sha256(backup).hexdigest(),
              readback_verified=True, phone_operations=False)
output.write_text(json.dumps(result, indent=2) + '\n')
receipt['operation'] = 'offline ARM64 Professional NTFS file preparation; no physical disk or phone partition operations'
receipt['ntfs_geometry_verified'] = True
receipt['ntfs_geometry_receipt'] = str(output)
receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(result, indent=2))
