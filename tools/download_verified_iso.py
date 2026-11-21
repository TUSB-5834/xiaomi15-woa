"""Download the observed official Microsoft ISO and verify its published SHA256."""
import argparse
import datetime
import hashlib
import json
import shutil
import time
import urllib.request
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--source', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--receipt', type=Path, required=True)
args = parser.parse_args()
source = json.loads(args.source.read_text(encoding='utf8'))
assert source['url'].startswith('https://software.download.prss.microsoft.com/')
assert len(source['expected_sha256']) == 64
assert args.output.is_absolute() and not args.output.exists()
partial = args.output.with_suffix(args.output.suffix + '.partial')
assert not partial.exists() and not args.receipt.exists(), 'Preserve previous attempt'
args.output.parent.mkdir(parents=True, exist_ok=True)
args.receipt.parent.mkdir(parents=True, exist_ok=True)
assert shutil.disk_usage(args.output.parent).free > 12 * 1024 ** 3
receipt = dict(state='downloading', filename=source['filename'], page=source['page'],
               expected_sha256=source['expected_sha256'], output=str(args.output), bytes=0,
               started=datetime.datetime.now().astimezone().isoformat())


def save():
    args.receipt.write_text(json.dumps(receipt, indent=2) + '\n')


save()
try:
    digest = hashlib.sha256()
    last_report = time.monotonic()
    with urllib.request.urlopen(source['url'], timeout=30) as response, partial.open('xb') as target:
        assert response.status == 200
        receipt['expected_bytes'] = int(response.headers['Content-Length'])
        assert receipt['expected_bytes'] > 1024 ** 3, 'Unexpected ISO response length'
        print('Official ISO response: ' + str(receipt['expected_bytes']) + ' bytes', flush=True)
        while block := response.read(1024 ** 2):
            target.write(block)
            digest.update(block)
            receipt['bytes'] += len(block)
            if time.monotonic() - last_report > 25:
                save()
                print(f"ISO download {receipt['bytes'] / receipt['expected_bytes']:.1%}", flush=True)
                last_report = time.monotonic()
    assert receipt['bytes'] == receipt['expected_bytes'], 'Incomplete download'
    assert digest.hexdigest() == source['expected_sha256'], 'Published SHA256 mismatch'
    print('Transfer hash matched; verifying saved ISO', flush=True)
    actual = hashlib.sha256()
    with partial.open('rb') as stream:
        while block := stream.read(8 * 1024 ** 2):
            actual.update(block)
    assert actual.hexdigest() == source['expected_sha256']
    partial.rename(args.output)
    receipt.update(state='verified', sha256=actual.hexdigest(),
                   ended=datetime.datetime.now().astimezone().isoformat())
    save()
    print(json.dumps(receipt), flush=True)
except BaseException as error:
    receipt.update(state='failed; partial preserved', error=str(error))
    save()
    raise
