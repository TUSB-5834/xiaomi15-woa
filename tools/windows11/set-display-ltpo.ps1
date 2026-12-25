param(
    [switch]$Enable,
    [switch]$Disable,
    [ValidateSet(1,10,24,30,40,60)][int]$IdleHz=10,
    [ValidateRange(500,10000)][int]$IdleDelayMs=1500
)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if($Enable -eq $Disable){throw 'Specify exactly one of -Enable or -Disable.'}
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\QCOM0F36\*' -or $_.InstanceId -like 'ACPI\DADG0830\*'})
if($devices.Count -ne 1){$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})}
if($devices.Count -ne 1){throw 'Dedicated or unified display adapter missing'}
$service=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_ProblemCode).Data
if($service -eq 'dada_adreno'){throw 'LTPO idle policy is supported on qcdxkm8750 (ACPI\QCOM0F36) and legacy dada_display (ACPI\DADG8750), not dada_adreno.'}
if($service -eq 'dada_display' -and $IdleHz -in @(1,10)){throw 'IdleHz 1/10 Hz requires qcdxkm8750; legacy dada_display supports 24/30/40/60 Hz.'}
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$service'"
if($service -notin @('qcdxkm8750','dada_display') -or $problem -ne 0 -or !$driver -or $driver.State -ne 'Running'){throw 'Validate adapter startup before changing LTPO idle policy'}
& "$PSScriptRoot\read-display.ps1" -ValidateStartup|Out-Null
$key="HKLM:\SYSTEM\CurrentControlSet\Services\$service\Parameters"
if($Enable) {
    if($service -eq 'dada_display'){New-ItemProperty $key -Name EnablePanelControl -Value 1 -PropertyType DWord -Force|Out-Null}
    New-ItemProperty $key -Name EnableLtpoIdle -Value 1 -PropertyType DWord -Force|Out-Null
    New-ItemProperty $key -Name LtpoIdleHz -Value $IdleHz -PropertyType DWord -Force|Out-Null
    New-ItemProperty $key -Name LtpoIdleDelayMs -Value $IdleDelayMs -PropertyType DWord -Force|Out-Null
} else {
    New-ItemProperty $key -Name EnableLtpoIdle -Value 0 -PropertyType DWord -Force|Out-Null
}
[ordered]@{
    Service=$service
    EnableLtpoIdle=$(if($Enable){1}else{0})
    LtpoIdleHz=$IdleHz
    LtpoIdleDelayMs=$IdleDelayMs
    RestartAdapterRequired=$true
    InstanceId=$devices[0].InstanceId
}|ConvertTo-Json
