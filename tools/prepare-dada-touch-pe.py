"""Prepare a separate test PE WIM and BCD entry, preserving the working PE."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import uuid
import re

import hivex
import prepare_dada_esp_bcd as bcd

ROOT = Path(__file__).resolve().parent.parent
BASE_HASH = '77ea5ad74d615a73f16890386239c90a0a2f802622b2396a1e3603e8e582074e'
KERNEL_HASH = 'db0c8b367c1927eb4d39d922cb54da4621e9b3c241e2655d33c5ecd46719aa13'
TEST_GUID = '{' + str(uuid.uuid5(uuid.NAMESPACE_URL, 'dada-woa-touch-r35')) + '}'
TEST_WIM_PATH = '\\EFI\\DADA\\TOUCH-R35\\boot.wim'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-wim', type=Path, required=True)
    parser.add_argument('--base-bcd', type=Path, required=True)
    parser.add_argument('--signed', type=Path, required=True)
    parser.add_argument('--helpers', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reuse-test-bcd', action='store_true')
    parser.add_argument('--run-label', default='')
    args = parser.parse_args()
    if args.run_label and not re.fullmatch(r'[a-zA-Z0-9-]+', args.run_label):
        raise ValueError('Use a simple experiment label, such as trace3')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    source_wim_hash = sha(args.base_wim)
    if source_wim_hash not in (BASE_HASH, 'c34fdbabc5623811f536ae4073a2c0371a776a9e907c983626d2059ad100b3d4',
                              'c3d2a101a8f6928a6bbe48fb71d4b466e385ea920c0e98a10c97d26462b7509f',
                              'a9e2c54c7bba9890a66e0ce7237ae371723b895912597f010c898d46893760a9',
                              '86fe864ef1a3c93f2a14ea0d36eedbd119efdfd1c4e525ea054b6ab1b6300283',
                              '158122938de91e2f6e13fd0e7a8f4dd1a6ef874dd5d93d7aa15e24e019c712cf',
                              'bafa76ea79d3a4f1a7bb0eebac61dcc1fb101ade1e808b39a1166689deee0184',
                              '3c1ce5a00c84e528b02cb1eac1dafb29f1a6b6506df8e9f3f1012740d77f9edd',
                              '491acf9d5505a7e26e2fb9f34da4d2c1520c43e685aeac33f59c2748797cda4d',
                              '5884cf91d9aeff55aeb911e709b0f35dca6840d6ee9780bc497322e2ab964215',
                              'db9ea9ab0ad67075a8e853013f0df649f65c0619dca2a888f3e105d707d22b37',
                              'fa805dc905f5c9707abe874fa7961b493f972bd2ff6d770209bca974b3d85d06'):
        raise ValueError('Require the previously working 26100.9457 PE')
    signed = json.loads((args.signed / 'verification.json').read_text())
    for name, item in signed['files'].items():
        if sha(args.signed / name) != item['sha256']:
            raise ValueError('Signed package changed: ' + name)
    if not all(signed[key] for key in ('driverSignatureVerified', 'catalogSignatureVerified', 'catalogMembershipVerified')):
        raise ValueError('Require verified test signatures')
    helpers = json.loads((args.helpers / 'verification.json').read_text())
    if helpers['publicCertificateSha256'] != signed['certificateSha256']:
        raise ValueError('Certificate helper identity differs')
    for name, item in helpers['outputs'].items():
        if sha(args.helpers / name) != item['sha256']:
            raise ValueError('Helper changed: ' + name)
    output.mkdir(parents=True, exist_ok=False)
    payload = output / 'DadaTouch'
    payload.mkdir()
    shutil.copytree(args.signed / 'package', payload / 'driver')
    old_driver = ROOT / 'artifacts/dada-touch-signed-r35/package/dada_touch.sys'
    if 'DadaTouchLoadCheck.exe' in helpers['outputs']:
        shutil.copyfile(old_driver, payload / 'old-driver.sys')
    for name in helpers['outputs']:
        shutil.copyfile(args.helpers / name, payload / name)
    watch = ('@echo off\r\nfor /l %%N in (1,1,60) do (\r\n'
             ' X:\\DadaTouch\\DadaTouchStatus.exe > "%DADA_TOUCH_LOG%\\status-%%N.json"\r\n'
             ' ping -n 3 127.0.0.1 >nul\r\n)\r\n')
    (payload / 'watch.cmd').write_bytes(watch.encode('ascii'))
    startup = ('@echo off\r\nwpeinit\r\n'
               'set "DADA_TOUCH_LOG=X:\\DadaTouch\\logs"\r\n'
               'mkdir "%DADA_TOUCH_LOG%"\r\n'
               'X:\\DadaTouch\\DadaESPPath.exe > X:\\DadaTouch\\esp.txt\r\n'
               'if errorlevel 1 goto local_log\r\n'
               'set /p DADA_ESP=<X:\\DadaTouch\\esp.txt\r\n'
               'if not exist "%DADA_ESP%EFI\\DADA\\TOUCH-R35\\boot.wim" goto local_log\r\n'
               'set "DADA_TOUCH_LOG_BASE=%DADA_ESP%EFI\\DADA\\TOUCH-R35\\logs\\BOOT-%RANDOM%-%RANDOM%"\r\n'
               'set "DADA_TOUCH_LOG_SEQUENCE=0"\r\n'
               ':next_log\r\n'
               'set "DADA_TOUCH_LOG=%DADA_TOUCH_LOG_BASE%-%DADA_TOUCH_LOG_SEQUENCE%"\r\n'
               'if not exist "%DADA_TOUCH_LOG%" goto new_log\r\n'
               'set /a DADA_TOUCH_LOG_SEQUENCE+=1 >nul\r\n'
               'goto next_log\r\n'
               ':new_log\r\n'
               'mkdir "%DADA_TOUCH_LOG%"\r\n'
               ':local_log\r\n'
               'if exist X:\\DadaTouch\\DadaTouchLoadCheck.exe X:\\DadaTouch\\DadaTouchLoadCheck.exe > "%DADA_TOUCH_LOG%\\load-before-cert.txt" 2>&1\r\n'
               'X:\\DadaTouch\\DadaDiagBootstrap.exe > "%DADA_TOUCH_LOG%\\certificate.txt" 2>&1\r\n'
               'if errorlevel 1 goto failed\r\n'
               'if exist X:\\DadaTouch\\DadaTouchDriverProbe.exe X:\\DadaTouch\\DadaTouchDriverProbe.exe --setup > "%DADA_TOUCH_LOG%\\trace-setup-before-install.txt" 2>&1\r\n'
               'if exist X:\\DadaTouch\\DadaTouchLoadCheck.exe X:\\DadaTouch\\DadaTouchLoadCheck.exe > "%DADA_TOUCH_LOG%\\load-after-cert.txt" 2>&1\r\n'
               'pnputil /add-driver X:\\DadaTouch\\driver\\dada_touch.inf /install > "%DADA_TOUCH_LOG%\\install.txt" 2>&1\r\n'
               'if not errorlevel 1 goto capture\r\n'
               'drvload X:\\DadaTouch\\driver\\dada_touch.inf > "%DADA_TOUCH_LOG%\\drvload.txt" 2>&1\r\n'
               ':capture\r\n'
               'if not exist X:\\DadaTouch\\DadaTouchDriverProbe.exe goto pnp_capture\r\n'
               'X:\\DadaTouch\\DadaTouchDriverProbe.exe --setup > "%DADA_TOUCH_LOG%\\trace-setup.txt" 2>&1\r\n'
               'if errorlevel 1 goto pnp_capture\r\n'
               'X:\\DadaTouch\\DadaTouchDriverProbe.exe > "%DADA_TOUCH_LOG%\\native-load.txt" 2>&1\r\n'
               'set "DADA_TOUCH_PROBE_EXIT=%errorlevel%"\r\n'
               'if "%DADA_TOUCH_PROBE_EXIT%"=="2" pnputil /restart-device "ACPI\\DAD3910\\0" > "%DADA_TOUCH_LOG%\\restart.txt" 2>&1\r\n'
               ':pnp_capture\r\n'
               'pnputil /enum-devices /deviceid "ACPI\\DAD3910" /drivers > "%DADA_TOUCH_LOG%\\pnp.txt" 2>&1\r\n'
               'X:\\DadaTouch\\DadaTouchStatus.exe > "%DADA_TOUCH_LOG%\\status-before.json"\r\n'
               'copy X:\\Windows\\inf\\setupapi.dev.log "%DADA_TOUCH_LOG%\\setupapi.dev.log" >nul\r\n'
               'wevtutil qe Microsoft-Windows-CodeIntegrity/Operational /f:text > "%DADA_TOUCH_LOG%\\codeintegrity.txt" 2>&1\r\n'
               'start "" /b cmd /c X:\\DadaTouch\\watch.cmd\r\n'
               'echo Touch R35: try tapping and dragging on the screen for 30 seconds.\r\n'
               'echo Driver load and hardware support still require verification.\r\n'
               'echo Logs: %DADA_TOUCH_LOG%\r\n'
               'goto :eof\r\n'
               ':failed\r\necho Touch certificate helper failed; see %DADA_TOUCH_LOG%\\certificate.txt\r\n')
    if args.run_label:
        startup = startup.replace('logs\\BOOT-', 'logs\\BOOT-' + args.run_label + '-')
    (output / 'startnet.cmd').write_bytes(startup.encode('ascii'))
    kit = ROOT / 'environment/tools'
    tool = kit / 'usr/bin/wimlib-imagex'
    env = dict(os.environ, LD_LIBRARY_PATH=str(kit / 'usr/lib/x86_64-linux-gnu') + ':' + str(kit / 'lib/x86_64-linux-gnu'))
    commands = []

    def run(argv, input=None):
        result = subprocess.run(list(map(str, argv)), input=input, capture_output=True, env=env)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': (result.stdout + result.stderr).decode(errors='replace')})
        (output / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(commands[-1]['output'])

    paths = ['/Windows/System32/ntoskrnl.exe', '/Windows/System32/Boot/winload.efi']
    paths += ['/Windows/System32/drivers/' + name for name in
              ('storufs.sys', 'USBXHCI.SYS', 'USBHUB3.SYS', 'Ucx01000.sys',
               'hidclass.sys', 'mshidkmdf.sys', 'Wdf01000.sys')]
    for label in ('before', 'after'):
        (output / label).mkdir()
    run([tool, 'extract', args.base_wim, '1', *paths, '--dest-dir=' + str(output / 'before'), '--no-acls'])
    if sha(output / 'before/ntoskrnl.exe') != KERNEL_HASH:
        raise ValueError('Kernel whitelist differs')
    wim = output / 'boot.wim'
    shutil.copyfile(args.base_wim, wim)
    updates = ('add "' + str(payload) + '" "/DadaTouch"\n' +
               'add "' + str(output / 'startnet.cmd') + '" "/Windows/System32/startnet.cmd"\n')
    run([tool, 'update', wim, '1'], updates.encode())
    run([tool, 'verify', wim])
    run([tool, 'extract', wim, '1', *paths, '/Windows/System32/startnet.cmd',
         '--dest-dir=' + str(output / 'after'), '--no-acls'])
    unchanged = {}
    for path in paths:
        name = Path(path).name
        if sha(output / 'before' / name) != sha(output / 'after' / name):
            raise ValueError('Critical PE binary changed: ' + name)
        unchanged[name] = sha(output / 'after' / name)
    if (output / 'after/startnet.cmd').read_bytes() != (output / 'startnet.cmd').read_bytes():
        raise ValueError('Startup injection differs')
    hive = hivex.Hivex(str(args.base_bcd.resolve()), write=True)
    before = bcd.snapshot(hive)
    objects = hive.node_get_child(hive.root(), 'Objects')
    existing_test = hive.node_get_child(objects, TEST_GUID)
    if existing_test and not args.reuse_test_bcd:
        raise ValueError('Preserve an existing touch entry')

    def clone(source, destination):
        for value in hive.node_values(source):
            kind, data = hive.value_value(value)
            hive.node_set_value(destination, {'key': hive.value_key(value), 't': kind, 'value': data})
        for child in hive.node_children(source):
            clone(child, hive.node_add_child(destination, hive.node_name(child)))

    if not existing_test:
        clone(hive.node_get_child(objects, bcd.LOADER), hive.node_add_child(objects, TEST_GUID))
    changes = {}

    def set_element(guid, element, kind, value):
        parent = hive.node_get_child(hive.node_get_child(objects, guid), 'Elements')
        node = hive.node_get_child(parent, element) or hive.node_add_child(parent, element)
        hive.node_set_value(node, {'key': 'Element', 't': kind, 'value': value})
        changes[guid, element] = (kind, value)

    layout = json.loads((ROOT / 'storage.layout.json').read_text())
    esp = bcd.qualified_partition(layout['disk']['uniqueGuid'], layout['esp']['uniqueGuid'])
    template = before[bcd.LOADER, '11000001'][1]
    parent = bytes(16) + template[68:140]
    if bcd.decode_partition(parent)['partitionGuid'] != layout['windows']['uniqueGuid']:
        raise ValueError('Original PE entry no longer uses the recorded Windows partition')
    device = bcd.ramdisk_device(template, esp, TEST_WIM_PATH)
    for element in ('11000001', '21000001'):
        set_element(TEST_GUID, element, 3, device)
    set_element(TEST_GUID, '12000004', 1, 'Dada Touch R35 test PE\0'.encode('utf-16le'))
    set_element(TEST_GUID, '16000049', 3, b'\1')
    set_element(bcd.BOOTMGR, '23000003', 1, (TEST_GUID + '\0').encode('utf-16le'))
    order = before[bcd.BOOTMGR, '24000001'][1].decode('utf-16le').rstrip('\0').split('\0')
    order = [guid for guid in order if guid != TEST_GUID]
    set_element(bcd.BOOTMGR, '24000001', 7, ('\0'.join([TEST_GUID, *order]) + '\0\0').encode('utf-16le'))
    set_element(bcd.BOOTMGR, '25000004', 3, struct.pack('<Q', 15))
    destination = output / 'BCD'
    hive.commit(str(destination))
    after = bcd.snapshot(hivex.Hivex(str(destination)))
    if any(after[key] != value for key, value in before.items() if key not in changes):
        raise ValueError('Original BCD elements unexpectedly changed')
    if any(after[key] != value for key, value in changes.items()):
        raise ValueError('Candidate BCD differs from requested values')
    receipt = {'sourceWimSha256': source_wim_hash, 'sourceBcdSha256': sha(args.base_bcd),
               'wimSha256': sha(wim), 'wimBytes': wim.stat().st_size, 'candidateBcdSha256': sha(destination),
               'testGuid': TEST_GUID, 'testWimPath': TEST_WIM_PATH,
               'testWimPartitionGuid': layout['esp']['uniqueGuid'],
               'originalLoaderGuid': bcd.LOADER, 'originalLoaderUnchanged': True,
               'testSigningOnlyOnTestEntry': True, 'unchangedBinaries': unchanged,
               'signedSourceCommit': signed['sourceCommit'], 'deviceWritten': False,
               'driverLoaded': False, 'hardwareTested': False}
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    # Run only after transferring these three files with system adb. Every
    # device write is restricted to this owned ESP path and the backed-up BCD.
    script = '''#!/system/bin/sh
set -eu
cd /data/local/tmp/dada-touch-r35-incoming
test "$(id -u)" = 0
test "$(getprop ro.product.device)" = dada
test "$(blockdev --getsize64 /dev/block/sda35)" = @ESP_BYTES@
sgdisk --print /dev/block/sda | grep -q "@DISK_GUID@"
sgdisk --info=35 /dev/block/sda | grep -q "@ESP_GUID@"
sgdisk --info=35 /dev/block/sda | grep -q "First sector: @ESP_START@ "
sgdisk --info=35 /dev/block/sda | grep -q "Last sector: @ESP_END@ "
sgdisk --info=36 /dev/block/sda | grep -q "@WINDOWS_GUID@"
sgdisk --info=37 /dev/block/sda | grep -q "@IOS_GUID@"
test "$(sha256sum boot.wim | cut -d " " -f 1)" = @WIM_SHA@
test "$(sha256sum BCD | cut -d " " -f 1)" = @BCD_SHA@
mountpoint=/data/local/tmp/dada-touch-r35-esp-write
mkdir -p "$mountpoint"
mount -t vfat -o rw /dev/block/sda35 "$mountpoint"
trap 'sync; umount "$mountpoint"' EXIT
target="$mountpoint/EFI/DADA/TOUCH-R35"
test ! -e "$target"
test "$(sha256sum "$mountpoint/EFI/Microsoft/Boot/BCD" | cut -d " " -f 1)" = @SOURCE_BCD_SHA@
test "$(df -k "$mountpoint" | tail -n 1 | awk '{print $4}')" -gt @REQUIRED_KB@
mkdir -p "$target"
cp "$mountpoint/EFI/Microsoft/Boot/BCD" "$target/BCD-before"
test "$(sha256sum "$target/BCD-before" | cut -d " " -f 1)" = @SOURCE_BCD_SHA@
cp boot.wim "$target/boot.wim"
sync
test "$(sha256sum "$target/boot.wim" | cut -d " " -f 1)" = @WIM_SHA@
cp BCD "$target/BCD-test"
cp BCD "$mountpoint/EFI/Microsoft/Boot/BCD.dada-touch-r35-new"
test "$(sha256sum "$mountpoint/EFI/Microsoft/Boot/BCD.dada-touch-r35-new" | cut -d " " -f 1)" = @BCD_SHA@
sync
mv "$mountpoint/EFI/Microsoft/Boot/BCD.dada-touch-r35-new" "$mountpoint/EFI/Microsoft/Boot/BCD"
sync
test "$(sha256sum "$mountpoint/EFI/Microsoft/Boot/BCD" | cut -d " " -f 1)" = @BCD_SHA@
echo DADA_TOUCH_R35_WIM_AND_BCD_READBACK_VERIFIED
'''
    replacements = {'ESP_BYTES': layout['esp']['bytes'], 'DISK_GUID': layout['disk']['uniqueGuid'].upper(),
                    'ESP_GUID': layout['esp']['uniqueGuid'].upper(), 'ESP_START': layout['esp']['startLba'],
                    'ESP_END': layout['esp']['endLba'], 'WINDOWS_GUID': layout['windows']['uniqueGuid'].upper(),
                    'IOS_GUID': layout['preserve'][0]['uniqueGuid'].upper(),
                    'WIM_SHA': receipt['wimSha256'], 'BCD_SHA': receipt['candidateBcdSha256'],
                    'SOURCE_BCD_SHA': receipt['sourceBcdSha256'], 'REQUIRED_KB': (receipt['wimBytes'] + 10485760) // 1024}
    for key, value in replacements.items():
        script = script.replace('@' + key + '@', str(value))
    (output / 'apply-esp.sh').write_text(script)
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
