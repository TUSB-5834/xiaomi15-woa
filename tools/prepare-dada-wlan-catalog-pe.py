"""Append verified stock WLAN catalog registration and network startup diagnostics."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pefile

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--stock', type=Path, required=True)
    parser.add_argument('--helpers', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--label', default='wlan4')
    parser.add_argument('--preload-catroot', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'wlan[0-9]+', args.label):
        raise ValueError('Use a WLAN test label such as wlan5')
    previous = json.loads((args.base / 'verification.json').read_text())
    stock = json.loads((args.stock / 'verification.json').read_text())
    helpers = json.loads((args.helpers / 'verification.json').read_text())
    binary_name = 'DadaWlanCatalogInstall.exe'
    if sha(args.base / 'boot.wim') != previous['wimSha256']:
        raise ValueError('Base WLAN PE changed')
    if (not stock['signatureIntegrityVerified'] or not stock['catalogMembershipVerified'] or
            sha(args.stock / stock['catalogFile']) != stock['catalogSha256'] or
            helpers['stockCatalogSha256'] != stock['catalogSha256'] or
            sha(args.helpers / binary_name) != helpers['outputs'][binary_name]['sha256']):
        raise ValueError('Stock catalog or registration helper is not verified')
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
    names = {path.lower(): path for path in before}
    script_paths = ['/Windows/System32/startnet.cmd'] + ['/DadaWlan/' + name for name in
                    ['start.cmd', 'initialize.cmd', 'early-watch.cmd', 'touch-start.cmd']]
    (output / 'before').mkdir()
    driver_paths = [names['/windows/system32/drivers/' + n.lower()] for n in stock['members']]
    wintrust_path = names['/windows/system32/wintrust.dll']
    run([tool, 'extract', args.base / 'boot.wim', '1', *script_paths, *driver_paths, wintrust_path,
         '--dest-dir=' + str(output / 'before'), '--no-acls', '--quiet'])
    for name, info in stock['members'].items():
        if sha(output / 'before' / name) != info['sha256']:
            raise ValueError('PE stock WLAN driver differs from catalog: ' + name)
    library = pefile.PE(str(output / 'before' / Path(wintrust_path).name))
    exports = {symbol.name for symbol in library.DIRECTORY_ENTRY_EXPORT.symbols}
    helper = pefile.PE(str(args.helpers / binary_name))
    for imported in helper.DIRECTORY_ENTRY_IMPORT:
        if imported.dll.lower() == b'wintrust.dll':
            if any(symbol.name not in exports for symbol in imported.imports):
                raise ValueError('PE does not support the catalog administration APIs')
    helper.close(); library.close()
    payload = output / 'DadaWlan'
    payload.mkdir()
    scripts = {}
    for path in script_paths:
        target = payload / Path(path).name
        text = (output / 'before' / target.name).read_bytes().decode('ascii')
        text = re.sub(r'wlan[0-9]+', args.label, text)
        text = re.sub(r'WLAN[0-9]+', args.label.upper(), text)
        if target.name == 'initialize.cmd':
            if '\r\nwpeinit > ' in text:
                text = text.replace('\r\nwpeinit > ', '\r\nwpeinit -unattend:X:\\DadaWlan\\no-network.xml > ')
            elif '\r\nwpeinit -unattend:X:\\DadaWlan\\no-network.xml > ' not in text:
                raise ValueError('Unexpected initial PE setup command')
        if target.name == 'start.cmd':
            if 'X:\\DadaWlan\\DadaWlanCatalogInstall.exe > ' not in text:
                marker = '\r\nsc start WifiCx > '
                position = text.index(marker) + 2
                text = text[:position] + (
                    f'echo [{args.label}] verifying and registering the original Microsoft WLAN catalog\r\n'
                    'echo catalog:begin %time%>>X:\\DadaWlan\\startup-stage.txt\r\n'
                    'X:\\DadaWlan\\DadaWlanCatalogInstall.exe > "%DADA_WLAN_LOG%\\stock-catalog.txt" 2>&1\r\n'
                    'if errorlevel 1 goto catalog_failed\r\n'
                    'echo catalog:end %time%>>X:\\DadaWlan\\startup-stage.txt\r\n'
                ) + text[position:]
                text += ('goto :eof\r\n:catalog_failed\r\n'
                         'echo Original WLAN catalog verification or registration failed; see %DADA_WLAN_LOG%\\stock-catalog.txt\r\n'
                         'goto :eof\r\n')
            if 'wpeutil InitializeNetwork /NoWait > ' not in text:
                marker = '\r\nsc start NativeWifiP > '
                position = text.index(marker) + 2
                text = text[:position] + (
                    f'echo [{args.label}] initializing networking with NoWait\r\n'
                    'wpeutil InitializeNetwork /NoWait > "%DADA_WLAN_LOG%\\network-init.txt" 2>&1\r\n'
                ) + text[position:]
            if args.preload_catroot:
                position = text.index('\r\nX:\\DadaWlan\\DadaWlanCatalogInstall.exe > ') + 2
                text = text[:position] + (
                    'sc start CryptSvc > "%DADA_WLAN_LOG%\\cryptsvc-start.txt" 2>&1\r\n'
                    'sc query CryptSvc > "%DADA_WLAN_LOG%\\cryptsvc-state.txt" 2>&1\r\n'
                ) + text[position:]
                text = text.replace('if errorlevel 1 goto catalog_failed\r\n',
                                    'if errorlevel 3 goto catalog_failed\r\n'
                                    'if errorlevel 2 goto catalog_preloaded\r\n'
                                    'if errorlevel 1 goto catalog_failed\r\n'
                                    ':catalog_preloaded\r\n', 1)
        target.write_bytes(text.encode('ascii'))
        scripts[path] = target
    (payload / 'no-network.xml').write_text('''<?xml version="1.0" encoding="utf-8"?>
<unattend xmlns="urn:schemas-microsoft-com:unattend">
  <settings pass="windowsPE">
    <component name="Microsoft-Windows-Setup" processorArchitecture="arm64"
               publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS">
      <EnableNetwork>false</EnableNetwork>
    </component>
  </settings>
</unattend>
''')
    shutil.copyfile(args.helpers / binary_name, payload / binary_name)
    (payload / 'catalogs').mkdir()
    shutil.copyfile(args.stock / stock['catalogFile'], payload / 'catalogs/dada-stock-wlan-26100.cat')
    wim = output / 'boot.wim'
    shutil.copyfile(args.base / 'boot.wim', wim)
    additions = {path: file for path, file in scripts.items()}
    for file in [payload / 'no-network.xml', payload / binary_name, payload / 'catalogs/dada-stock-wlan-26100.cat']:
        additions['/DadaWlan/' + str(file.relative_to(payload))] = file
    catroot_path = None
    if args.preload_catroot:
        catroot_path = '/Windows/System32/CatRoot/{F750E6C3-38EE-11D1-85E5-00C04FC295EE}/' + Path(stock['sourceCatalog']).name
        if catroot_path in before and before[catroot_path] != hashlib.sha1((args.stock / stock['catalogFile']).read_bytes()).hexdigest():
            raise ValueError('Existing system catalog differs; replacement refused')
        additions[catroot_path] = args.stock / stock['catalogFile']
    commands = [f'add "{file}" "{path}"' for path, file in additions.items()]
    run([tool, 'update', wim, '1'], ('\n'.join(commands) + '\n').encode())
    run([tool, 'verify', wim])
    after = resources(wim)
    changed = sorted(path for path, digest in before.items() if after.get(path) != digest)
    expected = list(script_paths)
    binary_path = '/DadaWlan/' + binary_name
    if binary_path in before and before[binary_path] != hashlib.sha1((args.helpers / binary_name).read_bytes()).hexdigest():
        expected.append(binary_path)
    if changed != sorted(expected):
        raise ValueError('Unexpected existing PE changes: ' + str(changed))
    (output / 'after').mkdir()
    run([tool, 'extract', wim, '1', *additions, '--dest-dir=' + str(output / 'after'), '--no-acls', '--quiet'])
    for path, file in additions.items():
        if sha(file) != sha(output / 'after' / Path(path).name):
            raise ValueError('Packaged catalog/startup payload changed')
    result = dict(previous, sourceWimSha256=previous['wimSha256'], wimSha256=sha(wim),
                  wimBytes=wim.stat().st_size, changedExistingFiles=changed,
                  unchangedExistingFiles=len(before) - len(changed), deviceWritten=False, hardwareTested=False,
                  stockCatalogSha256=stock['catalogSha256'], stockCatalogMembers=stock['members'],
                  catalogHelperSha256=sha(args.helpers / binary_name),
                  initialWpeinitNetworking=False, laterNetworkInitializeNoWait=True,
                  preloadedCatrootPath=catroot_path, catalogRpcUnavailableAllowsKernelCheck=args.preload_catroot)
    (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: result[key] for key in ['wimSha256', 'wimBytes', 'changedExistingFiles']}, indent=2))


if __name__ == '__main__':
    main()
