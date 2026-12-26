$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaHapticsNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    static IntPtr OpenReadOnly() {
        IntPtr h = CreateFileW(@"\\.\DadaHaptics", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            h = CreateFileW(@"\\.\QcomHaptics", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaHaptics failed: win32=" + Marshal.GetLastWin32Error());
        return h;
    }

    public static byte[] ReadSnapshot() {
        IntPtr h = OpenReadOnly();
        try {
            byte[] buf = new byte[160];
            uint ret;
            if (!DeviceIoControl(h, 0x002260d0u, null, 0u, buf, 160u, out ret, IntPtr.Zero) || ret != 160u)
                throw new Exception("DADA_HAPTICS_SNAPSHOT_IOCTL failed: win32=" + Marshal.GetLastWin32Error() + " bytes=" + ret);
            return buf;
        } finally {
            CloseHandle(h);
        }
    }

    public static byte[] ReadExtSnapshot() {
        IntPtr h = OpenReadOnly();
        try {
            byte[] buf = new byte[96];
            uint ret;
            if (!DeviceIoControl(h, 0x002260e8u, null, 0u, buf, 96u, out ret, IntPtr.Zero) || ret != 96u)
                return null;
            return buf;
        } finally {
            CloseHandle(h);
        }
    }
}
'@

$fields = @(
    'Size', 'Version', 'Status', 'Online', 'DisplayOn', 'Running', 'Phase',
    'SpmiVersion', 'CfgApid', 'PtnApid', 'CfgIrqOwner', 'PtnIrqOwner',
    'CfgRevMinor', 'CfgRevMajor', 'CfgType', 'CfgSubtype', 'CfgHwConfig',
    'PtnRevMinor', 'PtnRevMajor', 'PtnType', 'PtnSubtype',
    'VmaxMv', 'LraPeriodUs', 'InitialTlraUs', 'FeedbackMask', 'IntensityPercent',
    'LastAmplitude', 'LastDurationMs', 'LastHpwrStatus', 'LastFaultStatus',
    'PlayCount', 'StopCount', 'PulseRequests', 'TouchPulses', 'KeyPulses',
    'HidTriggers', 'BusyDrops', 'SuppressedOff', 'ErrorCount', 'FifoPlayCount'
)

$extFields = @(
    'Size', 'Version', 'ActiveMode', 'HboostPresent', 'HboostClamp5V',
    'SdamPresent', 'SdamNominalOhm', 'SdamTlraUs', 'TlraSource', 'ClTlraUs',
    'RcClkCalCount', 'CalCount', 'LastCalStatus', 'HwVmaxMv', 'HwHdrmMv',
    'LastEffectId', 'LastFifoSamples', 'LastFifoPeriod', 'FifoPlayCount',
    'DirectPlayCount', 'FifoDrainTimeouts', 'HboostApid', 'SdamApid', 'LastFifoLoadedFill'
)

$tlraSources = @{ 0 = 'nominal'; 1 = 'pmic_tlra_ol'; 2 = 'sdam'; 3 = 'autores_cal'; 4 = 'registry' }

$out = [ordered]@{ Time = (Get-Date).ToString('o') }
try {
    $raw = [DadaHapticsNative]::ReadSnapshot()
    $snap = [ordered]@{}
    for ($i = 0; $i -lt $fields.Count; $i++) {
        $snap[$fields[$i]] = [BitConverter]::ToUInt32($raw, $i * 4)
    }
    $snap.Status = '0x{0:x8}' -f $snap.Status
    $snap.SpmiVersion = '0x{0:x8}' -f $snap.SpmiVersion
    $snap.CfgType = '0x{0:x2}' -f $snap.CfgType
    $snap.CfgSubtype = '0x{0:x2}' -f $snap.CfgSubtype
    $snap.PtnType = '0x{0:x2}' -f $snap.PtnType
    $snap.PtnSubtype = '0x{0:x2}' -f $snap.PtnSubtype
    $snap.FeedbackMaskHex = '0x{0:x2}' -f $snap.FeedbackMask
    $out.Snapshot = $snap

    $extRaw = [DadaHapticsNative]::ReadExtSnapshot()
    if ($extRaw) {
        $ext = [ordered]@{}
        for ($i = 0; $i -lt $extFields.Count; $i++) {
            $ext[$extFields[$i]] = [BitConverter]::ToUInt32($extRaw, $i * 4)
        }
        $ext.ActiveModeName = if ($ext.ActiveMode -eq 1) { 'FIFO' } else { 'DIRECT_PLAY' }
        $ext.TlraSourceName = $tlraSources[[int]$ext.TlraSource]
        $ext.LastCalStatus = '0x{0:x8}' -f $ext.LastCalStatus
        $out.ExtSnapshot = $ext
    }
} catch {
    $out.Error = $_.Exception.Message
}

$reg = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_haptics\Parameters' -ErrorAction SilentlyContinue
if ($reg -and $null -ne $reg.InitStatus) {
    $out.InitStatus = '0x{0:x8}' -f ([uint32]$reg.InitStatus)
}
$out.Controller = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAHAPTICS' -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem
$vhfChildren = @()
if ($out.Controller) {
    $childrenProp = Get-PnpDeviceProperty -InstanceId 'ROOT\DEVGEN\DADAHAPTICS' -KeyName DEVPKEY_Device_Children -ErrorAction SilentlyContinue
    foreach ($vhfId in @($childrenProp.Data)) {
        if (!$vhfId) { continue }
        $vhfChildren += Get-PnpDevice -InstanceId $vhfId -ErrorAction SilentlyContinue |
            Select-Object Status, FriendlyName, InstanceId, Problem
        $hidProp = Get-PnpDeviceProperty -InstanceId $vhfId -KeyName DEVPKEY_Device_Children -ErrorAction SilentlyContinue
        foreach ($hidId in @($hidProp.Data)) {
            if (!$hidId) { continue }
            $vhfChildren += Get-PnpDevice -InstanceId $hidId -ErrorAction SilentlyContinue |
                Select-Object Status, FriendlyName, InstanceId, Problem
        }
    }
}
$out.HidHapticsChildren = $vhfChildren
$out | ConvertTo-Json -Depth 6
