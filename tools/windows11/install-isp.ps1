param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [string]$FirmwareDir = "",
    [string]$RegBlobDir = "",
    [string]$OisDir = ""
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This package is for Xiaomi 15 (dada) ARM64 only.'
}

$receipt = Get-Content "$Incoming\verification.json" -Raw | ConvertFrom-Json
if (!$receipt.driverSignatureVerified -or !$receipt.collectorSignatureVerified -or !$receipt.catalogMembershipVerified -or
    !$receipt.avstreamSignatureVerified -or !$receipt.avstreamCatalogVerified -or $receipt.privateKeyPackaged) {
    throw 'Unverified dada_isp / dada_cam_avstream package.'
}

$requiredFiles = @(
    'package/dada_isp.sys',
    'package/dada_isp_collector.exe',
    'package/dada_isp.inf',
    'package/dada_isp.cat',
    'package/dada_cam_avstream.sys',
    'package/dada_cam_avstream.inf',
    'package/dada_cam_avstream.cat',
    'dada_isp_collector.exe'
)
foreach ($rel in $requiredFiles) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

$ispDataDir = 'C:\ProgramData\Dada\Isp'
$fwDest = Join-Path $ispDataDir 'firmware'
New-Item -ItemType Directory -Path $fwDest -Force | Out-Null
if ($FirmwareDir -ne "" -and (Test-Path $FirmwareDir)) {
    Copy-Item -Path "$FirmwareDir\CAMERA_ICP.*" -Destination $fwDest -Force -ErrorAction SilentlyContinue
    Copy-Item -Path "$FirmwareDir\CAMERA_ICP_1.*" -Destination $fwDest -Force -ErrorAction SilentlyContinue
} elseif (Test-Path "$Incoming\firmware") {
    Copy-Item -Path "$Incoming\firmware\*" -Destination $fwDest -Force
}

$blobSrc = ""
if ($RegBlobDir -ne "" -and (Test-Path $RegBlobDir)) {
    $blobSrc = $RegBlobDir
} elseif (Test-Path "$Incoming\regblobs") {
    $blobSrc = "$Incoming\regblobs"
} elseif (Test-Path "$Incoming\blobs") {
    $blobSrc = "$Incoming\blobs"
}
if ($blobSrc -ne "") {
    $bins = Get-ChildItem -Path $blobSrc -Filter '*.bin' -File -ErrorAction SilentlyContinue
    foreach ($b in $bins) {
        Copy-Item -Path $b.FullName -Destination (Join-Path $ispDataDir $b.Name) -Force
    }
    Write-Host "Staged $($bins.Count) sensor register .bin blobs to $ispDataDir"
}

$oisSrc = ""
if ($OisDir -ne "" -and (Test-Path $OisDir)) {
    $oisSrc = $OisDir
} elseif (Test-Path "$Incoming\ois") {
    $oisSrc = "$Incoming\ois"
}
if ($oisSrc -ne "") {
    $oisFiles = Get-ChildItem -Path $oisSrc -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -in @('.prog', '.coeff', '.mem') }
    foreach ($o in $oisFiles) {
        Copy-Item -Path $o.FullName -Destination (Join-Path $ispDataDir $o.Name) -Force
    }
    Write-Host "Staged $($oisFiles.Count) OIS firmware blobs to $ispDataDir"
}

New-Item -ItemType Directory -Path 'C:\Dada' -Force | Out-Null
Copy-Item -Path "$Incoming\dada_isp_collector.exe" -Destination 'C:\Dada\dada_isp_collector.exe' -Force

$avInstance = 'ROOT\DEVGEN\DADACAM_AVSTREAM'
if (Get-PnpDevice -InstanceId $avInstance -ErrorAction SilentlyContinue) {
    & pnputil.exe /remove-device $avInstance | Out-Null
    Start-Sleep -Milliseconds 300
}

$ispInstance = 'ROOT\DEVGEN\DADAISP'
if (Get-PnpDevice -InstanceId $ispInstance -ErrorAction SilentlyContinue) {
    & C:\Dada\dada_isp_collector.exe shutdown 2>$null | Out-Null
    Start-Sleep -Milliseconds 300
    & pnputil.exe /remove-device $ispInstance | Out-Null
    Start-Sleep -Milliseconds 200
}

$existingDrvs = Get-WindowsDriver -Online -ErrorAction SilentlyContinue |
    Where-Object { $_.OriginalFileName -match '(^|\\)(dada_isp|dada_cam_avstream)\.inf$' }
foreach ($d in $existingDrvs) {
    Write-Host "Removing existing DriverStore package $($d.Driver) ($($d.OriginalFileName))"
    & pnputil.exe /delete-driver $d.Driver /uninstall /force | Out-Host
}

& C:\Dada\devgen.exe /add /bus ROOT /instanceid DADAISP /hardwareid 'ROOT\DADAISP'
if ($LASTEXITCODE -ne 0) { throw "devgen DADAISP failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_isp.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_isp install failed: $LASTEXITCODE" }
Write-Host "dada_isp pnputil exit code: $LASTEXITCODE"

& C:\Dada\devgen.exe /add /bus ROOT /instanceid DADACAM_AVSTREAM /hardwareid 'ROOT\DADACAM_AVSTREAM'
if ($LASTEXITCODE -ne 0) { throw "devgen DADACAM_AVSTREAM failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_cam_avstream.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_cam_avstream install failed: $LASTEXITCODE" }
Write-Host "dada_cam_avstream pnputil exit code: $LASTEXITCODE"

& pnputil.exe /scan-devices | Out-Null
Start-Sleep -Milliseconds 500

Get-PnpDevice -InstanceId @($ispInstance, $avInstance) -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem | Format-Table -AutoSize

& C:\Dada\dada_isp_collector.exe snapshot
