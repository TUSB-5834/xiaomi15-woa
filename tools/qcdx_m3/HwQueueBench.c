/*
 * HwQueueBench.c — Standalone ARM64 Vulkan + D3D12 HwQueue Submit & Fence Latency Benchmark.
 *
 * Dynamically loads vulkan-1.dll (zero Vulkan SDK link dep) and uses D3D12 directly
 * to measure:
 *   1) Vulkan serial submit+wait (1000x vkQueueSubmit + vkWaitForFences finite timeout)
 *   2) Vulkan finite-timeout poll (2000x vkWaitForFences timeout=0 on signaled fence)
 *   3) Vulkan pipelined burst (200x 8 submits + 1 fence wait)
 *   4) D3D12 serial ExecuteCommandLists + Signal + Wait (1000x)
 *   5) D3D12 pipelined burst (200x 8 ExecuteCommandLists + Signal + 1 Wait)
 * Also dumps KMD submit / cpuBarrierStall / fault deltas via QCT_ESCAPE_DADA_*.
 */

#define COBJMACROS
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Minimal Vulkan 1.0 ABI declarations (loaded dynamically from vulkan-1.dll) */
typedef uint32_t VkFlags;
typedef uint32_t VkBool32;
typedef uint64_t VkDeviceSize;
typedef int32_t  VkResult;
typedef void *VkInstance;
typedef void *VkPhysicalDevice;
typedef void *VkDevice;
typedef void *VkQueue;
typedef void *VkCommandBuffer;
typedef uint64_t VkBuffer;
typedef uint64_t VkDeviceMemory;
typedef uint64_t VkCommandPool;
typedef uint64_t VkFence;

typedef struct {
    uint32_t sType;
    const void *pNext;
    const char *pApplicationName;
    uint32_t applicationVersion;
    const char *pEngineName;
    uint32_t engineVersion;
    uint32_t apiVersion;
} VkApplicationInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
    const VkApplicationInfo *pApplicationInfo;
    uint32_t enabledLayerCount;
    const char *const *ppEnabledLayerNames;
    uint32_t enabledExtensionCount;
    const char *const *ppEnabledExtensionNames;
} VkInstanceCreateInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
    uint32_t queueFamilyIndex;
    uint32_t queueCount;
    const float *pQueuePriorities;
} VkDeviceQueueCreateInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
    uint32_t queueCreateInfoCount;
    const VkDeviceQueueCreateInfo *pQueueCreateInfos;
    uint32_t enabledLayerCount;
    const char *const *ppEnabledLayerNames;
    uint32_t enabledExtensionCount;
    const char *const *ppEnabledExtensionNames;
    const void *pEnabledFeatures;
} VkDeviceCreateInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
    VkDeviceSize size;
    VkFlags usage;
    uint32_t sharingMode;
    uint32_t queueFamilyIndexCount;
    const uint32_t *pQueueFamilyIndices;
} VkBufferCreateInfo;

typedef struct {
    VkDeviceSize size;
    VkDeviceSize alignment;
    uint32_t memoryTypeBits;
} VkMemoryRequirements;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkDeviceSize allocationSize;
    uint32_t memoryTypeIndex;
} VkMemoryAllocateInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
    uint32_t queueFamilyIndex;
} VkCommandPoolCreateInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkCommandPool commandPool;
    uint32_t level;
    uint32_t commandBufferCount;
} VkCommandBufferAllocateInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
    const void *pInheritanceInfo;
} VkCommandBufferBeginInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    uint32_t waitSemaphoreCount;
    const uint64_t *pWaitSemaphores;
    const VkFlags *pWaitDstStageMask;
    uint32_t commandBufferCount;
    const VkCommandBuffer *pCommandBuffers;
    uint32_t signalSemaphoreCount;
    const uint64_t *pSignalSemaphores;
} VkSubmitInfo;

typedef struct {
    uint32_t sType;
    const void *pNext;
    VkFlags flags;
} VkFenceCreateInfo;

