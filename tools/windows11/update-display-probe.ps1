param([Parameter(Mandatory=$true)][string]$Incoming,[switch]$EnableAhbDebug)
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
$existing=Get-CimInstance Win32_SystemDriver -Filter "Name='dada_display_probe'"
if(!$existing -or $existing.State -ne 'Running'){throw 'Expected existing running, unloadable display observer'}
if($existing.State -eq 'Running') {
    $before=(& "$Incoming\read-display-probe.ps1")|ConvertFrom-Json
    if($before.Mode -notin @(0,1)){throw 'Unexpected probe mode'}
    & sc.exe stop dada_display_probe
    if($LASTEXITCODE -ne 0){throw "Stop probe failed: $LASTEXITCODE"}
}
for($i=0;$i -lt 50;$i++) {
    $existing=Get-CimInstance Win32_SystemDriver -Filter "Name='dada_display_probe'"
    if($existing.State -eq 'Stopped'){break}
    Start-Sleep -Milliseconds 100
}
if($existing.State -ne 'Stopped'){throw 'Probe did not stop'}
& sc.exe config dada_display_probe start= demand binPath= "$Incoming\package\dada_display_probe.sys"
if($LASTEXITCODE -ne 0){throw "Configure failed: $LASTEXITCODE"}
$key='HKLM:\SYSTEM\CurrentControlSet\Services\dada_display_probe\Parameters'
New-Item $key -Force|Out-Null
New-ItemProperty $key -Name EnableAhbDebug -Value ([int][bool]$EnableAhbDebug) -PropertyType DWord -Force|Out-Null
& sc.exe start dada_display_probe
if($LASTEXITCODE -ne 0){throw "Start probe failed: $LASTEXITCODE"}
$w=[DadaDisplayProbeRead]::Read()
[ordered]@{Time=(Get-Date).ToString('o');Version=$w[1];Mode=$w[2];Status='0x{0:x8}'-f $w[3];AddedAhb=$w[13];ClockStatus='0x{0:x8}'-f $w[14];DisplayPower='0x{0:x8}'-f $w[8];AhbBranch='0x{0:x8}'-f $w[9];MdssVersion='0x{0:x8}'-f $w[12]}|ConvertTo-Json
