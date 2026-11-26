param(
    [ValidateSet('play', 'capture', 'loopback')][string]$Mode = 'loopback',
    [int]$DurationMs = 2500,
    [double]$ToneAmp = 0.35,
    [string]$WavOut = 'C:\Dada\mic-capture.wav'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

public static class DadaWinMmTest {
    [StructLayout(LayoutKind.Sequential)]
    public struct WAVEFORMATEX {
        public ushort wFormatTag;
        public ushort nChannels;
        public uint nSamplesPerSec;
        public uint nAvgBytesPerSec;
        public ushort nBlockAlign;
        public ushort wBitsPerSample;
        public ushort cbSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct WAVEHDR {
        public IntPtr lpData;
        public uint dwBufferLength;
        public uint dwBytesRecorded;
        public IntPtr dwUser;
        public uint dwFlags;
        public uint dwLoops;
        public IntPtr lpNext;
        public IntPtr reserved;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct WAVEOUTCAPS {
        public ushort wMid;
        public ushort wPid;
        public uint vDriverVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string szPname;
        public uint dwFormats;
        public ushort wChannels;
        public ushort wReserved1;
        public uint dwSupport;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct WAVEINCAPS {
        public ushort wMid;
        public ushort wPid;
        public uint vDriverVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string szPname;
        public uint dwFormats;
        public ushort wChannels;
        public ushort wReserved1;
    }

    [DllImport("winmm.dll", CharSet = CharSet.Unicode)] public static extern uint waveOutGetNumDevs();
    [DllImport("winmm.dll", CharSet = CharSet.Unicode)] public static extern int waveOutGetDevCaps(IntPtr uDeviceID, out WAVEOUTCAPS pwoc, uint cbwoc);
    [DllImport("winmm.dll")] public static extern int waveOutOpen(out IntPtr phwo, uint uDeviceID, ref WAVEFORMATEX pwfx, IntPtr dwCallback, IntPtr dwInstance, uint fdwOpen);
    [DllImport("winmm.dll")] public static extern int waveOutPrepareHeader(IntPtr hwo, IntPtr pwh, uint cbwh);
    [DllImport("winmm.dll")] public static extern int waveOutUnprepareHeader(IntPtr hwo, IntPtr pwh, uint cbwh);
    [DllImport("winmm.dll")] public static extern int waveOutWrite(IntPtr hwo, IntPtr pwh, uint cbwh);
    [DllImport("winmm.dll")] public static extern int waveOutReset(IntPtr hwo);
    [DllImport("winmm.dll")] public static extern int waveOutClose(IntPtr hwo);

    [DllImport("winmm.dll", CharSet = CharSet.Unicode)] public static extern uint waveInGetNumDevs();
    [DllImport("winmm.dll", CharSet = CharSet.Unicode)] public static extern int waveInGetDevCaps(IntPtr uDeviceID, out WAVEINCAPS pwic, uint cbwic);
    [DllImport("winmm.dll")] public static extern int waveInOpen(out IntPtr phwi, uint uDeviceID, ref WAVEFORMATEX pwfx, IntPtr dwCallback, IntPtr dwInstance, uint fdwOpen);
    [DllImport("winmm.dll")] public static extern int waveInPrepareHeader(IntPtr hwi, IntPtr pwh, uint cbwh);
    [DllImport("winmm.dll")] public static extern int waveInUnprepareHeader(IntPtr hwi, IntPtr pwh, uint cbwh);
    [DllImport("winmm.dll")] public static extern int waveInAddBuffer(IntPtr hwi, IntPtr pwh, uint cbwh);
    [DllImport("winmm.dll")] public static extern int waveInStart(IntPtr hwi);
    [DllImport("winmm.dll")] public static extern int waveInStop(IntPtr hwi);
    [DllImport("winmm.dll")] public static extern int waveInReset(IntPtr hwi);
    [DllImport("winmm.dll")] public static extern int waveInClose(IntPtr hwi);

    public static int FindOutDevice() {
        uint n = waveOutGetNumDevs();
        for (uint i = 0; i < n; i++) {
            WAVEOUTCAPS c;
            if (waveOutGetDevCaps((IntPtr)i, out c, (uint)Marshal.SizeOf(typeof(WAVEOUTCAPS))) == 0) {
                Console.WriteLine(String.Format("[WaveOut {0}] {1} (ch={2})", i, c.szPname, c.wChannels));
                if (c.szPname.IndexOf("Xiaomi", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.szPname.IndexOf("CS35L43", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.szPname.IndexOf("扬声器", StringComparison.OrdinalIgnoreCase) >= 0) {
                    return (int)i;
                }
            }
        }
        return -1;
    }

    public static int FindInDevice() {
        uint n = waveInGetNumDevs();
        for (uint i = 0; i < n; i++) {
            WAVEINCAPS c;
            if (waveInGetDevCaps((IntPtr)i, out c, (uint)Marshal.SizeOf(typeof(WAVEINCAPS))) == 0) {
                Console.WriteLine(String.Format("[WaveIn  {0}] {1} (ch={2})", i, c.szPname, c.wChannels));
                if (c.szPname.IndexOf("Xiaomi", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.szPname.IndexOf("WCD9395", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    c.szPname.IndexOf("麦克风", StringComparison.OrdinalIgnoreCase) >= 0) {
                    return (int)i;
                }
            }
        }
        return -1;
    }

    public static byte[] BuildStereoSine(int durationMs, double amp) {
        int frames = (48000 * durationMs) / 1000;
        byte[] pcm = new byte[frames * 4];
        int fadeFrames = Math.Min(2400, frames / 4);
        for (int i = 0; i < frames; i++) {
            double env = 1.0;
            if (i < fadeFrames) env = (double)i / fadeFrames;
            else if (i > frames - fadeFrames) env = (double)(frames - i) / fadeFrames;
            short left  = (short)Math.Round(amp * env * 32767.0 * Math.Sin(2.0 * Math.PI * 440.0 * i / 48000.0));
            short right = (short)Math.Round(amp * env * 32767.0 * Math.Sin(2.0 * Math.PI * 660.0 * i / 48000.0));
            pcm[i * 4 + 0] = (byte)(left & 0xFF);
            pcm[i * 4 + 1] = (byte)((left >> 8) & 0xFF);
            pcm[i * 4 + 2] = (byte)(right & 0xFF);
            pcm[i * 4 + 3] = (byte)((right >> 8) & 0xFF);
        }
        return pcm;
    }

    public static void WriteWav(string path, byte[] pcm) {
        using (var fs = new FileStream(path, FileMode.Create, FileAccess.Write))
        using (var bw = new BinaryWriter(fs)) {
            bw.Write(System.Text.Encoding.ASCII.GetBytes("RIFF"));
            bw.Write(36 + pcm.Length);
            bw.Write(System.Text.Encoding.ASCII.GetBytes("WAVEfmt "));
            bw.Write(16);
            bw.Write((ushort)1);
            bw.Write((ushort)2);
            bw.Write((uint)48000);
            bw.Write((uint)(48000 * 4));
            bw.Write((ushort)4);
            bw.Write((ushort)16);
            bw.Write(System.Text.Encoding.ASCII.GetBytes("data"));
            bw.Write(pcm.Length);
            bw.Write(pcm);
        }
    }
}
'@

$outId = [DadaWinMmTest]::FindOutDevice()
$inId  = [DadaWinMmTest]::FindInDevice()
if ($Mode -in @('play', 'loopback') -and $outId -lt 0) { throw 'Xiaomi 15 speaker WaveOut endpoint not found' }
if ($Mode -in @('capture', 'loopback') -and $inId -lt 0) { throw 'Xiaomi 15 microphone WaveIn endpoint not found' }

$wfx = New-Object DadaWinMmTest+WAVEFORMATEX
$wfx.wFormatTag = 1
$wfx.nChannels = 2
$wfx.nSamplesPerSec = 48000
$wfx.wBitsPerSample = 16
$wfx.nBlockAlign = 4
$wfx.nAvgBytesPerSec = 192000
$wfx.cbSize = 0

$hwo = [IntPtr]::Zero
$hwi = [IntPtr]::Zero
$outPtr = [IntPtr]::Zero
$inPtr  = [IntPtr]::Zero
$outHdrPtr = [IntPtr]::Zero
$inHdrPtr  = [IntPtr]::Zero
$hdrSzInt  = [Runtime.InteropServices.Marshal]::SizeOf([type][DadaWinMmTest+WAVEHDR])
$hdrSz     = [uint32]$hdrSzInt

try {
    if ($Mode -in @('capture', 'loopback')) {
        $capBytes = [int]((48000 * $DurationMs / 1000) * 4)
        $inPtr = [Runtime.InteropServices.Marshal]::AllocHGlobal($capBytes)
        [Runtime.InteropServices.Marshal]::Copy((New-Object byte[] $capBytes), 0, $inPtr, $capBytes)
        $rc = [DadaWinMmTest]::waveInOpen([ref]$hwi, [uint32]$inId, [ref]$wfx, [IntPtr]::Zero, [IntPtr]::Zero, 0)
        if ($rc -ne 0) { throw "waveInOpen failed: $rc" }
        $inHdr = New-Object DadaWinMmTest+WAVEHDR
        $inHdr.lpData = $inPtr
        $inHdr.dwBufferLength = [uint32]$capBytes
        $inHdrPtr = [Runtime.InteropServices.Marshal]::AllocHGlobal($hdrSzInt)
        [Runtime.InteropServices.Marshal]::StructureToPtr($inHdr, $inHdrPtr, $false)
        $rc = [DadaWinMmTest]::waveInPrepareHeader($hwi, $inHdrPtr, $hdrSz)
        if ($rc -ne 0) { throw "waveInPrepareHeader failed: $rc" }
        $rc = [DadaWinMmTest]::waveInAddBuffer($hwi, $inHdrPtr, $hdrSz)
        if ($rc -ne 0) { throw "waveInAddBuffer failed: $rc" }
        $rc = [DadaWinMmTest]::waveInStart($hwi)
        if ($rc -ne 0) { throw "waveInStart failed: $rc" }
    }

    if ($Mode -in @('play', 'loopback')) {
        $tone = [DadaWinMmTest]::BuildStereoSine($DurationMs, $ToneAmp)
        $outPtr = [Runtime.InteropServices.Marshal]::AllocHGlobal($tone.Length)
        [Runtime.InteropServices.Marshal]::Copy($tone, 0, $outPtr, $tone.Length)
        $rc = [DadaWinMmTest]::waveOutOpen([ref]$hwo, [uint32]$outId, [ref]$wfx, [IntPtr]::Zero, [IntPtr]::Zero, 0)
        if ($rc -ne 0) { throw "waveOutOpen failed: $rc" }
        $outHdr = New-Object DadaWinMmTest+WAVEHDR
        $outHdr.lpData = $outPtr
        $outHdr.dwBufferLength = [uint32]$tone.Length
        $outHdrPtr = [Runtime.InteropServices.Marshal]::AllocHGlobal($hdrSzInt)
        [Runtime.InteropServices.Marshal]::StructureToPtr($outHdr, $outHdrPtr, $false)
        $rc = [DadaWinMmTest]::waveOutPrepareHeader($hwo, $outHdrPtr, $hdrSz)
        if ($rc -ne 0) { throw "waveOutPrepareHeader failed: $rc" }
        $rc = [DadaWinMmTest]::waveOutWrite($hwo, $outHdrPtr, $hdrSz)
        if ($rc -ne 0) { throw "waveOutWrite failed: $rc" }
    }

    Start-Sleep -Milliseconds ([Math]::Min(900, [int]($DurationMs / 2)))
    Write-Host "=== Mid-stream DadaAudioDiag Snapshot ($Mode) ==="
    & "$PSScriptRoot\read-audio.ps1"

    Start-Sleep -Milliseconds ($DurationMs + 300)

    if ($hwi -ne [IntPtr]::Zero -and $inHdrPtr -ne [IntPtr]::Zero) {
        [void][DadaWinMmTest]::waveInStop($hwi)
        [void][DadaWinMmTest]::waveInReset($hwi)
        $doneInHdr = [Runtime.InteropServices.Marshal]::PtrToStructure($inHdrPtr, [type][DadaWinMmTest+WAVEHDR])
        $recBytes = [int]$doneInHdr.dwBytesRecorded
        Write-Host "Recorded bytes: $recBytes"
        if ($recBytes -gt 0) {
            $pcm = New-Object byte[] $recBytes
            [Runtime.InteropServices.Marshal]::Copy($inPtr, $pcm, 0, $recBytes)
            [DadaWinMmTest]::WriteWav($WavOut, $pcm)
            # Skip first 350 ms HPF settle window when computing steady-state RMS & peak
            $skipBytes = [Math]::Min([int](48000 * 0.35) * 4, [int]($recBytes / 2))
            $sumSqL = 0.0; $sumSqR = 0.0; $peakL = 0; $peakR = 0; $nonZero = 0; $frames = 0
            for ($off = $skipBytes; $off + 3 -lt $recBytes; $off += 4) {
                $l = [BitConverter]::ToInt16($pcm, $off)
                $r = [BitConverter]::ToInt16($pcm, $off + 2)
                if ($l -ne 0 -or $r -ne 0) { $nonZero++ }
                $al = [Math]::Abs([int]$l); $ar = [Math]::Abs([int]$r)
                if ($al -gt $peakL) { $peakL = $al }
                if ($ar -gt $peakR) { $peakR = $ar }
                $sumSqL += [double]$l * [double]$l
                $sumSqR += [double]$r * [double]$r
                $frames++
            }
            $rmsL = if ($frames -gt 0) { [Math]::Sqrt($sumSqL / $frames) } else { 0.0 }
            $rmsR = if ($frames -gt 0) { [Math]::Sqrt($sumSqR / $frames) } else { 0.0 }
            $dbfsL = if ($rmsL -gt 0.5) { 20.0 * [Math]::Log10($rmsL / 32768.0) } else { -120.0 }
            $dbfsR = if ($rmsR -gt 0.5) { 20.0 * [Math]::Log10($rmsR / 32768.0) } else { -120.0 }
            [PSCustomObject]@{
                WavFile      = $WavOut
                RecordedBytes = $recBytes
                SteadyFrames = $frames
                NonZeroFrames = $nonZero
                PeakL        = $peakL
                PeakR        = $peakR
                RmsL         = [Math]::Round($rmsL, 1)
                RmsR         = [Math]::Round($rmsR, 1)
                RmsDbfsL     = [Math]::Round($dbfsL, 1)
                RmsDbfsR     = [Math]::Round($dbfsR, 1)
            } | Format-List
        }
    }
} finally {
    if ($hwo -ne [IntPtr]::Zero) {
        [void][DadaWinMmTest]::waveOutReset($hwo)
        if ($outHdrPtr -ne [IntPtr]::Zero) { [void][DadaWinMmTest]::waveOutUnprepareHeader($hwo, $outHdrPtr, $hdrSz) }
        [void][DadaWinMmTest]::waveOutClose($hwo)
    }
    if ($hwi -ne [IntPtr]::Zero) {
        [void][DadaWinMmTest]::waveInReset($hwi)
        if ($inHdrPtr -ne [IntPtr]::Zero) { [void][DadaWinMmTest]::waveInUnprepareHeader($hwi, $inHdrPtr, $hdrSz) }
        [void][DadaWinMmTest]::waveInClose($hwi)
    }
    if ($outHdrPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::FreeHGlobal($outHdrPtr) }
    if ($inHdrPtr  -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::FreeHGlobal($inHdrPtr) }
    if ($outPtr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::FreeHGlobal($outPtr) }
    if ($inPtr  -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::FreeHGlobal($inPtr) }
}
