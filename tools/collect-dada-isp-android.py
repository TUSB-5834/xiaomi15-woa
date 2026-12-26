"""Read-only extraction of Xiaomi 15 (dada) full Qualcomm hardware ISP & camera baseline via Android ADB.

Collects:
  1. Runtime hardware ISP telemetry (cmd-db, regulators/GDSCs, CAMCC/MCLK clocks,
     interconnects, V4L2/media topology, SMMU/IOMMU groups, interrupts, camera debugfs
     inventory, camera properties, dmesg probe logs, and `dumpsys media.camera`).
  2. ICP & camera subsystem firmware (CAMERA_ICP*, CAMERA_ICP_1*, evass*, etc.).
  3. Vendor/ODM camera configs (/vendor/etc/camera, /odm/etc/camera) and sensor/module/
     EEPROM/actuator/OIS/flash driver binaries (excluding huge Chromatix tuning blobs
     unless --include-tuning is set).

Supports both standard `adb` CLI and direct TCP ADB server protocol (e.g. WSL2 talking
to Windows ADB server on 127.0.0.1:5037). Never writes to any Android/device partition.
"""
import argparse
import base64
import datetime
import hashlib
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent

ARC_NAMES = ('cx.lvl', 'mx.lvl', 'mxc.lvl', 'mmcx.lvl')
LDO_NAMES = (
    'bobb2', 'ldob2', 'ldob10', 'ldob11', 'ldof1', 'ldog3', 'ldoi1', 'ldoi3',
    'ldom1', 'ldom2', 'ldom3', 'ldom4', 'ldom5', 'ldom6', 'ldom7',
)
BCM_NAMES = ('MM0', 'MM1', 'SH0', 'SH1', 'CN0', 'MC0', 'ACV')
CMD_NAMES = (*ARC_NAMES, 'xo.lvl', *LDO_NAMES, *BCM_NAMES)

SECTIONS = (
    'system',
    'cmd-db',
    'regulators',
    'clocks',
    'interconnect',
    'v4l2-media',
    'smmu',
    'interrupts',
    'camera-debugfs',
    'props',
    'dmesg',
    'dumpsys-camera',
    'firmware-inventory',
    'vendor-camera-inventory',
    'end',
)

