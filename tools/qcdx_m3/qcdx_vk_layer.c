/*
 * Open-source Vulkan Implicit Layer for Xiaomi 15 (SM8750 / Adreno 830).
 *
 * Purpose:
 *   1. Guards unsupported void vkCmd* dynamic-state extension commands (such as
 *      vkCmdSetPolygonModeEXT from VK_EXT_extended_dynamic_state3) with a safe
 *      no-op stub when the underlying ICD returns NULL from vkGetDeviceProcAddr,
 *      preventing NULL dispatch-table jumps when applications erroneously fall
 *      back to vkGetInstanceProcAddr.
 *   2. Deduplicates PhysicalDevice entries if both ARM64 and x64 ICD manifests
 *      resolve to the same Adreno 830 adapter in a single process.
 */

#include <stddef.h>
#include <stdint.h>

#define VKAPI_CALL
#define LAYER_EXPORT __declspec(dllexport)

typedef int32_t VkResult;
#define VK_SUCCESS 0
#define VK_INCOMPLETE 5
#define VK_ERROR_INITIALIZATION_FAILED (-3)

#define LAYER_NEGOTIATE_INTERFACE_STRUCT 1u
#define VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO 47u
#define VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO   48u
#define VK_LAYER_LINK_INFO 0u

typedef void (*PFN_vkVoidFunction)(void);
typedef PFN_vkVoidFunction (VKAPI_CALL *PFN_vkGetInstanceProcAddr)(void *instance, const char *pName);
typedef PFN_vkVoidFunction (VKAPI_CALL *PFN_vkGetDeviceProcAddr)(void *device, const char *pName);
typedef PFN_vkVoidFunction (VKAPI_CALL *PFN_GetPhysicalDeviceProcAddr)(void *instance, const char *pName);

typedef VkResult (VKAPI_CALL *PFN_vkCreateInstance)(const void *pCreateInfo, const void *pAllocator, void **pInstance);
typedef void     (VKAPI_CALL *PFN_vkDestroyInstance)(void *instance, const void *pAllocator);
typedef VkResult (VKAPI_CALL *PFN_vkEnumeratePhysicalDevices)(void *instance, uint32_t *pCount, void **pDevices);
typedef void     (VKAPI_CALL *PFN_vkGetPhysicalDeviceProperties)(void *physDev, uint8_t *pProps);
typedef VkResult (VKAPI_CALL *PFN_vkCreateDevice)(void *physicalDevice, const void *pCreateInfo, const void *pAllocator, void **pDevice);
typedef void     (VKAPI_CALL *PFN_vkDestroyDevice)(void *device, const void *pAllocator);

typedef struct VkBaseOutStructure {
    uint32_t sType;
    struct VkBaseOutStructure *pNext;
} VkBaseOutStructure;

typedef struct VkLayerInstanceLink {
    struct VkLayerInstanceLink *pNext;
    PFN_vkGetInstanceProcAddr pfnNextGetInstanceProcAddr;
    PFN_GetPhysicalDeviceProcAddr pfnNextGetPhysicalDeviceProcAddr;
} VkLayerInstanceLink;

typedef struct VkLayerInstanceCreateInfo {
    uint32_t sType;
    const void *pNext;
    uint32_t function;
    VkLayerInstanceLink *pLayerInfo;
} VkLayerInstanceCreateInfo;

typedef struct VkLayerDeviceLink {
    struct VkLayerDeviceLink *pNext;
    PFN_vkGetInstanceProcAddr pfnNextGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr pfnNextGetDeviceProcAddr;
} VkLayerDeviceLink;

typedef struct VkLayerDeviceCreateInfo {
    uint32_t sType;
    const void *pNext;
    uint32_t function;
    VkLayerDeviceLink *pLayerInfo;
} VkLayerDeviceCreateInfo;

typedef struct VkNegotiateLayerInterface {
    uint32_t sType;
    void *pNext;
    uint32_t loaderLayerInterfaceVersion;
    PFN_vkGetInstanceProcAddr pfnGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr pfnGetDeviceProcAddr;
    PFN_GetPhysicalDeviceProcAddr pfnGetPhysicalDeviceProcAddr;
} VkNegotiateLayerInterface;

static int str_eq(const char *a, const char *b) {
    if (!a || !b) return 0;
    while (*a && *b) {
        if (*a != *b) return 0;
        a++;
        b++;
    }
    return *a == *b;
}

