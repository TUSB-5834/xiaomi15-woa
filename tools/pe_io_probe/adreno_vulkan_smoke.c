/* Native ARM64 Vulkan transfer and fence test for the Dada Adreno 830 ICD. */
#define WIN32_LEAN_AND_MEAN
#define VK_NO_PROTOTYPES
#include <windows.h>
#include <bcrypt.h>
#include <vulkan/vk_icd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "adreno-icd-digest.h"

static const uint32_t patterns[] = {0xa830cafeu, 0x35cab17eu};
enum { word_count = 1024, buffer_bytes = word_count * sizeof(uint32_t) };

static DWORD WINAPI watchdog(void *event)
{
    if (WaitForSingleObject(event, 25000) == WAIT_TIMEOUT) {
        static const char message[] = "FAIL=watchdog_timeout milliseconds=25000\r\n";
        DWORD bytes;
        WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), message, sizeof(message) - 1, &bytes, NULL);
        TerminateProcess(GetCurrentProcess(), 4);
    }
    return 0;
}

static HMODULE load_turnip(void)
{
    static wchar_t path[32768];
    DWORD len = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    wchar_t *file = len && len < ARRAYSIZE(path) ? wcsrchr(path, L'\\') : NULL;
    if (!file || wcscpy_s(file + 1, ARRAYSIZE(path) - (file + 1 - path),
                          L"vulkan_freedreno.dll") != 0) {
        puts("FAIL=icd_path");
        return NULL;
    }
    HANDLE handle = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                                FILE_ATTRIBUTE_NORMAL | FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (handle == INVALID_HANDLE_VALUE) {
        printf("FAIL=open_local_icd win32=%lu\n", GetLastError());
        return NULL;
    }

    BCRYPT_ALG_HANDLE alg = NULL;
    BCRYPT_HASH_HANDLE hash = NULL;
    UCHAR block[16384], digest[32];
    HMODULE module = NULL;
    NTSTATUS status = BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0);
    if (status >= 0)
        status = BCryptCreateHash(alg, &hash, NULL, 0, NULL, 0, 0);
    while (status >= 0) {
        DWORD got;
        if (!ReadFile(handle, block, sizeof(block), &got, NULL)) {
            printf("FAIL=read_icd win32=%lu\n", GetLastError());
            goto done;
        }
        if (!got)
            break;
        status = BCryptHashData(hash, block, got, 0);
    }
    if (status >= 0)
        status = BCryptFinishHash(hash, digest, sizeof(digest), 0);
    if (status < 0) {
        printf("FAIL=hash_icd ntstatus=%08lx\n", (unsigned long)status);
        goto done;
    }
    printf("ICD_SHA256=");
    for (size_t i = 0; i < sizeof(digest); ++i)
        printf("%02x", digest[i]);
    putchar('\n');
    if (memcmp(digest, expected_icd_sha256, sizeof(digest))) {
        puts("FAIL=icd_hash_mismatch");
        goto done;
    }
    module = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!module)
        printf("FAIL=load_local_icd win32=%lu\n", GetLastError());
done:
    if (hash) BCryptDestroyHash(hash);
    if (alg) BCryptCloseAlgorithmProvider(alg, 0);
    CloseHandle(handle);
    return module;
}

static int result(const char *name, VkResult value)
{
    printf("CALL=%s VkResult=%d\n", name, (int)value);
    return value == VK_SUCCESS;
}

