param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'This probe is for dada ARM64 only.'}
$receipt=Get-Content "$Incoming\verification.json" -Raw|ConvertFrom-Json
if(!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged){throw 'Unverified CPU package.'}
foreach($name in @('dada_cpupwr.sys','dada_cpupwr.inf','dada_cpupwr.cat')) {
    $entry=$receipt.files.PSObject.Properties["package/$name"].Value
    $path=Join-Path "$Incoming\package" $name
    if(!$entry -or (Get-Item $path).Length -ne $entry.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256){throw "Deployment hash differs: $name"}
}
$existing=Get-CimInstance Win32_SystemDriver -Filter "Name='dada_cpupwr'"
if($existing){throw 'An existing CPU provider must be inspected before replacing it.'}
& sc.exe create dada_cpupwr type= kernel start= demand error= normal binPath= "$Incoming\package\dada_cpupwr.sys"
if($LASTEXITCODE -ne 0){throw "Create service failed: $LASTEXITCODE"}
$key='HKLM:\SYSTEM\CurrentControlSet\Services\dada_cpupwr\Parameters'
New-Item $key -Force|Out-Null
New-ItemProperty -Path $key -Name EnableRuntime -Value 0 -PropertyType DWord -Force|Out-Null
& sc.exe start dada_cpupwr
$loaded=$LASTEXITCODE
& "$Incoming\read-cpupwr.ps1"
if($loaded -ne 0){throw "CPU probe load failed: $loaded"}
