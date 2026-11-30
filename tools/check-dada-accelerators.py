"""Check SM8750 accelerator resources and stock signed image layout before packaging."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

from dtb_inventory import read_nodes


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cells(data):
    return tuple(word for word, in struct.iter_unpack('>I', data))


def firmware_layout(path, region):
    data = path.read_bytes()
    require(len(data) >= 52 and data[:7] == b'\x7fELF\x01\x01\x01', f'{path.name}: ELF32 header')
    offset, = struct.unpack_from('<I', data, 28)
    stride, count = struct.unpack_from('<HH', data, 42)
    end = offset + 32 * count
    require(stride == 32 and count > 1 and offset >= 52 and end <= len(data), 'program table')
    headers = list(struct.iter_unpack('<8I', data[offset:end]))
    hashes = [p for p in headers if (p[6] >> 24) & 7 == 2]
    require(len(hashes) == 1 and headers[0][0] == 0 and headers[0][1] == 0 and
            end <= headers[0][4] <= len(data), 'signed metadata header')
    split = path.suffix == '.mdt'
    first_size = headers[0][4]
    hash_offset = first_size if split else hashes[0][1]
    hash_end = hash_offset + hashes[0][4]
    require(first_size <= hash_offset < hash_end <= len(data), 'signed hash table bounds')
    if split:
        require(hash_end == len(data), 'split metadata size')
        for i, ph in enumerate(headers):
            if ph[4]:
                block = path.with_suffix(f'.b{i:02d}').read_bytes()
                require(len(block) == ph[4], f'{path.stem}.b{i:02d} size')
                if i == 0 or ph == hashes[0]:
                    expected = data[:first_size] if i == 0 else data[hash_offset:hash_end]
                    require(block == expected, f'{path.stem}.b{i:02d} signed metadata')
    segments = [(i,p) for i,p in enumerate(headers) if p[0] == 1 and
                (p[6] >> 24) & 7 != 2 and p[5]]
    require(segments, 'no LOAD segments')
    low = min(p[3] for _, p in segments)
    relocatable = any(p[6] & (1 << 27) for _, p in segments)
    destination, capacity = region
    origin = low if relocatable else destination
    spans = []
    for i,p in segments:
        start = destination + p[3] - origin
        limit = start + p[5]
        require(p[4] <= p[5] and destination <= start < limit <= destination + capacity,
                f'{path.name} LOAD {i} outside reserved region')
        require(split or p[1] + p[4] <= len(data), f'{path.name} LOAD {i} file bounds')
        spans.append((start, limit))
    spans.sort()
    require(all(a[1] <= b[0] for a,b in zip(spans, spans[1:])), 'overlapping LOAD segments')
    return dict(file=path.name, relocatable=relocatable, linkedBase=hex(low), region=hex(destination),
                capacity=hex(capacity), loadedEnd=hex(spans[-1][1]), loadSegments=len(spans))


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument('dtb', type=Path)
    arg.add_argument('stock', type=Path, help='hardware directory with gpu/, cdsp/ and stock-firmware.json')
    args = arg.parse_args()
    raw = args.dtb.read_bytes()
    nodes = read_nodes(raw)
    handles = {cells(d['phandle'])[0]:p for p,d in nodes.items() if 'phandle' in d}

    def region(handle):
        p = nodes[handles[handle]]
        h,a,s,b = cells(p['reg'])
        require('no-map' in p, 'firmware carveout must be reserved')
        return (h << 32 | a, s << 32 | b)

    gpu = '/soc/qcom,kgsl-3d0@3d00000'
    cdsp = '/soc/remoteproc-cdsp@32300000'
    require(cells(nodes[gpu]['qcom,chipid']) == (0x44050001,), 'unexpected GPU revision')
    require(nodes[cdsp]['compatible'].split(b'\0')[0] == b'qcom,sun-cdsp-pas', 'unexpected CDSP')
    require(cells(nodes[cdsp]['reg']) == (0x32300000,0x10000), 'CDSP register window')
    gpu_region = region(cells(nodes[gpu+'/zap-shader']['memory-region'])[0])
    cdsp_regions = [region(h) for h in cells(nodes[cdsp]['memory-region'])]
    require(gpu_region == (0x9b09a000,0x2000) and cdsp_regions ==
            [(0x9d200000,0x1900000),(0x9eb00000,0x80000),(0x82600000,0x100000)], 'unexpected carveouts')
    gsi = []
    for name, slots in [(gpu,(0,)),('/soc/qcom,gmu@3d37000',(0,1)),('/soc/kgsl-smmu@3da0000',(0,1,2))]:
        irqs = list(struct.iter_unpack('>III', nodes[name]['interrupts']))
        for slot in slots:
            kind, irq, flags = irqs[slot]
            require(kind == 0 and flags == 4, 'expected level-high GIC SPI')
            gsi.append(irq + 32)
    require(gsi == [332,336,337,706,710,711], 'unexpected GPU GSI order')
    edge = cdsp + '/glink-edge'
    require(cells(nodes[edge]['qcom,remote-pid']) == (5,) and
            cells(nodes['/soc/qcom,smp2p-cdsp']['qcom,smem']) == (94,432), 'CDSP SMEM protocol')
    streams = list(struct.iter_unpack('>III', nodes[edge+'/qcom,fastrpc/compute-cb@1']['iommus']))
    require(all(handles[h] == '/soc/apps-smmu@15000000' for h,_,_ in streams) and
            [(i,m) for _,i,m in streams] == [(0x19c1,0),(0xc21,0),(0xc01,0x40)], 'CDSP DMA streams')
    manifest = json.loads((args.stock/'stock-firmware.json').read_text())
    required = {'gen80000_zap.mbn','gen80000_gmu.bin','gen80000_aqe.fw','gen80000_sqe.fw',
                'cdsp.mdt','cdsp_dtb.mdt'} | {f'cdsp.b{i:02d}' for i in (*range(14),15)} | {
                f'cdsp_dtb.b{i:02d}' for i in range(3)}
    require({Path(k).name for k in manifest} == required and len(manifest) == len(required), 'firmware inventory')
    for name, item in manifest.items():
        file = Path(name).name
        data = (args.stock / ('cdsp' if file.startswith('cdsp') else 'gpu') / file).read_bytes()
        require(len(data) == item['bytes'] and hashlib.sha256(data).hexdigest() == item['sha256'], file)
    layouts = [firmware_layout(args.stock/'gpu/gen80000_zap.mbn',gpu_region),
               firmware_layout(args.stock/'cdsp/cdsp.mdt',cdsp_regions[0]),
               firmware_layout(args.stock/'cdsp/cdsp_dtb.mdt',cdsp_regions[1])]
    print(json.dumps(dict(dtbSha256=hashlib.sha256(raw).hexdigest(), filesChecked=len(manifest),
                          gpuGsi=gsi, firmware=layouts, cdspSharedSync='0x82600000+0x100000',
                          pasAuthenticationTested=False), indent=2))


if __name__ == '__main__':
    main()
