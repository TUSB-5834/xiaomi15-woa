param([switch]$Accept)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$instance='ROOT\BASICDISPLAY\0000'
$service=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_ProblemCode).Data
$brightness=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue)
$methods=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue)
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='dada_display'"
$result=[ordered]@{Time=(Get-Date).ToString('o');Service=$service;ProblemCode=$problem;Driver=$driver|Select-Object Name,State,PathName;Brightness=@($brightness|Select-Object Active,CurrentBrightness,Levels,Level,InstanceName);BrightnessMethods=@($methods|Select-Object Active,InstanceName);Adapters=@(Get-PnpDevice -Class Display|Select-Object Status,FriendlyName,InstanceId);Monitor=@(Get-PnpDevice -Class Monitor|Select-Object Status,FriendlyName,InstanceId)}
$result|ConvertTo-Json -Depth 6
if($Accept) {
    if($service -ne 'dada_display' -or $problem -ne 0 -or $driver.State -ne 'Running' -or !($brightness|Where-Object Active) -or !($methods|Where-Object Active)){throw 'Display and brightness interfaces have not passed acceptance.'}
    Set-Content "$PSScriptRoot\accepted.txt" (Get-Date).ToString('o') -Encoding ASCII
    Unregister-ScheduledTask -TaskName DadaDisplayRollback -Confirm:$false
}
