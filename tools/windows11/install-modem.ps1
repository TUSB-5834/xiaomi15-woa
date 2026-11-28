param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [switch]$StartService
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
    throw 'Unverified dada_modem package.'
}

foreach ($rel in @('package/dada_modem.sys', 'package/dada_modem_service.exe', 'package/dada_modem.inf', 'package/dada_modem.cat', 'dada_modem_collector.exe')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

# Stage read-only firmware / PD-Mapper / RFS / EFS seed into isolated ProgramData tree (NEVER touches UFS LUNs)
foreach ($d in @('C:\ProgramData\Dada\Modem\ro\firmware', 'C:\ProgramData\Dada\Modem\ro\pd', 'C:\ProgramData\Dada\Modem\ro\rfs', 'C:\ProgramData\Dada\Modem\ro\efs', 'C:\ProgramData\Dada\Modem\rw\efs')) {
    New-Item -ItemType Directory -Path $d -Force | Out-Null
}
if (Test-Path "$Incoming\ro") {
    Copy-Item -Path "$Incoming\ro\*" -Destination 'C:\ProgramData\Dada\Modem\ro' -Recurse -Force
}

New-Item -ItemType Directory -Path 'C:\Dada' -Force | Out-Null
Copy-Item -Path "$Incoming\dada_modem_collector.exe" -Destination 'C:\Dada\dada_modem_collector.exe' -Force

$instance = 'ROOT\DEVGEN\DADAMODEM'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    Stop-Service -Name 'dada_modem_service' -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
    & pnputil.exe /remove-device $instance | Out-Null
}
# Remove stale dada_modem.inf packages so DriverStore never silently reuses an older binary with identical DriverVer
$oldOems = Get-WindowsDriver -Online -All -ErrorAction SilentlyContinue | Where-Object { $_.OriginalFileName -like '*dada_modem.inf' }
foreach ($d in $oldOems) {
    & pnputil.exe /delete-driver $d.Driver /uninstall /force | Out-Null
}
& C:\Dada\devgen.exe /add /bus ROOT /instanceid DADAMODEM /hardwareid 'ROOT\DADAMODEM'
if ($LASTEXITCODE -ne 0) { throw "devgen failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_modem.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_modem install failed: $LASTEXITCODE" }
Write-Host "dada_modem pnputil exit code: $LASTEXITCODE"

# Verify the live DriverStore binary matches the signed package hash
$installedSys = Get-ChildItem 'C:\Windows\System32\DriverStore\FileRepository' -Directory -Filter 'dada_modem.inf*' | ForEach-Object { Get-ChildItem $_.FullName -Filter 'dada_modem.sys' -File } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (!$installedSys -or (Get-FileHash $installedSys.FullName -Algorithm SHA256).Hash.ToLower() -ne $receipt.files.'package/dada_modem.sys'.sha256) {
    throw "DriverStore dada_modem.sys hash mismatch after install!"
}
Write-Host "Verified DriverStore dada_modem.sys: $($installedSys.FullName)"

if ($StartService) {
    Start-Service -Name 'dada_modem_service'
    Start-Sleep -Seconds 2
}
& C:\Dada\dada_modem_collector.exe --snapshot
