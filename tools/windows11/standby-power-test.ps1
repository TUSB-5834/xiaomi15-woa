param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('start','stop')]
    [string]$Action,
    [string]$StatePath = 'C:\Dada\Stage\standby_baseline.json'
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class StandbyHw {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] inp, uint inSz, byte[] outp, uint outSz, out uint ret, IntPtr ov);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    public static byte[] Query(string path, uint code, int maxBytes) {
        IntPtr f = CreateFileW(path, 0x80000000u, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
        if (f == new IntPtr(-1)) return null;
        try {
            var buf = new byte[maxBytes];
            uint ret;
            if (!DeviceIoControl(f, code, null, 0, buf, (uint)maxBytes, out ret, IntPtr.Zero)) return null;
            Array.Resize(ref buf, (int)ret);
            return buf;
        } finally { CloseHandle(f); }
    }
}
'@

function Get-U32Arr([byte[]]$b) {
    if (-not $b) { return @() }
    $n = [int]($b.Length / 4)
    $arr = New-Object uint32[] $n
    for ($i = 0; $i -lt $n; $i++) { $arr[$i] = [BitConverter]::ToUInt32($b, $i * 4) }
    return $arr
}

function Capture-Snapshot {
    $now = Get-Date
    $snap = [ordered]@{
        TimeIso   = $now.ToString('o')
        EpochSec  = [DateTimeOffset]::new($now).ToUnixTimeSeconds()
        Battery   = $null
        Platform  = $null
        Standby   = $null
        Keys      = $null
        Flags     = $null
    }

    $bat = [StandbyHw]::Query('\\.\DadaBattery', [uint32]0x00226040, 128)
    if ($bat -and $bat.Length -ge 56) {
        $tempC = [Math]::Round(([BitConverter]::ToUInt32($bat, 20) - 2731.5) / 10.0, 1)
        $mv    = [BitConverter]::ToUInt32($bat, 24)
        $soc   = [BitConverter]::ToUInt32($bat, 28)
        $rem   = [BitConverter]::ToUInt32($bat, 32)
        $full  = [BitConverter]::ToUInt32($bat, 36)
        $ma    = [BitConverter]::ToInt32($bat, 52)
        $mw    = [Math]::Round($mv * [Math]::Abs($ma) / 1000.0, 1)
        $snap.Battery = [ordered]@{
            TempC        = $tempC
            VoltageMv    = $mv
            SocPct       = $soc
            RemainingMah = $rem
            FullMah      = $full
            CurrentMa    = $ma
            PowerMw      = $mw
        }
    }

    $pu = Get-U32Arr ([StandbyHw]::Query('\\.\DadaCpuPower', [uint32]0x002260DC, 64))
    if ($pu.Count -ge 16) {
        $snap.Platform = [ordered]@{
            StateCount  = $pu[0]
            Enabled     = $pu[1]
            AppsPcEn    = $pu[2]
            Mode        = $pu[11]
            Transitions = $pu[4]
            ResidencyMs = $pu[5]
            AppsAtt     = $pu[6]
            AppsEnt     = $pu[7]
            AppsDen     = $pu[8]
            AppsRej     = $pu[9]
            AppsErr     = $pu[10]
            PreExec     = $pu[13]
            Complete    = $pu[14]
        }
    }

    $su = Get-U32Arr ([StandbyHw]::Query('\\.\DadaCpuPower', [uint32]0x002260C8, 192))
    if ($su.Count -ge 24) {
        $snap.Standby = [ordered]@{
            C4      = $su[2]
            ClMask  = $su[4]
            C0En    = $su[5]
            C1En    = $su[6]
            ClDen   = $su[7]
            ClRej   = $su[8]
            Bounces = @($su[16..23])
        }
    }

    $ku = Get-U32Arr ([StandbyHw]::Query('\\.\DadaKeys', [uint32]0x00226088, 64))
    $ks = Get-U32Arr ([StandbyHw]::Query('\\.\DadaKeys', [uint32]0x00226080, 128))
    if ($ku.Count -ge 16) {
        $snap.Keys = [ordered]@{
            IrqMode = $ku[2]
            RawVec  = $ku[3]
            Wake    = $ku[5]
            Total   = $ku[8]
            Pon     = $ku[9]
            Gpio    = $ku[10]
            Spur    = $ku[11]
            D0Out   = $ku[15]
            Samples = if ($ks.Count -ge 21) { $ks[20] } else { 0 }
        }
    }

    $g = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters' -ErrorAction SilentlyContinue
    $w = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_wlan\Parameters' -ErrorAction SilentlyContinue
    $c = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_cpupwr\Parameters' -ErrorAction SilentlyContinue
    $snap.Flags = [ordered]@{
        Ifpc         = $g.EnableGmuIfpc
        Ubwc         = $g.EnableDpuUbwc
        PanelSleepIn = $g.EnablePanelSleepIn
        AspmL1       = $w.EnablePcieAspmL1
        PlatformIdle = $c.EnablePlatformIdle
        AppsPc       = $c.EnableAppsPc
    }
    return $snap
}

