param(
    [ValidateRange(0, 31)][int]$FeedbackMask = 31,
    [ValidateRange(10, 100)][int]$IntensityPercent = 100
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaHapticsConfig {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    public static void Set(uint mask, uint pct) {
        IntPtr h = CreateFileW(@"\\.\DadaHaptics", 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaHaptics failed: win32=" + Marshal.GetLastWin32Error());
        try {
            byte[] buf = new byte[12];
            Buffer.BlockCopy(BitConverter.GetBytes(12u), 0, buf, 0, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(mask), 0, buf, 4, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(pct), 0, buf, 8, 4);
            uint ret;
            if (!DeviceIoControl(h, 0x0022a0dcu, buf, 12u, null, 0u, out ret, IntPtr.Zero))
                throw new Exception("DADA_HAPTICS_CONFIG_IOCTL failed: win32=" + Marshal.GetLastWin32Error());
        } finally {
            CloseHandle(h);
        }
    }
}
'@

[DadaHapticsConfig]::Set([uint32]$FeedbackMask, [uint32]$IntensityPercent)
& "$PSScriptRoot\read-haptics.ps1"
