# Adreno 830 多环抢占超时（`0x9E000001` / `0x116`）与 TDR 后任务管理器 3D 使用率归零修复记录

- **目标平台**：小米 15 (`dada`) / Qualcomm Snapdragon 8 Elite (`SM8750`, Adreno 830)
- **系统环境**：Windows 11 ARM64 (`26300.9974`) + 开源 KMD `qcdxkm8750.sys` (`32.0.8750.207` → `.208`)
- **完成日期**：2026-12-14

---

## 一、故障现象与历史 Dump 证据

重启进桌面及播放 8K 视频等高并发 3D/DWM 场景下，偶发画面每 2 秒卡顿一次，随后触发蓝屏 `0x00000116 (VIDEO_TDR_FAILURE, arg4 = 0xD)`；此外在发生 TDR 恢复后，任务管理器中 GPU **3D 节点使用率会永久停在 `0%`**（直到重启）。

对机内 4 份历史蓝屏转储中的 `QCDXDBG6` 驱动现场与追踪环进行离线解析：

| Minidump 文件 | 蓝屏码 / `arg4` | `FaultCnt` | 末条追踪 `[63]` | 现场特征 |
|---|---|---:|---|---|
| `121226-9140-01.dmp` | `0x116` / `0xD` | `7` | `0x9E000001 CurRing=2 -> NextRing=0 st=0xC00000B5` | 2.00 s 抢占超时（改动视频代码两天前即已存在） |
| `121226-9546-01.dmp` | `0x116` / `0xD` | `0` | `CREATE_ALLOC` 后直接 TDR | `ResetToFence` 误判仅 Ring 0 空闲而跳过重置 |
| `121426-8734-01.dmp` | `0x116` / `0xD` | `6` | `0x9E000001 CurRing=2 -> NextRing=0 st=0xC00000B5` | 全程无任何 Iris VPU 调用，与视频优化无关 |
| `121426-9171-01.dmp` | `0x116` / `0xD` | `6` | `0x9E000001 CurRing=0 -> NextRing=1 st=0xC00000B5` | 8K 播放时 DWM 与播放器 3D 队列高频互抢 |

---

## 二、现场复现与根因定位

### 1. 稳定复现（`PreemptProbe.exe`）
在 `.206` 与 `.207` 上运行纯 D3D12 多环抢占压测 `PreemptProbe.exe`：
- **Case 1 (`COMPUTE` `RB3` 被 `DIRECT_HIGH` 抢占)**：连续 7 轮 **105/105 次全部 PASS，0 次超时**，抢占延迟 `0.8–1.4 ms`。
- **Case 2 (`DIRECT_NORMAL` 与 `DIRECT_HIGH` 互抢)**：几乎每轮复现 `timeout=+1`；在 `.207` 补齐硬件寄存器追踪后，现场抓到：
  ```
  #7946 GPU_FAULT  a0=0x9E000001  a1=0x00010000 (CurRing=1 -> NextRing=0)  a2=0x00000351  st=0xC00000B5
  ```
- **硬件寄存器解码（`CP_CONTEXT_SWITCH_CNTL = 0x00000351`）**：
  - KMD 写入 `0x0341`（`STOP=1 | LEVEL=1 | USES_GMEM=1 | SKIP_SAVE_RESTORE=1`）后，硬件置位 `bit 4 (0x10)` 进入上下文切换状态机但**卡死在 `DIRECT` 队列的 IB1 内抢占**。
  - **根本原因**：高通闭源 `qcdx11arm64xum.dll` / `qcdx12arm64xum.dll` 在 `DIRECT` 3D IB1 内部自带完整的 `CP_SET_MARKER`（`RM6_DIRECT_RENDER` / `RM6_BIN_VISIBILITY` / `RM6_BIN_RENDER_START`）与 GMEM 状态机；KMD 在 `RB0..RB2` 外层强行包裹 `CP_SET_MARKER(RM6_IB1LIST_START=0x00D / 0x00E)` 并触发 `LEVEL=1 | USES_GMEM=1 | SKIP_SAVE_RESTORE=1` 抢占会与 UMD 内部状态机冲突导致 SQE 卡死。