static int str_ends_with(const char *s, const char *suffix) {
    size_t sl = 0, xl = 0;
    while (s[sl]) sl++;
    while (suffix[xl]) xl++;
    if (sl < xl) return 0;
    return str_eq(s + (sl - xl), suffix);
}

static void VKAPI_CALL noop_vkCmdVoid(void) {
}

static int is_unsupported_void_cmd_ext(const char *name) {
    static const char *const k_void_cmds[] = {
        "vkCmdSetPolygonModeEXT",
        "vkCmdSetTessellationDomainOriginEXT",
        "vkCmdSetDepthClampEnableEXT",
        "vkCmdSetRasterizationStreamEXT",
        "vkCmdSetConservativeRasterizationModeEXT",
        "vkCmdSetExtraPrimitiveOverestimationSizeEXT",
        "vkCmdSetDepthClipEnableEXT",
        "vkCmdSetSampleLocationsEnableEXT",
        "vkCmdSetColorBlendAdvancedEXT",
        "vkCmdSetProvokingVertexModeEXT",
        "vkCmdSetLineRasterizationModeEXT",
        "vkCmdSetLineStippleEnableEXT",
        "vkCmdSetDepthClipNegativeOneToOneEXT",
        "vkCmdSetSampleMaskEXT",
        "vkCmdSetAlphaToCoverageEnableEXT",
        "vkCmdSetAlphaToOneEnableEXT",
        "vkCmdSetLogicOpEnableEXT",
        "vkCmdSetColorBlendEnableEXT",
        "vkCmdSetColorBlendEquationEXT",
        "vkCmdSetColorWriteMaskEXT",
        "vkCmdSetRasterizationSamplesEXT",
    };
    if (!name) return 0;
    for (size_t i = 0; i < sizeof(k_void_cmds) / sizeof(k_void_cmds[0]); i++) {
        if (str_eq(name, k_void_cmds[i])) return 1;
    }
    if (name[0] == 'v' && name[1] == 'k' && name[2] == 'C' && name[3] == 'm' && name[4] == 'd') {
        if (str_ends_with(name, "NV") || str_ends_with(name, "NVX") || str_ends_with(name, "AMD")) {
            return 1;
        }
    }
    return 0;
}

#define MAX_TRACKED 64

typedef struct InstanceSlot {
    void *key;
    void *instance;
    PFN_vkGetInstanceProcAddr next_gipa;
} InstanceSlot;

typedef struct DeviceSlot {
    void *key;
    PFN_vkGetDeviceProcAddr next_gdpa;
} DeviceSlot;

static InstanceSlot g_instances[MAX_TRACKED];
static DeviceSlot   g_devices[MAX_TRACKED];
static volatile long g_lock = 0;
static PFN_vkGetInstanceProcAddr g_last_gipa = NULL;
static void *g_last_instance = NULL;
static PFN_vkGetDeviceProcAddr g_last_gdpa = NULL;

static void spin_lock(void) {
    while (__atomic_exchange_n(&g_lock, 1, __ATOMIC_ACQUIRE) != 0) {
    }
}

static void spin_unlock(void) {
    __atomic_store_n(&g_lock, 0, __ATOMIC_RELEASE);
}

static PFN_vkGetInstanceProcAddr lookup_gipa(void *handle) {
    if (!handle) return NULL;
    void *key = *(void **)handle;
    PFN_vkGetInstanceProcAddr fn = NULL;
    spin_lock();
    if (key) {
        for (int i = 0; i < MAX_TRACKED; i++) {
            if (g_instances[i].key == key) {
                fn = g_instances[i].next_gipa;
                break;
            }
        }
    }
    if (!fn) fn = g_last_gipa;
    spin_unlock();
    return fn;
}

static PFN_vkGetDeviceProcAddr lookup_gdpa(void *device) {
    if (!device) return NULL;
    void *key = *(void **)device;
    PFN_vkGetDeviceProcAddr fn = NULL;
    spin_lock();
    if (key) {
        for (int i = 0; i < MAX_TRACKED; i++) {
            if (g_devices[i].key == key) {
                fn = g_devices[i].next_gdpa;
                break;
            }
        }
    }
    if (!fn) fn = g_last_gdpa;
    spin_unlock();
    return fn;
}

