$ErrorActionPreference = 'Stop'
$key = 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_cpupwr\Parameters'
New-ItemProperty $key -Name EnableRuntime -Value 0 -PropertyType DWord -Force | Out-Null
& sc.exe config dada_cpupwr start= disabled
if ($LASTEXITCODE -ne 0) { throw "Disable CPU provider failed: $LASTEXITCODE" }
Write-Output 'CPU provider disabled for the next boot. A registered PEP cannot unload; restart manually.'
