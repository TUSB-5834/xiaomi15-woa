<#
.SYNOPSIS
    Manages qcdxkm8750.sys (.98+) registry feature gates under
    HKLM:\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters.

.DESCRIPTION
    Safely inspects, toggles, and rolls back the 5 M3 KMD registry gates read via
    QcdxReadServiceDwordParam in qcdx_miniport.c:
      - EnableDirectFlipMpo  (0 = off, 1 = DirectFlip, 2 = DirectFlip + 2-plane MPO)
      - EnableMultiNode      (0 = 2 nodes, 1 = 4 nodes: 3D/Paging/Compute/VideoProc)
      - EnableNativeGpuFence (0 = off, 1 = WDDM 3.2 NativeGpuFence enabled)
      - EnableGgpmCounters   (0 = .97 parity, 1 = GGPM escapes 0x10000005..0x1000000A)
      - EnableLtpoVrr        (0 = static/idle LTPO, 1 = VirtualRefreshRateSupport + DRR/VRR)

    Exports a .reg backup before any modification and prints safe Write-VolumeCache C
    and manual reboot instructions. NEVER triggers an automatic reboot.
#>
[CmdletBinding(DefaultParameterSetName = 'Status', SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [Parameter(ParameterSetName = 'SetFeature', Mandatory = $true)]
    [ValidateSet('DirectFlipMpo', 'MultiNode', 'NativeGpuFence', 'GgpmCounters', 'LtpoVrr', 'All')]
    [string]$Feature,

    [Parameter(ParameterSetName = 'SetFeature', Mandatory = $true)]
    [ValidateRange(0, 2)]
    [int]$Value,

    [Parameter(ParameterSetName = 'Status')]
    [switch]$Status,

    [Parameter(ParameterSetName = 'RollbackAll', Mandatory = $true)]
    [switch]$RollbackAll,

    [string]$BackupDir = 'C:\Dada\M3\reg_backups',

    [switch]$DryRun,

    [switch]$Json
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$RegKeyPsPath = 'HKLM:\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters'
$RegKeyWinPath = 'HKLM\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters'

$FeatureCatalog = @(
    [ordered]@{
        Feature      = 'DirectFlipMpo'
        RegName      = 'EnableDirectFlipMpo'
        MinValue     = 0
        MaxValue     = 2
        DefaultValue = 0
        Description  = '0=off (.97 1-plane), 1=DirectFlip, 2=DirectFlip + 2-plane hardware MPO'
    },
    [ordered]@{
        Feature      = 'MultiNode'
        RegName      = 'EnableMultiNode'
        MinValue     = 0
        MaxValue     = 1
        DefaultValue = 0
        Description  = '0=2 nodes (3D+Paging), 1=4 nodes (3D+Paging+Compute+VideoProcessing)'
    },
    [ordered]@{
        Feature      = 'NativeGpuFence'
        RegName      = 'EnableNativeGpuFence'
        MinValue     = 0
        MaxValue     = 1
        DefaultValue = 0
        Description  = '0=off (ALWAYS_OFF), 1=WDDM 3.2 NativeGpuFence enabled'
    },
    [ordered]@{
        Feature      = 'GgpmCounters'
        RegName      = 'EnableGgpmCounters'
        MinValue     = 0
        MaxValue     = 1
        DefaultValue = 0
        Description  = '0=.97 parity (0x10000002..0x10000004), 1=enable 0x10000005..0x1000000A'
    },
    [ordered]@{
        Feature      = 'LtpoVrr'
        RegName      = 'EnableLtpoVrr'
        MinValue     = 0
        MaxValue     = 1
        DefaultValue = 0
        Description  = '0=.97 idle LTPO, 1=VirtualRefreshRateSupport + dynamic 60/120Hz DRR/VRR'
    }
)

$ContextRegNames = @(
    'ChipIdOverride',
    'ChipRevIdOverride',
    'EnableUnifiedDisplay',
    'EnableDpuDirectScanout',
    'EnableDpuUbwc',
    'EnableLtpoIdle',
    'LtpoIdleHz',
    'EnableDirectSubmit',
    'EnableWddm32HwSched'
)

function Get-FeatureGateStatus {
    $keyExists = Test-Path -Path $RegKeyPsPath
    $props = $null
    if ($keyExists) {
        $props = Get-ItemProperty -Path $RegKeyPsPath -ErrorAction SilentlyContinue
    }

    $rows = [System.Collections.Generic.List[object]]::new()
    foreach ($spec in $FeatureCatalog) {
        $present = $false
        $rawVal = $null
        $effectiveVal = $spec.DefaultValue
        if ($null -ne $props) {
            $p = $props.PSObject.Properties[$spec.RegName]
            if ($null -ne $p) {
                $present = $true
                $rawVal = [int]$p.Value
                $effectiveVal = $rawVal
            }
        }
        $rows.Add([PSCustomObject]@{
            Feature        = $spec.Feature
            RegistryName   = $spec.RegName
            Present        = $present
            ConfiguredRaw  = if ($present) { $rawVal } else { '<absent>' }
            EffectiveValue = $effectiveVal
            AllowedRange   = "$($spec.MinValue)..$($spec.MaxValue)"
            Description    = $spec.Description
        })
    }
    return $rows
}

function Get-ContextParamStatus {
    $keyExists = Test-Path -Path $RegKeyPsPath
    $props = $null
    if ($keyExists) {
        $props = Get-ItemProperty -Path $RegKeyPsPath -ErrorAction SilentlyContinue
    }
    $ctx = [ordered]@{}
    foreach ($name in $ContextRegNames) {
        if ($null -ne $props -and $null -ne $props.PSObject.Properties[$name]) {
            $ctx[$name] = $props.PSObject.Properties[$name].Value
        } else {
            $ctx[$name] = '<absent>'
        }
    }
    return $ctx
}

function Export-RegistryBackup {
    param(
        [Parameter(Mandatory = $true)][string]$TargetDir,
        [Parameter(Mandatory = $true)][string]$Tag
    )
    if (-not (Test-Path -Path $RegKeyPsPath)) {
        Write-Warning "Registry key $RegKeyWinPath does not exist yet; skipping .reg export."
        return ''
    }
    if (-not (Test-Path -Path $TargetDir -PathType Container)) {
        New-Item -Path $TargetDir -ItemType Directory -Force | Out-Null
    }
    $ts = Get-Date -Format 'yyyyMMdd_HHmmss'
    $regOut = Join-Path $TargetDir "qcdxkm8750_params_${Tag}_${ts}.reg"
    $null = & reg.exe export $RegKeyWinPath $regOut /y 2>&1
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -Path $regOut -PathType Leaf)) {
        throw "Failed to export registry backup via reg.exe (exit=$LASTEXITCODE): $regOut"
    }
    return $regOut
}

