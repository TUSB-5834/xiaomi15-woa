/*
 * qcdxsd_proxy.c — Open-source single-file true ARM64X GPU Statistics & GGPM
 * proxy for Qualcomm 32.0.181.0 qcdxsdarm64x.dll on Xiaomi 15 (SM8750 / Adreno 830).
 *
 * Problem solved (without modifying any closed-source Qualcomm binary):
 *   Official 32.0.181.0 qcdxsdarm64x.dll omits Adreno 830 (0x70D500) from:
 *     1. sub_18000C3B8 / sub_18001083C (QcExecUmdOp sub_op==1 adapter gate),
 *     2. sub_1800E40A0 (ChipID -> GGPM device enum table used by metricsapi_init
 *        and power-state queries via gdi32!D3DKMTQueryAdapterInfo).
 *   Both paths accept 0x70D600 (Adreno 840 / A8x).
 *
 * How this proxy works (zero closed-source binary patching):
 *   1. Official untouched qcdxsdarm64x.dll is preserved as sibling
 *      qcdxsdarm64x_qcom.dll.
 *   2. Re-exports all 13 functions (InitializeQcSd, QcExecUmdOp, and all 11
 *      metricsapi_* exports) with zero external PE forwarders.
 *   3. Intercepts QcExecUmdOp(op == 9, sub_op == 1) in a writable stack buffer
 *      covering the 224-byte D3DKMT* thunk table and 64-byte adapter info block:
 *      - Wraps D3DKMTQueryAdapterInfo in the 224-byte thunk table (if present)
 *        to map UMDRIVERPRIVATE chipId 0x70D500 / 0x70D501 -> 0x70D600.
 *      - Inspects the 64-byte adapter info block (+0xE0..+0x120) and maps
 *        0x70D500 / 0x70D501 -> 0x70D600 before forwarding.
 *   4. Wraps InitializeQcSd(version == 1, sub_op == 1) tbl[0] cleanly.
 *   5. Hooks qcdxsdarm64x_qcom.dll's KERNEL32!GetProcAddress IAT/AuxIAT slot
 *      (for both ARM64 and ARM64EC views) so lazy D3DKMTQueryAdapterInfo calls
 *      in metricsapi_init / q3dtools_adreno / power escapes also receive 0x70D600.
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
typedef int32_t HRESULT;
typedef int BOOL;
typedef intptr_t (*FARPROC)(void);

#define WINAPI __stdcall
#define TRUE 1
#define FALSE 0
#define DLL_PROCESS_ATTACH 1
#define MAX_PATH 260
#define PAGE_READWRITE                         0x04u
#define LOAD_WITH_ALTERED_SEARCH_PATH          0x00000008u
#define GET_MODULE_HANDLE_EX_FLAG_PIN          0x00000001u
#define GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS 0x00000004u
#define E_FAIL ((HRESULT)0x80004005u)

#define QCT_CHIP_ID_ADRENO_830     0x0070D500u
#define QCT_CHIP_ID_ADRENO_830_ALT 0x0070D501u
#define QCT_CHIP_ID_ADRENO_8440    0x0070D600u

#define QCSD_THUNK_BYTES           0xE0u /* 224 bytes (28 pointers) */
#define QCSD_ADAPTER_BYTES         0x40u /* 64 bytes */
#define QCSD_SUBOP1_TOTAL_BYTES    (QCSD_THUNK_BYTES + QCSD_ADAPTER_BYTES)

__declspec(dllimport) BOOL WINAPI DisableThreadLibraryCalls(HMODULE hLibModule);
__declspec(dllimport) HMODULE WINAPI GetModuleHandleW(LPCWSTR lpModuleName);
__declspec(dllimport) BOOL WINAPI GetModuleHandleExW(DWORD dwFlags, LPCWSTR lpModuleName, HMODULE *phModule);
__declspec(dllimport) DWORD WINAPI GetModuleFileNameW(HMODULE hModule, WCHAR *lpFilename, DWORD nSize);
__declspec(dllimport) HMODULE WINAPI LoadLibraryExW(LPCWSTR lpLibFileName, HANDLE hFile, DWORD dwFlags);
__declspec(dllimport) HMODULE WINAPI LoadLibraryW(LPCWSTR lpLibFileName);
__declspec(dllimport) FARPROC WINAPI GetProcAddress(HMODULE hModule, LPCSTR lpProcName);
__declspec(dllimport) BOOL WINAPI VirtualProtect(LPVOID lpAddress, size_t dwSize, DWORD flNewProtect, DWORD *lpflOldProtect);
__declspec(dllimport) void WINAPI Sleep(DWORD dwMilliseconds);

