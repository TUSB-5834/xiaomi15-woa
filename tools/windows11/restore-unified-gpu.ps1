param([string]$Incoming=$PSScriptRoot,[switch]$Force)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!$Force -and (Test-Path "$Incoming\accepted.txt")){exit 0}
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'Expected dada ARM64'}
$before=Get-Content "$Incoming\previous-adapter.json" -Raw|ConvertFrom-Json
if(($before.InstanceId -notlike 'ACPI\QCOM0F36\*' -and $before.InstanceId -notlike 'ACPI\DADG0830\*') -or $before.InfPath -ne 'display.inf'){throw 'Unexpected unified GPU rollback target'}
$hwId=if($before.HardwareId){$before.HardwareId}elseif($before.InstanceId -like 'ACPI\QCOM0F36\*'){'ACPI\QCOM0F36'}else{'ACPI\DADG0830'}
$scriptDir=if(Test-Path "$Incoming\unified-gpu-install-api.ps1"){$Incoming}else{$PSScriptRoot}
. "$scriptDir\unified-gpu-install-api.ps1"
Start-Transcript "$Incoming\adapter-rollback.log" -Append|Out-Null
$sensorsWasRunning=$false
try {
    $svc=Get-Service -Name dada_sensors_service -ErrorAction SilentlyContinue
    if($svc -and $svc.Status -eq 'Running'){$sensorsWasRunning=$true;Stop-Service -Name dada_sensors_service -Force -ErrorAction SilentlyContinue;Start-Sleep -Milliseconds 500}
    $reboot=[DadaUnifiedGpuUpdate]::Update($hwId,'C:\Windows\INF\display.inf')
    [ordered]@{Time=(Get-Date).ToString('o');RestoredInf='display.inf';RebootRequired=$reboot;InstanceId=$before.InstanceId}|ConvertTo-Json
}finally{
    if($sensorsWasRunning){Start-Service -Name dada_sensors_service -ErrorAction SilentlyContinue}
    Stop-Transcript|Out-Null
}
