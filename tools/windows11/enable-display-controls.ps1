$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
if($devices.Count -ne 1){throw 'Dedicated display adapter missing'}
$service=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_ProblemCode).Data
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='dada_display'"
$trace=Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_display\Parameters'
if($service -ne 'dada_display' -or $problem -ne 0 -or $driver.State -ne 'Running'){throw 'Validate adapter startup before enabling panel commands'}
# Check the recorded StartDevice without changing the recovery task.
& "$PSScriptRoot\read-display.ps1" -ValidateStartup|Out-Null
New-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_display\Parameters' -Name EnablePanelControl -Value 1 -PropertyType DWord -Force|Out-Null
[ordered]@{EnablePanelControl=1;RestartAdapterRequired=$true;InstanceId=$devices[0].InstanceId}|ConvertTo-Json
