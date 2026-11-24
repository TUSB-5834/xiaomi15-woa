param([switch]$Inquiry)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class DadaBluetoothRadio {
    [StructLayout(LayoutKind.Sequential)] public struct FindRadio { public uint Size; }
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct Radio {
        public uint Size; public ulong Address;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=248)] public string Name;
        public uint Class; public ushort Subversion, Manufacturer;
    }
    [StructLayout(LayoutKind.Sequential)] public struct Search {
        public uint Size; public int Authenticated, Remembered, Unknown, Connected, Inquiry;
        public byte Timeout; public IntPtr Radio;
    }
    [StructLayout(LayoutKind.Sequential)] public struct Time {
        public ushort Year, Month, DayOfWeek, Day, Hour, Minute, Second, Milliseconds;
    }
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct Device {
        public uint Size; public ulong Address; public uint Class;
        public int Connected, Remembered, Authenticated; public Time Seen, Used;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=248)] public string Name;
    }
    public class Peer { public string Name; public bool Connected, Authenticated; }
    public class Result {
        public string Name; public uint Class; public ushort Subversion, Manufacturer;
        public bool AddressMatchesAndroid; public int InquiryError; public List<Peer> Devices=new List<Peer>();
    }
    [DllImport("BluetoothAPIs.dll",SetLastError=true)] static extern IntPtr BluetoothFindFirstRadio(ref FindRadio find,out IntPtr radio);
    [DllImport("BluetoothAPIs.dll")] static extern bool BluetoothFindRadioClose(IntPtr find);
    [DllImport("BluetoothAPIs.dll")] static extern uint BluetoothGetRadioInfo(IntPtr radio,ref Radio info);
    [DllImport("BluetoothAPIs.dll",SetLastError=true)] static extern IntPtr BluetoothFindFirstDevice(ref Search search,ref Device info);
    [DllImport("BluetoothAPIs.dll",SetLastError=true)] static extern bool BluetoothFindNextDevice(IntPtr find,ref Device info);
    [DllImport("BluetoothAPIs.dll")] static extern bool BluetoothFindDeviceClose(IntPtr find);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    public static Result Read(byte[] expected,bool inquiry) {
        if(expected.Length!=6)throw new Exception("Expected six-byte Android address input");
        var find=new FindRadio(); find.Size=(uint)Marshal.SizeOf(typeof(FindRadio));
        IntPtr radio; IntPtr handle=BluetoothFindFirstRadio(ref find,out radio);
        if(handle==IntPtr.Zero)throw new Exception("Radio enumeration error="+Marshal.GetLastWin32Error());
        try {
            var info=new Radio(); info.Size=(uint)Marshal.SizeOf(typeof(Radio));
            uint error=BluetoothGetRadioInfo(radio,ref info);
            if(error!=0)throw new Exception("Radio information error="+error);
            var result=new Result(); result.Name=info.Name; result.Class=info.Class;
            result.Subversion=info.Subversion; result.Manufacturer=info.Manufacturer;
            byte[] actual=BitConverter.GetBytes(info.Address); result.AddressMatchesAndroid=true;
            for(int i=0;i<6;i++)result.AddressMatchesAndroid &= actual[i]==expected[i];
            var search=new Search(); search.Size=(uint)Marshal.SizeOf(typeof(Search));
            search.Authenticated=1; search.Remembered=1; search.Unknown=1; search.Connected=1;
            search.Inquiry=inquiry?1:0; search.Timeout=4; search.Radio=radio;
            var device=new Device(); device.Size=(uint)Marshal.SizeOf(typeof(Device));
            IntPtr devices=BluetoothFindFirstDevice(ref search,ref device);
            if(devices==IntPtr.Zero)result.InquiryError=Marshal.GetLastWin32Error();
            else try {
                do { result.Devices.Add(new Peer {Name=device.Name,Connected=device.Connected!=0,Authenticated=device.Authenticated!=0});
                     device.Size=(uint)Marshal.SizeOf(typeof(Device)); }
                while(result.Devices.Count<128 && BluetoothFindNextDevice(devices,ref device));
            } finally { BluetoothFindDeviceClose(devices); }
            return result;
        } finally { CloseHandle(radio); BluetoothFindRadioClose(handle); }
    }
}
'@
$address = [IO.File]::ReadAllBytes("$env:SystemRoot\System32\drivers\dada-bt\address.bin")
$result = [DadaBluetoothRadio]::Read($address, $Inquiry.IsPresent)
[ordered]@{
    Time = (Get-Date).ToString('o')
    RadioName = $result.Name
    Manufacturer = $result.Manufacturer
    LmpSubversion = '0x{0:x4}' -f $result.Subversion
    AddressMatchesOriginalAndroid = $result.AddressMatchesAndroid
    InquiryRequested = $Inquiry.IsPresent
    DeviceEnumerationError = $result.InquiryError
    Devices = @($result.Devices)
} | ConvertTo-Json -Depth 5