static PFN_vkVoidFunction VKAPI_CALL layer_GetDeviceProcAddr(void *device, const char *pName);
static PFN_vkVoidFunction VKAPI_CALL layer_GetInstanceProcAddr(void *instance, const char *pName);

static VkResult VKAPI_CALL layer_CreateInstance(
    const void *pCreateInfo,
    const void *pAllocator,
    void **pInstance)
{
    VkBaseOutStructure *cur = (VkBaseOutStructure *)pCreateInfo;
    VkLayerInstanceCreateInfo *chain_info = NULL;
    while (cur) {
        if (cur->sType == VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO) {
            VkLayerInstanceCreateInfo *ci = (VkLayerInstanceCreateInfo *)cur;
            if (ci->function == VK_LAYER_LINK_INFO && ci->pLayerInfo) {
                chain_info = ci;
                break;
            }
        }
        cur = cur->pNext;
    }
    if (!chain_info || !chain_info->pLayerInfo) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    PFN_vkGetInstanceProcAddr next_gipa = chain_info->pLayerInfo->pfnNextGetInstanceProcAddr;
    chain_info->pLayerInfo = chain_info->pLayerInfo->pNext;

    PFN_vkCreateInstance fpCreate = (PFN_vkCreateInstance)next_gipa(NULL, "vkCreateInstance");
    if (!fpCreate) return VK_ERROR_INITIALIZATION_FAILED;

    VkResult vr = fpCreate(pCreateInfo, pAllocator, pInstance);
    if (vr == VK_SUCCESS && pInstance && *pInstance) {
        void *key = **(void ***)pInstance;
        spin_lock();
        g_last_gipa = next_gipa;
        g_last_instance = *pInstance;
        for (int i = 0; i < MAX_TRACKED; i++) {
            if (!g_instances[i].key || g_instances[i].key == key) {
                g_instances[i].key = key;
                g_instances[i].instance = *pInstance;
                g_instances[i].next_gipa = next_gipa;
                break;
            }
        }
        spin_unlock();
    }
    return vr;
}

static void VKAPI_CALL layer_DestroyInstance(void *instance, const void *pAllocator) {
    if (!instance) return;
    void *key = *(void **)instance;
    PFN_vkGetInstanceProcAddr next_gipa = lookup_gipa(instance);
    if (next_gipa) {
        PFN_vkDestroyInstance fpDestroy = (PFN_vkDestroyInstance)next_gipa(instance, "vkDestroyInstance");
        if (fpDestroy) fpDestroy(instance, pAllocator);
    }
    spin_lock();
    for (int i = 0; i < MAX_TRACKED; i++) {
        if (g_instances[i].key == key) {
            g_instances[i].key = NULL;
            g_instances[i].instance = NULL;
            g_instances[i].next_gipa = NULL;
        }
    }
    spin_unlock();
}

