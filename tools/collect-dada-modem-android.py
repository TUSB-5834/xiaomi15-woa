"""Read-only extraction of Xiaomi 15 (dada) MPSS firmware, PD-Mapper JSONs, RFS, and EFS snapshots via adb."""
import argparse
import datetime
import hashlib
import io
import json
from pathlib import Path
import socket
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent.parent


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


class AdbRunner:
    """Runs read-only adb commands via either an adb binary or a local ADB SmartSocket server (e.g. 127.0.0.1:5037)."""

    def __init__(self, adb_bin: str = 'adb', serial: str = '', server: str = ''):
        self.adb_bin = adb_bin
        self.serial = serial
        self.server_host = ''
        self.server_port = 5037
        if server:
            host, _, port = server.partition(':')
            self.server_host = host or '127.0.0.1'
            self.server_port = int(port) if port else 5037
            if not self.serial:
                self.serial = self._pick_server_device()

    @staticmethod
    def _send(sock: socket.socket, cmd: str) -> None:
        data = cmd.encode('utf-8')
        sock.sendall(f'{len(data):04x}'.encode('ascii') + data)

    @staticmethod
    def _recv_exact(sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError(f'Unexpected EOF after {len(buf)}/{n} bytes')
            buf.extend(chunk)
        return bytes(buf)

    @classmethod
    def _check_okay(cls, sock: socket.socket) -> None:
        status = cls._recv_exact(sock, 4)
        if status == b'OKAY':
            return
        if status == b'FAIL':
            ln = int(cls._recv_exact(sock, 4).decode('ascii'), 16)
            msg = cls._recv_exact(sock, ln).decode('utf-8', errors='replace')
            raise RuntimeError(f'ADB FAIL: {msg}')
        raise RuntimeError(f'Unexpected ADB status: {status!r}')

    def _pick_server_device(self) -> str:
        with socket.create_connection((self.server_host, self.server_port), timeout=10) as s:
            self._send(s, 'host:devices')
            self._check_okay(s)
            ln = int(self._recv_exact(s, 4).decode('ascii'), 16)
            payload = self._recv_exact(s, ln).decode('utf-8', errors='replace')
        devices = [line.strip().split('\t') for line in payload.splitlines() if '\t' in line]
        online = [ser for ser, st in devices if st == 'device']
        if not online:
            raise RuntimeError(f'No online ADB devices on {self.server_host}:{self.server_port}: {devices}')
        return online[0]

    def exec_bytes(self, shell_cmd: str, timeout: int = 300) -> bytes:
        if self.server_host:
            with socket.create_connection((self.server_host, self.server_port), timeout=timeout) as s:
                self._send(s, f'host:transport:{self.serial}')
                self._check_okay(s)
                self._send(s, f'exec:{shell_cmd}')
                self._check_okay(s)
                chunks = []
                while True:
                    chunk = s.recv(256 * 1024)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b''.join(chunks)
        cmd = [self.adb_bin]
        if self.serial:
            cmd += ['-s', self.serial]
        cmd += ['exec-out', shell_cmd]
        return subprocess.check_output(cmd, timeout=timeout)

    def exec_text(self, shell_cmd: str, timeout: int = 60) -> str:
        return self.exec_bytes(shell_cmd, timeout=timeout).decode('utf-8', errors='replace')


def extract_tar_stream(tar_bytes: bytes, dest_root: Path, out_root: Path, extracted: list) -> int:
    count = 0
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode='r:') as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            rel = Path(m.name.lstrip('./'))
            if '..' in rel.parts or rel.is_absolute():
                continue
            dst = dest_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(m)
            if src is None:
                continue
            data = src.read()
            dst.write_bytes(data)
            extracted.append({'path': str(dst.relative_to(out_root)), 'bytes': len(data), 'sha256': sha(dst)})
            count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', default='adb', help='Path to adb executable (ignored if --adb-server is set)')
    parser.add_argument('--adb-server', default='', help='Optional local ADB SmartSocket server host:port (e.g. 127.0.0.1:5037)')
    parser.add_argument('--serial', default='', help='Optional adb device serial (e.g. 9dea5b0e or wireless mDNS serial)')
    parser.add_argument('--output', type=Path, required=True, help='New output directory (kept private, outside git)')
    parser.add_argument('--include-efs', action='store_true', help='Also take read-only root snapshots of modemst1/modemst2/fsg/fsc')
    args = parser.parse_args()

    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    fw_dir = out / 'ro/firmware'
    pd_dir = out / 'ro/pd'
    rfs_dir = out / 'ro/rfs'
    efs_dir = out / 'ro/efs'
    for d in (fw_dir, pd_dir, rfs_dir, efs_dir):
        d.mkdir(parents=True, exist_ok=True)

    adb = AdbRunner(adb_bin=args.adb, serial=args.serial, server=args.adb_server)
    device = adb.exec_text('getprop ro.product.device').strip()
    baseband = adb.exec_text('getprop gsm.version.baseband').strip()
    uid = adb.exec_text('su -c id').strip()
    if device != 'dada' or 'uid=0(' not in uid:
        raise ValueError(f'Expected rooted Xiaomi 15 (dada), got device={device!r}, su={uid!r}')

    extracted = []

    # 1. Xiaomi 15 mounts modem firmware at /vendor/modem_firmware/image/ (sde43)
    m_list = adb.exec_text('su -c "ls /vendor/modem_firmware/image/"').split()
    m_wanted = [n for n in sorted(m_list) if n.startswith(('modem.', 'modem_dtb.')) or n.endswith('.jsn')]
    if not m_wanted:
        raise RuntimeError('No modem.* / modem_dtb.* found in /vendor/modem_firmware/image/')
    m_tar = adb.exec_bytes('su -c "tar -C /vendor/modem_firmware/image -cf - ' + ' '.join(m_wanted) + '"', timeout=600)
    with tarfile.open(fileobj=io.BytesIO(m_tar), mode='r:') as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            name = Path(m.name).name
            dst = (pd_dir / name) if name.endswith('.jsn') else (fw_dir / name)
            src = tf.extractfile(m)
            if src is not None:
                data = src.read()
                dst.write_bytes(data)
                extracted.append({'path': str(dst.relative_to(out)), 'bytes': len(data), 'sha256': sha(dst)})

    # 2. Extract IPA firmware (Phase 3) and remaining *.jsn from /vendor/firmware_mnt/image/ (sde42)
    f_list = adb.exec_text('su -c "ls /vendor/firmware_mnt/image/"').split()
    f_wanted = [n for n in sorted(f_list) if n.startswith(('ipa_fws.', 'fw_ipa_gsi')) or n.endswith('.jsn')]
    if f_wanted:
        f_tar = adb.exec_bytes('su -c "tar -C /vendor/firmware_mnt/image -cf - ' + ' '.join(f_wanted) + '"', timeout=300)
        with tarfile.open(fileobj=io.BytesIO(f_tar), mode='r:') as tf:
            for m in tf.getmembers():
                if not m.isfile():
                    continue
                name = Path(m.name).name
                dst = (pd_dir / name) if name.endswith('.jsn') else (fw_dir / name)
                src = tf.extractfile(m)
                if src is not None:
                    data = src.read()
                    dst.write_bytes(data)
                    extracted.append({'path': str(dst.relative_to(out)), 'bytes': len(data), 'sha256': sha(dst)})

    # 3. Extract read-only RFS / MBN carrier configs for TQFTP (/readonly/firmware -> /vendor/modem_firmware)
    rfs_pr_tar = adb.exec_bytes('su -c "tar -C /vendor/modem_firmware -cf - image/modem_pr image/modem_oem image/qdsp6m.qdb"', timeout=600)
    extract_tar_stream(rfs_pr_tar, rfs_dir / 'firmware', out, extracted)

    try:
        mbn_tar = adb.exec_bytes('su -c "tar -C /data/vendor/mbnconfig -cf - ."', timeout=600)
        if mbn_tar:
            extract_tar_stream(mbn_tar, rfs_dir / 'mbnconfig', out, extracted)
    except Exception as exc:
        print(f'Warning: optional /data/vendor/mbnconfig skipped: {exc}')

    try:
        sinfo = adb.exec_bytes('su -c "cat /mnt/vendor/persist/rfs/shared/server_info.txt"', timeout=30)
        if sinfo:
            dst = rfs_dir / 'server_info.txt'
            dst.write_bytes(sinfo)
            extracted.append({'path': str(dst.relative_to(out)), 'bytes': len(sinfo), 'sha256': sha(dst)})
    except Exception as exc:
        print(f'Warning: optional server_info.txt skipped: {exc}')

    # 4. Strictly read-only EFS partition snapshots (NEVER written on Android or Windows)
    efs_parts = []
    if args.include_efs:
        for part in ('modemst1', 'modemst2', 'fsg', 'fsc'):
            dev_node = adb.exec_text(f'su -c "readlink -f /dev/block/by-name/{part}"').strip()
            data = adb.exec_bytes(f'su -c "cat /dev/block/by-name/{part}"', timeout=180)
            if not data:
                raise RuntimeError(f'Empty read from /dev/block/by-name/{part}')
            dst = efs_dir / part
            dst.write_bytes(data)
            efs_parts.append({'partition': part, 'sourceDevice': dev_node, 'bytes': len(data), 'sha256': sha(dst)})

    manifest = {
        'extractedAt': datetime.datetime.now().astimezone().isoformat(),
        'device': device,
        'baseband': baseband,
        'privateDoNotCommit': True,
        'files': extracted,
        'efsSnapshots': efs_parts,
    }
    (out / 'manifest.private.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'device': device, 'baseband': baseband, 'fileCount': len(extracted), 'efsCount': len(efs_parts)}, indent=2))


if __name__ == '__main__':
    main()
