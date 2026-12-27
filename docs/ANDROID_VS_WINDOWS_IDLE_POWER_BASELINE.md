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
3. **阶段 2c — PSCI `C4/CL5` 瞬时弹回根因闭环与 `dada_cpupwr 26.12.18.1` 防护上线（2026-12-18 实机验证）**：
   - **现象与复现**：此前热重启后观测到 `CPU0/CPU1` 在 `PSCI_CPU_SUSPEND(C4=0x00000004)` 出现 `65,226–195,472 次/秒` 空转，连锁触发 `Microsoft-Windows-Kernel-Power` Event 557（`HROS` 高精度单次时钟重编程 `56,286 次/秒`）及向时钟核心 `CPU0` 狂发 **`60,719 次/秒` IPI**，白烧 **`+498 mW`**（关闭 Retention 退回 WFI 功耗瞬间从 `2485 mW` 降至 `1987 mW`）；
   - **零 MMIO 硬件直测证据**：8 核独立调用 `PSCI_CPU_SUSPEND(C4)` vs `__wfi()` 对照确认：`CPU2..7` 正常深睡 `472–1747 us`（真实硬件退出延迟 Perf `+62 us` / Prime `+32 us`），而受影响态下 `CPU0/CPU1` 在 `ISR_EL1=0, HPPIR1=0x3FF, CNTV_TVAL~1 ms` 条件下于 `2–4 us` 内即返回 `rc=0`，但同条件 `__wfi()` 正常睡满 `1676–1690 us`；
   - **驱动修复（`dada_cpupwr 26.12.18.1`，子模块 `8885e46`，SHA-256 `7c0031d94b0c3dbc2fac39d5fa319035becfeb3d6bf5c330f6bc4f6e6e756340`）**：
     - `pep.c` 新增 `SmPsciSleepChecked()`：`CNTVCT_EL0` 计时检测到 `rc==0 && dt < 15 us (288 ticks) && ISR_EL1 == 0` 瞬时弹回时立即原地 `__wfi()` 兜底；单核连弹 4 次后进入 `500 ms` WFI 自适应冷却（期间不置位簇 `CL5` 位图，到期自动重探恢复）；`GET_CPU_STANDBY` 扩展至 32 ULONG 暴露每核 `PsciBounceCount[0..7]` / `PsciBounceSkipped[0..7]`；
   - **重启后实机验证**：
     - `MASK=2`（Prime `CL5`，持久化默认）：`CPU0 Irq/s = 286, C2/s = 87`、`CPU1 Irq/s = 29, C2/s = 15`、`CPU2..7 = 0/s`，`Bounce = 0`，`med = 1702 mW / min = 1633 mW`；
     - `MASK=3`（Perf + Prime `CL5` 临时压测）：`dPerfCL5 = 311 (31.1/s)`、`dPrimeCL5 = 61 (6.1/s)`、`dDeny = 3`、`rej = 0 / err = 0`、`DDR_T0 = 10/10`、`ACV0 = 4/10`，`CPU0 Irq/s = 284, C3/s = 38`，`min = 1711 mW`（零 60k/s 风暴、零弹回）。
   - **下一优先（阶段 4）**：当前空载底噪仍停留在 `~1.63–1.71 W`，源码与开机日志实锤 `dada_modem` / `dada_cdsp` / `dada_sensors` 三大 PAS 驱动开机后永久锁死 `xo/cx/mx/mxc/mss/nsp/lcx/lmx` 至最高 TURBO 档且从未释放，`dada_wlan` 关闭 PCIe ASPM L1 且未开 WMI STA PS；下一步依次推进释放三路 PAS 代理投票与 WLAN 省电。
4. **阶段 4a — 三大 PAS 驱动启动期 RPMh 代理投票释放与 CDSP 空载轮询降频（`26.12.18.1`, 子模块 `88e5a28`, 2026-12-18 实机验证）**：
   - **修复内容**：
     - **`dada_cdsp 26.12.18.1`**（`oem29.inf`，SHA-256 `f55393ae2a233c59e72d5c04f17f78445cc6788192a4e20518d22f839c6aa048`）：新增 `RpmhReadSingle()` 预读共享轨（UEFI 基线实测 `xo=3, cx=5, mxc=2`），CDSP 握手完成后释放 `nsp.lvl -> 0` 与启动期 BCM（`CO0/CE0/SN3`）、共享轨与共享 BCM 恢复至预读基线；无客户端时 `NpuTimer` 由 `20 ms (50 Hz)` 降至 `500 ms (2 Hz)`；
     - **`dada_modem 26.12.18.1`**（`oem30.inf`，SHA-256 `751dfd6780233b3b5881b93b805ee0a73dce7c4ee9fab54873ad2056b70b427d`）：握手完成后释放 `mss.lvl -> 0` 与 `CE0/SN3`，共享轨（`xo/cx/mx/mxc`）从 `count-1` 最高 TURBO 恢复至 UEFI 基线（`0x02050503`），`CN0/SN0/SH1/ACV` 恢复原值，`SH0/MC0` 回落至 `0x80`（DDR Tier 0）；
     - **`dada_sensors 26.12.18.2`**（`oem34.inf`，子模块 `a8af6af`，SHA-256 `26a7be24d1e8a838702cf80aa742b79e4f5b65460c621f9ec178f7e956f68a2a`）：修复初版 `26.12.18.1` 仅凭 SMEM RX 队列创建即提前撤除 `lcx/lmx/LP0` 导致 ADSP 卡死在 `GlinkVersionReady=0`（连带陀螺仪/传感器与 `audiopd` 扬声器失效）的问题；改为严格等待 `DadaTransportIsAdspReady()`（`gBus.VersionReady == 1`）+ 稳定窗口（兼读 SMP2P `slave-kernel` 位）后再释放 `lcx.lvl -> 0`、`lmx.lvl -> 0` 与 `LP0/CE0/SN3`、恢复 `SH1`。实机复验 `ADSP_PAS_COMPLETE st=0x00010000` → `after_proxy_unvote a0=2 a1=4 st=0x00010000`，`audiopd` 正常注册，`Gyro/Accel/Rotation` 精度 `acc=3` 实时有效，且全功能运行下亮屏待机低点维持 **`1088 mW`（`1.09 W`）**。
   - **冷启动开机 trace 实锤**：
     - CDSP：`step=0x0a before_ARC_orig a0=0x07020503` → `step=0x3d after_proxy_unvote a0=4 a1=7 st=0x0`；
     - Modem：`step=0x0a before_ARC_orig a0=0x02050503` → `step=0x2b after_proxy_unvote a0=5 a1=8 st=0x0`；
     - ADSP/Sensors：`step=0x28 ADSP_PAS_COMPLETE st=1` → `step=0x29 after_proxy_unvote a0=2 a1=4 st=0x0`；
     - GPU / Modem / Wi-Fi / Sensors / CDSP / Audio 全部 `OK / Running`。
   - **纯电池亮屏待机实测对比**：
     - `MASK=2`（Prime `CL5`）：从 `med = 1702 mW / min = 1633 mW` 降至 **`med = 1491 mW (-211 mW)` / `min = 1284 mW (-349 mW)`**（`DDR_T0 = 14/15`, `ACV0 = 12/15`, `C0 Irq = 258/s`, `dBounce = 0`）；
     - `MASK=3`（Perf + Prime `CL5`）：共享电压轨解锁后 Perf `CL5` 省电效果完全释放，进一步降至 **`avg = 1502 mW` / `med = 1303 mW` (`1.30 W`) / `min = 1224 mW` (`1.22 W`)**（相比 `MASK=2` 再省 `-188 ~ -225 mW`，`dPerfCL5 = 557 (37/s)`, `dPrimeCL5 = 39`, `dDeny = 5`, `dBounce = 0`, `rej = 0`, `err = 0`, `C0 Irq = 378/s`）。
   - **剩余差距（距安卓亮屏 `1.00 W` 仅差 `~220–300 mW`）**：下一步推进 **阶段 4b — `dada_wlan` PCIe ASPM L1 恢复 + WMI STA Power-Save**。
