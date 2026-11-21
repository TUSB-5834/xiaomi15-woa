"""Capture dada split ADSP firmware; stage only a new, checked ESP directory."""
import argparse
import datetime
import hashlib
import io
import json
import re
import shlex
import shutil
import struct
import subprocess
import tarfile
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('--serial', required=True)
p.add_argument('--mode', choices=('capture', 'stage'), required=True)
a = p.parse_args()
w = Path(__file__).resolve().parent.parent
out = w / 'backups/EXP-20261121-R30/stock-adsp'
receipt = w / f'logs/EXP-20261121-R30/adsp-{a.mode}.json'
adb = shutil.which('adb')
assert adb and not receipt.exists(), 'Preserve existing receipt'
expected = {
    'adsp': ('d6aede1f622b05b25b4a427adcd9b051466fa4beb59893b14787cb492660f501', 0x4580000),
    'adsp_dtb': ('037010831444dc2cf683ac2d912d158edbccbdc916cf28f064a1e00d43f22052', 0x80000),
}


def root(c, timeout=30):
    r = subprocess.run([adb, '-s', a.serial, 'exec-out', 'su -c ' + shlex.quote(c)],
                       capture_output=True, timeout=timeout, check=True)
    return r.stdout


def sha(d):
    return hashlib.sha256(d).hexdigest()


assert root('getprop ro.product.device').strip() == b'dada'
record = dict(time=datetime.datetime.now().astimezone().isoformat(), mode=a.mode,
              state='pending', partition_changes=False, boot_file_changes=False)
receipt.parent.mkdir(parents=True, exist_ok=True)


def save():
    receipt.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')


save()
if a.mode == 'capture':
    assert not out.exists(), 'Preserve previous captured firmware'
    sizes = {}
    for name, (digest, limit) in expected.items():
        data = root('cat /vendor/firmware_mnt/image/' + name + '.mdt')
        assert sha(data) == digest
        hdr = struct.unpack_from('<16sHHIIIIIHHHHHH', data)
        assert hdr[0][:7] == b'\x7fELF\x01\x01\x01' and hdr[9] == 32
        assert hdr[5] + hdr[10] * 32 <= len(data)
        sizes[name + '.mdt'] = len(data)
        valid = []
        for i in range(hdr[10]):
            seg = struct.unpack_from('<8I', data, hdr[5] + 32 * i)
            if seg[0] != 1 or not seg[5] or seg[6] & (7 << 24) == 2 << 24:
                continue
            assert seg[4] <= seg[5]
            valid.append(seg)
            if seg[4]:
                sizes[f'{name}.b{i:02d}'] = seg[4]
        lo = min(s[3] for s in valid)
        hi = max((s[3] + s[5] + 4095) & ~4095 for s in valid)
        assert any(s[6] & (1 << 27) for s in valid) and hi - lo <= limit
    assert all(re.fullmatch(r'adsp(?:_dtb)?\.(?:mdt|b\d\d)', n) for n in sizes)
    data = root('tar -cf - -C /vendor/firmware_mnt/image ' + ' '.join(sorted(sizes)), 120)
    blobs = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        members = archive.getmembers()
        assert len(members) == len(sizes)
        for member in members:
            assert member.isfile() and member.name in sizes and member.name not in blobs
            assert member.size == sizes[member.name]
            blob = archive.extractfile(member).read()
            assert len(blob) == sizes[member.name]
            blobs[member.name] = blob
    assert blobs.keys() == sizes.keys()
    out.mkdir(parents=True)
    manifest = {}
    for name, blob in sorted(blobs.items()):
        (out / name).write_bytes(blob)
        manifest[name] = dict(bytes=len(blob), sha256=sha(blob))
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    record.update(state='captured', files=len(manifest), bytes=sum(sizes.values()),
                  source='/vendor/firmware_mnt/image', directory=str(out))
else:
    manifest = json.loads((out / 'manifest.json').read_text())
    bundle = out.parent / 'stock-adsp-r30.tar'
    assert not bundle.exists(), 'Preserve existing deployment bundle'
    for name, info in manifest.items():
        assert re.fullmatch(r'adsp(?:_dtb)?\.(?:mdt|b\d\d)', name)
        data = (out / name).read_bytes()
        assert len(data) == info['bytes'] and sha(data) == info['sha256']
    sums = ''.join(info['sha256'] + '  ' + name + '\n' for name, info in sorted(manifest.items())).encode()
    with tarfile.open(bundle, 'w') as archive:
        for name in sorted(manifest):
            archive.add(out / name, arcname=name, recursive=False)
        entry = tarfile.TarInfo('SHA256SUMS'); entry.size = len(sums)
        archive.addfile(entry, io.BytesIO(sums))
    incoming = '/data/local/tmp/dada-stock-adsp-r30.tar'
    assert root('if test -e ' + incoming + '; then echo yes; else echo no; fi').strip() == b'no'
    subprocess.run([adb, '-s', a.serial, 'push', str(bundle), incoming], capture_output=True, timeout=120, check=True)
    assert root('sha256sum ' + incoming, 120).decode().split()[0] == sha(bundle.read_bytes())
    assert int(root('blockdev --getsize64 /dev/block/by-name/esp')) == 1200619520
    mount = '/data/local/tmp/dada-adsp-r30-esp'
    assert mount.encode() not in root('cat /proc/mounts')
    root('mkdir -p ' + mount)
    root('mount -t vfat -o rw /dev/block/by-name/esp ' + mount)
    try:
        dest = mount + '/EFI/DADA/ADSP-R30'
        assert root('if test -e ' + dest + '; then echo yes; else echo no; fi').strip() == b'no'
        free = int(root('df -k ' + mount).decode().splitlines()[-1].split()[3]) * 1024
        assert free > sum(v['bytes'] for v in manifest.values()) + 8 * 1024**2
        root('mkdir ' + dest)
        root('tar -xf ' + incoming + ' -C ' + dest, 120)
        root('sync', 120)
        result = root('cd ' + dest + ' && sha256sum -c SHA256SUMS', 120).decode()
        assert len(result.splitlines()) == len(manifest) and all(s.endswith(': OK') for s in result.splitlines())
        record.update(state='staged and readback verified', files=len(manifest), device_directory='/EFI/DADA/ADSP-R30',
                      bundle_sha256=sha(bundle.read_bytes()))
    finally:
        root('umount ' + mount)
save()
print(json.dumps(record, indent=2))
