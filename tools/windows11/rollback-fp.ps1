$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This rollback script is for Xiaomi 15 (dada) ARM64 only.'
}

$overlaySvc = Get-Service -Name DadaFpOverlay -ErrorAction SilentlyContinue
if ($overlaySvc) {
    if ($overlaySvc.Status -ne 'Stopped') {
        Stop-Service -Name DadaFpOverlay -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 300
    }
    & sc.exe delete DadaFpOverlay | Out-Null
}
Get-Process -Name dada_fp_overlay -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$wbio = Get-Service -Name WbioSrvc -ErrorAction SilentlyContinue
$wasRunning = ($wbio -and $wbio.Status -eq 'Running')
if ($wasRunning) {
    Stop-Service -Name WbioSrvc -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
}

$instance = 'ROOT\DEVGEN\DADAFP'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance
    Start-Sleep -Milliseconds 300
}

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { $null }
if ($devgen -and (Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue)) {
    & $devgen /remove $instance | Out-Null
    Start-Sleep -Milliseconds 300
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_fp\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force
        $curPub = $null
    }
}

$pluginsDir = Join-Path $env:SystemRoot 'System32\WinBioPlugIns'
foreach ($dll in @('dada_fp_sensor.dll', 'dada_fp_engine.dll', 'dada_fp_storage.dll')) {
    $path = Join-Path $pluginsDir $dll
    if (Test-Path $path) {
        Remove-Item -Path $path -Force -ErrorAction SilentlyContinue
    }
}

$dbPath = 'HKLM:\SYSTEM\CurrentControlSet\Services\WbioSrvc\Databases\{7F2B4D10-8A54-4C9E-B1D3-90E1C2D4F5A0}'
if (Test-Path $dbPath) {
    Remove-Item -Path $dbPath -Recurse -Force -ErrorAction SilentlyContinue
}

if (Test-Path 'C:\Dada\dada_fp_cli.exe') {
    Remove-Item -Path 'C:\Dada\dada_fp_cli.exe' -Force -ErrorAction SilentlyContinue
}
if (Test-Path 'C:\Dada\fp\dada_fp_overlay.exe') {
    Remove-Item -Path 'C:\Dada\fp\dada_fp_overlay.exe' -Force -ErrorAction SilentlyContinue
}

if ($wasRunning) {
    Start-Service -Name WbioSrvc -ErrorAction SilentlyContinue
}

Write-Host 'dada_fp driver, WinBio adapters, and CLI rolled back cleanly.'
