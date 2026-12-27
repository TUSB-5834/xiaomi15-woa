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

## 4. `.243` 真机实测结果与 `WATCHDOG-20261217-2258.dmp` 取证

1. **基线（`EnableGmuIfpc=2`）**：`.243` 修复全部生效——系统总中断从 `~2,727/s` 降至 **`689–790/s`**，`fault=0`、`PREEMPT 128/128`、`DPU ubwcErr=0`。
2. **热开启 `EnableGmuIfpc=1` 空载验证**：空闲 GX 硬件断电成功工作——`gxOn=0`、`gxPwr=0x00000003`、`ifpcCount` 攀升至 **`22,480`（+1,124/s）**、`fencedRetry=40`、`timeout=0`、GPU 温度 5 秒内由 `47.1°C -> 40.1°C`，证明 `.243` 的 Keepalive / OOB / IRQ 修复 100% 有效。
3. **重负载唤醒触发 `SMMU CB0 Translation Fault (FAR=0x0)`**：连续跑 `gl_probe` / `VkComputeProbe` / `Dx11Dx12Probe` 后出现 `fault=4`、`resets=6` 进而黑屏 TDR；随后通过 Android ADB 将 `SYSTEM` hive `EnableGmuIfpc` 原子恢复回 `2` 并拉回 `WATCHDOG-20261217-2258.dmp`。
4. **`QCDXDBG6` 精确解码**：
   - `LastFaultRbbm=0x0`、`Pipe1/Pipe2 HwFault=0x0`、零 `0x5C00BD00`（排除了 AHB fence / Keepalive 竞态）；
   - 精确故障点：**`LastFaultFsr = 0x80000402`（SMMU CB0 `MULTI | AArch64 | Translation Fault`），`LastFaultFar = 0x0000000000000000`（访问 NULL GPU VA）**。

---

## 5. 对照 `qcdxkm8480.sys` 查透 `PatchPwrupReglist()` 与 `.244` 根治方案

对照许可参考的高通官方 Gen8 Windows KMD `qcdxkm8480.sys`（`0x1407810ec..0x1407813dc`、`0x14078bf50`、`0x140784404..0x1407844a8`、`0x140045cf0..0x140045d44`）与本仓 `src/qcom-gpu/gpu.c`，定位出导致 IFPC 唤醒后访问 `FAR=0x0` 及恢复段不全的 **5 处根因**：

