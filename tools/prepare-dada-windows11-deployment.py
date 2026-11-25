"""Render the approved-in-a-later-step Android installer; do not contact the phone."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import uuid

ROOT = Path(__file__).resolve().parent.parent
BOOT_SHA = '8a90a96ce8a44c4c8f51eec61b0b41e961352c575ddd3faa265fc08e52cdf79b'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--pe', type=Path, required=True)
    args = parser.parse_args()
    candidate = args.candidate.resolve(strict=True)
    candidate.relative_to(ROOT / 'artifacts')
    receipt = json.loads((candidate / 'verification.json').read_text())
    layout = json.loads((ROOT / 'storage.layout.json').read_text())
    target = layout['windows']
    if (receipt['state'] != 'ready for approval' or not receipt['fullRoundTripVerified'] or
            receipt['deviceWritten'] or receipt['targetPartition'] != target or
            target['device'] != '/dev/block/sda36' or layout['disk']['sectorBytes'] != 4096 or
            target['bytes'] != (target['endLba'] - target['startLba'] + 1) * 4096):
        raise ValueError('Require the verified, uninstalled candidate for the current Windows partition')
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
    if sha(candidate / 'BCD') != receipt['bcd']['sha256'] or not receipt['bcd']['fallbackPreserved']:
        raise ValueError('Prepared BCD or fallback changed')
    pe = json.loads((args.pe / 'verification.json').read_text())
    if sha(args.pe / 'boot.wim') != pe['wimSha256']:
        raise ValueError('Current fallback PE changed')
    boot = ROOT / 'artifacts/dada-woa-r43/boot.img'
    if sha(boot) != BOOT_SHA:
        raise ValueError('Require the existing hardware-tested R43 boot image')
    script = candidate / 'install-on-android.sh'
    plan = candidate / 'installation-plan.json'
    if script.exists() or plan.exists():
        raise ValueError('Preserve the existing installation plan')
    for part in [layout['disk'], layout['esp'], target, *layout['preserve']]:
        uuid.UUID(part['uniqueGuid'])
    esp = layout['esp']
    ios = layout['preserve'][0]
    if ios['device'] != '/dev/block/sda37':
        raise ValueError('Require the recorded iOS partition identity')
    replacements = {
        'DISK_BYTES': layout['disk']['bytes'], 'DISK_GUID': layout['disk']['uniqueGuid'],
        'ESP_BYTES': esp['bytes'], 'ESP_GUID': esp['uniqueGuid'],
        'ESP_TYPE': esp['typeGuid'], 'WINDOWS_TYPE': target['typeGuid'], 'IOS_TYPE': ios['typeGuid'],
        'ESP_START': esp['startLba'], 'ESP_END': esp['endLba'],
        'WINDOWS_BYTES': target['bytes'], 'WINDOWS_GUID': target['uniqueGuid'],
        'WINDOWS_START': target['startLba'], 'WINDOWS_END': target['endLba'],
        'IOS_GUID': ios['uniqueGuid'], 'IOS_START': ios['startLba'], 'IOS_END': ios['endLba'],
        'PACKAGE_SHA': receipt['packageSha256'], 'IMAGE_SHA': receipt['imageSha256'],
        'OLD_BCD_SHA': receipt['bcd']['sourceSha256'], 'NEW_BCD_SHA': receipt['bcd']['sha256'],
        'PE_SHA': pe['wimSha256'], 'BACKUP_GPT_START': layout['disk']['bytes'] // 4096 - 5,
    }
    template = (ROOT / 'tools/windows11/install-on-android.sh.in').read_text()
    for name, value in replacements.items():
        template = template.replace('@' + name + '@', str(value))
    if re.search(r'@[A-Z_]+@', template):
        raise ValueError('Unresolved installer variable')
    script.write_text(template)
    result = {'state': 'prepared locally; awaiting user installation approval',
              'targetPartition': target, 'imageSha256': receipt['imageSha256'],
              'packageSha256': receipt['packageSha256'], 'packageBytes': receipt['packageBytes'],
              'bootImage': str(boot), 'bootImageSha256': BOOT_SHA, 'bcd': receipt['bcd'],
              'installerSha256': sha(script), 'fallbackPeSha256': pe['wimSha256'],
              'writes': ['Replace only /dev/block/sda36 with the verified NTFS image',
                         'Replace the ESP BCD after NTFS readback verification'],
              'preserves': ['Android', 'iOS', 'GPT GUIDs and partition boundaries',
                            'ESP touch/WLAN test PE and other EFI binaries'],
              'espBackupCreated': False, 'deviceHeaderBackupCreated': False,
              'userApprovalRequiredBeforeInstallation': True, 'phoneOperations': False,
              'deviceWritten': False, 'automaticReboot': False, 'hardwareBootVerified': False}
    plan.write_text(json.dumps(result, indent=2) + '\n')
    print('Local installation plan prepared; no phone operations performed')


if __name__ == '__main__':
    main()
