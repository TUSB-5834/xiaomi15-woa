"""Verify an additive display ACPI change against the accepted R48 firmware."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
from check_firmware import ACPI_FILE, sections

ROOT = Path(__file__).resolve().parent.parent


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def strip_device(text, name):
    start = re.search(rf'Device\s*\({re.escape(name)}\)\s*\{{', text)
    if not start:
        raise ValueError(f'Missing ACPI device {name}')
    index, depth = start.end(), 1
    while depth and index < len(text):
        depth += (text[index] == '{') - (text[index] == '}')
        index += 1
    if depth:
        raise ValueError(f'Unbalanced ACPI scope for {name}')
    return text[:start.start()] + text[index:]


def normalized(text, remove_devices=()):
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)
    text = re.sub(r'DefinitionBlock\s*\([^)]*\)', '', text)
    for name in remove_devices:
        text = strip_device(text, name)
    return re.sub(r'\s+', '', text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--unified-gpu', action='store_true',
                        help='Compare an R60 unified GPU/Display+CDSP candidate (GPU0 + DSPC) against baseline')
    args = parser.parse_args()
    cpu = module('cpu_verify', ROOT / 'tools/verify-dada-cpupwr-boot.py')
    bt = module('bt_verify', ROOT / 'tools/verify-dada-bluetooth-boot.py')
    current = cpu.main_volume((args.candidate / 'DADA_UEFI.fd').read_bytes())
    old = cpu.main_volume((args.baseline / 'DADA_UEFI.fd').read_bytes())
    changed = {key for key in old.keys() | current.keys() if old.get(key) != current.get(key)}
    if changed != {ACPI_FILE}:
        raise ValueError('Non-ACPI firmware module changed: ' + str(changed))
    if (args.candidate / 'BootShim.bin').read_bytes() != (args.baseline / 'BootShim.bin').read_bytes():
        raise ValueError('Accepted BootShim changed')
    def tables(content):
        return {data[header:header + 4]: data[header:] for kind, data, header in sections(content) if kind == 0x19}
    before_tables, after_tables = tables(old[ACPI_FILE]), tables(current[ACPI_FILE])
    if before_tables.keys() != after_tables.keys() or any(before_tables[k] != after_tables[k] for k in before_tables if k != b'DSDT'):
        raise ValueError('Other ACPI tables changed')
    directory = args.candidate / 'display-acpi-validation'
    directory.mkdir(exist_ok=False)
    for label, data in [('baseline', before_tables[b'DSDT']), ('candidate', after_tables[b'DSDT'])]:
        target = directory / (label + '.aml')
        target.write_bytes(data)
        subprocess.run(['/usr/bin/iasl', '-d', str(target)], check=True, capture_output=True)
    candidate_dsl = (directory / 'candidate.dsl').read_text()
    before = normalized((directory / 'baseline.dsl').read_text())
    removed = ('GPU0', 'DSPC') if args.unified_gpu else ('GFX0',)
    after = normalized(candidate_dsl, remove_devices=removed)
    if before != after:
        raise ValueError('Existing ACPI device behavior changed')
    display_hid = ('ACPI\\QCOM0F36' if 'QCOM0F36' in candidate_dsl else 'ACPI\\DADG0830') if args.unified_gpu else 'ACPI\\DADG8750'
    receipt = {'bootSha256': hashlib.sha256((args.candidate / 'boot.img').read_bytes()).hexdigest(),
               'onlyAcpiFirmwareModuleChanged': True, 'otherAcpiTablesUnchanged': True,
               'allExistingDsdtDeviceBehaviorUnchanged': True,
               'cpuBootAndSignatureAutoMatcherBinaryUnchanged': True,
               'bootShimUnchanged': True,
               'displayHardwareId': display_hid,
               'runtimeDisplayAcceptanceVerified': False}
    args.output.write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
