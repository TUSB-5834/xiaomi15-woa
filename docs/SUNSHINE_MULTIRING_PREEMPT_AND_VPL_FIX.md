# Sunshine 144Hz 串流卡顿、Paging 飙升、Encode 掉 0 与 Adreno 830 多环调度/Iris VPL 全链路修复记录

- **目标平台**：小米 15 (`dada`) / Qualcomm Snapdragon 8 Elite (`SM8750`, Adreno 830 + Iris VPU35)
- **系统环境**：Windows 11 ARM64 (`26300.9974`) + 开源 KMD `qcdxkm8750.sys`（`32.0.8750.212` → `32.0.8750.222`）+ 开源 oneVPL 插件 `libmfx64-gen.dll`
- **完成日期**：2026-12-14

---

## 一、问题现象

在 1920×1080@144Hz（虚拟显示器 / 内屏）下通过 Sunshine + Moonlight 串流，并伴随桌面窗口拖动或打开 Edge 等交互时，反复出现以下现象：

1. **周期性严重卡顿与 Moonlight 重连**：正常编码延迟约 `4–6 ms`，但每隔 10–30 秒画面卡死 1–2 秒；
2. **任务管理器特征曲线**：GPU 界面的 **Video Encode** 本来稳定在连续高度，卡顿瞬间**断崖式掉到 0%**，同时 **Paging** 节点大幅度飙升（甚至吃满）；
3. **非串流对照**：不开启串流时，本地随意拖动窗口 Paging 基本保持 0% 且不卡顿；临时关闭 `EnableMultiRing = 0`（单环）时串流 10 分钟 0 卡顿、0 重置，但 3DMark Time Spy 分数因 `chgProc = 28,235` 跨进程高频切页表而下降。

---

## 二、逐层根因定位（共 6 个独立根因）

通过实机 `QcdxTraceDump` / `SCHED_STATS` / `vpl-errors.log`、独立复现测试、以及对高通参考驱动 `qcdxkm8480.sys` 与视频编码 UMD `qcvidencarm64xum.DLL` 的逆向分析，定位并逐一消除了全部 6 层根因：

### 根因 1：Paging 解除映射触发冗余全 GPU 空闲等待（`unmapDrain = 6,148`）
- **位置**：`sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_memory.c`
- **原因**：`DXGK_OPERATION_UNMAP_APERTURE_SEGMENT` 在 WDDM 已经完成依赖同步的情况下仍调用遗留的 `QcdxWaitGpuIdleForUnmap(a)` 并反复标记 `TlbDirtyNonFlushed = 1`，导致高频 WGC 纹理释放时 CPU 阻塞等待整卡排空。
- **修复**：移除 `UNMAP_APERTURE_SEGMENT` 中的 `QcdxWaitGpuIdleForUnmap` 与冗余 `TlbDirtyNonFlushed`，`unmapDrain` 从 `6,148` 降至 `9–21`，`cpuBarrierStall` 从 `523` 降至 `2–5`。

### 根因 2：`QCT_ESCAPE_VED_GET_NEXT_EVT` 错误休眠 15 ms 导致 UMD Monitored Fence 失步（`evt=1` 1000 ms 卡死）
- **位置**：`sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c`
- **逆向证据**：逆向 `qcvidencarm64xum.DLL` (`sub_180021790`, `0x18002191c..0x1800219fc`) 证实：高通编码 UMD 在收到 `DX_VED_EVT_NONE (0)` 时**不会**轮询休眠，而是通过 WDDM Monitored Fence (`D3DKMTWaitForSynchronizationObjectFromCpu` + `WaitForSingleObject`) 同步推进内部计数 `++v39`，随后循环拉取 `GET_NEXT_EVT` 直到返回 `0`。
- **原因**：旧 KMD 在事件队列为空时在 `GET_NEXT_EVT` 中调用 `KeWaitForSingleObject(sess->EvtReady, 15 ms)`，导致第 `N` 帧的收尾轮询偷走了第 `N+1` 帧的事件，破坏了 UMD 的 `v39` 计数同步，使 `evt=1` 永久滞留在 KMD 队列中。
- **附加修复**：
  - `IrisExecuteFrameSubmit` 的 STAGE_1 等待改为最多 100 ms 循环等待 `OutputDone && (!DirectIn || InputDone)` 双完成；
  - `IB1_CHAINING` 路径补齐 `errSess` 以便失败时推送 `DX_VED_EVT_FATAL_ERROR`；
  - `filledLen == 0` 映射为 `vedFt = 0x08 (SKIPPED)`，修复严格 CBR 跳帧场景；
  - 新增 `action == 5` 编码器二进制快照（注入 `sfrText`）供 `VplDumpHangDiagnostics` 输出实时状态。
