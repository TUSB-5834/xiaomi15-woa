/*
 * DirectMLProbe.exe — Standalone ARM64 DirectML verification probe for SM8750 (Adreno 830).
 *
 * Enumerates the Qualcomm DXGI adapter (VendorId == 0x5143), creates an ID3D12Device
 * (D3D_FEATURE_LEVEL_12_0) and IDMLDevice (DMLCreateDevice), then compiles, executes,
 * reads back, and CPU-verifies:
 *   1) Conv2D (DML_OPERATOR_CONVOLUTION, 1x16x16x16 * 16x16x3x3, FP32)
 *   2) MatMul / GEMM (DML_OPERATOR_GEMM, 64x64, FP32)
 *   3) ElementWise (DML_OPERATOR_ELEMENT_WISE_ADD, 1x16x16x16, FP32)
 *
 * Exits 0 only if all 3 operators succeed with max_abs_err < 1e-4.
 */

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <dxgi1_4.h>
#include <d3d12.h>
#include <DirectML.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vector>

template <typename T>
class ComPtr {
public:
    ComPtr() : ptr_(nullptr) {}
    ~ComPtr() { Reset(); }
    ComPtr(const ComPtr&) = delete;
    ComPtr& operator=(const ComPtr&) = delete;
    ComPtr(ComPtr&& other) noexcept : ptr_(other.ptr_) { other.ptr_ = nullptr; }
    ComPtr& operator=(ComPtr&& other) noexcept {
        if (this != &other) {
            Reset();
            ptr_ = other.ptr_;
            other.ptr_ = nullptr;
        }
        return *this;
    }

    T* Get() const { return ptr_; }
    T* operator->() const { return ptr_; }
    T** GetAddressOf() { Reset(); return &ptr_; }
    void** GetVoidAddressOf() { Reset(); return reinterpret_cast<void**>(&ptr_); }
    void Reset() {
        if (ptr_) {
            ptr_->Release();
            ptr_ = nullptr;
        }
    }

private:
    T* ptr_;
};

static uint64_t AlignUp(uint64_t val, uint64_t align) {
    return (val + align - 1ULL) & ~(align - 1ULL);
}

struct DmlContext {
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12GraphicsCommandList> cmdList;
    ComPtr<ID3D12Fence> fence;
    HANDLE fenceEvent = nullptr;
    uint64_t fenceValue = 0;
    ComPtr<IDMLDevice> dmlDevice;
    ComPtr<IDMLCommandRecorder> recorder;
    ComPtr<IDMLOperatorInitializer> initializer;

    ~DmlContext() {
        if (fenceEvent) {
            CloseHandle(fenceEvent);
            fenceEvent = nullptr;
        }
    }

    bool WaitForGpu() {
        fenceValue++;
        HRESULT hr = queue->Signal(fence.Get(), fenceValue);
        if (FAILED(hr)) {
            printf("[FAIL] ID3D12CommandQueue::Signal failed: 0x%08lX\n", (unsigned long)hr);
            return false;
        }
        if (fence->GetCompletedValue() < fenceValue) {
            hr = fence->SetEventOnCompletion(fenceValue, fenceEvent);
            if (FAILED(hr)) {
                printf("[FAIL] ID3D12Fence::SetEventOnCompletion failed: 0x%08lX\n", (unsigned long)hr);
                return false;
            }
            DWORD waitRes = WaitForSingleObject(fenceEvent, 15000);
            if (waitRes != WAIT_OBJECT_0) {
                printf("[FAIL] WaitForSingleObject timeout/error: %lu\n", (unsigned long)waitRes);
                return false;
            }
        }
        return true;
    }
};

