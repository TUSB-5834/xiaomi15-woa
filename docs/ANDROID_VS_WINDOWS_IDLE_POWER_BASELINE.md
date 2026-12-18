# Xiaomi 15 (SM8750 / dada) Android vs Windows 待机功耗与温度基线

> 采集时间：2026-12-17（同一台 Xiaomi 15 实机，通过 Android root ADB 只读采集 `/proc/device-tree` 与 `/sys`）。

## 1. 实机安卓亮屏待机基线（`aosd=0 / cxsd=0 / apss=0 / ddr=0`）
在无线 ADB 保持唤醒、系统级睡眠（`AOSD`/`CXSD`/`APSS`/`DDR`）计数全部为 `0` 的情况下，整机实测功耗与硬件 TSENS 硅片温度：

| 指标 | 安卓实测值 | 备注 |
|---|---|---|
| 整机电池功耗 | **`1.00 W`** (`4.097 V × 244 mA`) | 放电态，含屏幕/Wi-Fi/基带 |
| 电池温度 (`battery`) | `21.2°C` | 室温参考基准 |
| GPU 硅片热点 (`gpuss-0..7`) | **`24.7 ~ 26.2°C`** | 仅高于电池 `3.5~5.0°C` |
| CPU Prime 热点 (`cpu-1-*`) | **`25.1 ~ 26.2°C`** | 几乎无静态漏电 |
| CPU Perf 热点 (`cpu-0-*`) | **`27.0 ~ 30.8°C`** | 承担桌面/ADB 轻量任务 |
| DDR 温度 (`ddr`) | **`24.9°C`** | — |
| GPU IFPC 状态 (`kgsl-3d0`) | `ifpc=1`, `ifpc_count=0x21B4C7` (**2,208,967 次**), `idle_timer=80 ms`, `force_rail_on=0`, `force_no_nap=0` | 帧间毫秒级切断 GX GDSC |

## 2. SM8750 Oryon PSCI 空闲态硬件参数（实机 `/proc/device-tree`）

| 节点名 | 类型 | `arm,psci-suspend-param` | `entry-latency-us` | `exit-latency-us` | `min-residency-us` | 安卓实测驻留 |
|---|---|---|---|---|---|---|
| `WFI` | per-CPU | — | `1` | — | `1` | `cpu0`: 324.9 s / `cpu6`: 12.7 s |
| `medium-cluster0-c4` | `arm,idle-state` (Perf C0..C5) | **`0x00000004`** | `93` (`0x5d`) | `129` (`0x81`) | `560` (`0x230`) | `cpu0`: 174.5 s (93,270 次) |
| `large-cluster1-c4` | `arm,idle-state` (Prime C6..C7) | **`0x00000004`** | `172` (`0xac`) | `130` (`0x82`) | `686` (`0x2ae`) | `cpu6`: **694.1 s (98.2% 空闲驻留)** |
| `medium-cluster-cl5` | `domain-idle-state` (Perf 簇断电) | **`0x01000054`** | `2150` (`0x866`) | `1983` (`0x7bf`) | `9144` (`0x23b8`) | 簇内全核空闲进入 CL5 |
| `large-cluster-cl5` | `domain-idle-state` (Prime 簇断电) | **`0x01000054`** | `2150` (`0x866`) | `1983` (`0x7bf`) | `9144` (`0x23b8`) | Prime 簇无任务即断电 |
| `cluster-ss3` | `domain-idle-state` (SoC SS3) | **`0x0200c354`** | `2800` (`0xaf0`) | `4400` (`0x1130`) | `10150` (`0x27a6`) | 系统级深睡（需配合 CXSD/AOSD） |

## 3. 子系统睡眠驻留统计（`/sys/class/power_debug/subsystem_sleep_state`，19.2 MHz ticks）
在约 `809 s`（`15.54e9` ticks）运行时间内：
- **`cdsp`（NPU）**：睡眠 `15,367,293,854` ticks（**98.8% 处于睡眠**，`Count=86`）；
- **`modem`（MPSS）**：睡眠 `11,771,181,079` ticks（**75.7% 处于睡眠**，`Count=2184`）；
- **`wpss`（Wi-Fi）**：睡眠 `11,299,393,220` ticks（**75.0% 处于睡眠**，`Count=2138`）；
- **`adsp`（音频/传感器）**：睡眠 `7,054,325,084` ticks（**45.4% 处于睡眠**，`Count=148,450`）；
- **`aosd` / `cxsd` / `apss` / `ddr`**：均为 `0`（说明**无需系统级 AOSD/CXSD 即可实现 1 W / 25–30°C 亮屏待机**）。

