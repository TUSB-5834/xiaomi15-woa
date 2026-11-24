param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {throw 'This package is for dada ARM64 only.'}
$receipt=Get-Content "$Incoming\verification.json" -Raw|ConvertFrom-Json
if (!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged) {throw 'Unverified package.'}
foreach ($name in @('dada_keys.sys','dada_keys.inf','dada_keys.cat')) {
    $expected=$receipt.files.PSObject.Properties["package/$name"].Value
    $path=Join-Path "$Incoming\package" $name
    if (!$expected -or (Get-Item $path).Length -ne $expected.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256) {throw "Deployment hash differs: $name"}
}
$instance='ROOT\DEVGEN\DADAKEYS'
$existing=Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if (!$existing) {
    & C:\Dada\devgen.exe /add /bus ROOT /instanceid DADAKEYS /hardwareid 'ROOT\DADAKEYS'
    if($LASTEXITCODE -ne 0){throw "devgen failed: $LASTEXITCODE"}
} else {
    & pnputil.exe /disable-device $instance
    if($LASTEXITCODE -ne 0){throw "Disable failed: $LASTEXITCODE"}
}
$parameters='HKLM:\SYSTEM\CurrentControlSet\Services\dada_keys\Parameters'
New-Item -Path $parameters -Force|Out-Null
New-ItemProperty -Path $parameters -Name InputMask -PropertyType DWord -Value 0 -Force|Out-Null
& "$Incoming\prepare-keys-root.ps1"
& pnputil.exe /add-driver "$Incoming\package\dada_keys.inf" /install
if($LASTEXITCODE -notin @(0,3010)){throw "Driver install failed: $LASTEXITCODE"}
if($existing){& pnputil.exe /enable-device $instance;if($LASTEXITCODE -notin @(0,3010)){throw "Enable failed: $LASTEXITCODE"}}
& "$Incoming\read-keys.ps1"
