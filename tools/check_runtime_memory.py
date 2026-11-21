"""Verify a captured EFI memory map against stock no-map hardware ranges."""
import argparse
import re
import struct
from pathlib import Path
from dtb_inventory import read_nodes

parser = argparse.ArgumentParser()
parser.add_argument('log', type=Path)
parser.add_argument('dtb', type=Path)
args = parser.parse_args()
text = args.log.read_text()
entries = [(int(start,16), int(start,16)+int(pages,16)*4096, int(kind))
           for kind,start,pages in re.findall(r'type=(\d+) start=0x([0-9A-Fa-f]+) pages=0x([0-9A-Fa-f]+)',text)]
assert entries, 'No EFI descriptors in captured log'
entries.sort()
for left,right in zip(entries,entries[1:]):
    assert left[1] <= right[0], f'Overlapping runtime descriptors: {left} / {right}'
reserved = [(start,end) for start,end,kind in entries if kind == 0]
count = 0
for name,props in read_nodes(args.dtb.read_bytes()).items():
    if not name.startswith('/reserved-memory/') or 'no-map' not in props or 'reg' not in props:
        continue
    values=struct.unpack(f'>{len(props["reg"])//4}I',props['reg'])
    for offset in range(0,len(values),4):
        start=(values[offset]<<32)|values[offset+1]
        length=(values[offset+2]<<32)|values[offset+3]
        if not length: continue
        cursor=start
        for left,right in reserved:
            if left <= cursor < right: cursor=right
            if cursor >= start+length: break
        assert cursor >= start+length, f'Runtime reservation missing: {name} {start:#x}+{length:#x}'
        count += 1
print(f'PASS: {len(entries)} nonoverlapping EFI descriptors; all {count} fixed DTB no-map ranges remain EfiReservedMemoryType')
