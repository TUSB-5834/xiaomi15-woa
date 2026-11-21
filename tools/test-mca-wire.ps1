param(
    [string]$Compiler = '',
    [string]$OutputDirectory = ''
)

$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskSource = Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro\src\dada-usb-power'
if (-not $Compiler) {
    $Compiler = Join-Path $taskRoot 'environment\tcc-0.9.27\tcc\tcc.exe'
}
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $taskRoot 'artifacts\windows-usb-mca-wire'
}
if (-not (Test-Path -LiteralPath $Compiler -PathType Leaf)) {
    throw "Host C compiler is missing: $Compiler"
}
$null = New-Item -ItemType Directory -Path $OutputDirectory -Force
$taskBinary = Join-Path $OutputDirectory 'mca-wire-test.exe'
$taskFiles = @(
    (Join-Path $taskSource 'mca_wire.h'),
    (Join-Path $taskSource 'mca_wire.c'),
    (Join-Path $taskSource 'tests\mca_wire_test.c')
)
& $Compiler '-Wall' '-Werror' '-I' $taskSource $taskFiles[1] $taskFiles[2] '-o' $taskBinary
if ($LASTEXITCODE -ne 0) { throw "MCA codec compilation failed: $LASTEXITCODE" }
$taskOutput = @(& $taskBinary)
if ($LASTEXITCODE -ne 0) { throw "MCA codec assertions failed: $LASTEXITCODE" }
$taskOutput | Write-Output
$taskHashes = foreach ($taskFile in $taskFiles) {
    @{path=$taskFile.Substring($taskRoot.Length + 1); sha256=(Get-FileHash -LiteralPath $taskFile -Algorithm SHA256).Hash.ToLowerInvariant()}
}
$taskReport = @{
    schemaVersion=1
    test='mca-wire-host-abi'
    passed=$true
    testedAt=(Get-Date).ToString('o')
    hardwareAccessed=$false
    windowsDriverBuilt=$false
    compiler=@{path=$Compiler;sha256=(Get-FileHash -LiteralPath $Compiler -Algorithm SHA256).Hash.ToLowerInvariant()}
    sourceFiles=$taskHashes
    binary=@{path=$taskBinary;sha256=(Get-FileHash -LiteralPath $taskBinary -Algorithm SHA256).Hash.ToLowerInvariant()}
    output=$taskOutput
}
$taskReport | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $OutputDirectory 'host-test.json') -Encoding utf8
