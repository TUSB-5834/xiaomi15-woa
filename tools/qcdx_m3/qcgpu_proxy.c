/*
 * Open-source QCC compiler core forwarding proxy for Xiaomi 15 (Adreno 830 R1 / SM8750).
 *
 * Background:
 *   Official Qualcomm qcdx8480 (32.0.181.0) qcdx11arm64xum.dll (82 sites) and
 *   qcdx12arm64xum.dll (28 sites) retain full native Adreno 830 (0x70D500 / a8xx_gen1 /
 *   UBWC 5.0) hardware rendering pipelines, and qcgpuarm64xcompilercore.DLL (LLVM 17 /
 *   E17.52.13.01) retains full 0x44050001 (Adreno 830 R1) codegen in its 146-entry
 *   QCCIsChipIDSupported table. However, qcdx11arm64xum.dll (0x18017f928..0x18017f958)
 *   and qcdx12arm64xum.dll (0x180118938..0x180118968) omit case 0x70D500 from their
 *   chipId -> QCC_ASICID switch, leaving asicId == 0 in QCC option tag 0x403 when
 *   calling LoadQCC -> compile().
 *
 *   This clean-room forwarding proxy wraps the untouched official
 *   qcgpuarm64xcompilercore_qcom.DLL (paired with an ARM64X export forwarder
 *   qcgpuarm64xcompilercore.DLL routing ARM64 -> qcgpu_proxy_arm64.dll and
 *   x64/ARM64EC -> qcgpu_proxy_x64.dll). Whenever DX11/DX12 passes QCC option tag
 *   0x403 with value 0, this proxy substitutes 0x44050001 (Adreno 830 R1) in a
 *   thread-safe stack copy of the option list without modifying any closed-source binary.
 */

#include <stddef.h>
#include <stdint.h>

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
#define LOAD_WITH_ALTERED_SEARCH_PATH 0x00000008u
#define GET_MODULE_HANDLE_EX_FLAG_PIN 0x00000001u
#define GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS 0x00000004u

__declspec(dllimport) BOOL WINAPI DisableThreadLibraryCalls(HMODULE hLibModule);
__declspec(dllimport) HMODULE WINAPI GetModuleHandleW(LPCWSTR lpModuleName);
__declspec(dllimport) BOOL WINAPI GetModuleHandleExW(DWORD dwFlags, LPCWSTR lpModuleName, HMODULE *phModule);
__declspec(dllimport) DWORD WINAPI GetModuleFileNameW(HMODULE hModule, WCHAR *lpFilename, DWORD nSize);
__declspec(dllimport) HMODULE WINAPI LoadLibraryExW(LPCWSTR lpLibFileName, void *hFile, DWORD dwFlags);
__declspec(dllimport) HMODULE WINAPI LoadLibraryW(LPCWSTR lpLibFileName);
__declspec(dllimport) FARPROC WINAPI GetProcAddress(HMODULE hModule, LPCSTR lpProcName);
__declspec(dllimport) void WINAPI Sleep(DWORD dwMilliseconds);

#define QCC_OPT_NESTED_LIST          0x00000000u
#define QCC_OPT_ASIC_CHIP_ID         0x00000403u
#define QCC_CHIPID_ADRENO_830_R1     0x44050001u
#define QCC_MAX_DEPTH                6u
#define QCC_MAX_COPY_OPTS            96u

typedef struct qcc_option {
    uint32_t opt_type;
    uint32_t pad;
    uint64_t val;
} qcc_option_t;

typedef struct qcc_option_list {
    const qcc_option_t *opts;
    uint32_t num_opts;
    uint32_t pad;
} qcc_option_list_t;

typedef uint32_t (*pfn_qcc_create_ctx_t)(const qcc_option_list_t *opts, void **out_ctx);
typedef uint32_t (*pfn_qcc_compile_t)(void *ctx, const qcc_option_list_t *opts);
typedef uint32_t (*pfn_load_qcc_t)(void *req);

typedef struct qcc_load_request {
    uint32_t size;
    uint32_t flags;
    uint32_t version;
    uint32_t pad;
    pfn_qcc_create_ctx_t create_ctx;
    void *destroy_ctx;
    pfn_qcc_compile_t compile;
    void *query_info;
} qcc_load_request_t;

