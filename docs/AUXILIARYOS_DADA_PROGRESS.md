# AuxiliaryOS 移植小米 15（`dada` / SM8750-AB）工作记录

> 更新时间：2026-12-29 17:36  
> 仓库位置：
> - `/home/night/AI/Codex/WOA/AuxiliaryOS`（分支 `master`，HEAD `610b10334`，含未提交改动；上游 `origin/master` 已更新至 `931015740` / tag `20261229`，领先 804 个提交）
> - `/home/night/AI/Codex/WOA/xiaomi15-woa`（分支 `night/dada-fix`，HEAD `a4b0801`）与子模块 `sources/woa-dada`（HEAD `32b0551`，含未提交改动）  
> 目标硬件：Xiaomi 15（`dada`，SM8750-AB / `sun`，Adreno 830，TCL/CSOT O3 `1200x2670@120Hz` DSC 4:2:2 面板，Synaptics S3910 触控，WCN7861 Wi-Fi 7 / BT，ST54L NFC+Thales eSE，HyperOS 4 / Android 17 `security_patch=2026-09-01`）

---

## 1. 里程碑总览

| 阶段 | 功能 / 目标 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| **M1** | AuxiliaryOS 基础移植（显示 / 触控 / Wi-Fi / USB） | **已完成（已提交）** | `bb8cb0ec8` / `0362f621e` / `eb233c63f`：O3 DSC 4:2:2 原生显示、S3910 触控、Wi-Fi DHCP、DWC3 HS 回退 |
| **M2** | `fastboot boot` AuxiliaryOS → Windows 11 ARM64 全驱动冷启动 | **已完成（已提交 `630e36eae`）** | 1200x2670@120Hz + Adreno 830、Wi-Fi 7、蓝牙、Hexagon NPU、触控、震动、音频、传感器、5G、指纹、NFC、相机全部 `OK / CM_PROB_NONE` |
| **M3** | 安卓 `kexec-into-auxos` 热跳转进入 AuxiliaryOS UI | **已完成** | `kexec-into-auxos.ko` + `kexec-into-auxos-load -a auto -R` 稳定进入 AuxiliaryOS 桌面与无线 ADB |
| **M4** | 免清空 / 免分区：安卓 FBE 加密 `userdata` 解密（DE 层 + ICE 4.0.3 HWKM） | **DE 层已打通（已提交 `1b4d4a1f1`）** | 通过 `kexec-into-auxos` 实测 `metadata` + `de-system` + `de-user0` 全程 `status=0`，成功打开加密 F2FS `userdata` 并读取 `system_de/0` |
| **M5** | 免清空 / 免分区：带锁屏 Weaver CE 解锁（挂载只读 `/android-data`） | **已完成（已提交 `26b6d6979`）** | 预加载 `st_eseservice` TA（`FD719D50-FFFB-11EB-9A03-0242AC130003`）+ 精确 12 字节 Thales Weaver AID（`A00000084453F12756180100`、`Le=0x11`）；数字密码与九宫格图案均实测解锁并只读挂载 `/android-data`（`State="unlocked", LastError=0`） |
| **M6** | `kexec-into-auxos` 热启动进入 Windows 11 ARM64 | **已完成（已提交 `1b4d4a1f1` / `da2c4cfe5`）** | 实机从安卓热跳转完整进入 Windows 11 ARM64 桌面：**色彩 100% 正常**（`DSPP SPR_0/1` Pentile 4:2:2 打包）、**全部硬件驱动 `OK`**（触摸、Wi-Fi、蓝牙、Adreno 830、Hexagon NPU、音频、传感器、IR、电池、UFS，0 个异常设备）、**开机自动恢复 13.36 GB 内存**（`axram.sys`） |
| **M7** | 免分区 `win11.vhdx` 启动（`dada-winufs` + `UFKH v2` + `vhdmap` 秒级扫描） | **已完成（已提交 `10d14f095` / `610b10334` / `32b0551`）** | 支持不分区、不清空安卓数据直接从 `/android-data` 中 CE 加密的 `win11.vhdx` 引导进入完整 Windows 11 桌面；优化 F2FS RO 缓存与 `bootmgrd Rescan`，CE 解锁与启动项扫描均为秒出 |
| **M8** | AuxOS App 集成、GPU TDR 根治、显示与稳定性收尾 | **进行中（有 3 个遗留问题待处理，见第 6 节）** | GPU TDR (`0x116`) 已在 `.290`–`.293` 彻底解决（`IFPC > 8.2M`、`faults=0`、`timeouts=0`）；`/tmp/4.jpg` UBWC 小方块已在 `.293` 解决；剩余问题见第 6 节 |

---

## 2. 已提交的核心移植工作（`master` @ `630e36eae`）

### 2.1 基础外设与显示（`bb8cb0ec8` / `0362f621e` / `eb233c63f`）
- **O3 面板显示（`1200x2670@120Hz`）**：支持原生 DSC 1.2 4:2:2 PPS（容器 bpp / xmit delay 计算）及冷启动 RGB DSC 覆盖。
- **触控**：Synaptics S3910 SPI 触控（`synaptics-tcm-spi`）正常工作。
- **网络与 USB**：修复 WCN7861 Wi-Fi DHCP reconcile；为 `kexec` 场景补充 DWC3 UTMI-as-PIPE 高速回退。

