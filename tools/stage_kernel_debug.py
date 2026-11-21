"""Back up, atomically stage, or restore only R8's phone ESP BCD over root ADB."""
import argparse
import hashlib
import json
import re
import shlex
import shutil
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--restore', action='store_true')
parser.add_argument('--experiment', default='EXP-20261120-R8')
parser.add_argument('--candidate', default='r8')
parser.add_argument('--after-boot-audit', type=Path, help='Restore a boot-mutated hive only after a logical BCD comparison and private backup')
args = parser.parse_args()
if not re.fullmatch(r'EXP-\d{8}-R\d+', args.experiment):
    raise SystemExit('Expected experiment EXP-YYYYMMDD-RN')
if not re.fullmatch(r'r\d+', args.candidate):
    raise SystemExit('Expected candidate rN')
workspace = Path(__file__).resolve().parent.parent
candidate_dir = workspace / 'artifacts' / ('dada-kernel-debug-' + args.candidate)
baseline_sha = '18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c'
candidate_sha = json.loads((candidate_dir / 'verification.json').read_text())['candidate_sha256']
backup = workspace / 'backups' / args.experiment / 'BCD-before.private'
log_dir = workspace / 'logs' / args.experiment
log_dir.mkdir(parents=True, exist_ok=True)
adb = shutil.which('adb')
if not adb:
    raise SystemExit('ADB unavailable')
mount = '/data/local/tmp/dada-woa-r8-esp'
destination = mount + '/EFI/Microsoft/Boot/BCD'
incoming = '/data/local/tmp/dada-woa-r8-BCD-incoming'
source = backup if args.restore else candidate_dir / 'BCD'
expected = baseline_sha if args.restore else candidate_sha
assert hashlib.sha256(source.read_bytes()).hexdigest() == expected
expected_current = candidate_sha if args.restore else baseline_sha
if args.after_boot_audit:
    assert args.restore, 'Boot mutation audit is only for restoration'
    audit = json.loads(args.after_boot_audit.read_text())
    assert audit['candidate_sha256'] == candidate_sha
    assert audit['logical_elements_equal'] and audit['changed_elements'] == []
    after_boot_backup = workspace / 'backups' / args.experiment / 'BCD-after-boot.private'
    assert hashlib.sha256(after_boot_backup.read_bytes()).hexdigest() == audit['after_boot_sha256']
    expected_current = audit['after_boot_sha256']


def root(command, service='shell'):
    result = subprocess.run([adb, '-s', args.serial, service, 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=35)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace') or result.stdout.decode(errors='replace'))
    return result.stdout


def digest(path):
    return root('sha256sum ' + shlex.quote(path)).decode().split()[0]


assert mount.encode() not in root('cat /proc/mounts'), 'Dedicated mount already in use'
root('mkdir -p ' + mount)
root('mount -t vfat -o rw /dev/block/by-name/esp ' + mount)
try:
    current = digest(destination)
    assert current == expected_current, 'Current BCD differs from expected state'
    if not args.restore:
        assert not backup.exists(), 'Preserve prior backup and use a new experiment'
        data = root('cat ' + destination, 'exec-out')
        assert hashlib.sha256(data).hexdigest() == baseline_sha
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(data)
    result = subprocess.run([adb, '-s', args.serial, 'push', str(source), incoming], capture_output=True, timeout=35)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    assert digest(incoming) == expected
    root('cp ' + incoming + ' ' + destination + '.dada-r8-new')
    assert digest(destination + '.dada-r8-new') == expected
    root('mv ' + destination + '.dada-r8-new ' + destination)
    root('sync')
    assert digest(destination) == expected
    receipt = dict(operation='restore' if args.restore else 'stage', before_sha256=current,
                   after_sha256=expected, backup=str(backup), only_file='EFI/Microsoft/Boot/BCD',
                   result='readback verified')
    if args.after_boot_audit:
        receipt['boot_mutation_audit'] = str(args.after_boot_audit)
        receipt['logical_candidate_elements_unchanged'] = True
    (log_dir / ('bcd-restored.json' if args.restore else 'bcd-staged.json')).write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({k: v for k, v in receipt.items() if k != 'backup'}, indent=2))
finally:
    root('umount ' + mount)
