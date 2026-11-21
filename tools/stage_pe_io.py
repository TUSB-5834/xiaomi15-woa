"""Stage one verified R19 WIM or collect its files and restore the original PE."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil
import subprocess
import re
from pathlib import Path
from dada_platform_tools import platform_tool

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--mode', choices=('stage', 'collect-restore'), required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--candidate-wim', type=Path, default=Path('artifacts/winpe-io-r19/boot.wim'))
parser.add_argument('--restore-bcd-audit', type=Path)
parser.add_argument('--base-wim', type=Path, default=Path('artifacts/winpe-arm64-26100/media/sources/boot.wim'))
parser.add_argument('--baseline-log', default='BASELINE-R18.TXT')
parser.add_argument('--userdata-rollback', action='store_true', help='Preserve a checked rollback on userdata when ESP lacks duplicate-WIM space')
args = parser.parse_args()
workspace = Path(__file__).resolve().parent.parent
args.output.mkdir(parents=True, exist_ok=True)
adb = platform_tool('adb')
assert adb
base = args.base_wim if args.base_wim.is_absolute() else workspace / args.base_wim
candidate = args.candidate_wim if args.candidate_wim.is_absolute() else workspace / args.candidate_wim
manifest = json.loads((candidate.parent / 'verification.json').read_text())
label = manifest.get('probe_label', 'R19')
assert label.startswith('R') and label[1:].isdigit()
backup = json.loads((workspace / 'logs/r19-esp-backup/receipt.json').read_text())
assert backup['state'] == 'verified' and Path(backup['output']).stat().st_size == 1200619520
expected_base = manifest.get('source_wim_sha256', '673bfc827157c76000abedc7ccdc39489cc85d66fe0931a871efe52279bb346e')
expected_bcd = '18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c'
assert re.fullmatch(r'BASELINE-R\d+\.TXT', args.baseline_log)
usb_capture = manifest.get('capture_filename') == label + '-USB.TXT'
capture_names = (args.baseline_log, label + '-USB.TXT') if usb_capture else (args.baseline_log, label + '-IO.RESULT.TXT', label + '-IO-TEST.BIN')


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


assert sha(base) == expected_base and sha(candidate) == manifest['wim_sha256']
mount = '/data/local/tmp/dada-woa-' + label.lower() + '-esp'
upload = '/data/local/tmp/dada-' + label.lower() + '-' + args.mode + '.wim'
destination = mount + '/sources/boot.wim'
temporary = mount + '/sources/boot.wim.' + label + '-NEW'


def root(command, timeout=30):
    result = subprocess.run([adb, '-s', args.serial, 'exec-out', 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout


def device_sha(path):
    return root('sha256sum ' + shlex.quote(path), timeout=90).decode().split()[0]


assert root('getprop ro.product.device').strip() == b'dada'
assert root('readlink -f /dev/block/by-name/esp').strip() == b'/dev/block/sda35'
assert int(root('blockdev --getsize64 /dev/block/sda35')) == 1200619520
assert mount.encode() not in root('cat /proc/mounts')
receipt_path = args.output / (args.mode + '.json')
assert not receipt_path.exists(), 'Preserve earlier action receipt'
receipt = dict(operation=args.mode, started=datetime.datetime.now().astimezone().isoformat(),
               state='pending', baseline_wim_sha256=expected_base, candidate_wim_sha256=manifest['wim_sha256'],
               esp_backup=backup['output'], files={}, partition_changes=False)


def save():
    receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')


def exists(path):
    return root('if test -e ' + shlex.quote(path) + '; then echo yes; else echo no; fi').strip() == b'yes'


source = candidate if args.mode == 'stage' else base
target_sha = manifest['wim_sha256'] if args.mode == 'stage' else expected_base
current_sha = expected_base if args.mode == 'stage' else manifest['wim_sha256']
save()
subprocess.run([adb, '-s', args.serial, 'push', str(source), upload],
               capture_output=True, timeout=180, check=True)
assert device_sha(upload) == target_sha, 'Upload hash mismatch'
root('mkdir -p ' + mount)
root('mount -t vfat -o rw /dev/block/by-name/esp ' + mount)
try:
    assert device_sha(destination) == current_sha, 'Unexpected current WIM; leaving it intact'
    assert not exists(temporary), 'Preserve an existing temporary WIM'
    if args.mode == 'stage':
        if args.restore_bcd_audit:
            audit = json.loads(args.restore_bcd_audit.read_text())
            bcd_path = mount + '/EFI/Microsoft/Boot/BCD'
            bcd_source = workspace / 'artifacts/winpe-arm64-26100/media/EFI/Microsoft/Boot/BCD'
            bcd_saved = workspace / 'backups' / args.restore_bcd_audit.parent.name / 'BCD-after-boot.private'
            assert audit['candidate_sha256'] == expected_bcd and audit['logical_elements_equal']
            assert audit['changed_elements'] == [] and sha(bcd_saved) == audit['after_boot_sha256']
            assert device_sha(bcd_path) == audit['after_boot_sha256'] and sha(bcd_source) == expected_bcd
            bcd_upload = '/data/local/tmp/dada-ordinary-BCD-restored'
            subprocess.run([adb, '-s', args.serial, 'push', str(bcd_source), bcd_upload],capture_output=True,check=True,timeout=30)
            assert device_sha(bcd_upload) == expected_bcd
            root('cp ' + bcd_upload + ' ' + bcd_path + '.dada-ordinary-new')
            assert device_sha(bcd_path + '.dada-ordinary-new') == expected_bcd
            root('mv ' + bcd_path + '.dada-ordinary-new ' + bcd_path)
            root('sync')
            assert device_sha(bcd_path) == expected_bcd
            receipt['bcd_boot_hive_logically_equal_restore'] = str(args.restore_bcd_audit)
        assert device_sha(mount + '/EFI/Microsoft/Boot/BCD') == expected_bcd, 'Require ordinary BCD'
        for name in capture_names[1:]:
            assert not exists(mount + '/EFI/DADA/' + name), 'Probe must only CREATE_NEW'
    else:
        for name in capture_names:
            path = mount + '/EFI/DADA/' + name
            if not exists(path):
                receipt['files'][name] = dict(state='absent')
                continue
            data = root('cat ' + shlex.quote(path))
            saved = args.output / name
            assert not saved.exists()
            saved.write_bytes(data)
            digest = sha(saved)
            assert device_sha(path) == digest, 'Capture hash mismatch: ' + name
            receipt['files'][name] = dict(state='captured', bytes=len(data), sha256=digest)
        result = args.output / (label + '-IO.RESULT.TXT')
        test = args.output / (label + '-IO-TEST.BIN')
        if usb_capture:
            usb_log = args.output / (label + '-USB.TXT')
            receipt['usb_capture_complete'] = usb_log.is_file() and ('DADA_USB_' + label + '_COMPLETE').encode() in usb_log.read_bytes()
        else:
            receipt['probe_complete'] = result.is_file() and ('DADA_IO_' + label + '_COMPLETE').encode() in result.read_bytes()
            receipt['android_readback_match'] = test.is_file() and test.stat().st_size == 1048576 and \
                sha(test) == 'd6aaa25cf44ef6a7c7312f2b563e46ccc3953c9d7dfeb0e5ba439c5ef6269153'
    free = int(root('df -k ' + mount).decode().splitlines()[-1].split()[3]) * 1024
    rollback = None
    if free <= source.stat().st_size + 8*1024**2:
        assert args.userdata_rollback, 'ESP lacks space for atomic duplicate; current WIM intact'
        rollback = '/data/local/tmp/dada-' + label.lower() + '-rollback-before-' + args.mode + '.wim'
        assert not exists(rollback), 'Preserve earlier userdata rollback'
        assert int(root('df -k /data').decode().splitlines()[-1].split()[3])*1024 > max(base.stat().st_size,candidate.stat().st_size)+64*1024**2
        root('cp ' + destination + ' ' + rollback, timeout=120)
        root('sync', timeout=120)
        assert device_sha(rollback) == current_sha
        receipt.update(replacement_mode='checked userdata rollback before temporary ESP replacement',
                       rollback_path=rollback, rollback_sha256=current_sha, state='rollback verified; replacing WIM only')
        save()
    try:
        if rollback is not None:
            root('rm ' + destination)
        root('cp ' + upload + ' ' + temporary, timeout=120)
        root('sync', timeout=120)
        assert device_sha(temporary) == target_sha, 'New WIM copy hash mismatch'
        root('mv ' + temporary + ' ' + destination)
        root('sync', timeout=120)
        assert device_sha(destination) == target_sha, 'Restored/staged WIM readback mismatch'
    except BaseException as error:
        receipt.update(state='WIM replacement failed', error=str(error)); save()
        if rollback is not None:
            try:
                assert device_sha(rollback) == current_sha
                for failed_path in (temporary, destination):
                    if exists(failed_path): root('rm ' + failed_path)
                root('cp ' + rollback + ' ' + destination, timeout=120)
                root('sync', timeout=120)
                assert device_sha(destination) == current_sha
                receipt['rollback_state'] = 'previous WIM restored and verified'
            except BaseException as restore_error:
                receipt['rollback_state'] = 'restore pending; Android partitions untouched'
                receipt['rollback_error'] = str(restore_error)
            save()
        raise
    receipt.update(state='readback verified', ended=datetime.datetime.now().astimezone().isoformat())
    save()
finally:
    root('umount ' + mount)
print(json.dumps(receipt, indent=2))
