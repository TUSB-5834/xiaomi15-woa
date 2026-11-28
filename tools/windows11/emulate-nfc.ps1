param(
    [switch]$Disable,
    [switch]$StatusOnly,
    [switch]$AllowP2p,
    [string]$AndroidPkg = 'com.miHoYo.Yuanshen',
    [string]$Uri = '',
    [string]$UidHex = '44-D7-3A-F8',
    [int]$WaitTapSeconds = 0
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class DadaNfcCeNative {
    const uint DADA_NFC_CE_CONFIG_IOCTL = 0x0022A19Cu;
    const uint DADA_NFC_CE_STATUS_IOCTL = 0x002261A0u;

    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);

    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);

    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    public static void SetConfig(bool enabled, bool preferIsoDep, byte[] uid, byte[] ndef) {
        byte[] buf = new byte[272];
        BitConverter.GetBytes(272u).CopyTo(buf, 0);
        BitConverter.GetBytes(enabled ? 1u : 0u).CopyTo(buf, 4);
        BitConverter.GetBytes(preferIsoDep ? 1u : 0u).CopyTo(buf, 8);
        uint ulen = (uid != null) ? (uint)uid.Length : 0u;
        BitConverter.GetBytes(ulen).CopyTo(buf, 12);
        if (ulen > 0) Array.Copy(uid, 0, buf, 16, (int)ulen);
        ushort nlen = (ndef != null) ? (ushort)ndef.Length : (ushort)0;
        BitConverter.GetBytes(nlen).CopyTo(buf, 26);
        if (nlen > 0) Array.Copy(ndef, 0, buf, 28, (int)nlen);

        IntPtr h = CreateFileW(@"\\.\DadaNfcHw", 0xC0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaNfcHw RW failed: " + Marshal.GetLastWin32Error());
        try {
            uint ret;
            if (!DeviceIoControl(h, DADA_NFC_CE_CONFIG_IOCTL, buf, (uint)buf.Length, null, 0u, out ret, IntPtr.Zero))
                throw new Exception("DADA_NFC_CE_CONFIG_IOCTL failed: " + Marshal.GetLastWin32Error());
        } finally {
            CloseHandle(h);
        }
    }

    public static uint[] GetStatus() {
        IntPtr h = CreateFileW(@"\\.\DadaNfcHw", 0x80000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaNfcHw RO failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] buf = new byte[48];
            uint ret;
            if (!DeviceIoControl(h, DADA_NFC_CE_STATUS_IOCTL, null, 0u, buf, (uint)buf.Length, out ret, IntPtr.Zero))
                throw new Exception("DADA_NFC_CE_STATUS_IOCTL failed: " + Marshal.GetLastWin32Error());
            uint[] fields = new uint[12];
            for (int i = 0; i < 12; i++)
                fields[i] = BitConverter.ToUInt32(buf, i * 4);
            return fields;
        } finally {
            CloseHandle(h);
        }
    }
}
'@

function Convert-StatusObj([uint32[]]$f) {
    return [ordered]@{
        Enabled           = $f[1]
        PreferIsoDep      = $f[2]
        CustomUidApplied  = $f[3]
        ListenActive      = $f[4]
        RfFieldNtfs       = $f[5]
        ListenActivations = $f[6]
        ApduCount         = $f[7]
        SelectAidCount    = $f[8]
        NdefReads         = $f[9]
        LastApduHdr       = ('0x{0:X8}' -f $f[10])
        NdefBytes         = $f[11]
    }
}

function New-NdefPayload {
    if ($Uri -ne '') {
        $uBytes = [Text.Encoding]::UTF8.GetBytes($Uri)
        $plen = 1 + $uBytes.Length
        $rec = New-Object byte[] (4 + $plen)
        $rec[0] = 0xD1 # MB=1, ME=1, SR=1, TNF=Well-Known
        $rec[1] = 0x01 # Type length = 1 ('U')
        $rec[2] = [byte]$plen
        $rec[3] = 0x55 # 'U'
        $rec[4] = 0x00 # no prefix abbreviation
        [Array]::Copy($uBytes, 0, $rec, 5, $uBytes.Length)
        return ,$rec
    }
    $typeBytes = [Text.Encoding]::ASCII.GetBytes('android.com:pkg')
    $pkgBytes  = [Text.Encoding]::UTF8.GetBytes($AndroidPkg)
    $rec = New-Object byte[] (3 + $typeBytes.Length + $pkgBytes.Length)
    $rec[0] = 0xD4 # MB=1, ME=1, SR=1, TNF=External (0x04)
    $rec[1] = [byte]$typeBytes.Length
    $rec[2] = [byte]$pkgBytes.Length
    [Array]::Copy($typeBytes, 0, $rec, 3, $typeBytes.Length)
    [Array]::Copy($pkgBytes, 0, $rec, 3 + $typeBytes.Length, $pkgBytes.Length)
    return ,$rec
}

