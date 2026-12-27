<#
.SYNOPSIS
    Automated multi-run A/B Vulkan benchmark harness comparing 141.0 vs 181.0
    for Xiaomi 15 (dada / SM8750 / Adreno 830) on Windows 11 ARM64.

.DESCRIPTION
    Compares:
      - 141.0 Vulkan: qcvkarm64xum.dll + qcvkarm64xcompiler.dll (+ optional 141 companions)
      - 181.0 Vulkan: qcvkarm64xum.dll + qcvkarm64xcompiler.dll + qcgpuarm64xcompilercore.DLL + proxies
    Runs furmark-vk 720p (and optional 3DMark Time Spy if installed/configured)
    across multiple alternating iterations, capturing:
      - FPS (min / median / max / avg / score)
      - GPU frequency, utilization, temperature, power, and counters via vulkan\QcdxGpuMon.exe
      - Pre/post KMD trace & DPU flip snapshots via vulkan\QcdxTraceDump.exe
    Exports per-run CSV, summary CSV, and complete JSON report.
    Uses try { ... } finally { ... } to guarantee restoring baseline files on exit or interrupt.
#>
[CmdletBinding()]
param(
    [string]$M3Root = 'C:\Dada\M3',

    [string]$VulkanDir = '',

    [string]$Dir141 = '',

    [string]$Dir181 = '',

    [string]$FurMarkExe = '',

    [string]$FurMarkArgs = '--demo furmark-vk --width 1280 --height 720 --benchmark --max-time 15000 --no-score-box',

    [switch]$IncludeTimeSpy,

    [string]$TimeSpyExe = '',

    [string]$TimeSpyDefinition = 'timespy.3dmdef',

    [ValidateRange(1, 20)]
    [int]$Runs = 3,

    [ValidateRange(0, 5)]
    [int]$WarmupRuns = 1,

    [ValidateRange(0, 120)]
    [int]$CooldownSeconds = 5,

    [ValidateRange(100, 5000)]
    [int]$GpuMonIntervalMs = 500,

    [ValidateRange(30, 1800)]
    [int]$BenchmarkTimeoutSeconds = 180,

    [ValidateSet('ABAB', 'AABB', 'BABA')]
    [string]$Order = 'ABAB',

    [string]$OutputDir = '',

    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Get-Median {
    param([double[]]$Values)
    if ($null -eq $Values -or $Values.Count -eq 0) { return $null }
    $sorted = @($Values | Sort-Object)
    $n = $sorted.Count
    if (($n % 2) -eq 1) {
        return [double]$sorted[[int](($n - 1) / 2)]
    } else {
        return ([double]$sorted[($n / 2) - 1] + [double]$sorted[$n / 2]) / 2.0
    }
}

function Get-StatsSummary {
    param([double[]]$Values)
    $clean = @($Values | Where-Object { $null -ne $_ -and -not [double]::IsNaN($_) })
    if ($clean.Count -eq 0) {
        return [ordered]@{
            Count  = 0
            Min    = $null
            Median = $null
            Max    = $null
            Mean   = $null
        }
    }
    $m = $clean | Measure-Object -Minimum -Maximum -Average
    return [ordered]@{
        Count  = $clean.Count
        Min    = [Math]::Round([double]$m.Minimum, 2)
        Median = [Math]::Round((Get-Median -Values $clean), 2)
        Max    = [Math]::Round([double]$m.Maximum, 2)
        Mean   = [Math]::Round([double]$m.Average, 2)
    }
}

function Resolve-BenchmarkExe {
    param(
        [string]$ExplicitPath,
        [string[]]$CandidateNames,
        [string[]]$SearchDirs
    )
    if (-not [string]::IsNullOrWhiteSpace($ExplicitPath)) {
        if (Test-Path -Path $ExplicitPath -PathType Leaf) {
            return (Resolve-Path -Path $ExplicitPath).Path
        }
        return ''
    }
    foreach ($name in $CandidateNames) {
        $cmd = Get-Command -Name $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) {
            return $cmd.Source
        }
    }
    foreach ($dir in $SearchDirs) {
        if (-not (Test-Path -Path $dir -PathType Container)) { continue }
        foreach ($name in $CandidateNames) {
            $p = Join-Path $dir $name
            if (Test-Path -Path $p -PathType Leaf) {
                return $p
            }
        }
    }
    return ''
}

