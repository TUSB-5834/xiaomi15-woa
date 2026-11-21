"""Make a new R19 WinPE WIM, preserving and checking the validated input files."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--probe-dir', type=Path, default=Path('artifacts/pe-io-r19-build2'))
parser.add_argument('--selftest-receipt', type=Path, default=Path('logs/r19-pe-io-build/guard-selftest.json'))
args = parser.parse_args()
workspace = Path(__file__).resolve().parent.parent
output = args.output if args.output.is_absolute() else workspace / args.output
assert not output.exists(), 'Preserve earlier candidates'
output.mkdir(parents=True)
tool = workspace / 'environment/tools/usr/bin/wimlib-imagex'
env = dict(os.environ)
env['LD_LIBRARY_PATH'] = str(workspace / 'environment/tools/usr/lib/x86_64-linux-gnu')
base = workspace / 'artifacts/winpe-arm64-26100/media/sources/boot.wim'
probe_dir = args.probe_dir if args.probe_dir.is_absolute() else workspace / args.probe_dir
probe = probe_dir / 'DadaIOProbe.exe'
manifest = json.loads((probe_dir / 'verification.json').read_text())
selftest = json.loads((workspace / args.selftest_receipt).read_text())
label = manifest.get('candidate', 'r19').upper()


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


assert sha(base) == '673bfc827157c76000abedc7ccdc39489cc85d66fe0931a871efe52279bb346e'
assert sha(probe) == manifest['probe_sha256']
assert selftest['returncode'] == 0 and selftest['sha256'] == manifest['selftest_sha256']
commands = []


def run(*argv, input=None):
    result = subprocess.run([str(tool), *map(str, argv)], input=input, capture_output=True, env=env)
    commands.append(dict(argv=list(map(str, argv)), returncode=result.returncode,
                         output=(result.stdout + result.stderr).decode(errors='replace')))
    (output / 'wim-commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    assert result.returncode == 0, commands[-1]['output']
    return result.stdout


paths = ('/Windows/System32/ntoskrnl.exe', '/Windows/System32/drivers/storufs.sys',
         '/Windows/System32/Boot/winload.efi', '/Windows/System32/startnet.cmd')
before = output / 'before'
after = output / 'after'
before.mkdir(); after.mkdir()
run('extract', base, '1', *paths, '--dest-dir=' + str(before), '--no-acls')
assert (before / 'startnet.cmd').read_bytes().strip().lower() == b'wpeinit', 'Check original startup script'
startup = output / 'startnet.cmd'
startup.write_bytes(b'@echo off\r\nwpeinit\r\n%SYSTEMROOT%\\System32\\DadaIOProbe.exe\r\n'
                    b'set DADA_PROBE_EXIT=%errorlevel%\r\nif not "%DADA_PROBE_EXIT%"=="0" goto failed\r\n'
                    b'wpeutil reboot\r\ngoto :eof\r\n' +
                    (':failed\r\necho DADA ' + label + ' probe exit=%DADA_PROBE_EXIT%\r\n').encode())
wim = output / 'boot.wim'
shutil.copyfile(base, wim)
updates = (f'add "{probe}" "/Windows/System32/DadaIOProbe.exe"\n'
           f'add "{startup}" "/Windows/System32/startnet.cmd"\n').encode()
run('update', wim, '1', input=updates)
run('extract', wim, '1', *paths, '/Windows/System32/DadaIOProbe.exe',
    '--dest-dir=' + str(after), '--no-acls')
unchanged = {}
for name in ('ntoskrnl.exe', 'storufs.sys', 'winload.efi'):
    assert sha(before / name) == sha(after / name), 'Unexpected binary change: ' + name
    unchanged[name] = sha(after / name)
assert sha(after / 'DadaIOProbe.exe') == manifest['probe_sha256']
assert (after / 'startnet.cmd').read_bytes() == startup.read_bytes()
run('verify', wim)
receipt = dict(probe_label=label, operation=label + ' guarded ESP file I/O WIM preparation', windows_build='26100.1 ARM64',
               source_wim_sha256=sha(base), wim_sha256=sha(wim), wim_bytes=wim.stat().st_size,
               probe_sha256=manifest['probe_sha256'], startnet_sha256=sha(startup),
               unchanged_binaries=unchanged, only_injected_paths=['Windows/System32/DadaIOProbe.exe',
                                                              'Windows/System32/startnet.cmd'],
               firmware='reuse R18 without source change', device_result='not-tested',
               success_action='wpeutil reboot; failure returns to cmd')
(output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
