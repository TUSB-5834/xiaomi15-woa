/* Freestanding ARM64 CLI for Xiaomi 15 CDSP boot, status, and FastRPC probe. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winioctl.h>
#include "../../sources/woa-oneplus-ace5-pro/src/qcom-npu/uapi.h"

void *memset(void *dst, int c, size_t n)
{
    volatile unsigned char *p = (volatile unsigned char *)dst;
    while (n--) *p++ = (unsigned char)c;
    return dst;
}

static void put_str(const char *s)
{
    DWORD n = 0, written = 0;
    while (s[n]) ++n;
    if (n) WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), s, n, &written, NULL);
}

static void put_hex32(const char *label, unsigned int v)
{
    static const char hex[] = "0123456789abcdef";
    char buf[11];
    buf[0] = '0'; buf[1] = 'x';
    for (int i = 0; i < 8; ++i) buf[9 - i] = hex[(v >> (4 * i)) & 0xf];
    buf[10] = 0;
    put_str(label);
    put_str(buf);
}

static void put_hex64(const char *label, unsigned long long v)
{
    static const char hex[] = "0123456789abcdef";
    char buf[19];
    buf[0] = '0'; buf[1] = 'x';
    for (int i = 0; i < 16; ++i) buf[17 - i] = hex[(v >> (4 * i)) & 0xf];
    buf[18] = 0;
    put_str(label);
    put_str(buf);
}

static void put_bytes_hex(const unsigned char *p, unsigned len)
{
    static const char hex[] = "0123456789abcdef";
    char buf[3];
    buf[2] = 0;
    for (unsigned i = 0; i < len; ++i) {
        buf[0] = hex[p[i] >> 4];
        buf[1] = hex[p[i] & 0xf];
        put_str(buf);
    }
}

static int str_contains(const char *hay, const char *needle)
{
    for (unsigned i = 0; hay[i]; ++i) {
        unsigned j = 0;
        while (needle[j] && hay[i + j] == needle[j]) ++j;
        if (!needle[j]) return 1;
    }
    return 0;
}

static HANDLE open_npu(DWORD access)
{
    return CreateFileW(L"\\\\.\\QcomNpu", access,
                       FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
}

static int do_status(HANDLE h)
{
    QCOM_NPU_STATUS s = {0};
    DWORD got = 0;
    if (!DeviceIoControl(h, QCOM_NPU_QUERY, NULL, 0, &s, sizeof(s), &got, NULL)) {
        put_hex32("QCOM_NPU_QUERY failed err=", GetLastError());
        put_str("\r\n");
        return 2;
    }
    put_hex32("Flags=", s.Flags);
    put_hex32(" State=", s.State);
    put_hex32(" LastStatus=", s.LastStatus);
    put_hex32(" LastResult=", s.LastResult);
    put_hex32(" SocId=", s.SocId);
    put_hex32(" Requests=", s.Requests);
    put_hex32(" Responses=", s.Responses);
    put_str("\r\n");

    DADA_CDSP_PEER_SAMPLE peer = {0};
    if (DeviceIoControl(h, DADA_CDSP_QUERY_PEER, NULL, 0, &peer, sizeof(peer), &got, NULL)) {
        put_hex32("PeerStatus=", peer.Status);
        put_hex32(" PartitionBytes=", peer.PartitionBytes);
        put_hex32(" InboundBytes=", peer.InboundBytes);
        put_hex32(" Version=", peer.Version);
        put_hex32(" ValidEntries=", peer.ValidEntries);
        put_hex32(" HasKernel=", peer.HasKernelEntry);
        put_hex32(" PeerState=", peer.State);
        put_str("\r\n");
    }

    QCOM_NPU_MEMORY_STATUS mem = {0};
    if (DeviceIoControl(h, QCOM_NPU_QUERY_MEMORY, NULL, 0, &mem, sizeof(mem), &got, NULL)) {
        put_hex32("MemOwner=", mem.Owner);
        put_hex32(" Allocations=", mem.Allocations);
        put_hex32(" WindowBytes=", mem.WindowBytes);
        put_hex64(" Budget=", mem.Budget);
        put_hex64(" Available=", mem.Available);
        put_str("\r\n");
    }
    return 0;
}

static int do_prepare(HANDLE h)
{
    DADA_CDSP_STAGE_RESULT r = {0};
    DWORD got = 0;
    if (!DeviceIoControl(h, DADA_CDSP_PREPARE_IMAGES, NULL, 0, &r, sizeof(r), &got, NULL)) {
        put_hex32("DADA_CDSP_PREPARE_IMAGES failed err=", GetLastError());
        put_str("\r\n");
        return 3;
    }
    put_hex32("StageStatus=", r.Status);
    put_hex32(" Stage=", r.Stage);
    put_hex32(" CurrentPas=", r.CurrentPas);
    put_hex32(" Segment=", r.Segment);
    put_hex32(" Completed=", r.CompletedImages);
    put_str("\r\n");
    for (unsigned i = 0; i < 2; ++i) {
        put_hex32("  ImgPas=", r.Images[i].PasId);
        put_hex32(" Bytes=", r.Images[i].ImageBytes);
        put_hex32(" Segs=", r.Images[i].LoadSegments);
        put_str(" Sha256=");
        put_bytes_hex(r.Images[i].ImageSha256, 32);
        put_str("\r\n");
    }
    return r.Status == 0 ? 0 : 4;
}

static int do_boot_or_shutdown(HANDLE h, DWORD ioctl, const char *name)
{
    DADA_CDSP_BOOT_RESULT r = {0};
    DWORD got = 0;
    if (!DeviceIoControl(h, ioctl, NULL, 0, &r, sizeof(r), &got, NULL)) {
        put_str(name);
        put_hex32(" IOCTL failed err=", GetLastError());
        put_str("\r\n");
        return 5;
    }
    put_str(name);
    put_hex32(" Step=", r.Step);
    put_hex32(" NtStatus=", r.NtStatus);
    put_hex32(" ScmRet=", (unsigned int)r.ScmRet);
    put_hex64(" ScmRes0=", r.ScmRes0);
    put_hex64(" ScmRes1=", r.ScmRes1);
    put_hex32(" IrqRetries=", r.InterruptedRetries);
    put_hex32(" WqSleeps=", r.WaitqSleeps);
    put_str("\r\n");
    put_hex32("  GlobalSyncStatus=", r.GlobalSyncStatus);
    put_hex32(" GlobalSyncScmRet=", (unsigned int)r.GlobalSyncScmRet);
    put_hex64(" GlobalSyncScmRes0=", r.GlobalSyncScmRes0);
    put_str("\r\n");
    put_hex32("  Smp2pState=", r.Smp2pState);
    put_hex32(" LinkFlags=", r.LinkFlags);
    put_hex32(" MappingStatus=", r.MappingStatus);
    put_hex32(" IommuBank=", r.IommuBank);
    put_hex32(" PagedMemory=", r.PagedMemory);
    put_str("\r\n");
    if (r.CrashReason[0]) {
        put_str("  CrashReason=");
        put_str(r.CrashReason);
        put_str("\r\n");
    }
    return r.NtStatus == 0 ? 0 : 6;
}

static int do_rpc_test(HANDLE h)
{
    DWORD got = 0;
    if (!DeviceIoControl(h, QCOM_NPU_ATTACH, NULL, 0, NULL, 0, &got, NULL)) {
        put_hex32("QCOM_NPU_ATTACH failed err=", GetLastError());
        put_str("\r\n");
        do_status(h);
        return 7;
    }
    put_str("QCOM_NPU_ATTACH OK\r\n");

    /* Try remote_handle_open("adsp_default_listener") on handle 0, scalar 0x00020200 */
    static struct {
        QCOM_NPU_PACKET Packet;
        unsigned char Payload[256];
    } pkt;
    for (unsigned i = 0; i < sizeof(pkt); ++i) ((unsigned char *)&pkt)[i] = 0;

    const char uri[] = "file:///libadsp_default_listener.so?adsp_default_listener_skel_handle_invoke&_modver=1.0";
    unsigned uriLen = 0;
    while (uri[uriLen]) ++uriLen;
    uriLen += 1; /* include NUL */

    unsigned base = (unsigned)((unsigned char *)pkt.Packet.Data - (unsigned char *)&pkt.Packet);
    unsigned off0 = base;
    unsigned off1 = (off0 + 8 + 7) & ~7u;
    unsigned off2 = (off1 + uriLen + 7) & ~7u;
    unsigned off3 = (off2 + 8 + 7) & ~7u;
    unsigned total = off3 + 64;

    pkt.Packet.Abi = QCOM_NPU_ABI;
    pkt.Packet.Handle = 0;
    pkt.Packet.Scalar = 0x00020200u; /* method 0 (open), 2 in, 2 out */
    pkt.Packet.Count = 4;
    pkt.Packet.Arg[0].Offset = off0; pkt.Packet.Arg[0].Length = 4;
    pkt.Packet.Arg[1].Offset = off1; pkt.Packet.Arg[1].Length = uriLen;
    pkt.Packet.Arg[2].Offset = off2; pkt.Packet.Arg[2].Length = 4;
    pkt.Packet.Arg[3].Offset = off3; pkt.Packet.Arg[3].Length = 64;

    *(unsigned int *)((unsigned char *)&pkt.Packet + off0) = uriLen;
    for (unsigned i = 0; i < uriLen; ++i) {
        ((unsigned char *)&pkt.Packet + off1)[i] = (unsigned char)uri[i];
    }

    if (!DeviceIoControl(h, QCOM_NPU_INVOKE, &pkt.Packet, total, &pkt.Packet, total, &got, NULL)) {
        put_hex32("QCOM_NPU_INVOKE(open) failed err=", GetLastError());
        put_str("\r\n");
    } else {
        unsigned int remoteHandle = *(unsigned int *)((unsigned char *)&pkt.Packet + off2);
        put_hex32("QCOM_NPU_INVOKE(open) OK Result=", pkt.Packet.Result);
        put_hex32(" RemoteHandle=", remoteHandle);
        put_hex32(" Bytes=", got);
        put_str("\r\n");
    }

    do_status(h);
    return 0;
}

