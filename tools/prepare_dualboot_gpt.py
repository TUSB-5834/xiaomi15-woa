"""Build checked GPT metadata files for the agreed layout; never open a device."""
import argparse
import hashlib
import json
import struct
import uuid
import zlib
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
w = Path(__file__).resolve().parent.parent
saved = json.loads((w / 'logs/r19-esp-backup/receipt.json').read_text())
assert saved['state'] == 'verified'
original = {}
for name, spec in saved['gpt'].items():
    data = Path(spec['path']).read_bytes()
    assert len(data) == spec['bytes']
    assert hashlib.sha256(data).hexdigest() == spec['sha256']
    original[name] = data
sector = 4096
disk_bytes = 526825553920

def header(data, entries):
    assert len(data) == sector and data[:8] == b'EFI PART'
    revision, length, checksum = struct.unpack_from('<III', data, 8)
    assert revision == 0x10000 and length == 92
    copy = bytearray(data[:length])
    struct.pack_into('<I', copy, 16, 0)
    assert zlib.crc32(copy) == checksum
    entry_lba, count, size, array_crc = struct.unpack_from('<QIII', data, 72)
    assert count == 64 and size == 128 and len(entries) == count * size
    assert zlib.crc32(entries) == array_crc
    return entry_lba

entries = original['primary-gpt-entries.bin']
assert entries == original['backup-gpt-entries.bin']
assert header(original['primary-gpt-header.bin'], entries) == 2
assert header(original['backup-gpt-header.bin'], entries) == 128619515
assert struct.unpack_from('<QQQQ', original['primary-gpt-header.bin'], 24) == (1, 128619519, 6, 128619514)
assert struct.unpack_from('<QQQQ', original['backup-gpt-header.bin'], 24) == (128619519, 1, 6, 128619514)
assert original['primary-gpt-header.bin'][56:72] == original['backup-gpt-header.bin'][56:72]
old_linux = entries[35*128:36*128]
assert old_linux[:16] == uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4').bytes_le
assert struct.unpack_from('<QQ', old_linux, 32) == (113281280, 128619263)
assert entries[36*128:] == bytes(len(entries)-36*128)
disk_guid = uuid.UUID(bytes_le=original['primary-gpt-header.bin'][56:72])
identifiers = {entries[i:i+16] for i in range(16, 36*128, 128)}
msr_guid = uuid.uuid5(disk_guid, 'dada-msr-20261121')
windows_guid = uuid.uuid5(disk_guid, 'dada-windows-20261121')
assert msr_guid.bytes_le not in identifiers and windows_guid.bytes_le not in identifiers

def entry(type_guid, unique_guid, first, last, name):
    data = bytearray(128)
    data[:16] = uuid.UUID(type_guid).bytes_le
    data[16:32] = unique_guid.bytes_le
    struct.pack_into('<QQQ', data, 32, first, last, 0)
    text = name.encode('utf-16le')
    assert len(text) <= 70
    data[56:56+len(text)] = text
    return data

new = bytearray(entries)
new[35*128:36*128] = entry('e3c9e316-0b5c-4db8-817d-f92df00215ae', msr_guid,
                                  113281280, 113285375, 'msr')
new[36*128:37*128] = entry('ebd0a0a2-b9e5-4433-87c0-68b6b72699c7', windows_guid,
                                  113285376, 128619263, 'Windows')
assert new[:35*128] == entries[:35*128] and new[37*128:] == entries[37*128:]
ranges = []
for i in range(64):
    e = new[i*128:(i+1)*128]
    if e[:16] != bytes(16):
        first, last = struct.unpack_from('<QQ', e, 32)
        assert 6 <= first <= last <= 128619514
        ranges.append((first, last))
ranges.sort()
assert all(left[1] < right[0] for left, right in zip(ranges, ranges[1:]))
assert len(ranges) == 37
a.output.mkdir(parents=True, exist_ok=False)
outputs = {}
for name, data in original.items():
    result = bytearray(data)
    if name.endswith('entries.bin'):
        result = new
    else:
        struct.pack_into('<I', result, 88, zlib.crc32(new))
        struct.pack_into('<I', result, 16, 0)
        struct.pack_into('<I', result, 16, zlib.crc32(result[:92]))
        header(result, new)
    target = a.output / name
    target.write_bytes(result)
    assert target.read_bytes() == result
    outputs[name] = dict(bytes=len(result), sha256=hashlib.sha256(result).hexdigest(),
                         start_lba=saved['gpt'][name]['start_lba'])
receipt = dict(operation='offline GPT metadata preparation only', phone_written=False,
    physical_disk_opened=False, sector_bytes=sector, disk_bytes=disk_bytes,
    original_p1_through_p35_byte_identical=True, original_disk_guid_preserved=True,
    primary_and_backup_crcs_verified=True, partition_count=37,
    msr=dict(number=36, guid=str(msr_guid), start_lba=113281280, end_lba=113285375, bytes=16777216),
    windows=dict(number=37, guid=str(windows_guid), start_lba=113285376, end_lba=128619263, bytes=62807605248),
    inputs=saved['gpt'], outputs=outputs, device_acceptance='not applied')
(a.output / 'plan.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps({k:receipt[k] for k in ('operation','phone_written','partition_count','msr','windows')}, indent=2))
