# 小米 15 (`dada` / `SM8750-AB`) Windows on ARM 团队开发与部署完整指南

本文档面向项目开发组成员，系统梳理小米 15（代号 `dada`，SoC `Qualcomm SM8750-AB`）Windows 11 ARM64 项目的**开发环境与工具版本、仓库架构、UEFI/驱动/系统镜像构建流程、Windows 11 版本规范、不同组员分区号与分区大小差异的适配方案，以及驱动传输、实机测试与分级安全回滚规范**。

---

## 目录

1. [仓库分层架构与分支规范](#1-仓库分层架构与分支规范)
2. [开发主机环境、工具链与精确版本清单](#2-开发主机环境工具链与精确版本清单)
3. [整体构建与部署流水线总览](#3-整体构建与部署流水线总览)
4. [UEFI 固件构建、静态校验与安全启动](#4-uefi-固件构建静态校验与安全启动)
5. [Windows ARM64 原生驱动构建、主机测试与签名](#5-windows-arm64-原生驱动构建主机测试与签名)
6. [Windows 11 系统版本选型与镜像制作流程](#6-windows-11-系统版本选型与镜像制作流程)
7. [多设备适配：分区号非 `sda35`/`sda36`、分区大小或 UFS 容量不同怎么解决](#7-多设备适配分区号非-sda35sda36分区大小或-ufs-容量不同怎么解决)
8. [驱动传输、在线安装与实机测试规范](#8-驱动传输在线安装与实机测试规范)
9. [四级回滚与故障自救手册](#9-四级回滚与故障自救手册)

---

## 1. 仓库分层架构与分支规范

### 1.1 三仓库结构与统一开发分支

项目由 **1 个主仓库 + 2 个源码子模块** 组成，当前统一在 **`night/dada-fix`** 分支上协同开发（子模块指针与源码锁定见根目录 [`sources.lock.json`](../sources.lock.json)）：

| 路径 | 角色 | 当前分支 | 说明 |
| --- | --- | --- | --- |
| `.`（主仓库 `xiaomi15-woa`） | 构建/签名/校验/系统打包/Windows 运维脚本与验证回执 | `night/dada-fix` | 存放 `tools/`、`tools/windows11/`、`docs/` 及各模块 `*-validation.json` |
| `sources/uefi-sm8750-woa` | 小米 15 独立 EDK2/Project Mu UEFI 固件 | `night/dada-fix` | 平台代码位于 `Platforms/Xiaomi/dadaPkg`（当前稳定启动镜像为 **R49**） |
| `sources/woa-dada` | Windows ARM64 原生内核驱动、UMDF 扩展驱动与用户态服务源码 | `night/dada-fix` | 包含 `dada-touch`、`qcom-wlan`、`dada-bluetooth`、`dada-battery`、`dada-keys`、`dada-cpupwr`、`dada-display`、`dada-sensors`、`dada-audio`、`dada-haptics`、`dada-nfc` 等模块 |

新成员首次克隆并对齐开发分支命令：

```bash
git clone --recurse-submodules https://github.com/TUSB-5834/xiaomi15-woa.git
cd xiaomi15-woa
git switch night/dada-fix
git submodule update --init --recursive
git -C sources/woa-dada switch night/dada-fix
git -C sources/uefi-sm8750-woa switch night/dada-fix
```

### 1.2 Git 跟踪层 vs 本地忽略层（红线规范）

仓库严格分离**可公开/共享源码脚本**与**单机私有文件**（见 [`.gitignore`](../.gitignore)）：

- **`environment/`（本地忽略）**：Python 虚拟环境、便携 SDK/WDK 头文件、`osslsigncode`、本地自签测试证书与私钥（`environment/diag-signing/`）、`wimlib`/`ntfs-3g` 工具、EDK2 按提交隔离的构建缓存（`environment/uefi-build/<commit>`）。
- **`artifacts/`（本地忽略）**：每次 UEFI 构建产物（`dada-woa-rN/`）、驱动编译产物、签名包、主机 ASan/UBSan 测试报告、离线 Windows 镜像包。**每次构建/测试均使用全新的输出目录，覆盖式构建会被脚本主动拦截。**
- **`backups/` 与 `media/`（本地忽略）**：从开发者自己手机提取的 `live.dtb`、原厂固件、分区表备份、官方 Windows ISO/WinPE 介质。
- **`logs/` 与 `reference/`（本地忽略）**：编译日志、实机采集日志，以及本地参考仓库（如 `dada_linux` 主线内核参考树）。

> **安全红线**：**严禁将测试签名私钥（`.key`/`.pfx`）、单机提取的专有固件（`adsp*`、`WCN7861` 固件、`hexagonrpc` 传感器校准包）、本机 `live.dtb` 或微软官方二进制（`ntoskrnl.exe`、`boot.wim`、`install.wim`）提交进 Git 仓库！**
> 推送远程时必须遵循**先推两个子模块、再推主仓库**的顺序，确保主仓库记录的子模块 Commit SHA 在远端可达。

---

## 2. 开发主机环境、工具链与精确版本清单

本项目实现**全流程纯 Linux 主机交叉构建**——无论是 UEFI 固件、全部 Windows ARM64 内核驱动（`.sys`）、UMDF 扩展驱动（`.dll`）与用户态服务（`.exe`）、离线 `.cat` 安全目录与 Authenticode 签名，还是 4Kn NTFS Windows 11 系统镜像制作，均在 Linux 下完成，**无需安装沉重的 Visual Studio**。

### 2.1 宿主操作系统要求

- **操作系统**：**Ubuntu 24.04 LTS x86_64**（物理机或 Windows 11 **WSL2** 均可；当前主力验证环境为 `Ubuntu 24.04.5 LTS` / `WSL2 Linux 6.6.87.2-microsoft-standard-WSL2 x86_64`）。
- **路径硬性要求**：仓库必须克隆在**原生 Linux `ext4` 文件系统且路径不含任何空格**的位置（例如 `~/AI/Codex/WOA/xiaomi15-woa`）。
  - 原因 1：EDK2 构建系统不支持带空格的路径（`tools/build-dada.sh` 会直接报错退出）；
  - 原因 2：WSL2 下挂载的 `/mnt/c`、`/mnt/d` 9P 文件系统 I/O 较慢且大小写语义与 Linux 不同，仅适合存放大体积只读输入（如官方 ISO 或已安装的 `Windows Kits/10` 目录）。
- **磁盘可用空间**：
  - 仅编译 UEFI 与 Windows 驱动：建议预留 **`>= 25 GiB`**；
  - 需要离线生成完整 `Windows11-NTFS.img` 及压缩包：工作区所在磁盘空闲空间须 **`>= 目标 Windows 分区大小 + 20 GiB`**（脚本会自动检查磁盘余量）。

### 2.2 工具链与精确版本对照表

| 类别 | 工具 / 组件 | 验证精确版本 | 获取方式 / 存放位置 | 用途说明 |
| --- | --- | --- | --- | --- |
| **LLVM/Clang 编译器** | `clang-18`, `clang++-18`, `lld-link-18`, `llvm-dlltool-18`, `llvm-ar-18`, `llvm-nm-18`, `llvm-objcopy-18`, `llvm-readobj-18` | **`18.1.3 (1ubuntu1)`** | Ubuntu 24.04 APT (`clang-18 lld-18 llvm-18`) | 1) 交叉编译 Windows ARM64 `.sys`/`.exe`；2) 编译 UEFI `CLANGPDB`；3) 运行 Linux 主机 ASan/UBSan 测试 |
| **GNU AArch64 工具链** | `aarch64-linux-gnu-gcc`, `binutils` | **`13.3.0`** | Ubuntu APT (`gcc-aarch64-linux-gnu`) | UEFI 构建 `CLANGPDB_AARCH64_PREFIX=aarch64-linux-gnu-` 汇编与预处理 |
| **Python 运行时** | `python3` + `venv` | **`3.12.3`** | Ubuntu APT + `environment/venv` | 运行全部构建、签名、镜像制作与静态校验脚本 |
| **EDK2 Python 包** | `edk2-pytool-extensions` / `edk2-pytool-library` / `Pillow` | **`0.31.2`** / **`0.23.17`** / **`13.0.0`** | `environment/venv` (`pip install`) | Project Mu UEFI 平台构建与固件打包 |
| **EDK2 Mu BaseTools** | `Mu-Basetools_extdep` + `mu_nasm_extdep` | **`v2026080000.0.0-rc0`** | `DeviceBuild.py --update` 自动拉取（锁定于 [`tools/dependencies.lock.json`](../tools/dependencies.lock.json)） | EDK2 固件卷（FV）与 ACPI ASL/AML 编译工具 |
| **PE / 密码学 Python 包** | `pefile` / `cryptography` / `asn1crypto` / `uefi_firmware` | **`2024.8.26`** / **`41.0.7`** / **`1.5.1`** / **`1.16`** | `environment/venv` + `tools/fetch-diag-packaging-deps.py` | 解析校验 ARM64 PE 头、导入导出表、构造 Windows `.cat` 目录及解包 UEFI FV |
| **注册表离线编辑库** | `python3-hivex` (`libhivex`) | Ubuntu 24.04 系统版 (`1.3.23`) | Ubuntu APT (`python3-hivex`) 或 `environment/tools` | 在 Linux 下离线读写校验 BCD 存储与 Windows `SYSTEM`/`SOFTWARE` 注册表配置单元 |
| **Windows SDK（便携头）** | `microsoft.windows.sdk.cpp` (+ `.arm64`) | **`10.0.26100.9457`** | `python3 tools/fetch-windows-driver-kit.py sdk sdk-arm64` | 提供共享头文件与用户态 ARM64 库，免安装 Visual Studio |
| **Windows WDK & KMDF/UMDF** | Windows 11 24H2 WDK ARM64 + **KMDF `1.33`** + **UMDF `2.33`** (`NfcCx0102`) | **`10.0.26100.0`** (NuGet `10.0.26100.6584`) | `--kit '/path/to/Windows Kits/10'` + `fetch-windows-driver-kit.py wdk` | 提供 `km`/`um/nfc/1.0` 头文件、`ntoskrnl.lib`/`hal.lib`/`portcls.lib`/`ksguid.lib`、KMDF `1.33` 及 UMDF `2.33` + `nfccxstub.lib` 库 |
| **导出符号基准内核** | ARM64 `ntoskrnl.exe` | **`10.0.26100.9457`**（或目标机当前内核） | 从官方 26300.9457 介质或 WinPE 提取到本地 | **仅提取导出函数符号名**生成原生 ARM64 导入库 `ntoskrnl-native.lib` |
| **Authenticode 签名** | `osslsigncode` | **`2.8`**（OpenSSL `3.0.13`） | Ubuntu APT (`osslsigncode`) 或解压至 `environment/native-signing/usr/bin/osslsigncode` | 在 Linux 下对 `.sys`、`.exe`、`.cat` 执行 SHA256 代码签名与验签 |
| **WIM 与 NTFS 镜像工具** | `wimlib-imagex` / `ntfs-3g` (`mkntfs`, `ntfscat`, `ntfsls`) / `pigz` | **`1.14.4`**（Linux）/ **`1.14.5`**（Win 原生） | Ubuntu APT (`wimlib-tools ntfs-3g pigz`) 或 `environment/tools` | 离线导出修改 `install.wim`/`boot.wim`、格式化并校验 4Kn NTFS 分区镜像 |
| **可选 Zig 工具链** | `zig` | **`0.17.1`** | `python3 tools/fetch-zig.py` | 仅早期 `dada-usb-power` 只读诊断工具构建使用 |
| **手机端辅助工具** | `adb`, `fastboot`（主机）；`devgen.exe`, `infverif.exe`（手机 `C:\Dada\Tools\`） | Android Platform Tools；WDK `10.0.26100` ARM64 | 主机安装 `adb`/`fastboot`；从 WDK `Tools/10.0.26100.0/arm64` 拷入手机 | `fastboot boot` 临时启动 UEFI；Windows 下创建 `ROOT\*` 设备节点与校验 INF |

### 2.3 新成员初始化本地构建环境步骤

1. **安装 Ubuntu 24.04 系统基础包**：
   ```bash
   sudo apt update
   sudo apt install -y git curl build-essential uuid-dev nasm iasl \
     clang-18 lld-18 llvm-18 gcc-aarch64-linux-gnu \
     python3 python3-venv python3-pip python3-hivex \
     osslsigncode wimlib-tools ntfs-3g pigz android-sdk-platform-tools
   ```
   > 注：驱动签名脚本默认优先查找 `environment/native-signing/usr/bin/osslsigncode`，若你通过 APT 安装在 `/usr/bin/osslsigncode`，创建软链接即可：
   > ```bash
   > mkdir -p environment/native-signing/usr/bin
   > ln -sf /usr/bin/osslsigncode environment/native-signing/usr/bin/osslsigncode
   > ```

2. **创建 Python 虚拟环境并安装锁定依赖**：
   ```bash
   python3 -m venv environment/venv
   environment/venv/bin/pip install --upgrade pip
   environment/venv/bin/pip install \
     edk2-pytool-extensions==0.31.2 \
     edk2-pytool-library==0.23.17 \
     Pillow==13.0.0 \
     pefile==2024.8.26 \
     cryptography==41.0.7 \
     certifi==2023.11.17 \
     asn1crypto==1.5.1 \
     uefi_firmware==1.16
   ```

3. **拉取便携 Windows SDK 头文件与打包依赖**：
   ```bash
   environment/venv/bin/python3 tools/fetch-windows-driver-kit.py sdk wdk sdk-arm64
   environment/venv/bin/python3 tools/fetch-diag-packaging-deps.py
   ```
   同时准备一份包含 `Include/10.0.26100.0/km`、`Lib/10.0.26100.0/km/arm64` 及 `Lib/wdf/kmdf/arm64/1.33` 的 **`Windows Kits/10`** 目录（若使用 WSL2，可直接指向宿主机已安装 WDK 的 `/mnt/c/Program Files (x86)/Windows Kits/10` 或 `/mnt/d/Windows Kits/10`），并将提取出的 `26100.9457` ARM64 `ntoskrnl.exe` 放在 `artifacts/dada-touch-pe-r35/before/ntoskrnl.exe`。

4. **生成开发者本地测试签名证书（仅首次执行，切勿入库）**：
   每个开发者可在本地 `environment/diag-signing/` 生成一对自签名代码签名证书（包含私钥与公钥 `dada-test.cer`）；只要目标手机 Windows 开启了 `testsigning on` 并将你自己的 `dada-test.cer` 导入 `LocalMachine\Root` 与 `LocalMachine\TrustedPublisher`，所有签名脚本与安装脚本均可无缝工作：
   ```bash
   mkdir -p environment/diag-signing
   openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
     -keyout environment/diag-signing/dada-test.key \
     -out environment/diag-signing/dada-test.pem \
     -subj "/CN=Dada WoA Local Test Signing" \
     -addext "keyUsage=critical,digitalSignature" \
     -addext "extendedKeyUsage=codeSigning"
   openssl x509 -in environment/diag-signing/dada-test.pem -outform DER \
     -out environment/diag-signing/dada-test.cer
   chmod 600 environment/diag-signing/dada-test.key
   ```
   > 核对一下各 `tools/sign-dada-*.py` 中读取的证书文件名（如 `dada-test-signing.key` / `dada-test-signing.pem` / `dada-test.cer`），按脚本预期命名软链即可。

5. **从你自己的小米 15（Android Root 环境）提取单机硬件文件**：
   - **本机实时设备树 `live.dtb`**（构建 UEFI 必需，用于自动核对 12GB/16GB 内存布局）：
     ```bash
     mkdir -p backups/my-device
     adb shell "su -c 'cat /sys/firmware/fdt'" > backups/my-device/live.dtb
     ```
   - **WLAN / 蓝牙原机固件**（`WCN7861`）：参见 [`tools/collect-dada-bluetooth-android.py`](../tools/collect-dada-bluetooth-android.py) 与 WLAN PE 准备脚本，从本机 `/vendor/firmware_mnt/image/` 提取。
   - **传感器与音频 ADSP 固件 + 单机光感校准文件**：进入 Windows 后放置于 `C:\ProgramData\Dada\Sensors\adsp\`（本机 `/vendor/firmware_mnt/image/adsp*`）及服务运行目录下的 `lightSensorCali.json` / `sm8750_tcs3720_fb.json`（从本机 `/mnt/vendor/persist/sensors/` 提取）。

---

## 3. 整体构建与部署流水线总览

```mermaid
flowchart TD
    subgraph Host["Linux x86_64 开发主机 (Ubuntu 24.04 / WSL2)"]
        A["修改源码<br/>UEFI: sources/uefi-sm8750-woa<br/>驱动: sources/woa-dada"] --> B["运行主机单元测试<br/>Clang 18 ASan + UBSan<br/>tools/test-dada-*.py"]
        B --> C["子模块 git commit<br/>保证 sourceDirty == False"]
        C --> D1["UEFI 构建<br/>./tools/build-dada.sh rN<br/>+ verify-dada-*-boot.py"]
        C --> D2["驱动交叉编译 + 签名<br/>build-dada-*.py (Clang 18 + lld-link-18)<br/>sign-dada-*.py (osslsigncode + .cat)"]
        D2 --> E["(仅首次装机) 离线系统打包<br/>prepare-dada-windows11.py<br/>支持 --layout 自定义分区"]
    end

    subgraph Phone["小米 15 (dada) 目标手机"]
        D1 -->|"fastboot boot boot.img<br/>(一次性内存启动，不刷闪存)"| F["UEFI 启动菜单<br/>Xiaomi 15 Windows 11 Pro ARM64<br/>或 Dada Touch R35 test PE"]
        E -->|"方案A: WinPE 现场释放 WIM<br/>方案B: install-on-android.sh"| F
        D2 -->|"OpenSSH scp 传输至<br/>C:\\Dada\\incoming\\<module>"| G["Windows 11 在线热安装与验收<br/>install-*.ps1 -> read-*.ps1 -> test-*.ps1"]
        G -->|"异常时一键回退"| H["四级安全回滚<br/>rollback-*.ps1 / WinPE 离线禁用 / 强制重启"]
    end
```

---

## 4. UEFI 固件构建、静态校验与安全启动

当前 `main` 主线已合入 **`R62` 高通 Adreno 830 统一 GPU/显示 + CDSP 固件契约**（DSDT Revision 13，单节点 `GPU0` 暴露 `ACPI\QCOM0F36` 满足高通官方 UMD/libgsluser `VendorID="QCOM"` 要求，并保留 `_CID "DADG0830"` 兼容回退，同时附带 `ACPI\DADN8750` `DSPC`；历史基线 `R49` 对应独立显示节点 `ACPI\DADG8750`、`signature-auto` 76 字节指令唯一匹配自动内核 AMU 补丁、CPU 原厂最高频率 SMBIOS 修正等，且不需要在 UEFI 阶段调 ADSP PAS）。

### 4.1 构建前约束

[`tools/build-dada.sh`](../tools/build-dada.sh) 执行严格的**可复现构建守卫**：
1. **`sources/uefi-sm8750-woa` 工作区必须干净**：未提交的修改会被拒绝（确保产物回执 `build.json` 中 `firmwareSourceDirty: false` 且与确定 Commit 一一对应）。
2. **必须使用全新的候选标签 `rN`**（如 `r50`、`r51`）：若 `artifacts/dada-woa-r50` 已存在，脚本拒绝覆盖。
3. **自动核对本机内存布局**：构建开始前自动调用 [`tools/check_dada_memory.py`](../tools/check_dada_memory.py)，比对传入的 `live.dtb` 中的 DRAM 物理区间与 `Platforms/Xiaomi/dadaPkg/Library/MemoryMapLib/MemoryMapLib.c` 是否匹配（防止 12GB 与 16GB 内存机型混用错误的内存映射表）。

### 4.2 构建与静态验证命令

```bash
# 1. 在 UEFI 子仓库提交你的修改
git -C sources/uefi-sm8750-woa status
git -C sources/uefi-sm8750-woa commit -am "dadaPkg: <描述你的改动>"

# 2. 执行干净隔离构建（可复用上一版本 BaseTools 缓存加速）
DADA_DTB_PATH="$PWD/backups/my-device/live.dtb" \
./tools/build-dada.sh r50

# 3. 上机前静态校验生成的 boot.img（解包 FV 检查 ACPI DSDT、AMU 签名匹配器与内存资源）
# R62/R60 统一 GPU/显示 + CDSP 固件（DSDT Rev 13 ACPI\QCOM0F36 或 Rev 12 ACPI\DADG0830）请传 --unified-gpu；
# 若校验旧版 R49 独立显示固件（DSDT Rev 8，ACPI\DADG8750）则改传 --display-adapter。
environment/venv/bin/python3 tools/verify-dada-bluetooth-boot.py \
  --candidate artifacts/dada-woa-r62 \
  --dtb "$PWD/backups/my-device/live.dtb" \
  --unified-gpu \
  --amu-version signature-auto \
  --output artifacts/verify-r62-bt.json

environment/venv/bin/python3 tools/verify-dada-cpupwr-boot.py \
  --candidate artifacts/dada-woa-r62 \
  --output artifacts/verify-r62-cpu.json
```

构建成功后产物位于 `artifacts/dada-woa-r50/`：
- `boot.img`：带 `BootShim` + gzip 压缩 `DADA_UEFI.fd` + 本机 `dada.dtb` 的 Android Boot Image；
- `DADA_UEFI.fd`：未封装的原始 UEFI 固件卷镜像；
- `build.json`：记录源码 Commit、DTB SHA256、工具版本与全部产物哈希的构建回执。

### 4.3 安全启动铁律：永远优先 `fastboot boot`

手机进入 Fastboot 模式（关机态按住**音量下 + 电源键**，或 Android 下 `adb reboot bootloader`），执行**一次性内存启动**：

```bash
fastboot boot artifacts/dada-woa-r50/boot.img
```

> **为什么坚持用 `fastboot boot` 而不是 `fastboot flash boot`？**
> `fastboot boot` 仅把 `boot.img` 下载到手机内存运行，完全不改写闪存上的 Android `boot_a`/`boot_b` 分区。即使新编译的 UEFI 出现早期死锁或黑屏，只需**长按电源键 12 秒强制重启**即可无损回到原厂 Android！

---

## 5. Windows ARM64 原生驱动构建、主机测试与签名

### 5.1 纯 Linux 编译 Windows ARM64 驱动的关键技术点

所有 `tools/build-dada-*.py` 遵循统一的交叉编译架构，组员新增或修改驱动时请注意以下 4 条底层规则：

1. **VFS 大小写无关头文件映射（`sdk-overlay.json`）**：Windows 代码常混写 `<ntddk.h>` / `<Ntddk.h>`，而 Linux ext4 区分大小写。构建脚本自动扫描 SDK/WDK 目录生成 Clang `-ivfsoverlay sdk-overlay.json`，无需改动源码大小写。
2. **按导出符号名生成原生导入库（`ntoskrnl-native.lib`）**：[`tools/native_kernel_imports.py`](../tools/native_kernel_imports.py) 读取基准 ARM64 `ntoskrnl.exe` 的导出表名称生成 `.def` 并调用 `llvm-dlltool-18 -m arm64` 生成纯符号名导入库（避免部分 WDK `.lib` 含 ARM64EC 混合桩符号导致 `lld-link-18` 报错），同时剥离多余 `.impcall` 节。
3. **必须保留 `/tsaware:no` 链接参数**：实机验证确认 Windows 11 ARM64 内核加载器会**直接拒绝加载带有 `IMAGE_DLLCHARACTERISTICS_TERMINAL_SERVER_AWARE` (`0x8000`) 标志的 `/subsystem:native` `.sys` 驱动**！所有内核驱动必须传 `/tsaware:no`。
4. **先做 Linux 主机 ASan + UBSan 单元测试，再提交子模块构建**：协议编解码、状态机、寄存器序列、SMMU 页表/槽位保护与边界条件均抽离为纯 C 核心模块，在主机上用 `clang-18 -fsanitize=address,undefined` 先跑通 `tools/test-dada-*.py`；随后在 `sources/woa-dada` 提交（保证 `sourceDirty: false`）再执行正式 ARM64 编译与签名。

### 5.2 全量 11 大驱动模块与依赖速查表

> **两大核心底座依赖（安装顺序切勿颠倒！）**：
> 1. **`dada_touch` 是全局 SMMU Broker**：独占映射 `0x15000000` Apps SMMU 全局寄存器，除了驱动触摸屏外，还通过内核态 IOCTL 向 **`dada_wlan`**（PCIe SMMU）、**`dada_sensors`**（`cb@3` FastRPC SMMU）和 **`dada_audio`**（`cb@1` AudioReach SMMU）提供受保护的 SMR/S2CR 编程接口。**任何时候必须最先安装并启动 `dada_touch`！**
> 2. **`dada_sensors` 是 ADSP 生命周期与音频 GLINK 宿主**：在 Windows `PASSIVE_LEVEL` 从 `C:\ProgramData\Dada\Sensors\adsp` 拉起本机 ADSP PAS，并向 **`dada_audio`** 提供 `adsp_apps` GLINK 内核态 GPR 收发代理。**安装和使用 `dada_audio` 前，必须先安装并正常运行 `dada_sensors`！**

| 安装顺序 | 模块名 | 源码目录 (`sources/woa-dada/`) | 硬件 ID / 枚举方式 | 主机测试脚本 (`tools/`) | ARM64 构建与签名脚本 (`tools/`) | Windows 端安装 / 验收 / 回滚脚本 (`tools/windows11/`) |
| --- | --- | --- | --- | --- | --- | --- |
| **1 (底座)** | **触摸 + SMMU Broker** (`dada_touch`) | `src/dada-touch` | `ACPI\DAD3910` (UEFI DSDT) | `test-dada-touch.py` | `build-dada-touch.py`<br/>`sign-dada-touch.py` | 随镜像预装或 `pnputil /add-driver ... /install` |
| **2** | **Wi-Fi 7 网卡** (`dada_wlan`) | `src/qcom-wlan` | `ACPI\DADW7861` (需 `dada_touch` + 7 个本机固件) | — | `build-dada-wlan.py`<br/>`sign-dada-wlan.py`<br/>`build-dada-wlan-helpers.py` | 随镜像预装 + `finish-wlan.cmd` |
| **3** | **蓝牙** (`dada_bluetooth`) | `src/dada-bluetooth` | `ACPI\DADB7861` (UART H4 + 本机 nvm/ramps 固件) | `test-dada-ce-registers.py` | `build-dada-bluetooth.py`<br/>`sign-dada-bluetooth.py` | `enable-bluetooth.ps1`<br/>`read-bluetooth.ps1` / `read-bluetooth-radio.ps1` |
| **4** | **电池电量** (`dada_battery`) | `src/dada-battery` | `ROOT\DADABATTERY` (`devgen` + 内存资源注入) | — | `build-dada-battery.py`<br/>`sign-dada-battery.py` | `prepare-battery-root.ps1`<br/>`read-battery.ps1` |
| **5** | **物理按键** (`dada_keys`) | `src/dada-keys` | `ROOT\DADAKEYS` (`devgen` + SPMI/PON 资源注入) | — | `build-dada-keys.py`<br/>`sign-dada-keys.py` | `prepare-keys-root.ps1` -> `install-keys-probe.ps1`<br/>`configure-power-key.ps1` / `read-keys.ps1` / `capture-keys.ps1` |
| **6** | **CPU 调频 PEP** (`dada_cpupwr`) | `src/dada-cpupwr` | 内核服务 / 8 核 PEP (`SCMI 4.0` + `TSENS` 温控) | — | `build-dada-cpupwr.py`<br/>`sign-dada-cpupwr.py` | `install-cpupwr-probe.ps1` -> `install-cpupwr-runtime.ps1`<br/>`read-cpupwr.ps1` / `test-cpupwr-load.ps1`<br/>回退：`disable-cpupwr.ps1` |
| **7 (主线 GPU)** | **高通 Adreno 830 统一 GPU/显示** (`qcdxkm8750` `32.0.8750.226`) | `src/qcom-gpu` + `src/dada-accelerators/qcdxkm8750.inf` | `ACPI\QCOM0F36`（兼容 `ACPI\DADG0830`，WDDM 2.9/3.2 + DPU12 直扫/DP + LTPO 1-120Hz + Iris VPU35 + 原装高通 UMD） | `check_qcdxkm8750.py` | `build-dada-accelerators.py qcdxkm8750`<br/>`package-qcdxkm8750-m3.py` | `switch_to_qcdxkm8750.ps1` -> `QcdxTraceDump.exe` / `read-unified-gpu.ps1 -Accept`<br/>回退：`rollback_to_dada_adreno.ps1`（详见 [`docs/dada-qcom-gpu-fix-log.md`](./dada-qcom-gpu-fix-log.md)） |
| **7 (备用 Mesa)** | **统一 GPU + 显示** (`dada_adreno`) | `src/qcom-gpu` + `src/dada-accelerators/dada_adreno.inf` | `ACPI\DADG0830` (Mesa/Turnip 开源用户态统一驱动) | — | `build-dada-accelerators.py --unified gpu`<br/>`sign-dada-adreno.py` | `install-unified-gpu.ps1` -> **`read-unified-gpu.ps1 -Accept`** -> `read-display-modes.ps1`<br/>回退：`restore-unified-gpu.ps1 -Force` |
| **7 (R49 兼容)** | **独立显示/亮度/高刷** (`dada_display`) | `src/dada-display/dod` | `ACPI\DADG8750` (WDDM DOD 帧缓冲 + 60/90/120Hz + LTPO + 亮度) | `test-dada-display-target-mode.py` | `build-dada-display-probe.py --display-only`<br/>`sign-dada-display-probe.py --display-only` | `install-display.ps1` -> **`read-display.ps1 -Accept`** -> `enable-display-controls.ps1`<br/>`read-display-console.ps1`<br/>回退：`rollback-display.ps1 -Force` / `restore-display-adapter.ps1 -Force` |
| **8 (底座)** | **传感器 + ADSP 宿主** (`dada_sensors`) | `src/dada-sensors` | `ROOT\DADASENSORS` + `dada_sensors_service.exe` (需 `dada_touch` + 本机 `adsp*` 固件与校准 JSON) | `test-dada-sensors.py` | `build-dada-sensors.py`<br/>`sign-dada-sensors.py` | `install-sensors.ps1`<br/>`read-sensors.ps1`<br/>回退：`rollback-sensors.ps1` |
| **9** | **双扬声器 + 麦克风** (`dada_audio`) | `src/dada-audio` | `ROOT\DADAAUDIO` (PortCls WaveRT，需 `dada_touch` + `dada_sensors`) | `test-dada-audio.py` | `build-dada-audio.py`<br/>`sign-dada-audio.py` | `install-audio.ps1`<br/>`read-audio.ps1` / `test-audio-io.ps1`<br/>回退：`rollback-audio.ps1` |
| **10** | **线性马达震动** (`dada_haptics` `26.12.26.6`) | `src/dada-haptics` | `ROOT\DADAHAPTICS` (`mshidkmdf` HID `SimpleHapticsController` + PMIH0108 HAP530 8 kHz 线性 FIFO + F0 校准) | `test-dada-haptics.py` | `build-dada-haptics.py`<br/>`sign-dada-haptics.py` | `install-haptics.ps1`<br/>`read-haptics.ps1` / `test-haptics.ps1` / `set-haptics.ps1`<br/>回退：`rollback-haptics.ps1` |
| **11** | **NFC 近场通信** (`dada_nfc_hw` + `dada_nfc`) | `src/dada-nfc` | 双层：`ROOT\DADANFCHW` (KMDF 1.33 ST54L TLMM 开漏 I2C + GPIO_35 CLKREQ 唤醒 + Type-4A HCE) + `ROOT\DADANFC` (UMDF 2.33 `NfcCx0102` Proximity / P2P / HCE / PC-SC 读卡器) | `test-dada-nfc.py` | `build-dada-nfc.py`<br/>`sign-dada-nfc.py` | `install-nfc.ps1`<br/>`read-nfc.ps1` / `test-nfc.ps1` / `emulate-nfc.ps1` / `trace-nfc.ps1`<br/>回退：`rollback-nfc.ps1` |
| **12** | **超声波指纹** (`dada_fp` `26.12.15.13`) | `src/dada-fp` | `ROOT\DADAFP` (QFS4008 WBDI + Windows Hello 适配器 + FOD 覆盖层，依赖 `dada_modem` QTEE 监听) | `test-dada-fp.py` | `build-dada-fp.py`<br/>`sign-dada-fp.py` | `install-fp.ps1`<br/>`read-fp.ps1` / `test-fp.ps1`<br/>回退：`rollback-fp.ps1` |
| **13** | **相机与硬件 ISP** (`dada_isp` `26.12.25.75` + AVStream) | `src/dada-isp` | `ROOT\DADAISP` (Titan 980 双 ICP + 四摄 4K60 硬件管线 + 3A/OIS/闪光灯 + AVStream，依赖 `dada_smmu` `26.12.19.4`) | `test-dada-isp.py`<br/>`test-dada-isp-collector.py` | `build-dada-isp.py`<br/>`sign-dada-isp.py` | `install-isp.ps1`<br/>`read-isp.ps1`<br/>回退：`rollback-isp.ps1` |

### 5.3 单个驱动的标准开发构建命令示例（以音频驱动 `dada_audio` 为例）

```bash
# 1. 运行 Linux 主机 ASan/UBSan 回归测试（无需连接手机）
python3 tools/test-dada-audio.py --output artifacts/audio-host-tests-dev1

# 2. 在驱动子仓库提交干净 Commit（构建脚本检查工作区干净状态）
git -C sources/woa-dada status
git -C sources/woa-dada commit -am "dada-audio: <改动说明>"

# 3. 交叉编译 Windows ARM64 原生驱动包
python3 tools/build-dada-audio.py \
  --kit '/mnt/d/Windows Kits/10' \
  --output artifacts/audio-build-dev1

# 4. 生成排序摘要 .cat 目录并执行 SHA256 测试签名与验签
environment/venv/bin/python3 tools/sign-dada-audio.py \
  --build artifacts/audio-build-dev1 \
  --output artifacts/audio-signed-dev1
```

> 注：构建显示驱动 `dada_display` 时需额外通过 `--kernel /path/to/ntoskrnl.exe` 传入目标机 `ntoskrnl.exe` 以按导出 API 名称生成导入库：
> ```bash
> python3 tools/build-dada-display-probe.py --display-only \
>   --kit '/mnt/d/Windows Kits/10' \
>   --kernel artifacts/dada-touch-pe-r35/before/ntoskrnl.exe \
>   --output artifacts/display-build-dev1
> environment/venv/bin/python3 tools/sign-dada-display-probe.py --display-only \
>   --build artifacts/display-build-dev1 \
>   --output artifacts/display-signed-dev1
> ```

---

## 6. Windows 11 系统版本选型与镜像制作流程

### 6.1 指定 Windows 11 系统版本与介质哈希

为保证内核导出符号、UFS 启动驱动（`storufs.sys`）及 UEFI AMU 补丁 100% 一致，团队统一使用以下微软官方正式介质（锁定记录见 [`windows-media.lock.json`](../windows-media.lock.json)）：

| 项目 | 规范值 |
| --- | --- |
| **安装镜像文件名** | `Windows11_Client_arm64_zh-cn_26300_9457.iso`（官方 ARM64 简体中文客户端 ISO） |
| **ISO SHA256** | `cd573df724862300895d0f5d0836e663756d22cc4e964c752efdc05b4fc09e8b` |
| **`sources/install.wim` SHA256** | `de1c9b5b7d1a7c3eaf946f38d99024d8be3f6dad037f01e29fea5daf75fae4c9` |
| **选用版本索引** | **`INDEX = 3` — Windows 11 专业版 (`Professional`)** |
| **介质与初始内核版本** | 介质标识 `26300.9457`（24H2 / `26100` 内核分支），初始 `ntoskrnl.exe` 版本 **`10.0.26100.9457`** |
| **配套维护救援 WinPE** | 官方 **`10.0.26100.9457 ARM64 WinPE`**（部署于 ESP `\EFI\DADA\TOUCH-R35\boot.wim`） |
| **已实机验证的安全更新版本** | Windows Update 累积安全更新后的内核 **`10.0.26100.9974`** 及 WinRE 恢复内核 **`10.0.26100.9444`** |

### 6.2 Windows Update 升级兼容性说明（R48/R49 自动签名匹配）

- Qualcomm Oryon (`SM8750`) 核心在 Windows 11 `26100` 内核早期读取特定 AMU 计数器时会触发未定义指令异常，需要 UEFI 在 `winload.efi` 加载 `ntoskrnl.exe` 后做单指令兼容修补。
- **R48 / R49 UEFI** 已取消硬编码版本号与固定 RVA 偏移，改为：先验证 `ntoskrnl.exe` PE 边界与导出表身份，再在 `.text` 段全局唯一搜索 **76 字节特征指令序列**后动态修补（参见 [`validations/kernel-compatibility-validation.json`](../validations/kernel-compatibility-validation.json)）。
- **日常安全更新**：同属 `26100` 分支的月度累积安全更新只要未改动该 76 字节函数即可直接启动。
- **跨大版本更新守则**：**请勿在手机上直接点选跨大版本就地升级（In-place Feature Upgrade，且就地重分区可能干扰双系统磁盘）**。如需测试新版本 ISO 或新内核，先提取新 `ntoskrnl.exe` 在开发机运行以下命令验证唯一匹配通过后，再上机测试：
  ```bash
  python3 tools/test-amu-auto.py --kernel /path/to/new/ntoskrnl.exe --output artifacts/amu-check-new
  ```

### 6.3 离线系统镜像构建流程在内部做了什么？

仓库提供的 [`tools/prepare-dada-windows11.py`](../tools/prepare-dada-windows11.py) 负责在纯 Linux 下离线生成开箱即用的 4Kn NTFS 分区镜像，核心流水线如下：

1. **校验官方源介质**：核对 ISO 与 `install.wim` 的 SHA256，从 `install.wim` 导出 `Index 3`（ARM64 专业版）并校验 `storufs.sys` 为 `Start = 0`（Boot-start 启动级驱动）且系统处于干净未拆封的 `IMAGE_STATE_GENERALIZE_RESEAL_TO_OOBE` 状态。
2. **预置首次启动基础包（`C:\Dada` 与固件）**：
   - 放入签名校验通过的 `dada_touch` 与 `dada_wlan` 驱动包、本地公钥证书 `dada-test.cer`、ARM64 辅助程序及 [`tools/windows11/install-drivers.cmd`](../tools/windows11/install-drivers.cmd) / [`tools/windows11/finish-wlan.cmd`](../tools/windows11/finish-wlan.cmd)；
   - 将 7 个本机 `WCN7861` WLAN 固件预置到 `\Windows\System32\drivers\dada-wlan\`；
   - 放入干净的 `\Windows\Panther\unattend.xml`（确保无残留 `SetupInfo` 黑板文件，避免首次启动报 `Could not locate saved 'MainQueueOnline'`）：在 `specialize` 阶段导入证书并**严格按“先安装启动 `dada_touch`，再安装 `dada_wlan`”顺序执行**；首次进入桌面后再由 `FirstLogonCommands` 异步启动 `WlanSvc`。
3. **离线修改 `SYSTEM` 注册表配置单元**：
   - `ControlSet001\Control\CrashControl\AutoReboot = 0`（蓝屏时保留屏幕错误码不自动重启，方便排障）；
   - `ControlSet001\Control\DeviceGuard\EnableVirtualizationBasedSecurity = 0`（关闭 VBS）；
   - `ControlSet001\Services\dada_wlan\Parameters\FactoryMacAddress`（写入本机真实单播 WLAN MAC）。
4. **生成合规 ESP `BCD` 存储**：
   - 写入根级 `Description\System = 1` 标记（缺少该标记会导致 Windows `specialize` 阶段在 `spbcd.dll` 报错 `BCD: File is not system store`）；
   - 按目标设备 GPT 的 `disk.uniqueGuid` + `windows.uniqueGuid` 写入 `Xiaomi 15 Windows 11 Pro ARM64` 启动项，开启 **`testsigning = on`** (`16000049 = 1`) 与 **`hypervisorlaunchtype = off`** (`250000f0 = 0`)，并保留 `Dada Touch R35 test PE` 救援启动项。
5. **按目标分区几何参数格式化 4Kn NTFS 并完成往返校验**：
   - 使用 `mkntfs -s 4096 -c 4096 -p <startLba> -H 255 -S 63` 创建与目标分区字节数严格一致的裸镜像，调用 `wimlib-imagex apply --strict-acls` 释放系统，修正主备引导扇区几何字段，压缩为 `Windows11-NTFS.img.gz` 并完整解压回读核对 SHA256。

---

## 7. 多设备适配：分区号非 `sda35`/`sda36`、分区大小或 UFS 容量不同怎么解决

每个组员的小米 15 存储规格可能不同（**256GB / 512GB / 1TB**），刷过的双系统分区方案也各不相同（比如作者机器有 `sda35` ESP、`sda36` 50GB Windows、`sda37` iOS 三系统；而其他组员可能是 `sda34` ESP + `sda35` 128GB Windows，或者 `sda36` ESP + `sda37` 80GB Windows，且没有 `ios` 分区）。

### 7.1 先厘清：哪些组件与分区无关，哪里才是唯一耦合点？

| 组件层 | 是否依赖分区号 (`sda35`/`sda36`) 或分区大小？ | 底层原因 |
| --- | --- | --- |
| **UEFI (`dadaPkg` / R49 `boot.img`)** | **完全无关（无需修改）** | EDK2 按标准 GPT 分区类型 GUID（`C12A7328-F81F-11D2-BA4B-00A0C93EC93B`）自动发现任意编号的 ESP 分区并加载 `\EFI\Microsoft\Boot\bootmgfw.efi`。（注：若内存规格 12GB vs 16GB 不同，只需用本机 `live.dtb` 构建 UEFI） |
| **全部 9 个 Windows 驱动** | **完全无关（无需修改）** | 所有驱动均通过 ACPI / ROOT PnP 与内存寄存器交互，零硬编码磁盘或分区号。 |
| **Windows Boot Manager (`BCD`)** | **不依赖分区编号，仅绑定每台手机自己的 GPT 唯一 GUID** | BCD 使用 `disk.uniqueGuid` + `partition.uniqueGuid` 寻址系统盘，无论它在 Linux 下叫 `sda34`、`sda35` 还是 `sda39` 都能正常引导，但每台手机必须使用针对自己 GPT GUID 生成的 BCD。 |
| **离线裸分区镜像 (`Windows11-NTFS.img`)** | **强绑定目标分区的 `startLba`（起始扇区）与 `bytes`（总大小）！** | **核心陷阱**：小米 15 UFS 是 **4Kn (`4096` 字节逻辑扇区)**。NTFS 主/备引导扇区里写死了两个与物理分区强绑定的字段：偏移 `0x1C` 的 **`HiddenSectors = startLba`** 与偏移 `0x28` 的 **`TotalSectors = bytes / 4096 - 1`**。**把 A 手机生成的 `Windows11-NTFS.img.gz` 直接 `dd` 到 B 手机不同起始位置或不同大小的分区上会导致无法引导或文件系统越界损坏！** |

因此，针对不同分区布局的组员，我们提供以下 **两种标准解决方案**（任选其一即可）：

---

### 7.2 方案一（最通用、推荐给自行分区的组员）：手机现场分好任意分区 + WinPE 释放 `install.wim`

这种方式**直接在手机目标分区上现场格式化 NTFS 并释放 WIM 文件**，由系统自动填入本机真实的 `startLba`、分区容量与 GPT GUID，天然适配任意分区号（如 `sda34`/`sda35`）与任意容量（如 64GB/120GB/256GB）：

1. **在手机 Android Recovery（如支持 F2FS 缩容的 TWRP/OrangeFox 或 Root 救援环境）划分双系统分区**：
   - 小米 15 主系统与 `userdata` 位于 `/dev/block/sda`（4096 字节扇区）。缩小 `userdata` 后，用 `sgdisk` 在未分配空间新建两个 4K 对齐分区（分区号顺延，假设新建后 ESP 为 `sdaN`，Windows 为 `sdaM`）：
     - **ESP 分区**（建议 `512 MiB ~ 1 GiB`）：GPT 类型代码 `EF00`（`C12A7328-F81F-11D2-BA4B-00A0C93EC93B`），名称 `esp`，在 Android 下格式化为 FAT32：`mkfs.vfat -F 32 -s 1 -S 4096 /dev/block/sdaN`；
     - **Windows 分区**（建议 `>= 64 GiB`）：GPT 类型代码 `0700`（`EBD0A0A2-B9E5-4433-87C0-68B6B72699C7`），名称 `windows`。
2. **准备救援 WinPE 到 ESP 并用 R49 启动进入 WinPE**：
   - 将准备好的 `26100.9457 ARM64 WinPE`（含 `dada_touch` 驱动或外接 Type-C 拓展坞键鼠 + U 盘）放入 ESP 分区；
   - 执行 `fastboot boot artifacts/dada-woa-r49/boot.img` 进入 WinPE 命令行。
3. **在 WinPE 中现场格式化、释放官方专业版镜像并建立引导**：
   ```bat
   :: 1. 打开 diskpart 确认 Disk 0 上的 ESP 和你新建的 Windows 分区号，切勿误选 Android 分区！
   diskpart
     select disk 0
     list partition
     :: 假设 Partition X 是你的 ESP，Partition Y 是你的新建 Windows 分区
     select partition X
     assign letter=S
     select partition Y
     format fs=ntfs quick label="Windows"
     assign letter=W
     exit

   :: 2. 释放官方 26300.9457 install.wim 的 Index 3 (Windows 11 专业版)
   dism /Apply-Image /ImageFile:U:\install.wim /Index:3 /ApplyDir:W:\

   :: 3. 拷入仓库自动应答与首启驱动包（含你签名好的 dada_touch / dada_wlan / dada-test.cer 及本机 WCN7861 固件）
   mkdir W:\Windows\Panther
   copy U:\unattend.xml W:\Windows\Panther\unattend.xml
   xcopy /E /I /Y U:\Dada W:\Dada
   xcopy /E /I /Y U:\dada-wlan-fw W:\Windows\System32\drivers\dada-wlan

   :: 4. 离线配置 SYSTEM 注册表（禁蓝屏自动重启、禁 VBS、写入本机 WLAN FactoryMacAddress）
   reg load HKLM\OFFSYS W:\Windows\System32\config\SYSTEM
   reg add "HKLM\OFFSYS\ControlSet001\Control\CrashControl" /v AutoReboot /t REG_DWORD /d 0 /f
   reg add "HKLM\OFFSYS\ControlSet001\Control\DeviceGuard" /v EnableVirtualizationBasedSecurity /t REG_DWORD /d 0 /f
   :: 将 021122334455 替换为你手机真实的 6 字节单播 WLAN MAC（十六进制连续 12 位）
   reg add "HKLM\OFFSYS\ControlSet001\Services\dada_wlan\Parameters" /v FactoryMacAddress /t REG_BINARY /d 021122334455 /f
   reg unload HKLM\OFFSYS

   :: 5. 使用 bcdboot 自动按本机真实 GPT GUID 创建系统级 BCD 并开启测试签名、关闭 Hyper-V
   bcdboot W:\Windows /s S: /f UEFI /l zh-cn
   bcdedit /store S:\EFI\Microsoft\Boot\BCD /set {default} description "Xiaomi 15 Windows 11 Pro ARM64"
   bcdedit /store S:\EFI\Microsoft\Boot\BCD /set {default} testsigning on
   bcdedit /store S:\EFI\Microsoft\Boot\BCD /set {default} hypervisorlaunchtype off
   ```
4. 重启后再次 `fastboot boot artifacts/dada-woa-r49/boot.img` 选择 `Xiaomi 15 Windows 11 Pro ARM64` 即可完成 OOBE 进入桌面。

---

### 7.3 方案二：使用仓库自动化离线打包脚本（传入个人 `--layout`）

仓库中的 [`tools/audit_dualboot_layout.py`](../tools/audit_dualboot_layout.py)、[`tools/prepare-dada-windows11.py`](../tools/prepare-dada-windows11.py)、[`tools/prepare-dada-windows11-deployment.py`](../tools/prepare-dada-windows11-deployment.py) 与 [`tools/windows11/install-on-android.sh.in`](../tools/windows11/install-on-android.sh.in) **已全面解除对 `sda35`/`sda36`/`sda37` 及 `512GB` 容量的硬编码**：

1. **在手机已在 `/dev/block/sda` 建好 `esp` 和 `windows` 分区后，连接 Android ADB 一键导出本机布局模板**：
   ```bash
   python3 tools/audit_dualboot_layout.py \
     --serial <你的手机ADB序列号> \
     --output artifacts/my-device-layout
   ```
   脚本会自动校验主备 GPT 表一致性（支持 256GB / 512GB / 1TB 任意 4Kn UFS 容量），并在 `artifacts/my-device-layout/storage-layout.template.json` 生成填好本机真实 `disk.uniqueGuid`、分区号（如 `sda34`/`sda35`）、`startLba`、`endLba`、`bytes`、`uniqueGuid` 的配置文件（无第三系统时 `"preserve": []`）。

2. **传入 `--layout`（及你本地签名的包路径）生成专属于你手机分区的 `Windows11-NTFS.img.gz` 与 `BCD`**：
   ```bash
   LD_LIBRARY_PATH=environment/tools/lib/x86_64-linux-gnu:environment/tools/usr/lib/x86_64-linux-gnu \
   PYTHONPATH=environment/tools/usr/lib/python3/dist-packages \
   environment/venv/bin/python3 tools/prepare-dada-windows11.py \
     --layout artifacts/my-device-layout/storage-layout.template.json \
     --iso /path/to/Windows11_Client_arm64_zh-cn_26300_9457.iso \
     --source /path/to/extracted/install.wim \
     --pe artifacts/my-wlan-pe \
     --bcd artifacts/my-current-esp/BCD \
     --touch-signed artifacts/my-touch-signed \
     --wlan-signed artifacts/my-wlan-signed \
     --wlan-helpers artifacts/my-wlan-helpers \
     --output artifacts/my-win11-package
   ```
   > 若你的初始 ESP `BCD` 中尚未配置 `Dada Touch R35 test PE` 回退项，可附加 `--allow-no-fallback-pe` 参数（仍强烈建议配置一个救援 WinPE 启动项以便日后排障）。

3. **生成绑定你本机分区号与 LBA 边界守卫的安装脚本**：
   ```bash
   python3 tools/prepare-dada-windows11-deployment.py \
     --layout artifacts/my-device-layout/storage-layout.template.json \
     --candidate artifacts/my-win11-package \
     --pe artifacts/my-wlan-pe \
     --boot-image artifacts/dada-woa-r49/boot.img
   ```
   生成的 `artifacts/my-win11-package/install-on-android.sh` 会精确锁定你配置中的 `@ESP_DEV@` 与 `@WINDOWS_DEV@`，在写入前后校验主备 GPT 未发生任何改变，并对整个 Windows 分区做全盘 SHA256 回读核验。

---

### 7.4 首次进入 Windows 桌面后的必做安全保护（隐藏 Android 固件 LUN）

小米 15 的 UFS 共有 6 个物理 LUN（Linux `sda..sdf` = Windows `Disk 0..5`）。进入 Windows 后，系统会枚举全部 6 个磁盘，并将 **`Disk 4` 上的 `modem_a` 基带分区（FAT 格式）自动挂载为 `D:` 盘**！为防止组员或软件误修改/误格式化基带固件分区，首次进桌面后务必以管理员 PowerShell 运行 [`tools/windows11/hide-android-firmware-drive.ps1`](../tools/windows11/hide-android-firmware-drive.ps1)（现已支持 256GB / 512GB / 1TB 全容量版本）：

```powershell
# 先只读预演检查识别到的非系统 UFS LUN (Disk 1..5)
powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\hide-android-firmware-drive.ps1

# 确认无误后应用保护（摘除盘符 + 设为只读与脱机 + 禁用 Disk 1..5 设备，仅改 Windows 注册表，不碰分区表）
powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\hide-android-firmware-drive.ps1 -Apply
```
> 注意：`Disk 0`（`sda`）同时承载着 Windows `C:`、ESP 和 Android 各分区，必须保持在线可写，因此**在 Windows 下严禁对 `Disk 0` 使用磁盘管理删除/缩放其他未知分区**。

---

## 8. 驱动传输、在线安装与实机测试规范

系统只需安装一次，后续日常开发与验证驱动均在已运行的 Windows 11 中在线完成，**无需重刷系统分区**。

### 8.1 驱动传输方式

#### 方式 A：Wi-Fi OpenSSH 无线传输（日常主力推荐）
在手机 Windows 11 管理员 PowerShell 中启用内置 OpenSSH Server（仅需首次设置）：
```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Start-Service sshd
Set-Service -Name sshd -StartupType Automatic
```
同时在手机 `C:\Dada\Tools\` 放入 WDK ARM64 工具 `devgen.exe` 与 `infverif.exe`。

此后在 Linux 开发机上构建并签名好驱动后，直接通过 `scp` 推送至手机 `C:\Dada\incoming\<模块名>\`：
```bash
PHONE="user@192.168.x.x"

# 以传输最新音频驱动为例
ssh "$PHONE" "powershell -NoProfile -Command \"New-Item -ItemType Directory -Force -Path 'C:\Dada\incoming\audio-dev1' | Out-Null\""
scp -r artifacts/audio-signed-dev1/package \
       artifacts/audio-signed-dev1/verification.json \
       artifacts/audio-signed-dev1/dada-test.cer \
       tools/windows11/install-audio.ps1 \
       tools/windows11/read-audio.ps1 \
       tools/windows11/test-audio-io.ps1 \
       tools/windows11/rollback-audio.ps1 \
       "$PHONE:C:/Dada/incoming/audio-dev1/"
```

#### 方式 B：离线传输（调试网卡驱动或无网络时）
1. **Type-C 拓展坞 + U 盘**：直接插到手机进入 Windows 拷贝到 `C:\Dada\incoming\`；
2. **Android / WinPE 中转**：若手机在 Android 下，可通过 `adb push` 传到临时目录，或进入 `Dada Touch R35 test PE` 拷贝至 Windows 分区的 `\Dada\incoming\`。

---

### 8.2 在线安装驱动与双重校验机制

所有 [`tools/windows11/install-*.ps1`](../tools/windows11/) 脚本都内置严格的前置安全检查：
1. 核对机器型号为 `Xiaomi 15` (`ARM64`)；
2. 核对 `verification.json` 签名验签标记全绿，且包内 `.sys` / `.inf` / `.cat` / `.exe` 的实际 SHA256 与构建回执 100% 一致；
3. 检查本地测试证书 `dada-test.cer` 是否已导入受信存储（若为新组员首次自签证书，先执行 `Import-Certificate -FilePath .\dada-test.cer -CertStoreLocation Cert:\LocalMachine\Root` 和 `Cert:\LocalMachine\TrustedPublisher`）；
4. **绝不自动重启手机**，把重启控制权留给开发者。

各典型模块安装与实机测试命令如下：

- **电池与物理按键（首次需创建 `ROOT\*` 节点并写入硬件资源）**：
  ```powershell
  # 电池
  powershell -ExecutionPolicy Bypass -File .\prepare-battery-root.ps1
  pnputil /add-driver .\package\dada_battery.inf /install
  powershell -ExecutionPolicy Bypass -File .\read-battery.ps1

  # 按键
  powershell -ExecutionPolicy Bypass -File .\prepare-keys-root.ps1
  powershell -ExecutionPolicy Bypass -File .\install-keys-probe.ps1 -Incoming C:\Dada\incoming\keys
  powershell -ExecutionPolicy Bypass -File .\configure-power-key.ps1
  powershell -ExecutionPolicy Bypass -File .\read-keys.ps1
  ```

- **传感器与 ADSP（需先将本机 `adsp*` 固件放到 `C:\ProgramData\Dada\Sensors\adsp`）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\sensors\install-sensors.ps1 -PackageRoot C:\Dada\incoming\sensors
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\sensors\read-sensors.ps1
  ```
  核验判据：`dada_sensors_service` 运行正常、ADSP PAS 状态就绪、11 个 HID 传感器无错误码、屏幕亮暗色切换不会虚拉环境光读数、旋转机身自动旋转正常。

- **双扬声器与内置麦克风（需 `dada_touch` 与 `dada_sensors` 已运行）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\audio-dev1\install-audio.ps1 -PackageRoot C:\Dada\incoming\audio-dev1
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\audio-dev1\read-audio.ps1
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\audio-dev1\test-audio-io.ps1
  ```
  核验判据：`read-audio.ps1` 显示双路 `CS35L42` (`0x40`/`0x42`) 与 `WCD9395` (`0x23`) 枚举无错、无硬件故障位；`test-audio-io.ps1` 立体声播放与麦克风录音非零且人耳/声学回环清晰无破音。

- **显示、亮度与 60/90/120 Hz 刷新率（特别注意 5 分钟防黑屏自动回退锁！）**：
  ```powershell
  # 1. 安装显示驱动（会自动注册一个 5 分钟未确认即自动退回 BasicDisplay 的计划任务！）
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\display\install-display.ps1 -Incoming C:\Dada\incoming\display

  # 2. 目视确认手机屏幕正常显示且触摸可用后，在 5 分钟内执行 -Accept 解除自动回退！
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\display\read-display.ps1 -Accept

  # 3. 验收通过后开启面板亮度与 60/90/120 Hz 控制（重启显示适配器生效）
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\display\enable-display-controls.ps1

  # 4. 若通过 SSH 远程查询或切换刷新率，必须用 read-display-console.ps1 在桌面用户会话执行（避免读到 Session 0 虚拟显示）
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\display\read-display-console.ps1
  ```

- **CPU 调频 PEP（Boot-start 驱动，重启后生效）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\cpupwr\install-cpupwr-runtime.ps1 -Incoming C:\Dada\incoming\cpupwr -UpdateRunning
  # 手动重启手机重新进 Windows 后：
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\cpupwr\read-cpupwr.ps1
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\cpupwr\test-cpupwr-load.ps1
  ```

- **线性马达震动（`dada_haptics` 及可选触屏/按键/音量边界联动）**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\haptics\install-haptics.ps1 -Incoming C:\Dada\incoming\haptics
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\haptics\read-haptics.ps1
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\haptics\test-haptics.ps1
  ```

- **NFC 近场通信与 PC/SC 智能卡读卡器（`dada_nfc_hw` + `dada_nfc`）**：
  ```powershell
  # 安装双层驱动并自动执行 ST54L 硬件传输自检（Identified=1, RfModeArmed=1, PllErrorCount=0）
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\install-nfc.ps1 -Incoming C:\Dada\incoming\nfc
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\read-nfc.ps1

  # 交互贴卡读取 ATR 与卡片 UID（将 NFC 卡/门禁卡贴近手机背部镜头右侧线圈区），或对全零空闲非尾块做无损写入+回读+恢复校验，以及开启 Type-4A HCE 卡片模拟
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\test-nfc.ps1 -WaitCardSeconds 20
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\test-nfc.ps1 -TestWrite -TestBlock 8 -WaitCardSeconds 20
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\emulate-nfc.ps1 -WaitTapSeconds 20
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\emulate-nfc.ps1 -Disable
  powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\trace-nfc.ps1
  ```
  核验判据：`ROOT\DEVGEN\DADANFCHW` 与 `ROOT\DEVGEN\DADANFC` 均为 `Status=OK`、`PcscReaders` 列出 `Microsoft IFD 0`、`test-nfc.ps1` 输出 `CARD_OK ...`（加 `-TestWrite` 额外输出 `WRITE_OK=1`）、`emulate-nfc.ps1` 显示 `WindowsHceEmulator=Ready` 且外部手机贴靠后 `NdefReads >= 1`，快照 `ErrorCount=0`、`PllErrorCount=0`。

---

## 9. 四级回滚与故障自救手册

开发内核态驱动和 UEFI 时难免遇到蓝屏（BSOD）、黑屏或设备异常。项目设计了从轻到重的 **四级无损回滚体系**，确保任何一步出错都能快速恢复：

### 第一级：Windows 在线脚本一键回滚（桌面或 SSH 仍可操作时）

| 故障模块 | 在线一键回滚命令（管理员 PowerShell） | 效果说明 |
| --- | --- | --- |
| **NFC 驱动 (`dada_nfc` + `dada_nfc_hw`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\nfc\rollback-nfc.ps1` | 依次移除 `ROOT\DEVGEN\DADANFC` 与 `ROOT\DEVGEN\DADANFCHW` 并卸载两个驱动包，恢复 GPIO/PDC 状态 |
| **震动驱动 (`dada_haptics`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\haptics\rollback-haptics.ps1` | 停止马达输出、移除 `ROOT\DEVGEN\DADAHAPTICS` 节点并卸载驱动包 |
| **音频驱动 (`dada_audio`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\audio\rollback-audio.ps1` | 移除 `ROOT\DADAAUDIO` 设备并卸载驱动包，不影响传感器与触摸 |
| **传感器驱动 (`dada_sensors`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\sensors\rollback-sensors.ps1` | 停止并删除 `dada_sensors_service`、移除 `ROOT\DADASENSORS` 节点与驱动包 |
| **相机与 ISP (`dada_isp` + AVStream)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\isp\rollback-isp.ps1` | 卸载 `dada_isp` 与 AVStream 相机驱动、关闭 ICP/传感器供电 |
| **超声波指纹 (`dada_fp`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\fp\rollback-fp.ps1` | 停止 `DadaFpOverlay` 与 `WbioSrvc`、移除 `ROOT\DEVGEN\DADAFP` 及 WinBio 插件 |
| **主线 GPU 驱动 (`qcdxkm8750`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\M3\rollback_to_dada_adreno.ps1` | 卸载 `qcdxkm8750.inf` 并切回 `BasicDisplay` 或备用显示驱动（热重载参数前可先执行 `pnputil /disable-device "ACPI\QCOM0F36\0"`） |
| **备用 GPU 驱动 (`dada_adreno`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\gpu\restore-unified-gpu.ps1 -Force` | 将 `ACPI\DADG0830` 切回微软内置 `BasicDisplay` 基础显示驱动（若安装后未运行 `read-unified-gpu.ps1 -Accept`，**5 分钟看门狗也会自动回退**！） |
| **独立显示驱动 (`dada_display`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\display\rollback-display.ps1 -Force`<br/>或 `restore-display-adapter.ps1 -Force` | 将 `ACPI\DADG8750` 切回微软内置 `BasicDisplay` 基础显示驱动（此外安装后若黑屏不操作，**等待 5 分钟看门狗也会自动回退**！） |
| **CPU 调频 (`dada_cpupwr`)** | `powershell -ExecutionPolicy Bypass -File C:\Dada\incoming\cpupwr\disable-cpupwr.ps1` | 关闭运行时调频/禁用 PEP 服务，手动重启后恢复静态启动频率 |
| **任意其他 PnP 驱动** | `pnputil /enum-drivers` 找到对应 `oemXX.inf`，执行：<br/>`pnputil /delete-driver oemXX.inf /uninstall /force` | 从设备卸载并从 DriverStore 移除问题版本，或重新 `/install` 上一版稳定签名包 |

---

### 第二级：新装驱动导致启动蓝屏或进不了桌面 —— WinPE 离线秒级回滚

如果某个内核驱动（尤其是 Boot-start 或自动加载驱动）在启动阶段触发蓝屏（由于我们设置了 `AutoReboot = 0`，屏幕会停留在蓝屏错误码界面供你拍照排障）：

1. **长按电源键 12 秒**强制重启，按住**音量下**进 Fastboot，执行：
   ```bash
   fastboot boot artifacts/dada-woa-r49/boot.img
   ```
2. 在 Windows Boot Manager 启动菜单出现时，用音量键选择 **`Dada Touch R35 test PE`** 进入救援 WinPE 命令行；
3. 找到你的 Windows 分区盘符（例如 `C:` 或 `W:`，用 `dir W:\Windows\System32\config\SYSTEM` 确认），直接**离线禁用问题驱动服务**或替换回旧版 `.sys`：
   ```bat
   :: 离线挂载 Windows SYSTEM 注册表，将问题驱动（例如 dada_cpupwr 或 dada_display）的 Start 设为 4 (DISABLED)
   reg load HKLM\WIN11SYS W:\Windows\System32\config\SYSTEM
   reg add "HKLM\WIN11SYS\ControlSet001\Services\dada_cpupwr" /v Start /t REG_DWORD /d 4 /f
   reg unload HKLM\WIN11SYS

   :: 或者直接把触发崩溃的 .sys 改名隔离（内核找不到非关键 PnP .sys 时仅使该设备报黄叹号，桌面照常启动！）
   ren W:\Windows\System32\drivers\dada_audio.sys dada_audio.sys.bad
   ```
4. 执行 `wpeutil reboot`，再次 `fastboot boot artifacts/dada-woa-r49/boot.img` 即可正常回到 Windows 11 桌面清理并安装修复版驱动。

---

### 第三级：UEFI 固件改动导致黑屏/卡死 —— 内存启动天然防砖

- 由于我们始终通过 `fastboot boot artifacts/dada-woa-rXX/boot.img` 从 RAM 临时启动候选固件，手机 UFS 上的 Android 引导链与分区未受丝毫改动。
- 一旦测试版 `rXX` 无法点亮屏幕或卡死：**长按电源键 12 秒强制重启**即可自动回到正常 Android；连上电脑重新 `fastboot boot artifacts/dada-woa-r49/boot.img` 即刻回到稳定版 UEFI。

---

### 第四级：极端情况下的 Windows 分区重灌

- 若因意外断电或人为误操作导致整个 NTFS 文件系统严重损坏，由于 Android、ESP 与 GPT 分区边界相互独立，无需重刷 Android 或重新分区——只需按 [第 7 节](#7-多设备适配分区号非-sda35sda36分区大小或-ufs-容量不同怎么解决) 在 WinPE 重新格式化该 Windows 分区并释放 `install.wim`（或重新运行你本机的离线镜像恢复脚本）即可在 10 分钟内恢复全新 Windows 11 环境。

---

## 附：相关参考文档索引

- 项目总体进展与各子系统技术纪要：[`README.md`](../README.md)
- 分支、子模块提交与代码审查规范：[`CONTRIBUTING.md`](../CONTRIBUTING.md)
- Windows 11 离线镜像准备与首启排障细节：[`tools/windows11/README.md`](../tools/windows11/README.md)
- 源码版本与锁定指针：[`sources.lock.json`](../sources.lock.json)、[`windows-media.lock.json`](../windows-media.lock.json)、[`tools/dependencies.lock.json`](../tools/dependencies.lock.json)
- 实机硬件验证回执：[`validations/touch-validation.json`](../validations/touch-validation.json)、[`validations/wlan-validation.json`](../validations/wlan-validation.json)、[`validations/battery-validation.json`](../validations/battery-validation.json)、[`validations/cpupwr-validation.json`](../validations/cpupwr-validation.json)、[`validations/kernel-compatibility-validation.json`](../validations/kernel-compatibility-validation.json)、[`validations/display-validation.json`](../validations/display-validation.json)、[`validations/sensors-validation.json`](../validations/sensors-validation.json)、[`validations/audio-validation.json`](../validations/audio-validation.json)、[`validations/haptics-validation.json`](../validations/haptics-validation.json)、[`validations/nfc-validation.json`](../validations/nfc-validation.json)
