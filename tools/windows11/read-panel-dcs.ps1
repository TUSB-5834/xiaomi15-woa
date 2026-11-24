param([ValidateSet('0a','52','da','db','dc')][string]$Command='0a')
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaPanelDcsRead {
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,byte[] input,uint inputSize,byte[] output,uint size,out uint count,IntPtr overlap);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
 public static uint[] Read(uint command) {
  IntPtr f=CreateFileW(@"\\.\DadaDisplayProbe",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
  if(f==new IntPtr(-1))throw new Exception("Open error="+Marshal.GetLastWin32Error());
  try {
   byte[] b=new byte[64];uint count;
   if(!DeviceIoControl(f,0x226108,BitConverter.GetBytes(command),4,b,64,out count,IntPtr.Zero)||count!=64)throw new Exception("DCS read error="+Marshal.GetLastWin32Error()+" count="+count);
   uint[] w=new uint[16];Buffer.BlockCopy(b,0,w,0,64);return w;
  }finally{CloseHandle(f);}
 }
}
'@
$w=[DadaPanelDcsRead]::Read([Convert]::ToUInt32($Command,16))
$decoded=@()
foreach($word in $w[4..7]) {
    $type=$word -shr 24
    if($type -eq 0x21){$decoded+=@(($word -shr 16)-band 255)}
    if($type -eq 0x22){$decoded+=@((($word -shr 16)-band 255),(($word -shr 8)-band 255))}
}
[ordered]@{Time=(Get-Date).ToString('o');Command=$Command;Status='0x{0:x8}'-f $w[3];Irq='0x{0:x8}'-f $w[8];ResponseWords=@($w[4..7]|ForEach-Object {'0x{0:x8}'-f $_});DecodedBytes=$decoded}|ConvertTo-Json -Depth 5