static VkPhysicalDevice find_adreno(VkInstance instance, PFN_vkEnumeratePhysicalDevices enumerate,
                                    PFN_vkGetPhysicalDeviceProperties2 get_properties)
{
    uint32_t count = 0;
    VkPhysicalDevice selected = VK_NULL_HANDLE;
    if (!result("enumerate_count", enumerate(instance, &count, NULL)))
        return selected;
    printf("PHYSICAL_DEVICE_COUNT=%u\n", count);
    if (!count) return selected;
    VkPhysicalDevice *adapters = calloc(count, sizeof(*adapters));
    if (!adapters) return selected;
    if (result("enumerate_devices", enumerate(instance, &count, adapters))) {
        for (uint32_t i = 0; i < count; ++i) {
            VkPhysicalDeviceDriverProperties driver = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
            VkPhysicalDeviceProperties2 props = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &driver};
            get_properties(adapters[i], &props);
            const VkPhysicalDeviceProperties *p = &props.properties;
            printf("GPU=%u vendor=%04x device=%08x type=%d driverID=%d api=%u.%u.%u"
                   " name=%s driver=%s driverVersion=%u\n", i, p->vendorID, p->deviceID,
                   (int)p->deviceType, (int)driver.driverID, VK_API_VERSION_MAJOR(p->apiVersion),
                   VK_API_VERSION_MINOR(p->apiVersion), VK_API_VERSION_PATCH(p->apiVersion),
                   p->deviceName, driver.driverName, p->driverVersion);
            if (p->vendorID == 0x5143 && p->deviceID == 0x44050001 &&
                p->deviceType == VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU &&
                driver.driverID == VK_DRIVER_ID_MESA_TURNIP)
                selected = adapters[i];
        }
    }
    free(adapters);
    return selected;
}

static uint32_t transfer_family(VkPhysicalDevice adapter, PFN_vkGetPhysicalDeviceQueueFamilyProperties get)
{
    uint32_t count = 0, selected = UINT32_MAX;
    get(adapter, &count, NULL);
    VkQueueFamilyProperties *queues = calloc(count, sizeof(*queues));
    if (!queues) return selected;
    get(adapter, &count, queues);
    for (uint32_t i = 0; i < count; ++i) {
        if (queues[i].queueCount && (queues[i].queueFlags &
            (VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT | VK_QUEUE_TRANSFER_BIT))) {
            selected = i;
            printf("QUEUE_FAMILY=%u flags=0x%x\n", i, queues[i].queueFlags);
            break;
        }
    }
    free(queues);
    return selected;
}

#define INSTANCE_FUNCTIONS(X) X(DestroyInstance) X(EnumeratePhysicalDevices) \
    X(GetPhysicalDeviceProperties2) X(GetPhysicalDeviceQueueFamilyProperties) \
    X(GetPhysicalDeviceMemoryProperties) X(CreateDevice) X(GetDeviceProcAddr)
#define DEVICE_FUNCTIONS(X) X(DestroyDevice) X(GetDeviceQueue) X(CreateBuffer) X(DestroyBuffer) \
    X(GetBufferMemoryRequirements) X(AllocateMemory) X(FreeMemory) X(BindBufferMemory) X(MapMemory) \
    X(UnmapMemory) X(FlushMappedMemoryRanges) X(InvalidateMappedMemoryRanges) X(CreateCommandPool) \
    X(DestroyCommandPool) X(AllocateCommandBuffers) X(BeginCommandBuffer) X(CmdFillBuffer) \
    X(CmdPipelineBarrier) X(EndCommandBuffer) X(CreateFence) X(DestroyFence) X(GetFenceStatus) \
    X(QueueSubmit) X(WaitForFences)

