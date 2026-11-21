"""Validate complete R32 OTG log samples and extract raw GPIO configurations."""
import argparse
import hashlib
import json
import re
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('log', type=Path)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
assert not a.output.exists()
data = a.log.read_bytes()
text = data.decode('ascii')
assert text.count('DADA WoA baseline R32 begin') == 1
assert 'usb power probe complete; no Windows attempt' in text
rows = []
for match in re.finditer(r'pmic R32 read tick=(\d+) address=0x([0-9A-Fa-f]+) spmi_status=(\d+) bytes=(\d+) guard=(\d+) raw=([0-9A-Fa-f,]+)', text):
    tick, address, status, size, guard, raw = match.groups()
    values = bytes.fromhex(raw.replace(',', ''))
    assert int(status) == 0 and int(size) == 8 and int(guard) == 1 and len(values) == 8
    rows.append((int(tick), int(address, 16), values))
assert len(rows) == 126, 'Expected two identity reads and 31 four-block samples'
for tick in range(0, 61, 2):
    assert all(any(t == tick and addr == expected for t, addr, _ in rows)
               for expected in (0x9004, 0x9040, 0x9104, 0x9140))
configs = {f'{address:04x}': sorted({raw.hex() for _, addr, raw in rows if addr == address})
           for address in (0x9004, 0x9040, 0x9104, 0x9140)}
roles = re.findall(r'usb power sample=(\d+) typec=Success raw=([^ ]+) vbus=Success/(\d) source_ok=Success/(\d) guard=1', text)
assert [int(row[0]) for row in roles] == list(range(0, 61, 2))
result = dict(log=str(a.log), bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
    read_calls=len(rows), spmi_reads_valid=True, raw_blocks=configs,
    typec_samples=[dict(tick=int(t), raw=r, vbus=int(v), source_ok=int(s)) for t,r,v,s in roles],
    windows_attempted=False, pmic_writes=False)
a.output.parent.mkdir(parents=True, exist_ok=True)
a.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k:v for k,v in result.items() if k != 'typec_samples'}, indent=2))
