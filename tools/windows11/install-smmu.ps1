param(
    [Parameter(Mandatory=$true)][string]$Incoming
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This package is for Xiaomi 15 (dada) ARM64 only.'
}

$receipt = Get-Content "$Incoming\verification.json" -Raw | ConvertFrom-Json
if (!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged) {
    throw 'Unverified dada_smmu package.'
}

foreach ($rel in @('package/dada_smmu.sys', 'package/dada_smmu.inf', 'package/dada_smmu.cat')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { throw 'Missing devgen.exe in C:\Dada or C:\Dada\Tools' }

$instance = 'ROOT\DEVGEN\DADASMMU'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance | Out-Null
    Start-Sleep -Milliseconds 300
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_smmu\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force | Out-Null
        $curPub = $null
    }
}

& pnputil.exe /add-driver "$Incoming\package\dada_smmu.inf"
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_smmu stage failed: $LASTEXITCODE" }

& $devgen /add /bus ROOT /instanceid DADASMMU /hardwareid 'ROOT\DADASMMU'
if ($LASTEXITCODE -ne 0) { throw "devgen DADASMMU failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_smmu.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_smmu install failed: $LASTEXITCODE" }
Write-Host "dada_smmu pnputil exit code: $LASTEXITCODE"

Start-Sleep -Seconds 1
if (Test-Path "$PSScriptRoot\read-smmu.ps1") {
    & "$PSScriptRoot\read-smmu.ps1"
}
