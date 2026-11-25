"""Stage an ignored local Xiaomi 15 sensor deployment bundle (signed drivers + local stock ADSP & VFS seed)."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def stage_hexagonrpc_archive(archive_path: Path, ro_dir: Path):
    """Map a local hexagonrpc.tar.zst / .tar archive into the DSP virtual filesystem layout under ro_dir."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        subprocess.run(['tar', '-xf', str(archive_path), '-C', str(tmp_path)], check=True)
        roots = [p for p in tmp_path.iterdir() if p.is_dir()]
        src = roots[0] if len(roots) == 1 and (roots[0] / 'sensors').exists() else tmp_path

        mappings = [
            (src / 'sensors/config', ro_dir / 'odm/etc/sensors/config'),
            (src / 'sensors/config', ro_dir / 'vendor/etc/sensors/config'),
            (src / 'dsp', ro_dir / 'vendor/dsp'),
            (src / 'sensors/state', ro_dir / 'mnt/vendor/persist/sensors'),
            (src / 'socinfo', ro_dir / 'sys/devices/soc0'),
        ]
        for s, d in mappings:
            if s.is_dir():
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(s, d, dirs_exist_ok=True, symlinks=False)
        sns_conf = src / 'sensors/sns_reg.conf'
        if sns_conf.is_file():
            for rel in ('odm/etc/sensors/sns_reg_config', 'vendor/etc/sensors/sns_reg_config'):
                dst = ro_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(sns_conf, dst)

    panel_info = ro_dir / 'sys/class/mi_display/disp-DSI-0/panel_info'
    if not panel_info.exists():
        panel_info.parent.mkdir(parents=True, exist_ok=True)
        panel_info.write_bytes(b'panel_name=mdss_dsi_o3_42_0d_0a_dsc_cmd\n')

    for p in ro_dir.rglob('*'):
        p.chmod(0o755 if p.is_dir() else 0o644)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sensors-signed', type=Path, required=True)
    parser.add_argument('--touch-signed', type=Path, required=True)
    parser.add_argument('--adsp-dir', type=Path, help='Local stock sm8750 adsp* firmware directory')
    parser.add_argument('--hexagonrpc-tar', type=Path, help='Local per-device hexagonrpc.tar.zst archive')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    sensors_src = args.sensors_signed.resolve(strict=True)
    touch_src = args.touch_signed.resolve(strict=True)
    adsp_src = args.adsp_dir.resolve(strict=True) if args.adsp_dir else None
    hex_src = args.hexagonrpc_tar.resolve(strict=True) if args.hexagonrpc_tar else None

    out = args.output.resolve()
    out.relative_to(ROOT / 'artifacts')
    out.mkdir(parents=True, exist_ok=False)

    sensors_in = out / 'sensors'
    touch_in = out / 'touch'
    shutil.copytree(sensors_src, sensors_in)
    shutil.copytree(touch_src, touch_in)

    for ps1 in ('install-sensors.ps1', 'read-sensors.ps1', 'rollback-sensors.ps1'):
        shutil.copy2(ROOT / 'tools/windows11' / ps1, out / ps1)

    adsp_count = 0
    if adsp_src:
        esp_adsp = out / 'esp-adsp'
        esp_adsp.mkdir()
        for f in sorted(adsp_src.iterdir()):
            if f.is_file() and (f.name.startswith('adsp.') or f.name.startswith('adsp_dtb.')):
                shutil.copy2(f, esp_adsp / f.name)
                adsp_count += 1
        if not (esp_adsp / 'adsp.mdt').is_file() or not (esp_adsp / 'adsp_dtb.mdt').is_file():
            raise ValueError('Missing adsp.mdt or adsp_dtb.mdt in --adsp-dir')

    ro_files = 0
    if hex_src:
        ro_dir = sensors_in / 'ro'
        stage_hexagonrpc_archive(hex_src, ro_dir)
        ro_files = sum(1 for p in ro_dir.rglob('*') if p.is_file())

    summary = {
        'sensorsSigned': str(args.sensors_signed),
        'touchSigned': str(args.touch_signed),
        'adspFilesStaged': adsp_count,
        'roVfsFilesStaged': ro_files,
        'gitIgnoredOutput': True,
    }
    (out / 'staging-summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
