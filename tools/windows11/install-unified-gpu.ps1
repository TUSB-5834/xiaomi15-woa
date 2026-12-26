param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64'){throw 'This unified GPU miniport is for dada ARM64 only.'}
$Incoming=(Get-Item $Incoming).FullName
$verifyPath=Join-Path $Incoming 'verification.json'
if(!(Test-Path $verifyPath)){throw 'Missing verification.json; supply a signed unified GPU deployment directory.'}
$receipt=Get-Content $verifyPath -Raw|ConvertFrom-Json
if($receipt.packageWithdrawn){throw 'This unified GPU package was withdrawn after a device failure.'}
if(!$receipt.driverSignatureVerified -or !$receipt.catalogSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged){throw 'Unverified unified GPU package.'}
foreach($prop in $receipt.files.PSObject.Properties) {
    $rel=$prop.Name -replace '/','\'
    $entry=$prop.Value
    $path=Join-Path $Incoming $rel
    if(!(Test-Path $path) -or (Get-Item $path).Length -ne $entry.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256){throw "Deployment hash differs: $($prop.Name)"}
}
$pkgDir="$Incoming\package"
$infPath=Join-Path $pkgDir 'dada_adreno.inf'
$sysPath=Join-Path $pkgDir 'dada_adreno.sys'
if(!(Test-Path $infPath) -or !(Test-Path $sysPath)){throw 'Missing dada_adreno.inf or dada_adreno.sys.'}
$inf=Get-Content $infPath -Raw
if($inf -match 'ROOT\\BasicDisplay' -or $inf -notmatch 'ACPI\\DADG0830'){throw 'Unified ACPI\DADG0830 package required.'}
$versionMatch=[regex]::Match($inf,'(?m)^DriverVer\s*=\s*[^,\r\n]+,\s*(\d+\.\d+\.\d+\.\d+)\s*$')
$version=[Diagnostics.FileVersionInfo]::GetVersionInfo($sysPath)
$fixedVersion=@($version.FileMajorPart,$version.FileMinorPart,$version.FileBuildPart,$version.FilePrivatePart) -join '.'
if(!$versionMatch.Success -or $fixedVersion -ne $versionMatch.Groups[1].Value){throw 'SYS version resource differs from INF DriverVer; dxgkrnl will reject the adapter.'}
$legacy=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
if($legacy.Count -gt 0){throw 'Legacy ACPI\DADG8750 is still present; boot unified R60 firmware first.'}
$devices=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\QCOM0F36\*' -or $_.InstanceId -like 'ACPI\DADG0830\*'})
if($devices.Count -ne 1){throw 'Boot the unified R60/R62 image and verify ACPI\QCOM0F36 or ACPI\DADG0830 is present first.'}
$instance=$devices[0].InstanceId
$hwId=if($instance -like 'ACPI\QCOM0F36\*'){'ACPI\QCOM0F36'}else{'ACPI\DADG0830'}
$oldInf=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_DriverInfPath).Data
$oldService=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_Service).Data
$problem=(Get-PnpDeviceProperty -InstanceId $instance -KeyName DEVPKEY_Device_ProblemCode).Data
if($oldService -eq 'BasicDisplay') {
    if($problem -ne 0 -or $oldInf -ne 'display.inf'){throw 'Validate inbox BasicDisplay on R60/R62 before replacing its miniport.'}
}elseif($oldService -in @('dada_adreno','qcdxkm8750') -and $problem -in @(0,14,43)) {
    $oldInf='display.inf';$oldService='BasicDisplay'
}else{throw "Unexpected adapter binding: service=$oldService problem=$problem inf=$oldInf"}
if(Test-Path "$Incoming\accepted.txt"){throw 'Use an unused deployment directory.'}
[ordered]@{InstanceId=$instance;HardwareId=$hwId;InfPath=$oldInf;Service=$oldService}|ConvertTo-Json|Set-Content "$Incoming\previous-adapter.json" -Encoding UTF8
$scriptDir=if(Test-Path "$Incoming\unified-gpu-install-api.ps1"){$Incoming}else{$PSScriptRoot}
. "$scriptDir\unified-gpu-install-api.ps1"
$restoreScript=if(Test-Path "$Incoming\restore-unified-gpu.ps1"){"$Incoming\restore-unified-gpu.ps1"}else{"$PSScriptRoot\restore-unified-gpu.ps1"}
$action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$restoreScript`" -Incoming `"$Incoming`""
$startup=New-ScheduledTaskTrigger -AtStartup
$startup.Delay='PT5M'
$once=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5)
$principal=New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName DadaUnifiedGpuRollback -Action $action -Trigger @($startup,$once) -Principal $principal -Settings $settings -Force|Out-Null
Start-Transcript "$Incoming\install.log" -Append|Out-Null
$sensorsWasRunning=$false
try {
    $svc=Get-Service -Name dada_sensors_service -ErrorAction SilentlyContinue
    if($svc -and $svc.Status -eq 'Running'){$sensorsWasRunning=$true;Stop-Service -Name dada_sensors_service -Force -ErrorAction SilentlyContinue;Start-Sleep -Milliseconds 500}
    & pnputil.exe /add-driver $infPath
    if($LASTEXITCODE -notin @(0,3010)){throw "Stage unified GPU failed: $LASTEXITCODE"}
    $reboot=[DadaUnifiedGpuUpdate]::Update($hwId,$infPath)
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT 7516b95f-f776-4464-8c53-06167f40cc99 684c3e69-a4f7-4014-8754-d45179a56167 1 | Out-Null
    & powercfg.exe /setacvalueindex SCHEME_CURRENT 7516b95f-f776-4464-8c53-06167f40cc99 684c3e69-a4f7-4014-8754-d45179a56167 1 | Out-Null
    & powercfg.exe /setactive SCHEME_CURRENT | Out-Null
    if($reboot){Set-ScheduledTask -TaskName DadaUnifiedGpuRollback -Trigger $startup|Out-Null}
    [ordered]@{Time=(Get-Date).ToString('o');InstanceId=$instance;RebootRequired=$reboot;PanelControlsEnabled=1;DpuDirectScanoutEnabled=0;RollbackTask='DadaUnifiedGpuRollback'}|ConvertTo-Json|Set-Content "$Incoming\install-result.json" -Encoding UTF8
    Get-Content "$Incoming\install-result.json" -Raw
}catch {
    & $restoreScript -Incoming $Incoming -Force
    throw
}finally{
    if($sensorsWasRunning){Start-Service -Name dada_sensors_service -ErrorAction SilentlyContinue}
    Stop-Transcript|Out-Null
}
