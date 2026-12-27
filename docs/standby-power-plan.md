# Xiaomi 15 (SM8750) WoA 安卓级锁屏待机功耗改造方案

> **目标**：把当前实测的 `~543–640 mW` 锁屏功耗推进至接近原厂安卓 HyperOS 水平（`57–125 mW`），并真正点亮 `qcom,rpmh-stats (0x0C3F0000)` 的 `aosd / cxsd / ddr` 硬件深睡计数。

---

## 一、现状与已打通的底座

| 子系统 / 资源 | 原厂安卓（57–125 mW） | Windows 11 现状（~543 mW） | 状态 |
|---|---|---|---|
| **MPSS (Modem)** | 休眠 | `cnt=1318, 99.0%` 休眠 | ✅ 已达成 |
| **ADSP (LPASS)** | 休眠 | `cnt=27221, 95%+` 休眠（`dada_sensors 26.12.20.1`） | ✅ 已达成（见 Phase 0 唤醒回归修复） |
| **CDSP** | 休眠 | `cnt=3` 休眠 | ✅ 已达成 |
| **APSS (CPU 簇)** | 休眠 | `cnt=885, 69.97s` 首次休眠 | ✅ 已达成 |
| **UFS 4.0 (`0x01D84000`)** | Auto-Hibern8 | `AHIT=0x00000C0F` (15 ms)（`dada_cpupwr 26.12.20.1`） | ✅ 已达成 |
| **Iris VPU (`MVS0/MVS0C`)** | GDSC OFF | `0x02226801` (OFF) | ✅ 已达成 |
| **USB30 (`0x00139004`)** | 拔线 GDSC OFF | **`0xFA22F800` (PWR_ON=1，常开！)** | ❌ **Phase 1 目标** |
| **WCN7850 (`dada_wlan`)** | 深度休眠 M3/D3 | 仅 `MHI M2 + L1.2`，锁屏持 `SN2` 投票 | ❌ **Phase 2 目标** |
| **MDSS (`0x0AF09000`) + `mmcx.lvl`** | GDSC OFF + `mmcx=0` | 仅时钟门控，GDSC 常开 + `mmcx > 0` | ❌ **Phase 3 目标** |
| **RPMh `TCS 3..6` (`SN2/mmcx/mxc`)** | 全清 → `aosd/cxsd/ddr > 0` | 受上述三项阻塞，`aosd/cxsd/ddr = 0` | ❌ **Phase 4 汇总收口** |

---

## 二、分阶段实施路线图

### Phase 0（立即执行）：修复 ADSP 锁屏唤醒后「陀螺仪失效 + 充电异常」回归
- **根因**：
  1. `dada_sensors 26.12.20.1` 在 [driver.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-sensors/driver.c) 去掉了亮屏态对 `kind <= DadaRotation` 的轮询，导致熄屏取消 SEE 订阅后，亮屏无法自动重新订阅陀螺仪/加速度计；
  2. `transport.c` 把熄屏 GLINK 轮询间隔拉长至 `250 ms`，可能影响 `PMIC_GLINK`（`PMIC_RTR_ADSP_APPS`）充电协商与插拔事件响应。
- **修复（`dada_sensors 26.12.20.2`）**：
  - 亮屏时恢复原有 `kind <= DadaRotation` 轮询策略；仅在熄屏（`DisplayPowerOn == 0`）时暂停 SEE 传感器轮询，并在 `DisplayPowerCallback` 从 `0 → 1` 时立即 `KeSetEvent(&gBus.WakeEvent)`，1 秒内自动恢复全部传感器订阅；
  - 恢复 GLINK 空闲轮询周期为 `50 ms`，保障 `PMIC_GLINK` 充电器与 UCSI/PD 协商零延迟；
  - 保留已验证的 **SMP2P v1 握手 + `"master-kernel"`**（`st=0x00010006`），确保 ADSP 休眠不回退。
- **验收**：锁屏 1 分钟后唤醒，确认 (1) 陀螺仪/自动旋转正常、(2) 插拔充电线正常充电、(3) `adsp (606)` 休眠计数持续递增。

---

