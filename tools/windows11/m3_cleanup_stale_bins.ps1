<#
.SYNOPSIS
    Scans C:\Dada\M3\ for stale remnants, debug binaries, temporary/symbol files,
    and orphaned non-manifest binaries, archives them, and validates staged files
    against stage_manifest.json.

.DESCRIPTION
    Offline-safe Windows 11 ARM64 staging hygiene script for Xiaomi 15 (dada / SM8750)
    qcdxkm8750 M3 deployments. Identifies:
      - Stale .96 / .97 version remnants
      - Debug/scratch executables (dx12_dbg.exe, fm_dbg.exe)
      - Backup/renamed files (*.old.*, *.old, *.bak, *.orig)
      - Stale symbols and temp files (*.pdb, *.tmp, *.temp, *.dmp)
      - Orphaned non-manifest binaries not tracked by stage_manifest.json
    Supports -WhatIf / -DryRun and archives candidates before deletion.
#>
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [string]$M3Root = 'C:\Dada\M3',

    [string]$BackupDir = '',

    [string]$ManifestPath = '',

    [switch]$DryRun,

    [switch]$BackupBeforeDelete,

    [switch]$SkipBackup,

    [switch]$StrictManifest,

    [string]$ReportPath = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

function Normalize-RelPath {
    param([Parameter(Mandatory = $true)][string]$PathText)
    $p = $PathText.Trim() -replace '/', '\'
    while ($p.StartsWith('.\')) {
        $p = $p.Substring(2)
    }
    return $p.TrimStart('\')
}

function Add-ManifestEntry {
    param(
        [hashtable]$Map,
        [string]$RelPath,
        [string]$Sha256
    )
    $norm = Normalize-RelPath -PathText $RelPath
    $key = $norm.ToLowerInvariant()
    if (-not $Map.ContainsKey($key)) {
        $Map[$key] = [PSCustomObject]@{
            RelPath = $norm
            Sha256  = if ($Sha256 -match '^[0-9a-fA-F]{64}$') { $Sha256.ToLowerInvariant() } else { '' }
        }
    }
}

function Get-ManifestInventory {
    param(
        [Parameter(Mandatory = $true)][string]$Path
    )
    $raw = Get-Content -Path $Path -Raw -Encoding UTF8
    $json = $raw | ConvertFrom-Json

    # Map relative path (lowercase) -> expected SHA-256 (or empty string if non-hash metadata)
    $expected = @{}

    $sectionMap = @{
        'driver'          = 'driver'
        'officialvulkan'  = 'vulkan'
        'officialwow64'   = 'wow64'
        'officialopencl'  = 'vulkan'
        'system32'        = 'system32'
        'vulkan'          = 'vulkan'
        'vulkan_x64'      = 'vulkan_x64'
        'proxy'           = 'vulkan'
        'proxies'         = ''
        'tools'           = 'vulkan'
        'probes'          = 'tools'
        'scripts'         = ''
        'files'           = ''
    }

    foreach ($secProp in $json.PSObject.Properties) {
        $secName = $secProp.Name.ToLowerInvariant()
        $secVal = $secProp.Value
        if ($null -eq $secVal) { continue }

        if ($secName -eq 'umddiroverride') {
            if ($null -ne $secVal.files) {
                foreach ($fProp in $secVal.files.PSObject.Properties) {
                    $fRel = Normalize-RelPath -PathText $fProp.Name
                    if ($fRel -notmatch '\\') {
                        $fRel = Join-Path 'vulkan' $fRel
                    }
                    Add-ManifestEntry -Map $expected -RelPath $fRel -Sha256 ([string]$fProp.Value)
                }
            }
            continue
        }

        if ($secVal -is [PSCustomObject]) {
            $prefix = if ($sectionMap.ContainsKey($secName)) { $sectionMap[$secName] } else { '' }
            foreach ($item in $secVal.PSObject.Properties) {
                # Skip non-file metadata fields such as forwardedExports / targetChipId
                if ($item.Name -in @('forwardedExports', 'targetChipId', 'targetGmemBytes', 'source', 'version')) {
                    continue
                }
                $valObj = $item.Value
                $valStr = ''
                if ($valObj -is [PSCustomObject]) {
                    if ($null -ne $valObj.PSObject.Properties['sha256']) {
                        $valStr = [string]$valObj.sha256
                    }
                } else {
                    $valStr = [string]$valObj
                }
                if ($valStr -notmatch '^[0-9a-fA-F]{64}$' -and $item.Name -notmatch '\.') {
                    continue
                }
                $rel = Normalize-RelPath -PathText $item.Name
                if ($prefix -ne '' -and -not $rel.ToLowerInvariant().StartsWith(($prefix + '\').ToLowerInvariant())) {
                    $rel = Join-Path $prefix $rel
                }
                Add-ManifestEntry -Map $expected -RelPath $rel -Sha256 $valStr
            }
        }
    }

    # Always allow root control files present in standard M3 staging
    foreach ($rootFile in @('stage_manifest.json', 'switch_to_qcdxkm8750.ps1', 'rollback_to_dada_adreno.ps1')) {
        Add-ManifestEntry -Map $expected -RelPath $rootFile -Sha256 ''
    }

    return $expected
}

$effectiveDryRun = $DryRun.IsPresent -or $WhatIfPreference
$doBackup = if ($SkipBackup.IsPresent) { $false } elseif ($BackupBeforeDelete.IsPresent) { $true } else { $true }

if (-not (Test-Path -Path $M3Root -PathType Container)) {
    throw "M3 staging directory does not exist: $M3Root"
}

$resolvedRoot = (Resolve-Path -Path $M3Root).Path.TrimEnd('\')
$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss'

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $parentDir = Split-Path -Path $resolvedRoot -Parent
    if ([string]::IsNullOrWhiteSpace($parentDir)) { $parentDir = 'C:\Dada' }
    $BackupDir = Join-Path (Join-Path $parentDir 'M3_Backup') "cleanup_$timestamp"
}

if ([string]::IsNullOrWhiteSpace($ManifestPath)) {
    $ManifestPath = Join-Path $resolvedRoot 'stage_manifest.json'
}

$hasManifest = Test-Path -Path $ManifestPath -PathType Leaf
$manifestEntries = @{}

if ($hasManifest) {
    Write-Host "[1/4] Loading manifest: $ManifestPath"
    $manifestEntries = Get-ManifestInventory -Path $ManifestPath
} else {
    Write-Warning "[1/4] stage_manifest.json not found at $ManifestPath; running pattern-only stale scan."
}

# Known M3 runtime companion files that may reside in driver/vulkan/vulkan_x64/system32/tools
# even when packaged by an earlier stage_manifest.json schema without full file enumeration.
$knownCompanionRelPaths = @(
    'driver\build.json',
    'driver\gen80000_aqe.fw',
    'driver\gen80000_gmu.bin',
    'driver\gen80000_sqe.fw',
    'vulkan\QcdxGpuMon.exe',
    'vulkan\QcdxPanelCtl.exe',
    'vulkan\QcdxTeMon.exe',
    'vulkan\QcdxTraceDump.exe',
    'vulkan\qcdx_vk_layer_arm64.dll',
    'vulkan\qcdx_vk_layer_arm64.json',
    'vulkan\qcdx_vk_layer_arm64.lib',
    'vulkan\OpenCL.dll',
    'vulkan\OpenCL_adreno.dll',
    'vulkan\CB.dll',
    'vulkan\kcl.dll',
    'vulkan\kernelmanager.dll',
    'vulkan\qcclarm64xcompiler.dll',
    'vulkan\qcclarm64xcompilercore.dll',
    'vulkan_x64\adreno_utils.dll',
    'vulkan_x64\libgsluser.dll',
    'vulkan_x64\libgsluser_qcom.dll',
    'vulkan_x64\qcdx_vk_layer_x64.dll',
    'vulkan_x64\qcdx_vk_layer_x64.json',
    'vulkan_x64\qcdx_vk_layer_x64.lib',
    'vulkan_x64\qcgpuarm64xcompilercore.DLL',
    'vulkan_x64\qcvk_icd_x64.json',
    'vulkan_x64\qcvkarm64xcompiler.dll',
    'vulkan_x64\qcvkarm64xum.dll',
    'vulkan_x64\vulkan-1.dll',
    'system32\OpenCL.dll',
    'system32\libgsluser.dll',
    'system32\libgsluser_qcom.dll',
    'system32\qcdx11arm64xum.dll',
    'system32\qcdx12arm64xum.dll',
    'system32\qcdx12arm64xum_qcom.dll',
    'system32\qcdxdmlarm64x.dll',
    'system32\qcdxdmlarm64x_qcom.dll',
    'system32\qcdxsdarm64x.dll',
    'system32\qcdxsdarm64x_qcom.dll',
    'system32\qcegparm64x.dll',
    'system32\qcgpuarm64xcompilercore.DLL',
    'system32\qcgpuarm64xcompilercore_qcom.DLL',
    'system32\vulkan-1.dll',
    'system32\vulkaninfo.exe',
    'tools\DirectMLProbe.exe',
    'tools\ComputeNodeProbe.exe',
    'tools\VideoProcProbe.exe',
    'tools\NativeFenceProbe.exe',
    'scripts\m3_cleanup_stale_bins.ps1',
    'scripts\m3_ab_vulkan_bench.ps1',
    'scripts\m3_feature_toggle.ps1',
    'm3_cleanup_stale_bins.ps1',
    'm3_ab_vulkan_bench.ps1',
    'm3_feature_toggle.ps1'
)
$knownCompanionSet = @{}
foreach ($kp in $knownCompanionRelPaths) {
    $knownCompanionSet[(Normalize-RelPath -PathText $kp).ToLowerInvariant()] = $true
}

# Validate staged files against stage_manifest.json
$manifestValidation = [System.Collections.Generic.List[object]]::new()
$missingCount = 0
$mismatchCount = 0
$verifiedCount = 0

if ($hasManifest) {
    Write-Host "[2/4] Validating staged files against stage_manifest.json..."
    foreach ($entry in ($manifestEntries.Values | Sort-Object RelPath)) {
        $fullPath = Join-Path $resolvedRoot $entry.RelPath
        if (-not (Test-Path -Path $fullPath -PathType Leaf)) {
            $missingCount++
            $manifestValidation.Add([PSCustomObject]@{
                RelPath = $entry.RelPath
                Status  = 'MISSING'
                ExpectedSha256 = $entry.Sha256
                ActualSha256   = ''
            })
            continue
        }
        if ($entry.Sha256 -ne '') {
            $actualHash = (Get-FileHash -Path $fullPath -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actualHash -ne $entry.Sha256) {
                $mismatchCount++
                $manifestValidation.Add([PSCustomObject]@{
                    RelPath = $entry.RelPath
                    Status  = 'HASH_MISMATCH'
                    ExpectedSha256 = $entry.Sha256
                    ActualSha256   = $actualHash
                })
            } else {
                $verifiedCount++
                $manifestValidation.Add([PSCustomObject]@{
                    RelPath = $entry.RelPath
                    Status  = 'OK'
                    ExpectedSha256 = $entry.Sha256
                    ActualSha256   = $actualHash
                })
            }
        } else {
            $verifiedCount++
            $manifestValidation.Add([PSCustomObject]@{
                RelPath = $entry.RelPath
                Status  = 'PRESENT'
                ExpectedSha256 = ''
                ActualSha256   = ''
            })
        }
    }
    Write-Host ("      Manifest check: verified={0}, missing={1}, hash_mismatch={2}" -f $verifiedCount, $missingCount, $mismatchCount)
    foreach ($bad in ($manifestValidation | Where-Object { $_.Status -ne 'OK' -and $_.Status -ne 'PRESENT' })) {
        Write-Warning ("      [{0}] {1}" -f $bad.Status, $bad.RelPath)
    }
} else {
    Write-Host "[2/4] Skipping manifest hash validation (no manifest present)."
}

# Scan all files under M3Root
Write-Host "[3/4] Scanning $resolvedRoot for stale remnants and orphaned binaries..."
$allFiles = @(Get-ChildItem -Path $resolvedRoot -Recurse -File -Force)
$binaryExtensions = @('.exe', '.dll', '.sys', '.cat', '.inf', '.fw', '.bin', '.lib', '.ocx')

$candidates = [System.Collections.Generic.List[object]]::new()

foreach ($f in $allFiles) {
    $rel = Normalize-RelPath -PathText $f.FullName.Substring($resolvedRoot.Length)
    $relLower = $rel.ToLowerInvariant()
    $name = $f.Name
    $nameLower = $name.ToLowerInvariant()
    $extLower = $f.Extension.ToLowerInvariant()

    # Never touch files inside a nested backup or report folder if one happens to live inside M3Root
    if ($relLower.StartsWith('backup\') -or $relLower.StartsWith('backups\') -or $relLower.StartsWith('m3_backup\')) {
        continue
    }

    $reason = ''

    # 1. Explicit debug executables
    if ($nameLower -in @('dx12_dbg.exe', 'fm_dbg.exe')) {
        $reason = 'DebugExecutable'
    }
    # 2. Stale .96 / .97 remnants in filename or relative path
    elseif ($relLower -match '(^|[._\\-])(96|97)($|[._\\-])' -or $relLower -match 'stage-9[67]' -or $nameLower -match '\.9[67](\.|$)') {
        $reason = 'Stale96Or97Remnant'
    }
    # 3. Backup / old file patterns (*.old.*, *.old, *.bak, *.orig)
    elseif ($nameLower -match '\.old\.' -or $nameLower.EndsWith('.old') -or $extLower -in @('.bak', '.orig')) {
        $reason = 'OldBackupRemnant'
    }
    # 4. Stale symbol / temp / dump files
    elseif ($extLower -in @('.pdb', '.tmp', '.temp', '.dmp')) {
        $reason = 'StalePdbOrTemp'
    }
    # 5. Orphaned non-manifest binaries
    elseif ($hasManifest -and ($extLower -in $binaryExtensions)) {
        $inManifest = $manifestEntries.ContainsKey($relLower)
        $inCompanions = $knownCompanionSet.ContainsKey($relLower)
        if (-not $inManifest) {
            if ($StrictManifest.IsPresent -or (-not $inCompanions)) {
                $reason = 'OrphanedNonManifestBinary'
            }
        }
    }

    if ($reason -ne '') {
        $candidates.Add([PSCustomObject]@{
            FullName = $f.FullName
            RelPath  = $rel
            Length   = $f.Length
            LastWriteTimeUtc = $f.LastWriteTimeUtc.ToString('o')
            Reason   = $reason
        })
    }
}

$totalBytes = 0L
foreach ($c in $candidates) { $totalBytes += [int64]$c.Length }

Write-Host ("      Found {0} stale/orphaned file(s) ({1:N2} MiB)." -f $candidates.Count, ($totalBytes / 1MB))

$archivedFiles = [System.Collections.Generic.List[object]]::new()
$deletedFiles = [System.Collections.Generic.List[object]]::new()
$skippedFiles = [System.Collections.Generic.List[object]]::new()

Write-Host "[4/4] Processing cleanup candidates..."
foreach ($c in $candidates) {
    $backupTarget = Join-Path $BackupDir $c.RelPath
    $actionDesc = if ($doBackup) { "Archive to '$backupTarget' and delete" } else { 'Delete without backup' }

    if ($effectiveDryRun) {
        Write-Host ("  [DRY-RUN] [{0}] {1} ({2} bytes) -> {3}" -f $c.Reason, $c.RelPath, $c.Length, $actionDesc)
        $skippedFiles.Add($c)
        continue
    }

    if ($PSCmdlet.ShouldProcess($c.FullName, $actionDesc)) {
        if ($doBackup) {
            $backupParent = Split-Path -Path $backupTarget -Parent
            if (-not (Test-Path -Path $backupParent -PathType Container)) {
                New-Item -Path $backupParent -ItemType Directory -Force | Out-Null
            }
            Copy-Item -Path $c.FullName -Destination $backupTarget -Force
            $archivedFiles.Add([PSCustomObject]@{
                RelPath    = $c.RelPath
                BackupPath = $backupTarget
                Reason     = $c.Reason
                Length     = $c.Length
            })
        }
        Remove-Item -Path $c.FullName -Force
        Write-Host ("  [CLEANED] [{0}] {1}" -f $c.Reason, $c.RelPath)
        $deletedFiles.Add($c)
    } else {
        $skippedFiles.Add($c)
    }
}

# Remove empty directories left behind (only when not dry-run and actually deleted files)
$removedDirs = [System.Collections.Generic.List[string]]::new()
if (-not $effectiveDryRun -and $deletedFiles.Count -gt 0) {
    $dirs = @(Get-ChildItem -Path $resolvedRoot -Recurse -Directory -Force | Sort-Object { $_.FullName.Length } -Descending)
    foreach ($d in $dirs) {
        $children = @(Get-ChildItem -Path $d.FullName -Force -ErrorAction SilentlyContinue)
        if ($children.Count -eq 0) {
            if ($PSCmdlet.ShouldProcess($d.FullName, 'Remove empty directory')) {
                Remove-Item -Path $d.FullName -Force
                $removedDirs.Add($d.FullName)
            }
        }
    }
}

# Create zip archive of backup directory if files were backed up
$zipPath = ''
if (-not $effectiveDryRun -and $doBackup -and $archivedFiles.Count -gt 0 -and (Test-Path -Path $BackupDir -PathType Container)) {
    $zipPath = "$BackupDir.zip"
    if (Get-Command Compress-Archive -ErrorAction SilentlyContinue) {
        Compress-Archive -Path (Join-Path $BackupDir '*') -DestinationPath $zipPath -Force
        Write-Host "Archived backup bundle: $zipPath"
    }
}

$summary = [ordered]@{
    TimestampUtc       = (Get-Date).ToUniversalTime().ToString('o')
    M3Root             = $resolvedRoot
    ManifestPath       = $ManifestPath
    ManifestFound      = $hasManifest
    DryRun             = $effectiveDryRun
    BackupEnabled      = $doBackup
    BackupDir          = if ($doBackup) { $BackupDir } else { '' }
    BackupArchiveZip   = $zipPath
    ManifestSummary    = [ordered]@{
        TotalEntries = $manifestValidation.Count
        Verified     = $verifiedCount
        Missing      = $missingCount
        HashMismatch = $mismatchCount
    }
    CandidateCount     = $candidates.Count
    CandidateBytes     = $totalBytes
    DeletedCount       = $deletedFiles.Count
    ArchivedCount      = $archivedFiles.Count
    SkippedCount       = $skippedFiles.Count
    RemovedEmptyDirs   = @($removedDirs)
    Candidates         = @($candidates)
    ManifestValidation = @($manifestValidation)
}

if ([string]::IsNullOrWhiteSpace($ReportPath) -and (-not $effectiveDryRun) -and ($archivedFiles.Count -gt 0 -or $hasManifest)) {
    if ($doBackup) {
        if (-not (Test-Path -Path $BackupDir -PathType Container)) {
            New-Item -Path $BackupDir -ItemType Directory -Force | Out-Null
        }
        $ReportPath = Join-Path $BackupDir 'cleanup_report.json'
    }
}

if (-not [string]::IsNullOrWhiteSpace($ReportPath) -and (-not $effectiveDryRun)) {
    $reportParent = Split-Path -Path $ReportPath -Parent
    if (-not [string]::IsNullOrWhiteSpace($reportParent) -and -not (Test-Path -Path $reportParent -PathType Container)) {
        New-Item -Path $reportParent -ItemType Directory -Force | Out-Null
    }
    $summary | ConvertTo-Json -Depth 8 | Set-Content -Path $ReportPath -Encoding UTF8
    Write-Host "Wrote cleanup report: $ReportPath"
}

$summary | ConvertTo-Json -Depth 6
