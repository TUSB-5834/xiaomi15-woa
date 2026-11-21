param(
    [string]$MainRepository = 'xiaomi15-woa',
    [string]$FirmwareRepository = 'uefi-dada-sm8750-woa',
    [string]$WindowsRepository = 'woa-dada-windows',
    [string]$Python = ''
)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskGit = (Get-Command git.exe -ErrorAction Stop).Source
$taskGh = (Get-Command gh.exe -ErrorAction Stop).Source
if (-not $Python) { $Python = (Get-Command python.exe -ErrorAction Stop).Source }
$taskParentStart = '631f5bc432851ec4943c65d7a318ac2251b7972a'
$taskFirmwareHead = 'b188836ffdf2d8558c631e27c58f1c7cbbb22f1c'
$taskWindowsHead = '088533ca9019dd2c0693cc7247aa93670a4020c7'
$taskTrustedSource = (Join-Path $taskRoot 'sources/woa-oneplus-ace5-pro').Replace('\','/')

function Invoke-TaskCommand {
    param([string]$Executable, [string[]]$Arguments, [switch]$AllowFailure)
    if ($Executable -eq $taskGit) { $Arguments = @('-c',('safe.directory=' + $taskTrustedSource)) + $Arguments }
    $taskPreviousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $taskText = @(& $Executable @Arguments 2>&1 | ForEach-Object { $_.ToString() })
        $taskExit = $LASTEXITCODE
    } finally { $ErrorActionPreference = $taskPreviousPreference }
    $taskResult = @{exitCode=$taskExit; output=($taskText -join "`n")}
    if ($taskExit -ne 0 -and -not $AllowFailure) {
        throw ('Command failed: ' + $Executable + "`n" + $taskResult.output)
    }
    return $taskResult
}

foreach ($taskName in $MainRepository,$FirmwareRepository,$WindowsRepository) {
    if ($taskName -notmatch '^[A-Za-z0-9_.-]{1,100}$') { throw 'Invalid repository name' }
}
if (@($MainRepository,$FirmwareRepository,$WindowsRepository | Select-Object -Unique).Count -ne 3) {
    throw 'Main, firmware and Windows repositories must have different names'
}
$taskActualParent = (Invoke-TaskCommand $taskGit @('-C',$taskRoot,'rev-parse','HEAD')).output.Trim()
if ($taskActualParent -ne $taskParentStart) { throw 'Parent HEAD changed; review before publishing' }
Invoke-TaskCommand $taskGit @('-C',$taskRoot,'diff','--cached','--quiet') | Out-Null
foreach ($taskSource in @(
    @{path='sources/uefi-sm8750-woa'; head=$taskFirmwareHead},
    @{path='sources/woa-oneplus-ace5-pro'; head=$taskWindowsHead}
)) {
    $taskPath = Join-Path $taskRoot $taskSource.path
    if ((Invoke-TaskCommand $taskGit @('-C',$taskPath,'rev-parse','HEAD')).output.Trim() -ne $taskSource.head) {
        throw ('Source HEAD changed: ' + $taskSource.path)
    }
    # Warnings about global Git ignores are allowed; only porcelain stdout is checked.
    $taskStatus = @(& $taskGit -c ('safe.directory=' + $taskTrustedSource) -C $taskPath status --porcelain --untracked-files=all)
    if ($LASTEXITCODE -ne 0 -or $taskStatus.Count -ne 0) { throw ('Uncommitted source changes: ' + $taskSource.path) }
}
$taskLogin = Invoke-TaskCommand $taskGh @('api','user','--jq','.login')
$taskOwner = $taskLogin.output.Trim()
if ($taskOwner -notmatch '^[A-Za-z0-9-]{1,39}$') { throw 'Cannot determine the authenticated GitHub account' }

function Ensure-TaskPrivateRepository {
    param([string]$Name, [string]$Description)
    $taskFullName = $taskOwner + '/' + $Name
    $taskView = Invoke-TaskCommand $taskGh @('api',('repos/' + $taskFullName)) -AllowFailure
    $taskCreated = $false
    if ($taskView.exitCode -ne 0) {
        if ($taskView.output -notmatch 'HTTP 404') { throw $taskView.output }
        Invoke-TaskCommand $taskGh @('repo','create',$taskFullName,'--private','--description',$Description) | Out-Null
        $taskView = Invoke-TaskCommand $taskGh @('api',('repos/' + $taskFullName))
        $taskCreated = $true
    }
    $taskRepository = $taskView.output | ConvertFrom-Json
    if (-not $taskRepository.private -or $taskRepository.owner.login -ne $taskOwner) {
        throw ('Refuse to publish into a public or differently owned repository: ' + $taskFullName)
    }
    return @{fullName=$taskFullName; url=$taskRepository.html_url; cloneUrl=$taskRepository.clone_url; created=$taskCreated}
}

