# qcdxkm8750 32.0.8750.229：SM8750 GPU SMMU 硬件能力摸底与 Coherent HTW 实测

日期：2026-12-16  
设备：Xiaomi 15 (`dada`, SM8750-AB, Adreno 830 R1 `0x70D500` / `0xD5000014`, WDDM 3.2, Windows 11 ARM64 `26300.9974`)  
驱动版本：`qcdxkm8750.sys 32.0.8750.229`（`oem216.inf`，最终默认 `SkipPtCacheFlush=1` 构建 SHA256: `df3662c9ad39a847e8e2da20fd48e3c0a8bedc025edc86a654f9bd6198bf8b7b`）

---

## 1. SM8750 Adreno 830 GPU SMMU 硅片硬件寄存器实测

通过 `.229` 在 `mmu.c` 中捕获并在新版 `QcdxTraceDump.exe`（`QCT_ESCAPE_DADA_SCHED_STATS` `+80B` 扩展区）读出真机 SMMUv2 寄存器：

```text
GPU-SMMU: idr0=0x4C017E18 cttw=1 idr1=0x40000015 idr2=0x00005511 (ias=1 oas=1 ubs=5 4k=1)
GPU-HTW : tcr=0x00803519 actlr=0x00000003 cohHtw=1 skipFlush=1 dline=64 skipCnt=2171 flushLines=72702
```

逐位解码结论：
1. **`SMMU_IDR0 = 0x4C017E18`**：
   - **Bit 14 (`CTTW`) = `1`**：硅片**原生支持 Coherent Translation Table Walk（硬件页表遍历缓存一致性）**，SMMU 硬件查页表时可直接 snoop CPU L1/L2/L3。
   - Bit 30 (`S1TS`) = `1`：支持 Stage-1 地址转换。
2. **`SMMU_IDR1 = 0x40000015`**：
   - `NUMCB = 0x15`（21 个 Context Bank），`PAGESIZE = 64 KiB`（Bit 31=0 时 4K，`NUMPAGENDXB=4`）。
3. **`SMMU_IDR2 = 0x00005511`**（**顺带为 48-bit VA / D3D12 FL 12_2 摸底的关键证据**）：
   - `IAS[3:0] = 1`（36-bit IPA）、`OAS[7:4] = 1`（36-bit PA，64 GiB 物理地址空间）。
   - **`UBS[11:8] = 5`（48-bit 上游 GPU 虚拟地址）**。
   - `PTFSv8_4k[12] = 1`、`PTFSv8_64k[14] = 1`（支持 AArch64 4KB/64KB 页表）。
   - 结论：**Adreno 830 GPU SMMU 硬件确实具备 48-bit 4 级页表能力**（未来可用于解锁 D3D12 `Feature Level 12_2`）。
4. **`CTR_EL0` 缓存行宽度**：`dline = 64` 字节（SM8750 Oryon）。

---

## 2. `.229` 代码改动

| 文件 | 变更内容 |
| --- | --- |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.h` | 新增 `SmmuIdr0/1/2`、`SmmuTcr`、`EnableCoherentHtw`、`CoherentHtwActive`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/mmu.c` | 记录 `IDR0..2`；当 `IDR0.CTTW == 1` 且 `EnableCoherentHtw != 0` 时，将 `CB0_TCR` 设为 `0x00803519`（`EnableCoherentHtw=1`, `SH0=ISH, ORGN0=WBWA, IRGN0=WBWA`，对齐 Linux `arm-smmu`）或 `0x00802519`（`EnableCoherentHtw=2`, `SH0=OSH`）；若 `CTTW == 0` 自动保持 `0x00803419`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h` | 新增 `SkipPtCacheFlush`、`PtCacheLineBytes`、`SchedPtFlushSkipCnt`、`SchedPtFlushLinesCnt`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_memory.c` | 将整页 16B 步长 `QcdxFlushPageTable`（256 条 `dc cvac`）升级为精准区间 `QcdxFlushPageTableRange(a, table, startSlot, slotCount, forceFlush)`：非跳过模式按 `CTR_EL0`（64B）只刷修改区间（覆盖 `PTE_CONT` 清理边界）；在 `CoherentHtwActive && SkipPtCacheFlush` 时仅发 `dsb ishst`（**0 条 `dc cvac`**）。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c` | 读取 `CTR_EL0` `DminLine`、`EnableCoherentHtw`（默认 `1`），默认启用 `SkipPtCacheFlush=1`（严格由硬件 `SMMU_IDR0.CTTW=1` 自动门控）并在 `QcdxReloadGpuThermalConfig()` 支持运行时热重载。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_escape.c` | 扩展 `QCT_ESCAPE_DADA_SCHED_STATS`（`+80B` `ext[12..19]`）上报 SMMU `IDR0..2`、`TCR`、`ACTLR`、Coherent HTW 状态及刷缓存计数。 |
| `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf` | 版本升级至 `32.0.8750.229`，新增默认 `EnableCoherentHtw=1` 与 `SkipPtCacheFlush=1`（`NOCLOBBER`）。 |
| `tools/qcdx_m3/qcdx_trace_dump.c` | 扩展 `g_sched.ext[20]` 并打印 `GPU-SMMU` 与 `GPU-HTW` 诊断行。 |

---

## 3. 真机实测验证

1. **精准 64B 区间刷缓存收益**（开机 `SkipPtCacheFlush=0` 阶段）：
   - `updPt = 4,522`，`flushLines = 72,688` → 平均每次 `UpdatePageTable` 仅执行 **16.0 条 `dc cvac`**，相比此前固定 16B 步长整页 256 条缩减 **16×**。
2. **Coherent HTW 零 `dc cvac` 实测**（热切 `SkipPtCacheFlush=1`，`CB0_TCR = 0x00803519`）：
   - 连续运行完整回归套件：
     - `VaEscapeProbe.exe`：`PASS (fails=0)`（新进程 `UpdateGpuVirtualAddress` MAP / UNMAP_ZERO / COPY 全通过）
     - `Dx12RenderVerify.exe`：`DX12 3D RENDER + READBACK: PASS!!`
     - `UmdOffscreenProbe.exe`：`ALL REQUESTED TESTS PASSED`
     - `DirectMLProbe.exe`：Conv2D / MatMul / Add 全部 `PASS (max_abs_err=0)`
     - `VideoEncodeProbe.exe`：H.264 `174.15 FPS (5.74 ms/f) PASS`，HEVC `175.76 FPS (5.69 ms/f) PASS`
     - `PreemptProbe.exe --realtime --trials 20`：**60/60** 抢占成功（`Urgent p50 = 0.959~1.091 ms`, `avgPreemptUs = 286 us`, `DataIntegrity = PASS`）
   - 遥测增量：`updPt` `4567 -> 6685`（`+2,118`），`skipCnt` `42 -> 2171`（`+2,129`），**`flushLines` 保持 `72702`（`+0` 条 `dc cvac`）**。
   - 整周期累计（含后续 `HwQueueBench` A/B）：`submit=11888`, `updPt=9742`, `skipCnt=3186`, `PREEMPT trig=771 done=771`, **`fault=0, timeout=0, resets=0`**。
