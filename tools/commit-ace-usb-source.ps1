$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskGit = (Get-Command git.exe -ErrorAction Stop).Source
$taskParent = '631f5bc432851ec4943c65d7a318ac2251b7972a'
$taskDriver = '088533ca9019dd2c0693cc7247aa93670a4020c7'
$taskActualParent = & $taskGit -C $taskRoot rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $taskActualParent -ne $taskParent) {
    throw 'Parent HEAD changed; review the new state before committing.'
}
$taskDriverPath = Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro'
$taskActualDriver = & $taskGit -c ('safe.directory=' + $taskDriverPath.Replace('\','/')) -C $taskDriverPath rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $taskActualDriver -ne $taskDriver) {
    throw 'Windows driver HEAD changed; preserve and review those changes.'
}
$taskDriverStatus = @(& $taskGit -c ('safe.directory=' + $taskDriverPath.Replace('\','/')) -C $taskDriverPath status --porcelain --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $taskDriverStatus.Count -ne 0) {
    throw 'Windows source has uncommitted changes; review and commit it first.'
}
$taskLock = Get-Content -LiteralPath (Join-Path $taskRoot 'sources.lock.json') -Raw | ConvertFrom-Json
$taskLockedDriver = @($taskLock.sources | Where-Object name -eq 'woa-oneplus-ace5-pro')
if ($taskLockedDriver.Count -ne 1 -or $taskLockedDriver[0].commit -ne $taskDriver) {
    throw 'Source lock does not match the tested driver commit.'
}
& $taskGit -C $taskRoot diff --cached --quiet
if ($LASTEXITCODE -ne 0) { throw 'Existing staged changes must be preserved.' }
$taskPaths = @(
    '.gitmodules', 'README.md', 'ROADMAP.md', 'sources.lock.json',
    'docs/ACE5PRO_USB_ADAPTATION.md', 'docs/progress-20261121.md',
    'tools/test-mca-wire.ps1', 'tools/commit-ace-usb-source.ps1',
    'tools/test-dada-usb-core.ps1', 'tools/test-dada-usb-diag-collector.ps1',
    'tools/build-dada-usb-diag.ps1', 'tools/verify-dada-usb-diag.py',
    'tools/fetch-windows-driver-kit.py', 'tools/fetch-zig.py',
    'tools/restore-local-adb.py', 'tools/dada_platform_tools.py',
    'tools/fetch-diag-packaging-deps.py', 'tools/fetch-wimlib-native.py',
    'tools/sign-dada-usb-diag.py', 'tools/verify-dada-test-signatures.py',
    'tools/private_hive.py', 'tools/prepare-dada-diag-acpi.py',
    'tools/build-dada-diag-bootstrap.py',
    'tools/publish-progress-private.ps1',
    'tools/prepare-git-publish-snapshot.py',
    'tools/temporary_boot.py', 'tools/stage_iso_pe.py', 'tools/stage_pe_io.py',
    'tools/read_esp_baseline.py', 'tools/backup_current_esp.py',
    'sources/woa-oneplus-ace5-pro'
)
& $taskGit -C $taskRoot add -- @taskPaths
if ($LASTEXITCODE -ne 0) { throw 'Parent staging failed.' }
$taskGitlink = & $taskGit -C $taskRoot ls-files --stage -- sources/woa-oneplus-ace5-pro
if ($LASTEXITCODE -ne 0 -or $taskGitlink -notmatch ('^160000 ' + $taskDriver + ' 0\s+sources/woa-oneplus-ace5-pro$')) {
    throw 'Parent index does not contain the intended source gitlink.'
}
& $taskGit -C $taskRoot submodule init -- sources/woa-oneplus-ace5-pro
if ($LASTEXITCODE -ne 0) { throw 'Submodule registration failed.' }
& $taskGit -C $taskRoot diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Staged diff check failed.' }
& $taskGit -C $taskRoot -c user.name=Codex -c user.email=codex@local commit -m 'Adopt Ace Windows source and dada ARM64 diagnostic build'
if ($LASTEXITCODE -ne 0) { throw 'Parent commit failed.' }
& $taskGit -C $taskRoot status --short
& $taskGit -C $taskRoot submodule status

# This one-time helper registers and commits only this batch. It does not
# push, boot a phone, modify partitions, or remove any existing files.
