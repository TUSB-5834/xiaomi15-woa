/*
 * Open-source libgsluser.dll forwarding proxy for Xiaomi 15 (SM8750 / Adreno 830).
 *
 * Intercepts gsl_library_open, gsl_device_getinfo, and gsl_device_getinfo_ext;
 * all 225 other exports are forwarded directly via PE export forwarders to the
 * untouched official Qualcomm binary renamed to libgsluser_qcom.dll.
 *
 * Why this proxy exists:
 *   1. Official qcdx8480 qcvkarm64xum.dll and qcvkarm64xcompiler.dll retain full
 *      native Adreno 830 (0x44050001 / 0x70D500) support, while qcdx11arm64xum.dll
 *      and qcdx12arm64xum.dll require the true kernel rev_id (0xD5000014) and
 *      gpuVaMode = 49 (non-SVM 39-bit) from qcdxkm8750.sys.
 *   2. Official qcdx8480 libgsluser.dll omitted 0xD5000014 from conv_revid_to_chipid
 *      (0x1802B0838) and expects gpuVaMode = 0 (0x1802B5E48) to reserve its 512 MiB
 *      39-bit command aperture at 0x140000000.
 *   3. By intercepting libgsluser_qcom.dll's D3DKMTQueryAdapterInfo lookup in-memory
 *      during gsl_library_open, qcdxkm8750.sys keeps serving 0xD5000014 / gpuVaMode=49
 *      to DWM, DX11, and DX12, while libgsluser_qcom.dll receives rev_id=0xD600010A and
 *      gpuVaMode=0, and gsl_device_getinfo(_ext) restores the exact Adreno 830 identity
 *      (0x44050001, 12 MiB GMEM, highest_bank_bit=16) to qcvkarm64xum.dll.
 *
 * Set QCDX_GSL_PASSTHROUGH=1 in the environment to bypass rewriting for A/B tests.
 */

#include <stddef.h>
#include <stdint.h>

typedef void *HANDLE;
typedef void *HMODULE;
typedef void *HINSTANCE;
typedef void *LPVOID;
typedef void *FARPROC;
typedef int BOOL;
typedef unsigned long DWORD;
typedef long LONG;
typedef unsigned short WCHAR;
typedef const WCHAR *LPCWSTR;
typedef WCHAR *LPWSTR;
typedef const char *LPCSTR;

#define TRUE 1
#define MAX_PATH 260
#define DLL_PROCESS_ATTACH 1
#define LOAD_WITH_ALTERED_SEARCH_PATH 0x00000008u
#define GET_MODULE_HANDLE_EX_FLAG_PIN 0x00000001u
#define GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS 0x00000004u
#define PAGE_READWRITE 0x04u
#define WINAPI __stdcall

__declspec(dllimport) BOOL WINAPI DisableThreadLibraryCalls(HMODULE hLibModule);
__declspec(dllimport) DWORD WINAPI GetEnvironmentVariableW(LPCWSTR lpName, LPWSTR lpBuffer, DWORD nSize);
__declspec(dllimport) DWORD WINAPI GetModuleFileNameW(HMODULE hModule, LPWSTR lpFilename, DWORD nSize);
__declspec(dllimport) BOOL WINAPI GetModuleHandleExW(DWORD dwFlags, LPCWSTR lpModuleName, HMODULE *phModule);
__declspec(dllimport) HMODULE WINAPI GetModuleHandleW(LPCWSTR lpModuleName);
__declspec(dllimport) FARPROC WINAPI GetProcAddress(HMODULE hModule, LPCSTR lpProcName);
__declspec(dllimport) HMODULE WINAPI LoadLibraryExW(LPCWSTR lpLibFileName, HANDLE hFile, DWORD dwFlags);
__declspec(dllimport) HMODULE WINAPI LoadLibraryW(LPCWSTR lpLibFileName);
__declspec(dllimport) BOOL WINAPI VirtualProtect(LPVOID lpAddress, size_t dwSize, DWORD flNewProtect, DWORD *lpflOldProtect);
__declspec(dllimport) void WINAPI Sleep(DWORD dwMilliseconds);
__declspec(dllimport) HANDLE WINAPI CreateEventA(LPVOID lpEventAttributes, BOOL bManualReset, BOOL bInitialState, LPCSTR lpName);
__declspec(dllimport) BOOL WINAPI ResetEvent(HANDLE hEvent);
__declspec(dllimport) BOOL WINAPI CloseHandle(HANDLE hObject);
__declspec(dllimport) DWORD WINAPI WaitForSingleObject(HANDLE hHandle, DWORD dwMilliseconds);

#define GSL_CHIPID_ADRENO_830_R1        0x44050001u
/*
 * 0xD600020A maps via libgsluser_qcom.dll conv_revid_to_chipid (0x1802b0cd0) to 0x44060020,
 * which hits get_ubwc_mode_from_chip_id (0x1802b6b70 -> mode 8, A8xx UBWC 5.0) cleanly
 * instead of 0xD600010A -> 0x44060010 (which fell back to os_alog error and mode 2).
 * gsl_device_getinfo(_ext) then restores the exact Adreno 830 identity (0x44050001).
 */
#define GSL_COMPAT_REVID_A8X            0xD600020Au
#define GSL_GMEM_SIZE_ADRENO_830        0x00C00000u /* 12 MiB */
#define GSL_HIGHEST_BANK_BIT_ADRENO_830 16u
/*
 * qcvkarm64xum.dll (0x180429230..0x180429250) checks devinfo_ext.pfp_ucode_ver (+0x38)
 * against full 32-bit min ucode version 0x01500052 (+0xAD88), whereas libgsluser_qcom.dll
 * (0x1802b69b8) loads UMDRIVERPRIVATE+0x19C with 16-bit `ldrh`, truncating the upper 0x0150!
 * Report the full 32-bit Adreno 830 gen80000_sqe.fw header word (0x01500081) in getinfo_ext.
 */