### 2.2 `fastboot boot` → Windows 11 ARM64 全硬件移交（`630e36eae`）
解决冷启动 AuxiliaryOS 引导 Windows 时的全部显示与外设移交问题：
1. **Windows 启动卡 AuxiliaryOS Logo / 无法接管显示**：
   - 修复 DPU12 XBL Source Split Stage 5 移交配置（`VIG0/VIG1 -> LM0/LM1`、`LM1 LM_OP_MODE=BIT(31)`、`VIG1 OUT_XY=tile_width`、Stage 5 `0x4140`、`SSPP_CDP_CNTL=0xf`、清除 scaler/CSC、`dpu_v12_0_sm8750_dada` / `dpu_fetch_sm8750_dada`）。
2. **蓝牙驱动丢失（`ACPI\DADB7861\0` `STATUS_DEVICE_BUSY`）**：
   - 在 `kernel/drivers/radio/bluetooth/hci_qca.c` 增加 `qca_handoff_offline` / `qca_handoff_online`，并在 `msm-geni-serdev.c` 的 `close_port()` 中补充 `msm_geni_uart_disable_resources()`，彻底释放蓝牙 UART 资源。
3. **Hexagon NPU Code 43（`ROOT\DEVGEN\DADAHEXAGON`）**：
   - 在 `kernel/drivers/soc/qcom/smem/api.c` 移交时仅重置 CDSP SMEM host 5（`hosts[] = {5U}`），保留 ADSP host 2 不动，确保 `DADAHEXAGON` 与 `DADASENSORS` 同时正常。
4. 清理了调试阶段添加的 5 色进度条（`efi_boot_debug_bar`）。

---

## 3. 已提交的热跳转 Windows 与 QTEE/FBE 修复（`master` @ `1b4d4a1f1`）

以下 6 个文件已实机验证通过并提交至 `1b4d4a1f1`：

1. **`kernel/uefi/providers/display/modes.c`**：
   - 修复点击 Boot Windows 瞬间重启：`kexec` 路径（`mm_unusable_active()`）下跳过固定映射 `0xFC800000`（`cont_splash_region` 被安卓标为不可用），改由 4 GB 以下可用 RAM 动态分配 GOP 帧缓冲。
2. **`kernel/fs/fat/metadata.c`**：
   - 修复 `bootmgfw.efi` 卡死黑屏：ESP 根目录 `EFI` 项存在非法 FAT 日期（`0x4e20`，`day=0`），`decode_stamp()` 原返回 `EIO` 导致 `EFI_FILE_GET_INFO("EFI")` 连续 8 次返回 `EFI_DEVICE_ERROR` 无法进入 `EFI\Microsoft\Boot\BCD`；改为返回 `ENOENT` 忽略非法时间戳后 `bootmgfw.efi` → `winload.efi` → `ExitBootServices` 一次通过。
3. **`kernel/drivers/soc/iommu/arm-smmu/platform.c`**：
   - 修复热跳转 Windows 中触摸/Wi-Fi/音频/传感器/IR/FastRPC 等 `DADASMMU` 外设全部失效：重写 `smmu_dada_handoff_stop()` 使其安全支持 `hw->previous_system`，先 unmap 安卓遗留的 80+ 条 orphan stream（仅保留 Display + UFS），释放安卓旧 context bank 后动态挑选两个非固件/非 Gunyah 嵌套的 context bank 作为 `cb_coh`（UFS `0x60`）与 `cb_nc`（Display），使 Windows `dada_smmu` / `dada_touch` 的 `DssRead()` 全部通过，实机验证所有设备 `OK`（仅 5 个手动禁用的 UFS LUN 除外）。
4. **`kernel/drivers/soc/firmware/qcom-qtee/query.c`**：
   - 新增内核命令行参数 `qcom_qtee.os_version=`、`qcom_qtee.os_patch=`、`qcom_qtee.vendor_patch=`（`.max.uint32 = UINT32_MAX`），用于冷启动场景触发 KeyMint `CONFIGURE`（`0x2116`）。
5. **`kernel/drivers/soc/firmware/qcom-qtee/keymint.c`**：
   - 修正 `set_keymint_version`（`0x3121`）载荷：由裸整数 `0x19, 0x01, 0x2c` 改为 CBOR map `{11: 300}` = `0xa1, 0x0b, 0x19, 0x01, 0x2c`。
6. **`kernel/drivers/soc/firmware/qcom-qtee/gpese.c`**：
   - 在 `select_weaver()` 中新增小米 15 Thales ST54L eSE 的 Weaver Applet AID：`A0 00 00 08 44 53 F1 27 01 1B 03 3B 84 01 00 00`。

