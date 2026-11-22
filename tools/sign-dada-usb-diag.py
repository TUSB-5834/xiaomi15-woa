"""Test-sign a copied driver package; never import certificates on this host."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / 'environment/windows-driver-kit'


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def local_certificate():
    directory = ROOT / 'environment/diag-signing'
    directory.mkdir(parents=True, exist_ok=True)
    pfx, cer = directory / 'dada-test.pfx', directory / 'dada-test.cer'
    if pfx.exists() != cer.exists():
        raise RuntimeError('Incomplete existing certificate pair; preserve it for review')
    if not pfx.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        now = datetime.datetime.now(datetime.timezone.utc)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Dada WoA local diagnostic test')])
        certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                       .public_key(key.public_key()).serial_number(x509.random_serial_number())
                       .not_valid_before(now - datetime.timedelta(days=1))
                       .not_valid_after(now + datetime.timedelta(days=730))
                       .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                       .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                      key_encipherment=False, data_encipherment=False, key_agreement=False,
                                      key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
                       .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=False)
                       .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                       .sign(key, hashes.SHA256()))
        # The local development key never leaves ignored environment/.
        pfx.write_bytes(pkcs12.serialize_key_and_certificates(b'dada-test', key, certificate, None,
                                                            serialization.NoEncryption()))
        cer.write_bytes(certificate.public_bytes(serialization.Encoding.DER))
    key, certificate, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    public = x509.load_der_x509_certificate(cer.read_bytes())
    if certificate.fingerprint(hashes.SHA256()) != public.fingerprint(hashes.SHA256()):
        raise RuntimeError('Existing PFX/CER identity differs')
    certificate.public_key().verify(certificate.signature, certificate.tbs_certificate_bytes,
                                    padding.PKCS1v15(), certificate.signature_hash_algorithm)
    if key.public_key().public_numbers() != certificate.public_key().public_numbers():
        raise RuntimeError('Certificate private key differs')
    now = datetime.datetime.now(datetime.timezone.utc)
    valid_before = certificate.not_valid_before.replace(tzinfo=datetime.timezone.utc)
    valid_after = certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    if not valid_before <= now <= valid_after:
        raise RuntimeError('Existing test certificate has expired; preserve it for review')
    if ExtendedKeyUsageOID.CODE_SIGNING not in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value:
        raise RuntimeError('Certificate is not for code signing')
    return pfx, cer, certificate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, default=ROOT / 'artifacts/windows-usb-diag-arm64')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build = args.build.resolve()
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    if output.exists():
        raise RuntimeError('Preserve an existing signed package')
    manifest = json.loads((build / 'build.json').read_text(encoding='utf-8-sig'))
    if manifest['sourceDirty'] or manifest['entrySymbol'] != 'FxDriverEntry':
        raise RuntimeError('Require the checked clean ARM64 KMDF build')
    for item in manifest['binaries']:
        if sha(build / item['path']) != item['sha256']:
            raise RuntimeError('Build binary changed: ' + item['path'])
    for package in ('sdk-tools', 'wdk-tools'):
        directory = KIT / package
        dependency = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        for item in dependency['files']:
            if sha(directory / item['path']) != item['sha256']:
                raise RuntimeError('Packaging dependency changed: ' + item['path'])
    pfx, cer, certificate = local_certificate()
    output.mkdir(parents=True)
    package = output / 'package'
    package.mkdir()
    for name in ('dada_usb_diag.sys', 'dada_usb_diag.inf'):
        shutil.copyfile(build / name, package / name)
    shutil.copyfile(build / 'dada_usb_diag.exe', output / 'dada_usb_diag.exe')
    shutil.copyfile(cer, output / 'dada-test.cer')
    commands = []

    def run(argv, required=True):
        result = subprocess.run(list(map(str, argv)), capture_output=True, timeout=60)
        record = {'argv': list(map(str, argv)), 'returncode': result.returncode,
                  'output': (result.stdout + result.stderr).decode(errors='replace')}
        commands.append(record)
        (output / 'packaging-commands.json').write_text(json.dumps(commands, indent=2) + '\n', encoding='utf-8')
        if required and result.returncode:
            raise RuntimeError(record['output'])
        return result

    signtool = KIT / 'sdk-tools/bin/10.0.26100.0/x64/signtool.exe'
    inf2cat = KIT / 'wdk-tools/c/bin/10.0.26100.0/x86/Inf2Cat.exe'
    run([signtool, 'sign', '/fd', 'SHA256', '/f', pfx, package / 'dada_usb_diag.sys'])
    run([inf2cat, '/driver:' + str(package), '/os:10_GE_ARM64', '/uselocaltime'])
    run([signtool, 'sign', '/fd', 'SHA256', '/f', pfx, package / 'dada_usb_diag.cat'])
    # Cryptographic integrity is checked separately. Host trust is deliberately
    # not installed; a trust error here is not an integrity result.
    trust = run([signtool, 'verify', '/pa', '/v', package / 'dada_usb_diag.sys'], required=False)
    receipt = {'schemaVersion': 1, 'signedAt': datetime.datetime.now().astimezone().isoformat(),
               'sourceCommit': manifest['sourceCommit'], 'buildManifestSha256': sha(build / 'build.json'),
               'certificateSha256': sha(cer), 'certificateThumbprint': certificate.fingerprint(hashes.SHA1()).hex(),
               'certificateExpires': certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc).isoformat(),
               'files': [{'path': str(path.relative_to(output)), 'bytes': path.stat().st_size, 'sha256': sha(path)}
                         for path in (package / 'dada_usb_diag.sys', package / 'dada_usb_diag.inf',
                                      package / 'dada_usb_diag.cat', output / 'dada_usb_diag.exe', output / 'dada-test.cer')],
               'hostCertificateStoreModified': False, 'hostTrustCheckExitCode': trust.returncode,
               'authenticodeVerified': False, 'packageInstalled': False, 'hardwareAccessed': False,
               'windowsVerified': False, 'privateKeyPackaged': False}
    (output / 'signing.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
