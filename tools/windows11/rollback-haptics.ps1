$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This rollback script is for Xiaomi 15 (dada) ARM64 only.'
}

try {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaHapticsStop {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll")]
    static extern bool DeviceIoControl(IntPtr file, uint code, IntPtr inBuf, uint inSize, IntPtr outBuf, uint outSize, out uint ret, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);
    public static void Stop() {
        IntPtr h = CreateFileW(@"\\.\DadaHaptics", 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h != new IntPtr(-1)) {
            uint r;
            DeviceIoControl(h, 0x0022a0d8u, IntPtr.Zero, 0u, IntPtr.Zero, 0u, out r, IntPtr.Zero);
            CloseHandle(h);
        }
    }
}
'@ -ErrorAction SilentlyContinue
    [DadaHapticsStop]::Stop()
} catch {}

$instance = 'ROOT\DEVGEN\DADAHAPTICS'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_haptics\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force
        $curPub = $null
    }
}

Write-Host 'dada_haptics rolled back cleanly.'