#define GSL_MIN_A8X_SQE_UCODE_VER       0x01500052u
#define GSL_ADRENO_830_SQE_UCODE_VER    0x01500081u

/*
 * Official libgsluser_qcom.dll (0x1802B5E80 / 0x1806845D8) reserves [0x140000000, +512 MiB)
 * on the CPU via VirtualAlloc when gpuVaMode == 0 and starts general GPU VA allocations at
 * 0x160000000, leaving [0x140000000, 0x160000000) unmapped in the SMMU page table unless
 * backed by D3DDDIGPUVIRTUALADDRESS_RESERVE_ZERO (ZeroPage 0xE47 PTEs).
 * Reserve in 16 MiB chunks so any co-resident D3D12 allocation in the same process VA space
 * skips only its chunk without failing the remaining aperture.
 */
#define GSL_APERTURE_BASE_GPUVA         0x0000000140000000ULL
#define GSL_APERTURE_CHUNK_BYTES        0x0000000001000000ULL /* 16 MiB chunks */
#define GSL_APERTURE_CHUNK_COUNT        4u                    /* 64 MiB guard; leaves 448 MiB for D3D12 WSI */
#define D3DDDI_GPUVA_RESERVE_ZERO       1u

/*
 * KERNEL32!GetProcAddress IAT / ARM64EC AuxiliaryIAT / AuxiliaryIATCopy slot RVAs, verified
 * offline (PE import directory + IMAGE_LOAD_CONFIG.CHPEMetadataPointer) per known build.
 * Keyed by SizeOfImage; unknown builds are left unhooked rather than patched blindly.
 */
typedef struct qcom_gsl_layout {
    uint32_t size_of_image;
    uint32_t iat_rva;
    uint32_t auxiat_rva;
    uint32_t auxcopy_rva;
    uint32_t create_ev_iat_rva;
    uint32_t create_ev_aux_rva;
    uint32_t create_ev_copy_rva;
    uint32_t close_h_iat_rva;
    uint32_t close_h_aux_rva;
    uint32_t close_h_copy_rva;
    uint32_t wait_obj_iat_rva;
    uint32_t wait_obj_aux_rva;
    uint32_t wait_obj_copy_rva;
} qcom_gsl_layout_t;

static const qcom_gsl_layout_t k_gsl_layouts[] = {
    {
        0x00737000u, /* 32.0.187.1 (v2026.12.1) */
        0x005A4098u, 0x00727098u, 0x007265A0u, /* GetProcAddress */
        0x005A4160u, 0x00727160u, 0x00726668u, /* CreateEventA */
        0x005A4150u, 0x00727150u, 0x00726658u, /* CloseHandle */
        0x005A41D8u, 0x007271D8u, 0x007266E0u, /* WaitForSingleObject */
    },
    {
        0x00759000u, /* 32.0.181.0 (v2026.10.1) */
        0x005C1098u, 0x00748098u, 0x00747258u, /* GetProcAddress */
        0x005C1160u, 0x00748160u, 0x00747320u, /* CreateEventA */
        0x005C1150u, 0x00748150u, 0x00747310u, /* CloseHandle */
        0x005C11D8u, 0x007481D8u, 0x00747398u, /* WaitForSingleObject */
    },
    {
        0x00597000u, /* 32.0.141.0 (SM8750 bundle) */
        0x00404068u, 0x00587068u, 0x00586C10u,
        0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u,
    },
};

/* Verified against libgsluser.dll 0x180018c90 (32 bytes) */
typedef struct gsl_devinfo_wire {
    uint32_t device_id;         /* +0x00 */
    uint32_t chip_id;           /* +0x04 */
    uint32_t mmu_enabled;       /* +0x08 */
    uint32_t pad_0c;            /* +0x0C */
    uint64_t gmem_gpubaseaddr;  /* +0x10 */
    uint32_t gmem_sizebytes;    /* +0x18 */
    uint32_t pad_1c;            /* +0x1C */
} gsl_devinfo_wire_t;

/* Verified against libgsluser.dll 0x180019120 / 0x1802b6940 (136-byte base header) */
typedef struct gsl_devinfo_ext_wire {
    uint32_t device_id;                 /* +0x00 */
    uint32_t chip_id;                   /* +0x04 */
    uint32_t platform;                  /* +0x08 */
    uint32_t pad_0c;                    /* +0x0C */
    uint64_t gmem_gpubaseaddr;          /* +0x10 */
    uint64_t gmem_sizebytes;            /* +0x18 */
    uint64_t field_mask;                /* +0x20: bit 2 = ucode_info, bit 3 = highest_bank_bit */
    uint64_t gmem_vabaseaddr;           /* +0x28 */
    uint32_t cmdbatch_supports_ktime;   /* +0x30 */
    uint32_t me_ucode_ver;              /* +0x34: copied from UMDRIVERPRIVATE+0x19E */
    uint32_t pfp_ucode_ver;             /* +0x38: copied from UMDRIVERPRIVATE+0x19C (SQE ucode ver) */
    uint8_t  reserved_3c[0x08];         /* +0x3C..+0x43 */
    uint32_t highest_bank_bit;          /* +0x44 */
    uint8_t  reserved_48[0x40];         /* +0x48..+0x87 */
} gsl_devinfo_ext_wire_t;