## 4. Windows WoA 待机降功耗路线图（按收益与可行性）
1. **阶段 1（已完成实机验证：`dada_cpupwr 26.12.17.4` + 平衡计划 PPM 调优）**：
   - 修复 `ddr.c` 空载桌面被单核 10 ms 抖动长期锁死在 Tier 3（`8533 MT/s + 1066 MHz LLCC`）的问题，重做 `SmDdrSelectTargetTier()` 并缩短降档滞回至 `300 ms`；
   - 新增 `EnableIdleAcvRelease=1`：DDR 处于 Tier 0 满 2 秒或息屏时释放 RPMh `ACV=0`，突发 Tier ≥ 2 时自动恢复 `ACV=1`；
   - 修复 `pep.c` 硬编码 `20 ms` 绕过空闲合并的问题，空载轮询自适应拉长至 `150 ms`（亮屏）/ `1000 ms`（息屏），`SmObserve()` 底频节流至 `500 ms`，底频死区调至 `5%`，并通过 `BoostWake` 保留提频 0 延迟唤醒；
   - 平衡电源计划调优：`PROCTHROTTLEMIN1: 45% → 5%`、`PROCTHROTTLEMIN: 10% → 5%`、`CPMINCORES1(AC): 100% → 0%`、`SCHEDPOLICY / SHORTSCHEDPOLICY(AC): 2 → 5`。
2. **阶段 2（已完成实机验证：`dada_cpupwr 26.12.17.7` — CPU 簇级 `CL5 0x01000054`）**：
   - 实机探测确认 QTEE PSCI 1.1（`PSCI_VERSION=0x10001`、`CPU_SUSPEND features=0x3`、`SET_SUSPEND_MODE=0`）运行于 **OSI（OS-Initiated）模式**：非最后休眠核心传 `0x01000054` 会返回 `PSCI_RET_DENIED (-3)`，仅簇内最后一个休眠核心传 `0x01000054` 才会进入硬件 `CL5`；
   - 实测捕获 Windows 亮屏期 `PEP_DPM_SYSTEM_LATENCY_UPDATE = 13,001`（`1.3001 ms`）；将 `CL5` 延迟设为 `12,000`（`1.20 ms < 1.30 ms`，保留 `9.144 ms` 最小驻留）并实现无锁原子每簇位图（Perf `0x3F` / Prime `0x03`）最后核心协调与 `-3 DENIED` 无感回退 `C4`；
   - 注册表已先于 21:42 蓝屏复盘后安全回退为 `EnableClusterIdle=0`（见 §5.3；阶段 1 全部优化仍生效，`~33–34°C` / `~1.88–2.0 W` 100% 稳定）。
3. **阶段 3（下一优先）：GPU GMU IFPC（`qcdxkm8750`, `EnableGmuIfpc=1`）**：
   - 安卓实测 13 分钟内即执行 220 万次 IFPC 将 GPU 压到 `24.7°C`（仅高于电池 `3.5°C`）；当前 Windows `gpuT = 32.8°C` 仍有约 `0.3~0.4 W` GX 轨静态漏电，待离线根除前次 IFPC 蓝屏隐患后再恢复。
4. **阶段 4：子系统空闲投票收敛（`dada_cdsp` / `dada_modem` / `dada_wlan`）**：无 NPU 负载时及时释放 CDSP `nsp/mxc/cx` 投票，对齐安卓 `cdsp 98.8%` 睡眠率。

## 5. 阶段 1 & 阶段 2 实机对比结果（2026-12-17）

### 5.1 阶段 1（`dada_cpupwr 26.12.17.4` + 平衡计划 PPM 调优，同 USB CDP `~5.4 W` 输入）

