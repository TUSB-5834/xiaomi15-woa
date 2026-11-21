"""Create a publication branch without checking out or deleting local documents."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--branch', required=True)
    parser.add_argument('--main', action='store_true')
    parser.add_argument('--firmware-url')
    parser.add_argument('--firmware-commit')
    parser.add_argument('--windows-url')
    parser.add_argument('--windows-commit')
    args = parser.parse_args()
    repo = args.repo.resolve()
    if repo not in (ROOT, ROOT / 'sources/uefi-sm8750-woa', ROOT / 'sources/woa-oneplus-ace5-pro'):
        raise ValueError('Unexpected publication source path')
    if not re.fullmatch(r'codex/[a-z0-9-]+', args.branch):
        raise ValueError('Require a dedicated codex publication branch')
    if args.main != (repo == ROOT):
        raise ValueError('Main mode is only for the parent repository')
    scratch = ROOT / 'scratch/github-publication'
    scratch.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='snapshot-', dir=scratch))
    environment = dict(os.environ, GIT_INDEX_FILE=str(directory / 'index'))

    def git(*argv, check=True, input=None):
        process = subprocess.run(['git', '-c', 'safe.directory=' + repo.as_posix(), '-C', str(repo), *argv], input=input,
                                 capture_output=True, env=environment)
        if check and process.returncode:
            raise RuntimeError(process.stderr.decode('utf-8', errors='replace'))
        return process

    ref = 'refs/heads/' + args.branch
    if git('show-ref', '--verify', '--quiet', ref, check=False).returncode == 0:
        raise ValueError('Preserve an existing publication branch; review before updating it')
    original_commit = git('rev-parse', 'HEAD').stdout.decode().strip()
    git('read-tree', 'HEAD')
    entries = git('ls-files', '--stage', '-z').stdout.decode('utf-8').split('\0')
    removed = []
    for entry in filter(None, entries):
        metadata, name = entry.split('\t', 1)
        if name.lower().endswith('.md') and not (args.main and name == 'README.md'):
            if re.search(r'(^|/)(licen[cs]e|copying)([-_.].*)?\.md$', name, re.I):
                raise ValueError('Preserve a Markdown license as plain text before publishing: ' + name)
            git('update-index', '--force-remove', '--', name)
            removed.append(name)
        elif args.main and name.startswith('docs/'):
            git('update-index', '--force-remove', '--', name)

    def blob(name, data):
        digest = git('hash-object', '-w', '--stdin', input=data).stdout.decode().strip()
        git('update-index', '--add', '--cacheinfo', '100644,' + digest + ',' + name)

    if args.main:
        for url in (args.firmware_url, args.windows_url):
            if not url or not re.fullmatch(r'https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+\.git', url):
                raise ValueError('Require verified GitHub source URLs')
        for commit in (args.firmware_commit, args.windows_commit):
            if not commit or not re.fullmatch(r'[0-9a-f]{40}', commit):
                raise ValueError('Require verified source publication commits')
        modules = ('[submodule "sources/uefi-sm8750-woa"]\n'
                   '\tpath = sources/uefi-sm8750-woa\n\turl = ' + args.firmware_url + '\n'
                   '[submodule "woa-oneplus-ace5-pro"]\n'
                   '\tpath = sources/woa-oneplus-ace5-pro\n\turl = ' + args.windows_url + '\n')
        blob('.gitmodules', modules.encode('utf-8'))
        lock = json.loads((ROOT / 'sources.lock.json').read_text(encoding='utf-8-sig'))
        originals = {}
        for source in lock['sources']:
            name = source['name']
            if name not in ('uefi-sm8750-woa', 'woa-oneplus-ace5-pro'):
                continue
            originals[name] = source['commit']
            source['localAdaptationCommit'] = source['commit']
            source['upstreamUrl'] = source['url']
            firmware = name == 'uefi-sm8750-woa'
            source['commit'] = args.firmware_commit if firmware else args.windows_commit
            source['url'] = args.firmware_url if firmware else args.windows_url
            source['ref'] = 'codex/dada-woa-publish' if firmware else 'codex/dada-usb-power-publish'
            git('update-index', '--cacheinfo', '160000,' + source['commit'] + ',' + source['path'])
        lock['publication'] = {'localProgressCommit': original_commit,
                               'markdownFiles': ['README.md'], 'localHistoryPreserved': True,
                               'sourceCodeHardwareTestedAfterPublication': False}
        blob('sources.lock.json', (json.dumps(lock, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
        acpi_path = 'tools/prepare-dada-diag-acpi.py'
        acpi = (ROOT / acpi_path).read_text(encoding='utf-8')
        for symbol, name, commit in (('UEFI_COMMIT', 'uefi-sm8750-woa', args.firmware_commit),
                                    ('DRIVER_COMMIT', 'woa-oneplus-ace5-pro', args.windows_commit)):
            line = symbol + " = '" + originals[name] + "'"
            if acpi.count(line) != 1:
                raise ValueError('Fixed source check differs: ' + symbol)
            acpi = acpi.replace(line, symbol + " = '" + commit + "'")
        blob(acpi_path, acpi.encode('utf-8'))
    tree = git('write-tree').stdout.decode().strip()
    files = git('ls-tree', '-r', '--name-only', tree).stdout.decode('utf-8').splitlines()
    markdown = [name for name in files if name.lower().endswith('.md')]
    if markdown != (['README.md'] if args.main else []):
        raise ValueError('Publication Markdown file count differs')
    if args.main and any(name.startswith(('docs/', 'artifacts/', 'logs/', 'backups/', 'environment/', 'media/', 'scratch/')) for name in files):
        raise ValueError('Publication contains a local-only directory')
    message = 'Publish dada WoA progress with one README' if args.main else 'Publish dada source snapshot without Markdown documents'
    commit = git('-c', 'user.name=Codex', '-c', 'user.email=codex@local',
                 'commit-tree', tree, '-m', message).stdout.decode().strip()
    # No parent is supplied: historical documents are not sent to GitHub.
    git('update-ref', ref, commit, '0' * 40)
    result = {'sourceCommit': original_commit, 'commit': commit, 'tree': tree, 'branch': args.branch,
              'markdownFiles': markdown, 'removedMarkdownFiles': removed,
              'localHistoryPreserved': True, 'worktreeChanged': False, 'hardwareAccessed': False}
    (directory / 'verification.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
