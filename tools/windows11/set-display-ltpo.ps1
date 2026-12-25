param(
    [switch]$Enable,
    [switch]$Disable,
    [ValidateSet(24,30,40,60)][int]$IdleHz=24,
    [ValidateRange(500,10000)][int]$IdleDelayMs=1500
)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if($Enable -eq $Disable){throw 'Specify exactly one of -Enable or -Disable.'}
$unified=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG0830\*'})
if($unified.Count -gt 0){throw 'LTPO idle policy is currently only supported on legacy dada_display (ACPI\DADG8750); unified dada_adreno (ACPI\DADG0830) controls refresh rate through Windows display modes (read-display-modes.ps1).'}
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
if($devices.Count -ne 1){throw 'Dedicated display adapter missing'}
$service=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $devices[0].InstanceId -KeyName DEVPKEY_Device_ProblemCode).Data
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='dada_display'"
if($service -ne 'dada_display' -or $problem -ne 0 -or $driver.State -ne 'Running'){throw 'Validate adapter startup before changing LTPO idle policy'}
& "$PSScriptRoot\read-display.ps1" -ValidateStartup|Out-Null
$key='HKLM:\SYSTEM\CurrentControlSet\Services\dada_display\Parameters'
if($Enable) {
    New-ItemProperty $key -Name EnablePanelControl -Value 1 -PropertyType DWord -Force|Out-Null
    New-ItemProperty $key -Name EnableLtpoIdle -Value 1 -PropertyType DWord -Force|Out-Null
    New-ItemProperty $key -Name LtpoIdleHz -Value $IdleHz -PropertyType DWord -Force|Out-Null
    New-ItemProperty $key -Name LtpoIdleDelayMs -Value $IdleDelayMs -PropertyType DWord -Force|Out-Null
} else {
    New-ItemProperty $key -Name EnableLtpoIdle -Value 0 -PropertyType DWord -Force|Out-Null
}
[ordered]@{
    EnableLtpoIdle=$(if($Enable){1}else{0})
    LtpoIdleHz=$IdleHz
    LtpoIdleDelayMs=$IdleDelayMs
    RestartAdapterRequired=$true
    InstanceId=$devices[0].InstanceId
}|ConvertTo-Json
