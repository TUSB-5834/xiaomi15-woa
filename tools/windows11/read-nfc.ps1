$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public static class DadaNfcDiagNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    [DllImport("winscard.dll")]
    static extern int SCardEstablishContext(uint scope, IntPtr r1, IntPtr r2, out IntPtr ctx);
    [DllImport("winscard.dll", CharSet=CharSet.Unicode)]
    static extern int SCardListReadersW(IntPtr ctx, string groups, char[] readers, ref uint cch);
    [DllImport("winscard.dll")]
    static extern int SCardReleaseContext(IntPtr ctx);

    public static byte[] ReadSnapshot() {
        IntPtr h = CreateFileW(@"\\.\DadaNfcHw", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open \\\\.\\DadaNfcHw failed: win32=" + Marshal.GetLastWin32Error());
        try {
            byte[] buf = new byte[160];
            uint ret;
            if (!DeviceIoControl(h, 0x00226180u, null, 0u, buf, 160u, out ret, IntPtr.Zero) || ret != 160u)
                throw new Exception("DADA_NFC_SNAPSHOT_IOCTL failed: win32=" + Marshal.GetLastWin32Error() + " bytes=" + ret);
            return buf;
        } finally {
            CloseHandle(h);
        }
    }

    public static string[] ListSmartCardReaders() {
        IntPtr ctx;
        int rc = SCardEstablishContext(2u, IntPtr.Zero, IntPtr.Zero, out ctx);
        if (rc != 0)
            return new string[] { "(SCardEstablishContext=0x" + rc.ToString("x8") + ")" };
        try {
            uint cch = 0u;
            rc = SCardListReadersW(ctx, null, null, ref cch);
            if (rc != 0 || cch == 0u)
                return new string[0];
            char[] buf = new char[cch];
            rc = SCardListReadersW(ctx, null, buf, ref cch);
            if (rc != 0)
                return new string[0];
            string all = new string(buf, 0, (int)cch);
            string[] parts = all.Split(new char[] { '\0' }, StringSplitOptions.RemoveEmptyEntries);
            return parts;
        } finally {
            SCardReleaseContext(ctx);
        }
    }
}
'@

$fields = @(
    'Size', 'Version', 'Status', 'HwMapped', 'SessionOpen', 'Identified', 'RfModeArmed',
    'TransportMode', 'GeniProto', 'GeniFifoDepth', 'PdcVersion', 'ClkreqWakeupEn',
    'GpioResetVal', 'GpioClkreqVal', 'GpioIrqVal',
    'NciVersion', 'St54lHwRev', 'St54lFwVersion',
    'TxFrames', 'RxFrames', 'BootFrames', 'PropNtfDropped', 'Sync7eStripped',
    'RfDiscoverNtfs', 'RfActivatedNtfs', 'MifareClassicTags', 'I2cNackRetries',
    'PllErrorCount', 'ErrorCount', 'LastI2cIrq', 'LastTxHdr', 'LastRxHdr',
    'OpenCount', 'CloseCount', 'SelftestCount', 'PendingReadCount',
    'GccVoteSaved', 'TlmmGpio35IntrCfg', 'PdcPin68Cfg', 'Reserved'
)

$out = [ordered]@{ Time = (Get-Date).ToString('o') }
try {
    $raw = [DadaNfcDiagNative]::ReadSnapshot()
    $snap = [ordered]@{}
    for ($i = 0; $i -lt $fields.Count; $i++) {
        $snap[$fields[$i]] = [BitConverter]::ToUInt32($raw, $i * 4)
    }
    $snap.Status = '0x{0:x8}' -f $snap.Status
    $snap.PdcVersion = '0x{0:x8}' -f $snap.PdcVersion
    $snap.NciVersion = '0x{0:x2}' -f $snap.NciVersion
    $snap.St54lHwRev = '0x{0:x2}' -f $snap.St54lHwRev
    $snap.St54lFwVersion = '0x{0:x8}' -f $snap.St54lFwVersion
    $snap.LastI2cIrq = '0x{0:x8}' -f $snap.LastI2cIrq
    $snap.LastTxHdr = '0x{0:x8}' -f $snap.LastTxHdr
    $snap.LastRxHdr = '0x{0:x8}' -f $snap.LastRxHdr
    $snap.GccVoteSaved = '0x{0:x8}' -f $snap.GccVoteSaved
    $snap.TlmmGpio35IntrCfg = '0x{0:x8}' -f $snap.TlmmGpio35IntrCfg
    $snap.PdcPin68Cfg = '0x{0:x8}' -f $snap.PdcPin68Cfg
    $out.Snapshot = $snap
} catch {
    $out.Error = $_.Exception.Message
}

$reg = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_nfc_hw\Parameters' -ErrorAction SilentlyContinue
if ($reg -and $null -ne $reg.InitStatus) {
    $out.HwInitStatus = '0x{0:x8}' -f ([uint32]$reg.InitStatus)
}

$out.TransportController = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADANFCHW' -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem
$out.ProximityController = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADANFC' -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem
$out.SmartCardReadersPnp = @(Get-PnpDevice -Class SmartCardReader -ErrorAction SilentlyContinue |
    Select-Object Status, FriendlyName, InstanceId, Problem)
$out.PcscReaders = @([DadaNfcDiagNative]::ListSmartCardReaders())

$out | ConvertTo-Json -Depth 6
