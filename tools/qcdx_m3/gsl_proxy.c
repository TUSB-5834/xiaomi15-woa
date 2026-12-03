/*
 * Open-source libgsluser.dll forwarding proxy for Xiaomi 15 (SM8750 / Adreno 830).
 *
 * All 226 other exports are forwarded directly via PE export forwarders to the
 * untouched official Qualcomm binary renamed to libgsluser_qcom.dll.
 *
 * Why this proxy exists:
 *   - Official qcdx8480 qcvkarm64xum.dll and qcvkarm64xcompiler.dll retain full
 *     native Adreno 830 (0x44050001 / 0x70D500) support.
 *   - Official qcdx8480 libgsluser.dll omitted 0xD5000014 from conv_revid_to_chipid
 *     (0x1802B0838), so qcdxkm8750.sys hands libgsluser_qcom.dll a compatible A8x
 *     rev_id (e.g. 0xD600010A) during device open, and this proxy restores the true
 *     Adreno 830 identity (0x44050001, 12 MiB GMEM, highest_bank_bit=16) to
 *     qcvkarm64xum.dll and adreno_utils.dll without patching any signed Qualcomm DLL.
 *
 * Set QCDX_GSL_PASSTHROUGH=1 in the environment to bypass rewriting for A/B tests.
 */

#include <stddef.h>
#include <stdint.h>

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#define GSL_CHIPID_ADRENO_830_R1        0x44050001u
#define GSL_GMEM_SIZE_ADRENO_830        0x00C00000u /* 12 MiB */
#define GSL_HIGHEST_BANK_BIT_ADRENO_830 16u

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

/* Verified against libgsluser.dll 0x180019120 (136 bytes) */
typedef struct gsl_devinfo_ext_wire {
    uint32_t device_id;         /* +0x00 */
    uint32_t chip_id;           /* +0x04 */
    uint32_t platform;          /* +0x08 */
    uint32_t pad_0c;            /* +0x0C */
    uint64_t gmem_gpubaseaddr;  /* +0x10 */
    uint32_t gmem_sizebytes;    /* +0x18 */
    uint32_t pad_1c;            /* +0x1C */
    uint64_t field_mask;        /* +0x20: bit 3 = highest_bank_bit valid */
    uint8_t  reserved_28[0x1C]; /* +0x28..+0x43 */
    uint32_t highest_bank_bit;  /* +0x44 */
    uint8_t  reserved_48[0x40]; /* +0x48..+0x87 */
} gsl_devinfo_ext_wire_t;

_Static_assert(sizeof(gsl_devinfo_wire_t) == 0x20u, "gsl_devinfo_wire_t must be 32 bytes");
_Static_assert(offsetof(gsl_devinfo_wire_t, chip_id) == 0x04u, "devinfo.chip_id");
_Static_assert(offsetof(gsl_devinfo_wire_t, gmem_sizebytes) == 0x18u, "devinfo.gmem_sizebytes");
_Static_assert(sizeof(gsl_devinfo_ext_wire_t) == 0x88u, "gsl_devinfo_ext_wire_t must be 136 bytes");
_Static_assert(offsetof(gsl_devinfo_ext_wire_t, chip_id) == 0x04u, "devinfo_ext.chip_id");
_Static_assert(offsetof(gsl_devinfo_ext_wire_t, gmem_sizebytes) == 0x18u, "devinfo_ext.gmem_sizebytes");
_Static_assert(offsetof(gsl_devinfo_ext_wire_t, field_mask) == 0x20u, "devinfo_ext.field_mask");
_Static_assert(offsetof(gsl_devinfo_ext_wire_t, highest_bank_bit) == 0x44u, "devinfo_ext.highest_bank_bit");

typedef int (*pfn_gsl_device_getinfo_t)(uint32_t devhandle, gsl_devinfo_wire_t *devinfo);
typedef int (*pfn_gsl_device_getinfo_ext_t)(uint32_t devhandle, gsl_devinfo_ext_wire_t *devinfo_ext);

static HMODULE g_self_module = NULL;
static volatile LONG g_init_state = 0; /* 0=uninit, 1=initing, 2=ready */
static HMODULE g_real_gsl = NULL;
static pfn_gsl_device_getinfo_t g_real_getinfo = NULL;
static pfn_gsl_device_getinfo_ext_t g_real_getinfo_ext = NULL;
static int g_passthrough = 0;

static void ensure_real_gsl_loaded(void) {
    LONG state = InterlockedCompareExchange(&g_init_state, 1, 0);
    if (state == 2) return;
    if (state == 1) {
        while (InterlockedCompareExchange(&g_init_state, 2, 2) != 2) {
            Sleep(0);
        }
        return;
    }

    WCHAR env_buf[16];
    DWORD env_len = GetEnvironmentVariableW(L"QCDX_GSL_PASSTHROUGH", env_buf, 16);
    if (env_len > 0 && env_buf[0] == L'1') {
        g_passthrough = 1;
    }

    WCHAR path[MAX_PATH];
    HMODULE mod = NULL;
    if (g_self_module) {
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
        g_real_gsl = mod;
        g_real_getinfo = (pfn_gsl_device_getinfo_t)GetProcAddress(mod, "gsl_device_getinfo");
        g_real_getinfo_ext = (pfn_gsl_device_getinfo_ext_t)GetProcAddress(mod, "gsl_device_getinfo_ext");
    }
    InterlockedExchange(&g_init_state, 2);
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
        devinfo_ext->field_mask |= (1ULL << 3);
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