- **验证**：修复后独立 `1920×1088` 压力测试（此前在 `.218` 第 `63 / 319 / 1014` 帧必现 `evt=1` 超时）**2,500 / 2,500 帧 12 秒全通过（208 FPS）**。

### 根因 3：oneVPL 插件 FFmpeg `qsvenc` ABR `Reset` 前置排空逻辑缺陷与诊断偏移修正
- **位置**：`tools/qcdx_m3/qcom_vpl_iris.c`
- **修复**：
  - 当 `surface == NULL` 且 `inFlight == 0`（FFmpeg `qsvenc` 在动态码率 `MFXVideoENCODE_Reset` 前发起的空排空探测）直接返回 `MFX_ERR_MORE_DATA`，不再错误触发 EOS/DRAIN；
  - 修正 `VplDumpHangDiagnostics` 读取 `IRIS_INFO` 结构体中 `hfiMsgCount (+0x88)` 与 `lastMsgType (+0x90)` 的偏移，并输出 KMD `action == 5` 编码会话快照。

### 根因 4：Adreno 830 中途抢占 `CP_CONTEXT_SWITCH_CNTL = 0x00000211` 死锁与 15.6 ms 唤醒量化
- **位置**：`sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.h`、`gpu.c`、`wddm/qcdx_miniport.c`、`wddm/qcdx_scheduler.c`
- **逆向与硬件分析**：
  - 逆向 `qcdxkm8480.sys`（`A8xHwlDevicePreemptCommands`, `0x140045120`）发现：写 `CP_CONTEXT_SWITCH_CNTL (0x8C0)` 后必须检查 `AHB_FENCE_STATUS (0x23B13) & 2` 并在被 GMU AHB 拦截时重试（最多 50×1 µs）；
  - 在 `EmitYield` 前缺少 `CP_THREAD_CONTROL(0x80000003)` (`SYNC_THREADS | BOTH`) 会导致 `BV` 越过 `Yield` 提前进入下一帧 IB1 而与 `BR` 互等；
  - 在关闭 `EnableMultiRing` 时 Time Spy 因跨进程频繁切页表掉分，因此必须保留 4 环隔离；但对正在执行 IB1 的环强行写 `STOP=1` 仍会与闭源 D3D11/WGC UMD 冲突。
- **修复（Drain-to-Idle 多环调度，默认 `EnableMultiRing = 1, PreemptLevel = 0`）**：
  - 切环时冻结当前环的 `CP_RB_WPTR`，等当前已推入硬件的一批命令自然跑完到 `rptr == HwWptr && memFence >= HwSubmitted`（带 100 ms 安全兜底与原子 64 位 `HeadPacked`）后再发起 `CP_CONTEXT_SWITCH_CNTL` 切环；
  - `EmitYield` 前补齐 `CP_THREAD_CONTROL(0x80000003)`；写 `CP_CONTEXT_SWITCH_CNTL` 补齐 `0x23B13 & 2` 重试；
  - `QcdxWorker` 抢占兜底定时器改用 `EX_TIMER_HIGH_RESOLUTION`（真实 500 µs，消除 15.6 ms 系统 tick 量化），并在 `DpcRoutine` 与直提路径补齐 `PreemptState == TRIGGERED || RingSwitchPending != 0` 立即唤醒；
  - `GpuPreemptCheckTimeout` 在 `GPU_PREEMPT_NONE` 时扫描非当前环是否存在 `memFence < Submitted`，杜绝边缘漏切环。
- **效果**：`.220` 起抢占超时彻底归零（`timeout = 0 / 90,605`）。

