"""Create a verified, read-only full backup of the existing dada Linux partition."""
import argparse
import datetime
import gzip
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import time
import zlib
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--receipt', type=Path, required=True)
parser.add_argument('--compress-on-device', action='store_true', help='Read through gzip stdin without modifying the source')
args = parser.parse_args()
adb = shutil.which('adb')
if not adb:
    raise SystemExit('ADB unavailable')
expected_bytes = 62824382464
device = '/dev/block/sda36'
partial = args.output.with_suffix(args.output.suffix + '.partial')
assert args.output.is_absolute() and not args.output.exists() and not partial.exists()
assert not args.receipt.exists(), 'Preserve earlier receipt'
assert not args.compress_on_device or args.output.suffix == '.gz'
args.output.parent.mkdir(parents=True, exist_ok=True)
args.receipt.parent.mkdir(parents=True, exist_ok=True)
assert shutil.disk_usage(args.output.parent).free > expected_bytes + 2 * 1024 ** 3, 'Insufficient backup space'


def root(command, timeout=30):
    result = subprocess.run([adb, '-s', args.serial, 'exec-out', 'su -c ' + shlex.quote(command)],
                            capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return result.stdout


assert root('getprop ro.product.device').strip() == b'dada'
assert int(root('blockdev --getsize64 ' + device)) == expected_bytes
assert b'TYPE="ext4"' in root('blkid ' + device)
assert not any(device.encode() in line or b'/dev/block/by-name/Linux' in line
               for line in root('cat /proc/mounts').splitlines()), 'Linux must be unmounted'
receipt = dict(operation='read-only full Linux partition backup', source=device,
               output=str(args.output), partial=str(partial), expected_bytes=expected_bytes,
               started=datetime.datetime.now().astimezone().isoformat(), state='copying', bytes=0,
               compression='gzip level 1 on device' if args.compress_on_device else 'none', stored_bytes=0)


def save():
    args.receipt.write_text(json.dumps(receipt, indent=2) + '\n')


save()
process = None
try:
    digest = hashlib.sha256()
    decoder = zlib.decompressobj(31) if args.compress_on_device else None
    started = last_report = time.monotonic()
    with args.receipt.with_suffix('.stderr.private.txt').open('wb') as errors:
        read_command = 'gzip -1 -c < ' + device if args.compress_on_device else 'cat ' + device
        process = subprocess.Popen([adb, '-s', args.serial, 'exec-out', 'su -c ' + shlex.quote(read_command)],
                                   stdout=subprocess.PIPE, stderr=errors, creationflags=subprocess.CREATE_NO_WINDOW)
        with partial.open('xb') as target:
            while block := process.stdout.read(1024 ** 2):
                target.write(block)
                receipt['stored_bytes'] += len(block)
                if decoder:
                    pending = block
                    while True:
                        decoded = decoder.decompress(pending, 8 * 1024 ** 2)
                        digest.update(decoded)
                        receipt['bytes'] += len(decoded)
                        pending = decoder.unconsumed_tail
                        if not pending and len(decoded) < 8 * 1024 ** 2:
                            break
                    assert not decoder.unused_data, 'Unexpected trailing gzip data'
                else:
                    digest.update(block)
                    receipt['bytes'] += len(block)
                assert receipt['bytes'] <= expected_bytes, 'Unexpected bytes in binary stream'
                now = time.monotonic()
                if now - last_report >= 25:
                    save()
                    speed = receipt['bytes'] / (now - started) / 1024 ** 2
                    print(f"Backup {receipt['bytes'] / expected_bytes:.1%}, {speed:.1f} MiB/s", flush=True)
                    last_report = now
            target.flush()
        assert not decoder or decoder.eof, 'Incomplete gzip stream'
        assert process.wait(timeout=15) == 0 and receipt['bytes'] == expected_bytes, 'Incomplete backup'
    receipt['state'] = 'verifying source'
    save()
    print('Copy complete; checking device SHA256', flush=True)
    source_sha = root('sha256sum ' + device, timeout=300).decode().split()[0]
    assert re.fullmatch('[0-9a-f]{64}', source_sha) and source_sha == digest.hexdigest(), 'Source SHA mismatch'
    print('Device SHA256 matches; checking saved file', flush=True)
    receipt['state'] = 'verifying saved file'
    save()
    stored = hashlib.sha256()
    saved_bytes = 0
    open_saved = gzip.open if args.compress_on_device else open
    with open_saved(partial, 'rb') as source:
        while block := source.read(8 * 1024 ** 2):
            stored.update(block)
            saved_bytes += len(block)
    assert stored.hexdigest() == source_sha and saved_bytes == expected_bytes, 'Saved file SHA mismatch'
    assert int(root('blockdev --getsize64 ' + device)) == expected_bytes
    partial.rename(args.output)
    receipt.update(state='verified', sha256=source_sha,
                   ended=datetime.datetime.now().astimezone().isoformat())
    save()
    print(json.dumps(dict(state='verified', bytes=expected_bytes, sha256=source_sha, output=str(args.output))), flush=True)
except BaseException as error:
    if process and process.poll() is None:
        process.terminate()
    receipt.update(state='failed; partial preserved', error=str(error))
    save()
    raise
