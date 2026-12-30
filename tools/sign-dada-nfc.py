"""Create and verify local test-signed ARM64 Xiaomi 15 ST54L NFC KMDF+UMDF packages using native tools."""
import argparse
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

ROOT = Path(__file__).resolve().parent.parent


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


def sign_and_catalog_subpackage(pkg_dir, pe_in, pe_name, inf_in, inf_name, cat_name,
                                temp_dir, ossl, public, private, certificate, verifier):
    from asn1crypto import algos, core

    pkg_dir.mkdir(parents=True, exist_ok=True)
    inf_out = pkg_dir / inf_name
    shutil.copyfile(inf_in, inf_out)

    pe_out = pkg_dir / pe_name
    commands = []

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', pe_in, '-out', pe_out])

    encoded, sha256_digest = verifier.pe_signature(pe_out.read_bytes())
    _, indirect = verifier.verify_signed_data(encoded, certificate)
    if algos.DigestInfo.load(indirect[1].dump())['digest'].native != sha256_digest:
        raise ValueError(f'Signed PE Authenticode digest differs: {pe_name}')
    sha1_digest = verifier.pe_signature(pe_out.read_bytes(), 'sha1')[1]
    pe_digests = {'sha1': sha1_digest, 'sha256': sha256_digest}

    inf_bytes = inf_out.read_bytes()
    inf_sha256 = hashlib.sha256(inf_bytes).digest()
    inf_sha1 = hashlib.sha1(inf_bytes).digest()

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

    members = []
    expected_subjects = []
    for algorithm, inf_h in (('sha1', inf_sha1), ('sha256', inf_sha256)):
        pe_h = pe_digests[algorithm]
        members += [
            (inf_h, member(inf_name, inf_h, sip_indirect(flat_data, algorithm, inf_h), False)),
            (pe_h, member(pe_name, pe_h, sip_indirect(pe_data, algorithm, pe_h), True)),
        ]
        expected_subjects += [inf_h, pe_h]
    members.sort()

    ctl = der(0x30,
              der(0x30, oid_der('1.3.6.1.4.1.311.12.1.1')) +
              core.OctetString(uuid.uuid4().bytes_le).dump() +
              core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump() +
              der(0x30, oid_der('1.3.6.1.4.1.311.12.1.3') + core.Null().dump()) +
              der(0x30, b''.join(enc for _, enc in members)))
    unsigned = temp_dir / f'{cat_name}.unsigned'
    encapsulated = der(0x30, oid_der('1.3.6.1.4.1.311.10.1') + der(0xa0, ctl))
    signed = der(0x30, core.Integer(1).dump() + der(0x31, b'') + encapsulated + der(0x31, b''))
    unsigned.write_bytes(der(0x30, oid_der('1.2.840.113549.1.7.2') + der(0xa0, signed)))

    cat_out = pkg_dir / cat_name
    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', unsigned, '-out', cat_out])
    unsigned.unlink()

    cat_oid, cat = verifier.verify_signed_data(cat_out.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted(expected_subjects):
        raise ValueError(f'Catalog membership differs: {cat_name}')
    if actual != sorted(actual):
        raise ValueError(f'Catalog subjects must be in digest order: {cat_name}')

    for f in (pe_out, cat_out):
        run([ossl, 'verify', '-CAfile', public, '-in', f])
    run([ossl, 'verify', '-CAfile', public, '-catalog', cat_out, '-in', pe_out])

    return {
        'commands': commands,
        'authenticodeSha256': pe_digests['sha256'].hex(),
        'paths': [pe_out, cat_out, inf_out],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--allow-dirty', action='store_true')
    args = parser.parse_args()

    build, output = args.build.resolve(strict=True), args.output.resolve()
    manifest = json.loads((build / 'build.json').read_text())
    if (manifest['sourceDirty'] and not args.allow_dirty) or manifest['target'] != 'ARM64' or manifest['hardwareIds'] != ['ROOT\\DADANFCHW', 'ROOT\\DADANFC']:
        raise ValueError('Require a clean dada ARM64 NFC build')
    for name, item in manifest['binaries'].items():
        if hashlib.sha256((build / name).read_bytes()).hexdigest() != item['sha256']:
            raise ValueError('Build output changed: ' + name)

    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)

    signer = load_module('diag_signer', ROOT / 'tools/sign-dada-usb-diag.py')
    verifier = load_module('diag_verifier', ROOT / 'tools/verify-dada-test-signatures.py')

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
    ossl = ROOT / 'environment/native-signing/usr/bin/osslsigncode'

    hw_res = sign_and_catalog_subpackage(
        output / 'package-hw',
        build / 'dada_nfc_hw.sys', 'dada_nfc_hw.sys',
        build / 'dada_nfc_hw.inf', 'dada_nfc_hw.inf',
        'dada_nfc_hw.cat',
        output, ossl, public, private, certificate, verifier)

    um_res = sign_and_catalog_subpackage(
        output / 'package',
        build / 'dada_nfc.dll', 'dada_nfc.dll',
        build / 'dada_nfc.inf', 'dada_nfc.inf',
        'dada_nfc.cat',
        output, ossl, public, private, certificate, verifier)

    all_commands = hw_res['commands'] + um_res['commands']
    (output / 'signing-commands.private.json').write_text(json.dumps(all_commands, indent=2) + '\n')

    packaged_files = hw_res['paths'] + um_res['paths'] + [output / 'dada-test.cer']
    receipt = {
        'signedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceBuildReceipt': str(build / 'build.json'),
        'sourceCommit': manifest['sourceCommit'],
        'sourceBuildReceiptSha256': signer.sha(build / 'build.json'),
        'certificateSha256': signer.sha(cer),
        'driverSignatureVerified': True,
        'catalogSignatureVerified': True,
        'catalogMembershipVerified': True,
        'hwDriverAuthenticodeSha256': hw_res['authenticodeSha256'],
        'umDllAuthenticodeSha256': um_res['authenticodeSha256'],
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
        for k in ('driverSignatureVerified', 'catalogSignatureVerified', 'catalogMembershipVerified')
    }, indent=2))


if __name__ == '__main__':
    main()
