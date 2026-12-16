param(
    [switch]$Probe,
    [switch]$WbdiAttrs,
    [switch]$WinBioEnum
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$cli = 'C:\Dada\dada_fp_cli.exe'
$pluginsDir = Join-Path $env:SystemRoot 'System32\WinBioPlugIns'
$dbGuid = '{7F2B4D10-8A54-4C9E-B1D3-90E1C2D4F5A0}'

$out = [ordered]@{
    Time = (Get-Date).ToString('o')
    Device = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAFP' -ErrorAction SilentlyContinue |
        Select-Object Status, Class, FriendlyName, InstanceId, Problem
    WbioSrvc = Get-Service -Name WbioSrvc -ErrorAction SilentlyContinue |
        Select-Object Name, Status, StartType
    WinBioPlugIns = [ordered]@{}
    WinBioDbReg = $null
    WinBioConfigReg = $null
}

foreach ($dll in @('dada_fp_sensor.dll', 'dada_fp_engine.dll', 'dada_fp_storage.dll')) {
    $path = Join-Path $pluginsDir $dll
    if (Test-Path $path) {
        $out.WinBioPlugIns[$dll] = [ordered]@{
            Present = $true
            Bytes = (Get-Item $path).Length
            Sha256 = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
        }
    } else {
        $out.WinBioPlugIns[$dll] = [ordered]@{ Present = $false }
    }
}

$dbPath = "HKLM:\SYSTEM\CurrentControlSet\Services\WbioSrvc\Databases\$dbGuid"
if (Test-Path $dbPath) {
    $out.WinBioDbReg = Get-ItemProperty $dbPath -ErrorAction SilentlyContinue |
        Select-Object BiometricType, Attributes, AutoCreate, AutoName, InitialSize, Format, FilePath, ConnectionString
}

$cfgPath = 'HKLM:\SYSTEM\CurrentControlSet\Enum\ROOT\DEVGEN\DADAFP\Device Parameters\WinBio\Configurations\0'
if (Test-Path $cfgPath) {
    $out.WinBioConfigReg = Get-ItemProperty $cfgPath -ErrorAction SilentlyContinue |
        Select-Object SensorMode, SystemSensor, VirtualSecureMode, DatabaseId, SensorAdapterBinary, EngineAdapterBinary, StorageAdapterBinary
}

if (Test-Path $cli) {
    try {
        $out.Snapshot = (& $cli snapshot 2>&1) -join "`n"
    } catch {
        $out.SnapshotError = $_.Exception.Message
    }
    if ($Probe) {
        try {
            $out.Probe = (& $cli probe 2>&1) -join "`n"
            $out.Uid = (& $cli uid 2>&1) -join "`n"
        } catch {
            $out.ProbeError = $_.Exception.Message
        }
    }
    if ($WbdiAttrs) {
        try {
            $out.WbdiAttrs = (& $cli wbdi-attrs 2>&1) -join "`n"
        } catch {
            $out.WbdiAttrsError = $_.Exception.Message
        }
    }
    if ($WinBioEnum) {
        try {
            $out.WinBioEnum = (& $cli winbio-enum 2>&1) -join "`n"
        } catch {
            $out.WinBioEnumError = $_.Exception.Message
        }
    }
} else {
    $out.CliMissing = $cli
}

$out | ConvertTo-Json -Depth 6
