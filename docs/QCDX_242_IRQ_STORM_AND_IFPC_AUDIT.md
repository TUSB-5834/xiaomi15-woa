# `qcdxkm8750 .242` 中断风暴（`0x133`）与 GPU GMU IFPC 离线全路径审计报告

> 审计时间：2026-12-17（纯离线源码 + 转储 + 官方 Gen8 WDDM `qcdxkm8480.sys` 与上游 Linux `drm/msm` 交叉核对，未触碰真机）。

## 1. `0x00000133 (0x1, 0x1E00)` 蓝屏取证闭环（21:39:26）

### 1.1 `MEMORY.DMP` 陷阱帧硬件铁证
从 `C:\Windows\MEMORY.DMP` 解码 `KTRAP_FRAME`（`0xFFFFF80188D921D0`）并与 `qcdxkm8750.sys`（`.242`）逐条指令核对：
- **蓝屏参数**：`BugCheck 0x133 (Arg1 = 0x1, Arg2 = 0x1E00)` — CPU0 在 `IRQL >= DISPATCH_LEVEL` 累计驻留达到 `7680` ticks（**120 秒**），属于典型**电平触发中断风暴**特征（单次卡死会在 20 秒 `0x500` 触发 `Arg1 = 0`）。
- **精确调用栈**：`KiIdleLoop -> PoIdle (DISPATCH_LEVEL) -> KiInterruptDispatch (DIRQL 0x0B) -> qcdxkm8750!InterruptRoutine (+0xE6AC, LR +0xE750) -> GpuInterrupt(g, index=3) (+0x1414, PC +0x1650)`。
- **关键寄存器核对**：
  - **`X6 = 0x000000000000014C = 332`**：对应 `Dsdt.asl:41` 声明的 **`GSI 332`（GIC SPI 300 = Adreno GPU RBBM 电平触发中断）**。
  - `X1 = 3`（`GpuInterrupt` 的 `index=3`）、`X8 = 0x48`（SMMU `GFSR` 偏移）、`X9 = 0xFFFFAD85EE8A0000`（`Registers + 0xA0000`）、**`X10 = 0x0`（`GFSR == 0`）**，排除了 SMMU 全局错误。
  - 每次从 `InterruptRoutine` 返回 `PoIdle`（仍处 `DISPATCH_LEVEL`）时，若 `GSI 332` 电平线仍为高，GICv3 会在 `ERET` 下一条指令立即重新触发中断，导致 CPU0 永不降出 `DISPATCH_LEVEL`，完整卡死 120 秒后触发 `0x133 (1, 0x1E00)`（与用户观测“突然卡死约 2 分钟后蓝屏”完全吻合）。

### 1.2 `qcdxkm8750` 中断路径查出的 3 处缺陷

| 编号 | 位置 | 缺陷详情 | 影响 |
|---|---|---|---|
| **IRQ-1** | `src/qcom-gpu/gpu.c:1303` & `hardware.c:91-97` | `Gw(g, REG_A8XX_RBBM_INT_0_MASK, 0xFFFFFFFF)` 放开了全部 32 位中断。对照高通官方 `qcdxkm8480.sys`（`0x140786504/0x140786508` + `0x140045b60`）与上游 Linux `drm/msm`，官方 A8xx 仅开启 **`0x33D003C2`**（`CP_CACHE_FLUSH_TS | CP_SW` + 关键故障位），明确屏蔽 **bit 0 (`RBBM_GPU_IDLE = 0x1`)** 与其余 16 个未处理/保留位（`0xCC2FFC3D`）。且 `hardware.c:95` 仅写 `RBBM_INT_CLEAR_CMD`，对无法单靠 `CLEAR_CMD` 消去的子模块电平错误位**从未做掩码屏蔽防风暴**。 | 1. 每次 GPU 空闲都多发无用 `RBBM_GPU_IDLE` 中断，直接与 GMU IFPC 断电打架；<br>2. 任意未处理电平位一旦拉高即引发 GSI 332 无限重入风暴，120 秒必蓝屏 `0x133 (1, 0x1E00)`。 |
| **IRQ-2** | `src/qcom-gpu/hardware.c:66-100` | 未采用高通官方 `A8xHwlDeviceHandleInterrupts`（`0x140040ef4`）的 **AO 常供电域影子寄存器 `REG_A6XX_GMU_AO_RBBM_INT_UNMASKED_STATUS (0x23B15)`** 预检机制。即使来的是 GMU HFI（GSI 336）或 GMU AO（GSI 337）中断，`GpuInterrupt(0)` 仍会盲目写 `GMU_PWR_COL_KEEPALIVE=1` 并在 DIRQL 轮询 `AHB_FENCE_CTRL`（最坏 200 us）；且读 `RBBM_INT_0_STATUS (0x6A)` 未做双读稳态校验（防 `0x5C00BD00` 过渡态）和清后 `dmb sy`。 | IFPC 开启后每次 DCVS 调频或 GMU 中断都会误拉 `KEEPALIVE` 阻碍 GX 断电或引入无谓 DIRQL 忙等。 |
| **IRQ-3** | `src/qcom-gpu/wddm/qcdx_miniport.c:1307-1322` | `InterruptRoutine` 忽略中断源、每次中断都遍历全部 6 路做 **7 次无缓存 Device MMIO 读**，并在 `1311` 行和 `GpuInterrupt(4)` 重复读了两次 SMMU `CB0_FSR`。 | 显著拉长单次 DIRQL 执行时间，并放大中断风暴时的 CPU0 占用。 |

