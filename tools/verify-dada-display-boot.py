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


def normalized(text, remove_display=False):
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)
    text = re.sub(r'DefinitionBlock\s*\([^)]*\)', '', text)
    if remove_display:
        start = re.search(r'Device\s*\(GFX0\)\s*\{', text)
        if not start:
            raise ValueError('Missing dedicated display device')
        index, depth = start.end(), 1
        while depth and index < len(text):
            depth += (text[index] == '{') - (text[index] == '}')
            index += 1
        if depth:
            raise ValueError('Unbalanced display scope')
        text = text[:start.start()] + text[index:]
    return re.sub(r'\s+', '', text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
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
    before = normalized((directory / 'baseline.dsl').read_text())
    after = normalized((directory / 'candidate.dsl').read_text(), remove_display=True)
    if before != after:
        raise ValueError('Existing ACPI device behavior changed')
    receipt = {'bootSha256': hashlib.sha256((args.candidate / 'boot.img').read_bytes()).hexdigest(),
               'onlyAcpiFirmwareModuleChanged': True, 'otherAcpiTablesUnchanged': True,
               'allExistingDsdtDeviceBehaviorUnchanged': True,
               'cpuBootAndSignatureAutoMatcherBinaryUnchanged': True,
               'bootShimUnchanged': True, 'displayHardwareId': 'ACPI\\DADG8750',
               'runtimeDisplayAcceptanceVerified': False}
    args.output.write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