| 指标 | 优化前（`26.12.17.3` + 默认平衡计划） | 优化后（`26.12.17.4` + PPM 调优） | 实测变化 |
|---|---|---|---|
| 空载 DDR/LLCC 状态 | 长期卡死 Tier 3 (`sh0=14080, mc0=14080`) | 稳定回落 **Tier 0 (`sh0=128, mc0=128`)** | 消除空载满频内存锁死 |
| 空载 RPMh `ACV` | 永久 `acv=1` | 空载 2 秒自动释放 **`acv=0`**（`fail=0`） | 首次实现空载 `ACV=0` |
| 电池净充入电流 (`ibat`) | `+518 ~ +601 mA` (`4.13~4.17 V`) | **`+807 mA`** (`4.223 V`) | **`+206 ~ +289 mA`（整机省电 `~0.9–1.2 W`）** |
| 推算整机亮屏待机功耗 | `~2.5 ~ 2.8 W` | **`~1.57 W`** | **下降 ~37%–44%** |
| 硅片温度 (`cpuPerf / cpuPrime`) | `37.8 ~ 39.3°C` | **`35.1 / 34.7°C`** | **`-3 ~ -4°C`** |
| SCMI 邮箱轮询 (`dq`) | `61.3 次/秒` | **`6.5 ~ 9.0 次/秒`** | **降低 ~7–9×** |
| SCMI 调频抖动 (`ds`) | `7.7 次/秒` | **`1.5 ~ 2.0 次/秒`** | **降低 ~4–5×** |
| `C4` (`C2`) 驻留 / 中断率 | `84.1%` / `5,026 中断/秒` | **`89.3%`** / **`2,727 中断/秒`** | **中断减半、深睡 +5.2%** |
| 显示与 GPU 健康 | `fault=0, ubwcErr=0` | `fault=0, ubwcErr=0, gopFallbacks=0, PREEMPT 132/132` | 零异常、零回退 |

### 5.2 阶段 2（`dada_cpupwr 26.12.17.7` — PSCI OSI `CL5 0x01000054`，纯电池拔线直测，63% 亮度）

| 指标 | CL5 关闭（`EnableClusterIdle=0`） | CL5 全核开启（`EnableClusterIdle=3`） | 实测变化 |
|---|---|---|---|
| 纯电池放电功耗 (`vbat × ibat`) | `3.864 V × -529 mA =` **`2.04 W`** | `3.885 V × -412 mA =` **`1.60 W`** | **`-440 mW`（`-21.6%`）**（含 63% 亮度 OLED） |
| `C3 (CL5)` 全核驻留率 | `0.00%` | **`82.71%`**（`CPU7` **`99.93%`**、`CPU2` `91.26%`、`CPU6` `89.45%`） | **首次在 Windows 跑通 SM8750 硬件 CL5** |
| 硬件 `CL5 (0x01000054)` 次数 | `0` | **`2,100`（Perf）+ `294`（Prime）= 2,394 次** | `denied=8`（0.33% 竞态自动回退），**`rej=0` / `err=0`** |
| 硅片温度 (`gpuT / cpuPerf / cpuPrime`) | `34.3 / 34.3 / 34.3°C` | **`32.8 / 32.8 / 31.6°C`**（电池 `23.5°C`） | Prime 仅高于电池 `8.1°C` |
| 显示与 GPU 健康 | `fault=0, ubwcErr=0` | `fault=0, ubwcErr=0, gopFallbacks=0, PREEMPT 105/105` | 零异常、零回退 |

- 构建与签名产物：`artifacts/dada-cpupwr-261217-7-signed/package/dada_cpupwr.sys`（SHA-256 `629ab3f5a0775f93d0bc520b132e8489862cbfa43c1afc7d936d45ee67755386`，子模块提交 `f81b000`，`oem23.inf`）。

### 5.3 阶段 2 稳定性回溯（`0x00000133 (0x1, 0x1E00)` 蓝屏取证与离线根因）
开启全核 `EnableClusterIdle=3`（Perf + Prime）约 2 分钟后（`21:39:26`），设备卡死 120 秒后触发 `DPC_WATCHDOG_VIOLATION 0x133 (0x1, 0x1E00)`（累计 `IRQL >= DISPATCH_LEVEL` 超过 120 秒）。实机已第一时间关闭 `EnableClusterIdle=0` 恢复稳定。

