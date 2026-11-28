param(
    [ValidateSet('nec', 'samsung', 'sony12', 'sony15', 'sony20', 'pattern', 'beacon')]
    [string]$Protocol = 'nec',
    [string]$Code = '0x20DF10EF',
    [uint32]$CarrierHz = 38000,
    [uint32]$DutyPct = 30,
    [uint32]$SpiHz = 0,
    [uint32[]]$Pattern = @(),
    [int]$Repeat = 1,
    [int]$GapMs = 120
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

[uint32]$codeVal = if ($Code -match '^0[xX]([0-9a-fA-F]+)$') {
    [Convert]::ToUInt32($Matches[1], 16)
} else {
    [Convert]::ToUInt32($Code, 10)
}

function Build-NecPattern([uint32]$codeMsb) {
    $p = [System.Collections.Generic.List[uint32]]::new()
    $p.Add(9000); $p.Add(4500)
    for ($i = 0; $i -lt 32; $i++) {
        $p.Add(560)
        if ((([uint64]$codeMsb -shr (31 - $i)) -band 1) -ne 0) { $p.Add(1690) } else { $p.Add(560) }
    }
    $p.Add(560)
    return $p.ToArray()
}

function Build-SamsungPattern([uint32]$codeMsb) {
    $p = [System.Collections.Generic.List[uint32]]::new()
    $p.Add(4500); $p.Add(4500)
    for ($i = 0; $i -lt 32; $i++) {
        $p.Add(560)
        if ((([uint64]$codeMsb -shr (31 - $i)) -band 1) -ne 0) { $p.Add(1680) } else { $p.Add(560) }
    }
    $p.Add(560)
    return $p.ToArray()
}

function Build-SonyPattern([uint32]$codeLsb, [int]$bits) {
    $p = [System.Collections.Generic.List[uint32]]::new()
    $p.Add(2400)
    for ($i = 0; $i -lt $bits; $i++) {
        $p.Add(600)
        if ((([uint64]$codeLsb -shr $i) -band 1) -ne 0) { $p.Add(1200) } else { $p.Add(600) }
    }
    return $p.ToArray()
}

switch ($Protocol) {
    'nec'     { $pat = Build-NecPattern $codeVal }
    'samsung' { $pat = Build-SamsungPattern $codeVal }
    'sony12'  { $pat = Build-SonyPattern $codeVal 12; if ($CarrierHz -eq 38000) { $CarrierHz = 40000 } }
    'sony15'  { $pat = Build-SonyPattern $codeVal 15; if ($CarrierHz -eq 38000) { $CarrierHz = 40000 } }
    'sony20'  { $pat = Build-SonyPattern $codeVal 20; if ($CarrierHz -eq 38000) { $CarrierHz = 40000 } }
    'beacon'  {
        # Visible in a smartphone camera: 3x 100ms IR bursts separated by 60ms gaps.
        $pat = [uint32[]]@(100000, 60000, 100000, 60000, 100000)
    }
    'pattern' {
        if ($Pattern.Count -eq 0) { throw 'Pass -Pattern @(mark1, space1, ...) when -Protocol pattern' }
        $pat = $Pattern
    }
}

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaIrTxNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    public static byte[] SendPattern(byte[] req) {
        IntPtr h = CreateFileW(@"\\.\DadaIr", 0xC0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open \\\\.\\DadaIr failed: win32=" + Marshal.GetLastWin32Error());
        try {
            byte[] rep = new byte[24];
            uint ret;
            if (!DeviceIoControl(h, 0x00222504u, req, (uint)req.Length, rep, (uint)rep.Length, out ret, IntPtr.Zero) || ret != 24u)
                throw new Exception("DADA_IR_TRANSMIT_PATTERN_IOCTL failed: win32=" + Marshal.GetLastWin32Error() + " bytes=" + ret);
            return rep;
        } finally {
            CloseHandle(h);
        }
    }
}
'@

$reqBytes = New-Object byte[] (24 + 4 * $pat.Length)
[BitConverter]::GetBytes([uint32]$reqBytes.Length).CopyTo($reqBytes, 0)
[BitConverter]::GetBytes([uint32]1).CopyTo($reqBytes, 4)
[BitConverter]::GetBytes([uint32]$CarrierHz).CopyTo($reqBytes, 8)
[BitConverter]::GetBytes([uint32]$DutyPct).CopyTo($reqBytes, 12)
[BitConverter]::GetBytes([uint32]$SpiHz).CopyTo($reqBytes, 16)
[BitConverter]::GetBytes([uint32]$pat.Length).CopyTo($reqBytes, 20)
for ($i = 0; $i -lt $pat.Length; $i++) {
    [BitConverter]::GetBytes([uint32]$pat[$i]).CopyTo($reqBytes, 24 + $i * 4)
}

$replies = @()
for ($r = 0; $r -lt $Repeat; $r++) {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $rep = [DadaIrTxNative]::SendPattern($reqBytes)
    $sw.Stop()
    $txBytes = [BitConverter]::ToUInt32($rep, 8)
    $actualSpi = [BitConverter]::ToUInt32($rep, 12)
    $replies += [ordered]@{
        Attempt          = $r + 1
        BytesTransmitted = $txBytes
        ActualSpiHz      = $actualSpi
        ClkIdx           = [BitConverter]::ToUInt32($rep, 16)
        ClkDiv           = [BitConverter]::ToUInt32($rep, 20)
        ExpectedMs       = [Math]::Round(($txBytes * 8000.0) / $actualSpi, 2)
        ElapsedMs        = [Math]::Round($sw.Elapsed.TotalMilliseconds, 2)
    }
    if ($r + 1 -lt $Repeat) { Start-Sleep -Milliseconds $GapMs }
}

[ordered]@{
    Protocol     = $Protocol
    Code         = '0x{0:x8}' -f $codeVal
    CarrierHz    = $CarrierHz
    DutyPct      = $DutyPct
    PatternCount = $pat.Length
    TotalUs      = ($pat | Measure-Object -Sum).Sum
    Replies      = $replies
} | ConvertTo-Json -Depth 4