| 编号 | `qcdxkm8480.sys` 官方实现 | `.243` 原有实现缺陷 | `.244` 修复 |
|---|---|---|---|
| **PWRUP-1（核心根因）** | 先完整写入 `PwrupReglist`（16B 头 + 3 段数据），**随后**才提交 `CP_ME_INIT`（`0x1407813dc`）；待 `CP_SET_SECURE_MODE 0` 后再调用 `UpdateDynamicPwrupReglist (0x14078c1d8)` 刷新 `0x8E09`。 | `Core()` 在 `CP_ME_INIT` 前将 `g->PwrupReglist.Cpu` **清零**，`CP_ME_INIT` 执行结束后才调用 `PatchPwrupReglist(g)`。若 SQE 在 `CP_ME_INIT` 阶段缓存 `IfpcListLen`/`PreemptionListLen` 为 `0`，IFPC 唤醒后 `UCHE_*_TRAP_BASE / WRITE_THRU_BASE`（`0xE06..0xE09`、`0xF04..0xF07`）全部跌回硬件复位值 **`0x0`**，立刻触发 `SMMU CB0 FAR=0x0`！ | 将 `PatchPwrupReglist(g)` 移至 `CP_SQE_CNTL=1` 之后、**`CP_ME_INIT` 之前**；`CP_SET_SECURE_MODE 0` 写完 `RB_GC_GMEM_PROTECT (0x8E09)` 后调用新增的 `UpdateDynamicPwrupReglist()` 刷新动态段。 |
| **PWRUP-2（IFPC 段严重缺失）** | Table 1（`.data 0x140577620`，**68 项** `IfpcList`）：`0x0440`、`0x058F`、`0x05EC`、12 个 SP 全局/鸡血位（`0xAE02/03/05/08/09/0A/0B/0F/6C/73/74/76`）、`0x08B6`、`0x0815 (CP_SQE_CNTL)`、`0x0850..0x0881`（50 项 `CP_PROTECT_REG`）+ `0x088F (CP_PROTECT_CNTL)`。 | 旧 `kIfpcPipe0Regs[]` 仅 **8 项**且把 `0x05EC` 写了两次，缺失 63 项（含 `CP_SQE_CNTL`、全部 51 项 `CP_PROTECT`、12 项 SP 全局寄存器）；其中 5 项 SP 寄存器被错放到 `PreemptionList`。 | 完整对齐 68 项 `IfpcList`（同时剔除读回 `0xDEAFBEAD` 未实现哨兵的寄存器以防 Gen8 芯片差异）；`0x0460`/`0x0500` 按官方移入 `DynamicList` pipe-0。 |
| **PWRUP-3（Preempt / Dynamic 段错漏 + Pipe 3 越界）** | Table 2（`.data 0x14051ea80`，43 项）含 `0x0E11`；Table 3（`.data 0x14051e900`）按特性位**跳过未启用的 Pipe 3（LPAC）**，并包含 `0x08B2 (CP_CHICKEN_DBG_PIPE)`、`0x8600`、`0x084E`、`0x08AF`、`0x8E01`，且 `0x8E09` 为单 32 位寄存器。 | `PreemptionList` 缺 `0x0E11`；`DynamicList` 的 `kAllPipes[]` **误包含未初始化的 Pipe 3**，多写了不存在的 `0x8E0A`，且漏了 `0x08B2`、`0x8600`、`0x084E`、`0x08AF`、`0x8E01`。 | `PreemptionList` 补齐 `0x0E11` 并保留 A830 写入的 `0xE04/0xE16/0xF0A/0xF0B/0xDF0`（48 项）；`DynamicList` 改为 `kActivePipes={1,2,4,5,6,7}` 跳过 Pipe 3，补齐 `0x08B2`/`0x8600`/`0x084E`/`0x08AF`/`0x8E01`，移除 `0x8E0A`，总占用 1,784 B < 4,096 B。 |
| **PWRUP-4（IFPC 标记与 Yield 载荷）** | 每次提交流在 `IFPC_DISABLE (0x101)` 与 `IFPC_ENABLE (0x100)` 之间执行 SMMU 切表；`CP_CONTEXT_SWITCH_YIELD (0x6B)` 4 个载荷字全为 `0`（`0x140045cf0..0x140045d44`）。 | `GpuRestoreDefaultRoot()`（多环/单环）切回默认页表时**未包裹 `IFPC_DISABLE`/`IFPC_ENABLE`**；`EmitYield()` 第 3 字传入了 `1u`（按 A8xx/Linux `adreno_pm4` 布局可能被解释为非零 `ADDRESS_HI`）。 | 为 `GpuRestoreDefaultRoot()` 补齐 `IFPC_DISABLE` / `IFPC_ENABLE` 包裹；将 `EmitYield()` 改为 `(0, 0, 0, 0)` 完全对齐 `qcdxkm8480.sys`。 |
| **BOOT-SAFE（永不锁死开机）** | — | 热切 `EnableGmuIfpc=1` 若触发崩溃，重启后注册表仍为 `1`，可能卡死桌面需进安卓恢复。 | 新增 **`EnableGmuIfpc=3`（一次性热测模式）**：`QcdxReloadGpuThermalConfig` 读到 `3` 后**先将注册表写回 `2` 再在内存中激活 IFPC**；任意 TDR GPU Reset 或崩溃重启都会自动回到 `EnableGmuIfpc=2` 安全态（`4` 可在线即时解除回 `2`）。 |

---

## 6. `.244` 离线构建与测试签名产物（已完成）

- 子模块提交：`sources/woa-oneplus-ace5-pro` `ccb81c3`（`sourceDirty=false`，3 files changed, `+188 / -93`）。
- 干净构建产物：`artifacts/qcdxkm8750-244-build/qcdxkm8750.sys`（`32.0.8750.244`，未签名 SHA-256 `dfd994a0cef30898de1b2a0d113ef5cc6ab11cffb6996c5fba9f7d4037d3ab9e`）。
- 测试签名包：`artifacts/qcdxkm8750-244-signed/`（与 `.242`/`.243` 使用同一 `dada-test.cer`，`osslsigncode verify` 双验签通过）：
  - `qcdxkm8750.sys` SHA-256：`cd469028be9b345fd999730250756321284d640f3514a902463e86ab946538d5`
  - `qcdxkm8750.cat` SHA-256：`407127b23ab8d26655b50762d5bcfac9289b91a99249e0b0f3c3d32f1a24650a`
  - `qcdxkm8750.inf` SHA-256：`3f7713442ed10900534d4a3ce3d50490bd885e5b535b3e6bab9a66edad81a7bc`

