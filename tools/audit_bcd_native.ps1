$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'BCDEdit offline hive access requires administrator rights' }
$taskRoot = Split-Path -Parent $PSScriptRoot
$outputDirectory = Join-Path $taskRoot 'logs\restart-bcd-native-audit'
New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
trap { $_ | Out-String | Set-Content -LiteralPath (Join-Path $outputDirectory 'error.txt') -Encoding utf8; exit 1 }
$baseline = Join-Path $taskRoot 'artifacts\winpe-arm64-26100\media\EFI\Microsoft\Boot\BCD'
$copy = Join-Path $outputDirectory 'canonical-BCD.private'
if (Test-Path -LiteralPath $copy) { throw 'Preserve prior canonical BCD audit' }
if ((Get-FileHash -LiteralPath $baseline -Algorithm SHA256).Hash.ToLower() -ne '18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c') { throw 'Baseline hash mismatch' }
Copy-Item -LiteralPath $baseline -Destination $copy
$connection = Get-Content -LiteralPath (Join-Path $taskRoot 'artifacts\dada-kernel-debug-r8\connection.private.json') -Raw | ConvertFrom-Json
if ($connection.port -ne 50005 -or $connection.key -notmatch '^[a-z0-9]+(?:\.[a-z0-9]+){3}$') { throw 'Invalid private connection file' }
$bcdedit = Join-Path $env:SystemRoot 'System32\bcdedit.exe'
# Every command explicitly targets the copied local hive; never the host boot store.
$result = & $bcdedit /store $copy /dbgsettings NET HOSTIP:169.254.255.255 PORT:50005 ('KEY:' + $connection.key) 2>&1
$result | Set-Content -LiteralPath (Join-Path $outputDirectory 'dbgsettings-output.private.txt') -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'BCDEdit /dbgsettings failed on local copy' }
$result = & $bcdedit /store $copy /enum '{dbgsettings}' 2>&1
$result | Set-Content -LiteralPath (Join-Path $outputDirectory 'enum.private.txt') -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw 'BCDEdit enum failed on local copy' }
@{status='canonical offline BCD created'; canonicalSha256=(Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash.ToLower(); time=(Get-Date).ToString('o'); hostBootStoreTouched=$false} |
  ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputDirectory 'success.json') -Encoding utf8
