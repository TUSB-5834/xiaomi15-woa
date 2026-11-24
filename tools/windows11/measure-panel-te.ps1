
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaPhysicalTe {
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,byte[] input,uint inputSize,byte[] output,uint size,out uint count,IntPtr overlap);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
 public static uint[] Read() {
  IntPtr f=CreateFileW(@"\\.\DadaDisplayProbe",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
  if(f==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
  try {
   byte[] b=new byte[64];uint count;
   if(!DeviceIoControl(f,0x226114,null,0,b,64,out count,IntPtr.Zero)||count!=64)throw new Exception("DCS read error="+Marshal.GetLastWin32Error()+" count="+count);
   uint[] w=new uint[16];Buffer.BlockCopy(b,0,w,0,64);return w;
  }finally{CloseHandle(f);}
 }
}
'@
$w=[DadaPhysicalTe]::Read()
[ordered]@{Time=(Get-Date).ToString('o');Status='0x{0:x8}'-f $w[3];Edges=$w[4];Seconds=([uint64]$w[6]*4294967296+$w[5])/10000000.0;MedianHz=$(if($w[7]){10000000.0/$w[7]}else{0});Period100ns=$w[7];MinimumPeriod100ns=$w[8];MaximumPeriod100ns=$w[9];GpioConfig='0x{0:x8}'-f $w[10];Samples=$w[11];HighSamples=$w[12]}|ConvertTo-Json