### 下一步真机验证步骤（已完成 `.245` / `.246` 闭环）
1. `.244` (`oem25.inf`) 首次验证了 `EnableGmuIfpc=3` 一次性安全机制，但因 `EmitYield()` 改为 `(0,0,0,0)` 且未在 `CP_ME_INIT` 后二次快照 `PwrupReglist`，GX 未进入 IFPC 断电（`ifpc=0, gxOn=1`）。
2. **`.245` (`oem26.inf`, `76553af` / `51bb4c6`)**：恢复 `EmitYield(0,0,1,0)`、在 `CP_ME_INIT` 前后双次快照 `PwrupReglist`、在 `QCT_ESCAPE_DADA_SCHED_STATS` 中新增 `ext[29..36]` GMU 诊断寄存器。
   - **突破**：SMMU CB0 `FAR=0x0` 缺页彻底归零（`fault=0, gpuFault=0`）；空载 IFPC 断电成功（`ifpc=1124, gxOn=0, gxPwr=0x3, pwrCol=0x3, fence=0x2, fErr=0, retry=2`，GPU 温度 `43.6°C -> 34.3°C`，整机待机 `1.71 W`，`CPU0_Irq/s=194/s`）。
   - **暴露唯一残余问题**：多环压测 Round 1 跨环抢占唤醒时，[gmu.c:453](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gmu.c#L453) 误用了 A7xx 的 `GMU_AHB_FENCE_RANGE_0 = 0x80C808A0`（`lower=0x8A0`, `0x32` 字节 = `12` 个 DWORD，仅覆盖 `[0x8A0..0x8AC]`），把 A8xx 移至 `0x08C0..0x08CB` 的 `CP_CONTEXT_SWITCH_*` 全部漏在白名单外。结果 `PreemptTriggerDirql` 写 `0x08C3` 每次都撞栅栏报 `FENCE_ERR` 而不置 `WRITEDROPPED1` 也不唤醒 GX（`2.5 ms × 848 次 ≈ 2.12 s` 撞上 2 秒 WDDM 引擎重置；`EnableGmuIfpc=3` 保护自动退回 `2`，零蓝屏）。

---

## 7. `.246` 最终根治与真机实测通过（`32.0.8750.246`, `oem27.inf`）

- **提交**：子模块 `7529799`，主仓 `cf92a33`（`sourceDirty=false`，签名 `qcdxkm8750.sys` SHA-256 `2e61621274720b3500d35314e3e0f5102e7c60c7e703a99a662753779fad1a38`，`osslsigncode verify: Succeeded`）。
- **改动**：
  1. `src/qcom-gpu/gmu.c`：`REG_A6XX_GMU_AHB_FENCE_RANGE_0 (0x23B11)` 修正为 **`0x80C808C0u`**（对齐 Linux 主线 `a6xx_gmu.c` A8xx 与 `qcdxkm8480.sys` A8xx `lower=0x8C0`，覆盖 `[0x8C0..0x8CC]`）。
  2. `src/qcom-gpu/gpu.c`：`PreemptTriggerDirql()` 进入 `PreemptEnterAperture0()` 后若原 aperture 非 0，补写一次 `0x08C3` 低 32 位。
  3. `src/qcom-gpu/wddm/qcdx_escape.c`：新增只读诊断字段 `ext[37]=LastFenceStatus`、`ext[38]=FENCE_RANGE_0 (0x23B11)`。
- **真机实测结果（`EnableGmuIfpc=3` 一键热测 + 3 轮跨环多环压测）**：

| 阶段 | `ifpc` 计数 | `gxPwr` / `pwrCol` / `fence` | `retry` | `tmo` | `fErr` | `ahbErr` | `resets` | `fault` |
|---|---|---|---|---|---|---|---|---|
| **BASE (`EnableGmuIfpc=2`)** | `0` | `0x0 / 0x0 / 0x0` | `0` | `0` | `0` | `0` | `0` | `0` |
| **IFPC_IDLE (`en=3 -> reg=2, act=1`)** | **`1124`** | `0x3 / 0x3 / 0x2` (`gxOn=0`) | `2` | `0` | `0` | `0` | `0` | `0` |
| **Round 1 (GL + VK + DX11/12)** | **`3934`** (`+2810`) | `0x3 / 0x3 / 0x2` (`gxOn=0`) | `7` (`+5`) | `0` | **`0`** | `0` | **`0`** | **`0`** |
| **Round 2 (GL + VK + DX11/12)** | **`5620`** (`+1686`) | `0x3 / 0x3 / 0x2` (`gxOn=0`) | `10` (`+3`) | `0` | **`0`** | `0` | **`0`** | **`0`** |
| **Round 3 (GL + VK + DX11/12)** | **`7306`** (`+1686`) | `0x3 / 0x3 / 0x2` (`gxOn=0`) | `13` (`+3`) | `0` | **`0`** | `0` | **`0`** | **`0`** |

- **压测后 `QcdxTraceDump` 全量核验**：
  - `fRange0 = 0x80C808C0`，`lastFSt = 0x0`，`pwrup = (ifpc=68, pre=48, dyn=70)`；
  - `gpuOnline=1, lastFailed=0x0, gpuFault=0x0, fault=0, submit=987`；
  - `PREEMPT: multiRing=1 nrRings=4 level=1 curRing=2 state=0, trig=161 done=161 fault=0 timeout=0`；
  - `RINGS sub=[89,886,12,0] done=[90,886,15,0]`；
  - `DPU flips=640/640, ubwcFlips=627, ubwcErr=0`；
  - `CPU0_Irq/s = 203..332/s`（零中断风暴）；空载 `gpuT` 最低降至 `35.1°C`。

**结论**：Adreno 830 **GPU GMU IFPC + 多环硬件抢占** 在 `.246` 上已实现 **零故障、零重置、零 `FENCE_ERR`、零超时** 闭环通过。下一步可由用户决定是否切换持久化 `EnableGmuIfpc=1`，并继续验证 CPU Prime 簇 `CL5`（`dada_cpupwr EnableClusterIdle=2`）。
