"""Extract ADB from the already pinned Google archive; no shared tools change."""
import hashlib
import json
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIRECTORY = ROOT / 'environment/platform-tools-36.0.2'
ARCHIVE = DIRECTORY / 'platform-tools_r36.0.2-win.zip'
EXPECTED = 'b024d4f319d6ad3004de1ba7b96a5c7c5f3512e8b14126308d598b4ab93dcead'
with ARCHIVE.open('rb') as source:
    if hashlib.file_digest(source, 'sha256').hexdigest() != EXPECTED:
        raise RuntimeError('Pinned Google platform-tools archive differs')
files = []
with zipfile.ZipFile(ARCHIVE) as archive:
    for name in ('adb.exe', 'fastboot.exe', 'AdbWinApi.dll', 'AdbWinUsbApi.dll'):
        member = archive.getinfo('platform-tools/' + name)
        data = archive.read(member)
        target = DIRECTORY / name
        if target.exists() and target.read_bytes() != data:
            raise RuntimeError('Preserve an existing different platform tool: ' + name)
        target.write_bytes(data)
        files.append({'path': name, 'bytes': len(data),
                      'sha256': hashlib.sha256(data).hexdigest(), 'crc32': f'{member.CRC:08x}'})
report = {'schemaVersion': 1, 'source': 'https://dl.google.com/android/repository/platform-tools_r36.0.2-win.zip',
          'archiveSha256': EXPECTED, 'files': files,
          'sharedAdbModified': False}
(DIRECTORY / 'adb-local-provenance.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
print(json.dumps(report, indent=2))