typedef struct d3dkmt_queryadapterinfo_wire {
    uint32_t hAdapter;
    uint32_t Type;
    void    *pPrivateDriverData;
    uint32_t PrivateDriverDataSize;
} d3dkmt_queryadapterinfo_wire_t;

typedef struct qc_exec_umd_op_wire {
    const void *pData;
    uint32_t    op;
    uint32_t    pad0;
    uint32_t    sub_op;
    uint32_t    pad1;
} qc_exec_umd_op_wire_t;

typedef struct qc_sd_init_wire {
    uint32_t version;
    uint32_t flags;
    uint32_t sub_op;
    uint32_t pad0;
    void    *out_ptr;
} qc_sd_init_wire_t;

typedef struct qcom_sd_layout {
    uint32_t size_of_image;
    uint32_t iat_rva;
    uint32_t auxiat_rva;
    uint32_t auxcopy_rva;
} qcom_sd_layout_t;

/* Verified offline via PE import dir + CHPE metadata on 32.0.187.1 & 32.0.181.0 qcdxsdarm64x.dll */
static const qcom_sd_layout_t k_sd_layouts[] = {
    { 0x005F5000u, 0x003D1260u, 0x004FB260u, 0x004FA730u }, /* 32.0.187.1 (v2026.12.1) */
    { 0x005F1000u, 0x003CE260u, 0x004F7260u, 0x004F62C0u }, /* 32.0.181.0 (v2026.10.1) */
};

typedef int32_t (WINAPI *PFN_D3DKMTQueryAdapterInfo)(const d3dkmt_queryadapterinfo_wire_t *pData);
typedef HRESULT (*PFN_InitializeQcSd)(qc_sd_init_wire_t *pReq);
typedef HRESULT (*PFN_QcExecUmdOp)(qc_exec_umd_op_wire_t *pOp);
typedef HRESULT (*PFN_SdTbl0)(void *pArg);
typedef uintptr_t (*PFN_Metrics6)(uintptr_t, uintptr_t, uintptr_t, uintptr_t, uintptr_t, uintptr_t);
typedef double (*PFN_MetricsGetVal)(uintptr_t, uintptr_t, uintptr_t, uintptr_t, uintptr_t, uintptr_t, double);

static HMODULE g_self_module = NULL;
static volatile LONG g_init_state = 0; /* 0 = uninit, 1 = initing, 2 = ready */
static HMODULE g_real_mod = NULL;

static PFN_InitializeQcSd g_real_init_qcsd = NULL;
static PFN_QcExecUmdOp    g_real_qc_exec_umd_op = NULL;
static PFN_SdTbl0         g_real_sd_tbl0 = NULL;
static volatile PFN_D3DKMTQueryAdapterInfo g_real_d3dkmt_qai = NULL;

static PFN_Metrics6      g_real_m_get_countable_name_to_id = NULL;
static PFN_Metrics6      g_real_m_get_countables_for_metric = NULL;
static PFN_Metrics6      g_real_m_get_countables_for_metric_by_key = NULL;
static PFN_Metrics6      g_real_m_get_gl_mapped_block_id = NULL;
static PFN_Metrics6      g_real_m_get_kgsl_mapped_block_id = NULL;
static PFN_Metrics6      g_real_m_get_metric_id_by_key = NULL;
static PFN_MetricsGetVal g_real_m_get_metric_value = NULL;
static PFN_MetricsGetVal g_real_m_get_metric_value_by_key = NULL;
static PFN_Metrics6      g_real_m_set_lopc_state = NULL;
static PFN_Metrics6      g_real_m_destroy = NULL;
static PFN_Metrics6      g_real_m_init = NULL;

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