TELEMETRY_SCRIPT = r'''
set -u
[ "$(id -u)" = 0 ] || { echo 'Android root is required to read debugfs/firmware' >&2; exit 2; }
[ "$(getprop ro.product.device)" = dada ] || { echo 'Expected Xiaomi 15 (dada)' >&2; exit 3; }

section() { printf '\n@@%s\n' "$1"; }

section system
printf 'device=%s\n' "$(getprop ro.product.device)"
printf 'model=%s\n' "$(getprop ro.product.model)"
printf 'fingerprint=%s\n' "$(getprop ro.build.fingerprint)"
printf 'kernel=%s\n' "$(uname -r)"
printf 'uptime='; cat /proc/uptime
if [ -r /sys/firmware/fdt ]; then
    printf 'fdt_sha256=%s\n' "$(sha256sum /sys/firmware/fdt 2>/dev/null | awk '{print $1}')"
fi

debug=/sys/kernel/debug
if [ ! -d "$debug/clk" ] && [ -d /d/clk ]; then debug=/d; fi
printf 'debugfs=%s\n' "$debug"

section cmd-db
if [ -r "$debug/cmd-db" ]; then
    awk '$2 ~ /^(@COMMAND_IDS@)$/ {print}' "$debug/cmd-db" || printf 'read_failed\n'
else
    printf 'source_unavailable\n'
fi

section regulators
if [ -r "$debug/regulator/regulator_summary" ]; then
    head -n 2 "$debug/regulator/regulator_summary"
    grep -iE 'cam_cc_|cam-sensor|csiphy|cci|icp|ife|tfe|ipe|ofe|cdm|cpas|jpeg|pm8010|pm_humu_bob2|pm_humu_l2|pm_humu_l10|pm_humu_l11|pm_v8f_l1|pm_v8g_l3|pm_v8i_l1|pm_v8i_l3|camera_wide_avdd|camera_tele_avdd|mmcx|mxc' \
        "$debug/regulator/regulator_summary" || true
else
    printf 'source_unavailable\n'
fi

section clocks
if [ -r "$debug/clk/clk_summary" ]; then
    head -n 3 "$debug/clk/clk_summary"
    grep -iE 'cam_cc|cam_bist|gcc_camera|gcc_camss|bi_tcxo' "$debug/clk/clk_summary" || true
else
    printf 'source_unavailable\n'
fi

section interconnect
if [ -r "$debug/interconnect/interconnect_summary" ]; then
    awk '
        $0 !~ /^[[:space:]]/ {
            node=$1;
            sel=(tolower(node) ~ /(cam|icp|ife|mnoc|mmnoc|llcc|ebi|gemnoc|cnoc)/);
            if (sel) print $0;
            next;
        }
        sel && tolower($0) ~ /(cam|icp|ife|cpas|jpeg|ipe|ofe|csiphy|cci|cdm)/ { print $0 }
    ' "$debug/interconnect/interconnect_summary" || printf 'read_failed\n'
else
    printf 'source_unavailable\n'
fi

section v4l2-media
for dev in /sys/class/video4linux/*; do
    [ -e "$dev" ] || continue
    name=$(cat "$dev/name" 2>/dev/null || echo unknown)
    printf 'v4l2 %s name=%s\n' "$(basename "$dev")" "$name"
done
for dev in /dev/media*; do
    [ -e "$dev" ] || continue
    printf 'media %s\n' "$dev"
done
for drv in /sys/bus/platform/devices/*; do
    base=$(basename "$drv")
    case "$base" in
        *cam*|*icp*|*csiphy*|*cci*|*ife*|*tfe*|*ipe*|*ofe*|*cdm*|*cpas*|*jpeg*|*ad2*|*ac0*|*ac1*|*ac2*|*ac4*|*ac7*|*ac8*|*ac9*|*aca*|*ada*|*adb*|*adc*|*ade*)
            bound=$(readlink -f "$drv/driver" 2>/dev/null || echo unbound)
            printf 'pdev %s driver=%s\n' "$base" "$bound"
            ;;
    esac
done

section smmu
for grp in /sys/kernel/iommu_groups/*; do
    [ -d "$grp/devices" ] || continue
    gid=$(basename "$grp")
    for d in "$grp/devices/"*; do
        [ -e "$d" ] || continue
        dn=$(basename "$d")
        case "$dn" in
            *cam*|*icp*|*ife*|*tfe*|*cdm*|*jpeg*|*ipe*|*ofe*|*cpas*|*smmu*)
                printf 'group=%s dev=%s\n' "$gid" "$dn"
                ;;
        esac
    done
done

section interrupts
if [ -r /proc/interrupts ]; then
    grep -iE 'cam|cci|csiphy|csid|ife|tfe|icp|ipe|ofe|cdm|cpas|jpeg|camnoc|camera' /proc/interrupts || printf 'no_cam_irq\n'
else
    printf 'source_unavailable\n'
fi

section camera-debugfs
found_dbg=0
for d in "$debug"/camera* "$debug"/cam_*; do
    [ -e "$d" ] || continue
    found_dbg=1
    find "$d" -maxdepth 3 2>/dev/null || true
done
[ "$found_dbg" -eq 1 ] || printf 'no_camera_debugfs\n'

section props
getprop | grep -iE 'cam|isp|icp|chi|qti\.cam|miui\.camera|xiaomi.*cam|persist\.vendor\.camera|vendor\.camera' || true

section dmesg
{ dmesg 2>/dev/null || printf 'source_unavailable\n'; } |
    grep -iE '^source_unavailable$|CAM_|cam_|qcom,cam|icp|csiphy|csid|ife|tfe|cpas|cci|cam-sensor|actuator|ois|eeprom|cam_smmu|CAMERA_ICP' |
    tail -n 400

section dumpsys-camera
dumpsys media.camera 2>/dev/null || printf 'source_unavailable\n'

section firmware-inventory
for root in /vendor/firmware_mnt/image /vendor/firmware /odm/firmware /firmware/image; do
    [ -d "$root" ] || continue
    find -L "$root" -maxdepth 2 -type f 2>/dev/null |
        grep -iE 'camera|icp|evass|cam_' |
        while IFS= read -r f; do
            sz=$(wc -c < "$f" 2>/dev/null || echo 0)
            printf '%s\t%s\n' "$sz" "$f"
        done
done | sort -u

section vendor-camera-inventory
for root in /vendor/etc/camera /odm/etc/camera /vendor/lib64/camera /odm/lib64/camera /mnt/vendor/persist/camera; do
    [ -d "$root" ] || continue
    find -L "$root" -maxdepth 4 -type f 2>/dev/null |
        while IFS= read -r f; do
            sz=$(wc -c < "$f" 2>/dev/null || echo 0)
            printf '%s\t%s\n' "$sz" "$f"
        done
done | sort -u

section end
printf 'dada_isp_read_complete\n'
'''
TELEMETRY_SCRIPT = TELEMETRY_SCRIPT.replace(
    '@COMMAND_IDS@', '|'.join(re.escape(name) for name in CMD_NAMES)
)