typedef struct d3dkmt_queryadapterinfo_wire {
    uint32_t hAdapter;              /* +0x00 */
    uint32_t Type;                  /* +0x04: 0 = KMTQAITYPE_UMDRIVERPRIVATE */
    void    *pPrivateDriverData;    /* +0x08 */
    uint32_t PrivateDriverDataSize; /* +0x10: 0x730 (1840) */
} d3dkmt_queryadapterinfo_wire_t;

typedef struct d3dddi_reservegpuvirtualaddress_wire {
    uint32_t hPagingQueue;          /* +0x00 */
    uint32_t pad_04;                /* +0x04 */
    uint64_t BaseAddress;           /* +0x08 */
    uint64_t MinimumAddress;        /* +0x10 */
    uint64_t MaximumAddress;        /* +0x18 */
    uint64_t Size;                  /* +0x20 */
    uint32_t ReservationType;       /* +0x28: 1 = D3DDDIGPUVIRTUALADDRESS_RESERVE_ZERO */
    uint32_t pad_2c;                /* +0x2C */
    uint64_t DriverProtection;      /* +0x30 */
    uint64_t VirtualAddress;        /* +0x38 */
    uint64_t PagingFenceValue;      /* +0x40 */
} d3dddi_reservegpuvirtualaddress_wire_t;

typedef struct d3dkmt_createpagingqueue_wire {
    uint32_t hDevice;                       /* +0x00 */
    uint32_t Priority;                      /* +0x04 */
    uint32_t hPagingQueue;                  /* +0x08 */
    uint32_t hSyncObject;                   /* +0x0C */
    volatile const uint64_t *FenceCpuVa;    /* +0x10 */
    uint32_t PhysicalAdapterIndex;          /* +0x18 */
    uint32_t pad_1c;                        /* +0x1C */
} d3dkmt_createpagingqueue_wire_t;

typedef struct d3dkmt_waitforsyncobjfromcpu_wire {
    uint32_t hDevice;                       /* +0x00 */
    uint32_t ObjectCount;                   /* +0x04 */
    const uint32_t *ObjectHandleArray;      /* +0x08 */
    const uint64_t *FenceValueArray;        /* +0x10 */
    void    *hAsyncEvent;                   /* +0x18 */
    uint32_t Flags;                         /* +0x20 */
    uint32_t pad_24;                        /* +0x24 */
} d3dkmt_waitforsyncobjfromcpu_wire_t;

#define NTSTATUS_PENDING 0x00000103

_Static_assert(sizeof(gsl_devinfo_wire_t) == 0x20u, "gsl_devinfo_wire_t must be 32 bytes");
_Static_assert(sizeof(gsl_devinfo_ext_wire_t) == 0x88u, "gsl_devinfo_ext_wire_t must be 136 bytes");
_Static_assert(sizeof(d3dddi_reservegpuvirtualaddress_wire_t) == 0x48u, "reservegpuvirtualaddress must be 72 bytes");
_Static_assert(sizeof(d3dkmt_createpagingqueue_wire_t) == 0x20u, "createpagingqueue must be 32 bytes");
_Static_assert(sizeof(d3dkmt_waitforsyncobjfromcpu_wire_t) == 0x28u, "waitforsyncobjfromcpu must be 40 bytes");

typedef int (*pfn_gsl_library_open_t)(uint32_t flags);
typedef int (*pfn_gsl_device_getinfo_t)(uint32_t devhandle, gsl_devinfo_wire_t *devinfo);
typedef int (*pfn_gsl_device_getinfo_ext_t)(uint32_t devhandle, gsl_devinfo_ext_wire_t *devinfo_ext);
typedef int (WINAPI *pfn_D3DKMTQueryAdapterInfo_t)(const d3dkmt_queryadapterinfo_wire_t *pData);
typedef int (WINAPI *pfn_D3DKMTCreatePagingQueue_t)(d3dkmt_createpagingqueue_wire_t *pData);
typedef int (WINAPI *pfn_D3DKMTWaitForSyncObjFromCpu_t)(const d3dkmt_waitforsyncobjfromcpu_wire_t *pData);
typedef int (WINAPI *pfn_D3DKMTReserveGpuVirtualAddress_t)(d3dddi_reservegpuvirtualaddress_wire_t *pData);
typedef int (WINAPI *pfn_D3DKMTMapGpuVirtualAddress_t)(void *pData);
typedef int (WINAPI *pfn_D3DKMTOpenResourceFromNtHandle_t)(void *pData);

typedef struct pq_track_slot {
    uint32_t hPagingQueue;
    uint32_t hDevice;
    uint32_t hSyncObject;
    volatile const uint64_t *FenceCpuVa;
} pq_track_slot_t;

#define MAX_TRACKED_PQ 16u

static HMODULE g_self_module = NULL;
static volatile LONG g_init_state = 0; /* 0=uninit, 1=initing, 2=ready */
static HMODULE g_real_gsl = NULL;
static pfn_gsl_library_open_t g_real_lib_open = NULL;
static pfn_gsl_device_getinfo_t g_real_getinfo = NULL;
static pfn_gsl_device_getinfo_ext_t g_real_getinfo_ext = NULL;
static volatile pfn_D3DKMTQueryAdapterInfo_t g_real_qai = NULL;
static volatile pfn_D3DKMTCreatePagingQueue_t g_real_create_pq = NULL;
static volatile pfn_D3DKMTWaitForSyncObjFromCpu_t g_real_wait_cpu = NULL;
static volatile pfn_D3DKMTReserveGpuVirtualAddress_t g_real_reserve_gpu_va = NULL;
static volatile pfn_D3DKMTMapGpuVirtualAddress_t g_real_map_gpu_va = NULL;
static volatile pfn_D3DKMTOpenResourceFromNtHandle_t g_real_open_nt_res = NULL;
static volatile LONG g_next_shared_handle = 0x100000;
static volatile LONG g_aperture_lock = 0;
static volatile uint32_t g_reserved_pq = 0;
static pq_track_slot_t g_pq_slots[MAX_TRACKED_PQ];
static int g_passthrough = 0;
static int g_reserve_zero = 0;
static int g_no_evpool = 0;
static int g_hook_ok = 0; /* fail closed: never run libgsluser_qcom.dll unproxied */
static int g_is_141_gsl = 0;

