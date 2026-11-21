"""Check allocator safety against independent stock DTB reservations."""
import argparse
import re
import struct
from pathlib import Path
from dtb_inventory import read_nodes


def check(dtb, source):
    entries = []
    for match in re.finditer(r'\{"([^"]+)",\s*(0x[\dA-Fa-f]+)(?:ULL)?,\s*(0x[\dA-Fa-f]+),\s*(\w+),\s*(\w+),\s*(\w+),\s*(\w+),', source.read_text()):
        name, start, length, hob, resource, capabilities, kind = match.groups()
        start, length = int(start, 16), int(length, 16)
        assert start % 4096 == 0 and length % 4096 == 0, name
        entries.append((start, start + length, name, kind))
    assert 0 < len(entries) < 256
    entries.sort()
    for left, right in zip(entries, entries[1:]):
        assert left[1] <= right[0], f"Overlap: {left[2]} / {right[2]}"
    nodes = read_nodes(dtb.read_bytes())
    reservations = [(start, end) for start, end, name, kind in entries if kind == 'Reserv']
    checked = 0
    for name, props in nodes.items():
        if not name.startswith('/reserved-memory/') or 'no-map' not in props or 'reg' not in props:
            continue
        values = struct.unpack(f'>{len(props["reg"]) // 4}I', props['reg'])
        for offset in range(0, len(values), 4):
            start = (values[offset] << 32) | values[offset + 1]
            length = (values[offset + 2] << 32) | values[offset + 3]
            if not length:
                continue
            cursor = start
            for region_start, region_end in reservations:
                if region_start <= cursor < region_end:
                    cursor = region_end
                if cursor >= start + length:
                    break
            assert cursor >= start + length, f"Unreserved DTB range: {name} {start:#x}+{length:#x}"
            checked += 1
    # Every active UEFI allocation range must be contained in stock usable RAM.
    ram = struct.unpack(f'>{len(nodes["/memory"]["reg"]) // 4}I', nodes['/memory']['reg'])
    ranges = [((ram[i] << 32) | ram[i+1], ((ram[i] << 32) | ram[i+1]) + ((ram[i+2] << 32) | ram[i+3])) for i in range(0, len(ram), 4)]
    for start, end, name, kind in entries:
        if kind in ('BsData', 'RtData') or name == 'DXE_Heap':
            assert any(left <= start and end <= right for left, right in ranges), f"Outside stock RAM: {name}"
    print(f'PASS: {len(entries)} disjoint page-aligned entries; {checked} fixed no-map ranges covered; UEFI allocations inside stock RAM')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dtb', type=Path)
    parser.add_argument('memory_source', type=Path)
    args = parser.parse_args()
    check(args.dtb, args.memory_source)
