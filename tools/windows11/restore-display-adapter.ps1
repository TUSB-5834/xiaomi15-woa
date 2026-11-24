param([switch]$Force)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!$Force -and (Test-Path "$PSScriptRoot\accepted.txt")){exit 0}
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'Expected dada ARM64'}
$before=Get-Content "$PSScriptRoot\previous-adapter.json" -Raw|ConvertFrom-Json
if($before.InstanceId -notlike 'ACPI\DADG8750\*' -or $before.InfPath -ne 'display.inf'){throw 'Unexpected adapter rollback target'}
. "$PSScriptRoot\display-install-api.ps1"
Start-Transcript "$PSScriptRoot\adapter-rollback.log" -Append|Out-Null
try {
    $reboot=[DadaDisplayDriverUpdate]::Update('ACPI\DADG8750','C:\Windows\INF\display.inf')
    [ordered]@{Time=(Get-Date).ToString('o');RestoredInf='display.inf';RebootRequired=$reboot;InstanceId=$before.InstanceId}|ConvertTo-Json
}finally{Stop-Transcript|Out-Null}
