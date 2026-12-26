# 小米 15 Windows on ARM

设备：Xiaomi 15，代号 `dada`，处理器 Qualcomm `SM8750-AB`。
目标：保留 Android 双启动，让内部存储中的完整 Windows 11 专业版进入
可操作桌面。现已启动完整 Windows 11，并验证独立双启动、触摸、WLAN 与移动热点、
5G 蜂窝网络 / VoNR 通话 / 双向短信、蓝牙（含 HFP 全双工通话）、电量与 Type-C / PPS 快充 / 无线充 / USB-C DisplayPort、
物理按键、CPU 4.32 GHz 与 LPDDR5X 动态调频、传感器（含环境光与自动旋转）、双扬声器与内置麦克风音频、
线性马达震动、NFC 近场读写与双向卡模拟、红外遥控发射、独立 SMMU 路由服务、Hexagon CDSP NPU
以及 R60 统一显示 + Adreno 830 WDDM 2.9 GPU（`ACPI\DADG0830`）。

主仓库、UEFI（`sources/uefi-sm8750-woa`）及驱动仓库（`sources/woa-dada`）
已将 `night/dada-fix` 的全部最新提交统一合并至 **`main`** 主分支。
当前 `main` 分支包含 R60 统一显示 + Adreno 830 WDDM 2.9 GPU（`ACPI\DADG0830` + `dada_adreno 26.11.28.37`）与 USB-C DisplayPort（`dada_power 26.12.14.57`）；
**原生 Zero-Mesa GPU（`feat/zero-mesa-native-gpu`）与相机 ISP（`codex/dada-isp`）
保留在各自独立分支。**
**面向开发组成员的完整开发环境、工具链版本、构建流程、多设备自定义分区适配、驱动传输测试与四级回滚指南见 [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md)**；分支与提交流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 当前进度

| 项目 | 状态 |
| --- | --- |
| 独立 WoA UEFI | 基于一加 Ace 5 Pro SM8750 方案重建 dada 平台；GOP、三键、ESP 日志、ExitBootServices SCM 清理、ACPI PPTT 缓存拓扑、`ACPI\DADG0830`（R60 统一显示 + Adreno 830 GPU）、`ACPI\DADN8750`（CDSP NPU）、SMBIOS 8533 MT/s LPDDR5X 与 `DadaBootSelect` 双启动引导均已合入 `main` |
| Windows 启动 | 可启动完整 Windows 11 Pro ARM64；已验证 26100.9457 / 26100.9974 / 26100.9444 内核兼容启动并联网 |
| 独立双启动（归属 UEFI 仓库） | 全部双启动源码、裸机 1200×2670 选择器（`BootSelect/`）、静态 ARM64 重打包/切换工具与 Magisk/KernelSU/SukiSU 双语 WebUI 模块（`DualBoot/`）统一归口维护于 UEFI 仓库 `uefi-dada-sm8750-woa`（`sources/uefi-sm8750-woa`）；主仓库与驱动仓库不存放双启动文件 |
| UFS 存储 | 现有 sda36 的完整 NTFS 系统已安装、回读校验并启动；GPT 边界及 GUID 保留 |
| USB 输入 | 外接 USB 键盘、鼠标已可操作，完整系统触摸也已验证 |
| 内置触摸 | `dada_touch 26.12.02.1`（纯触摸驱动，SMMU Broker 已彻底解耦至 `dada_smmu`，并接入 `PlatformGccVoteLock`）；S3910 基本触摸与双指已验证 |
| 独立 SMMU 路由服务 | `dada_smmu 26.11.28.2`（`ROOT\DADASMMU` / `\Device\DadaSmmu`）将 Apps SMMU（`0x15000000`）路由服务从 `dada_touch` 抽离，提供通用 1..4 流映射接口（`DADA_SMMU_MAP_STREAMS_IOCTL`），托管 WLAN、Sensors、Audio、IR 等 DMA 外设 |
| WLAN | `dada_wlan 26.12.14.1` 在完整 Windows 11 中运行，支持 WCN7861 DWC MSI ISR 读回屏障/看门狗与热路径 TX/RX 优化、扫描延迟/实时扫描上报、连接原因诊断、WPA2-PSK TKIP 组播 + CCMP 单播混合加密、冷启动串行化以及原生 Windows 移动热点（Wi-Fi Direct GO SoftAP，2.4 GHz `688.2 Mbps` / 5 GHz `1.4 Gbps` / Auto 双频并发与 ICS `192.168.137.1/24`） |
| 5G 基带与通话/短信 | `dada_modem 26.12.13.1` + `dada_wwan 26.11.29.6`：支持 MPSS PAS 冷启动 DDR/NoC BCM boost、TZ PIL/WAITQ 跨驱动锁、MBBCx 1.0 / MBIMEx 2.0 5G WWAN（实测 `238.9 Mbps`）、DMS Online 前等待 SIM 就绪并绑定 WDS 订阅/3GPP Profile、IMS-DCM / QMI_VOICE / 双向 UDH 短信、AudioReach VoNR/VoLTE 语音图以及蓝牙 HFP 全双工 5G 通话，详见 [docs/dada-modem-handoff.md](docs/dada-modem-handoff.md) 与 [docs/dada-modem-fix-log.md](docs/dada-modem-fix-log.md) |
| 蓝牙 | `dada_bluetooth 26.12.02.3`：原机 WCN7861 固件适配、搜索/配对、冷启动串行化、QUPv3 wrap1 共享时钟与漏中断恢复，以及 H4 SCO + 原生 Win11 HFP 麦克风/扬声器全双工语音通道 |
| 电量显示 | `dada_battery 26.11.30.1`：BQ27Z561 真实有符号 mW/mWh 容量、预计续航、2 秒轮询与 I2C5 竞争退让/瞬时读取重试及有效缓存保留 |
| USB Type-C / 快充 / 无线充与 DisplayPort | `dada_power 26.12.14.57`：接入 `PMIC_RTR_ADSP_APPS` GLINK 通道，支持 HyperOS ADSP PD 属性布局自动探测、Type-C 角色管理、有线 Buck、SC8585 4:1/2:1 PPS 快充、NU1652 无线充电、SM8750 3nm USB-C DisplayPort PHY / AUX / EDID / Link Training / `USBC_PAN` HPD / USB3 扩展坞共存，以及可取消 `WDFIOTARGET` 修复 D0Exit BugCheck 0x9F 死锁 |
| 物理按键 | `dada_keys 26.11.29.2`：音量短按/长按、松手停止、电源短按关屏/亮屏，以及熄屏待机期间 SPMI 轮询自动退避至 30 ms 降功耗 |
| CPU 调频与内存/缓存 | `dada_cpupwr 26.12.02.2` + UEFI ACPI PPTT + SMBIOS：描述每核 L1 与双簇共享 12 MiB L2 缓存、默认启用 PSCI C4 保持解锁 `4320 MHz` 标称主频、5 档温控阶梯与待机限频、动态 LPDDR5X（MC0）/ LLCC（SH0）RPMh BCM 调频、SMBIOS 上报 `8533 MT/s` LPDDR5X，配套 `tune-cpu-scheduling.ps1` 调度/待机优化 |
| 显示与 Adreno 830 GPU | `dada_adreno 26.11.28.37`（`ACPI\DADG0830` R60 统一 Display + Render WDDM 2.9，支持 6 档 LTPO 刷新率、硬件 2D `CP_BLIT` 扫描输出、DXGI Flip 异步 Vulkan WSI 与多架构 Mesa/D3D UMD 打包）；同时保留 `dada_display` 纯显示驱动代码 |
| 传感器 | `dada_sensors 26.12.02.3`：Windows PASSIVE_LEVEL 拉起本机 ADSP PAS（含 TZ PIL/WAITQ 锁）、SMMU cb@3、实时优先级 `adsp_apps` 与 `PMIC_RTR_ADSP_APPS` GLINK 代理、静态 `audiopd` FastRPC 监听（12 MiB 远端堆）、TCS3720 屏下环境光（含屏幕自发光实时补偿与系统 LightSensor）、加速度/陀螺仪/磁力计/四元数方向/距离与自动旋转 |
| 双扬声器与麦克风 | `dada_audio 26.12.02.1`：AudioReach PortCls WaveRT（SMMU cb@1 + 实时优先级 GLINK），驱动双路 CS35L42（`0x40`/`0x42`，10 dB 安全增益，4×20 ms 防欠载队列）立体声播放与 WCD9395 主麦（AMIC4）录音；支持 VoNR/VoLTE 语音图、通话中自动静默缓冲并在挂断后恢复媒体播放、SPLITTER Host-RX 语音分路至蓝牙/USB 默认音频输出 |
| 线性马达震动 | `dada_haptics 26.11.27.2`：SPMI v7.2 PMIH0108 HAP530 DIRECT_PLAY（原机 2050 mV 上限、5880 us/170 Hz、闭环正弦刹车），通过 `mshidkmdf` 暴露 Windows 11 标准 HID `SimpleHapticsController`，触屏、按键与音量边界触感反馈实机验证通过（`ErrorCount=0`） |
| NFC 近场通信 | `dada_nfc 26.12.02.4` + `dada_nfc_hw 26.12.02.1`：ST54L 双层 KMDF/UMDF `NfcCx0102`（Poll 读写、Type-4A HCE 主机卡模拟、P2P、MIFARE Classic 1K 读写恢复），已合入冷启动串行化、20 秒硬件等待、RF 模式/RX 竞态修复与每帧独立 `WDFMEMORY` 通知 |
| 红外遥控发射 | `dada_ir 26.12.02.3`：通过独立 `dada_smmu` 驱动 QUPv3_2 SE7 纯 GPI-DMA 模式（`1.92 MHz`/`3.20 MHz` 载波、100 KB 空调长帧、GPIO_29 空闲低电平保护），并修复 D0Entry SMMU 等待阻塞与 wrap1 共享时钟释放 |
| Hexagon CDSP NPU | `dada_cdsp 26.12.02.1` + `dada_npu_mcdm 26.11.29.6`：UEFI 枚举 `ACPI\DADN8750`，支持 Windows PASSIVE_LEVEL CDSP PAS 启动（含 TZ PIL/WAITQ 锁）、SMMU Stage-1 IOMMU、MCDM 计算驱动、固件打包与 CLI 探针，详见 [docs/CDSP_BOOT_POWER.md](docs/CDSP_BOOT_POWER.md) |
| 独立实验分支 | 原生 Zero-Mesa GPU 保留在 `feat/zero-mesa-native-gpu`；相机双 ICP/CCI ISP 保留在 `codex/dada-isp` |

