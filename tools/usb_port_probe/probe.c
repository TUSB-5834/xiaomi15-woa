/* Read-only live USB hub queries using SDK declarations, not guessed packets. */
#define _WIN32_WINNT 0x0A00
#define NTDDI_VERSION 0x0A000000
#define INITGUID
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <cfgmgr32.h>
#include <usbioctl.h>
#include <usbiodef.h>
#include <stddef.h>

_Static_assert(sizeof(void *) == 8 && sizeof(ULONG) == 4, "Windows 64-bit ABI");
_Static_assert(sizeof(GUID) == 16, "GUID ABI");
_Static_assert(sizeof(USB_NODE_CONNECTION_INFORMATION_EX) == 35, "SDK packed EX ABI");
_Static_assert(offsetof(USB_NODE_CONNECTION_INFORMATION_EX, ConnectionStatus) == 31, "SDK status offset");
_Static_assert(sizeof(USB_NODE_CONNECTION_INFORMATION_EX_V2) == 16, "SDK V2 ABI");
static WCHAR interfaces[8192];
static BYTE packet[4096];
static CHAR line[384];
static ULONG cursor;
static VOID text(const CHAR *s) {while(*s && cursor<sizeof(line)-1) line[cursor++]=*s++;}
static VOID hex(ULONG v) {
  const CHAR *digits="0123456789abcdef";text("0x");
  for(INT i=7;i>=0;i--) {CHAR c[2]={digits[(v>>(i*4))&15],0};text(c);}
}
static VOID emit(VOID) {
  DWORD done=0;text("\r\n");
  WriteFile(GetStdHandle(STD_OUTPUT_HANDLE),line,cursor,&done,NULL);cursor=0;
}
static VOID zero(PVOID p,SIZE_T n) {BYTE *b=p;while(n--) *b++=0;}
static VOID message(const CHAR *s) {
  DWORD done=0,n=0;while(s[n]) n++;
  WriteFile(GetStdHandle(STD_ERROR_HANDLE),s,n,&done,NULL);
}
static VOID hub(WCHAR *path,ULONG tick,ULONG index) {
  DWORD bytes=0;USB_NODE_INFORMATION node;zero(&node,sizeof(node));node.NodeType=UsbHub;
  HANDLE h=CreateFileW(path,0,FILE_SHARE_READ|FILE_SHARE_WRITE,NULL,OPEN_EXISTING,0,NULL);
  if(h==INVALID_HANDLE_VALUE) {text("hub_open_error=");hex(GetLastError());emit();return;}
  if(!DeviceIoControl(h,IOCTL_USB_GET_NODE_INFORMATION,&node,sizeof(node),&node,sizeof(node),&bytes,NULL) ||
     bytes<offsetof(USB_NODE_INFORMATION,u.HubInformation.HubDescriptor.bNumberOfPorts)+1 || node.NodeType!=UsbHub) {
    text("hub_info_error=");hex(GetLastError());text(" bytes=");hex(bytes);emit();CloseHandle(h);return;
  }
  ULONG ports=node.u.HubInformation.HubDescriptor.bNumberOfPorts;
  if(ports==0 || ports>64) {text("hub_invalid_ports=");hex(ports);emit();CloseHandle(h);return;}
  for(ULONG port=1;port<=ports;port++) {
    zero(packet,sizeof(packet));
    USB_NODE_CONNECTION_INFORMATION_EX *info=(PVOID)packet;info->ConnectionIndex=port;
    bytes=0;
    BOOL ok=DeviceIoControl(h,IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX,packet,sizeof(packet),packet,sizeof(packet),&bytes,NULL);
    DWORD error=ok?0:GetLastError();
    text("sample=");hex(tick);text(" hub=");hex(index);text(" port=");hex(port);
    if(!ok || bytes<sizeof(*info)) {text(" query_error=");hex(error);text(" bytes=");hex(bytes);emit();continue;}
    text(" connection_status=");hex(info->ConnectionStatus);text(" speed=");hex(info->Speed);
    text(" vid=");hex(info->DeviceDescriptor.idVendor);text(" pid=");hex(info->DeviceDescriptor.idProduct);
    text(" is_hub=");hex(info->DeviceIsHub);text(" config=");hex(info->CurrentConfigurationValue);
    USB_NODE_CONNECTION_INFORMATION_EX_V2 v2;zero(&v2,sizeof(v2));
    v2.ConnectionIndex=port;v2.Length=sizeof(v2);v2.SupportedUsbProtocols.Usb300=1;bytes=0;
    BOOL v2ok=DeviceIoControl(h,IOCTL_USB_GET_NODE_CONNECTION_INFORMATION_EX_V2,&v2,sizeof(v2),&v2,sizeof(v2),&bytes,NULL);
    DWORD v2error=v2ok?0:GetLastError();
    if(v2ok && bytes>=sizeof(v2)) {
      text(" protocols=");hex(v2.SupportedUsbProtocols.ul);text(" ss_flags=");hex(v2.Flags.ul);
    } else {text(" v2_error=");hex(v2error);text(" v2_bytes=");hex(bytes);}
    emit();
  }
  CloseHandle(h);
}
VOID MainCRTStartup(VOID) {
  text("DADA_USB_PORTS_BEGIN EX_bytes=");hex(sizeof(USB_NODE_CONNECTION_INFORMATION_EX));
  text(" V2_bytes=");hex(sizeof(USB_NODE_CONNECTION_INFORMATION_EX_V2));emit();
  message("Keep keyboard connected. At 30 seconds flip the phone's Type-C plug once.\r\n");
  for(ULONG tick=0;tick<=60;tick++) {
    ULONG count=0;CONFIGRET status=CM_Get_Device_Interface_List_SizeW(&count,(LPGUID)&GUID_DEVINTERFACE_USB_HUB,NULL,CM_GET_DEVICE_INTERFACE_LIST_PRESENT);
    if(status!=CR_SUCCESS || count<2 || count>sizeof(interfaces)/sizeof(interfaces[0])) {
      text("hub_list_size_status=");hex(status);text(" chars=");hex(count);emit();
    } else {
      zero(interfaces,sizeof(interfaces));
      status=CM_Get_Device_Interface_ListW((LPGUID)&GUID_DEVINTERFACE_USB_HUB,NULL,interfaces,count,CM_GET_DEVICE_INTERFACE_LIST_PRESENT);
      if(status!=CR_SUCCESS) {text("hub_list_status=");hex(status);emit();}
      else {
        ULONG pos=0,index=0;
        while(pos<count && interfaces[pos]) {
          ULONG end=pos;while(end<count && interfaces[end]) end++;
          if(end==count) {text("hub_list_unterminated\r\n");emit();break;}
          hub(interfaces+pos,tick,index++);pos=end+1;
        }
      }
    }
    FlushFileBuffers(GetStdHandle(STD_OUTPUT_HANDLE));
    if(tick==30) message("Flip the phone Type-C plug now; keep keyboard attached until reboot.\r\n");
    if(tick<60) Sleep(1000);
  }
  text("DADA_USB_PORTS_COMPLETE");emit();FlushFileBuffers(GetStdHandle(STD_OUTPUT_HANDLE));ExitProcess(0);
}