static bool CreateBuffer(
    ID3D12Device* dev,
    uint64_t sizeBytes,
    D3D12_HEAP_TYPE heapType,
    D3D12_RESOURCE_FLAGS flags,
    D3D12_RESOURCE_STATES initialState,
    ComPtr<ID3D12Resource>& outRes)
{
    D3D12_HEAP_PROPERTIES heapProps = {};
    heapProps.Type = heapType;
    heapProps.CPUPageProperty = D3D12_CPU_PAGE_PROPERTY_UNKNOWN;
    heapProps.MemoryPoolPreference = D3D12_MEMORY_POOL_UNKNOWN;
    heapProps.CreationNodeMask = 1;
    heapProps.VisibleNodeMask = 1;

    D3D12_RESOURCE_DESC desc = {};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Alignment = 0;
    desc.Width = AlignUp(sizeBytes, 256);
    desc.Height = 1;
    desc.DepthOrArraySize = 1;
    desc.MipLevels = 1;
    desc.Format = DXGI_FORMAT_UNKNOWN;
    desc.SampleDesc.Count = 1;
    desc.SampleDesc.Quality = 0;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    desc.Flags = flags;

    HRESULT hr = dev->CreateCommittedResource(
        &heapProps,
        D3D12_HEAP_FLAG_NONE,
        &desc,
        initialState,
        nullptr,
        IID_PPV_ARGS(outRes.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommittedResource(heap=%d, size=%llu) failed: 0x%08lX\n",
               (int)heapType, (unsigned long long)desc.Width, (unsigned long)hr);
        return false;
    }
    return true;
}

static DML_EXECUTION_FLAGS g_execFlags = DML_EXECUTION_FLAG_NONE;

