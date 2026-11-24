"""Create and verify a local test-signed ARM64 display-state probe package using native tools."""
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

ROOT = Path(__file__).resolve().parent.parent


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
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
    parser.add_argument('--display-only', action='store_true')
    args = parser.parse_args()
    binary_name = 'dada_display' if args.display_only else 'dada_display_probe'
    component = 'dada-display' if args.display_only else 'dada-display-probe'
    build, output = args.build.resolve(strict=True), args.output.resolve()
    manifest = json.loads((build / 'build.json').read_text())
    if manifest['sourceDirty'] or manifest['target'] != 'ARM64' or manifest['component'] != component:
        raise ValueError('Require a clean dada ARM64 build')
    if args.display_only and not manifest.get('fileVersionMatchesInfVerified'):
        raise ValueError('Require the display SYS version resource to match INF DriverVer')
    for name, item in manifest['binaries'].items():
        if hashlib.sha256((build / name).read_bytes()).hexdigest() != item['sha256']:
            raise ValueError('Build output changed: ' + name)
    output.relative_to(ROOT / 'artifacts'); output.mkdir(parents=True, exist_ok=False)
    package = output / 'package'; package.mkdir()
    signer = load_module('diag_signer', ROOT / 'tools/sign-dada-usb-diag.py')
    verifier = load_module('diag_verifier', ROOT / 'tools/verify-dada-test-signatures.py')
    from asn1crypto import algos, cms, core
    pfx, cer, certificate = signer.local_certificate()
    from cryptography.hazmat.primitives.serialization import pkcs12
    key, _, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    private = pfx.parent / 'dada-test-key.pem'
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    private.chmod(0o600)
    pfx.chmod(0o600)
    public = pfx.parent / 'dada-test.pem'
    public.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    shutil.copyfile(cer, output / 'dada-test.cer')
    shutil.copyfile(build / (binary_name + '.inf'), package / (binary_name + '.inf'))
    ossl = ROOT / 'environment/native-signing/usr/bin/osslsigncode'
    commands = []

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({'argv': list(map(str, argv)), 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'signing-commands.private.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    driver = package / (binary_name + '.sys')
    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256',
         '-in', build / (binary_name + '.sys'), '-out', driver])
    probe = package / 'dada_loader_probe.sys'
    if (build / 'dada_loader_probe.sys').exists():
        run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256',
             '-in', build / 'dada_loader_probe.sys', '-out', probe])
        probe_encoded, probe_digest = verifier.pe_signature(probe.read_bytes())
        _, probe_indirect = verifier.verify_signed_data(probe_encoded, certificate)
        if algos.DigestInfo.load(probe_indirect[1].dump())['digest'].native != probe_digest:
            raise ValueError('Loader probe signature digest differs')
    encoded, driver_digest = verifier.pe_signature(driver.read_bytes())
    oid, indirect = verifier.verify_signed_data(encoded, certificate)
    digest_info = algos.DigestInfo.load(indirect[1].dump())
    if digest_info['digest'].native != driver_digest:
        raise ValueError('Signed driver Authenticode digest differs')
    inf_digest = hashlib.sha256((package / (binary_name + '.inf')).read_bytes()).digest()
    driver_sha1 = verifier.pe_signature(driver.read_bytes(), 'sha1')[1]
    inf_sha1 = hashlib.sha1((package / (binary_name + '.inf')).read_bytes()).digest()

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

    # Windows catalog v2 CTL layout and SIP identifiers. INF uses the flat-file
    # SIP; SYS uses its actual signed Authenticode indirect-data structure.
    flat_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.25') + bytes.fromhex('a2028000'))
    pe_data = der(0x30, oid_der('1.3.6.1.4.1.311.2.1.15') +
                  der(0x30, bytes.fromhex('03020000a004a2028000')))
    def sip_indirect(data, algorithm, digest):
        return der(0x30, data + algos.DigestInfo({
            'digest_algorithm': {'algorithm': algorithm, 'parameters': core.Null()},
            'digest': digest}).dump())
    # CTL consumers look up subjects in digest order. Sorting complete DER
    # records orders by encoded length instead and breaks Windows lookup.
    # Native driver catalogs carry both lookup algorithms even when the outer
    # catalog and embedded driver signatures use SHA256 exclusively.
    members = []
    for algorithm, inf_hash, sys_hash in (('sha1', inf_sha1, driver_sha1), ('sha256', inf_digest, driver_digest)):
        members += [(inf_hash, member((binary_name + '.inf'), inf_hash, sip_indirect(flat_data, algorithm, inf_hash), False)),
                    (sys_hash, member((binary_name + '.sys'), sys_hash, sip_indirect(pe_data, algorithm, sys_hash), True))]
    members.sort()
    ctl = der(0x30,
              der(0x30, oid_der('1.3.6.1.4.1.311.12.1.1')) +
              core.OctetString(uuid.uuid4().bytes_le).dump() +
              core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump() +
              der(0x30, oid_der('1.3.6.1.4.1.311.12.1.3') + core.Null().dump()) +
              der(0x30, b''.join(encoded for _, encoded in members)))
    unsigned = output / 'catalog-unsigned.cat'
    # PKCS#7 ContentInfo requires an explicit [0] around arbitrary CTL content;
    # generic Any values do not acquire that tag in asn1crypto's CMS builder.
    encapsulated = der(0x30, oid_der('1.3.6.1.4.1.311.10.1') + der(0xa0, ctl))
    signed = der(0x30, core.Integer(1).dump() + der(0x31, b'') + encapsulated + der(0x31, b''))
    unsigned.write_bytes(der(0x30, oid_der('1.2.840.113549.1.7.2') + der(0xa0, signed)))
    catalog = package / (binary_name + '.cat')
    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', unsigned, '-out', catalog])
    cat_oid, cat = verifier.verify_signed_data(catalog.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted([inf_digest, driver_digest, inf_sha1, driver_sha1]):
        raise ValueError('Catalog membership differs')
    if actual != sorted(actual):
        raise ValueError('Catalog subjects must be in digest order')
    run([ossl, 'verify', '-CAfile', public, '-in', driver])
    run([ossl, 'verify', '-CAfile', public, '-in', catalog])
    run([ossl, 'verify', '-CAfile', public, '-catalog', catalog, '-in', driver])
    receipt = {'signedAt': datetime.datetime.now().astimezone().isoformat(),
               'sourceBuildReceipt': str(build / 'build.json'), 'sourceCommit': manifest['sourceCommit'],
               'sourceBuildReceiptSha256': signer.sha(build / 'build.json'), 'certificateSha256': signer.sha(cer),
               'driverSignatureVerified': True, 'catalogSignatureVerified': True,
               'catalogMembershipVerified': True, 'driverAuthenticodeSha256': driver_digest.hex(),
               'files': {str(p.relative_to(output)): {'bytes': p.stat().st_size, 'sha256': signer.sha(p)}
                         for p in (driver, catalog, package / (binary_name + '.inf'), output / 'dada-test.cer', probe)
                         if p.exists()},
               'privateKeyPackaged': False, 'hostCertificateStoreModified': False,
               'windowsPackageLoadVerified': False, 'hardwareTested': False}
    if args.display_only:
        receipt['driverFileVersion'] = manifest['driverFileVersion']
        receipt['fileVersionMatchesInfVerified'] = True
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({key: receipt[key] for key in ('driverSignatureVerified', 'catalogSignatureVerified', 'catalogMembershipVerified')}, indent=2))


if __name__ == '__main__':
    main()
