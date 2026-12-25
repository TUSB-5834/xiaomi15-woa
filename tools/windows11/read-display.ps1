param([switch]$Accept,[switch]$ValidateStartup)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\QCOM0F36\*' -or $_.InstanceId -like 'ACPI\DADG0830\*'})
$unified=$devices.Count -eq 1
if(!$unified){$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})}
if($devices.Count -ne 1){if($Accept -or $ValidateStartup){throw 'Dedicated or unified display adapter missing'};[ordered]@{DedicatedAdapterPresent=$false;UnifiedGpu=$false}|ConvertTo-Json;exit 0}
$instance=$devices[0].InstanceId
$devStatus=$devices[0].Status
$service=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
$expectedService=if($unified){if($service -in @('qcdxkm8750','dada_adreno')){$service}elseif($instance -like 'ACPI\QCOM0F36\*'){'qcdxkm8750'}else{'dada_adreno'}}else{'dada_display'}
$rollbackTaskName=if($unified){'DadaUnifiedGpuRollback'}else{'DadaDisplayAdapterRollback'}
$problem=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_ProblemCode).Data
$inf=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_DriverInfPath).Data
$brightness=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue)
$methods=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue)
$driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$expectedService'"
$trace=Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$expectedService\Parameters" -ErrorAction SilentlyContinue
$lifecycle=@()
if(!$unified -and $trace.LifecycleTrace) {
    $bytes=[byte[]]$trace.LifecycleTrace
    if($bytes.Length -gt 2048 -or $bytes.Length % 16 -ne 0){throw 'Malformed display lifecycle trace'}
    for($offset=0;$offset -lt $bytes.Length;$offset+=16) {
        $sequence=[BitConverter]::ToUInt32($bytes,$offset+12)
        if($sequence -ne $offset/16+1){continue}
        $lifecycle+=[ordered]@{Sequence=$sequence;Stage=[BitConverter]::ToUInt32($bytes,$offset);Status=('0x{0:X8}' -f [BitConverter]::ToUInt32($bytes,$offset+4));Irql=[BitConverter]::ToUInt32($bytes,$offset+8)}
    }
}
$ltpo=$null
if(!$unified -and $trace.LtpoSnapshot -and ([byte[]]$trace.LtpoSnapshot).Length -eq 64) {
    $lb=[byte[]]$trace.LtpoSnapshot
    $ltpo=[ordered]@{
        Enabled=[BitConverter]::ToUInt64($lb,0) -ne 0
        Active=[BitConverter]::ToUInt64($lb,8) -ne 0
        TargetHz=[BitConverter]::ToUInt64($lb,16)
        PhysicalHz=[BitConverter]::ToUInt64($lb,24)
        IdleHz=[BitConverter]::ToUInt64($lb,32)
        IdleDelayMs=[BitConverter]::ToUInt64($lb,40)
        Transitions=[BitConverter]::ToUInt64($lb,48)
        LastStatus=('0x{0:X8}' -f ([BitConverter]::ToUInt64($lb,56) -band 0xffffffff))
    }
}
$result=[ordered]@{Time=(Get-Date).ToString('o');DedicatedAdapterPresent=$true;UnifiedGpu=$unified;InstanceId=$instance;Status=$devStatus;Service=$service;InfPath=$inf;ProblemCode=$problem;Driver=$driver|Select-Object Name,State,PathName;Trace=$trace|Select-Object TraceBuild,LastStage,LastStatus,LastFailureStage,LastFailureStatus,RecordStartup,EnablePanelControl,EnableDpuDirectScanout,EnableLtpoIdle,LtpoIdleHz,LtpoIdleDelayMs,StartupStartSequence,StartupCommitSequence,StartupPresentSequence,StartupStopSequence;Ltpo=$ltpo;Lifecycle=$lifecycle;Brightness=@($brightness|Select-Object Active,CurrentBrightness,Levels,InstanceName);BrightnessMethods=@($methods|Select-Object Active,InstanceName);Adapters=@(Get-PnpDevice -Class Display|Select-Object Status,FriendlyName,InstanceId);Monitors=@(Get-PnpDevice -Class Monitor|Select-Object Status,FriendlyName,InstanceId)}
$result|ConvertTo-Json -Depth 6
if($Accept -or $ValidateStartup) {
    if($unified) {
        $started=($devStatus -eq 'OK')
    }else {
        $started=$trace.LastStage -ge 60 -and $trace.LastStage -lt 90
        if($trace.TraceBuild -ge 19) {
            $started=$trace.StartupStartSequence -gt 0 -and
                $trace.StartupCommitSequence -gt $trace.StartupStartSequence -and
                $trace.StartupPresentSequence -gt $trace.StartupCommitSequence -and
                $trace.StartupStopSequence -lt $trace.StartupStartSequence
        }elseif($trace.TraceBuild -ge 7) {
            $startEvent=@($lifecycle|Where-Object {$_.Stage -eq 60 -and $_.Status -eq '0x00000000'}|Select-Object -Last 1)
            $started=$startEvent.Count -eq 1
            if($started -and @($lifecycle|Where-Object {$_.Stage -in @(90,91,99) -and $_.Sequence -gt $startEvent[0].Sequence}).Count){$started=$false}
            if($started) {
                $commitEvent=@($lifecycle|Where-Object {$_.Sequence -gt $startEvent[0].Sequence -and $_.Stage -eq 71 -and $_.Status -eq '0x00000000'}|Select-Object -First 1)
                $started=$commitEvent.Count -eq 1
                if($started -and @($lifecycle|Where-Object {$_.Sequence -gt $commitEvent[0].Sequence -and $_.Stage -eq 80 -and $_.Status -eq '0x00000000'}).Count -eq 0){$started=$false}
            }
        }
    }
    if($service -ne $expectedService -or $problem -ne 0 -or !$driver -or $driver.State -ne 'Running' -or !$started){throw 'Display startup, mode commit and first-frame rendering have not passed acceptance.'}
    if($Accept) {
        Set-Content "$PSScriptRoot\accepted.txt" (Get-Date).ToString('o') -Encoding ASCII
        if(Get-ScheduledTask -TaskName $rollbackTaskName -ErrorAction SilentlyContinue){Unregister-ScheduledTask -TaskName $rollbackTaskName -Confirm:$false}
    }
}
