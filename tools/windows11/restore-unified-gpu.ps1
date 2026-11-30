param([string]$Incoming=$PSScriptRoot,[switch]$Force)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!$Force -and (Test-Path "$Incoming\accepted.txt")){exit 0}
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'Expected dada ARM64'}
$before=Get-Content "$Incoming\previous-adapter.json" -Raw|ConvertFrom-Json
if($before.InstanceId -notlike 'ACPI\DADG0830\*' -or $before.InfPath -ne 'display.inf'){throw 'Unexpected unified GPU rollback target'}
$scriptDir=if(Test-Path "$Incoming\unified-gpu-install-api.ps1"){$Incoming}else{$PSScriptRoot}
. "$scriptDir\unified-gpu-install-api.ps1"
Start-Transcript "$Incoming\adapter-rollback.log" -Append|Out-Null
try {
    $reboot=[DadaUnifiedGpuUpdate]::Update('ACPI\DADG0830','C:\Windows\INF\display.inf')
    [ordered]@{Time=(Get-Date).ToString('o');RestoredInf='display.inf';RebootRequired=$reboot;InstanceId=$before.InstanceId}|ConvertTo-Json
}finally{Stop-Transcript|Out-Null}
