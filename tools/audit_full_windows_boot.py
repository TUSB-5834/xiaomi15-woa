"""Audit extracted full-system boot hives and kernel; never change them."""
import argparse
import hashlib
import json
import struct
from pathlib import Path
import hivex

p = argparse.ArgumentParser()
p.add_argument('extraction', type=Path)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
assert not a.output.exists(), 'Preserve earlier audit'
manifest = json.loads((a.extraction / 'extraction.json').read_text())
for name, spec in manifest['files'].items():
    data = (a.extraction / name).read_bytes()
    assert len(data) == spec['bytes'] and hashlib.sha256(data).hexdigest() == spec['sha256']


def value(hive, node, name):
    handle = next((entry for entry in hive.node_values(node)
                   if hive.value_key(entry).casefold() == name.casefold()), None)
    if not handle:
        return None
    kind, data = hive.value_value(handle)
    if kind == 4:
        return struct.unpack('<I', data)[0]
    if kind in (1, 2, 7):
        return data.decode('utf-16le').rstrip('\0')
    return dict(type=kind, bytes=len(data), hex=data.hex())


bcd = hivex.Hivex(str(a.extraction / 'BCD-Template'))
objects = []
for obj in bcd.node_children(bcd.node_get_child(bcd.root(), 'Objects')):
    elements = bcd.node_get_child(obj, 'Elements')
    description = bcd.node_get_child(obj, 'Description')
    objects.append(dict(guid=bcd.node_name(obj), type=value(bcd, description, 'Type'),
        elements={bcd.node_name(el): value(bcd, el, 'Element') for el in bcd.node_children(elements)}))
system = hivex.Hivex(str(a.extraction / 'SYSTEM.private'))
select = system.node_get_child(system.root(), 'Select')
default = value(system, select, 'Default')
control = system.node_get_child(system.root(), f'ControlSet{default:03}')
services = system.node_get_child(control, 'Services')
drivers = {}
for name in ('storufs', 'USBXHCI', 'USBHUB3', 'HidUsb', 'kbdhid', 'kbdclass'):
    node = system.node_get_child(services, name)
    drivers[name] = None if not node else {key: value(system, node, key)
                                         for key in ('Start', 'Type', 'Group', 'ImagePath', 'ErrorControl')}
assert drivers['storufs'] and drivers['storufs']['Start'] == 0, 'Require boot-start UFS service'
result = dict(operation='read-only extracted boot-template and SYSTEM hive audit',
    template_sha256=manifest['files']['BCD-Template']['sha256'], bcd_objects=objects,
    system_default_control_set=default, drivers=drivers,
    kernel_sha256=manifest['files']['ntoskrnl.exe']['sha256'],
    ntfs_image_modified=False, phone_operations=False, full_windows_boot_result='not-tested')
a.output.parent.mkdir(parents=True, exist_ok=True)
a.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2), flush=True)
