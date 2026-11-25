"""Append observable, asynchronous initialization to a verified WLAN test PE."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_cmd(path, value):
    path.write_bytes(value.replace('\r\n', '\n').replace('\n', '\r\n').encode('ascii'))


def mark_commands(script, prefixes):
    result = []
    for line in script.splitlines():
        if any(line.lower().startswith(prefix.lower()) for prefix in prefixes):
            # Identify static service/netsh/install steps without copying output.
            words = line.split(' > ', 1)[0].split()
            count = 3 if words[0].lower() == 'sc' else 4 if words[0].lower() == 'netsh' else 2
            label = ' '.join(words[:count]) if words[0].lower() in ('sc', 'netsh', 'pnputil') else words[0]
            result += [f'echo [wlan2] before {label}',
                       f'echo before {label}>>X:\\DadaWlan\\startup-stage.txt']
        result.append(line)
    return '\n'.join(result) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    base = args.base.resolve(strict=True)
    original = json.loads((base / 'verification.json').read_text())
    if sha(base / 'boot.wim') != original['wimSha256']:
        raise ValueError('Base WLAN WIM changed')
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    payload = output / 'DadaWlan'
    payload.mkdir()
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

    (output / 'before').mkdir()
    run([tool, 'extract', base / 'boot.wim', '1', '/Windows/System32/startnet.cmd',
         '/DadaWlan/start.cmd', '--dest-dir=' + str(output / 'before'), '--no-acls', '--quiet'])
    touch = (output / 'before/startnet.cmd').read_bytes().decode('ascii')
    if not touch.startswith('@echo off\r\nwpeinit\r\n') or 'call X:\\DadaWlan\\start.cmd' not in touch:
        raise ValueError('Unexpected WLAN/touch startup script')
    touch = touch.replace('wpeinit\r\n', '', 1)
    write_cmd(payload / 'touch-start.cmd', mark_commands(touch, ['X:\\DadaTouch\\', 'pnputil', 'call X:\\DadaWlan\\']))
    wlan = (output / 'before/start.cmd').read_bytes().decode('ascii')
    wlan = wlan.replace('BOOT-wlan1-', 'BOOT-wlan2-')
    write_cmd(payload / 'start.cmd', mark_commands(wlan, ['X:\\DadaWlan\\', 'pnputil', 'sc start', 'netsh']))
    write_cmd(output / 'startnet.cmd', r'''@echo off
echo [wlan2] PE initialization will run in the background.
echo [wlan2] Inspect X:\DadaWlan\startup-stage.txt if initialization stalls.
echo [wlan2] You can use this console or run wpeutil reboot.
start "" /b cmd /c X:\DadaWlan\initialize.cmd
goto :eof
''')
    write_cmd(payload / 'initialize.cmd', r'''@echo off
echo initialization:begin>X:\DadaWlan\startup-stage.txt
start "" /b cmd /c X:\DadaWlan\early-watch.cmd
echo [wlan2] before wpeinit
echo wpeinit:begin>>X:\DadaWlan\startup-stage.txt
wpeinit > X:\DadaWlan\wpeinit-output.txt 2>&1
set "DADA_WPEINIT_EXIT=%errorlevel%"
echo wpeinit:end exit=%DADA_WPEINIT_EXIT%>>X:\DadaWlan\startup-stage.txt
echo [wlan2] wpeinit returned %DADA_WPEINIT_EXIT%; initializing touch and WLAN.
call X:\DadaWlan\touch-start.cmd
echo initialization:end>>X:\DadaWlan\startup-stage.txt
echo [wlan2] Initialization script finished.
goto :eof
''')
    write_cmd(payload / 'early-watch.cmd', r'''@echo off
set "DADA_EARLY_TRIES=0"
:find_esp
X:\DadaWlan\DadaESPPath.exe > X:\DadaWlan\early-esp.txt
if not errorlevel 1 goto found_esp
set /a DADA_EARLY_TRIES+=1 >nul
if %DADA_EARLY_TRIES% GEQ 120 goto :eof
ping -n 2 127.0.0.1 >nul
goto find_esp
:found_esp
set /p DADA_EARLY_ESP=<X:\DadaWlan\early-esp.txt
set "DADA_EARLY_BASE=%DADA_EARLY_ESP%EFI\DADA\TOUCH-R35\logs\BOOT-wlan2-init-%RANDOM%-%RANDOM%"
set "DADA_EARLY_SEQUENCE=0"
:next_log
set "DADA_EARLY_LOG=%DADA_EARLY_BASE%-%DADA_EARLY_SEQUENCE%"
if not exist "%DADA_EARLY_LOG%" goto new_log
set /a DADA_EARLY_SEQUENCE+=1 >nul
goto next_log
:new_log
mkdir "%DADA_EARLY_LOG%"
for /l %%N in (1,1,180) do (
 copy /y X:\DadaWlan\startup-stage.txt "%DADA_EARLY_LOG%\startup-stage.txt" >nul 2>&1
 if exist X:\DadaWlan\wpeinit-output.txt copy /y X:\DadaWlan\wpeinit-output.txt "%DADA_EARLY_LOG%\wpeinit-output.txt" >nul 2>&1
 if exist X:\Windows\System32\wpeinit.log copy /y X:\Windows\System32\wpeinit.log "%DADA_EARLY_LOG%\wpeinit.log" >nul 2>&1
 if exist X:\Windows\inf\setupapi.dev.log copy /y X:\Windows\inf\setupapi.dev.log "%DADA_EARLY_LOG%\setupapi.dev.log" >nul 2>&1
 ping -n 2 127.0.0.1 >nul
)
''')
    # Confirm all untouched files still resolve to the same WIM resource.
    def resources(wim):
        listing = subprocess.check_output([str(tool), 'dir', str(wim), '1', '--detailed'], env=env).decode()
        mapping = {}
        for block in re.split(r'^-{10,}$', listing, flags=re.M):
            path = re.search(r'^Full Path\s*= "(.+)"$', block, re.M)
            digest = re.search(r'^\s*Hash\s*= 0x([0-9a-fA-F]{40})$', block, re.M)
            if path and digest:
                mapping[path.group(1)] = digest.group(1)
        if len(mapping) < 100:
            raise ValueError('Unexpected WIM detailed resource listing')
        return mapping

    before = resources(base / 'boot.wim')
    wim = output / 'boot.wim'
    shutil.copyfile(base / 'boot.wim', wim)
    commands = [f'add "{output / "startnet.cmd"}" "/Windows/System32/startnet.cmd"']
    commands += [f'add "{path}" "/DadaWlan/{path.name}"' for path in sorted(payload.iterdir())]
    run([tool, 'update', wim, '1'], ('\n'.join(commands) + '\n').encode())
    run([tool, 'verify', wim])
    after = resources(wim)
    changed = sorted(path for path, digest in before.items() if after.get(path) != digest)
    if changed != ['/DadaWlan/start.cmd', '/Windows/System32/startnet.cmd']:
        raise ValueError('Unexpected existing file changes: ' + str(changed))
    (output / 'after').mkdir()
    paths = ['/Windows/System32/startnet.cmd'] + ['/DadaWlan/' + p.name for p in payload.iterdir()]
    run([tool, 'extract', wim, '1', *paths, '--dest-dir=' + str(output / 'after'), '--no-acls', '--quiet'])
    for path in [output / 'startnet.cmd', *payload.iterdir()]:
        if path.read_bytes() != (output / 'after' / path.name).read_bytes():
            raise ValueError('Packaged startup script mismatch')
    receipt = dict(original, sourceWimSha256=original['wimSha256'], wimSha256=sha(wim),
                   wimBytes=wim.stat().st_size, deviceWritten=False, hardwareTested=False,
                   startupBackground=True, changedExistingFiles=changed,
                   unchangedExistingFiles=len(before) - len(changed))
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({key: receipt[key] for key in ['wimSha256', 'wimBytes', 'changedExistingFiles',
                                                 'unchangedExistingFiles']}, indent=2))


if __name__ == '__main__':
    main()
