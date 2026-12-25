"""Validate the R44 payload and ACPI resource contracts without changing older validators."""
import argparse
import json
import lzma
from pathlib import Path
import struct
import uuid

from check_firmware import ACPI_FILE, LZMA_GUID, firmware_files, sections, validate


def dsdt_from_fd(fd):
    start = fd.find(b'_FVH') - 40
    assert start >= 0, 'Missing compact firmware volume'
    for data in firmware_files(fd[start:]).values():
        for kind, section, header in sections(data):
            if kind != 2 or uuid.UUID(bytes_le=section[header:header + 16]) != LZMA_GUID:
                continue
            offset = struct.unpack_from('<H', section, header + 16)[0]
            for inner_kind, inner, inner_header in sections(lzma.decompress(section[offset:])):
                if inner_kind != 0x17:
                    continue
                files = firmware_files(inner[inner_header:])
                for acpi_kind, table, table_header in sections(files[ACPI_FILE]):
                    if acpi_kind == 0x19 and table[table_header:table_header + 4] == b'DSDT':
                        return table[table_header:]
    raise ValueError('Missing DSDT')


def memory(base, size, readonly=False):
    return b'\x86\x09\x00' + bytes([0 if readonly else 1]) + struct.pack('<II', base, size)


def interrupt(gsi):
    return b'\x89\x06\x00\x01\x01' + struct.pack('<I', gsi)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--display-adapter', action='store_true',
                      help='Validate the legacy additive R49 display device (GFX0 / DADG8750) and DSDT revision 8')
    mode.add_argument('--unified-gpu', action='store_true',
                      help='Validate the unified GPU/Display+CDSP devices (R62 rev 13 GPU0 / QCOM0F36+DADG0830 or R60 rev 12 DADG0830 + DSPC / DADN8750)')
    parser.add_argument('--amu-version', default='26100.9457',
                        choices=('26100.9457', '26100.9457/26100.9974',
                                 '26100.9444/26100.9457/26100.9974', 'signature-auto'))
    args = parser.parse_args()
    candidate = args.candidate
    result = validate(candidate / 'boot.img', candidate / 'DADA_UEFI.fd', candidate / 'BootShim.bin',
                      args.dtb, check_buttons=True, check_kernel_eem=True, check_amu_compat=True,
                      amu_label='R23', amu_version=args.amu_version, check_ufs=True,
                      ufs_mmio_size=0x1c000, check_usb_host=True)
    table = dsdt_from_fd((candidate / 'DADA_UEFI.fd').read_bytes())
    rev = struct.unpack_from('<I', table, 24)[0]
    assert sum(table) % 256 == 0
    if args.unified_gpu:
        assert rev in (12, 13), f'Unexpected unified GPU DSDT revision: {rev}'
    else:
        assert rev == (8 if args.display_adapter else 7), f'Unexpected DSDT revision: {rev}'
    if args.display_adapter:
        assert table.count(b'GFX0') == 1 and table.count(b'DADG8750\0') == 1
        display = [(0xfc800000, 0x2000000, False), (0xaf08000, 0x2000, False),
                   (0xae00000, 0x1000, True), (0xae01000, 0x90000, True),
                   (0xae94000, 0x1000, False), (0xf156000, 0x1000, True)]
        assert b''.join(memory(*entry) for entry in display) in table, 'Display resource contract differs'
        result['dada_display_resources_verified'] = True
    elif args.unified_gpu:
        assert table.count(b'GPU0') == 1 and table.count(b'DADG0830\0') == 1
        if rev >= 13:
            assert table.count(b'QCOM0F36\0') == 1
        assert table.count(b'GFX0') == 0 and table.count(b'DADG8750\0') == 0
        assert table.count(b'DSPC') == 1 and table.count(b'DADN8750\0') == 1
        unified_gpu = [(0xfc800000, 0x2000000, False), (0x3d00000, 0xe0000, False),
                       (0xaf08000, 0x2000, False), (0xae00000, 0x1000, True),
                       (0xae01000, 0x90000, False), (0xae94000, 0x1000, False),
                       (0xf156000, 0x1000, True)]
        unified_irqs = (332, 336, 337, 706, 710, 711)
        assert (b''.join(memory(*entry) for entry in unified_gpu) +
                b''.join(interrupt(gsi) for gsi in unified_irqs)) in table, 'Unified GPU resource contract differs'
        cdsp = [(0x81d00000, 0x200000, False), (0x1f43000, 0x1000, False), (0x406000, 0x1000, False)]
        assert b''.join(memory(*entry) for entry in cdsp) in table, 'CDSP resource contract differs'
        result['dada_unified_gpu_resources_verified'] = True
        result['dada_unified_gpu_hid'] = 'ACPI\\QCOM0F36' if rev >= 13 else 'ACPI\\DADG0830'
        result['dada_cdsp_resources_verified'] = True
    for node, hardware_id in ((b'TCH0', b'DAD3910'), (b'WLN0', b'DADW7861'), (b'BT00', b'DADB7861')):
        assert table.count(node) == 1 and table.count(hardware_id + b'\0') == 1
    touch = [(0xa88000, 0x4000, False), (0xa14000, 0x10000, False),
             (0xf128000, 0x4000, False), (0x100000, 0x60000, False),
             (0x16520000, 0x10000, False), (0x81c60000, 0x20000, True),
             (0x15000000, 0x1000, False), (0xf1a1000, 0x2000, False),
             (0x15001000, 0xff000, True)]
    assert b''.join(memory(*entry) for entry in touch) in table, 'Touch contract differs'
    wlan = [(0x40400000, 0x200000), (0x40100000, 0x1000),
            (0x40000000, 0x1000), (0x1c00000, 0x3000)]
    assert b''.join(memory(*entry) for entry in wlan) + interrupt(173) in table, 'WLAN contract differs'
    assert memory(0x898000, 0x4000) + interrupt(493) in table, 'Bluetooth contract differs'
    for entry in (touch[6], touch[8]):
        assert table.count(memory(*entry)) == 1, 'Shared SMMU must retain one owner'
    result.update(dada_touch_resources_verified=True, dada_wlan_resources_verified=True,
                  dada_bluetooth_resources_verified=True)
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
    print(text)


if __name__ == '__main__':
    main()
