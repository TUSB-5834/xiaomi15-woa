param(
    [switch]$HardwareProbe,
    [switch]$ScanProbe,
    [switch]$PowerCycle,
    [switch]$InteractiveCapture
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$cli = 'C:\Dada\dada_fp_cli.exe'
if (!(Test-Path $cli)) {
    throw "Missing $cli"
}

function Invoke-FpCli {
    param([string[]]$CliArgs)
    Write-Host ("=== dada_fp_cli.exe " + ($CliArgs -join ' ') + " ===")
    $output = & $cli @CliArgs 2>&1
    $rc = $LASTEXITCODE
    $output | ForEach-Object { Write-Host $_ }
    if ($rc -ne 0) {
        throw "dada_fp_cli.exe $($CliArgs -join ' ') failed with exit code $rc"
    }
}

$dev = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAFP' -ErrorAction SilentlyContinue
if (!$dev -or $dev.Status -ne 'OK') {
    throw "ROOT\DEVGEN\DADAFP is not OK: $($dev.Status) Problem=$($dev.Problem)"
}

Invoke-FpCli @('snapshot')

$wbio = Get-Service -Name WbioSrvc -ErrorAction SilentlyContinue
if ($wbio -and $wbio.Status -eq 'Running') {
    Write-Host "=== WbioSrvc: $($wbio.Status) ($($wbio.StartType)) (skipping direct exclusive WBDI handle probe) ==="
    Invoke-FpCli @('winbio-enum')
} else {
    Invoke-FpCli @('wbdi-attrs')
    Invoke-FpCli @('wbdi-status')
}

$ov = Get-Service -Name DadaFpOverlay -ErrorAction SilentlyContinue
if ($ov) {
    Write-Host "=== DadaFpOverlay: $($ov.Status) ($($ov.StartType)) ==="
}

if ($PowerCycle) {
    Invoke-FpCli @('power', 'cycle')
}

if ($HardwareProbe) {
    Invoke-FpCli @('probe')
    Invoke-FpCli @('uid')
}

if ($ScanProbe) {
    Invoke-FpCli @('scan-probe')
}

if ($InteractiveCapture) {
    Invoke-FpCli @('capture')
}

Write-Host 'dada_fp verification checks passed.'
