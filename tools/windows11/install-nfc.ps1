param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [switch]$OnlyTransport,
    [switch]$SkipSelfTest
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
    throw 'Unverified dada_nfc package.'
}

$expectedRel = @(
    'package-hw/dada_nfc_hw.sys',
    'package-hw/dada_nfc_hw.inf',
    'package-hw/dada_nfc_hw.cat',
    'package/dada_nfc.dll',
    'package/dada_nfc.inf',
    'package/dada_nfc.cat'
)
foreach ($rel in $expectedRel) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { throw 'Missing devgen.exe in C:\Dada or C:\Dada\Tools' }

# Tear down existing UMDF client first, then KMDF transport
foreach ($instance in @('ROOT\DEVGEN\DADANFC', 'ROOT\DEVGEN\DADANFCHW')) {
    $existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
    if ($existing) {
        & pnputil.exe /remove-device $instance | Out-Null
        Start-Sleep -Milliseconds 300
    }
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_nfc(?:_hw)?\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force | Out-Null
        $curPub = $null
    }
}

# 1. Stage & instantiate ROOT\DADANFCHW (KMDF 1.33 ST54L transport, zero MMIO access in D0Entry)
& pnputil.exe /add-driver "$Incoming\package-hw\dada_nfc_hw.inf"
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_nfc_hw stage failed: $LASTEXITCODE" }

& $devgen /add /bus ROOT /instanceid DADANFCHW /hardwareid 'ROOT\DADANFCHW'
if ($LASTEXITCODE -ne 0) { throw "devgen DADANFCHW failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package-hw\dada_nfc_hw.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_nfc_hw install failed: $LASTEXITCODE" }
Write-Host "dada_nfc_hw pnputil exit code: $LASTEXITCODE"
Start-Sleep -Milliseconds 500

if ($OnlyTransport) {
    if (Test-Path "$PSScriptRoot\read-nfc.ps1") {
        & "$PSScriptRoot\read-nfc.ps1"
    }
    return
}

# Pre-flight ST54L NCI hardware self-test before UMDF NfcCx opens the session
if (!$SkipSelfTest -and (Test-Path "$PSScriptRoot\test-nfc.ps1")) {
    Write-Host "Running ST54L hardware transport self-test..."
    & "$PSScriptRoot\test-nfc.ps1" -HardwareSelfTest
}

# 2. Stage & instantiate ROOT\DADANFC (UMDF 2.33 NfcCx0102 Proximity + PC/SC SmartCard)
& pnputil.exe /add-driver "$Incoming\package\dada_nfc.inf"
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_nfc stage failed: $LASTEXITCODE" }

& $devgen /add /bus ROOT /instanceid DADANFC /hardwareid 'ROOT\DADANFC'
if ($LASTEXITCODE -ne 0) { throw "devgen DADANFC failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_nfc.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_nfc install failed: $LASTEXITCODE" }
Write-Host "dada_nfc pnputil exit code: $LASTEXITCODE"

# Ensure Smart Card service (SCardSvr) is automatic and running for PC/SC reader enumeration across reboots
$scard = Get-Service -Name SCardSvr -ErrorAction SilentlyContinue
if ($scard) {
    if ($scard.StartType -ne 'Automatic') {
        Set-Service -Name SCardSvr -StartupType Automatic -ErrorAction SilentlyContinue
    }
    if ($scard.Status -ne 'Running') {
        Start-Service -Name SCardSvr -ErrorAction SilentlyContinue
    }
}

Start-Sleep -Seconds 2
if (Test-Path "$PSScriptRoot\read-nfc.ps1") {
    & "$PSScriptRoot\read-nfc.ps1"
}
