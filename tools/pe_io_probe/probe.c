/* Read/write only a CREATE_NEW diagnostic file on the audited phone ESP. */
typedef unsigned char U8;
typedef unsigned short U16;
typedef unsigned int U32;
typedef unsigned long long U64;
typedef void *HANDLE;
typedef int BOOL;
typedef const U16 *WSTR;
#define API __declspec(dllimport)
#define INVALID ((HANDLE)(long long)-1)
API HANDLE __stdcall GetStdHandle(U32);
API BOOL __stdcall WriteFile(HANDLE,const void*,U32,U32*,void*);
API BOOL __stdcall ReadFile(HANDLE,void*,U32,U32*,void*);
API HANDLE __stdcall CreateFileW(WSTR,U32,U32,void*,U32,U32,HANDLE);
API BOOL __stdcall CloseHandle(HANDLE);
API U32 __stdcall GetLastError(void);
API BOOL __stdcall DeviceIoControl(HANDLE,U32,void*,U32,void*,U32,U32*,void*);
API BOOL __stdcall GetFileSizeEx(HANDLE,long long*);
API BOOL __stdcall FlushFileBuffers(HANDLE);
API HANDLE __stdcall FindFirstVolumeW(U16*,U32);
API BOOL __stdcall FindNextVolumeW(HANDLE,U16*,U32);
API BOOL __stdcall FindVolumeClose(HANDLE);
API BOOL __stdcall GetVolumeInformationW(WSTR,U16*,U32,U32*,U32*,U32*,U16*,U32);
API void __stdcall Sleep(U32);
API void __stdcall ExitProcess(U32);
API WSTR __stdcall GetCommandLineW(void);
#include "probe_config.h" /* Generated from private, CRC-verified GPT metadata. */
#include "disk_abi.h"
#ifndef DADA_PROBE_REVISION
#define DADA_PROBE_REVISION 20
#endif
#define TEXT_INNER(x) #x
#define TEXT(x) TEXT_INNER(x)
#define WIDE_INNER(x) L##x
#define WIDE(x) WIDE_INNER(x)
#define LABEL "R" TEXT(DADA_PROBE_REVISION)
#define WLABEL L"R" WIDE(TEXT(DADA_PROBE_REVISION))

static U8 layout[65536];
static HANDLE log_handle = INVALID;
#ifndef DADA_ESP_PATH_ONLY
static U32 length(const char *s) { U32 n=0; while(s[n]) n++; return n; }
static void log_line(const char *s) {
  U32 done;
  WriteFile(GetStdHandle((U32)-11),s,length(s),&done,0);
  if(log_handle!=INVALID) {
    WriteFile(log_handle,s,length(s),&done,0); FlushFileBuffers(log_handle);
  }
}
#endif
#if !defined(DADA_IO_SELFTEST) && !defined(DADA_ESP_PATH_ONLY)
static void log_error(const char *s) {
  U32 code=GetLastError(); char text[13]="0x00000000\r\n";
  const char *hex="0123456789abcdef";
  for(U32 i=0;i<8;i++) text[9-i]=hex[(code>>(i*4))&15];
  log_line(s);log_line(text);
}
#endif
static U32 get32(const U8 *p) { return (U32)p[0]|((U32)p[1]<<8)|((U32)p[2]<<16)|((U32)p[3]<<24); }
static U64 get64(const U8 *p) { return get32(p)|((U64)get32(p+4)<<32); }
static int equal(const U8 *a,const U8 *b,U32 n) { for(U32 i=0;i<n;i++) if(a[i]!=b[i]) return 0; return 1; }

/* Windows DRIVE_LAYOUT_INFORMATION_EX: entries at 48, GPT entry stride 144.
   Validate the returned buffer before reading any layout fields. */
static int disk_guard(const U8 *data,U32 size) {
  if(size<ENTRY_OFFSET || get32(data)!=1 || !equal(data+8,EXPECTED_DISK_GUID,16)) return 0;
  U32 count=get32(data+4), matches=0;
  if(count>128 || size<ENTRY_OFFSET+count*ENTRY_BYTES) return 0;
  for(U32 i=0;i<count;i++) {
    const U8 *p=data+ENTRY_OFFSET+i*ENTRY_BYTES;
    if(get32(p+24)!=35) continue;
    if(get32(p)!=1 || get64(p+8)!=EXPECTED_ESP_START || get64(p+16)!=EXPECTED_ESP_BYTES ||
       !equal(p+32,EXPECTED_ESP_TYPE,16) || !equal(p+48,EXPECTED_ESP_GUID,16)) return 0;
    matches++;
  }
  return matches==1;
}