> **关于 `CL5 (0x01000054)` 关联性**：Perf 簇包含承接全部外设 SPI 的 CPU0，`CL5` 拥有 ~4.1 ms 进出延迟；修复上述 `qcdxkm8750` 中断掩码 + 风暴防护后，可先测试**仅 Prime 簇 `CL5`（`EnableClusterIdle=2`，不承接外设 SPI，且 `CPU7` 驻留率 99.93%）**，再谨慎验证 Perf 簇。

---

## 2. GPU GMU IFPC（`EnableGmuIfpc=1`）残留隐患全路径审计

`.240` 的 `0x116 (Param4=0x0D)` 蓝屏 6 处根因已在 `.242` 修复，但本次对 `.242` 全量 GX 寄存器访问与 OOB/Keepalive 路径逐行审计后，新发现 **4 处残留隐患**，必须在真机重新开启 `EnableGmuIfpc=1` 前一并根除：

| 编号 | 位置 | 隐患详情 | 修复方案 |
|---|---|---|---|
| **IFPC-1（高危竞态）** | `qcdx_miniport.c:1516-1526` (`ResetDevice`) & `1773-1823` (`QcdxPopulateDbgInfo`) vs `hardware.c:75-99` (`GpuInterrupt`) | PASSIVE/DISPATCH 路径直接写 `REG_A8XX_GMU_PWR_COL_KEEPALIVE (0x1F7E4) = 1 / 0`，与 DIRQL `GpuInterrupt(0)` **共享同一个硬件寄存器且无任何同步**。一旦 `InterruptRoutine` 在 `QcdxPopulateDbgInfo` 读 60+ 个 GX 寄存器中途退出并写 `0x1F7E4 = 0`，GX 会立刻在读中途断电返回 `0x5C00BD00` 甚至触发 AHB 总线错误。 | 严格寄存器所有权隔离：`0x1F7E4` 专供 DIRQL `GpuInterrupt(0)`，`0x1F7E5` 专供 DIRQL 抢占；PASSIVE 路径（`QcdxPopulateDbgInfo`、`GpuPerfCounter*`、`StopLocked`）统一走受 `PowerLock` 引用计数保护的 `GpuOobSet(GPU_OOB_GPU_SET)`；`ResetDevice` 经由 `DxgkCbSynchronizeExecution` 或在禁中断状态下安全执行。 |
| **IFPC-2（高危越界）** | `src/qcom-gpu/gpu.c:241-249` (`PreemptTriggerDirql`) | `GpuFencedWrite` + `GpuWaitActiveTransition`（最坏 50 ms DIRQL 忙等！）之后，若 `GMU_AO_AHB_FENCE_CTRL & 3` 仍非 0，第 244 行依然无条件调用 `PreemptEnterAperture0(g)` 写 `CP_APERTURE_CNTL_HOST (0x81C)`（不在 `FENCE_RANGE_0` 范围内！），会直接撞栅栏触发 `HOST_AHB_BUS_ERROR`。此外第 98/355 行校验条件应统一为 `(Gr(0x23B10) & 3u) == 0u`。 | 1. 若唤醒/放行栅栏超时，立即释放 `PREEMPT_KEEPALIVE=0` 并标记 `RingSwitchPending=1` 延后重试，绝不越过激活栅栏写 `0x81C`；<br>2. 缩短 DIRQL 内 `GpuWaitActiveTransition` 忙等上限（如 2 ms），超时退回 `RingSwitchPending=1` 由 Worker 500 us 后重试，避免长时间霸占 DIRQL。 |
| **IFPC-3（OOB 握手时序）** | `src/qcom-gpu/gmu.c:519-527` (`GpuOobClear`) & `gpu.c:1488-1495` (`StopLocked`) | 1. 对照 `qcdxkm8480.sys` `A8xGmuSetGpuPower (0x140049bc0..0x140049c40)`：`GpuOobClear` 未清 `0x1F991 (ackBit)`，也未轮询 **`0x1F996 (GMU_HOST2GMU_INTR_RAW_STATUS)`** 等待 `clrBit` 硬件清零，高频 `Clear -> Set` 可能丢 OOB 状态；<br>2. `StopLocked` 第 1488 行在 `GBIF_HALT`（1492–1495 行）之前就写了 `0x80000000` 清除 `OOB_BOOT_SLUMBER`，IFPC 启用时可能在停机 `GBIF_HALT` 期间 GX 掉电。 | 1. `GpuOobClear` 补齐 `GMU2HOST_INTR_CLR(ackBit)` → `HOST2GMU_INTR_SET(clrBit)` → 轮询 `0x1F996 & clrBit == 0`（至多 8 ms）；<br>2. `StopLocked` 将清除 `OOB_BOOT_SLUMBER` 移至 `GBIF_HALT` 完成之后、`GpuGmuStop` 发送 `PREPARE_SLUMBER (msg 33)` 之前。 |
| **IFPC-4（被自家中断打断）** | `gpu.c:1303` + `hardware.c:66-100` | 同 **IRQ-1 + IRQ-2**：`RBBM_GPU_IDLE` 未屏蔽叠加缺少 `0x23B15` AO 预检，会不断干扰 GMU IFPC 空闲断电计数并增加无效唤醒。 | 同 IRQ-1 + IRQ-2 一并修复：`RBBM_INT_0_MASK = 0x33D003C2` + `0x23B15` 预检 + `RBBM_INT_0_STATUS` 双读稳态校验。 |

