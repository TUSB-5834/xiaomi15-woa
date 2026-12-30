#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unified local test-signer and catalog generator for Xiaomi 15 (dada) ARM64 drivers.

Replaces the 19 per-driver sign-dada-*.py scripts with a single table-driven tool:
  python3 tools/sign-driver.py sensors --build artifacts/sensors-build --output artifacts/sensors-signed
  python3 tools/sign-driver.py nfc     --build artifacts/nfc-build     --output artifacts/nfc-signed
  python3 tools/sign-driver.py dada_cdsp --package-dir artifacts/cdsp-pkg --output artifacts/cdsp-signed
  python3 tools/sign-driver.py --list
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(__file__).resolve().parent.parent

# Per-driver signing specification:
#   subpackages: list of (subdir_name, inf_name, cat_name, [pe_files_in_package], optional_extra_dir)
#   top_pe: optional list of extra PE executables copied/signed directly into output root
#   hardware_id: optional expected manifest['hardwareId'] (or list in manifest['hardwareIds'])
DRIVERS: dict[str, dict] = {
    'audio': {
        'hardware_id': 'ROOT\\DADAAUDIO',
        'subpackages': [('package', 'dada_audio.inf', 'dada_audio.cat', ['dada_audio.sys'], None)],
    },
    'battery': {
        'hardware_id': 'ROOT\\DADABATTERY',
        'subpackages': [('package', 'dada_battery.inf', 'dada_battery.cat', ['dada_battery.sys'], None)],
    },
    'bluetooth': {
        'hardware_id': 'ROOT\\DADABLUETOOTH',
        'subpackages': [('package', 'dada_bluetooth.inf', 'dada_bluetooth.cat', ['dada_bluetooth.sys'], None)],
    },
    'cpupwr': {
        'subpackages': [('package', 'dada_cpupwr.inf', 'dada_cpupwr.cat', ['dada_cpupwr.sys'], None)],
    },
    'fp': {
        'hardware_id': 'ROOT\\DADAFP',
        'subpackages': [(
            'package',
            'dada_fp.inf',
            'dada_fp.cat',
            [
                'dada_fp.sys',
                'dada_fp_cli.exe',
                'dada_fp_overlay.exe',
                'dada_fp_sensor.dll',
                'dada_fp_engine.dll',
                'dada_fp_storage.dll',
            ],
            None,
        )],
    },
    'haptics': {
        'hardware_id': 'ROOT\\DADAHAPTICS',
        'subpackages': [('package', 'dada_haptics.inf', 'dada_haptics.cat', ['dada_haptics.sys'], None)],
    },
    'ir': {
        'hardware_id': 'ROOT\\DADAIR',
        'subpackages': [('package', 'dada_ir.inf', 'dada_ir.cat', ['dada_ir.sys'], None)],
    },
    'isp': {
        'hardware_id': 'ROOT\\DADAISP',
        'subpackages': [
            ('package', 'dada_isp.inf', 'dada_isp.cat', ['dada_isp.sys', 'dada_isp_collector.exe'], None),
            ('package', 'dada_cam_avstream.inf', 'dada_cam_avstream.cat', ['dada_cam_avstream.sys'], None),
        ],
        'copy_to_top': ['dada_isp_collector.exe'],
    },
    'keys': {
        'hardware_id': 'ROOT\\DADAKEYS',
        'subpackages': [('package', 'dada_keys.inf', 'dada_keys.cat', ['dada_keys.sys'], None)],
    },
    'modem': {
        'hardware_id': 'ROOT\\DADAMODEM',
        'subpackages': [('package', 'dada_modem.inf', 'dada_modem.cat', ['dada_modem.sys', 'dada_modem_service.exe'], None)],
        'top_pe': ['dada_modem_collector.exe'],
    },
    'nfc': {
        'hardware_ids': ['ROOT\\DADANFCHW', 'ROOT\\DADANFC'],
        'subpackages': [
            ('package-hw', 'dada_nfc_hw.inf', 'dada_nfc_hw.cat', ['dada_nfc_hw.sys'], None),
            ('package', 'dada_nfc.inf', 'dada_nfc.cat', ['dada_nfc.dll'], None),
        ],
    },
    'power': {
        'hardware_id': 'ROOT\\DADAPOWER',
        'subpackages': [('package', 'dada_power.inf', 'dada_power.cat', ['dada_power.sys'], None)],
        'top_pe': ['dada_power_cli.exe'],
    },
    'sensors': {
        'hardware_id': 'ROOT\\DADASENSORS',
        'subpackages': [('package', 'dada_sensors.inf', 'dada_sensors.cat', ['dada_sensors.sys', 'dada_sensors_service.exe'], None)],
        'top_pe': ['dada_sensors_collector.exe'],
    },
    'smmu': {
        'hardware_id': 'ROOT\\DADASMMU',
        'subpackages': [('package', 'dada_smmu.inf', 'dada_smmu.cat', ['dada_smmu.sys'], None)],
    },
    'touch': {
        'hardware_id': 'ACPI\\DAD3910',
        'subpackages': [('package', 'dada_touch.inf', 'dada_touch.cat', ['dada_touch.sys'], None)],
    },
    'wlan': {
        'hardware_id': 'ACPI\\DADW7861',
        'subpackages': [('package', 'dada_wlan.inf', 'dada_wlan.cat', ['dada_wlan.sys'], None)],
    },
    'wwan': {
        'hardware_id': 'ROOT\\DADAWWAN',
        'subpackages': [('package', 'dada_wwan.inf', 'dada_wwan.cat', ['dada_wwan.sys'], None)],
    },
    'dada_cdsp': {
        'package_mode': True,
        'subpackages': [('package', 'dada_cdsp.inf', 'dada_cdsp.cat', ['dada_cdsp.sys'], 'CDSP')],
    },
    'dada_npu_mcdm': {
        'package_mode': True,
        'subpackages': [('package', 'dada_npu_mcdm.inf', 'dada_npu_mcdm.cat', ['dada_npu_mcdm.sys'], None)],
    },
}