### M6 体验优化状态（全部已完成）
- **运行内存 6.60 GB → 13.36 GB（已实机验证，开机自动生效）**：已用本机 LLVM/WDK 工具链交叉编译并用 `dada-test` 证书签名 [axram.c](file:///home/night/AI/Codex/WOA/AuxiliaryOS/tools/axram/axram.c)，部署到 Windows `C:\Windows\System32\drivers\axram.sys`（`sc create axram type= kernel start= system error= ignore`）；热启动 Windows 开机自动恢复 **13.36 GB** 内存（+6.77 GB），冷启动无 `AXRM` 表时自动安全忽略。
- **热跳转屏幕偏色（已修复并提交 `da2c4cfe5`）**：对照小米 15 官方 `MiCode/vendor_opensource_display-drivers`（`dada-v-oss`）`sde_hw_reg_dma_v1_color_proc.c` 与 `sde_hw_ctl.c`，在 [pipeline.c](file:///home/night/AI/Codex/WOA/AuxiliaryOS/kernel/drivers/interaction/display/qcom/dpu/pipeline.c) 中为 `acpi_dt_dada` 非接管冷启 `native_422` 路径精确写入 `DSPP SPR_0`（`0x69400`）/ `SPR_1`（`0x6a400`）Pentile RG-BG Type A 寄存器，并在首次 CTL 刷新时提交 `CTL_DSPP_0/1_FLUSH (BIT(8))` + `CTL_FLUSH (BIT(29))`，AuxiliaryOS 与热跳转 Windows 色彩均 100% 恢复正常。

---

## 4. 免分区 FBE `userdata` 解密验证结论

### 4.1 关键分区与系统参数（实机核对）
- `metadata`：`/dev/sda17`，PARTUUID `a2de9c35-4949-da0c-8500-5ed13452017c`
- `userdata`：`/dev/sda34`，PARTUUID `add6de4f-33c8-496b-a3ef-b0f8c8667232`
- ICE 引擎：`ufshc@1d84000: Qualcomm ICE 4.0.3 using HWKM`
- KeyMint 版本：`v0=5 v1=3 v2=5 v3=3000`（HyperOS 4 / Android 17，`os_version=170000`、`os_patch=202609`、`vendor_patch=20260901`）

### 4.2 冷启动 vs 热跳转对比
- **`fastboot boot` 冷启动**：`0x200 / 0x207 / 0x3121 / 0x2116` 均返回 `status=0`，但 `0x310f (BEGIN)` 固定返回 `status=-8`，原因是 `fastboot boot` 缺少 ABL 正常引导安卓时下发的完整 ROT 状态。
- **`kexec-into-auxos` 热跳转（实测通过！）**：
  - 复用安卓已配置好的 `keymaster64` TA，**`metadata`、`de-system`（slot 0）、`de-user0`（slot 1）的 `0x310f / 0x3111 / 0x3112 / 0x311d` 全部返回 `status=0`**；
  - 成功以只读方式打开 FBE 加密的 F2FS `userdata`，并校验读取 `system_de/0`（12 个条目）以及 `system/locksettings.db`、`.pwd`、`.weaver`。

### 4.3 带锁屏 Weaver CE 解锁（已打通，`26b6d6979`）
- 小米 15 Weaver 硬件栈：`android.hardware.weaver-service.thales` → `ese_weaver_thales.so` → `libjc_weaver_transport.so` → `android.hardware.secure_element-service.qti` → `libGPQeSE.so` → GP eSE TA（`32552B22-89FE-42B4-8A45-A0C4E2DB0326`）→ **`st_eseservice` TA（`FD719D50-FFFB-11EB-9A03-0242AC130003`）** → ST54L eSE。
- **核心修复（`kernel/drivers/soc/firmware/qcom-qtee/gpese.c`）**：
  1. 预加载 `st_eseservice` TA（`FD719D50-FFFB-11EB-9A03-0242AC130003`），解决热跳转关机卸载该 TA 后 `GP_CMD_OPEN` 在 <0.2ms 返回 `0xFFFF000E` 的根因；
  2. 修正 Thales Weaver AID 为精确 12 字节 `A0 00 00 08 44 53 F1 27 56 18 01 00`、`Le=0x11`，并在加载 `st_eseservice` 时优先选择；
  3. 修复 `gp_invoke_simple()` 检查 `rsphdr+16` 返回码，并补充按需 ST54L I2C/GPIO 冷复位回退与 QUPv3 AHB 时钟使能。
- **实机验证**：数字锁屏密码（`123456`）与九宫格图案（`1258`）均一次通过 `gp-cmd-open ret=0` → Thales Weaver Read `SW=9000` → KeyMint CE 解包 → `fs: mounted userdata (android_data) on /android-data`（`State="unlocked", LastError=0`），且 `vhdmap.scan` / `key-handoff` / `next-os-write` 均处于就绪状态。

---

## 5. 常用构建与热跳转命令

### 5.1 构建 AuxiliaryOS 内核
```sh
# 必须匹配 out-sm8750/.build-options 中的工具链参数（勿手传 ARCH/CROSS_COMPILE/LTO=0，避免触发 SVE 汇编报错）
cd /home/night/AI/Codex/WOA/AuxiliaryOS && \
O=/home/night/AI/Codex/WOA/AuxiliaryOS/out-sm8750 \
make CC=aarch64-linux-gnu-gcc-14 CXX=aarch64-linux-gnu-g++-14 \
  CPP="aarch64-linux-gnu-gcc-14 -E" CCLD=aarch64-linux-gnu-g++-14 \
  -j$(nproc) /home/night/AI/Codex/WOA/AuxiliaryOS/out-sm8750/kernel.kern
```

### 5.2 安卓侧 `kexec-into-auxos` 武装命令（含 FBE 只读解锁）
```sh
/data/local/tmp/auxos/ksym-insmod /data/local/tmp/auxos/kexec-into-auxos.ko
/data/local/tmp/auxos/kexec-into-auxos-load -a auto -R \
  -c 'acpi_dt.dada=1 qcom_ice.use_wrapped_keys=1 qcom_ufs.readonly=1 \
      qcom_ufs.userdata_partuuid=add6de4f-33c8-496b-a3ef-b0f8c8667232 \
      qcom_ufs.metadata_partuuid=a2de9c35-4949-da0c-8500-5ed13452017c \
      qcom_qtee.query=keymint-ro-fbe qcom_qtee.volatile_keymint=1 \
      qcom_qtee.binding=none qcom_qtee.fbe_conversions=4 qcom_qtee.ce=1 \
      adb_tcp_port=5555 adb_tcp_interface=wlan0' \
  /data/local/tmp/auxos/kernel.kern /data/local/tmp/auxos/initramfs.cpio
# 确认后触发：
setprop sys.powerctl reboot,kexec-into-auxos
```

---

## 6. 当前遗留问题与排查记录（2026-12-29）

### 6.1 问题一（P0）：低亮度下全屏纯黑间歇性发棕黄 / 灰蒙蒙

#### 现象特征
- 在 `win11.vhdx` 低亮度档位（系统亮度 ~5%–19%，`DBV=111~165`，`PeakNits=21`）下，全屏纯黑（含锁屏黑屏、蓝屏背景、Windows 启动转圈切桌面黑屏段）出现明显的**棕黄色 / 灰蒙蒙**发光。
- 亮度越低越明显，亮度越高越淡（趋近不可见）。
- 在 AuxiliaryOS 菜单界面内纯黑背景正常（亮度较高）；进入 Windows 后出现。
- **关键异常（最新实测）**：在完全相同的冷启路径与配置（`EnablePanelSleepIn=0` + `EnableMdssGating=0` + 关闭 App「跳转时不关屏」+ `qcdxkm8750 32.0.8750.293`）下表现为**间歇性**：
  - `17:14` 启动：刚进桌面纯黑，锁屏息屏 3 秒 → 亮屏**保持纯黑**；
  - `17:33` 重启回安卓 → AuxOS → Windows：刚进桌面**再次发棕黄**。

#### 已通过实机彻底排除的因素
1. ❌ **非 AuxiliaryOS 冷启复位 / `on-command` / DSI/DPU 初始化问题**：
   - 在 AuxiliaryOS 中实测 `mmio` 转储 `DSI0_CTRL` / `DSC` / `SPR` / `INTF_1` / 电源轨与 ABL 一致；
   - **决定性反证**：使用 `o3adopt1` + `rebootDirect` 无缝保留安卓原厂活态 MDSS + DSI + O3 面板（AuxiliaryOS 全程未复位面板、未重跑 `on-command`）进 Windows 后，锁屏 3 秒 → 亮屏**依然发棕黄**。
2. ❌ **非单纯 `d0 04` 工厂模式残留**：
   - 已在 `qcdxkm8750`（`SyncO3NormalMode`）与 AuxiliaryOS（`dsi_downstream_o3_post_enable`）同步改用零售 `d0 05` + `c1 03 ff` + 锁页，但仍会在部分重启或锁屏唤醒后复现。
3. ❌ **非单独的 `EnablePanelSleepIn` 或 `EnableMdssGating` 开关所致**：
   - 2×2 实测矩阵：
     - `EnablePanelSleepIn=1, EnableMdssGating=0`：多数开机纯黑，锁屏 3s → 亮屏变棕黄；
     - `EnablePanelSleepIn=0, EnableMdssGating=5`：开机转圈切桌面时（空 VidPN 触发带电拉断 `DSI0_PHY`/`GDSC`）即变棕黄；
     - `EnablePanelSleepIn=0, EnableMdssGating=0`：`17:14` 开机+锁屏均纯黑，但 `17:33` 重启开机即变棕黄。
4. ❌ **非 `EnableLtpoIdle`（10 Hz `cf 16`）、非 DC 调光 `0x6c`、非 `dada_cpupwr` DRIPS、非 `.292` pre-`0x11` 97 条命令缺失**（逐一实测排除）。
5. ⚠️ **物理 ABL 分区（`D:`）对照尚未在同等低亮度核验**：
   - 已读取 `D:\ProgramData\Xiaomi15Display\status.bin`，其记录亮度为 **`PanelDbv = 704`（约 40% 亮度）**，比 `win11.vhdx` 当前 `DBV=111` 亮 6 倍以上，尚需在同等低亮度（~15%–20%）下确认 ABL 物理 Windows 是否真能保持纯黑。

#### 下一步根因定位计划（停止盲猜，改为直接实测 diff）
1. 在 `qcdxkm8750` 新增只读诊断 Escape，一键导出：
   - **O3 DDIC 内部寄存器**：`0x0A`、`0x52`、`0x54`、`0x56`、`0x6C`；Page `0x10`（`0xD0`、`0xCF`、`0xC4`）；Page `0x11`（`0xC1`、`0xD5`）；Page `0x12`（`Vint` 寄存器 `0xBF`、`0xD9`、`0xDF`、`0xEB`、`0xC3`、`0xD2`）；
   - **DPU12 DSPP 色彩寄存器**：`GAMUT (0x55000)`、`PCC (0x55700)`、`GC (0x557C0)`、`DITHER (0x690E0)` 及 `OsGamma` / `DscBpc` 状态。
2. 分别抓取一份**正常纯黑**快照和一份**发棕黄**快照做逐字节 `diff`，直接锁定变化的硬件寄存器。
3. 在普通 ABL 物理 Windows（`D:`）把亮度拉到同等低亮度（~15%–20%）做基准对照（开机 + 锁屏 3 秒唤醒）。

---

### 6.2 问题二（P0，✅ 已于 2026-12-29 升级解决）：`fullMem` 热跳转偶发 `WHEA_UNCORRECTABLE_ERROR (0x124)` 与 `winvdisks` 迁移

#### 升级与迁移成果（已真机验收通过）
- **AuxiliaryOS 升级至上游 `20261229`（`931015740`，分支 `dada/20261229`）**：
  - 完整合入上游 `WHEA 0x124` 修复（`kexec-into-auxos` 共享区/remoteproc/`ramoops` 保护 + EFI 不可执行借出页与 `rmtfs` 回收保护），已丢弃不稳定的 `rebootDirect`/`o3adopt1`，保留 3 个冷启显示修复；
  - 修复 `arm-smmu/platform.c`（`smmu_dada_handoff_stop` 改用上游 `dc4b5c14f` 的 `device_dma_boot_kept(att->consumer)`，避免 UFS SMMU stream 移交时被误解除映射）；
  - 更新 `kernel/firmware/acpi/arm/dsdt.c` 支持 `qcom_ufs.winvdisks=1` 输出 `UFS0._HID = CLFN0011`（保留 `qcom_ufs.winufs_id=1` → `CLFN8750` 回退）；
  - 修复 `LauncherViewModel.java` 在未内置私有 `libwintool.so` 时跳过 `winvdisks-own` 阻塞。
- **Linux 交叉编译并测试签名完整 `AuxiliaryOS/winvdisks` ARM64 套件（`tools/build-winvdisks.py` → `artifacts/winvdisks-signed-ctl/`）**：
  - 修复 `wvdufs` 在 Windows 11 26100/26300 ARM64 上 `StorPortGetDeviceBase(..., ACPIBus, ...)` 返回 `NULL` 的兼容性问题（`drivers/wvdufs/uke_ufs_storport.c` 增加 `PNPBus (15)` / `Internal (0)` 回退，同步传给 `WvdUfsConsumeHandoff`），并在 `drivers/wvdufs/wvdufs.inf` 补齐 `ACPI\VEN_CLFN&DEV_0011` 与 `Parameters\PnpInterface (0/15/17=1)`；
  - 迁移镜像至元数据加密目录 `/data/auxos/disks/win11.vhdx`（不再需要输入锁屏密码解锁 CE），并为旧无日志固定 VHDX 原地追加 1 MiB 标准清零 VHDX 日志区（`LogOffset = 0xC80300000`，`LogLength = 0x100000`，重算 Header 1/2 Castagnoli CRC32C），解决 `fmt_vhdx.c` 写模式 `WVD_EROFS`；
  - **实机验收结果**：无需解锁 CE 直接进入 `win11.vhdx` Windows 11 Pro Build 26300 桌面，`TotalRAM = 13.96 GiB`，`ACPI\CLFN0011\0`（`wvdufs.sys`，HS-G5 × 2 lanes，ICE HWKM v2.2，`HandoffResult=0, ProgramResult=0, WritableRanges=1`）、`wvdhide.sys`（`State\Disk = hidden`，物理 UFS LUN 0..5 全只读、无格式化弹窗）、`winvdisks.sys`（`wvdctl list` 挂载 `/auxos/disks/win11.vhdx` 51200 MiB 4K 扇区读写正常）全部 `OK`，设备管理器 **0 个异常设备**，`WHEA-Logger` **0 条事件**。

---

### 6.3 问题三（P1，✅ 已清理）：AuxOS App 开启「跳转时不关屏」（`rebootDirect`）卡死
- 已在升级至 `dada/20261229` 时彻底移除实验性的 `rebootDirect` 与 `o3adopt1` 改动，统一走标准稳定冷启跳转路径。

---

### 6.4 2026-12-30 体验完善（✅ 全部实机验证通过）
- **AuxOS Loader App 完整磁盘管理与驱动解包**：
  - 从官方 Release APK 提取 `libwintool.so` 与 6 个静态文件系统工具（`libe2fsck.so`、`libfsck.f2fs.so`、`libmke2fs.so`、`libmkfs.exfat.so`、`libmkfs.f2fs.so`、`libresize2fs.so`）至 `tools/auxos-loader-app/prebuilt/jniLibs/arm64-v8a/`，还原 `LauncherViewModel.java` 与上游 `931015740` 源码零差异；
  - 补齐 `prebuilt/assets/windows-drivers/manifest.json`，修复仅打包 `-Pauxos.windowsDiskDrivers` 时 `WindowsDisksService.unpackMore` 报 `/data/auxos/app/drivers/disk` 不存在的问题。
- **免手动命令行适配小米 15 与偏色根治**：
  - 在 `kernel/drivers/base/acpi/dt/provider.c` 新增 `acpi_dt_dada_detect()`（在 `kernel/kernel/main.c` 早期命令行之前调用），按设备树自动识别小米 15 启用 `acpi_dt_dada`（仍支持 `acpi_dt.dada=0` 显式关闭）；
  - 移除 `kernel/drivers/interaction/display/qcom/qcom-dsi/downstream-binding.c` 中过时的 `cold_rgb_override`，即使 App 默认命令行带 `display_no_firmware_fb` 也正常走 `native_422` + `DSPP SPR_0/1`，彻底消除默认命令行进 AuxOS 偏色。
- **VHDX 启动项加载提速（数十秒 → 2 秒内）**：
  - `kernel/drivers/storage/dm/control.c`：`DM_TABLE_LOAD` 在 extent pin 后对同一文件仅做一次 FIEMAP 缓存，后续数千 target 改为内存二分查找；
  - `kernel/fs/f2fs/node.c` + `f2fs.h`：F2FS FIEMAP 按最多 32 个连续 direct node（128 KiB）合并单次 `optical_read()`、段内连续数据块合并发射，`F2FS_TABLE_BLOCKS` 从 `16` 增至 `128`；
  - `user/vhdmap/main.c`：`scan_volume()` 优先扫描 `auxos/disks`，叶层/普通文件按 `.vhdx` 预过滤跳过 1,200+ 无效 `lstat()`，`FIEMAP_BATCH` 升至 `1024`，`map_block_cb()` 改为二分查找。
- **Windows（`WIN11VHDX`）驱动仓库清理、NFC 补装与全套驱动回归**：
  - 安全清理 118 个重复/旧版 OEM 驱动包（含 58 个旧 `dada_cpupwr`、45 个旧 `qcdxkm8750`、旧 `dada_winufs` 等）与 7 个已停用调试服务，第三方驱动包精简为 27 个唯一最新版，设备管理器 `ErrorPnP = 0`；
  - 补装并修复上层 UMDF2 NFC 驱动 `dada_nfc 26.12.30.1`（`ROOT\DEVGEN\DADANFC` `Proximity` 正常，`SCardSvr` 运行）：通过 `WudfHost_ext__4644.mdmp` 与 `NfcCx.dll` 反汇编定位 `NfcCxDeviceDeinitialize()` 在 `EvtCleanupCallback` 调用 `WdfIoQueueStopAndPurgeSynchronously` 引发 `WUDFVerifierFailure` (`FxIoQueue::FatalError` `0x50100040000000a`)，移至 `EvtDeviceReleaseHardware` 并在 `HostActionStart` 重试前补 `HostActionStop`，实机连续 3 次禁用/启用循环 0 崩溃；
  - 修复 `AuxiliaryOS + winvdisks` 下屏下指纹（QFS4008 + Windows Hello）全链路：
    1. 升级 `dada_modem` 至 `26.12.30.2`（`qtee_svc.c` 增加 `ACPI#CLFN0011#0`、`ACPI#VEN_CLFN&DEV_0011#0` 与 `\\.\Scsi0:`..`Scsi7:` 的 StorPort RPMB 探测，并携带 `DADA_MODEM_QTEE_DISPATCH_CBO_IOCTL` `0x80022060` 支持）；
    2. 反汇编 Windows 11 Build 26300 `storport.sys` 确认 `RaidAdapterSendRpmbRequest` 在 `ConfigInfo->SrbType == SRB_TYPE_STORAGE_REQUEST_BLOCK (1)` 时跳过 SRB 分配直接返回 `STATUS_NO_MEMORY (err=8)`；在 `winvdisks` `wvdufs 1.0.21.1`（`uke_ufs_storport.c`）对齐 `storufs.sys` 改用 `SRB_TYPE_SCSI_REQUEST_BLOCK`，配合 `wvdufs\Parameters\Device\Rpmb = 2` 实机验证 Gatekeeper RPMB 读写（`QTEE_RPMB_WR ok=1 res=0x0`）、屏下指纹叠加图标、Windows Hello 录入与锁屏指纹解锁全部通过；
    3. 规范化指纹存储与 Overlay 路径（`dada_fp 26.12.30.1`）：WBF 数据库默认落盘至 `%SystemRoot%\System32\WinBioDatabase\{7F2B4D10-8A54-4C9E-B1D3-90E1C2D4F5A0}.DAT`，`gk_handle.bin` / `firmware` / `persist` / `storage` 迁移至 `C:\ProgramData\Dada\Fp\`（保留旧路径 `C:\Dada\fp` 自动迁移/回退），并将 `dada_fp_overlay.exe` 打包进 `dada_fp.inf` `DIRID 13` 与 `AddService=DadaFpOverlay`（默认以服务模式运行），实机验证锁屏 FOD 图标与直接解锁正常。
    4. 修复待机被指纹误唤醒（`dada_fp 26.12.30.2`）：`dada_fp_adapters.c` 动态注册 `GUID_CONSOLE_DISPLAY_STATE` 与 `PowerRegisterSuspendResumeNotification`，息屏/新型待机期间挂起采集线程并隐藏指纹环，亮屏后自动恢复，且非匹配结果需连续 2 帧防抖确认；实机连续待机 `6 分 53 秒`（`412.9s`）0 次误唤醒，亮屏首帧秒解。
- **修复 AuxiliaryOS 热跳转下的 5G 基带（`dada_modem 26.12.30.6`，实机 5G 上下行验证通过）**：
  - `transport.c`：新增 `DadaModemTransportResetForBoot()` 在冷启 MPSS 前清零 Android 残留的 SMEM GLINK FIFO 指针/缓冲区与 SMP2P 状态（根治 MPSS 看门狗超时 `dog_hal_common.c:178`），且 `DadaModemSmemAllocItem(497)` 改为仅依赖 `EnsureSmemPartition()`（修复首次开机 `IPA_START step=3`）；
  - `ipa.c` & `mpss_pas.c`：对齐原厂 `ipam.ko`，检测到 `GSI_STATUS.ENABLED == 1` 时跳过 `PAS 0x0F`（严禁调用 `PAS_SHUTDOWN(0x0F)`），并等待 `GlinkVersionReady` 而非旧 SMP2P 位；
  - `service.c`：检测到 Android 已加载 IPA uC（`ucVer != 0 || ucResp != 0`）时，向 MPSS `QMI_IPA_INIT_MODEM_DRIVER_REQ` 传入 `skip_uc_load = 1`（`is_ssr_bootup`）并置 `UcReady = 1`，根治 `ipa_hwp_init.c:459` 断言崩溃；
  - **实机 5G 测速与稳定性验证（中国电信 5G，室内 `-91 dBm`）**：开机一次成功（`IPA_START step=100 gsi=1 ucVer=1 skipUc=1` → `dataEnabled=1`），20 包 ping `223.5.5.5` 0% 丢包（均值 `46ms`），4 并发下行 `98.9 Mbps`（`11.79 MB/s`），4 并发上行海外节点 `22.8 Mbps`（`2.71 MB/s`），累计收发 `187.9 MB / 36.2 MB`，TCP 重传率 `0.01%`，网卡与 IPA 硬件 `rxDropped = 0`、`gsiErrorLog = 0x0`。
  - **中文运营商名称与 Home Provider 修复（`dada_modem 26.12.30.7`）**：`mbim.c` 升级 `mbim_append_utf16_max()` 支持 UTF-8→UTF-16LE 编码并将国内运营商映射为中文（`中国电信`/`中国移动`/`中国联通`/`中国广电`）；`mbim_bridge.c` 在 `EF_IMSI` 就绪后立即预填 `ProviderId`/`ProviderName`，修复 Windows `MBIM_CID_HOME_PROVIDER` 首次查询报 `NOT_INIT`（`0xffffffff`），控制中心快捷开关与 `netsh mbn` 均正确显示 **`中国电信(5G)`** 并已正式安装至 `DriverStore`（`oem7.inf`）。
- **LPDDR5X & UFS 4.0 性能基准验证（`WIN11VHDX` 原生 ARM64 Direct I/O 实测）**：
  - **LPDDR5X-9600**：8 核读 `63.95 GB/s`（理论峰值 `76.8 GB/s` 的 83.3%），单核超大核读 `46.82 GB/s`，延迟 `4 MiB (L2) = 11.3 ns` / `128 MiB (DRAM) = 106.9 ns`，满血达标；
  - **UFS 4.0 (`MICRON MT512GAYAX4U40` + `wvdufs`)**：`C:` VHDX 顺序 1M QD8 读 `4,162 MB/s` / 写 `3,934 MB/s`（满血 HS-Gear5 双通道），QD1 4K 延迟 `86–97 µs`；高队列 QD16 随机 4K 读 `63.2 MiB/s`（`16.2k IOPS`，裸盘 `102.3 MiB/s` / `26.2k IOPS`）。

---

### 6.5 2027-01-02 已知上游问题记录（⏳ 待上游跟进）：从安卓热启动 AuxiliaryOS 偶发黑屏 1~3 秒直接重启回安卓
- **现象**：安卓运行一段时间后，通过官方 AuxOS App 触发热启动（`reboot,kexec-into-auxos`），偶发黑屏 1~3 秒内即出现小米 Logo 重启回安卓，重启后 `ro.boot.bootreason = reboot,kexec-into-auxos`。
- **根因（已在小米 15 真机 `late_survey` 实测坐实）**：
  - 失败发生在安卓侧内核模块 `kexec-into-auxos.ko` 的 `late_place()` 阶段（**尚未拷贝也尚未进入 `.kern`**），与 `.kern` 代码本身无关。
  - 当前 `auxos-dada-20261231-acpi.kern` 的 `image_size = 0x01f06000`（`31.02 MiB`）、`initramfs = 20.63 MiB`、`dtb = 1.47 MiB`。
  - 上游 `tools/kexec-into-auxos/kexec-into-auxos-late.c` 的 `late_page_fit()` 过严，拒绝了全部 `zram0`（`zsmalloc`）、`vmalloc`、`shmem` 以及安卓自身内核镜像与 `vmemmap`（`PageReserved`）。真机运行久后 `/dev/block/zram0` 占用约 `1.17 GB`（28.5 万零散 4 KiB `zsmalloc` 页），原版模块实测 `late_survey`：`no window of 0x1f06000 bytes after 0; longest run 7 MiB at 0x8a607000; 2 MB blocks 7749, clean 74`，直接返回 `-ENOSPC` 调 `emergency_restart()` 重启回安卓。
  - 次要竞态：`kexec-into-auxos-tramp.S` 将关闭 Gunyah 看门狗的 SMC（`0x86000005, arg 2`）放在 55 MiB 无缓存拷贝之后。
- **已验证的修复思路（本地已实测，暂不改动官方 App）**：
  - 将 `full_mem_vm_mark()` / `full_mem_own_mark()` 提前到 `late_place()` 之前，`late_page_fit()` 对齐 `full_mem_classify()` 放行安卓自身镜像 + `vmemmap`（`full_mem_reserved_ours_at()`）、纯 CPU `vmalloc` 与安静 `shmem`，`late_find()` 补齐 `lpi_tables` / `shared_region` 冲突检查，并将 `tramp.S` 关闭 Gunyah 看门狗的 SMC 挪到拷贝之前。
  - 同态真机复测 `late_survey`：`fits: 3, last 0x200000 bytes at 0x8a000000; longest run 208 MiB at 0xbf0c00000; clean 230/7749`，`vm_selftest` 与宿主机全部测试（`no-log-window.py`、`host-test.sh` 158/158、`remotes-test.sh` 56/56、`shared-test.sh` 31/31）通过。
  - 本地验证补丁与产物位置：`AuxiliaryOS/tools/kexec-into-auxos/`（未提交）、`AuxiliaryOS/out-dada-kexec/kexec-fix/kexec-into-auxos.ko`。
- **当前处理策略**：保持官方 AuxOS App 不改动，等待上游 `BigfootACA/AuxiliaryOS` 后续更新检查是否已修复 `kexec-into-auxos-late.c` 与 `tramp.S`。期间如遇连续热启动失败，先重启一次安卓清掉 zram 碎片后再进即可恢复；后续也可按需将 `initramfs` 改为 zstd 压缩（`20.6 MiB → 6.96 MiB`）缓解窗口压力。

---

## 7. 当前各仓库本地提交状态

- **`AuxiliaryOS`（分支 `dada/20261229`，备份分支 `backup/dada-pre-20261229` @ `610b10334`）**：已完成小米 15 `20261229` 移植、`winvdisks` `CLFN0011`、自动 `dada` 检测、偏色修复与 VHDX 启动项 2 秒加载优化本地提交。
- **`winvdisks`（`main` @ `55c18ae`）**：已提交 `wvdufs` `PNPBus`/`Internal` 回退、`PnpInterface` INF 修复，以及 `wvdufs 1.0.21.1` `SRB_TYPE_SCSI_REQUEST_BLOCK` 修复 Win11 26300 `storport` RPMB。
- **`sources/woa-dada`（`night/dada-fix` @ `36e3e5f`）**：已提交 `qcdxkm8750 32.0.8750.293`、`dada_fp 26.12.30.2`、`dada_modem 26.12.30.7`、`dada_nfc 26.12.30.1`（修复 `NfcCxDeviceDeinitialize` `WUDFVerifierFailure`）。
- **`xiaomi15-woa`（`night/dada-fix`）**：已同步 `sources/woa-dada` (`36e3e5f`)、`tools/sign-dada-nfc.py`、`artifacts/winvdisks-signed/`（含 `wvdufs 1.0.21.1`）、`tools/build-winvdisks.py` 与本进度文档。

---

## 8. 下一阶段行动清单（按优先级）

1. **定位并根治低亮度发棕黄**：为 `qcdxkm8750` 增加只读 O3 DDIC + DPU DSPP 寄存器快照诊断，对比「纯黑 vs 棕黄」实机 `diff`，并补测 ABL 物理 Windows（`D:`）同等低亮度对照。
2. **可选优化**：按需把小米 15 全套 Windows 硬件驱动通过 `-Pauxos.windowsDrivers=...` 打入自编 APK，或将 `win11.vhdx` 转为动态 VHDX 以支持 `ReTrim` 空间回收。
