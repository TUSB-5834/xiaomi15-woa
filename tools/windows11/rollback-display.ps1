param([switch]$Force)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!$Force -and (Test-Path "$PSScriptRoot\accepted.txt")){exit 0}
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'This rollback is for dada only.'}
. "$PSScriptRoot\display-install-api.ps1"
Start-Transcript "$PSScriptRoot\rollback.log" -Append|Out-Null
try {
    $reboot=[DadaDisplayDriverUpdate]::Update('ROOT\BasicDisplay','C:\Windows\INF\basicdisplay.inf')
    [ordered]@{Time=(Get-Date).ToString('o');Restored='basicdisplay.inf';RebootRequired=$reboot}|ConvertTo-Json
    if(!$reboot) {
        $probe=Get-Service dada_display_probe -ErrorAction SilentlyContinue
        if($probe -and $probe.Status -eq 'Stopped'){Start-Service dada_display_probe}
    }
}finally{Stop-Transcript|Out-Null}
