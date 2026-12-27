param(
    [switch]$AllowDisplayOff,
    [switch]$Calibrate,
    [switch]$AllPresets,
    [ValidateRange(0, 12)][int]$Effect = 0,
    [ValidateRange(1, 255)][int]$Amplitude = 180,
    [ValidateRange(10, 1000)][int]$DurationMs = 80
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;

public static class DadaHapticsTester {
    [StructLayout(LayoutKind.Sequential)]
    struct SP_DEVICE_INTERFACE_DATA {
        public uint cbSize;
        public Guid InterfaceClassGuid;
        public uint Flags;
        public IntPtr Reserved;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct HIDD_ATTRIBUTES {
        public int Size;
        public ushort VendorID;
        public ushort ProductID;
        public ushort VersionNumber;
    }

    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool WriteFile(IntPtr file, byte[] buf, uint len, out uint written, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);
    [DllImport("hid.dll", SetLastError=true)]
    static extern void HidD_GetHidGuid(out Guid hidGuid);
    [DllImport("hid.dll", SetLastError=true)]
    static extern bool HidD_GetAttributes(IntPtr hid, ref HIDD_ATTRIBUTES attr);
    [DllImport("hid.dll", SetLastError=true)]
    static extern bool HidD_GetFeature(IntPtr hid, byte[] buf, uint len);
    [DllImport("hid.dll", SetLastError=true)]
    static extern bool HidD_SetOutputReport(IntPtr hid, byte[] buf, uint len);
    [DllImport("setupapi.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr SetupDiGetClassDevsW(ref Guid cls, string enumerator, IntPtr hwnd, uint flags);
    [DllImport("setupapi.dll", SetLastError=true)]
    static extern bool SetupDiEnumDeviceInterfaces(IntPtr set, IntPtr dev, ref Guid cls, uint idx, ref SP_DEVICE_INTERFACE_DATA data);
    [DllImport("setupapi.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool SetupDiGetDeviceInterfaceDetailW(IntPtr set, ref SP_DEVICE_INTERFACE_DATA data, IntPtr detail, uint size, out uint required, IntPtr dev);
    [DllImport("setupapi.dll")]
    static extern bool SetupDiDestroyDeviceInfoList(IntPtr set);

    public static void PlayIoctl(uint amp, uint ms, uint repeats, uint gap, uint flags) {
        IntPtr h = CreateFileW(@"\\.\DadaHaptics", 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaHaptics failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] req = new byte[24];
            Buffer.BlockCopy(BitConverter.GetBytes(24u), 0, req, 0, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(amp), 0, req, 4, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(ms), 0, req, 8, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(repeats), 0, req, 12, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(gap), 0, req, 16, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(flags), 0, req, 20, 4);
            uint ret;
            if (!DeviceIoControl(h, 0x0022a0d4u, req, 24u, null, 0u, out ret, IntPtr.Zero))
                throw new Exception("DADA_HAPTICS_PLAY_IOCTL failed: " + Marshal.GetLastWin32Error());
        } finally {
            CloseHandle(h);
        }
    }

    public static void PlayFifoIoctl(uint effectId, uint vmaxMv, uint periodCode, sbyte[] samples, uint repeats, uint gap, uint flags) {
        IntPtr h = CreateFileW(@"\\.\DadaHaptics", 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaHaptics failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] req = new byte[160];
            uint count = samples != null ? (uint)Math.Min(samples.Length, 128) : 0u;
            Buffer.BlockCopy(BitConverter.GetBytes(160u), 0, req, 0, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(effectId), 0, req, 4, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(vmaxMv), 0, req, 8, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(periodCode), 0, req, 12, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(count), 0, req, 16, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(repeats), 0, req, 20, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(gap), 0, req, 24, 4);
            Buffer.BlockCopy(BitConverter.GetBytes(flags), 0, req, 28, 4);
            for (int i = 0; i < (int)count; i++)
                req[32 + i] = unchecked((byte)samples[i]);
            uint ret;
            if (!DeviceIoControl(h, 0x0022a0e0u, req, 160u, null, 0u, out ret, IntPtr.Zero))
                throw new Exception("DADA_HAPTICS_FIFO_IOCTL failed: " + Marshal.GetLastWin32Error());
        } finally {
            CloseHandle(h);
        }
    }

    public static uint[] CalibrateF0(uint flags) {
        IntPtr h = CreateFileW(@"\\.\DadaHaptics", 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open DadaHaptics failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] inp = BitConverter.GetBytes(flags);
            byte[] outp = new byte[24];
            uint ret;
            if (!DeviceIoControl(h, 0x0022e0e4u, inp, 4u, outp, 24u, out ret, IntPtr.Zero) || ret != 24u)
                throw new Exception("DADA_HAPTICS_CALIBRATE_IOCTL failed: " + Marshal.GetLastWin32Error());
            uint[] vals = new uint[6];
            for (int i = 0; i < 6; i++)
                vals[i] = BitConverter.ToUInt32(outp, i * 4);
            return vals;
        } finally {
            CloseHandle(h);
        }
    }

    public static string FindSimpleHapticsHidPath() {
        Guid hidGuid;
        HidD_GetHidGuid(out hidGuid);
        IntPtr set = SetupDiGetClassDevsW(ref hidGuid, null, IntPtr.Zero, 0x12u);
        if (set == new IntPtr(-1))
            throw new Exception("SetupDiGetClassDevsW failed");
        try {
            SP_DEVICE_INTERFACE_DATA ifc = new SP_DEVICE_INTERFACE_DATA();
            ifc.cbSize = (uint)Marshal.SizeOf(typeof(SP_DEVICE_INTERFACE_DATA));
            for (uint i = 0; SetupDiEnumDeviceInterfaces(set, IntPtr.Zero, ref hidGuid, i, ref ifc); i++) {
                uint req = 0;
                SetupDiGetDeviceInterfaceDetailW(set, ref ifc, IntPtr.Zero, 0, out req, IntPtr.Zero);
                if (req < 8) continue;
                IntPtr mem = Marshal.AllocHGlobal((int)req);
                try {
                    Marshal.WriteInt32(mem, IntPtr.Size == 8 ? 8 : 6);
                    if (SetupDiGetDeviceInterfaceDetailW(set, ref ifc, mem, req, out req, IntPtr.Zero)) {
                        string path = Marshal.PtrToStringUni(IntPtr.Add(mem, 4));
                        if (path != null) {
                            if (path.IndexOf("vid_17cb&pid_8755", StringComparison.OrdinalIgnoreCase) >= 0)
                                return path;
                            IntPtr h = CreateFileW(path, 0u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
                            if (h != new IntPtr(-1)) {
                                try {
                                    HIDD_ATTRIBUTES attr = new HIDD_ATTRIBUTES();
                                    attr.Size = Marshal.SizeOf(typeof(HIDD_ATTRIBUTES));
                                    if (HidD_GetAttributes(h, ref attr) && attr.VendorID == 0x17cbu && attr.ProductID == 0x8755u)
                                        return path;
                                } finally {
                                    CloseHandle(h);
                                }
                            }
                        }
                    }
                } finally {
                    Marshal.FreeHGlobal(mem);
                }
            }
        } finally {
            SetupDiDestroyDeviceInfoList(set);
        }
        return null;
    }

    public static ushort[] ReadHidCapabilities(string hidPath) {
        IntPtr h = CreateFileW(hidPath, 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open HID haptics failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] cap = new byte[33];
            cap[0] = 1;
            if (!HidD_GetFeature(h, cap, (uint)cap.Length))
                throw new Exception("HidD_GetFeature(Report 1) failed: " + Marshal.GetLastWin32Error());
            ushort[] vals = new ushort[16];
            for (int i = 0; i < 16; i++)
                vals[i] = BitConverter.ToUInt16(cap, 1 + i * 2);
            return vals;
        } finally {
            CloseHandle(h);
        }
    }

    public static void SendHidManualTrigger(string hidPath, byte ordinal, byte intensity, byte repeats, ushort retriggerMs) {
        IntPtr h = CreateFileW(hidPath, 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open HID haptics failed: " + Marshal.GetLastWin32Error());
        try {
            byte[] outRep = new byte[6];
            outRep[0] = 3;
            outRep[1] = ordinal;
            outRep[2] = intensity;
            outRep[3] = repeats;
            outRep[4] = (byte)(retriggerMs & 0xff);
            outRep[5] = (byte)((retriggerMs >> 8) & 0xff);
            uint written;
            if (!WriteFile(h, outRep, 6u, out written, IntPtr.Zero)) {
                if (!HidD_SetOutputReport(h, outRep, 6u))
                    throw new Exception("HID Output Report 3 failed: " + Marshal.GetLastWin32Error());
            }
        } finally {
            CloseHandle(h);
        }
    }
}
'@

$flags = if ($AllowDisplayOff) { [uint32]1 } else { [uint32]0 }
$before = (& "$PSScriptRoot\read-haptics.ps1" | ConvertFrom-Json)

$calResult = $null
if ($Calibrate) {
    $cal = [DadaHapticsTester]::CalibrateF0($flags)
    $calResult = [ordered]@{
        Status = '0x{0:x8}' -f $cal[0]
        LraPeriodUs = $cal[1]
        LraFreqHz = [Math]::Round($cal[2] / 1000.0, 2)
        RcClkCalCount = '0x{0:x3}' -f $cal[3]
        TlraSource = $cal[4]
        SdamNominalOhm = $cal[5]
    }
    Start-Sleep -Milliseconds 180
}

if ($Effect -gt 0) {
    [DadaHapticsTester]::PlayFifoIoctl([uint32]$Effect, [uint32]0, [uint32]0, $null, [uint32]0, [uint32]0, $flags)
    Start-Sleep -Milliseconds 180
} elseif ($AllPresets) {
    for ($e = 1; $e -le 12; $e++) {
        [DadaHapticsTester]::PlayFifoIoctl([uint32]$e, [uint32]0, [uint32]0, $null, [uint32]0, [uint32]0, $flags)
        Start-Sleep -Milliseconds 220
    }
} else {
    # 1. Crisp linear FIFO LIGHT_CLICK (tap) -> CLICK -> HEAVY_CLICK -> DOUBLE_CLICK
    foreach ($e in @(2, 3, 4, 5)) {
        [DadaHapticsTester]::PlayFifoIoctl([uint32]$e, [uint32]0, [uint32]0, $null, [uint32]0, [uint32]0, $flags)
        Start-Sleep -Milliseconds 200
    }

    # 2. Custom linear FIFO positive-only smooth ramp (T_LRA/2, Fault = 0x00)
    [sbyte[]]$ramp = @(24, 48, 72, 96, 120, 127, 96, 48)
    [DadaHapticsTester]::PlayFifoIoctl([uint32]0, [uint32]4000, [uint32]1, $ramp, [uint32]0, [uint32]0, $flags)
    Start-Sleep -Milliseconds 220

    # 3. Continuous DIRECT_PLAY buzz/rumble pulse
    [DadaHapticsTester]::PlayIoctl([uint32]$Amplitude, [uint32]$DurationMs, [uint32]0, [uint32]27, $flags)
    Start-Sleep -Milliseconds ($DurationMs + 180)
}

# 4. Windows 11 HID SimpleHapticsController (Page 0x0E, 8 HUTRR63b waveforms) verification
$hidPath = [DadaHapticsTester]::FindSimpleHapticsHidPath()
$hidResult = [ordered]@{ DeviceInterfacePath = $hidPath }
if ($hidPath) {
    $caps = [DadaHapticsTester]::ReadHidCapabilities($hidPath)
    $hidResult.WaveformsHex = @($caps[0..7] | ForEach-Object { '0x{0:x4}' -f $_ })
    $hidResult.DurationsMs = @($caps[8..15])
    if (-not $AllowDisplayOff -or $before.Snapshot.DisplayOn -eq 1) {
        [DadaHapticsTester]::SendHidManualTrigger($hidPath, 3, 95, 0, 0) # Ordinal 3 = WAVEFORM_CLICK (FIFO)
        Start-Sleep -Milliseconds 160
        [DadaHapticsTester]::SendHidManualTrigger($hidPath, 9, 95, 0, 0) # Ordinal 9 = WAVEFORM_SUCCESS (FIFO double)
        Start-Sleep -Milliseconds 220
        [DadaHapticsTester]::SendHidManualTrigger($hidPath, 4, 90, 0, 0) # Ordinal 4 = WAVEFORM_BUZZ (DIRECT_PLAY)
        Start-Sleep -Milliseconds 220
    }
}

$after = (& "$PSScriptRoot\read-haptics.ps1" | ConvertFrom-Json)
$result = [ordered]@{
    Before = $before.Snapshot
    BeforeExt = $before.ExtSnapshot
    HidSimpleHapticsController = $hidResult
    After = $after.Snapshot
    AfterExt = $after.ExtSnapshot
}
if ($calResult) { $result.Calibration = $calResult }
$result | ConvertTo-Json -Depth 6
