"""Create and verify local test-signed ARM64 Xiaomi 15 CDSP FastRPC & MCDM packages."""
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
ENV_FALLBACK = ROOT.parent.parent / 'xiaomi15-woa/environment'


def resolve_env(rel):
    p = ROOT / 'environment' / rel
    if p.exists():
        return p
    return ENV_FALLBACK / rel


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
    parser.add_argument('--package-dir', type=Path, required=True, help='directory containing .inf, .sys, and optional CDSP/ firmware')
    parser.add_argument('--name', choices=('dada_cdsp', 'dada_npu_mcdm'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    src_pkg = args.package_dir.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    package = output / 'package'
    package.mkdir()

    import sys
    whl = resolve_env('diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl')
    if whl.exists() and str(whl) not in sys.path:
        sys.path.insert(0, str(whl))
    from asn1crypto import algos, core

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
    ossl = resolve_env('native-signing/usr/bin/osslsigncode')

    def run(argv):
        res = subprocess.run(list(map(str, argv)), capture_output=True, text=True)
        if res.returncode:
            raise RuntimeError(f'Command failed: {argv}\n{res.stdout}\n{res.stderr}')

    sys_name = args.name + '.sys'
    inf_name = args.name + '.inf'
    cat_name = args.name + '.cat'

    shutil.copyfile(src_pkg / inf_name, package / inf_name)
    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256',
         '-in', src_pkg / sys_name, '-out', package / sys_name])

    encoded, sys_sha256 = verifier.pe_signature((package / sys_name).read_bytes())
    _, indirect = verifier.verify_signed_data(encoded, certificate)
    if algos.DigestInfo.load(indirect[1].dump())['digest'].native != sys_sha256:
        raise ValueError(f'Signed PE Authenticode digest differs: {sys_name}')
    sys_sha1 = verifier.pe_signature((package / sys_name).read_bytes(), 'sha1')[1]

    extra_files = []
    if (src_pkg / 'CDSP').is_dir():
        dst_fw = package / 'CDSP'
        dst_fw.mkdir()
        for f in sorted((src_pkg / 'CDSP').iterdir()):
            if f.is_file():
                shutil.copyfile(f, dst_fw / f.name)
                extra_files.append((f'CDSP\\{f.name}', dst_fw / f.name))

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

    inf_bytes = (package / inf_name).read_bytes()
    members = []
    expected_subjects = []
    for algorithm in ('sha1', 'sha256'):
        inf_h = hashlib.new(algorithm, inf_bytes).digest()
        sys_h = sys_sha1 if algorithm == 'sha1' else sys_sha256
        members.append((inf_h, member(inf_name, inf_h, sip_indirect(flat_data, algorithm, inf_h), False)))
        members.append((sys_h, member(sys_name, sys_h, sip_indirect(pe_data, algorithm, sys_h), True)))
        expected_subjects += [inf_h, sys_h]
        for rel_name, path in extra_files:
            h = hashlib.new(algorithm, path.read_bytes()).digest()
            members.append((h, member(rel_name, h, sip_indirect(flat_data, algorithm, h), False)))
            expected_subjects.append(h)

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

    catalog = package / cat_name
    run([ossl, 'sign', '-certs', public, '-key', private, '-h', 'sha256', '-in', unsigned, '-out', catalog])
    cat_oid, cat = verifier.verify_signed_data(catalog.read_bytes(), certificate)
    actual = [cat[4][i][0].native for i in range(len(cat[4]))]
    if cat_oid != '1.3.6.1.4.1.311.10.1' or sorted(actual) != sorted(expected_subjects):
        raise ValueError('Catalog membership differs')

    run([ossl, 'verify', '-CAfile', public, '-in', package / sys_name])
    run([ossl, 'verify', '-CAfile', public, '-in', catalog])
    run([ossl, 'verify', '-CAfile', public, '-catalog', catalog, '-in', package / sys_name])

    receipt = {
        'name': args.name,
        'signedAt': datetime.datetime.now().astimezone().isoformat(),
        'sysSha256': hashlib.sha256((package / sys_name).read_bytes()).hexdigest(),
        'catSha256': hashlib.sha256(catalog.read_bytes()).hexdigest(),
        'infSha256': hashlib.sha256(inf_bytes).hexdigest(),
        'firmwareFileCount': len(extra_files),
    }
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
