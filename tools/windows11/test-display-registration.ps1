$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'Expected dada ARM64'}
$instance='ROOT\BASICDISPLAY\0000'
$original=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
if($original -ne 'BasicDisplay'){throw 'Expected the recovered fallback adapter'}
$receipt=Get-Content "$PSScriptRoot\verification.json" -Raw|ConvertFrom-Json
if(!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified){throw 'Unverified package'}
$path="$PSScriptRoot\package\dada_display.sys"
if((Get-FileHash $path).Hash.ToLower() -ne $receipt.files.'package/dada_display.sys'.sha256){throw 'Driver hash differs'}
$service='dada_display_initcheck'
if(Get-Service $service -ErrorAction SilentlyContinue){throw 'Existing registration test service; inspect before reusing'}
& sc.exe create $service type= kernel start= demand binPath= $path
if($LASTEXITCODE -ne 0){throw "Create failed: $LASTEXITCODE"}
$key="HKLM:\SYSTEM\CurrentControlSet\Services\$service\Parameters"
New-Item $key -Force|Out-Null
New-ItemProperty $key -Name EnablePanelControl -Value 0 -PropertyType DWord -Force|Out-Null
try {
    & sc.exe start $service
    if($LASTEXITCODE -ne 0){throw "Registration failed: $LASTEXITCODE"}
    $trace=Get-ItemProperty $key
    if($trace.LastStage -ne 11 -or $trace.LastStatus -ne 0){throw 'Unexpected callbacks during an unattached registration test'}
    $driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$service'"
    if($driver.State -ne 'Running'){throw 'Registration test driver not running'}
    $after=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
    if($after -ne $original){throw 'Fallback adapter binding changed'}
    $result=[ordered]@{Time=(Get-Date).ToString('o');DriverState=$driver.State;LastStage=$trace.LastStage;LastStatus=$trace.LastStatus;FallbackService=$after;PanelControlsEnabled=0;AdapterAttached=$false;RequiresRebootToUnload=$false}
}finally {
    $state=Get-Service $service -ErrorAction SilentlyContinue
    if($state -and $state.Status -eq 'Running'){
        & sc.exe stop $service
        if($LASTEXITCODE -ne 0){
            & sc.exe config $service start= disabled
            if($LASTEXITCODE -ne 0){throw 'Cannot disable the test service'}
            if($result){$result.RequiresRebootToUnload=$true}
        }
    }
    & sc.exe delete $service
}
$result|ConvertTo-Json