static VkResult VKAPI_CALL layer_EnumeratePhysicalDevices(
    void *instance,
    uint32_t *pPhysicalDeviceCount,
    void **pPhysicalDevices)
{
    if (!instance || !pPhysicalDeviceCount) return VK_ERROR_INITIALIZATION_FAILED;
    PFN_vkGetInstanceProcAddr next_gipa = lookup_gipa(instance);
    if (!next_gipa) return VK_ERROR_INITIALIZATION_FAILED;

    PFN_vkEnumeratePhysicalDevices fpEnum =
        (PFN_vkEnumeratePhysicalDevices)next_gipa(instance, "vkEnumeratePhysicalDevices");
    PFN_vkGetPhysicalDeviceProperties fpProps =
        (PFN_vkGetPhysicalDeviceProperties)next_gipa(instance, "vkGetPhysicalDeviceProperties");
    if (!fpEnum) return VK_ERROR_INITIALIZATION_FAILED;

    uint32_t raw_count = 0;
    VkResult vr = fpEnum(instance, &raw_count, NULL);
    if (vr != VK_SUCCESS || raw_count <= 1 || raw_count > 16 || !fpProps) {
        return fpEnum(instance, pPhysicalDeviceCount, pPhysicalDevices);
    }

    void *raw_devs[16];
    for (uint32_t i = 0; i < 16; i++) raw_devs[i] = NULL;
    vr = fpEnum(instance, &raw_count, raw_devs);
    if (vr != VK_SUCCESS) {
        return vr;
    }

    void *unique_devs[16];
    uint32_t unique_count = 0;
    uint32_t vendors[16];
    uint32_t devices[16];
    int has_native_adreno = 0;
    for (uint32_t i = 0; i < raw_count; i++) {
        uint8_t props[1024];
        for (size_t z = 0; z < sizeof(props); z++) ((volatile uint8_t *)props)[z] = 0;
        fpProps(raw_devs[i], props);
        vendors[i] = *(const uint32_t *)(props + 8);
        devices[i] = *(const uint32_t *)(props + 12);
        if (vendors[i] == 0x5143u && devices[i] == 0x36334630u) {
            has_native_adreno = 1;
        }
    }

    int seen_adreno = 0;
    for (uint32_t i = 0; i < raw_count; i++) {
        if (vendors[i] == 0x5143u && devices[i] == 0x36334630u) {
            if (seen_adreno) continue;
            seen_adreno = 1;
        }
        /*
         * Hide redundant Microsoft Direct3D12 (vulkan_dzn) Adreno 830 entry
         * (DXGI VendorID 0x4D4F4351 "QCOM" vs native qcvk VendorID 0x5143) when
         * native Adreno 830 Vulkan is present. Besides avoiding duplicate GPU
         * listing (which Microsoft's driver sorting layer misses due to the
         * vendorID mismatch), this prevents apps that call vkCreateDevice on
         * every enumerated GPU (e.g. FurMark_GUI.exe) from hitting a NULL-deref
         * in qcdx12arm64xum.dll+0x3422c0 when vulkan_dzn calls
         * ID3D12CommandQueue::ExecuteCommandLists(0, NULL).
         */
        if (has_native_adreno && vendors[i] == 0x4D4F4351u && devices[i] == 0x36334630u) {
            continue;
        }
        unique_devs[unique_count++] = raw_devs[i];
    }

    if (!pPhysicalDevices) {
        *pPhysicalDeviceCount = unique_count;
        return VK_SUCCESS;
    }

    uint32_t cap = *pPhysicalDeviceCount;
    uint32_t to_copy = cap < unique_count ? cap : unique_count;
    for (uint32_t i = 0; i < to_copy; i++) {
        pPhysicalDevices[i] = unique_devs[i];
    }
    *pPhysicalDeviceCount = to_copy;
    return (cap < unique_count) ? VK_INCOMPLETE : VK_SUCCESS;
}

static VkResult VKAPI_CALL layer_CreateDevice(
    void *physicalDevice,
    const void *pCreateInfo,
    const void *pAllocator,
    void **pDevice)
{
    VkBaseOutStructure *cur = (VkBaseOutStructure *)pCreateInfo;
    VkLayerDeviceCreateInfo *chain_info = NULL;
    while (cur) {
        if (cur->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO) {
            VkLayerDeviceCreateInfo *ci = (VkLayerDeviceCreateInfo *)cur;
            if (ci->function == VK_LAYER_LINK_INFO && ci->pLayerInfo) {
                chain_info = ci;
                break;
            }
        }
        cur = cur->pNext;
    }
    if (!chain_info || !chain_info->pLayerInfo) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }

    PFN_vkGetInstanceProcAddr next_gipa = chain_info->pLayerInfo->pfnNextGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr next_gdpa = chain_info->pLayerInfo->pfnNextGetDeviceProcAddr;
    chain_info->pLayerInfo = chain_info->pLayerInfo->pNext;

    void *inst = NULL;
    void *pd_key = physicalDevice ? *(void **)physicalDevice : NULL;
    spin_lock();
    for (int i = 0; i < MAX_TRACKED; i++) {
        if (g_instances[i].key && g_instances[i].key == pd_key) {
            inst = g_instances[i].instance;
            break;
        }
    }
    if (!inst) inst = g_last_instance;
    spin_unlock();

    PFN_vkCreateDevice fpCreate = (PFN_vkCreateDevice)next_gipa(inst, "vkCreateDevice");
    if (!fpCreate) fpCreate = (PFN_vkCreateDevice)next_gipa(NULL, "vkCreateDevice");
    if (!fpCreate) return VK_ERROR_INITIALIZATION_FAILED;

    VkResult vr = fpCreate(physicalDevice, pCreateInfo, pAllocator, pDevice);
    if (vr == VK_SUCCESS && pDevice && *pDevice) {
        void *dkey = **(void ***)pDevice;
        spin_lock();
        g_last_gdpa = next_gdpa;
        for (int i = 0; i < MAX_TRACKED; i++) {
            if (!g_devices[i].key || g_devices[i].key == dkey) {
                g_devices[i].key = dkey;
                g_devices[i].next_gdpa = next_gdpa;
                break;
            }
        }
        spin_unlock();
    }
    return vr;
}

