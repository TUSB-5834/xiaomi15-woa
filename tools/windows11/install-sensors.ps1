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
if (!$receipt.driverSignatureVerified -or !$receipt.serviceSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged) {
    throw 'Unverified dada_sensors package.'
}

foreach ($rel in @('package/dada_sensors.sys', 'package/dada_sensors_service.exe', 'package/dada_sensors.inf', 'package/dada_sensors.cat', 'dada_sensors_collector.exe')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

# Optionally update dada_touch first so \Device\DadaTouchDiag serves DADA_SMMU_FASTRPC_IOCTL.
if ($TouchIncoming -ne "") {
    $touchReceipt = Get-Content "$TouchIncoming\verification.json" -Raw | ConvertFrom-Json
    if (!$touchReceipt.driverSignatureVerified -or !$touchReceipt.catalogMembershipVerified) {
        throw 'Unverified dada_touch package.'
    }
    & pnputil.exe /add-driver "$TouchIncoming\package\dada_touch.inf" /install
    if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_touch update failed: $LASTEXITCODE" }
    Write-Host "dada_touch pnputil exit code: $LASTEXITCODE"
}

# Stage read-only DSP configs/registry seed to C:\ProgramData\Dada\Sensors\ro if included in $Incoming\ro
$roDest = 'C:\ProgramData\Dada\Sensors\ro'
$rwDest = 'C:\ProgramData\Dada\Sensors\rw\persist\sensors\registry\registry'
New-Item -ItemType Directory -Path $roDest -Force | Out-Null
New-Item -ItemType Directory -Path $rwDest -Force | Out-Null
if (Test-Path "$Incoming\ro") {
    Copy-Item -Path "$Incoming\ro\*" -Destination $roDest -Recurse -Force
}

New-Item -ItemType Directory -Path 'C:\Dada' -Force | Out-Null
Copy-Item -Path "$Incoming\dada_sensors_collector.exe" -Destination 'C:\Dada\dada_sensors_collector.exe' -Force

$instance = 'ROOT\DEVGEN\DADASENSORS'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
$stoppedSensorSvcs = @()
if ($existing) {
    Stop-Service -Name 'dada_sensors_service' -Force -ErrorAction SilentlyContinue
    foreach ($svcName in @('SensorService', 'SensorDataService', 'SensrSvc')) {
        $svc = Get-Service -Name $svcName -ErrorAction SilentlyContinue
        if ($svc -and $svc.Status -ne 'Stopped') {
            Stop-Service -Name $svcName -Force -ErrorAction SilentlyContinue
            $stoppedSensorSvcs += $svcName
        }
    }
    Start-Sleep -Milliseconds 500
    & pnputil.exe /remove-device $instance | Out-Null
}
& C:\Dada\devgen.exe /add /bus ROOT /instanceid DADASENSORS /hardwareid 'ROOT\DADASENSORS'
if ($LASTEXITCODE -ne 0) { throw "devgen failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_sensors.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_sensors install failed: $LASTEXITCODE" }
Write-Host "dada_sensors pnputil exit code: $LASTEXITCODE"

foreach ($svcName in $stoppedSensorSvcs) {
    Start-Service -Name $svcName -ErrorAction SilentlyContinue
}
Start-Service -Name 'dada_sensors_service'
& C:\Dada\dada_sensors_collector.exe --poll 4