/*
 * Lock-free anonymous manual-reset Event pool for 181.0 libgsluser_qcom.dll!0x1802b1fb0
 * (d3dkmt_syncobj_wait_from_cpu), which otherwise calls CreateEventA + CloseHandle on
 * every finite-timeout wait.
 *
 * State machine per slot:
 *   0 = empty (h == NULL)
 *   1 = idle  (h != NULL, already reset and ready to borrow)
 *   2 = borrowed (in-flight wait; NOT yet observed WAIT_OBJECT_0)
 *   3 = borrowed & signaled (WaitForSingleObject returned WAIT_OBJECT_0, so dxgkrnl has
 *       already completed & released its event reference -> safe to ResetEvent & reuse)
 * If CloseHandle runs while state == 2 (WAIT_TIMEOUT or D3DKMT error), the slot is evicted
 * and real CloseHandle is called so a delayed kernel signal can never wake another wait.
 */
#define EV_POOL_SIZE 16u
typedef struct ev_pool_slot {
    HANDLE h;
    volatile LONG state;
} ev_pool_slot_t;

static ev_pool_slot_t g_ev_pool[EV_POOL_SIZE];

static LONG atomic_cmpxchg(volatile LONG *dst, LONG exch, LONG comp) {
    __atomic_compare_exchange_n(dst, &comp, exch, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    return comp;
}

static int str_eq(const char *a, const char *b) {
    if (!a || !b) return 0;
    while (*a && *b) {
        if (*a != *b) return 0;
        a++;
        b++;
    }
    return *a == *b;
}

static void zero_mem(volatile void *dst, size_t n) {
    volatile uint8_t *p = (volatile uint8_t *)dst;
    for (size_t i = 0; i < n; i++) {
        p[i] = 0u;
    }
}

static void wait_paging_fence(uint32_t pq, uint64_t fence_val) {
    if (!pq || !fence_val) return;
    uint32_t h_dev = 0, h_sync = 0;
    volatile const uint64_t *cpu_va = NULL;
    for (uint32_t i = 0; i < MAX_TRACKED_PQ; i++) {
        if (g_pq_slots[i].hPagingQueue == pq) {
            h_dev = g_pq_slots[i].hDevice;
            h_sync = g_pq_slots[i].hSyncObject;
            cpu_va = g_pq_slots[i].FenceCpuVa;
            break;
        }
    }
    if (cpu_va && *cpu_va >= fence_val) {
        return;
    }
    if (!h_dev || !h_sync) return;

    pfn_D3DKMTWaitForSyncObjFromCpu_t wait_fn = g_real_wait_cpu;
    if (!wait_fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            wait_fn = (pfn_D3DKMTWaitForSyncObjFromCpu_t)GetProcAddress(
                gdi, "D3DKMTWaitForSynchronizationObjectFromCpu");
            if (wait_fn) g_real_wait_cpu = wait_fn;
        }
    }
    if (!wait_fn) return;

    d3dkmt_waitforsyncobjfromcpu_wire_t wd;
    zero_mem(&wd, sizeof(wd));
    wd.hDevice = h_dev;
    wd.ObjectCount = 1u;
    wd.ObjectHandleArray = &h_sync;
    wd.FenceValueArray = &fence_val;
    (void)wait_fn(&wd);
}

static void ensure_gsl_aperture_reserved(uint32_t pq) {
    if (!pq || g_passthrough) return;
    if (__atomic_load_n(&g_reserved_pq, __ATOMIC_ACQUIRE) == pq) return;

    while (atomic_cmpxchg(&g_aperture_lock, 1, 0) != 0) {
        Sleep(0);
    }
    if (__atomic_load_n(&g_reserved_pq, __ATOMIC_RELAXED) != pq) {
        pfn_D3DKMTReserveGpuVirtualAddress_t res_fn = g_real_reserve_gpu_va;
        if (!res_fn) {
            HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
            if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
            if (gdi) {
                res_fn = (pfn_D3DKMTReserveGpuVirtualAddress_t)GetProcAddress(gdi, "D3DKMTReserveGpuVirtualAddress");
                if (res_fn) g_real_reserve_gpu_va = res_fn;
            }
        }
        if (res_fn) {
            uint64_t last_fence = 0;
            for (uint32_t i = 0; i < GSL_APERTURE_CHUNK_COUNT; i++) {
                d3dddi_reservegpuvirtualaddress_wire_t rv;
                zero_mem(&rv, sizeof(rv));
                rv.hPagingQueue = pq;
                rv.BaseAddress = GSL_APERTURE_BASE_GPUVA + ((uint64_t)i * GSL_APERTURE_CHUNK_BYTES);
                rv.Size = GSL_APERTURE_CHUNK_BYTES;
                rv.ReservationType = D3DDDI_GPUVA_RESERVE_ZERO;
                int st = res_fn(&rv);
                if (st == NTSTATUS_PENDING && rv.PagingFenceValue > last_fence) {
                    last_fence = rv.PagingFenceValue;
                }
            }
            if (last_fence) {
                wait_paging_fence(pq, last_fence);
            }
            __atomic_store_n(&g_reserved_pq, pq, __ATOMIC_RELEASE);
        }
    }
    __atomic_store_n(&g_aperture_lock, 0, __ATOMIC_RELEASE);
}

