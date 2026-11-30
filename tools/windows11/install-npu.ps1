param(
    [Parameter(Mandatory=$true)]
    [string]$Incoming
)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { throw 'Missing devgen.exe in C:\Dada or C:\Dada\Tools' }

New-Item -ItemType Directory -Force -Path 'C:\ProgramData\Dada\Npu' | Out-Null

# 1. Disable MCDM companion first so dada_cdsp.sys can reload cleanly without reboot.
$mcdmDev = Get-PnpDevice | Where-Object { $_.InstanceId -eq 'ROOT\DEVGEN\DADAHEXAGON' }
if ($mcdmDev -and $mcdmDev.Status -eq 'OK') {
    Disable-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAHEXAGON' -Confirm:$false
    Start-Sleep -Seconds 1
}

# 2. Ensure exactly one CDSP transport node exists (prefer native ACPI\DADN8750 when present).
$acpiCdsp = Get-PnpDevice | Where-Object { $_.InstanceId -eq 'ACPI\DADN8750\0' -and $_.Present -eq $true }
$rootCdsp = Get-PnpDevice | Where-Object { $_.InstanceId -eq 'ROOT\DEVGEN\DADACDSP' }
if ($acpiCdsp) {
    if ($rootCdsp) {
        & $devgen /remove 'ROOT\DEVGEN\DADACDSP' | Out-Null
    }
} elseif (-not $rootCdsp) {
    & $devgen /add /bus ROOT /instanceid DADACDSP /hardwareid 'ROOT\DADACDSP'
    if ($LASTEXITCODE -ne 0) { throw "devgen DADACDSP failed: $LASTEXITCODE" }
}

# 3. Install dada_cdsp (FastRPC + CDSP PAS + SMMU Stage-1 IOMMU).
$cdspInf = Join-Path $Incoming 'cdsp\dada_cdsp.inf'
& pnputil /add-driver $cdspInf /install
if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 3010) { throw "pnputil dada_cdsp failed: $LASTEXITCODE" }

# 4. Ensure ROOT\DEVGEN\DADAHEXAGON has CompatibleID=MCDMTestDevice required by dxgkrnl!DpiAddDevice.
$needsRecreate = $true
if ($mcdmDev) {
    $compat = (Get-PnpDeviceProperty -InstanceId 'ROOT\DEVGEN\DADAHEXAGON' -KeyName 'DEVPKEY_Device_CompatibleIds' -ErrorAction SilentlyContinue).Data
    $hwid = (Get-PnpDeviceProperty -InstanceId 'ROOT\DEVGEN\DADAHEXAGON' -KeyName 'DEVPKEY_Device_HardwareIds' -ErrorAction SilentlyContinue).Data
    if ($compat -contains 'MCDMTestDevice' -and $hwid -contains 'ROOT\DADANPU') {
        $needsRecreate = $false
    } else {
        & $devgen /remove 'ROOT\DEVGEN\DADAHEXAGON' | Out-Null
    }
}
if ($needsRecreate) {
    & $devgen /add /bus ROOT /instanceid DADAHEXAGON /hardwareid 'ROOT\DADANPU' /compatibleid 'MCDMTestDevice'
    if ($LASTEXITCODE -ne 0) { throw "devgen DADAHEXAGON failed: $LASTEXITCODE" }
} else {
    Enable-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAHEXAGON' -Confirm:$false
}

# 5. Install dada_npu_mcdm (WDDM 3.0 ComputeAccelerator).
$mcdmInf = Join-Path $Incoming 'mcdm\dada_npu_mcdm.inf'
& pnputil /add-driver $mcdmInf /install
if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 3010) { throw "pnputil dada_npu_mcdm failed: $LASTEXITCODE" }

Start-Sleep -Seconds 2
Get-PnpDevice | Where-Object { $_.InstanceId -in @('ACPI\DADN8750\0','ROOT\DEVGEN\DADACDSP','ROOT\DEVGEN\DADAHEXAGON') -and $_.Present -eq $true } |
    Format-Table Status,Class,Problem,InstanceId,FriendlyName -AutoSize
Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceID -in @('ACPI\DADN8750\0','ROOT\DEVGEN\DADACDSP','ROOT\DEVGEN\DADAHEXAGON') } |
    Select-Object DeviceID,InfName,DriverVersion | Format-Table -AutoSize
Get-Service dada_cdsp,dada_npu_mcdm | Format-Table Name,Status,StartType -AutoSize
