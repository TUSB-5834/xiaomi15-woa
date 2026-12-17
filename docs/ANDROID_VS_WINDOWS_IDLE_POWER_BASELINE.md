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
1. **GPU GMU IFPC（`qcdxkm8750`, `EnableGmuIfpc=1`）**：最高优先级；安卓实测 13 分钟内即执行 220 万次 IFPC 将 GPU 压到 `24.7°C`（仅高于电池 `3.5°C`），攻克 Windows 下 IFPC 稳定性可直接消除 GX 供电轨待机静态漏电。
2. **CPU 簇级 `CL5`（`0x01000054`）与日常停核策略（`dada_cpupwr` + `powercfg`）**：
   - `pep.c` 目前已支持单核 `C4 (0x00000004)`，但 `PlatformStateCount = 0` 未暴露 `CL5 (0x01000054)` 簇级协调空闲态；
   - 桌面日常应恢复 `CPMINCORES=0%`（允许停核，仅游戏时切换全核），让 Prime 簇 (`C6..C7`) 达到安卓 98%+ 的深睡驻留率。
3. **`dada_cpupwr` 空闲去锁 `ACV` 与动态拉长轮询**：
   - `ddr.c` 在 `Tier 0` 空闲持续数秒后撤回 `ACV` 投票（当前一旦 `Tier >= 2` 即永久保持 `ACV=1`）；
   - 低负载桌面态将 `20 ms` 轮询周期自适应放宽至 `100 ms`，减少无效定时器唤醒。
4. **子系统空闲投票收敛（`dada_cdsp` / `dada_modem` / `dada_wlan`）**：无 NPU 负载时及时释放 CDSP `nsp/mxc/cx` 投票，保持与安卓 `cdsp 98.8%` 睡眠率一致。