5. **阶段 4b — `EnableClusterIdle=3` 持久化 + `dada_wlan 26.12.18.2` 全 AP 802.11 STA Power-Save（子模块 `00a4fff`, 2026-12-18 实机验证）**：
   - **根因定位**：
     - 实机 `DADA_WLAN_POWER_IOCTL` 确认 `twt_enable0/1 = 3`、`ap_he_twt = 0`（802.11ac AP `7Night_5G` 不支持 HE TWT），原 `twt.c` 把 `WcnStationPower(TRUE)`（`WMI_STA_POWERSAVE_MODE_CMDID 0x9001`）绑定在 TWT 能力门控之后，导致 WCN7861 永远停留在 CAM 常醒模式；
     - `26.12.18.1` 初版验证中发现静默约 `25s` 后出现 `WLAN-AutoConfig 8003` 断线重连：原因为开启固件 STA PS 后硬件 Beacon 过滤不再向主机转发 Beacon，而 `stage8.cpp:725-727` 的主机侧 `WcnPeerExpired()` 仍按 `UnreachableMs (~25s)` 误判 AP 失联并调用 `WcnStage7Fail`（真实 Beacon 丢失已由固件 `WMI_ROAM_EVENTID 0xB001` 通知 `roaming.cpp`）。
   - **驱动改动（`dada_wlan 26.12.18.2`, `oem33.inf`, SHA-256 `b549f7a3fe7dbe5cc32f076c4bb930bbd1c54c36399f94243b0200470c2d3c29`）**：
     - `twt.c`：拆分 `PsAllow` 与 `TwtAllow`，新增 `TpsOnly` / `TpsAwake` 状态，所有 AP 在连续 3 秒低流量（`<32 frames/s`）后进入 802.11 STA Power-Save，突发流量或扫描/漫游/换钥/热点的同一 tick 立即唤醒（保留 `EnableStaPowerSave=0` 注册表一键开关）；
     - `twt.c` / `stage8.cpp`：新增 `WcnStationPowerActive()`，处于固件 STA PS/TWT 状态时暂停主机侧 `WcnPeerExpired()` Beacon 倒计时，退出 PS 后立刻恢复检测；
     - `pcie.c` / `driver.c` / `diag.c` / `public.h`：保留原 232B `DADA_WLAN_SNAPSHOT` ABI 不变，新增只读 `DADA_WLAN_POWER_IOCTL (0x00222008)` 暴露 `twt_state`、`ps_entries/exits` 及 Root Port (`0x007A4C23`) / Endpoint (`0x00424C23`) PCIe `LNKCAP/LNKCTL`；将 PCIe ASPM L1 恢复置于注册表门控 `EnablePcieAspmL1`（默认 `0` 安全上线，后续可免重编切换 `1` 实测）。
   - **冷启动实机验证（纯电池亮屏待机，`EnableClusterIdle=3` + `EnableGmuIfpc=1` + `EnableStaPowerSave=1` + `EnablePcieAspmL1=0`）**：
     - **零断线与延迟**：开机后 45 秒静默采样期间 **`WLAN_DISCONNECTS_SINCE_BOOT = 0`**，`tx=794->886, rx=912->1005` 全程平滑无重连；10 次 `ping -i 0.5` **`0% 丢包`，RTT `min=3.99 ms / avg=13.52 ms / max=43.95 ms`**；
     - **硬件中断与功耗**：固件硬件 Beacon 过滤生效，**`CPU0_IRQ` 从 `258–378/s` 再降至 `127/s`**（`CPU_PCT = 1.0%`）；纯电池亮屏待机稳态尾段功耗降至 **`1102–1173 mW`（约 `1.12 W`，实测最低 `1067 mW` / `1.07 W`）**，相比阶段 4a（`1224–1303 mW`）再降 **`~150–180 mW`**，距 Android 亮屏待机 `1.00 W` 基线仅差 **`~0.07–0.12 W`**。
6. **阶段 4c — 锁屏 Modern Standby 功耗审计与阶段 1 空载轮询优化（`dada_modem 26.12.18.2` + `dada_touch 26.12.18.1`，子模块 `455014d`，2026-12-18 实机验证）**：
   - **优化前锁屏基线（离线库仑计实测，`15:45:13` Event 506 → `15:49:11` Event 507，`242.9 s`）**：
     - 硬件 TI **BQ27Z561**（I2C `0x55`）剩余电量 `2872 → 2847 mAh`（消耗 `25 mAh`），平均电流 **`370.5 mA` / 平均功耗 `1.48 W`**（扣除末尾 11 秒唤醒突发约 `~1.25 W`），`powercfg /sleepstudy` 显示 `LowPowerStateTime = 0`（DRIPS 0%，`Resiliency Phase = 99.2%`）；
     - 源码审计定位三大锁屏耗电元凶：
       1. `dada_modem` `ipa.c` 24/7 `1 ms (1000 Hz)` 轮询 + `transport.c` 24/7 `2 ms (500 Hz)` 轮询，且 `DadaIpaRx()` 每次被 `dada_wwan` 的 `100 ms` 空闲读循环调用都会额外触发 `WakeEvent`；
       2. `dada_touch` `driver.c` 未注册 `GUID_CONSOLE_DISPLAY_STATE` 回调，熄屏期间持续 `8 ms (125 Hz)` 轮询 SPI/GPIO；
       3. `dada-display/command.c` 熄屏仅发 MIPI DCS `0x28 (Display Off)` 未发 `0x10 (Sleep In)`（留待阶段 2 注册表门控验证）及 `dada_wlan` `EnablePcieAspmL1=0`。
   - **阶段 1 驱动改动（子模块 `455014d`）**：
     - **`dada_modem 26.12.18.2`**（`oem35.inf`，SHA-256 `b17704563a0e28cd6204a97a137c1d8ac41685531ed7002693b371a0143e1d1b`）：注册 `GUID_CONSOLE_DISPLAY_STATE`；GLINK 活跃期（`< 1 s`）保持 `2 ms`，静默后降至 **亮屏 `50 ms` / 熄屏 `250 ms`**；IPA 数据面保留 `< 4 ms` `50 us` NAPI 突发和 `< 2 s` `1 ms` 低延迟窗口，静默 `>= 2 s` 后降至 **亮屏 `20 ms`（高于 Perf CL5 `9.144 ms` 门槛）/ 熄屏 `100 ms`**，并移除 `DadaIpaRx()` 无效 `WakeEvent` 唤醒。
     - **`dada_touch 26.12.18.1`**（`oem36.inf`，SHA-256 `bd9f22153dd29ef80534ed8d3cb7211404ab993f46465dcb144923e733d9280b`）：注册 `GUID_CONSOLE_DISPLAY_STATE`；熄屏释放残留触点并暂停 `8 ms` 轮询（仅留 `2000 ms` 兜底心跳），亮屏瞬间 `1 ms` 立即恢复。
   - **重启后离线锁屏 Modern Standby 实测（`16:31:03.957` Event 506 → `16:36:03.834` Event 507，精确 5.00 分钟，硬件 `BQ27Z561` + `DadaCpuPower` 采样）**：
     - **纯锁屏稳态段（`16:31:41.1` → `16:34:11.2`，`150.1 s`，Resiliency 自动冻结后台脚本无采样扰动）**：
       - 库仑计消耗 `2627 → 2617 mAh`（`10 mAh / 150.1 s`），折算平均电流 **`239.8 mA`**、平均功耗 **`950 mW`（`0.95 W`）**；
       - 瞬时硬采样：`3963 mV / -249 mA / 986.8 mW`（`0.99 W`）与 `3961 mV / -256 mA / 1014.0 mW`（`1.01 W`），电池温度从 `30.8 °C` 降至 `30.0 °C`；
       - **首次突破 `1 W` 以下（`0.95 W`）**；含锁屏切换初始段（`16:31:07.1` → `16:34:11.2`，`184.1 s`，`13 mAh`）平均 **`254.2 mA` / `1.00 W`**，相比优化前（`1.48 W` / 稳态 `~1.25 W`）直降 **`~300–480 mW`（-32% ~ -36%）**；
     - **亮屏稳态下探**：锁屏前亮屏稳态低点 **`1088.7 mW`（`1.09 W`）**，`CPU0_IRQ` 最低下探至 **`107.9/s`**；
     - **CPU 睡眠遥测与阶段 2 线索**：锁屏 `150.1 s` 内 `PrimeCL5` 仅 `+1`（大核簇几乎 100% 持续深睡），而 `PerfCL5` 为 `+8095`（`53.9/s`，约每 `18.5 ms` 被唤醒一次），剩余锁屏耗电主力明确指向：OLED 面板未进 MIPI DCS `0x10 Sleep In`（估算 `~250–400 mW`）、`dada_wlan` PCIe ASPM L1 未开（`EnablePcieAspmL1=0`，估算 `~150–250 mW`）以及 `dada_keys` 熄屏 `30 ms (33 Hz)` 轮询。
