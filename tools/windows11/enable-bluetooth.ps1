$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$devices = @(Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'ACPI\DADB7861\*' })
if ($devices.Count -ne 1 -or $devices[0].Status -ne 'OK') { throw 'Require the healthy R44 dada Bluetooth ACPI device.' }
$key = 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_bluetooth\Parameters'
$parameters = Get-ItemProperty -LiteralPath $key
$resources = $parameters.DadaBtInterruptResource
if (!$resources -or $resources.Length -ne 32) { throw 'Missing interrupt diagnostic snapshot.' }
$raw = [BitConverter]::ToUInt32($resources, 0)
$level = [BitConverter]::ToUInt32($resources, 20)
if ($raw -ne 493 -or $level -le 2 -or $level -gt 15) { throw "Invalid ACPI interrupt translation: raw=$raw level=$level" }
$instance = $devices[0].InstanceId
New-ItemProperty -LiteralPath $key -Name EnableBluetooth -PropertyType DWord -Value 1 -Force | Out-Null
& pnputil.exe /restart-device $instance
if ($LASTEXITCODE -notin @(0, 3010)) { throw "Device restart failed: $LASTEXITCODE" }
& "$PSScriptRoot\read-bluetooth.ps1"
