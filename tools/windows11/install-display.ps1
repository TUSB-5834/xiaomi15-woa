param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'This miniport is for dada ARM64 only.'}
$Incoming=(Get-Item $Incoming).FullName
$receipt=Get-Content "$Incoming\verification.json" -Raw|ConvertFrom-Json
if(!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged){throw 'Unverified display package.'}
if($receipt.driverAuthenticodeSha256 -eq '4f57d578bfcf8f1cd3511f8b0d2fea2fe87d5734e26b1a7b21fbe2cd47e86ce8') {
    throw 'This first display miniport stalled Windows boot and has been withdrawn. Keep BasicDisplay while its startup callbacks are diagnosed.'
}
foreach($name in @('dada_display.sys','dada_display.inf','dada_display.cat')) {
    $entry=$receipt.files.PSObject.Properties["package/$name"].Value
    $path=Join-Path "$Incoming\package" $name
    if(!$entry -or (Get-Item $path).Length -ne $entry.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256){throw "Deployment hash differs: $name"}
}
$instance='ROOT\BASICDISPLAY\0000'
$device=Get-PnpDevice -InstanceId $instance
$service=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
if($service -ne 'BasicDisplay'){throw "Expected current BasicDisplay fallback, found $service"}
if(Test-Path "$Incoming\accepted.txt"){throw 'Use an unused deployment directory.'}
$device|ConvertTo-Json -Depth 5|Set-Content "$Incoming\previous-device.json" -Encoding UTF8
. "$Incoming\display-install-api.ps1"
# A bounded fallback remains available even if the new display goes blank.
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$Incoming\rollback-display.ps1`""
$startup=New-ScheduledTaskTrigger -AtStartup
$startup.Delay='PT5M'
$once=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5)
$principal=New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName DadaDisplayRollback -Action $action -Trigger @($startup,$once) -Principal $principal -Settings $settings -Force|Out-Null
Start-Transcript "$Incoming\install.log" -Append|Out-Null
try {
    & pnputil.exe /add-driver "$Incoming\package\dada_display.inf"
    if($LASTEXITCODE -notin @(0,3010)){throw "Stage display failed: $LASTEXITCODE"}
    Stop-Service dada_display_probe
    (Get-Service dada_display_probe).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(10))
    $reboot=[DadaDisplayDriverUpdate]::Update("$Incoming\package\dada_display.inf")
    if($reboot) {
        # Keep the staged package until the user's reboot; the five-minute
        # acceptance window starts at the next Windows boot.
        Set-ScheduledTask -TaskName DadaDisplayRollback -Trigger $startup|Out-Null
    }
    [ordered]@{Time=(Get-Date).ToString('o');RebootRequired=$reboot;RollbackTask='DadaDisplayRollback';Driver='dada_display'}|ConvertTo-Json|Set-Content "$Incoming\install-result.json" -Encoding UTF8
    Get-Content "$Incoming\install-result.json" -Raw
}catch {
    & "$Incoming\rollback-display.ps1" -Force
    throw
}finally{Stop-Transcript|Out-Null}