### 2. 一并排查出的 5 处并发与 TDR 恢复隐患
1. **缺少 `REG_A8XX_CP_CONTEXT_SWITCH_NON_PRIV_RESTORE (0x8C7)` 写入**：已分配 256 KiB `GPU_PREEMPT_NONPRIV_OFF`，但 `PreemptTriggerDirql` 从未编程 `0x8C7`。
2. **丢 `CP_SW` 中断无自愈**：原 `PreemptTimeoutDirql` 不读取 `RBBM_INT_0_STATUS` 和 `CP_CONTEXT_SWITCH_CNTL.STOP`，即使硬件已完成切换也会在 2000 ms 后直接判死。
3. **`ResetToFence` 多环漏重置漏洞**：原 `gpuHealthyIdle` 仅检查 Ring 0（`Memory.Cpu[0] == Submitted`），当 Ring 1/2/3 卡死或 `PreemptState != NONE` 时误判 GPU 空闲并**跳过硬件重置**，引发连续 TDR 超过 `TdrLimitCount = 5` 蓝屏 `0x116 (0, 0xD)`。
4. **`CP_APERTURE_CNTL_HOST` 与 `SMMU_SCRATCH` 竞态**：`PASSIVE_LEVEL` 的性能计数器/调试读取会临时修改 `CP_APERTURE_CNTL_HOST`；`SubmitRootBatchMultiRing` 在 CPU 侧覆写正在运行环的 `SMMU_SCRATCH`；`GpuRestoreDefaultRoot` 未补发 `EmitPseudoRegAndAmble`；`WorkerTimeout` 未将 `PreemptState != NONE` 纳入监控。
5. **TDR 后任务管理器 3D 节点使用率永久卡死在 `0%`**：
   - `QcdxSchedLogTimestamp` 在正常运行时读取 `CP_ALWAYS_ON_COUNTER`，而在故障/TDR 期间回退到开机总 QPC（比硬件计数器大几十亿个 tick）写入 `LastGpuTs`；
   - `GpuStop` → `GpuStart` 重启后 `CP_ALWAYS_ON_COUNTER` 归零，随后 `QcdxSchedLogEmitLocked` 中的 `if (ts <= LastGpuTs) ts = LastGpuTs + 1` 把后续每次 3D 提交的起止时间差死锁在 **1 tick（52 ns）**，且 `ResetToFence` 未清理 `SchedLog` 残留状态。

---

## 三、修复方案（`.207` → `.208`）