if (!$StatusOnly) {
    if ($Disable) {
        [DadaNfcCeNative]::SetConfig($false, $false, $null, $null)
        Write-Host "CE_DISABLED=1"
    } else {
        $uidBytes = $null
        if ($UidHex -ne '') {
            $clean = ($UidHex -replace '[^0-9A-Fa-f]', '')
            if ($clean.Length -gt 0) {
                if ($clean.Length -ne 8 -and $clean.Length -ne 14) {
                    throw "UidHex must be empty, 4 bytes (8 hex chars), or 7 bytes (14 hex chars)."
                }
                $uidBytes = New-Object byte[] ($clean.Length / 2)
                for ($i = 0; $i -lt $uidBytes.Length; $i++) {
                    $uidBytes[$i] = [Convert]::ToByte($clean.Substring($i * 2, 2), 16)
                }
            }
        }
        $ndef = New-NdefPayload
        [DadaNfcCeNative]::SetConfig($true, (-not $AllowP2p.IsPresent), $uidBytes, $ndef)
        Write-Host ("CE_ARMED=1 ndefLen=$($ndef.Length) ndefHex=$([BitConverter]::ToString($ndef))")
    }
}

# Report Windows HCE & Proximity P2P OS-level status alongside ST54L CE status
$osHce = 'Unavailable'
$osProx = 'Unavailable'
try {
    Start-Service SEMgrSvc -ErrorAction SilentlyContinue
    Add-Type -AssemblyName System.Runtime.WindowsRuntime -ErrorAction SilentlyContinue
    [void][Windows.Devices.SmartCards.SmartCardEmulator,Windows.Devices.SmartCards,ContentType=WindowsRuntime]
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0].MakeGenericMethod([Windows.Devices.SmartCards.SmartCardEmulator])
    $task = $asTask.Invoke($null, @([Windows.Devices.SmartCards.SmartCardEmulator]::GetDefaultAsync()))
    if ($task.Wait(3000) -and $null -ne $task.Result) {
        $emu = $task.Result
        $osHce = "Ready (DeviceId=$($emu.DeviceId), Enablement=$($emu.EnablementPolicy))"
    } else {
        $osHce = "Null (IsSupported=$([Windows.Devices.SmartCards.SmartCardEmulator]::IsSupported()))"
    }
} catch {
    $osHce = "Error: $($_.Exception.Message)"
}
try {
    [void][Windows.Networking.Proximity.ProximityDevice,Windows.Networking.Proximity,ContentType=WindowsRuntime]
    $pd = [Windows.Networking.Proximity.ProximityDevice]::GetDefault()
    if ($pd) {
        $osProx = "Ready (MaxMessageBytes=$($pd.MaxMessageBytes), Bps=$($pd.BitsPerSecond))"
    }
} catch {
    $osProx = "Error: $($_.Exception.Message)"
}

if ($WaitTapSeconds -gt 0 -and !$Disable) {
    Write-Host "Waiting up to $WaitTapSeconds seconds for another NFC-enabled phone/reader to tap the back camera coil..."
    $deadline = (Get-Date).AddSeconds($WaitTapSeconds)
    while ((Get-Date) -lt $deadline) {
        $st = [DadaNfcCeNative]::GetStatus()
        if ($st[9] -gt 0) {
            Write-Host ("CE_TAP_OK ndefReads=$($st[9]) activations=$($st[6]) apdus=$($st[7]) rfFieldNtfs=$($st[5])")
            break
        }
        Start-Sleep -Milliseconds 250
    }
}

$finalStatus = [ordered]@{
    Time               = (Get-Date -Format o)
    WindowsHceEmulator = $osHce
    WindowsProximity   = $osProx
    Type4CardEmulation = (Convert-StatusObj ([DadaNfcCeNative]::GetStatus()))
}
$finalStatus | ConvertTo-Json -Depth 4
