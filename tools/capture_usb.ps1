param([int]$Seconds = 180, [string]$Experiment = 'EXP-20261120-R8')
$ErrorActionPreference = 'Stop'
if ($Seconds -lt 30 -or $Seconds -gt 600) { throw 'Use a bounded capture of 30-600 seconds' }
if ($Experiment -notmatch '^EXP-\d{8}-R\d+$') { throw 'Expected experiment EXP-YYYYMMDD-RN' }
$taskRoot = Split-Path -Parent $PSScriptRoot
$captureDirectory = Join-Path $taskRoot ('logs\' + $Experiment)
New-Item -ItemType Directory -Force -Path $captureDirectory | Out-Null
$outputPath = Join-Path $captureDirectory 'usb-enumeration.jsonl'
if (Test-Path -LiteralPath $outputPath) { throw 'Preserve previous USB capture' }
$deadline = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $deadline) {
  $usb = @(Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB\*' } |
    Select-Object InstanceId, Class, FriendlyName, Status)
  $net = @(Get-NetAdapter -IncludeHidden | Select-Object Name, InterfaceDescription, Status, ifIndex)
  $entry = @{ time = (Get-Date).ToString('o'); usb = $usb; net = $net }
  $entry | ConvertTo-Json -Depth 5 -Compress | Add-Content -LiteralPath $outputPath -Encoding utf8
  if (Test-Path -LiteralPath (Join-Path $captureDirectory 'stop-usb-capture')) { break }
  Start-Sleep -Seconds 2
}
Write-Output 'Finished host USB enumeration capture'