def sha256_file(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def resolve_env(rel: str, env_root: Path | None = None) -> Path:
    candidates: list[Path] = []
    if env_root:
        candidates.append(env_root / rel)
    env_var = os.environ.get('DADA_ENV_ROOT')
    if env_var:
        candidates.append(Path(env_var) / rel)
    candidates.extend([
        ROOT / 'environment' / rel,
        ROOT.parent / 'xiaomi15-woa/environment' / rel,
        ROOT.parent.parent / 'xiaomi15-woa/environment' / rel,
    ])
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[0]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def der(tag: int, data: bytes) -> bytes:
    length = len(data)
    if length < 128:
        prefix = bytes([length])
    else:
        encoded = length.to_bytes((length.bit_length() + 7) // 8, 'big')
        prefix = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + prefix + data


def local_certificate(env_root: Path | None = None):
    directory = resolve_env('diag-signing', env_root)
    directory.mkdir(parents=True, exist_ok=True)
    pfx, cer = directory / 'dada-test.pfx', directory / 'dada-test.cer'
    if pfx.exists() != cer.exists():
        raise RuntimeError(f'Incomplete existing certificate pair in {directory}')
    if not pfx.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        now = datetime.datetime.now(datetime.timezone.utc)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Dada WoA local diagnostic test')])
        certificate = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=730))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True, content_commitment=False, key_encipherment=False,
                    data_encipherment=False, key_agreement=False, key_cert_sign=False,
                    crl_sign=False, encipher_only=False, decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256())
        )
        pfx.write_bytes(pkcs12.serialize_key_and_certificates(
            b'dada-test', key, certificate, None, serialization.NoEncryption(),
        ))
        cer.write_bytes(certificate.public_bytes(serialization.Encoding.DER))
    key, certificate, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    public = x509.load_der_x509_certificate(cer.read_bytes())
    if certificate.fingerprint(hashes.SHA256()) != public.fingerprint(hashes.SHA256()):
        raise RuntimeError('Existing PFX/CER identity differs')
    certificate.public_key().verify(
        certificate.signature, certificate.tbs_certificate_bytes,
        padding.PKCS1v15(), certificate.signature_hash_algorithm,
    )
    if key.public_key().public_numbers() != certificate.public_key().public_numbers():
        raise RuntimeError('Certificate private key differs')
    now = datetime.datetime.now(datetime.timezone.utc)
    valid_before = getattr(certificate, 'not_valid_before_utc', None) or certificate.not_valid_before.replace(tzinfo=datetime.timezone.utc)
    valid_after = getattr(certificate, 'not_valid_after_utc', None) or certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    if not valid_before <= now <= valid_after:
        raise RuntimeError('Existing test certificate has expired')
    if ExtendedKeyUsageOID.CODE_SIGNING not in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value:
        raise RuntimeError('Certificate is not for code signing')
    return pfx, cer, certificate


