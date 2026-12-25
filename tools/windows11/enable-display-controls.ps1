$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG0830\*'})
$expectedService='dada_adreno'
if($devices.Count -ne 1) {
    $devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
    $expectedService='dada_display'
}
if($devices.Count -ne 1){throw 'Dedicated or unified display adapter missing'}
$service=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_ProblemCode).Data
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$expectedService'"
$key="HKLM:\SYSTEM\CurrentControlSet\Services\$expectedService\Parameters"
if($service -ne $expectedService -or $problem -ne 0 -or !$driver -or $driver.State -ne 'Running'){throw 'Validate adapter startup before enabling panel commands'}
# Check the recorded StartDevice without changing the recovery task.
& "$PSScriptRoot\read-display.ps1" -ValidateStartup|Out-Null
New-ItemProperty $key -Name EnablePanelControl -Value 1 -PropertyType DWord -Force|Out-Null
[ordered]@{EnablePanelControl=1;Service=$expectedService;RestartAdapterRequired=$true;InstanceId=$devices[0].InstanceId}|ConvertTo-Json