function Parse-TraceDumpOutput {
    param([string]$Text)
    $res = [ordered]@{
        RawOk           = $false
        GpuOnline       = $null
        GpuFreqMHz      = $null
        ActiveChipRevId = ''
        LastFailed      = ''
        GpuFault        = ''
        TotalEvents     = $null
        QueryCount      = $null
        EscapeCount     = $null
        AllocCount      = $null
        CtxCount        = $null
        SubmitCount     = $null
        FaultCount      = $null
        DpuEnabled      = $null
        DpuUbwcEnabled  = $null
        QueuedFlips     = $null
        AppliedFlips    = $null
        UbwcFlips       = $null
        GopFallbacks    = $null
        DirectFlips     = $null
        MpoFlips        = $null
    }
    if ([string]::IsNullOrWhiteSpace($Text)) { return $res }
    if ($Text -match 'qcdxkm8750 TRACE DUMP OK') {
        $res.RawOk = $true
    }
    if ($Text -match 'gpuOnline=(\d+)') { $res.GpuOnline = [int]$Matches[1] }
    if ($Text -match 'gpuFreqMHz=(\d+)') { $res.GpuFreqMHz = [int]$Matches[1] }
    if ($Text -match 'activeChipRevId=(0x[0-9A-Fa-f]+)') { $res.ActiveChipRevId = $Matches[1] }
    if ($Text -match 'lastFailed=(0x[0-9A-Fa-f]+)') { $res.LastFailed = $Matches[1] }
    if ($Text -match 'gpuFault=(0x[0-9A-Fa-f]+)') { $res.GpuFault = $Matches[1] }
    if ($Text -match 'counts:\s+total=(\d+)\s+query=(\d+)\s+escape=(\d+)\s+alloc=(\d+)\s+ctx=(\d+)\s+submit=(\d+)\s+fault=(\d+)') {
        $res.TotalEvents = [int64]$Matches[1]
        $res.QueryCount  = [int64]$Matches[2]
        $res.EscapeCount = [int64]$Matches[3]
        $res.AllocCount  = [int64]$Matches[4]
        $res.CtxCount    = [int64]$Matches[5]
        $res.SubmitCount = [int64]$Matches[6]
        $res.FaultCount  = [int64]$Matches[7]
    }
    if ($Text -match 'DPU:\s+enabled=(\d+)\s+ubwc=(\d+)') {
        $res.DpuEnabled = [int]$Matches[1]
        $res.DpuUbwcEnabled = [int]$Matches[2]
    }
    if ($Text -match '(?m)^[^\r\n]*DPU flips:([^\r\n]+)') {
        $dpuFlipsLine = $Matches[1]
        if ($dpuFlipsLine -match 'queued=(\d+)') { $res.QueuedFlips = [int64]$Matches[1] }
        if ($dpuFlipsLine -match 'applied=(\d+)') { $res.AppliedFlips = [int64]$Matches[1] }
        if ($dpuFlipsLine -match 'ubwcFlips=(\d+)') { $res.UbwcFlips = [int64]$Matches[1] }
        if ($dpuFlipsLine -match 'gopFallbacks=(\d+)') { $res.GopFallbacks = [int64]$Matches[1] }
        if ($dpuFlipsLine -match 'directFlips=(\d+)') { $res.DirectFlips = [int64]$Matches[1] }
        if ($dpuFlipsLine -match 'mpoFlips=(\d+)') { $res.MpoFlips = [int64]$Matches[1] }
    }
    if ($null -eq $res.DirectFlips -and $Text -match 'directFlips=(\d+)') { $res.DirectFlips = [int64]$Matches[1] }
    if ($null -eq $res.MpoFlips -and $Text -match 'mpoFlips=(\d+)') { $res.MpoFlips = [int64]$Matches[1] }
    return $res
}

function Parse-GpuMonLog {
    param([string]$LogPath)
    $freqs = [System.Collections.Generic.List[double]]::new()
    $utils = [System.Collections.Generic.List[double]]::new()
    $temps = [System.Collections.Generic.List[double]]::new()
    $watts = [System.Collections.Generic.List[double]]::new()
    $subs  = [System.Collections.Generic.List[double]]::new()
    $flips = [System.Collections.Generic.List[double]]::new()
    $maxFault = 0

    if (Test-Path -Path $LogPath -PathType Leaf) {
        $lines = Get-Content -Path $LogPath -ErrorAction SilentlyContinue
        foreach ($line in $lines) {
            $trimmed = $line.Trim()
            # Format from qcdx_gpu_mon.c:
            # HH:MM:SS  ON/OFF  1100MHz  100%  ThL  GpuT  CpuT  BatT  BattW  Sub/s  Flp/s  TE_Hz  Mode  Flt
            if ($trimmed -match '^\d{2}:\d{2}:\d{2}\s+(ON|OFF)\s+(\d+)MHz\s+(\d+)%\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\d+)\s+([0-9.]+)\s+(\S+)\s+(\S+)\s+(\d+)$') {
                $mFreq  = [double]$Matches[2]
                $mUtil  = [double]$Matches[3]
                $mGpuT  = $Matches[5]
                $mBattW = $Matches[8]
                $mSubs  = [double]$Matches[9]
                $mFlips = [double]$Matches[10]
                $mFlt   = [int]$Matches[13]

                $freqs.Add($mFreq)
                $utils.Add($mUtil)
                if ($mGpuT -match '^([0-9.]+)C$') { $temps.Add([double]$Matches[1]) }
                if ($mBattW -match '^([+-]?[0-9.]+)W$') { $watts.Add([Math]::Abs([double]$Matches[1])) }
                $subs.Add($mSubs)
                $flips.Add($mFlips)
                if ($mFlt -gt $maxFault) { $maxFault = $mFlt }
            }
        }
    }

    return [ordered]@{
        SampleCount   = $freqs.Count
        FreqMHz       = Get-StatsSummary -Values $freqs.ToArray()
        GpuUtilPct    = Get-StatsSummary -Values $utils.ToArray()
        GpuTempC      = Get-StatsSummary -Values $temps.ToArray()
        PowerWatts    = Get-StatsSummary -Values $watts.ToArray()
        SubmitsPerSec = Get-StatsSummary -Values $subs.ToArray()
        FlipsPerSec   = Get-StatsSummary -Values $flips.ToArray()
        MaxFaultCount = $maxFault
    }
}

