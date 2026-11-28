param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [Parameter(Mandatory=$false)][string]$TouchIncoming = ""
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
    throw 'Unverified dada_ir package.'
}

foreach ($rel in @('package/dada_ir.sys', 'package/dada_ir.inf', 'package/dada_ir.cat')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

if ($TouchIncoming -ne "") {
    $tr = Get-Content "$TouchIncoming\verification.json" -Raw | ConvertFrom-Json
    if (!$tr.driverSignatureVerified -or !$tr.catalogMembershipVerified -or $tr.privateKeyPackaged) {
        throw 'Unverified dada_touch package.'
    }
    foreach ($rel in @('package/dada_touch.sys', 'package/dada_touch.inf', 'package/dada_touch.cat')) {
        $expected = $tr.files.PSObject.Properties[$rel].Value
        $path = Join-Path $TouchIncoming ($rel -replace '/', '\')
        if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
            throw "Touch deployment hash mismatch: $rel"
        }
    }
    & pnputil.exe /add-driver "$TouchIncoming\package\dada_touch.inf" /install
    if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_touch update failed: $LASTEXITCODE" }
    Write-Host "dada_touch pnputil exit code: $LASTEXITCODE"
    Start-Sleep -Seconds 1
}

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { throw 'Missing devgen.exe in C:\Dada or C:\Dada\Tools' }

$instance = 'ROOT\DEVGEN\DADAIR'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance | Out-Null
    Start-Sleep -Milliseconds 300
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_ir\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force | Out-Null
        $curPub = $null
    }
}

& pnputil.exe /add-driver "$Incoming\package\dada_ir.inf"
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_ir stage failed: $LASTEXITCODE" }

& $devgen /add /bus ROOT /instanceid DADAIR /hardwareid 'ROOT\DADAIR'
if ($LASTEXITCODE -ne 0) { throw "devgen DADAIR failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_ir.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_ir install failed: $LASTEXITCODE" }
Write-Host "dada_ir pnputil exit code: $LASTEXITCODE"

Start-Sleep -Seconds 1
if (Test-Path "$PSScriptRoot\read-ir.ps1") {
    & "$PSScriptRoot\read-ir.ps1"
}
