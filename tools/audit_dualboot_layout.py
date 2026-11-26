"""Read Android storage metadata and both GPT copies; never write a block device."""
import argparse
import hashlib
import json
import math
import shlex
import shutil
import struct
import subprocess
import uuid
import zlib
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--expected-capacity', type=int, default=None,
                    help='Optional exact /dev/block/sda capacity in bytes to assert (omit to allow 256GB/512GB/1TB 4Kn UFS)')
args = parser.parse_args()
adb = shutil.which('adb')
if not adb:
    raise SystemExit('ADB unavailable')
args.output.mkdir(parents=True, exist_ok=False)


def root(command):
    result = subprocess.run([adb, '-s', args.serial, 'exec-out', 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout


product = root('getprop ro.product.device').strip()
assert product == b'dada', 'Require the intended phone'
sector_size = int(root('cat /sys/class/block/sda/queue/logical_block_size'))
capacity = int(root('blockdev --getsize64 /dev/block/sda'))
assert sector_size == 4096 and capacity >= 64 * 1024**3 and capacity % sector_size == 0, 'Recheck 4Kn disk identity/capacity'
if args.expected_capacity is not None:
    assert capacity == args.expected_capacity, f'Disk capacity {capacity} != expected {args.expected_capacity}'
sector_count = capacity // sector_size


def read_sectors(start, count, name):
    assert 0 <= start < sector_count and 0 < count <= 1024 and start + count <= sector_count
    # exec-out may merge Android stderr into the binary stream; omit only dd's
    # textual record counts and still require the exact length and GPT CRCs.
    data = root(f'dd if=/dev/block/sda bs={sector_size} skip={start} count={count} 2>/dev/null')
    assert len(data) == count * sector_size, 'Short block-device metadata read'
    (args.output / name).write_bytes(data)
    return data


def gpt(lba, label):
    header = read_sectors(lba, 1, label + '-header.bin')
    assert header[:8] == b'EFI PART', 'GPT signature missing'
    revision, size, crc = struct.unpack_from('<III', header, 8)
    assert revision == 0x10000 and 92 <= size <= sector_size
    normalized = bytearray(header[:size])
    struct.pack_into('<I', normalized, 16, 0)
    assert zlib.crc32(normalized) == crc, 'GPT header CRC mismatch'
    current, backup, first, last = struct.unpack_from('<QQQQ', header, 24)
    disk_guid = str(uuid.UUID(bytes_le=header[56:72]))
    entry_lba, count, entry_size, entry_crc = struct.unpack_from('<QIII', header, 72)
    assert current == lba and first <= last < sector_count and entry_size >= 128
    array = read_sectors(entry_lba, math.ceil(count * entry_size / sector_size), label + '-entries.bin')
    array = array[:count * entry_size]
    assert zlib.crc32(array) == entry_crc, 'GPT entry CRC mismatch'
    partitions = []
    for index in range(count):
        entry = array[index * entry_size:(index + 1) * entry_size]
        if entry[:16] == bytes(16):
            continue
        start, end, flags = struct.unpack_from('<QQQ', entry, 32)
        assert first <= start <= end <= last, 'GPT partition outside usable range'
        name = entry[56:128].decode('utf-16le').split('\0')[0]
        partitions.append(dict(number=index + 1, name=name,
                               type_guid=str(uuid.UUID(bytes_le=entry[:16])),
                               unique_guid=str(uuid.UUID(bytes_le=entry[16:32])),
                               start_lba=start, end_lba=end, bytes=(end - start + 1) * sector_size,
                               attributes=flags, device=f'/dev/block/sda{index + 1}'))
    ordered = sorted(partitions, key=lambda part: part['start_lba'])
    assert all(a['end_lba'] < b['start_lba'] for a, b in zip(ordered, ordered[1:])), 'GPT overlaps'
    return dict(current=current, backup=backup, first_usable=first, last_usable=last,
                disk_guid=disk_guid, entries_sha256=hashlib.sha256(array).hexdigest(), partitions=partitions)


primary = gpt(1, 'primary-gpt')
backup = gpt(sector_count - 1, 'backup-gpt')
assert primary['backup'] == backup['current'] and backup['backup'] == primary['current']
assert primary['entries_sha256'] == backup['entries_sha256'], 'GPT copies disagree'
assert primary['partitions'] == backup['partitions']
queries = {
    'data-mount.txt': 'awk \'$2 == "/data" {print}\' /proc/mounts',
    'data-space.txt': 'df -k /data; stat -f /data',
    'crypto-state.txt': 'getprop ro.crypto.state; getprop ro.crypto.type',
    'userdata-size.txt': 'blockdev --getsize64 /dev/block/by-name/userdata',
    'data-device-name.txt': 'for p in /sys/block/dm-*/dm/name; do echo "$p"; cat "$p"; done',
    'resize-tools.txt': 'command -v resize.f2fs; command -v fsck.f2fs; command -v sgdisk; command -v parted',
    'host-partitions.txt': 'cat /proc/partitions',
}
reads = {}
for filename, query in queries.items():
    data = root(query)
    (args.output / filename).write_bytes(data)
    reads[filename] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), command=query)
