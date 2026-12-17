# `qcdxkm8750` `32.0.8750.242`：智能 DVFS + CPU/GPU 共享热预算

## 1. 痛点与根因
在小米 15（SM8750-AB，Oryon CPU + Adreno 830 共享均热板/硅片热预算）运行《原神》等 CPU/转译瓶颈游戏时，旧版 `GpuResponsiveDemand()` 存在明显的“高频棘轮锁定”问题：
- 任意单个 20 ms 采样窗口 GPU 负载 `>= 55%` 即执行 `khz[current] * 2`，直接顶到 `1100 MHz`（OPP 14，GX 电压档位 **448 / TURBO_L1**）。
- 随后按 `busy / 45` 计算需求，导致即便 GPU 负载只有 `40%`，需求仍为 `40 / 45 = 88.9% >= 87.5%`，死锁在 `1100 MHz` 无法降频。
- `660 MHz`（OPP 8）对应的电压档位仅为 **144 / SVS_L0**，是 `1100 MHz` 档位（448）的不到三分之一。实测手动锁 `MaxGpuKhz=660000` 后，GPU 温度立降 **`-13.1°C`**（`108.1°C -> 92.6~95.0°C`），Oryon CPU 性能释放从 **`13.9%`** 飙升至 **`40.8~57.8%`**，GPU 提交吞吐量提升 **`+67.7%`**（`377.3/s -> 632.8/s`）。
- 同时，旧版 `GovernLocked()` 虽已映射 `TSENS0/TSENS1`（`GpuCpuTemperature()`），但从未参与 GPU 频率上限调控。

## 2. `.242` 实现方案
修改文件：
- [policy.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/policy.h)
- [gpu.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.h)
- [gmu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/gmu.c)
- [qcdx_miniport.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c)
- [qcdx_escape.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_escape.c)
- [qcdxkm8750.inf](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf)

### 2.1 智能目标负载比例调频（`GpuSmartDemand8750`）
- 在 `GovernLocked()` 维护 4 抽头整数 EWMA 平滑利用率 `SmoothUtilPct = (smooth * 3 + util + 2) / 4`（桌面彻底空闲 `!active && util <= 2` 时立即清零，保证桌面秒降 `160 MHz`）。
- **GPU 瓶颈零损耗快升**：当 `slowPending` 或 `busy >= 88%` 或 `smoothBusy >= 82%` 时，直接绕过死区拉满到 `ceiling`（例如 3DMark / 重度原生 3D 仍直冲 `1100 MHz`）；`busy >= 78%` 时按 `1.25x` 温和升频。
- **混合/CPU 瓶颈高效稳频**：`busy < 78%` 时以 `effBusy = max(smoothBusy, (smoothBusy + busy) / 2)` 按 `targetPct = 68%` 比例计算需求，并加 `82%..104%` 滞回死区，防止 OPP 抖动；配合 `GpuDelayDown8750`（活跃态 8 次采样约 160 ms 逐档降频）平滑落到 `660 MHz` 甜点区。

### 2.2 CPU/GPU 共享热预算（`GpuCpuSharedCooling8750`）
- 每 500 ms 读取 `GpuCpuTemperature()`（`max(cpuPerf, cpuPrime)`）：
  - 当 `cpuT >= CpuThermalTargetC`（默认 `90°C`）且 GPU 非瓶颈（`smoothBusy < 80%`）时，逐档抬高 `CpuAssistBand`，将 GPU 上限平滑收敛至 `CpuAssistFloorKhz`（默认 `660 MHz` / SVS_L0）。
  - 若 CPU 严重过热（`>= target + 8°C`，即 `98°C`）且 GPU 较轻载（`smoothBusy < 70%`），额外放宽 1 档到 `607 MHz`（OPP 7 / SVS）。
  - **绝不误伤 GPU 瓶颈场景**：一旦 `smoothBusy >= 84%`（如 3DMark 或 GPU 重载场景）或 `cpuT <= target - 5°C`（`85°C`），每 500 ms 自动释放 1 档（`cpuT <= 80°C` 立即清零），恢复满血 `1100 MHz`。

