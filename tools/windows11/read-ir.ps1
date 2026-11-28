$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaIrSnapNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    public static byte[] ReadSnapshot() {
        IntPtr h = CreateFileW(@"\\.\DadaIr", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open \\\\.\\DadaIr failed: win32=" + Marshal.GetLastWin32Error());
        try {
            byte[] buf = new byte[168];
            uint ret;
            if (!DeviceIoControl(h, 0x00222500u, null, 0u, buf, 168u, out ret, IntPtr.Zero) || ret != 168u)
                throw new Exception("DADA_IR_SNAPSHOT_IOCTL failed: win32=" + Marshal.GetLastWin32Error() + " bytes=" + ret);
            return buf;
        } finally {
            CloseHandle(h);
        }
    }
}
'@

$out = [ordered]@{ Time = (Get-Date).ToString('o') }
try {
    $raw = [DadaIrSnapNative]::ReadSnapshot()
    $dfs = @()
    for ($i = 0; $i -lt 8; $i++) {
        $dfs += [BitConverter]::ToUInt32($raw, 64 + $i * 4)
    }
    $out.Snapshot = [ordered]@{
        Size             = [BitConverter]::ToUInt32($raw, 0)
        Version          = [BitConverter]::ToUInt32($raw, 4)
        HardwareStatus   = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 8)
        SmmuStatus       = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 12)
        SmmuRouteReason  = [BitConverter]::ToUInt32($raw, 16)
        SmmuSlot0        = [BitConverter]::ToUInt32($raw, 20)
        SmmuSlot1        = [BitConverter]::ToUInt32($raw, 24)
        SmmuS2cr         = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 28)
        ClockStatus      = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 32)
        GpiStatus        = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 36)
        SeProto          = [BitConverter]::ToUInt32($raw, 40)
        IfDisableRo      = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 44)
        GpiiIndex        = [BitConverter]::ToUInt32($raw, 48)
        GpiiEnabledMask  = '0x{0:x2}' -f [BitConverter]::ToUInt32($raw, 52)
        DfsEnabled       = [BitConverter]::ToUInt32($raw, 56)
        DfsLevelCount    = [BitConverter]::ToUInt32($raw, 60)
        DfsRatesHz       = $dfs
        SelectedClkIdx   = [BitConverter]::ToUInt32($raw, 96)
        SelectedSrcHz    = [BitConverter]::ToUInt32($raw, 100)
        SelectedDiv      = [BitConverter]::ToUInt32($raw, 104)
        ActualSpiHz      = [BitConverter]::ToUInt32($raw, 108)
        DefaultSpiHz     = [BitConverter]::ToUInt32($raw, 112)
        Gpio29SavedCtl   = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 116)
        Gpio29IdleCtl    = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 120)
        GpiErrorLog      = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 124)
        Ready            = [BitConverter]::ToUInt32($raw, 128)
        Pinned           = [BitConverter]::ToUInt32($raw, 132)
        TxCount          = [BitConverter]::ToUInt32($raw, 136)
        ErrorCount       = [BitConverter]::ToUInt32($raw, 140)
        TxBytesTotal     = [BitConverter]::ToUInt64($raw, 144)
        LastError        = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 152)
        LastErrorStep    = [BitConverter]::ToUInt32($raw, 156)
        LastCarrierHz    = [BitConverter]::ToUInt32($raw, 160)
        LastTxBytes      = [BitConverter]::ToUInt32($raw, 164)
    }
} catch {
    $out.Error = $_.Exception.Message
}

$out.Device = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAIR' -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem
$out | ConvertTo-Json -Depth 5