function Parse-FurMarkMetrics {
    param(
        [string]$StdoutText,
        [string]$StderrText,
        [string]$WorkDir,
        [datetime]$RunStartUtc
    )
    $combined = ($StdoutText + "`n" + $StderrText)
    $fpsMin = $null
    $fpsAvg = $null
    $fpsMax = $null
    $score  = $null
    $frames = $null

    if ($combined -match '(?i)FPS[^0-9]*min[:=\s]+([0-9]+(?:\.[0-9]+)?)') { $fpsMin = [double]$Matches[1] }
    if ($combined -match '(?i)(?:avg|average|median)[:=\s]+([0-9]+(?:\.[0-9]+)?)') { $fpsAvg = [double]$Matches[1] }
    if ($combined -match '(?i)max[:=\s]+([0-9]+(?:\.[0-9]+)?)') { $fpsMax = [double]$Matches[1] }
    if ($combined -match '(?i)score[:=\s]+([0-9]+(?:\.[0-9]+)?)') { $score = [double]$Matches[1] }
    if ($combined -match '(?i)frames[:=\s]+([0-9]+)') { $frames = [int]$Matches[1] }

    # Also inspect FurMark 2 CSV/score files created during the run
    if (Test-Path -Path $WorkDir -PathType Container) {
        $csvFiles = @(Get-ChildItem -Path $WorkDir -Filter '*score*.csv' -File -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTimeUtc -ge $RunStartUtc.AddSeconds(-2) } |
            Sort-Object LastWriteTimeUtc -Descending)
        if ($csvFiles.Count -gt 0) {
            $lastLine = Get-Content -Path $csvFiles[0].FullName -Tail 1 -ErrorAction SilentlyContinue
            if (-not [string]::IsNullOrWhiteSpace($lastLine)) {
                if ($null -eq $fpsAvg -and $lastLine -match '([0-9]+(?:\.[0-9]+)?)\s*fps') {
                    $fpsAvg = [double]$Matches[1]
                }
                if ($null -eq $score -and $lastLine -match '(?i)score[,;:\s]+([0-9]+)') {
                    $score = [double]$Matches[1]
                }
            }
        }
    }

    if ($null -eq $fpsAvg -and ($combined -match '([0-9]+(?:\.[0-9]+)?)\s*FPS')) {
        $fpsAvg = [double]$Matches[1]
    }

    return [ordered]@{
        FpsMin = $fpsMin
        FpsAvg = $fpsAvg
        FpsMax = $fpsMax
        Score  = $score
        Frames = $frames
    }
}

function Parse-TimeSpyXmlMetrics {
    param([string]$OutXmlPath)
    $score = $null
    $gfxScore = $null
    $gt1Fps = $null
    $gt2Fps = $null
    if (Test-Path -Path $OutXmlPath -PathType Leaf) {
        try {
            [xml]$xml = Get-Content -Path $OutXmlPath -Raw -Encoding UTF8
            $resNode = $xml.SelectSingleNode('//result')
            if ($null -ne $resNode) {
                $sNode = $resNode.SelectSingleNode('TimeSpyOverallScore|overallscore')
                if ($null -ne $sNode -and $sNode.InnerText -match '^[0-9.]+$') { $score = [double]$sNode.InnerText }
                $gNode = $resNode.SelectSingleNode('TimeSpyGraphicsScore|graphicsscore')
                if ($null -ne $gNode -and $gNode.InnerText -match '^[0-9.]+$') { $gfxScore = [double]$gNode.InnerText }
                $f1 = $resNode.SelectSingleNode('TimeSpyGraphicsTest1Fps|TimeSpyGraphicsTest1')
                if ($null -ne $f1 -and $f1.InnerText -match '^[0-9.]+$') { $gt1Fps = [double]$f1.InnerText }
                $f2 = $resNode.SelectSingleNode('TimeSpyGraphicsTest2Fps|TimeSpyGraphicsTest2')
                if ($null -ne $f2 -and $f2.InnerText -match '^[0-9.]+$') { $gt2Fps = [double]$f2.InnerText }
            }
        } catch {
            Write-Warning "Failed to parse 3DMark XML output at ${OutXmlPath}: $($_.Exception.Message)"
        }
    }
    return [ordered]@{
        OverallScore  = $score
        GraphicsScore = $gfxScore
        Gt1Fps        = $gt1Fps
        Gt2Fps        = $gt2Fps
    }
}

