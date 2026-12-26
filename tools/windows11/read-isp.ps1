param(
    [ValidateSet("", "wide", "tele", "ultra", "front", "all")][string]$ProbeSensor = "",
    [ValidateSet("", "0", "1", "both")][string]$BootIcp = "",
    [ValidateSet("", "0", "1")][string]$PingCore = "",
    [switch]$Check3A,
    [switch]$CheckFlash,
    [switch]$StreamTest,
    [ValidateSet("wide", "tele", "ultra", "front", "all")][string]$StreamLens = "all",
    [switch]$EnumerateCameras
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$col = 'C:\Dada\dada_isp_collector.exe'
if (!(Test-Path $col)) { throw "Missing $col" }

Write-Host "=== PnP Camera / ISP Nodes ==="
Get-PnpDevice -InstanceId @('ROOT\DEVGEN\DADAISP', 'ROOT\DEVGEN\DADACAM_AVSTREAM') -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem | Format-Table -AutoSize

$ispDataDir = 'C:\ProgramData\Dada\Isp'
$fwDir = Join-Path $ispDataDir 'firmware'
$stagedBins = @(Get-ChildItem -Path $ispDataDir -Filter '*.bin' -File -ErrorAction SilentlyContinue | Sort-Object Name)
$stagedOis = @(Get-ChildItem -Path $ispDataDir -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -in @('.prog', '.coeff', '.mem') } | Sort-Object Name)
$stagedFw = @(Get-ChildItem -Path $fwDir -Filter 'CAMERA_ICP*' -File -ErrorAction SilentlyContinue | Sort-Object Name)
Write-Host ("=== Staged Assets: regblobs={0}, ois={1}, firmware={2} ===" -f $stagedBins.Count, $stagedOis.Count, $stagedFw.Count)
if ($stagedBins.Count -gt 0) {
    Write-Host ("  regblobs: " + (($stagedBins | Select-Object -ExpandProperty Name) -join ', '))
}

Write-Host "=== ISP Snapshot ==="
& $col snapshot

if ($ProbeSensor -ne "") {
    $lenses = if ($ProbeSensor -eq "all") { @("wide", "tele", "ultra", "front") } else { @($ProbeSensor) }
    foreach ($lens in $lenses) {
        Write-Host "=== Sensor Probe ($lens) ==="
        & $col probe-sensor $lens
    }
}
if ($BootIcp -ne "") {
    Write-Host "=== Dual ICP PAS Boot ($BootIcp) ==="
    & $col boot-icp $BootIcp
}
if ($PingCore -ne "") {
    Write-Host "=== HFI SYS_INIT + SYS_PING (core $PingCore) ==="
    & $col ping $PingCore
}
if ($Check3A) {
    foreach ($lens in @("wide", "tele", "ultra", "front")) {
        Write-Host "=== 3A Status ($lens) ==="
        & $col 3a $lens
    }
}
if ($CheckFlash) {
    Write-Host "=== Flash Status ==="
    & $col flash status
}
if ($StreamTest) {
    $lenses = if ($StreamLens -eq "all") { @("wide", "tele", "ultra", "front") } else { @($StreamLens) }
    foreach ($lens in $lenses) {
        Write-Host "=== Stream Test ($lens, HW ISP) ==="
        & $col stream-test $lens isp frames=3
    }
}
if ($EnumerateCameras) {
    Write-Host "=== Windows Camera Class Devices ==="
    Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Camera'" -ErrorAction SilentlyContinue |
        Select-Object Name, Status, DeviceID, ConfigManagerErrorCode | Format-Table -AutoSize
}