static int str_eq(const char *a, const char *b) {
    if (!a || !b) return 0;
    while (*a && *b) {
        if (*a != *b) return 0;
        a++;
        b++;
    }
    return *a == *b;
}

static int32_t WINAPI hooked_D3DKMTQueryAdapterInfo(const d3dkmt_queryadapterinfo_wire_t *pData) {
    PFN_D3DKMTQueryAdapterInfo fn = __atomic_load_n(&g_real_d3dkmt_qai, __ATOMIC_ACQUIRE);
    if (!fn) {
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            fn = (PFN_D3DKMTQueryAdapterInfo)(void *)GetProcAddress(gdi, "D3DKMTQueryAdapterInfo");
            if (fn) {
                (void)atomic_cmpxchg_ptr((void * volatile *)&g_real_d3dkmt_qai, (void *)fn, NULL);
            }
        }
    }
    if (!fn) return -1;

    int32_t st = fn(pData);
    if (st == 0 && pData != NULL &&
        pData->Type == 0u &&
        pData->PrivateDriverDataSize >= 0x18u &&
        pData->pPrivateDriverData != NULL) {
        uint8_t *priv = (uint8_t *)pData->pPrivateDriverData;
        uint32_t chip_id = *(const uint32_t *)(priv + 0x10u);
        if (chip_id == QCT_CHIP_ID_ADRENO_830 || chip_id == QCT_CHIP_ID_ADRENO_830_ALT) {
            *(uint32_t *)(priv + 0x10u) = QCT_CHIP_ID_ADRENO_8440;
        }
    }
    return st;
}

static FARPROC WINAPI hooked_GetProcAddress(HMODULE hModule, LPCSTR lpProcName) {
    FARPROC real_proc = GetProcAddress(hModule, lpProcName);
    if (real_proc && ((uintptr_t)lpProcName > 0xFFFFu)) {
        if (str_eq(lpProcName, "D3DKMTQueryAdapterInfo")) {
            (void)atomic_cmpxchg_ptr((void * volatile *)&g_real_d3dkmt_qai, (void *)real_proc, NULL);
            return (FARPROC)(void *)&hooked_D3DKMTQueryAdapterInfo;
        }
    }
    return real_proc;
}

static void install_sd_iat_hook(HMODULE mod) {
    uint8_t *base = (uint8_t *)mod;
    if (*(const uint16_t *)base != 0x5A4Du) return;
    uint32_t pe_off = *(const uint32_t *)(base + 0x3Cu);
    if (pe_off > 0x400u || *(const uint32_t *)(base + pe_off) != 0x00004550u) return;
    uint32_t size_of_image = *(const uint32_t *)(base + pe_off + 0x50u);

    const qcom_sd_layout_t *lay = NULL;
    for (size_t i = 0; i < sizeof(k_sd_layouts) / sizeof(k_sd_layouts[0]); i++) {
        if (k_sd_layouts[i].size_of_image == size_of_image) {
            lay = &k_sd_layouts[i];
            break;
        }
    }
    if (!lay) return;

    void **iat_slot = (void **)(base + lay->iat_rva);
#if defined(__aarch64__) || defined(_M_ARM64)
    if (*iat_slot != (void *)&GetProcAddress) return;
#endif
    DWORD old_prot = 0;
    if (VirtualProtect(iat_slot, sizeof(void *), PAGE_READWRITE, &old_prot)) {
        *iat_slot = (void *)&hooked_GetProcAddress;
        VirtualProtect(iat_slot, sizeof(void *), old_prot, &old_prot);
    }

#if defined(__x86_64__) || defined(_M_X64)
    void *exit_thunk = *(void * const *)(base + lay->auxcopy_rva);
    void **aux_slot = (void **)(base + lay->auxiat_rva);
    if (exit_thunk && VirtualProtect(aux_slot, sizeof(void *), PAGE_READWRITE, &old_prot)) {
        *aux_slot = exit_thunk;
        VirtualProtect(aux_slot, sizeof(void *), old_prot, &old_prot);
    }
#endif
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
    HMODULE mod = GetModuleHandleW(L"qcdxsdarm64x_qcom.dll");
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
            static const WCHAR kRealName[] = L"qcdxsdarm64x_qcom.dll";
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
        mod = LoadLibraryW(L"qcdxsdarm64x_qcom.dll");
    }
    if (mod) {
        HMODULE pinned = NULL;
        GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
            (LPCWSTR)(const void *)&ensure_real_loaded,
            &pinned
        );
        g_real_mod = mod;
        install_sd_iat_hook(mod);

        g_real_init_qcsd                         = (PFN_InitializeQcSd)(void *)GetProcAddress(mod, "InitializeQcSd");
        g_real_qc_exec_umd_op                    = (PFN_QcExecUmdOp)(void *)GetProcAddress(mod, "QcExecUmdOp");
        g_real_m_get_countable_name_to_id        = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_GetCountableNameToId");
        g_real_m_get_countables_for_metric       = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_GetCountablesForMetric");
        g_real_m_get_countables_for_metric_by_key= (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_GetCountablesForMetricByKey");
        g_real_m_get_gl_mapped_block_id          = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_GetGLMappedBlockId");
        g_real_m_get_kgsl_mapped_block_id        = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_GetKGSLMappedBlockId");
        g_real_m_get_metric_id_by_key            = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_GetMetricIDByKey");
        g_real_m_get_metric_value                = (PFN_MetricsGetVal)(void *)GetProcAddress(mod, "metricsapi_GetMetricValue");
        g_real_m_get_metric_value_by_key         = (PFN_MetricsGetVal)(void *)GetProcAddress(mod, "metricsapi_GetMetricValueByKey");
        g_real_m_set_lopc_state                  = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_SetLopcState");
        g_real_m_destroy                         = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_destroy");
        g_real_m_init                            = (PFN_Metrics6)(void *)GetProcAddress(mod, "metricsapi_init");
    }
    __atomic_store_n(&g_init_state, 2, __ATOMIC_RELEASE);
}

