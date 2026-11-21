"""Summarize captured read-only Windows USB hub queries without device attribution."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

STATUS = (
    'NoDeviceConnected', 'DeviceConnected', 'DeviceFailedEnumeration',
    'DeviceGeneralFailure', 'DeviceCausedOvercurrent', 'DeviceNotEnoughPower',
    'DeviceNotEnoughBandwidth', 'DeviceHubNestedTooDeeply', 'DeviceInLegacyHub',
    'DeviceEnumerating', 'DeviceReset',
)

def summarize(path):
    raw = path.read_bytes()
    text = raw.decode('gb18030')
    ports = defaultdict(list)
    errors = []
    for line in text.splitlines():
        if not line.startswith('sample='):
            if '_error=' in line or 'hub_list_status=' in line:
                errors.append(line)
            continue
        sample = {key: int(value, 16) for key, value in re.findall(r'(\w+)=(0x[0-9a-fA-F]+)', line)}
        if 'connection_status' not in sample or 'v2_error' in sample:
            errors.append(line)
        ports[(sample['hub'], sample['port'])].append(sample)
    result = dict(source=str(path), source_bytes=len(raw),
                  source_sha256=hashlib.sha256(raw).hexdigest(),
                  ports_complete='DADA_USB_PORTS_COMPLETE' in text,
                  errors=errors, ports=[],
                  limitation='Port events cannot identify the keyboard without a valid descriptor. '
                             'Ticks do not establish the actual cable flip time or VBUS voltage.')
    for (hub, port), samples in sorted(ports.items()):
        ticks = [s['sample'] for s in samples]
        runs = []
        for s in samples:
            state = {k: v for k, v in s.items() if k not in ('sample', 'hub', 'port')}
            if runs and runs[-1]['state'] == state and s['sample'] == runs[-1]['last_tick'] + 1:
                runs[-1]['last_tick'] = s['sample']
            else:
                runs.append(dict(first_tick=s['sample'], last_tick=s['sample'], state=state))
        counts = Counter(s.get('connection_status') for s in samples)
        result['ports'].append(dict(hub=hub, port=port, samples=len(samples),
            consecutive_ticks=ticks == list(range(61)),
            status_counts={STATUS[n] if n is not None and n < len(STATUS) else str(n): c
                           for n, c in sorted(counts.items(), key=lambda x: -1 if x[0] is None else x[0])},
            descriptor_identities=sorted({f"{s['vid']:04x}:{s['pid']:04x}" for s in samples
                                         if s.get('vid') or s.get('pid')}), runs=runs))
    return result

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('report', type=Path)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    result = summarize(a.report)
    a.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    for port in result['ports']:
        print(f"hub={port['hub']} port={port['port']}: {port['samples']} samples, "
              f"{port['status_counts']}, identities={port['descriptor_identities']}")
    print(f"complete={result['ports_complete']} query_errors={len(result['errors'])}")