static int transfer(VkInstance instance, PFN_vk_icdGetInstanceProcAddr gipa)
{
#define DECLARE(name) PFN_vk##name name;
    struct { INSTANCE_FUNCTIONS(DECLARE) DEVICE_FUNCTIONS(DECLARE) } vk = {0};
#undef DECLARE
    VkDevice device = VK_NULL_HANDLE;
    VkBuffer buffer = VK_NULL_HANDLE;
    VkDeviceMemory memory = VK_NULL_HANDLE;
    VkCommandPool pool = VK_NULL_HANDLE;
    VkFence fence = VK_NULL_HANDLE;
    void *mapped = NULL;
    int code = 1;
#define RESOLVE_INSTANCE(name) \
    vk.name = (PFN_vk##name)gipa(instance, "vk" #name); \
    if (!vk.name) { puts("FAIL=missing_vk" #name); goto done; }
    INSTANCE_FUNCTIONS(RESOLVE_INSTANCE)
#undef RESOLVE_INSTANCE
    VkPhysicalDevice adapter = find_adreno(instance, vk.EnumeratePhysicalDevices, vk.GetPhysicalDeviceProperties2);
    if (!adapter) {
        puts("FAIL=no_matching_adreno_830");
        code = 2;
        goto done;
    }
    uint32_t family = transfer_family(adapter, vk.GetPhysicalDeviceQueueFamilyProperties);
    if (family == UINT32_MAX) { puts("FAIL=no_transfer_queue"); goto done; }
    VkPhysicalDeviceMemoryProperties heap;
    vk.GetPhysicalDeviceMemoryProperties(adapter, &heap);
    float priority = 1.0f;
    VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qi.queueFamilyIndex = family; qi.queueCount = 1; qi.pQueuePriorities = &priority;
    VkDeviceCreateInfo di = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    di.queueCreateInfoCount = 1; di.pQueueCreateInfos = &qi;
    if (!result("vkCreateDevice", vk.CreateDevice(adapter, &di, NULL, &device))) goto done;
#define RESOLVE_DEVICE(name) \
    vk.name = (PFN_vk##name)vk.GetDeviceProcAddr(device, "vk" #name); \
    if (!vk.name) { puts("FAIL=missing_vk" #name); goto done; }
    DEVICE_FUNCTIONS(RESOLVE_DEVICE)
#undef RESOLVE_DEVICE
    VkQueue queue;
    vk.GetDeviceQueue(device, family, 0, &queue);
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    bi.size = buffer_bytes; bi.usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    bi.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    if (!result("vkCreateBuffer", vk.CreateBuffer(device, &bi, NULL, &buffer))) goto done;
    VkMemoryRequirements req;
    vk.GetBufferMemoryRequirements(device, buffer, &req);
    uint32_t type = UINT32_MAX;
    for (uint32_t i = 0; i < heap.memoryTypeCount; ++i) {
        VkMemoryPropertyFlags flags = heap.memoryTypes[i].propertyFlags;
        if ((req.memoryTypeBits & (1u << i)) && (flags & VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT)) {
            type = i;
            if (flags & VK_MEMORY_PROPERTY_HOST_COHERENT_BIT) break;
        }
    }
    if (type == UINT32_MAX) { puts("FAIL=no_host_visible_memory"); goto done; }
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    ai.allocationSize = req.size; ai.memoryTypeIndex = type;
    if (!result("vkAllocateMemory", vk.AllocateMemory(device, &ai, NULL, &memory)) ||
        !result("vkBindBufferMemory", vk.BindBufferMemory(device, buffer, memory, 0)) ||
        !result("vkMapMemory", vk.MapMemory(device, memory, 0, VK_WHOLE_SIZE, 0, &mapped))) goto done;
    memset(mapped, 0x5c, buffer_bytes);
    VkMappedMemoryRange range = {VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE};
    range.memory = memory; range.size = VK_WHOLE_SIZE;
    VkBool32 coherent = heap.memoryTypes[type].propertyFlags & VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    if (!coherent && !result("vkFlushMappedMemoryRanges", vk.FlushMappedMemoryRanges(device, 1, &range))) goto done;

    VkCommandPoolCreateInfo pi = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    pi.queueFamilyIndex = family;
    if (!result("vkCreateCommandPool", vk.CreateCommandPool(device, &pi, NULL, &pool))) goto done;
    VkCommandBufferAllocateInfo ci = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    ci.commandPool = pool; ci.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY; ci.commandBufferCount = 1;
    VkCommandBuffer cmd;
    if (!result("vkAllocateCommandBuffers", vk.AllocateCommandBuffers(device, &ci, &cmd))) goto done;
    VkCommandBufferBeginInfo begin = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
    if (!result("vkBeginCommandBuffer", vk.BeginCommandBuffer(cmd, &begin))) goto done;
    vk.CmdFillBuffer(cmd, buffer, 0, buffer_bytes / 2, patterns[0]);
    vk.CmdFillBuffer(cmd, buffer, buffer_bytes / 2, buffer_bytes / 2, patterns[1]);
    VkBufferMemoryBarrier barrier = {VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
    barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; barrier.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
    barrier.srcQueueFamilyIndex = barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    barrier.buffer = buffer; barrier.size = VK_WHOLE_SIZE;
    vk.CmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                          0, 0, NULL, 1, &barrier, 0, NULL);
    if (!result("vkEndCommandBuffer", vk.EndCommandBuffer(cmd))) goto done;
    VkFenceCreateInfo fi = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    if (!result("vkCreateFence", vk.CreateFence(device, &fi, NULL, &fence))) goto done;
    VkResult before = vk.GetFenceStatus(device, fence);
    printf("FENCE_BEFORE=%d\n", (int)before);
    if (before != VK_NOT_READY) goto done;
    VkSubmitInfo submit = {VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1; submit.pCommandBuffers = &cmd;
    puts("QUEUE_SUBMIT_BEGIN");
    if (!result("vkQueueSubmit", vk.QueueSubmit(queue, 1, &submit, fence))) goto done;
    VkResult wait = vk.WaitForFences(device, 1, &fence, VK_TRUE, UINT64_C(5000000000));
    if (!result("vkWaitForFences", wait)) {
        if (wait != VK_ERROR_DEVICE_LOST) {
            /* The command may still own these objects. End just this process. */
            puts(wait == VK_TIMEOUT ? "FAIL=fence_timeout" : "FAIL=fence_unsignaled");
            TerminateProcess(GetCurrentProcess(), 4);
        }
        goto done;
    }
    if (!result("vkGetFenceStatus_after", vk.GetFenceStatus(device, fence))) goto done;
    if (!coherent && !result("vkInvalidateMappedMemoryRanges", vk.InvalidateMappedMemoryRanges(device, 1, &range))) goto done;
    const uint32_t *words = mapped;
    printf("READBACK first=0x%08x last=0x%08x words=%d\n", words[0], words[word_count - 1], word_count);
    for (size_t i = 0; i < word_count; ++i) {
        uint32_t expected = patterns[i >= word_count / 2];
        if (words[i] != expected) {
            printf("FAIL=readback_mismatch index=%zu expected=0x%08x actual=0x%08x\n", i, expected, words[i]);
            goto done;
        }
    }
    puts("PASS=adreno830_gpu_transfer_fence_readback");
    code = 0;
done:
    if (fence) vk.DestroyFence(device, fence, NULL);
    if (pool) vk.DestroyCommandPool(device, pool, NULL);
    if (mapped) vk.UnmapMemory(device, memory);
    if (buffer) vk.DestroyBuffer(device, buffer, NULL);
    if (memory) vk.FreeMemory(device, memory, NULL);
    if (device && vk.DestroyDevice) vk.DestroyDevice(device, NULL);
    if (vk.DestroyInstance) vk.DestroyInstance(instance, NULL);
    return code;
}

static int run(void)
{
    HMODULE module = load_turnip();
    if (!module) return 1;
    PFN_vk_icdGetInstanceProcAddr gipa = (PFN_vk_icdGetInstanceProcAddr)(void *)GetProcAddress(module, "vk_icdGetInstanceProcAddr");
    PFN_vk_icdNegotiateLoaderICDInterfaceVersion negotiate =
        (PFN_vk_icdNegotiateLoaderICDInterfaceVersion)(void *)GetProcAddress(module, "vk_icdNegotiateLoaderICDInterfaceVersion");
    uint32_t version = CURRENT_LOADER_ICD_INTERFACE_VERSION;
    int code = 1;
    if (!gipa || !negotiate) { puts("FAIL=missing_icd_entry"); goto finish; }
    if (!result("vk_icdNegotiateLoaderICDInterfaceVersion", negotiate(&version))) goto finish;
    printf("LOADER_INTERFACE=%u\n", version);
    PFN_vkCreateInstance create = (PFN_vkCreateInstance)gipa(VK_NULL_HANDLE, "vkCreateInstance");
    if (!create) { puts("FAIL=missing_vkCreateInstance"); goto finish; }
    VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.pApplicationName = "Dada Vulkan transfer"; app.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo ci = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo = &app;
    VkInstance instance = VK_NULL_HANDLE;
    if (result("vkCreateInstance", create(&ci, NULL, &instance))) code = transfer(instance, gipa);
finish:
    FreeLibrary(module);
    return code;
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    HANDLE done = CreateEventW(NULL, TRUE, FALSE, NULL);
    HANDLE thread = done ? CreateThread(NULL, 0, watchdog, done, 0, NULL) : NULL;
    if (!thread) { puts("FAIL=watchdog_start"); if (done) CloseHandle(done); return 1; }
    int code = run();
    SetEvent(done);
    WaitForSingleObject(thread, INFINITE);
    CloseHandle(thread);
    CloseHandle(done);
    printf("EXIT=%d\n", code);
    return code;
}
