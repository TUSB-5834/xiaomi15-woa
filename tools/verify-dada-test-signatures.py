"""Verify test-signature integrity and CAT membership without host trust writes."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import struct
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509.oid import ExtendedKeyUsageOID

ROOT = Path(__file__).resolve().parent.parent
_wheel_rel = 'diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl'
_wheel_cands = [
    *( [Path(os.environ['DADA_ENV_ROOT']) / _wheel_rel] if os.environ.get('DADA_ENV_ROOT') else [] ),
    ROOT / 'environment' / _wheel_rel,
    ROOT.parent / 'xiaomi15-woa/environment' / _wheel_rel,
    ROOT.parent.parent / 'xiaomi15-woa/environment' / _wheel_rel,
]
wheel = next((p for p in _wheel_cands if p.is_file()), _wheel_cands[0])
if hashlib.sha256(wheel.read_bytes()).hexdigest() != 'db4e40728b728508912cbb3d44f19ce188f218e9eba635821bb4b68564f8fd67':
    raise RuntimeError('Authenticode parser differs from the pinned PyPI digest')
sys.path.insert(0, str(wheel))
from asn1crypto import algos, cms, core  # noqa: E402


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pe_signature(data, algorithm='sha256'):
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[:2] != b'MZ' or data[pe:pe + 4] != b'PE\0\0':
        raise ValueError('Not a PE image')
    optional = pe + 24
    magic = struct.unpack_from('<H', data, optional)[0]
    if magic not in (0x10b, 0x20b):
        raise ValueError('Expected PE32 or PE32+')
    checksum = optional + 64
    security = optional + (112 if magic == 0x20b else 96) + 8 * 4
    certificate, certificate_size = struct.unpack_from('<II', data, security)
    headers = struct.unpack_from('<I', data, optional + 60)[0]
    if not 0 < certificate_size <= len(data) or certificate + certificate_size != len(data):
        raise ValueError('Expected one terminal PE certificate table')
    hashed = hashlib.new(algorithm)
    for first, last in ((0, checksum), (checksum + 4, security), (security + 8, headers)):
        hashed.update(data[first:last])
    section_start = optional + struct.unpack_from('<H', data, pe + 20)[0]
    section_count = struct.unpack_from('<H', data, pe + 6)[0]
    sections = []
    for index in range(section_count):
        size, offset = struct.unpack_from('<II', data, section_start + index * 40 + 16)
        if size:
            sections.append((offset, size))
    cursor = headers
    for offset, size in sorted(sections):
        if offset != cursor or offset + size > certificate:
            raise ValueError('Unexpected PE raw section gaps/overlap')
        hashed.update(data[offset:offset + size])
        cursor += size
    hashed.update(data[cursor:certificate])
    length, revision, kind = struct.unpack_from('<IHH', data, certificate)
    if revision != 0x200 or kind != 2 or not 8 < length <= certificate_size:
        raise ValueError('Invalid WIN_CERTIFICATE')
    return data[certificate + 8:certificate + length], hashed.digest()


def verify_signed_data(encoded, expected_certificate):
    info = cms.ContentInfo.load(encoded)
    # SignTool includes zero alignment bytes in WIN_CERTIFICATE.dwLength.
    padding_bytes = encoded[len(info.dump()):]
    if len(padding_bytes) > 7 or any(padding_bytes):
        raise ValueError('Unexpected trailing CMS data')
    if info['content_type'].native != 'signed_data':
        raise ValueError('Expected CMS SignedData')
    signed = info['content']
    if len(signed['signer_infos']) != 1:
        raise ValueError('Expected one signer')
    signer = signed['signer_infos'][0]
    if signer['digest_algorithm']['algorithm'].native != 'sha256':
        raise ValueError('Expected SHA256 digest')
    certificates = [x.chosen for x in signed['certificates'] if x.name == 'certificate']
    matching = [c for c in certificates if c.serial_number == signer['sid'].chosen['serial_number'].native
                and c.issuer.dump() == signer['sid'].chosen['issuer'].dump()]
    if len(matching) != 1:
        raise ValueError('Signer certificate identity is ambiguous')
    certificate = x509.load_der_x509_certificate(matching[0].dump())
    if certificate.fingerprint(hashes.SHA256()) != expected_certificate.fingerprint(hashes.SHA256()):
        raise ValueError('Unexpected signing certificate')
    if ExtendedKeyUsageOID.CODE_SIGNING not in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value:
        raise ValueError('Missing code-signing EKU')
    now = datetime.datetime.now(datetime.timezone.utc)
    valid_before = certificate.not_valid_before.replace(tzinfo=datetime.timezone.utc)
    valid_after = certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    if not valid_before <= now <= valid_after:
        raise ValueError('Certificate is outside its validity period')
    certificate.public_key().verify(certificate.signature, certificate.tbs_certificate_bytes,
                                    padding.PKCS1v15(), certificate.signature_hash_algorithm)
    attrs = signer['signed_attrs']
    digest_attrs = [a for a in attrs if a['type'].native == 'message_digest']
    type_attrs = [a for a in attrs if a['type'].native == 'content_type']
    content_type = signed['encap_content_info']['content_type'].dotted
    if len(digest_attrs) != 1 or len(type_attrs) != 1 or type_attrs[0]['values'][0].dotted != content_type:
        raise ValueError('Signed content attributes differ')
    content = signed['encap_content_info']['content'].parsed.untag()
    if digest_attrs[0]['values'][0].native != hashlib.sha256(content.contents).digest():
        raise ValueError('Signed CMS content digest differs')
    certificate.public_key().verify(signer['signature'].native, attrs.untag().dump(),
                                    padding.PKCS1v15(), hashes.SHA256())
    return content_type, content


def verify_package(directory):
    receipt = json.loads((directory / 'signing.json').read_text(encoding='utf-8'))
    for item in receipt['files']:
        if file_hash(directory / item['path']) != item['sha256']:
            raise ValueError('Packaged file changed: ' + item['path'])
    certificate = x509.load_der_x509_certificate((directory / 'dada-test.cer').read_bytes())
    encoded, driver_digest = pe_signature((directory / 'package/dada_usb_diag.sys').read_bytes())
    oid, indirect = verify_signed_data(encoded, certificate)
    if oid != '1.3.6.1.4.1.311.2.1.4':
        raise ValueError('Unexpected Authenticode content type')
    digest_info = algos.DigestInfo.load(indirect[1].dump())
    if digest_info['digest_algorithm']['algorithm'].native != 'sha256' or digest_info['digest'].native != driver_digest:
        raise ValueError('Authenticode PE digest differs')
    oid, catalog = verify_signed_data((directory / 'package/dada_usb_diag.cat').read_bytes(), certificate)
    if oid != '1.3.6.1.4.1.311.10.1':
        raise ValueError('Unexpected catalog content type')
    entries = catalog[4]
    members = [entries[index][0].native for index in range(len(entries))]
    inf_digest = hashlib.sha256((directory / 'package/dada_usb_diag.inf').read_bytes()).digest()
    if len(members) != len(set(members)) or members.count(driver_digest) != 1 or members.count(inf_digest) != 1:
        raise ValueError('Catalog must uniquely contain the checked INF and SYS digests')
    result = {'schemaVersion': 1, 'sourceCommit': receipt['sourceCommit'],
              'driverAuthenticodeSha256': driver_digest.hex(), 'catalogMemberCount': len(members),
              'driverSignatureVerified': True, 'catalogSignatureVerified': True, 'catalogMembershipVerified': True,
              'certificateSha256': file_hash(directory / 'dada-test.cer'),
              'hostCertificateStoreModified': False, 'hostTrustEstablished': False,
              'driverLoaded': False, 'hardwareTested': False, 'windowsVerified': False}
    (directory / 'signature-verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify_package(args.directory.resolve()), indent=2))
