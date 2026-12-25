param([ValidateSet(0,24,30,40,60,90,120)][int]$SetHz=0)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!('DadaWindowsModes' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class DadaWindowsModes {
 [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool EnumDisplaySettingsExW(string name,uint mode,byte[] data,uint flags);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int ChangeDisplaySettingsExW(string name,byte[] data,IntPtr hwnd,uint flags,IntPtr param);
 static byte[] Buffer() {byte[] b=new byte[220];b[68]=220;return b;}
 static uint[] Values(byte[] b) {return new uint[]{BitConverter.ToUInt32(b,172),BitConverter.ToUInt32(b,176),BitConverter.ToUInt32(b,184),BitConverter.ToUInt32(b,168)};}
 public static uint[] Current() {byte[] b=Buffer();if(!EnumDisplaySettingsExW(null,0xffffffff,b,0))throw new Exception("Current mode unavailable");return Values(b);}
 public static uint[][] All() {
  var modes=new List<uint[]>();
  for(uint i=0;i<4096;i++){byte[] b=Buffer();if(!EnumDisplaySettingsExW(null,i,b,0))break;modes.Add(Values(b));}
  return modes.ToArray();
 }
 public static void Set(uint hz) {
  if(hz!=24 && hz!=30 && hz!=40 && hz!=60 && hz!=90 && hz!=120)throw new Exception("Unsupported dada rate");
  var current=Current();
  if(!((current[0]==1200 && current[1]==2670) || (current[0]==2670 && current[1]==1200)))throw new Exception("Expected native dada desktop dimensions");
  for(uint i=0;i<4096;i++) {
   byte[] b=Buffer();if(!EnumDisplaySettingsExW(null,i,b,0))break;
   var v=Values(b);if(v[0]!=current[0] || v[1]!=current[1] || v[2]!=hz || v[3]!=32)continue;
   int test=ChangeDisplaySettingsExW(null,b,IntPtr.Zero,2,IntPtr.Zero);if(test!=0)throw new Exception("Mode test result="+test);
   int apply=ChangeDisplaySettingsExW(null,b,IntPtr.Zero,0,IntPtr.Zero);if(apply!=0)throw new Exception("Mode apply result="+apply);
   return;
  }
  throw new Exception("Requested mode is absent from Windows enumeration");
 }
}
'@
}
if($SetHz) {
    $model=Get-CimInstance Win32_ComputerSystem
    $device=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\QCOM0F36\*' -or $_.InstanceId -like 'ACPI\DADG0830\*'})
    $allowedServices=@('qcdxkm8750','dada_adreno')
    if($device.Count -ne 1) {
        $device=@(Get-PnpDevice -PresentOnly|Where-Object {$_.InstanceId -like 'ACPI\DADG8750\*'})
        $allowedServices=@('dada_display')
    }
    if($device.Count -ne 1){throw 'Dedicated or unified display adapter missing'}
    $service=(Get-PnpDeviceProperty -InstanceId $device[0].InstanceId -KeyName DEVPKEY_Device_Service).Data
    $driver=Get-CimInstance Win32_SystemDriver -Filter "Name='$service'"
    if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $service -notin $allowedServices -or !$driver -or $driver.State -ne 'Running'){throw 'Active dada miniport required before mode changes.'}
    [DadaWindowsModes]::Set($SetHz)
}
$current=[DadaWindowsModes]::Current()
$modes=@([DadaWindowsModes]::All()|ForEach-Object {[ordered]@{Width=$_[0];Height=$_[1];Hz=$_[2];BitsPerPixel=$_[3]}})
[ordered]@{Time=(Get-Date).ToString('o');Current=[ordered]@{Width=$current[0];Height=$current[1];Hz=$current[2];BitsPerPixel=$current[3]};Modes=$modes}|ConvertTo-Json -Depth 5