typedef struct {
    uint32_t propertyFlags;
    uint32_t heapIndex;
} VkMemoryType;

typedef struct {
    VkDeviceSize size;
    VkFlags flags;
} VkMemoryHeap;

typedef struct {
    uint32_t memoryTypeCount;
    VkMemoryType memoryTypes[32];
    uint32_t memoryHeapCount;
    VkMemoryHeap memoryHeaps[16];
} VkPhysicalDeviceMemoryProperties;

typedef VkResult (WINAPI *PFN_vkCreateInstance)(const VkInstanceCreateInfo *, const void *, VkInstance *);
typedef void     (WINAPI *PFN_vkDestroyInstance)(VkInstance, const void *);
typedef VkResult (WINAPI *PFN_vkEnumeratePhysicalDevices)(VkInstance, uint32_t *, VkPhysicalDevice *);
typedef void     (WINAPI *PFN_vkGetPhysicalDeviceMemoryProperties)(VkPhysicalDevice, VkPhysicalDeviceMemoryProperties *);
typedef VkResult (WINAPI *PFN_vkCreateDevice)(VkPhysicalDevice, const VkDeviceCreateInfo *, const void *, VkDevice *);
typedef void     (WINAPI *PFN_vkDestroyDevice)(VkDevice, const void *);
typedef void     (WINAPI *PFN_vkGetDeviceQueue)(VkDevice, uint32_t, uint32_t, VkQueue *);
typedef VkResult (WINAPI *PFN_vkCreateBuffer)(VkDevice, const VkBufferCreateInfo *, const void *, VkBuffer *);
typedef void     (WINAPI *PFN_vkDestroyBuffer)(VkDevice, VkBuffer, const void *);
typedef void     (WINAPI *PFN_vkGetBufferMemoryRequirements)(VkDevice, VkBuffer, VkMemoryRequirements *);
typedef VkResult (WINAPI *PFN_vkAllocateMemory)(VkDevice, const VkMemoryAllocateInfo *, const void *, VkDeviceMemory *);
typedef void     (WINAPI *PFN_vkFreeMemory)(VkDevice, VkDeviceMemory, const void *);
typedef VkResult (WINAPI *PFN_vkBindBufferMemory)(VkDevice, VkBuffer, VkDeviceMemory, VkDeviceSize);
typedef VkResult (WINAPI *PFN_vkCreateCommandPool)(VkDevice, const VkCommandPoolCreateInfo *, const void *, VkCommandPool *);
typedef void     (WINAPI *PFN_vkDestroyCommandPool)(VkDevice, VkCommandPool, const void *);
typedef VkResult (WINAPI *PFN_vkAllocateCommandBuffers)(VkDevice, const VkCommandBufferAllocateInfo *, VkCommandBuffer *);
typedef VkResult (WINAPI *PFN_vkBeginCommandBuffer)(VkCommandBuffer, const VkCommandBufferBeginInfo *);
typedef VkResult (WINAPI *PFN_vkEndCommandBuffer)(VkCommandBuffer);
typedef void     (WINAPI *PFN_vkCmdFillBuffer)(VkCommandBuffer, VkBuffer, VkDeviceSize, VkDeviceSize, uint32_t);
typedef VkResult (WINAPI *PFN_vkCreateFence)(VkDevice, const VkFenceCreateInfo *, const void *, VkFence *);
typedef void     (WINAPI *PFN_vkDestroyFence)(VkDevice, VkFence, const void *);
typedef VkResult (WINAPI *PFN_vkResetFences)(VkDevice, uint32_t, const VkFence *);
typedef VkResult (WINAPI *PFN_vkWaitForFences)(VkDevice, uint32_t, const VkFence *, VkBool32, uint64_t);
typedef VkResult (WINAPI *PFN_vkQueueSubmit)(VkQueue, uint32_t, const VkSubmitInfo *, VkFence);
typedef VkResult (WINAPI *PFN_vkQueueWaitIdle)(VkQueue);

static double g_qpc_inv_us = 0.0;

