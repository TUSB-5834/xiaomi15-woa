"""Compare R7's read-only register capture with stock DTB and installed MADT."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

from dtb_inventory import read_nodes


def verify(log_path, dtb_path):
    raw = log_path.read_bytes()
    text = raw.decode('ascii')
    assert text.count('DADA WoA baseline R7 begin') == 1, 'Require one fresh R7 capture'
    assert 'gic probe complete cpu_count=8 mismatches=0' in text, 'Probe incomplete or mismatch'
    assert 'reset to Android' in text, 'Missing normal completion'
    assert 'before LoadImage bootmgfw' not in text, 'Windows unexpectedly loaded'
    nodes = read_nodes(dtb_path.read_bytes())
    gic = nodes['/soc/interrupt-controller@16000000']
    gicd, gicd_size, gicr, gicr_size = struct.unpack('>4I', gic['reg'])
    stride = struct.unpack('>Q', gic['redistributor-stride'])[0]
    mpidrs = sorted(struct.unpack('>Q', props['reg'])[0] for name, props in nodes.items()
                    if name.startswith('/cpus/cpu@') and props.get('device_type') == b'cpu\0')
    assert len(mpidrs) == gicr_size // stride == 8
    frames = []
    pattern = (r'gicr index=(\d+) base=(0x[0-9A-Fa-f]+) typer=(0x[0-9A-Fa-f]+) '
               r'affinity=(0x[0-9A-Fa-f]+) last=(\d+) vlpis=(\d+) proc=(\d+) '
               r'pidr2=(0x[0-9A-Fa-f]+) waker=(0x[0-9A-Fa-f]+)')
    for match in re.finditer(pattern, text):
        index, base, typer, affinity, last, vlpis, proc, pidr2, waker = [int(v, 0) for v in match.groups()]
        assert index == len(frames) and base == gicr + index * stride
        assert ((pidr2 >> 4) & 15) in (3, 4), 'Invalid GIC architecture identification'
        assert affinity == typer >> 32 and last == (typer >> 4) & 1 and vlpis == (typer >> 1) & 1
        frames.append(dict(index=index, base=hex(base), typer=hex(typer), affinity=hex(affinity),
                           last=last, vlpis=vlpis, processor_number=proc, pidr2=hex(pidr2), waker=hex(waker)))
    assert len(frames) == 8 and sum(f['last'] for f in frames) == 1 and frames[-1]['last'] == 1
    cpus = []
    for match in re.finditer(r'madt gicc uid=(\d+) flags=(0x[0-9A-Fa-f]+) mpidr=(0x[0-9A-Fa-f]+) '
                             r'gicr=(0x[0-9A-Fa-f]+) expected_affinity=(0x[0-9A-Fa-f]+) match=(\d+)', text):
        uid, flags, mpidr, base, affinity, matched = [int(v, 0) for v in match.groups()]
        assert flags & 1 and matched == 1 and 0 <= uid < 8
        assert affinity == (mpidr & 0xffffff) | ((mpidr >> 8) & 0xff000000)
        assert any(int(f['base'], 0) == base and int(f['affinity'], 0) == affinity for f in frames)
        cpus.append(dict(uid=uid, mpidr=hex(mpidr), gicr=hex(base), affinity=hex(affinity)))
    assert len(cpus) == 8 and sorted(c['uid'] for c in cpus) == list(range(8))
    assert sorted(int(c['mpidr'], 0) for c in cpus) == mpidrs
    assert 'checksum=valid' in text and f'madt gicd base=0x{gicd:X} version=3'.lower() in text.lower()
    return dict(log_sha256=hashlib.sha256(raw).hexdigest(), log_size=len(raw),
                dtb_sha256=hashlib.sha256(dtb_path.read_bytes()).hexdigest(),
                gicd_base=hex(gicd), gicd_size=hex(gicd_size), gicr_base=hex(gicr),
                gicr_size=hex(gicr_size), stride=hex(stride), frames=frames, cpus=cpus,
                result='GICR address and CPU affinity match installed MADT and stock DTB',
                windows_result='not-tested', limit='Does not verify complete interrupt or CPU startup behavior')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('log', type=Path)
    parser.add_argument('dtb', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = json.dumps(verify(args.log, args.dtb), indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result + '\n', encoding='utf-8')
    print(result)
