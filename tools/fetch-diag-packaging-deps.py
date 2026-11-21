"""Fetch the pinned pure-Python Authenticode parser into the local environment."""
import hashlib
import json
from pathlib import Path
import ssl
import urllib.request

import certifi

ROOT = Path(__file__).resolve().parent.parent
DIRECTORY = ROOT / 'environment/diag-packaging'
URL = 'https://files.pythonhosted.org/packages/c9/7f/09065fd9e27da0eda08b4d6897f1c13535066174cc023af248fc2a8d5e5a/asn1crypto-1.5.1-py2.py3-none-any.whl'
SHA256 = 'db4e40728b728508912cbb3d44f19ce188f218e9eba635821bb4b68564f8fd67'
DIRECTORY.mkdir(parents=True, exist_ok=True)
target = DIRECTORY / 'asn1crypto-1.5.1-py2.py3-none-any.whl'
if target.exists():
    data = target.read_bytes()
else:
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(URL, context=context, timeout=25) as response:
        data = response.read(200000)
if hashlib.sha256(data).hexdigest() != SHA256:
    raise RuntimeError('asn1crypto differs from the PyPI release digest')
target.write_bytes(data)
receipt = {'url': URL, 'sha256': SHA256, 'bytes': len(data), 'installerExecuted': False}
(DIRECTORY / 'manifest.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
print(json.dumps(receipt, indent=2))
