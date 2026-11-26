param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [Parameter(Mandatory=$false)][string]$TouchIncoming = "",
    [Parameter(Mandatory=$false)][string]$SensorsIncoming = ""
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
    throw 'Unverified dada_audio package.'
}

foreach ($rel in @('package/dada_audio.sys', 'package/dada_audio.inf', 'package/dada_audio.cat')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

if ($TouchIncoming -ne "") {
    $touchReceipt = Get-Content "$TouchIncoming\verification.json" -Raw | ConvertFrom-Json
    if (!$touchReceipt.driverSignatureVerified -or !$touchReceipt.catalogMembershipVerified) {
        throw 'Unverified dada_touch package.'
    }
    & pnputil.exe /add-driver "$TouchIncoming\package\dada_touch.inf" /install
    if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_touch update failed: $LASTEXITCODE" }
    Write-Host "dada_touch pnputil exit code: $LASTEXITCODE"
}

if ($SensorsIncoming -ne "") {
    & "$PSScriptRoot\install-sensors.ps1" -Incoming $SensorsIncoming
}

$instance = 'ROOT\DEVGEN\DADAAUDIO'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /disable-device $instance | Out-Null
} else {
    & C:\Dada\devgen.exe /add /bus ROOT /instanceid DADAAUDIO /hardwareid 'ROOT\DADAAUDIO'
    if ($LASTEXITCODE -ne 0) { throw "devgen DADAAUDIO failed: $LASTEXITCODE" }
}

& pnputil.exe /add-driver "$Incoming\package\dada_audio.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_audio install failed: $LASTEXITCODE" }
Write-Host "dada_audio pnputil exit code: $LASTEXITCODE"

if ($existing) {
    & pnputil.exe /enable-device $instance
    if ($LASTEXITCODE -notin @(0, 3010)) { throw "Enable DADAAUDIO failed: $LASTEXITCODE" }
}

Start-Sleep -Seconds 2
Get-PnpDevice | Where-Object { $_.InstanceId -eq $instance -or $_.Class -in @('MEDIA', 'AudioEndpoint') } |
    Format-Table Status, Class, FriendlyName, InstanceId -AutoSize
