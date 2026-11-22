"""Prepare a UUID-qualified WinPE BCD and ESP files; no device or host boot writes."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import uuid

import hivex

ROOT = Path(__file__).resolve().parent.parent
BOOTMGR = '{9dea862c-5cdd-4e70-acc1-f32b344d4795}'
LOADER = '{7619dcc9-fafe-11d9-b411-000476eba25f}'
RAMDISK = '{7619dcc8-fafe-11d9-b411-000476eba25f}'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def qualified_partition(disk_guid, partition_guid):
    # Native Windows GPT-qualified descriptor: 16-byte options GUID plus a
    # 72-byte device descriptor (type 6). Native GPT fixtures leave the two
    # reserved 8/16-byte regions zero; they are not PARTITION_STYLE values.
    data = bytearray(88)
    struct.pack_into('<IIII', data, 16, 6, 0, 72, 0)
    data[32:48] = uuid.UUID(partition_guid).bytes_le
    data[56:72] = uuid.UUID(disk_guid).bytes_le
    return bytes(data)


def ramdisk_device(template, parent, path, options_guid=RAMDISK):
    if len(template) < 140 or len(parent) != 88 or \
            struct.unpack_from('<I', template, 32)[0] != 3 or \
            struct.unpack_from('<I', template, 64)[0] != 5:
        raise ValueError('Unexpected native WinPE RAM disk descriptor')
    prefix = bytearray(template[:68])
    prefix[:16] = uuid.UUID(options_guid.strip('{}')).bytes_le
    data = prefix + parent[16:] + (path + '\0').encode('utf-16le')
    struct.pack_into('<I', data, 24, len(data) - 16)
    struct.pack_into('<I', data, 60, len(data) - 56)
    return bytes(data)


def decode_partition(data):
    if len(data) != 88 or data[:16] != bytes(16) or \
            struct.unpack_from('<IIII', data, 16) != (6, 0, 72, 0) or \
            data[48:56] != bytes(8) or data[72:] != bytes(16):
        raise ValueError('Invalid UUID-qualified GPT device')
    return {'partitionGuid': str(uuid.UUID(bytes_le=data[32:48])),
            'diskGuid': str(uuid.UUID(bytes_le=data[56:72]))}


def snapshot(hive):
    result = {}
    objects = hive.node_get_child(hive.root(), 'Objects')
    for obj in hive.node_children(objects):
        elements = hive.node_get_child(obj, 'Elements')
        for element in hive.node_children(elements) if elements else []:
            result[hive.node_name(obj), hive.node_name(element)] = hive.value_value(
                hive.node_get_value(element, 'Element'))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--media', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--native-fixtures', type=Path, required=True)
    args = parser.parse_args()
    media, output = args.media.resolve(strict=True), args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    layout = json.loads((ROOT / 'storage.layout.json').read_text())
    disk = layout['disk']['uniqueGuid']
    esp, windows = layout['esp'], layout['windows']
    if esp['device'] != '/dev/block/sda35' or windows['device'] != '/dev/block/sda36' or \
            not windows['windowsImageInstalled'] or windows['imageKind'] != 'WindowsPE':
        raise ValueError('Require the installed WinPE and its separate ESP')
    baseline = media / 'EFI/Microsoft/Boot/BCD'
    hive = hivex.Hivex(str(baseline), write=True)
    before = snapshot(hive)
    template = before[LOADER, '11000001'][1]
    if before[LOADER, '21000001'][1] != template:
        raise ValueError('Baseline loader device and osdevice differ')
    fixtures = json.loads(args.native_fixtures.read_text())
    # Confirm both constructors reproduce real Windows-produced descriptors.
    qualified_checks, ramdisk_checks, other_variants = 0, 0, 0
    for item in fixtures:
        data = bytes.fromhex(item['hex'])
        if len(data) == 88 and struct.unpack_from('<I', data, 16)[0] == 6:
            decoded = decode_partition(data)
            if qualified_partition(decoded['diskGuid'], decoded['partitionGuid']) != data:
                raise ValueError('Native GPT descriptor round trip differs')
            qualified_checks += 1
        elif len(data) >= 140 and struct.unpack_from('<I', data, 32)[0] == 3 and \
                struct.unpack_from('<I', data, 68)[0] == 6:
            if data[16:24] != template[16:24] or data[28:60] != template[28:60] or \
                    data[64:68] != template[64:68]:
                # Other native stores may encode extra RAM disk flags. Only
                # use fixtures of the same format as the official PE source.
                other_variants += 1
                continue
            parent = bytes(16) + data[68:140]
            decode_partition(parent)
            options = '{' + str(uuid.UUID(bytes_le=data[:16])) + '}'
            path = data[140:].decode('utf-16le').rstrip('\0')
            if ramdisk_device(template, parent, path, options) != data:
                raise ValueError('Native RAM disk descriptor round trip differs')
            ramdisk_checks += 1
    if not qualified_checks or not ramdisk_checks:
        raise ValueError('Missing native GPT and RAM disk reference descriptors')
    esp_device = qualified_partition(disk, esp['uniqueGuid'])
    windows_device = qualified_partition(disk, windows['uniqueGuid'])
    loader_device = ramdisk_device(template, windows_device, '\\sources\\boot.wim')
    objects = hive.node_get_child(hive.root(), 'Objects')
    changes = {}
    def set_element(guid, element, kind, value):
        obj = hive.node_get_child(objects, guid)
        if not obj:
            raise ValueError('BCD object missing: ' + guid)
        parent = hive.node_get_child(obj, 'Elements')
        node = hive.node_get_child(parent, element) or hive.node_add_child(parent, element)
        hive.node_set_value(node, {'key': 'Element', 't': kind, 'value': value})
        changes[guid, element] = (kind, value)
    def text(guid, element, value):
        set_element(guid, element, 1, (value + '\0').encode('utf-16le'))
    set_element(BOOTMGR, '11000001', 3, esp_device)
    text(BOOTMGR, '12000002', '\\EFI\\Microsoft\\Boot\\bootmgfw.efi')
    text(BOOTMGR, '23000003', LOADER)
    set_element(BOOTMGR, '24000001', 7, (LOADER + '\0\0').encode('utf-16le'))
    set_element(BOOTMGR, '25000004', 3, struct.pack('<Q', 5))
    set_element(RAMDISK, '31000003', 3, esp_device)
    text(RAMDISK, '32000004', '\\Boot\\boot.sdi')
    set_element(LOADER, '11000001', 3, loader_device)
    set_element(LOADER, '21000001', 3, loader_device)
    text(LOADER, '12000004', 'Xiaomi 15 ARM64 WinPE')
    text(LOADER, '12000002', '\\Windows\\System32\\Boot\\winload.efi')
    text(LOADER, '22000002', '\\Windows')
    set_element(LOADER, '26000022', 3, b'\1')  # WinPE mode.
    payload = output / 'payload'
    shutil.copytree(media / 'EFI/Microsoft/Boot', payload / 'EFI/Microsoft/Boot')
    shutil.copytree(media / 'Boot', payload / 'Boot')
    destination = payload / 'EFI/Microsoft/Boot/BCD'
    destination.unlink()
    hive.commit(str(destination))
    after = snapshot(hivex.Hivex(str(destination)))
    if set(after) != set(before) | set(changes) or \
            any(after[key] != value for key, value in before.items() if key not in changes) or \
            any(after[key] != value for key, value in changes.items()):
        raise ValueError('Unexpected BCD element modification')
    if decode_partition(after[RAMDISK, '31000003'][1])['partitionGuid'] != esp['uniqueGuid']:
        raise ValueError('SDI must use ESP')
    parent = bytes(16) + after[LOADER, '11000001'][1][68:140]
    if decode_partition(parent)['partitionGuid'] != windows['uniqueGuid'] or \
            after[LOADER, '11000001'][1][140:].decode('utf-16le') != '\\sources\\boot.wim\0':
        raise ValueError('WIM must use the Windows partition')
    for path in ('EFI/Microsoft/Boot/bootmgfw.efi',):
        data = (payload / path).read_bytes()
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        if data[pe:pe+4] != b'PE\0\0' or struct.unpack_from('<H', data, pe+4)[0] != 0xaa64:
            raise ValueError('Boot Manager must be ARM64')
    files = {str(p.relative_to(payload)): {'bytes': p.stat().st_size, 'sha256': sha(p)}
             for p in payload.rglob('*') if p.is_file()}
    receipt = {
        'operation': 'offline WinPE ESP and UUID-qualified BCD preparation',
        'sourceBcdSha256': sha(baseline), 'candidateBcdSha256': sha(destination),
        'esp': esp, 'windows': windows, 'diskGuid': disk,
        'wimPath': '\\sources\\boot.wim', 'wimPartitionGuid': windows['uniqueGuid'],
        'sdiPath': '\\Boot\\boot.sdi', 'sdiPartitionGuid': esp['uniqueGuid'],
        'nativeQualifiedFixturesPassed': qualified_checks,
        'nativeRamdiskFixturesPassed': ramdisk_checks,
        'otherNativeDeviceVariantsSkipped': other_variants,
        'unchangedBcdElementsVerified': True,
        'changedElements': [{'object': k[0], 'element': k[1]} for k in changes],
        'files': files, 'hostBootStoreTouched': False, 'deviceWritten': False,
        'originalEfiBootFallbackIncluded': False, 'hardwareBootVerified': False,
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({k: receipt[k] for k in ('candidateBcdSha256',
                     'nativeQualifiedFixturesPassed', 'nativeRamdiskFixturesPassed',
                     'wimPartitionGuid', 'sdiPartitionGuid')}, indent=2))


if __name__ == '__main__':
    main()
