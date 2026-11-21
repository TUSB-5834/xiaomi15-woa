"""Verify a checked dada image and perform one USB fastboot boot, without flashing."""
import argparse
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from dada_platform_tools import platform_tool

parser = argparse.ArgumentParser()
parser.add_argument('--serial', required=True)
parser.add_argument('--candidate', required=True)
parser.add_argument('--source', required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
if not re.fullmatch(r'r\d+', args.candidate) or not re.fullmatch(r'[0-9a-f]{40}', args.source):
    raise SystemExit('Require candidate rN and full source commit')
workspace = Path(__file__).resolve().parent.parent
image = workspace / 'artifacts' / f'dada-woa-{args.candidate}' / 'boot.img'
verification = workspace / 'logs' / f'restart-build-{args.candidate}' / 'host-verification.json'
fastboot = Path(platform_tool('fastboot'))
adb = platform_tool('adb')
if not adb or not fastboot.is_file():
    raise SystemExit('Dedicated platform tools unavailable')
image_hash = hashlib.sha256(image.read_bytes()).hexdigest()
if json.loads(verification.read_text(encoding='utf-8'))['boot_sha256'] != image_hash:
    raise SystemExit('Image changed after host verification')
receipt = dict(source=args.source, boot_sha256=image_hash, candidate=args.candidate,
               boot_mode='USB fastboot boot', commands=[], result='pending')
args.output.parent.mkdir(parents=True, exist_ok=True)


def save():
    args.output.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')


def command(argv, timeout=20, check=True):
    started = datetime.datetime.now().astimezone().isoformat()
    result = subprocess.run([str(a) for a in argv], capture_output=True, timeout=timeout)
    output = (result.stdout + result.stderr).decode(errors='replace')
    receipt['commands'].append(dict(started=started, argv=[str(a) for a in argv],
                                    returncode=result.returncode, output=output))
    save()
    if check and result.returncode:
        raise RuntimeError(output)
    return output


try:
    if command([adb, '-s', args.serial, 'get-state']).strip() != 'device':
        raise RuntimeError('Target is not online in Android')
    if command([adb, '-s', args.serial, 'shell', 'getprop', 'ro.product.device']).strip() != 'dada':
        raise RuntimeError('Android product is not dada')
    command([adb, '-s', args.serial, 'reboot', 'bootloader'])
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        devices = command([fastboot, 'devices'])
        if any(line.split()[:1] == [args.serial] for line in devices.splitlines()):
            break
        time.sleep(1)
    else:
        raise RuntimeError('Target did not become available in fastboot within 60 seconds')
    if not re.search(r'product:\s*dada(?:\s|$)', command([fastboot, '-s', args.serial, 'getvar', 'product'])):
        raise RuntimeError('Fastboot product is not dada')
    command([fastboot, '-s', args.serial, 'getvar', 'current-slot'])
    receipt['boot_started'] = datetime.datetime.now().astimezone().isoformat()
    output = command([fastboot, '-s', args.serial, 'boot', image], timeout=40)
    if 'OKAY' not in output or 'Booting' not in output:
        raise RuntimeError('Missing successful fastboot boot acknowledgement')
    receipt['result'] = 'temporary boot sent; hardware outcome pending'
    save()
    print(json.dumps({k: v for k, v in receipt.items() if k != 'commands'}, indent=2))
except Exception as error:
    receipt['result'] = 'failed'
    receipt['error'] = str(error)
    save()
    raise