static void init_qpc(void) {
    LARGE_INTEGER f;
    QueryPerformanceFrequency(&f);
    g_qpc_inv_us = 1e6 / (double)f.QuadPart;
}

static double now_us(void) {
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart * g_qpc_inv_us;
}

static int cmp_dbl(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da < db) ? -1 : (da > db ? 1 : 0);
}

static void run_vulkan_bench(void) {
    HMODULE hVk = LoadLibraryW(L"vulkan-1.dll");
    if (!hVk) {
        printf("[VK] SKIP: vulkan-1.dll not found\n");
        return;
    }

#define LOAD_VK(name) PFN_##name fn_##name = (PFN_##name)(void *)GetProcAddress(hVk, #name); \
    if (!fn_##name) { printf("[VK] FAIL: missing export %s\n", #name); return; }

    LOAD_VK(vkCreateInstance)
    LOAD_VK(vkDestroyInstance)
    LOAD_VK(vkEnumeratePhysicalDevices)
    LOAD_VK(vkGetPhysicalDeviceMemoryProperties)
    LOAD_VK(vkCreateDevice)
    LOAD_VK(vkDestroyDevice)
    LOAD_VK(vkGetDeviceQueue)
    LOAD_VK(vkCreateBuffer)
    LOAD_VK(vkDestroyBuffer)
    LOAD_VK(vkGetBufferMemoryRequirements)
    LOAD_VK(vkAllocateMemory)
    LOAD_VK(vkFreeMemory)
    LOAD_VK(vkBindBufferMemory)
    LOAD_VK(vkCreateCommandPool)
    LOAD_VK(vkDestroyCommandPool)
    LOAD_VK(vkAllocateCommandBuffers)
    LOAD_VK(vkBeginCommandBuffer)
    LOAD_VK(vkEndCommandBuffer)
    LOAD_VK(vkCmdFillBuffer)
    LOAD_VK(vkCreateFence)
    LOAD_VK(vkDestroyFence)
    LOAD_VK(vkResetFences)
    LOAD_VK(vkWaitForFences)
    LOAD_VK(vkQueueSubmit)
    LOAD_VK(vkQueueWaitIdle)
#undef LOAD_VK

    VkApplicationInfo app = { 0, NULL, "HwQueueBench", 1, "HwQueueBench", 1, (1u << 22) };
    VkInstanceCreateInfo ici = { 1, NULL, 0, &app, 0, NULL, 0, NULL };
    VkInstance inst = NULL;
    if (fn_vkCreateInstance(&ici, NULL, &inst) != 0) {
        printf("[VK] FAIL: vkCreateInstance\n");
        return;
    }

    uint32_t physCnt = 1;
    VkPhysicalDevice phys = NULL;
    if (fn_vkEnumeratePhysicalDevices(inst, &physCnt, &phys) < 0 || !phys) {
        printf("[VK] FAIL: vkEnumeratePhysicalDevices\n");
        fn_vkDestroyInstance(inst, NULL);
        return;
    }

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci = { 2, NULL, 0, 0, 1, &prio };
    VkDeviceCreateInfo dci = { 3, NULL, 0, 1, &qci, 0, NULL, 0, NULL, NULL };
    VkDevice dev = NULL;
    if (fn_vkCreateDevice(phys, &dci, NULL, &dev) != 0) {
        printf("[VK] FAIL: vkCreateDevice\n");
        fn_vkDestroyInstance(inst, NULL);
        return;
    }

    VkQueue queue = NULL;
    fn_vkGetDeviceQueue(dev, 0, 0, &queue);

    VkBufferCreateInfo bci = { 12, NULL, 0, 4096, 0x2u /*TRANSFER_DST*/, 0, 0, NULL };
    VkBuffer buf = 0;
    fn_vkCreateBuffer(dev, &bci, NULL, &buf);

    VkMemoryRequirements mr;
    fn_vkGetBufferMemoryRequirements(dev, buf, &mr);
    VkPhysicalDeviceMemoryProperties mp;
    fn_vkGetPhysicalDeviceMemoryProperties(phys, &mp);
    uint32_t memIdx = 0;
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++) {
        if (mr.memoryTypeBits & (1u << i)) { memIdx = i; break; }
    }
    VkMemoryAllocateInfo mai = { 5, NULL, mr.size, memIdx };
    VkDeviceMemory mem = 0;
    fn_vkAllocateMemory(dev, &mai, NULL, &mem);
    fn_vkBindBufferMemory(dev, buf, mem, 0);

    VkCommandPoolCreateInfo cpci = { 39, NULL, 0, 0 };
    VkCommandPool pool = 0;
    fn_vkCreateCommandPool(dev, &cpci, NULL, &pool);

    VkCommandBufferAllocateInfo cbai = { 40, NULL, pool, 0, 1 };
    VkCommandBuffer cb = NULL;
    fn_vkAllocateCommandBuffers(dev, &cbai, &cb);

    VkCommandBufferBeginInfo cbbi = { 42, NULL, 0, NULL };
    fn_vkBeginCommandBuffer(cb, &cbbi);
    fn_vkCmdFillBuffer(cb, buf, 0, 4096, 0x12345678u);
    fn_vkEndCommandBuffer(cb);

    VkFenceCreateInfo fci = { 8, NULL, 0 };
    VkFence fence = 0;
    fn_vkCreateFence(dev, &fci, NULL, &fence);

    VkSubmitInfo si = { 4, NULL, 0, NULL, NULL, 1, &cb, 0, NULL };

    /* Warmup */
    for (int i = 0; i < 20; i++) {
        fn_vkResetFences(dev, 1, &fence);
        fn_vkQueueSubmit(queue, 1, &si, fence);
        fn_vkWaitForFences(dev, 1, &fence, 1, 5000000000ULL);
    }

    /* 1. Serial submit + finite-timeout wait (500 iters) */
    const int N_SER = 500;
    double *lats = (double *)malloc((size_t)N_SER * sizeof(double));
    double t0 = now_us();
    for (int i = 0; i < N_SER; i++) {
        double s0 = now_us();
        fn_vkResetFences(dev, 1, &fence);
        fn_vkQueueSubmit(queue, 1, &si, fence);
        fn_vkWaitForFences(dev, 1, &fence, 1, 5000000000ULL);
        lats[i] = now_us() - s0;
    }
    double serTotal = now_us() - t0;
    qsort(lats, (size_t)N_SER, sizeof(double), cmp_dbl);
    printf("[VK] serial_submit_wait (%d): avg=%.1f us/op  p50=%.1f us  p95=%.1f us  total=%.1f ms\n",
           N_SER, serTotal / N_SER, lats[N_SER / 2], lats[(N_SER * 95) / 100], serTotal / 1000.0);
    free(lats);

    /* 2. Signaled fence poll with timeout=0 (2000 iters) */
    const int N_POLL = 2000;
    t0 = now_us();
    for (int i = 0; i < N_POLL; i++) {
        fn_vkWaitForFences(dev, 1, &fence, 1, 0ULL);
    }
    double pollTotal = now_us() - t0;
    printf("[VK] wait_signaled_t0   (%d): avg=%.2f us/call  total=%.1f ms\n",
           N_POLL, pollTotal / N_POLL, pollTotal / 1000.0);

    /* 3. Pipelined burst: 150 bursts x 8 submits + 1 wait */
    const int N_BURSTS = 150;
    const int BURST_SZ = 8;
    t0 = now_us();
    for (int b = 0; b < N_BURSTS; b++) {
        fn_vkResetFences(dev, 1, &fence);
        for (int k = 0; k < BURST_SZ; k++) {
            fn_vkQueueSubmit(queue, 1, &si, (k == BURST_SZ - 1) ? fence : 0);
        }
        fn_vkWaitForFences(dev, 1, &fence, 1, 5000000000ULL);
    }
    double burstTotal = now_us() - t0;
    printf("[VK] burst_8x%d (%d subs): avg=%.1f us/submit  %.1f us/burst  total=%.1f ms\n",
           N_BURSTS, N_BURSTS * BURST_SZ,
           burstTotal / (N_BURSTS * BURST_SZ), burstTotal / N_BURSTS, burstTotal / 1000.0);

    fn_vkQueueWaitIdle(queue);
    fn_vkDestroyFence(dev, fence, NULL);
    fn_vkDestroyCommandPool(dev, pool, NULL);
    fn_vkDestroyBuffer(dev, buf, NULL);
    fn_vkFreeMemory(dev, mem, NULL);
    fn_vkDestroyDevice(dev, NULL);
    fn_vkDestroyInstance(inst, NULL);
}

