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
if (!$receipt.driverSignatureVerified -or !$receipt.catalogSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged) {
    throw 'Unverified dada_wwan package.'
}

foreach ($rel in @('package/dada_wwan.sys', 'package/dada_wwan.inf', 'package/dada_wwan.cat')) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (!$expected -or !(Test-Path $path) -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {
        throw "Deployment hash mismatch: $rel"
    }
}

$instance = 'ROOT\DEVGEN\DADAWWAN'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance | Out-Null
    Start-Sleep -Milliseconds 300
}
$oldOems = Get-WindowsDriver -Online -All -ErrorAction SilentlyContinue | Where-Object { $_.OriginalFileName -like '*dada_wwan.inf' }
foreach ($d in $oldOems) {
    & pnputil.exe /delete-driver $d.Driver /uninstall /force | Out-Null
}

& C:\Dada\devgen.exe /add /bus ROOT /instanceid DADAWWAN /hardwareid 'ROOT\DADAWWAN'
if ($LASTEXITCODE -ne 0) { throw "devgen failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_wwan.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_wwan install failed: $LASTEXITCODE" }
Write-Host "dada_wwan pnputil exit code: $LASTEXITCODE"

$installedSys = Get-ChildItem 'C:\Windows\System32\DriverStore\FileRepository' -Directory -Filter 'dada_wwan.inf*' | ForEach-Object { Get-ChildItem $_.FullName -Filter 'dada_wwan.sys' -File } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (!$installedSys -or (Get-FileHash $installedSys.FullName -Algorithm SHA256).Hash.ToLower() -ne $receipt.files.'package/dada_wwan.sys'.sha256) {
    throw 'DriverStore dada_wwan.sys hash mismatch after install!'
}
Write-Host "Verified DriverStore dada_wwan.sys: $($installedSys.FullName)"
Get-NetAdapter | Where-Object { $_.InterfaceDescription -like '*Xiaomi 15 5G*' } | Format-Table Name, InterfaceDescription, Status, MacAddress -AutoSize
