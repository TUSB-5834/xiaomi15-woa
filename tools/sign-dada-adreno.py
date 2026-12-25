"""Create and verify a local test-signed ARM64 unified Adreno 830 driver package using native tools."""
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build, output = args.build.resolve(strict=True), args.output.resolve()
    manifest = json.loads((build / 'build.json').read_text())
    if (manifest.get('sourceDirty') or manifest.get('component') != 'gpu' or
            manifest.get('hardwareId') != 'ACPI\\DADG0830'):
        raise ValueError('Require a clean dada ARM64 GPU build')
    if hashlib.sha256((build / 'dada_adreno.sys').read_bytes()).hexdigest() != manifest['sha256']:
        raise ValueError('Build output changed: dada_adreno.sys')
    if hashlib.sha256((build / 'dada_adreno.inf').read_bytes()).hexdigest() != manifest['infSha256']:
        raise ValueError('Build output changed: dada_adreno.inf')

    flat_files = ['dada_adreno.inf']
    pe_files = ['dada_adreno.sys']
    for name, expected in manifest.get('runtimeFirmware', {}).items():
        if hashlib.sha256((build / name).read_bytes()).hexdigest() != expected:
            raise ValueError('Runtime firmware changed: ' + name)
        flat_files.append(name)
    for name, expected in manifest.get('nativeUserMode', {}).items():
        if hashlib.sha256((build / name).read_bytes()).hexdigest() != expected:
            raise ValueError('Native user-mode file changed: ' + name)
        if name.lower().endswith('.dll'):
            pe_files.append(name)
        else:
            flat_files.append(name)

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

    for helper in ('install-unified-gpu.ps1', 'restore-unified-gpu.ps1', 'read-unified-gpu.ps1', 'unified-gpu-install-api.ps1'):
        shutil.copyfile(ROOT / 'tools/windows11' / helper, output / helper)

    ossl = ROOT / 'environment/native-signing/usr/bin/osslsigncode'
    commands = []

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'signing-commands.private.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    for name in flat_files:
        shutil.copyfile(build / name, package / name)

    pe_digests = {}
    for name in pe_files:
        target = package / name
        run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256',
             '-in', build / name, '-out', target])
        data = target.read_bytes()
        encoded, sha256_digest = verifier.pe_signature(data, 'sha256')
        _, indirect = verifier.verify_signed_data(encoded, certificate)
        if algos.DigestInfo.load(indirect[1].dump())['digest'].native != sha256_digest:
            raise ValueError('Signed PE Authenticode digest differs: ' + name)
        sha1_digest = verifier.pe_signature(data, 'sha1')[1]
        pe_digests[name] = (sha1_digest, sha256_digest)

    def oid_der(value):
        return core.ObjectIdentifier(value).dump()

    def attr(value, data):
        return der(0x30, oid_der(value) + der(0x31, data))

    def name_value(name, value):
        data = (core.BMPString(name).dump() + core.Integer(0x10010001).dump() +
                core.OctetString((value + '\0').encode('utf-16le')).dump())
        return attr('1.3.6.1.4.1.311.12.2.1', der(0x30, data))

    def member(name, digest, indirect_data, pe_image):
        values = [name_value('File', name), name_value('OSAttr', '2:10.0'),
                  attr('1.3.6.1.4.1.311.12.2.3', bytes([0x80 if pe_image else 0x82, 0]))]
        values.append(attr('1.3.6.1.4.1.311.2.1.4', indirect_data))
        return der(0x30, core.OctetString(digest).dump() + der(0x31, b''.join(sorted(values))))

    flat_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.25') + bytes.fromhex('a2028000'))
    pe_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.15') +
                  der(0x30, bytes.fromhex('03020000a004a2028000')))

    def sip_indirect(data, algorithm, digest):
        return der(0x30, data + algos.DigestInfo({
            'digest_algorithm': {'algorithm': algorithm, 'parameters': core.Null()},
            'digest': digest}).dump())

    members = []
    expected_digests = []
    for name in flat_files:
        raw = (package / name).read_bytes()
        for algorithm, digest in (('sha1', hashlib.sha1(raw).digest()), ('sha256', hashlib.sha256(raw).digest())):
            members.append((digest, member(name, digest, sip_indirect(flat_data, algorithm, digest), False)))
            expected_digests.append(digest)
    for name in pe_files:
        sha1_digest, sha256_digest = pe_digests[name]
        for algorithm, digest in (('sha1', sha1_digest), ('sha256', sha256_digest)):
            members.append((digest, member(name, digest, sip_indirect(pe_data, algorithm, digest), True)))
            expected_digests.append(digest)

    members.sort()
    ctl = der(0x30,
              der(0x30, oid_der('1.3.6.1.4.1.311.12.1.1')) +
              core.OctetString(uuid.uuid4().bytes_le).dump() +
              core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump() +
              der(0x30, oid_der('1.3.6.1.4.1.311.12.1.3') + core.Null().dump()) +
              der(0x30, b''.join(encoded for _, encoded in members)))
    unsigned = output / 'catalog-unsigned.cat'
    encapsulated = der(0x30, oid_der('1.3.6.1.4.1.311.10.1') + der(0xa0, ctl))
    signed = der(0x30, core.Integer(1).dump() + der(0x31, b'') + encapsulated + der(0x31, b''))
    unsigned.write_bytes(der(0x30, oid_der('1.2.840.113549.1.7.2') + der(0xa0, signed)))
    catalog = package / 'dada_adreno.cat'
    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', unsigned, '-out', catalog])

    cat_oid, cat = verifier.verify_signed_data(catalog.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted(expected_digests):
        raise ValueError('Catalog membership differs')
    if actual != sorted(actual):
        raise ValueError('Catalog subjects must be in digest order')

    run([ossl, 'verify', '-CAfile', public, '-in', catalog])
    for name in pe_files:
        target = package / name
        run([ossl, 'verify', '-CAfile', public, '-in', target])
        run([ossl, 'verify', '-CAfile', public, '-catalog', catalog, '-in', target])

    packaged_paths = [output / 'dada-test.cer', catalog] + [package / n for n in flat_files + pe_files]
    receipt = {
        'signedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceBuildReceipt': str(build / 'build.json'),
        'sourceCommit': manifest['sourceCommit'],
        'sourceBuildReceiptSha256': signer.sha(build / 'build.json'),
        'certificateSha256': signer.sha(cer),
        'driverFileVersion': manifest['fileVersion'],
        'unifiedDisplayRender': bool(manifest.get('unifiedDisplayRender', False)),
        'hardwareId': manifest['hardwareId'],
        'driverSignatureVerified': True,
        'catalogSignatureVerified': True,
        'catalogMembershipVerified': True,
        'catalogMemberCount': len(actual),
        'driverAuthenticodeSha256': pe_digests['dada_adreno.sys'][1].hex(),
        'files': {str(p.relative_to(output)): {'bytes': p.stat().st_size, 'sha256': signer.sha(p)}
                  for p in sorted(packaged_paths)},
        'privateKeyPackaged': False,
        'hostCertificateStoreModified': False,
        'windowsPackageLoadVerified': False,
        'hardwareTested': False,
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({
        'driverSignatureVerified': receipt['driverSignatureVerified'],
        'catalogSignatureVerified': receipt['catalogSignatureVerified'],
        'catalogMembershipVerified': receipt['catalogMembershipVerified'],
        'catalogMemberCount': receipt['catalogMemberCount'],
        'driverFileVersion': receipt['driverFileVersion'],
        'unifiedDisplayRender': receipt['unifiedDisplayRender'],
    }, indent=2))


if __name__ == '__main__':
    main()
