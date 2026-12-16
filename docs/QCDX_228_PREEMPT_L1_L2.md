# qcdxkm8750 32.0.8750.228：Adreno 830 硬件真抢占（PreemptLevel 1/2/3）与运行时热重载

日期：2026-12-16  
设备：Xiaomi 15 (`dada`, SM8750-AB, Adreno 830 R1 `0x70D500` / `0xD5000014`, WDDM 3.2, Windows 11 ARM64 `26300.9974`)  
驱动版本：`qcdxkm8750.sys 32.0.8750.228`（`oem215.inf`，最终默认 `PreemptLevel=1` 构建 SHA256: `064060a42fb7f27a08ea7112d17311bc2ec60b9671609f5bbdb57c72ffb06a9b`）

---

## 1. 背景与根因复盘

历史上 `.207`（`0x0351`）与 `.218/.219`（`0x0211`）在开启 mid-IB1 硬件抢占时出现 BR/BV 死锁，当时发生在 `.220`–`.222` 修复以下 5 项核心缺陷**之前**：
1. `.220` 之前曾启用 `SKIP_SAVE_RESTORE=1` 导致跨环寄存器污染；
2. 缺少 `CP_CONTEXT_SWITCH_NON_PRIV_RESTORE (0x8C7)`；
3. `EmitYield` 前缺少 `CP_THREAD_CONTROL(0x80000003)`（`SYNC_THREADS | BOTH`）同步 BR/BV；
4. 缺少 `GMU AHB_FENCE_STATUS (0x23B13 & 2)` 写丢重试；
5. 跨环共享 `ProgressFenceCpuVa` 单调性回退。

由于 `.220` 回退到 Drain-to-Idle（`PreemptLevel=0`）并在 `gpu.c` 中把 `PreemptLevel==1` 强行降级为 `effLevel=0`，在上述 5 项修复落地后从未重新验证真正的 Gen8 Level-1 (`0x141`) / Level-2 (`0x181`) 硬件抢占。

进一步反汇编参考驱动 `qcdxkm8480.sys (32.0.181.0)`（`0x1400444e0..0x140046404`）还发现 3 处 Gen8 (`A8x`) PM4 细节差异：
- **IB1 列表后清除 Gen8 PGMEM 状态**：`CP_SET_MARKER(0x0E)` 之后在 BR 线程发 `CP_THREAD_CONTROL(1)` → `CP_SET_MARKER(0x24)`（`RM8_PGMEM_OFF`）→ `CP_THREAD_CONTROL(3)`。
- **对称 `IFPC_ENABLE`**：提交开头有 `CP_SET_MARKER(0x101)`（`IFPC_DISABLE`），结尾 `EmitYield` 前补齐配对的 `CP_SET_MARKER(0x100)`（`IFPC_ENABLE`）。
- **超时诊断增强**：超时记录额外抓取 `REG_A8XX_CP_CONTEXT_SWITCH_LEVEL_STATUS (0x8CB)`，打包进 `QCT_ESCAPE_DADA_PREEMPT_STATS.reserved[31:16]`（保留高 32 位完整 `RBBM_STATUS` 与低 16 位 `CP_CONTEXT_SWITCH_CNTL`）。

---

## 2. `.228` 代码改动

