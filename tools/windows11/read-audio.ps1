$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

public static class DadaAudioDiag {
    [StructLayout(LayoutKind.Sequential)]
    public struct Snapshot {
        public uint Size;
        public uint Version;
        public int HardwareStatus;
        public int SmmuStatus;
        public uint SmmuRouteReason;
        public uint SmmuSlot0;
        public uint SmmuSlot1;
        public int GlinkStatus;
        public uint GlinkAcked;
        public uint GlinkRemoteIntents;
        public uint I2cProto;
        public int AmpProbeStatus;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpDevId;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpRevId;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpStatus2;
        public uint AmpsActive;
        public uint ShmMapHandle;
        public ulong DspBaseAddress;
        public int PlayStatus;
        public int CaptureStatus;
        public uint PlayRunning;
        public uint CaptureRunning;
        public uint PlayGraphOpen;
        public uint CaptureGraphOpen;
        public ulong PlayBytesSubmitted;
        public ulong PlayBytesCompleted;
        public ulong CaptureBytesCompleted;
        public uint LastGprOpcode;
        public uint LastGprStatus;
        public int MicStatus;
        public uint MicSdwId;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public int[] VolumeDbQ16;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] Muted;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFile(
        string lpFileName, uint dwDesiredAccess, uint dwShareMode, IntPtr lpSecurityAttributes,
        uint dwCreationDisposition, uint dwFlagsAndAttributes, IntPtr hTemplateFile);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool DeviceIoControl(
        SafeFileHandle hDevice, uint dwIoControlCode, IntPtr lpInBuffer, uint nInBufferSize,
        IntPtr lpOutBuffer, uint nOutBufferSize, out uint lpBytesReturned, IntPtr lpOverlapped);

    public static Snapshot Read() {
        using (var h = CreateFile(@"\\.\DadaAudioDiag", 0xC0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero)) {
            if (h.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error(), "Open DadaAudioDiag failed");
            int sz = Marshal.SizeOf<Snapshot>();
            IntPtr buf = Marshal.AllocHGlobal(sz);
            try {
                uint ret;
                if (!DeviceIoControl(h, 0x00222400u, IntPtr.Zero, 0, buf, (uint)sz, out ret, IntPtr.Zero)) {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "DADA_AUDIO_SNAPSHOT_IOCTL failed");
                }
                return Marshal.PtrToStructure<Snapshot>(buf);
            } finally {
                Marshal.FreeHGlobal(buf);
            }
        }
    }
}
'@

$snap = [DadaAudioDiag]::Read()
[PSCustomObject]@{
    HardwareStatus        = ('0x{0:X8}' -f $snap.HardwareStatus)
    SmmuStatus            = ('0x{0:X8}' -f $snap.SmmuStatus)
    SmmuSlots             = "$($snap.SmmuSlot0), $($snap.SmmuSlot1) (reason=$($snap.SmmuRouteReason))"
    GlinkStatus           = ('0x{0:X8} (acked={1}, intents={2})' -f $snap.GlinkStatus, $snap.GlinkAcked, $snap.GlinkRemoteIntents)
    I2cProto              = $snap.I2cProto
    AmpProbeStatus        = ('0x{0:X8}' -f $snap.AmpProbeStatus)
    Amp0x40               = ('DEVID=0x{0:X8} REVID=0x{1:X2} STS2=0x{2:X8}' -f $snap.AmpDevId[0], $snap.AmpRevId[0], $snap.AmpStatus2[0])
    Amp0x42               = ('DEVID=0x{0:X8} REVID=0x{1:X2} STS2=0x{2:X8}' -f $snap.AmpDevId[1], $snap.AmpRevId[1], $snap.AmpStatus2[1])
    AmpsActive            = $snap.AmpsActive
    ShmMapHandle          = ('0x{0:X8} @ 0x{1:X10}' -f $snap.ShmMapHandle, $snap.DspBaseAddress)
    Play                  = ('st=0x{0:X8} run={1} open={2} tx={3} done={4}' -f $snap.PlayStatus, $snap.PlayRunning, $snap.PlayGraphOpen, $snap.PlayBytesSubmitted, $snap.PlayBytesCompleted)
    Capture               = ('st=0x{0:X8} run={1} open={2} done={3}' -f $snap.CaptureStatus, $snap.CaptureRunning, $snap.CaptureGraphOpen, $snap.CaptureBytesCompleted)
    LastGpr               = ('op=0x{0:X8} st=0x{1:X8}' -f $snap.LastGprOpcode, $snap.LastGprStatus)
    Mic                   = ('st=0x{0:X8} sdwId=0x{1:X2}' -f $snap.MicStatus, $snap.MicSdwId)
    VolumeDb              = ('L={0:F1} dB (mute={1}), R={2:F1} dB (mute={3})' -f ($snap.VolumeDbQ16[0] / 65536.0), $snap.Muted[0], ($snap.VolumeDbQ16[1] / 65536.0), $snap.Muted[1])
} | Format-List
