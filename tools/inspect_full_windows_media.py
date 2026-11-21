"""Read WIM metadata and extract only boot-critical binaries from the mounted ISO."""
import argparse
import hashlib
import json
import os
import struct
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--iso-root', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
workspace = Path(__file__).resolve().parent.parent
output = args.output if args.output.is_absolute() else workspace / args.output
assert not output.exists(), 'Preserve prior inventory'
output.mkdir(parents=True)
tool = workspace / 'environment/tools/usr/bin/wimlib-imagex'
env = dict(os.environ, LD_LIBRARY_PATH=str(workspace / 'environment/tools/usr/lib/x86_64-linux-gnu'))
commands = []


def run(*argv):
    result = subprocess.run([str(tool), *map(str, argv)], capture_output=True, env=env)
    commands.append(dict(argv=list(map(str, argv)), returncode=result.returncode,
                         stderr=result.stderr.decode(errors='replace')))
    (output / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    assert result.returncode == 0, result.stderr.decode(errors='replace')
    return result.stdout


images = {}
for name in ('install.wim', 'boot.wim'):
    wim = args.iso_root / 'sources' / name
    text = run('info', wim)
    (output / (name + '-info.txt')).write_bytes(text)
    xml_file = output / (name + '.xml')
    run('info', wim, '--extract-xml', xml_file)
    xml = xml_file.read_bytes()
    root = ET.fromstring(xml)
    images[name] = [dict(index=entry.attrib['INDEX'], name=entry.findtext('NAME'),
                         arch=entry.findtext('WINDOWS/ARCH'), edition=entry.findtext('WINDOWS/EDITIONID'),
                         language=entry.findtext('WINDOWS/LANGUAGES/DEFAULT'),
                         build=entry.findtext('WINDOWS/VERSION/BUILD'),
                         revision=entry.findtext('WINDOWS/VERSION/SPBUILD'))
                    for entry in root.findall('IMAGE')]
assert any(i['index'] == '3' and i['edition'] == 'Professional' and i['arch'] == '12'
           for i in images['install.wim']), 'Require the selected ARM64 Professional index'
binaries = {}
old = (workspace / 'artifacts/amu-compat-26100/ntoskrnl.exe').read_bytes()
# Exact old function bytes, for a bounded compatibility comparison only.
signature = struct.pack('<19I', 0x52800000,0xD5380408,0xD36CB508,0x340000C8,0xD53BD2A8,
                        0x12000D08,0x71003D1F,0x52802008,0x1A9F0100,0xD5380508,
                        0x53082D08,0x7100051F,0x7A4F2904,0x540000A0,0xD53B9C08,
                        0x530B3D08,0x34000048,0x32000000,0xD65F03C0)
paths = ('/Windows/System32/ntoskrnl.exe', '/Windows/System32/drivers/storufs.sys',
         '/Windows/System32/Boot/winload.efi', '/Windows/Boot/EFI/bootmgfw.efi')
for wim_name, index, label in (('install.wim', '3', 'professional'), ('boot.wim', '1', 'setup-pe')):
    destination = output / label
    destination.mkdir()
    run('extract', args.iso_root / 'sources' / wim_name, index, *paths,
        '--dest-dir=' + str(destination), '--no-acls')
    for file in destination.iterdir():
        data = file.read_bytes()
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        assert data[:2] == b'MZ' and data[pe:pe + 4] == b'PE\0\0'
        assert struct.unpack_from('<H', data, pe + 4)[0] == 0xaa64
        fixed_info = []
        cursor = 0
        while (cursor := data.find(b'\xbd\x04\xef\xfe', cursor)) >= 0:
            if cursor + 52 <= len(data) and struct.unpack_from('<I', data, cursor + 4)[0] == 0x10000:
                ms, ls = struct.unpack_from('<II', data, cursor + 8)
                fixed_info.append(dict(offset=cursor, version=f'{ms >> 16}.{ms & 65535}.{ls >> 16}.{ls & 65535}'))
            cursor += 4
        entry = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), machine='ARM64',
                     timestamp=struct.unpack_from('<I', data, pe + 8)[0], fixed_file_info=fixed_info)
        if file.name == 'ntoskrnl.exe':
            hits = []; cursor = 0
            while (cursor := data.find(signature, cursor)) >= 0:
                hits.append(cursor); cursor += len(signature)
            entry.update(same_as_26100_kernel=data == old, old_19_instruction_signature_raw_offsets=hits,
                         old_fixed_header_equal=data[:4096] == old[:4096],
                         compatibility='unverified; R18 requires the fixed 26100.1 PE header and mapped RVA')
        binaries[label + '/' + file.name] = entry
receipt = dict(operation='read-only selected ARM64 media metadata and binary extraction',
               source='user ISO; verified SHA256 cd573df724862300895d0f5d0836e663756d22cc4e964c752efdc05b4fc09e8b',
               selected_edition='Professional index 3', images=images, binaries=binaries,
               device_boot_result='not-tested', modifications='none')
(output / 'inventory.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
