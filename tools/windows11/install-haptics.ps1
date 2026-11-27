param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [Parameter(Mandatory=$false)][string]$KeysIncoming = "",
    [Parameter(Mandatory=$false)][string]$TouchIncoming = "",
    [Parameter(Mandatory=$false)][string]$AudioIncoming = ""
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
    throw 'Unverified dada_haptics package.'
}

foreach ($rel in @('package/dada_haptics.sys', 'package/dada_haptics.inf', 'package/dada_haptics.cat')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { throw 'Missing devgen.exe in C:\Dada or C:\Dada\Tools' }

$instance = 'ROOT\DEVGEN\DADAHAPTICS'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance | Out-Null
    Start-Sleep -Milliseconds 300
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_haptics\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force | Out-Null
        $curPub = $null
    }
}

& pnputil.exe /add-driver "$Incoming\package\dada_haptics.inf"
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_haptics stage failed: $LASTEXITCODE" }

& $devgen /add /bus ROOT /instanceid DADAHAPTICS /hardwareid 'ROOT\DADAHAPTICS'
if ($LASTEXITCODE -ne 0) { throw "devgen DADAHAPTICS failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_haptics.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_haptics install failed: $LASTEXITCODE" }
Write-Host "dada_haptics pnputil exit code: $LASTEXITCODE"

if ($KeysIncoming -ne "") {
    $kr = Get-Content "$KeysIncoming\verification.json" -Raw | ConvertFrom-Json
    if (!$kr.driverSignatureVerified -or !$kr.catalogMembershipVerified) { throw 'Unverified dada_keys package.' }
    & pnputil.exe /add-driver "$KeysIncoming\package\dada_keys.inf" /install
    if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_keys update failed: $LASTEXITCODE" }
    Write-Host "dada_keys pnputil exit code: $LASTEXITCODE"
    if (Test-Path "$PSScriptRoot\read-keys.ps1") {
        & "$PSScriptRoot\read-keys.ps1" -InputMask 7 | Out-Null
    }
}

if ($TouchIncoming -ne "") {
    $tr = Get-Content "$TouchIncoming\verification.json" -Raw | ConvertFrom-Json
    if (!$tr.driverSignatureVerified -or !$tr.catalogMembershipVerified) { throw 'Unverified dada_touch package.' }
    & pnputil.exe /add-driver "$TouchIncoming\package\dada_touch.inf" /install
    if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_touch update failed: $LASTEXITCODE" }
    Write-Host "dada_touch pnputil exit code: $LASTEXITCODE"
}

if ($AudioIncoming -ne "") {
    & "$PSScriptRoot\install-audio.ps1" -Incoming $AudioIncoming
}

Start-Sleep -Seconds 1
if (Test-Path "$PSScriptRoot\read-haptics.ps1") {
    & "$PSScriptRoot\read-haptics.ps1"
}
