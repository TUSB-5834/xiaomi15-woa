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
        public int RpmhStatus;
        public int SmmuStatus;
        public uint SmmuRouteReason;
        public uint SmmuSlot0;
        public uint SmmuSlot1;
        public int GlinkStatus;
        public uint GlinkAcked;
        public uint GlinkRemoteIntents;
        public uint I2cProto;
        public uint LastI2cIrq;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] GpioRstCtl;
        public int AmpProbeStatus;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpDevId;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpRevId;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpStatus1;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpStatus2;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpEint1;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpGlobalSts;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 2)] public uint[] AmpDacIn;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 4)] public uint[] AmpBootRegs;
        public uint AmpsActive;
        public uint ShmMapHandle;
        public ulong DspBaseAddress;
        public int PlayStatus;
        public int CaptureStatus;
        public uint PlayRunning;
        public uint CaptureRunning;
        public uint PlayGraphOpen;
        public uint CaptureGraphOpen;
        public uint PlayRawPeak;
        public uint PlayScaledPeak;
        public ulong PlayBytesSubmitted;
        public ulong PlayBytesCompleted;
        public ulong CaptureBytesCompleted;
        public uint LastGprOpcode;
        public uint LastGprStatus;
        public uint FailStep;
        public uint FailGprOpcode;
        public uint FailGprStatus;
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
    RpmhStatus            = ('0x{0:X8}' -f $snap.RpmhStatus)
    SmmuStatus            = ('0x{0:X8}' -f $snap.SmmuStatus)
    SmmuSlots             = "$($snap.SmmuSlot0), $($snap.SmmuSlot1) (reason=$($snap.SmmuRouteReason))"
    GlinkStatus           = ('0x{0:X8} (acked={1}, intents={2})' -f $snap.GlinkStatus, $snap.GlinkAcked, $snap.GlinkRemoteIntents)
    I2cBus                = ('proto={0} lastIrq=0x{1:X8} rstCtl=[0x{2:X4}, 0x{3:X4}]' -f $snap.I2cProto, $snap.LastI2cIrq, $snap.GpioRstCtl[0], $snap.GpioRstCtl[1])
    AmpProbeStatus        = ('0x{0:X8}' -f $snap.AmpProbeStatus)
    AmpBootRegs           = ('BLK=0x{0:X8} ASP2=0x{1:X8} VBST1=0x{2:X8} VBST2=0x{3:X8}' -f $snap.AmpBootRegs[0], $snap.AmpBootRegs[1], $snap.AmpBootRegs[2], $snap.AmpBootRegs[3])
    Amp0x40               = ('DEVID=0x{0:X8} REV=0x{1:X2} STS1=0x{2:X8} STS2=0x{3:X8} EINT1=0x{4:X8} GSTS=0x{5:X8} DAC=0x{6:X2}' -f $snap.AmpDevId[0], $snap.AmpRevId[0], $snap.AmpStatus1[0], $snap.AmpStatus2[0], $snap.AmpEint1[0], $snap.AmpGlobalSts[0], $snap.AmpDacIn[0])
    Amp0x42               = ('DEVID=0x{0:X8} REV=0x{1:X2} STS1=0x{2:X8} STS2=0x{3:X8} EINT1=0x{4:X8} GSTS=0x{5:X8} DAC=0x{6:X2}' -f $snap.AmpDevId[1], $snap.AmpRevId[1], $snap.AmpStatus1[1], $snap.AmpStatus2[1], $snap.AmpEint1[1], $snap.AmpGlobalSts[1], $snap.AmpDacIn[1])
    AmpsActive            = $snap.AmpsActive
    ShmMapHandle          = ('0x{0:X8} @ 0x{1:X10}' -f $snap.ShmMapHandle, $snap.DspBaseAddress)
    Play                  = ('st=0x{0:X8} run={1} open={2} rawPk={3} sclPk={4} tx={5} done={6}' -f $snap.PlayStatus, $snap.PlayRunning, $snap.PlayGraphOpen, $snap.PlayRawPeak, $snap.PlayScaledPeak, $snap.PlayBytesSubmitted, $snap.PlayBytesCompleted)
    Capture               = ('st=0x{0:X8} run={1} open={2} done={3}' -f $snap.CaptureStatus, $snap.CaptureRunning, $snap.CaptureGraphOpen, $snap.CaptureBytesCompleted)
    LastGpr               = ('op=0x{0:X8} st=0x{1:X8}' -f $snap.LastGprOpcode, $snap.LastGprStatus)
    FirstFail             = ('step=0x{0:X2} op=0x{1:X8} st=0x{2:X8}' -f $snap.FailStep, $snap.FailGprOpcode, $snap.FailGprStatus)
    Mic                   = ('st=0x{0:X8} sdwId=0x{1:X2}' -f $snap.MicStatus, $snap.MicSdwId)
    VolumeDb              = ('L={0:F1} dB (mute={1}), R={2:F1} dB (mute={3})' -f ($snap.VolumeDbQ16[0] / 65536.0), $snap.Muted[0], ($snap.VolumeDbQ16[1] / 65536.0), $snap.Muted[1])
} | Format-List
