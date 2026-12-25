/*
 * qcdxdml_proxy.c — Open-source single-file true ARM64X DirectML UMD proxy
 * for Qualcomm 32.0.181.0 qcdxdmlarm64x.dll on Xiaomi 15 (SM8750 / Adreno 830).
 *
 * Problem solved (without modifying any closed-source Qualcomm binary):
 *   Qualcomm 32.0.181.0 qcdxdmlarm64x.dll retains Adreno 830 QCC ASIC table
 *   mappings, but switched its adapter validation gates in CreateDmlUmdAdapter
 *   (0x180013778 / 0x180014f50 ARM64; 0x180055e50 / 0x180057ab8 ARM64EC) from
 *   ((chipId - 0x70D500) & ~0x200) == 0 to ((chipId - 0x70D600) & ~0x100) == 0,
 *   accepting 0x70D600 / 0x70D700 and rejecting Adreno 830 (0x70D500) with 2.
 *
 * How this proxy works (zero closed-source binary patching):
 *   1. Official untouched qcdxdmlarm64x.dll is preserved as sibling
 *      qcdxdmlarm64x_qcom.dll.
 *   2. Exports QcDxDmlExecUmdOp, forwarding to qcdxdmlarm64x_qcom.dll.
 *   3. When pOp->op == 1 succeeds, saves tbl[1] (CreateDmlUmdAdapter) per view
 *      and replaces tbl[1] with hook_dml_create.
 *   4. When hook_dml_create is called with pAdapterInfo[0] == 0x70D500 / 0x70D501,
 *      passes a writable 64-byte stack buffer initialized with buf[0] = 0x70D600
 *      to the real CreateDmlUmdAdapter without mutating caller memory.
 */

#include <stddef.h>
#include <stdint.h>

typedef void *HANDLE;
typedef void *HMODULE;
typedef void *HINSTANCE;
typedef void *LPVOID;
typedef const char *LPCSTR;
typedef const uint16_t *LPCWSTR;
typedef uint16_t WCHAR;
typedef uint32_t DWORD;
typedef int32_t LONG;
typedef int BOOL;
typedef intptr_t (*FARPROC)(void);

#define WINAPI __stdcall
#define TRUE 1
#define FALSE 0
#define DLL_PROCESS_ATTACH 1
#define MAX_PATH 260
#define LOAD_WITH_ALTERED_SEARCH_PATH          0x00000008u
#define GET_MODULE_HANDLE_EX_FLAG_PIN          0x00000001u
#define GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS 0x00000004u

#define QCT_CHIP_ID_ADRENO_830     0x0070D500u
#define QCT_CHIP_ID_ADRENO_830_ALT 0x0070D501u
#define QCT_CHIP_ID_ADRENO_8440    0x0070D600u

__declspec(dllimport) BOOL WINAPI DisableThreadLibraryCalls(HMODULE hLibModule);
__declspec(dllimport) HMODULE WINAPI GetModuleHandleW(LPCWSTR lpModuleName);
__declspec(dllimport) BOOL WINAPI GetModuleHandleExW(DWORD dwFlags, LPCWSTR lpModuleName, HMODULE *phModule);
__declspec(dllimport) DWORD WINAPI GetModuleFileNameW(HMODULE hModule, WCHAR *lpFilename, DWORD nSize);
__declspec(dllimport) HMODULE WINAPI LoadLibraryExW(LPCWSTR lpLibFileName, HANDLE hFile, DWORD dwFlags);
__declspec(dllimport) HMODULE WINAPI LoadLibraryW(LPCWSTR lpLibFileName);
__declspec(dllimport) FARPROC WINAPI GetProcAddress(HMODULE hModule, LPCSTR lpProcName);
__declspec(dllimport) void WINAPI Sleep(DWORD dwMilliseconds);

typedef struct dml_umd_op_wire {
    uint32_t op;
    uint32_t version;
    uint32_t flags;
    uint32_t pad;
    void    *out_ptr;
} dml_umd_op_wire_t;

typedef uint32_t (*PFN_QcDxDmlExecUmdOp)(dml_umd_op_wire_t *pOp);
typedef uint32_t (*PFN_CreateDmlUmdAdapter)(const uint32_t *pAdapterInfo, void **ppAdapterOut);