WinPE 版本为 `26100.9457 ARM64`；完整介质标识为 `26300.9457`，专业版
选择 index 3。R12 依赖 KD 临时补丁的结果单独记录，不等同于普通启动。

完整系统于 2026-11-23 经用户批准安装到现有 sda36；分区边界、GUID、Android
及 iOS 保持原样。最初安装使用 R43，当前启动使用 R49 `boot.img`，菜单选择
`Xiaomi 15 Windows 11 Pro ARM64`；`Dada Touch R35 test PE` 可继续作为诊断回退。
安装包包含触摸及 WLAN13 驱动，首次启动自动安装；完整系统运行及联网已验证。
后续驱动通过 Windows 安装，不需重写系统分区。相关记录见
[validations/wlan-validation.json](validations/wlan-validation.json)、[validations/battery-validation.json](validations/battery-validation.json)
和 [validations/display-validation.json](validations/display-validation.json)。

R30/R31 的 ADSP PAS_INIT 和 R33 首次 SPMI 写入异常仍未确认原因。
当前停止 GPIO 猜写与重复 PAS 探针，优先核实 SMEM/SMP2P 和远端通信。
共享内存元数据存在、Windows D0 generation 都不能证明 ADSP 活跃。

## 源码与来源

- `sources/uefi-sm8750-woa`：dada 固件平台，来源于
  [AnyLaySys/uefi-dada-sm8750-woa](https://github.com/AnyLaySys/uefi-dada-sm8750-woa)。
- `sources/woa-dada/src/dada-usb-power`：当前参与构建的 Windows
  只读通信诊断；来源框架为
  [AnyLaySys/woa-dada](https://github.com/AnyLaySys/woa-dada)。
  其余一加板级驱动不进入当前 dada 诊断构建。
- `sources/woa-dada/src/dada-touch`：dada 专用 S3910 TouchComm
  HID 驱动、只读诊断接口与主机测试；参考同仓库 Ace `src/syna-touch`。
- 同一驱动仓库的 `src/qcom-wlan`、`src/dada-wlan`、`src/dada-modem`、`src/dada-wwan`、
  `src/dada-power`、`src/dada-battery`、`src/dada-bluetooth`、`src/dada-keys`、
  `src/dada-cpupwr`、`src/dada-display`、`src/dada-sensors`、`src/dada-audio`、
  `src/dada-haptics`、`src/dada-nfc`、`src/dada-ir`、`src/dada-smmu`、`src/qcom-gpu`、
  `src/mesa`、`src/qcom-npu` 与 `src/dada-accelerators` 提供 `main` 分支的全部已集成 Windows 驱动。
- 独立双启动全部源码、工具、文档与模块（`BootSelect/` 与 `DualBoot/`）统一维护于
  UEFI 子仓库 `sources/uefi-sm8750-woa`（`uefi-dada-sm8750-woa`），不放入本仓库与驱动仓库。
- 硬件和协议核对参考 [7Night-kqx/linux](https://github.com/7Night-kqx/linux)
  的固定提交 `77be43d98547ab4c4eebc98a5ad1a72da9cab3b3` 与原始 dada DTB。

原始本地适配提交：UEFI `b188836ffdf2d8558c631e27c58f1c7cbbb22f1c`，
Windows 源码 `088533ca9019dd2c0693cc7247aa93670a4020c7`。
干净的 ARM64 诊断驱动构建来自 Windows 前一提交 `115c0dc`。
PE 助手测试执行时工作区有修改，源码 SHA 与回执一致，不能记为干净提交构建。

GitHub 的发布基线使用独立快照，Markdown 文档集中于本文件。
触摸修复保留已测试的子仓库提交，指针见 [sources.lock.json](sources.lock.json)，
实机结果和镜像哈希见 [validations/touch-validation.json](validations/touch-validation.json)。
`localAdaptationCommit` 保留更早本地适配提交的对应关系。
原始设备日志、Windows 介质、DTB、私钥和构建产物仅保存在本地。

发布快照省略不参与当前 dada 构建的上游 Brotli 测试样本、研究/演示资源、
Capsule 文档图片、一加固件和 WLAN 代理运行时；这些可从上游获取。
适配源码及当前构建所需固件模块保留，所有保留源码文件的 Git blob
与本地适配提交一致。具体排除范围见 sources.lock.json。

```powershell
git clone --recurse-submodules https://github.com/TUSB-5834/xiaomi15-woa.git
```

三个仓库均为私有，克隆时需要对应 GitHub 账号的访问权限。

## 构建入口

依赖放在独立 `environment/`，产物放在 `artifacts/`。Windows 诊断构建
需要 Python、`certifi`、`cryptography` 和脚本准备的便携 SDK/WDK/Zig。

```powershell
python tools/fetch-zig.py
python tools/fetch-windows-driver-kit.py sdk wdk sdk-arm64 vs-linker sdk-tools wdk-tools
.\tools\build-dada-usb-diag.ps1
python tools/verify-dada-usb-diag.py
```

协议与模拟内存检查：`tools/test-dada-usb-core.ps1`；采集器缺失设备路径
检查：`tools/test-dada-usb-diag-collector.ps1`。主机测试不等同于手机验证。
签名、ACPI 和 PE 助手工具位于 `tools/`；自动安装采集的完整诊断 WIM
仍待集成，不能据此直接作为已验证的启动包使用。

固件构建入口为 `tools/build-dada.sh`，需要专用 Linux 构建环境与原始
dada DTB。Windows 介质、设备 DTB、备份、原始日志、构建产物和私钥
留在本地，不放入 GitHub。

## 触摸修复与验证

固件为 `ACPI\\DAD3910` 提供九段有序内存资源。SMMU 上下文只读窗口
限定于本机 DT 的 1 MiB aperture，不能替换成 Ace 的宽窗口。
Windows 使用 Ace 的 GPI DMA SPI 路径，attention GPIO162 由定时器轮询。
只使用身份查询及易失报告配置命令；初始化失败保留诊断接口。

芯片返回原生报告字段程序，驱动先校验位宽、长度、触点 ID 和坐标范围，
再解析触摸数据并生成 HID 按下/抬起报告。配置完成后必须连续关闭
`0xC0` 原始报告并开启 `0x11` 标准报告，与 Android 原厂驱动顺序一致。
仅在早期关闭原始报告的旧流程初始化成功后仍无触摸帧。

验证设备为 S3910VA0A0-15.20，固件 4428424，1200×2670，最多 10 点。
两轮日志的标准报告、解析帧和 Windows 交付计数分别均为 982、575，
invalidFrames=0、lastStatus=0。第二轮记录了两个触点的 26 字节报告，
用户确认重启后双指正常。更多同时触点、边缘坐标、休眠唤醒及长期
重复启动尚未完成；不能把这两轮结果视为完整硬件验收。

在仓库根目录运行全部现有主机回归测试，无需连接手机：

```bash
python3 tools/test-dada-touch.py --output artifacts/touch-host-tests-new
```

需要 Clang 18；测试启用 AddressSanitizer、UndefinedBehaviorSanitizer。
涵盖 TouchComm、原生格式解析、SMMU 保护恢复、诊断路径及非活动 FIFO
模型回归。使用尚不存在的输出目录，保留已有测试回执。

原生 ARM64 构建需要 Linux LLVM 18、Windows SDK 26100、WDK ARM64 和
KMDF 1.33。先通过 `tools/fetch-windows-driver-kit.py sdk` 准备 SDK
共享头文件，`--kit` 指向包含 KMDF 与 ARM64 内核库的 `Windows Kits/10`。
原生链接还需从匹配 WinPE 提取审计过的内核到
`artifacts/dada-touch-pe-r35/before/ntoskrnl.exe`，固定 SHA256 见验证摘要。
保留 `/tsaware:no`：当前 ARM64 内核拒绝带 TSAWARE 标志的 Native SYS。

```bash
python3 tools/build-dada-touch.py --kit '/mnt/d/Windows Kits/10' --output artifacts/touch-build-new
python3 tools/sign-dada-touch.py --build artifacts/touch-build-new --output artifacts/touch-signed-new
python3 tools/build-dada-touch-helpers.py --signed artifacts/touch-signed-new --overlay artifacts/touch-build-new/sdk-overlay.json --output artifacts/touch-helpers-new
```

签名需 Python `cryptography`、`asn1crypto` 和原生 `osslsigncode`，后者位于
`environment/native-signing/usr/bin/osslsigncode`。私钥留在被忽略的
`environment/diag-signing`。SYS/CAT 使用 SHA256 签名，目录按摘要排序并
提供 SHA1/SHA256 查找项；签名核验不等同于桌面正式驱动签名。

`prepare-dada-touch-pe.py` 使用 `hivex`、`wimlib-imagex` 生成独立测试 WIM，
沿用 `EFI/DADA/TOUCH-R35` 和其测试签名启动项。已有项更新使用
`prepare-dada-touch-wim-delta.py`：先验证分区身份和旧 WIM 哈希，再追加
资源、最后切换头部，并核对完整回读哈希与 BCD 未变。不得将过期 BCD
哈希用于下一轮更新，也不得用完整安装脚本覆盖已有测试项。
`storage.layout.json` 记录本机分区约束，其他设备必须独立核对布局。

本地已验证启动镜像是 `artifacts/dada-woa-r37/boot.img`，测试菜单为
`Dada Touch R35 test PE`；原 sda36 PE、Android 和 sda37 保留。
测试日志保存为 `BOOT-dma11-*`，重启分配未使用的序号目录。

## 触摸分支与合并

主仓库、Windows 驱动和 UEFI 仓库各有 `fix/dada-touch` 分支。
本次只整理本地；后续推送顺序为驱动、UEFI、主仓库，确保主仓库子模块
指针已存在于远程。维护者分别审查三个仓库的最终 diff 并合入目标主分支。
本地发布基线为主仓库 `codex/woa-publish`、驱动
`codex/dada-usb-power-publish-source`、UEFI `codex/dada-woa-publish-source`；
实际 PR 目标由仓库主人指定。

```bash
git -C sources/woa-dada push -u origin fix/dada-touch
git -C sources/uefi-sm8750-woa push -u origin fix/dada-touch
git push -u origin fix/dada-touch
```

保留当前子仓库提交可直接使用已测试的指针。若维护者 squash/rebase，
合并主仓库前需更新子模块指针及来源记录，并核对源码内容与验证记录一致。

## 下一步与最终验收

1. 保留 R37 + dma11，继续验证更多触点、边缘坐标、休眠唤醒及长期重复启动。
2. 验证 SMEM/SMP2P 前置状态，再接一加 PMIC 通道握手和小米只读 MCA 响应。
3. 取得证据后接真实电池/CP、整组 OTG 配置与恢复。
4. 基于已有 PE 和输入验证继续部署完整 Windows 桌面，保留双启动回退入口。

最终验收包括内部完整 Windows 桌面、持续更新的画面、至少一种可操作
输入、系统盘读写，以及三次冷启动和三次系统重启，每次稳定十分钟。
每轮实验记录源码提交、镜像 SHA256、Windows build、启动方式、完整日志
和首个异常；未取得实机结果的项目保持待验证。

## CPU 调频（R45 已验证频率信息，恢复驱动待重启验证）

CPU 适配位于 `sources/woa-dada/src/dada-cpupwr`，参考 Ace 的
`src/qcom-cpupwr`。实机 SCMI 4.0 返回两个域、各 16 档：6 核最高
3.5328 GHz，2 核最高 4.32 GHz；之前启动档位分别为 1.9968/1.0176 GHz。
UEFI 通过原厂表更新 SMBIOS 最大频率，当前频率保留启动时的真实观察值。

默认 `EnableRuntime=0` 只读探测；`EnableRuntime=1` 的 boot-start PEP 等待
全部 8 核注册后按负载调频。保留固件限频和只读 TSENS 温度限制，只暴露 WFI
空闲状态。实机原厂表、签名、WDK INF 检查与 R44 资源保持校验已通过；
R45 实机 SMBIOS 最高频率已验证为 4320 MHz，Windows 基准频率为 4090 MHz，
PEP 注册掩码为 255。首轮调频因一次 current-level 查询错误停住；新版已增加
最低档恢复、三轮健康检查、原始固件错误记录和过期反馈检查，待下一次启动验证。
证据见 [validations/cpupwr-validation.json](validations/cpupwr-validation.json)。

```bash
python3 tools/build-dada-cpupwr.py --kit '/mnt/d/Windows Kits/10' --output artifacts/cpupwr-build-new
environment/venv/bin/python3 tools/sign-dada-cpupwr.py --build artifacts/cpupwr-build-new --output artifacts/cpupwr-signed-new
```

安装脚本 `tools/windows11/install-cpupwr-runtime.ps1 -Incoming <已校验包目录>`
要求已有正常只读探测服务，以及 ARM64 WDK `infverif.exe` 位于
`C:\Dada\Tools`（也可用 `-InfVerifier` 指定）。脚本校验签名回执、哈希与 INF，
通过 `DiInstallDriver` 安装到 DriverStore，启用下一次启动的调频；不自动重启。
更新已注册的 PEP 时使用 `-UpdateRunning`，保留当前回调至重启，不尝试在线卸载。
R45 临时启动用 `fastboot boot artifacts/dada-woa-r45/boot.img`。
联网后运行包内 `read-cpupwr.ps1`，核对 snapshot 版本 2、注册掩码 255 和 Fault 0。
`read-cpu-smbios.ps1` 读取原始 Type4；`test-cpupwr-load.ps1` 分别短时加载
性能核、大核和全部核心，记录固件档位与空闲降频，遇到故障、过期反馈或 80°C 停止负载。
需要回退时运行包内 `disable-cpupwr.ps1`，再手动重启。
三个本地仓库使用 `fix/dada-cpupwr`；每次推送须先取得用户同意。

## Windows 安全更新与恢复环境（R47）

安全更新将本机内核从 `26100.9457` 换为 `26100.9974`；自动修复使用的
WinRE 内核为 `26100.9444`。R45 的固定匹配拒绝这两个版本，ESP 日志显示
`headers=0 matches=0 status=Not Found`，对应更新后自动修复循环。

R47 支持这三个已审计的 ARM64 内核。每个 PE 头选择自己的固定函数 RVA，
随后核对完整 76 字节指令序列，仅在唯一匹配时应用既有单指令 AMU 兼容处理。
未知版本仍拒绝匹配；内核哈希、主机测试和实机待验项目记录在
[validations/kernel-compatibility-validation.json](validations/kernel-compatibility-validation.json)。
保留现有安全更新和自动修复配置，原始内核、WinRE 与注册表资料仅存本地。

新内核适配先读取当前 `ntoskrnl.exe` 和恢复镜像内的对应文件，审计 PE 头、
函数位置与完整指令，再更新 `DadaAmuMatch.h` 中的明确版本记录。
用 `tools/test_amu_kernel.py --kernel <本地文件> --output <未使用目录>` 验证
全部支持版本，提交 UEFI 后使用新的 `rN` 标签构建。
R47 校验还须通过 `verify-dada-bluetooth-boot.py --amu-version 26100.9444/26100.9457/26100.9974`
和 `verify-dada-cpupwr-boot.py`，确保现有资源和 CPU SMBIOS 处理被保留。

临时启动用 `fastboot boot artifacts/dada-woa-r47/boot.img`。
用户已确认 R47 正常进入 Windows，SSH 核对更新内核仍为 `26100.9974`。
新版 CPU 驱动注册 8 核成功，Firmware busy 响应重试后调频继续运行。
短测达到性能域 3.5328 GHz，温度保护停止了后续加压，双大核和全核负载尚待验证。
每次远程推送仍需先取得用户同意。

## 内核自动定位兼容（R48，已验证启动和联网）

R48 取消版本号和固定函数地址作为启动匹配条件：先验证有界的 ARM64 原生
PE、映射后的 `ntoskrnl.exe` 导出身份与三个核心导出，再在可读 `.text` 中
查找完整 76 字节指令序列。仅在全局唯一匹配时应用既有单指令处理。
历史版本表仅用于日志标签；不完整的可读范围、重复匹配和不同指令均拒绝修改。

这能适应函数未改变但版本头、校验和或位置发生变化的更新。将来函数逻辑、
加载器接口或其他驱动接口发生变化时，仍需重新适配；尚未验证实际未来更新。
三个原始内核、模拟版本头变更、函数跨页移动，以及损坏边界和导出数据的
ASan/UBSan 测试均通过，记录见 `artifacts/dada-amu-auto-tests1/test.json`。

```bash
python3 tools/test-amu-auto.py --kernel /absolute/path/ntoskrnl.exe --output artifacts/amu-auto-test-new
```

构建后以 `verify-dada-bluetooth-boot.py --amu-version signature-auto` 和
`verify-dada-cpupwr-boot.py` 验证最终负载。临时启动镜像为
`artifacts/dada-woa-r48/boot.img`；用户已确认正常启动和联网。实际 UEFI 日志
显示唯一完整签名匹配，`status=Success restore=Success`，更新内核为
`26100.9974`；记录见 `validations/kernel-compatibility-validation.json`。

## 屏幕亮度和刷新率（本地 fix/dada-display）

已验证标准 HS DCS `0x51` 亮度写入及 `0x52` 读回，用户确认亮度变化。
初始值 307 已恢复；测试范围为原机工厂范围 25..2731，不套用 Ace 或实验
Meizu 面板的亮度曲线。固定模式采用原机 DT 的 60/90/120 命令，GPIO86 TE
实测约 60.9/90.6/121.7 Hz，主机帧计数也随之变化；当前恢复为 120 Hz。

R49 新增独立 `ACPI\DADG8750` 显示适配器，用户已确认 Windows 启动和联网，
系统 BasicDisplay 驱动识别正常。原 `ROOT\BasicDisplay` 回退入口保持原样。
与 R48 相比仅 ACPI 固件模块变化，其他模块及内核签名匹配器保持一致。
验证命令为 `python3 tools/verify-dada-display-boot.py --help`。

显示专用 WDDM 驱动位于 `src/dada-display/dod/`，通过导出 API 名称解析
内核依赖，继承 POST 帧缓冲并支持软件旋转。`26.11.24.19` 已通过画面、
触摸和系统亮度滑块的用户验证。`26.11.24.20` 新增实际帧计数驱动的 VSync，
配对注册 GetScanLine/ControlInterrupt，保留软件渲染。启动不发面板命令；
`EnablePanelControl=0` 默认仅提供 120 Hz，启动验收后启用亮度和三档刷新率。

`0x113/7` 转储确认故障发生于 V1 `AddModeImpl`：驱动写入了新版 SDK 的
`MinimumVSyncFreq` 尾部字段。已参考 Ace 的目标模式创建流程，只填写 V1
字段并保留系统分配的尾部哨兵；不能将其改成 NOTSPECIFIED 或频率值。
同时补齐匹配 INF 的 SYS VERSIONINFO，并用独立里程碑记录启动、模式提交、
首帧和停止，避免完整模式枚举填满日志后无法验收。

当前版本已安装并完成 StartDevice、CommitVidPn 和首帧显示，设备错误码为 0。
实际桌面已列出 60/90/120 Hz，逐档切换成功，面板 TE 实测约
60.9/90.7/121.9 Hz；当前恢复为 120 Hz。用户已确认三档刷新率选项、
亮度、画面和触摸正常；再次手动启动验收待记录。证据索引见
`validations/display-validation.json`。继续使用现有 R49。

```bash
python3 tools/build-dada-display-probe.py --display-only --kit '/mnt/d/Windows Kits/10' --kernel /absolute/path/ntoskrnl.exe --output artifacts/display-build-new
environment/venv/bin/python3 tools/sign-dada-display-probe.py --display-only --build artifacts/display-build-new --output artifacts/display-signed-new
python3 tools/test-dada-display-target-mode.py --build artifacts/display-build-new --output artifacts/display-target-test-new
```

部署目录需包含签名包及 `tools/windows11/` 中的显示安装、读取和恢复脚本。
使用 `install-display.ps1` 安装，`read-display.ps1` 读取状态和完整生命周期。
确认设备无错误且启动、模式提交、首帧里程碑通过后，`read-display.ps1 -Accept`
取消启动后五分钟的自动回退。`enable-display-controls.ps1` 通过相同验收后
启用面板控制，需重启适配器生效。SSH 应通过 `read-display-console.ps1`
在当前用户桌面读取或切换刷新率，避免读取会话 0 的虚拟显示。恢复独立适配器使用
`restore-display-adapter.ps1 -Force`。这些脚本不自动重启手机。
每次推送仍需用户明确同意。

## 传感器与 ADSP（R49 + Windows PASSIVE_LEVEL PAS，已实机验证）

小米 15 的物理传感器全部挂在 ADSP/SSC（LSM6DSV 加速度/陀螺仪、AK0991x 磁力计、
TCS3720 光感/距离），无 AP 直连 IMU/Hall。本机 DT 的 ADSP FastRPC 上下文位于
`compute-cb@1`（`reg = <3>`，SID `0x1003/0x1043`，合并 IOVA 标记
`0x300000000`），不同于一加 Ace 5 Pro 的 `cb@1`。由于 `dada_touch` 独占映射
`0x15000000` SMMU 全局寄存器，`dada_touch.sys`（`26.11.25.1`）新增内核态
`DADA_SMMU_FASTRPC_IOCTL` 为 `cb@3` 幂等编程 SMR 槽位 124/125，保留原有 WLAN
SMMU 接口不变。

实机日志与反汇编确认了此前 `R30/R31` 及 `R53` 在 UEFI 阶段调用 `TZ_PIL_INIT_ID`
黑屏卡死的根因：`ScmDxeCompat.efi` 在 `ScmSipSysCall` 中将 TPL 提升到
`TPL_HIGH_LEVEL`（屏蔽 CPU 中断），而本机 QTEE 在校验 ADSP 元数据期间会产生约
114 次 `QCOM_SCM_INTERRUPTED (1)` 中断让出，中断被屏蔽后在 `0x720c` 形成死循环。
因此继续沿用现有稳定版 **R49** 启动镜像（无需改动 UEFI，也无需向 ESP 拷贝任何文件），
对照 `dada_linux` 在 `sources/woa-dada/src/dada-sensors/adsp_pas.c`
于 Windows `PASSIVE_LEVEL`（开中断）直接从 `C:\ProgramData\Dada\Sensors\adsp`
加载本机匹配的 `adsp_dtb` 与 `adsp`（4KB 物理连续 `MmNonCached` 元数据页，完整支持
`QUIRK_A6`、`QCOM_SCM_INTERRUPTED` 与 `QCOM_SCM_WAITQ_SLEEP`）。

独立驱动与服务位于 `sources/woa-dada/src/dada-sensors`（稳定版
`26.11.28.1`）：自启动服务 `dada_sensors_service.exe` 启动时幂等拉起 ADSP PAS、
提供受限逆向 FastRPC VFS，并从运行目录动态加载本机 `lightSensorCali.json` 与
`sm8750_tcs3720_fb.json` 标定参数及同步 `\\.\LCD` 当前亮度；`dada_sensors.sys`
通过 GLINK/QRTR 采集并上报 11 个 Windows HID 传感器设备。针对本机屏下光感
`sns_tcs3720_fb` 默认 `current_bk=255` 关闭内部 VSync（`0xb1[3]`）以及前摄下方
`(601, 280)` 亮色画面自发光会把环境光拉高的问题，驱动先向 `ambient_light_raw`
下发 `OEM_CONFIG`（`0x800`，`BACKLIGHT=0`），再订阅 `ambient_light_cal_strm`
10 Hz 四通道流，只读抽样扫描帧缓冲 `0xFC800000` 顶部光圈像素（Gamma 2.2），结合
26 档 `DBV` 四面体色彩插值、120 Hz 占空比系数与 PWM 暗槽防抖实时扣除屏幕自发光。
实机已验证昏暗环境下全黑/全白/三原色置顶画面切换不再虚假拉高系统亮度，同时保留真实环境光
响应、加速度计、陀螺仪、磁力计、四元数方向、重力、线性加速度、距离、活动状态及 Windows
自动旋转（`AutoRotation\SensorPresent=1`）。详细证据见
[validations/sensors-validation.json](validations/sensors-validation.json)。

```bash
python3 tools/test-dada-touch.py --output artifacts/touch-host-tests-sensors
python3 tools/test-dada-sensors.py --output artifacts/sensors-host-tests-new
python3 tools/build-dada-sensors.py --kit '/mnt/d/Windows Kits/10' --output artifacts/sensors-build-new
python3 tools/sign-dada-sensors.py --build artifacts/sensors-build-new --output artifacts/sensors-signed-new
```

原机 `adsp*` 固件和单机 `hexagonrpc.tar.zst` 校准包仅保存在本地被忽略目录或设备
`C:\ProgramData\Dada\Sensors\`，严禁提交到仓库。在现有 R49 Windows 11 中直接执行
`install-sensors.ps1`、`read-sensors.ps1` 即可完成安装与实机核验（需要回退时运行
`rollback-sensors.ps1`），无需改动 ESP 分区。详细记录见
[validations/sensors-validation.json](validations/sensors-validation.json)。

## 双扬声器与内置麦克风（R49 + AudioReach WaveRT，已实机验证）

音频驱动位于 `sources/woa-dada/src/dada-audio`（稳定版 `26.11.28.1`），
参考 `dada_linux`（`Xiaomi-dada-tplg.bin`、`cs35l43.c`、`wcd939x.c`、`lpass-tx-macro.c`）
与同仓库一加 Ace 5 Pro `src/qcom-audio` 实现标准 Windows PortCls WaveRT 立体声扬声器
与麦克风端点（48 kHz / 16-bit LE / 双声道）。由 `dada_touch`（`26.11.26.1`）提供
`DADA_SMMU_AUDIO_IOCTL` 为 `cb@1`（SID `0x1001/0x1041`，槽位 124/125）建立共享内存
映射，由 `dada_sensors`（`26.11.28.1`）提供 `adsp_apps` GLINK 内核态 GPR 收发代理。
为消除软件 WDDM 桌面高负载下 `dwm.exe`（Priority 13–15）抢占引起的欠载卡慢与滋滋破音，
`dada_audio` 音频线程与音频活跃期的 `dada_sensors` GLINK 线程均提升至实时优先级
`LOW_REALTIME_PRIORITY + 6`（Priority 22），并将 ADSP 在途队列扩至 `4 × 20 ms`（80 ms
深度 / 60 ms 余量、`0x2000` SHM 步距），同时在 `PAUSE -> RUN` 切换时强制同步环缓冲游标、
在功放 I2C 上电等待期间持续泵送 ADSP 缓冲；实机 Priority 13–15 满载压测吞吐稳定
`99.9–100.0%`（0 欠载），DWM 同级负载下声学回环 87/87 窗口连续无断帧（`+83.6 dB` SNR）。

- **双扬声器立体声播放**：投票 RPMh 供电轨（`smpg3`/`ldob15` 1.8V、`smpi7`/`ldoi2`
  1.2V、`bobb1` 3.3V）与 GCC `i2chub0_se0`（`0x00980000`，`gpio64/gpio65`），释放
  `gpio107`（底部左声道 `0x40`）与 `gpio108`（顶部右声道 `0x42`）的 `EGPIO_ENABLE`
  锁存后拉高复位，识别双路 Cirrus Logic `CS35L42`（`DEVID=0x00035A42` Rev `A1`）。
  通过内联 `APM_CMD_GRAPH_OPEN` 建立 `stream0 (0x4001) -> Secondary MI2S SD1 (0x4002)`
  （`gpio121/123/124`，1.536 MHz BCLK，不动 `gpio122`），先启动 I2S 位时钟再锁定功放
  PLL，并在 `GLOBAL_ENABLES + PWRMGT_CTL` 上电完成后重申易失路由 `DACPCM1_INPUT`
  （`0x08` ASPRX1 / `0x09` ASPRX2）与 `ASP_ENABLES1`。在无 Halo 扬声器保护固件下，
  硬件模拟增益固定为保守安全值 `10 dB`（代码硬上限 `14 dB`，数字增益 `0 dB` / `-1 dB`）。
- **内置麦克风录音**：对照本机 `sm8750-xiaomi-dada-mainline.dts` 的
  `qcom,tx-port-mapping = <2 2 3 4>` 与 `sm8750.dtsi` 的 `swr2` Port 2 配置，将
  `WCD9395`（`gpio101` 复位，`SDW_SCP_DEVID_0 = 0x23`）底部主麦 `AMIC4`（`MICB4`
  供电）路由至 `ADC2`（`0x3127 = 0x20`，严格保持会振荡的 `ADC1` `0x300E = 0x00` 与
  `TXD0` 关闭），经 `swr2` Master Port 2（`0x1224`，`si=1`，`lane_control=2` / LPI
  `gpio14`）送入 `TX_MACRO` `SWR_MIC1`（`0x02`）双抽取器 `DEC0/DEC1`，并在每次复位后
  对齐并广播 `Bank 0 -> Bank 1` 同步切换，经 `TX_CODEC_DMA_TX_3 (0x4009) -> stream1 (0x4003)`
  输出立体声 PCM。实机安静底噪约 `-53.0 dBFS`，440 Hz/660 Hz 扬声器至麦克风回环拾音
  SNR 达 `+87.4 dB`，用户已确认扬声器正常。详细证据见
  [validations/audio-validation.json](validations/audio-validation.json)。

```bash
python3 tools/test-dada-audio.py --output artifacts/audio-host-tests-new
python3 tools/build-dada-audio.py --kit '/mnt/d/Windows Kits/10' --output artifacts/audio-build-new
environment/venv/bin/python3 tools/sign-dada-audio.py --build artifacts/audio-build-new --output artifacts/audio-signed-new
```

在现有 R49 Windows 11 中使用 `tools/windows11/install-audio.ps1`、`read-audio.ps1`、
`test-audio-io.ps1` 和 `rollback-audio.ps1` 即可完成热安装、诊断快照、录放测试与回退，
无需修改 ESP 或重启手机。每次远程推送仍需先取得用户明确同意。

## 线性马达震动（R49 + PMIH0108 HAP530，已实机验证）

震动驱动位于 `sources/woa-dada/src/dada-haptics`（稳定版 `26.11.27.2`），
参考 `dada_linux/drivers/input/misc/qcom-pmih0108-haptics.c` 与一加 Ace 5 Pro
`src/qcom-keys/haptics.inc`，通过 SPMI v7.2（`0x0c42d000`，SID 7 `0xf000` APID 648 /
`0xf100` APID 649）驱动原机 X 轴线性马达（2050 mV 上限、保留有效出厂校准 LRA 周期或冷启动
回退 5880 us / 170 Hz、闭环正弦刹车 `{0xff, 0x3f, 0x1f}`），并通过 `mshidkmdf` 暴露
Windows 11 标准 HID `SimpleHapticsController`（Page `0x0E`）及内核控制接口
`\Device\QcomHaptics` / `\DosDevices\DadaHaptics`，联动 `dada_touch`、`dada_keys` 与
`dada_audio` 实机 100 次触发 `ErrorCount=0`。详见 [validations/haptics-validation.json](validations/haptics-validation.json)。

## NFC 近场通信（R49 + ST54L 开漏 I2C + UMDF NfcCx，已实机验证）

小米 15 使用与 eSE 合封的 **STMicroelectronics `ST54L`**（实机识别 `hw_rev = 0x03`、出厂校准固件
`fw_version = 0x02041188`，原始 NCI 2.0 协议，从机地址 `0x08`），引脚为 `GPIO_32/33`（SDA/SCL）、
`GPIO_34`（RESET，关闭时保持高电平以免复位合封安全单元）、`GPIO_35`（`CLKREQ`，通过 TLMM `INTR_CFG`
`WAKEUP_ENABLE` `BIT(7)` `0x000007de` 硬件转发至 MPM/PDC pin `68` 供给射频 PLL XO 时钟，实测
`PllErrorCount = 0`）以及 `GPIO_75`（IRQ，高电平代表整帧就绪）。实机确认在 Windows EL1 下直接写
`GCC_QUPV3_WRAP1_S0` RCG（`0x00118018`）或 PDC 寄存器会触发 Gunyah/TZ XPU 保护重启，因此硬件层仅映射
5 个非保留的 Apps 归属 TLMM 页（`0x0f120000/0x4000` 与 `0x0f14b000/0x1000`），且 `D0Entry` 不做任何
寄存器写入。

在不改动现有稳定 **R49** UEFI/ACPI 与 ESP 的前提下，`sources/woa-dada/src/dada-nfc`
（稳定版 `26.11.28.4`）采用双层架构并完成实机读写、双向卡模拟与跨重启持久性验证：
1. **`ROOT\DADANFCHW`（`dada_nfc_hw.sys`，KMDF 1.33）**：在打开会话时配置 `GPIO_32/33` 100 kHz 开漏
   I2C 与 `GPIO_35` `WAKEUP_ENABLE`，实现前导 `0x7e` 同步字节剥离、纯地址 NACK 5 次重试、首个
   `CORE_INIT` 前透明下发 `ST54L_PROP_CONFIG`（`2F 02 02 02 01`）激活标准 RF 模式、自动学习并本地缓答
   ST54L 拒绝的 NCI 1.x/2.0 配置项（如 `0x54`），**ST 私有 MIFARE Classic `0x90/0x90` 与微软 `NfcCx`
   内置 NXP `TAG_CMD` `0x80/0x80` 的全链路管理面+数据面双向转换**（含 `0x40` Crypto1 认证、`0x10` 16B
   扇区读取及两步 PC/SC `FF D6` 块写入合并为 ST54L 原子 18B `0xA0` 写入），以及按需在线挂载的 **NFC
   Forum Type-4A Tag（`ISO-DEP` `AID=D2760000850101` + 自定义 4B/7B `LA_NFCID1` `0x33`）HCE 主机卡模拟应答机**；
2. **`ROOT\DADANFC`（`dada_nfc.dll`，UMDF 2.33 + `NfcCx0102`）**：链接时使用 `/subsystem:windows` 与
   `/merge:.edata=.edat` 确保 ARM64 导出目录 RVA 4 字节对齐，双句柄异步 Overlapped 桥接 `NfcCx.dll`，
   同时开启 Poll（A/B/F/15693）、HCE 主机卡模拟（`NfcCEMode` + `SmartCardEmulator`）与 P2P 点对点通信
   （`NfcIPMode`/`NfcIPTgtMode` + `LLCP`），自动拉起 `SCardSvr` 并枚举 `Microsoft IFD 0` PC/SC 读卡器与
   `ProximityDevice`。实机已验证实体卡 ATR+UID 读取、NDEF 扇区读取、扇区 2 块 8 无损写入与恢复，以及与另一部手机双向互相识别各自模拟卡（`UID=44-D7-3A-F8` + 37B NDEF 载荷完整读出，`ErrorCount=0`，`PllErrorCount=0`）。

```bash
python3 tools/test-dada-nfc.py --output artifacts/dada-nfc-host-tests-new
python3 tools/build-dada-nfc.py --kit '/mnt/d/Windows Kits/10' --output artifacts/dada-nfc-build-new
environment/venv/bin/python3 tools/sign-dada-nfc.py --build artifacts/dada-nfc-build-new --output artifacts/dada-nfc-signed-new
```

在现有 R49 Windows 11 中使用 `tools/windows11/install-nfc.ps1`、`read-nfc.ps1`、`test-nfc.ps1`、
`emulate-nfc.ps1`、`trace-nfc.ps1` 与 `rollback-nfc.ps1` 即可完成热安装、硬件自检、贴卡读写、HCE 卡片模拟、NCI 帧抓包诊断与一键回退。
详细证据见 [validations/nfc-validation.json](validations/nfc-validation.json)。

## 红外遥控发射（R49 + QUPv3_2 SE7 GPI-DMA，已实机验证）

小米 15 顶部红外发射器挂在 **QUPv3 Wrapper 2 SE7（`0x0089C000`，`proto = 1` SPI）**，硬件 `FIFO_IF_DISABLE = 1`（纯 GPI-DMA 模式，无 FIFO），使用 `gpi_dma2@0x00800000`（GPII 基址 `0x00810000 + 0x4000 * n`）与 `TLMM GPIO_29`（`0x0F11D000`，`qup2_se7_l1` MOSI）直驱红外发射管。在保持稳定版 **R49** UEFI/ACPI 与 ESP 不变的前提下：

- **`dada_touch`（`26.11.28.1`）** 新增内核态 `DADA_SMMU_IR_IOCTL`（`0x00222014`），在单一 SMMU MMIO 拥有者下为 `gpi_dma2`（SID `0x0436`）与 `qupv3_2`（SID `0x0423`）幂等编程与 UFS 一致的物理旁路（槽位 `120/121`）。
- **`dada_ir`（`26.11.28.2`，`ROOT\DADAIR`，`\\.\DadaIr`）** 采用事件环轮询（无需 ACPI 中断），投票 GCC Wrapper 2 + S7 时钟（`0x52010 |= 0x0002000F`）并动态读取 `0x1E8B8` 8 级 DFS 频点表（`19.2..120 MHz`），默认以与小米原厂 `consumerir.qcom.so` 一致的 `1.92 MHz`（`ClkIdx=0 / Div=10`）无间隙输出 20–60 kHz 载波调制波形（单帧最高 `150 KB` / `600 ms`，覆盖空调长帧），采用单写流式字节编码避免 `MmNonCached` 读改写开销。为保护红外 LED，驱动在初始化、每帧发射结束、出错、D0Exit 和卸载时均强制将 `GPIO_29` 切回 GPIO 输出低电平（`CTL=0x200`）并在帧尾补零字节。
- 实机验证：`48 KB`（`200 ms`→`207.5 ms`）、`96 KB`（`400 ms`→`415.8 ms`）、`100.8 KB` 420 ms 信标（`426.5 ms`）精确匹配 `1.92 MHz`/`3.20 MHz` 硬件位时钟，PnP 禁用重启循环与 10 轮连续红外信标（累计 `1,152,321 B`，`ErrorCount=0`）全部通过，用户通过另一部手机相机目测确认小米 15 顶部红外发射窗紫白色闪烁正常。详见 [validations/ir-validation.json](validations/ir-validation.json)。

```bash
python3 tools/test-dada-ir.py --output artifacts/dada-ir-host-tests-new
python3 tools/build-dada-ir.py --kit '/mnt/d/Windows Kits/10' --output artifacts/dada-ir-build-new
python3 tools/sign-dada-ir.py --build artifacts/dada-ir-build-new --output artifacts/dada-ir-signed-new
```

在现有 R49 Windows 11 中使用 `tools/windows11/install-ir.ps1`、`read-ir.ps1`、`send-ir.ps1`（支持 `nec` / `samsung` / `sony12` / `sony15` / `sony20` / `pattern` / `beacon`）与 `rollback-ir.ps1` 即可完成热安装、诊断、红外发射与一键回退。

## 独立 Apps SMMU 路由服务与纯触摸解耦（`dada_smmu`，已实机验证）

为避免新增任何 DMA 外设都需要修改并热重装触摸驱动，`sources/woa-dada/src/dada-smmu`（稳定版 `26.11.28.2`，`ROOT\DADASMMU` / `\Device\DadaSmmu` / `\\.\DadaSmmu`）将 Apps SMMU（`0x15000000`，1 MiB）全局流表管理抽离为独立基础驱动：

- **通用免改驱动接口**：内核态驱动可通过 `DADA_SMMU_MAP_STREAMS_IOCTL`（`0x00222604`）动态申请 1..4 组 `(id, mask)` 物理旁路映射并登记审计标签；驱动自动校验 UFS 路线健康、拒绝触碰 UFS（`0x60`）与 Touch（`0xB6`/`0xA3`）保留 SID、为尚未启动的触摸预留空闲槽、拒绝位掩码重叠冲突并在部分失败时自动回滚，**后续新增任何 DMA 外设既无需修改 `dada_touch`，也无需修改或重装 `dada_smmu`**。
- **全面迁移与冻结触摸**：`dada_wlan`（`26.11.28.1`）、`dada_sensors`（`26.11.28.2`）、`dada_audio`（`26.11.28.2`）与 `dada_ir`（`26.11.28.3`）已全部迁移至 `\Device\DadaSmmu`；`dada_touch`（`26.11.28.2`）已删除 `smmu_broker` 与所有第三方 Broker IOCTL，冻结为纯触摸驱动（仅在全局 `PlatformLock` 下管理自身 `0xB6`/`0xA3`）。详细实机证据见 [validations/smmu-validation.json](validations/smmu-validation.json)。

```bash
python3 tools/test-dada-smmu.py --output artifacts/dada-smmu-host-tests-new
python3 tools/build-dada-smmu.py --kit '/mnt/d/Windows Kits/10' --output artifacts/dada-smmu-build-new
python3 tools/sign-dada-smmu.py --build artifacts/dada-smmu-build-new --output artifacts/dada-smmu-signed-new
```

在现有 R49 Windows 11 中使用 `tools/windows11/install-smmu.ps1`、`read-smmu.ps1` 与 `rollback-smmu.ps1` 即可管理并查看所有客户端的实时 SMMU 槽位映射。

## 5G 基带、通话、短信与蓝牙 HFP（`dada_modem` + `dada_wwan`）

- **5G WWAN 数据面**：`sources/woa-dada/src/dada-modem`（`26.12.13.1`）与 `src/dada-wwan`（`26.11.29.6`）在 Windows 中完成 MPSS PAS 冷启动（含 `PlatformPilLock` 跨驱动 TZ 锁、冷启动期间 DDR/NoC BCM boost 并在启动后回落）、GLINK/QRTR 传输、RMTFS/PD-Mapper/TQFTP 服务、MBBCx 1.0 / MBIMEx 2.0 网卡注册以及 DMS Online 前等待 SIM 就绪并绑定 WDS 订阅/3GPP Profile，实测 5G 吞吐 `238.9 Mbps`。
- **VoNR/VoLTE 通话与双向短信**：接入 `IMS-DCM`、`QMI_VOICE`、`QMI_WMS` <-> `MBIM UUID_SMS` 双向短信（含长短信 UDH），通过 `dada_sensors` 静态 `audiopd` FastRPC 监听（12 MiB 远端堆）与 `dada_audio`（`26.12.02.1`）AudioReach 语音图实现本机通话及挂断后媒体播放自动恢复；通过 `dada_bluetooth`（`26.12.02.3`）H4 SCO + 原生 Win11 HFP 端点与 `dada_audio` Host-RX 分路实现蓝牙 HFP 全双工 5G 通话。
- 构建与部署工具：`tools/build-dada-modem.py`、`tools/build-dada-wwan.py`、`tools/sign-dada-modem.py`、`tools/sign-dada-wwan.py`、`tools/collect-dada-modem-android.py` 及 `tools/windows11/install-modem.ps1`、`install-wwan.ps1`、`connect-5g.ps1`、`read-modem.ps1`、`rollback-modem.ps1`。详见 [docs/dada-modem-handoff.md](docs/dada-modem-handoff.md) 与 [docs/dada-modem-fix-log.md](docs/dada-modem-fix-log.md)。

## USB Type-C、PPS 快充、无线充、DisplayPort 与电量管理（`dada_power` + `dada_battery`）

- **`dada_power`（`26.12.14.57`）**：通过 `dada_sensors` 暴露的 `PMIC_RTR_ADSP_APPS` GLINK 代理通道与 ADSP 通信，自动识别不同 HyperOS 版本的 ADSP PD 属性偏移，支持 Type-C 角色、有线 Buck、SC8585 4:1/2:1 PPS 快充、NU1652 无线充电、SM8750 3nm USB-C DisplayPort PHY / AUX / EDID / Link Training / `USBC_PAN` HPD / USB3 扩展坞共存及视频流 IOCTL，并采用可取消的 KMDF `WDFIOTARGET` 修复 D0Exit 电源切换 BugCheck `0x9F` 死锁。
- **`dada_battery`（`26.11.30.1`）**：上报真实有符号 mW/mWh 功率与容量及预计续航，并在 I2C5 总线竞争时退让重试且保留有效缓存。
- 构建与签名工具：`tools/build-dada-power.py`、`tools/sign-dada-power.py`、`tools/build-dada-battery.py`、`tools/sign-dada-battery.py`、`tools/windows11/read-battery.ps1`。

## CPU 4.32 GHz、ACPI PPTT 缓存与 8533 MT/s LPDDR5X 动态调频

- **UEFI 拓扑与 SMBIOS**：`sources/uefi-sm8750-woa` 在 ACPI `PPTT` 中描述每核 L1 与双簇共享 12 MiB L2 缓存，并在 `SmBiosTableLib` 正确上报小米 15（SM8750-AB）的 `8533 MT/s` LPDDR5X 内存规格。
- **驱动与调度调优**：`dada_cpupwr`（`26.12.02.2`）默认启用 PSCI C4 保持解锁 `4320 MHz` 标称主频、实现平滑斜率 PEP 调频 / 5 档温控阶梯 / 待机限频，并新增动态 LPDDR5X（`MC0`）与 LLCC（`SH0`）RPMh BCM 调频；配合 `dada_keys`（`26.11.29.2`）熄屏 30 ms SPMI 轮询退避与 `tools/windows11/tune-cpu-scheduling.ps1` 优化交流/直流调度与待机功耗。
- 构建与验证工具：`tools/build-dada-cpupwr.py`、`tools/sign-dada-cpupwr.py`、`tools/check_firmware.py`、`tools/windows11/read-cpupwr.ps1`、`tools/windows11/tune-cpu-scheduling.ps1`。

## R60 统一显示 + Adreno 830 WDDM 2.9 GPU（`ACPI\DADG0830` + `dada_adreno`）

- UEFI 在 `Dsdt.asl` 中将显示与 Adreno 830 渲染核统一枚举为单一 `Device (GPU0)`（`ACPI\DADG0830`），在未安装或回退驱动时兼容 Windows 内置 `BasicDisplay`。
- `dada_adreno`（`26.11.28.37`）集成 WDDM 2.9 显示与渲染驱动、6 档 LTPO 刷新率控制、硬件 2D `CP_BLIT` 扫描输出与 DXGI Flip 异步 Vulkan WSI，并通过高于 4 GB 页表分配与 `PlatformPilLock` 消除与 MPSS 基带冷启动的资源冲突。
- 构建、签名与部署：`tools/build-dada-accelerators.py`、`tools/build-dada-mesa-multiarch.py`、`tools/build-dada-d3d-umd.py`、`tools/sign-dada-adreno.py` 与 `tools/windows11/install-unified-gpu.ps1`、`restore-unified-gpu.ps1`。

## Hexagon CDSP NPU（`ACPI\DADN8750` + `dada_cdsp` + `dada_npu_mcdm`）

- UEFI 在 `Dsdt.asl` 枚举 `ACPI\DADG0830` 的同时提供 CDSP 传输设备 `Device (DSPC)`（`ACPI\DADN8750`，SMEM / TCSR mutex / Apps IPCC）。
- `dada_cdsp`（`26.12.02.1`）与 `dada_npu_mcdm`（`26.11.29.6`）支持 Windows PASSIVE_LEVEL CDSP PAS 启动（接入跨驱动 `PlatformPilLock`）、SMMU Stage-1 IOMMU 与 MCDM 计算驱动。
- 构建、打包与安装：`tools/build-dada-accelerators.py`（`fastrpc` / `mcdm` / `cdsp-status` / `cdsp-prepare` / `cdsp-tool`）、`tools/prepare-dada-cdsp-package.py`、`tools/sign-dada-npu.py` 与 `tools/windows11/install-npu.ps1`。详见 [docs/CDSP_BOOT_POWER.md](docs/CDSP_BOOT_POWER.md)。

## Android + Windows 11 独立双启动（归属 UEFI 仓库）

- 全部双启动相关文件均统一归口于 UEFI 仓库 `uefi-dada-sm8750-woa`（子模块路径 `sources/uefi-sm8750-woa`）：
  - `BootSelect/`：裸机 AArch64 1200×2670 竖屏早启选择器（局部脏矩形刷新、SPMI v7 物理三键、HyperOS 关机充电与 Mi Recovery 优先保护）。
  - `DualBoot/android/dualboot-native/` 与 `DualBoot/android/dualboot-module/`：零外部 sysroot 静态 ARM64 重打包/切换工具与 Magisk/KernelSU/SukiSU 双语 WebUI 模块。
  - `DualBoot/tools/build_dada_dualboot.py`、`DualBoot/tools/test-dada-dualboot.py` 与 `DualBoot/docs/DUALBOOT.md`：构建、验证脚本及完整说明文档。
