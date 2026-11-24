if(!('DadaDisplayDriverUpdate' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaDisplayDriverUpdate {
 [DllImport("newdev.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool UpdateDriverForPlugAndPlayDevicesW(IntPtr hwnd,string hardwareId,string inf,uint flags,out bool reboot);
 public static bool Update(string hardwareId,string inf) {
  if(!hardwareId.Equals(@"ACPI\DADG8750",StringComparison.OrdinalIgnoreCase) &&
     !(hardwareId.Equals(@"ROOT\BasicDisplay",StringComparison.OrdinalIgnoreCase) && inf.Equals(@"C:\Windows\INF\basicdisplay.inf",StringComparison.OrdinalIgnoreCase)))
   throw new Exception("Refusing a display driver on the fallback adapter");
  bool reboot;
  if(!UpdateDriverForPlugAndPlayDevicesW(IntPtr.Zero,hardwareId,inf,1,out reboot))throw new Exception("Display update error="+Marshal.GetLastWin32Error());
  return reboot;
 }
}
'@
}
