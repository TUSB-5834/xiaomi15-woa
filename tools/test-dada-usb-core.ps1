param([string]$Compiler = '', [string]$OutputDirectory = '')
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskSource = Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro\src\dada-usb-power'
if (-not $Compiler) { $Compiler = Join-Path $taskRoot 'environment\tcc-0.9.27\tcc\tcc.exe' }
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $taskRoot 'artifacts\windows-usb-core' }
if (-not (Test-Path -LiteralPath $Compiler -PathType Leaf)) { throw "Missing compiler: $Compiler" }
$null = New-Item -ItemType Directory -Path $OutputDirectory -Force
$taskCases = @(
    @{name='mca-wire'; sources=@('mca_wire.c','tests\mca_wire_test.c'); headers=@('mca_wire.h')},
    @{name='smem-transport'; sources=@('smem_transport.c','tests\smem_transport_test.c'); headers=@('smem_transport.h')}
)
$taskResults = foreach ($taskCase in $taskCases) {
    $taskFiles = @($taskCase.sources | ForEach-Object { Join-Path $taskSource $_ })
    $taskBinary = Join-Path $OutputDirectory ($taskCase.name + '-test.exe')
    & $Compiler '-Wall' '-Werror' '-I' $taskSource @taskFiles '-o' $taskBinary
    if ($LASTEXITCODE -ne 0) { throw "$($taskCase.name) compilation failed: $LASTEXITCODE" }
    $taskOutput = @(& $taskBinary)
    if ($LASTEXITCODE -ne 0) { throw "$($taskCase.name) assertions failed: $LASTEXITCODE" }
    $taskOutput | Write-Host
    $taskHashes = foreach ($taskRelative in @($taskCase.sources) + @($taskCase.headers)) {
        $taskFile = Join-Path $taskSource $taskRelative
        @{path=$taskRelative; sha256=(Get-FileHash -LiteralPath $taskFile).Hash.ToLowerInvariant()}
    }
    @{name=$taskCase.name; passed=$true; sourceFiles=$taskHashes; output=$taskOutput;
      binarySha256=(Get-FileHash -LiteralPath $taskBinary).Hash.ToLowerInvariant()}
}
@{schemaVersion=1; testedAt=(Get-Date).ToString('o'); hardwareAccessed=$false;
  windowsDriverBuilt=$false; cases=@($taskResults);
  compilerSha256=(Get-FileHash -LiteralPath $Compiler).Hash.ToLowerInvariant()} |
    ConvertTo-Json -Depth 7 | Set-Content -LiteralPath (Join-Path $OutputDirectory 'host-test.json') -Encoding utf8