static HRESULT hook_sd_tbl0(void *pArg) {
    ensure_real_loaded();
    PFN_SdTbl0 fn = __atomic_load_n(&g_real_sd_tbl0, __ATOMIC_ACQUIRE);
    if (!fn) return E_FAIL;
    return fn(pArg);
}

__declspec(dllexport)
HRESULT InitializeQcSd(qc_sd_init_wire_t *pReq) {
    ensure_real_loaded();
    if (!g_real_init_qcsd) return E_FAIL;
    HRESULT hr = g_real_init_qcsd(pReq);
    if (hr >= 0 && pReq != NULL && pReq->version == 1u && pReq->sub_op == 1u && pReq->out_ptr != NULL) {
        void **tbl = (void **)pReq->out_ptr;
        void *real_tbl0 = tbl[0];
        if (real_tbl0 != NULL && real_tbl0 != (void *)&hook_sd_tbl0) {
            (void)atomic_cmpxchg_ptr((void * volatile *)&g_real_sd_tbl0, real_tbl0, NULL);
            tbl[0] = (void *)&hook_sd_tbl0;
        }
    }
    return hr;
}

__declspec(dllexport)
HRESULT QcExecUmdOp(qc_exec_umd_op_wire_t *pOp) {
    ensure_real_loaded();
    if (!g_real_qc_exec_umd_op) return E_FAIL;

    if (pOp != NULL && pOp->op == 9u && pOp->sub_op == 1u && pOp->pData != NULL) {
        const uint8_t *src = (const uint8_t *)pOp->pData;
        uint8_t buf[QCSD_SUBOP1_TOTAL_BYTES];
        for (size_t i = 0; i < QCSD_SUBOP1_TOTAL_BYTES; i++) {
            buf[i] = src[i];
        }

        /* Wrap D3DKMTQueryAdapterInfo in the 224-byte D3DKMT* thunk table if present. */
        void *gdi_qai = NULL;
        HMODULE gdi = GetModuleHandleW(L"gdi32.dll");
        if (!gdi) gdi = LoadLibraryW(L"gdi32.dll");
        if (gdi) {
            gdi_qai = (void *)GetProcAddress(gdi, "D3DKMTQueryAdapterInfo");
        }
        if (gdi_qai != NULL) {
            void **thunks = (void **)buf;
            size_t nslots = QCSD_THUNK_BYTES / sizeof(void *);
            for (size_t i = 0; i < nslots; i++) {
                if (thunks[i] == gdi_qai) {
                    (void)atomic_cmpxchg_ptr((void * volatile *)&g_real_d3dkmt_qai, gdi_qai, NULL);
                    thunks[i] = (void *)&hooked_D3DKMTQueryAdapterInfo;
                }
            }
        }

        /* Inspect & spoof the 64-byte adapter info block (+0xE0..+0x120; chipId is at +0x04). */
        uint32_t *adapter_dwords = (uint32_t *)(buf + QCSD_THUNK_BYTES);
        size_t ndwords = QCSD_ADAPTER_BYTES / sizeof(uint32_t);
        for (size_t i = 0; i < ndwords; i++) {
            if (adapter_dwords[i] == QCT_CHIP_ID_ADRENO_830 ||
                adapter_dwords[i] == QCT_CHIP_ID_ADRENO_830_ALT) {
                adapter_dwords[i] = QCT_CHIP_ID_ADRENO_8440;
            }
        }

        qc_exec_umd_op_wire_t local_op;
        local_op.pData  = buf;
        local_op.op     = pOp->op;
        local_op.pad0   = pOp->pad0;
        local_op.sub_op = pOp->sub_op;
        local_op.pad1   = pOp->pad1;
        return g_real_qc_exec_umd_op(&local_op);
    }

    return g_real_qc_exec_umd_op(pOp);
}

