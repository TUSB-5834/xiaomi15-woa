"""Prepare a verified append/header update for the owned R35 test WIM only."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import re

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--before', type=Path, required=True)
    parser.add_argument('--after', type=Path, required=True)
    parser.add_argument('--bcd', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--label', default='fix2')
    parser.add_argument('--no-device-header-backup', action='store_true',
                        help='Keep the old header locally without creating a backup file on the ESP')
    args = parser.parse_args()
    if not re.fullmatch(r'(?:fix|trace|fifo|dma|wlan)[0-9]+', args.label):
        raise ValueError('Use a candidate label such as trace3')
    before, after = args.before.resolve(strict=True), args.after.resolve(strict=True)
    old_receipt = json.loads((before / 'verification.json').read_text())
    new_receipt = json.loads((after / 'verification.json').read_text())
    old, new = before / 'boot.wim', after / 'boot.wim'
    if (sha(old) != old_receipt['wimSha256'] or sha(new) != new_receipt['wimSha256'] or
            new_receipt['sourceWimSha256'] != old_receipt['wimSha256'] or
            old_receipt['unchangedBinaries'] != new_receipt['unchangedBinaries']):
        raise ValueError('Require unchanged system binaries and verified WIM receipts')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    with old.open('rb') as a, new.open('rb') as b:
        old_header, header = a.read(208), b.read(208)
        if any(h[:8] != b'MSWIM\0\0\0' or struct.unpack_from('<I', h, 8)[0] != 208 for h in (old_header, header)):
            raise ValueError('Unexpected WIM header format')
        while chunk := a.read(1024 * 1024):
            if chunk != b.read(len(chunk)):
                raise ValueError('Update rewrote existing resources; append-only deployment refused')
        with (output / 'wim-tail.bin').open('wb') as tail:
            while chunk := b.read(1024 * 1024):
                tail.write(chunk)
    (output / 'wim-header.bin').write_bytes(header)
    (output / 'wim-before-header.bin').write_bytes(old_header)
    layout = json.loads((ROOT / 'storage.layout.json').read_text())
    receipt = {'label': args.label, 'beforeSha256': sha(old), 'afterSha256': sha(new), 'beforeBytes': old.stat().st_size,
               'afterBytes': new.stat().st_size, 'bcdSha256': sha(args.bcd),
               'headerBytes': 208, 'oldResourcesUnchanged': True,
               'tailBytes': (output / 'wim-tail.bin').stat().st_size,
               'headerSha256': sha(output / 'wim-header.bin'), 'tailSha256': sha(output / 'wim-tail.bin'),
               'deviceWritten': False, 'deviceHeaderBackup': not args.no_device_header_backup}
    script = '''#!/system/bin/sh
set -eu
cd /data/local/tmp/dada-touch-r35-@LABEL@-incoming
test "$(id -u)" = 0
test "$(getprop ro.product.device)" = dada
test "$(blockdev --getsize64 /dev/block/sda35)" = @ESP_BYTES@
sgdisk --print /dev/block/sda | grep -q "@DISK_GUID@"
sgdisk --info=35 /dev/block/sda | grep -q "@ESP_GUID@"
sgdisk --info=35 /dev/block/sda | grep -q "First sector: @ESP_START@ "
sgdisk --info=35 /dev/block/sda | grep -q "Last sector: @ESP_END@ "
sgdisk --info=36 /dev/block/sda | grep -q "@WINDOWS_GUID@"
sgdisk --info=37 /dev/block/sda | grep -q "@IOS_GUID@"
test "$(sha256sum wim-header.bin | cut -d " " -f 1)" = @HEADER_SHA@
test "$(sha256sum wim-tail.bin | cut -d " " -f 1)" = @TAIL_SHA@
mountpoint=/data/local/tmp/dada-touch-r35-@LABEL@-esp-write
mkdir -p "$mountpoint"
mount -t vfat -o rw /dev/block/sda35 "$mountpoint"
trap 'sync; umount "$mountpoint"' EXIT
target="$mountpoint/EFI/DADA/TOUCH-R35/boot.wim"
test "$(stat -c %s "$target")" = @BEFORE_BYTES@
test "$(sha256sum "$target" | cut -d " " -f 1)" = @BEFORE_SHA@
test "$(sha256sum "$mountpoint/EFI/Microsoft/Boot/BCD" | cut -d " " -f 1)" = @BCD_SHA@
@HEADER_BACKUP@
# Append all new resources before switching the header to the new metadata.
cat wim-tail.bin >> "$target"
sync
test "$(stat -c %s "$target")" = @AFTER_BYTES@
dd if=wim-header.bin of="$target" bs=208 count=1 conv=notrunc
sync
test "$(sha256sum "$target" | cut -d " " -f 1)" = @AFTER_SHA@
test "$(sha256sum "$mountpoint/EFI/Microsoft/Boot/BCD" | cut -d " " -f 1)" = @BCD_SHA@
echo DADA_TOUCH_R35_@LABEL_UPPER@_WIM_READBACK_VERIFIED_BCD_UNCHANGED
'''
    header_backup = '' if args.no_device_header_backup else '''backup="$mountpoint/EFI/DADA/TOUCH-R35/boot.wim.before-@LABEL@.header"
test ! -e "$backup"
dd if="$target" of="$backup" bs=208 count=1
sync'''
    script = script.replace('@HEADER_BACKUP@', header_backup)
    replacements = {'ESP_BYTES': layout['esp']['bytes'], 'DISK_GUID': layout['disk']['uniqueGuid'].upper(),
                    'ESP_GUID': layout['esp']['uniqueGuid'].upper(), 'ESP_START': layout['esp']['startLba'],
                    'ESP_END': layout['esp']['endLba'], 'WINDOWS_GUID': layout['windows']['uniqueGuid'].upper(),
                    'IOS_GUID': layout['preserve'][0]['uniqueGuid'].upper(),
                    'HEADER_SHA': receipt['headerSha256'], 'TAIL_SHA': receipt['tailSha256'],
                    'BEFORE_SHA': receipt['beforeSha256'], 'AFTER_SHA': receipt['afterSha256'],
                    'BEFORE_BYTES': receipt['beforeBytes'], 'AFTER_BYTES': receipt['afterBytes'], 'BCD_SHA': receipt['bcdSha256'],
                    'LABEL': args.label, 'LABEL_UPPER': args.label.upper()}
    for key, value in replacements.items():
        script = script.replace('@' + key + '@', str(value))
    (output / 'apply-delta.sh').write_text(script)
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
