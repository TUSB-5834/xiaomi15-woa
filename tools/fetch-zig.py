"""Fetch a pinned portable Zig compiler from its official HTTPS distribution."""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import ssl
import time
import urllib.request
import zipfile

import certifi

ROOT = pathlib.Path(__file__).resolve().parent.parent
VERSION = "0.17.1"
NAME = f"zig-x86_64-windows-{VERSION}"
URL = f"https://ziglang.org/download/{VERSION}/{NAME}.zip"
SIZE = 100343666
SHA256 = "b03f477a1943673e02aca0f570e8030dffd536ce1f45cbc4d3326ec31159562e"
DIRECTORY = ROOT / "environment" / "windows-driver-kit" / "zig"
ARCHIVE = DIRECTORY / f"{NAME}.zip"
PARTIAL = ARCHIVE.with_suffix(".zip.partial")
CONTEXT = ssl.create_default_context(cafile=certifi.where())
CONTEXT.set_alpn_protocols(["http/1.1"])


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main(mirror_url=None):
    download_url = URL
    if mirror_url:
        with urllib.request.urlopen('https://ziglang.org/download/community-mirrors.txt',
                                    context=CONTEXT, timeout=20) as response:
            catalog = response.read().decode('utf-8').splitlines()
        allowed = {base.strip().rstrip('/') + '/' + NAME + '.zip' for base in catalog
                   if base.strip().startswith('https://')}
        if mirror_url not in allowed:
            raise RuntimeError('Compiler mirror is not in the official HTTPS community catalog')
        download_url = mirror_url
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    if not ARCHIVE.exists():
        for attempt in range(3):
            start = PARTIAL.stat().st_size if PARTIAL.exists() else 0
            if start == SIZE:
                break
            if start > SIZE:
                raise RuntimeError("Partial compiler archive exceeds the pinned size")
            headers = {"User-Agent": "dada-woa-portable-build"}
            if start:
                headers["Range"] = f"bytes={start}-"
            try:
                request = urllib.request.Request(download_url, headers=headers)
                with urllib.request.urlopen(request, context=CONTEXT, timeout=30) as response:
                    if start and response.status == 200:
                        # Some listed mirrors do not implement ranges. The
                        # incomplete archive is disposable; restart its stream
                        # and still require the official whole-file SHA256.
                        start = 0
                    elif start:
                        expected = f"bytes {start}-{SIZE - 1}/{SIZE}"
                        if response.status != 206 or response.headers.get("Content-Range") != expected:
                            raise RuntimeError("Compiler server did not honor the exact resume range")
                    elif response.status != 200:
                        raise RuntimeError(f"Unexpected compiler HTTP status: {response.status}")
                    received = start
                    next_report = received + 8 * 1024 * 1024
                    with PARTIAL.open("ab" if start else "wb") as output:
                        while chunk := response.read(1024 * 1024):
                            received += len(chunk)
                            if received > SIZE:
                                raise RuntimeError("Compiler archive exceeds the pinned size")
                            output.write(chunk)
                            if received >= next_report:
                                print(json.dumps({"compiler": "zig", "received": received,
                                                  "size": SIZE}), flush=True)
                                next_report = received + 8 * 1024 * 1024
                if received != SIZE:
                    raise RuntimeError("Truncated compiler archive")
                break
            except (OSError, RuntimeError) as error:
                if attempt == 2:
                    raise
                print(json.dumps({"retry": attempt + 1, "error": str(error)}), flush=True)
                time.sleep(1)
        if PARTIAL.stat().st_size != SIZE or digest(PARTIAL) != SHA256:
            raise RuntimeError("Compiler archive SHA256 or size does not match the pinned release")
        PARTIAL.rename(ARCHIVE)
    if ARCHIVE.stat().st_size != SIZE or digest(ARCHIVE) != SHA256:
        raise RuntimeError("Saved compiler archive failed verification")
    destination = DIRECTORY.resolve()
    with zipfile.ZipFile(ARCHIVE) as archive:
        for member in archive.infolist():
            parts = pathlib.PurePosixPath(member.filename).parts
            if not parts or parts[0] != NAME or ".." in parts or "\\" in member.filename:
                raise RuntimeError(f"Unsafe compiler archive member: {member.filename}")
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination):
                raise RuntimeError("Compiler archive member escapes its directory")
        archive.extractall(destination)
    executable = DIRECTORY / NAME / "zig.exe"
    manifest = {"schemaVersion": 1, "version": VERSION, "url": URL, "downloadUrl": download_url,
                "archiveSize": SIZE, "archiveSha256": SHA256,
                "wholeArchiveVerified": True, "installerExecuted": False,
                "executable": str(executable.relative_to(ROOT)),
                "executableSha256": digest(executable)}
    (DIRECTORY / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"compiler": "zig", "complete": True, **manifest}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--mirror-url', default=None)
    main(parser.parse_args().mirror_url)
