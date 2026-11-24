param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [string]$InfVerifier = "$env:SystemDrive\Dada\Tools\infverif.exe",
    [switch]$UpdateRunning
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This CPU provider is for dada ARM64 only.'
}
$receipt = Get-Content "$Incoming\verification.json" -Raw | ConvertFrom-Json
if (!$receipt.driverSignatureVerified -or !$receipt.catalogSignatureVerified -or !$receipt.catalogMembershipVerified -or $receipt.privateKeyPackaged) {
    throw 'Unverified CPU package.'
}
foreach ($name in @('dada_cpupwr.sys', 'dada_cpupwr.inf', 'dada_cpupwr.cat')) {
    $entry = $receipt.files.PSObject.Properties["package/$name"].Value
    $path = Join-Path "$Incoming\package" $name
    if (!$entry -or (Get-Item $path).Length -ne $entry.bytes -or (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256) {
        throw "Deployment hash differs: $name"
    }
}
& $InfVerifier /w /v "$Incoming\package\dada_cpupwr.inf"
if ($LASTEXITCODE -ne 0) { throw "Windows INF verification failed: $LASTEXITCODE" }
if (Get-CimInstance Win32_SystemDriver -Filter "Name='qcom_cpupower'") {
    throw 'Inspect the existing Qualcomm PEP before replacing it.'
}
$before = (& "$Incoming\read-cpupwr.ps1") | ConvertFrom-Json
if ($UpdateRunning) {
    if ($before.Error -or $before.Mode -ne 1 -or $before.PluginRegistered -ne 1 -or $before.RegisteredMask -ne 255) {
        throw 'Require the existing registered dada PEP before staging a runtime update.'
    }
} elseif ($before.Error -or $before.Mode -ne 0 -or $before.PluginRegistered -ne 0 -or $before.SetCount -ne 0 -or $before.Fault -ne 0) {
    throw 'Require a healthy, read-only, unloadable probe before runtime installation.'
}
$before | ConvertTo-Json -Depth 6 | Set-Content "$Incoming\before-runtime.json" -Encoding UTF8
$key = 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_cpupwr'
if (!$UpdateRunning) {
    # Keep observation mode throughout installation, including any installer load.
    New-ItemProperty "$key\Parameters" -Name EnableRuntime -Value 0 -PropertyType DWord -Force | Out-Null
    & sc.exe stop dada_cpupwr
    if ($LASTEXITCODE -notin @(0,1062)) { throw "Stop probe failed: $LASTEXITCODE" }
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        $service = Get-CimInstance Win32_SystemDriver -Filter "Name='dada_cpupwr'"
        if ($service.State -eq 'Stopped') { break }
        Start-Sleep -Milliseconds 100
    }
    if ($service.State -ne 'Stopped') { throw 'CPU probe did not stop.' }
}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaCpuPowerInstall {
    [DllImport("newdev.dll", EntryPoint="DiInstallDriverW", CharSet=CharSet.Unicode, SetLastError=true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool Install(IntPtr window, string inf, uint flags, [MarshalAs(UnmanagedType.Bool)] out bool restart);
}
'@
$restart = $false
$inf = (Resolve-Path "$Incoming\package\dada_cpupwr.inf").Path
if (![DadaCpuPowerInstall]::Install([IntPtr]::Zero, $inf, 0, [ref]$restart)) {
    throw ('Primitive CPU driver install failed: ' + [Runtime.InteropServices.Marshal]::GetLastWin32Error())
}
$service = Get-CimInstance Win32_SystemDriver -Filter "Name='dada_cpupwr'"
if (!$UpdateRunning -and $service.State -ne 'Stopped') {
    $probe = (& "$Incoming\read-cpupwr.ps1") | ConvertFrom-Json
    if ($probe.Error -or $probe.Mode -ne 0 -or $probe.PluginRegistered -ne 0) { throw 'Unexpected provider state after installation.' }
    & sc.exe stop dada_cpupwr
    if ($LASTEXITCODE -notin @(0,1062)) { throw "Stop installed probe failed: $LASTEXITCODE" }
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        $service = Get-CimInstance Win32_SystemDriver -Filter "Name='dada_cpupwr'"
        if ($service.State -eq 'Stopped') { break }
        Start-Sleep -Milliseconds 100
    }
}
if (!$UpdateRunning -and $service.State -ne 'Stopped') { throw 'Installed probe did not stop.' }
if ($UpdateRunning -and $service.State -ne 'Running') { throw 'Existing PEP state changed during staging.' }
$configuration = Get-ItemProperty $key
$installed = [Environment]::ExpandEnvironmentVariables($configuration.ImagePath)
$installed = $installed -replace '^\\\?\?\\', '' -replace '^\\SystemRoot', $env:SystemRoot
if ($installed -match '^System32\\') { $installed = Join-Path $env:SystemRoot $installed }
if ($configuration.Start -ne 0 -or $configuration.Group -ne 'Boot Bus Extender' -or
    $installed -notlike '*\DriverStore\FileRepository\dada_cpupwr.inf_*\dada_cpupwr.sys') {
    throw 'Primitive installation did not select the boot-start DriverStore image.'
}
if ((Get-FileHash $installed -Algorithm SHA256).Hash.ToLower() -ne $receipt.files.'package/dada_cpupwr.sys'.sha256) {
    throw 'DriverStore CPU binary hash differs.'
}
New-ItemProperty "$key\Parameters" -Name EnableRuntime -Value 1 -PropertyType DWord -Force | Out-Null
$result = [ordered]@{
    Time = (Get-Date).ToString('o')
    SourceCommit = $receipt.sourceCommit
    ImagePath = $configuration.ImagePath
    DriverSha256 = (Get-FileHash $installed -Algorithm SHA256).Hash.ToLower()
    Start = $configuration.Start
    Group = $configuration.Group
    EnableRuntime = (Get-ItemProperty "$key\Parameters").EnableRuntime
    ServiceState = $service.State
    UpdateStagedForNextBoot = [bool]$UpdateRunning
    InstallerRequestsRestart = $restart
    RebootPerformed = $false
    RuntimeVerified = $false
} | ConvertTo-Json
$result | Set-Content "$Incoming\runtime-install.json" -Encoding UTF8
Write-Output $result