static HMODULE g_self_module = NULL;
static volatile LONG g_init_state = 0; /* 0 = uninit, 1 = initing, 2 = ready */
static HMODULE g_real_qcc = NULL;
static pfn_load_qcc_t g_real_load_qcc = NULL;
static pfn_qcc_create_ctx_t g_real_create_ctx = NULL;
static pfn_qcc_compile_t g_real_compile = NULL;

static LONG atomic_cmpxchg(volatile LONG *dst, LONG exchange, LONG comparand) {
    LONG expected = comparand;
    __atomic_compare_exchange_n(dst, &expected, exchange, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    return expected;
}

static void ensure_real_qcc_loaded(void) {
    LONG state = atomic_cmpxchg(&g_init_state, 1, 0);
    if (state == 2) return;
    if (state == 1) {
        while (atomic_cmpxchg(&g_init_state, 2, 2) != 2) {
            Sleep(0);
        }
        return;
    }

    WCHAR path[MAX_PATH];
    HMODULE mod = GetModuleHandleW(L"qcgpuarm64xcompilercore_qcom.DLL");
    if (!mod && g_self_module) {
        DWORD n = GetModuleFileNameW(g_self_module, path, MAX_PATH);
        if (n > 0 && n < MAX_PATH - 40) {
            DWORD slash = n;
            while (slash > 0 && path[slash - 1] != L'\\' && path[slash - 1] != L'/') {
                slash--;
            }
            static const WCHAR suffix[] = L"qcgpuarm64xcompilercore_qcom.DLL";
            if (slash + (sizeof(suffix) / sizeof(suffix[0])) < MAX_PATH) {
                for (size_t i = 0; i < (sizeof(suffix) / sizeof(suffix[0])); i++) {
                    path[slash + i] = suffix[i];
                }
                mod = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
            }
        }
    }
    if (!mod) {
        mod = LoadLibraryW(L"qcgpuarm64xcompilercore_qcom.DLL");
    }
    if (mod) {
        HMODULE pinned = NULL;
        GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_PIN | GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS,
            (LPCWSTR)(uintptr_t)&ensure_real_qcc_loaded,
            &pinned
        );
        g_real_qcc = mod;
        g_real_load_qcc = (pfn_load_qcc_t)(uintptr_t)GetProcAddress(mod, "LoadQCC");
    }
    __atomic_store_n(&g_init_state, 2, __ATOMIC_RELEASE);
}

static int optlist_needs_patch(const qcc_option_list_t *list, uint32_t depth) {
    if (!list || !list->opts || list->num_opts == 0 || depth >= QCC_MAX_DEPTH) {
        return 0;
    }
    uint32_t n = list->num_opts;
    if (n > 1024u) return 0;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t t = list->opts[i].opt_type;
        if (t == QCC_OPT_ASIC_CHIP_ID) {
            if ((uint32_t)list->opts[i].val == 0u) {
                return 1;
            }
        } else if (t == QCC_OPT_NESTED_LIST) {
            const qcc_option_list_t *sub = (const qcc_option_list_t *)(uintptr_t)list->opts[i].val;
            if (optlist_needs_patch(sub, depth + 1u)) {
                return 1;
            }
        }
    }
    return 0;
}

typedef struct opt_arena {
    qcc_option_list_t lists[QCC_MAX_DEPTH + 1u];
    qcc_option_t opts[QCC_MAX_COPY_OPTS];
    uint32_t used_lists;
    uint32_t used_opts;
} opt_arena_t;

static const qcc_option_list_t *optlist_clone_and_patch(
    const qcc_option_list_t *list,
    opt_arena_t *arena,
    uint32_t depth
) {
    if (!list || !list->opts || list->num_opts == 0 || depth >= QCC_MAX_DEPTH) {
        return list;
    }
    if (!optlist_needs_patch(list, depth)) {
        return list;
    }
    uint32_t n = list->num_opts;
    if (arena->used_lists >= QCC_MAX_DEPTH + 1u || arena->used_opts + n > QCC_MAX_COPY_OPTS) {
        return list;
    }
    qcc_option_list_t *dst_list = &arena->lists[arena->used_lists++];
    qcc_option_t *dst_opts = &arena->opts[arena->used_opts];
    arena->used_opts += n;

    for (uint32_t i = 0; i < n; i++) {
        dst_opts[i] = list->opts[i];
        if (dst_opts[i].opt_type == QCC_OPT_ASIC_CHIP_ID && (uint32_t)dst_opts[i].val == 0u) {
            dst_opts[i].val = (uint64_t)QCC_CHIPID_ADRENO_830_R1;
        } else if (dst_opts[i].opt_type == QCC_OPT_NESTED_LIST) {
            const qcc_option_list_t *sub = (const qcc_option_list_t *)(uintptr_t)dst_opts[i].val;
            const qcc_option_list_t *patched_sub = optlist_clone_and_patch(sub, arena, depth + 1u);
            dst_opts[i].val = (uint64_t)(uintptr_t)patched_sub;
        }
    }
    dst_list->opts = dst_opts;
    dst_list->num_opts = n;
    dst_list->pad = list->pad;
    return dst_list;
}