static bool ExecuteCompiledDmlOp(
    DmlContext& ctx,
    const char* name,
    const DML_OPERATOR_DESC& opDesc,
    const std::vector<const std::vector<float>*>& inputs,
    size_t outputCount,
    std::vector<float>& outputData)
{
    ComPtr<IDMLOperator> dmlOp;
    HRESULT hr = ctx.dmlDevice->CreateOperator(&opDesc, IID_PPV_ARGS(dmlOp.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] %s: IDMLDevice::CreateOperator failed: 0x%08lX (RemovedReason=0x%08lX)\n",
               name, (unsigned long)hr, (unsigned long)ctx.device->GetDeviceRemovedReason());
        return false;
    }

    ComPtr<IDMLCompiledOperator> compiledOp;
    hr = ctx.dmlDevice->CompileOperator(
        dmlOp.Get(),
        g_execFlags,
        IID_PPV_ARGS(compiledOp.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] %s: IDMLDevice::CompileOperator failed: 0x%08lX (RemovedReason=0x%08lX)\n",
               name, (unsigned long)hr, (unsigned long)ctx.device->GetDeviceRemovedReason());
        return false;
    }

    IDMLCompiledOperator* opsToInit[] = { compiledOp.Get() };
    hr = ctx.initializer->Reset(1, opsToInit);
    if (FAILED(hr)) {
        printf("[FAIL] %s: IDMLOperatorInitializer::Reset failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }

    DML_BINDING_PROPERTIES initProps = ctx.initializer->GetBindingProperties();
    DML_BINDING_PROPERTIES execProps = compiledOp->GetBindingProperties();

    UINT descCount = initProps.RequiredDescriptorCount;
    if (execProps.RequiredDescriptorCount > descCount) {
        descCount = execProps.RequiredDescriptorCount;
    }
    if (descCount == 0) descCount = 1;

    D3D12_DESCRIPTOR_HEAP_DESC heapDesc = {};
    heapDesc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    heapDesc.NumDescriptors = descCount;
    heapDesc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
    ComPtr<ID3D12DescriptorHeap> descHeap;
    hr = ctx.device->CreateDescriptorHeap(&heapDesc, IID_PPV_ARGS(descHeap.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] %s: CreateDescriptorHeap failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }

    // Allocate GPU buffers for inputs, output, temporary, persistent
    std::vector<ComPtr<ID3D12Resource>> inputDefault(inputs.size());
    std::vector<ComPtr<ID3D12Resource>> inputUpload(inputs.size());
    for (size_t i = 0; i < inputs.size(); ++i) {
        if (!inputs[i]) continue;
        uint64_t bytes = (uint64_t)inputs[i]->size() * sizeof(float);
        if (!CreateBuffer(ctx.device.Get(), bytes, D3D12_HEAP_TYPE_DEFAULT,
                          D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                          D3D12_RESOURCE_STATE_COPY_DEST, inputDefault[i])) {
            return false;
        }
        if (!CreateBuffer(ctx.device.Get(), bytes, D3D12_HEAP_TYPE_UPLOAD,
                          D3D12_RESOURCE_FLAG_NONE,
                          D3D12_RESOURCE_STATE_GENERIC_READ, inputUpload[i])) {
            return false;
        }
        void* mapped = nullptr;
        hr = inputUpload[i]->Map(0, nullptr, &mapped);
        if (FAILED(hr)) {
            printf("[FAIL] %s: Map upload buffer failed: 0x%08lX\n", name, (unsigned long)hr);
            return false;
        }
        memcpy(mapped, inputs[i]->data(), (size_t)bytes);
        inputUpload[i]->Unmap(0, nullptr);
    }

    uint64_t outBytes = (uint64_t)outputCount * sizeof(float);
    ComPtr<ID3D12Resource> outputDefault;
    ComPtr<ID3D12Resource> outputReadback;
    if (!CreateBuffer(ctx.device.Get(), outBytes, D3D12_HEAP_TYPE_DEFAULT,
                      D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                      D3D12_RESOURCE_STATE_UNORDERED_ACCESS, outputDefault)) {
        return false;
    }
    if (!CreateBuffer(ctx.device.Get(), outBytes, D3D12_HEAP_TYPE_READBACK,
                      D3D12_RESOURCE_FLAG_NONE,
                      D3D12_RESOURCE_STATE_COPY_DEST, outputReadback)) {
        return false;
    }

    uint64_t tempSize = initProps.TemporaryResourceSize;
    if (execProps.TemporaryResourceSize > tempSize) {
        tempSize = execProps.TemporaryResourceSize;
    }
    ComPtr<ID3D12Resource> tempRes;
    if (tempSize > 0) {
        if (!CreateBuffer(ctx.device.Get(), tempSize, D3D12_HEAP_TYPE_DEFAULT,
                          D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                          D3D12_RESOURCE_STATE_UNORDERED_ACCESS, tempRes)) {
            return false;
        }
    }

    ComPtr<ID3D12Resource> persistentRes;
    if (execProps.PersistentResourceSize > 0) {
        if (!CreateBuffer(ctx.device.Get(), execProps.PersistentResourceSize, D3D12_HEAP_TYPE_DEFAULT,
                          D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,
                          D3D12_RESOURCE_STATE_UNORDERED_ACCESS, persistentRes)) {
            return false;
        }
    }

    // Step 1: Initialize operator
    hr = ctx.alloc->Reset();
    if (SUCCEEDED(hr)) hr = ctx.cmdList->Reset(ctx.alloc.Get(), nullptr);
    if (FAILED(hr)) {
        printf("[FAIL] %s: CommandList reset (init) failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }

    ID3D12DescriptorHeap* heaps[] = { descHeap.Get() };
    ctx.cmdList->SetDescriptorHeaps(1, heaps);

    DML_BINDING_TABLE_DESC initTableDesc = {};
    initTableDesc.Dispatchable = ctx.initializer.Get();
    initTableDesc.CPUDescriptorHandle = descHeap->GetCPUDescriptorHandleForHeapStart();
    initTableDesc.GPUDescriptorHandle = descHeap->GetGPUDescriptorHandleForHeapStart();
    initTableDesc.SizeInDescriptors = initProps.RequiredDescriptorCount;

    ComPtr<IDMLBindingTable> bindingTable;
    hr = ctx.dmlDevice->CreateBindingTable(&initTableDesc, IID_PPV_ARGS(bindingTable.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] %s: CreateBindingTable (init) failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }

    DML_BINDING_DESC noneBinding = { DML_BINDING_TYPE_NONE, nullptr };
    bindingTable->BindInputs(0, nullptr);
    if (initProps.TemporaryResourceSize > 0) {
        DML_BUFFER_BINDING tempBinding = { tempRes.Get(), 0, initProps.TemporaryResourceSize };
        DML_BINDING_DESC desc = { DML_BINDING_TYPE_BUFFER, &tempBinding };
        bindingTable->BindTemporaryResource(&desc);
    }
    if (execProps.PersistentResourceSize > 0) {
        DML_BUFFER_BINDING persistBinding = { persistentRes.Get(), 0, execProps.PersistentResourceSize };
        DML_BINDING_DESC desc = { DML_BINDING_TYPE_BUFFER, &persistBinding };
        bindingTable->BindOutputs(1, &desc);
    } else {
        bindingTable->BindOutputs(1, &noneBinding);
    }

    ctx.recorder->RecordDispatch(ctx.cmdList.Get(), ctx.initializer.Get(), bindingTable.Get());

    // Upload input buffers during init batch
    for (size_t i = 0; i < inputs.size(); ++i) {
        if (!inputs[i]) continue;
        uint64_t bytes = (uint64_t)inputs[i]->size() * sizeof(float);
        ctx.cmdList->CopyBufferRegion(inputDefault[i].Get(), 0, inputUpload[i].Get(), 0, AlignUp(bytes, 4));
        D3D12_RESOURCE_BARRIER b = {};
        b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition.pResource = inputDefault[i].Get();
        b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        b.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
        b.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        ctx.cmdList->ResourceBarrier(1, &b);
    }

    D3D12_RESOURCE_BARRIER uavBarrier = {};
    uavBarrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    uavBarrier.UAV.pResource = nullptr;
    ctx.cmdList->ResourceBarrier(1, &uavBarrier);

    hr = ctx.cmdList->Close();
    if (FAILED(hr)) {
        printf("[FAIL] %s: CommandList close (init) failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }
    ID3D12CommandList* initLists[] = { ctx.cmdList.Get() };
    ctx.queue->ExecuteCommandLists(1, initLists);
    if (!ctx.WaitForGpu()) return false;

    // Step 2: Execute compiled operator
    hr = ctx.alloc->Reset();
    if (SUCCEEDED(hr)) hr = ctx.cmdList->Reset(ctx.alloc.Get(), nullptr);
    if (FAILED(hr)) {
        printf("[FAIL] %s: CommandList reset (exec) failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }

    ctx.cmdList->SetDescriptorHeaps(1, heaps);

    DML_BINDING_TABLE_DESC execTableDesc = {};
    execTableDesc.Dispatchable = compiledOp.Get();
    execTableDesc.CPUDescriptorHandle = descHeap->GetCPUDescriptorHandleForHeapStart();
    execTableDesc.GPUDescriptorHandle = descHeap->GetGPUDescriptorHandleForHeapStart();
    execTableDesc.SizeInDescriptors = execProps.RequiredDescriptorCount;

    hr = bindingTable->Reset(&execTableDesc);
    if (FAILED(hr)) {
        printf("[FAIL] %s: IDMLBindingTable::Reset (exec) failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }

    std::vector<DML_BUFFER_BINDING> inBufBindings(inputs.size());
    std::vector<DML_BINDING_DESC> inBindings(inputs.size());
    for (size_t i = 0; i < inputs.size(); ++i) {
        if (!inputs[i]) {
            inBindings[i].Type = DML_BINDING_TYPE_NONE;
            inBindings[i].Desc = nullptr;
        } else {
            inBufBindings[i].Buffer = inputDefault[i].Get();
            inBufBindings[i].Offset = 0;
            inBufBindings[i].SizeInBytes = AlignUp((uint64_t)inputs[i]->size() * sizeof(float), 16);
            inBindings[i].Type = DML_BINDING_TYPE_BUFFER;
            inBindings[i].Desc = &inBufBindings[i];
        }
    }
    bindingTable->BindInputs((UINT)inBindings.size(), inBindings.data());

    DML_BUFFER_BINDING outBufBinding = { outputDefault.Get(), 0, AlignUp(outBytes, 16) };
    DML_BINDING_DESC outBinding = { DML_BINDING_TYPE_BUFFER, &outBufBinding };
    bindingTable->BindOutputs(1, &outBinding);

    if (execProps.TemporaryResourceSize > 0) {
        DML_BUFFER_BINDING tempBinding = { tempRes.Get(), 0, execProps.TemporaryResourceSize };
        DML_BINDING_DESC desc = { DML_BINDING_TYPE_BUFFER, &tempBinding };
        bindingTable->BindTemporaryResource(&desc);
    }
    if (execProps.PersistentResourceSize > 0) {
        DML_BUFFER_BINDING persistBinding = { persistentRes.Get(), 0, execProps.PersistentResourceSize };
        DML_BINDING_DESC desc = { DML_BINDING_TYPE_BUFFER, &persistBinding };
        bindingTable->BindPersistentResource(&desc);
    }

    ctx.recorder->RecordDispatch(ctx.cmdList.Get(), compiledOp.Get(), bindingTable.Get());

    D3D12_RESOURCE_BARRIER outBarrier[2] = {};
    outBarrier[0].Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    outBarrier[0].UAV.pResource = outputDefault.Get();
    outBarrier[1].Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    outBarrier[1].Transition.pResource = outputDefault.Get();
    outBarrier[1].Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    outBarrier[1].Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    outBarrier[1].Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    ctx.cmdList->ResourceBarrier(2, outBarrier);

    ctx.cmdList->CopyBufferRegion(outputReadback.Get(), 0, outputDefault.Get(), 0, AlignUp(outBytes, 4));

    hr = ctx.cmdList->Close();
    if (FAILED(hr)) {
        printf("[FAIL] %s: CommandList close (exec) failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }
    ID3D12CommandList* execLists[] = { ctx.cmdList.Get() };
    ctx.queue->ExecuteCommandLists(1, execLists);
    if (!ctx.WaitForGpu()) return false;

    void* rbPtr = nullptr;
    D3D12_RANGE readRange = { 0, (SIZE_T)outBytes };
    hr = outputReadback->Map(0, &readRange, &rbPtr);
    if (FAILED(hr)) {
        printf("[FAIL] %s: Readback Map failed: 0x%08lX\n", name, (unsigned long)hr);
        return false;
    }
    outputData.resize(outputCount);
    memcpy(outputData.data(), rbPtr, (size_t)outBytes);
    D3D12_RANGE emptyRange = { 0, 0 };
    outputReadback->Unmap(0, &emptyRange);
    return true;
}

static bool VerifyResult(const char* name, const std::vector<float>& got, const std::vector<float>& expected, float tol) {
    if (got.size() != expected.size()) {
        printf("[FAIL] %s: size mismatch %zu vs %zu\n", name, got.size(), expected.size());
        return false;
    }
    float maxErr = 0.0f;
    size_t maxIdx = 0;
    for (size_t i = 0; i < got.size(); ++i) {
        float err = fabsf(got[i] - expected[i]);
        if (isnan(got[i]) || err > maxErr) {
            maxErr = err;
            maxIdx = i;
        }
        if (isnan(got[i])) {
            printf("[FAIL] %s: NaN at index %zu (expected %.6f)\n", name, i, expected[i]);
            return false;
        }
    }
    bool ok = (maxErr < tol);
    printf("[%s] %s: count=%zu max_abs_err=%.8g (idx=%zu got=%.6f expected=%.6f, tol=%.1e)\n",
           ok ? "PASS" : "FAIL", name, got.size(), maxErr, maxIdx, got[maxIdx], expected[maxIdx], tol);
    return ok;
}

static bool TestConv2D(DmlContext& ctx) {
    const UINT N = 1, C = 16, H = 16, W = 16;
    const UINT K = 16, KH = 3, KW = 3;
    const UINT inSizes[4] = { N, C, H, W };
    const UINT filtSizes[4] = { K, C, KH, KW };
    const UINT outSizes[4] = { N, K, H, W };
    const UINT strides[2] = { 1, 1 };
    const UINT dilations[2] = { 1, 1 };
    const UINT startPad[2] = { 1, 1 };
    const UINT endPad[2] = { 1, 1 };
    const UINT outPad[2] = { 0, 0 };

    const size_t inCount = (size_t)N * C * H * W;
    const size_t filtCount = (size_t)K * C * KH * KW;
    const size_t outCount = (size_t)N * K * H * W;

    std::vector<float> input(inCount), filter(filtCount), expected(outCount, 0.0f), got;
    for (size_t i = 0; i < inCount; ++i) {
        input[i] = (float)((int)(i % 17) - 8) * 0.125f;
    }
    for (size_t i = 0; i < filtCount; ++i) {
        filter[i] = (float)((int)((i * 5 + 3) % 13) - 6) * 0.0625f;
    }

    for (UINT k = 0; k < K; ++k) {
        for (UINT oh = 0; oh < H; ++oh) {
            for (UINT ow = 0; ow < W; ++ow) {
                float acc = 0.0f;
                for (UINT c = 0; c < C; ++c) {
                    for (UINT kh = 0; kh < KH; ++kh) {
                        int ih = (int)oh + (int)kh - 1;
                        if (ih < 0 || ih >= (int)H) continue;
                        for (UINT kw = 0; kw < KW; ++kw) {
                            int iw = (int)ow + (int)kw - 1;
                            if (iw < 0 || iw >= (int)W) continue;
                            float iv = input[((c * H + (UINT)ih) * W) + (UINT)iw];
                            float fv = filter[(((k * C + c) * KH + kh) * KW) + kw];
                            acc += iv * fv;
                        }
                    }
                }
                expected[((k * H + oh) * W) + ow] = acc;
            }
        }
    }

    DML_BUFFER_TENSOR_DESC inBuf = {};
    inBuf.DataType = DML_TENSOR_DATA_TYPE_FLOAT32;
    inBuf.DimensionCount = 4;
    inBuf.Sizes = inSizes;
    inBuf.TotalTensorSizeInBytes = AlignUp((uint64_t)inCount * sizeof(float), 16);

    DML_BUFFER_TENSOR_DESC filtBuf = {};
    filtBuf.DataType = DML_TENSOR_DATA_TYPE_FLOAT32;
    filtBuf.DimensionCount = 4;
    filtBuf.Sizes = filtSizes;
    filtBuf.TotalTensorSizeInBytes = AlignUp((uint64_t)filtCount * sizeof(float), 16);

    DML_BUFFER_TENSOR_DESC outBuf = {};
    outBuf.DataType = DML_TENSOR_DATA_TYPE_FLOAT32;
    outBuf.DimensionCount = 4;
    outBuf.Sizes = outSizes;
    outBuf.TotalTensorSizeInBytes = AlignUp((uint64_t)outCount * sizeof(float), 16);

    DML_TENSOR_DESC inTensor = { DML_TENSOR_TYPE_BUFFER, &inBuf };
    DML_TENSOR_DESC filtTensor = { DML_TENSOR_TYPE_BUFFER, &filtBuf };
    DML_TENSOR_DESC outTensor = { DML_TENSOR_TYPE_BUFFER, &outBuf };

    DML_CONVOLUTION_OPERATOR_DESC convDesc = {};
    convDesc.InputTensor = &inTensor;
    convDesc.FilterTensor = &filtTensor;
    convDesc.BiasTensor = nullptr;
    convDesc.OutputTensor = &outTensor;
    convDesc.Mode = DML_CONVOLUTION_MODE_CROSS_CORRELATION;
    convDesc.Direction = DML_CONVOLUTION_DIRECTION_FORWARD;
    convDesc.DimensionCount = 2;
    convDesc.Strides = strides;
    convDesc.Dilations = dilations;
    convDesc.StartPadding = startPad;
    convDesc.EndPadding = endPad;
    convDesc.OutputPadding = outPad;
    convDesc.GroupCount = 1;
    convDesc.FusedActivation = nullptr;

    DML_OPERATOR_DESC opDesc = { DML_OPERATOR_CONVOLUTION, &convDesc };
    std::vector<const std::vector<float>*> inVecs = { &input, &filter, nullptr };
    if (!ExecuteCompiledDmlOp(ctx, "Conv2D", opDesc, inVecs, outCount, got)) return false;
    return VerifyResult("Conv2D (1x16x16x16 * 16x16x3x3 FP32)", got, expected, 1e-4f);
}

static bool TestGemm(DmlContext& ctx) {
    const UINT M = 64, N = 64, K = 64;
    const UINT sizes[4] = { 1, 1, M, N };
    const size_t count = (size_t)M * N;

    std::vector<float> a(count), b(count), expected(count, 0.0f), got;
    for (size_t i = 0; i < count; ++i) {
        a[i] = (float)((int)((i * 3 + 1) % 11) - 5) * 0.125f;
        b[i] = (float)((int)((i * 7 + 2) % 13) - 6) * 0.125f;
    }
    for (UINT r = 0; r < M; ++r) {
        for (UINT c = 0; c < N; ++c) {
            float acc = 0.0f;
            for (UINT k = 0; k < K; ++k) {
                acc += a[r * K + k] * b[k * N + c];
            }
            expected[r * N + c] = acc;
        }
    }

    DML_BUFFER_TENSOR_DESC bufDesc = {};
    bufDesc.DataType = DML_TENSOR_DATA_TYPE_FLOAT32;
    bufDesc.DimensionCount = 4;
    bufDesc.Sizes = sizes;
    bufDesc.TotalTensorSizeInBytes = AlignUp((uint64_t)count * sizeof(float), 16);

    DML_TENSOR_DESC tensorDesc = { DML_TENSOR_TYPE_BUFFER, &bufDesc };

    DML_GEMM_OPERATOR_DESC gemmDesc = {};
    gemmDesc.ATensor = &tensorDesc;
    gemmDesc.BTensor = &tensorDesc;
    gemmDesc.CTensor = nullptr;
    gemmDesc.OutputTensor = &tensorDesc;
    gemmDesc.TransA = DML_MATRIX_TRANSFORM_NONE;
    gemmDesc.TransB = DML_MATRIX_TRANSFORM_NONE;
    gemmDesc.Alpha = 1.0f;
    gemmDesc.Beta = 0.0f;
    gemmDesc.FusedActivation = nullptr;

    DML_OPERATOR_DESC opDesc = { DML_OPERATOR_GEMM, &gemmDesc };
    std::vector<const std::vector<float>*> inVecs = { &a, &b, nullptr };
    if (!ExecuteCompiledDmlOp(ctx, "GEMM", opDesc, inVecs, count, got)) return false;
    return VerifyResult("MatMul/GEMM (64x64 FP32)", got, expected, 1e-4f);
}

static bool TestElementWiseAdd(DmlContext& ctx) {
    const UINT sizes[4] = { 1, 16, 16, 16 };
    const size_t count = 16u * 16u * 16u;

    std::vector<float> a(count), b(count), expected(count), got;
    for (size_t i = 0; i < count; ++i) {
        a[i] = (float)(i % 97) * 0.25f - 12.0f;
        b[i] = (float)((i * 3) % 53) * 0.125f - 3.0f;
        expected[i] = a[i] + b[i];
    }

    DML_BUFFER_TENSOR_DESC bufDesc = {};
    bufDesc.DataType = DML_TENSOR_DATA_TYPE_FLOAT32;
    bufDesc.DimensionCount = 4;
    bufDesc.Sizes = sizes;
    bufDesc.TotalTensorSizeInBytes = AlignUp((uint64_t)count * sizeof(float), 16);

    DML_TENSOR_DESC tensorDesc = { DML_TENSOR_TYPE_BUFFER, &bufDesc };

    DML_ELEMENT_WISE_ADD_OPERATOR_DESC addDesc = {};
    addDesc.ATensor = &tensorDesc;
    addDesc.BTensor = &tensorDesc;
    addDesc.OutputTensor = &tensorDesc;

    DML_OPERATOR_DESC opDesc = { DML_OPERATOR_ELEMENT_WISE_ADD, &addDesc };
    std::vector<const std::vector<float>*> inVecs = { &a, &b };
    if (!ExecuteCompiledDmlOp(ctx, "ElementWiseAdd", opDesc, inVecs, count, got)) return false;
    return VerifyResult("ElementWiseAdd (1x16x16x16 FP32)", got, expected, 1e-4f);
}

int main(int argc, char** argv) {
    setvbuf(stdout, nullptr, _IONBF, 0);
    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--disable-meta") == 0) {
            g_execFlags = DML_EXECUTION_FLAG_DISABLE_META_COMMANDS;
        }
    }
    printf("=== DirectMLProbe (SM8750 / Adreno 830, execFlags=0x%X) ===\n", (unsigned)g_execFlags);

    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    bool comInit = SUCCEEDED(hr);

    ComPtr<IDXGIFactory4> factory;
    hr = CreateDXGIFactory1(IID_PPV_ARGS(factory.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] CreateDXGIFactory1 failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }

    ComPtr<IDXGIAdapter1> qcomAdapter;
    for (UINT i = 0;; ++i) {
        ComPtr<IDXGIAdapter1> cand;
        if (factory->EnumAdapters1(i, cand.GetAddressOf()) == DXGI_ERROR_NOT_FOUND) break;
        DXGI_ADAPTER_DESC1 desc = {};
        if (SUCCEEDED(cand->GetDesc1(&desc))) {
            printf("DXGI Adapter %u: Description=\"%ls\" VendorId=0x%04X DeviceId=0x%04X SubSysId=0x%08X Flags=0x%X\n",
                   i, desc.Description, desc.VendorId, desc.DeviceId, desc.SubSysId, desc.Flags);
            if ((desc.VendorId == 0x4D4F4351u || desc.VendorId == 0x5143u) && !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) && !qcomAdapter.Get()) {
                qcomAdapter = std::move(cand);
            }
        }
    }

    if (!qcomAdapter.Get()) {
        printf("[FAIL] No Qualcomm DXGI hardware adapter (VendorId == 0x4D4F4351 or 0x5143) found.\n");
        if (comInit) CoUninitialize();
        return 1;
    }

    DmlContext ctx;
    hr = D3D12CreateDevice(qcomAdapter.Get(), D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(ctx.device.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] D3D12CreateDevice(FL_12_0) failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }
    printf("[OK] ID3D12Device created (D3D_FEATURE_LEVEL_12_0)\n");

    hr = DMLCreateDevice(ctx.device.Get(), DML_CREATE_DEVICE_FLAG_NONE, IID_PPV_ARGS(ctx.dmlDevice.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] DMLCreateDevice failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }
    printf("[OK] IDMLDevice created via DMLCreateDevice (qcdxdml=%p qcdxdml_qcom=%p)\n",
           (void*)GetModuleHandleW(L"qcdxdmlarm64x.dll"),
           (void*)GetModuleHandleW(L"qcdxdmlarm64x_qcom.dll"));

    D3D12_COMMAND_QUEUE_DESC qDesc = {};
    qDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    qDesc.Priority = D3D12_COMMAND_QUEUE_PRIORITY_NORMAL;
    qDesc.Flags = D3D12_COMMAND_QUEUE_FLAG_NONE;
    hr = ctx.device->CreateCommandQueue(&qDesc, IID_PPV_ARGS(ctx.queue.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommandQueue failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }

    hr = ctx.device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(ctx.alloc.GetAddressOf()));
    if (SUCCEEDED(hr)) {
        hr = ctx.device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, ctx.alloc.Get(), nullptr,
                                            IID_PPV_ARGS(ctx.cmdList.GetAddressOf()));
    }
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommandAllocator/List failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }
    ctx.cmdList->Close();

    hr = ctx.device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(ctx.fence.GetAddressOf()));
    if (FAILED(hr)) {
        printf("[FAIL] CreateFence failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }
    ctx.fenceEvent = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!ctx.fenceEvent) {
        printf("[FAIL] CreateEventW failed: %lu\n", (unsigned long)GetLastError());
        if (comInit) CoUninitialize();
        return 1;
    }

    hr = ctx.dmlDevice->CreateCommandRecorder(IID_PPV_ARGS(ctx.recorder.GetAddressOf()));
    if (SUCCEEDED(hr)) {
        hr = ctx.dmlDevice->CreateOperatorInitializer(0, nullptr, IID_PPV_ARGS(ctx.initializer.GetAddressOf()));
    }
    if (FAILED(hr)) {
        printf("[FAIL] CreateCommandRecorder/CreateOperatorInitializer failed: 0x%08lX\n", (unsigned long)hr);
        if (comInit) CoUninitialize();
        return 1;
    }

    bool okConv = TestConv2D(ctx);
    bool okGemm = TestGemm(ctx);
    bool okElem = TestElementWiseAdd(ctx);

    if (comInit) CoUninitialize();

    if (okConv && okGemm && okElem) {
        printf("[SUCCESS] All 3 DirectML operator classes passed.\n");
        return 0;
    }
    printf("[FAILURE] One or more DirectML operator classes failed.\n");
    return 1;
}