$taskMain = Ensure-TaskPrivateRepository $MainRepository 'Xiaomi 15 dada WoA progress, source locks and experiments'
$taskFirmware = Ensure-TaskPrivateRepository $FirmwareRepository 'Xiaomi 15 dada adaptation of Ace 5 Pro SM8750 UEFI'
$taskWindows = Ensure-TaskPrivateRepository $WindowsRepository 'Xiaomi 15 read-only SMEM and MCA Windows diagnostic source'
# Use the existing GH login through a per-command helper; do not change global credentials.
$taskCredentialHelper = '!"{0}" auth git-credential' -f $taskGh.Replace('\','/')

function Publish-TaskBranch {
    param([string]$Path, [string]$RemoteName, [string]$Branch, [hashtable]$Repository)
    $taskRemote = Invoke-TaskCommand $taskGit @('-C',$Path,'remote','get-url',$RemoteName) -AllowFailure
    if ($taskRemote.exitCode -eq 0) {
        if ($taskRemote.output.Trim() -ne $Repository.cloneUrl) { throw 'Preserve an existing different Git remote' }
    } else {
        Invoke-TaskCommand $taskGit @('-C',$Path,'remote','add',$RemoteName,$Repository.cloneUrl) | Out-Null
    }
    $taskAuth = @('-c','credential.helper=','-c',('credential.helper=' + $taskCredentialHelper))
    $taskRef = 'refs/heads/' + $Branch
    Invoke-TaskCommand $taskGit ($taskAuth + @('-C',$Path,'push','--set-upstream',$RemoteName,($taskRef + ':' + $taskRef))) | Out-Null
    $taskLocalHead = (Invoke-TaskCommand $taskGit @('-C',$Path,'rev-parse',$taskRef)).output.Trim()
    $taskRemoteHead = (Invoke-TaskCommand $taskGit ($taskAuth + @('-C',$Path,'ls-remote',$RemoteName,$taskRef))).output.Trim().Split()[0]
    if ($taskRemoteHead -ne $taskLocalHead) { throw 'Remote commit verification failed' }
    if ($Repository.created) {
        Invoke-TaskCommand $taskGh @('api',('repos/' + $Repository.fullName),'-X','PATCH','-f',('default_branch=' + $Branch)) | Out-Null
    }
    $Repository.branch = $Branch
    $Repository.commit = $taskLocalHead
}

# Preserve the complete local working history before creating filtered publication branches.
& (Join-Path $PSScriptRoot 'commit-ace-usb-source.ps1')
if (-not $?) { throw 'Parent commit failed; source repositories are already saved' }
$taskSnapshotTool = Join-Path $PSScriptRoot 'prepare-git-publish-snapshot.py'
$taskFirmwareSnapshot = (Invoke-TaskCommand $Python @($taskSnapshotTool,'--repo',(Join-Path $taskRoot 'sources/uefi-sm8750-woa'),'--branch','codex/dada-woa-publish')).output | ConvertFrom-Json
$taskWindowsSnapshot = (Invoke-TaskCommand $Python @($taskSnapshotTool,'--repo',(Join-Path $taskRoot 'sources/woa-oneplus-ace5-pro'),'--branch','codex/dada-usb-power-publish')).output | ConvertFrom-Json
Publish-TaskBranch (Join-Path $taskRoot 'sources/uefi-sm8750-woa') 'progress-private' $taskFirmwareSnapshot.branch $taskFirmware
Publish-TaskBranch (Join-Path $taskRoot 'sources/woa-oneplus-ace5-pro') 'progress-private' $taskWindowsSnapshot.branch $taskWindows
$taskMainSnapshot = (Invoke-TaskCommand $Python @($taskSnapshotTool,'--repo',$taskRoot,'--branch','codex/woa-publish','--main',
    '--firmware-url',$taskFirmware.cloneUrl,'--firmware-commit',$taskFirmware.commit,
    '--windows-url',$taskWindows.cloneUrl,'--windows-commit',$taskWindows.commit)).output | ConvertFrom-Json
Publish-TaskBranch $taskRoot 'origin' $taskMainSnapshot.branch $taskMain
$taskMarkdownTotal = @($taskMainSnapshot.markdownFiles).Count + @($taskFirmwareSnapshot.markdownFiles).Count + @($taskWindowsSnapshot.markdownFiles).Count
if ($taskMarkdownTotal -ne 1) { throw 'Expected exactly one Markdown file across all publication branches' }
$taskReceipt = @{time=(Get-Date).ToString('o'); status='all three private branches verified'; repositories=@($taskMain,$taskFirmware,$taskWindows);
    markdownFileCount=$taskMarkdownTotal; forcedPush=$false; hardwareAccessed=$false; localHistoryPreserved=$true;
    snapshots=@($taskMainSnapshot,$taskFirmwareSnapshot,$taskWindowsSnapshot)}
$taskLogDirectory = Join-Path $taskRoot 'logs'
$null = New-Item -ItemType Directory -Path $taskLogDirectory -Force
$taskReceiptPath = Join-Path $taskLogDirectory ('github-publish-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
[IO.File]::WriteAllText($taskReceiptPath, ($taskReceipt | ConvertTo-Json -Depth 8) + "`n", [Text.UTF8Encoding]::new($false))
Write-Output $taskMain.url
Write-Output $taskFirmware.url
Write-Output $taskWindows.url
Write-Output ('Verified receipt: ' + $taskReceiptPath)

# Run only with the user's existing GH login. This script never flashes a phone,
# pushes to the upstream origins, overwrites a remote history or packages logs/keys.
