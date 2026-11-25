"""Append stock netsh/service components and WifiCx registration to a test PE."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import hivex
import pefile

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def descend(hive, path, create=False):
    node = hive.root()
    for name in path.split('/'):
        try:
            found = hive.node_get_child(node, name)
        except RuntimeError:
            found = 0
        node = found or (hive.node_add_child(node, name) if create else 0)
        if not node:
            raise ValueError('Missing registry path: ' + path)
    return node


def clone(source, src, target, dst):
    values = []
    for value in source.node_values(src):
        kind, data = source.value_value(value)
        values.append({'key': source.value_key(value), 't': kind, 'value': data})
    target.node_set_values(dst, values)
    for sub in source.node_children(src):
        clone(source, sub, target, target.node_add_child(dst, source.node_name(sub)))


def registry_values(hive):
    result = {}

    def visit(node, path):
        for value in hive.node_values(node):
            result[path, hive.value_key(value)] = hive.value_value(value)
        for child in hive.node_children(node):
            visit(child, path + '/' + hive.node_name(child))

    visit(hive.root(), '')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--components', type=Path, required=True)
    parser.add_argument('--source-system', type=Path, required=True)
    parser.add_argument('--source-software', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    base = args.base.resolve(strict=True)
    previous = json.loads((base / 'verification.json').read_text())
    if sha(base / 'boot.wim') != previous['wimSha256']:
        raise ValueError('Base WLAN test WIM changed')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    components = args.components.resolve(strict=True)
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

    before = resources(base / 'boot.wim')
    names = {p.lower(): p for p in before}
    files = {('/' + str(p.relative_to(components))).replace(os.sep, '/'): p
             for p in components.rglob('*') if p.is_file()}
    if not {'/Windows/System32/sc.exe', '/Windows/System32/wlancfg.dll'}.issubset(files):
        raise ValueError('Require original sc.exe and wlancfg.dll with preserved paths')
    for path in files:
        if path.lower() in names:
            raise ValueError('Refuse to replace existing runtime component: ' + path)
    pe = pefile.PE(str(files['/Windows/System32/wlancfg.dll']))
    exports = {s.name for s in pe.DIRECTORY_ENTRY_EXPORT.symbols}
    if b'InitHelperDll' not in exports:
        raise ValueError('Netsh WLAN component does not export InitHelperDll')
    pe.close()
    (output / 'before').mkdir()
    script_paths = ['/Windows/System32/startnet.cmd'] + ['/DadaWlan/' + name for name in
                    ['start.cmd', 'initialize.cmd', 'early-watch.cmd', 'touch-start.cmd']]
    run([tool, 'extract', base / 'boot.wim', '1', '/Windows/System32/config/SYSTEM',
         '/Windows/System32/config/SOFTWARE', *script_paths,
         '--dest-dir=' + str(output / 'before'), '--no-acls', '--quiet'])
    system = hivex.Hivex(str(output / 'before/SYSTEM'), write=True)
    source = hivex.Hivex(str(args.source_system))
    class_path = 'ControlSet001/Control/Wdf/Kmdf/WifiCx'
    original_system = registry_values(system)
    # The previous PE has the SYS and service, but lacks this class-loader key.
    parent = descend(system, 'ControlSet001/Control/Wdf/Kmdf')
    try:
        existing = system.node_get_child(parent, 'WifiCx')
    except RuntimeError:
        existing = 0
    if existing:
        raise ValueError('WifiCx class registration already exists; review source state')
    clone(source, descend(source, class_path), system, system.node_add_child(parent, 'WifiCx'))
    added = registry_values(system)
    if any(added.get(key) != value for key, value in original_system.items()):
        raise ValueError('Existing SYSTEM registry values changed')
    source_class = descend(source, class_path + '/Versions/1/1')
    source_value = source.value_value(source.node_get_value(source_class, 'Service'))
    if source_value != (1, 'WifiCx\0'.encode('utf-16le')):
        raise ValueError('Unexpected Microsoft WifiCx class service binding')
    system.commit(str(output / 'SYSTEM'))
    software = hivex.Hivex(str(output / 'before/SOFTWARE'), write=True)
    source_software = hivex.Hivex(str(args.source_software))
    original_software = registry_values(software)
    source_netsh = descend(source_software, 'Microsoft/NetSh')
    kind, data = source_software.value_value(source_software.node_get_value(source_netsh, 'wlancfg'))
    if (kind, data) != (1, 'wlancfg.dll\0'.encode('utf-16le')):
        raise ValueError('Unexpected stock netsh WLAN registration')
    netsh = descend(software, 'Microsoft/NetSh')
    software.node_set_value(netsh, {'key': 'wlancfg', 't': kind, 'value': data})
    after_software = registry_values(software)
    if any(after_software.get(key) != value for key, value in original_software.items()):
        raise ValueError('Existing SOFTWARE registry values changed')
    software.commit(str(output / 'SOFTWARE'))
    scripts = output / 'scripts'
    scripts.mkdir()
    for path in script_paths:
        target = scripts / Path(path).name
        text = (output / 'before' / target.name).read_bytes().decode('ascii')
        text = text.replace('wlan2', 'wlan3').replace('WLAN2', 'WLAN3')
        if target.name == 'start.cmd':
            if 'netsh add helper wlanhlp.dll' not in text:
                raise ValueError('Unexpected old WLAN helper command')
            # Stock registry now loads the helper on each invocation.
            text = text.replace('netsh add helper wlanhlp.dll', 'netsh show helper')
            # Record class/service failures before asking PnP to load the client.
            marker = 'pnputil /add-driver '
            pos = text.index('\r\n' + marker) + 2
            text = text[:pos] + (
                'sc start WifiCx > "%DADA_WLAN_LOG%\\wificx.txt" 2>&1\r\n'
                'sc query NetAdapterCx > "%DADA_WLAN_LOG%\\netadaptercx.txt" 2>&1\r\n'
                'reg query HKLM\\SYSTEM\\CurrentControlSet\\Control\\Wdf\\Kmdf\\WifiCx /s > "%DADA_WLAN_LOG%\\wificx-registration.txt" 2>&1\r\n'
            ) + text[pos:]
            marker = 'netsh show helper'
            pos = text.index('\r\n' + marker) + 2
            text = text[:pos] + 'sc query WlanSvc > "%DADA_WLAN_LOG%\\wlansvc-state.txt" 2>&1\r\n' + text[pos:]
            for command in ['sc start WifiCx', 'sc query WlanSvc', 'netsh show helper']:
                if sum(line.startswith(command + ' > ') for line in text.splitlines()) != 1:
                    raise ValueError('Expected one executable startup command: ' + command)
        target.write_bytes(text.encode('ascii'))
    # Verify ordinary DLL imports against existing PE/source components.
    # Delay-load imports are recorded separately because feature paths can be optional.
    audit = []
    dll_paths = {}
    for path in names.values():
        if path.lower().startswith('/windows/system32/') and path.lower().count('/') == 3:
            dll_paths[Path(path).name.lower()] = path
    local_paths = {Path(path).name.lower(): p for path, p in files.items() if path.lower().count('/') == 3}
    dependencies = output / 'dependencies'
    dependencies.mkdir()
    for path in local_paths.values():
        binary = pefile.PE(str(path))
        imports = getattr(binary, 'DIRECTORY_ENTRY_IMPORT', [])
        delayed = getattr(binary, 'DIRECTORY_ENTRY_DELAY_IMPORT', [])
        entry = {'file': path.name, 'mandatoryImports': [], 'delayImports': [d.dll.decode() for d in delayed]}
        for dep in imports:
            name = dep.dll.decode().lower()
            entry['mandatoryImports'].append(name)
            if name.startswith(('api-ms-', 'ext-ms-')):
                continue
            if name not in dll_paths and name not in local_paths:
                raise ValueError('Mandatory runtime dependency missing: ' + name)
            dependency = local_paths.get(name)
            if dependency is None:
                dependency = dependencies / Path(dll_paths[name]).name
                if not dependency.exists():
                    run([tool, 'extract', base / 'boot.wim', '1', dll_paths[name],
                         '--dest-dir=' + str(dependencies), '--no-acls', '--quiet'])
            library = pefile.PE(str(dependency))
            symbols = getattr(library, 'DIRECTORY_ENTRY_EXPORT', None)
            available = {s.name for s in symbols.symbols} if symbols else set()
            ordinals = {s.ordinal for s in symbols.symbols} if symbols else set()
            for imported in dep.imports:
                if (imported.name and imported.name not in available) or (not imported.name and imported.ordinal not in ordinals):
                    raise ValueError('Runtime import unavailable: ' + name + ':' + str(imported.name or imported.ordinal))
            library.close()
        binary.close()
        audit.append(entry)
    wim = output / 'boot.wim'
    shutil.copyfile(base / 'boot.wim', wim)
    commands = [f'add "{file}" "{path}"' for path, file in files.items()]
    commands += [f'add "{output / name}" "/Windows/System32/config/{name}"' for name in ['SYSTEM', 'SOFTWARE']]
    commands += [f'add "{scripts / Path(path).name}" "{path}"' for path in script_paths]
    run([tool, 'update', wim, '1'], ('\n'.join(commands) + '\n').encode())
    run([tool, 'verify', wim])
    after = resources(wim)
    changed = sorted(path for path, digest in before.items() if after.get(path) != digest)
    expected = sorted(script_paths + ['/Windows/System32/config/SYSTEM', '/Windows/System32/config/SOFTWARE'])
    if changed != expected:
        raise ValueError('Unexpected existing PE changes: ' + str(changed))
    receipt = dict(previous, sourceWimSha256=previous['wimSha256'], wimSha256=sha(wim),
                   wimBytes=wim.stat().st_size, deviceWritten=False, hardwareTested=False,
                   changedExistingFiles=changed, unchangedExistingFiles=len(before) - len(changed),
                   runtimeFilesAdded={path: sha(file) for path, file in files.items()},
                   wifiCxRegistrationAdded=class_path, netshHelper='wlancfg.dll', netshInitExportVerified=True,
                   sourceSystemSha256=sha(args.source_system), sourceSoftwareSha256=sha(args.source_software),
                   runtimeImportAudit=audit)
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({key: receipt[key] for key in ['wimSha256', 'wimBytes', 'netshHelper',
                                                 'changedExistingFiles', 'unchangedExistingFiles']}, indent=2))


if __name__ == '__main__':
    main()
