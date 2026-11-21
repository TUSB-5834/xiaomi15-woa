"""Verify a completed Android OTG capture and summarize SID7 register differences."""
import argparse
import hashlib
import json
import re
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('capture', type=Path)
args = parser.parse_args()
root = args.capture.resolve()
receipt = json.loads((root / 'readback.json').read_text(encoding='utf-8'))
for name, entry in receipt['files'].items():
    data = (root / 'device' / name).read_bytes()
    if len(data) != entry['bytes'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise SystemExit('Capture changed: ' + name)
if receipt['state'] != 'captured Android host/source keyboard state':
    raise SystemExit('Capture did not observe host/source')


def registers(phase):
    text = (root / 'device' / (phase + '-pmih0108-registers.txt')).read_text()
    return {int(address, 16): value.upper() for address, value in
            re.findall(r'^([0-9a-fA-F]{4}): ([0-9a-fA-F]{2}|XX)$', text, re.MULTILINE)}


phases = ['computer', 'keyboard', 'keyboard-settled']
maps = {phase: registers(phase) for phase in phases}
if any(len(values) != 65536 for values in maps.values()):
    raise SystemExit('Expected complete 16-bit regmap dumps, including XX entries')
changed = {f'{address:04x}': {phase: maps[phase][address] for phase in phases}
           for address in maps['computer']
           if len({maps[phase][address] for phase in phases}) > 1}
selected = [base + offset for base in (0x9000, 0x9100, 0xf200)
            for offset in (4, 5, 8, 0x10, 0x3f, 0x40, 0x41, 0x42, 0x44, 0x45, 0x46)]
summary = dict(state=receipt['state'], phases=phases,
               changed_register_count=len(changed),
               selected_registers={f'{address:04x}': {phase: maps[phase][address]
                                   for phase in phases} for address in selected},
               all_changes=changed)
(root / 'pmic-summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
print(json.dumps({key: value for key, value in summary.items() if key != 'all_changes'}, indent=2))