function Write-ManualRestartGuidance {
    param([string]$BackupRegFile)
    Write-Host ''
    Write-Host '=== Safe Flush & Manual Restart Instructions (NO auto-reboot performed) ===' -ForegroundColor Cyan
    if (-not [string]::IsNullOrWhiteSpace($BackupRegFile)) {
        Write-Host ("  Registry backup : {0}" -f $BackupRegFile)
        Write-Host ("  Restore backup  : reg import `"{0}`"" -f $BackupRegFile)
    }
    Write-Host '  1. Flush NTFS volume cache before rebooting:'
    Write-Host '       Write-VolumeCache C'
    Write-Host '  2. Apply changes manually (pick one):'
    Write-Host '       - Full clean reboot (recommended for MultiNode / NativeGpuFence / DirectFlipMpo):'
    Write-Host '           Manually restart Windows from Start Menu or elevated prompt after Write-VolumeCache C.'
    Write-Host '       - Or restart display adapter device only (for quick escape/gate re-read):'
    Write-Host '           Get-PnpDevice -Class Display | ForEach-Object { pnputil /restart-device $_.InstanceId }'
    Write-Host '  3. Re-verify active state after restart:'
    Write-Host '       .\m3_feature_toggle.ps1 -Status'
    Write-Host '       C:\Dada\M3\vulkan\QcdxTraceDump.exe'
}

$effectiveDryRun = $DryRun.IsPresent -or $WhatIfPreference
$mode = $PSCmdlet.ParameterSetName

if ($mode -eq 'Status') {
    $rows = Get-FeatureGateStatus
    $ctx = Get-ContextParamStatus
    if ($Json.IsPresent) {
        [ordered]@{
            RegistryKey     = $RegKeyWinPath
            KeyExists       = (Test-Path -Path $RegKeyPsPath)
            FeatureGates    = @($rows)
            ContextParams   = $ctx
        } | ConvertTo-Json -Depth 6
    } else {
        Write-Host "Registry Key: $RegKeyWinPath (Exists=$(Test-Path -Path $RegKeyPsPath))"
        $rows | Format-Table Feature, RegistryName, Present, ConfiguredRaw, EffectiveValue, AllowedRange -AutoSize | Out-Host
        Write-Host 'Context Parameters:'
        foreach ($k in $ctx.Keys) {
            Write-Host ("  {0,-24} = {1}" -f $k, $ctx[$k])
        }
    }
    return
}

# Build requested mutations and validate ranges strictly
$targets = [System.Collections.Generic.List[object]]::new()

if ($mode -eq 'RollbackAll') {
    foreach ($spec in $FeatureCatalog) {
        $targets.Add([PSCustomObject]@{
            Feature  = $spec.Feature
            RegName  = $spec.RegName
            NewValue = 0
        })
    }
} elseif ($mode -eq 'SetFeature') {
    if ($Feature -eq 'All') {
        if ($Value -gt 1) {
            throw "Value $Value is invalid for -Feature All. Only DirectFlipMpo supports 2; other gates accept 0..1. Set DirectFlipMpo separately."
        }
        foreach ($spec in $FeatureCatalog) {
            $targets.Add([PSCustomObject]@{
                Feature  = $spec.Feature
                RegName  = $spec.RegName
                NewValue = $Value
            })
        }
    } else {
        $spec = $FeatureCatalog | Where-Object { $_.Feature -eq $Feature } | Select-Object -First 1
        if ($null -eq $spec) {
            throw "Unknown feature: $Feature"
        }
        if ($Value -lt $spec.MinValue -or $Value -gt $spec.MaxValue) {
            throw "Invalid value $Value for $Feature ($($spec.RegName)). Allowed range is $($spec.MinValue)..$($spec.MaxValue)."
        }
        $targets.Add([PSCustomObject]@{
            Feature  = $spec.Feature
            RegName  = $spec.RegName
            NewValue = $Value
        })
    }
}

$beforeRows = Get-FeatureGateStatus
$backupFile = ''
$tag = if ($mode -eq 'RollbackAll') { 'rollback_all' } else { "set_$($Feature.ToLowerInvariant())_$Value" }

if ($effectiveDryRun) {
    Write-Host "[DRY-RUN] Target registry key: $RegKeyWinPath"
    Write-Host "[DRY-RUN] Would export .reg backup into: $BackupDir"
    foreach ($t in $targets) {
        Write-Host ("  [DRY-RUN] Set DWORD {0} = {1}" -f $t.RegName, $t.NewValue)
    }
    if ($Json.IsPresent) {
        [ordered]@{
            DryRun      = $true
            Mode        = $mode
            RegistryKey = $RegKeyWinPath
            PlannedSets = @($targets)
            Before      = @($beforeRows)
        } | ConvertTo-Json -Depth 6
    }
    return
}

# Verify elevation when performing actual HKLM writes
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Administrator privileges are required to modify HKLM:\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters. Re-run in an elevated PowerShell session (or use -Status / -DryRun).'
}

$summaryAction = if ($mode -eq 'RollbackAll') { 'Rollback all 5 feature gates to 0' } else { "Set $Feature to $Value" }
if (-not $PSCmdlet.ShouldProcess($RegKeyWinPath, $summaryAction)) {
    return
}

$backupFile = Export-RegistryBackup -TargetDir $BackupDir -Tag $tag

if (-not (Test-Path -Path $RegKeyPsPath)) {
    New-Item -Path $RegKeyPsPath -Force | Out-Null
}

foreach ($t in $targets) {
    New-ItemProperty -Path $RegKeyPsPath -Name $t.RegName -Value ([int]$t.NewValue) -PropertyType DWord -Force | Out-Null
    Write-Host ("  [SET] {0} = {1} (REG_DWORD)" -f $t.RegName, $t.NewValue)
}

$afterRows = Get-FeatureGateStatus

if ($Json.IsPresent) {
    [ordered]@{
        DryRun       = $false
        Mode         = $mode
        RegistryKey  = $RegKeyWinPath
        BackupReg    = $backupFile
        Changes      = @($targets)
        After        = @($afterRows)
        RebootIssued = $false
    } | ConvertTo-Json -Depth 6
} else {
    Write-Host ''
    Write-Host 'Updated Feature Gates:'
    $afterRows | Format-Table Feature, RegistryName, Present, ConfiguredRaw, EffectiveValue, AllowedRange -AutoSize | Out-Host
    Write-ManualRestartGuidance -BackupRegFile $backupFile
}