static int WINAPI hooked_D3DKMTCreatePagingQueue(d3dkmt_createpagingqueue_wire_t *pData) {
    pfn_D3DKMTCreatePagingQueue_t fn = g_real_create_pq;
    if (!fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            fn = (pfn_D3DKMTCreatePagingQueue_t)GetProcAddress(gdi, "D3DKMTCreatePagingQueue");
            if (fn) g_real_create_pq = fn;
        }
    }
    if (!fn) return -1;
    int st = fn(pData);
    if (st >= 0 && pData && pData->hPagingQueue) {
        while (atomic_cmpxchg(&g_aperture_lock, 1, 0) != 0) {
            Sleep(0);
        }
        for (uint32_t i = 0; i < MAX_TRACKED_PQ; i++) {
            if (!g_pq_slots[i].hPagingQueue || g_pq_slots[i].hPagingQueue == pData->hPagingQueue) {
                g_pq_slots[i].hPagingQueue = pData->hPagingQueue;
                g_pq_slots[i].hDevice = pData->hDevice;
                g_pq_slots[i].hSyncObject = pData->hSyncObject;
                g_pq_slots[i].FenceCpuVa = pData->FenceCpuVa;
                break;
            }
        }
        __atomic_store_n(&g_aperture_lock, 0, __ATOMIC_RELEASE);
    }
    return st;
}

static int WINAPI hooked_D3DKMTReserveGpuVirtualAddress(d3dddi_reservegpuvirtualaddress_wire_t *pData) {
    pfn_D3DKMTReserveGpuVirtualAddress_t fn = g_real_reserve_gpu_va;
    if (!fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            fn = (pfn_D3DKMTReserveGpuVirtualAddress_t)GetProcAddress(gdi, "D3DKMTReserveGpuVirtualAddress");
            if (fn) g_real_reserve_gpu_va = fn;
        }
    }
    if (!fn) return -1;
    int st = fn(pData);
    /*
     * Fix libgsluser_qcom.dll bug at 0x180598e70 (`tbnz w0, #0x1f` before `cmp w0, #0x103`):
     * NT_SUCCESS(STATUS_PENDING) is true, so libgsluser_qcom.dll never waits on PagingFenceValue!
     */
    if (st == NTSTATUS_PENDING && pData && !g_passthrough) {
        wait_paging_fence(pData->hPagingQueue, pData->PagingFenceValue);
        return 0;
    }
    return st;
}

static int WINAPI hooked_D3DKMTMapGpuVirtualAddress(void *pData) {
    pfn_D3DKMTMapGpuVirtualAddress_t fn = g_real_map_gpu_va;
    if (!fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            fn = (pfn_D3DKMTMapGpuVirtualAddress_t)GetProcAddress(gdi, "D3DKMTMapGpuVirtualAddress");
            if (fn) g_real_map_gpu_va = fn;
        }
    }
    if (!fn) return -1;
    uint32_t pq = pData ? *(const uint32_t *)pData : 0u;
    if (pq && !g_passthrough) {
        ensure_gsl_aperture_reserved(pq);
    }
    int st = fn(pData);
    /*
     * Fix libgsluser_qcom.dll bug at 0x180598b78 (`tbnz w0, #0x1f` before `cmp w0, #0x103`):
     * Wait on D3DDDI_MAPGPUVIRTUALADDRESS::PagingFenceValue (+0x60) before returning 0.
     */
    if (st == NTSTATUS_PENDING && pData && !g_passthrough) {
        uint64_t fence = *(const uint64_t *)((const uint8_t *)pData + 0x60u);
        wait_paging_fence(pq, fence);
        return 0;
    }
    return st;
}

static void fixup_shared_alloc_priv(uint8_t *priv, uint32_t priv_bytes) {
    if (!priv || priv_bytes < 0x130u) return;
    if (*(const uint32_t *)(priv + 0x00u) != 0x130u) return;
    uint64_t raw_size = *(const uint64_t *)(priv + 0x10u);
    if (!raw_size) return;
    uint64_t aligned = (raw_size + 0xFFFULL) & ~0xFFFULL;
    uint32_t extra_tail = *(const uint32_t *)(priv + 0xB4u);
    uint64_t total_aligned = (raw_size + (uint64_t)extra_tail + 0xFFFULL) & ~0xFFFULL;
    if (*(const uint64_t *)(priv + 0x20u) == 0ULL) {
        *(uint64_t *)(priv + 0x20u) = 0xFC000000ULL;
    }
    if (*(const uint64_t *)(priv + 0x30u) == 0ULL) {
        *(uint64_t *)(priv + 0x30u) = aligned;
    }
    if (*(const uint64_t *)(priv + 0xB8u) == 0ULL) {
        *(uint64_t *)(priv + 0xB8u) = total_aligned;
    }
    if (*(const uint64_t *)(priv + 0xC8u) == 0ULL) {
        LONG id = __atomic_add_fetch(&g_next_shared_handle, 1, __ATOMIC_RELAXED);
        *(uint64_t *)(priv + 0xC8u) = (uint64_t)(uint32_t)id;
    }
}

