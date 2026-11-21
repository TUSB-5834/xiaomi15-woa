"""Fetch explicitly selected Linux reference files at the locked commit, outside Git."""
import argparse
import concurrent.futures
import hashlib
import json
import re
import urllib.request
from pathlib import Path, PurePosixPath

parser = argparse.ArgumentParser()
parser.add_argument('paths', nargs='+')
args = parser.parse_args()
workspace = Path(__file__).resolve().parent.parent
lock = json.loads((workspace / 'sources.lock.json').read_text(encoding='utf-8'))
reference, = [entry for entry in lock['references'] if entry['url'] == 'https://github.com/7Night-kqx/linux.git']
commit = reference['commit']
assert re.fullmatch('[0-9a-f]{40}', commit)
base = workspace / 'environment' / 'references' / ('linux-' + commit)
manifest_path = base / 'manifest.json'
manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
assert manifest['commit'] == commit
entries = {entry['path']: entry for entry in manifest['files']}


def fetch(path):
    relative = PurePosixPath(path)
    if relative.is_absolute() or '..' in relative.parts or '\\' in path or ':' in path:
        raise ValueError('Require a repository-relative Linux file path')
    target = base.joinpath(*relative.parts)
    previous = entries.get(path, {})
    if target.exists():
        data = target.read_bytes()
        assert hashlib.sha256(data).hexdigest() == previous['sha256'], 'Cached reference changed'
        return previous
    url = 'https://raw.githubusercontent.com/7Night-kqx/linux/' + commit + '/' + path
    request = urllib.request.Request(url, headers={'User-Agent': 'dada-woa-reference'})
    data = urllib.request.urlopen(request, timeout=25).read()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return dict(path=path, url=url, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


failures = []
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    pending = {pool.submit(fetch, path): path for path in dict.fromkeys(args.paths)}
    for future in concurrent.futures.as_completed(pending):
        path = pending[future]
        try:
            entry = future.result()
            entries[path] = entry
            print(json.dumps(entry))
        except Exception as error:
            failures.append(path)
            print(json.dumps(dict(path=path, error=str(error))))
manifest['files'] = list(entries.values())
manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
if failures:
    raise SystemExit('Reference fetch failed: ' + ', '.join(failures))