7. **阶段 4d — `dada_wlan` PCIe ASPM L1 实机启用与 `qcdxkm8750 32.0.8750.247` OLED `0x10 Sleep In`（子模块 `fc9e0b5`，2026-12-18 实机验证）**：
   - **第 1 项：`dada_wlan` `EnablePcieAspmL1 = 1`（免重编注册表切换，`HKLM\SYSTEM\CurrentControlSet\Services\dada_wlan\Parameters`）**：
     - **PCIe 链路硬件确认**（`DADA_WLAN_POWER_IOCTL`）：Endpoint `LNKCTL` `0x10210000 → 0x10110002`、Root Port `LNKCTL` `0x30210008 → 0x3011000A`（双端 ASPM L1 生效，链路同时从 Gen2 降至 Gen1），`aspm_restored = 1`，唤醒后 ASPM L1 与 STA PS（`twt_state = 2`）完好零异常；
     - **实测功耗**：
       - 亮屏待机稳态（`DisplayOn = 1`，锁屏前 30 秒）下探至 **`1.00 W`（瞬时最低 `937.0 mW` / `-238 mA`）**，首次追平 Android 亮屏待机 `1.00 W` 基线；
       - 锁屏 Modern Standby 稳态瞬时功耗降至 **`929.4–968.3 mW`（`-236 ~ -246 mA`）**，再降 **`~50–60 mW`**，电池温度降至 `29.0 °C`（由于 MHI `wake_asserted = 1` 尚未切入 M2/M3，暂只释放 L1 PHY 节电而非完整 L1.2）。
   - **第 2 项：`qcdxkm8750 32.0.8750.247`（`oem37.inf`，子模块 `fc9e0b5`，SHA-256 `f31fe80dd76a3ea69418f5941626aa0c7c3a07a2ea2ccd956c8608b88519c0c6`）**：
     - 参照小米 15 原厂 O3 设备树 `qcom,mdss_dsi_o3_42_0d_0a_dsc_cmd`（`off-command-state = "dsi_hs_mode"`, `on-command-state = "dsi_lp_mode"`），在 `dada-display/command.c` 新增 `DadaPanelPowerEx()`，并在 `qcdx_display.c` 动态读取 `EnablePanelSleepIn`（默认 `0`，支持免重启实时切换 `1/0`）：
       - 熄屏：`0x28 Display Off (HS)` → `20 ms` → `0x10 Sleep In (HS)` → `120 ms`；
       - 亮屏：`0x11 Sleep Out (LP)` → `120 ms` → `0x29 Display On (LP)` → `20 ms`，随后自动重刷 DBV 亮度 / HBM / DC 调光 / 刷新率与 DPU 首帧；
     - **实机亮熄屏与锁屏待机实测**（`EnablePanelSleepIn = 1`，注：本次开机因 INF 更新 `EnableGmuIfpc` 暂为 `2`，已恢复写回 `1` 待下次重启叠加）：
       - 5 秒短按亮熄屏与 4 分钟深睡唤醒均 **一次正常点亮、亮度与触控即时恢复**；
       - 锁屏稳态（`DisplayOn = 0`）硬件 `BQ27Z561` 瞬时功耗直降至 **`634.6–665.9 mW`（`-162 ~ -170 mA` / `0.63–0.67 W`）**，仅 OLED `0x10 Sleep In` 单项即再省 **`~295–335 mW`**；
       - `195.3 s` 锁屏含唤醒 `20.5 W` 突发总耗 `14 mAh`（扣除 3 秒唤醒突发 `~4.6 mAh` 后纯休眠约 `~0.67–0.70 W`），电池温度降至 **`28.4 °C`**，`PrimeCL5` 3 分 15 秒仅 `+4`；
       - 相比本日锁屏优化起点（`1.48 W` / `370.5 mA`），锁屏待机功耗累计下降 **`~810–850 mW`（-55% ~ -57%）**。
8. **阶段 4e — `dada_cpupwr` Windows S0ix DRIPS（Platform Idle State）与 SM8750 `0x0200C354 (apps-pc)` 实机验证及“睡死”根因闭环（2026-12-18）**：
   - **DRIPS 协议层验证（`dada_cpupwr 26.12.18.3`）**：
     - 在 `pep.c` 实现 Windows 11 V2 Coordinated Idle States（`PEP_NOTIFY_PPM_QUERY_PLATFORM_STATES = 1`、`QUERY_COORDINATED_STATES`、`QUERY_COORDINATED_DEPENDENCY`（`LooseDependency = TRUE`）、`QUERY_PLATFORM_STATE_RESIDENCIES` 及 DPM `DEVICE/COMPONENT_IDLE_CONSTRAINTS`）；
     - 实机握手 `Mode = 2`，锁屏后实测稳定进入 `PlatformState = 0`（`PreExec = Entries = Complete = 553`，驻留 `42,805 ms`，`ResQueries = 26`，平均单次睡眠 `325–399 ms`）；
     - **叠加 `EnableGmuIfpc = 1` + `OLED 0x10 Sleep In` + `ASPM L1` 时的实测极值**：亮屏稳态下探至 **`926.6–937.9 mW`（`0.93 W` / `-241 mA`，首次低于 Android 亮屏 `1.00 W` 基线！）**，锁屏稳态下探至 **`593.4 mW`（`0.59 W` / `-154 mA`）**；
   - **长时锁屏“睡死”（短按电源键无反应）根因定位与安全回退**：
     - 进入 DRIPS 约 `52 s` 后（`18:12:24`），系统无蓝屏（Event 41 `BugcheckCode = 0`、`ConnectedStandbyInProgress = true`、**`PowerButtonTimestamp = 0`**），完全接收不到电源键事件；
     - **根因**：小米 15 WoA 的 `dada_keys` 并未接入硬件 GIC/PDC 唤醒中断，而是靠 `30 ms` `WDFTIMER` 轮询 PMIC 电源键；一旦 PEP 声明 `PlatformStateCount = 1` 让 Windows 进入 Deep / Directed DRIPS，OS 会压制非唤醒定时器或把 `dada_keys` 切入 D3（`WdfTimerStop`），导致手机在深度 DRIPS 下彻底听不到电源键；
     - **安全处置**：已在手机端实时 IOCTL 否决 DRIPS（`SET_PLATFORM_IDLE(0)`）并持久化 `EnablePlatformIdle = 0`（已落盘），同时源码默认值改为 **`0`（默认关闭）**；保留 DRIPS 完整代码框架，待未来 `dada_keys` 接入硬件 GIC/PDC 电源键唤醒中断后再安全开启。
