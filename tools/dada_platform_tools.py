"""Select only the checked workspace platform tools; never fall back to PATH."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIRECTORY = ROOT / 'environment/platform-tools-36.0.2'
ARCHIVE_SHA256 = 'b024d4f319d6ad3004de1ba7b96a5c7c5f3512e8b14126308d598b4ab93dcead'


def platform_tool(name):
    if name not in ('adb', 'fastboot'):
        raise ValueError('Only ADB and fastboot are supported')
    receipt = json.loads((DIRECTORY / 'adb-local-provenance.json').read_text(encoding='utf-8'))
    if receipt['archiveSha256'] != ARCHIVE_SHA256 or receipt['sharedAdbModified']:
        raise RuntimeError('Workspace platform-tools provenance differs')
    expected = {name + '.exe', 'AdbWinApi.dll', 'AdbWinUsbApi.dll'}
    files = {item['path']: item for item in receipt['files']}
    for relative in expected:
        path = DIRECTORY / relative
        with path.open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != files[relative]['sha256']:
                raise RuntimeError('Workspace platform tool differs: ' + relative)
    return str(DIRECTORY / (name + '.exe'))
