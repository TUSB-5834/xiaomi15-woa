"""Verify the original Microsoft catalog signature and two stock WLAN members."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

ROOT = Path(__file__).resolve().parent.parent
wheel = ROOT / 'environment/diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl'
if hashlib.sha256(wheel.read_bytes()).hexdigest() != 'db4e40728b728508912cbb3d44f19ce188f218e9eba635821bb4b68564f8fd67':
    raise ValueError('Catalog parser differs from the pinned dependency')
sys.path.insert(0, str(wheel))
from asn1crypto import cms  # noqa: E402


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--drivers', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raw = args.catalog.read_bytes()
    signed = cms.ContentInfo.load(raw)['content']
    if len(signed['signer_infos']) != 1:
        raise ValueError('Require one Microsoft catalog signer')
    signer = signed['signer_infos'][0]
    if signer['digest_algorithm']['algorithm'].native != 'sha256':
        raise ValueError('Require SHA256 catalog signature')
    certificates = [c.chosen for c in signed['certificates'] if c.name == 'certificate']
    matching = [c for c in certificates if c.serial_number == signer['sid'].chosen['serial_number'].native
                and c.issuer.dump() == signer['sid'].chosen['issuer'].dump()]
    if len(matching) != 1:
        raise ValueError('Catalog signer identity is ambiguous')
    certificate = x509.load_der_x509_certificate(matching[0].dump())
    if certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value != 'Microsoft Windows':
        raise ValueError('Require the original Microsoft Windows signature')
    issuers = [x509.load_der_x509_certificate(c.dump()) for c in certificates if c.subject == matching[0].issuer]
    if len(issuers) != 1 or issuers[0].subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value != 'Microsoft Windows Production PCA 2011':
        raise ValueError('Unexpected Microsoft Windows issuer')
    if ExtendedKeyUsageOID.CODE_SIGNING not in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value:
        raise ValueError('Missing Microsoft code-signing EKU')
    issuers[0].public_key().verify(certificate.signature, certificate.tbs_certificate_bytes,
                                 padding.PKCS1v15(), certificate.signature_hash_algorithm)
    attributes = signer['signed_attrs']
    content = signed['encap_content_info']['content'].parsed.untag()
    digest_attrs = [a for a in attributes if a['type'].native == 'message_digest']
    if len(digest_attrs) != 1 or digest_attrs[0]['values'][0].native != hashlib.sha256(content.contents).digest():
        raise ValueError('Catalog signed-content digest differs')
    certificate.public_key().verify(signer['signature'].native, attributes.untag().dump(),
                                    padding.PKCS1v15(), hashes.SHA256())
    entries = content[4]
    subjects = [entries[index][0].native for index in range(len(entries))]
    members = {}
    for name in ['WifiCx.sys', 'nwifi.sys']:
        path = args.drivers / name
        data = path.read_bytes()
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        optional = pe + 24
        if data[:2] != b'MZ' or data[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', data, optional)[0] != 0x20b:
            raise ValueError('Expected an original PE32+ driver')
        if struct.unpack_from('<II', data, optional + 144) != (0, 0):
            raise ValueError('Expected the catalog-signed stock driver without an embedded signature')
        digest = hashlib.sha256(data[:optional + 64] + data[optional + 68:optional + 144] + data[optional + 152:]).digest()
        if subjects.count(digest) != 1:
            raise ValueError('Catalog does not uniquely cover the original driver: ' + name)
        members[name] = {'sha256': sha(path), 'authenticodeSha256': digest.hex()}
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(args.catalog, output / 'stock.cat')
    result = {'catalogFile': 'stock.cat', 'catalogSha256': sha(output / 'stock.cat'),
              'sourceCatalog': str(args.catalog.resolve()), 'signatureIntegrityVerified': True,
              'catalogMembershipVerified': True, 'members': members,
              'signerSubject': certificate.subject.rfc4514_string(),
              'signerSha256': certificate.fingerprint(hashes.SHA256()).hex(),
              'windowsTrustVerified': False, 'hardwareTested': False}
    (output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