class AdbTcpClient:
    """Minimal standard ADB server smartsocket client (host:5037)."""

    def __init__(self, host='127.0.0.1', port=5037, serial=None, timeout=120):
        self.host = host
        self.port = port
        self.serial = serial
        self.timeout = timeout

    def _connect(self):
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.settimeout(self.timeout)
        return s

    @staticmethod
    def _send_req(sock, payload):
        raw = payload.encode('utf-8')
        header = f'{len(raw):04x}'.encode('ascii')
        sock.sendall(header + raw)
        status = AdbTcpClient._recv_exact(sock, 4)
        if status == b'OKAY':
            return
        if status == b'FAIL':
            ln = int(AdbTcpClient._recv_exact(sock, 4).decode('ascii'), 16)
            msg = AdbTcpClient._recv_exact(sock, ln).decode('utf-8', errors='replace')
            raise RuntimeError(f'ADB server FAIL for {payload!r}: {msg}')
        raise RuntimeError(f'Unexpected ADB status {status!r} for {payload!r}')

    @staticmethod
    def _recv_exact(sock, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError(f'Unexpected EOF from ADB server ({len(buf)}/{n} bytes)')
            buf.extend(chunk)
        return bytes(buf)

    @staticmethod
    def _recv_all(sock):
        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b''.join(chunks)

    def devices(self):
        with self._connect() as s:
            self._send_req(s, 'host:devices-l')
            ln = int(self._recv_exact(s, 4).decode('ascii'), 16)
            body = self._recv_exact(s, ln).decode('utf-8', errors='replace')
        result = []
        for line in body.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2:
                result.append({'serial': parts[0], 'state': parts[1], 'detail': ' '.join(parts[2:])})
        return result

    def resolve_serial(self):
        if self.serial:
            return self.serial
        devs = self.devices()
        online = [d for d in devs if d['state'] == 'device']
        if len(online) == 1:
            self.serial = online[0]['serial']
            return self.serial
        if not online:
            raise RuntimeError(f'No Android ADB device online (connected={devs})')
        raise RuntimeError(f'Multiple ADB devices online; specify --serial: {online}')

    def exec_out(self, command):
        serial = self.resolve_serial()
        with self._connect() as s:
            self._send_req(s, f'host:transport:{serial}')
            self._send_req(s, f'exec:{command}')
            return self._recv_all(s)


class AdbCliClient:
    """Standard `adb` CLI wrapper."""

    def __init__(self, adb_path='adb', serial=None, timeout=120):
        self.adb_path = adb_path
        self.serial = serial
        self.timeout = timeout

    def _base(self):
        return [self.adb_path] + (['-s', self.serial] if self.serial else [])

    def exec_out(self, command):
        res = subprocess.run(
            self._base() + ['exec-out', command],
            capture_output=True,
            timeout=self.timeout,
        )
        if res.returncode != 0:
            raise RuntimeError(
                f'adb exec-out failed ({res.returncode}): '
                f'{res.stderr.decode("utf-8", errors="replace")}'
            )
        return res.stdout


def parse_cmd_db(lines):
    result = {}
    for line in lines:
        match = re.fullmatch(r'(0x[0-9a-f]+):\s+(\S+)(?:\s+\[([0-9a-f ]*)\])?', line.strip(), re.I)
        if not match or match[2] not in CMD_NAMES:
            continue
        name = match[2]
        if name in result:
            raise ValueError(f'Duplicate cmd-db entry {name}')
        data = bytes.fromhex(match[3] or '')
        record = {'address': match[1], 'auxHex': data.hex()}
        if name in ARC_NAMES and 0 < len(data) <= 32 and len(data) % 2 == 0:
            levels = []
            for value, in struct.iter_unpack('<H', data):
                if levels and not value:
                    break
                levels.append(value)
            record['levels'] = levels
            candidates = [(v, i) for i, v in enumerate(levels) if v >= 384]
            if candidates:
                record['selectorForMinimum384'] = min(candidates)[1]
        elif name in BCM_NAMES and len(data) == 8:
            unit, width, vcd, reserved = struct.unpack('<IHBB', data)
            record.update(unit=max(unit, 1), width=max(width, 1), vcd=vcd, reserved=reserved)
        result[name] = record
    return result


def parse_inventory_lines(lines):
    items = []
    for line in lines:
        if '\t' not in line:
            continue
        size_s, path = line.split('\t', 1)
        try:
            size = int(size_s.strip())
        except ValueError:
            continue
        items.append({'path': path.strip(), 'bytes': size})
    return items


def parse_telemetry(raw_text):
    groups = {}
    section = None
    for line in raw_text.splitlines():
        if line.startswith('@@'):
            section = line[2:].strip()
            if section in groups:
                raise ValueError(f'Repeated section {section}')
            groups[section] = []
        elif section is not None:
            if line.strip():
                groups[section].append(line)
    if tuple(groups) != SECTIONS or groups.get('end') != ['dada_isp_read_complete']:
        raise ValueError(f'Incomplete Android ISP capture; sections={list(groups)}')

    sys_info = {}
    for line in groups['system']:
        if '=' in line:
            k, v = line.split('=', 1)
            sys_info[k.strip()] = v.strip()

    db = parse_cmd_db(groups['cmd-db'])
    fw_inv = parse_inventory_lines(groups['firmware-inventory'])
    vendor_inv = parse_inventory_lines(groups['vendor-camera-inventory'])

    # Extract concise sensor / camera hints from dmesg and vendor inventory
    sensor_so = [
        item['path'] for item in vendor_inv
        if re.search(r'/com\.qti\.(sensor|sensormodule|eeprom|actuator|ois|flash)\.[^/]+\.so$', item['path'])
    ]
    icp_fw = [
        item['path'] for item in fw_inv
        if re.search(r'camera_icp|evass', Path(item['path']).name, re.I)
    ]

    return {
        'system': sys_info,
        'commandDb': db,
        'missingCommandDbEntries': [n for n in CMD_NAMES if n not in db],
        'firmwareInventory': fw_inv,
        'icpFirmwarePaths': icp_fw,
        'vendorCameraInventoryCount': len(vendor_inv),
        'sensorDriverLibraries': sensor_so,
        'v4l2MediaCount': len(groups['v4l2-media']),
        'smmuDeviceCount': len(groups['smmu']),
        'interruptLineCount': len(groups['interrupts']),
        'dmesgLineCount': len(groups['dmesg']),
        'dumpsysLineCount': len(groups['dumpsys-camera']),
        'unavailableSources': [
            k for k, v in groups.items()
            if any(line.strip() in ('source_unavailable', 'read_failed') for line in v)
        ],
        'sections': groups,
    }


def select_files_to_pull(fw_inv, vendor_inv, include_sensor_bins=True, include_tuning=False, include_persist=False, include_ai_models=False):
    pulls = []
    for item in fw_inv:
        name_l = Path(item['path']).name.lower()
        if name_l.startswith(('camera_icp', 'evass')):
            pulls.append(('firmware', item['path']))

    config_exts = ('.xml', '.json', '.txt', '.cfg', '.conf', '.ini', '.prop', '.csv', '.yaml', '.yml')
    for item in vendor_inv:
        p = item['path']
        name = Path(p).name
        if p.startswith(('/vendor/etc/camera/', '/odm/etc/camera/')):
            if include_ai_models or (name.lower().endswith(config_exts) and item['bytes'] <= 2 * 1024 * 1024):
                pulls.append(('etc-camera', p))
        elif p.startswith('/mnt/vendor/persist/camera/'):
            if include_persist:
                pulls.append(('persist-camera', p))
        elif p.startswith(('/vendor/lib64/camera/', '/odm/lib64/camera/')):
            if name.startswith('com.qti.tuned.'):
                if include_tuning:
                    pulls.append(('tuning-bins', p))
            elif include_sensor_bins and (
                name.startswith((
                    'com.qti.sensor.',
                    'com.qti.sensormodule.',
                    'com.qti.eeprom.',
                    'com.qti.actuator.',
                    'com.qti.ois.',
                    'com.qti.flash.',
                ))
                or (name.lower().endswith(config_exts) and item['bytes'] <= 2 * 1024 * 1024)
            ):
                pulls.append(('sensor-modules', p))
    return pulls


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sh_single_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def run_root_script(client, script_text):
    b64 = base64.b64encode(script_text.encode('utf-8')).decode('ascii')
    cmd = f"su -c 'printf %s {b64} | base64 -d | sh'"
    return client.exec_out(cmd)


def pull_files_batch_root(client, android_paths):
    """Pull a batch of files in one root ADB stream using exact byte-length framing."""
    lines = ['set -e']
    for p in android_paths:
        q = sh_single_quote(p)
        lines.append(f'f={q}')
        lines.append('if [ -r "$f" ]; then')
        lines.append('  sz=$(wc -c < "$f" | tr -d " \\t\\r\\n")')
        lines.append('  printf "@@FILE %s %s\\n" "$sz" "$f"')
        lines.append('  cat "$f"')
        lines.append('else')
        lines.append('  printf "@@MISS 0 %s\\n" "$f"')
        lines.append('fi')
    lines.append('printf "@@BATCH_END 0 ok\\n"')
    raw = run_root_script(client, '\n'.join(lines) + '\n')

    pos = 0
    n = len(raw)
    results = {}
    saw_end = False
    while pos < n:
        nl = raw.find(b'\n', pos)
        if nl < 0:
            raise RuntimeError('Truncated frame header in batch pull')
        header = raw[pos:nl].decode('utf-8', errors='replace')
        pos = nl + 1
        parts = header.split(' ', 2)
        if len(parts) != 3:
            raise RuntimeError(f'Malformed batch frame header: {header!r}')
        tag, sz_s, path = parts
        if tag == '@@BATCH_END':
            saw_end = True
            break
        if tag == '@@MISS':
            results[path] = None
            continue
        if tag != '@@FILE':
            raise RuntimeError(f'Unexpected batch frame tag: {header!r}')
        sz = int(sz_s)
        if pos + sz > n:
            raise RuntimeError(f'Truncated payload for {path}: expected {sz}, got {n - pos}')
        results[path] = raw[pos:pos + sz]
        pos += sz
    if not saw_end:
        raise RuntimeError('Missing @@BATCH_END sentinel in batch pull')
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--adb', default=None, help='Path to adb executable (if omitted, uses --adb-server)')
    ap.add_argument('--adb-server', default='127.0.0.1:5037', help='ADB server host:port (default: 127.0.0.1:5037)')
    ap.add_argument('--serial', default=None, help='Target ADB serial (auto-selected if single online device)')
    ap.add_argument('--output', type=Path, required=True, help='New output directory under artifacts/ (kept private/ignored)')
    ap.add_argument('--allow-outside-artifacts', action='store_true', help='Allow writing outside xiaomi15-woa/artifacts/')
    ap.add_argument('--no-sensor-bins', action='store_true', help='Skip pulling sensor/module/eeprom/ois/actuator .so files')
    ap.add_argument('--include-tuning', action='store_true', help='Also pull large com.qti.tuned.* Chromatix libraries')
    ap.add_argument('--include-ai-models', action='store_true', help='Also pull large AI/DLC/model blobs under etc/camera')
    ap.add_argument('--include-persist', action='store_true', help='Also pull private /mnt/vendor/persist/camera/* calibration files')
    ap.add_argument('--metadata-only', action='store_true', help='Only collect runtime telemetry & inventories without pulling binaries')
    args = ap.parse_args()

    out = args.output.resolve()
    if not args.allow_outside_artifacts:
        out.relative_to((ROOT / 'artifacts').resolve())
    if out.exists():
        raise FileExistsError(out)

    if args.adb:
        client = AdbCliClient(adb_path=args.adb, serial=args.serial)
    else:
        host, port_s = args.adb_server.rsplit(':', 1)
        client = AdbTcpClient(host=host, port=int(port_s), serial=args.serial)

    raw_bytes = run_root_script(client, TELEMETRY_SCRIPT)
    raw_text = raw_bytes.decode('utf-8', errors='replace')
    parsed = parse_telemetry(raw_text)
    if parsed['system'].get('device') != 'dada':
        raise ValueError(f"Expected device 'dada', got {parsed['system'].get('device')!r}")

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        staging = Path(tmp) / 'capture'
        staging.mkdir()
        (staging / 'isp-runtime.txt').write_bytes(raw_bytes)

        # Save dumpsys and dmesg separately for easy reading
        for name, sec in (
            ('dumpsys-camera.txt', 'dumpsys-camera'),
            ('dmesg-camera.txt', 'dmesg'),
            ('v4l2-media.txt', 'v4l2-media'),
            ('regulators-camera.txt', 'regulators'),
            ('clocks-camera.txt', 'clocks'),
            ('interconnect-camera.txt', 'interconnect'),
            ('props-camera.txt', 'props'),
        ):
            (staging / name).write_text('\n'.join(parsed['sections'][sec]) + '\n', encoding='utf-8')

        extracted = []
        if not args.metadata_only:
            vendor_inv = parse_inventory_lines(parsed['sections']['vendor-camera-inventory'])
            pulls = select_files_to_pull(
                parsed['firmwareInventory'],
                vendor_inv,
                include_sensor_bins=not args.no_sensor_bins,
                include_tuning=args.include_tuning,
                include_persist=args.include_persist,
                include_ai_models=args.include_ai_models,
            )
            batch_size = 40
            for idx in range(0, len(pulls), batch_size):
                chunk = pulls[idx:idx + batch_size]
                batch_data = pull_files_batch_root(client, [p for _, p in chunk])
                for group, android_path in chunk:
                    data = batch_data.get(android_path)
                    if data is None:
                        continue
                    rel_clean = android_path.lstrip('/')
                    dst = staging / 'ro' / group / rel_clean
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(data)
                    extracted.append({
                        'group': group,
                        'androidPath': android_path,
                        'localPath': str(dst.relative_to(staging)),
                        'bytes': len(data),
                        'sha256': sha256_bytes(data),
                    })

        summary = {k: v for k, v in parsed.items() if k != 'sections'}
        summary.update({
            'extractedAt': datetime.datetime.now().astimezone().isoformat(),
            'runtimeCaptureSha256': sha256_bytes(raw_bytes),
            'devicePartitionsWritten': False,
            'privateDoNotCommit': True,
            'pulledFileCount': len(extracted),
            'pulledFiles': extracted,
        })
        (staging / 'manifest.private.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
        staging.rename(out)

    print(json.dumps({
        'output': str(out),
        'device': summary['system'].get('device'),
        'kernel': summary['system'].get('kernel'),
        'fdtSha256': summary['system'].get('fdt_sha256'),
        'cmdDbMatched': len(summary['commandDb']),
        'icpFirmwareFound': len(summary['icpFirmwarePaths']),
        'sensorDriverLibraries': len(summary['sensorDriverLibraries']),
        'pulledFileCount': summary['pulledFileCount'],
        'unavailableSources': summary['unavailableSources'],
    }, indent=2))


if __name__ == '__main__':
    main()