### 根因 5：`SKIP_SAVE_RESTORE = 1` 导致 `RB1` 踩脏 `RB0` 寄存器上下文
- **位置**：`sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c`、`gpu.h`、`wddm/qcdx_miniport.c`
- **原因**：`.220` 在 `PreemptTriggerDirql` 中硬编码 `skipSaveRestore = 1`（`CP_CONTEXT_SWITCH_CNTL` `bit 9 = 0x200`），SQE 切环时不保存也不恢复 priv/non-priv GPU 寄存器；而 `SubmitRootBatchMultiRing` 按环缓存 `rb->LastContextCookie`，切回 `RB0`（DWM）时误判同一 Context 跳过软件 90 寄存器清理，破坏高通闭源 Windows UMD 的脏状态追踪假设，导致 `.220` 上出现 `sub > done` 硬件挂死（5 次/2 分钟）。
- **修复**：默认 `PreemptSkipSaveRestore = 0`（匹配 `qcdxkm8480.sys` `0x121 / 0x161`），在 Drain-to-Idle 边界由 SQE 自动保存/恢复各环完整寄存器上下文至各自 13.5 MiB `PreemptRecord`（支持注册表 `PreemptSkipSaveRestore` 覆盖）。
- **验证**：`.221` 实测全部环 `sub == done`，GPU 硬件挂死彻底消除。

### 根因 6（压轴根因）：`HwQueue` 跨环切换导致 `ProgressFenceCpuVa` 倒写退回，触发静默 `ResetHwEngine`
- **位置**：`sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h`、`qcdx_scheduler.c`、`qcdx_miniport.c`、`qcdx_escape.c`
- **现象证据（`.221` 铁证）**：3 次 1000 ms 超时瞬间，所有硬件环均满足 **`sub == done`**（`[7660,12587,23]`、`[3436,5279,8]`、`[4555,7259,8]`，硬件 100% 空闲），但新提交的 D3D11 Event Query (`d3dEv = 0`) 仍无法完成，随后 2 秒触发 WDDM 静默 `ResetHwEngine`（无 Event 4101），`dxgmms2` 大量撤出并重建页表 → **Paging 飙升、Encode 掉 0**！
- **根本原因**：
  1. 拖动窗口或打开 Edge 时，Windows Focus Manager 调用 `DxgkDdiSetContextSchedulingProperties` 切换上下文 `PriorityBand`（Focus `RB1` ↔ Normal `RB2`）；
  2. `SelectRingForHwQueue` 仅检查 `GpuRingCompletedFence(LastRing) < LastRingFence`，**未等待旧环 `RingIrq[LastRing]` 将前一个提交的 `IrqTicket` 退休完成**，且 `IssueDeferredFenceOrNop` 从未更新 `q->LastRing`、`q->LastRingFence` 与重置代次 `Generation`；
  3. 同一 `HwQueue` 的提交 `N+1` 在新环（或 CPU 快速路径）先写入 `*ProgressFenceCpuVa = N+1`，几微秒后旧环 `QcdxInterruptComplete` 退休提交 `N` 时使用非单调的 `InterlockedExchange64` **把 `*ProgressFenceCpuVa` 从 `N+1` 倒写回 `N`**，导致 D3D11 与 Windows `VidSch` 永久等待 `N+1` 直至 2 秒引擎超时重置。
- **修复（`.222`）**：
  1. 在 `QCDX_HWQUEUE` 新增 `LastRingIrqTicket`、`LastRingHasTicket`、`LastRingGen`，`SelectRingForHwQueue` 强制等待旧环硬件 `memFence` 与 `RingIrq` `IrqTicket` 均完成退休后才允许切环，并在 `IssueHardwareJob` 与 `IssueDeferredFenceOrNop` 中同步更新；
  2. 新增 `QcdxSignalFenceMonotonic64`（CAS 单调最大值写入），替换 `QcdxInterruptComplete`、`QcdxWorker`、`QcdxCompleteVideoJob`、`QcdxSubmitCommandToHwQueue`、`ExecuteCpuJob` 与 `StopWorker` 中所有对 `ProgressFenceCpuVa` / `MonitoredFenceCpuVa` 的非单调 `InterlockedExchange64`；
  3. 补齐 `QcdxSubmitCommandToHwQueue` 快速路径归零 `ActiveJobs` 时对 `SuspendPendingCount` 的唤醒；
  4. 在 `QCT_ESCAPE_DADA_SCHED_STATS` 尾部向后兼容地扩展 24 字节 `RESET_DIAG` 永久遥测（`resets / kind / node / curR / rMask / inflight / pending / fenceRegress / flags`）。

---

## 三、版本迭代与 A/B 实机验证对比

