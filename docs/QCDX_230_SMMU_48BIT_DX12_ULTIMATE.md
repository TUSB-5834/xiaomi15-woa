# qcdxkm8750 32.0.8750.230：48-bit 4 级 SMMUv2 页表与完整 DirectX 12 Ultimate（FL 12_2 + DXR 1.1）

日期：2026-12-16  
设备：Xiaomi 15 (`dada`, SM8750-AB, Adreno 830 R1 `0x70D500` / `0xD5000014`, WDDM 3.2, Windows 11 ARM64 `26300.9974`)  
驱动版本：`qcdxkm8750.sys 32.0.8750.230`（`oem217.inf`，最终默认 `Enable48BitGpuVa=1` 构建 SHA256: `f7f6c89321da7fcd9e5090c762a9ca5058e0845f540bb453b39044f6f729badf`）

---

## 1. 背景与硬件/UMD 前置验证

1. **硬件硅片验证（`.229` 摸底）**：真机读取 `SMMU_IDR2 = 0x00005511` 显示 `UBS = 5`（**48-bit 上游 GPU 虚拟地址**）与 `PTFSv8_4k = 1`，证明 SM8750 Adreno 830 GPU SMMUv2 原生支持 48-bit 4 级 4KB 页表（`T0SZ = 16`）。
2. **`181.0` `qcdx12arm64xum.dll` 能力与门控核查**：
   - `Dx12CapsProbe.exe` 实测 `181.0` UMD 在 39-bit 基线下已原生暴露 `VRS Tier 2`、`MeshShader Tier 1 (10)`、`SamplerFeedback Tier 1.0 (100)`、`EnhancedBarriers = 1`、`RelaxedFormatCasting = 1` 与 `Shader Model 6.8`。
   - 反汇编 `qcdx12arm64xum.dll`（`0x1800b7b08..0x1800b7d90`）证实：`UMDRIVERPRIVATE + 0x3C4`（`hwFeatureBits`）的 **Bit 2 (`QCT_HW_FEATURE_BIT2 = 0x4`)** 同时控制 Adreno 830 (`0x70D500`) 的 **`D3D12DDI_3DPIPELINELEVEL_12_2`（`FL 12_2`）** 与 **`D3D12_RAYTRACING_TIER_1_1`（`11`）**；而 `D3D12Core.dll` 要求 `VirtualAddressBitCount >= 40` 才放行 `FL 12_2`。

---

## 2. `.230` 架构设计与代码改动

### 2.1 4 级 48-bit 页表下的零空窗内核地址注入设计
- 在 48-bit 4 级页表（`L0 [47:39] -> L1 [38:30] -> L2 [29:21] -> L3 [20:12]`）中，KMD 内核保留区 `[0x40000000 .. 0xFFFFFFFF]` 位于 `L0[0]` 指向的 `L1[1..3]`。
- 为确保任意进程在任何时刻（刚创建、仅分配 `>= 512 GiB` 高地址、动态创建/释放 `L0[0]` 的用户 `L1`、或经历 GPU TDR 重置）其内核环缓冲均**零空窗映射**：
  1. 初始或释放 `L0[0]` 时：`root_L0[0]` 始终指向内核 `globalL0[0]`（其 `L1[1..3]` 映射到内核环/memstore/抢占记录）。
  2. 当 `dxgmms2` 将用户态 `newL1` 挂接到 `L0[0]`（`UpdatePageTable Level=3, slot=0, Valid=1`）时：先通过 `QcdxInjectKernelL1Locked` 将 `kernelL1[1..3]` 写入 `newL1[1..3]`，再原子更新 `root_L0[0] = newL1Phys | 3`，并在 `QCDX_PROCESS.UserLowL1Phys` 记录精确物理地址（不依赖非叶节点 `FirstPteVirtualAddress`）。
  3. 后续对该 `L1` 的 `Level=2` 更新通过 `ptPhys == process->UserLowL1Phys` 精确保护 `L1[1..3]`，对 `L0[1..511]` 的高位 `L1` 零干扰。
  4. `MmuStopLocked` 保存 `PrevKernelL0Entry`，确保 TDR 后 `QcdxCopyKernelMappings` 无歧义刷新所有进程。

### 2.2 改动文件清单

