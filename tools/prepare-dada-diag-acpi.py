"""Compile a copied dada DSDT plus the read-only SMEM node; no firmware edit."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import struct

ROOT = Path(__file__).resolve().parent.parent
UEFI_COMMIT = '84b8bc00d34f04bea131305208fc635539b621bc'
DRIVER_COMMIT = 'eb25e0227203b6f5fb7a452bffee6b0e1e4b4d2e'


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    firmware = ROOT / 'sources/uefi-sm8750-woa'
    driver = ROOT / 'sources/woa-oneplus-ace5-pro'
    source = firmware / 'Platforms/Xiaomi/dadaPkg/AcpiTables/Dsdt.asl'
    candidate = driver / 'src/dada-usb-power/acpi/dada_usb_diag.asl'
    for repository, expected in ((firmware, UEFI_COMMIT), (driver, DRIVER_COMMIT)):
        actual = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != expected:
            raise RuntimeError('Fixed source HEAD differs')
        status = subprocess.check_output(['git', '-C', str(repository), 'status', '--porcelain'], text=True)
        if status:
            raise RuntimeError('Source repository has uncommitted changes')
    text = source.read_text(encoding='utf-8')
    if 'DUSB' in text or 'DAD0001' in text or '#include' in text:
        raise RuntimeError('Unexpected DSDT source; preserve it for review')
    ssdt = candidate.read_text(encoding='utf-8')
    # Copy exactly the node already reviewed in the fixed diagnostic source.
    first = ssdt.index('        Device (DUSB)')
    last = ssdt.rfind('    }')
    node = ssdt[first:last]
    closing = text.rfind('    }')
    replacement = text[:closing] + '\n' + node + text[closing:]
    # Microsoft requires the registry override OEM revision to be greater
    # than the firmware's revision; an equal revision can be ignored.
    original_header = 'DefinitionBlock ("", "DSDT", 2, "XIAOMI", "DADA    ", 1)'
    if replacement.count(original_header) != 1:
        raise RuntimeError('Unexpected original DSDT OEM revision')
    replacement = replacement.replace(original_header,
                                      'DefinitionBlock ("", "DSDT", 2, "XIAOMI", "DADA    ", 2)')
    dsdt = output / 'dada-diag-dsdt.asl'
    dsdt.write_text(replacement, encoding='utf-8')
    compiler = ROOT / 'environment/windows-driver-kit/wdk-tools/c/tools/10.0.26100.0/x64/ACPIVerify/asl.exe'
    commands, tables = [], []
    for input_file, name, expected_sig in ((source, 'baseline', b'DSDT'),
                                           (dsdt, 'dada-diag-dsdt', b'DSDT'),
                                           (candidate, 'dada_usb_diag', b'SSDT')):
        aml = output / (name + '.aml')
        argv = [str(compiler), '/nologo', '/Fo=' + str(aml), str(input_file)]
        process = subprocess.run(argv, capture_output=True, timeout=30)
        commands.append({'argv': argv, 'returncode': process.returncode,
                         'output': (process.stdout + process.stderr).decode(errors='replace')})
        (output / 'compile-commands.json').write_text(json.dumps(commands, indent=2) + '\n', encoding='utf-8')
        if process.returncode:
            raise RuntimeError(commands[-1]['output'])
        data = aml.read_bytes()
        if data[:4] != expected_sig or len(data) != struct.unpack_from('<I', data, 4)[0] or sum(data) % 256:
            raise RuntimeError('Compiled AML signature/length/checksum differs')
        if name != 'baseline':
            resource = b'\x86\x09\x00\x00' + struct.pack('<II', 0x81D00000, 0x200000)
            if data.count(b'DAD0001\0') != 1 or resource not in data:
                raise RuntimeError('Read-only SMEM resource differs')
        if expected_sig == b'DSDT' and data[10:24] != b'XIAOMIDADA    ':
            raise RuntimeError('DSDT override must retain the original OEM identity')
        tables.append({'path': aml.name, 'bytes': len(data), 'sha256': sha(aml),
                       'signature': expected_sig.decode(), 'checksumValid': True})
    receipt = {'time': datetime.datetime.now().astimezone().isoformat(), 'firmwareCommit': UEFI_COMMIT,
               'driverCommit': DRIVER_COMMIT, 'dsdtSourceSha256': sha(source),
               'nodeSourceSha256': sha(candidate), 'generatedSourceSha256': sha(dsdt),
               'compilerSha256': sha(compiler), 'tables': tables, 'originalDsdtContentPreserved': True,
               'originalOemRevision': 1, 'candidateOemRevision': 2,
               'firmwareModified': False, 'systemHiveOverrideInstalled': False,
               'hardwareTested': False, 'windowsVerified': False}
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