9. **阶段 4f — `dada_keys 26.12.18.1` 真硬件唤醒中断（`ACPI\DADK0001` / `GSIV 778`）改造与 DRIPS 深度休眠“一按即亮”闭环（子模块 `f9e7dac` + DSDT `rev 13`，2026-12-18 实机验证）**：
   - **ACPI `Device (KEYS)` 节点（`Dsdt.asl` `rev 12 → 13`）**：
     - 参照同 SoC `hummerPkg` 架构与小米 15 原厂 `dada.dtb`（SPMI PMIC Arbiter 0 EE0 → PDC pin 1 → GIC SPI `0x2EA (746)` → **Windows `GSIV 778`**），新增 `Device (KEYS)`：`_HID "DADK0001"`、`_S0W = 0`（S0 现代待机期间保持 D0 唤醒能力）、SPMI0 `core/cnfg/obsrvr/chnls/intr` MMIO（严格避开 XPU/Stage-2 保护的 PDC `0x0B220000`）与 `Interrupt (ResourceConsumer, Level, ActiveHigh, ExclusiveAndWake) { 778 }`；
     - 先核验本地原版 `Dsdt.asl` 编译产物与手机在线 DSDT（`rev 12`）SHA-256 100% 一致（`6b7bb8c3...`），再通过微软官方 ARM64 WDK `asl.exe /loadtable` 写入注册表覆写 `HKLM\SYSTEM\CurrentControlSet\Services\ACPI\Parameters\DSDT\XIAOMI\DADA____\0000000d`（免刷 UEFI 即时生效，源码同步落入 `sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg/AcpiTables/Dsdt.asl`）。
   - **`dada_keys 26.12.18.1` 真硬件中断驱动（`oem40.inf`，子模块 `f9e7dac`，SHA-256 `648f74bfe449abe31e1a2d39677868e0e9e1fb27eb8f646407cf7606faa9b091`）**：
     - 兼容 `ACPI\DADK0001`（主路径）与 `ROOT\DADAKEYS`（回退路径）；接入被动级 `WDFINTERRUPT`（`EvtInterruptIsr / Enable / Disable`），配置 PMK8550 PON HLOS（`PPID 0x013`, `APID 581`, mask `0xC0`）与 PM8550 GPIO6（`PPID 0x18D`, `APID 610`, mask `0x01`）双边沿硬件中断与 SPMI Arbiter `PIC_ACC_ENABLE`；
     - 在 `Start()` 与 `Isr()` 内加入基于 `OWNER0_ACC_STATUS (0x0C4C0000)` 的意外 EE=0 APID 防风暴自动屏蔽，并新增 `DK_GET_IRQ (0x226088)` 64 字节诊断 IOCTL；
     - **空闲 `0 Hz` 零轮询**：仅在硬件中断唤醒、按键消抖（高分辨率 10 ms 定时器）或连按期间运行定时器，松手后彻底停表；实机 5 秒静置 `Samples 404 → 404 (+0)`、`IrqTotal 20 → 20 (+0)`、`Spur = 0`、`BootMask = 0`、`D0Out = 0`、`RawVec = 778`、`TransVec = 0xB00`、`Wake = 1`。
   - **重新解锁 Windows S0ix DRIPS（`EnablePlatformIdle = 1`）实机深度休眠验证**：
     - 在零反弹启动（8 核 `Bounces = [0,0,0,0,0,0,0,0]`）下锁屏静置 **3 分 02 秒（`19:40:01` Event 506 → `19:43:03` Event 507，含 `19:41:06 Disconnected: Policy Setting` 深度断网 DRIPS，远超此前 ~52 s 睡死点）**；
     - 实测进入 DRIPS **`845` 次**，累计协调平台睡眠驻留 **`173,450 ms`（`173.45 s` / `95.3%` 硬件 DRIPS 驻留率！）**，8 核反弹计数仍保持全 `0`；
     - **短按电源键“一按即亮”**：`19:43:03 ID=507 Power Button`，`KEYS IrqPon 2 → 8`、`Spur = 0`、`D0Out = 0`；
     - 亮屏静置瞬时功耗下探至 **`895.3 mW`（`-222 mA` / `0.90 W`）**（再创亮屏新低；注：本次开机后 5 分钟内后台 `MsMpEng` 仍周期性爆发 6–9 W 扫描，干净 11 分钟稳态锁屏 `SID=610` 已测得 `665 mW`，DRIPS 下限 `593.4 mW`）。
   - **SM8750 硬件 `0x0200C354 (cluster-ss3 / apps-pc)` 零反弹终极裁决与 4 分钟稳态压测（2026-12-18 实机验证）**：
     - **21 秒验证**：在 8 核零反弹（`Bounces = [0,0,0,0,0,0,0,0]`）与 `ACPI\DADK0001` 真硬件 `GSIV 778`（PDC pin 1）加持下，实时开启 `SET_PLATFORM_IDLE(3)` 并短按锁屏 ~21 秒：QTEE **`20 / 20 = 100%`** 接受 `0x0200C354 (apps-pc)`（`Den = 0`、`Rej = 0`、`Err = 0x0`），单次睡眠均值达 **`1,055 ms`**，电源键秒醒；
     - **4 分 11 秒纯硬件无扰动稳态压测（`20:04:02` Event 506 → `20:08:12` Event 507，`250.9 s`，零后台脚本）**：
       - **全程不触发 Windows 耗电预算告警**（无 `Austerity Battery Drain Budget Exceeded` 退出），一气呵成连睡 4 分 11 秒；
       - **97.5% 真平台 DRIPS 驻留率**：DRIPS `Trans 865 → 1407 (+542)`、`ResMs 194,545 → 438,403 (+243,858 ms / 243.86 s)`；
       - **`apps-pc` 稳定高频入睡**：`AppsAtt +542`、**`AppsEnt +408`**（`Den +134` 为正常 OSI 竞争自动回落 CL5）、**`Rej = 0`、`Err = 0x0`**、8 核 **`Bounces = [0,0,0,0,0,0,0,0]`**；
       - **SleepStudy 硬件库仑计端到端总功耗（`SID=613`）**：`10,801 → 10,759 mWh`（`42 mWh / 250.9 s`），含锁屏前 6 秒入睡与唤醒过渡的**全段实测平均功耗仅 `602.6 mW`（`0.60 W` / `~151.8 mA`）**（纯稳态 `~570–590 mW`），较同口径 `DRIPS=0` 锁屏（`SID=610` `665 mW`）再降 **`62.4 mW`（-9.4%）**，较本日起点（`SID=434` `1,701 mW`）累计狂降 **`1,098 mW`（-64.6%）**；电池温度 4 分钟内从 `30.2 °C` 降至 `29.1 °C`（`-1.1 °C`），短按电源键一按即亮（`KEYS Pon 12 → 24`、`Spur = 0`、`D0Out = 0`）；
     - **持久化开关上线（`dada_cpupwr 26.12.18.4`，`oem41.inf`，子模块 `6dde1f7`，已签名 SHA-256 `0cca38575b046f4e614bc47c059b185203592832677e41b463b9395b314bc69f`）**：
       - 在 `power.c` 新增 `EnableAppsPc` DWORD 注册表开关（源码默认 `0`，仅当 `EnablePlatformIdle = 1` 且 `EnableAppsPc = 1` 时开机自动启用 `0x0200C354`）；
       - 已部署至手机并核验 `Start = 0`、`ExpandString` 相对路径 `System32\DriverStore\...` 无误，设置 `EnablePlatformIdle = 1` + `EnableAppsPc = 1` 并落盘刷新。
   - **49 分钟长时锁屏零扰动实战压测（`standby-power-test.ps1`，`20:18:17 → 21:08:23`，2026-12-18）**：
     - **稳定性满分**：连续锁屏 **48 分 48 秒**（`20:18:40` Event 506 → `21:07:28` Event 507），**DRIPS 平台驻留 `2,899.74 s`（占纯锁屏时长 `99.0%`！）**，`0x0200C354 (apps-pc)` 成功进入 **`1,361` 次**（`Rej = 0`、`Err = 0x0`），8 核 **`Bounces = [0,0,0,0,0,0,0,0]`**；`dada_keys`（`GSIV 778`）50 分钟内仅触发 `4` 次按键中断（锁屏+解锁各 2 次）、`Spur = 0`、`D0Out = 0`、**一按即亮**；电池温度从 `30.4 °C` 降至 **`24.4 °C`（`-6.0 °C`）**；
     - **硬件库仑计与分段功耗真相**：
       - 全程（`50.1 min`，含锁屏前 23 s + 解锁后 55 s 亮屏与 Wi-Fi 重连）：`BQ27Z561` `2714 → 2514 mAh`（`Soc 66% → 61%`，`FullMah` 稳定 `4151 mAh` 未漂移，`200 mAh / ~775.3 mWh`），全段均值 `928.5 mW`（`239.5 mA`）；
       - **前 11.03 分钟（`SID=414`，`Adaptive Connected Standby`）**：`10,492 → 10,360 mWh`（`132 mWh / 661.6 s`）= **`718.2 mW`（`~185 mA`）**；
       - **后 37.84 分钟（`SID=416`，`20:29:48` 切入 `Disconnected: Policy Setting` 断网待机）**：扣除解锁后 55 s 亮屏开销（`~40 mWh`）后约 `~590 mWh / 2270.5 s` = **`~935 mW`（`~241 mA`）**，48.9 分钟纯锁屏加权均值 **`~885 mW`（`~229 mA`）**；
     - **新定位的下一大耗电元凶（非 CPU）**：CPU 已 99.0% 深睡在 DRIPS/`apps-pc`，但 `20:29:48` 切入 `Disconnected: Policy Setting` 后功耗反升 `~217 mW`；读回 `DADA_WLAN_POWER_STATUS` 发现 `wake_asserted = 1`（WCN7850 MHI 始终停在 M0 未进 M2/M3，PCIe 未进 L1.2）且 `twt = 0`，21:07:28 唤醒时触发 `WLAN-AutoConfig 8003/8000` 断线重连——说明断网长睡后 WCN7850 失去 AP 省电同步且未切 MHI M2/M3，是下一步将长时锁屏压进 `0.35–0.50 W` 的最大突破口。
   - **DRIPS / `apps-pc` 轻按电源键吞按修复（`dada_keys 26.12.18.2`，`oem42.inf`，子模块 `72d0e6a`，SHA-256 `3ae7b84b19abf7892d785bcdf6cf75c4e506aef49ef5aa3d5f6f4eef1d52e686`）**：
     - **根因**：`WDFTIMER` 底层携带 `EX_TIMER_NO_WAKE`，在 DRIPS + `apps-pc`（单次睡眠 ~1 s）中无法唤醒 CPU 完成 `32 ms` 软件消抖，导致快速短按在松开中断到来时 `candidate` 被翻回 `0` 而整次吞按（此前需按多下才能亮屏）；
     - **修复**：(1) 熄屏态（`display_on == 0`）利用 PMK8550 PON 硅片内置 `>= 15.6 ms` 硬件消抖直接确认电源键边沿；(2) `DkIsr` 释放设备锁后同步直推 `FlushReportsPassive()`，确保 `VhfReadReportSubmit()` 在中断返回前即送达电源管理器；(3) 极速轻触在 APSS 醒来前已松手时（`PIC_IRQ_STATUS` bit 7 置位且满足 `300 ms` 防误触发保护窗）自动补发完整按下+松开脉冲；(4) 消抖/连按定时器升级为不带 `EX_TIMER_NO_WAKE` 的真可唤醒 `ExAllocateTimer(EX_TIMER_HIGH_RESOLUTION)`（空闲仍严格 `0 Hz`）；
     - **实机连续验收**：在 `DRIPS + apps-pc`（`ResMs = 236,154 ms`，`AppsEnt = 537`）下连续测试 4 轮锁屏唤醒，**每次均单按一下立刻亮屏**；遥测精确匹配 **`PressPower = 8` / `ReleasePower = 8` / `IrqPon = 16`（完美 `1:2` 零漏按）**、`Spur = 0`、`Fail = 0`、`D0Out = 0`。
   - **永久 UEFI 镜像 `dada-woa-r63` 构建完成**：
     - 源码提交：`sources/uefi-sm8750-woa` `390124c83192aed040cfc1c4a13d883f19c26d85`；
     - 产物：`artifacts/dada-woa-r63/boot.img`（`2,084,864` 字节，SHA-256 `cf1b9f9a10dc40f255cf907689db05e5edce76556fb6398b3f11d253914ad66e`）、`DADA_UEFI.fd`（SHA-256 `77b85e317c144b02c3471ba37a488517ad337871de1e77bce4a9c90af9db3dd8`）；
     - 静态核验 EDK2 编译产物 `Dsdt.aml`（`1370` 字节，`oemrev = 13`，含 `DADK0001`，SHA-256 `123756bd447d49d99c073e95aa32f6e637013b3c649dcc56a5e8b64cc20dbfdf`）与手机当前在线实测通过的 DSDT 覆写表**逐字节 100% 一致**。
