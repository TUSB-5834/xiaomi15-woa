"""Stage/restore only the ISO PE WIM and Microsoft loader, with checked rollback inputs."""
import argparse, datetime, hashlib, json, shlex, shutil, subprocess
from pathlib import Path
from dada_platform_tools import platform_tool
p=argparse.ArgumentParser(); p.add_argument('--serial',required=True); p.add_argument('--mode',choices=('stage','restore','verify'),required=True)
p.add_argument('--experiment',required=True); p.add_argument('--bcd-audit',type=Path); a=p.parse_args()
w=Path(__file__).resolve().parent.parent; adb=platform_tool('adb')
candidate=w/'artifacts/winpe-iso-r21'; v=json.loads((candidate/'verification.json').read_text())
logs=w/'logs'/a.experiment; logs.mkdir(parents=True,exist_ok=True)
receipt_path=logs/('iso-pe-'+a.mode+'.json'); assert not receipt_path.exists()
backup=w/'backups'/a.experiment; backup.mkdir(parents=True,exist_ok=True)
base=w/'artifacts/winpe-arm64-26100/media'
files=(('EFI/Microsoft/Boot/bootmgfw.efi',candidate/'bootmgfw.efi','6a5aa7f0bcd53267ae551ebe0b667b4a60eb02535b52b53480173f0c2eb8c332',v['binary_sha256']['bootmgfw.efi']),
       ('sources/boot.wim',candidate/'boot.wim','673bfc827157c76000abedc7ccdc39489cc85d66fe0931a871efe52279bb346e',v['wim_sha256']))
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def root(c,timeout=30):
    r=subprocess.run([adb,'-s',a.serial,'exec-out','su -c '+shlex.quote(c)],capture_output=True,timeout=timeout)
    assert r.returncode==0,r.stderr.decode(errors='replace');return r.stdout
def dsha(path):return root('sha256sum '+shlex.quote(path),120).decode().split()[0]
def push(source,path):
    subprocess.run([adb,'-s',a.serial,'push',str(source),path],capture_output=True,check=True,timeout=180)
    assert dsha(path)==sha(source)
assert root('getprop ro.product.device').strip()==b'dada'
assert int(root('blockdev --getsize64 /dev/block/by-name/esp'))==1200619520
mount='/data/local/tmp/dada-iso-pe-esp'; assert mount.encode() not in root('cat /proc/mounts')
for name,source,old,new in files:assert sha(source)==new and sha(base/name)==old
receipt=dict(mode=a.mode,time=datetime.datetime.now().astimezone().isoformat(),files={},state='pending',partition_changes=False)
def save():receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
save()
root('mkdir -p '+mount);root('mount -t vfat -o rw /dev/block/by-name/esp '+mount)
try:
    assert dsha(mount+'/Boot/boot.sdi')==v['boot_sdi_sha256']
    if a.mode in ('stage','verify'):
        if a.bcd_audit:
            audit=json.loads(a.bcd_audit.read_text()); saved=backup/'BCD-after-boot.private'
            bcd_base=base/'EFI/Microsoft/Boot/BCD'; dest=mount+'/EFI/Microsoft/Boot/BCD'
            assert audit['candidate_sha256']==sha(bcd_base) and audit['logical_elements_equal'] and audit['changed_elements']==[]
            assert sha(saved)==audit['after_boot_sha256']==dsha(dest)
            incoming='/data/local/tmp/dada-r21-ordinary-BCD';push(bcd_base,incoming)
            root('cp '+incoming+' '+dest+'.r21-new');assert dsha(dest+'.r21-new')==sha(bcd_base)
            root('mv '+dest+'.r21-new '+dest);root('sync')
        assert dsha(mount+'/EFI/Microsoft/Boot/BCD')=='18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c'
    elif a.mode=='restore':
        log=mount+'/EFI/DADA/BASELINE-R21.TXT'
        data=root('cat '+log);assert b'DADA WoA baseline R21 begin' in data
        saved_log=logs/'BASELINE-R21.TXT';assert not saved_log.exists();saved_log.write_bytes(data)
        assert sha(saved_log)==dsha(log);receipt['baseline_log_bytes']=len(data)
    for name,new_source,old,new in files:
        dest=mount+'/'+name;expected_current=old if a.mode=='stage' else new
        assert dsha(dest)==expected_current,'Unexpected current file: '+name
        if a.mode=='verify':
            receipt['files'][name]=dict(sha256=new,readback_verified=True,reused_without_replacement=True);save()
            continue
        source=new_source if a.mode=='stage' else base/name; target=new if a.mode=='stage' else old
        if a.mode=='stage' and name.endswith('.efi'):
            saved=backup/'bootmgfw-before.efi';assert not saved.exists()
            saved.write_bytes(root('cat '+dest));assert sha(saved)==old
        incoming='/data/local/tmp/dada-r21-'+Path(name).name;push(source,incoming)
        temporary=dest+'.r21-new'
        assert root('if test -e '+temporary+'; then echo yes; else echo no; fi').strip()==b'no'
        free=int(root('df -k '+mount).decode().splitlines()[-1].split()[3])*1024
        assert free>source.stat().st_size+8*1024**2,'Insufficient ESP space for atomic replacement'
        root('cp '+incoming+' '+temporary,120);root('sync',120);assert dsha(temporary)==target
        root('mv '+temporary+' '+dest);root('sync',120);assert dsha(dest)==target
        receipt['files'][name]=dict(before_sha256=expected_current,after_sha256=target,readback_verified=True);save()
    receipt['state']='readback verified';save()
finally:root('umount '+mount)
print(json.dumps(receipt,indent=2))