---

## 3. `.243` 离线实施与构建签名产物（已完成）
全部 **IRQ-1~3 + IFPC-1~4** 修复已在子模块提交 `d512647` 中合入 `qcdxkm8750 32.0.8750.243`（仍保持 `EnableGmuIfpc=2` 启动安全默认档）：
- 修改文件：`src/qcom-gpu/{regs.h, gpu.h, hardware.c, gmu.c, gpu.c, wddm/qcdx_miniport.c}`、`src/dada-accelerators/qcdxkm8750.inf`（`+189 / -63` 行）。
- 干净构建产物：`artifacts/qcdxkm8750-243-build/qcdxkm8750.sys`（`sourceDirty=false`，未签名 SHA-256 `6ad9c66735ab1eaf42bc204fec6557b87bf77a06038234ab93040a8efa43cdf4`）。
- 测试签名包：`artifacts/qcdxkm8750-243-signed/`（已用与 `.242` 一致的 `dada-test.cer` 完成 `osslsigncode` 签名与离线验签通过）：
  - `qcdxkm8750.sys` SHA-256：`00111abab4d8cecffe57ad2828cc94ad17097ce4d0c179124acde376407413d9`
  - `qcdxkm8750.cat` SHA-256：`b1908ca25c278ea7199991fdf86b47fa48f75b2593fab5bd5ee9419aa823813b`
  - 反汇编已确认 `GpuInterrupt(0)` 顶部编译出 AO 影子寄存器 `0x23B15`（`+0x8EC54`），`Core()` 编译出 `0x33D003C2` 掩码。

## 4. 后续真机灰度验证计划（待用户确认时执行）
1. 部署 `.243` 签名包并重启确认基线稳定（`EnableGmuIfpc=2`、`EnableClusterIdle=0`）；
2. 在线热切 `EnableGmuIfpc=1`（免重启），观测 `ifpcCount` 递增、`ifpcFenceErr=0`、`ifpcAhbErr=0`、`ifpcTimeouts=0`，验证待机 `gpuT` 逼近安卓基线（`~25–27°C`）；
3. 单独灰度验证 `dada_cpupwr` **仅 Prime 簇 `CL5`（`EnableClusterIdle=2`）** 长时间稳定性，最后再评估是否开放 Perf 簇 `CL5`。
