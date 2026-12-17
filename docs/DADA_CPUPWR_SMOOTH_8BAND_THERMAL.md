# `dada_cpupwr` `26.12.17.1`：8 档平滑 CPU 温控阶梯（消除 55 ↔ 30 FPS 断崖掉帧）

## 1. 现象与根因定位
启用 `qcdxkm8750 .242`（智能 DVFS + CPU/GPU 共享热预算）与官方原神 DX11 配置后，GPU 温度已从 `108°C` 降至 `87~93°C`、GPU 稳在 `660 MHz`，但原神出现约每 4 秒一次的 **55 ↔ 30 FPS 锯齿跳帧**。

通过 500 ms 同步采样 GPU 温度/负载与 Oryon Prime 核心（`0,6 / 0,7`）`% Processor Performance` 抓到精确根因：
- 旧版 [policy.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/policy.h) 仅有 5 档（`0..4`），在 `96°C`（Band 3，Prime `2438.4 MHz` = 56.4% / Perf `2400 MHz`）之上**直接以 `99.0°C` 触发 `SM_COOLING_BAND_EMERGENCY`（Band 4）**：
  - Prime 核心从 **`2438.4 MHz (56%)`** 断崖暴跌至 **`1017.6 MHz (23.0%)`**；
  - Perf 核心从 **`2400 MHz`** 断崖暴跌至 **`384 MHz`**；
  - 同时 [ddr.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/ddr.c#L291-L294) 将 DDR/LLCC 一并砍回 **Tier 0 地板频点**；
  - 且滞回区间长达 **14°C**（必须等温度一路跌到 `<= 85.0°C` 才解锁），导致约 2 秒全程锁死在 30 FPS，降温破 `85°C` 后瞬间弹回 55 FPS，2 秒后再次撞 `99°C` 循环往复。

## 2. 修复方案（8 档平滑阶梯 `0..7`）
修改 [policy.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/policy.h)、[policy_test.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/tests/policy_test.c) 与 [dada_cpupwr.inf](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/dada_cpupwr.inf)（版本 `26.12.17.1`）：

| 档位 | 触发温度 | 恢复温度 | Domain 0 (Perf) 上限 | Domain 1 (Prime) 上限 | DDR 行为 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Band 0 | `< 87°C` | — | `3532.8 MHz` (L15) | `4320.0 MHz` (L15) | 按需动态 |
| Band 1 | `>= 87°C` | `<= 82°C` | `3072.0 MHz` (L13) | `3513.6 MHz` (L11) | 按需动态 |
| Band 2 | `>= 92°C` | `<= 87°C` | `2745.6 MHz` (L11) | `3072.0 MHz` (L9) | 按需动态 |
| Band 3 | `>= 96°C` | `<= 91°C` | `2400.0 MHz` (L10) | `2438.4 MHz` (L6) | 按需动态 |
| **Band 4（新增）** | **`>= 99°C`** | **`<= 96°C`** | **`2227.2 MHz` (L9)** | **`2246.4 MHz` (L5)** | **保持按需，不砍地板** |
| **Band 5（新增）** | **`>= 102°C`** | **`<= 99°C`** | **`1996.8 MHz` (L8)** | **`1958.4 MHz` (L4)** | **保持按需，不砍地板** |
| **Band 6（新增）** | **`>= 105°C`** | **`<= 102°C`** | **`1785.6 MHz` (L7)** | **`1689.6 MHz` (L3)** | **保持按需，不砍地板** |
| **Band 7（Emergency）** | **`>= 108°C`** | **`<= 98°C`** | `384.0 MHz` (L0) | `1017.6 MHz` (L0) | 降回 Tier 0 地板 |

## 3. 验证与构建产物
- `tests/policy_test.c` 全量单元测试通过。
- `dada_cpupwr.sys`（已签名）SHA-256：`92153f4efbbb0408f2e3ea231132191e03da0f1aa959e25569d13675d369ebca`
- `osslsigncode verify -catalog dada_cpupwr.cat -in dada_cpupwr.sys` 校验通过。
- 产物路径：`artifacts/dada-cpupwr-261217-signed/package/`

## 4. 真机长时稳态验证（连续运行《原神》23 分钟）
在小米 15 上重启生效 `dada_cpupwr 26.12.17.1` + `qcdxkm8750 32.0.8750.242` + 官方原神 DX11 配置后，连续运行 `YuanShen.exe`（PID 7744，13:01:21 启动，13:24 满热透稳态抓样）实测对比：

| 指标 | 修复前（5 档 `26.12.02.2`） | 修复后（8 档 `26.12.17.1` + `.242`） |
| :--- | :--- | :--- |
| **Prime 大核 (`0,6 / 0,7`) 性能** | `56% ↔ 23%` 每 4 秒断崖锯齿跳动 | **稳态 `38.7% ~ 45.0%`（零 `23%` 断崖）** |
| **Perf 核心 (`0,0`) 性能** | 随 99°C 触发同步跌地板 | **稳态 `56% ~ 63%`（Band 4~5 平滑稳频）** |
| **整机 CPU `% Processor Performance`** | `35.0% ~ 48.5%` 剧烈波动 | **稳态 `50.4% ~ 56.6%`（全程平稳高于旧峰值）** |
| **温度热平衡 (`cpuPerf / cpuPrime / gpuT`)** | `cpuPrime` `98.1°C ↔ 84.5°C` 锯齿震荡 | **`cpuPerf 98.4~101.5°C` / `cpuPrime 97.3~99.6°C` / `gpuT 100.8~103.8°C` 直线稳态** |
| **GPU 负载 & 频率** | `92% ↔ 27%` 随 CPU 锯齿暴跌 | **稳态 `63~85%`（`sm 71~78%`）@ `660/607 MHz`，`Cool=0`，`faults=0, resets=0`** |
| **稳态提交 & 页表开销** | 锯齿期反复卡顿 | `522.9 submits/s` (`sameCtx=98.7%`)，`updatePt=92.8/s`，`tlbFlush=38.6/s` |

## 5. Windows 异构核调度与停核策略优化（免重启 `powercfg`）
通过 `GetSystemCpuSetInformation` 与逐核计数器排查发现：小米 15 上 Windows 11 电池模式（DC）默认将 `SCHEDPOLICY=4` / `SHORTSCHEDPOLICY=4`（优先调度至 `EffClass=0` Perf 核）且 `CPMINCORES=0%`（将 `C3~C5` 三个 Perf 核 Parked），导致游戏最重的单核线程被塞进 `C0/C1`（`80~84% @ 3.07 GHz`），而两颗 `4.32 GHz` Prime 大核（`C6/C7`, `EffClass=1`）仅跑到 `28~45% @ 1.7~2.0 GHz`。

应用以下永久持久化 `powercfg` 配置（免重启立即生效）：
```bat
powercfg /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR SCHEDPOLICY 2
powercfg /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR SHORTSCHEDPOLICY 2
powercfg /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR CPMINCORES 100
powercfg /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR CPMINCORES1 100
powercfg /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR CPMINCORES1 100
powercfg /setactive SCHEME_CURRENT
```

应用后 2 秒实测：
- `CPU 0..7` 全部 `Flags=0x00`（无停核）；
- 原神主/渲染重线程立即迁移至 Prime 大核 **`C7`（`83~91% @ 71% = 3.07 GHz`）** 与 **`C6`（`41~53% @ 71% = 3.07 GHz`）**；
- 6 颗 Perf 核均匀分担轻线程（`9~38% @ 32~48%`），`cpuPerf` 温度大幅回落至 `81~87°C`。

## 6. `26.12.17.2`：Prime 协同升频与 DDR/LLCC 游戏档位解锁
在 `26.12.17.1` 基础上追加两项 CPU/内存协同优化：
1. **Prime 核（Domain 1）响应 Windows `desired` 升频**（[policy.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/policy.h#L104-L116)）：
   - 当 Prime 核负载 `>= 40%` 且 Windows PPM 请求更高 `desired` 频点时，允许平滑响应（仍严格受 `2x/tick` 硬件爬坡率与温控上限约束；`< 40%` 轻负载仍保持低频省电）。
2. **DDR/LLCC 游戏负载档位放宽**（[ddr.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/ddr.c#L300-L315)）：
   - 旧阈值要求 `a1 >= 14 && b1 >= 80`（Prime 必须 `>= 4.20 GHz`）才能进入 `Tier 4`（8533 MT/s + LLCC `1211 MHz`），导致温控稳态游戏全程无法触发；
   - 新阈值在 `(b1 >= 75 && a1 >= 4) || (b0 >= 75 && a0 >= 8)` 时即可进入 `Tier 4`（LLCC 1211 MHz），`a0 >= 10 || a1 >= 6 || b0 >= 50 || b1 >= 45` 保持 `Tier 3`（8533 MT/s + LLCC 1066 MHz），降低 Prism 转译代码与场景访问延迟；桌面空闲/息屏/紧急温控行为不变。
- `tests/policy_test.c` 全量通过；已签名 `dada_cpupwr.sys` SHA-256：`e73c3f2e509b538a63a45891ccf3f7fdee2bb8059925d2985ca51112d2608f27`。

## 7. `121726-9109-01.dmp` 蓝屏取证（`0x133` `storufs.sys` UFS 4.0 总线复位超时）
- **BugCheck**：`0x00000133 (0x0, 0x500, 0x500, 0xfffff8036a00a3c0)`（`DPC_WATCHDOG_VIOLATION`，单次 DPC 超过 20 秒）。
- **调用栈**（`121726-9109-01.dmp` + `storufs.sys` 离线反汇编）：
  `ntoskrnl!KiExecuteAllDpcs` → `storport.sys (+0x14ba0c/+0x39a7c/+0x31230)` → `storufs!UfsResetBus (+0x7fe4)` → `storufs!UfsStartAdapter (+0x85c8)` → `storufs!UfsSendRequestSense (+0xb870)` → `storufs!UfsPollForCompletion (+0x3fac)` → `storufs!UfsProcessCompletions (+0x2e5c)`。
- **精确时间线**（解析转储中 `DSTP` Storport 遥测块）：
  - `14:58:00.076`–`14:58:00.106`：UFS 正常在 `< 1 ms` 内完成 42 条 `READ(10)`/`WRITE(10)`。
  - `14:58:29.582`（闲置 29.5 s 后，采集脚本启动 `powershell.exe`/`Get-Counter` 访问 `C:`）：发往 Micron UFS 4.0（`MT512GAYAX4U40`，固件 `0212`）的 22 条读写请求全部无响应，持续 30.000 s（`IoTimeoutValue = 30`）。
  - `14:58:59.584`：`storport` 在 DPC 中触发 `storufs!UfsResetBus` → `UfsStartAdapter`。主控复位、`DME_LINKSTARTUP`、`NOP OUT`、`Query Flag (fDeviceInit=0)` 与 `Device Descriptor`（`0x59` 字节）**均成功**，说明 UniPro 链路和 UTP 查询引擎存活；但 `UfsResetBus` 仅软复位主控 `HCE`、未拉硬件 `UFS_RESET_N`，Micron Flash 的 SCSI/LUN 引擎仍处于卡死状态，导致 `UfsSendRequestSense` 对 `LUN 0`（5 s）、`LUN 1`（5 s）、`LUN 2`（轮询 `486,163 / 500,000` 次 ≈ 4.9 s）接连超时，累计超过 20 s 触发 `0x133` 蓝屏。
- **归因结论**：
  - `qcdxkm8750.sys`（GPU 驱动）与 `HoYoKProtect` 均不在崩溃调用栈中；采集脚本本身并未触碰内核敏感接口，只是作为 `C:` 盘 I/O 触发点暴露了 UFS 挂起。
  - 过去 30 天系统日志中从未出现过 `storufs`/`disk` 超时，但此次发生在首次开启 `dada_cpupwr 26.12.17.2`（持续 DDR `Tier 4` `SH0=MC0=15872` + Prime `desired` 突刺）的热态原神负载中，需关注高热 + `Tier 4` uMCP/PMIC 并发压力对 UFS 4.0 稳定性的影响（重启后实测 `GET_DDR_POWER` 当前 `curTier=4, ok=755, fail=0` 正常）。
  - 因 17 条 `WRITE(10)` 丢失，重启后系统日志记录 `Ntfs ID=98` 且 `fsutil dirty query C:` 返回 `Volume - C: is Dirty`，建议下次重启安排 `chkdsk C: /f` 清理。

## 8. `26.12.17.3`：自动 DDR/LLCC 档位封顶 `Tier 3` 加固
- **变更**（[ddr.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/ddr.c#L304-L315)、[dada_cpupwr.inf](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-cpupwr/dada_cpupwr.inf#L6)）：
  - 默认自动模式（`Mode 1`）将 DDR/LLCC 最高档位封顶在 **`Tier 3`（`16,896,000 kB/s`，LPDDR5X 满速 `8533 MT/s` + LLCC `1066 MHz`，`SH0=MC0=14080`）**，不再在持续热态游戏负载中自动推至 `Tier 4`（`1211 MHz` LLCC / `15872` vote），降低主板 uMCP/PMIC 峰值供电与热冲击；手动 `Mode 2` 仍保留 `Tier 4` 调试能力。
  - 完整保留 `26.12.17.1` 8 档平滑温控曲线与 `26.12.17.2` Prime `desired` 协同升频。
- **构建与部署校验**：
  - `tests/policy_test.c` 全量通过；使用设备已信任的测试证书（`SHA1 87:2B:C5:93:70:2A:83:C7:9D:E0:90:D7:33:E7:5F:A7:47:9D:B2:FC`）签名并通过 `driverSignatureVerified / catalogSignatureVerified / catalogMembershipVerified`。
  - 实机安装为 `oem231.inf`（`System32\DriverStore\FileRepository\dada_cpupwr.inf_arm64_6528ce383ab74d7e\dada_cpupwr.sys`），`Get-AuthenticodeSignature` 为 `Valid`，SHA-256：`cfa5886c7841ea84c06cbe4264b675f47db46474fe0b12e0d920fefc49facf43`。
  - **WoA 关键避坑记录**：小米 15 WoA 的 `BootExecute` 原厂即设为 `autocheck autochk /k:C *`（明确跳过 `C:` 开机自检）；预约 `chkdsk C: /f` 会导致开机 `autochk` 在 100% 处卡死无法进桌面。已通过 Android ADB + `fsck.ntfs -d /dev/block/sda36` 清理 NTFS 脏位，并离线修改 `Windows\System32\config\SYSTEM`（备份为 `SYSTEM.bak_20261217`，`seq=36401`、`cksum=0x52620943`）将 `BootExecute` 恢复为 `autocheck autochk /k:C *`。**后续严禁在小米 15 WoA 上预约开机 `chkdsk C: /f`**。