gaps = []
cursor = primary['first_usable']
for part in sorted(primary['partitions'], key=lambda part: part['start_lba']):
    if cursor < part['start_lba']:
        gaps.append(dict(start_lba=cursor, end_lba=part['start_lba'] - 1,
                         bytes=(part['start_lba'] - cursor) * sector_size))
    cursor = part['end_lba'] + 1
if cursor <= primary['last_usable']:
    gaps.append(dict(start_lba=cursor, end_lba=primary['last_usable'],
                     bytes=(primary['last_usable'] - cursor + 1) * sector_size))
result = dict(operation='read-only Android/GPT metadata audit', sector_bytes=sector_size,
              disk_bytes=capacity, matches_reference_512gb=(capacity == 526825553920),
              gpt_copies_verified=True, gpt=primary, unallocated=gaps, reads=reads)
(args.output / 'layout.json').write_text(json.dumps(result, indent=2) + '\n')

esp_candidates = [p for p in primary['partitions']
                  if p['name'].lower() == 'esp' or p['type_guid'] == 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b']
win_candidates = [p for p in primary['partitions']
                  if p['name'].lower() in ('windows', 'win', 'win11', 'woa')]
if esp_candidates and win_candidates:
    def to_layout_part(part, fs_name=None):
        entry = {
            'number': part['number'], 'name': part['name'],
            'typeGuid': part['type_guid'], 'uniqueGuid': part['unique_guid'],
            'startLba': part['start_lba'], 'endLba': part['end_lba'],
            'bytes': part['bytes'], 'attributes': part['attributes'],
            'device': part['device'],
        }
        if fs_name:
            entry['filesystem'] = fs_name
        return entry

    template = {
        'schemaVersion': 1,
        'device': 'dada',
        'mode': 'reuse-existing-partition',
        'disk': {
            'device': '/dev/block/sda',
            'sectorBytes': sector_size,
            'bytes': capacity,
            'uniqueGuid': primary['disk_guid'],
        },
        'esp': to_layout_part(esp_candidates[0], 'vfat'),
        'windows': to_layout_part(win_candidates[0], 'ntfs'),
        'preserve': [],
    }
    (args.output / 'storage-layout.template.json').write_text(json.dumps(template, indent=2) + '\n')

print(json.dumps(dict(operation=result['operation'], gpt_copies_verified=True,
                     disk_bytes=capacity, disk_guid=primary['disk_guid'],
                     partition_count=len(primary['partitions']), unallocated_bytes=sum(g['bytes'] for g in gaps),
                     userdata=[p for p in primary['partitions'] if p['name'] == 'userdata'],
                     esp=esp_candidates, windows=win_candidates,
                     template_written=bool(esp_candidates and win_candidates)), indent=2))