def build_and_sign_catalog(
    cat_out: Path,
    inf_path: Path,
    pe_paths: list[Path],
    pe_digests: dict[str, dict[str, bytes]],
    extra_flat_files: list[tuple[str, Path]],
    temp_dir: Path,
    ossl: Path,
    public: Path,
    private: Path,
    certificate,
    verifier,
    run_fn,
):
    from asn1crypto import algos, core

    def oid_der(value: str) -> bytes:
        return core.ObjectIdentifier(value).dump()

    def attr(value: str, data: bytes) -> bytes:
        return der(0x30, oid_der(value) + der(0x31, data))

    def name_value(name: str, value: str) -> bytes:
        data = (
            core.BMPString(name).dump()
            + core.Integer(0x10010001).dump()
            + core.OctetString((value + '\0').encode('utf-16le')).dump()
        )
        return attr('1.3.6.1.4.1.311.12.2.1', der(0x30, data))

    def member(name: str, digest: bytes, indirect_data: bytes, pe_image: bool) -> bytes:
        values = [
            name_value('File', name),
            name_value('OSAttr', '2:10.0'),
            attr('1.3.6.1.4.1.311.12.2.3', bytes([0x80 if pe_image else 0x82, 0])),
            attr('1.3.6.1.4.1.311.2.1.4', indirect_data),
        ]
        return der(0x30, core.OctetString(digest).dump() + der(0x31, b''.join(sorted(values))))

    flat_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.25') + bytes.fromhex('a2028000'))
    pe_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.15') + der(0x30, bytes.fromhex('03020000a004a2028000')))

    def sip_indirect(data: bytes, algorithm: str, digest: bytes) -> bytes:
        return der(0x30, data + algos.DigestInfo({
            'digest_algorithm': {'algorithm': algorithm, 'parameters': core.Null()},
            'digest': digest,
        }).dump())

    inf_bytes = inf_path.read_bytes()
    members = []
    expected_subjects = []
    for algorithm in ('sha1', 'sha256'):
        inf_h = hashlib.new(algorithm, inf_bytes).digest()
        members.append((inf_h, member(inf_path.name, inf_h, sip_indirect(flat_data, algorithm, inf_h), False)))
        expected_subjects.append(inf_h)
        for pe_path in pe_paths:
            pe_h = pe_digests[pe_path.name][algorithm]
            members.append((pe_h, member(pe_path.name, pe_h, sip_indirect(pe_data, algorithm, pe_h), True)))
            expected_subjects.append(pe_h)
        for rel_name, path in extra_flat_files:
            flat_h = hashlib.new(algorithm, path.read_bytes()).digest()
            members.append((flat_h, member(rel_name, flat_h, sip_indirect(flat_data, algorithm, flat_h), False)))
            expected_subjects.append(flat_h)

    members.sort()
    ctl = der(
        0x30,
        der(0x30, oid_der('1.3.6.1.4.1.311.12.1.1'))
        + core.OctetString(uuid.uuid4().bytes_le).dump()
        + core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump()
        + der(0x30, oid_der('1.3.6.1.4.1.311.12.1.3') + core.Null().dump())
        + der(0x30, b''.join(enc for _, enc in members)),
    )
    unsigned = temp_dir / f'{cat_out.name}.unsigned'
    encapsulated = der(0x30, oid_der('1.3.6.1.4.1.311.10.1') + der(0xa0, ctl))
    signed = der(0x30, core.Integer(1).dump() + der(0x31, b'') + encapsulated + der(0x31, b''))
    unsigned.write_bytes(der(0x30, oid_der('1.2.840.113549.1.7.2') + der(0xa0, signed)))

    run_fn([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', unsigned, '-out', cat_out])
    unsigned.unlink(missing_ok=True)

    cat_oid, cat = verifier.verify_signed_data(cat_out.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted(expected_subjects):
        raise ValueError(f'Catalog membership differs: {cat_out.name}')
    if actual != sorted(actual):
        raise ValueError(f'Catalog subjects must be in digest order: {cat_out.name}')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('driver', nargs='?', choices=sorted(DRIVERS), help='Driver name to sign')
    parser.add_argument('--list', action='store_true', help='List all supported drivers and exit')
    parser.add_argument('--build', '--package-dir', dest='build', type=Path, help='Build or package input directory')
    parser.add_argument('--output', type=Path, help='Output directory under artifacts/')
    parser.add_argument('--env-root', type=Path, help='Optional environment/ root directory')
    parser.add_argument('--allow-dirty', action='store_true', help='Allow signing a dirty working-tree build')
    args = parser.parse_args(argv)

    if args.list:
        for name in sorted(DRIVERS):
            spec = DRIVERS[name]
            infs = ', '.join(sp[1] for sp in spec['subpackages'])
            print(f'{name:15s}  {infs}')
        return 0

    if not args.driver or not args.build or not args.output:
        parser.error('Provide <driver>, --build (or --package-dir), and --output (or use --list)')

    spec = DRIVERS[args.driver]
    build = args.build.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')

    manifest = None
    manifest_path = build / 'build.json'
    if not spec.get('package_mode'):
        manifest = json.loads(manifest_path.read_text())
        if manifest.get('sourceDirty') and not args.allow_dirty:
            raise ValueError(f'Build is dirty (pass --allow-dirty to override): {build}')
        if manifest.get('target') != 'ARM64':
            raise ValueError(f'Expected ARM64 target in {manifest_path}')
        if 'hardware_id' in spec and manifest.get('hardwareId') != spec['hardware_id']:
            raise ValueError(f"Expected hardwareId {spec['hardware_id']}, got {manifest.get('hardwareId')}")
        if 'hardware_ids' in spec and manifest.get('hardwareIds') != spec['hardware_ids']:
            raise ValueError(f"Expected hardwareIds {spec['hardware_ids']}, got {manifest.get('hardwareIds')}")
        for name, item in manifest.get('binaries', {}).items():
            if sha256_file(build / name) != item['sha256']:
                raise ValueError('Build output changed: ' + name)

    if args.env_root:
        os.environ['DADA_ENV_ROOT'] = str(args.env_root.resolve())
    whl = resolve_env('diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl', args.env_root)
    if whl.is_file() and str(whl) not in sys.path:
        sys.path.insert(0, str(whl))
    from asn1crypto import algos

    verifier = load_module('diag_verifier', ROOT / 'tools/verify-dada-test-signatures.py')
    pfx, cer, certificate = local_certificate(args.env_root)
    key, _, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    private = pfx.parent / 'dada-test-key.pem'
    private.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    private.chmod(0o600)
    pfx.chmod(0o600)
    public = pfx.parent / 'dada-test.pem'
    public.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))

    ossl = resolve_env('native-signing/usr/bin/osslsigncode', args.env_root)
    if not ossl.is_file():
        raise FileNotFoundError(f'Missing osslsigncode binary: {ossl}')

    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(cer, output / 'dada-test.cer')
    commands: list[dict] = []

    def run(argv_cmd):
        res = subprocess.run(list(map(str, argv_cmd)), capture_output=True, text=True)
        commands.append({
            'argv': list(map(str, argv_cmd)),
            'returncode': res.returncode,
            'output': res.stdout + res.stderr,
        })
        (output / 'signing-commands.private.json').write_text(json.dumps(commands, indent=2) + '\n')
        if res.returncode:
            raise RuntimeError(res.stdout + res.stderr)

    pe_digests: dict[str, dict[str, bytes]] = {}
    packaged_paths: list[Path] = [output / 'dada-test.cer']

    def sign_and_check_pe(src: Path, dst: Path) -> None:
        run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', src, '-out', dst])
        encoded, sha256_digest = verifier.pe_signature(dst.read_bytes())
        _, indirect = verifier.verify_signed_data(encoded, certificate)
        if algos.DigestInfo.load(indirect[1].dump())['digest'].native != sha256_digest:
            raise ValueError(f'Signed PE Authenticode digest differs: {dst.name}')
        sha1_digest = verifier.pe_signature(dst.read_bytes(), 'sha1')[1]
        pe_digests[dst.name] = {'sha1': sha1_digest, 'sha256': sha256_digest}
        run([ossl, 'verify', '-CAfile', public, '-in', dst])
        packaged_paths.append(dst)

    for subdir, inf_name, cat_name, pe_names, extra_dir_name in spec['subpackages']:
        pkg_dir = output / subdir
        pkg_dir.mkdir(parents=True, exist_ok=True)
        inf_out = pkg_dir / inf_name
        shutil.copyfile(build / inf_name, inf_out)
        packaged_paths.append(inf_out)

        signed_pes: list[Path] = []
        for pe_name in pe_names:
            pe_out = pkg_dir / pe_name
            sign_and_check_pe(build / pe_name, pe_out)
            signed_pes.append(pe_out)

        extra_flat: list[tuple[str, Path]] = []
        if extra_dir_name and (build / extra_dir_name).is_dir():
            dst_extra = pkg_dir / extra_dir_name
            dst_extra.mkdir(exist_ok=True)
            for item in sorted((build / extra_dir_name).iterdir()):
                if item.is_file():
                    dst_item = dst_extra / item.name
                    shutil.copyfile(item, dst_item)
                    extra_flat.append((f'{extra_dir_name}\\{item.name}', dst_item))
                    packaged_paths.append(dst_item)

        cat_out = pkg_dir / cat_name
        build_and_sign_catalog(
            cat_out, inf_out, signed_pes, pe_digests, extra_flat,
            output, ossl, public, private, certificate, verifier, run,
        )
        run([ossl, 'verify', '-CAfile', public, '-in', cat_out])
        for pe_out in signed_pes:
            run([ossl, 'verify', '-CAfile', public, '-catalog', cat_out, '-in', pe_out])
        packaged_paths.append(cat_out)

    for top_pe in spec.get('top_pe', []):
        sign_and_check_pe(build / top_pe, output / top_pe)

    for copy_name in spec.get('copy_to_top', []):
        src = output / 'package' / copy_name
        dst = output / copy_name
        shutil.copyfile(src, dst)
        packaged_paths.append(dst)

    receipt = {
        'driver': args.driver,
        'signedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceBuildReceipt': str(manifest_path) if manifest else None,
        'sourceCommit': manifest['sourceCommit'] if manifest else None,
        'certificateSha256': sha256_file(cer),
        'driverSignatureVerified': True,
        'catalogSignatureVerified': True,
        'catalogMembershipVerified': True,
        'files': {
            str(p.relative_to(output)): {'bytes': p.stat().st_size, 'sha256': sha256_file(p)}
            for p in packaged_paths
        },
        'privateKeyPackaged': False,
        'hostCertificateStoreModified': False,
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        'driver': args.driver,
        'driverSignatureVerified': True,
        'catalogSignatureVerified': True,
        'catalogMembershipVerified': True,
        'fileCount': len(receipt['files']),
    }, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
