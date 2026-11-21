"""Read dada's current UFS/partition inventory without writing block devices."""
import argparse
import hashlib
import json
import shlex
import shutil
import struct
import subprocess
from pathlib import Path
from dtb_inventory import read_nodes, decode

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
assert not args.output.exists(), 'Preserve prior audit'
adb = shutil.which('adb')
assert adb

def command(argv):
    result = subprocess.run([adb, '-s', args.serial] + argv, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace') or result.stdout.decode(errors='replace'))
    return result.stdout

def root(text):
    return command(['exec-out', 'su -c ' + shlex.quote(text)])

assert command(['shell', 'getprop', 'ro.product.device']).strip() == b'dada'
dtb = root('cat /sys/firmware/fdt')
digest = hashlib.sha256(dtb).hexdigest()
nodes = read_nodes(dtb)
baseline = Path(__file__).resolve().parent.parent / 'backups/device-20261114/live.dtb'
baseline_data = baseline.read_bytes()
assert hashlib.sha256(baseline_data).hexdigest() == '4e403756427f22c5bdb4defece86bb517e3733fc256de941e9b7a8afd83a7f15'
baseline_nodes = read_nodes(baseline_data)
ufs = nodes['/soc/ufshc@1d84000']
critical = ('compatible', 'reg', 'reg-names', 'interrupts', 'iommus', 'dma-coherent')
assert all(ufs[k] == baseline_nodes['/soc/ufshc@1d84000'][k] for k in critical), 'Live UFS resources changed'
assert struct.unpack('>8I', ufs['reg']) == (0x1d84000, 0x3000, 0x1d88000, 0x18000, 0x1da5000, 0x2000, 0x1da4000, 0x10)
assert struct.unpack('>3I', ufs['interrupts']) == (0, 265, 4)
assert struct.unpack('>3I', ufs['iommus'])[1:] == (0x60, 0)
assert 'dma-coherent' in ufs
args.output.mkdir(parents=True)
(args.output / 'live.dtb').write_bytes(dtb)
changed = [name + ':' + key for name in set(nodes) | set(baseline_nodes)
           for key in set(nodes.get(name, {})) | set(baseline_nodes.get(name, {}))
           if nodes.get(name, {}).get(key) != baseline_nodes.get(name, {}).get(key)]
reads = {
    'partitions.txt': 'cat /proc/partitions',
    'by-name.txt': 'ls -l /dev/block/by-name',
    'scsi-hosts.txt': 'ls -l /sys/class/scsi_host; cat /sys/class/scsi_host/host*/proc_name',
    'ufs-platform.txt': 'ls -ld /sys/bus/platform/devices/*1d84000*; ls /sys/bus/platform/devices/*1d84000*',
    'ufs-kernel-log.private.txt': 'dmesg | grep -iE "ufsh|ufs |mcq|scsi host|scsi [0-9]"',
}
manifest = {}
for filename, query in reads.items():
    data = root(query)
    (args.output / filename).write_bytes(data)
    manifest[filename] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), query=query)
result = dict(device='dada', dtb_sha256=digest,
              baseline_dtb_sha256=hashlib.sha256(baseline_data).hexdigest(),
              live_ufs_resources_match_baseline=True, changed_dtb_property_names=sorted(changed),
              node='/soc/ufshc@1d84000', resources={k: decode(ufs[k]) for k in ('compatible', 'reg', 'reg-names', 'interrupts', 'iommus')},
              dma_coherent=True, gsi=297, reads=manifest, operation='read-only Android inventory')
(args.output / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
print('Verified live dada DTB: UFS HCI 0x1D84000+0x3000, GSI297, SID0x60, coherent DMA; partition and driver inventory saved privately')
