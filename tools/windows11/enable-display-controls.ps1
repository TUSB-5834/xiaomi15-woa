$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\QCOM0F36\*' -or $_.InstanceId -like 'ACPI\DADG0830\*'})
$allowedServices=@('qcdxkm8750','dada_adreno')
if($devices.Count -ne 1) {
    $devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
    $allowedServices=@('dada_display')
}
if($devices.Count -ne 1){throw 'Dedicated or unified display adapter missing'}
$service=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_ProblemCode).Data
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$service'"
$key="HKLM:\SYSTEM\CurrentControlSet\Services\$service\Parameters"
if($service -notin $allowedServices -or $problem -ne 0 -or !$driver -or $driver.State -ne 'Running'){throw 'Validate adapter startup before enabling panel commands'}
# Check the recorded StartDevice without changing the recovery task.
& "$PSScriptRoot\read-display.ps1" -ValidateStartup|Out-Null
if($service -eq 'qcdxkm8750') {
    New-ItemProperty $key -Name EnableUnifiedDisplay -Value 1 -PropertyType DWord -Force|Out-Null
} else {
    New-ItemProperty $key -Name EnablePanelControl -Value 1 -PropertyType DWord -Force|Out-Null
}
[ordered]@{EnablePanelControl=1;Service=$service;RestartAdapterRequired=$true;InstanceId=$devices[0].InstanceId}|ConvertTo-Json
