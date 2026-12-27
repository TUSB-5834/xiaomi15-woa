"""Offline host tests for collect-dada-isp-android.py using a mock ADB TCP server."""
import base64
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parent.parent
COLLECTOR = ROOT / 'tools/collect-dada-isp-android.py'

SAMPLE_TELEMETRY = """
@@system
device=dada
model=24129PN74C
fingerprint=Xiaomi/dada/dada:15/AQ3A.240812.002/OS2.0:user/release-keys
kernel=6.6.30-android15
uptime=123.45 678.90
fdt_sha256=4e403756427f22c5bdb4defece86bb517e3733fc256de941e9b7a8afd83a7f15
debugfs=/sys/kernel/debug

@@cmd-db
0x00030000: cx.lvl [00 00 40 00 80 01 c0 01]
0x00030010: mx.lvl [00 00 80 01]
0x00030020: mxc.lvl [00 00 80 01]
0x00030030: mmcx.lvl [00 00 80 01]
0x00040010: bobb2 []
0x00050000: MM0 [a0 86 01 00 20 00 01 00]

@@regulators
regulator use open bypass voltage current min max
cam_cc_titan_top_gdsc 1 1 0 0mV 0mA 0mV 0mV

@@clocks
clock enable_cnt prepare_cnt rate
cam_cc_icp_clk 1 1 600000000

@@interconnect
qnm_camnoc_hf 1000 2000
  ac13000.qcom,cam-cpas 0 1000 2000

@@v4l2-media
v4l2 video0 name=cam-req-mgr
media /dev/media0
pdev ac06000.qcom,icp0 driver=/sys/bus/platform/drivers/cam-icp

@@smmu
group=12 dev=soc:qcom,cam_smmu:msm_cam_smmu_icp

@@interrupts
255: 10 0 GICv3 495 Edge icp

@@camera-debugfs
/sys/kernel/debug/camera_icp

@@props
[vendor.camera.aux.packagelist]: [com.android.camera]

@@dmesg
[    1.234] CAM_INFO: CAM-ICP: cam_icp_mgr_hw_open: ICP0 firmware CAMERA_ICP loaded

@@dumpsys-camera
Number of camera devices: 4

@@firmware-inventory
16\t/vendor/firmware_mnt/image/CAMERA_ICP.elf
16\t/vendor/firmware_mnt/image/CAMERA_ICP_1.elf

@@vendor-camera-inventory
12\t/vendor/etc/camera/camxoverridesettings.txt
10\t/vendor/lib64/camera/com.qti.sensor.ovx9000.so
999\t/vendor/lib64/camera/com.qti.tuned.ovx9000.so
8\t/mnt/vendor/persist/camera/cal.bin

@@end
dada_isp_read_complete
"""

MOCK_FILES = {
    '/vendor/firmware_mnt/image/CAMERA_ICP.elf': b'ELF_ICP0_PAYLOAD',
    '/vendor/firmware_mnt/image/CAMERA_ICP_1.elf': b'ELF_ICP1_PAYLOAD',
    '/vendor/etc/camera/camxoverridesettings.txt': b'logInfo=0x0\n',
    '/vendor/lib64/camera/com.qti.sensor.ovx9000.so': b'SENSOR_ELF',
    '/vendor/lib64/camera/com.qti.tuned.ovx9000.so': b'X' * 999,
    '/mnt/vendor/persist/camera/cal.bin': b'CAL_DATA',
}


def recv_exact(conn, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            return b''
        buf.extend(chunk)
    return bytes(buf)


def handle_client(conn):
    with conn:
        while True:
            hdr = recv_exact(conn, 4)
            if not hdr:
                return
            ln = int(hdr.decode('ascii'), 16)
            req = recv_exact(conn, ln).decode('utf-8')
            if req == 'host:devices-l':
                body = b'9dea5b0e device product:dada model:24129PN74C device:dada\n'
                conn.sendall(b'OKAY' + f'{len(body):04x}'.encode('ascii') + body)
                return
            if req.startswith('host:transport:'):
                conn.sendall(b'OKAY')
                continue
            if req.startswith('exec:'):
                cmd = req[5:]
                conn.sendall(b'OKAY')
                b64_token = cmd.split('printf %s ', 1)[1].split(' ', 1)[0]
                script = base64.b64decode(b64_token).decode('utf-8')
                if 'dada_isp_read_complete' in script:
                    conn.sendall(SAMPLE_TELEMETRY.encode('utf-8'))
                elif '@@BATCH_END' in script:
                    out_buf = bytearray()
                    for line in script.splitlines():
                        if line.startswith("f='") and line.endswith("'"):
                            path = line[3:-1]
                            data = MOCK_FILES[path]
                            out_buf.extend(f'@@FILE {len(data)} {path}\n'.encode('utf-8'))
                            out_buf.extend(data)
                    out_buf.extend(b'@@BATCH_END 0 ok\n')
                    conn.sendall(bytes(out_buf))
                else:
                    raise AssertionError(f'Unexpected script: {script[:80]}')
                return
            conn.sendall(b'FAIL0007unknown')
            return


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', 0))
    port = srv.getsockname()[1]
    srv.listen(8)
    stop = threading.Event()

    def serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=handle_client, args=(conn,), daemon=True).start()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'isp-baseline-test'
            res = subprocess.run(
                [
                    sys.executable,
                    str(COLLECTOR),
                    '--adb-server', f'127.0.0.1:{port}',
                    '--allow-outside-artifacts',
                    '--output', str(out),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            summary = json.loads(res.stdout)
            assert summary['device'] == 'dada'
            assert summary['icpFirmwareFound'] == 2
            assert summary['sensorDriverLibraries'] == 1
            # Default pulls: 2 ICP fw + 1 etc-camera + 1 sensor .so = 4 (excludes tuned & persist)
            assert summary['pulledFileCount'] == 4, summary
            manifest = json.loads((out / 'manifest.private.json').read_text(encoding='utf-8'))
            assert manifest['commandDb']['cx.lvl']['selectorForMinimum384'] == 2
            assert manifest['commandDb']['MM0']['unit'] == 100000
            assert manifest['commandDb']['MM0']['width'] == 32
            assert manifest['devicePartitionsWritten'] is False
            for entry in manifest['pulledFiles']:
                p = out / entry['localPath']
                assert p.is_file()
                assert hashlib.sha256(p.read_bytes()).hexdigest() == entry['sha256']
            # Ensure tuning & persist were excluded by default
            pulled_paths = {e['androidPath'] for e in manifest['pulledFiles']}
            assert '/vendor/lib64/camera/com.qti.tuned.ovx9000.so' not in pulled_paths
            assert '/mnt/vendor/persist/camera/cal.bin' not in pulled_paths
        print('PASS: collect-dada-isp-android mock ADB TCP test verified')
    finally:
        stop.set()
        srv.close()
        t.join(timeout=2)


if __name__ == '__main__':
    main()
