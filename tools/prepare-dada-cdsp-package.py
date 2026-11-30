"""Stage a Xiaomi 15 FastRPC Driver Store package with its stock split CDSP firmware."""

import argparse
import hashlib
import json
import runpy
import shutil
import struct
import tempfile
from pathlib import Path

from dtb_inventory import read_nodes

TOOLS = Path(__file__).resolve().parent
STOCK_MANIFEST = 'c99f944f84517f483a3bbf582ed4bdf0e42f8f8a8b7fd0a5c4117fc437b61019'
STOCK_DTB = 'ce1dc5696c76263c59cd6b0bd49df66c6f7e3683b497bdbb3cc9dafb1e37d742'
REMOTE = '/soc/remoteproc-cdsp@32300000'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def board_resources(dtb):
    if digest(dtb) != STOCK_DTB:
        raise ValueError('Expected the verified Xiaomi 15 hardware DTB')
    nodes = read_nodes(dtb.read_bytes())
    handles = {props['phandle']: name for name, props in nodes.items() if 'phandle' in props}
    driver = nodes[REMOTE]
    refs = [handles[driver['memory-region'][i:i+4]] for i in range(0, len(driver['memory-region']), 4)]
    regions = {}
    for name, node in zip(('cdsp', 'cdsp_dtb', 'global_sync'), refs, strict=True):
        props = nodes[node]
        base, size = struct.unpack('>QQ', props['reg'])
        if 'no-map' not in props:
            raise ValueError('Expected reserved no-map region: '+node)
        regions[name] = {'base': base, 'capacity': size}

    def strings(value):
        return value.rstrip(b'\0').decode('ascii').split('\0')

    regulators = {}
    for name in strings(driver['reg-names']):
        level, load = struct.unpack('>II', driver[name+'-uV-uA'])
        regulators[name] = {'provider': handles[driver[name+'-supply']], 'level': level, 'microamps': load}
    clocks = driver['clocks']
    names = strings(driver['interconnect-names'])
    routes = {}
    for name, (source, source_id, target, target_id) in zip(
            names, struct.iter_unpack('>4sI4sI', driver['interconnects']), strict=True):
        routes[name] = {'source': handles[source], 'sourceId': source_id,
                        'destination': handles[target], 'destinationId': target_id}
    resources = {'regulators': regulators,
                 'clock': {'name': strings(driver['clock-names'])[0], 'provider': handles[clocks[:4]],
                           'id': struct.unpack('>I', clocks[4:])[0]},
                 'bandwidthPaths': routes, 'qmp': handles[driver['qcom,qmp']]}
    return regions, resources


def image_plan(folder, stem, pas_id, region, verify_layout):
    meta = folder/(stem+'.mdt')
    base, capacity = region['base'], region['capacity']
    layout = verify_layout(meta, (base, capacity))
    # The MDT holds the original signed ELF header and hash block. Only PT_LOAD
    # program headers that are not hash segments describe writes to the carveout.
    raw = meta.read_bytes()
    header_offset, = struct.unpack_from('<I', raw, 28)
    count, = struct.unpack_from('<H', raw, 44)
    headers = struct.iter_unpack('<8I', raw[header_offset:header_offset+count*32])
    origin = int(layout['linkedBase'], 16) if layout['relocatable'] else base
    segments = []
    for index, (kind, _, _, address, file_size, memory_size, flags, _) in enumerate(headers):
        if kind != 1 or not memory_size or (flags >> 24) & 7 == 2:
            continue
        segments.append({'index': index, 'destinationOffset': address-origin,
                         'source': f'{stem}.b{index:02d}' if file_size else None,
                         'copyBytes': file_size, 'zeroBytes': memory_size-file_size})
    extent = max(part['destinationOffset']+part['copyBytes']+part['zeroBytes'] for part in segments)
    rounded = (extent+4095) & ~4095
    if rounded > capacity or len(segments) != layout['loadSegments']:
        raise ValueError('Relocated firmware exceeds reservation: '+stem)
    return {'firmware': stem, 'pasId': pas_id, 'metadata': meta.name,
            'metadataBytes': len(raw), 'metadataSha256': digest(meta),
            'physicalBase': base, 'reservationBytes': capacity, 'pasMemSetupBytes': rounded,
            'linkedBase': origin, 'loadSegments': segments}


