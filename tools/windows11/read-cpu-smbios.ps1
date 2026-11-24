$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public class DadaSmbiosCpu {
 [DllImport("kernel32.dll",SetLastError=true)] static extern uint GetSystemFirmwareTable(uint provider,uint table,byte[] buffer,uint size);
 public static object[] Read() {
  uint size=GetSystemFirmwareTable(0x52534d42,0,null,0);if(size<8||size>1048576)throw new Exception("Bad SMBIOS size");
  byte[] bytes=new byte[size];if(GetSystemFirmwareTable(0x52534d42,0,bytes,size)!=size)throw new Exception("SMBIOS read failed");
  uint length=BitConverter.ToUInt32(bytes,4);if(length>size-8)throw new Exception("SMBIOS length differs");
  int p=8,end=8+(int)length;var result=new List<object>();
  while(p+4<=end) {
   int type=bytes[p],n=bytes[p+1];if(n<4||p+n>end)throw new Exception("SMBIOS record truncated");
   if(type==4&&n>=24)result.Add(new {Handle=BitConverter.ToUInt16(bytes,p+2),MaxSpeedMhz=BitConverter.ToUInt16(bytes,p+20),CurrentSpeedMhz=BitConverter.ToUInt16(bytes,p+22)});
   int next=p+n;while(next+1<end&&(bytes[next]!=0||bytes[next+1]!=0))next++;
   if(next+1>=end)throw new Exception("SMBIOS strings truncated");p=next+2;if(type==127)break;
  }return result.ToArray();
 }
}
'@
[DadaSmbiosCpu]::Read() | ConvertTo-Json
