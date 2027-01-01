# 小米 15 Windows on ARM (`xiaomi15-woa`)

**目标设备**：Xiaomi 15（代号 `dada`，SoC `Qualcomm SM8750-AB` / Snapdragon 8 Elite，GPU `Adreno 830`）

**项目目标**：在不破坏原厂 Android 系统与独立双启动的前提下，在小米 15 上运行完整 **Windows 11 Pro ARM64** 桌面系统，并打通核心外设、网络、显示、GPU 加速与传感器功能。

> 完整的团队开发环境、工具链版本、分区适配与排错说明见 [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md)；分支与提交规范见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 硬件支持总览

| 模块 | 驱动 / 归属 | 当前状态与说明 |
| --- | --- | --- |
| UEFI 固件与双启动 | `sources/uefi-sm8750-woa` | R71 UEFI：`ACPI\QCOM0F36`（`_CID DADG0830` 统一显示 + Adreno 830 GPU）、`ACPI\DADN8750`（Hexagon CDSP NPU）、`ACPI\DADK0001`（SPMI0 GSIV 778 硬件唤醒按键）、USB0 `_PS3/_PS0` 电源管理、PCIe0 CESTA、自动签名匹配 AMU 内核兼容、ACPI PPTT / SMBIOS 8533 MT/s LPDDR5X、裸机 `DadaBootSelect` 选择器与 Magisk/KernelSU/SukiSU WebUI 模块 |
| GPU / 显示 / 视频编解码 | `qcdxkm8750` (`32.0.181.302`)<br>`dada_adreno` / `dada_display`（备用） | 开源 WDDM 3.2 内核驱动 + 原装高通 Adreno UMD + 开源 `libgsluser` / oneVPL 插件；支持 **DirectX 12 Ultimate (FL 12_2 + DXR 1.1)、48-bit SMMUv2、47-bit GPU SVM、Gen8 L1 硬件抢占、Smart DVFS、GMU IFPC、息屏 MDSS/DSI0_PLL 门控**，并默认开启 **全局 UBWC 5.0、DRR/LTPO（120↔60↔10 Hz）、MPO 直通翻转、Iris VPU35 H.264/HEVC 硬件编解码、HDR10 + FP16 scRGB 直扫、硬件光标** |
| 触摸屏 | `dada_touch` | Synaptics S3910 TouchComm HID 多点触控（已与 SMMU 解耦为纯触摸驱动） |
| Apps SMMU 路由 | `dada_smmu` | 独立基础服务（`ROOT\DADASMMU`），统一托管 WLAN、Sensors、Audio、IR 等 DMA 外设流表映射 |
| Wi-Fi 与移动热点 | `dada_wlan` | Qualcomm WCN7861 WiFiCx 驱动：支持 WPA2-PSK TKIP/CCMP 混合加密、DWC MSI 优化、802.11 STA PS、MHI M0/M1/M2/M3 与 PCIe L1SS 深度低功耗、2.4/5 GHz 原生移动热点与 ICS |
| 蓝牙 | `dada_bluetooth` | WCN7861 UART 传输、原机固件加载、H4 SCO 与原生 Windows 11 HFP 全双工通话 |
| 5G 蜂窝 / VoNR / 短信 | `dada_modem` + `dada_wwan` | Snapdragon X80 MPSS PAS 启动、MBBCx 1.0 / MBIMEx 2.0 5G WWAN、IMS VoNR/VoLTE 通话与双向 UDH 短信 |
| 充电、电源与 USB-C DP | `dada_power` + `dada_battery` | Type-C 角色、有线 Buck、SC8585 PPS 快充、NU1652 无线充、SM8750 3nm USB-C DisplayPort 外接显示、BQ27Z561 有符号 mW/mWh 电量遥测 |
| 传感器（旋转 / 自动亮度） | `dada_sensors` | Windows `PASSIVE_LEVEL` ADSP PAS 启动 + 逆向 FastRPC VFS；支持 TCS3720 屏下光感（含单机 `lightSensorCali.json` 自发光补偿）、加速度/陀螺仪/磁力计/方向/距离与自动旋转 |
| 双扬声器与麦克风 | `dada_audio` | AudioReach PortCls WaveRT：双路 CS35L42 立体声扬声器 + WCD9395 主麦录音、VoNR/HFP 语音图 |
| 线性马达震动 | `dada_haptics` | PMIH0108 HAP530 SPMI 驱动，通过 `mshidkmdf` 暴露 Windows 11 标准 HID `SimpleHapticsController` |
| 物理按键 | `dada_keys` | SPMI0 GSIV 778 硬件唤醒中断与 0 Hz 空闲模式，支持音量键、电源键及 S0ix/DRIPS 深度待机一键唤醒 |
| CPU、内存调频与深度待机 | `dada_cpupwr` | SCMI 4.0（最高 4.32 GHz / 3.53 GHz）、PSCI C4 / CL5 簇休眠、Windows S0ix DRIPS 平台空闲与 RPMh Sleep/Wake TCS、8 档平滑温控与 LPDDR5X (`MC0`) / LLCC (`SH0`) 动态调频 |
| NFC | `dada_nfc` + `dada_nfc_hw` | ST54L 双层 KMDF/UMDF `NfcCx0102`：实体卡读写、MIFARE Classic、Type-4A HCE 卡模拟与 P2P |
| 红外遥控 | `dada_ir` | QUPv3_2 SE7 GPI-DMA 红外发射（20–60 kHz 载波、空调长帧支持、空闲低电平保护） |
| 屏下指纹 | `dada_fp` | Qualcomm QFS4008 超声波指纹 KMDF 驱动、WinBio 适配器与亮斑服务 |
| 相机 ISP | `dada_isp` + `dada_cam_avstream` | Qualcomm Titan 980 硬件 ISP、四摄 CSI/CCI 采集与 AVStream 相机驱动 |
| Hexagon CDSP NPU | `dada_cdsp` + `dada_npu_mcdm` | CDSP PAS 启动、SMMU Stage-1 IOMMU 与 MCDM 计算驱动 |