static int WINAPI hooked_D3DKMTOpenResourceFromNtHandle(void *pData) {
    pfn_D3DKMTOpenResourceFromNtHandle_t fn = g_real_open_nt_res;
    if (!fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            fn = (pfn_D3DKMTOpenResourceFromNtHandle_t)GetProcAddress(
                gdi, "D3DKMTOpenResourceFromNtHandle");
            if (fn) g_real_open_nt_res = fn;
        }
    }
    if (!fn) return -1;
    int st = fn(pData);
    if (st >= 0 && pData && !g_passthrough) {
        const uint8_t *d = (const uint8_t *)pData;
        uint32_t num_allocs = *(const uint32_t *)(d + 0x10u);
        uint8_t *open_info2 = *(uint8_t *const *)(d + 0x18u);
        uint32_t total_size = *(const uint32_t *)(d + 0x40u);
        uint8_t *total_buf  = *(uint8_t *const *)(d + 0x48u);
        fixup_shared_alloc_priv(total_buf, total_size);
        if (num_allocs >= 1u && open_info2) {
            uint8_t *p0 = *(uint8_t *const *)(open_info2 + 0x08u);
            uint32_t s0 = *(const uint32_t *)(open_info2 + 0x10u);
            fixup_shared_alloc_priv(p0, s0);
        }
    }
    return st;
}

static int WINAPI hooked_D3DKMTQueryAdapterInfo(const d3dkmt_queryadapterinfo_wire_t *pData) {
    pfn_D3DKMTQueryAdapterInfo_t fn = g_real_qai;
    if (!fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            fn = (pfn_D3DKMTQueryAdapterInfo_t)GetProcAddress(gdi, "D3DKMTQueryAdapterInfo");
            if (fn) g_real_qai = fn;
        }
    }
    if (!fn) return -1;
    int st = fn(pData);
    if (st == 0 && !g_passthrough && pData &&
        pData->Type == 0u &&
        pData->PrivateDriverDataSize == 0x730u &&
        pData->pPrivateDriverData) {
        uint8_t *priv = (uint8_t *)pData->pPrivateDriverData;
        uint32_t abi_major = *(const uint32_t *)(priv + 0x004u);
        if (abi_major == 4u) {
            /*
             * Provide A8x compatible rev_id for libgsluser_qcom.dll conv_revid_to_chipid.
             * Keep gpuVaMode (+0x3C0) = 49 (QCT_GPUVA_MODE_NON_SVM_39BIT) by default so
             * libgsluser_qcom.dll skips VirtualAlloc(0x140000000, 512M) and coexists
             * cleanly with D3D12Swapchain without zero-page aperture collisions.
             */
            *(uint32_t *)(priv + 0x014u) = GSL_COMPAT_REVID_A8X;
            /*
             * Mask engines[0].engineFlags bit 0 (HwQueue) ONLY on 32.0.141.0:
             * 141.0 libgsluser_qcom.dll lacks D3DKMTCreateHwQueue and must stay on the
             * legacy virtual-context path. 32.0.181.0 (0x00759000) natively implements
             * D3DKMTCreateHwQueue (0x1802ba338) and requires bit 0 intact under HAGS.
             */
            if (g_is_141_gsl) {
                *(uint32_t *)(priv + 0x018u) &= ~1u;
            }
            *(uint16_t *)(priv + 0x19Cu) = 0u; /* avoid 16-bit ldrh truncation; full 0x01500081 set in getinfo_ext */
            if (g_reserve_zero) {
                *(uint32_t *)(priv + 0x3C0u) = 0u;
            }
        }
    }
    return st;
}

static FARPROC WINAPI hooked_GetProcAddress(HMODULE hModule, LPCSTR lpProcName) {
    FARPROC real_proc = GetProcAddress(hModule, lpProcName);
    /* Check if lpProcName is a string pointer (not an ordinal <= 0xFFFF) */
    if (real_proc && ((uintptr_t)lpProcName > 0xFFFFu)) {
        if (str_eq(lpProcName, "D3DKMTQueryAdapterInfo")) {
            g_real_qai = (pfn_D3DKMTQueryAdapterInfo_t)real_proc;
            return (FARPROC)&hooked_D3DKMTQueryAdapterInfo;
        }
        if (str_eq(lpProcName, "D3DKMTCreatePagingQueue")) {
            g_real_create_pq = (pfn_D3DKMTCreatePagingQueue_t)real_proc;
            return (FARPROC)&hooked_D3DKMTCreatePagingQueue;
        }
        if (str_eq(lpProcName, "D3DKMTWaitForSynchronizationObjectFromCpu")) {
            g_real_wait_cpu = (pfn_D3DKMTWaitForSyncObjFromCpu_t)real_proc;
            return real_proc;
        }
        if (str_eq(lpProcName, "D3DKMTReserveGpuVirtualAddress")) {
            g_real_reserve_gpu_va = (pfn_D3DKMTReserveGpuVirtualAddress_t)real_proc;
            return (FARPROC)&hooked_D3DKMTReserveGpuVirtualAddress;
        }
        if (str_eq(lpProcName, "D3DKMTMapGpuVirtualAddress")) {
            g_real_map_gpu_va = (pfn_D3DKMTMapGpuVirtualAddress_t)real_proc;
            return (FARPROC)&hooked_D3DKMTMapGpuVirtualAddress;
        }
        if (str_eq(lpProcName, "D3DKMTOpenResourceFromNtHandle")) {
            g_real_open_nt_res = (pfn_D3DKMTOpenResourceFromNtHandle_t)real_proc;
            return (FARPROC)&hooked_D3DKMTOpenResourceFromNtHandle;
        }
    }
    return real_proc;
}

