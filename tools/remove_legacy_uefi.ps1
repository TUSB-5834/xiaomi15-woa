param([switch]$Execute)
$ErrorActionPreference = 'Stop'
$dadaRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$dadaExpectedRoot = 'C:\Users\TUSB\Documents\ChatGPT\woa win11适配'
if ($dadaRoot -ne $dadaExpectedRoot) { throw 'Require the explicitly authorized workspace' }
$dadaAuditPath = Join-Path $dadaRoot 'logs\legacy-delete-20261121.json'
if (Test-Path -LiteralPath $dadaAuditPath) {
    $dadaExistingAudit = Get-Content -LiteralPath $dadaAuditPath -Raw | ConvertFrom-Json
    if ($dadaExistingAudit.executed) { throw 'Cleanup is complete; preserve the completed receipt' }
}
$dadaOldPlan = Get-Content -LiteralPath (Join-Path $dadaRoot 'logs\restart-cleanup-plan.json') -Raw | ConvertFrom-Json
$dadaApproved = @(
    'sources\uefi-dada', 'sources\UniXNU', 'sources\UniXNU-dada', 'sources\uefi-oneplus-ace5-pro',
    'scripts', 'configs', 'tests', 'build\dada',
    'artifacts\acpi-baseline', 'artifacts\acpi-fixed', 'artifacts\dtb',
    'artifacts\exception-context-crlf.patch', 'artifacts\lancelot-diag-reference',
    'artifacts\test_dada_services_trace', 'artifacts\test_dada_services_trace_v2',
    'artifacts\test_dada_services_trace_v3', 'artifacts\test_dada_services_trace_v4',
    'artifacts\uefi-release', 'artifacts\uefi-release-trace-v10-usb-diag-ss',
    'artifacts\uefi-release-trace-v11-services', 'artifacts\uefi-release-trace-v12-map-return',
    'artifacts\uefi-release-trace-v13-map-capacity', 'artifacts\uefi-release-trace-v14-forced-abort',
    'artifacts\uefi-release-trace-v2', 'artifacts\uefi-release-trace-v3',
    'artifacts\uefi-release-trace-v3-context', 'artifacts\uefi-release-trace-v4',
    'artifacts\uefi-release-trace-v5', 'artifacts\uefi-release-trace-v6-reserved',
    'artifacts\uefi-release-trace-v7-checkpoint', 'artifacts\uefi-release-trace-v8-no-kep',
    'artifacts\uefi-release-trace-v9-usb-diag', 'artifacts\uefi-release-usb-handoff',
    'artifacts\ufs-driver-inventory'
)
$dadaProtected = @('.git', 'backups', 'logs', 'media', 'environment', 'sources\uefi-sm8750-woa')
function Assert-DadaPath([string]$dadaPath) {
    $dadaFull = [IO.Path]::GetFullPath($dadaPath)
    if (!$dadaFull.StartsWith($dadaRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Deletion target escaped the workspace'
    }
    foreach ($dadaRelativeProtected in $dadaProtected) {
        $dadaProtectedFull = Join-Path $dadaRoot $dadaRelativeProtected
        if ($dadaFull -eq $dadaProtectedFull -or
            $dadaFull.StartsWith($dadaProtectedFull + '\', [StringComparison]::OrdinalIgnoreCase) -or
            $dadaProtectedFull.StartsWith($dadaFull + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Deletion target overlaps a preserved root'
        }
    }
    return $dadaFull
}
$dadaTargets = @()
foreach ($dadaRelative in $dadaApproved) {
    $dadaAbsolute = Assert-DadaPath (Join-Path $dadaRoot $dadaRelative)
    if (!(Test-Path -LiteralPath $dadaAbsolute)) {
        $dadaTargets += [pscustomobject]@{ Relative=$dadaRelative; Absolute=$dadaAbsolute; Exists=$false }
        continue
    }
    $dadaResolved = (Resolve-Path -LiteralPath $dadaAbsolute).Path
    if ($dadaResolved -ne $dadaAbsolute) { throw 'Resolved target differs from the approved path' }
    $dadaItem = Get-Item -LiteralPath $dadaAbsolute -Force
    if ($dadaItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse target root' }
    $dadaDescendants = @(Get-ChildItem -LiteralPath $dadaAbsolute -Force -Recurse)
    $dadaGitDirs = @($dadaDescendants | Where-Object { $_.PSIsContainer -and $_.Name -eq '.git' })
    if ($dadaGitDirs.Count) { throw 'Embedded Git directory must be preserved before deletion' }
    $dadaLinks = @($dadaDescendants | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })
    foreach ($dadaLink in $dadaLinks) {
        $dadaLinkFull = Assert-DadaPath $dadaLink.FullName
        $dadaLinkTarget = [IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetDirectoryName($dadaLink.FullName)) $dadaLink.Target))
        if (!$dadaLinkFull.StartsWith($dadaAbsolute + '\', [StringComparison]::OrdinalIgnoreCase) -or
            !$dadaLinkTarget.StartsWith($dadaAbsolute + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Link escaped its approved legacy directory'
        }
    }
    $dadaFiles = @($dadaDescendants | Where-Object { !$_.PSIsContainer })
    if (!$dadaItem.PSIsContainer) { $dadaFiles = @($dadaItem) }
    $dadaTargets += [pscustomobject]@{
        Relative=$dadaRelative; Absolute=$dadaAbsolute; Exists=$true; Files=$dadaFiles.Count
        Bytes=($dadaFiles | Measure-Object Length -Sum).Sum; Links=@($dadaLinks | ForEach-Object { $_.FullName })
    }
}
$dadaHashes = @{}
foreach ($dadaPreserved in @(
    'tools\inspect_full_windows_media.py', 'tools\inspect_amu_kernel.py',
    'sources\uefi-sm8750-woa\Platforms\Xiaomi\dadaPkg\Applications\DadaBoot\DadaBoot.c',
    '.git\modules\sources\uefi-dada\HEAD', '.git\modules\sources\UniXNU\HEAD',
    '.git\modules\sources\UniXNU-dada\HEAD', '.git\modules\sources\uefi-oneplus-ace5-pro\HEAD',
    '.git\modules\sources\uefi-sm8750-woa\HEAD')) {
    $dadaHashes[$dadaPreserved] = (Get-FileHash -LiteralPath (Join-Path $dadaRoot $dadaPreserved) -Algorithm SHA256).Hash
}
$dadaSizes = @{}
foreach ($dadaProperty in $dadaOldPlan.preserved_file_sizes.PSObject.Properties) {
    $dadaFile = Join-Path $dadaRoot $dadaProperty.Name
    if (!(Test-Path -LiteralPath $dadaFile -PathType Leaf)) { throw 'Preserved input is missing before cleanup' }
    $dadaSizes[$dadaProperty.Name] = (Get-Item -LiteralPath $dadaFile).Length
}
$dadaAudit = [ordered]@{ time=(Get-Date -Format o); workspace=$dadaRoot; targets=$dadaTargets
    preserved_hashes=$dadaHashes; preserved_file_sizes=$dadaSizes; executed=$false; deleted=@() }
$dadaAudit | ConvertTo-Json -Depth 7 | Set-Content -LiteralPath $dadaAuditPath -Encoding utf8
if (!$Execute) {
    $dadaTargets | Select-Object Relative,Exists,Files,@{Name='MiB';Expression={[math]::Round($_.Bytes/1MB,1)}} | Format-Table -AutoSize
    return
}
foreach ($dadaTarget in $dadaTargets | Where-Object Exists) {
    $dadaAbsolute = Assert-DadaPath $dadaTarget.Absolute
    # Remove validated links themselves, without recursive traversal, before the tree.
    foreach ($dadaLinkPath in $dadaTarget.Links) {
        $dadaCheckedLink = Assert-DadaPath $dadaLinkPath
        Remove-Item -LiteralPath $dadaCheckedLink -Force
    }
    Remove-Item -LiteralPath $dadaAbsolute -Recurse -Force
    if (Test-Path -LiteralPath $dadaAbsolute) { throw 'Legacy target remains after deletion' }
    $dadaAudit.deleted += $dadaTarget.Relative
    $dadaAudit | ConvertTo-Json -Depth 7 | Set-Content -LiteralPath $dadaAuditPath -Encoding utf8
}
foreach ($dadaHash in $dadaHashes.GetEnumerator()) {
    if ((Get-FileHash -LiteralPath (Join-Path $dadaRoot $dadaHash.Key) -Algorithm SHA256).Hash -ne $dadaHash.Value) {
        throw 'Preserved source or Git metadata changed'
    }
}
foreach ($dadaSize in $dadaSizes.GetEnumerator()) {
    if ((Get-Item -LiteralPath (Join-Path $dadaRoot $dadaSize.Key)).Length -ne $dadaSize.Value) {
        throw 'Preserved backup, log or media size changed'
    }
}
$dadaAudit.executed = $true
$dadaAudit.completed = Get-Date -Format o
$dadaAudit.preserved_files_verified = $dadaSizes.Count
$dadaAudit | ConvertTo-Json -Depth 7 | Set-Content -LiteralPath $dadaAuditPath -Encoding utf8
Write-Output ('Deleted {0} legacy targets; verified {1} preserved files and {2} source/Git hashes' -f $dadaAudit.deleted.Count,$dadaSizes.Count,$dadaHashes.Count)
