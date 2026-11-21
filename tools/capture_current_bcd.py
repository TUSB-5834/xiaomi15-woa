"""Save one current phone BCD through a read-only ESP mount, without exposing elements."""
import argparse, hashlib, json, re, shlex, shutil, subprocess
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('--serial',required=True); p.add_argument('--experiment',required=True)
a=p.parse_args(); assert re.fullmatch(r'EXP-\d{8}-R\d+',a.experiment)
w=Path(__file__).resolve().parent.parent; adb=shutil.which('adb'); assert adb
target=w/'backups'/a.experiment/'BCD-after-boot.private'; assert not target.exists()
mount='/data/local/tmp/dada-current-bcd-read'
def root(c):
    r=subprocess.run([adb,'-s',a.serial,'exec-out','su -c '+shlex.quote(c)],capture_output=True,timeout=30)
    assert r.returncode==0,r.stderr.decode(errors='replace'); return r.stdout
assert root('getprop ro.product.device').strip()==b'dada'
assert mount.encode() not in root('cat /proc/mounts')
root('mkdir -p '+mount); root('mount -t vfat -o ro /dev/block/by-name/esp '+mount)
try:
    data=root('cat '+mount+'/EFI/Microsoft/Boot/BCD'); assert data[:4]==b'regf'
    target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(data)
    digest=hashlib.sha256(data).hexdigest()
    assert root('sha256sum '+mount+'/EFI/Microsoft/Boot/BCD').decode().split()[0]==digest
    print(json.dumps(dict(bytes=len(data),sha256=digest,backup=str(target))))
finally: root('umount '+mount)