static HMODULE g_self_module = NULL;
static volatile LONG g_init_state = 0; /* 0 = uninit, 1 = initing, 2 = ready */
static HMODULE g_real_mod = NULL;
static PFN_QcDxDmlExecUmdOp g_real_exec = NULL;
static PFN_CreateDmlUmdAdapter g_real_dml_create = NULL;

static LONG atomic_cmpxchg_long(volatile LONG *dst, LONG exchange, LONG comparand) {
    LONG expected = comparand;
    __atomic_compare_exchange_n(dst, &expected, exchange, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    return expected;
}

static void *atomic_cmpxchg_ptr(void * volatile *dst, void *exchange, void *comparand) {
    void *expected = comparand;
    __atomic_compare_exchange_n(dst, &expected, exchange, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    return expected;
}

static void ensure_real_loaded(void) {
    LONG state = atomic_cmpxchg_long(&g_init_state, 1, 0);
    if (state == 2) return;
    if (state == 1) {
        while (__atomic_load_n(&g_init_state, __ATOMIC_ACQUIRE) != 2) {
            Sleep(0);
        }
        return;
    }

    WCHAR path[MAX_PATH];
    HMODULE mod = GetModuleHandleW(L"qcdxdmlarm64x_qcom.dll");
    HMODULE self = g_self_module;
    if (!self) {
        GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
            (LPCWSTR)(const void *)&ensure_real_loaded,
            &self
        );
    }
    if (!mod && self) {
        DWORD n = GetModuleFileNameW(self, path, MAX_PATH);
        if (n > 0 && n < MAX_PATH - 32) {
            DWORD slash = n;
            while (slash > 0 && path[slash - 1] != L'\\' && path[slash - 1] != L'/') {
                slash--;
            }
            static const WCHAR kRealName[] = L"qcdxdmlarm64x_qcom.dll";
            if (slash + (DWORD)(sizeof(kRealName) / sizeof(kRealName[0])) <= MAX_PATH) {
                for (DWORD i = 0; i < (DWORD)(sizeof(kRealName) / sizeof(kRealName[0])); i++) {
                    path[slash + i] = kRealName[i];
                }
                mod = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
                if (!mod) {
                    mod = LoadLibraryW(path);
                }
            }
        }
    }
    if (!mod) {
        mod = LoadLibraryW(L"qcdxdmlarm64x_qcom.dll");
    }
    if (mod) {
        HMODULE pinned = NULL;
        GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
            (LPCWSTR)(const void *)&ensure_real_loaded,
            &pinned
        );
        g_real_mod = mod;
        g_real_exec = (PFN_QcDxDmlExecUmdOp)(void *)GetProcAddress(mod, "QcDxDmlExecUmdOp");
    }
    __atomic_store_n(&g_init_state, 2, __ATOMIC_RELEASE);
}

static uint32_t hook_dml_create(const uint32_t *pAdapterInfo, void **ppAdapterOut) {
    PFN_CreateDmlUmdAdapter fn = __atomic_load_n(&g_real_dml_create, __ATOMIC_ACQUIRE);
    if (!fn) return 2u;

    if (pAdapterInfo != NULL) {
        uint32_t orig = pAdapterInfo[0];
        if (orig == QCT_CHIP_ID_ADRENO_830 || orig == QCT_CHIP_ID_ADRENO_830_ALT) {
            uint32_t buf[16];
            for (size_t i = 0; i < 16; i++) {
                buf[i] = 0u;
            }
            buf[0] = QCT_CHIP_ID_ADRENO_8440;
            return fn(buf, ppAdapterOut);
        }
    }
    return fn(pAdapterInfo, ppAdapterOut);
}

__declspec(dllexport)
uint32_t QcDxDmlExecUmdOp(dml_umd_op_wire_t *pOp) {
    ensure_real_loaded();
    if (!g_real_exec) return 2u;

    uint32_t rc = g_real_exec(pOp);
    if (rc == 0u && pOp != NULL && pOp->op == 1u && pOp->out_ptr != NULL) {
        void **tbl = (void **)pOp->out_ptr;
        void *real_create = tbl[1];
        if (real_create != NULL && real_create != (void *)&hook_dml_create) {
            (void)atomic_cmpxchg_ptr((void * volatile *)&g_real_dml_create, real_create, NULL);
            tbl[1] = (void *)&hook_dml_create;
        }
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
