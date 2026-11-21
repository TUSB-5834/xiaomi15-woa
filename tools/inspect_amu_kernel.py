"""Locate the exact audited AMU function in one ARM64 kernel, without modifying it."""
import argparse
import hashlib
import json
import struct
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('kernel', type=Path)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
assert not args.output.exists()
data = args.kernel.read_bytes()
pe = struct.unpack_from('<I', data, 0x3c)[0]
assert data[:2] == b'MZ' and data[pe:pe + 4] == b'PE\0\0'
assert struct.unpack_from('<H', data, pe + 4)[0] == 0xaa64
count = struct.unpack_from('<H', data, pe + 6)[0]
optional_size = struct.unpack_from('<H', data, pe + 20)[0]
assert struct.unpack_from('<H', data, pe + 24)[0] == 0x20b
signature = struct.pack('<19I', 0x52800000,0xD5380408,0xD36CB508,0x340000C8,0xD53BD2A8,
                        0x12000D08,0x71003D1F,0x52802008,0x1A9F0100,0xD5380508,
                        0x53082D08,0x7100051F,0x7A4F2904,0x540000A0,0xD53B9C08,
                        0x530B3D08,0x34000048,0x32000000,0xD65F03C0)
hits = []
for index in range(count):
    offset = pe + 24 + optional_size + index * 40
    name = data[offset:offset + 8].rstrip(b'\0').decode('ascii')
    virtual_bytes, rva, raw_bytes, raw = struct.unpack_from('<IIII', data, offset + 8)
    flags = struct.unpack_from('<I', data, offset + 36)[0]
    assert raw + raw_bytes <= len(data)
    if not flags & 0x20000000:
        continue
    section = data[raw:raw + raw_bytes]
    cursor = 0
    while (cursor := section.find(signature, cursor)) >= 0:
        hits.append(dict(section=name, section_header=offset, raw_offset=raw + cursor,
                         function_rva=rva + cursor, instruction_rva=rva + cursor + 16,
                         section_rva=rva, section_virtual_bytes=virtual_bytes,
                         section_flags=flags, signature_bytes=len(signature)))
        cursor += len(signature)
assert len(hits) == 1, 'Require one exact function in executable sections'
receipt = dict(operation='bounded static exact-function and PE-field comparison',
               kernel_sha256=hashlib.sha256(data).hexdigest(), kernel_bytes=len(data),
               pe_offset=pe, section_count=count, optional_header_size=optional_size,
               timestamp=struct.unpack_from('<I', data, pe + 8)[0],
               entry_rva=struct.unpack_from('<I', data, pe + 40)[0],
               image_size=struct.unpack_from('<I', data, pe + 80)[0],
               checksum=struct.unpack_from('<I', data, pe + 88)[0], matches=hits,
               live_execution='not observed by this tool', modified=False)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