static HANDLE WINAPI hooked_CreateEventA(LPVOID lpAttr, BOOL bManualReset, BOOL bInitialState, LPCSTR lpName) {
    if (g_passthrough || g_no_evpool || lpAttr != NULL || !bManualReset || bInitialState || lpName != NULL) {
        return CreateEventA(lpAttr, bManualReset, bInitialState, lpName);
    }
    for (uint32_t i = 0; i < EV_POOL_SIZE; i++) {
        if (atomic_cmpxchg(&g_ev_pool[i].state, 2, 1) == 1) {
            return g_ev_pool[i].h;
        }
    }
    for (uint32_t i = 0; i < EV_POOL_SIZE; i++) {
        if (atomic_cmpxchg(&g_ev_pool[i].state, 2, 0) == 0) {
            HANDLE h = CreateEventA(NULL, TRUE, 0, NULL);
            if (!h) {
                __atomic_store_n(&g_ev_pool[i].state, 0, __ATOMIC_RELEASE);
                return NULL;
            }
            g_ev_pool[i].h = h;
            return h;
        }
    }
    return CreateEventA(NULL, TRUE, 0, NULL);
}

static DWORD WINAPI hooked_WaitForSingleObject(HANDLE hHandle, DWORD dwMilliseconds) {
    DWORD rc = WaitForSingleObject(hHandle, dwMilliseconds);
    if (rc == 0u && hHandle && !g_passthrough && !g_no_evpool) {
        for (uint32_t i = 0; i < EV_POOL_SIZE; i++) {
            if (__atomic_load_n(&g_ev_pool[i].state, __ATOMIC_ACQUIRE) == 2 &&
                g_ev_pool[i].h == hHandle) {
                __atomic_store_n(&g_ev_pool[i].state, 3, __ATOMIC_RELEASE);
                break;
            }
        }
    }
    return rc;
}

static BOOL WINAPI hooked_CloseHandle(HANDLE hObject) {
    if (hObject && !g_passthrough && !g_no_evpool) {
        for (uint32_t i = 0; i < EV_POOL_SIZE; i++) {
            LONG st = __atomic_load_n(&g_ev_pool[i].state, __ATOMIC_ACQUIRE);
            if ((st == 2 || st == 3) && g_ev_pool[i].h == hObject) {
                if (st == 3 && ResetEvent(hObject)) {
                    __atomic_store_n(&g_ev_pool[i].state, 1, __ATOMIC_RELEASE);
                    return TRUE;
                }
                g_ev_pool[i].h = NULL;
                __atomic_store_n(&g_ev_pool[i].state, 0, __ATOMIC_RELEASE);
                return CloseHandle(hObject);
            }
        }
    }
    return CloseHandle(hObject);
}

static int install_iat_slot_hook(uint8_t *base, uint32_t iat_rva, uint32_t aux_rva, uint32_t auxcopy_rva,
                                 void *expected_fn, void *hook_fn) {
    if (!iat_rva) return 0;
    void **iat_slot = (void **)(base + iat_rva);
#if defined(__aarch64__) || defined(_M_ARM64)
    if (expected_fn && *iat_slot != expected_fn) return 0;
#else
    (void)expected_fn;
#endif
    DWORD old_prot = 0;
    if (!VirtualProtect(iat_slot, sizeof(void *), PAGE_READWRITE, &old_prot)) {
        return 0;
    }
    *iat_slot = hook_fn;
    VirtualProtect(iat_slot, sizeof(void *), old_prot, &old_prot);
#if defined(__x86_64__) || defined(_M_X64)
    if (!aux_rva || !auxcopy_rva) return 0;
    void *exit_thunk = *(void *const *)(base + auxcopy_rva);
    void **aux_slot = (void **)(base + aux_rva);
    if (!exit_thunk || !VirtualProtect(aux_slot, sizeof(void *), PAGE_READWRITE, &old_prot)) {
        return 0;
    }
    *aux_slot = exit_thunk;
    VirtualProtect(aux_slot, sizeof(void *), old_prot, &old_prot);
#else
    (void)aux_rva;
    (void)auxcopy_rva;
#endif
    return 1;
}

static void install_gsl_qai_hook(HMODULE mod) {
    uint8_t *base = (uint8_t *)mod;
    if (*(const uint16_t *)base != 0x5A4Du) return;
    uint32_t pe_off = *(const uint32_t *)(base + 0x3Cu);
    if (pe_off > 0x400u || *(const uint32_t *)(base + pe_off) != 0x00004550u) return;
    uint32_t size_of_image = *(const uint32_t *)(base + pe_off + 0x50u);
    const qcom_gsl_layout_t *lay = NULL;
    for (size_t i = 0; i < sizeof(k_gsl_layouts) / sizeof(k_gsl_layouts[0]); i++) {
        if (k_gsl_layouts[i].size_of_image == size_of_image) {
            lay = &k_gsl_layouts[i];
            break;
        }
    }
    if (!lay) return;
    g_is_141_gsl = (size_of_image == 0x00597000u);

    g_hook_ok = install_iat_slot_hook(
        base, lay->iat_rva, lay->auxiat_rva, lay->auxcopy_rva,
        (void *)&GetProcAddress, (void *)&hooked_GetProcAddress
    );

    if (g_hook_ok && !g_passthrough && !g_no_evpool &&
        lay->create_ev_iat_rva && lay->close_h_iat_rva && lay->wait_obj_iat_rva) {
        (void)install_iat_slot_hook(
            base, lay->create_ev_iat_rva, lay->create_ev_aux_rva, lay->create_ev_copy_rva,
            (void *)&CreateEventA, (void *)&hooked_CreateEventA
        );
        (void)install_iat_slot_hook(
            base, lay->wait_obj_iat_rva, lay->wait_obj_aux_rva, lay->wait_obj_copy_rva,
            (void *)&WaitForSingleObject, (void *)&hooked_WaitForSingleObject
        );
        (void)install_iat_slot_hook(
            base, lay->close_h_iat_rva, lay->close_h_aux_rva, lay->close_h_copy_rva,
            (void *)&CloseHandle, (void *)&hooked_CloseHandle
        );
    }
}