$dir = Split-Path -Parent $StatePath
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }

if ($Action -eq 'start') {
    $t0 = Capture-Snapshot
    $t0 | ConvertTo-Json -Depth 6 | Set-Content -Path $StatePath -Encoding UTF8
    Write-Output "=== STANDBY BASELINE SAVED ==="
    Write-Output ("Time={0} Soc={1}% Rem={2}/{3}mAh V={4}mV I={5}mA P={6}mW Temp={7}C" -f `
        $t0.TimeIso, $t0.Battery.SocPct, $t0.Battery.RemainingMah, $t0.Battery.FullMah, `
        $t0.Battery.VoltageMv, $t0.Battery.CurrentMa, $t0.Battery.PowerMw, $t0.Battery.TempC)
    Write-Output ("DRIPS En={0} AppsEn={1} Trans={2} ResMs={3} AppsAtt={4} AppsEnt={5} Rej={6}" -f `
        $t0.Platform.Enabled, $t0.Platform.AppsPcEn, $t0.Platform.Transitions, $t0.Platform.ResidencyMs, `
        $t0.Platform.AppsAtt, $t0.Platform.AppsEnt, $t0.Platform.AppsRej)
    Write-Output ("KEYS IrqMode={0} Vec={1} Wake={2} Pon={3} Spur={4} D0Out={5} Samples={6}" -f `
        $t0.Keys.IrqMode, $t0.Keys.RawVec, $t0.Keys.Wake, $t0.Keys.Pon, $t0.Keys.Spur, $t0.Keys.D0Out, $t0.Keys.Samples)
    Write-Output ("BOUNCES=[{0}]" -f ($t0.Standby.Bounces -join ','))
    exit 0
}

if (-not (Test-Path $StatePath)) { throw "Baseline not found: $StatePath (run -Action start first)" }
$t0 = Get-Content -Path $StatePath -Raw | ConvertFrom-Json
$t1 = Capture-Snapshot

$elapsedSec = [Math]::Max(1, ($t1.EpochSec - $t0.EpochSec))
$elapsedMin = [Math]::Round($elapsedSec / 60.0, 2)

$dMah  = [int64]$t0.Battery.RemainingMah - [int64]$t1.Battery.RemainingMah
$avgMv = ($t0.Battery.VoltageMv + $t1.Battery.VoltageMv) / 2.0
$dMwh  = [Math]::Round($dMah * $avgMv / 1000.0, 1)
$avgMa = [Math]::Round(($dMah * 3600.0) / $elapsedSec, 1)
$avgMw = [Math]::Round(($dMwh * 3600.0) / $elapsedSec, 1)
$dTemp = [Math]::Round($t1.Battery.TempC - $t0.Battery.TempC, 1)
$dSoc  = [int]$t1.Battery.SocPct - [int]$t0.Battery.SocPct

$dTrans   = [int64]$t1.Platform.Transitions - [int64]$t0.Platform.Transitions
$dResMs   = [int64]$t1.Platform.ResidencyMs - [int64]$t0.Platform.ResidencyMs
$dAppsAtt = [int64]$t1.Platform.AppsAtt - [int64]$t0.Platform.AppsAtt
$dAppsEnt = [int64]$t1.Platform.AppsEnt - [int64]$t0.Platform.AppsEnt
$dAppsDen = [int64]$t1.Platform.AppsDen - [int64]$t0.Platform.AppsDen
$dAppsRej = [int64]$t1.Platform.AppsRej - [int64]$t0.Platform.AppsRej
$dC0      = [int64]$t1.Standby.C0En - [int64]$t0.Standby.C0En
$dC1      = [int64]$t1.Standby.C1En - [int64]$t0.Standby.C1En
$dPon     = [int64]$t1.Keys.Pon - [int64]$t0.Keys.Pon
$dSpur    = [int64]$t1.Keys.Spur - [int64]$t0.Keys.Spur
$dSamples = [int64]$t1.Keys.Samples - [int64]$t0.Keys.Samples
$dBounces = for ($i = 0; $i -lt 8; $i++) { [int64]$t1.Standby.Bounces[$i] - [int64]$t0.Standby.Bounces[$i] }

$estHours = if ($avgMa -gt 0) { [Math]::Round($t1.Battery.FullMah / $avgMa, 1) } else { 0 }
$estDays  = [Math]::Round($estHours / 24.0, 2)

Write-Output "=== LONG STANDBY REPORT (T0 -> T1 FULL INTERVAL) ==="
Write-Output ("Window:   {0} -> {1} ({2}s / {3} min)" -f $t0.TimeIso, $t1.TimeIso, $elapsedSec, $elapsedMin)
Write-Output ("BQ27Z561: Soc {0}% -> {1}% ({2}%) | Rem {3} -> {4} mAh (dMah={5} mAh, ~{6} mWh)" -f `
    $t0.Battery.SocPct, $t1.Battery.SocPct, $dSoc, $t0.Battery.RemainingMah, $t1.Battery.RemainingMah, $dMah, $dMwh)
Write-Output ("FullAvg:  {0} mW ({1} mA @ avg {2:F0} mV) | Temp {3}C -> {4}C ({5}C) | EstFull={6}h ({7}d)" -f `
    $avgMw, $avgMa, $avgMv, $t0.Battery.TempC, $t1.Battery.TempC, $dTemp, $estHours, $estDays)
Write-Output ("DRIPS:    +Trans={0} +ResMs={1} ({2:F1}% of wall) | AppsPC: +Att={3} +Ent={4} +Den={5} +Rej={6} Err=0x{7:X}" -f `
    $dTrans, $dResMs, (100.0 * $dResMs / ($elapsedSec * 1000.0)), $dAppsAtt, $dAppsEnt, $dAppsDen, $dAppsRej, $t1.Platform.AppsErr)
Write-Output ("CPU/KEYS: +CL5_Perf={0} +CL5_Prime={1} +Bounces=[{2}] | +KeysPon={3} +Spur={4} D0Out={5} +Samples={6}" -f `
    $dC0, $dC1, ($dBounces -join ','), $dPon, $dSpur, $t1.Keys.D0Out, $dSamples)

Write-Output "=== KERNEL-POWER 506/507/172 SINCE T0 ==="
$t0Dt = [DateTime]::Parse($t0.TimeIso)
Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=172,506,507; StartTime=$t0Dt.AddSeconds(-5)} -ErrorAction SilentlyContinue |
  Sort-Object TimeCreated |
  ForEach-Object { "{0} ID={1} {2}" -f $_.TimeCreated.ToString("HH:mm:ss"), $_.Id, ($_.Message -replace "`r?`n"," | ") }

$ssPath = Join-Path $dir 'standby_sleepstudy.html'
powercfg /sleepstudy /output $ssPath /duration 1 | Out-Null
Write-Output ("SLEEPSTUDY_HTML={0}" -f $ssPath)

$repPath = Join-Path $dir ("standby_report_{0}.json" -f (Get-Date).ToString('yyyyMMdd_HHmmss'))
([ordered]@{ Start=$t0; End=$t1; ElapsedSec=$elapsedSec; DeltaMah=$dMah; DeltaMwh=$dMwh; AvgMa=$avgMa; AvgMw=$avgMw; DeltaResMs=$dResMs; DeltaAppsEnt=$dAppsEnt; DeltaBounces=$dBounces }) |
  ConvertTo-Json -Depth 6 | Set-Content -Path $repPath -Encoding UTF8
Write-Output ("REPORT_JSON={0}" -f $repPath)
