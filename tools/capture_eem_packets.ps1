param([int]$Seconds = 120, [int]$WaitSeconds = 300)
$ErrorActionPreference = 'Stop'
# PktMon emits UTF-8 JSON; Windows PowerShell 5 otherwise decodes native output as OEM.
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw 'Windows requires an administrator terminal for PktMon. No capture started.'
}
if ($Seconds -lt 30 -or $Seconds -gt 300 -or $WaitSeconds -lt 30 -or $WaitSeconds -gt 600) {
  throw 'Use a bounded wait/capture duration'
}
$taskRoot = Split-Path -Parent $PSScriptRoot
$outputDirectory = Join-Path $taskRoot 'logs\EXP-20261120-R9\packets'
New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
Start-Transcript -LiteralPath (Join-Path $outputDirectory 'transcript.private.txt') -Append | Out-Null
trap {
  $_ | Out-String | Set-Content -LiteralPath (Join-Path $outputDirectory 'error.txt') -Encoding utf8
  Stop-Transcript -ErrorAction SilentlyContinue | Out-Null
  exit 1
}
$etl = Join-Path $outputDirectory 'eem.private.etl'
if (Test-Path -LiteralPath $etl) { throw 'Preserve previous packet capture' }
$pktmon = Join-Path $env:SystemRoot 'System32\pktmon.exe'
$targetName = 'Windows KDNET USB3.0-EEM Network Adapter'

function Find-EemComponent($value) {
  if ($null -eq $value -or $value -is [string] -or $value -is [ValueType]) { return }
  if ($value -is [array]) {
    foreach ($item in $value) { Find-EemComponent $item }
    return
  }
  $properties = @($value.PSObject.Properties)
  $named = @($properties | Where-Object { $_.Value -is [string] -and $_.Value -eq $targetName })
  $ids = @($properties | Where-Object { $_.Name -in @('Id', 'ComponentId') -and $_.Value -match '^\d+$' })
  if ($named.Count -gt 0 -and $ids.Count -eq 1) { [int]$ids[0].Value }
  foreach ($property in $properties) { Find-EemComponent $property.Value }
}

$deadline = (Get-Date).AddSeconds($WaitSeconds)
@{ status='waiting for phone EEM'; time=(Get-Date).ToString('o') } |
  ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputDirectory 'ready.json') -Encoding utf8
$component = $null
while ((Get-Date) -lt $deadline) {
  $listing = & $pktmon list --json
  if ($LASTEXITCODE -ne 0) { throw 'PktMon component inventory failed' }
  $listing | Set-Content -LiteralPath (Join-Path $outputDirectory 'components.private.json') -Encoding utf8
  $matches = @(Find-EemComponent ($listing | ConvertFrom-Json) | Select-Object -Unique)
  if ($matches.Count -gt 1) { throw 'Multiple EEM components; select explicitly after reviewing inventory' }
  if ($matches.Count -eq 1) { $component = $matches[0]; break }
  Start-Sleep -Seconds 2
}
if ($null -eq $component) { throw 'EEM component not found; inventory retained, no packet capture started' }
& $pktmon filter list | Set-Content -LiteralPath (Join-Path $outputDirectory 'existing-filters.txt') -Encoding utf8
$started = $false
try {
  & $pktmon start --capture --comp $component --pkt-size 0 --file-size 32 --file-name $etl
  if ($LASTEXITCODE -ne 0) { throw 'PktMon start failed; leaving any pre-existing capture intact' }
  $started = $true
  @{ status='capturing only phone EEM component'; component=$component; seconds=$Seconds; time=(Get-Date).ToString('o') } |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputDirectory 'capture.json') -Encoding utf8
  Start-Sleep -Seconds $Seconds
} finally {
  if ($started) { & $pktmon stop | Set-Content -LiteralPath (Join-Path $outputDirectory 'stop.txt') -Encoding utf8 }
}
& $pktmon etl2pcap $etl --out (Join-Path $outputDirectory 'eem.private.pcapng')
if ($LASTEXITCODE -ne 0) { throw 'pcapng conversion failed; preserve original ETL' }
& $pktmon etl2txt $etl --out (Join-Path $outputDirectory 'eem.private.txt')
if ($LASTEXITCODE -ne 0) { throw 'Text conversion failed; preserve ETL/pcapng' }
@{ status='capture completed'; component=$component; time=(Get-Date).ToString('o') } |
  ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputDirectory 'finished.json') -Encoding utf8
Stop-Transcript | Out-Null
