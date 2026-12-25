"""Create and verify a local test-signed ARM64 Xiaomi 15 fingerprint package using native tools."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID

ROOT = Path(__file__).resolve().parent.parent
ENV_FALLBACK = ROOT.parent / 'xiaomi15-woa' / 'environment'
ASN1CRYPTO_WHEEL_SHA256 = 'db4e40728b728508912cbb3d44f19ce188f218e9eba635821bb4b68564f8fd67'

PE_FILES = (
    'dada_fp.sys',
    'dada_fp_cli.exe',
    'dada_fp_overlay.exe',
    'dada_fp_sensor.dll',
    'dada_fp_engine.dll',
    'dada_fp_storage.dll',
)


def resolve_env(rel: str) -> Path:
    p = ROOT / 'environment' / rel
    if p.exists():
        return p
    return ENV_FALLBACK / rel


def sha256_file(path: Path) -> str:
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def der(tag: int, data: bytes) -> bytes:
    length = len(data)
    if length < 128:
        prefix = bytes([length])
    else:
        encoded = length.to_bytes((length.bit_length() + 7) // 8, 'big')
        prefix = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + prefix + data


def load_validated_certificate(pfx: Path, cer: Path):
    if not pfx.is_file() or not cer.is_file():
        raise FileNotFoundError(f'Missing signing certificate pair: {pfx}, {cer}')
    key, certificate, _ = pkcs12.load_key_and_certificates(pfx.read_bytes(), None)
    if key is None or certificate is None:
        raise RuntimeError('PFX does not contain both private key and certificate')
    public = x509.load_der_x509_certificate(cer.read_bytes())
    if certificate.fingerprint(hashes.SHA256()) != public.fingerprint(hashes.SHA256()):
        raise RuntimeError('Existing PFX/CER identity differs')
    certificate.public_key().verify(
        certificate.signature,
        certificate.tbs_certificate_bytes,
        padding.PKCS1v15(),
        certificate.signature_hash_algorithm,
    )
    if key.public_key().public_numbers() != certificate.public_key().public_numbers():
        raise RuntimeError('Certificate private key differs')
    now = datetime.datetime.now(datetime.timezone.utc)
    valid_before = certificate.not_valid_before_utc if hasattr(certificate, 'not_valid_before_utc') else certificate.not_valid_before.replace(tzinfo=datetime.timezone.utc)
    valid_after = certificate.not_valid_after_utc if hasattr(certificate, 'not_valid_after_utc') else certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    if not valid_before <= now <= valid_after:
        raise RuntimeError('Existing test certificate has expired')
    eku = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    if ExtendedKeyUsageOID.CODE_SIGNING not in eku:
        raise RuntimeError('Certificate is not for code signing')
    return key, certificate


def pe_signature(data: bytes, algorithm: str = 'sha256'):
    if len(data) < 0x40 or data[:2] != b'MZ':
        raise ValueError('Not a PE image')
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    if pe + 24 > len(data) or data[pe:pe + 4] != b'PE\0\0':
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


def verify_signed_data(encoded: bytes, expected_certificate: x509.Certificate, cms_mod):
    info = cms_mod.ContentInfo.load(encoded)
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
    matching = [
        c for c in certificates
        if c.serial_number == signer['sid'].chosen['serial_number'].native
        and c.issuer.dump() == signer['sid'].chosen['issuer'].dump()
    ]
    if len(matching) != 1:
        raise ValueError('Signer certificate identity is ambiguous')
    certificate = x509.load_der_x509_certificate(matching[0].dump())
    if certificate.fingerprint(hashes.SHA256()) != expected_certificate.fingerprint(hashes.SHA256()):
        raise ValueError('Unexpected signing certificate')
    eku = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    if ExtendedKeyUsageOID.CODE_SIGNING not in eku:
        raise ValueError('Missing code-signing EKU')
    now = datetime.datetime.now(datetime.timezone.utc)
    valid_before = certificate.not_valid_before_utc if hasattr(certificate, 'not_valid_before_utc') else certificate.not_valid_before.replace(tzinfo=datetime.timezone.utc)
    valid_after = certificate.not_valid_after_utc if hasattr(certificate, 'not_valid_after_utc') else certificate.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    if not valid_before <= now <= valid_after:
        raise ValueError('Certificate is outside its validity period')
    certificate.public_key().verify(
        certificate.signature,
        certificate.tbs_certificate_bytes,
        padding.PKCS1v15(),
        certificate.signature_hash_algorithm,
    )
    attrs = signer['signed_attrs']
    digest_attrs = [a for a in attrs if a['type'].native == 'message_digest']
    type_attrs = [a for a in attrs if a['type'].native == 'content_type']
    content_type = signed['encap_content_info']['content_type'].dotted
    if len(digest_attrs) != 1 or len(type_attrs) != 1 or type_attrs[0]['values'][0].dotted != content_type:
        raise ValueError('Signed content attributes differ')
    content = signed['encap_content_info']['content'].parsed.untag()
    if digest_attrs[0]['values'][0].native != hashlib.sha256(content.contents).digest():
        raise ValueError('Signed CMS content digest differs')
    certificate.public_key().verify(
        signer['signature'].native,
        attrs.untag().dump(),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return content_type, content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--allow-dirty', action='store_true', help='Allow signing a work-in-progress dirty build')
    args = parser.parse_args()

    build = args.build.resolve(strict=True)
    output = args.output.resolve()
    manifest = json.loads((build / 'build.json').read_text(encoding='utf-8'))
    if manifest.get('sourceDirty') and not args.allow_dirty:
        raise ValueError('Refusing to sign a dirty build without --allow-dirty')
    if manifest.get('target') != 'ARM64' or 'ROOT\\DADAFP' not in manifest.get('hardwareIds', []):
        raise ValueError('Require a dada ARM64 ROOT\\DADAFP build')
    for name, item in manifest['binaries'].items():
        if sha256_file(build / name) != item['sha256']:
            raise ValueError('Build output changed: ' + name)

    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    package = output / 'package'
    package.mkdir()

    wheel = resolve_env('diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl')
    if sha256_file(wheel) != ASN1CRYPTO_WHEEL_SHA256:
        raise RuntimeError('asn1crypto wheel digest differs from pinned value')
    if str(wheel) not in sys.path:
        sys.path.insert(0, str(wheel))
    from asn1crypto import algos, cms, core  # noqa: E402

    pfx = resolve_env('diag-signing/dada-test.pfx')
    cer = resolve_env('diag-signing/dada-test.cer')
    key, certificate = load_validated_certificate(pfx, cer)

    ossl = resolve_env('native-signing/usr/bin/osslsigncode')
    if not ossl.is_file():
        raise FileNotFoundError(f'Missing osslsigncode binary: {ossl}')

    shutil.copyfile(cer, output / 'dada-test.cer')
    inf_out = package / 'dada_fp.inf'
    shutil.copyfile(build / 'dada_fp.inf', inf_out)

    commands = []

    def run(argv):
        result = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        commands.append({
            'argv': list(map(str, argv)),
            'returncode': result.returncode,
            'output': result.stdout + result.stderr,
        })
        (output / 'signing-commands.private.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    # STRICT R4 GUARD: write temporary PEM files ONLY inside output/, never inside pfx.parent!
    temp_key = output / '.tmp-dada-test-key.pem'
    temp_cert = output / '.tmp-dada-test.pem'
    unsigned_cat = output / '.tmp-catalog-unsigned.cat'

    try:
        temp_key.write_bytes(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        temp_key.chmod(0o600)
        temp_cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))

        signed_pes = {}
        pe_digests = {}
        for name in PE_FILES:
            dst = package / name
            run([
                ossl, 'sign', '-certs', temp_cert, '-key', temp_key, '-h', 'sha256',
                '-in', build / name, '-out', dst,
            ])
            raw_bytes = dst.read_bytes()
            encoded, sha256_digest = pe_signature(raw_bytes, 'sha256')
            oid, indirect = verify_signed_data(encoded, certificate, cms)
            if oid != '1.3.6.1.4.1.311.2.1.4':
                raise ValueError(f'Unexpected Authenticode content type for {name}: {oid}')
            digest_info = algos.DigestInfo.load(indirect[1].dump())
            if digest_info['digest_algorithm']['algorithm'].native != 'sha256' or digest_info['digest'].native != sha256_digest:
                raise ValueError(f'Signed PE Authenticode digest differs: {name}')
            sha1_digest = pe_signature(raw_bytes, 'sha1')[1]
            signed_pes[name] = dst
            pe_digests[name] = {'sha1': sha1_digest, 'sha256': sha256_digest}

        inf_bytes = inf_out.read_bytes()
        inf_sha256 = hashlib.sha256(inf_bytes).digest()
        inf_sha1 = hashlib.sha1(inf_bytes).digest()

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
        pe_data = der(
            0x30,
            oid_der('1.3.6.1.4.1.311.2.1.15') + der(0x30, bytes.fromhex('03020000a004a2028000')),
        )

        def sip_indirect(data: bytes, algorithm: str, digest: bytes) -> bytes:
            return der(0x30, data + algos.DigestInfo({
                'digest_algorithm': {'algorithm': algorithm, 'parameters': core.Null()},
                'digest': digest,
            }).dump())

        members = []
        expected_subjects = []
        for algorithm, inf_h in (('sha1', inf_sha1), ('sha256', inf_sha256)):
            members.append((inf_h, member('dada_fp.inf', inf_h, sip_indirect(flat_data, algorithm, inf_h), False)))
            expected_subjects.append(inf_h)
            for pe_name in PE_FILES:
                pe_h = pe_digests[pe_name][algorithm]
                members.append((pe_h, member(pe_name, pe_h, sip_indirect(pe_data, algorithm, pe_h), True)))
                expected_subjects.append(pe_h)
        members.sort()

        ctl = der(
            0x30,
            der(0x30, oid_der('1.3.6.1.4.1.311.12.1.1'))
            + core.OctetString(uuid.uuid4().bytes_le).dump()
            + core.UTCTime(datetime.datetime.now(datetime.timezone.utc)).dump()
            + der(0x30, oid_der('1.3.6.1.4.1.311.12.1.3') + core.Null().dump())
            + der(0x30, b''.join(encoded_member for _, encoded_member in members)),
        )
        encapsulated = der(0x30, oid_der('1.3.6.1.4.1.311.10.1') + der(0xa0, ctl))
        signed = der(0x30, core.Integer(1).dump() + der(0x31, b'') + encapsulated + der(0x31, b''))
        unsigned_cat.write_bytes(der(0x30, oid_der('1.2.840.113549.1.7.2') + der(0xa0, signed)))

        catalog = package / 'dada_fp.cat'
        run([ossl, 'sign', '-certs', temp_cert, '-key', temp_key, '-h', 'sha256', '-in', unsigned_cat, '-out', catalog])
        cat_oid, cat = verify_signed_data(catalog.read_bytes(), certificate, cms)
        actual = [cat[4][i][0].native for i in range(len(cat[4]))]
        if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted(expected_subjects):
            raise ValueError('Catalog membership differs')
        if actual != sorted(actual):
            raise ValueError('Catalog subjects must be in digest order')

        for path in (*signed_pes.values(), catalog):
            run([ossl, 'verify', '-CAfile', temp_cert, '-in', path])
        for path in signed_pes.values():
            run([ossl, 'verify', '-CAfile', temp_cert, '-catalog', catalog, '-in', path])
    finally:
        for tmp_path in (temp_key, temp_cert, unsigned_cat):
            tmp_path.unlink(missing_ok=True)

    packaged_files = [
        *signed_pes.values(),
        inf_out,
        catalog,
        output / 'dada-test.cer',
    ]
    receipt = {
        'signedAt': datetime.datetime.now().astimezone().isoformat(),
        'sourceBuildReceipt': str(build / 'build.json'),
        'sourceCommit': manifest['sourceCommit'],
        'sourceDirty': bool(manifest.get('sourceDirty')),
        'allowDirty': bool(args.allow_dirty),
        'sourceBuildReceiptSha256': sha256_file(build / 'build.json'),
        'certificateSha256': sha256_file(cer),
        'driverSignatureVerified': True,
        'cliSignatureVerified': True,
        'adaptersSignatureVerified': True,
        'catalogSignatureVerified': True,
        'catalogMembershipVerified': True,
        'authenticodeSha256': {name: pe_digests[name]['sha256'].hex() for name in PE_FILES},
        'files': {
            str(p.relative_to(output)): {'bytes': p.stat().st_size, 'sha256': sha256_file(p)}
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
            'cliSignatureVerified',
            'adaptersSignatureVerified',
            'catalogSignatureVerified',
            'catalogMembershipVerified',
        )
    }, indent=2))


if __name__ == '__main__':
    main()