static int do_userpd_test(HANDLE h)
{
    HANDLE sf = CreateFileW(L"C:\\ProgramData\\Dada\\Npu\\fastrpc_shell_unsigned_3",
                            GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (sf == INVALID_HANDLE_VALUE) {
        sf = CreateFileW(L"C:\\Dada\\incoming\\npu-v1\\fastrpc_shell_unsigned_3",
                         GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    }
    if (sf == INVALID_HANDLE_VALUE) {
        put_hex32("Open shell failed err=", GetLastError());
        put_str("\r\n");
        return 8;
    }
    DWORD shellBytes = GetFileSize(sf, NULL);
    if (shellBytes == INVALID_FILE_SIZE || shellBytes < 52 || shellBytes > QCOM_NPU_MAX_SHELL - 1024) {
        CloseHandle(sf);
        put_hex32("Invalid shell size=", shellBytes);
        put_str("\r\n");
        return 9;
    }
    DWORD hdrBytes = (DWORD)((unsigned char *)((QCOM_NPU_PROCESS *)0)->Shell - (unsigned char *)0);
    DWORD totalBytes = hdrBytes + shellBytes;
    QCOM_NPU_PROCESS *proc = (QCOM_NPU_PROCESS *)VirtualAlloc(NULL, totalBytes, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!proc) {
        CloseHandle(sf);
        put_str("VirtualAlloc failed\r\n");
        return 10;
    }
    proc->Abi = QCOM_NPU_ABI;
    proc->Attributes = 8;
    proc->ShellBytes = shellBytes;
    proc->HeapBytes = 0x800000u; /* 8 MiB */
    DWORD rd = 0;
    BOOL ok = ReadFile(sf, proc->Shell, shellBytes, &rd, NULL);
    CloseHandle(sf);
    if (!ok || rd != shellBytes) {
        VirtualFree(proc, 0, MEM_RELEASE);
        put_str("ReadFile shell failed\r\n");
        return 11;
    }

    DWORD got = 0;
    if (!DeviceIoControl(h, QCOM_NPU_CREATE, proc, totalBytes, NULL, 0, &got, NULL)) {
        DWORD err = GetLastError();
        VirtualFree(proc, 0, MEM_RELEASE);
        put_hex32("QCOM_NPU_CREATE failed err=", err);
        put_str("\r\n");
        do_status(h);
        return 12;
    }
    VirtualFree(proc, 0, MEM_RELEASE);
    put_str("QCOM_NPU_CREATE(unsigned V79 user-PD) OK!\r\n");

    /* Allocate 1 MiB shared buffer (tests Stage-1 paged IOMMU if enabled) */
    QCOM_NPU_SHARED_ALLOCATION sa = {0};
    sa.Allocation.Abi = QCOM_NPU_ABI;
    sa.Allocation.Flags = QCOM_NPU_SHARED;
    sa.Allocation.Bytes = 0x100000u;
    if (!DeviceIoControl(h, QCOM_NPU_SHARED_ALLOCATE, &sa, sizeof(sa), &sa, sizeof(sa), &got, NULL)) {
        put_hex32("QCOM_NPU_SHARED_ALLOCATE failed err=", GetLastError());
        put_str("\r\n");
    } else {
        put_hex32("SHARED_ALLOC OK Id=", sa.Allocation.Id);
        put_hex64(" DspAddr=", sa.Allocation.DspAddress);
        put_hex64(" UserAddr=", sa.UserAddress);
        put_str("\r\n");

        QCOM_NPU_SHARED_MAPPING sm = { QCOM_NPU_ABI, sa.Allocation.Id, 1, 0 };
        if (!DeviceIoControl(h, QCOM_NPU_MAP_SHARED, &sm, sizeof(sm), NULL, 0, &got, NULL)) {
            put_hex32("QCOM_NPU_MAP_SHARED(1) failed err=", GetLastError());
            put_str("\r\n");
        } else {
            put_str("QCOM_NPU_MAP_SHARED(1) OK!\r\n");
            sm.Map = 0;
            DeviceIoControl(h, QCOM_NPU_MAP_SHARED, &sm, sizeof(sm), NULL, 0, &got, NULL);
        }
        DeviceIoControl(h, QCOM_NPU_FREE, &sa.Allocation, sizeof(sa.Allocation), NULL, 0, &got, NULL);
    }

    do_status(h);
    return 0;
}

void mainCRTStartup(void)
{
    const char *cmd = GetCommandLineA();
    HANDLE h = open_npu(GENERIC_READ | GENERIC_WRITE);
    if (h == INVALID_HANDLE_VALUE) {
        put_hex32("Open \\\\.\\QcomNpu failed err=", GetLastError());
        put_str("\r\n");
        ExitProcess(1);
    }

    int rc = 0;
    if (str_contains(cmd, "prepare")) {
        rc = do_prepare(h);
    } else if (str_contains(cmd, "shutdown")) {
        rc = do_boot_or_shutdown(h, DADA_CDSP_SHUTDOWN, "SHUTDOWN");
    } else if (str_contains(cmd, "boot")) {
        rc = do_boot_or_shutdown(h, DADA_CDSP_BOOT, "BOOT");
    } else if (str_contains(cmd, "userpd")) {
        rc = do_userpd_test(h);
    } else if (str_contains(cmd, "rpc")) {
        rc = do_rpc_test(h);
    } else {
        rc = do_status(h);
    }

    CloseHandle(h);
    FlushFileBuffers(GetStdHandle(STD_OUTPUT_HANDLE));
    ExitProcess((UINT)rc);
}
