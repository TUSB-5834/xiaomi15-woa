param([Parameter(Mandatory=$true)][ValidateRange(25,2731)][int]$Dbv)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!('DadaDisplayBrightness' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaDisplayBrightness {
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,byte[] input,uint inputSize,byte[] output,uint size,out uint count,IntPtr overlap);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
 public static uint[] Set(uint dbv) {
  IntPtr f=CreateFileW(@"\\.\DadaDisplayProbe",0xc0000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
  if(f==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
  try {
   byte[] b=new byte[64];uint count;
   if(!DeviceIoControl(f,0x22e10c,BitConverter.GetBytes(dbv),4,b,64,out count,IntPtr.Zero)||count!=64)throw new Exception("Brightness error="+Marshal.GetLastWin32Error()+" count="+count);
   uint[] w=new uint[16];Buffer.BlockCopy(b,0,w,0,64);return w;
  }finally{CloseHandle(f);}
 }
}
'@
}
$w=[DadaDisplayBrightness]::Set($Dbv)
[ordered]@{Time=(Get-Date).ToString('o');RequestedDbv=$Dbv;PreviousDbv=$w[9];ReadbackDbv=($w[4]-shr 8)-band 65535;Status='0x{0:x8}'-f $w[3];Irq='0x{0:x8}'-f $w[8]}|ConvertTo-Json
if($w[3] -ne 0){throw ('Brightness transaction failed: 0x{0:x8}'-f $w[3])}