function Deploy-VulkanVariant {
    param(
        [string]$VariantName,
        [string]$SourceDir,
        [string]$TargetVulkanDir,
        [string[]]$RequiredFiles,
        [string[]]$OptionalFiles,
        [switch]$DryRunMode
    )
    foreach ($req in $RequiredFiles) {
        $srcFile = Join-Path $SourceDir $req
        if (-not (Test-Path -Path $srcFile -PathType Leaf)) {
            throw "Variant '$VariantName' missing required file '$req' in '$SourceDir'"
        }
    }
    foreach ($fileName in ($RequiredFiles + $OptionalFiles)) {
        $srcFile = Join-Path $SourceDir $fileName
        $dstFile = Join-Path $TargetVulkanDir $fileName
        if (Test-Path -Path $srcFile -PathType Leaf) {
            if ($DryRunMode) {
                Write-Host "    [DRY-RUN] Copy $srcFile -> $dstFile"
            } else {
                Copy-Item -Path $srcFile -Destination $dstFile -Force
            }
        } elseif ($fileName -eq 'qcgpuarm64xcompilercore_qcom.DLL' -and (Test-Path -Path $dstFile -PathType Leaf)) {
            if ($DryRunMode) {
                Write-Host "    [DRY-RUN] Remove stale $dstFile (absent in $VariantName)"
            } else {
                Remove-Item -Path $dstFile -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

if ([string]::IsNullOrWhiteSpace($VulkanDir)) {
    $VulkanDir = Join-Path $M3Root 'vulkan'
}
if (-not (Test-Path -Path $VulkanDir -PathType Container)) {
    throw "Vulkan directory not found: $VulkanDir"
}

$TraceExe = Join-Path $VulkanDir 'QcdxTraceDump.exe'
$GpuMonExe = Join-Path $VulkanDir 'QcdxGpuMon.exe'
$IcdJson = Join-Path $VulkanDir 'qcvk_icd_arm64x.json'

foreach ($tool in @($TraceExe, $GpuMonExe, $IcdJson)) {
    if (-not (Test-Path -Path $tool -PathType Leaf)) {
        throw "Required M3 Vulkan tool/config missing: $tool"
    }
}

if ([string]::IsNullOrWhiteSpace($Dir141)) {
    $cand141 = @(
        (Join-Path (Join-Path $M3Root 'ab_sources') '141'),
        'C:\Dada\M3_141\vulkan',
        'C:\Dada\M3_97\vulkan'
    )
    foreach ($c in $cand141) {
        if (Test-Path -Path $c -PathType Container) { $Dir141 = $c; break }
    }
}
if ([string]::IsNullOrWhiteSpace($Dir181)) {
    $cand181 = @(
        (Join-Path (Join-Path $M3Root 'ab_sources') '181'),
        $VulkanDir
    )
    foreach ($c in $cand181) {
        if (Test-Path -Path $c -PathType Container) { $Dir181 = $c; break }
    }
}

if ([string]::IsNullOrWhiteSpace($Dir141) -or -not (Test-Path -Path $Dir141 -PathType Container)) {
    throw "141.0 Vulkan source directory not found. Pass -Dir141 <path> containing qcvkarm64xum.dll and qcvkarm64xcompiler.dll."
}
if ([string]::IsNullOrWhiteSpace($Dir181) -or -not (Test-Path -Path $Dir181 -PathType Container)) {
    throw "181.0 Vulkan source directory not found. Pass -Dir181 <path> containing qcvkarm64xum.dll, qcvkarm64xcompiler.dll, qcgpuarm64xcompilercore.DLL, and proxies."
}

$resolvedFurMark = Resolve-BenchmarkExe -ExplicitPath $FurMarkExe `
    -CandidateNames @('furmark.exe', 'FurMark.exe', 'furmark2.exe') `
    -SearchDirs @(
        'C:\Dada\Bench\FurMark2',
        'C:\Tools\FurMark2',
        'C:\Program Files\Geeks3D\FurMark2',
        'C:\Program Files (x86)\Geeks3D\FurMark2'
    )

$resolvedTimeSpy = ''
if ($IncludeTimeSpy.IsPresent -or -not [string]::IsNullOrWhiteSpace($TimeSpyExe)) {
    $resolvedTimeSpy = Resolve-BenchmarkExe -ExplicitPath $TimeSpyExe `
        -CandidateNames @('3DMarkCmd.exe') `
        -SearchDirs @(
            'C:\Program Files\UL\3DMark',
            'C:\Program Files (x86)\Steam\steamapps\common\3DMark',
            'C:\Dada\Bench\3DMark'
        )
    if ([string]::IsNullOrWhiteSpace($resolvedTimeSpy)) {
        Write-Warning '3DMark Time Spy requested, but 3DMarkCmd.exe was not found; skipping Time Spy suite.'
    }
}

if ([string]::IsNullOrWhiteSpace($resolvedFurMark) -and [string]::IsNullOrWhiteSpace($resolvedTimeSpy) -and (-not $DryRun.IsPresent)) {
    throw 'Neither FurMark (furmark.exe) nor 3DMarkCmd.exe was found. Pass -FurMarkExe <path> (or -DryRun to inspect plan).'
}

$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss'
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path (Join-Path $M3Root 'bench_results') "ab_vulkan_$timestamp"
}

$LogsDir = Join-Path $OutputDir 'logs'
$BaselineBackupDir = Join-Path $OutputDir '_baseline_vulkan_backup'

$managedFiles = @(
    'qcvkarm64xum.dll',
    'qcvkarm64xcompiler.dll',
    'qcgpuarm64xcompilercore.DLL',
    'qcgpuarm64xcompilercore_qcom.DLL',
    'adreno_utils.dll',
    'libgsluser.dll',
    'libgsluser_qcom.dll',
    'qcdx_vk_layer_arm64.dll',
    'qcdx_vk_layer_arm64.json',
    'qcvk_icd_arm64x.json',
    'vulkan-1.dll'
)

$req141 = @('qcvkarm64xum.dll', 'qcvkarm64xcompiler.dll')
$opt141 = @('adreno_utils.dll', 'libgsluser.dll', 'libgsluser_qcom.dll', 'qcgpuarm64xcompilercore.DLL', 'qcgpuarm64xcompilercore_qcom.DLL', 'vulkan-1.dll')

$req181 = @('qcvkarm64xum.dll', 'qcvkarm64xcompiler.dll', 'qcgpuarm64xcompilercore.DLL', 'libgsluser.dll', 'libgsluser_qcom.dll')
$opt181 = @('adreno_utils.dll', 'qcgpuarm64xcompilercore_qcom.DLL', 'qcdx_vk_layer_arm64.dll', 'qcdx_vk_layer_arm64.json', 'vulkan-1.dll')

# Snapshot Dir181 into a local staging folder if Dir181 points directly to live $VulkanDir
$effectiveDir141 = (Resolve-Path -Path $Dir141).Path
$effectiveDir181 = (Resolve-Path -Path $Dir181).Path
$dir181SameAsLive = ($effectiveDir181.TrimEnd('\').ToLowerInvariant() -eq $VulkanDir.TrimEnd('\').ToLowerInvariant())

# Build execution schedule: warmup runs followed by measured runs
$schedule = [System.Collections.Generic.List[object]]::new()
$variants = switch ($Order) {
    'ABAB' { @('141.0', '181.0') }
    'BABA' { @('181.0', '141.0') }
    'AABB' { @('141.0', '181.0') }
}

if ($WarmupRuns -gt 0) {
    for ($w = 1; $w -le $WarmupRuns; $w++) {
        foreach ($v in $variants) {
            $schedule.Add([PSCustomObject]@{ Variant = $v; IsWarmup = $true; Iteration = $w })
        }
    }
}

if ($Order -eq 'AABB') {
    foreach ($v in $variants) {
        for ($r = 1; $r -le $Runs; $r++) {
            $schedule.Add([PSCustomObject]@{ Variant = $v; IsWarmup = $false; Iteration = $r })
        }
    }
} else {
    for ($r = 1; $r -le $Runs; $r++) {
        foreach ($v in $variants) {
            $schedule.Add([PSCustomObject]@{ Variant = $v; IsWarmup = $false; Iteration = $r })
        }
    }
}

Write-Host '=== M3 A/B Vulkan Benchmark Harness ==='
Write-Host "  VulkanDir  : $VulkanDir"
Write-Host "  141.0 Src  : $effectiveDir141"
Write-Host "  181.0 Src  : $effectiveDir181"
Write-Host "  FurMark    : $(if ($resolvedFurMark) { $resolvedFurMark } else { '<not found>' })"
Write-Host "  TimeSpy    : $(if ($resolvedTimeSpy) { $resolvedTimeSpy } else { '<skipped>' })"
Write-Host "  Order/Runs : $Order | Warmup=$WarmupRuns | Measured=$Runs per variant"
Write-Host "  OutputDir  : $OutputDir"

$oldDriverFiles = $env:VK_DRIVER_FILES
$oldIcd = $env:VK_ICD_FILENAMES
$oldPath = $env:PATH
$baselineSaved = $false
$activeGpuMonProc = $null

$runRecords = [System.Collections.Generic.List[object]]::new()

try {
    if (-not $DryRun.IsPresent) {
        New-Item -Path $OutputDir -ItemType Directory -Force | Out-Null
        New-Item -Path $LogsDir -ItemType Directory -Force | Out-Null
        New-Item -Path $BaselineBackupDir -ItemType Directory -Force | Out-Null

        Write-Host "[Init] Backing up baseline Vulkan files to $BaselineBackupDir..."
        foreach ($fn in $managedFiles) {
            $src = Join-Path $VulkanDir $fn
            if (Test-Path -Path $src -PathType Leaf) {
                Copy-Item -Path $src -Destination (Join-Path $BaselineBackupDir $fn) -Force
            }
        }
        $baselineSaved = $true
        if ($dir181SameAsLive) {
            $effectiveDir181 = $BaselineBackupDir
        }
    } else {
        Write-Host '[DRY-RUN] Skipping filesystem writes and live benchmark execution.'
        foreach ($step in $schedule) {
            $tag = if ($step.IsWarmup) { 'WARMUP' } else { 'BENCH ' }
            Write-Host ("  [DRY-RUN] {0} Variant={1} Iter={2}" -f $tag, $step.Variant, $step.Iteration)
            if ($step.Variant -eq '141.0') {
                Deploy-VulkanVariant -VariantName '141.0' -SourceDir $effectiveDir141 -TargetVulkanDir $VulkanDir -RequiredFiles $req141 -OptionalFiles $opt141 -DryRunMode
            } else {
                Deploy-VulkanVariant -VariantName '181.0' -SourceDir $effectiveDir181 -TargetVulkanDir $VulkanDir -RequiredFiles $req181 -OptionalFiles $opt181 -DryRunMode
            }
        }
        return
    }

    $env:VK_DRIVER_FILES = $IcdJson
    $env:VK_ICD_FILENAMES = $IcdJson
    $env:PATH = "$VulkanDir;$oldPath"

    $stepIdx = 0
    foreach ($step in $schedule) {
        $stepIdx++
        $variant = $step.Variant
        $phase = if ($step.IsWarmup) { 'warmup' } else { 'measured' }
        $runTag = "{0:D2}_{1}_{2}_iter{3}" -f $stepIdx, $variant.Replace('.', '_'), $phase, $step.Iteration
        Write-Host ("`n[{0}/{1}] Preparing {2} ({3} #{4})..." -f $stepIdx, $schedule.Count, $variant, $phase, $step.Iteration)

        if ($variant -eq '141.0') {
            Deploy-VulkanVariant -VariantName '141.0' -SourceDir $effectiveDir141 -TargetVulkanDir $VulkanDir -RequiredFiles $req141 -OptionalFiles $opt141
        } else {
            Deploy-VulkanVariant -VariantName '181.0' -SourceDir $effectiveDir181 -TargetVulkanDir $VulkanDir -RequiredFiles $req181 -OptionalFiles $opt181
        }

        $umDllPath = Join-Path $VulkanDir 'qcvkarm64xum.dll'
        $compDllPath = Join-Path $VulkanDir 'qcvkarm64xcompiler.dll'
        $umVer = [Diagnostics.FileVersionInfo]::GetVersionInfo($umDllPath).FileVersion
        $compVer = [Diagnostics.FileVersionInfo]::GetVersionInfo($compDllPath).FileVersion

        # Run FurMark-VK 720p
        if (-not [string]::IsNullOrWhiteSpace($resolvedFurMark)) {
            $preTraceText = (& $TraceExe 2>&1 | Out-String)
            $preTracePath = Join-Path $LogsDir "${runTag}_furmark_trace_pre.txt"
            Set-Content -Path $preTracePath -Value $preTraceText -Encoding UTF8
            $preTrace = Parse-TraceDumpOutput -Text $preTraceText

            $gpuMonLog = Join-Path $LogsDir "${runTag}_furmark_gpumon.log"
            $gpuMonErr = Join-Path $LogsDir "${runTag}_furmark_gpumon.err"
            $fmOutLog  = Join-Path $LogsDir "${runTag}_furmark_stdout.log"
            $fmErrLog  = Join-Path $LogsDir "${runTag}_furmark_stderr.log"

            $runStartUtc = (Get-Date).ToUniversalTime()
            $activeGpuMonProc = Start-Process -FilePath $GpuMonExe `
                -ArgumentList @('-q', '-i', "$GpuMonIntervalMs") `
                -RedirectStandardOutput $gpuMonLog `
                -RedirectStandardError $gpuMonErr `
                -NoNewWindow -PassThru

            $fmExit = -1
            try {
                $fmWorkDir = Split-Path -Path $resolvedFurMark -Parent
                $fmProc = Start-Process -FilePath $resolvedFurMark `
                    -ArgumentList $FurMarkArgs `
                    -WorkingDirectory $fmWorkDir `
                    -RedirectStandardOutput $fmOutLog `
                    -RedirectStandardError $fmErrLog `
                    -NoNewWindow -PassThru
                $completed = $fmProc.WaitForExit($BenchmarkTimeoutSeconds * 1000)
                if (-not $completed) {
                    try { $fmProc.Kill() } catch {}
                    throw "FurMark timed out after $BenchmarkTimeoutSeconds seconds ($runTag)"
                }
                $fmExit = $fmProc.ExitCode
            } finally {
                if ($null -ne $activeGpuMonProc -and -not $activeGpuMonProc.HasExited) {
                    try { $activeGpuMonProc.Kill() } catch {}
                    try { $activeGpuMonProc.WaitForExit(3000) | Out-Null } catch {}
                }
                $activeGpuMonProc = $null
            }

            $postTraceText = (& $TraceExe 2>&1 | Out-String)
            $postTracePath = Join-Path $LogsDir "${runTag}_furmark_trace_post.txt"
            Set-Content -Path $postTracePath -Value $postTraceText -Encoding UTF8
            $postTrace = Parse-TraceDumpOutput -Text $postTraceText

            $fmStdout = if (Test-Path $fmOutLog) { Get-Content -Path $fmOutLog -Raw -Encoding UTF8 } else { '' }
            $fmStderr = if (Test-Path $fmErrLog) { Get-Content -Path $fmErrLog -Raw -Encoding UTF8 } else { '' }
            $fmMetrics = Parse-FurMarkMetrics -StdoutText $fmStdout -StderrText $fmStderr -WorkDir (Split-Path -Path $resolvedFurMark -Parent) -RunStartUtc $runStartUtc
            $gpuMonStats = Parse-GpuMonLog -LogPath $gpuMonLog

            $deltaSubmits = if ($null -ne $preTrace.SubmitCount -and $null -ne $postTrace.SubmitCount) { $postTrace.SubmitCount - $preTrace.SubmitCount } else { $null }
            $deltaFaults  = if ($null -ne $preTrace.FaultCount -and $null -ne $postTrace.FaultCount) { $postTrace.FaultCount - $preTrace.FaultCount } else { $null }
            $deltaFlips   = if ($null -ne $preTrace.AppliedFlips -and $null -ne $postTrace.AppliedFlips) { $postTrace.AppliedFlips - $preTrace.AppliedFlips } else { $null }

            $rec = [PSCustomObject]@{
                Suite           = 'furmark-vk-720p'
                Variant         = $variant
                IsWarmup        = $step.IsWarmup
                Iteration       = $step.Iteration
                ExitCode        = $fmExit
                VkUmVersion     = $umVer
                VkCompVersion   = $compVer
                FpsMin          = $fmMetrics.FpsMin
                FpsAvg          = $fmMetrics.FpsAvg
                FpsMax          = $fmMetrics.FpsMax
                Score           = $fmMetrics.Score
                GpuFreqMinMHz   = $gpuMonStats.FreqMHz.Min
                GpuFreqMedMHz   = $gpuMonStats.FreqMHz.Median
                GpuFreqMaxMHz   = $gpuMonStats.FreqMHz.Max
                GpuUtilMedPct   = $gpuMonStats.GpuUtilPct.Median
                GpuTempMaxC     = $gpuMonStats.GpuTempC.Max
                PowerMedW       = $gpuMonStats.PowerWatts.Median
                PowerMaxW       = $gpuMonStats.PowerWatts.Max
                SubmitsDelta    = $deltaSubmits
                FaultsDelta     = $deltaFaults
                AppliedFlipsDlt = $deltaFlips
                GpuMonSamples   = $gpuMonStats.SampleCount
                TracePostFile   = $postTracePath
                GpuMonLogFile   = $gpuMonLog
            }
            $runRecords.Add($rec)
            Write-Host ("  [furmark-vk] exit={0} fps(min/avg/max)={1}/{2}/{3} gpuMHz(med/max)={4}/{5} pwrMed={6}W faultsDelta={7}" -f `
                $fmExit, $rec.FpsMin, $rec.FpsAvg, $rec.FpsMax, $rec.GpuFreqMedMHz, $rec.GpuFreqMaxMHz, $rec.PowerMedW, $rec.FaultsDelta)
        }

        # Optional 3DMark Time Spy run
        if (-not [string]::IsNullOrWhiteSpace($resolvedTimeSpy)) {
            $tsOutXml = Join-Path $LogsDir "${runTag}_timespy.xml"
            $tsOutLog = Join-Path $LogsDir "${runTag}_timespy_stdout.log"
            $tsErrLog = Join-Path $LogsDir "${runTag}_timespy_stderr.log"
            $tsGpuLog = Join-Path $LogsDir "${runTag}_timespy_gpumon.log"
            $tsGpuErr = Join-Path $LogsDir "${runTag}_timespy_gpumon.err"

            $preTraceText = (& $TraceExe 2>&1 | Out-String)
            Set-Content -Path (Join-Path $LogsDir "${runTag}_timespy_trace_pre.txt") -Value $preTraceText -Encoding UTF8
            $preTrace = Parse-TraceDumpOutput -Text $preTraceText

            $activeGpuMonProc = Start-Process -FilePath $GpuMonExe `
                -ArgumentList @('-q', '-i', "$GpuMonIntervalMs") `
                -RedirectStandardOutput $tsGpuLog `
                -RedirectStandardError $tsGpuErr `
                -NoNewWindow -PassThru

            $tsExit = -1
            try {
                $tsArgs = "--definition=`"$TimeSpyDefinition`" --out=`"$tsOutXml`""
                $tsProc = Start-Process -FilePath $resolvedTimeSpy `
                    -ArgumentList $tsArgs `
                    -WorkingDirectory (Split-Path -Path $resolvedTimeSpy -Parent) `
                    -RedirectStandardOutput $tsOutLog `
                    -RedirectStandardError $tsErrLog `
                    -NoNewWindow -PassThru
                $completed = $tsProc.WaitForExit($BenchmarkTimeoutSeconds * 1000)
                if (-not $completed) {
                    try { $tsProc.Kill() } catch {}
                    throw "3DMark Time Spy timed out after $BenchmarkTimeoutSeconds seconds ($runTag)"
                }
                $tsExit = $tsProc.ExitCode
            } finally {
                if ($null -ne $activeGpuMonProc -and -not $activeGpuMonProc.HasExited) {
                    try { $activeGpuMonProc.Kill() } catch {}
                    try { $activeGpuMonProc.WaitForExit(3000) | Out-Null } catch {}
                }
                $activeGpuMonProc = $null
            }

            $postTraceText = (& $TraceExe 2>&1 | Out-String)
            $postTracePath = Join-Path $LogsDir "${runTag}_timespy_trace_post.txt"
            Set-Content -Path $postTracePath -Value $postTraceText -Encoding UTF8
            $postTrace = Parse-TraceDumpOutput -Text $postTraceText

            $tsMetrics = Parse-TimeSpyXmlMetrics -OutXmlPath $tsOutXml
            $gpuMonStats = Parse-GpuMonLog -LogPath $tsGpuLog

            $deltaSubmits = if ($null -ne $preTrace.SubmitCount -and $null -ne $postTrace.SubmitCount) { $postTrace.SubmitCount - $preTrace.SubmitCount } else { $null }
            $deltaFaults  = if ($null -ne $preTrace.FaultCount -and $null -ne $postTrace.FaultCount) { $postTrace.FaultCount - $preTrace.FaultCount } else { $null }
            $deltaFlips   = if ($null -ne $preTrace.AppliedFlips -and $null -ne $postTrace.AppliedFlips) { $postTrace.AppliedFlips - $preTrace.AppliedFlips } else { $null }

            $tsRec = [PSCustomObject]@{
                Suite           = '3dmark-timespy'
                Variant         = $variant
                IsWarmup        = $step.IsWarmup
                Iteration       = $step.Iteration
                ExitCode        = $tsExit
                VkUmVersion     = $umVer
                VkCompVersion   = $compVer
                FpsMin          = $tsMetrics.Gt1Fps
                FpsAvg          = $tsMetrics.Gt2Fps
                FpsMax          = $null
                Score           = $tsMetrics.GraphicsScore
                GpuFreqMinMHz   = $gpuMonStats.FreqMHz.Min
                GpuFreqMedMHz   = $gpuMonStats.FreqMHz.Median
                GpuFreqMaxMHz   = $gpuMonStats.FreqMHz.Max
                GpuUtilMedPct   = $gpuMonStats.GpuUtilPct.Median
                GpuTempMaxC     = $gpuMonStats.GpuTempC.Max
                PowerMedW       = $gpuMonStats.PowerWatts.Median
                PowerMaxW       = $gpuMonStats.PowerWatts.Max
                SubmitsDelta    = $deltaSubmits
                FaultsDelta     = $deltaFaults
                AppliedFlipsDlt = $deltaFlips
                GpuMonSamples   = $gpuMonStats.SampleCount
                TracePostFile   = $postTracePath
                GpuMonLogFile   = $tsGpuLog
            }
            $runRecords.Add($tsRec)
            Write-Host ("  [timespy] exit={0} gfxScore={1} gt1={2} gt2={3} gpuMHz(med)={4} faultsDelta={5}" -f `
                $tsExit, $tsMetrics.GraphicsScore, $tsMetrics.Gt1Fps, $tsMetrics.Gt2Fps, $tsRec.GpuFreqMedMHz, $tsRec.FaultsDelta)
        }

        if ($CooldownSeconds -gt 0 -and $stepIdx -lt $schedule.Count) {
            Start-Sleep -Seconds $CooldownSeconds
        }
    }

    # Aggregate measured runs (excluding warmup)
    $measured = @($runRecords | Where-Object { -not $_.IsWarmup })
    $suites = @($measured | Select-Object -ExpandProperty Suite -Unique)
    $summaryRows = [System.Collections.Generic.List[object]]::new()

    foreach ($suite in $suites) {
        foreach ($v in @('141.0', '181.0')) {
            $sub = @($measured | Where-Object { $_.Suite -eq $suite -and $_.Variant -eq $v })
            if ($sub.Count -eq 0) { continue }
            $fpsAvgStats = Get-StatsSummary -Values @($sub | ForEach-Object { $_.FpsAvg })
            $fpsMinStats = Get-StatsSummary -Values @($sub | ForEach-Object { $_.FpsMin })
            $fpsMaxStats = Get-StatsSummary -Values @($sub | ForEach-Object { $_.FpsMax })
            $freqMedStats = Get-StatsSummary -Values @($sub | ForEach-Object { $_.GpuFreqMedMHz })
            $pwrMedStats  = Get-StatsSummary -Values @($sub | ForEach-Object { $_.PowerMedW })
            $scoreStats   = Get-StatsSummary -Values @($sub | ForEach-Object { $_.Score })
            $faultVals    = @($sub | Where-Object { $null -ne $_.FaultsDelta } | ForEach-Object { [double]$_.FaultsDelta })
            $faultSum     = if ($faultVals.Count -gt 0) { ($faultVals | Measure-Object -Sum).Sum } else { $null }

            $summaryRows.Add([PSCustomObject]@{
                Suite         = $suite
                Variant       = $v
                Runs          = $sub.Count
                FpsMin_Med    = $fpsMinStats.Median
                FpsAvg_Min    = $fpsAvgStats.Min
                FpsAvg_Med    = $fpsAvgStats.Median
                FpsAvg_Max    = $fpsAvgStats.Max
                FpsMax_Med    = $fpsMaxStats.Median
                Score_Med     = $scoreStats.Median
                GpuFreq_Med   = $freqMedStats.Median
                PowerW_Med    = $pwrMedStats.Median
                TotalFaults   = $faultSum
            })
        }
    }

    $runsCsvPath    = Join-Path $OutputDir "ab_vulkan_runs_$timestamp.csv"
    $summaryCsvPath = Join-Path $OutputDir "ab_vulkan_summary_$timestamp.csv"
    $reportJsonPath = Join-Path $OutputDir "ab_vulkan_report_$timestamp.json"

    if ($runRecords.Count -gt 0) {
        $runRecords | Export-Csv -Path $runsCsvPath -NoTypeInformation -Encoding UTF8
    }
    if ($summaryRows.Count -gt 0) {
        $summaryRows | Export-Csv -Path $summaryCsvPath -NoTypeInformation -Encoding UTF8
    }

    $reportObj = [ordered]@{
        TimestampUtc   = (Get-Date).ToUniversalTime().ToString('o')
        Config         = [ordered]@{
            VulkanDir               = $VulkanDir
            Dir141                  = $effectiveDir141
            Dir181                  = $effectiveDir181
            FurMarkExe              = $resolvedFurMark
            FurMarkArgs             = $FurMarkArgs
            TimeSpyExe              = $resolvedTimeSpy
            Runs                    = $Runs
            WarmupRuns              = $WarmupRuns
            CooldownSeconds         = $CooldownSeconds
            Order                   = $Order
        }
        Summary        = @($summaryRows)
        Runs           = @($runRecords)
    }
    $reportObj | ConvertTo-Json -Depth 8 | Set-Content -Path $reportJsonPath -Encoding UTF8

    Write-Host "`n=== A/B Summary ==="
    $summaryRows | Format-Table -AutoSize | Out-Host
    Write-Host "Runs CSV   : $runsCsvPath"
    Write-Host "Summary CSV: $summaryCsvPath"
    Write-Host "JSON Report: $reportJsonPath"
} finally {
    if ($null -ne $activeGpuMonProc -and -not $activeGpuMonProc.HasExited) {
        try { $activeGpuMonProc.Kill() } catch {}
        try { $activeGpuMonProc.WaitForExit(3000) | Out-Null } catch {}
    }

    $env:VK_DRIVER_FILES = $oldDriverFiles
    $env:VK_ICD_FILENAMES = $oldIcd
    $env:PATH = $oldPath

    if ($baselineSaved -and (Test-Path -Path $BaselineBackupDir -PathType Container)) {
        Write-Host "[Cleanup] Restoring baseline Vulkan files to $VulkanDir..."
        foreach ($fn in $managedFiles) {
            $bakFile = Join-Path $BaselineBackupDir $fn
            $dstFile = Join-Path $VulkanDir $fn
            if (Test-Path -Path $bakFile -PathType Leaf) {
                Copy-Item -Path $bakFile -Destination $dstFile -Force
            } elseif (Test-Path -Path $dstFile -PathType Leaf) {
                Remove-Item -Path $dstFile -Force -ErrorAction SilentlyContinue
            }
        }
        Write-Host '[Cleanup] Baseline Vulkan files restored.'
    }
}
