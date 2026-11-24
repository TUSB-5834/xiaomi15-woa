if(!('DadaDisplayDriverUpdate' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaDisplayDriverUpdate {
 [DllImport("newdev.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool UpdateDriverForPlugAndPlayDevicesW(IntPtr hwnd,string hardwareId,string inf,uint flags,out bool reboot);
 public static bool Update(string inf) {
  bool reboot;
  if(!UpdateDriverForPlugAndPlayDevicesW(IntPtr.Zero,@"ROOT\BasicDisplay",inf,1,out reboot))throw new Exception("Display update error="+Marshal.GetLastWin32Error());
  return reboot;
 }
}
'@
}
