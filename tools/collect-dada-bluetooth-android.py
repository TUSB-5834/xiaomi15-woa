"""Read dada's Bluetooth firmware and address evidence through an authorized ADB session."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--serial', help='Already connected ADB serial, including wireless host:port')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    adb = ['adb'] + (['-s', args.serial] if args.serial else [])

    def read(command, root=False):
        remote = ['su', '-c', command] if root else [command]
        result = subprocess.run(adb + ['exec-out'] + remote, capture_output=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors='replace'))
        return result.stdout

    product = read('getprop ro.product.device').decode().strip()
    if product != 'dada':
        raise ValueError('Expected dada, found ' + product)
    if read('id -u', True).strip() != b'0':
        raise ValueError('Root access is required to read vendor firmware and persist address evidence')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    output.chmod(0o700)
    search = "find -L /vendor/firmware /vendor/firmware_mnt/image /vendor/bt_firmware/image /odm/firmware /mnt/vendor/persist /persist -type f 2>/dev/null"
    paths = read(search + ' ; true', True).decode().splitlines()
    firmware, evidence = [], []
    for path in paths:
        name = Path(path).name.lower()
        if name.startswith(('brh', 'hsp', 'tmel_peach')):
            firmware.append(path)
        elif ('bluetooth' in path.lower() or name in ('bt_nv.bin', '.bt_nv.bin', 'bt_mac', 'bdaddr')):
            evidence.append(path)
    files = {}
    for group, names in [('firmware', firmware), ('address-evidence.private', evidence)]:
        directory = output / group
        directory.mkdir()
        for index, path in enumerate(names):
            # Never interpolate untrusted filenames into an executable shell expression.
            quoted = "'" + path.replace("'", "'\\''") + "'"
            data = read('cat ' + quoted, True)
            target = directory / (str(index) + '-' + Path(path).name)
            target.write_bytes(data)
            target.chmod(0o600)
            files[str(target.relative_to(output))] = {'androidPath': path, 'bytes': len(data),
                                                     'sha256': hashlib.sha256(data).hexdigest()}
    for name, command in [('properties.private.txt', 'getprop'),
                          ('bluetooth-manager.private.txt', 'dumpsys bluetooth_manager'),
                          ('bluetooth-settings.private.txt', 'settings get secure bluetooth_address'),
                          ('bluetooth-config.private.txt', 'cat /data/misc/bluedroid/bt_config.conf /data/misc/bluetooth/bt_config.conf 2>/dev/null; true')]:
        target = output / name
        target.write_bytes(read(command, True))
        target.chmod(0o600)
    manifest = {'product': product, 'files': files, 'firmwareCount': len(firmware),
                'devicePartitionsWritten': False, 'bluetoothStateChanged': False}
    (output / 'inventory.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'output': str(output), 'firmwareCount': len(firmware),
                      'addressEvidenceCount': len(evidence)}, indent=2))


if __name__ == '__main__':
    main()
