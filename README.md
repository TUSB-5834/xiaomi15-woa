# 小米 15 Windows on ARM

设备：Xiaomi 15，代号 `dada`，处理器 Qualcomm `SM8750-AB`。
目标：保留 Android 双启动，让内部存储中的完整 Windows 11 专业版进入
可操作桌面。2026-11-21 适配工作暂停，本次保存当前源码进度。

## 当前进度

| 项目 | 状态 |
| --- | --- |
| 独立 WoA UEFI | 基于一加 Ace 5 Pro SM8750 方案重建 dada 平台；GOP、三键、ESP 日志及复位实机通过 |
| Windows 启动 | R14/R21/R23 已进入 WinPE cmd；指定内核使用固件中的单条 AMU 兼容修改，完整 Windows 桌面未验证 |
| UFS 存储 | R18 枚举六个 LUN；R20 在受保护 ESP 文件中写入、Flush，重启后 SHA256 一致；完整 NTFS 系统盘尚未部署 |
| USB 输入 | Windows xHCI/Root Hub 已启动，C-to-C 键盘未枚举；同一键盘在 Android 正常，输入验收未通过 |
| 小米 MCA 适配 | 276/280/272 字节消息编解码、严格响应匹配及模拟 SMEM/FIFO 测试通过；尚未接 GLINK 握手或供电写入 |
| Windows 诊断驱动 | KMDF 1.33 ARM64 只读 SMEM 驱动与采集器已构建；PE 架构、依赖及校验和检查通过，尚未在手机上加载 |
| 测试签名与 PE 助手 | SYS/CAT 签名及目录成员校验通过；PE 公用证书助手已构建并验证拒绝桌面主机，实际 PE 路径未测试 |
| ACPI 诊断入口 | 100 字节候选 SSDT 已编译；DSDT 生成脚本要求高于固件的 OEM revision 2，该修订版尚未重新编译或加载 |
| 完整系统部署 | 专业版离线 NTFS 镜像及完整压缩/解压校验已完成；GPT 未改写，内部 Windows 未部署 |

WinPE 版本为 `26100.9457 ARM64`；完整介质标识为 `26300.9457`，专业版
选择 index 3。R12 依赖 KD 临时补丁的结果单独记录，不等同于普通启动。

R30/R31 的 ADSP PAS_INIT 和 R33 首次 SPMI 写入异常仍未确认原因。
当前停止 GPIO 猜写与重复 PAS 探针，优先核实 SMEM/SMP2P 和远端通信。
共享内存元数据存在、Windows D0 generation 都不能证明 ADSP 活跃。

## 源码与来源

- `sources/uefi-sm8750-woa`：dada 固件平台，来源于
  [AnyLaySys/uefi_oneplus_ace5_pro](https://github.com/AnyLaySys/uefi_oneplus_ace5_pro)。
- `sources/woa-oneplus-ace5-pro/src/dada-usb-power`：当前参与构建的 Windows
  只读通信诊断；来源框架为
  [AnyLaySys/woa_oneplus_ace5_pro](https://github.com/AnyLaySys/woa_oneplus_ace5_pro)。
  其余一加板级驱动不进入当前 dada 诊断构建。
- 硬件和协议核对参考 [7Night-kqx/linux](https://github.com/7Night-kqx/linux)
  的固定提交 `77be43d98547ab4c4eebc98a5ad1a72da9cab3b3` 与原始 dada DTB。

原始本地适配提交：UEFI `b188836ffdf2d8558c631e27c58f1c7cbbb22f1c`，
Windows 源码 `088533ca9019dd2c0693cc7247aa93670a4020c7`。
干净的 ARM64 诊断驱动构建来自 Windows 前一提交 `115c0dc`。
PE 助手测试执行时工作区有修改，源码 SHA 与回执一致，不能记为干净提交构建。

GitHub 使用独立发布快照，三个发布分支合计只有本文件一个 Markdown。
发布提交及子模块指针见 [sources.lock.json](sources.lock.json)，其中
`localAdaptationCommit` 保留本地验证提交的对应关系。发布快照尚未重新
构建或做实机验收。本地详细记录和 Git 历史继续保留。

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

## 下一步与最终验收

1. 完成 PE 私有 SYSTEM/BCD 配置、驱动安装、受保护 ESP 自动采集及复位。
2. 验证 SMEM/SMP2P 前置状态，再接一加 PMIC 通道握手和小米只读 MCA 响应。
3. 取得证据后接真实电池/CP、整组 OTG 配置与恢复，独立验收键盘输入。
4. 输入通过后执行经确认的 Android/Windows 双启动分区与部署方案。

最终验收包括内部完整 Windows 桌面、持续更新的画面、至少一种可操作
输入、系统盘读写，以及三次冷启动和三次系统重启，每次稳定十分钟。
每轮实验记录源码提交、镜像 SHA256、Windows build、启动方式、完整日志
和首个异常；未取得实机结果的项目保持待验证。
