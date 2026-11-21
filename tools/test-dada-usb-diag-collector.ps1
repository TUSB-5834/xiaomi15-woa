param([string]$Compiler = '')
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskSource = Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro\src\dada-usb-power'
$taskOutput = Join-Path $taskRoot 'artifacts\windows-usb-core'
if (-not $Compiler) { $Compiler = Join-Path $taskRoot 'environment\tcc-0.9.27\tcc\tcc.exe' }
$null = New-Item -ItemType Directory -Path $taskOutput -Force
$taskBinary = Join-Path $taskOutput 'diag-collector-host.exe'
& $Compiler '-Wall' '-Werror' '-DDADA_DIAG_HOST_TEST=1' '-DDADA_DIAG_SAMPLE_COUNT=1' `
    '-I' $taskSource (Join-Path $taskSource 'diag_collector.c') '-o' $taskBinary
if ($LASTEXITCODE -ne 0) { throw "Host collector compilation failed: $LASTEXITCODE" }
$taskLog = Join-Path $taskOutput ('collector-host-' + [guid]::NewGuid().ToString('N') + '.jsonl')
$taskPreviousPath = $env:DADA_DIAG_LOG_PATH
try {
    $env:DADA_DIAG_LOG_PATH = $taskLog
    $taskRunOutput = @(& $taskBinary)
    if ($LASTEXITCODE -ne 0) { throw "Host collector failed: $LASTEXITCODE" }
} finally { $env:DADA_DIAG_LOG_PATH = $taskPreviousPath }
$taskLines = @(Get-Content -LiteralPath $taskLog | ForEach-Object { $_ | ConvertFrom-Json })
if ($taskLines.Count -ne 2 -or $taskLines[0].mode -ne 'SMEM-read-only' -or
    $taskLines[0].driverWritesEnabled -ne $false -or $taskLines[1].sample -ne 0 -or
    $taskLines[1].win32Error -ne 2) {
    throw 'Expected the absent-device path; do not treat an existing device as a host-only test.'
}
@{schemaVersion=1; testedAt=(Get-Date).ToString('o'); test='collector-missing-device-json';
  passed=$true; target='Windows-x64-host-test'; sampleCount=1; hardwareAccessed=$false;
  windowsArm64Verified=$false; outputPath=$taskLog; output=$taskRunOutput;
  compilerSha256=(Get-FileHash -LiteralPath $Compiler).Hash.ToLowerInvariant();
  sourceSha256=(Get-FileHash -LiteralPath (Join-Path $taskSource 'diag_collector.c')).Hash.ToLowerInvariant();
  binarySha256=(Get-FileHash -LiteralPath $taskBinary).Hash.ToLowerInvariant()} |
    ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $taskOutput 'collector-host-test.json') -Encoding utf8
Write-Output 'Host collector records a missing device as Win32 error 2; two JSON lines validated.'
