"""Fetch a pinned portable Windows WIM tool from the author's HTTPS site."""
import hashlib
import json
from pathlib import Path
import ssl
import urllib.request
import zipfile

import certifi

ROOT = Path(__file__).resolve().parent.parent
DIRECTORY = ROOT / 'environment/wimlib-native-1.14.5'
URL = 'https://wimlib.net/downloads/wimlib-1.14.5-windows-x86_64-bin.zip'
# Pinned after retrieving the complete author's archive on 2026-11-21.
# This is a local content pin, not a claim of an upstream-published digest.
SHA256 = '2f446d6fa3866582175f1a22a7be198eeee0aec7aba5b4e04ad25c99eae2d265'
DIRECTORY.mkdir(parents=True, exist_ok=True)
archive_path = DIRECTORY / URL.rsplit('/', 1)[-1]
if not archive_path.exists():
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(URL, context=context, timeout=30) as response:
        data = response.read(2 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise RuntimeError('Author archive changed from the reviewed content pin')
    archive_path.write_bytes(data)
with archive_path.open('rb') as source:
    if hashlib.file_digest(source, 'sha256').hexdigest() != SHA256:
        raise RuntimeError('Stored portable WIM archive differs')
files = []
with zipfile.ZipFile(archive_path) as archive:
    if archive.testzip() is not None:
        raise RuntimeError('Archive CRC verification failed')
    for name in ('wimlib-imagex.exe', 'libwim-15.dll', 'COPYING.txt', 'README.WINDOWS.txt'):
        data = archive.read(name)
        target = DIRECTORY / name
        if target.exists() and target.read_bytes() != data:
            raise RuntimeError('Preserve an existing different WIM tool: ' + name)
        target.write_bytes(data)
        files.append({'path': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
receipt = {'version': '1.14.5', 'url': URL, 'archiveSha256': SHA256,
           'wholeArchiveContentPinVerified': True, 'upstreamDigestVerified': False,
           'archiveCrcVerified': True, 'files': files, 'installerExecuted': False}
(DIRECTORY / 'manifest.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
print(json.dumps(receipt, indent=2))
