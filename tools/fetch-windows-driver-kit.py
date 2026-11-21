"""Fetch pinned SDK/WDK/LLVM ZIP members into the workspace; no installer runs."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import pathlib
import re
import ssl
import urllib.request
import zipfile
import zlib

import certifi

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = ROOT / "environment" / "windows-driver-kit"
CONTEXT = ssl.create_default_context(cafile=certifi.where())
CONTEXT.set_alpn_protocols(["http/1.1"])
AGENT = "dada-woa-portable-build"
PACKAGES = {
    "sdk": "https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.cpp/10.0.26100.9457/microsoft.windows.sdk.cpp.10.0.26100.9457.nupkg",
    "wdk": "https://api.nuget.org/v3-flatcontainer/microsoft.windows.wdk.arm64/10.0.26100.6584/microsoft.windows.wdk.arm64.10.0.26100.6584.nupkg",
    "sdk-arm64": "https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.cpp.arm64/10.0.26100.9457/microsoft.windows.sdk.cpp.arm64.10.0.26100.9457.nupkg",
    "vs-linker": "https://download.visualstudio.microsoft.com/download/pr/e98d75fa-91b1-47a1-9cb7-b6556de592c5/3f4c2578467784756f3706848d8ebec3f0b1f6705c062b2be769f4138534115f/payload.vsix",
    "sdk-tools": "https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.buildtools/10.0.26100.9457/microsoft.windows.sdk.buildtools.10.0.26100.9457.nupkg",
    "wdk-tools": "https://api.nuget.org/v3-flatcontainer/microsoft.windows.wdk.x64/10.0.26100.6584/microsoft.windows.wdk.x64.10.0.26100.6584.nupkg",
}


def request(url, headers=None):
    return urllib.request.urlopen(urllib.request.Request(url, headers={
        "User-Agent": AGENT, **(headers or {})}), context=CONTEXT, timeout=30)


def llvm_url():
    with request("https://api.github.com/repos/mstorsjo/llvm-mingw/releases/tags/20261117") as response:
        release = json.load(response)
    asset = next(a for a in release["assets"] if a["name"] ==
                 "llvm-mingw-20261117-ucrt-x86_64.zip")
    return asset["url"], asset.get("digest"), asset["browser_download_url"]


class RemoteZip(io.RawIOBase):
    """A seekable HTTPS range reader with immutable-object checks."""
    def __init__(self, url, binary=False):
        self.url = url
        self.position = 0
        self.headers = {"Accept": "application/octet-stream"} if binary else {}
        self.cache = []
        self.received = 0
        with request(url, {**self.headers, "Range": "bytes=-65536"}) as response:
            if response.status != 206:
                raise RuntimeError(f"Range response required; got {response.status}")
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
            if not match:
                raise RuntimeError("Missing range metadata")
            start, end, self.length = map(int, match.groups())
            self.etag = response.headers.get("ETag")
            self.url = response.geturl()
            data = response.read(end - start + 2)
            if len(data) != end - start + 1:
                raise RuntimeError("Truncated ZIP tail")
        self.cache.append((start, data))
        self.received += len(data)

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.position

    def seek(self, offset, whence=0):
        target = offset if whence == 0 else self.position + offset if whence == 1 else self.length + offset
        if target < 0 or target > self.length:
            raise ValueError("Seek outside archive")
        self.position = target
        return target

    def read(self, size=-1):
        if size < 0: size = self.length - self.position
        size = min(size, self.length - self.position)
        if not size: return b""
        start, stop = self.position, self.position + size
        for base, data in reversed(self.cache):
            if base <= start and stop <= base + len(data):
                self.position = stop
                return data[start - base:stop - base]
        end = stop - 1
        headers = {**self.headers, "Range": f"bytes={start}-{end}"}
        if self.etag: headers["If-Match"] = self.etag
        with request(self.url, headers) as response:
            if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{self.length}":
                raise RuntimeError("Server did not honor the exact range")
            if self.etag and response.headers.get("ETag") != self.etag:
                raise RuntimeError("Archive changed during extraction")
            data = response.read(size + 1)
        if len(data) != size:
            raise RuntimeError("Truncated ZIP range")
        # Cache small header/central-directory ranges; large member data is
        # consumed once by ZipExtFile and need not remain in this cache.
        if size <= 4 * 1024 * 1024:
            self.cache.append((start, data))
        self.received += size
        self.position = stop
        return data


def wanted(package, name):
    lower = name.lower()
    if package == "vs-linker":
        return lower == "contents/vc/tools/llvm/x64/bin/lld-link.exe"
    if package in ("sdk-tools", "wdk-tools"):
        if lower.rsplit("/", 1)[-1] == "inf2cat.exe": return True
        if package == "wdk-tools" and "c/bin/10.0.26100.0/x86/" in lower and lower.endswith((".dll", ".config", ".xml", ".manifest")):
            return True
        return "/x64/" in lower and lower.rsplit("/", 1)[-1] in {
            "signtool.exe", "makecat.exe", "asl.exe", "iasl.exe", "inf2cat.exe"
        }
    if package == "llvm":
        return lower.endswith(("/bin/clang.exe", "/bin/lld.exe")) or \
            ("/bin/" in lower and lower.endswith(".dll")) or \
            ("/lib/clang/" in lower and "/include/" in lower)
    if package == "sdk":
        return "/include/" in lower and any(f"/{folder}/" in lower for folder in ("shared", "ucrt", "um"))
    if package == "sdk-arm64":
        return lower.endswith(".lib") and "/arm64/" in lower and lower.rsplit("/", 1)[-1] in {
            "kernel32.lib", "setupapi.lib", "advapi32.lib", "crypt32.lib", "ucrt.lib", "libucrt.lib"
        }
    if "/include/" in lower and ("/km/" in lower or "/kmdf/1.33/" in lower):
        return True
    if lower.endswith(".lib") and "/arm64/" in lower:
        return lower.rsplit("/", 1)[-1] in {
            "ntoskrnl.lib", "hal.lib", "ntstrsafe.lib", "bufferoverflowfastfailk.lib",
            "bufferoverflowk.lib", "wdfdriverentry.lib", "wdfldr.lib",
        } and ("/wdf/" not in lower or "/1.33/" in lower)
    return False


def fetch_package(package, list_only=False):
    url = PACKAGES.get(package)
    digest = None
    display_url = url
    if package == "llvm": url, digest, display_url = llvm_url()
    if package == "vs-linker":
        digest = "sha256:3f4c2578467784756f3706848d8ebec3f0b1f6705c062b2be769f4138534115f"
    remote = RemoteZip(url, binary=package == "llvm")
    directory = ENV / package
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / "manifest.json"
    files = []
    with zipfile.ZipFile(remote) as archive:
        members = [i for i in archive.infolist() if not i.is_dir() and wanted(package, i.filename)]
        listing = [{"name": i.filename, "size": i.file_size,
                    "compressed": i.compress_size, "offset": i.header_offset,
                    "crc32": f"{i.CRC:08x}"} for i in members]
        (directory / "members.json").write_text(json.dumps(listing, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"package": package, "selected": len(members),
              "compressed": sum(i.compress_size for i in members),
              "archive_bytes": remote.length, "sample": [i.filename for i in members[:5]]}), flush=True)
        if list_only: return
        if not members: raise RuntimeError(f"No required members in {package}")
        # Coalesce nearby small members. Reading each local ZIP header with
        # a separate HTTPS request would add thousands of round trips.
        groups = []
        for member in sorted(members, key=lambda i: i.header_offset):
            if member.compress_size > 2 * 1024 * 1024: continue
            begin = member.header_offset
            end = min(remote.length, begin + 30 + len(member.filename.encode("utf-8")) +
                      len(member.extra) + member.compress_size + 128)
            if groups and begin <= groups[-1][1] + 4096 and end - groups[-1][0] <= 4 * 1024 * 1024:
                groups[-1] = (groups[-1][0], max(groups[-1][1], end))
            else: groups.append((begin, end))
        for index, (begin, end) in enumerate(groups):
            remote.seek(begin)
            remote.read(end - begin)
            if index % 8 == 0:
                print(json.dumps({"package": package, "range_group": index + 1,
                      "range_groups": len(groups), "received": remote.received}), flush=True)
        for index, member in enumerate(members):
            relative = member.filename
            if package == "llvm": relative = relative.split("/", 1)[1]
            destination = (directory / relative).resolve()
            if not destination.is_relative_to(directory.resolve()):
                raise RuntimeError("Archive member outside workspace dependency directory")
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise RuntimeError("Unexpected symbolic-link member")
            if destination.exists():
                data = destination.read_bytes()
                if len(data) != member.file_size or zlib.crc32(data) & 0xffffffff != member.CRC:
                    raise RuntimeError(f"Existing dependency differs: {relative}")
            else:
                data = archive.read(member)  # ZipExtFile verifies its CRC.
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
            files.append({"path": relative, "bytes": len(data),
                          "sha256": hashlib.sha256(data).hexdigest(),
                          "crc32": f"{member.CRC:08x}"})
            if index % 100 == 0 or member.file_size > 10 * 1024 * 1024:
                print(json.dumps({"package": package, "completed": index + 1,
                      "total": len(members), "received": remote.received}), flush=True)
    manifest = {"url": display_url, "archiveDigest": digest,
                "archiveBytes": remote.length, "etag": remote.etag,
                "downloadScope": "selected ZIP members; whole archive digest not checked",
                "files": files}
    report_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"package": package, "complete": True, "files": len(files)}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("packages", nargs="+", choices=[*PACKAGES, "llvm"])
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    # Each package has its own directory and report. Failures remain visible
    # while completed members are retained for an explicitly resumed run.
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(args.packages)) as pool:
        futures = {pool.submit(fetch_package, p, args.list): p for p in args.packages}
        failed = False
        for future in concurrent.futures.as_completed(futures):
            try: future.result()
            except Exception as error:
                failed = True
                print(json.dumps({"package": futures[future], "error": str(error)}), flush=True)
        if failed: raise SystemExit(1)


if __name__ == "__main__": main()