1. **分级安全多环抢占策略**（[gpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c#L149-L162)、[gpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c#L418-L420)、[qcdx_adapter_info.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter_info.c#L219-L229)）：
   - **Compute 环（`RB3`）**：保持 **Level-1 + `RM6_IB1LIST_START/END`**，维持 ~1 ms 调度内抢占能力；
   - **Direct 3D 环（`RB0..RB2`）**：默认（`PreemptLevel = 1`）采用 **Level-0 IB1/Yield 边界安全抢占**且不向闭源 3D UMD 注入外层 `0x00D/0x00E` 标记（仅当显式设置 `PreemptLevel >= 2` 时才对全环强制 L1/L2）；
   - 按实向 WDDM 上报 `GraphicsPreemptionGranularity = DMA_BUFFER_BOUNDARY`、`ComputePreemptionGranularity = DISPATCH_BOUNDARY`。
2. **抢占状态机与寄存器加固**（[gpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c#L71-L250)、[gpu.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.h#L55-L58)）：
   - 补齐 `REG_A8XX_CP_CONTEXT_SWITCH_NON_PRIV_RESTORE (0x8C7)`；
   - DIRQL 抢占路径统一保存并切回 Pipe 0（`CP_APERTURE_CNTL_HOST = 0`），对 `GMU_PWR_COL_PREEMPT_KEEPALIVE` 与 `CP_CONTEXT_SWITCH_CNTL` 增加 posted-write 回读并防止 `STOP` 未清时重入；
   - `GpuPreemptCheckTimeout` 在触发 `20 ms` 后探测硬件寄存器，若 `CP_SW` 已置位或 `STOP` 已清零则立即调用 `PreemptIrqDirql` 无感自愈，真正卡死满 `2000 ms` 时记录精确 `CP_CONTEXT_SWITCH_CNTL` 到 `0x9E000001`；
   - `SMMU_SCRATCH` 仅在 `Core()` 初始化一次，避免 CPU/GPU 并发覆写；`GpuRestoreDefaultRoot` 补发 `EmitPseudoRegAndAmble` 并将空间检查余量提至 `96` DWORDs。
3. **修复 `ResetToFence` 多环空闲判断与 `WorkerTimeout`**（[qcdx_miniport.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c#L1248-L1265)、[qcdx_scheduler.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_scheduler.c#L920-L926)）：
   - `gpuHealthyIdle` 改为要求 `GpuAllRingsIdle(&a->Hardware)`（全 4 环 + `PreemptState == NONE`）且全环 `RingIrq` 清空；
   - `WorkerTimeout` 纳入 `PreemptState != GPU_PREEMPT_NONE` 轮询看护。
4. **修复 `QcdxSchedLog` 时钟纪元污染与 TDR 重置**（[qcdx_scheduler.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_scheduler.c#L462-L505)、[qcdx_scheduler.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_scheduler.c#L596-L625)、[qcdx_miniport.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c#L1291-L1296)）：
   - `QcdxSchedLogTimestamp` 故障期间不再混入 QPC 纪元（返回 `0`，由 `EmitLocked` 安全递进 `+1`）；
   - 硬件计数器回退超过 1 秒时自动重同步 `LastGpuTs`；
   - 新增 `QcdxSchedLogOnReset` 并在 `ResetToFence` 完成后调用，主动发出 `IDLE` 并清空残留 `ActiveCount`/`RunningContext` 与同步 `LastGpuTs`。

---

## 四、实机验证结果（小米 15，`32.0.8750.208`）

1. **主机 C17 单元测试与 PE 校验**：
   - `qcdx_preempt_test: ALL PASS`、`qcdx_iris_vpu_test: ALL TESTS PASSED`、`check_artifact` PE/COFF 校验通过。
2. **连续 5 轮 `PreemptProbe.exe` 压测（修复前 `.206/.207` 7 轮挂 6 轮）**：
   - **5 / 5 轮全部 PASS**，累计完成 **`354 / 354`** 次硬件环抢占，**`fault = +0`、`timeout = +0`**，全轮 `DataIntegrity = PASS`；
   - Compute (`RB3`) 中断延迟保持 **`0.82–1.24 ms`**（`73 / 75` 次调度内抢占）；总驱动计数 `fault = 0`。
3. **系统媒体播放器 8K HDR10 (`jf_hevc_8k_hdr10_150m.mp4`) + 任务管理器 3D / 视频节点使用率**：
   - `Microsoft.Media.Player` 流畅播放 8K 60fps HDR10 150 Mbps（VPU 自动锁定 `1890 MHz` `0x8762` DirectOut 零拷贝），**`fault = 0`**；
   - Windows 性能计数器 `\GPU Engine(*)\Utilization Percentage` 实时读数全部恢复正常：
     - `eng_3_engtype_videodecode`（视频解码节点）：**`80.3% – 89.8%`**
     - `eng_0_engtype_3d`（播放器 3D 节点）：**`6.9% – 19.7%`**
     - `eng_0_engtype_3d`（DWM 桌面合成 3D 节点）：**`0.4% – 3.5%`**
