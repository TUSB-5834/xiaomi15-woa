"""Package private Bluetooth inputs read from this dada handset; never synthesize an address."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil


def validate_nvm(data):
    if len(data) < 4 or data[0] != 2 or int.from_bytes(data[1:4], 'little') != len(data) - 4:
        raise ValueError('Invalid NVM container')
    tags = {}
    at = 4
    while at < len(data):
        if len(data) - at < 12:
            raise ValueError('Truncated NVM header')
        tag = int.from_bytes(data[at:at + 2], 'little')
        size = int.from_bytes(data[at + 2:at + 4], 'little')
        at += 12
        if size > len(data) - at:
            raise ValueError('NVM tag exceeds the file')
        if tag in (2, 17) and tag in tags:
            raise ValueError('Duplicate address or baud tag')
        tags[tag] = size
        at += size
    if tags.get(17, 0) < 2:
        raise ValueError('Missing baud configuration')
    return tags


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    inventory = args.inventory.resolve(strict=True)
    source = json.loads((inventory / 'inventory.json').read_text())
    if source['product'] != 'dada':
        raise ValueError('Firmware inventory is not from dada')
    address = (inventory / 'bluetooth-settings.private.txt').read_text().strip()
    config = (inventory / 'bluetooth-config.private.txt').read_text()
    adapter = re.search(r'^\[Adapter\]\s*\n(.*?)(?=\n\[|\Z)', config, re.S | re.M)
    match = re.search(r'^Address\s*=\s*(\S+)', adapter[1], re.M) if adapter else None
    if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', address) or not match or match[1].lower() != address.lower():
        raise ValueError('Android secure and adapter addresses must agree')
    raw = bytes.fromhex(address.replace(':', ''))
    if raw[0] & 1 or raw in (b'\0' * 6, b'\xff' * 6, bytes.fromhex('020000000000')):
        raise ValueError('Invalid or placeholder Bluetooth address')
    required = {'brhperifw20.mbn', 'brhperinv20.bin', 'tmel_peach_20.elf', 'brhbtfw20.mbn', 'brhbtnv20.bin'}
    candidates = {}
    for rel, info in source['files'].items():
        name = Path(info['androidPath']).name
        if name in required or re.fullmatch(r'brhbtnv20\.b[0-9a-f]{2}', name):
            path = (inventory / rel).resolve(strict=True)
            path.relative_to(inventory)
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != info['sha256'] or len(data) != info['bytes']:
                raise ValueError('Inventory file hash differs: ' + name)
            if name.endswith(('.elf', '.mbn')):
                if len(data) < 52 or data[:7] != b'\x7fELF\x01\x01\x01' or data[18:20] != b'\xf3\0':
                    raise ValueError('Expected RISC-V ELF32 image: ' + name)
            else:
                tags = validate_nvm(data)
                if name.startswith('brhbtnv') and tags.get(2) != 6:
                    raise ValueError('Missing Bluetooth address tag: ' + name)
            if name in candidates:
                raise ValueError('Duplicate firmware filename: ' + name)
            candidates[name] = path
    if required - candidates.keys():
        raise ValueError('Missing files: ' + ', '.join(sorted(required - candidates.keys())))
    output = args.output.resolve()
    output.relative_to(Path(__file__).resolve().parent.parent / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    output.chmod(0o700)
    for name, path in candidates.items():
        shutil.copyfile(path, output / name)
    (output / 'address.bin').write_bytes(raw[::-1])  # HCI stores BD_ADDR least significant byte first.
    (output / 'address.bin').chmod(0o600)
    manifest = {'sourceInventory': str(inventory), 'androidAddressSourcesAgree': True,
                'addressByteOrder': 'HCI little endian', 'addressSynthesized': False,
                'destination': 'C:\\Windows\\System32\\drivers\\dada-bt',
                'files': {p.name: {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                          for p in sorted(output.iterdir()) if p.is_file()}}
    (output / 'manifest.private.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'output': str(output), 'fileCount': len(manifest['files']),
                      'androidAddressSourcesAgree': True}, indent=2))


if __name__ == '__main__':
    main()
