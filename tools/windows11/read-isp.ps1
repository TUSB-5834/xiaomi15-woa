param(
    [ValidateSet("", "wide", "tele")][string]$ProbeSensor = "",
    [ValidateSet("", "0", "1", "both")][string]$BootIcp = "",
    [ValidateSet("", "0", "1")][string]$PingCore = ""
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$col = 'C:\Dada\dada_isp_collector.exe'
if (!(Test-Path $col)) { throw "Missing $col" }

Write-Host "=== ISP Snapshot ==="
& $col snapshot

if ($ProbeSensor -ne "") {
    Write-Host "=== Sensor CCI Probe ($ProbeSensor) ==="
    & $col probe-sensor $ProbeSensor
}
if ($BootIcp -ne "") {
    Write-Host "=== Dual ICP PAS Boot ($BootIcp) ==="
    & $col boot-icp $BootIcp
}
if ($PingCore -ne "") {
    Write-Host "=== HFI SYS_INIT + SYS_PING (core $PingCore) ==="
    & $col ping $PingCore
}
