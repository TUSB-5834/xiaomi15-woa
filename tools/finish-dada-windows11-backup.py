"""Copy and verify the prepared Win11 backup, then remove reviewed build outputs."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / 'logs/cleanup-20261124/cleanup-plan.json'
STAGE = ROOT / 'backups/dada-win11-wlan-20261124'
DESTINATION = Path('/mnt/d/AI/xiaomi15-woa-win11-wlan-20261124')
ARTIFACT_ROOTS = [ROOT / 'artifacts', Path('/home/night/AI/Codex/WOA/xiaomi15-woa/artifacts')]
PACKAGE_SHA = 'de002cac8f91205bdb5e60577267cafddda3d73b5ad00363390f01c39b2e6b42'
BOOT_SHA = '8a90a96ce8a44c4c8f51eec61b0b41e961352c575ddd3faa265fc08e52cdf79b'
PROTECTED = {'dada-woa-r43', 'dada-wlan-pe14', 'dada-wlan-signed13',
             'dada-touch-signed-wlan6', 'dada-wlan-helpers14',
             'dada-touch-signed-r37-dma11-final', 'dada-touch-helpers-r37-dma11-final'}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(path, expected):
    if path.is_symlink() or path.stat().st_size != expected['bytes'] or sha(path) != expected['sha256']:
        raise ValueError('Backup differs: ' + str(path))


def copy_verified(source, target, expected):
    if target.exists():
        verify(target, expected)
        return
    if source.is_symlink() or source.stat().st_size != expected['bytes']:
        raise ValueError('Source differs: ' + str(source))
    partial = target.with_name(target.name + '.partial')
    digest = hashlib.sha256()
    with source.open('rb') as src, partial.open('xb') as dst:
        while chunk := src.read(8 * 1024**2):
            dst.write(chunk)
            digest.update(chunk)
        dst.flush()
        os.fsync(dst.fileno())
    if digest.hexdigest() != expected['sha256']:
        raise ValueError('Source checksum changed; partial backup retained')
    verify(partial, expected)
    if target.exists():
        raise ValueError('Backup destination appeared during copy')
    partial.rename(target)


def reviewed_files(plan):
    if plan['artifactRoots'] != [str(p) for p in ARTIFACT_ROOTS]:
        raise ValueError('Unexpected artifact roots')
    result = []
    for entry in plan['files']:
        path = Path(entry['path'])
        if not path.exists():
            continue
        if path.is_symlink():
            raise ValueError('Refuse a cleanup symlink: ' + str(path))
        resolved = path.resolve(strict=True)
        if not any(resolved.is_relative_to(root.resolve()) for root in ARTIFACT_ROOTS):
            raise ValueError('Cleanup escaped the artifact directories')
        if any(resolved.is_relative_to(root.resolve()) and
               resolved.relative_to(root.resolve()).parts[0] in PROTECTED for root in ARTIFACT_ROOTS):
            raise ValueError('Refuse a retained boot image or driver package')
        if not path.name.endswith(('.img', '.img.gz', '.wim', '.obj', '.pdb', '.o')):
            raise ValueError('Refuse a non-build output')
        stat = path.stat()
        if (stat.st_size, stat.st_mtime_ns, stat.st_ino, stat.st_dev) != (
                entry['bytes'], entry['mtimeNs'], entry['inode'], entry['device']):
            raise ValueError('Build output changed since review: ' + str(path))
        result.append(path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Perform the authorized backup and cleanup')
    args = parser.parse_args()
    plan = json.loads(PLAN.read_text())
    manifest = json.loads((STAGE / 'manifest.json').read_text())
    if (plan['backupStage'] != str(STAGE) or plan['backupDestination'] != str(DESTINATION) or
            manifest['packageSha256'] != PACKAGE_SHA or manifest['bootSha256'] != BOOT_SHA or
            manifest['files']['Windows11-NTFS.img.gz']['sha256'] != PACKAGE_SHA or
            manifest['files']['boot.img']['sha256'] != BOOT_SHA):
        raise ValueError('Require the hardware-accepted installation package and R43')
    files = reviewed_files(plan)
    print(f'Backup: {DESTINATION}', flush=True)
    print(f'Reviewed outputs: {len(files)}; about {plan["estimatedAllocatedBytes"] / 1024**3:.2f} GiB', flush=True)
    if not args.execute:
        print('Dry run: no backup destination writes or source deletion.')
        return
    if DESTINATION.is_symlink() or DESTINATION.resolve() != DESTINATION:
        raise ValueError('Refuse a redirected backup destination')
    DESTINATION.mkdir(exist_ok=True)
    checks = dict(manifest['files'])
    checks['manifest.json'] = {'bytes': (STAGE / 'manifest.json').stat().st_size,
                               'sha256': sha(STAGE / 'manifest.json')}
    for name, expected in checks.items():
        if Path(name).name != name or name in ('.', '..'):
            raise ValueError('Unexpected backup filename')
        copy_verified(STAGE / name, DESTINATION / name, expected)
        print('Backup readback verified: ' + name, flush=True)
    # All backup files are verified before any artifact deletion.
    files = reviewed_files(plan)
    result = {'backup': str(DESTINATION), 'backupHashesVerified': checks,
              'completedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'removedFiles': [], 'estimatedAllocatedBytes': plan['estimatedAllocatedBytes']}
    for path in files:
        path.unlink()
        result['removedFiles'].append(str(path))
    staged_package = STAGE / 'Windows11-NTFS.img.gz'
    if staged_package.exists():
        staged_package.unlink()
    for repo in [ROOT, Path('/home/night/AI/Codex/WOA/xiaomi15-woa')]:
        media_file = repo / 'windows-media.lock.json'
        media = json.loads(media_file.read_text())
        media.update(packagePath=str(DESTINATION / 'Windows11-NTFS.img.gz'),
                     packageMovedToBackup=True, backupVerified=True,
                     backupManifest=str(DESTINATION / 'manifest.json'))
        media_file.write_text(json.dumps(media, ensure_ascii=False, indent=2) + '\n')
    receipt_file = ROOT / 'artifacts/dada-windows11-reinstall/package/verification.json'
    receipt = json.loads(receipt_file.read_text())
    receipt.update(packageArchivedTo=str(DESTINATION / 'Windows11-NTFS.img.gz'),
                   localRawImageRemoved=True, backupVerified=True)
    receipt_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    (PLAN.parent / 'backup-cleanup-result.json').write_text(json.dumps(result, indent=2) + '\n')
    print('DADA_WINDOWS11_EXTERNAL_BACKUP_VERIFIED_AND_BUILD_OUTPUTS_CLEANED', flush=True)


if __name__ == '__main__':
    main()
