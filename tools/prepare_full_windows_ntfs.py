"""Apply the selected ARM64 Professional image to a new offline NTFS file on G:, never a disk."""
import datetime, hashlib, json, os, shutil, struct, subprocess, time
from pathlib import Path
w=Path(__file__).resolve().parent.parent
out=w/'logs/full-windows-ntfs-preparation';out.mkdir(parents=True,exist_ok=False)
iso=Path('/mnt/dada-windows-iso');g=Path('/mnt/dada-media-g')
for mount,drive in ((iso,'D:'),(g,'G:')):
    mount.mkdir(exist_ok=True)
    if subprocess.run(['mountpoint','-q',str(mount)]).returncode:
        subprocess.run(['mount','-t','drvfs',drive,str(mount)]+(['-o','ro'] if drive=='D:' else []),check=True)
folder=g/'dada-woa-media/windows-pro-26300-9457';folder.mkdir(parents=True,exist_ok=True)
image=folder/'Windows-NTFS.img';partial=folder/'Windows-NTFS.img.partial'
assert not image.exists() and not partial.exists(),'Preserve an earlier installation image'
size=62807605248;assert shutil.disk_usage(folder).free>size+10*1024**3
source=iso/'sources/install.wim';assert source.stat().st_size==7864545655
receipt=dict(operation='offline ARM64 Professional NTFS file preparation; no physical disk or phone partition operations',
             started=datetime.datetime.now().astimezone().isoformat(),image=str(image),bytes=size,
             sector_bytes=4096,partition_start_lba=113285376,index=3,state='preparing')
def save():(out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
save();receipt['install_wim_sha256']=sha(source);save()
with partial.open('xb') as f:f.truncate(size)
with (out/'format.txt').open('wb') as log:
    r=subprocess.run(['/usr/sbin/mkntfs','-F','-Q','-s','4096','-c','4096','-p','113285376','-H','255','-S','63','-L','Windows',str(partial)],stdout=log,stderr=subprocess.STDOUT)
assert r.returncode==0,'Offline NTFS formatting failed; partial retained'
receipt['state']='applying Windows';save();print('Applying Professional index 3 to a new offline NTFS image',flush=True)
tool=w/'environment/tools/usr/bin/wimlib-imagex'
env=dict(os.environ,LD_LIBRARY_PATH=str(w/'environment/tools/usr/lib/x86_64-linux-gnu'))
with (out/'apply.private.txt').open('wb') as log:
    r=subprocess.run([str(tool),'apply',str(source),'3',str(partial),'--check','--strict-acls'],stdout=log,stderr=subprocess.STDOUT,env=env)
assert r.returncode==0,'WIM application failed; inspect retained output'
receipt['state']='verifying boot-critical files';save()
expected=json.loads((w/'artifacts/windows-26300-inventory-retry2/inventory.json').read_text())['binaries']
hashes={}
for path,name in (('/Windows/System32/ntoskrnl.exe','ntoskrnl.exe'),('/Windows/System32/Boot/winload.efi','winload.efi'),
                  ('/Windows/System32/drivers/storufs.sys','storufs.sys'),('/Windows/Boot/EFI/bootmgfw.efi','bootmgfw.efi')):
    r=subprocess.run(['/usr/bin/ntfscat','-f',str(partial),path],capture_output=True)
    assert r.returncode==0,r.stderr.decode(errors='replace')
    digest=hashlib.sha256(r.stdout).hexdigest();assert digest==expected['professional/'+name]['sha256'];hashes[name]=digest
with partial.open('rb') as f:boot=f.read(512)
assert boot[3:11]==b'NTFS    ' and struct.unpack_from('<H',boot,11)[0]==4096 and boot[510:512]==b'\x55\xaa'
assert struct.unpack_from('<I',boot,28)[0]==113285376
assert struct.unpack_from('<HH',boot,24)==(63,255)
assert struct.unpack_from('<Q',boot,40)[0]*4096<=size and partial.stat().st_size==size
partial.rename(image)
receipt.update(state='offline Windows image applied and boot files verified',boot_binary_sha256=hashes,
               ended=datetime.datetime.now().astimezone().isoformat(),device_installed=False,
               windows_boot_result='not-tested',image_sha256='pending transfer/package verification')
save();print(json.dumps(receipt,indent=2),flush=True)