---

## 仓库结构

本项目采用主仓 + 两个子模块的结构（统一在 `main` 分支开发）：

```text
xiaomi15-woa/
├── Makefile                 # 统一构建 / 签名 / 测试入口
├── sources/
│   ├── uefi-sm8750-woa/     # UEFI 固件、ACPI/SMBIOS 与独立双启动 (BootSelect / DualBoot)
│   └── woa-dada/            # 全部小米 15 Windows 11 ARM64 内核/用户态驱动源码
├── tools/
│   ├── dada-cli/            # 零外部依赖 Rust CLI：驱动交叉编译、纯 Rust ASN.1 签名、主机回归测试与校验
│   ├── dada-fw-kit/         # Android 固件/本机校准提取与独立 Extension INF/CAT 打包
│   ├── build-dada.sh        # UEFI 固件构建脚本
│   ├── qcdx_m3/             # GPU 用户态代理、oneVPL 插件与遥测工具源码
│   └── pe_io_probe/         # 加速器与烟雾测试探针源码
├── docs/
│   └── DEVELOPER_GUIDE.md   # 完整开发环境、构建与分区部署指南
├── validations/             # 各硬件模块实机验证 JSON 记录
├── sources.lock.json        # 子模块基线与发布裁剪记录
└── storage.layout.json      # 分区布局模板参考
```

---

## 快速开始

### 1. 克隆仓库（含子模块）

```bash
git clone --recurse-submodules https://github.com/TUSB-5834/xiaomi15-woa.git
cd xiaomi15-woa
```

### 2. 编译构建工具（零 Python / 零 PowerShell）

依赖工具链（WDK/SDK 与 `osslsigncode`）统一放在被 `.gitignore` 忽略的 `environment/`，构建产物放在 `artifacts/`。主机只需安装 `cargo`、`clang-18`、`lld-link-18`、`openssl` 与 `make`：

```bash
make cli        # 编译零外部依赖 Rust CLI (tools/dada-cli/target/release/dada-cli)
make list       # 查看全部支持的驱动、签名目标与主机测试
```

---

## 常用构建、测试与安装命令

### 构建与签名驱动（全部模块 + GPU + NPU）

```bash
# 编译单个驱动（如 sensors / qcdxkm8750 / dada_cdsp / dada_npu_mcdm）
make build DRIVER=sensors
make sign  DRIVER=sensors BUILD=artifacts/build-sensors OUT=artifacts/signed-sensors

# 编译 Adreno 830 GPU (qcdxkm8750 32.0.181.302) 并测试签名
make build DRIVER=qcdxkm8750
make sign  DRIVER=qcdxkm8750 BUILD=artifacts/build-qcdxkm8750 OUT=artifacts/signed-qcdxkm8750

# 一键编译全部驱动
make build-all
```

### UFS / AuxiliaryOS winvdisks（Rust 构建与签名）

