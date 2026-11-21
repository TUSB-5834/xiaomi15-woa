"""Add read-only PnP capture and a guarded ESP path helper to original ISO PE."""
import argparse, hashlib, json, os, re, shutil, subprocess
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--probe-dir',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--label',default='R24')
p.add_argument('--port-probe',type=Path)
a=p.parse_args()
assert re.fullmatch(r'R\d+',a.label);label=a.label
w=Path(__file__).resolve().parent.parent
out=a.output if a.output.is_absolute() else w/a.output
probe_dir=a.probe_dir if a.probe_dir.is_absolute() else w/a.probe_dir
out.mkdir(parents=True,exist_ok=False)
base=w/'artifacts/winpe-iso-r21/boot.wim'
tool=w/'environment/tools/usr/bin/wimlib-imagex'
env=dict(os.environ,LD_LIBRARY_PATH=str(w/'environment/tools/usr/lib/x86_64-linux-gnu'))
manifest=json.loads((probe_dir/'verification.json').read_text())
probe=probe_dir/'DadaESPPath.exe'
port_probe=(a.port_probe if a.port_probe.is_absolute() else w/a.port_probe) if a.port_probe else None
port_manifest=json.loads((port_probe.parent/'verification.json').read_text()) if port_probe else None
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
assert sha(base)=='eb9c9fd8f2ff968462f5e8b4471b6c7ad2e8b6990c5ae4ec38a53e1b840a84c3'
assert manifest['esp_path_only'] and manifest['selftest']=='passed'
assert sha(probe)==manifest['probe_sha256']
if port_probe:assert sha(port_probe)==port_manifest['probe_sha256']
commands=[]
def run(*argv,input=None):
    r=subprocess.run([str(tool),*map(str,argv)],input=input,capture_output=True,env=env)
    commands.append(dict(argv=list(map(str,argv)),returncode=r.returncode,output=(r.stdout+r.stderr).decode(errors='replace')))
    (out/'wim-commands.json').write_text(json.dumps(commands,indent=2)+'\n')
    assert r.returncode==0,commands[-1]['output']
    return r.stdout
paths=('/Windows/System32/ntoskrnl.exe','/Windows/System32/Boot/winload.efi',
       '/Windows/System32/drivers/storufs.sys','/Windows/System32/drivers/USBXHCI.SYS',
       '/Windows/System32/drivers/USBHUB3.SYS','/Windows/System32/drivers/hidusb.sys',
       '/Windows/System32/drivers/kbdhid.sys','/Windows/System32/pnputil.exe',
       '/Windows/System32/startnet.cmd')
before=out/'before';after=out/'after';before.mkdir();after.mkdir()
run('extract',base,'1',*paths,'--dest-dir='+str(before),'--no-acls')
assert (before/'startnet.cmd').read_bytes().strip().lower()==b'wpeinit'
startup=out/'startnet.cmd'
lines=['@echo off','wpeinit','set DADA_ESPROOT=',
       'for /f "delims=" %%R in (\'%SYSTEMROOT%\\System32\\DadaESPPath.exe\') do set "DADA_ESPROOT=%%R"',
       'if not defined DADA_ESPROOT goto failed',
       'if not exist "%DADA_ESPROOT%EFI\\Microsoft\\Boot\\bootmgfw.efi" goto failed',
       f'if exist "%DADA_ESPROOT%EFI\\DADA\\{label}-USB.TXT" goto failed',
       f'set "DADA_USBLOG=%DADA_ESPROOT%EFI\\DADA\\{label}-USB.TXT"',
       f'echo DADA_USB_{label}_BEGIN > "%DADA_USBLOG%"', 'ver >> "%DADA_USBLOG%" 2>&1']
queries=['pnputil /enum-devices /bus ACPI /deviceids /drivers /stack /properties',
         'pnputil /enum-devices /class USB /deviceids /drivers /stack /properties',
         'pnputil /enum-devices /class Keyboard /deviceids /drivers /stack /properties',
         'pnputil /enum-devices /problem',
         'reg query HKLM\\SYSTEM\\CurrentControlSet\\Enum\\ACPI\\PNP0D10 /s',
         'reg query HKLM\\SYSTEM\\CurrentControlSet\\Enum\\USB /s']
for stage in ('initial','after_keyboard_wait'):
    if stage!='initial':
        lines+=['echo Connect USB keyboard now; collecting again in 60 seconds.']
        if port_probe:
            lines+=['%SYSTEMROOT%\\System32\\DadaUsbPorts.exe >> "%DADA_USBLOG%"']
        else:
            lines+=['%SYSTEMROOT%\\System32\\DadaESPPath.exe --wait60']
    lines+=['echo DADA_USB_STAGE_'+stage+' >> "%DADA_USBLOG%"']
    for q in queries:
        lines+=['echo COMMAND: '+q+' >> "%DADA_USBLOG%"', q+' >> "%DADA_USBLOG%" 2>&1']
for service in ('USBXHCI','USBHUB3','HidUsb','kbdhid'):
    lines+=['reg query HKLM\\SYSTEM\\CurrentControlSet\\Services\\'+service+' /s >> "%DADA_USBLOG%" 2>&1']
lines+=['if exist "%SYSTEMROOT%\\System32\\wpeinit.log" type "%SYSTEMROOT%\\System32\\wpeinit.log" >> "%DADA_USBLOG%"',
        f'echo DADA_USB_{label}_COMPLETE >> "%DADA_USBLOG%"','wpeutil reboot','goto :eof',
        ':failed',f'echo DADA {label} guarded ESP lookup failed or prior log exists; no capture file written.']
startup.write_bytes(('\r\n'.join(lines)+'\r\n').encode('ascii'))
wim=out/'boot.wim';shutil.copyfile(base,wim)
updates=f'add "{probe}" "/Windows/System32/DadaESPPath.exe"\nadd "{startup}" "/Windows/System32/startnet.cmd"\n'
if port_probe:updates+=f'add "{port_probe}" "/Windows/System32/DadaUsbPorts.exe"\n'
run('update',wim,'1',input=updates.encode())
run('extract',wim,'1',*paths,'/Windows/System32/DadaESPPath.exe',*(['/Windows/System32/DadaUsbPorts.exe'] if port_probe else []),'--dest-dir='+str(after),'--no-acls')
unchanged={}
for name in before.iterdir():
    if name.name.lower()=='startnet.cmd':continue
    assert sha(name)==sha(after/name.name),name.name
    unchanged[name.name]=sha(name)
assert sha(after/'DadaESPPath.exe')==manifest['probe_sha256']
assert (after/'startnet.cmd').read_bytes()==startup.read_bytes()
if port_probe:assert sha(after/'DadaUsbPorts.exe')==port_manifest['probe_sha256']
run('verify',wim)
receipt=dict(operation='automatic read-only USB/PnP capture to guarded ESP',probe_label=label,
             windows_build='26100.9457 ARM64',firmware_commit=manifest['firmware_commit'],
             source_wim_sha256=sha(base),wim_sha256=sha(wim),wim_bytes=wim.stat().st_size,
             probe_sha256=manifest['probe_sha256'],startnet_sha256=sha(startup),
             unchanged_binaries=unchanged,only_injected_paths=['Windows/System32/DadaESPPath.exe','Windows/System32/startnet.cmd']+(['Windows/System32/DadaUsbPorts.exe'] if port_probe else []),
             port_probe_sha256=port_manifest['probe_sha256'] if port_probe else None,
             capture_filename=label+'-USB.TXT',device_result='not-tested',success_action='wpeutil reboot')
(out/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps(receipt,indent=2))
