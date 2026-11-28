$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaSmmuSnapNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, IntPtr input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    public static byte[] ReadSnapshot() {
        IntPtr h = CreateFileW(@"\\.\DadaSmmu", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open \\\\.\\DadaSmmu failed: win32=" + Marshal.GetLastWin32Error());
        try {
            byte[] buf = new byte[880];
            uint ret;
            if (!DeviceIoControl(h, 0x00222600u, IntPtr.Zero, 0u, buf, 880u, out ret, IntPtr.Zero) || ret != 880u)
                throw new Exception("DADA_SMMU_SNAPSHOT_IOCTL failed: win32=" + Marshal.GetLastWin32Error() + " bytes=" + ret);
            return buf;
        } finally {
            CloseHandle(h);
        }
    }
}
'@

$out = [ordered]@{ Time = (Get-Date).ToString('o') }
try {
    $raw = [DadaSmmuSnapNative]::ReadSnapshot()
    $active = [BitConverter]::ToUInt32($raw, 36)
    $clients = @()
    for ($i = 0; $i -lt $active -and $i -lt 16; $i++) {
        $off = 176 + $i * 44
        $tagBytes = $raw[$off..($off + 3)]
        $tagStr = [Text.Encoding]::ASCII.GetString($tagBytes)
        $cnt = [BitConverter]::ToUInt32($raw, $off + 4)
        $hits = [BitConverter]::ToUInt32($raw, $off + 8)
        $slots = @()
        $smrs = @()
        for ($k = 0; $k -lt $cnt -and $k -lt 4; $k++) {
            $slots += [BitConverter]::ToUInt32($raw, $off + 12 + $k * 4)
            $smrs += ('0x{0:x8}' -f [BitConverter]::ToUInt32($raw, $off + 28 + $k * 4))
        }
        $clients += [ordered]@{
            Tag   = $tagStr
            Count = $cnt
            Hits  = $hits
            Slots = $slots
            Smrs  = $smrs
        }
    }
    $out.Snapshot = [ordered]@{
        Size                = [BitConverter]::ToUInt32($raw, 0)
        Version             = [BitConverter]::ToUInt32($raw, 4)
        Ready               = [BitConverter]::ToUInt32($raw, 8)
        MappedApertureBytes = '0x{0:x}' -f [BitConverter]::ToUInt32($raw, 12)
        HardwareStatus      = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 16)
        LastError           = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 20)
        TotalRequests       = [BitConverter]::ToUInt32($raw, 24)
        TotalWrites         = [BitConverter]::ToUInt32($raw, 28)
        ErrorCount          = [BitConverter]::ToUInt32($raw, 32)
        ActiveClients       = $active
        DmaGuardReason      = [BitConverter]::ToUInt32($raw, 56)
        FreeSlots           = [BitConverter]::ToUInt32($raw, 60)
        ScannedGroups       = [BitConverter]::ToUInt32($raw, 68)
        UfsSlot             = [BitConverter]::ToUInt32($raw, 80)
        UfsSmr              = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 84)
        UfsS2cr             = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 88)
        UfsDmaPath          = [BitConverter]::ToUInt32($raw, 108)
        TouchGpiSlot        = [BitConverter]::ToUInt32($raw, 112)
        TouchQupSlot        = [BitConverter]::ToUInt32($raw, 144)
        Clients             = $clients
    }
} catch {
    $out.Error = $_.Exception.Message
}

$out.Device = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADASMMU' -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId, Problem
$out | ConvertTo-Json -Depth 6
