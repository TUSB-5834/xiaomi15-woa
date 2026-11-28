param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [string]$FirmwareDir = ""
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This package is for Xiaomi 15 (dada) ARM64 only.'
}

$receipt = Get-Content "$Incoming\verification.json" -Raw | ConvertFrom-Json
if (!$receipt.driverSignatureVerified -or !$receipt.collectorSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged) {
    throw 'Unverified dada_isp package.'
}

foreach ($rel in @('package/dada_isp.sys', 'package/dada_isp_collector.exe', 'package/dada_isp.inf', 'package/dada_isp.cat', 'dada_isp_collector.exe')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

New-Item -ItemType Directory -Path 'C:\ProgramData\Dada\Isp\firmware' -Force | Out-Null
if ($FirmwareDir -ne "" -and (Test-Path $FirmwareDir)) {
    Copy-Item -Path "$FirmwareDir\CAMERA_ICP.*" -Destination 'C:\ProgramData\Dada\Isp\firmware' -Force -ErrorAction SilentlyContinue
    Copy-Item -Path "$FirmwareDir\CAMERA_ICP_1.*" -Destination 'C:\ProgramData\Dada\Isp\firmware' -Force -ErrorAction SilentlyContinue
} elseif (Test-Path "$Incoming\firmware") {
    Copy-Item -Path "$Incoming\firmware\*" -Destination 'C:\ProgramData\Dada\Isp\firmware' -Force
}

New-Item -ItemType Directory -Path 'C:\Dada' -Force | Out-Null
Copy-Item -Path "$Incoming\dada_isp_collector.exe" -Destination 'C:\Dada\dada_isp_collector.exe' -Force

$instance = 'ROOT\DEVGEN\DADAISP'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & C:\Dada\dada_isp_collector.exe shutdown 2>$null | Out-Null
    Start-Sleep -Milliseconds 300
    & pnputil.exe /remove-device $instance | Out-Null
}
& C:\Dada\devgen.exe /add /bus ROOT /instanceid DADAISP /hardwareid 'ROOT\DADAISP'
if ($LASTEXITCODE -ne 0) { throw "devgen failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_isp.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_isp install failed: $LASTEXITCODE" }
Write-Host "dada_isp pnputil exit code: $LASTEXITCODE"

& C:\Dada\dada_isp_collector.exe snapshot