#ifdef DADA_IO_SELFTEST
static void put32(U8 *p,U32 v) { for(U32 i=0;i<4;i++) p[i]=(U8)(v>>(8*i)); }
static void put64(U8 *p,U64 v) { for(U32 i=0;i<8;i++) p[i]=(U8)(v>>(8*i)); }
static void copy16(U8 *to,const U8 *from) { for(U32 i=0;i<16;i++) to[i]=from[i]; }
void MainCRTStartup(void) {
  U8 *p=layout+48;
  put32(layout,1);put32(layout+4,1);copy16(layout+8,EXPECTED_DISK_GUID);
  put32(p,1);put32(p+24,35);put64(p+8,EXPECTED_ESP_START);put64(p+16,EXPECTED_ESP_BYTES);
  copy16(p+32,EXPECTED_ESP_TYPE);copy16(p+48,EXPECTED_ESP_GUID);
  if(!disk_guard(layout,192) || disk_guard(layout,191)) ExitProcess(1);
  layout[8]^=1; if(disk_guard(layout,192)) ExitProcess(2); layout[8]^=1;
  p[8]^=1; if(disk_guard(layout,192)) ExitProcess(3); p[8]^=1;
  p[16]^=1; if(disk_guard(layout,192)) ExitProcess(4); p[16]^=1;
  p[32]^=1; if(disk_guard(layout,192)) ExitProcess(5); p[32]^=1;
  p[48]^=1; if(disk_guard(layout,192)) ExitProcess(6); p[48]^=1;
  put32(p+24,36); if(disk_guard(layout,192)) ExitProcess(7); put32(p+24,35);
  for(U32 i=0;i<144;i++) layout[192+i]=p[i];
  put32(layout+4,2); if(disk_guard(layout,336)) ExitProcess(9);
  put32(layout+4,129); if(disk_guard(layout,192)) ExitProcess(8);
  /* A 36-entry layout with the ESP at entry 35 exercises real array stepping. */
  for(U32 i=0;i<144;i++) {layout[48+34*144+i]=p[i];p[i]=0;layout[192+i]=0;}
  put32(layout+4,36);
  if(!disk_guard(layout,5232) || disk_guard(layout,5231)) ExitProcess(10);
  log_line("DADA " LABEL " guard self-test passed; Windows 144-byte entries; no disk/file I/O\r\n"); ExitProcess(0);
}
#else
#ifndef DADA_ESP_PATH_ONLY
__declspec(align(4096)) static U8 expected_block[65536];
__declspec(align(4096)) static U8 read_block[65536];
static U16 result_name[320], test_name[320];
static void make_path(U16 *out,const U16 *root,WSTR suffix) {
  U32 n=0; while(root[n] && n<250) {out[n]=root[n];n++;}
  while(*suffix && n<319) out[n++]=*suffix++;
  out[n]=0;
}
static void fill_block(U32 *seed) {
  for(U32 i=0;i<sizeof(expected_block);i+=4) {
    U32 x=*seed;x^=x<<13;x^=x>>17;x^=x<<5;*seed=x;
    for(U32 j=0;j<4;j++) expected_block[i+j]=(U8)(x>>(j*8));
  }
}
#endif
static U16 volume[256], handle_name[256];
static int find_esp(void) {
  HANDLE search=FindFirstVolumeW(volume,256);
  if(search==INVALID) return 0;
  do {
    U32 n=0,bytes=0;U8 extents[64];U16 fs[16];
    while(volume[n] && n<255) {handle_name[n]=volume[n];n++;}
    if(n<2 || n>=250) continue;
    handle_name[n-1]=0; /* Open volume without the trailing backslash. */
    HANDLE v=CreateFileW(handle_name,0,3,0,3,0,0);
    if(v==INVALID) continue;
    BOOL ok=DeviceIoControl(v,0x00560000,0,0,extents,sizeof(extents),&bytes,0);
    CloseHandle(v);
    if(!ok || bytes<32 || get32(extents)!=1 || get32(extents+8)!=0 ||
       get64(extents+16)!=EXPECTED_ESP_START || get64(extents+24)!=EXPECTED_ESP_BYTES) continue;
    if(!GetVolumeInformationW(volume,0,0,0,0,0,fs,16) ||
       fs[0]!='F' || fs[1]!='A' || fs[2]!='T' || fs[3]!='3' || fs[4]!='2' || fs[5]) continue;
    FindVolumeClose(search);return 1;
  } while(FindNextVolumeW(search,volume,256));
  FindVolumeClose(search);return 0;
}
static U32 run(void) {
  U32 bytes=0;U8 geometry[128];long long size=0;
#ifndef DADA_ESP_PATH_ONLY
  log_line("DADA_IO_" LABEL "_BEGIN\r\n");
#endif
  HANDLE disk=CreateFileW(L"\\\\.\\PhysicalDrive0",0x80000000,3,0,3,0,0);
  if(disk==INVALID) {
#ifndef DADA_ESP_PATH_ONLY
    log_error("disk_open=Failed ");
#endif
    return 10;
  }
  BOOL ok=DeviceIoControl(disk,0x0007405c,0,0,&size,sizeof(size),&bytes,0);
  if(!ok || bytes<8 || (U64)size!=EXPECTED_DISK_BYTES) {CloseHandle(disk);return 11;}
  ok=DeviceIoControl(disk,0x000700a0,0,0,geometry,sizeof(geometry),&bytes,0);
  if(!ok || bytes<24 || get32(geometry+20)!=4096) {CloseHandle(disk);return 12;}
  ok=DeviceIoControl(disk,0x00070050,0,0,layout,sizeof(layout),&bytes,0);
  CloseHandle(disk);
  if(!ok || !disk_guard(layout,bytes)) return 13;
  if(!find_esp()) return 14;
#ifdef DADA_ESP_PATH_ONLY
  /* Emit only a verified ASCII volume path for the parent's diagnostic script.
     No file creation or disk writes in this build. */
  char path[258]; U32 n=0, done=0;
  while(volume[n] && n<255) {
    if(volume[n]>127) return 25;
    path[n]=(char)volume[n]; n++;
  }
  path[n++]='\r'; path[n++]='\n';
  return WriteFile(GetStdHandle((U32)-11),path,n,&done,0) && done==n ? 0 : 26;
#else
  make_path(result_name,volume,L"EFI\\DADA\\" WLABEL L"-IO.RESULT.TXT");
  make_path(test_name,volume,L"EFI\\DADA\\" WLABEL L"-IO-TEST.BIN");
  log_handle=CreateFileW(result_name,0x40000000,1,0,1,0x80000080,0);
  if(log_handle==INVALID) {log_error("new_result_file=Failed ");return 15;}
  log_line("disk_and_esp_guard=Success\r\n");
  HANDLE file=CreateFileW(test_name,0x40000000,0,0,1,0x80000080,0);
  if(file==INVALID) {log_error("new_test_file=Failed ");return 16;}
  U32 seed=0x8750;
  for(U32 i=0;i<16;i++) {
    fill_block(&seed);bytes=0;
    if(!WriteFile(file,expected_block,sizeof(expected_block),&bytes,0) || bytes!=sizeof(expected_block)) {
      log_error("write=Failed ");CloseHandle(file);return 17;
    }
  }
  if(!FlushFileBuffers(file)) {log_error("flush=Failed ");CloseHandle(file);return 18;}
  CloseHandle(file);log_line("write_1048576_and_flush=Success\r\n");
  file=CreateFileW(test_name,0x80000000,0,0,3,0x20000080,0);
  if(file==INVALID) {log_error("unbuffered_reopen=Failed ");return 19;}
  if(!GetFileSizeEx(file,&size) || size!=1048576) {CloseHandle(file);return 20;}
  seed=0x8750;
  for(U32 i=0;i<16;i++) {
    fill_block(&seed);bytes=0;
    if(!ReadFile(file,read_block,sizeof(read_block),&bytes,0) || bytes!=sizeof(read_block) ||
       !equal(read_block,expected_block,sizeof(read_block))) {
      log_error("unbuffered_read_match=Failed ");CloseHandle(file);return 21;
    }
  }
  CloseHandle(file);log_line("unbuffered_read_match=Success\r\n");
  log_line("DADA_IO_" LABEL "_COMPLETE\r\n");return 0;
#endif
}
void MainCRTStartup(void) {
#ifdef DADA_ESP_PATH_ONLY
  WSTR command=GetCommandLineW();
  for(U32 i=0;command[i];i++) {
    WSTR flag=L"--wait60"; U32 j=0;
    while(flag[j] && command[i+j] && command[i+j]==flag[j]) j++;
    if(!flag[j] && (!command[i+j] || command[i+j]==' ')) {Sleep(60000);ExitProcess(0);}
  }
#endif
  U32 result=run();
  if(log_handle!=INVALID) CloseHandle(log_handle);
#ifndef DADA_ESP_PATH_ONLY
  if(!result) Sleep(10000);
#endif
  ExitProcess(result);
}
#endif