def install_inf(source, target, firmware_names):
    # DIRID 13 preserves the package subdirectory in the Driver Store. Keeping
    # this optional allows building and signing the transport alone for early PE.
    text = source.read_text(encoding='ascii')
    names = '\n'.join(firmware_names)
    edits = {
        'CopyFiles=DriverFiles\n': 'CopyFiles=DriverFiles,FirmwareFiles\n',
        'DriverFiles=13\n': 'DriverFiles=13\nFirmwareFiles=13,CDSP\n',
        '[SourceDisksNames]\n': '[FirmwareFiles]\n'+names+'\n\n[SourceDisksNames]\n',
        'dada_cdsp.sys=1\n': 'dada_cdsp.sys=1\n'+
            '\n'.join(name+'=1,CDSP' for name in firmware_names)+'\n',
    }
    for before, after in edits.items():
        if text.count(before) != 1:
            raise ValueError('Unexpected FastRPC INF section: '+before.strip())
        text = text.replace(before, after)
    target.write_bytes(text.replace('\n','\r\n').encode('ascii'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hardware', type=Path, required=True, help='directory with the stock manifest and cdsp/')
    parser.add_argument('--dtb', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True, help='clean build-dada-accelerators.py fastrpc output')
    parser.add_argument('--output', type=Path, required=True, help='new bundle directory')
    parser.add_argument('--allow-dirty', action='store_true')
    args = parser.parse_args()
    manifest = args.hardware/'stock-firmware.json'
    if digest(manifest) != STOCK_MANIFEST:
        raise ValueError('Expected the verified Xiaomi firmware inventory')
    stock = {Path(name).name: item for name, item in json.loads(manifest.read_bytes()).items()
             if Path(name).name.startswith('cdsp')}
    regions, resources = board_resources(args.dtb)
    build = json.loads((args.build/'build.json').read_bytes())
    if (build['component'] != 'fastrpc' or (build['sourceDirty'] and not args.allow_dirty) or build['hardwareId'] != r'ACPI\DADN8750'
            or build['output'] != 'dada_cdsp.sys' or digest(args.build/'dada_cdsp.sys') != build['sha256']
            or digest(args.build/'dada_cdsp.inf') != build['infSha256']):
        raise ValueError('Expected a clean checked ARM64 dada_cdsp build')
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staging = Path(tmp)/'staging'
        package = staging/'package'
        folder = package/'CDSP'
        folder.mkdir(parents=True)
        for name in sorted(stock):
            path = folder/name
            shutil.copyfile(args.hardware/'cdsp'/name, path)
            if path.stat().st_size != stock[name]['bytes'] or digest(path) != stock[name]['sha256']:
                raise ValueError('Firmware input mismatch: '+name)
        verify_layout = runpy.run_path(str(TOOLS/'check-dada-accelerators.py'))['firmware_layout']
        images = [image_plan(folder, name, pas, regions[name], verify_layout)
                  for name, pas in [('cdsp_dtb', 37), ('cdsp', 18)]]
        shutil.copyfile(args.build/'dada_cdsp.sys', package/'dada_cdsp.sys')
        install_inf(args.build/'dada_cdsp.inf', package/'dada_cdsp.inf', sorted(stock))
        plan = {'board': 'xiaomi-dada', 'dtbSha256': STOCK_DTB, 'firmwareManifestSha256': STOCK_MANIFEST,
                'driverCommit': build['sourceCommit'], 'vendorRemoteprocCommit': '187434be26bc0b2b66c327173115cd53fc6a8ea5',
                'resources': resources, 'imagesInBootOrder': images,
                'sharedSync': dict(regions['global_sync'], access={'HLOS': 'RW', 'CDSP': 'RW'}),
                'sourceFiles': stock, 'unsignedInfSha256': digest(package/'dada_cdsp.inf'),
                'unsignedSysSha256': digest(package/'dada_cdsp.sys')}
        (staging/'boot-plan.json').write_text(json.dumps(plan, indent=2)+'\n')
        staging.rename(output)
    print(output)


if __name__ == '__main__':
    main()
