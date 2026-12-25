param([string]$Incoming=$PSScriptRoot,[switch]$Accept,[switch]$ValidateStartup)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\QCOM0F36\*'})
if($devices.Count -ne 1) {
    $devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG0830\*'})
}
if($devices.Count -ne 1) {
    if($Accept -or $ValidateStartup){throw 'Unified GPU adapter (ACPI\QCOM0F36 or ACPI\DADG0830) missing'}
    [ordered]@{UnifiedGpuPresent=$false}|ConvertTo-Json
    exit 0
}
$instance=$devices[0].InstanceId
$status=$devices[0].Status
$service=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_ProblemCode).Data
$inf=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_DriverInfPath).Data
$expectedServices=@('qcdxkm8750','dada_adreno')
$activeService=if($service -in $expectedServices){$service}elseif($instance -like 'ACPI\QCOM0F36\*'){'qcdxkm8750'}else{'dada_adreno'}
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$activeService'"
$params=Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$activeService\Parameters" -ErrorAction SilentlyContinue
$startupRecords=@()
if($params -and $params.StartupRecords) {
    $bytes=[byte[]]$params.StartupRecords
    if($bytes.Length % 48 -ne 0){throw "Malformed $activeService StartupRecords trace"}
    for($offset=0;$offset -lt $bytes.Length;$offset+=48) {
        $magic=[BitConverter]::ToUInt32($bytes,$offset)
        if($magic -ne 0x3150415A){continue}
        $startupRecords+=[ordered]@{
            Index=$offset/48
            Status=('0x{0:X8}' -f [BitConverter]::ToUInt32($bytes,$offset+4))
            Step=[BitConverter]::ToUInt32($bytes,$offset+8)
        }
    }
}
$brightness=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue)
$methods=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue)
$rollbackTask=Get-ScheduledTask -TaskName DadaUnifiedGpuRollback -ErrorAction SilentlyContinue
$acceptDir=(Get-Item $Incoming).FullName
$result=[ordered]@{
    Time=(Get-Date).ToString('o')
    UnifiedGpuPresent=$true
    InstanceId=$instance
    Status=$status
    Service=$service
    InfPath=$inf
    ProblemCode=$problem
    Driver=$driver|Select-Object Name,State,PathName
    Parameters=$params|Select-Object RecordStartup,EnableUnifiedDisplay,EnablePanelControl,EnableDpuDirectScanout,EnableDpuUbwc,EnableLtpoIdle,LtpoIdleHz,LtpoIdleDelayMs,EnableLtpoVrr,EnableDirectFlipMpo,EnableHdrFp16,EnableVirtualDisplay
    StartupRecords=$startupRecords
    RollbackTaskPresent=[bool]$rollbackTask
    Accepted=(Test-Path (Join-Path $acceptDir 'accepted.txt'))
    Brightness=@($brightness|Select-Object Active,CurrentBrightness,Levels,InstanceName)
    BrightnessMethods=@($methods|Select-Object Active,InstanceName)
    Adapters=@(Get-PnpDevice -Class Display|Select-Object Status,FriendlyName,InstanceId)
    Monitors=@(Get-PnpDevice -Class Monitor|Select-Object Status,FriendlyName,InstanceId)
}
$result|ConvertTo-Json -Depth 6
if($Accept -or $ValidateStartup) {
    if($service -notin $expectedServices -or $problem -ne 0 -or $status -ne 'OK' -or !$driver -or $driver.State -ne 'Running') {
        throw "Unified GPU startup has not passed acceptance: service=$service status=$status problem=$problem driverState=$($driver.State)"
    }
    if($Accept) {
        Set-Content (Join-Path $acceptDir 'accepted.txt') (Get-Date).ToString('o') -Encoding ASCII
        if($rollbackTask){Unregister-ScheduledTask -TaskName DadaUnifiedGpuRollback -Confirm:$false}
    }
}
