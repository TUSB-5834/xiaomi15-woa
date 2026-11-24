param([ValidateRange(0,7)][int]$InputMask)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaKeysRead {
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint creation,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,byte[] input,uint inputSize,byte[] output,uint outputSize,out uint returned,IntPtr overlap);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
    public static byte[] Read(bool set,uint mask) {
        IntPtr file=CreateFileW(@"\\.\DadaKeys",set?0xc0000000u:0x80000000u,3,IntPtr.Zero,3,0,IntPtr.Zero);
        if(file==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
        try {
            uint count;
            if(set && !DeviceIoControl(file,0x22a084,BitConverter.GetBytes(mask),4,null,0,out count,IntPtr.Zero))
                throw new Exception("Set mask error="+Marshal.GetLastWin32Error());
            var data=new byte[128];
            if(!DeviceIoControl(file,0x226080,null,0,data,128,out count,IntPtr.Zero)||count!=128)
                throw new Exception("Snapshot error="+Marshal.GetLastWin32Error()+" bytes="+count);
            return data;
        } finally {CloseHandle(file);}
    }
}
'@
$result = [ordered]@{Time=(Get-Date).ToString('o')}
$names = 'Size','Version','Status','Online','InputMask','Raw','Stable','Armed','PonStatus','GpioStatus','PonSubtype','GpioType','GpioSubtype','GpioMode','GpioEnable','GpioPull','GpioVin','PonApid','GpioApid','SpmiVersion','Samples','Failures','TotalFailures','PressPower','PressUp','PressDown','ReleasePower','ReleaseUp','ReleaseDown','Repeats','ReportsSent','QueueDepth'
try {
    $bytes = [DadaKeysRead]::Read($PSBoundParameters.ContainsKey('InputMask'),[uint32]$InputMask)
    $snapshot = [ordered]@{}
    for ($i=0; $i -lt $names.Count; $i++) { $snapshot[$names[$i]]=[BitConverter]::ToUInt32($bytes,$i*4) }
    $snapshot.Status = '0x{0:x8}' -f $snapshot.Status
    $result.Snapshot = $snapshot
} catch { $result.Error=$_.Exception.Message }
$probe = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_keys\Parameters' -ErrorAction SilentlyContinue
$result.InitStage = $probe.InitStage
if ($null -ne $probe.InitStatus) { $result.InitStatus = '0x{0:x8}' -f $probe.InitStatus }
if ($probe.HardwareProbe -and $probe.HardwareProbe.Length -eq 128) {
    $hardware = [ordered]@{}
    for ($i=0; $i -lt $names.Count; $i++) { $hardware[$names[$i]]=[BitConverter]::ToUInt32($probe.HardwareProbe,$i*4) }
    $hardware.Status='0x{0:x8}' -f $hardware.Status
    $result.InitialProbe=$hardware
}
$result.Controller = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADAKEYS' -ErrorAction SilentlyContinue | Select-Object Status,FriendlyName,InstanceId
$result.HidDevices = @(Get-PnpDevice -Class HIDClass -PresentOnly -ErrorAction SilentlyContinue | Select-Object Status,FriendlyName,InstanceId)
$result.Drivers = @(Get-CimInstance Win32_SystemDriver | Where-Object { $_.Name -in @('dada_keys','vhf','dada_touch','dada_wlan','dada_battery','dada_bluetooth') } | Select-Object Name,State)
$result | ConvertTo-Json -Depth 6
