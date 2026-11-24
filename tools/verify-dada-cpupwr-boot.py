"""Check CPU discovery packaging and preservation of the accepted R44 resources."""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import struct
import uuid

from check_firmware import ACPI_FILE, DADA_BOOT, LZMA_GUID, firmware_files, sections


def main_volume(fd):
    start = fd.find(b'_FVH') - 40
    assert start >= 0, 'Missing compact firmware volume'
    for data in firmware_files(fd[start:]).values():
        for kind, section, header in sections(data):
            if kind != 2 or uuid.UUID(bytes_le=section[header:header + 16]) != LZMA_GUID:
                continue
            offset = struct.unpack_from('<H', section, header + 16)[0]
            for inner_kind, inner, inner_header in sections(lzma.decompress(section[offset:])):
                if inner_kind == 0x17:
                    return firmware_files(inner[inner_header:])
    raise ValueError('Missing main firmware volume')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--built-efi', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    checked = json.loads((args.candidate / 'verification.json').read_text())
    candidate_fd = (args.candidate / 'DADA_UEFI.fd').read_bytes()
    assert checked['fd_sha256'] == hashlib.sha256(candidate_fd).hexdigest()
    for key in ('dada_touch_resources_verified', 'dada_wlan_resources_verified',
                'dada_bluetooth_resources_verified', 'dada_buttons_patch_verified'):
        assert checked[key], 'Run the existing resource validator first'
    current = main_volume(candidate_fd)
    baseline = main_volume((args.baseline / 'DADA_UEFI.fd').read_bytes())
    assert current[ACPI_FILE] == baseline[ACPI_FILE], 'Accepted ACPI tables changed'
    assert (args.candidate / 'BootShim.bin').read_bytes() == (args.baseline / 'BootShim.bin').read_bytes()
    images = [section[header:] for kind, section, header in sections(current[DADA_BOOT]) if kind == 0x10]
    assert len(images) == 1 and images[0] == args.built_efi.read_bytes(), 'Packaged DadaBoot differs from build'
    assert b'CPU SMBIOS discovery=%r' in images[0], 'CPU discovery call missing'
    result = {
        'bootSha256': checked['boot_sha256'],
        'dadaBootSha256': hashlib.sha256(images[0]).hexdigest(),
        'builtEfiMatchesFinalPayload': True,
        'cpuDiscoveryCallPresent': True,
        'acceptedAcpiTablesUnchanged': True,
        'acceptedBootShimUnchanged': True,
        'runtimeFrequencyAndSmbiosHardwareVerified': False,
    }
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
