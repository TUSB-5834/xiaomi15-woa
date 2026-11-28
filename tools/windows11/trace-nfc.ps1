param([int]$Max = 400)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaNfcTraceNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);
    public static byte[] Read() {
        IntPtr h = CreateFileW(@"\\.\DadaNfcHw", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1)) throw new Exception("Open DadaNfcHw failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] buf = new byte[16 + 256 * 32];
            uint ret;
            if (!DeviceIoControl(h, 0x00226198u, null, 0u, buf, (uint)buf.Length, out ret, IntPtr.Zero))
                throw new Exception("DADA_NFC_TRACE_IOCTL failed: " + Marshal.GetLastWin32Error());
            return buf;
        } finally { CloseHandle(h); }
    }
}
'@
$raw = [DadaNfcTraceNative]::Read()
$total = [BitConverter]::ToUInt32($raw, 4)
$headCount = [BitConverter]::ToUInt32($raw, 8)
$tailNext = [BitConverter]::ToUInt32($raw, 12)
"total=$total head=$headCount tailNext=$tailNext"
function Show-Entry([int]$off) {
    $seq = [BitConverter]::ToUInt32($raw, $off)
    $dir = switch ($raw[$off + 4]) { 1 { 'TX ' } 2 { 'RX ' } 3 { 'TX*' } 4 { 'RX*' } default { '?? ' } }
    $len = $raw[$off + 5]
    $n = [Math]::Min([int]$len, 26)
    $hex = if ($n -gt 0) { [BitConverter]::ToString($raw, $off + 6, $n) } else { '' }
    $more = if ($len -gt 26) { " ..(+$($len - 26))" } else { '' }
    '{0,5} {1} [{2,3}] {3}{4}' -f $seq, $dir, $len, $hex, $more
}
for ($i = 0; $i -lt [Math]::Min($headCount, $Max); $i++) { Show-Entry (16 + $i * 32) }
if ($total -gt 160) {
    '---- tail (last frames) ----'
    $count = [Math]::Min($total - 160, 96)
    $start = if ($total - 160 -ge 96) { $tailNext } else { 0 }
    for ($k = 0; $k -lt $count; $k++) {
        $idx = ($start + $k) % 96
        Show-Entry (16 + 160 * 32 + $idx * 32)
    }
}
