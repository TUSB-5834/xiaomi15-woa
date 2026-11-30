$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaBatteryRead {
    [StructLayout(LayoutKind.Sequential)] public struct Power {
        public byte AC, Flags, Percent, Reserved; public uint Seconds, FullSeconds;
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint creation,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,IntPtr input,uint inputSize,byte[] output,uint outputSize,out uint returned,IntPtr overlap);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
    [DllImport("kernel32.dll")] public static extern bool GetSystemPowerStatus(out Power power);
    public static byte[] Snapshot() {
        IntPtr f=CreateFileW(@"\\.\DadaBattery",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
        if(f==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
        try { byte[] b=new byte[76]; uint n;
              if(!DeviceIoControl(f,0x226040,IntPtr.Zero,0,b,76,out n,IntPtr.Zero)||n!=76)
                  throw new Exception("Snapshot error="+Marshal.GetLastWin32Error()+" bytes="+n);
              return b;
        } finally { CloseHandle(f); }
    }
}
'@
$result = [ordered]@{time=(Get-Date).ToString('o')}
$p = [DadaBatteryRead+Power]::new()
[void][DadaBatteryRead]::GetSystemPowerStatus([ref]$p)
$result.system = @{ac=$p.AC; flags=$p.Flags; percent=$p.Percent}
try {
    $b = [DadaBatteryRead]::Snapshot()
    $names = 'size','version','result','samples','valid','temperatureDeciK','voltageMv','soc','remainingMah','fullMah','designMah','cycleCount','gaugeFlags'
    $s = [ordered]@{}
    for ($i=0; $i -lt $names.Count; $i++) { $s[$names[$i]] = [BitConverter]::ToUInt32($b, $i*4) }
    $s.currentMa = [BitConverter]::ToInt32($b,52)
    $s.powerMw = [int]([math]::Round([double]$s.currentMa * $s.voltageMv / 1000.0))
    $s.gpio52Ctl = [BitConverter]::ToUInt32($b,56)
    $s.gpio53Ctl = [BitConverter]::ToUInt32($b,60)
    $s.gpio52IO = [BitConverter]::ToUInt32($b,64)
    $s.gpio53IO = [BitConverter]::ToUInt32($b,68)
    $s.seStatus = [BitConverter]::ToUInt32($b,72)
    $result.gauge = $s
} catch { $result.error = $_.Exception.Message }
$result.wmiStatus = @(Get-CimInstance -Namespace root\wmi -ClassName BatteryStatus -ErrorAction SilentlyContinue | Select-Object PowerOnline,Charging,Discharging,ChargeRate,DischargeRate,RemainingCapacity,Voltage)
$result.wmiFullChargedCapacity = @(Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object FullChargedCapacity)
$result.devices = @(Get-PnpDevice -Class Battery -PresentOnly -ErrorAction SilentlyContinue | Select-Object FriendlyName,InstanceId,Status)
$result.batteries = @(Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining,EstimatedRunTime,BatteryStatus,DesignCapacity,FullChargeCapacity)
$result | ConvertTo-Json -Depth 6