通过解码 `C:\Windows\MEMORY.DMP` 的 ARM64 页表、`KTRAP_FRAME`（`0xFFFFF80188D921D0`）及离线反汇编比对 `qcdxkm8750.sys`（`.242`）与高通官方 Gen8 WDDM KMD（`qcdxkm8480.sys`），完整闭环确认：
- **精确现场**：CPU0 处于 `KiIdleLoop -> PoIdle -> KiInterruptDispatch (IRQL=0x0B) -> qcdxkm8750!InterruptRoutine (+0xE6AC) -> GpuInterrupt(g, index=3) (+0x1650)`，且陷阱帧 **`X6 = 0x14C (GSI 332 / SPI 300 = GPU RBBM 电平中断)`**、`SMMU GFSR (X10) = 0`。
- **驱动根因**：详见专项离线审计报告 [QCDX_242_IRQ_STORM_AND_IFPC_AUDIT.md](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/docs/QCDX_242_IRQ_STORM_AND_IFPC_AUDIT.md)——核心为 `gpu.c:1303` 将 `REG_A8XX_RBBM_INT_0_MASK` 设为 `0xFFFFFFFF`（放行了 `RBBM_GPU_IDLE` 及 16 个未处理/电平保持位，且 `hardware.c:91-97` 未对重复错误位做硬件屏蔽防风暴），同时缺少 AO 域影子寄存器 `0x23B15` 预检与 4 处 GMU IFPC 残留竞态隐患。

---

## 6. 阶段 3 闭环与阶段 2b 恢复（2026-12-18 实机验证）

1. **阶段 3 — GPU GMU IFPC（`qcdxkm8750 32.0.8750.246`, `oem27.inf`）已持久化开启（`EnableGmuIfpc=1`）**：
   - 修复 `PatchPwrupReglist()`（对齐 `qcdxkm8480.sys` 68+48+70 项，消除 `SMMU CB0 FAR=0x0`）及 A8xx `GMU_AHB_FENCE_RANGE_0 = 0x80C808C0`（覆盖 `0x08C0..0x08CC`，消除多环跨环抢占 `FENCE_ERR`）；
   - **60 秒亮屏待机实测**：`gxOff = 240/240`（GX 断电占比 ~99.9%），每分钟 `19` 次 IFPC 断电/唤醒，`fErr=0, resets=0`，GPU/CPU 静息温度低至 `32.0°C / 31.6°C`，低温静息底噪省电约 `~80–150 mW`；
   - **FurMark 2 `1920×1080` Vulkan 30 秒同温对照**（起点 `44.0°C vs 43.6°C`，`--vsync 0`）：
     - **IFPC 开启**：Score **`967`**（Avg `32` / Min `30` / Max `39 FPS`，`utilAvg=93.6%`，`120` 次 IFPC 切换，**`fErr=0, resets=0`**）；
     - **IFPC 关闭**：Score **`933`**（Avg `31` / Min `29` / Max `39 FPS`，`fErr=0, resets=0`）；
     - 结论：满载自动退让零性能损失、极限 21–22W / 120°C 烤机稳定零错误。
2. **阶段 2b — CPU Prime 簇 `CL5`（`dada_cpupwr 26.12.17.7`, `EnableClusterIdle=2`）已在线验证并持久化开启**：
   - 仅启用 Prime 簇（`bit 1 = 2`，CPU6/7），不触碰承接外设 SPI 的 Perf 簇（CPU0..5）；
   - 在线热测对比（GPU IFPC 已开启，纯电池亮屏待机）：
     - 开启前（`ClusterIdleMask=0`）：`avg = 1957 mW` / `min = 1783 mW`；
     - 开启后（`ClusterIdleMask=2`）：**`avg = 1768 mW`（`-189 mW`）** / **`min = 1687 mW`（`-96 mW`）**，`primeCL5=+2`（20 秒内长期深睡）、`perfCL5=+0`、`rejects=0`、`lastErr=0`、`CPU0_Irq/s` 平稳无风暴。
   - 已写入持久化 `EnableClusterIdle=2` 与 `EnableGmuIfpc=1` 并执行 `Write-VolumeCache C:` 落盘。