10. **阶段 4g — `dada_wlan 26.12.19.1`（WCN7850）MHI `M0↔M1↔M2` 自主低功耗 + PCIe L1SS（L1.1/L1.2）+ LTR + 空闲 BAR0 零访问（子模块 `89c01d4` + `272929c`，2026-12-19 实机验证）**：
    - **硬件能力确认**：小米 15 PCIe Root Port（Extended Cap `0x17C`）与 WCN7850 Endpoint（`0x1FC`）双端均支持完整 **L1SS（L1.1 + L1.2 PCIPM/ASPM，`L1SS_CAP = 0x461F`）**、**LTR（`DEVCAP2 bit 11`）** 及保留的 `T_POWER_ON = 0x28`；且 `dada_wlan` 运行期全部 BAR0 MMIO 均在单工作线程 `WcnThread` 上执行，具备无竞态实现 MHI 自主休眠的条件。
    - **驱动改动（`dada_wlan 26.12.19.1`，`oem44.inf`，子模块 `272929c`，已签名 SHA-256 `d666edcd04de563487c4b2e8d6f0f965708f7912262c72f3663de71c619b4eac`）**：
      - **消除空闲 BAR0 轮询**：`stage7-dp.c` 仅在 `Count > 0` 时写 RX doorbell，`ce.c` 仅在 `Ring->Head != Ring->Tail` 时写 ring doorbell，`mhi.c` 仅在 `M0 + WakeAsserted` 态轮询 `MhiExecEnv`；
      - **PCIe L1SS + LTR（注册表门控 `EnablePcieL1ss`）**：`pcie.c` 在 `EnablePcieAspmL1` 基础上按规范顺序开启双端 `DEVCTL2.LTR_EN (0x400)`、保留 `L1SS_CTL2` 的 `T_POWER_ON = 0x28`、`L1SS_CTL1` L1.1/L1.2（`epCtl1 = 0x4096000F`, `rpCtl1 = 0x4096460F`）；
      - **MHI `M0↔M1↔M2` 自主状态机（注册表门控 `EnableMhiLpm`）**：通过 `GUID_CONSOLE_DISPLAY_STATE` 区分亮屏（`1500 ms` 空闲门槛）与熄屏（`150 ms` 空闲门槛）延迟释放 `MHI_WAKE_DB`；在 `MhiProcessControlEvents` 中严格先推进 Event Ring 0 `CTXT_WP` 与 doorbell 再执行 `MhiSetState(MHI_STATE_M2)`；所有 BAR0 访问路径前自动调用 `WcnMhiEnsureAwake()`；M2 态下 `WcnWait` 放宽至 `2000 ms`；新增 `DADA_WLAN_LPM_IOCTL (0x0022200C)` 与实时开关 `DADA_WLAN_SET_LPM_IOCTL (0x0022A010)`。
    - **实机验证结果**：
      - **10 分钟零反弹锁屏压测（`00:30 → 00:40`，MHI M2 + L1.2 + `apps-pc`）**：**99.94% DRIPS**（`541.95 s / 542.3 s`）、`969` 次 `apps-pc`、`0` 反弹、`141/141` 次干净 `M0→M1→M2→M0` 循环（`TO = 0`）、电源键单按即亮；联网锁屏 `SID=324`（`4.14 min`）均值 **`681.0 mW`**，切入 `Disconnected: Policy Setting` 后的 **`SID=326`（`4.90 min`）直降至 `~600 mW`**——相比无 MHI M2/L1.2 时的 `~935 mW` 狂降 **`~335 mW`**；
      - **`26.12.19.1` 持久化开机与亮屏延迟复验（`EnablePcieAspmL1=1, EnablePcieL1ss=1, EnableMhiLpm=1`）**：开机自动生效，`epCtl2 = rpCtl2 = 0x28`、`epCtl1 = 0x4096000F`、`rpCtl1 = 0x4096460F`，历经 3 分钟自动锁屏断网再唤醒累计 **`246/246` 次 M2 循环（`TO = 0`）**；亮屏 `ping -c 10 -i 0.5` RTT 从 `26.12.18.3`（固定 `200 ms` 门槛）的 `426 ms`（最大 `768 ms`）回落至 **`51.2 ms`（最小 `5.4 ms`，0% 丢包）**。
11. **阶段 4h — `CPU0/CPU1` 热重启 PSCI 瞬时弹回活体根因闭环与 UEFI 冷复位修复（2026-12-19 实机验证）**：
    - **活体硬件证据（趁 `CPU0` 单核弹回现场 `Bounces = [12166,0,0,0,0,0,0,0]` 加载临时诊断驱动 `DadaPsciProbe` 后当场卸载清理）**：
      - 对比 `CPU0`（弹回）与 `CPU1..7`（健康深睡 `508–1764 us`）全部 48 项非安全 EL1/EL0 系统寄存器（`SCTLR/ACTLR/CPACR/TCR/MAIR/CNTKCTL/CNTP/CNTV/PMU/DBGAUTH/DBGCLAIM/MDCCINT/MDSCR/OSLSR/ICC_*`）、QGICv3 `GICR`（`CTLR/IIDR/TYPER/WAKER/IGROUPR0/ISENABLER0/ISPENDR0=0/ISACTIVER0=0/IGRPMODR0/PROPBASER/PENDBASER`）及全部 1,024 路 `GICD` SPI（`ISPENDR[1..31]=0, ISACTIVER[1..31]=0`），**全部非安全状态均零挂起且与健康核心一致**，`CPU0` 在 EL1 执行 `__wfi()` 正常睡满 `1,234.2 us`；
      - 但在同一微秒内，`CPU0` 调用 **所有** PSCI 睡眠态——`0x1 (C1 WFI)`、`0x3 (C3)`、`0x4 (C4)`、`0x01000054 (CL5)`、`0x0200C354 (SS3)`（即使 `DAIF = 0x3C0` 全屏蔽）——均在 **`0.3–0.6 us`（6–12 ticks @ 19.2 MHz）** 内返回 `rc = 0`（连同伴清醒时的 `CL5/SS3` 都直接走早退返回 `0` 而非 `-3 DENIED`，与 `CPU1` 存在挂起中断 `ISR_EL1 = 0x80` 时的早退路径完全一致）；`CurrentEL = EL1`，`PSCI_SET_SUSPEND_MODE(0)` 返回 `-3`，`PSCI_SET_SUSPEND_MODE(1)` 返回 `0` 无法清除。
    - **根因定性与处置**：
      - 实锤该弹回状态位于**非安全 EL1 不可见且不可写的 EL2（Gunyah `hyp.mbn`）或 EL3（QTEE `tz.mbn`）内部每核唤醒锁存 / 安全组 0 中断状态**，无法在 Windows EL1 侧清除；运行期由 `dada_cpupwr` `SmPsciSleepChecked()` 自动降级 WFI 冷却避免 60k/s 风暴；
      - 同步实测 `PSCI_FEATURES(SYSTEM_RESET2_AARCH64 0xC4000012) = 0`，定位 UEFI `sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg/Library/ResetSystemLib/ResetSystemLib.c` 中 `ResetWarm()` 此前优先调用架构热复位 `PSCI_SYSTEM_RESET2_AARCH64` 而非完整冷复位 `PSCI_SYSTEM_RESET`，已将 `ResetWarm()` 改为统一走 `ResetCold()`（待下次更新 UEFI 镜像一并合入；当前遇到热重启偶发弹回时执行一次关机冷启即可 100% 恢复全 8 核零弹回）。
    - **永久 UEFI 镜像 `dada-woa-r64` 构建完成**：
      - 源码提交：`sources/uefi-sm8750-woa` `73ae90325c2916af5d8747e99d665713d27adf0e`（合并 `DADK0001` DSDT rev 13 + `ResetWarm → ResetCold` 冷复位修复）；
      - 产物：`artifacts/dada-woa-r64/boot.img`（`2,084,864` 字节，SHA-256 `3842bc938e6cc99aa5d7c59b75a36969253620e0603a31a34be0b9f5b3164b48`）、`DADA_UEFI.fd`（SHA-256 `5e6fa4bfa77f2a8ea91b7815f529871d6d0a452761523504e14b7793c0c84d08`）；静态核验 `Dsdt.aml`（`1370` 字节，`123756bd...`）与在线覆写 100% 一致，`ResetSystemRuntimeDxe.dll` 反汇编确认已彻底移除 `PSCI_SYSTEM_RESET2`。
