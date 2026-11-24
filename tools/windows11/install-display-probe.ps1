param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'This probe is for dada ARM64 only.'}
$receipt=Get-Content "$Incoming\verification.json" -Raw|ConvertFrom-Json
if(!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged){throw 'Unverified display package.'}
foreach($name in @('dada_display_probe.sys','dada_display_probe.inf','dada_display_probe.cat')) {
    $entry=$receipt.files.PSObject.Properties["package/$name"].Value
    $path=Join-Path "$Incoming\package" $name
    if(!$entry -or (Get-Item $path).Length -ne $entry.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256){throw "Deployment hash differs: $name"}
}
if(Get-CimInstance Win32_SystemDriver -Filter "Name='dada_display_probe'"){throw 'Inspect the existing display probe before replacing it.'}
& sc.exe create dada_display_probe type= kernel start= demand error= normal binPath= "$Incoming\package\dada_display_probe.sys"
if($LASTEXITCODE -ne 0){throw "Create probe failed: $LASTEXITCODE"}
& sc.exe start dada_display_probe
if($LASTEXITCODE -ne 0){throw "Load probe failed: $LASTEXITCODE"}
& "$Incoming\read-display-probe.ps1"
