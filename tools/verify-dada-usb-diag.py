"""Check ARM64 PE metadata and hashes; never loads a driver or signs it."""
import argparse
import hashlib
import json
import pathlib
import struct

ROOT = pathlib.Path(__file__).resolve().parent.parent


def inspect(path, subsystem, driver=False, expected_imports=None):
    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b'MZ':
        raise ValueError(f'{path}: missing DOS header')
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if pe + 24 > len(data) or data[pe:pe + 4] != b'PE\0\0':
        raise ValueError(f'{path}: invalid PE header')
    machine, sections = struct.unpack_from('<HH', data, pe + 4)
    optional_size, characteristics = struct.unpack_from('<HH', data, pe + 20)
    optional = pe + 24
    if machine != 0xaa64 or optional_size < 152 or optional + optional_size + sections * 40 > len(data):
        raise ValueError(f'{path}: ARM64 header/section bounds failed')
    if struct.unpack_from('<H', data, optional)[0] != 0x20b:
        raise ValueError(f'{path}: PE32+ required')
    entry = struct.unpack_from('<I', data, optional + 16)[0]
    header_size = struct.unpack_from('<I', data, optional + 60)[0]
    checksum = struct.unpack_from('<I', data, optional + 64)[0]
    actual_subsystem, dll_flags = struct.unpack_from('<HH', data, optional + 68)
    if actual_subsystem != subsystem or not entry or not characteristics & 2:
        raise ValueError(f'{path}: wrong subsystem or empty entry point')
    table = []
    for index in range(sections):
        at = optional + optional_size + index * 40
        name = data[at:at + 8].split(b'\0')[0].decode('ascii')
        virtual_size, virtual, raw_size, raw = struct.unpack_from('<IIII', data, at + 8)
        if raw > len(data) or raw_size > len(data) - raw:
            raise ValueError(f'{path}: section {name} outside file')
        table.append((name, virtual, virtual_size, raw, raw_size))

    def offset(rva, size=1):
        if rva < header_size and rva + size <= min(header_size, len(data)):
            return rva
        for _, virtual, _, raw, raw_size in table:
            if virtual <= rva and rva - virtual + size <= raw_size:
                return raw + rva - virtual
        raise ValueError(f'{path}: unmapped RVA {rva:#x}')

    imports = []
    import_rva, import_size = struct.unpack_from('<II', data, optional + 112 + 8)
    if import_rva:
        for index in range(import_size // 20):
            at = offset(import_rva + index * 20, 20)
            descriptor = struct.unpack_from('<IIIII', data, at)
            if not any(descriptor):
                break
            start = offset(descriptor[3])
            stop = data.find(b'\0', start, min(start + 260, len(data)))
            if stop < 0:
                raise ValueError(f'{path}: unterminated import name')
            imports.append(data[start:stop].decode('ascii').lower())
    security_offset, security_size = struct.unpack_from('<II', data, optional + 112 + 4 * 8)
    if security_size and (security_offset > len(data) or security_size > len(data) - security_offset):
        raise ValueError(f'{path}: certificate directory outside file')
    total = 0
    for at in range(0, len(data), 2):
        if optional + 64 <= at < optional + 68:
            continue
        word = data[at] + ((data[at + 1] << 8) if at + 1 < len(data) else 0)
        total += word
        total = (total & 0xffff) + (total >> 16)
    total = (total & 0xffff) + (total >> 16)
    expected_checksum = total + len(data)
    if not (dll_flags & 0x40 and dll_flags & 0x100):
        raise ValueError(f'{path}: ASLR/NX flags missing')
    if driver:
        if not checksum or checksum != expected_checksum:
            raise ValueError(f'{path}: driver checksum mismatch {checksum:#x}/{expected_checksum:#x}')
        if not dll_flags & 0x80 or not dll_flags & 0x2000:
            raise ValueError(f'{path}: driver integrity/WDM flags missing')
        if not {'ntoskrnl.exe', 'wdfldr.sys'}.issubset(imports):
            raise ValueError(f'{path}: kernel/KMDF imports missing: {imports}')
    elif set(imports) != (expected_imports or {'kernel32.dll'}):
        raise ValueError(f'{path}: unexpected collector dependencies: {imports}')
    return {'path': path.name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'machine': 'ARM64', 'subsystem': actual_subsystem, 'entryRva': entry,
            'characteristics': characteristics, 'dllCharacteristics': dll_flags,
            'checksum': checksum, 'checksumCalculated': expected_checksum, 'imports': imports,
            'certificateTablePresent': bool(security_size), 'signatureTrustVerified': False,
            'sections': [item[0] for item in table]}


def main(directory):
    manifest = json.loads((directory / 'build.json').read_text(encoding='utf-8-sig'))
    files = [inspect(directory / 'dada_usb_diag.sys', 1, True),
             inspect(directory / 'dada_usb_diag.exe', 3)]
    expected = {item['path']: item['sha256'] for item in manifest['binaries']}
    for item in files:
        if expected.get(item['path']) != item['sha256']:
            raise ValueError('Build receipt hash changed: ' + item['path'])
    report = {'schemaVersion': 1, 'passed': True, 'files': files, 'hardwareAccessed': False,
              'driverLoadVerified': False, 'acpiIntegrated': False, 'windowsVerified': False}
    (directory / 'pe-verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=pathlib.Path, default=ROOT / 'artifacts/windows-usb-diag-arm64')
    main(parser.parse_args().directory)