12. **阶段 4i — `qcdxkm8750 32.0.8750.248` 熄屏 MDSS/DPU12/DSI0 时钟与 `disp_cc_pll0` 门控 + 零熄屏后台轮询（子模块 `a7b28d0`，2026-12-19 实机验证）**：
    - **驱动改动（`qcdxkm8750 32.0.8750.248`，`oem45.inf`，子模块 `a7b28d0`，已签名 SHA-256 `625b76a2af778e1b...`）**：
      - **消除熄屏后台轮询唤醒**：`QcdxColorPoll` 与 `QcdxPhysDpHotplugTick` 在 `!PanelOn` 熄屏期直接返回，消除此前每 `250 ms`（4 Hz）的 `config.bin` UFS 文件打开与每 `1.5 s` 的 `dada_power` 轮询；
      - **分级熄屏 MDSS 门控（`EnableMdssGating` 注册表动态开关，默认 `0` 安全上线，支持免重启切换 `1 / 2`）**：
        - **Level 1**：启用 `DISP_CC_MISC_CMD (0x0AF0F000) |= 0x10`（SM8750 MDP 硬件动态门控），熄屏发完 `0x28 + 0x10` 并安全挂起 `DpuTimerPoll` 与全部 DPU MMIO（`QcdxDpuSuspendForClockGate`）后，依次关断 9 路 `DISP_CC` 分支时钟（`pclk0/mdp/mdp_lut/vsync/byte0/byte0_intf/esc0/osc/ahb`）与 `GCC_DISP_HF_AXI/AHB`（保留 `MDSS_GDSC` 不折叠以 100% 维持 UEFI 继承状态）；
        - **Level 2**：叠加清除 `DSI0_CLK_CTRL (0x0AE9411C)` 强制常开位（停 HS 时钟通道）并将 `disp_cc_mdss_mdp_clk_src` 停靠至 XO 后令 `disp_cc_pll0` 进入 Standby，亮屏前严格逆序解锁恢复。
    - **实机验证结果（`EnableMdssGating = 2`，`standby-power-test.ps1`，`14:15:57 → 14:26:49`，10.95 分钟纯联网锁屏零扰动）**：
      - **稳定性与唤醒**：Level 1 与 Level 2 冒烟测试及 11 分钟深睡唤醒均 **一次秒亮**（`CsExitLatencyInMs = 229 ms`，`MonitorPowerOnTime = 194 ms`），唤醒后 DPU12 + UBWC 零报错（`enabled=1, ubwc=1, ubwcErr=0x0, gopFallbacks=0, flips=2450/2450`），`dada_wlan` `M1=165/M2=165/M0W=165/TO=0`；
      - **全程联网不触发耗电预算断网**：连续锁屏 **`657.25 s`（`10.95 min`）** 全程保持 Wi-Fi 连接（`DisconnectedStandby = 0`，未触发 `Austerity Battery Drain Budget Exceeded`），**HW DRIPS 驻留 `635.90 s`（`96.8%`）**，`apps-pc +379`、`Rej = 0`、`Bounces = [0,0,0,0,0,0,0,0]`，电池温度 `32.0 °C → 27.4 °C`（`-4.6 °C`）；
      - **SleepStudy 端到端联网锁屏实测功耗（`Id=8`）**：`11,277 → 11,177 mWh`（`100 mWh / 657.25 s`）= **`547.7 mW`（`0.55 W` / `~137 mA`）**，较同口径联网锁屏（`SID=324` `681.0 mW`）再省 **`-133.3 mW`（`-19.6%`）**，较优化起点（`1,701 mW`）累计狂降 **`-1,153 mW`（`-67.8%`）**，折合满电联网锁屏续航约 **`29.4 小时`**。
    - **1 小时超长零扰动锁屏压测（`14:32:08 → 15:34:48`，`62.67 min` 全窗 / `61.70 min` 纯锁屏，2026-12-19）**：
      - **硬件库仑计实测**：`BQ27Z561` `Soc 69% → 65%（-4% / 小时）`，`Rem 2,857 → 2,668 mAh`（含 58 秒亮屏与唤醒重连总耗 **`189 mAh` / `~716.3 mWh`**，全窗均值 **`685.8 mW` / `181.0 mA`**，扣亮屏后纯 61.7 分钟锁屏均值约 **`~640 mW` / `~166 mA`**），相比此前 49 分钟长测（优化前全窗 `928.5 mW / 239.5 mA`、纯锁屏 `~885 mW`）直降 **`~245 mW（-27%）`**，满电实测续航折合 **`23–25 小时`**；电池温度降至室温 **`22.8 °C`**（`27.4 → 22.8 °C`）；
      - **99.58% 硬件 DRIPS 与 206 ms 秒醒**：纯锁屏 `3,702 s` 内 DRIPS 驻留 **`3,686.45 s`（`99.58%`）**，其中断网后 `57 min`（`Id=13`）达 **`99.79%`（`3,412.1 / 3,419.4 s`）**；`apps-pc` 成功进入 **`+828` 次**（平均单次睡眠 `2.86 s`、`Rej = 0`、`Bounces = [0,0,0,0,0,0,0,0]`）；`dada_wlan` 1 小时仅触发 **`+63` 次 MHI M2 循环（`TO = 0`）**；1 小时深睡后短按电源键 **`206 ms` 秒醒**（亮屏 `197 ms`，`KeysPon +4 / Spur = 0 / D0Out = 0`），DPU12 + UBWC 全绿（`ubwcErr=0x0, gopFallbacks=0, flips=2918/2918`）。