static void run_d3d12_bench(void) {
    IDXGIFactory4 *factory = NULL;
    if (FAILED(CreateDXGIFactory1(&IID_IDXGIFactory4, (void **)&factory))) {
        printf("[D3D12] FAIL: CreateDXGIFactory1\n");
        return;
    }
    IDXGIAdapter1 *adapter = NULL;
    for (UINT i = 0; IDXGIFactory4_EnumAdapters1(factory, i, &adapter) != DXGI_ERROR_NOT_FOUND; i++) {
        DXGI_ADAPTER_DESC1 desc;
        IDXGIAdapter1_GetDesc1(adapter, &desc);
        if (desc.VendorId == 0x4D4F4351u || desc.VendorId == 0x5143u) break;
        IDXGIAdapter1_Release(adapter);
        adapter = NULL;
    }
    if (!adapter) {
        printf("[D3D12] FAIL: Qualcomm adapter not found\n");
        IDXGIFactory4_Release(factory);
        return;
    }

    ID3D12Device *dev = NULL;
    if (FAILED(D3D12CreateDevice((IUnknown *)adapter, D3D_FEATURE_LEVEL_11_0, &IID_ID3D12Device, (void **)&dev))) {
        printf("[D3D12] FAIL: D3D12CreateDevice\n");
        IDXGIAdapter1_Release(adapter);
        IDXGIFactory4_Release(factory);
        return;
    }

    D3D12_COMMAND_QUEUE_DESC qd = { D3D12_COMMAND_LIST_TYPE_DIRECT, 0, D3D12_COMMAND_QUEUE_FLAG_NONE, 0 };
    ID3D12CommandQueue *queue = NULL;
    ID3D12Device_CreateCommandQueue(dev, &qd, &IID_ID3D12CommandQueue, (void **)&queue);

    ID3D12CommandAllocator *alloc = NULL;
    ID3D12Device_CreateCommandAllocator(dev, D3D12_COMMAND_LIST_TYPE_DIRECT, &IID_ID3D12CommandAllocator, (void **)&alloc);

    ID3D12GraphicsCommandList *cl = NULL;
    ID3D12Device_CreateCommandList(dev, 0, D3D12_COMMAND_LIST_TYPE_DIRECT, alloc, NULL, &IID_ID3D12GraphicsCommandList, (void **)&cl);

    /* Create two 4KB buffers to record a real GPU CopyResource */
    D3D12_HEAP_PROPERTIES hp = { D3D12_HEAP_TYPE_DEFAULT, D3D12_CPU_PAGE_PROPERTY_UNKNOWN, D3D12_MEMORY_POOL_UNKNOWN, 0, 0 };
    D3D12_RESOURCE_DESC rd = { D3D12_RESOURCE_DIMENSION_BUFFER, 0, 4096, 1, 1, 1, DXGI_FORMAT_UNKNOWN, {1, 0}, D3D12_TEXTURE_LAYOUT_ROW_MAJOR, D3D12_RESOURCE_FLAG_NONE };
    ID3D12Resource *srcBuf = NULL, *dstBuf = NULL;
    ID3D12Device_CreateCommittedResource(dev, &hp, D3D12_HEAP_FLAG_NONE, &rd, D3D12_RESOURCE_STATE_COPY_SOURCE, NULL, &IID_ID3D12Resource, (void **)&srcBuf);
    ID3D12Device_CreateCommittedResource(dev, &hp, D3D12_HEAP_FLAG_NONE, &rd, D3D12_RESOURCE_STATE_COPY_DEST, NULL, &IID_ID3D12Resource, (void **)&dstBuf);

    ID3D12GraphicsCommandList_CopyResource(cl, dstBuf, srcBuf);
    ID3D12GraphicsCommandList_Close(cl);

    ID3D12Fence *fence = NULL;
    ID3D12Device_CreateFence(dev, 0, D3D12_FENCE_FLAG_NONE, &IID_ID3D12Fence, (void **)&fence);
    HANDLE ev = CreateEventW(NULL, FALSE, FALSE, NULL);

    ID3D12CommandList *lists[1] = { (ID3D12CommandList *)cl };
    UINT64 fval = 0;

    /* Warmup */
    for (int i = 0; i < 20; i++) {
        ID3D12CommandQueue_ExecuteCommandLists(queue, 1, lists);
        ID3D12CommandQueue_Signal(queue, fence, ++fval);
        ID3D12Fence_SetEventOnCompletion(fence, fval, ev);
        WaitForSingleObject(ev, 5000);
    }

    /* 1. Serial Execute + Signal + Wait (500 iters) */
    const int N_SER = 500;
    double *lats = (double *)malloc((size_t)N_SER * sizeof(double));
    double t0 = now_us();
    for (int i = 0; i < N_SER; i++) {
        double s0 = now_us();
        ID3D12CommandQueue_ExecuteCommandLists(queue, 1, lists);
        ID3D12CommandQueue_Signal(queue, fence, ++fval);
        if (ID3D12Fence_GetCompletedValue(fence) < fval) {
            ID3D12Fence_SetEventOnCompletion(fence, fval, ev);
            WaitForSingleObject(ev, 5000);
        }
        lats[i] = now_us() - s0;
    }
    double serTotal = now_us() - t0;
    qsort(lats, (size_t)N_SER, sizeof(double), cmp_dbl);
    printf("[D3D12] serial_exec_sig_wait (%d): avg=%.1f us/op  p50=%.1f us  p95=%.1f us  total=%.1f ms\n",
           N_SER, serTotal / N_SER, lats[N_SER / 2], lats[(N_SER * 95) / 100], serTotal / 1000.0);
    free(lats);

    /* 2. Pipelined burst: 150 bursts x 8 Execute+Signal + 1 Wait */
    const int N_BURSTS = 150;
    const int BURST_SZ = 8;
    t0 = now_us();
    for (int b = 0; b < N_BURSTS; b++) {
        for (int k = 0; k < BURST_SZ; k++) {
            ID3D12CommandQueue_ExecuteCommandLists(queue, 1, lists);
            ID3D12CommandQueue_Signal(queue, fence, ++fval);
        }
        if (ID3D12Fence_GetCompletedValue(fence) < fval) {
            ID3D12Fence_SetEventOnCompletion(fence, fval, ev);
            WaitForSingleObject(ev, 5000);
        }
    }
    double burstTotal = now_us() - t0;
    printf("[D3D12] burst_8x%d (%d subs): avg=%.1f us/submit  %.1f us/burst  total=%.1f ms\n",
           N_BURSTS, N_BURSTS * BURST_SZ,
           burstTotal / (N_BURSTS * BURST_SZ), burstTotal / N_BURSTS, burstTotal / 1000.0);

    CloseHandle(ev);
    ID3D12Fence_Release(fence);
    ID3D12Resource_Release(dstBuf);
    ID3D12Resource_Release(srcBuf);
    ID3D12GraphicsCommandList_Release(cl);
    ID3D12CommandAllocator_Release(alloc);
    ID3D12CommandQueue_Release(queue);
    ID3D12Device_Release(dev);
    IDXGIAdapter1_Release(adapter);
    IDXGIFactory4_Release(factory);
}

int main(void) {
    init_qpc();
    printf("=== HwQueueBench (Vulkan + D3D12 Submit & Fence Latency) ===\n");
    run_vulkan_bench();
    run_d3d12_bench();
    return 0;
}