static uint32_t hooked_qcc_create_ctx(const qcc_option_list_t *opts, void **out_ctx) {
    pfn_qcc_create_ctx_t fn = g_real_create_ctx;
    if (!fn) return 0x81u;
    if (!optlist_needs_patch(opts, 0)) {
        return fn(opts, out_ctx);
    }
    opt_arena_t arena;
    arena.used_lists = 0;
    arena.used_opts = 0;
    const qcc_option_list_t *patched = optlist_clone_and_patch(opts, &arena, 0);
    return fn(patched, out_ctx);
}

static uint32_t hooked_qcc_compile(void *ctx, const qcc_option_list_t *opts) {
    pfn_qcc_compile_t fn = g_real_compile;
    if (!fn) return 0x81u;
    if (!optlist_needs_patch(opts, 0)) {
        return fn(ctx, opts);
    }
    opt_arena_t arena;
    arena.used_lists = 0;
    arena.used_opts = 0;
    const qcc_option_list_t *patched = optlist_clone_and_patch(opts, &arena, 0);
    return fn(ctx, patched);
}

uint32_t LoadQCC(qcc_load_request_t *req) {
    ensure_real_qcc_loaded();
    if (!g_real_load_qcc || !req) return 0x81u;
    uint32_t rc = g_real_load_qcc(req);
    if (rc == 0u && req->size >= sizeof(qcc_load_request_t)) {
        if (req->create_ctx) {
            g_real_create_ctx = req->create_ctx;
            req->create_ctx = &hooked_qcc_create_ctx;
        }
        if (req->compile) {
            g_real_compile = req->compile;
            req->compile = &hooked_qcc_compile;
        }
    }
    return rc;
}

typedef uintptr_t (*pfn_qcc_generic6_t)(uintptr_t, uintptr_t, uintptr_t, uintptr_t, uintptr_t, uintptr_t);

uintptr_t LoadLLC(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_qcc_loaded();
    if (!g_real_qcc) return 0x81u;
    pfn_qcc_generic6_t fn = (pfn_qcc_generic6_t)(void *)GetProcAddress(g_real_qcc, "LoadLLC");
    return fn ? fn(a, b, c, d, e, f) : 0x81u;
}

uintptr_t QCCGetLLVMVersion(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_qcc_loaded();
    if (!g_real_qcc) return 0u;
    pfn_qcc_generic6_t fn = (pfn_qcc_generic6_t)(void *)GetProcAddress(g_real_qcc, "QCCGetLLVMVersion");
    return fn ? fn(a, b, c, d, e, f) : 0u;
}

uintptr_t QCCIsChipIDSupported(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_qcc_loaded();
    if (!g_real_qcc) return 0u;
    pfn_qcc_generic6_t fn = (pfn_qcc_generic6_t)(void *)GetProcAddress(g_real_qcc, "QCCIsChipIDSupported");
    return fn ? fn(a, b, c, d, e, f) : 0u;
}

uintptr_t compile(uintptr_t a, uintptr_t b, uintptr_t c, uintptr_t d, uintptr_t e, uintptr_t f) {
    ensure_real_qcc_loaded();
    if (!g_real_qcc) return 0x81u;
    pfn_qcc_generic6_t fn = (pfn_qcc_generic6_t)(void *)GetProcAddress(g_real_qcc, "compile");
    return fn ? fn(a, b, c, d, e, f) : 0x81u;
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self_module = (HMODULE)hinst;
        DisableThreadLibraryCalls(hinst);
    }
    return TRUE;
}
