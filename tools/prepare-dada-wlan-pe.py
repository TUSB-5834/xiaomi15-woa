"""Append a WLAN test payload to the verified touch PE; no device writes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import hivex

ROOT = Path(__file__).resolve().parent.parent
BASE_SHA = 'fa805dc905f5c9707abe874fa7961b493f972bd2ff6d770209bca974b3d85d06'


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def child(hive, node, name):
    try:
        return hive.node_get_child(node, name)
    except RuntimeError:
        return 0


def copy_node(source, src, destination, dst):
    values = []
    for v in source.node_values(src):
        kind, data = source.value_value(v)
        values.append({'key': source.value_key(v), 't': kind, 'value': data})
    destination.node_set_values(dst, values)
    for sub in source.node_children(src):
        target = destination.node_add_child(dst, source.node_name(sub))
        copy_node(source, sub, destination, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--bcd', type=Path, required=True)
    parser.add_argument('--signed', type=Path, required=True)
    parser.add_argument('--helpers', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--source-system', type=Path, required=True)
    parser.add_argument('--firmware', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if sha(args.base / 'boot.wim') != BASE_SHA:
        raise ValueError('Require the hardware-tested dma11 PE')
    signed = json.loads((args.signed / 'verification.json').read_text())
    for name, item in signed['files'].items():
        if sha(args.signed / name) != item['sha256']:
            raise ValueError('Signed WLAN package changed: ' + name)
    if not all(signed[k] for k in ['driverSignatureVerified', 'catalogSignatureVerified', 'catalogMembershipVerified']):
        raise ValueError('WLAN signatures are not verified')
    helpers = json.loads((args.helpers / 'verification.json').read_text())
    if helpers['publicCertificateSha256'] != signed['certificateSha256']:
        raise ValueError('Helper and package certificates differ')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    payload = output / 'DadaWlan'; payload.mkdir()
    shutil.copytree(args.signed / 'package', payload / 'driver')
    for name, item in helpers['outputs'].items():
        if sha(args.helpers / name) != item['sha256']:
            raise ValueError('Helper changed: ' + name)
        shutil.copyfile(args.helpers / name, payload / name)
    firmware = output / 'firmware'; firmware.mkdir()
    source_names = {'amss.bin': 'amss20.bin', 'board.bin': 'bd_o3.elf', 'm3.bin': 'phy_ucode20.elf',
                    'aux_ucode.bin': 'aux_ucode20.elf', 'tmel.bin': 'tmel_peach_20.elf',
                    'regdb.bin': 'regdb_xiaomi.bin', 'qdss_trace_config.bin': 'qdss_trace_config_v2.cfg'}
    for target, source in source_names.items():
        shutil.copyfile(args.firmware / source, firmware / target)
    tool = ROOT / 'environment/tools/usr/bin/wimlib-imagex'
    env = dict(os.environ, LD_LIBRARY_PATH=str(ROOT / 'environment/tools/usr/lib/x86_64-linux-gnu') + ':' +
               str(ROOT / 'environment/tools/lib/x86_64-linux-gnu'))
    calls = []

    def run(argv, input=None):
        r = subprocess.run(list(map(str, argv)), input=input, capture_output=True, env=env)
        calls.append({'argv': list(map(str, argv)), 'returncode': r.returncode,
                      'output': (r.stdout + r.stderr).decode(errors='replace')})
        (output / 'commands.json').write_text(json.dumps(calls, indent=2) + '\n')
        if r.returncode:
            raise RuntimeError(calls[-1]['output'])

    for folder in ['before', 'after', 'hives']:
        (output / folder).mkdir()
    protected = json.loads((args.base / 'verification.json').read_text())['unchangedBinaries']
    paths = ['/Windows/System32/ntoskrnl.exe', '/Windows/System32/Boot/winload.efi']
    paths += ['/Windows/System32/drivers/' + n for n in protected if n not in ['ntoskrnl.exe', 'winload.efi']]
    run([tool, 'extract', args.base / 'boot.wim', '1', *paths, '--dest-dir=' + str(output / 'before'), '--no-acls', '--quiet'])
    run([tool, 'extract', args.base / 'boot.wim', '1', '/Windows/System32/config/SYSTEM',
         '/Windows/System32/config/SOFTWARE', '/Windows/System32/startnet.cmd',
         '--dest-dir=' + str(output / 'hives'), '--no-acls', '--quiet'])
    system = hivex.Hivex(str(output / 'hives/SYSTEM'), write=True)
    source = hivex.Hivex(str(args.source_system))
    services = child(system, child(system, system.root(), 'ControlSet001'), 'Services')
    source_services = child(source, child(source, source.root(), 'ControlSet001'), 'Services')
    if not services or not source_services:
        raise ValueError('Missing service registry roots')
    added_services = []
    for name in ['WifiCx', 'NativeWifiP', 'WlanSvc', 'Wcmsvc', 'WinHttpAutoProxySvc']:
        if child(system, services, name):
            continue
        node = child(source, source_services, name)
        if not node:
            raise ValueError('Source service missing: ' + name)
        target = system.node_add_child(services, name)
        copy_node(source, node, system, target)
        system.node_set_value(target, {'key': 'Start', 't': 4, 'value': (3).to_bytes(4, 'little')})
        added_services.append(name)
    # The KMDF class loader resolves WifiCx through this registration, before
    # calling the client DriverEntry. Its service and SYS file alone are not enough.
    def descend(hive, path, create=False):
        node = hive.root()
        for name in path:
            found = child(hive, node, name)
            node = found or (hive.node_add_child(node, name) if create else 0)
            if not node:
                raise ValueError('Missing registry path: ' + '/'.join(path))
        return node

    class_path = ['ControlSet001', 'Control', 'Wdf', 'Kmdf']
    classes = descend(system, class_path, True)
    if not child(system, classes, 'WifiCx'):
        copy_node(source, descend(source, class_path + ['WifiCx']), system,
                  system.node_add_child(classes, 'WifiCx'))
    system.commit(str(output / 'SYSTEM'))
    software = hivex.Hivex(str(output / 'hives/SOFTWARE'), write=True)
    node = software.root()
    for name in ['Microsoft', 'Windows NT', 'CurrentVersion', 'Svchost']:
        node = child(software, node, name) or software.node_add_child(node, name)
    for group, additions in {'LocalSystemNetworkRestricted': ['WlanSvc'],
                             'LocalServiceNetworkRestricted': ['Wcmsvc'],
                             'LocalServiceHttp': ['WinHttpAutoProxySvc']}.items():
        try:
            v = software.node_get_value(node, group)
            kind, data = software.value_value(v)
            if kind != 7:
                raise ValueError('Invalid svchost group type')
            names = data.decode('utf-16le').rstrip('\0').split('\0')
        except RuntimeError:
            names = []
        names += [x for x in additions if x.lower() not in [y.lower() for y in names]]
        software.node_set_value(node, {'key': group, 't': 7, 'value': ('\0'.join(names) + '\0\0').encode('utf-16le')})
    software.commit(str(output / 'SOFTWARE'))
    start = (output / 'hives/startnet.cmd').read_bytes().decode('ascii')
    if 'goto :eof' not in start:
        raise ValueError('Unexpected touch startup script')
    (output / 'startnet.cmd').write_bytes(start.replace('goto :eof', 'call X:\\DadaWlan\\start.cmd\r\ngoto :eof', 1).encode('ascii'))
    startup = r'''@echo off
X:\DadaWlan\DadaESPPath.exe > X:\DadaWlan\esp.txt
if errorlevel 1 goto failed
set /p DADA_WLAN_ESP=<X:\DadaWlan\esp.txt
set "DADA_WLAN_LOG_BASE=%DADA_WLAN_ESP%EFI\DADA\TOUCH-R35\logs\BOOT-wlan1-%RANDOM%-%RANDOM%"
set DADA_WLAN_SEQUENCE=0
:next_log
set "DADA_WLAN_LOG=%DADA_WLAN_LOG_BASE%-%DADA_WLAN_SEQUENCE%"
if not exist "%DADA_WLAN_LOG%" goto new_log
set /a DADA_WLAN_SEQUENCE+=1 >nul
goto next_log
:new_log
mkdir "%DADA_WLAN_LOG%"
X:\DadaWlan\DadaWlanTraceSetup.exe > "%DADA_WLAN_LOG%\trace-setup.txt" 2>&1
start "" /b cmd /c X:\DadaWlan\watch.cmd
pnputil /add-driver X:\DadaWlan\driver\dada_wlan.inf /install > "%DADA_WLAN_LOG%\install.txt" 2>&1
pnputil /enum-devices /deviceid "ACPI\DADW7861" /drivers > "%DADA_WLAN_LOG%\pnp.txt" 2>&1
copy X:\Windows\inf\setupapi.dev.log "%DADA_WLAN_LOG%\setupapi.dev.log" >nul
sc start NativeWifiP > "%DADA_WLAN_LOG%\nativewifi.txt" 2>&1
sc start Wcmsvc > "%DADA_WLAN_LOG%\wcmsvc.txt" 2>&1
sc start WlanSvc > "%DADA_WLAN_LOG%\wlansvc.txt" 2>&1
netsh add helper wlancfg.dll > "%DADA_WLAN_LOG%\netsh-helper.txt" 2>&1
netsh wlan show interfaces > "%DADA_WLAN_LOG%\interfaces.private.txt" 2>&1
netsh wlan show drivers > "%DADA_WLAN_LOG%\drivers.txt" 2>&1
echo WLAN test: logs at %DADA_WLAN_LOG%
echo Run netsh wlan show networks to inspect scanning.
goto :eof
:failed
echo WLAN log path setup failed.
'''
    # Raw strings preserve cmd backslashes; use ordinary quoted assignments.
    startup = startup.replace(chr(92) * 2, chr(92)).replace(chr(92) + chr(34), chr(34))
    (payload / 'start.cmd').write_bytes(startup.replace('\n', '\r\n').encode('ascii'))
    watch = '@echo off\r\nfor /l %%N in (1,1,90) do (\r\n X:\\DadaWlan\\DadaWlanStatus.exe > "%DADA_WLAN_LOG%\\status-%%N.json"\r\n ping -n 2 127.0.0.1 >nul\r\n)\r\n'
    (payload / 'watch.cmd').write_bytes(watch.encode('ascii'))
    wim = output / 'boot.wim'; shutil.copyfile(args.base / 'boot.wim', wim)
    runtime = json.loads((args.runtime / 'manifest.json').read_text())
    if set(runtime['unresolved']) - {'ntoskrnl.exe'}:
        raise ValueError('Unresolved runtime imports')
    required_tools = {'/Windows/System32/sc.exe', '/Windows/System32/wlancfg.dll'}
    if not required_tools.issubset({item['sourcePath'] for item in runtime['files']}):
        raise ValueError('WLAN runtime bundle must include stock sc.exe and wlancfg.dll')
    commands = [f'add "{payload}" "/DadaWlan"',
                f'add "{firmware}" "/Windows/System32/drivers/dada-wlan"',
                f'add "{output / "SYSTEM"}" "/Windows/System32/config/SYSTEM"',
                f'add "{output / "SOFTWARE"}" "/Windows/System32/config/SOFTWARE"',
                f'add "{output / "startnet.cmd"}" "/Windows/System32/startnet.cmd"']
    for item in runtime['files']:
        commands.append(f'add "{args.runtime / item["local"]}" "{item["sourcePath"]}"')
    run([tool, 'update', wim, '1'], input=('\n'.join(commands) + '\n').encode())
    run([tool, 'verify', wim])
    run([tool, 'extract', wim, '1', *paths, '--dest-dir=' + str(output / 'after'), '--no-acls', '--quiet'])
    for name, digest in protected.items():
        if sha(output / 'before' / name) != digest or sha(output / 'after' / name) != digest:
            raise ValueError('Protected system binary changed: ' + name)
    shutil.copyfile(args.bcd, output / 'BCD')
    receipt = {'sourceWimSha256': BASE_SHA, 'wimSha256': sha(wim), 'wimBytes': wim.stat().st_size,
               'sourceBcdSha256': sha(args.bcd), 'candidateBcdSha256': sha(args.bcd),
               'unchangedBinaries': protected, 'signedSourceCommit': signed['sourceCommit'],
               'addedServices': added_services, 'runtimeFiles': runtime['files'],
               'firmwareFiles': {n: sha(firmware / n) for n in source_names},
               'deviceWritten': False, 'hardwareTested': False, 'touchPayloadPreserved': True}
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'wimSha256': receipt['wimSha256'], 'wimBytes': receipt['wimBytes'],
                      'runtimeFiles': len(runtime['files']), 'addedServices': added_services}, indent=2))


if __name__ == '__main__':
    main()
