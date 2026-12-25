param([Parameter(Mandatory=$true)][ValidateSet(24,30,40,60,90,120)][int]$Hz)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
if(!('DadaDisplayRefresh' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaDisplayRefresh {
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,byte[] input,uint inputSize,byte[] output,uint size,out uint count,IntPtr overlap);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
 public static uint[] Set(uint hz) {
  IntPtr f=CreateFileW(@"\\.\DadaDisplayProbe",0xc0000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
  if(f==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
  try {
   byte[] b=new byte[192];uint count;
   if(!DeviceIoControl(f,0x22e110,BitConverter.GetBytes(hz),4,b,192,out count,IntPtr.Zero)||count!=192)throw new Exception("Brightness error="+Marshal.GetLastWin32Error()+" count="+count);
   uint[] w=new uint[48];Buffer.BlockCopy(b,0,w,0,192);return w;
  }finally{CloseHandle(f);}
 }
}
'@
}
$w=[DadaDisplayRefresh]::Set($Hz)
[ordered]@{Time=(Get-Date).ToString('o');RequestedHz=$Hz;PreviousNominalHz=$w[6];Status='0x{0:x8}'-f $w[3];CompletedCommands=$w[4];RollbackStatus='0x{0:x8}'-f $w[5];BeforeMedianHz=$(if($w[15]){10000000.0/$w[15]}else{0});AfterMedianHz=$(if($w[31]){10000000.0/$w[31]}else{0});BeforeEdges=$w[12];AfterEdges=$w[28];Irq='0x{0:x8}'-f $w[7]}|ConvertTo-Json
if($w[3] -ne 0){throw ('Refresh transaction failed: 0x{0:x8}'-f $w[3])}
