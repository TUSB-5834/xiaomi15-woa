$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaCpuPowerRead {
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,IntPtr input,uint inputSize,byte[] output,uint size,out uint count,IntPtr overlap);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
    public static uint[] Read() {
        IntPtr file=CreateFileW(@"\\.\DadaCpuPower",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
        if(file==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
        try {
            var bytes=new byte[384];uint count;
            if(!DeviceIoControl(file,0x2260c0,IntPtr.Zero,0,bytes,384,out count,IntPtr.Zero)||count!=384)
                throw new Exception("Read error="+Marshal.GetLastWin32Error()+" bytes="+count);
            var words=new uint[96];Buffer.BlockCopy(bytes,0,words,0,384);return words;
        }finally{CloseHandle(file);}
    }
    public static uint[] ReadStandby() {
        IntPtr file=CreateFileW(@"\\.\DadaCpuPower",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
        if(file==new IntPtr(-1))return null;
        try {
            var bytes=new byte[16];uint count;
            if(!DeviceIoControl(file,0x2260c8,IntPtr.Zero,0,bytes,16,out count,IntPtr.Zero)||count!=16)return null;
            var words=new uint[4];Buffer.BlockCopy(bytes,0,words,0,16);return words;
        }finally{CloseHandle(file);}
    }
    public static int Signed(uint value){return unchecked((int)value);}
}
'@
$result=[ordered]@{Time=(Get-Date).ToString('o')}
try {
    $w=[DadaCpuPowerRead]::Read()
    if ($w[0] -ne 384 -or $w[1] -notin @(1,2)) { throw 'Unsupported CPU snapshot version.' }
    $result.SnapshotVersion=$w[1]
    $result.Mode=$w[2];$result.InitStatus='0x{0:x8}'-f $w[3];$result.Fault=$w[4];$result.RegisteredMask=$w[5]
    $result.RpcCount=$w[6];$result.SetCount=$w[7];$result.LastRpc=@($w[8],$w[9],$w[10]);$result.LastResult='0x{0:x8}'-f $w[11]
    $domains=@()
    for($d=0;$d -lt 2;$d++) {
        $temp=[DadaCpuPowerRead]::Signed($w[26+$d])
        $entry=[ordered]@{Domain=$d;NominalKhz=$w[12+$d];CurrentLevel=$w[14+$d];CurrentKhz=$w[16+$d];RequestedLevel=[DadaCpuPowerRead]::Signed($w[18+$d]);OsCeiling=$w[20+$d];Busy=$w[22+$d];CoolingBand=$w[24+$d];TemperatureDeciC=$temp;SensorMask=$w[28+$d];HighestKhz=$w[32+$d];Levels=@($w[(36+16*$d)..(51+16*$d)])}
        $domains+=$entry
    }
    $result.Domains=$domains;$result.ChannelStatus=$w[34];$result.PluginRegistered=$w[88]
    if ($w[1] -ge 2) {
        $result.LastFirmwareStatus=[DadaCpuPowerRead]::Signed($w[30])
        $result.Errors=$w[31];$result.Recoveries=$w[35]
        $result.LastError=[ordered]@{FirmwareStatus=[DadaCpuPowerRead]::Signed($w[89]);Command=$w[90];Domain=$w[91];Index=$w[92];Result='0x{0:x8}'-f $w[93]}
        $result.HealthyRecoverySamples=$w[94];$result.ObservationAgeMs=$w[95]
    }
    $st=[DadaCpuPowerRead]::ReadStandby()
    if ($null -ne $st) {
        $result.Standby=[ordered]@{Retention=$st[0];DisplayOn=$st[1];RetentionEntries=$st[2];RetentionRejects=$st[3]}
    }
}catch{$result.Error=$_.Exception.Message}
$params=Get-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Services\dada_cpupwr\Parameters -ErrorAction SilentlyContinue
if($null -ne $params.InitializationStatus){$result.RegistryInitStatus='0x{0:x8}'-f $params.InitializationStatus}
$result.Drivers=@(Get-CimInstance Win32_SystemDriver|Where-Object {$_.Name -in @('dada_cpupwr','dada_keys','dada_touch','dada_wlan','dada_bluetooth','dada_battery')}|Select-Object Name,State)
$result|ConvertTo-Json -Depth 6
