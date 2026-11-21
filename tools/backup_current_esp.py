"""Read an unmounted ESP and preserve current GPT metadata with verified hashes."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil
import subprocess
from pathlib import Path
from dada_platform_tools import platform_tool

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--audit', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--receipt', type=Path, required=True)
args = parser.parse_args()
adb = platform_tool('adb')
assert adb and args.output.is_absolute()
partial = args.output.with_suffix(args.output.suffix + '.partial')
assert not args.output.exists() and not partial.exists() and not args.receipt.exists()
args.output.parent.mkdir(parents=True, exist_ok=True)
args.receipt.parent.mkdir(parents=True, exist_ok=True)
expected = 1200619520
assert shutil.disk_usage(args.output.parent).free > expected + 1024 ** 3


def root(command, timeout=30):
    result = subprocess.run([adb, '-s', args.serial, 'exec-out', 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout


assert root('getprop ro.product.device').strip() == b'dada'
assert root('readlink -f /dev/block/by-name/esp').strip() == b'/dev/block/sda35'
assert int(root('blockdev --getsize64 /dev/block/sda35')) == expected
assert b'TYPE="vfat"' in root('blkid /dev/block/sda35')
assert not any(b'/dev/block/sda35 ' in line or b'/dev/block/by-name/esp ' in line
               for line in root('cat /proc/mounts').splitlines()), 'ESP must be unmounted'
metadata = {}
for start, count, filename in ((1, 1, 'primary-gpt-header.bin'),
                               (2, 4, 'primary-gpt-entries.bin'),
                               (128619515, 4, 'backup-gpt-entries.bin'),
                               (128619519, 1, 'backup-gpt-header.bin')):
    data = root(f'dd if=/dev/block/sda bs=4096 skip={start} count={count} 2>/dev/null')
    saved = (args.audit / filename).read_bytes()
    assert data[:len(saved)] == saved and len(data) == count * 4096, 'GPT changed: ' + filename
    destination = args.output.parent / filename
    assert not destination.exists(), 'Preserve an existing recovery copy'
    destination.write_bytes(saved)
    assert destination.read_bytes() == saved
    metadata[filename] = dict(path=str(destination), bytes=len(saved),
                              sha256=hashlib.sha256(saved).hexdigest(), start_lba=start)

receipt = dict(operation='read-only current ESP and GPT backup', source='/dev/block/sda35',
               output=str(args.output), expected_bytes=expected, bytes=0, gpt=metadata,
               started=datetime.datetime.now().astimezone().isoformat(), state='copying')


def save():
    args.receipt.write_text(json.dumps(receipt, indent=2) + '\n')


save()
process = None
try:
    digest = hashlib.sha256()
    with args.receipt.with_suffix('.stderr.private.txt').open('wb') as errors:
        process = subprocess.Popen([adb, '-s', args.serial, 'exec-out', 'su -c ' +
                                    shlex.quote('cat /dev/block/sda35')],
                                   stdout=subprocess.PIPE, stderr=errors,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        with partial.open('xb') as target:
            while block := process.stdout.read(1024 ** 2):
                target.write(block)
                digest.update(block)
                receipt['bytes'] += len(block)
                assert receipt['bytes'] <= expected
            target.flush()
        assert process.wait(timeout=15) == 0 and receipt['bytes'] == expected
    receipt['state'] = 'verifying'
    save()
    device_sha = root('sha256sum /dev/block/sda35', timeout=120).decode().split()[0]
    with partial.open('rb') as saved_file:
        saved_sha = hashlib.file_digest(saved_file, 'sha256').hexdigest()
    assert digest.hexdigest() == device_sha == saved_sha, 'ESP backup hash mismatch'
    partial.rename(args.output)
    receipt.update(state='verified', sha256=saved_sha,
                   ended=datetime.datetime.now().astimezone().isoformat())
    save()
    print(json.dumps(dict(state='verified', bytes=expected, sha256=saved_sha, output=str(args.output))))
except BaseException as error:
    if process and process.poll() is None:
        process.terminate()
    receipt.update(state='failed; partial preserved', error=str(error))
    save()
    raise