static void ensure_real_gsl_loaded(void) {
    LONG state = atomic_cmpxchg(&g_init_state, 1, 0);
    if (state == 2) return;
    if (state == 1) {
        while (atomic_cmpxchg(&g_init_state, 2, 2) != 2) {
            Sleep(0);
        }
        return;
    }

    WCHAR env_buf[16];
    DWORD env_len = GetEnvironmentVariableW(L"QCDX_GSL_PASSTHROUGH", env_buf, 16);
    if (env_len > 0 && env_buf[0] == L'1') {
        g_passthrough = 1;
    }
    env_len = GetEnvironmentVariableW(L"QCDX_GSL_RESERVE_ZERO", env_buf, 16);
    if (env_len > 0 && env_buf[0] == L'1') {
        g_reserve_zero = 1;
    }
    env_len = GetEnvironmentVariableW(L"QCDX_GSL_NO_EVPOOL", env_buf, 16);
    if (env_len > 0 && env_buf[0] == L'1') {
        g_no_evpool = 1;
    }

    WCHAR path[MAX_PATH];
    HMODULE mod = GetModuleHandleW(L"libgsluser_qcom.dll");
    if (!mod && g_self_module) {
        DWORD n = GetModuleFileNameW(g_self_module, path, MAX_PATH);
        if (n > 0 && n < MAX_PATH - 32) {
            DWORD slash = n;
            while (slash > 0 && path[slash - 1] != L'\\' && path[slash - 1] != L'/') {
                slash--;
            }
            static const WCHAR suffix[] = L"libgsluser_qcom.dll";
            if (slash + (sizeof(suffix) / sizeof(suffix[0])) < MAX_PATH) {
                for (size_t i = 0; i < (sizeof(suffix) / sizeof(suffix[0])); i++) {
                    path[slash + i] = suffix[i];
                }
                mod = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
            }
        }
    }
    if (!mod) {
        mod = LoadLibraryW(L"libgsluser_qcom.dll");
    }
    if (mod) {
        HMODULE pinned = NULL;
        /*
         * Pin this proxy DLL alongside libgsluser_qcom.dll so multi-instance apps
         * (e.g. FurMark creating/destroying a probe VkInstance before the render
         * VkInstance) never unload gsl_proxy while libgsluser_qcom.dll retains
         * pointers to hooked_GetProcAddress / hooked_D3DKMTQueryAdapterInfo.
         */
        GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
            (LPCWSTR)(uintptr_t)&ensure_real_gsl_loaded,
            &pinned
        );
        g_real_gsl = mod;
        install_gsl_qai_hook(mod);
        g_real_lib_open = (pfn_gsl_library_open_t)GetProcAddress(mod, "gsl_library_open");
        g_real_getinfo = (pfn_gsl_device_getinfo_t)GetProcAddress(mod, "gsl_device_getinfo");
        g_real_getinfo_ext = (pfn_gsl_device_getinfo_ext_t)GetProcAddress(mod, "gsl_device_getinfo_ext");
    }
    __atomic_store_n(&g_init_state, 2, __ATOMIC_RELEASE);
}

int gsl_library_open(uint32_t flags) {
    ensure_real_gsl_loaded();
    if (!g_real_lib_open) return -1;
    if (!g_hook_ok && !g_passthrough) return -1;
    return g_real_lib_open(flags);
}

int gsl_device_getinfo(uint32_t devhandle, gsl_devinfo_wire_t *devinfo) {
    ensure_real_gsl_loaded();
    if (!g_real_getinfo) return -1;
    int rc = g_real_getinfo(devhandle, devinfo);
    if (rc == 0 && devinfo && !g_passthrough) {
        devinfo->chip_id = GSL_CHIPID_ADRENO_830_R1;
        devinfo->gmem_sizebytes = GSL_GMEM_SIZE_ADRENO_830;
    }
    return rc;
}

int gsl_device_getinfo_ext(uint32_t devhandle, gsl_devinfo_ext_wire_t *devinfo_ext) {
    ensure_real_gsl_loaded();
    if (!g_real_getinfo_ext) return -1;
    int rc = g_real_getinfo_ext(devhandle, devinfo_ext);
    if (rc == 0 && devinfo_ext && !g_passthrough) {
        devinfo_ext->chip_id = GSL_CHIPID_ADRENO_830_R1;
        devinfo_ext->gmem_sizebytes = GSL_GMEM_SIZE_ADRENO_830;
        devinfo_ext->highest_bank_bit = GSL_HIGHEST_BANK_BIT_ADRENO_830;
        if (devinfo_ext->pfp_ucode_ver < GSL_MIN_A8X_SQE_UCODE_VER) {
            devinfo_ext->pfp_ucode_ver = GSL_ADRENO_830_SQE_UCODE_VER;
        }
        devinfo_ext->field_mask |= (1ULL << 2) | (1ULL << 3);
    }
    return rc;
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self_module = (HMODULE)hinst;
        DisableThreadLibraryCalls(hinst);
    }
    return TRUE;
}
