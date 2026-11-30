if(!('DadaUnifiedGpuUpdate' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaUnifiedGpuUpdate {
 [DllImport("newdev.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool UpdateDriverForPlugAndPlayDevicesW(IntPtr hwnd,string hardwareId,string inf,uint flags,out bool reboot);
 public static bool Update(string hardwareId,string inf) {
  if(!hardwareId.Equals(@"ACPI\DADG0830",StringComparison.OrdinalIgnoreCase))
   throw new Exception("Refusing unified GPU driver update on non-DADG0830 device");
  bool reboot;
  if(!UpdateDriverForPlugAndPlayDevicesW(IntPtr.Zero,hardwareId,inf,1,out reboot))throw new Exception("Unified GPU update error="+Marshal.GetLastWin32Error());
  return reboot;
 }
}
'@
}
