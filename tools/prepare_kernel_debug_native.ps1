$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Native offline BCD preparation requires administrator rights' }
$taskRoot = Split-Path -Parent $PSScriptRoot
$logDirectory = Join-Path $taskRoot 'logs\EXP-20261120-R10\bcd-native'
$candidateDirectory = Join-Path $taskRoot 'artifacts\dada-kernel-debug-r10'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
trap { $_ | Out-String | Set-Content -LiteralPath (Join-Path $logDirectory 'error.txt') -Encoding utf8; exit 1 }
$baseline = Join-Path $taskRoot 'artifacts\winpe-arm64-26100\media\EFI\Microsoft\Boot\BCD'
if ((Get-FileHash -LiteralPath $baseline -Algorithm SHA256).Hash.ToLower() -ne '18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c') { throw 'Baseline hash mismatch' }
if (Test-Path -LiteralPath $candidateDirectory) { throw 'Preserve existing candidate' }
New-Item -ItemType Directory -Path $candidateDirectory | Out-Null
$copy = Join-Path $candidateDirectory 'BCD'
Copy-Item -LiteralPath $baseline -Destination $copy
$connection = Get-Content -LiteralPath (Join-Path $taskRoot 'artifacts\dada-kernel-debug-r8\connection.private.json') -Raw | ConvertFrom-Json
if ($connection.port -ne 50005 -or $connection.key -notmatch '^[a-z0-9]+(?:\.[a-z0-9]+){3}$') { throw 'Invalid connection parameters' }
$bcdedit = Join-Path $env:SystemRoot 'System32\bcdedit.exe'
$result = & $bcdedit /store $copy /dbgsettings NET HOSTIP:169.254.255.255 PORT:50005 ('KEY:' + $connection.key) 2>&1
$result | Set-Content -LiteralPath (Join-Path $logDirectory 'dbgsettings.private.txt') -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'NET configuration failed' }
foreach ($setting in @(@('busparams','0'), @('dhcp','no'))) {
  $result = & $bcdedit /store $copy /set '{dbgsettings}' $setting[0] $setting[1] 2>&1
  $result | Add-Content -LiteralPath (Join-Path $logDirectory 'set-output.private.txt') -Encoding utf8
  if ($LASTEXITCODE -ne 0) { throw 'Debugger setting failed' }
}
$result = & $bcdedit /store $copy /debug '{7619dcc9-fafe-11d9-b411-000476eba25f}' ON 2>&1
$result | Set-Content -LiteralPath (Join-Path $logDirectory 'debug.private.txt') -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'Kernel debug flag failed' }
$result = & $bcdedit /store $copy /enum '{dbgsettings}' 2>&1
$result | Set-Content -LiteralPath (Join-Path $logDirectory 'enum.private.txt') -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'Final enum failed' }
$result = & $bcdedit /store $copy /enum '{7619dcc9-fafe-11d9-b411-000476eba25f}' 2>&1
$result | Set-Content -LiteralPath (Join-Path $logDirectory 'loader.private.txt') -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'Loader enum failed' }
Copy-Item -LiteralPath (Join-Path $taskRoot 'artifacts\dada-kernel-debug-r8\connection.private.json') -Destination (Join-Path $candidateDirectory 'connection.private.json')
@{status='native BCD ready; independent verification pending'; candidateSha256=(Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash.ToLower(); time=(Get-Date).ToString('o'); hostBootStoreTouched=$false} |
  ConvertTo-Json | Set-Content -LiteralPath (Join-Path $logDirectory 'success.json') -Encoding utf8