| 版本 / 配置 | 抢占超时 (`timeout`) | 硬件卡死 (`sub > done`) | WDDM 静默引擎重置 (`resets`) | 串流体验与任务管理器 Paging/Encode | Time Spy 表现 |
|---|---:|---:|---:|---|---|
| `.218` (`MultiRing=1, Level=1`) | 频发 (`0x0211`) | 有 | 频发 | 频繁 `evt=1` 1000 ms 卡死 + 重连 | 正常 |
| `.219` (`MultiRing=0`, 单环) | `0` | `0` | `0`（10 分钟） | 流畅不卡、Paging 稳定 | 分数下降（`chgProc=28,235`） |
| `.219` (`MultiRing=1, Level=0`) | 4 次/60 s (`0x0211`) | 有 | 有 | 串流卡顿、Paging 飙升 | 正常 |
| `.220` (Drain-to-Idle, `SkipSR=1`) | **`0 / 9,342`** | 仍有（`RB0/RB1` 脏状态） | 5 次/2 分钟 | 仍卡顿、Paging 飙升、Encode 掉 0 | 正常 |
| `.221` (Drain-to-Idle, `SkipSR=0`) | **`0 / 9,807`** | **`0`**（全环 `sub == done`） | 2 次/1 分钟（Fence 倒写） | 仍有跨环 Fence 倒写触发重置 | 正常 |
| **`.222` (+ 单调 Fence + `IrqTicket` 同步)** | **`0 / 90,605`** | **`0`** | **`0`** | **完全正常，无 Paging 飙升、无 Encode 断崖** | **正常（4 环隔离保留）** |

### `.222` 小米 15 实机最终遥测快照（连续高负载串流 + 桌面交互）
```text
SCHED_STATS: sameCtx=349580 swSameProc=66945 chgProc=14778 unmapDrain=21 tlbFlush=56243 cpuBarrierStall=5 updPt=158192 updPtRep=56183
RESET_DIAG:  resets=0 kind=0 node=0 curR=0 rMask=0x0 inflight=0 pending=0 fenceRegress=0 flags=0x00000000
PREEMPT_STATS: trig=90605 done=90605 fault=0 timeout=0 avgUs=159 maxUs=12962 lastUs=511
QcdxTraceDump: gpuOnline=1 lastFailed=0x0 gpuFault=0x0 submit=431305 fault=0
               PREEMPT: multiRing=1 nrRings=4 level=0 curRing=0 state=0
               RINGS sub=[167655,259148,1602,2900] done=[167656,259148,1602,2900]
               DPU: ubwc=1 ubwcErr=0x00000000
               IRIS HFI: initOk=1 msg=88914 dbg=0
```

- 主机 C17 单元测试：`qcdx_preempt_test` (`ALL PASS`)、`qcdx_iris_vpu_test` (`ALL TESTS PASSED`)。
- 实机驱动签名与部署：`qcdxkm8750.sys 32.0.8750.222` (`oem154.inf`)，`UbwcBootAttempts = 0`。

---

## 四、涉及修改的文件清单

- 子仓库 `sources/woa-oneplus-ace5-pro`（分支 `feat/dada-qcom-adreno`）：
  - `src/dada-accelerators/qcdxkm8750.inf`（版本号升至 `32.0.8750.222`）
  - `src/qcom-gpu/gpu.h`、`src/qcom-gpu/gpu.c`（Drain-to-Idle 多环调度、`HeadPacked`、`SYNC_THREADS`、`0x23B13` AHB 重试、`PreemptSkipSaveRestore=0`、防漏切环）
  - `src/qcom-gpu/wddm/qcdx_adapter.h`、`qcdx_scheduler.c`（500 µs 高精度定时器、`SelectRingForHwQueue` `IrqTicket` 退休校验、`QcdxSignalFenceMonotonic64` 单调 Fence、唤醒修复）
  - `src/qcom-gpu/wddm/qcdx_miniport.c`、`qcdx_escape.c`（默认参数、`DpcRoutine` 唤醒、`QcdxRecordResetDiag` 与 `SCHED_STATS` 扩展遥测）
  - `src/qcom-gpu/wddm/qcdx_memory.c`（移除 `UNMAP_APERTURE_SEGMENT` 冗余全卡排空）
  - `src/qcom-gpu/wddm/qcdx_iris_vpu.c`（移除 `GET_NEXT_EVT` 15 ms 误休眠、STAGE_1 双完成等待、`errSess`、`SKIPPED` 帧与 `action=5` 诊断快照）
- 主仓库 `xiaomi15-woa-qcom-adreno`：
  - `tools/qcdx_m3/qcom_vpl_iris.c`（修复 `qsvenc` ABR `Reset` 排空与 `VplDumpHangDiagnostics` 诊断偏移）
  - `docs/SUNSHINE_MULTIRING_PREEMPT_AND_VPL_FIX.md`（本文档）
