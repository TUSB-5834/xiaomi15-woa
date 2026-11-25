"""Append a verified touch SMMU broker and WLAN client to the existing test PE."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import struct
import hivex

ROOT = Path(__file__).resolve().parent.parent
CERTIFICATE_SHA = '1ad9f495705f1332d08254cca9249d873e1552bd4df5f26d0679c406f8fee9a0'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_factory_mac(path):
    # Android persist data is device-specific and must stay in local artifacts.
    data = path.read_bytes()
    if not re.fullmatch(rb'wlan0=[0-9a-fA-F]{12}', data):
        raise ValueError('Require Android persist wlan0=12 hexadecimal digits')
    mac = bytes.fromhex(data[6:].decode('ascii'))
    if not any(mac) or mac[0] & 1:
        raise ValueError('Factory WLAN address must be nonzero unicast')
    return mac


def register_factory_mac(system, mac):
    from native_wifi_registry import descend, registry_values, values
    before = registry_values(system)
    node = descend(system, 'ControlSet001/Services/dada_wlan/Parameters', create=True)
    existing = values(system, node).get('FactoryMacAddress')
    if existing is not None and existing != (3, mac):
        raise ValueError('Existing WLAN factory address differs; preserve the current hive')
    system.node_set_value(node, {'key': 'FactoryMacAddress', 't': 3, 'value': mac})
    after = registry_values(system)
    if any(after.get(key) != value for key, value in before.items()):
        raise ValueError('Factory WLAN registration changed an existing registry value')
    return {'existingRegistryValuesUnchanged': True, 'registryValuesAdded': len(after) - len(before),
            'source': 'Android persist wlan_mac.bin', 'macPublished': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--touch', type=Path, required=True)
    parser.add_argument('--wlan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--label', default='wlan6')
    parser.add_argument('--audit-only', action='store_true')
    parser.add_argument('--defer-esp-logs', action='store_true',
                        help='Start ESP logging only after wpeinit completes')
    parser.add_argument('--network-startup-base', type=Path,
                        help='Verified full WLAN PE supplying start.cmd when leaving audit mode')
    parser.add_argument('--delay-helpers', type=Path,
                        help='Verified helpers supplying DadaWlanDelay.exe for network-independent sampling')
    parser.add_argument('--native-wifi-system', type=Path,
                        help='Stock SYSTEM hive supplying native Wi-Fi filter registration')
    parser.add_argument('--runtime-additions', type=Path,
                        help='Verified stock DLL bundle supplying registry-loaded WLAN components')
    parser.add_argument('--factory-mac-file', type=Path,
                        help='Local Android persist wlan_mac.bin supplying the genuine device address')
    args = parser.parse_args()
    factory_mac = read_factory_mac(args.factory_mac_file) if args.factory_mac_file else None
    if not re.fullmatch(r'wlan[0-9]+', args.label):
        raise ValueError('Use a WLAN test label')
    previous = json.loads((args.base / 'verification.json').read_text())
    if previous.get('auditOnly') and not args.audit_only and not args.network_startup_base:
        raise ValueError('Full WLAN runtime requires a base with networking startup')
    if sha(args.base / 'boot.wim') != previous['wimSha256']:
        raise ValueError('Base WLAN test PE changed')
    network_template = None
    if args.network_startup_base:
        if args.audit_only:
            raise ValueError('Networking startup cannot be restored in audit mode')
        network_template = json.loads((args.network_startup_base / 'verification.json').read_text())
        if (network_template.get('auditOnly') or
                sha(args.network_startup_base / 'boot.wim') != network_template['wimSha256'] or
                network_template['unchangedBinaries'] != previous['unchangedBinaries']):
            raise ValueError('Require a verified full WLAN template with identical system binaries')
    packages = {}
    additions = {}
    runtime_added = {}
    if args.runtime_additions:
        runtime = json.loads((args.runtime_additions / 'verification.json').read_text())
        for path, info in runtime['files'].items():
            if path not in ('/Windows/System32/wcmcsp.dll', '/Windows/System32/wfdprov.dll',
                            '/Windows/System32/WcnEapAuthProxy.dll',
                            '/Windows/System32/TetheringIeProvider.dll', '/Windows/System32/WiFiDisplay.dll',
                            '/Windows/System32/WiFiNetworkManager.dll', '/Windows/System32/dusmapi.dll',
                            '/Windows/System32/wlgpclnt.dll', '/Windows/System32/EmbeddedModeSvcAPI.dll',
                            '/Windows/System32/SystemEventsBrokerClient.dll', '/Windows/System32/l2gpstore.dll',
                            '/Windows/System32/BiWinrt.dll', '/Windows/System32/twinapi.appcore.dll',
                            '/Windows/System32/wwapi.dll'):
                raise ValueError('Unexpected WLAN runtime addition')
            file = args.runtime_additions / info['local']
            if sha(file) != info['sha256']:
                raise ValueError('Stock WLAN runtime component changed: ' + path)
            additions[path] = file
            runtime_added[path] = info['sha256']
    delay_helper_sha = None
    service_helper_sha = None
    runtime_probe_sha = None
    if args.delay_helpers:
        helper_receipt = json.loads((args.delay_helpers / 'verification.json').read_text())
        helper = args.delay_helpers / 'DadaWlanDelay.exe'
        delay_helper_sha = sha(helper)
        if helper_receipt['outputs']['DadaWlanDelay.exe']['sha256'] != delay_helper_sha:
            raise ValueError('Collector delay helper changed')
        image = helper.read_bytes()
        pe = struct.unpack_from('<I', image, 0x3c)[0]
        if image[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', image, pe + 4)[0] != 0xaa64:
            raise ValueError('Require an ARM64 collector delay helper')
        additions['/DadaWlan/DadaWlanDelay.exe'] = helper
        service_helper = args.delay_helpers / 'DadaWlanServiceStart.exe'
        if service_helper.is_file():
            service_helper_sha = sha(service_helper)
            if helper_receipt['outputs']['DadaWlanServiceStart.exe']['sha256'] != service_helper_sha:
                raise ValueError('WLAN dependency service helper changed')
            additions['/DadaWlan/DadaWlanServiceStart.exe'] = service_helper
        runtime_probe = args.delay_helpers / 'DadaWlanRuntimeProbe.exe'
        if runtime_probe.is_file():
            runtime_probe_sha = sha(runtime_probe)
            if helper_receipt['outputs']['DadaWlanRuntimeProbe.exe']['sha256'] != runtime_probe_sha:
                raise ValueError('WLAN runtime probe changed')
            additions['/DadaWlan/DadaWlanRuntimeProbe.exe'] = runtime_probe
    if args.native_wifi_system and not service_helper_sha:
        raise ValueError('Native Wi-Fi registration requires the verified service-start helper')
    for component, source in [('DadaTouch', args.touch), ('DadaWlan', args.wlan)]:
        receipt = json.loads((source / 'verification.json').read_text())
        if receipt['certificateSha256'] != CERTIFICATE_SHA or not all(receipt[key] for key in
                ['driverSignatureVerified', 'catalogSignatureVerified', 'catalogMembershipVerified']):
            raise ValueError('Require the verified package and existing PE test certificate')
        for name, info in receipt['files'].items():
            if sha(source / name) != info['sha256']:
                raise ValueError('Signed package changed: ' + name)
            if name.startswith('package/'):
                additions['/' + component + '/driver/' + Path(name).name] = source / name
        packages[component] = receipt
    build_path = Path(packages['DadaWlan']['sourceBuildReceipt'])
    if sha(build_path) != packages['DadaWlan']['sourceBuildReceiptSha256']:
        raise ValueError('Signed WLAN build receipt changed')
    build = json.loads(build_path.read_text())
    if bool(build.get('auditOnly')) != args.audit_only:
        raise ValueError('WLAN driver build mode does not match the requested PE mode')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    tool = ROOT / 'environment/tools/usr/bin/wimlib-imagex'
    env = dict(os.environ, LD_LIBRARY_PATH=str(ROOT / 'environment/tools/usr/lib/x86_64-linux-gnu') + ':' +
               str(ROOT / 'environment/tools/lib/x86_64-linux-gnu'))
    calls = []

    def run(argv, data=None):
        result = subprocess.run(list(map(str, argv)), input=data, capture_output=True, env=env)
        calls.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                      'output': (result.stdout + result.stderr).decode(errors='replace')})
        (output / 'commands.json').write_text(json.dumps(calls, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(calls[-1]['output'])

    def resources(wim):
        listing = subprocess.check_output([str(tool), 'dir', str(wim), '1', '--detailed'], env=env).decode()
        result = {}
        for block in re.split(r'^-{10,}$', listing, flags=re.M):
            path = re.search(r'^Full Path\s*= "(.+)"$', block, re.M)
            digest = re.search(r'^\s*Hash\s*= 0x([0-9a-fA-F]{40})$', block, re.M)
            if path and digest:
                result[path.group(1)] = digest.group(1)
        if len(result) < 100:
            raise ValueError('Unexpected WIM resource listing')
        return result

    before = resources(args.base / 'boot.wim')
    script_paths = ['/Windows/System32/startnet.cmd'] + ['/DadaWlan/' + name for name in
                    ['start.cmd', 'initialize.cmd', 'early-watch.cmd', 'touch-start.cmd']]
    if args.delay_helpers:
        script_paths += ['/DadaWlan/watch.cmd', '/DadaTouch/watch.cmd']
    (output / 'before').mkdir()
    extra_paths = ['/Windows/System32/config/SYSTEM'] if args.audit_only or args.native_wifi_system or factory_mac else []
    run([tool, 'extract', args.base / 'boot.wim', '1', *script_paths, *extra_paths,
         '--dest-dir=' + str(output / 'before'), '--preserve-dir-structure', '--no-acls', '--quiet'])
    if network_template:
        (output / 'network-template').mkdir()
        run([tool, 'extract', args.network_startup_base / 'boot.wim', '1', '/DadaWlan/start.cmd',
             '--dest-dir=' + str(output / 'network-template'), '--no-acls', '--quiet'])
    scripts = output / 'scripts'
    scripts.mkdir()
    for path in script_paths:
        local_name = 'touch-watch.cmd' if path == '/DadaTouch/watch.cmd' else Path(path).name
        file = scripts / local_name
        text = (output / 'before' / path.lstrip('/')).read_bytes().decode('ascii')
        if file.name == 'start.cmd' and network_template:
            text = (output / 'network-template/start.cmd').read_bytes().decode('ascii')
            if any(command not in text for command in ('sc start NativeWifiP', 'sc start Wcmsvc',
                                                        'sc start WlanSvc', 'netsh wlan show interfaces')):
                raise ValueError('Incomplete full WLAN startup template')
        text = re.sub(r'wlan[0-9]+', args.label, text)
        text = re.sub(r'WLAN[0-9]+', args.label.upper(), text)
        if file.name in ('watch.cmd', 'touch-watch.cmd'):
            new_delay = 'X:\\DadaWlan\\DadaWlanDelay.exe'
            delays = {'ping -n 2 127.0.0.1 >nul': new_delay,
                      'ping -n 3 127.0.0.1 >nul': new_delay + '\r\n ' + new_delay}
            if not any(old in text for old in delays) and new_delay not in text:
                raise ValueError('Unexpected collector delay command')
            for old, replacement in delays.items():
                text = text.replace(old, replacement)
        if file.name == 'initialize.cmd' and args.defer_esp_logs:
            watcher = 'start "" /b cmd /c X:\\DadaWlan\\early-watch.cmd\r\n'
            if watcher not in text and not previous.get('deferEspLogsUntilWpeinit'):
                raise ValueError('Unexpected early ESP watcher command')
            text = text.replace(watcher,
                'echo Early ESP log copying is deferred until wpeinit returns.\r\n', 1)
        if file.name == 'start.cmd':
            marker = '\r\nwpeutil InitializeNetwork /NoWait > '
            if marker in text:
                text = text.replace(marker, '\r\nstart "" /b wpeutil InitializeNetwork /NoWait > ', 1)
            elif ('\r\nstart "" /b wpeutil InitializeNetwork /NoWait > ' not in text
                  and not (args.audit_only and previous.get('auditOnly'))):
                raise ValueError('Unexpected networking initialization command')
            if args.audit_only and not previous.get('auditOnly'):
                tail = text[text.index('\r\n:failed\r\n'):]
                end = text.index(f'\r\necho [{args.label}] before sc start NativeWifiP')
                text = text[:end] + (
                    '\r\nX:\\DadaWlan\\DadaWlanStatus.exe > "%DADA_WLAN_LOG%\\status-after.json"\r\n'
                    'echo PCIe/SMMU audit finished; firmware and endpoint DMA were not started.\r\n'
                    'echo Return to Android after 30 seconds so the audit logs can be read.\r\n'
                    'goto :eof\r\n') + tail
            if args.audit_only and ('wpeutil InitializeNetwork' in text or 'sc start WlanSvc' in text or
                                    'PCIe/SMMU audit finished;' not in text):
                raise ValueError('Unexpected audit networking startup')
            if service_helper_sha and not args.audit_only:
                marker = 'start "" /b wpeutil InitializeNetwork /NoWait > "%DADA_WLAN_LOG%\\network-init.txt" 2>&1\r\n'
                if marker not in text:
                    raise ValueError('Missing deferred networking initialization')
                dependency_steps = ''
                for name in ('RpcSs', 'NSI', 'Ndisuio', 'NativeWifiP', 'WinHttpAutoProxySvc', 'Wcmsvc', 'WlanSvc'):
                    dependency_steps += f'sc qc {name} > "%DADA_WLAN_LOG%\\{name}-config.txt" 2>&1\r\n'
                for name in ('Dhcp', 'Dnscache', 'Ndisuio', 'WinHttpAutoProxySvc'):
                    dependency_steps += f'X:\\DadaWlan\\DadaWlanServiceStart.exe {name} > "%DADA_WLAN_LOG%\\{name}-start.jsonl" 2>&1\r\n'
                if 'sc qc RpcSs > ' not in text:
                    text = text.replace(marker, marker + dependency_steps, 1)
                for name in ('NativeWifiP', 'Wcmsvc', 'WlanSvc'):
                    text = text.replace(f'sc start {name} > ', f'X:\\DadaWlan\\DadaWlanServiceStart.exe {name} > ')
                if runtime_probe_sha and 'DadaWlanRuntimeProbe.exe > ' not in text:
                    marker = 'X:\\DadaWlan\\DadaWlanServiceStart.exe WlanSvc > '
                    if marker not in text:
                        raise ValueError('Missing WlanSvc startup command for runtime diagnosis')
                    text = text.replace(marker,
                        'start "" /b X:\\DadaWlan\\DadaWlanRuntimeProbe.exe > "%DADA_WLAN_LOG%\\runtime-load.jsonl" 2>&1\r\n' + marker, 1)
                if runtime_probe_sha and 'wlansvc-events.txt' not in text:
                    marker = 'echo WLAN test: logs at %DADA_WLAN_LOG%'
                    if marker not in text:
                        raise ValueError('Missing WLAN test completion marker')
                    text = text.replace(marker,
                        'wevtutil qe Microsoft-Windows-WLAN-AutoConfig/Operational /c:16 /rd:true /f:text > "%DADA_WLAN_LOG%\\wlansvc-events.txt" 2>&1\r\n' + marker, 1)
                if 'sc query NativeWifiP > ' not in text:
                    text = text.replace('sc query WlanSvc > ',
                        'sc query NativeWifiP > "%DADA_WLAN_LOG%\\nativewifi-state.txt" 2>&1\r\n'
                        'sc query Ndisuio > "%DADA_WLAN_LOG%\\ndisuio-state.txt" 2>&1\r\n'
                        'sc query Wcmsvc > "%DADA_WLAN_LOG%\\wcmsvc-state.txt" 2>&1\r\nsc query WlanSvc > ', 1)
        file.write_bytes(text.encode('ascii'))
        additions[path] = file
    native_registration = None
    factory_registration = None
    if args.audit_only or args.native_wifi_system or factory_mac:
        system = hivex.Hivex(str(output / 'before/Windows/System32/config/SYSTEM'), write=True)
        if args.audit_only:
            node = system.root()
            for name in ['ControlSet001', 'Control', 'CrashControl']:
                node = system.node_get_child(node, name)
                if not node:
                    raise ValueError('Missing crash-control registry path')
            system.node_set_value(node, {'key': 'AutoReboot', 't': 4, 'value': bytes(4)})
        if args.native_wifi_system:
            from native_wifi_registry import restore_native_wifi
            native_registration = restore_native_wifi(system, hivex.Hivex(str(args.native_wifi_system)))
        if factory_mac:
            factory_registration = register_factory_mac(system, factory_mac)
        system.commit(str(output / 'SYSTEM'))
        additions['/Windows/System32/config/SYSTEM'] = output / 'SYSTEM'
    wim = output / 'boot.wim'
    shutil.copyfile(args.base / 'boot.wim', wim)
    commands = [f'add "{file}" "{path}"' for path, file in additions.items()]
    run([tool, 'update', wim, '1'], ('\n'.join(commands) + '\n').encode())
    run([tool, 'verify', wim])
    after = resources(wim)
    changed = sorted(path for path, digest in before.items() if after.get(path) != digest)
    expected = sorted(path for path, file in additions.items() if path in before and
                      before[path] != hashlib.sha1(file.read_bytes()).hexdigest())
    if changed != expected:
        raise ValueError('Unexpected existing PE changes: ' + str(changed))
    (output / 'after').mkdir()
    # Preserve directory structure: both packages have similarly named files.
    run([tool, 'extract', wim, '1', *additions, '--dest-dir=' + str(output / 'after'),
         '--preserve-dir-structure', '--no-acls', '--quiet'])
    for path, file in additions.items():
        if sha(file) != sha(output / 'after' / path.lstrip('/')):
            raise ValueError('Packaged signed driver/startup payload differs')
    result = dict(previous, sourceWimSha256=previous['wimSha256'], wimSha256=sha(wim),
                  wimBytes=wim.stat().st_size, changedExistingFiles=changed,
                  unchangedExistingFiles=len(before) - len(changed), deviceWritten=False, hardwareTested=False,
                  signedSourceCommit=packages['DadaWlan']['sourceCommit'],
                  signedTouchSourceCommit=packages['DadaTouch']['sourceCommit'],
                  kernelOnlySmmuBroker=True, requiredUefiCandidate='r43',
                  networkInitializationBackground=not args.audit_only,
                  laterNetworkInitializeNoWait=not args.audit_only,
                  auditOnly=args.audit_only,
                  autoRebootDisabled=args.audit_only or bool(previous.get('autoRebootDisabled')),
                  earlyEspLogWatcherEnabled='start "" /b cmd /c X:\\DadaWlan\\early-watch.cmd' in
                      (scripts / 'initialize.cmd').read_text(),
                  deferEspLogsUntilWpeinit='start "" /b cmd /c X:\\DadaWlan\\early-watch.cmd' not in
                      (scripts / 'initialize.cmd').read_text(),
                  networkStartupTemplateSha256=network_template['wimSha256'] if network_template else None,
                  driverPackagesUnchanged=not any('/driver/' in path for path in changed),
                  delayHelperSha256=delay_helper_sha,
                  serviceStartHelperSha256=service_helper_sha,
                  runtimeProbeSha256=runtime_probe_sha,
                  nativeWifiRegistration=native_registration,
                  factoryMacRegistration=factory_registration or previous.get('factoryMacRegistration'),
                  stockRuntimeFilesAdded=runtime_added,
                  registryValuesUnchanged=False if (native_registration and native_registration['registryValuesAdded'] or
                      factory_registration and factory_registration['registryValuesAdded']) else
                      bool(previous.get('registryValuesUnchanged')),
                  packageFiles={path: sha(file) for path, file in additions.items()})
    (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: result[key] for key in ['wimSha256', 'wimBytes', 'changedExistingFiles']}, indent=2))


if __name__ == '__main__':
    main()
