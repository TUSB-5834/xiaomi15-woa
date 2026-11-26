"""Render the approved-in-a-later-step Android installer; do not contact the phone."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import uuid

ROOT = Path(__file__).resolve().parent.parent
R43_BOOT_SHA = '8a90a96ce8a44c4c8f51eec61b0b41e961352c575ddd3faa265fc08e52cdf79b'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_partition(part, sector_count):
    num = part.get('number')
    if not isinstance(num, int) or num < 1 or part.get('device') != f'/dev/block/sda{num}':
        raise ValueError(f'Require a valid /dev/block/sda<N> partition entry, got: {part!r}')
    start, end = part['startLba'], part['endLba']
    if not (0 < start <= end < sector_count) or part['bytes'] != (end - start + 1) * 4096:
        raise ValueError(f'Invalid 4Kn LBA range/bytes on {part["device"]}')
    uuid.UUID(part['uniqueGuid'])
    uuid.UUID(part['typeGuid'])
    return num


def resolve_boot_image(explicit_boot):
    if explicit_boot is not None:
        boot = explicit_boot.resolve(strict=True)
        build_receipt = boot.parent / 'build.json'
        boot_sha = sha(boot)
        if build_receipt.is_file():
            recorded = json.loads(build_receipt.read_text())['outputs']['boot.img']['sha256']
            if boot_sha != recorded:
                raise ValueError('Boot image differs from its build.json receipt')
        return boot, boot_sha
    r49 = ROOT / 'artifacts/dada-woa-r49/boot.img'
    if r49.is_file():
        recorded = json.loads((r49.parent / 'build.json').read_text())['outputs']['boot.img']['sha256']
        boot_sha = sha(r49)
        if boot_sha != recorded:
            raise ValueError('R49 boot.img differs from its build.json receipt')
        return r49, boot_sha
    boot = ROOT / 'artifacts/dada-woa-r43/boot.img'
    if sha(boot) != R43_BOOT_SHA:
        raise ValueError('Require the existing hardware-tested R49 or R43 boot image (or pass --boot-image)')
    return boot, R43_BOOT_SHA


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--pe', type=Path, help='Verified fallback WinPE directory (required when BCD preserves Touch PE)')
    parser.add_argument('--layout', type=Path, default=ROOT / 'storage.layout.json',
                        help='Target device storage layout JSON (default: storage.layout.json)')
    parser.add_argument('--boot-image', type=Path, default=None,
                        help='Hardware-tested UEFI boot.img path (default: R49 if present, else R43)')
    args = parser.parse_args()
    candidate = args.candidate.resolve(strict=True)
    candidate.relative_to(ROOT / 'artifacts')
    receipt = json.loads((candidate / 'verification.json').read_text())
    layout = json.loads(args.layout.read_text())
    disk = layout['disk']
    if (layout.get('device') != 'dada' or disk.get('device') != '/dev/block/sda' or
            disk.get('sectorBytes') != 4096 or disk['bytes'] < 64 * 1024**3 or disk['bytes'] % 4096 != 0):
        raise ValueError('Require a valid 4Kn dada /dev/block/sda disk layout')
    uuid.UUID(disk['uniqueGuid'])
    sector_count = disk['bytes'] // 4096
    esp = layout['esp']
    target = layout['windows']
    preserve_list = layout.get('preserve', [])
    esp_num = validate_partition(esp, sector_count)
    win_num = validate_partition(target, sector_count)
    if esp_num == win_num:
        raise ValueError('ESP and Windows partitions must be distinct')
    for extra in preserve_list:
        validate_partition(extra, sector_count)
    ranges = sorted((p['startLba'], p['endLba']) for p in [esp, target, *preserve_list])
    if any(a[1] >= b[0] for a, b in zip(ranges, ranges[1:])):
        raise ValueError('Partition ranges in layout JSON overlap')
    if (receipt['state'] != 'ready for approval' or not receipt['fullRoundTripVerified'] or
            receipt['deviceWritten'] or receipt['targetPartition'] != target):
        raise ValueError('Require the verified, uninstalled candidate matching the supplied layout Windows partition')
    fresh = receipt.get('freshSetupState', {})
    if (not receipt['bcd'].get('systemStoreMarked') or
            not all(fresh.get(key) for key in
                    ('SetupInfoAbsent', 'PreviousPantherLogsAbsent',
                     'WorkingDirectoryAbsent', 'ChildCompletionAbsent')) or
            fresh.get('ImageState') != 'IMAGE_STATE_GENERALIZE_RESEAL_TO_OOBE' or
            not receipt.get('wlanServiceStartAfterFirstLogon')):
        raise ValueError('Require the corrected BCD and validated fresh first-boot package')
    package = candidate / 'Windows11-NTFS.img.gz'
    if package.stat().st_size != receipt['packageBytes'] or sha(package) != receipt['packageSha256']:
        raise ValueError('Completed package changed')
    fallback_preserved = bool(receipt['bcd'].get('fallbackPreserved'))
    if sha(candidate / 'BCD') != receipt['bcd']['sha256']:
        raise ValueError('Prepared BCD changed')
    if fallback_preserved:
        if args.pe is None:
            raise ValueError('--pe is required when BCD preserves the fallback WinPE entry')
        pe = json.loads((args.pe / 'verification.json').read_text())
        if sha(args.pe / 'boot.wim') != pe['wimSha256']:
            raise ValueError('Current fallback PE changed')
        pe_sha = pe['wimSha256']
        pe_check_line = f'test "$(sha256sum "$esp/EFI/DADA/TOUCH-R35/boot.wim" | cut -d \' \' -f 1)" = {pe_sha}'
    else:
        pe_sha = None
        pe_check_line = '# No Touch PE fallback entry required in custom BCD'
    boot, boot_sha = resolve_boot_image(args.boot_image)
    script = candidate / 'install-on-android.sh'
    plan = candidate / 'installation-plan.json'
    if script.exists() or plan.exists():
        raise ValueError('Preserve the existing installation plan')
    preserve_checks = []
    for extra in preserve_list:
        pnum = extra['number']
        preserve_checks.extend([
            f'test "$(blockdev --getsize64 {extra["device"]})" = {extra["bytes"]}',
            f'sgdisk --info={pnum} /dev/block/sda | grep -qi \'{extra["uniqueGuid"]}\'',
            f'sgdisk --info={pnum} /dev/block/sda | grep -qi \'{extra["typeGuid"]}\'',
            f'sgdisk --info={pnum} /dev/block/sda | grep -q \'First sector: {extra["startLba"]} \'',
            f'sgdisk --info={pnum} /dev/block/sda | grep -q \'Last sector: {extra["endLba"]} \'',
        ])
    preserve_block = '\n'.join(preserve_checks) if preserve_checks else '# No additional OS partitions in preserve list'
    esp_name = f'sda{esp_num}'
    win_name = f'sda{win_num}'
    replacements = {
        'DISK_BYTES': disk['bytes'], 'DISK_GUID': disk['uniqueGuid'],
        'ESP_DEV': esp['device'], 'ESP_NAME': esp_name, 'ESP_NUM': esp_num,
        'ESP_BYTES': esp['bytes'], 'ESP_GUID': esp['uniqueGuid'],
        'ESP_TYPE': esp['typeGuid'], 'ESP_START': esp['startLba'], 'ESP_END': esp['endLba'],
        'WINDOWS_DEV': target['device'], 'WINDOWS_NAME': win_name,
        'WINDOWS_NAME_UPPER': win_name.upper(), 'WINDOWS_NUM': win_num,
        'WINDOWS_TYPE': target['typeGuid'],
        'WINDOWS_BYTES': target['bytes'], 'WINDOWS_GUID': target['uniqueGuid'],
        'WINDOWS_START': target['startLba'], 'WINDOWS_END': target['endLba'],
        'PRESERVE_CHECKS': preserve_block,
        'PE_CHECK': pe_check_line,
        'PACKAGE_SHA': receipt['packageSha256'], 'IMAGE_SHA': receipt['imageSha256'],
        'OLD_BCD_SHA': receipt['bcd']['sourceSha256'], 'NEW_BCD_SHA': receipt['bcd']['sha256'],
        'BACKUP_GPT_START': disk['bytes'] // 4096 - 5,
    }
    template = (ROOT / 'tools/windows11/install-on-android.sh.in').read_text()
    for name, value in replacements.items():
        template = template.replace('@' + name + '@', str(value))
    if re.search(r'@[A-Z0-9_]+@', template):
        raise ValueError('Unresolved installer variable')
    script.write_text(template)
    preserved_labels = ['Android', *[p.get('name', p['device']) for p in preserve_list],
                        'GPT GUIDs and partition boundaries', 'Other ESP EFI binaries']
    if fallback_preserved:
        preserved_labels.append('ESP touch/WLAN test PE')
    result = {'state': 'prepared locally; awaiting user installation approval',
              'layoutPath': str(args.layout.resolve()),
              'targetPartition': target, 'espPartition': esp,
              'imageSha256': receipt['imageSha256'],
              'packageSha256': receipt['packageSha256'], 'packageBytes': receipt['packageBytes'],
              'bootImage': str(boot), 'bootImageSha256': boot_sha, 'bcd': receipt['bcd'],
              'installerSha256': sha(script), 'fallbackPeSha256': pe_sha,
              'writes': [f'Replace only {target["device"]} with the verified NTFS image',
                         f'Replace the ESP ({esp["device"]}) BCD after NTFS readback verification'],
              'preserves': preserved_labels,
              'espBackupCreated': False, 'deviceHeaderBackupCreated': False,
              'userApprovalRequiredBeforeInstallation': True, 'phoneOperations': False,
              'deviceWritten': False, 'automaticReboot': False, 'hardwareBootVerified': False}
    plan.write_text(json.dumps(result, indent=2) + '\n')
    print('Local installation plan prepared; no phone operations performed')


if __name__ == '__main__':
    main()
