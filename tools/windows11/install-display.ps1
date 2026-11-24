param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'This miniport is for dada ARM64 only.'}
$Incoming=(Get-Item $Incoming).FullName
$receipt=Get-Content "$Incoming\verification.json" -Raw|ConvertFrom-Json
if($receipt.packageWithdrawn){throw 'This display package was withdrawn after a device failure.'}
if(!$receipt.driverSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged){throw 'Unverified display package.'}
foreach($name in @('dada_display.sys','dada_display.inf','dada_display.cat')) {
    $entry=$receipt.files.PSObject.Properties["package/$name"].Value
    $path=Join-Path "$Incoming\package" $name
    if(!$entry -or (Get-Item $path).Length -ne $entry.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256){throw "Deployment hash differs: $name"}
}
$inf=Get-Content "$Incoming\package\dada_display.inf" -Raw
if($inf -match 'ROOT\\BasicDisplay' -or $inf -notmatch 'ACPI\\DADG8750'){throw 'Dedicated ACPI display package required.'}
$versionMatch=[regex]::Match($inf,'(?m)^DriverVer\s*=\s*[^,\r\n]+,\s*(\d+\.\d+\.\d+\.\d+)\s*$')
$version=[Diagnostics.FileVersionInfo]::GetVersionInfo("$Incoming\package\dada_display.sys")
$fixedVersion=@($version.FileMajorPart,$version.FileMinorPart,$version.FileBuildPart,$version.FilePrivatePart) -join '.'
if(!$versionMatch.Success -or $fixedVersion -ne $versionMatch.Groups[1].Value){throw 'SYS version resource differs from INF DriverVer; dxgkrnl will reject the adapter.'}
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
if($devices.Count -ne 1){throw 'Boot the verified R49 image and validate the inbox display adapter first.'}
$instance=$devices[0].InstanceId
$oldInf=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_DriverInfPath).Data
$oldService=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_ProblemCode).Data
if($oldService -eq 'BasicDisplay') {
    if($problem -ne 0 -or $oldInf -ne 'display.inf'){throw 'Validate the inbox adapter before replacing its miniport.'}
}elseif($oldService -eq 'dada_display' -and $problem -in @(0,14,43)) {
    # Replace a running or pending board miniport; retain the inbox recovery.
    $oldInf='display.inf';$oldService='BasicDisplay'
}else{throw 'Unexpected display-adapter binding'}
if(Test-Path "$Incoming\accepted.txt"){throw 'Use an unused deployment directory.'}
[ordered]@{InstanceId=$instance;InfPath=$oldInf;Service=$oldService}|ConvertTo-Json|Set-Content "$Incoming\previous-adapter.json" -Encoding UTF8
. "$Incoming\display-install-api.ps1"
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$Incoming\restore-display-adapter.ps1`""
$startup=New-ScheduledTaskTrigger -AtStartup
$startup.Delay='PT5M'
$once=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5)
$principal=New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName DadaDisplayAdapterRollback -Action $action -Trigger @($startup,$once) -Principal $principal -Settings $settings -Force|Out-Null
Start-Transcript "$Incoming\install.log" -Append|Out-Null
try {
    & pnputil.exe /add-driver "$Incoming\package\dada_display.inf"
    if($LASTEXITCODE -notin @(0,3010)){throw "Stage display failed: $LASTEXITCODE"}
    $probe=Get-Service dada_display_probe -ErrorAction SilentlyContinue
    if($probe -and $probe.Status -eq 'Running') {Stop-Service $probe;$probe.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(10))}
    $reboot=[DadaDisplayDriverUpdate]::Update('ACPI\DADG8750',"$Incoming\package\dada_display.inf")
    if($reboot){Set-ScheduledTask -TaskName DadaDisplayAdapterRollback -Trigger $startup|Out-Null}
    [ordered]@{Time=(Get-Date).ToString('o');InstanceId=$instance;RebootRequired=$reboot;PanelControlsEnabled=0;RollbackTask='DadaDisplayAdapterRollback'}|ConvertTo-Json|Set-Content "$Incoming\install-result.json" -Encoding UTF8
    Get-Content "$Incoming\install-result.json" -Raw
}catch {
    & "$Incoming\restore-display-adapter.ps1" -Force
    throw
}finally{Stop-Transcript|Out-Null}
