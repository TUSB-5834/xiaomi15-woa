"""Verify non-fatal ADSP PAS boot support in DadaBoot against the accepted R49 firmware."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import uuid
from check_firmware import ACPI_FILE, DADA_BOOT, sections

ROOT = Path(__file__).resolve().parent.parent
SMBIOS_TABLE_DXE = uuid.UUID('50a15b6f-e3a9-4192-9640-369cb367c4de')


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    cpu = load_module('cpu_verify', ROOT / 'tools/verify-dada-cpupwr-boot.py')
    bt = load_module('bt_verify', ROOT / 'tools/verify-dada-bluetooth-boot.py')

    # Run full R49 resource contract validator (buttons, USB, UFS, Touch, WLAN, BT, Display, AMU signature-auto).
    bt_out = args.candidate / 'resource-verification.json'
    import subprocess
    import sys
    subprocess.run([
        sys.executable, str(ROOT / 'tools/verify-dada-bluetooth-boot.py'),
        '--candidate', str(args.candidate),
        '--dtb', str(args.dtb),
        '--display-adapter',
        '--amu-version', 'signature-auto',
        '--output', str(bt_out),
    ], check=True)
    checked = json.loads(bt_out.read_text())

    current = cpu.main_volume((args.candidate / 'DADA_UEFI.fd').read_bytes())
    old = cpu.main_volume((args.baseline / 'DADA_UEFI.fd').read_bytes())
    changed = {key for key in old.keys() | current.keys() if old.get(key) != current.get(key)}
    if not (DADA_BOOT in changed and changed <= {DADA_BOOT, SMBIOS_TABLE_DXE}):
        raise ValueError('Only DadaBoot (and build-date SmBiosTableDxe) may change relative to R49; changed: ' + str(changed))
    if current[ACPI_FILE] != old[ACPI_FILE]:
        raise ValueError('Accepted R49 ACPI tables changed')
    if (args.candidate / 'BootShim.bin').read_bytes() != (args.baseline / 'BootShim.bin').read_bytes():
        raise ValueError('Accepted BootShim changed')

    images = [section[header:] for kind, section, header in sections(current[DADA_BOOT]) if kind == 0x10]
    if len(images) != 1:
        raise ValueError('Expected single DadaBoot PE section')
    executable = images[0]
    for marker in (
        b'ADSP PAS initialize=%r',
        b'{class: image, res: load_state, name: adsp, val: on}',
        b'lcx.lvl\0',
        b'lmx.lvl\0',
        b'LP0\0',
        b'CE0\0',
        b'SN3\0',
    ):
        if marker not in executable:
            raise ValueError('Missing ADSP PAS marker in DadaBoot: ' + repr(marker))
    for wide_marker in ('\\EFI\\DADA\\ADSP', '\\ProgramData\\Dada\\Sensors\\adsp', 'adsp_dtb', 'adsp'):
        if wide_marker.encode('utf-16le') not in executable:
            raise ValueError('Missing UTF-16 marker in DadaBoot: ' + wide_marker)
    if b'gen80000_zap' in executable:
        raise ValueError('Unexpected GPU ZAP loader in DadaBoot')

    receipt = {
        'bootSha256': checked['boot_sha256'],
        'fdSha256': checked['fd_sha256'],
        'dadaBootSha256': hashlib.sha256(executable).hexdigest(),
        'onlyDadaBootModuleChangedFromR49': True,
        'acceptedR49AcpiTablesUnchanged': True,
        'acceptedBootShimUnchanged': True,
        'allR49ResourceContractsVerified': True,
        'nonFatalAdspPasBootEnabled': True,
        'hardwareAdspPasVerified': False,
    }
    args.output.write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
