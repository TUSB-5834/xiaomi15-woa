"""Prepare a guarded full Windows ARM64 NTFS image and BCD; never write a device."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import uuid
import xml.etree.ElementTree as ET

import hivex
import pefile

from native_wifi_registry import child, descend, registry_values, values
from prepare_dada_esp_bcd import qualified_partition, snapshot, BOOTMGR

ROOT = Path(__file__).resolve().parent.parent
ISO_SHA = 'cd573df724862300895d0f5d0836e663756d22cc4e964c752efdc05b4fc09e8b'
SOURCE_WIM_SHA = 'de1c9b5b7d1a7c3eaf946f38d99024d8be3f6dad037f01e29fea5daf75fae4c9'
CERT_SHA = '1ad9f495705f1332d08254cca9249d873e1552bd4df5f26d0679c406f8fee9a0'
KERNEL_SHA = 'db0c8b367c1927eb4d39d922cb54da4621e9b3c241e2655d33c5ecd46719aa13'
UFS_SHA = '0b4b46d22d8374d908e3b2cbf2ffaef1c3c118af018d2679a877cef4eb36ea5b'
WINLOAD_SHA = 'fc78840826cf8d0312436bb894282158ef004f8824831b0c0057cef1c8c8a753'
TOUCH_LOADER = '{5a313eed-5d1e-59d7-979c-4e4c110c7d5e}'
REPLACED_PE_LOADER = '{7619dcc9-fafe-11d9-b411-000476eba25f}'
FULL_LOADER = '{' + str(uuid.uuid5(uuid.NAMESPACE_DNS, 'dada-windows11-pro-26300.9457')) + '}'


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _validate_sda_partition(part, sector_count):
    num = part.get('number')
    if not isinstance(num, int) or num < 1 or part.get('device') != f'/dev/block/sda{num}':
        raise ValueError(f'Require a valid /dev/block/sda<N> partition entry, got: {part!r}')
    start, end = part['startLba'], part['endLba']
    if not (0 < start <= end < sector_count) or part['bytes'] != (end - start + 1) * 4096:
        raise ValueError(f'Invalid 4Kn LBA geometry on {part["device"]}')
    uuid.UUID(part['uniqueGuid'])
    uuid.UUID(part['typeGuid'])
    return num


def geometry(layout):
    disk, esp, target = layout['disk'], layout['esp'], layout['windows']
    preserve_list = layout.get('preserve', [])
    if (layout.get('device') != 'dada' or disk.get('device') != '/dev/block/sda' or
            disk.get('sectorBytes') != 4096 or disk['bytes'] < 64 * 1024**3 or disk['bytes'] % 4096 != 0):
        raise ValueError('Require a 4Kn dada /dev/block/sda disk layout')
    uuid.UUID(disk['uniqueGuid'])
    sector_count = disk['bytes'] // 4096
    esp_num = _validate_sda_partition(esp, sector_count)
    win_num = _validate_sda_partition(target, sector_count)
    if esp_num == win_num:
        raise ValueError('ESP and Windows partitions must use distinct partition numbers')
    if target['bytes'] < 24 * 1024**3 or target['startLba'] > 0xFFFFFFFF:
        raise ValueError('Windows partition requires >= 24 GiB and 32-bit 4Kn HiddenSectors startLba')
    for extra in preserve_list:
        _validate_sda_partition(extra, sector_count)
    ranges = sorted((p['startLba'], p['endLba']) for p in [esp, target, *preserve_list])
    if any(a[1] >= b[0] for a, b in zip(ranges, ranges[1:])):
        raise ValueError('Partition ranges overlap')
    return target


def arm64(path):
    binary = pefile.PE(str(path))
    if binary.FILE_HEADER.Machine != 0xaa64:
        raise ValueError('Require ARM64 binary: ' + str(path))


def prepare_bcd(source, destination, layout, allow_no_fallback_pe=False):
    hive = hivex.Hivex(str(source), write=True)
    # Setup's spbcd.dll requires the system-store marker written by
    # Windows BcdMarkAsSystemStore; a bootable PE-derived store lacks it.
    store_description = descend(hive, 'Description', create=True)
    hive.node_set_value(store_description, {'key': 'System', 't': 4, 'value': struct.pack('<I', 1)})
    before = snapshot(hive)
    has_touch_pe = before.get((TOUCH_LOADER, '12000004')) == (1, 'Dada Touch R35 test PE\0'.encode('utf-16le'))
    if has_touch_pe:
        touch_device = before[TOUCH_LOADER, '11000001'][1]
        if ('\\EFI\\DADA\\TOUCH-R35\\boot.wim\0'.encode('utf-16le') not in touch_device or
                uuid.UUID(layout['esp']['uniqueGuid']).bytes_le not in touch_device):
            raise ValueError('Fallback PE must reside on the recorded ESP')
    elif not allow_no_fallback_pe:
        raise ValueError('Require the current independent touch PE fallback (or pass --allow-no-fallback-pe)')
    objects = hive.node_get_child(hive.root(), 'Objects')
    device = qualified_partition(layout['disk']['uniqueGuid'], layout['windows']['uniqueGuid'])
    obj = child(hive, objects, FULL_LOADER)
    existing_loader = bool(obj)
    if existing_loader:
        if (before.get((FULL_LOADER, '11000001')) != (3, device) or
                before.get((FULL_LOADER, '21000001')) != (3, device) or
                (FULL_LOADER, '26000022') in before):
            raise ValueError('Existing full Windows entry must already target the recorded NTFS partition')
    else:
        obj = hive.node_add_child(objects, FULL_LOADER)
    description = child(hive, obj, 'Description') or hive.node_add_child(obj, 'Description')
    hive.node_set_value(description, {'key': 'Type', 't': 4, 'value': struct.pack('<I', 0x10200003)})
    elements = child(hive, obj, 'Elements') or hive.node_add_child(obj, 'Elements')
    loader_changes = set()

    def set_value(parent, name, kind, data):
        node = hive.node_get_child(parent, name) or hive.node_add_child(parent, name)
        hive.node_set_value(node, {'key': 'Element', 't': kind, 'value': data})
        if parent == elements:
            loader_changes.add((FULL_LOADER, name))

    for name in ('11000001', '21000001'):
        set_value(elements, name, 3, device)
    for name, text in [('12000002', '\\Windows\\System32\\winload.efi'),
                       ('12000004', 'Xiaomi 15 Windows 11 Pro ARM64'),
                       ('12000005', 'zh-CN'), ('22000002', '\\Windows')]:
        set_value(elements, name, 1, (text + '\0').encode('utf-16le'))
    if (TOUCH_LOADER, '14000006') in before:
        kind, data = before[TOUCH_LOADER, '14000006']
        set_value(elements, '14000006', kind, data)
    set_value(elements, '16000049', 3, b'\1')  # Test-signed development drivers.
    set_value(elements, '250000f0', 3, bytes(8))  # HypervisorLaunchType Off.
    bootmgr = hive.node_get_child(hive.node_get_child(objects, BOOTMGR), 'Elements')
    old_order = (before[BOOTMGR, '24000001'][1].decode('utf-16le').rstrip('\0').split('\0')
                 if (BOOTMGR, '24000001') in before else [])
    order = [FULL_LOADER, *[x for x in old_order if x and x not in (FULL_LOADER, REPLACED_PE_LOADER)]]
    set_value(bootmgr, '23000003', 1, (FULL_LOADER + '\0').encode('utf-16le'))
    set_value(bootmgr, '24000001', 7, ('\0'.join(order) + '\0\0').encode('utf-16le'))
    hive.commit(str(destination))
    after = snapshot(hivex.Hivex(str(destination)))
    checked_hive = hivex.Hivex(str(destination))
    if values(checked_hive, descend(checked_hive, 'Description')).get('System') != (4, struct.pack('<I', 1)):
        raise ValueError('Windows specialize requires a marked system BCD store')
    allowed = {(BOOTMGR, '23000003'), (BOOTMGR, '24000001')} | loader_changes
    if any(after.get(key) != value for key, value in before.items() if key not in allowed):
        raise ValueError('An existing BCD object or fallback changed')
    if (after[FULL_LOADER, '11000001'] != (3, device) or
            after[FULL_LOADER, '21000001'] != (3, device) or (FULL_LOADER, '26000022') in after):
        raise ValueError('Full Windows loader must address NTFS directly without WinPE mode')
    return {'sourceSha256': sha(source), 'sha256': sha(destination), 'loaderGuid': FULL_LOADER,
            'displayOrder': order, 'fallbackPreserved': has_touch_pe, 'otherExistingElementsPreserved': True,
            'systemStoreMarked': True, 'existingFullLoaderReused': existing_loader}


def check_fresh_setup(system):
    """Reject captured or partially specialized systems before image creation."""
    expected = {'SetupType': 1, 'SetupPhase': 4, 'RestartSetup': 0,
                'OOBEInProgress': 1, 'SystemSetupInProgress': 1}
    setup = descend(system, 'Setup')
    actual = values(system, setup)
    if any(actual.get(name) != (4, struct.pack('<I', number)) for name, number in expected.items()):
        raise ValueError('Require untouched first-boot setup state')
    status = descend(system, 'Setup/Status')
    sysprep = values(system, descend(system, 'Setup/Status/SysprepStatus'))
    if (sysprep.get('GeneralizationState') != (4, struct.pack('<I', 4)) or
            'WorkingDirectory' in actual or child(system, status, 'ChildCompletion')):
        raise ValueError('Reject failed installation retry/completion markers')
    return {**expected, 'GeneralizationState': 4,
            'WorkingDirectoryAbsent': True, 'ChildCompletionAbsent': True}


def repackage(output, layout_path):
    """Verify every recorded payload before replacing an obsolete local gzip."""
    output = output.resolve(strict=True)
    output.relative_to(ROOT / 'artifacts')
    receipt_file = output / 'verification.json'
    receipt = json.loads(receipt_file.read_text())
    layout = json.loads(layout_path.read_text())
    if receipt['targetPartition'] != geometry(layout) or receipt['deviceWritten']:
        raise ValueError('Require the uninstalled candidate for the current partition')
    image = output / 'Windows11-NTFS.img'
    if not image.is_file() or image.resolve().parent != output or image.stat().st_size != receipt['imageBytes']:
        raise ValueError('Require the recorded local image file')
    kit = ROOT / 'environment/tools'
    env = dict(os.environ, LD_LIBRARY_PATH=str(kit / 'lib/x86_64-linux-gnu') + ':' +
               str(kit / 'usr/lib/x86_64-linux-gnu'))
    for path, expected in receipt['checkedFiles'].items():
        data = subprocess.check_output([str(kit / 'bin/ntfscat'), str(image), path], env=env)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Recorded image payload differs: ' + path)
    partial = output / 'Windows11-NTFS.img.gz.partial'
    if partial.exists():
        raise ValueError('Preserve and inspect the existing partial package')
    def save():
        receipt_file.write_text(json.dumps(receipt, indent=2) + '\n')
    receipt.update(state='repackaging verified image', fullRoundTripVerified=False)
    save()
    pigz = kit / 'usr/bin/pigz'
    with partial.open('xb') as target, (output / 'repackage.stderr.txt').open('wb') as errors:
        compressor = subprocess.Popen([str(pigz), '-1', '-p', '8', '-n', '-c', str(image)],
                                      stdout=target, stderr=errors, env=env)
        receipt['imageSha256'] = sha(image)
        if compressor.wait():
            raise RuntimeError('Compression failed; partial retained')
    receipt['state'] = 'verifying updated gzip round trip'
    save()
    print('Updated image compressed; checking the complete gzip round trip', flush=True)
    decoder = subprocess.Popen([str(pigz), '-dc', str(partial)], stdout=subprocess.PIPE, env=env)
    digest = hashlib.sha256()
    total = 0
    while chunk := decoder.stdout.read(8 * 1024**2):
        digest.update(chunk)
        total += len(chunk)
    decoder.stdout.close()
    if decoder.wait() or total != receipt['imageBytes'] or digest.hexdigest() != receipt['imageSha256']:
        raise ValueError('Updated package round trip differs')
    package = output / 'Windows11-NTFS.img.gz'
    partial.replace(package)
    receipt.update(state='ready for approval', packageBytes=package.stat().st_size,
                   packageSha256=sha(package), fullRoundTripVerified=True,
                   ended=datetime.datetime.now().astimezone().isoformat())
    save()
    print('Updated Windows 11 package verified', flush=True)


def main():
    default_touch = ROOT / 'artifacts/dada-touch-signed-wlan6'
    default_wlan = ROOT / 'artifacts/dada-wlan-signed13'
    default_helpers = ROOT / 'artifacts/dada-wlan-helpers14'
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--pe', type=Path)
    parser.add_argument('--bcd', type=Path)
    parser.add_argument('--layout', type=Path, default=ROOT / 'storage.layout.json',
                        help='Target device storage layout JSON (default: storage.layout.json)')
    parser.add_argument('--touch-signed', type=Path, default=default_touch,
                        help='Signed dada_touch driver output directory')
    parser.add_argument('--wlan-signed', type=Path, default=default_wlan,
                        help='Signed dada_wlan driver output directory')
    parser.add_argument('--wlan-helpers', type=Path, default=default_helpers,
                        help='Built dada-wlan ARM64 helpers output directory')
    parser.add_argument('--cert', type=Path, default=None,
                        help='Public test certificate (.cer); defaults to <wlan-signed>/dada-test.cer')
    parser.add_argument('--allow-no-fallback-pe', action='store_true',
                        help='Allow preparing BCD without an existing Dada Touch R35 test PE entry')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--resume-package', action='store_true')
    args = parser.parse_args()
    if args.resume_package:
        repackage(args.output, args.layout)
        return
    if not all((args.iso, args.source, args.pe, args.bcd)):
        parser.error('Image preparation requires --iso, --source, --pe and --bcd')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    layout = json.loads(args.layout.read_text())
    target = geometry(layout)
    if shutil.disk_usage(ROOT).free < target['bytes'] + 20 * 1024**3:
        raise ValueError('Insufficient workspace space')
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, LD_LIBRARY_PATH=str(ROOT / 'environment/tools/lib/x86_64-linux-gnu') + ':' +
               str(ROOT / 'environment/tools/usr/lib/x86_64-linux-gnu'))
    wim = ROOT / 'environment/tools/usr/bin/wimlib-imagex'
    ntfs = ROOT / 'environment/tools'
    receipt = {'state': 'checking source', 'started': datetime.datetime.now().astimezone().isoformat(),
               'layoutPath': str(args.layout.resolve()),
               'targetPartition': target, 'imageKind': 'Windows11Professional', 'architecture': 'ARM64',
               'sourceImageIndex': 3, 'phoneOperations': False, 'deviceWritten': False,
               'hardwareBootVerified': False, 'approvalRequiredBeforeDeviceWrite': True, 'commands': []}

    def save():
        (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')

    def run(label, argv, data=None, capture=False):
        record = {'label': label, 'argv': list(map(str, argv))}
        receipt['commands'].append(record)
        save()
        if capture:
            result = subprocess.run(record['argv'], input=data, capture_output=True, env=env)
            (output / (label + '.stderr.txt')).write_bytes(result.stderr)
        else:
            with (output / (label + '.txt')).open('wb') as log:
                result = subprocess.run(record['argv'], input=data, stdout=log, stderr=subprocess.STDOUT, env=env)
        record['returncode'] = result.returncode
        save()
        if result.returncode:
            raise RuntimeError(label + ' failed; inspect the retained log')
        print(label + ' passed', flush=True)
        return result.stdout if capture else None

    save()
    print('Checking source ISO SHA256', flush=True)
    if sha(args.iso) != ISO_SHA:
        raise ValueError('Source ISO differs from the verified Microsoft media pin')
    receipt['sourceIsoSha256'] = ISO_SHA
    save()
    print('Source ISO verified; checking extracted WIM SHA256', flush=True)
    if sha(args.source) != SOURCE_WIM_SHA:
        raise ValueError('Source WIM differs from the verified Microsoft media pin')
    receipt.update(sourceIsoSha256=ISO_SHA, sourceWimSha256=SOURCE_WIM_SHA)
    metadata = ET.fromstring(run('source-info', [wim, 'info', args.source, '--xml'], capture=True))
    image = next(i for i in metadata.findall('IMAGE') if i.attrib['INDEX'] == '3')
    if image.findtext('WINDOWS/ARCH') != '12' or image.findtext('WINDOWS/EDITIONID') != 'Professional':
        raise ValueError('Index 3 must be ARM64 Professional')
    receipt.update(mediaBuild=image.findtext('WINDOWS/VERSION/BUILD'),
                   mediaRevision=image.findtext('WINDOWS/VERSION/SPBUILD'))
    selected = output / 'Windows11-dada.wim'
    run('export-professional', [wim, 'export', args.source, '3', selected, '--compress=LZX', '--check'])
    payload = output / 'payload'
    dada = payload / 'Dada'
    dada.mkdir(parents=True)
    (dada / 'logs').mkdir()
    (dada / 'dada-image.marker').write_text('dada Windows11 ARM64 development image\n')
    certificate = args.cert if args.cert is not None else (args.wlan_signed / 'dada-test.cer')
    using_default_signing = (args.cert is None and args.touch_signed == default_touch and
                             args.wlan_signed == default_wlan)
    expected_cert_sha = CERT_SHA if using_default_signing else sha(certificate)
    if sha(certificate) != expected_cert_sha:
        raise ValueError('Public test certificate changed')
    for label, folder, driver in [('touch', args.touch_signed, 'dada_touch'),
                                  ('wlan', args.wlan_signed, 'dada_wlan')]:
        package = json.loads((folder / 'verification.json').read_text())
        if package['certificateSha256'] != expected_cert_sha or not all(package[k] for k in
                ('driverSignatureVerified', 'catalogSignatureVerified', 'catalogMembershipVerified')):
            raise ValueError('Require the verified device test signatures')
        (dada / label).mkdir()
        for suffix in ('sys', 'inf', 'cat'):
            name = driver + '.' + suffix
            source = folder / 'package' / name
            if sha(source) != package['files']['package/' + name]['sha256']:
                raise ValueError('Driver package changed')
            shutil.copyfile(source, dada / label / name)
        receipt[label + 'SourceCommit'] = package['sourceCommit']
    shutil.copyfile(certificate, dada / 'dada-test.cer')
    receipt['certificateSha256'] = expected_cert_sha
    helpers = args.wlan_helpers
    helper_receipt = json.loads((helpers / 'verification.json').read_text())
    for name in ('DadaWlanDelay.exe', 'DadaWlanStatus.exe', 'DadaWlanRuntimeProbe.exe',
                 'DadaWlanServiceStart.exe', 'DadaESPPath.exe'):
        if sha(helpers / name) != helper_receipt['outputs'][name]['sha256']:
            raise ValueError('ARM64 helper changed')
        arm64(helpers / name)
        shutil.copyfile(helpers / name, dada / name)
    script = (ROOT / 'tools/windows11/install-drivers.cmd').read_text()
    (dada / 'install-drivers.cmd').write_bytes(script.replace('\n', '\r\n').encode('ascii'))
    script = (ROOT / 'tools/windows11/finish-wlan.cmd').read_text()
    (dada / 'finish-wlan.cmd').write_bytes(script.replace('\n', '\r\n').encode('ascii'))
    panther = payload / 'Windows/Panther'
    panther.mkdir(parents=True)
    shutil.copyfile(ROOT / 'tools/windows11/unattend.xml', panther / 'unattend.xml')
    ET.parse(panther / 'unattend.xml')
    pe_receipt = json.loads((args.pe / 'verification.json').read_text())
    if sha(args.pe / 'boot.wim') != pe_receipt['wimSha256']:
        raise ValueError('The verified driver/firmware PE changed')
    run('extract-firmware', [wim, 'extract', args.pe / 'boot.wim', '1',
                            '/Windows/System32/drivers/dada-wlan', '--dest-dir=' + str(payload),
                            '--preserve-dir-structure', '--no-acls', '--quiet'])
    firmware = payload / 'Windows/System32/drivers/dada-wlan'
    for name, digest in pe_receipt['firmwareFiles'].items():
        if sha(firmware / name) != digest:
            raise ValueError('Firmware changed')
    run('extract-system', [wim, 'extract', selected, '1', '/Windows/System32/config/SYSTEM',
                          '--dest-dir=' + str(output / 'stock'), '--no-acls', '--quiet'])
    system = hivex.Hivex(str(output / 'stock/SYSTEM'), write=True)
    receipt['freshSetupState'] = check_fresh_setup(system)
    run('extract-software', [wim, 'extract', selected, '1', '/Windows/System32/config/SOFTWARE',
                            '--dest-dir=' + str(output / 'stock'), '--no-acls', '--quiet'])
    software = hivex.Hivex(str(output / 'stock/SOFTWARE'))
    image_state = values(software, descend(software, 'Microsoft/Windows/CurrentVersion/Setup/State'))
    if image_state.get('ImageState') != (1, 'IMAGE_STATE_GENERALIZE_RESEAL_TO_OOBE\0'.encode('utf-16le')):
        raise ValueError('Require a generalized source resealed to OOBE')
    receipt['freshSetupState']['ImageState'] = 'IMAGE_STATE_GENERALIZE_RESEAL_TO_OOBE'
    before = registry_values(system)
    if values(system, descend(system, 'ControlSet001/Services/storufs')).get('Start') != (4, bytes(4)):
        raise ValueError('Full Windows UFS driver must be boot-start')
    for service in ('WlanSvc', 'NativeWifiP', 'Wcmsvc', 'WifiCx'):
        descend(system, 'ControlSet001/Services/' + service)
    allowed = set()

    def reg(path, name, kind, data):
        node = descend(system, path, create=True)
        system.node_set_value(node, {'key': name, 't': kind, 'value': data})
        allowed.add(('/' + path, name))

    reg('ControlSet001/Control/CrashControl', 'AutoReboot', 4, bytes(4))
    reg('ControlSet001/Control/DeviceGuard', 'EnableVirtualizationBasedSecurity', 4, bytes(4))
    run('extract-pe-system', [wim, 'extract', args.pe / 'boot.wim', '1', '/Windows/System32/config/SYSTEM',
                             '--dest-dir=' + str(output / 'pe-state'), '--no-acls', '--quiet'])
    source_hive = hivex.Hivex(str(output / 'pe-state/SYSTEM'))
    factory_node = descend(source_hive, 'ControlSet001/Services/dada_wlan/Parameters')
    kind, mac = values(source_hive, factory_node)['FactoryMacAddress']
    if kind != 3 or len(mac) != 6 or not any(mac) or mac[0] & 1:
        raise ValueError('Require the verified genuine factory WLAN address')
    reg('ControlSet001/Services/dada_wlan/Parameters', 'FactoryMacAddress', 3, mac)
    after = registry_values(system)
    if any(after.get(key) != value for key, value in before.items() if key not in allowed):
        raise ValueError('An unrelated stock registry value changed')
    configured = output / 'SYSTEM'
    system.commit(str(configured))
    check_fresh_setup(hivex.Hivex(str(configured)))
    commands = [f'add "{dada}" "/Dada"', f'add "{panther}" "/Windows/Panther"',
                f'add "{firmware}" "/Windows/System32/drivers/dada-wlan"',
                f'add "{configured}" "/Windows/System32/config/SYSTEM"']
    run('configure-image', [wim, 'update', selected, '1'], ('\n'.join(commands) + '\n').encode())
    run('verify-configured-wim', [wim, 'verify', selected])
    receipt['bcd'] = prepare_bcd(args.bcd, output / 'BCD', layout,
                                 allow_no_fallback_pe=args.allow_no_fallback_pe)
    receipt['state'] = 'applying full Windows to the offline image'
    save()
    partial = output / 'Windows11-NTFS.img.partial'
    with partial.open('xb') as stream:
        stream.truncate(target['bytes'])
    run('format-offline-image', [ntfs / 'sbin/mkntfs', '-F', '-Q', '-s', '4096', '-c', '4096',
                                '-p', str(target['startLba']), '-H', '255', '-S', '63', '-L', 'Windows', partial])
    run('apply-full-windows', [wim, 'apply', selected, '1', partial, '--check', '--strict-acls'])
    checked = {}
    for path, expected in [('/Windows/System32/ntoskrnl.exe', KERNEL_SHA),
                           ('/Windows/System32/drivers/storufs.sys', UFS_SHA),
                           ('/Windows/System32/winload.efi', WINLOAD_SHA),
                           ('/Windows/System32/config/SYSTEM', sha(configured)),
                           *[('/' + str(p.relative_to(payload)), sha(p)) for p in payload.rglob('*') if p.is_file()]]:
        data = run('check-' + str(len(checked)), [ntfs / 'bin/ntfscat', partial, path], capture=True)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('An installed payload differs: ' + path)
        checked[path] = expected
    panther_names = run('check-fresh-panther', [ntfs / 'bin/ntfsls', '-p', '/Windows/Panther', partial], capture=True)
    entries = {name.casefold() for name in panther_names.decode('utf-8').splitlines()}
    if entries - {'.', '..', 'unattend.xml'}:
        raise ValueError('Fresh Panther directory must contain only the supplied unattended settings')
    receipt['freshSetupState']['SetupInfoAbsent'] = True
    receipt['freshSetupState']['PreviousPantherLogsAbsent'] = True
    with partial.open('r+b') as stream:
        main = stream.read(4096)
        if main[3:11] != b'NTFS    ' or struct.unpack_from('<H', main, 11)[0] != 4096:
            raise ValueError('Expected 4Kn NTFS boot sector')
        sectors = struct.unpack_from('<Q', main, 40)[0]
        if sectors != target['bytes'] // 4096 - 1 or struct.unpack_from('<I', main, 28)[0] != target['startLba']:
            raise ValueError('NTFS geometry differs from the target partition')
        stream.seek(sectors * 4096)
        backup = stream.read(4096)
        if backup[:512] != main[:512]:
            raise ValueError('NTFS primary and backup boot sectors differ')
        for offset, original in ((0, main), (sectors * 4096, backup)):
            fixed = bytearray(original)
            struct.pack_into('<HH', fixed, 24, 63, 255)
            stream.seek(offset)
            stream.write(fixed)
        stream.flush()
        os.fsync(stream.fileno())
        for offset in (0, sectors * 4096):
            stream.seek(offset)
            current = stream.read(4096)
            if (struct.unpack_from('<HH', current, 24) != (63, 255) or
                    current[:24] != main[:24] or current[28:512] != main[28:512]):
                raise ValueError('NTFS geometry readback differs')
    image_path = output / 'Windows11-NTFS.img'
    partial.rename(image_path)
    receipt.update(state='packaging verified NTFS image', imageBytes=target['bytes'],
                   kernelMatchesBootedPe=True, ufsMatchesBootedPe=True, checkedFiles=checked,
                   unrelatedStockRegistryValuesPreserved=True, privateKeyPackaged=False,
                   accountOrPasswordProvisioned=False, ntfsGeometryVerified=True,
                   wlanServiceStartAfterFirstLogon=True)
    save()
    pigz = ntfs / 'usr/bin/pigz'
    package = output / 'Windows11-NTFS.img.gz'
    with package.open('xb') as destination, (output / 'package.stderr.txt').open('wb') as errors:
        compressor = subprocess.Popen([str(pigz), '-1', '-p', '8', '-n', '-c', str(image_path)],
                                      stdout=destination, stderr=errors, env=env)
        receipt['imageSha256'] = sha(image_path)
        if compressor.wait():
            raise RuntimeError('NTFS image compression failed')
    print('Compression passed; verifying the full gzip round trip', flush=True)
    receipt['state'] = 'verifying full gzip round trip'
    save()
    decoder = subprocess.Popen([str(pigz), '-dc', str(package)], stdout=subprocess.PIPE, env=env)
    digest = hashlib.sha256()
    decoded_bytes = 0
    while chunk := decoder.stdout.read(8 * 1024**2):
        digest.update(chunk)
        decoded_bytes += len(chunk)
    decoder.stdout.close()
    if decoder.wait() or decoded_bytes != target['bytes'] or digest.hexdigest() != receipt['imageSha256']:
        raise ValueError('Full gzip round-trip verification differs')
    receipt.update(state='ready for approval', packageBytes=package.stat().st_size,
                   packageSha256=sha(package), fullRoundTripVerified=True,
                   ended=datetime.datetime.now().astimezone().isoformat())
    save()
    selected.unlink()
    print(json.dumps({k: receipt[k] for k in ('state', 'imageBytes', 'packageBytes', 'packageSha256')}, indent=2))


if __name__ == '__main__':
    main()
