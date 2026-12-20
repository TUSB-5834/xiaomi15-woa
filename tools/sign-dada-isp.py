"""Create and verify a local test-signed ARM64 Xiaomi 15 hardware ISP package using native tools."""
import argparse
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

ROOT = Path(__file__).resolve().parent.parent
ASN1_WHL = ROOT / 'environment/diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl'
if ASN1_WHL.is_file() and str(ASN1_WHL) not in sys.path:
    sys.path.insert(0, str(ASN1_WHL))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def der(tag, data):
    length = len(data)
    if length < 128:
        prefix = bytes([length])
    else:
        encoded = length.to_bytes((length.bit_length() + 7) // 8, 'big')
        prefix = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + prefix + data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--allow-dirty', action='store_true', help='Allow signing a work-in-progress build')
    args = parser.parse_args()

    build, output = args.build.resolve(strict=True), args.output.resolve()
    manifest = json.loads((build / 'build.json').read_text())
    if (manifest['sourceDirty'] and not args.allow_dirty) or manifest['target'] != 'ARM64' or manifest['hardwareId'] != 'ROOT\\DADAISP':
        raise ValueError('Require a valid dada ARM64 hardware ISP build')
    required_binaries = ('dada_isp.sys', 'dada_isp_collector.exe', 'dada_isp.inf',
                         'dada_cam_avstream.sys', 'dada_cam_avstream.inf')
    for req_bin in required_binaries:
        if req_bin not in manifest.get('binaries', {}):
            raise ValueError('Build receipt missing required binary: ' + req_bin)
    for name, item in manifest['binaries'].items():
        if hashlib.sha256((build / name).read_bytes()).hexdigest() != item['sha256']:
            raise ValueError('Build output changed: ' + name)

    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    package = output / 'package'
    package.mkdir()

    signer = load_module('diag_signer', ROOT / 'tools/sign-dada-usb-diag.py')
    verifier = load_module('diag_verifier', ROOT / 'tools/verify-dada-test-signatures.py')
    from asn1crypto import algos, core

    pfx, cer, certificate = signer.local_certificate()
    key, _, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    private = pfx.parent / 'dada-test-key.pem'
    private.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    private.chmod(0o600)
    pfx.chmod(0o600)
    public = pfx.parent / 'dada-test.pem'
    public.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))

    shutil.copyfile(cer, output / 'dada-test.cer')
    shutil.copyfile(build / 'dada_isp.inf', package / 'dada_isp.inf')
    shutil.copyfile(build / 'dada_cam_avstream.inf', package / 'dada_cam_avstream.inf')
    ossl = ROOT / 'environment/native-signing/usr/bin/osslsigncode'
    commands = []

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'signing-commands.private.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    driver = package / 'dada_isp.sys'
    avstream = package / 'dada_cam_avstream.sys'
    collector_pkg = package / 'dada_isp_collector.exe'
    collector_top = output / 'dada_isp_collector.exe'

    for src_name, dst_path in (
        ('dada_isp.sys', driver),
        ('dada_cam_avstream.sys', avstream),
        ('dada_isp_collector.exe', collector_pkg),
    ):
        run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256',
             '-in', build / src_name, '-out', dst_path])
    shutil.copyfile(collector_pkg, collector_top)

    pe_digests = {}
    for pe_file in (driver, avstream, collector_pkg):
        encoded, sha256_digest = verifier.pe_signature(pe_file.read_bytes())
        _, indirect = verifier.verify_signed_data(encoded, certificate)
        if algos.DigestInfo.load(indirect[1].dump())['digest'].native != sha256_digest:
            raise ValueError(f'Signed PE Authenticode digest differs: {pe_file.name}')
        sha1_digest = verifier.pe_signature(pe_file.read_bytes(), 'sha1')[1]
        pe_digests[pe_file.name] = {'sha1': sha1_digest, 'sha256': sha256_digest}

    def oid_der(value):
        return core.ObjectIdentifier(value).dump()

    def attr(value, data):
        return der(0x30, oid_der(value) + der(0x31, data))

    def name_value(name, value):
        data = (core.BMPString(name).dump() + core.Integer(0x10010001).dump() +
                core.OctetString((value + '\0').encode('utf-16le')).dump())
        return attr('1.3.6.1.4.1.311.12.2.1', der(0x30, data))

    def member(name, digest, indirect_data, pe_image):
        values = [
            name_value('File', name),
            name_value('OSAttr', '2:10.0'),
            attr('1.3.6.1.4.1.311.12.2.3', bytes([0x80 if pe_image else 0x82, 0])),
            attr('1.3.6.1.4.1.311.2.1.4', indirect_data),
        ]
        return der(0x30, core.OctetString(digest).dump() + der(0x31, b''.join(sorted(values))))

    flat_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.25') + bytes.fromhex('a2028000'))
    pe_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.15') +
                  der(0x30, bytes.fromhex('03020000a004a2028000')))

    def sip_indirect(data, algorithm, digest):
        return der(0x30, data + algos.DigestInfo({
            'digest_algorithm': {'algorithm': algorithm, 'parameters': core.Null()},
            'digest': digest,
        }).dump())

    def build_and_sign_catalog(cat_name, inf_file, pe_files):
        inf_bytes = inf_file.read_bytes()
        inf_digests = {
            'sha1': hashlib.sha1(inf_bytes).digest(),
            'sha256': hashlib.sha256(inf_bytes).digest(),
        }
        members = []
        expected_subjects = []
        for algorithm in ('sha1', 'sha256'):
            inf_h = inf_digests[algorithm]
            members.append((inf_h, member(inf_file.name, inf_h, sip_indirect(flat_data, algorithm, inf_h), False)))
            expected_subjects.append(inf_h)
            for pe_file in pe_files:
                pe_h = pe_digests[pe_file.name][algorithm]
                members.append((pe_h, member(pe_file.name, pe_h, sip_indirect(pe_data, algorithm, pe_h), True)))
                expected_subjects.append(pe_h)
        members.sort()

        ctl = der(0x30,
                  der(0x30, oid_der('1.3.6.1.4.1.311.12.1.1')) +
                  core.OctetString(uuid.uuid4().bytes_le).dump() +
                  core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump() +
                  der(0x30, oid_der('1.3.6.1.4.1.311.12.1.3') + core.Null().dump()) +
                  der(0x30, b''.join(encoded for _, encoded in members)))
        unsigned = output / f'{cat_name}.unsigned.cat'
        encapsulated = der(0x30, oid_der('1.3.6.1.4.1.311.10.1') + der(0xa0, ctl))
        signed = der(0x30, core.Integer(1).dump() + der(0x31, b'') + encapsulated + der(0x31, b''))
        unsigned.write_bytes(der(0x30, oid_der('1.2.840.113549.1.7.2') + der(0xa0, signed)))

        cat_path = package / cat_name
        run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', unsigned, '-out', cat_path])
        cat_oid, cat = verifier.verify_signed_data(cat_path.read_bytes(), certificate)
        actual = [cat[4][i][0].native for i in range(len(cat[4]))]
        if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted(expected_subjects):
            raise ValueError(f'Catalog membership differs: {cat_name}')
        if actual != sorted(actual):
            raise ValueError(f'Catalog subjects must be in digest order: {cat_name}')
        return cat_path

    catalog = build_and_sign_catalog('dada_isp.cat', package / 'dada_isp.inf', (driver, collector_pkg))
    av_catalog = build_and_sign_catalog('dada_cam_avstream.cat', package / 'dada_cam_avstream.inf', (avstream,))

    for f in (driver, avstream, collector_pkg, collector_top, catalog, av_catalog):
        run([ossl, 'verify', '-CAfile', public, '-in', f])
    for f in (driver, collector_pkg):
        run([ossl, 'verify', '-CAfile', public, '-catalog', catalog, '-in', f])
    run([ossl, 'verify', '-CAfile', public, '-catalog', av_catalog, '-in', avstream])

    packaged_files = (
        driver,
        collector_pkg,
        catalog,
        package / 'dada_isp.inf',
        avstream,
        av_catalog,
        package / 'dada_cam_avstream.inf',
        collector_top,
        output / 'dada-test.cer',
    )
    receipt = {
        'signedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceBuildReceipt': str(build / 'build.json'),
        'sourceCommit': manifest['sourceCommit'],
        'sourceBuildReceiptSha256': signer.sha(build / 'build.json'),
        'certificateSha256': signer.sha(cer),
        'driverSignatureVerified': True,
        'collectorSignatureVerified': True,
        'catalogSignatureVerified': True,
        'catalogMembershipVerified': True,
        'avstreamSignatureVerified': True,
        'avstreamCatalogSignatureVerified': True,
        'avstreamCatalogMembershipVerified': True,
        'avstreamCatalogVerified': True,
        'driverAuthenticodeSha256': pe_digests['dada_isp.sys']['sha256'].hex(),
        'avstreamAuthenticodeSha256': pe_digests['dada_cam_avstream.sys']['sha256'].hex(),
        'collectorAuthenticodeSha256': pe_digests['dada_isp_collector.exe']['sha256'].hex(),
        'files': {
            str(p.relative_to(output)): {'bytes': p.stat().st_size, 'sha256': signer.sha(p)}
            for p in packaged_files
        },
        'privateKeyPackaged': False,
        'hostCertificateStoreModified': False,
        'windowsPackageLoadVerified': False,
        'hardwareTested': False,
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        k: receipt[k]
        for k in (
            'driverSignatureVerified',
            'collectorSignatureVerified',
            'catalogSignatureVerified',
            'catalogMembershipVerified',
            'avstreamSignatureVerified',
            'avstreamCatalogVerified',
        )
    }, indent=2))


if __name__ == '__main__':
    main()
