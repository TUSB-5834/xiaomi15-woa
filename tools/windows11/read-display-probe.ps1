$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaDisplayProbeRead {
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFileW(string name,uint access,uint share,IntPtr sa,uint disposition,uint flags,IntPtr template);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool DeviceIoControl(IntPtr file,uint code,IntPtr input,uint inputSize,byte[] output,uint size,out uint count,IntPtr overlap);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr file);
 public static uint[] Read() {
  IntPtr f=CreateFileW(@"\\.\DadaDisplayProbe",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero);
  if(f==new IntPtr(-1))throw new Exception("Open display probe error="+Marshal.GetLastWin32Error());
  try {
   byte[] b=new byte[768];uint count;
   if(!DeviceIoControl(f,0x226104,IntPtr.Zero,0,b,768,out count,IntPtr.Zero)||count!=768)throw new Exception("Snapshot error="+Marshal.GetLastWin32Error()+" count="+count);
   uint[] words=new uint[192];Buffer.BlockCopy(b,0,words,0,768);return words;
  }finally{CloseHandle(f);}
 }
}
'@
$w=[DadaDisplayProbeRead]::Read()
if($w[0] -ne 768 -or $w[1] -notin @(1,2)){throw 'Unsupported display snapshot'}
$dsi=[ordered]@{}
for($i=0;$i -lt 35;$i++){$dsi['0x{0:x3}'-f $w[16+2*$i]]='0x{0:x8}'-f $w[17+2*$i]}
$intf=@()
for($i=0;$i -lt 4;$i++){$n=88+10*$i;$intf+=[ordered]@{Index=$i;Enable=$w[$n];FrameCounter=$w[$n+1];TearEnable=$w[$n+2];SyncConfig='0x{0:x8}'-f $w[$n+3];StartPosition=$w[$n+4];VsyncInitial=$w[$n+5];Threshold=$w[$n+6];SyncCounter=$w[$n+7];LineCounter=$w[$n+8];AutoRefresh='0x{0:x8}'-f $w[$n+9]}}
[ordered]@{Time=(Get-Date).ToString('o');Version=$w[1];Mode=$w[2];AddedAhb=$w[13];ClockStatus='0x{0:x8}'-f $w[14];Status='0x{0:x8}'-f $w[3];Sample=$w[4];InterruptTime=([uint64]$w[6]*4294967296+[uint64]$w[5]);Midr='0x{0:x8}'-f $w[7];DisplayPower='0x{0:x8}'-f $w[8];DisplayBranches=@($w[9..11]);MdssVersion='0x{0:x8}'-f $w[12];Dsi=$dsi;Interfaces=$intf;Ctls=@(@($w[128..137]),@($w[138..147]));Vig0=@($w[152..161])}|ConvertTo-Json -Depth 7