### 2.3 全参数 2 秒热重载（免重启 A/B 对比）
位于 `HKLM\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters`：
- `EnableSmartDvfs`：默认 `1`（写 `0` 即秒切回旧版 DVFS 逻辑做 A/B 对比）
- `SmartDvfsTargetPct`：默认 `68`（范围 `45..85`）
- `CpuThermalTargetC`：默认 `90`（`0` 关闭共享热预算，范围 `75..105`）
- `CpuAssistFloorKhz`：默认 `660000`（范围 `342000..967000`）
- `EnableGmuIfpc`：保持 **`2`**（安全默认关闭 IFPC 断电，不影响启动稳定性）

### 2.4 诊断扩展
- `QCT_ESCAPE_DADA_SCHED_STATS` `ext[28]` 实时暴露：`EnableSmartDvfs | (CpuAssistBand << 8) | (SmoothUtilPct << 16) | (SmartDvfsTargetPct << 24)`，`GamePerfMon.exe` 已同步支持实时打印。

## 3. 离线仿真单元测试验证
使用小米 15 Adreno 830 实际 14 档 OPP 表对 `policy.h` 进行 5 场景闭环测试，全部通过：
1. 原神 CPU 瓶颈（等效 440 MHz 负载，CPU 96°C）→ 平稳收敛 `OPP 8 (660 MHz)`, `smooth=65%`, `cpuBand=6`。
2. 3DMark GPU 瓶颈（95% 负载，CPU 92°C）→ 自动释放 `cpuBand=0`，直冲 `OPP 14 (1100 MHz)`。
3. CPU 严重过热（99°C，轻载 GPU 380 MHz）→ 降到 `OPP 7 (607 MHz)`, `cpuBand=7`。
4. 低温 CPU（75°C，原神 440 MHz 负载）→ 单靠 Smart DVFS 稳在 `OPP 9 (734 MHz)`, `cpuBand=0`。
5. 桌面空闲（0%，CPU 60°C）→ 立即落回 `OPP 1 (160 MHz)`, `cpuBand=0`。

## 4. 构建产物
- 版本：`32.0.8750.242`
- `qcdxkm8750.sys` SHA-256：`f9623287a1e1b0f9544fefd0641ce520eebb2f4658ef2b451eb000f84619ce18`
- 签名包：`artifacts/qcdxkm8750-242-signed/`

## 5. 真机实测验证（`.242` 智能 DVFS + 官方原神 DX11 配置）
重启进入 `32.0.8750.242` 并重新启动国服 `YuanShen.exe`（PID 5228，`YuanShen-792668188293537121.bin` 访问时间更新确认已加载），`GamePerfMon.exe` 实测结果（边 7.9W 充电边运行）：
- **温度大幅下降**：GPU 温度从旧版 `100.4~108.1°C` 降至 **`86.9~88.4°C`（直降约 13~20°C）**；CPU Perf/Prime 维持在 `89.6~91.9°C`（此前 `98.8~100.8°C`），`Cool=0` 全程未触发 GPU 过热保护。
- **动态按需调频与释放验证**：
  - 常规场景稳在 `OPP 8 (660 MHz)`，`CpuB=6`，GPU 负载 `70~87%`；
  - 画面重载 `sm` 达到 `84%`（`GPU=84~100%`）后，下一秒自动释放 `CpuB: 6 -> 5` 并升至 `OPP 9 (734 MHz)`（负载回落至 `69%`）；
  - 游戏切后台/空闲后秒降 `OPP 1 (160 MHz)`、`CpuB=0`，4 秒内核心温度从 `87.2°C` 降至 `61.4°C`。
- **官方配置 + 驱动协同收益**：活跃期 5 秒内完成 `4389` 次提交（有效提交速率 ~850+/s，`sameCtx=98.9%`），`updatePt`/`tlbFlush`/`createAlloc` 速率较未启用官方配置下降约 `38~44%`，`faults=0`、`resets=0`。