```bash
make build DRIVER=winufs
make sign DRIVER=winufs BUILD=artifacts/build-winufs OUT=artifacts/signed-winufs

# 外部源码使用 AuxiliaryOS/winvdisks，先准备其 ARM64 文件系统 writer 对象。
bash /path/to/winvdisks/fs/mkkm.sh /path/to/winvdisks/fs/arm64
tools/dada-cli/target/release/dada-cli build winvdisks \
  --src /path/to/winvdisks --output artifacts/build-winvdisks --skip-ctl
make sign DRIVER=winvdisks BUILD=artifacts/build-winvdisks OUT=artifacts/signed-winvdisks
```

`winvdisks` 输出 `wvdufs`、`wvdhide`、`winvdisks` 三个 ARM64 驱动包；签名后附带 `certificates/dada-test.cer` 与 `SHA256SUMS`，兼容 AuxiliaryOS 的驱动目录格式。`--writers <dir>` 可指定 writer 对象目录，构建前会使用上游 `mkkm.sh -c` 校验输入清单。

如需同时生成 `wvdctl.exe`，省略 `--skip-ctl`，并在 `--env-root` 对应环境下准备 `msvc-arm64/Contents/VC/Tools/MSVC/14.44.35207/{include,lib/arm64}` 和 `sdk-arm64/libs`；缺少这些依赖会明确报错。所有构建与签名入口均无需 Python / PowerShell。

### 独立固件与本机校准打包

保留完整的 [`tools/dada-fw-kit/`](tools/dada-fw-kit/README.md)：Android root 下提取通用固件与本机校准，生成独立 `dada_firmware.inf/.cat`，GPU/VPU 固件由 `qcadreno181_umd.inf` 扩展包管理。源码驱动包保持独立；本机固件与私钥仅存放在忽略目录中。

### 运行主机端回归测试与 GPU ABI 校验（无需连接手机）

```bash
make test       # 运行全部 14 套主机 Clang ASan/UBSan 单元测试
make check-gpu  # 运行 qcdxkm8750 C17 + ARM64 WDK 头文件与静态不变量校验
```

### 构建 UEFI 固件

```bash
make uefi LABEL=r72
```

> 安全提醒：测试 UEFI 镜像请始终使用 `fastboot boot <boot.img>` 临时引导到内存，**切勿盲目 `fastboot flash`**。

### Windows 11 端安装驱动

将签名后的驱动包拷入手机，在管理员命令行中导入本地测试证书并使用系统内置 `pnputil` 安装：

```cmd
certutil -addstore -f Root dada-test.cer
certutil -addstore -f TrustedPublisher dada-test.cer
pnputil /add-driver package\*.inf /install
```

> **关于传感器与视频编解码原厂固件**：每台手机的 `adsp*`、`sensors-ro`（含单机屏下光感校准 `lightSensorCali.json`）、`vpu35_4v.mbn`、`gen80000_zap.mbn`、`modem*`、`CAMERA_ICP*` 等原厂专有固件需从本机 Android 分区提取（可使用 `dada-cli collect --output artifacts/device-firmware`），**严禁提交到 Git 仓库**。

---

## 安全与仓库规范

- **禁止提交私有/专有资产**：原厂固件、单机校准 JSON、设备 DTB、Windows ISO/WIM、测试签名私钥与构建产物（`artifacts/`、`environment/`）均留在本地。
- **禁止破坏分区边界**：操作设备时严禁改动 Android `userdata`、保留分区及 GPT 边界，避免在 Windows 下对包含 Android 分区的 UFS LUN 进行分区操作。
- **子模块提交顺序**：修改 `sources/woa-dada` 或 `sources/uefi-sm8750-woa` 时，须先提交并推送子仓，再更新主仓子模块指针。

---

## 开源协议与免责声明

- **主仓库 (`xiaomi15-woa`) 与驱动子仓 (`sources/woa-dada`)**：采用 **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** 开源，详见 [LICENSE](LICENSE)。其中 `tools/qcdx_m3/vpl_headers/` 保留原 MIT 协议（见 `tools/qcdx_m3/vpl_headers/LICENSE`），部分第三方头文件保留原 BSD/MIT 声明。
- **UEFI 子仓 (`sources/uefi-sm8750-woa`)**：沿用上游 EDK2 / Project Mu 的 **`BSD-2-Clause-Patent`** 协议，详见 `sources/uefi-sm8750-woa/LICENSE`。
- **免责声明**：本仓库仅包含开源代码、工具与文档，不包含任何小米、高通或微软的专有固件、校准文件与操作系统镜像。刷机、分区及双系统启动存在数据丢失或硬件损坏风险，请务必提前完整备份并自行承担使用风险。
