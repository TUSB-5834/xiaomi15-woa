"""Export only the original installation PE index for the audited full-Windows kernel."""
import argparse, hashlib, json, os, shutil, subprocess
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('--output',type=Path,required=True); a=p.parse_args()
w=Path(__file__).resolve().parent.parent; out=a.output if a.output.is_absolute() else w/a.output
assert not out.exists(); out.mkdir(parents=True)
iso=Path('/mnt/dada-windows-iso'); iso.mkdir(exist_ok=True)
if subprocess.run(['mountpoint','-q',str(iso)]).returncode:
    subprocess.run(['mount','-t','drvfs','D:',str(iso),'-o','ro'],check=True)
tool=w/'environment/tools/usr/bin/wimlib-imagex'
env=dict(os.environ,LD_LIBRARY_PATH=str(w/'environment/tools/usr/lib/x86_64-linux-gnu'))
records=[]
def run(*argv):
    r=subprocess.run([str(tool),*map(str,argv)],capture_output=True,env=env)
    records.append(dict(argv=list(map(str,argv)),returncode=r.returncode,output=(r.stdout+r.stderr).decode(errors='replace')))
    (out/'commands.json').write_text(json.dumps(records,indent=2)+'\n')
    assert r.returncode==0,records[-1]['output']; return r.stdout
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
source=iso/'sources/boot.wim'; assert source.stat().st_size==700187372
source_sha=sha(source)
target=out/'boot.wim'; run('export',source,'1',target,'--boot','--compress=LZX')
run('verify',target)
info=run('info',target); (out/'info.txt').write_bytes(info)
extracted=out/'binaries'; extracted.mkdir()
run('extract',target,'1','/Windows/System32/ntoskrnl.exe','/Windows/System32/drivers/storufs.sys',
    '/Windows/System32/Boot/winload.efi','/Windows/Boot/EFI/bootmgfw.efi','/Windows/System32/startnet.cmd',
    '--dest-dir='+str(extracted),'--no-acls')
expected=json.loads((w/'artifacts/windows-26300-inventory-retry2/inventory.json').read_text())['binaries']
hashes={}
for name in ('ntoskrnl.exe','storufs.sys','winload.efi','bootmgfw.efi'):
    digest=sha(extracted/name); assert digest==expected['professional/'+name]['sha256']; hashes[name]=digest
shutil.copyfile(extracted/'bootmgfw.efi',out/'bootmgfw.efi')
shutil.copyfile(iso/'boot/boot.sdi',out/'boot.sdi')
receipt=dict(operation='original ISO PE index 1 export; no injected program or driver',windows_build='26100.9457 ARM64',
             full_windows_edition='26300.9457 Professional index 3',source_wim_sha256=source_sha,
             wim_sha256=sha(target),wim_bytes=target.stat().st_size,binary_sha256=hashes,
             boot_sdi_sha256=sha(out/'boot.sdi'),device_result='not-tested')
(out/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n'); print(json.dumps(receipt,indent=2))
