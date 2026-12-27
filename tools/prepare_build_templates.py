"""Materialize pinned Microsoft build templates in a dedicated build checkout."""
import hashlib
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

project = Path(__file__).resolve().parents[1]
lock = json.loads((project/'tools/dependencies.lock.json').read_text())
env_cache = os.environ.get('DADA_TEMPLATE_CACHE')
cache = Path(env_cache) if env_cache else (project/'environment/mu-build-templates')
cache.mkdir(parents=True, exist_ok=True)
target = Path(sys.argv[1])/'Mu_Basecore/BaseTools/Conf'
target.mkdir(parents=True, exist_ok=True)
for name, expected in lock['templates'].items():
    path = cache/name
    if not path.exists():
        url = f"https://raw.githubusercontent.com/microsoft/mu_basecore/{lock['muBasecoreTemplateCommit']}/BaseTools/Conf/{name}"
        path.write_bytes(urllib.request.urlopen(url, timeout=60).read())
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Template checksum mismatch: {name}')
    shutil.copyfile(path, target/name)
print('Verified Microsoft Mu Conf templates:', lock['muBasecoreTemplateCommit'])
