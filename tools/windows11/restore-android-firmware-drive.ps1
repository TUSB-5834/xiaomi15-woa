param([switch]$ClearReadOnly)
# Undo hide-android-firmware-drive.ps1: re-enable the Android UFS LUN disks (read-only kept by default).
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This script is for Xiaomi 15 (dada) ARM64 only.'
}
$log = 'C:\Dada\logs\hide-android-luns.json'
if (-not (Test-Path $log)) { throw "Missing $log" }
$record = Get-Content $log -Raw | ConvertFrom-Json
foreach ($t in $record.Targets) {
    & pnputil.exe /enable-device $t.InstanceId
    if ($LASTEXITCODE -notin @(0, 3010)) { throw "Enable failed for $($t.InstanceId): $LASTEXITCODE" }
}
Start-Sleep -Seconds 3
if ($ClearReadOnly) {
    foreach ($t in $record.Targets) {
        $n = (Get-CimInstance Win32_DiskDrive | Where-Object PNPDeviceID -eq $t.InstanceId).Index
        if ($null -ne $n) {
            Set-Disk -Number $n -IsOffline $false
            Set-Disk -Number $n -IsReadOnly $false
        }
    }
}
Get-Disk | Select-Object Number, Size, IsReadOnly, IsOffline | ConvertTo-Json
