param(
    [switch]$HardwareSelfTest,
    [switch]$TestWrite,
    [int]$TestBlock = 8,
    [int]$WaitCardSeconds = 20
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class DadaNfcTestNative {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint creation, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool DeviceIoControl(IntPtr file, uint code, byte[] input, uint inSize, byte[] output, uint outSize, out uint returned, IntPtr ovl);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr file);

    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    public struct SCARD_READERSTATE {
        public string szReader;
        public IntPtr pvUserData;
        public uint dwCurrentState;
        public uint dwEventState;
        public uint cbAtr;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst=36)]
        public byte[] rgbAtr;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct SCARD_IO_REQUEST {
        public uint dwProtocol;
        public uint cbPciLength;
    }

    [DllImport("winscard.dll")]
    static extern int SCardEstablishContext(uint scope, IntPtr r1, IntPtr r2, out IntPtr ctx);
    [DllImport("winscard.dll", CharSet=CharSet.Unicode)]
    static extern int SCardListReadersW(IntPtr ctx, string groups, char[] readers, ref uint cch);
    [DllImport("winscard.dll", CharSet=CharSet.Unicode)]
    static extern int SCardGetStatusChangeW(IntPtr ctx, uint timeoutMs, [In, Out] SCARD_READERSTATE[] states, uint count);
    [DllImport("winscard.dll", CharSet=CharSet.Unicode)]
    static extern int SCardConnectW(IntPtr ctx, string reader, uint shareMode, uint preferredProtos, out IntPtr card, out uint activeProto);
    [DllImport("winscard.dll")]
    static extern int SCardTransmit(IntPtr card, ref SCARD_IO_REQUEST pioSend, byte[] sendBuf, uint sendLen, IntPtr pioRecv, byte[] recvBuf, ref uint recvLen);
    [DllImport("winscard.dll")]
    static extern int SCardDisconnect(IntPtr card, uint disposition);
    [DllImport("winscard.dll")]
    static extern int SCardReleaseContext(IntPtr ctx);

    public static byte[] RunHardwareSelfTest() {
        IntPtr h = CreateFileW(@"\\.\DadaNfcHw", 0xc0000000u, 3u, IntPtr.Zero, 3u, 0u, IntPtr.Zero);
        if (h == new IntPtr(-1))
            throw new Exception("Open \\\\.\\DadaNfcHw failed: win32=" + Marshal.GetLastWin32Error());
        try {
            byte[] outBuf = new byte[64];
            uint ret;
            if (!DeviceIoControl(h, 0x0022e194u, null, 0u, outBuf, 64u, out ret, IntPtr.Zero) || ret != 64u)
                throw new Exception("DADA_NFC_SELFTEST_IOCTL failed: win32=" + Marshal.GetLastWin32Error() + " bytes=" + ret);
            return outBuf;
        } finally {
            CloseHandle(h);
        }
    }

    static int TransmitApdu(IntPtr card, uint proto, byte[] apdu, out byte[] data, out ushort sw) {
        SCARD_IO_REQUEST pci;
        pci.dwProtocol = proto;
        pci.cbPciLength = 8u;
        byte[] rx = new byte[64];
        uint rxLen = 64u;
        int rc = SCardTransmit(card, ref pci, apdu, (uint)apdu.Length, IntPtr.Zero, rx, ref rxLen);
        if (rc != 0 || rxLen < 2u) {
            data = new byte[0];
            sw = 0;
            return rc != 0 ? rc : -1;
        }
        int dlen = (int)rxLen - 2;
        data = new byte[dlen];
        if (dlen > 0)
            Array.Copy(rx, 0, data, 0, dlen);
        sw = (ushort)((rx[rxLen - 2u] << 8) | rx[rxLen - 1u]);
        return 0;
    }

    static bool AuthBlockKeyA(IntPtr card, uint proto, byte block, byte[] key6, out string keyLabel) {
        keyLabel = BitConverter.ToString(key6);
        byte[] load = new byte[11];
        load[0] = 0xFF; load[1] = 0x82; load[2] = 0x00; load[3] = 0x00; load[4] = 0x06;
        Array.Copy(key6, 0, load, 5, 6);
        byte[] d; ushort sw;
        if (TransmitApdu(card, proto, load, out d, out sw) != 0 || sw != 0x9000)
            return false;
        byte[] auth = new byte[] { 0xFF, 0x86, 0x00, 0x00, 0x05, 0x01, 0x00, block, 0x60, 0x00 };
        return TransmitApdu(card, proto, auth, out d, out sw) == 0 && sw == 0x9000;
    }

    public static string PollCardUid(int waitSeconds, bool testWrite, int testBlock) {
        IntPtr ctx;
        int rc = SCardEstablishContext(2u, IntPtr.Zero, IntPtr.Zero, out ctx);
        if (rc != 0)
            throw new Exception("SCardEstablishContext failed: 0x" + rc.ToString("x8"));
        try {
            uint cch = 0u;
            rc = SCardListReadersW(ctx, null, null, ref cch);
            if (rc != 0 || cch == 0u)
                throw new Exception("No PC/SC smartcard readers registered (rc=0x" + rc.ToString("x8") + ")");
            char[] rbuf = new char[cch];
            rc = SCardListReadersW(ctx, null, rbuf, ref cch);
            if (rc != 0)
                throw new Exception("SCardListReadersW failed: 0x" + rc.ToString("x8"));
            string[] readers = new string(rbuf, 0, (int)cch).Split(new char[] { '\0' }, StringSplitOptions.RemoveEmptyEntries);
            if (readers.Length == 0)
                throw new Exception("Reader list is empty");

            SCARD_READERSTATE[] states = new SCARD_READERSTATE[readers.Length];
            for (int i = 0; i < readers.Length; i++) {
                states[i].szReader = readers[i];
                states[i].dwCurrentState = 0u;
                states[i].rgbAtr = new byte[36];
            }

            DateTime deadline = DateTime.UtcNow.AddSeconds(waitSeconds);
            int hit = -1;
            while (DateTime.UtcNow < deadline) {
                rc = SCardGetStatusChangeW(ctx, 1000u, states, (uint)states.Length);
                if (rc == 0) {
                    for (int i = 0; i < states.Length; i++) {
                        if ((states[i].dwEventState & 0x00000020u) != 0u) { /* SCARD_STATE_PRESENT */
                            hit = i;
                            break;
                        }
                        states[i].dwCurrentState = states[i].dwEventState;
                    }
                    if (hit >= 0)
                        break;
                }
            }
            if (hit < 0)
                return "TIMEOUT_NO_CARD_PRESENT (readers=" + string.Join(", ", readers) + ")";

            string atrHex = BitConverter.ToString(states[hit].rgbAtr, 0, (int)Math.Min(states[hit].cbAtr, 36u));
            IntPtr card;
            uint proto;
            rc = SCardConnectW(ctx, states[hit].szReader, 2u, 3u, out card, out proto);
            if (rc != 0)
                return "CARD_PRESENT reader=" + states[hit].szReader + " ATR=" + atrHex + " (SCardConnect=0x" + rc.ToString("x8") + ")";
            try {
                SCARD_IO_REQUEST pci;
                pci.dwProtocol = proto;
                pci.cbPciLength = 8u;
                byte[] getUid = new byte[] { 0xFF, 0xCA, 0x00, 0x00, 0x00 };
                byte[] resp = new byte[64];
                uint respLen = (uint)resp.Length;
                rc = SCardTransmit(card, ref pci, getUid, (uint)getUid.Length, IntPtr.Zero, resp, ref respLen);
                string uidHex = (rc == 0 && respLen > 0u) ? BitConverter.ToString(resp, 0, (int)respLen) : ("tx_rc=0x" + rc.ToString("x8"));
                string summary = "CARD_OK reader=" + states[hit].szReader + " proto=" + proto + " ATR=" + atrHex + " UID_APDU=" + uidHex;
                if (!testWrite)
                    return summary;

                bool isTrailer = (testBlock < 128) ? ((testBlock % 4) == 3) : (((testBlock - 128) % 16) == 15);
                if (testBlock <= 0 || testBlock > 254 || isTrailer)
                    throw new Exception("Refusing unsafe MIFARE block " + testBlock + " (must be non-zero data block, never sector trailer)");

                byte blk = (byte)testBlock;
                byte[] keyNdef = new byte[] { 0xD3, 0xF7, 0xD3, 0xF7, 0xD3, 0xF7 };
                byte[] keyDef  = new byte[] { 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF };
                string keyUsed;
                if (!AuthBlockKeyA(card, proto, blk, keyNdef, out keyUsed) &&
                    !AuthBlockKeyA(card, proto, blk, keyDef, out keyUsed)) {
                    return summary + " WRITE_TEST=AUTH_FAILED(block=" + blk + ")";
                }

                byte[] orig; ushort sw;
                if (TransmitApdu(card, proto, new byte[] { 0xFF, 0xB0, 0x00, blk, 0x10 }, out orig, out sw) != 0 ||
                    sw != 0x9000 || orig.Length != 16) {
                    return summary + " WRITE_TEST=ORIG_READ_FAILED(sw=0x" + sw.ToString("x4") + ")";
                }
                for (int i = 0; i < 16; i++) {
                    if (orig[i] != 0x00)
                        return summary + " WRITE_TEST=REFUSED_NONEMPTY_BLOCK(block=" + blk + " orig=" + BitConverter.ToString(orig) + ")";
                }

                byte[] pattern = System.Text.Encoding.ASCII.GetBytes("DADA-NFC-WR-OK!!");
                byte[] wrCmd = new byte[21];
                wrCmd[0] = 0xFF; wrCmd[1] = 0xD6; wrCmd[2] = 0x00; wrCmd[3] = blk; wrCmd[4] = 0x10;
                Array.Copy(pattern, 0, wrCmd, 5, 16);

                byte[] dummy;
                ushort wrSw = 0, rdSw = 0, rstSw = 0, rstRdSw = 0;
                byte[] readback = new byte[0];
                byte[] restored = new byte[0];
                try {
                    if (TransmitApdu(card, proto, wrCmd, out dummy, out wrSw) != 0 || wrSw != 0x9000)
                        return summary + " WRITE_TEST=WRITE_FAILED(sw=0x" + wrSw.ToString("x4") + ")";
                    if (TransmitApdu(card, proto, new byte[] { 0xFF, 0xB0, 0x00, blk, 0x10 }, out readback, out rdSw) != 0 ||
                        rdSw != 0x9000 || readback.Length != 16)
                        return summary + " WRITE_TEST=VERIFY_READ_FAILED(sw=0x" + rdSw.ToString("x4") + ")";
                } finally {
                    byte[] rstCmd = new byte[21];
                    rstCmd[0] = 0xFF; rstCmd[1] = 0xD6; rstCmd[2] = 0x00; rstCmd[3] = blk; rstCmd[4] = 0x10;
                    Array.Copy(orig, 0, rstCmd, 5, 16);
                    TransmitApdu(card, proto, rstCmd, out dummy, out rstSw);
                    TransmitApdu(card, proto, new byte[] { 0xFF, 0xB0, 0x00, blk, 0x10 }, out restored, out rstRdSw);
                }

                bool writeMatch = readback.Length == 16;
                for (int i = 0; writeMatch && i < 16; i++)
                    writeMatch = (readback[i] == pattern[i]);
                bool restoreMatch = rstSw == 0x9000 && rstRdSw == 0x9000 && restored.Length == 16;
                for (int i = 0; restoreMatch && i < 16; i++)
                    restoreMatch = (restored[i] == orig[i]);

                return summary +
                    " WRITE_OK=" + (writeMatch && restoreMatch ? "1" : "0") +
                    " block=" + blk +
                    " keyA=" + keyUsed +
                    " written=" + BitConverter.ToString(readback) +
                    " restored=" + BitConverter.ToString(restored);
            } finally {
                SCardDisconnect(card, 0u);
            }
        } finally {
            SCardReleaseContext(ctx);
        }
    }
}
'@