| 文件 | 变更内容 |
| --- | --- |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/mmu-table.h` | 新增纯函数 `GpuSelectTcrPure()`（支持 `T0SZ=16/25` 与 Coherent HTW）与 `EntryEx(..., use48Bit)`（支持 4 级 `shift=39..12` 与 3 级 `shift=30..12`）。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.h` | `GPU` 新增 `Enable48BitVa`、`Va48Active`、`PrevKernelL0Entry`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/mmu.c` | `MmuStartLocked` 按 `Enable48BitVa && IDR2.UBS >= 5` 启用 48-bit 4 级模式并编程 `CB0_TCR = 0x00803510`；`MapRangeLocked`/`UnmapLocked`/`FlushVaRangeLocked`/`MmuStopLocked` 全面适配 48-bit。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c` | `GpuSubmitRootBatch*` 的 IB 地址上限按 `Va48Active` 放宽至 `256 TiB`（`0x1000000000000ULL`）。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h` | 新增 `QCDX_USER_VA_END_48`、`QCDX_PROCESS.UserLowL1Phys`、`QCDX_MEMORY.ZeroL2Table/ZeroL2Phys`、`QcdxVa48Active/QcdxVaBits/QcdxPtLevels/QcdxRootPtLevel/QcdxUserVaEnd/QcdxValidUserGpuVaRangeEx`；将 Iris VPU 合成窗口 `QCDX_VIDEO_VA_BASE` 移至 `0x0000FE0000100000ULL`（254 TiB）避免与 48-bit GPU VA 冲突。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_memory.c` | 扩展 `ZeroL2Table`、`QcdxGpuPte`（`level <= 3`）、`QcdxResolveGpuAddress`、`QcdxCopyKernelMappings`、`UpdatePageTableLocked`、`PageTableHasExistingValidPte`、`UpdatePageTable` 及视频/虚拟地址上限检查至 4 级 48-bit。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter_info.c` | 48-bit 激活时上报 `VirtualAddressBitCount = 48`、`PageTableLevelCount = 4`、`LevelIndex = 0..3` 及 `UMDRIVERPRIVATE.hwFeatureBits = QCT_HW_FEATURE_BIT2 (0x4)`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c` | 读取注册表 `Enable48BitGpuVa`（默认 `1`，自动由硬件 `IDR2.UBS >= 5` 门控）。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_scheduler.c` | 将全部 6 处 `QcdxValidUserGpuVaRange` 更新为 `QcdxValidUserGpuVaRangeEx(a, ...)`。 |
| `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf` | 版本号升级至 `32.0.8750.230`，新增默认 `Enable48BitGpuVa=1`（`NOCLOBBER`）。 |
| `tools/qcdx_mmu48_test.c` | 新增主机 ASan/UBSan 单元测试，覆盖 `GpuSelectTcrPure` 与 3 级 / 4 级（含 128 TiB / 256 TiB 高位 VA）页表遍历（`ALL PASS`）。 |

---

## 3. 真机实测验收（Xiaomi 15, `32.0.8750.230`, `Enable48BitGpuVa=1`）

### 3.1 `Dx12CapsProbe.exe` — 完整 DirectX 12 Ultimate 达成

```text
Adapter: Qualcomm Adreno 830 KMD Prototype (QCOM PnP) (Vendor=0x4D4F4351 Dev=0x36334630)
D3D12CreateDevice(FL 12_2) hr=0x00000000
MaxSupportedFeatureLevel = 0xC200
GPU VA bits: PerResource=48 PerProcess=48
OPTIONS : ResBinding=3 TiledRes=3 ConservRast=3
OPTIONS5: RaytracingTier=11 RenderPassesTier=1 SRVOnlyTiled=1
OPTIONS6: VRS=2 PerPrim=1 TileSz=8 BGProcessing=0
OPTIONS7: MeshShaderTier=10 SamplerFeedbackTier=100
OPTIONS12(hr=0x0): EnhancedBarriers=1 RelaxedFormatCasting=1
ARCH1   : TileBased=1 UMA=1 CacheCoherentUMA=1 IsolatedMMU=0
ShaderModel: 0x68
```

### 3.2 全子系统回归测试（全部 `PASS`，`0 Fault / 0 Timeout / 0 Reset`）

| 测试项 | 实测结果 |
| --- | --- |
| `VaEscapeProbe.exe` | `PASS (fails=0)`（`zeroPte=+32, valAlloc=+1, presDur=+4, presInfo2=+1`） |
| `Dx12RenderVerify.exe` | `MaxSupportedFeatureLevel = 0xc200`，`DX12 3D RENDER + READBACK: PASS!!` |
| `Dx11Dx12Probe.exe` | D3D11 (`0xB000`) + D3D12 全部 `PASS` |
| `UmdOffscreenProbe.exe`（Vulkan） | `ALL REQUESTED TESTS PASSED` |
| `ComputeNodeProbe.exe`（8 节点 Direct+Compute） | `PASS`（4096 UAV + 3D RTV 跨队列同步） |
| `DirectMLProbe.exe` | Conv2D / MatMul / ElementWiseAdd `max_abs_err=0 PASS` |
| `VideoEncodeProbe.exe` | H.264 1080p **177.60 FPS** (`5.63 ms/f`)、HEVC-8b 1080p **172.58 FPS** (`5.79 ms/f`) `PASS` |
| `PreemptProbe.exe --realtime --trials 20` | **60/60** 跨环真抢占（`Urgent p50 = 1.15~1.45 ms`, `avgPreemptUs = 719 us`, `DataIntegrity = PASS`） |
| `HwQueueBench.exe` | D3D12 `p50 = 84.2 us`，`PASS` |
| **KMD 累计遥测**（`QcdxTraceDump`） | `tcr=0x00803510 (48-bit Coherent HTW)`, `submit=4797`, `updPt=9845`, `skipCnt=9936`, **`flushLines=256`（运行期 0 条 `dc cvac`）**, `PREEMPT trig=670 done=670`, **`fault=0, timeout=0, resets=0`** |