13. **阶段 4j — SM8750 RPMh DRV2 / PDC / 原厂安卓 HyperOS `ftrace` 对比与 `CXSD / AOSD` 边界实证（`dada_cpupwr 26.12.19.4–26.12.19.11`，子模块 `e157b4a`，2026-12-19 实机验证）**：
    - **飞行模式 A/B 与只读 RPMh 审计**：
      - 7.2 分钟飞行模式（5G MPSS QMI `LPM` + Wi-Fi/BT 关）纯锁屏仍约 `~580–640 mW`，证实射频仅占 `~30–70 mW`，剩余 `~550–600 mW` 地板来自 SoC RPMh 电压轨；
      - 活体只读 `DadaRpmhProbe`（`APPS RSC DRV2 0x16520000` v3.8 + `Cmd-DB 0x81C60000`）证实：`TCS 3..6`（Sleep/Wake TCS）开机全空（`en = 0`），UEFI 遗留 5 路 ARC 高挂（`cx.lvl=5 NOM`、`mx.lvl=5 NOM`、`mmcx.lvl=1`、`mxc.lvl=2`、`xo.lvl=3 ON`）及 11 路 BCM 高挂（`MC0, SH0, SH1, SN0, SN2, SN4, MM0, CN0, CN1, IP0, QUP1`）。
    - **原厂小米 15 安卓 HyperOS 活体 `ftrace`（`rpmh:rpmh_send_msg`）与 `subsystem_sleep_state` 实测**：
      - 原厂锁屏电流 **`14–31 mA` @ `4.05 V`（`57–125 mW`）**，`aosd=19,161`、`cxsd=1,082`、`ddr=1,248`，`cxvt_state` 中 `APPS DRV2` 投票为 `0`；
      - 原厂在 Active 态即将 `cx.lvl=0`、`mx.lvl=1`、`xo.lvl=0` 及闲置 BCM 清零，并在 `TCS 3 (SLEEP0) / TCS 5 (WAKE0)` 中仅放置 5 路核心 BCM（`MC0, SH0, SH1, SN0, CN0`），且 **`SH0 (0x50004)` 必须 `commit=0`（睡眠写 `0x0`，唤醒写 `0x20xxxxxx` 且 `NOACK 0x10008`）**。
    - **`dada_cpupwr` 原子末核 `apps-pc` `SLEEP_TCS / WAKE_TCS` + `PDC (0x0B360000)` + `RSC_DRV_CTL_TCS_DATA_LO/HI` 实机验证结论**：
      - **已验证 100% 稳定（零重启）**：
        - 上游 `rpmh-rsc.c` 规范的末核原子 `TCS 3/5` 刷新（仅写 `CMD_ENABLE=0` 失效、不碰 `Control/Wait`、与 `Worker()` 通过 `RscBusy` 互斥）；
        - 实时证实 SM8750 `PDC (0x0B360000)` 为 v3.8（`0x00030800`）且开机 `pin 1`（电源键 SPMI0）默认 `0x00000004`（`IRQ_ENABLE=0`），驱动开启至 `0x0000000C` 并写入每核 ARM 定时器到 `RSC_DRV_CTL_TCS_DATA_LO/HI (0x40/0x38)` 后，**Mode 4（`MC0 + SH0(commit=0) + SH1/SN0/CN0` + `cx/mx/xo→0`）** 连续实测 **32+ 分钟（`99.38%` HW DRIPS、`+1,359` 次 `apps-pc`、`203 ms` 单按秒醒、`fail=0`）** 零崩溃，纯锁屏约 `~640–710 mW`（因 `APPS DRV2` 仍保留 6 路 UEFI 残留 BCM `SN2/SN4/MM0/CN1/IP0/QUP1` 与 `mmcx=1`，AOP 未折叠 CX/XO）；
      - **Windows WoA 当前硬边界（`26.12.19.12–26.12.19.14` 进一步精确定位）**：
        - 对照上游 `sm8750.dtsi` 修正真 APPS PDC 基址为 **`0x0B220000`**（`v3.8 = 0x00030800`，`pin 1` 电源键 SPMI0 成功由 `0x04` 开启为 `0x0C`），并直接映射 **`qcom,rpmh-stats (0x0C3F0000)`** 实时读出硬件 `aosd / cxsd / ddr` 计数；
        - 逐项二分排查 6 路 UEFI 残留 BCM（`TCS 3 BCMs → TCS 4 cx/mx/xo→0 → 唤醒 TCS 5→6`）：`MC0/SH0/SH1/SN0/CN0 + MM0 + IP0 + QUP1 + SN4 + CN1` **共 10 路 BCM 全撤票 + `SN2` 降最低地板 `0x60000001` + `cx/mx/xo→0`** 12 分钟实测 **100% 稳醒（`+562` 次 `apps-pc`、`fail=0`）**，但只要把 **`SN2 (0x50018, aggre_noc)`** 彻底撤票（`0x40000000`）即无法唤醒；
        - 在上述 10 路全撤 + `SN2` 地板的 12 分钟稳态实测中，硬件计数器仍为 **`aosd = 0, cxsd = 0, ddr = 0`**，纯锁屏功耗约 `~782 mW`——实锤要真正触发安卓级 `DDR / CXSD / AOSD`（`57–125 mW`），必须同时补齐四项外设/子系统级大工程：(1) UFS Hibern8 + PCIe D3cold 以安全彻底撤票 `SN2`；(2) `qcdxkm8750` 熄屏真断 `MDSS_GDSC` 并亮屏完整重建 DPU12/DSI0/面板以释放 `mmcx.lvl→0`；(3) 释放 `mxc.lvl→0`；(4) 通过 `SMP2P sleepstate` / SMEM 审计确保 `ADSP / CDSP / MPSS / WPSS` 子系统同步进入睡眠。
      - **最终落地策略**：保持注册表 **`EnableRpmhSleep = 0`** 安全默认（全部 `TCS 3..6` + 真 APPS PDC `0x0B220000` + `CONTROL_TCS` + `0x0C3F0000` 统计能力保留在 `dada_cpupwr 26.12.19.14` 供后续外设级睡眠框架对接），线上稳定基线维持 **`547–640 mW`（99.58–99.79% HW DRIPS、206 ms 单按秒醒、22.8 °C 室温待机）**。

   5. **`2026-12-20` ADSP 休眠根因定位与修复（`dada_sensors 26.12.20.1`，`oem60.inf`，submodule `408828c`）**：
      - **SMEM 审计定位双根因**：
        1. **SMP2P 版本协商卡死**：实测 `ADSP_IN (item 443)` 为 `ver=1, feat=1, valid=0`（与正常休眠的 `MPSS_IN (item 435) ver=1, valid=4` 一致），而旧版 `dada_sensors/transport.c` 在 ADSP 启动前把 `ADSP_OUT (item 429)` 写成了 `ver=2, valid=0` 且未发布 `"master-kernel"` 条目，导致 ADSP SMP2P 握手从未完成、`slave-kernel` (`0x6 ready+handover`) 从未发布。
        2. **50 Hz 空闲/熄屏传感器洪泛**：`dada_sensors/driver.c` 的 `IsSensorPolling()` 对 `kind <= DadaRotation` 强制每 20 ms 轮询一次（无视 `Reporting == 1` 且无视熄屏），导致 ADSP SEE 24/7 以 50 Hz（133 GLINK 包/秒）持续推流。
      - **修复与实机验证（`dada_sensors 26.12.20.1`）**：
        - `transport.c` 修复 `Smp2pOut` 强制协商 `ver=1`、发布 `"master-kernel"` 条目并触发 `DADA_IPCC_SIGNAL_SMP2P`；同时 `SeeSensorActive()` 熄屏立即返回 `FALSE`，熄屏空转轮询降频至 250 ms。
        - `driver.c` 取消 `kind <= DadaRotation` 强制轮询（仅在 `Report.State != 2` 初始就绪前或消费者开启上报时轮询，熄屏完全停止 ADSP 轮询）。
        - 重启后实测：
          - `adsp-boot-trace.txt` 首次达成 **`st=0x00010006`**（`ver_ready=1` + `slave-kernel = 0x6 ready+handover`）。
          - `ADSP_IN (443)` 完整发布 `valid=4`（`smp2p` / `rdbg` / `slave-kernel=0x6` / `sleepstate_see=0xFFFFFFFF`）。
          - **SMEM 休眠统计**：
            - `modem (605)`：`cnt = 1,303 → 1,318`，`acc = 389.36s → 394.33s`（**99.0% 休眠**）
            - `adsp (606)`：从 **`0 / 0.00s`** 飙升至 **`cnt = 27,221，acc = 230.43s`**（**92.8%–95%+ 休眠！**）
            - `cdsp (607)`：`cnt = 3, acc = 1.47s`（**已休眠**）
            - `apss (631)`：从 **`0 / 0.00s`** 首次升至 **`cnt = 885, acc = 69.97s`**！
        - 配合 `dada_cpupwr` Mode 4 锁屏 2.5 分钟实测：纯 DRIPS 区间（53 s 冻结窗口）容量折算 **`~543 mW`**（瞬时 `670–690 mW`），单按秒醒；但 `aosd / cxsd / ddr` 仍为 `0 / 0 / 0`，说明当前剩余阻塞点已收敛为 **APPS 侧三大未断电外设/轨投票**：
          1. **`SN2` (`aggre_noc`) 仍保底 `0x60000001`**（需 **UFS Hibern8 + PCIe WCN7850 D3cold** 才能归零 `0x40000000`）；
          2. **`mmcx.lvl` 仍常开**（需 **`qcdxkm8750` 完整 `MDSS_GDSC` 断电 + DPU12/DSI0 唤醒重初始化**）；
          3. **`mxc.lvl` 仍常开**（依赖前两项与 DDR 自刷新）。

   6. **`2026-12-20` Phase 0 / Phase 1 / Phase 2 逐项落地与实测验收**：
      - **Phase 0 — ADSP 锁屏唤醒回归根因修复（`dada_sensors 26.12.20.4`，`oem65.inf`，submodule `ede27a6`）**：
        - **根因**：开启 SMP2P v1 后，`ADSP_IN` 暴露 `sleepstate_see`，而 `ADSP_OUT (429)` 缺少高通标准 `"sleepstate"`（`PROC_AWAKE_ID = bit 12`），导致 Windows 锁屏进 DRIPS 后 ADSP `qsh_process` 触发 `sns_watchdog.c:84` 看门狗崩溃（`slave-kernel = 0x107 FATAL`），连带陀螺仪和 `PMIC_GLINK` 充电失效。
        - **修复**：在 `ADSP_OUT (429)` 发布 `entry[1] = "sleepstate"`，亮屏置 `0x00001000`、熄屏置 `0x00000000` 并触发 `DADA_IPCC_SIGNAL_SMP2P`。
        - **实测**：锁屏唤醒后陀螺仪与充电 100% 恢复；`ADSP_IN` 为 `slave-kernel = 0x6`、`sleepstate_see = 0x0`；`adsp (606)` 保持 **`cnt = 52,001 → 52,620`（93.0% 休眠）**、`modem` **99.4%**、`cdsp` 与 `apss` 均正常休眠。
      - **UFS 4.0 硬件自动 Hibern8（`dada_cpupwr 26.12.20.1`，`oem61.inf`，submodule `b59583f`）**：
        - 实测 `storufs.sys` 将 `AHIT (0x01D84018)` 留为 `0`；驱动开机自动配置 `AHIT = 0x00000C0F`（15 ms Auto-Hibern8），实测冷启动自动生效且磁盘读写透明无误。
      - **Phase 2 — WCN7850 锁屏 MHI M3（`dada_wlan 26.12.20.2`，`oem66.inf`，submodule `84b80b2`）**：
        - 修复初版 `WcnMhiResumeFromM3` 在 `WindowLock` 自旋锁 `DISPATCH_LEVEL` 下调用 `KeDelayExecutionThread` 的问题，并拆分 `EnableMhiM3 = 1`（仅 MHI M3 + PCIe L1.2）与 `2`（M3 + PCIe D3hot）。
        - A/B 实测：**Step 2A（`EnableMhiM3 = 1`）** 锁屏进 M3、唤醒 0 超时秒连 Wi-Fi（已持久化写入注册表）；Step 2B（`D3hot`）不重启但会掉 Wi-Fi（缺少完整 Root Port L2/PERST# 暖复位）。
      - **Phase 1 — UEFI `USB0` (`ACPI\PNP0D10\0`) `_S0W / _PS3 / _PS0` 断电（`r65/boot.img`，UEFI submodule `12f52a2`）**：
        - 在 `Dsdt.asl` 为 `USB0` 补齐 `_S0W = 3` 与 `_PS3 / _PS0`（关闭 `GCC_USB30_PRIM_GDSCR 0x00139004` 与时钟分支），`iasl` 0 错 0 警；清除注册表旧版 ACPI DSDT 覆盖项后实测 `r65` 1,552 字节 DSDT（含 `_PS3 / USBS`）已正式生效。
      - **Phase 3 (Step 3A) — `qcdxkm8750 32.0.8750.249`（`oem67.inf`，submodule `7f83887`）3nm `DSI0_PLL` 锁屏停泊与重锁**：
        - 对照上游 Linux `dsi_phy_7nm.c` + `dsi_phy_7nm.xml` 新增 `EnableMdssGating = 3`，锁屏时停泊 3nm `DSI0_PLL` (`0x0AE95000`)、亮屏时按规范重新锁定并脉冲复位 PHY 数字域，实测单按秒醒、画面 100% 正常（已持久化 `EnableMdssGating = 3`）。
        - 同步确认 `EnableMhiM3 = 1` 与 `dada_cpupwr Mode 4` 叠加超过 2 分钟会触发 WCN7850 MHI 异常掉驱动，已将 `dada_wlan\Parameters\EnableMhiM3` 恢复为安全默认 `0`（保持 `MHI M2 + PCIe L1.2` 不断网）。
        - 当前全栈稳定配置（`r65` + `dada_sensors 26.12.20.4` + `dada_cpupwr 26.12.20.1` + `dada_wlan 26.12.20.2` + `qcdxkm8750 32.0.8750.249`）下，全部协处理器（MPSS/ADSP/CDSP/APSS）与 UFS/DSI0_PLL 均已休眠，但 `aosd / cxsd / ddr` 仍为 `0 / 0 / 0`，剩余硬门槛已收窄为 **`MDSS_GDSC (0x0AF09000)` 真断电 + DPU12/DSI0/3nm-PHY 完整重建**（以释放 `mmcx.lvl → 0`）。

   7. **`2026-12-20` Phase 3B — `qcdxkm8750 32.0.8750.273`（`oem91.inf`）`MDSS_CORE_GDSC` 硬断电与全管线冷恢复闭环**：
      - **核心定位（对照小米 15 官方开源显示驱动 `dada-v-oss` + 官方 `sun-sde-common.dtsi`）**：
        1. **唤醒黑屏卡死（`CTL_STATUS = 0x30`, `INTF_FRAME_COUNT = 0`）**：对照 `msm/sde/sde_hw_ctl.c` 发现 `qcdx_dpu.c` 中 3 处 SM8750 DPU 12.0 刷新寄存器偏移错误/遗漏——`CTL_MERGE_3D_FLUSH` 应为 **`0x100`**（原误写 `0x120`）、`CTL_DSC_FLUSH` 应为 **`0x104`**（原误写 `0x124`）、缺失 **`CTL_PERIPH_FLUSH (0x128)`** 及 `CTL_FLUSH` bit 30；同时 `DSC_ENC0/1` 保存长度补齐至 `0x9C`（含 `DSC_RC_MAX_QP_2` 与 `DSC_RC_RANGE_BPG_OFFSETS_0..2`），唤醒恢复时清除 `INTF_TEAR_AUTOREFRESH_CONFIG` bit 31。
        2. **唤醒偏色（发紫发绿、缺蓝色）**：对照 `sde_hw_dsc_1_2.c` 与 `sun-sde-common.dtsi` 确认小米 15 UEFI 启用 **`DSC 1.2 Native 4:2:2`（`DSC_CFG = 0x3501`）+ `DSPP SPR`（Pentile RGBG 4:2:2 子像素渲染打包）**，寄存器位于 `SPR_0 = 0x69400..0x695FC`（`0x0AE6A400`）与 `SPR_1 = 0x6A400..0x6A5FC`（`0x0AE6B400`）；GDSC 掉电将 `SPR_0/1` 清零后裸 RGB 直接送入 4:2:2 DSC。补齐 `SPR_0/1` 保存/恢复并刷新 `CTL_DSPP_0/1_FLUSH (BIT 8)` + `CTL_FLUSH (BIT 29)` 后色彩 100% 还原。
        3. **随机睡死重启竞态修复**：修复 `QcdxPanelUngateMdssLocked(..., deferDpuRestore=TRUE)` 在 `QcdxDpuRestoreSnapshot` 尚未执行前即提前清零 `MdssClocksGated` 的 140 ms 窗口竞态、补齐 `QcdxDpuSetCursorPosition` 门控检查，并补入 GDSC/PLL/DSI 切态 1~2 ms 显式稳压延时；同时保留可选开关 `EnableMdssMmcxUnvote`（默认 `0`，直接将 `mmcx.lvl` 撤至 `0` 会掉电清除 `DISP_CC` / `DISP_CC_PLL0`，后续需改用 `RETENTION` 档位或唤醒重配 `DISP_CC_PLL0`）。
      - **实机验收（`EnablePanelSleepIn = 1, EnableMdssGating = 5, EnableMdssMmcxUnvote = 0`）**：
        - 锁屏确认 `DISP_CC_MDSS_CORE_GDSCR (0x0AF09000)` 硬断电（`PWR_ON = 0`）、全时钟/PLL 停泊、OLED 进入 `Sleep-In`；连续多次锁屏→唤醒稳定点亮、色彩完全正常。
        - 纯电池锁屏静置实测（Modern Standby 挂起 93 s 窗口）：唤醒瞬间电池放电功耗低至 **`611 mW`**（电压回升至 `4245 mV`，亮屏态 `1131~1403 mW`）。