if ($HardwareSelfTest) {
    $umDev = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADANFC' -ErrorAction SilentlyContinue
    $reenableUm = $false
    if ($umDev -and $umDev.Status -eq 'OK') {
        Disable-PnpDevice -InstanceId 'ROOT\DEVGEN\DADANFC' -Confirm:$false
        $reenableUm = $true
        Start-Sleep -Milliseconds 600
    }
    try {
        $raw = [DadaNfcTestNative]::RunHardwareSelfTest()
        $status = [BitConverter]::ToUInt32($raw, 4)
        $rspLen = [Math]::Min([int][BitConverter]::ToUInt32($raw, 32), 24)
        $rspHex = if ($rspLen -gt 0) { [BitConverter]::ToString($raw, 40, $rspLen) } else { "" }
        $res = [ordered]@{
            Mode          = 'ST54L_HardwareSelfTest'
            Status        = '0x{0:x8}' -f $status
            Identified    = [BitConverter]::ToUInt32($raw, 8)
            RfModeArmed   = [BitConverter]::ToUInt32($raw, 12)
            NciVersion    = '0x{0:x2}' -f [BitConverter]::ToUInt32($raw, 16)
            St54lHwRev    = '0x{0:x2}' -f [BitConverter]::ToUInt32($raw, 20)
            St54lFwVer    = '0x{0:x8}' -f [BitConverter]::ToUInt32($raw, 24)
            BootFrames    = [BitConverter]::ToUInt32($raw, 28)
            PllErrorCount = [BitConverter]::ToUInt32($raw, 36)
            CoreInitRsp   = $rspHex
        }
        $res | ConvertTo-Json -Depth 4
        if ($status -ne 0) {
            throw ("ST54L hardware self-test failed with NTSTATUS 0x{0:x8}" -f $status)
        }
    } finally {
        if ($reenableUm) {
            Enable-PnpDevice -InstanceId 'ROOT\DEVGEN\DADANFC' -Confirm:$false
            Start-Sleep -Seconds 1
        }
    }
} else {
    $scard = Get-Service -Name SCardSvr -ErrorAction SilentlyContinue
    if ($scard -and $scard.Status -ne 'Running') {
        Start-Service -Name SCardSvr
        Start-Sleep -Milliseconds 500
    }
    Write-Host "Waiting up to $WaitCardSeconds seconds for an NFC tag/card near the back camera coil..."
    $tagResult = [DadaNfcTestNative]::PollCardUid($WaitCardSeconds, [bool]$TestWrite, $TestBlock)
    Write-Host $tagResult
    if (Test-Path "$PSScriptRoot\read-nfc.ps1") {
        & "$PSScriptRoot\read-nfc.ps1"
    }
}