| 文件 | 变更内容 |
| --- | --- |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/preempt-protocol.h` | 新增 `GPU_MARKER_IB1LIST_START/END (0x0D/0x0E)`、`GPU_MARKER_RM8_PGMEM_OFF (0x24)`、`GPU_MARKER_IFPC_ENABLE/DISABLE (0x100/0x101)`，以及纯函数 `GpuSelectPreemptLevelPure()` / `GpuUseIb1ListMarkerPure()`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.h` | `GPU` 结构体新增 `PreemptLastTimeoutLevelSt`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c` | `PreemptTriggerDirql` 恢复真实 `PreemptLevel=1 (0x141)` / `2 (0x181)` 及 `3`（RB3 L1 + RB0..2 L0 混合）；`SubmitRootBatchMultiRing` 增加 `RM8_PGMEM_OFF` 与配对 `IFPC_ENABLE`；`PreemptTimeoutDirql` 采集 `0x8CB`；ring 空间余量 `420 -> 440`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c` | 支持 `PreemptLevel` `0..3`、`EnableIb1ListMarker` `0..2`，默认启用 `PreemptLevel=1`（Gen8 L1），并在 `QcdxReloadGpuThermalConfig()` 中支持**运行时免重启热重载**。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter_info.c` | `PreemptLevel=1/2` 上报 `PRIMITIVE_BOUNDARY` + `DISPATCH_BOUNDARY`，`PreemptLevel=3` 上报 `DMA_BUFFER_BOUNDARY` + `DISPATCH_BOUNDARY`。 |
| `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_escape.c` | 对齐抢占粒度上报，并在 `reserved[31:16]` 暴露 `PreemptLastTimeoutLevelSt (0x8CB)`。 |
| `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf` | 版本号升级至 `32.0.8750.228`，新增默认 `PreemptLevel=1`（`NOCLOBBER`）。 |
| `tools/qcdx_preempt_test.c` | 补充 `GpuBuildPreemptCntl`（`0x001`/`0x141`/`0x181`）、`GPU_MARKER_*`、`GpuSelectPreemptLevelPure`、`GpuUseIb1ListMarkerPure` 主机 ASan/UBSan 单元测试（`ALL PASS`）。 |

---

## 3. 真机实测数据（Xiaomi 15, `32.0.8750.228`）

通过 `HKLM\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters\PreemptLevel` 在线热重载，同一启动周期内完成 `0 / 1 / 2 / 3` 四档全量 A/B 对比（`EnableMultiRing=1, EnableIb1ListMarker=1, PreemptSkipSaveRestore=0`）：

### 3.1 `PreemptProbe.exe` 四档对比矩阵

| 模式 | `CP_CONTEXT_SWITCH_CNTL` | `COMPUTE(RB3) <- RB1` Urgent p50 / 抢占率 | `DIRECT_NORMAL <- RB1` Urgent p50 / 抢占率 | `DIRECT_NORMAL <- RB0` Urgent p50 / 抢占率 | `avgPreemptUs` | Fault / Timeout / 数据完整性 |
| --- | --- | --- | --- | --- | --- | --- |
| **`PreemptLevel=0`**（`.227` 基线 Drain-to-Idle） | `0x0001`（等待空闲） | 47.292 ms (`0/15`) | 47.443 ms (`0/15`) | N/A | 289 us | `0 / 0 / PASS` |
| **`PreemptLevel=1`**（**推荐：Gen8 L1 真抢占**） | `0x0141` | **0.893~1.202 ms (`30/30`)** | **1.070~1.221 ms (`30/30`)** | **1.023~1.146 ms (`30/30`)** | **416~539 us** | **`0 / 0 / PASS`** |
| **`PreemptLevel=2`**（Gen8 L2 图元级） | `0x0181` | 36.150 ms (`0/15`) | 35.674 ms (`0/15`) | 32.647 ms (`0/15`) | 15,910 us | `0 / 0 / PASS` |
| **`PreemptLevel=3`**（混合：RB3 L1 + RB0..2 L0） | RB3 `0x0141` / 其余 `0x0001` | **1.091 ms (`15/15`)** | 35.442 ms (`0/15`) | 34.160 ms (`0/15`) | 10,422 us | `0 / 0 / PASS` |

> **关键发现**：
> 1. **`PreemptLevel=1 (0x0141)` 彻底攻克了历史上 `0x0211`/`0x0351` 死锁**：全部 4 个硬件环（`RB0..RB3`）均实现真正的 mid-IB1 硬件抢占，紧急队列 `p50` 延迟从 **~47.3 ms** 降至 **~1.1 ms（约 43× 加速）**，抢占切换耗时仅 **~416~539 us**，全程 0 fault、0 timeout、0 TDR reset。
> 2. **`PreemptLevel=2 (0x0181)` 虽无死锁，但不适合作为全局默认**：Adreno Gen8 SQE 在 Compute Dispatch 上不触发 L2 检查点，会退化为等待 IB1 结束（`avgPreemptUs = 15.9 ms`）；这与 Linux 主线 `a8xx_preempt` 默认采用 **Level 1 (`0x141`)** 完全一致。

### 3.2 `PreemptLevel=1` 并发 3D + 编码 + AI + 驱动回归验证

在 `PreemptLevel=1` 下，同时并发运行 10 轮 `Dx12RenderVerify.exe` + `Dx11Dx12Probe.exe`、5 轮 `UmdOffscreenProbe.exe` + `ComputeNodeProbe.exe` 与 20 轮 `PreemptProbe.exe --realtime`（含真实 D3D12/D3D11/Vulkan GMEM 分块渲染与多环抢占碰撞），随后逐项校验各子系统输出：

- **并发 3D + Preempt 压测**：`60/60` 抢占成功（`Urgent p50 = 0.893 / 1.070 / 1.023 ms`，`avgPreemptUs = 416 us`，`trig=+156 done=+156 fault=+0 timeout=+0`）。
- **`Dx12RenderVerify.exe`**：`DX12 3D RENDER + READBACK: PASS!!`（背景 `(32,64,191,255)` / 3D 三角形 `(0,255,64,255)` 像素精确一致）。
- **`UmdOffscreenProbe.exe`**：`ALL REQUESTED TESTS PASSED`。
- **`VideoEncodeProbe.exe`**：H.264 1080p `166.76 FPS (6.00 ms/f) PASS`，HEVC-8b 1080p `175.90 FPS (5.69 ms/f) PASS`。
- **`DirectMLProbe.exe`**：Conv2D / MatMul / ElementWiseAdd 全部 `PASS (max_abs_err=0)`。
- **`HwQueueBench.exe`**：Vulkan serial `82.7 us/op` / burst `48.1 us/submit`；D3D12 serial `64.4 us/op` / burst `35.9 us/submit`。
- **`VaEscapeProbe.exe`**：`PASS (fails=0)`（`zeroPte=+32, valAlloc=+1, presDur=+4, presInfo2=+1`）。
- **整周期累计 KMD 遥测**（`QcdxTraceDump`）：`submit=5850`, `PREEMPT trig=946 done=946 fault=0 timeout=0`, `resets=0`。

---

## 4. 默认配置与热切换

- **`PreemptLevel=1` 已设为 KMD 与 INF 默认值**（同时已写入手机当前注册表并刷盘持久化）。
- 如需随时在零重启下回退或切换模式，只需修改注册表：
  ```powershell
  Set-ItemProperty -Path HKLM:\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters -Name PreemptLevel -Type DWord -Value 1  # 0=Drain, 1=L1(默认), 2=L2, 3=Hybrid
  ```
  约 2~3 秒内自动热生效。