static void VKAPI_CALL layer_DestroyDevice(void *device, const void *pAllocator) {
    if (!device) return;
    void *key = *(void **)device;
    PFN_vkGetDeviceProcAddr next_gdpa = lookup_gdpa(device);
    if (next_gdpa) {
        PFN_vkDestroyDevice fpDestroy = (PFN_vkDestroyDevice)next_gdpa(device, "vkDestroyDevice");
        if (fpDestroy) fpDestroy(device, pAllocator);
    }
    spin_lock();
    for (int i = 0; i < MAX_TRACKED; i++) {
        if (g_devices[i].key == key) {
            g_devices[i].key = NULL;
            g_devices[i].next_gdpa = NULL;
        }
    }
    spin_unlock();
}

static PFN_vkVoidFunction VKAPI_CALL layer_GetDeviceProcAddr(void *device, const char *pName) {
    if (!pName) return NULL;
    if (str_eq(pName, "vkGetDeviceProcAddr")) return (PFN_vkVoidFunction)&layer_GetDeviceProcAddr;
    if (str_eq(pName, "vkDestroyDevice")) return (PFN_vkVoidFunction)&layer_DestroyDevice;

    PFN_vkGetDeviceProcAddr next_gdpa = lookup_gdpa(device);
    PFN_vkVoidFunction real_fn = next_gdpa ? next_gdpa(device, pName) : NULL;
    if (real_fn) return real_fn;

    if (is_unsupported_void_cmd_ext(pName)) {
        return &noop_vkCmdVoid;
    }
    return NULL;
}

static PFN_vkVoidFunction VKAPI_CALL layer_GetInstanceProcAddr(void *instance, const char *pName) {
    if (!pName) return NULL;
    if (str_eq(pName, "vkNegotiateLoaderLayerInterfaceVersion")) {
        extern LAYER_EXPORT VkResult VKAPI_CALL vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface *);
        return (PFN_vkVoidFunction)&vkNegotiateLoaderLayerInterfaceVersion;
    }
    if (str_eq(pName, "vkGetInstanceProcAddr")) return (PFN_vkVoidFunction)&layer_GetInstanceProcAddr;
    if (str_eq(pName, "vkGetDeviceProcAddr")) return (PFN_vkVoidFunction)&layer_GetDeviceProcAddr;
    if (str_eq(pName, "vkCreateInstance")) return (PFN_vkVoidFunction)&layer_CreateInstance;
    if (str_eq(pName, "vkDestroyInstance")) return (PFN_vkVoidFunction)&layer_DestroyInstance;
    if (str_eq(pName, "vkEnumeratePhysicalDevices")) return (PFN_vkVoidFunction)&layer_EnumeratePhysicalDevices;
    if (str_eq(pName, "vkCreateDevice")) return (PFN_vkVoidFunction)&layer_CreateDevice;

    PFN_vkGetInstanceProcAddr next_gipa = lookup_gipa(instance);
    return next_gipa ? next_gipa(instance, pName) : NULL;
}

LAYER_EXPORT VkResult VKAPI_CALL vkNegotiateLoaderLayerInterfaceVersion(
    VkNegotiateLayerInterface *pVersionStruct)
{
    if (!pVersionStruct || pVersionStruct->sType != LAYER_NEGOTIATE_INTERFACE_STRUCT) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    if (pVersionStruct->loaderLayerInterfaceVersion > 2u) {
        pVersionStruct->loaderLayerInterfaceVersion = 2u;
    }
    pVersionStruct->pfnGetInstanceProcAddr = &layer_GetInstanceProcAddr;
    pVersionStruct->pfnGetDeviceProcAddr = &layer_GetDeviceProcAddr;
    pVersionStruct->pfnGetPhysicalDeviceProcAddr = NULL;
    return VK_SUCCESS;
}

int __stdcall DllMain(void *hinst, unsigned long reason, void *reserved) {
    (void)hinst;
    (void)reason;
    (void)reserved;
    return 1;
}