__declspec(dllexport)
uintptr_t metricsapi_GetCountableNameToId(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_get_countable_name_to_id ? g_real_m_get_countable_name_to_id(a, b, c, d, e, f) : (uintptr_t)-1;
}

__declspec(dllexport)
uintptr_t metricsapi_GetCountablesForMetric(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_get_countables_for_metric ? g_real_m_get_countables_for_metric(a, b, c, d, e, f) : (uintptr_t)-1;
}

__declspec(dllexport)
uintptr_t metricsapi_GetCountablesForMetricByKey(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_get_countables_for_metric_by_key ? g_real_m_get_countables_for_metric_by_key(a, b, c, d, e, f) : (uintptr_t)-1;
}

__declspec(dllexport)
uintptr_t metricsapi_GetGLMappedBlockId(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_get_gl_mapped_block_id ? g_real_m_get_gl_mapped_block_id(a, b, c, d, e, f) : (uintptr_t)-1;
}

__declspec(dllexport)
uintptr_t metricsapi_GetKGSLMappedBlockId(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_get_kgsl_mapped_block_id ? g_real_m_get_kgsl_mapped_block_id(a, b, c, d, e, f) : (uintptr_t)-1;
}

__declspec(dllexport)
uintptr_t metricsapi_GetMetricIDByKey(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_get_metric_id_by_key ? g_real_m_get_metric_id_by_key(a, b, c, d, e, f) : (uintptr_t)-1;
}

__declspec(dllexport)
double metricsapi_GetMetricValue(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f, double g) {
    ensure_real_loaded();
    return g_real_m_get_metric_value ? g_real_m_get_metric_value(a, b, c, d, e, f, g) : -1.0;
}

__declspec(dllexport)
double metricsapi_GetMetricValueByKey(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f, double g) {
    ensure_real_loaded();
    return g_real_m_get_metric_value_by_key ? g_real_m_get_metric_value_by_key(a, b, c, d, e, f, g) : -1.0;
}

__declspec(dllexport)
uintptr_t metricsapi_SetLopcState(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_set_lopc_state ? g_real_m_set_lopc_state(a, b, c, d, e, f) : 0u;
}

__declspec(dllexport)
uintptr_t metricsapi_destroy(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_destroy ? g_real_m_destroy(a, b, c, d, e, f) : 0u;
}

__declspec(dllexport)
uintptr_t metricsapi_init(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_loaded();
    return g_real_m_init ? g_real_m_init(a, b, c, d, e, f) : (uintptr_t)-1;
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self_module = (HMODULE)hinst;
        DisableThreadLibraryCalls(hinst);
    }
    return TRUE;
}