### Phase 1：UEFI `Dsdt.asl` 给 `USB0` (`ACPI\PNP0D10\0`) 补齐 `_PS3 / _PS0` 电源域开关
- **问题**：拔线电池待机时，`ACPI\PNP0D10\0` 停留 D0，实测 `GCC_USB30_PRIM_GDSCR (0x00139004) = 0xFA22F800`（`PWR_ON = 1`），持续消耗 `~50–100 mW` 并阻止 `VDD_CX / SN2` 掉电。
- **改造方案**（[Dsdt.asl](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg/AcpiTables/Dsdt.asl#L165-L201)）：
  1. 在 `Device (USB0)` 的 `OperationRegion (UCLK, SystemMemory, 0x00139000, 0x90)` 中暴露 `GCC_USB30_PRIM_GDSCR (+0x04)` 的 `SW_COLLAPSE (bit 0)` 与 `PWR_ON (bit 31)`，以及 `GCC_USB30_PRIM_MASTER_CBCR (+0x18)` / `SLEEP_CBCR` / `MOCK_UTMI_CBCR`；
  2. 新增 `Method (_PS3)`：在 Windows `USBXHCI` 确认无 USB 设备并进入 D3 时，按顺序关断 USB30 分支时钟并置位 `SW_COLLAPSE = 1`，等待 `PWR_ON == 0`（带超时保护，不卡死）；
  3. 新增 `Method (_PS0)`：唤醒回 D0 时清除 `SW_COLLAPSE = 0`，等待 `PWR_ON == 1`，再按顺序恢复分支时钟并保持 `ROLE = 1`（Host）；
  4. 同步检查 [usb_typec.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-power/usb_typec.c#L257-L266)（已有 `GDSCR_PWR_ON` 门控，确保拔线时绝不越权访问 DWC3/QMP MMIO）。
- **风险与回退**：仅改动 `UEFI` 镜像中的 `Dsdt.asl`；保留原版可启动 `boot.img` 备份，且在 `USB0` 内仅当无设备连接进入 D3 时才断电。
- **验收**：拔线进入桌面后 `DadaSmemProbe` 读取 `GCC_USB30_PRIM_GDSCR` 变为 `PWR_ON = 0`；插入 Type-C U 盘/扩展坞可自动触发 `_PS0` 正常枚举。

---

### Phase 2：`dada_wlan`（WCN7850）规范化 NDIS/WDF 锁屏休眠（先停队列再进 MHI M3 + PCIe D3）
- **教训**：直接在 `WcnThread` 后台线程切 PCIe D3hot 会与 NDIS 协议栈 `DISPATCH_LEVEL` 发包/OID 产生竞态，触发 ARM64 BAR0 SError 重启。
- **改造方案**（[driver.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-wlan/driver.c)、[mhi.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-wlan/mhi.c)、[stage8.cpp](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-wlan/stage8.cpp)）：
  1. **队列隔离栅栏（Pause/Drain）**：在 `WcnStage8` 增加原子暂停标志 `TxPaused` + 活跃 BAR0/TX 计数 `ActiveIoCount`。锁屏准备进 M3 前，先置 `TxPaused = 1`（后续 NDIS TX 帧直接入软件队列或返回暂缓，绝不触碰 BAR0），等待 `ActiveIoCount == 0` 且 CE/DP 环全部排空；
  2. **分步验证 MHI M3（先不切 D3hot，再切 D3hot）**：
     - **Step 2A**：仅下发 `MHI_STATE_M3`（保持 PCIe0 在 L1.2、不写 `PMCSR = D3hot`），验证 0 竞态、锁屏后 WCN7850 稳定保持 `M3`、亮屏 <20 ms 无缝恢复 Wi-Fi 关联；
     - **Step 2B**：在 `TxPaused` + `ActiveIoCount == 0` + 屏蔽 Root Port MSI（`DBI_MSI_INTR0_ENABLE = 0`）后，再将 Endpoint 切入 `PCIe D3hot`，唤醒时逆序恢复 `D0 → 15 ms → MSI Enable → MHI_STATE_M0 → TxPaused = 0`；
  3. 默认开关通过注册表 `EnableMhiM3` 逐档放开（`0=关, 1=仅M3, 2=M3+D3hot`）。
- **验收**：连续 10 次锁屏/唤醒，Wi-Fi 不断连、SSH 秒通、无 SError 重启，且可与 `dada_cpupwr` `SN2 = 0x40000000` 稳定共存。

---

### Phase 3：`qcdxkm8750` 锁屏关断 `MDSS_GDSC`（`0x0AF09000`）+ 完整 DPU12/DSI0/PHY/PLL 唤醒重初始化
- **核心挑战**：当前 `qcdxkm8750` 依赖 UEFI XBL `DisplayDxe` 遗留的 DPU12 + DSI0 + DSI0 PHY/PLL + DSC1.2 寄存器状态；一旦关断 `MDSS_GDSC`，上述全部寄存器清零，必须完整重建才能亮屏。
- **改造方案**（[qcdx_display.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_display.c)、[qcdx_dpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_dpu.c)）：
  1. **只读基线快照（首次启动采集一次，存于内存）**：
     - 完整捕获 UEFI 已验证正常的寄存器组：
       - `MDSS_TOP` (`0x0AE00000`)：`UBWC_STATIC / UBWC_CTRL_2 / PREDICTION_MODE / INTR_EN`
       - `DSI0_PHY` & `DSI0_PLL` (`0x0AE94400..0x0AE95000`)：C-PHY/D-PHY 通道时序、PLL 分频器（`DEC_START / DIV_FRAC / LOCK_CMP / VCO_DIV`）
       - `DSI0_CTRL` (`0x0AE94000`)：Command Mode、DSC 封包、Lane Swap、HS/LP 时序、TE 配置
       - `DPU12` (`0x0AE01000`)：`CTL_0 / INTF_1 / PP_0..1 / DSC_0..1 / LM_0..1 / SSPP`（叠加 `qcdx_dpu.c` 已有的动态配置）
  2. **锁屏下电序列（`EnableMdssGating = 3` 灰度开关，默认保持 `2`）**：
     - 发送 MIPI DCS `0x28` (Display Off) + `0x10` (Sleep In)（已支持）
     - 停止 DPU 扫描与 DSI0 HS 时钟、关断全部 `DISP_CC` 分支时钟、停泊 `disp_cc_pll0`（现有 Level 2）
     - 置位 `DISP_CC_MDSS_CORE_GDSCR (0x0AF09000) |= 1`（`SW_COLLAPSE`），轮询 `CFG_GDSCR (0x0AF09004) bit 16 == 0`
     - 通过 RPMh 释放 `mmcx.lvl`（或在 `dada_cpupwr` `TCS 4` 中降 `mmcx.lvl → 0`）
  3. **亮屏重建序列（严格逆序）**：
     - 恢复 `mmcx.lvl` → 清除 `MDSS_CORE_GDSCR bit 0`，轮询 `CFG_GDSCR bit 16 == 1`
     - 启动 `GCC_DISP_AHB/AXI` + `DISP_CC_AHB` + `disp_cc_pll0` 锁定 + 分支时钟
     - **DSI0 PHY + PLL 校准锁定**：先写 PHY 寄存器 + PLL 分频参数 → 置位 `PLL_EN` → 轮询 `PLL_LOCK` 与 `PHY_READY`
     - 恢复 `DSI0_CTRL` + `MDSS_TOP` + `DPU12`（含 UBWC 5.0 `CTRL_2=4` + DSC1.2 + SSPP/LM/CTL Flush）
     - 发送 MIPI DCS `0x11` (Sleep Out) + `0x29` (Display On) + 恢复亮度 DBV / 刷新率 / HDR LUT
- **风险控制**：严格用注册表 `EnableMdssGating = 3` 灰度测试（默认 `2`），并先做「只快照不掉电」校验与「单次软复位重建」验证，避免黑屏死机。

---

### Phase 4：全链路收口验证（`dada_cpupwr` 解锁 `SN2 / mmcx / mxc → 0`）
- 当 Phase 1（USB30 OFF）+ Phase 2（WCN7850 M3/D3）+ Phase 3（`MDSS_GDSC` OFF）全部独立验收通过后：
  - 在 `dada_cpupwr` `TCS 3..6` 同时清零 **11/11 BCM（含 `SN2 = 0x40000000`）** + **`cx / mx / mxc / mmcx / xo → 0`**；
  - 锁屏 5–30 分钟长测，验证：
    1. `0x0C3F0000`：`aosd > 0`、`cxsd > 0`、`ddr > 0` 全部递增；
    2. 锁屏平均功耗下探至 **`100–200 mW`** 区间；
    3. 唤醒后 5G、Wi-Fi、蓝牙、音频、陀螺仪/光感、Type-C 充电与 USB 均 100% 正常。

---

## 三、执行顺序建议
1. **立刻部署 Phase 0（`dada_sensors 26.12.20.2`）**，先修好你刚反馈的锁屏唤醒后「陀螺仪 + 充电」回归；
2. 紧接着按 **Phase 1（USB0 `_PS3/_PS0`） → Phase 2（WCN7850 队列隔离 + M3） → Phase 3（`MDSS_GDSC` 快照与重建） → Phase 4（全轨清零验收）** 逐项推进。

---

## 四、2026-12-23 23:59 阶段性归档（暂停点与恢复指南）

> [!NOTE]
> 用户决定先暂停/归档待机深睡（`ddr/cxsd/aosd`）调试，优先处理其他问题。以下记录截至 2026-12-23 23:59 的全部已攻克成果、已安装版本、Windows 当前设备/注册表状态，以及未来恢复时的精确切入点。

### 1. 已攻克的里程碑与关键成果
- **Phase 3 (`MDSS_CORE_GDSC` + `mmcx.lvl` 掉电与冷唤醒)**：✅ 完整攻克并合入 `qcdxkm8750`（`EnableMdssGating=5`, `EnableMdssMmcxUnvote=1`），亮屏冷恢复 100% 稳定。
- **UEFI `dada-woa-r66` + `PCIE_CRM` / `WCN7861` L1.2 稳连**：✅ 已合入 [boot.img](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/artifacts/dada-woa-r66/boot.img) 与 `dada_wlan 26.12.23.1`（`WLAN 0x13`），Wi-Fi 锁屏期间不断连、不丢驱动、`L1.2` 零超时（实测 `m1=29 m2=29 m0=29 to=0`）。
- **UFS 4.0 `UFS_PHY_GDSC` 休眠**：✅ `dada_ufspwr`（`Mode 2`，不要用 `Mode 3`）锁屏断电恢复稳定。
- **全芯片 105 路 GCC 时钟只读审计 (`DadaPcieCesta Action=36`)**：✅ 证明 Windows 侧无意外残留 GCC 时钟。
- **根治 `VCD 3 == 0` 死锁 (`dada_modem` IPA 根因)**：✅ 查明 [mpss_pas.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-modem/mpss_pas.c#L1538-L1542) 在开机时给 AOP 发 `{class: bcm, res: ipa_pc, val: 0}` 永久禁止 IPA 掉电，并持续 100-250ms 轮询 `AGGRE2_NOC`。禁用 `ROOT\DEVGEN\DADAMODEM` 后，`dada_cpupwr 26.12.23.8 Mode 1`（全 11 BCM + `VCD 3 == 0` + Wi-Fi 稳连）**首次稳定通过并连续进入 25.9 秒硬件 `APSS SS3`（`apss=5 (25900.1ms)`, `apAtt=5 apEnt=5 apDen=0`）**。
- **修复 `QupGate` 50µs 多核竞态 + 去除 `MC4/SH5`**：✅ 合入 `dada_cpupwr 26.12.23.8`（commit `d427b5e`），`Mode 1` 25.9s 连续深睡零卡死。
- **攻克 26-DRV 最后一个 DDR 阻断项 `GPU (DRV 9) = 0x200006F4`**：✅ 通过反汇编 `gen80000_gmu.bin` 查明 GMU 固件（`0x9722`/`0x94da`）硬编码 `min_bw = 1` 钳位了 `bw = 0`；在 `qcdxkm8750 32.0.8750.277`（commit `8b40dcc`）将 `bw_index = 1` 设为 `0x40000000 (UNVOTE)`，实测 `Mode 0` 锁屏 12 秒 `GPU` 投票成功清零且唤醒零故障；随后在 `32.0.8750.278`（commit `1778483`）补齐锁屏空闲 1s 真 **GMU Slumber (`GpuStop` / `GpuStart`)**（由 `EnableGmuSlumber >= 2` 控制）。

### 2. 当前 Windows 设备上的安装与开关状态（重要！日常或调试其他项时注意）
| 组件 / 项目 | 当前版本 / 状态 | 日常使用注意事项 |
|---|---|---|
| `dada_cpupwr` | `26.12.23.8` (`oem129.inf`, `3040f5f9694ea1d9`) | 注册表 **`EnableRpmhSleep = 0`**（开机默认安全模式，不触发 `Mode 1/2`） |
| `qcdxkm8750` | `32.0.8750.278` (`oem131.inf`, SHA `54fab097bc7f`) | 注册表当前 `EnableGmuSlumber = 2`（如想先完全关闭锁屏 GMU Slumber，改回 `1` 或 `0` 即可，立即生效无需重装） |
| `dada_wlan` | `26.12.23.1` (`oem121.inf`) | Wi-Fi 正常稳连 |
| **`ROOT\DEVGEN\DADAMODEM`** | **当前处于禁用状态 (`CM_PROB_DISABLED`)** | 如需恢复 5G/Modem，执行 `pnputil /enable-device "ROOT\DEVGEN\DADAMODEM"` |
| `ACPI\PNP0D10\0` (USB0) | 之前为测待机已禁用或由脚本门控 | 如需恢复 USB，请先确保 `USB30_PRIM_GDSC` 上电（或重启后直接启用） |
| `SensorService` | 仅在运行 `arm_23_5_m1.ps1` 时临时停止 | 重启后默认自启 |
| 临时诊断服务/脚本 | `DadaVxProbe` / `DadaPcieCesta` / `DadaSmemProbe` / `C:\Users\night\*.ps1` | 均非开机自启，待收尾时统一清理 |

### 3. 未来恢复待机调试时的精确切入点
1. **为什么 `26.12.23.8 Mode 1` 通过（25.9s `apss`），切到 `Mode 2`（`+mmcx=0, mxc=1, mx=1`）唤不醒？**
   - `Mode 2` 同时加了 3 条 ARC 轨（`mmcx=0`, `mxc=1`, `mx=1`），需拆分为单轨排查：先验证 `mmcx=0` 单独，再验 `mx=1`，最后验 `mxc=1`（同时排查 `QcdxTryEnterGmuSlumber` 是否在 `Mode 1` 期间确实触发了 `20000003`，可用独立计数 DWORD 写入状态而非依赖易被 DWM 刷满的 256 槽 trace 环）。
2. **确认 `Mode 1` 期间 `ddr` 为何仍为 0**：
   - 在 `Mode 1` 期间用 `DelaySec=40`（锁屏 50 秒，确保抓在深睡中间而非锁屏前）抓一次 `LOCK_DDR_VOTES(0x1F0)` + `LOCK_CX_VOTES(0x1F0)`，确认 26 个 DRV 在 `apss` 期间是否还有残留投票（如 `GPU` 是否真的进了 Slumber、`PCI0` 是否处于 `L1.2`、`AUDIO` 是否为 0）。
3. **收尾清单（`ddr/cxsd/aosd > 0` 打通后）**：
   - 给 `dada-modem` 增加锁屏 IPA 休眠（`{class: bcm, res: ipa_pc, val: 1}` + 释放 `IP0` + 暂停 `IpaPollThreadFn`）并重新启用 `ROOT\DEVGEN\DADAMODEM`；
   - 将 `dada-wlan` `ST1` 与 UEFI `dada-woa-r67` 对齐（`IP0/ACV=0x60000001`、清 XBL 遗留 `SN4` 与 `GCC_52000 bit 22`）；
   - 清理全部临时诊断驱动、脚本与计划任务（含 `DadaQuietWlan`）。

---

## 五、2026-12-27 10:22 归档（精确断点与恢复指南）

> [!IMPORTANT]
> 本轮已将所有外设与子系统残留投票 **100% 清零验证**，并把问题收敛到**唯一一个硬件级断点**：**RPMh BCM `VCD 3 (SNOC)` 在 `SN0` 从 `0x20004001 → 0x40000000 → 0x60004001` 恢复时永远不回 `BIT 16 (ACK)`**。以下为完整归档，供后续继续时零重复排查直接切入。

### 1. 本轮已攻克并实机验证的 4 项硬成果
| 组件 | 版本 / Commit | 已验证效果 |
|---|---|---|
| **`dada_wlan`** | `26.12.26.1` (`d402ea5`) | `CestaClearSwDrv1()` + 亮屏立即恢复；锁屏时 `PCIE0_GDSC=OFF (0x0222F801)`、`CRMB_PT[0..5]=0x60000000`、`SW_DRV1=0xA0000000`、`tcsr_pcie0=0`、`DRV 22 (PCI0)` CX=0 / DDR=`0x20000000`（与原厂安卓 100% 一致） |
| **`dada_ufspwr_v5.sys`** | `Mode=3` (`C:\Windows\System32\drivers\dada_ufspwr_v5.sys`) | 补齐 D3 门控 `tcsr_ufs_clkref_en (0x0F205008)` 与 D0 恢复；锁屏 `UFS_PHY_GDSC=OFF`、`tcsr_ufs=0`、`SN2=0` |
| **`dada_cpupwr`** | `26.12.26.2` (`d402ea5`, `58df75f`) | 补齐锁屏 `USB3_PHY_GDSC (0x00150018)` + `tcsr_usb2/3=0`、`QUP1` 9 路时钟门控、`CE1/PRNG` 4 路时钟门控、`MM0/CN1/QUP1` Active 撤票、全模式 `ACV` 撤票；实测 **`Mode 8`** 与 **`Mode 15`（`SN0=floor` + 全 BCM=0 + `cx=0, mx=1, mxc=1`）100% 稳定唤醒**（`apEnt=+23, apRej=0`），`LOCK_CX_VOTES` 仅剩 `HLOS=5, DDR_AUX=2`、`GPU (DRV 9)=0` |
| **UEFI (`dada-woa-r70`)** | `66a56f2` ([boot.img](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/artifacts/dada-woa-r70/boot.img)) | `Dsdt.asl` `USB0._PS3/_PS0` 补齐 `USB3_PHY_GDSC + TCSR usb2/3`；`DadaPcie.c` 保留 `BOOT_ROM/PCIE_PHY_RCHNG/QUP2` 清理，去掉破坏触摸 `HspClocksOn()` 的 `QUP1 HWCG`；触摸与开机完全正常 |

### 2. 唯一剩余断点：`VCD 3 (SNOC)` `SN0: ON → 0 → ON` 硬件死锁
- **精确对照证据**：
  - `Mode 15`（保留 `SN0 = 0x60004001`，其余 BCM 全 0 + `cx=0, mx=1, mxc=1`）：**100% 稳定唤醒**，但因 VCD 3 未停，`ddr=0, cxsd=0, aosd=0`。
  - `Mode 7`（仅 `SN0 = 0x40000000`，保留 `MC0/SH0/SH1` 不关、不关任何 ARC、已发 `qdss=0 + ipa_pc=1`、甚至 `r68` 关闭 `QupDxe/I2CDxe/SPIDxe`/触摸）：**必现唤不醒**。
  - `Action 16`（`ACT16_STAGE=3`，不进 `apps-pc`，Active TCS 实测 `SN0 -> 0x40000000` 50 µs 成功，`mid SN0 = 0x00000000`）：5 ms 后写 `SN0 -> 0x60004001` **1,000,000 µs 超时，`TcsSts=0, CmdSts=0x00000101`（`ISSUED|COMPLETED`，永远收不到 `BIT 16` BCM ACK）**，随后唤醒触发 GPU TDR。
- **已 100% 排除的怀疑项**：
  - `MC0/SH0/SH1`、`cx/mx/mxc/mmcx/xo`、`GPU (DRV 9)`、`PCI0 (DRV 22)`、`UFS (SN2/GDSC/tcsr)`、`USB (GDSC/PHY/tcsr)`、`Touch / QUP1 / QupDxe / I2CDxe / SPIDxe`、`CE1/PRNG`、`IPA (IP0=0, ipa_pc=1)`、`QDSS (qdss=0)`、`SN3=0`、`SN4=0`、`SMMU hlos1_vote (0x7D000..0x7D070)` 全部为 `0x80000000 (OFF)`、`QUP3 (i2c)` 与 `QUP2 m/s_ahb` 全为 OFF、`APPS RSC (v3.8, SOLVER=04010100)` 正常。

### 3. 当前 Windows 状态（日常使用注意）
- **`dada_cpupwr` 注册表 `EnableRpmhSleep = 0`**（重启后默认安全模式，不会进 `Mode 7`，日常亮屏/锁屏均安全）。
- **临时禁用的 14 个外设**（如需恢复日常使用，可在设备管理器或 `pnputil /enable-device` 重新启用）：
  - 12 个次要外设：`BT`, `Battery`, `Audio`, `FP`, `Sensors`, `Power`, `NFC`, `Haptics`, `IR`, `WWAN`, `Hexagon`, `CDSP`
  - `ROOT\DEVGEN\DADAMODEM`（5G/Modem）
  - `ACPI\PNP0D10\0`（USB0）
- **临时诊断服务**：`DadaVxProbe` / `DadaPcieCesta` / `DadaSmemProbe` / `DadaQupGate` 均为手动启动（不自启）。

### 4. 下次恢复时的精确切入方向（纯离线优先，不再盲测）
1. **排查 `PCIE0` / `UFS` / `USB` 在 `VCD 3` 停摆时的 NoC 桥握手差异**：
   - 目前最值得优先对比的是 **`PCIE0` (`pcie_anoc`)**：Windows 下 `dada_wlan` 仅进入 `L1SS`（`PERF_OL=1`，`PCIE0_PHY_GDSC=ON`），与原厂安卓 `pcie-qcom.c + cnss2` 锁屏时的 `PARF` / `QMP PHY` / `PCIE_CRM` 寄存器状态做逐项只读对比（或临时禁用 `dada_wlan` + UEFI 跳过 `DadaPcieInitialize` 做一次 **零 PCIe0** 对照，直接二分支判定是否是 `pcie_anoc` 卡死 VCD 3）。
2. **排查 UEFI DXE 遗留状态**：
   - 原厂安卓由 XBL 直启 Linux，不经过 `ICBDxe` / `ClockDxe` / `UFSDxe` / `UsbfnDwc3Dxe` / `XhciDxe` / `PmicGlinkDxe`；重点检查 `ICBDxe` 与 `ClockDxe` 在 `ExitBootServices` 后是否遗留了 VCD 3 (`SNOC` / `A1NOC` / `A2NOC`) 或 `QUP2 Core (0x232A0/0x232B4 = 0x08004000)` 的非 HLOS 投票/QoS 配置。
3. **排查 `SOCCP` (`a3380000.remoteproc-soccp`) 与 `gcc 0x52000/08/10` 剩余 10 个未识别位**：
   - `0x52000` bits `0,1,2,6,8,21`、`0x52008` bits `9,30`、`0x52010` bits `22,23`。
4. **切忌事项（防踩坑）**：
   - 切勿在 Windows HLOS 读 `0x0BBF0000` (`RPMH_BCM_BCM_STATUS`) 或未验证 GCC 偏移（`0x34004`/`0x41004`）；
   - 切勿在安卓 `cat/grep /sys/kernel/debug/regmap/100000.clock-controller/registers`（会触发 TZ XPU 重启）；
   - 切勿在 UEFI `DadaPcie.c` 对 `QUP1 M/S AHB (0x23140/0x23144)` 置 `BIT1 (HW_CTL)`（会导致 `dada_touch` `HspClocksOn()` 轮询 `CLK_OFF` 超时失灵）。
