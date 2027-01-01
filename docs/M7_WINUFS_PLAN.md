# M7 实施计划：Xiaomi 15 (`dada`) Windows ARM64 Boot-Start UFS+ICE VHDX 驱动 (`dada-winufs`)

> 主分支集成说明（2027-01-01）：本文保留分支上的历史记录；其中 `build-dada-winufs.py` / `sign-dada-winufs.py` 已由 `dada-cli build/sign winufs` 取代，`build-winvdisks.py` 已由 `dada-cli build winvdisks --src <checkout>` 和 `dada-cli sign winvdisks` 取代。当前命令及依赖见 [README](../README.md)。


> **目标**：在**不清除安卓数据、不重分区、无物理 ESP 分区**的前提下，让 Xiaomi 15 通过 AuxiliaryOS 热跳转直接从 Android `userdata` 加密分区内的 `.vhdx` 镜像完整启动并读写 Windows 11 ARM64。

---

## 1. 现状与前置契约（M1–M6 已就绪）

AuxiliaryOS 侧（当前 HEAD `26b6d6979`）已经完成全部上游前置能力：
1. **硬件与显示热跳转**：`kexec-into-auxos` 进入 AuxiliaryOS 与 Windows 11 ARM64，SM8750 硬件与显示色彩正常。
2. **Android 17 FBE 只读解锁**：支持 KeyMint + ST54L eSE Weaver（PIN / 图案），已验证成功挂载 `/android-data`（`dm-default-key` metadata + `fscrypt v2` DE/CE）。
3. **VHDX 扫描与 UEFI 引导**：`vhdmap` 扫描 `/android-data` 中的 `.vhdx`，校验 header/BAT 并通过 `dm-linear` 暴露为 AuxiliaryOS 块设备，供内置 UEFI 启动项直接加载 `.vhdx` 内的 `EFI/Microsoft/Boot/bootmgfw.efi`。
4. **ACPI 与密钥/写白名单交接契约（`UFKH` v2）**：
   - 启动参数：`qcom_ufs.key_handoff=1 qcom_ufs.key_handoff_write=1 qcom_ufs.winufs_id=1 vhdmap.scan=1`。
   - ACPI DSDT 变化（见 `AuxiliaryOS/kernel/drivers/storage/ufs/ufs-qcom/acpi.c`）：
     - `UFS0._HID` 由 `QCOM24A5` 切换为 **`CLFN8750`**（避免 Windows 收件箱 `storufs.sys` 抢占）。
     - `UFS0._CRS` 追加第二段 `Memory32Fixed`，指向 4 GiB 以下的 **64 KiB `EfiReservedMemoryType` 保留内存**（布局见 `AuxiliaryOS/include/kernel/storage/ufs-key-handoff.h`）：
       - **Page 0 (`0x0000..0x0FFF`)**：`ufs_key_handoff` 头（`magic = "UFKH"`, `version = 2`, `lun`, `start_sector`, `sectors`, `data_unit = 4096`, `partition_guid[16]`, `write_offset = 4096`, `write_count`）+ 最多 8 项 `ufs_key_handoff_entry`（100 字节 HWKM ephemeral wrapped keys：`METADATA=1`, `DE_SYSTEM=2`, `DE_USER0=3`, `CE_USER0=4` + `key_id[16]`）。
       - **Page 1..15 (`0x1000..0xFFFF`)**：`write_count` 个 `ufs_key_handoff_range { uint32_t start; uint32_t count; }`（单位：4 KiB data unit，相对 `userdata` 起点，已排序、不相交，仅包含经 AuxiliaryOS 校验具备 **`F2FS_PIN_FILE`** 属性的 `.vhdx` 数据块）。
   - **安全约定**：Windows 驱动复制完 `UFKH` 后**立即清零该 64 KiB 物理内存**；且对 `userdata` LUN 严格执行写白名单门禁，白名单外一律拒绝写入。

---

## 2. 总体架构与关键路线选型

### 2.1 端到端无损启动数据流

```mermaid
flowchart TD
    A["Android 17 (HyperOS 4)<br/>/data/media/0/win11.vhdx<br/>(Fixed VHDX + F2FS_PIN_FILE)"] -->|"kexec-into-auxos"| B["AuxiliaryOS (SM8750)"]
    B -->|"1. ST54L eSE + KeyMint 解锁"| C["只读挂载 /android-data (F2FS + FBE)"]
    C -->|"2. vhdmap 扫描并校验 F2FS_PIN_FILE"| D["UEFI 暴露 VHDX 虚拟盘<br/>+ 填充 64 KiB UFKH v2 + UFS0._HID=CLFN8750"]
    D -->|"3. 启动 VHDX 内 ESP"| E["bootmgfw.efi -> winload.efi<br/>记录 VHDX 内部 GPT Disk/Partition GUID"]
    E -->|"ExitBootServices -> ntoskrnl.exe"| F["Boot-Start Storport 驱动: dada-winufs.sys<br/>绑定 ACPI\\CLFN8750"]
    F -->|"4. 读取并清零 UFKH v2"| G["ARM64 SMC (QCOM_SCM_ES_CONFIG_SET_ICE_KEY_V2)<br/>通过 SHM Bridge 编程 SM8750 ICE Keyslots"]
    F -->|"5. 物理 LUN 0..5 + 写白名单门禁"| H["SM8750 UFS 4.0 + ICE 硬件引擎<br/>(userdata 白名单外 100% 拒绝写入)"]
    F -->|"6. 暴露 VHDX 为虚拟 SCSI LUN (Path 1, LUN 0)"| I["Windows disk.sys / partmgr.sys<br/>无缝匹配相同 GPT GUID -> C: 正常启动"]
```

### 2.2 为什么必须在 `dada-winufs.sys` 内暴露「明文虚拟 SCSI LUN」

Windows 内置的 `vhdmp.sys` 只能挂载位于 NTFS/ReFS/FAT 上的 `.vhdx`，既不认识 Android F2FS，也不支持 `dm-default-key + fscrypt v2` 双层硬件内联加密。
而将 `.vhdx` 在 Boot-Start Storport 驱动层直接呈现为一个**标准明文 SCSI 磁盘（虚拟 LUN）**具有决定性优势：
- **零文件系统依赖**：Windows `disk.sys` / `partmgr.sys` / `ntfs.sys` 将其视为普通本地硬盘，直接支持页面文件、休眠/重启与系统更新；
- **GPT 标识天然一致**：虚拟 LUN 的 LBA 0 就是 `.vhdx` 的第 0 扇区，其 GPT Disk GUID 与分区 GUID 与 UEFI 阶段 `vhdmap` 暴露给 `winload.efi` 的 100% 一致，从根源消除 `INACCESSIBLE_BOOT_DEVICE (0x7B)`；
- **写保护边界最严密**：上层 NTFS 的每一次写操作都被映射为 `.vhdx` 数据区内的物理 LBA，并在提交 UFS 硬件前经过 `UFKH.write_ranges` 二分白名单拦截，永不触碰 F2FS 元数据与其他安卓文件。

> **已锁定方案**：采用 **路线 A（纯消费上游 `UFKH` v2，不改 AuxiliaryOS 协议）**，确保最终 `dada-winufs.sys` 开箱兼容未改动的上游 AuxiliaryOS。

### 2.3 虚拟 LUN 块映射方案（已锁定路线 A）

- **零协议分叉**：完全遵循上游 [ufs-key-handoff.h](file:///home/night/AI/Codex/WOA/AuxiliaryOS/include/kernel/storage/ufs-key-handoff.h) 的 `UFKH` v2 契约（`userdata` 坐标 + `entries[0..7]` 的 `role`/`key_id[16]`/`wrapped[100]` + `write_ranges[]`），无需维护私有 AuxiliaryOS 协议补丁。
- **极简只读解析器**：在 `dada-winufs.sys` 内部实现独立、无写路径的只读 F2FS + fscrypt v2（通过 `QCOM_SCM_ES_DERIVE_SW_SECRET` 派生目录解密密钥）+ VHDX Header/BAT 解析模块（先在 Linux 本机写单元测试对齐 AuxiliaryOS 行为，再编入驱动）。
- **强制写保护门禁**：所有通过虚拟 LUN 映射回 `userdata` 的写请求，在提交 UFS 硬件前均强制通过 `UFKH.write_ranges` 二分白名单校验；物理 `userdata` LUN 对 Windows 全局只读。

---

## 3. 核心技术难点与风险控制

| 风险项 | 具体挑战 | 缓解与工程对策 |
| :--- | :--- | :--- |
| **1. SM8750 UFS 硬件模式（MCQ vs Legacy UTRL）** | SM8750 UFS 4.0 主控支持 Legacy UTRL（32 slots）与 MCQ；AuxiliaryOS 默认使用何种模式、热跳转后寄存器/时钟/PHY 处于何种状态需严格对齐 | 先实测 AuxiliaryOS 交接给 Windows 时 UFS 主控状态（参考 `AuxiliaryOS/kernel/drivers/storage/ufs/ufs-qcom/driver.c` & `protocol.c`）。`dada-winufs` 优先采用 **Legacy UTRL 单队列/多槽位 + 轮询/中断混合模式**（支持 CrashDump/Boot-Start 最小复杂度），若交接时 MCQ 已使能则先干净停用 MCQ 或直接对接 MCQ SQ/CQ。 |
| **2. QCOM SCM / HWKM ICE Keyslot 编程** | SM8750 使用 HWKM wrapped keys（100 字节），无法直接写 ICE 明文密钥寄存器，必须通过 ARM64 `SMC` 调用 `QCOM_SCM_SVC_ES` (`CONFIG_SET_ICE_KEY_V2` / `CLEAR_ICE_KEY`)，且要求 4 KiB 对齐物理内存先注册 **SHM Bridge** | 直接复用 AuxiliaryOS 已验证的 SMC 协议（见 `qcom-scm/wrapped-key.c`：`QCOM_SCM_ES_CONFIG_SET_ICE_KEY_V2` 6 参数 + SHM Bridge create/delete）；在 Windows 内核中使用 `StorPortAllocateContiguousMemorySpecifyCacheNode` 分配 4 KiB 连续非分页 DMA 内存，配合 `DC CVAC` / `DSB SY` 后执行内联汇编 `smc #0`。 |
| **3. fscrypt v2 加密模式与 DUN 计算** | Android 17 `userdata` 同时存在 `dm-default-key`（Metadata key，DUN = 分区 4 KiB 块号）与 `fscrypt v2`（文件数据 key，常见 `AES-256-XTS` + `IV_INO_LBLK_64` / `IV_INO_LBLK_32`） | 实测确认小米 15 `userdata` 上 `.vhdx` 所在目录（如 `/data/media/0/` 或 `/data/local/tmp/`）的精确 fscrypt policy flags；UFS UTRD 头部正确填写 `CE=1`、`CCI=keyslot`、`DUNL/DUNU`。 |
| **4. 绝对防变砖（安卓数据保护红线）** | Windows 磁盘管理/自动挂载若向安卓 `userdata` 写入 GPT/签名或越界扇区，会直接损坏 F2FS 导致安卓无法开机 | **三重防护**：(1) 物理 `userdata` LUN 向上层声明 `WRITE_PROTECTED`（或隐藏 `userdata` 分区仅暴露虚拟 VHDX LUN）；(2) 所有发往 `userdata` 物理 LUN 的写请求在底层 `SubmitTransfer` 做 **4 KiB 粒度 `UFKH.write_ranges` 二分校验**，越界直接拒绝；(3) VHDX 必须为 **Fixed VHDX + `F2FS_PIN_FILE`**，禁止动态扩容。 |
| **5. WDK Storport 交叉编译与测试签名** | 仓库采用 Linux `clang-18` + `lld-link-18` 编译驱动，需确认 WDK `10.0.26100.0` 的 `storport.h` 与 `storport.lib` (ARM64) 是否齐备 | 启动 M7.1 前先检查 `environment/` 中 WDK Storport 头文件/导入库（缺失时按 `tools/native_kernel_imports.py` 模式补齐导入定义或从本地 WDK 包提取），并复用现有 `AnyLaySys.cer` 测试签名流程。 |
| **6. Boot-Start 与物理分区 Windows 共存调试** | 直接测无损 VHDX 启动一旦蓝屏很难抓日志 | **渐进式联调策略**：M7.1–M7.3 先在当前**已有物理分区 Windows 11** 中调试（先不切启动盘，或先用 `qcom_ufs.winufs_id=1` 启动现有物理 Windows），确认 `dada-winufs.sys` 稳定接管 `CLFN8750` 且能通过只读/白名单读写校验后，再进入 M7.4–M7.5 切换纯 `.vhdx` 启动！ |

---

## 4. 分阶段实施里程碑（M7.1 – M7.5）

### M7.1：工程脚手架、工具链验证与最小 UFS Storport 驱动（接管物理 Windows）
- **目标**：搭建 `sources/woa-dada/src/dada-winufs/`、`tools/build-dada-winufs.py`、`tools/sign-dada-winufs.py`，实现基于 `storport.sys` 的 Boot-Start Miniport 驱动，绑定 `ACPI\CLFN8750`，能正常驱动 SM8750 UFS 4.0 读写物理 LUN 0–5（先不含 ICE 解密）。
- **核心交付**：
  - `dada_winufs.inf`（`Class=SCSIAdapter`, `StartType=0 (SERVICE_BOOT_START)`, `LoadOrderGroup=SCSI Miniport`, 匹配 `ACPI\CLFN8750`）
  - UFS 主控接管、UTRL/Task Management、标准 SCSI 命令转 UPIU（Inquiry, Test Unit Ready, Report LUNs, Read Capacity 10/16, Read 10/16, Write 10/16, Sync Cache, Mode Sense）。
- **验收标准**：
  - 将 `dada-winufs.sys` 离线注入现有物理 Windows 11，AuxiliaryOS 启动参数加上 `qcom_ufs.winufs_id=1`；
  - Windows 11 成功通过 `dada-winufs.sys`（而非 inbox `storufs.sys`）引导至桌面，设备管理器显示 `ACPI\CLFN8750` 正常运转，磁盘读写吞吐与稳定性无异常。

### M7.2：`UFKH` v2 消费、ARM64 SCM/SHM Bridge 与 ICE Keyslot 编程
- **目标**：解析 `UFS0._CRS` 第二段 `Memory32Fixed`（64 KiB `UFKH` 区域），验证魔数/版本/范围并清零物理页；实现 SM8750 ARM64 SMC 调用（SHM Bridge + `QCOM_SCM_ES_CONFIG_SET_ICE_KEY_V2` / `CLEAR_ICE_KEY`），成功把 `METADATA` / `DE` / `CE` wrapped keys 写入硬件 ICE keyslots。
- **核心交付**：
  - `uke_ufs_handoff.h`（与 AuxiliaryOS `ufs-key-handoff.h` 字节级一致的共享头 + `_Static_assert`）
  - `qcom_scm_ice.c`（ARM64 `smc #0` 封装、SHM Bridge 生命周期管理、ICE keyslot 编程与驱逐）
  - **写白名单硬门禁**：对 `UFKH.lun` 的 `userdata` 区间启用强制写保护（M7.2 阶段全部写拒绝，仅开放加密读测试）。
- **验收标准**：
  - 在物理 Windows 下通过 `dada-winufs` 调试 IOCTL / 日志确认：`UFKH` v2 读取成功并清零、ICE keyslots 编程返回 `0`；
  - 使用 ICE Slot 0（metadata key）读取 `userdata` 分区前 4 KiB / F2FS superblock，能正确读出明文 F2FS 魔数 `0xF2F52010`！

### M7.3：`.vhdx` 只读虚拟 SCSI LUN 挂载与加密验证
- **目标**：在 `dada-winufs.sys` 中向上层 Windows 暴露虚拟 SCSI LUN（如 `PathId=1, TargetId=0, Lun=0`），将对虚拟 LUN 的读取请求透明映射为 `userdata` 物理块 + ICE `CCI` + `DUN`，先以 **100% 只读模式**验证数据完整性。
- **核心交付**：
  - 准备测试用 Fixed `.vhdx` 放在 Android `/data/media/0/test.vhdx` 并设置 `F2FS_PIN_FILE`；
  - 实现虚拟 LUN 逻辑块 → `(物理 LBA, keyslot, DUN)` 翻译层（按选定的路线 B 或路线 A）；
  - 虚拟 LUN 对上层声明 `Mode Sense` 只读，禁止任何写入。
- **验收标准**：
  - 在物理 Windows 桌面中，磁盘管理器自动出现新的虚拟硬盘（对应 `test.vhdx`），可直接浏览内部 FAT32/NTFS 分区文件，大文件 SHA-256 校验与安卓侧原始文件 **100% 一致**。

### M7.4：启用白名单安全写入 + 防越界破坏性自测
- **目标**：依据 `UFKH.write_ranges` 开放虚拟 LUN 的受控写入，确保只有白名单内的 `.vhdx` 物理块允许落盘。
- **核心交付**：
  - 底层提交路径强制执行 4 KiB 边界拆分与 `write_ranges` 二分校验；
  - 物理 `userdata` LUN 仍保持对 Windows 全局写保护（仅允许来自虚拟 VHDX LUN 且通过白名单校验的内部写通路）。
- **验收标准**：
  - 在物理 Windows 下向虚拟 LUN 写入 500 MB 随机测试数据、卸载并重启回 Android 17；
  - Android 17 正常开机无任何 F2FS fsck 报错；再次进入 AuxiliaryOS/Windows 校验写入数据完全持久化且 SHA-256 正确；
  - 单元测试/负向测试：构造白名单边界外 `-1` / `+1` 块的写请求，100% 被驱动拦截并记录审计告警。

### M7.5：端到端无损 VHDX 实机启动 Windows 11 ARM64（无物理 ESP / 不动安卓分区）
- **目标**：制作包含完整 `EFI System Partition + Windows 11 ARM64 (预注入 dada-winufs.sys 及小米 15 驱动包)` 的 Fixed `.vhdx`（已 `F2FS_PIN_FILE`），实现全链路无损启动。
- **核心交付**：
  - VHDX 制作与 `F2FS_PIN_FILE` 固定脚本（支持在 PC 或 Android 侧一键生成并校验连续性/无洞）；
  - 虚拟盘内 BCD 配置（指向该虚拟盘自身 GPT Partition GUID，开启测试签名）。
- **验收标准**：
  - 从 Android 17 热跳转进入 AuxiliaryOS → 解锁 CE → `vhdmap` 自动识别 `.vhdx` 并在启动菜单出现该 Windows 启动项；
  - 选择该 VHDX 启动项 → `bootmgfw.efi` → `winload.efi` → `dada-winufs.sys` 无缝接管 → **直接进入 Windows 11 ARM64 桌面**（Wi-Fi、触摸、显示、声音、SSH 全正常），重启后无缝回到完好无损的 Android 17！

---

## 5. 首步行动清单（批准后立即执行）

1. **确认路线选择**：M7.3/M7.4 的虚拟 LUN 映射采用 **路线 B（AuxiliaryOS 直传 Extent Map，最快最稳，后续再按需补路线 A）**，还是直接做 **路线 A（纯消费 `UFKH` v2 + 驱动内置只读 F2FS/fscrypt/VHDX）**？
2. **确认本地 WDK Storport 环境**：核查 `environment/` 中 `storport.h` 与 ARM64 `storport.lib` 是否已就位，确保 Linux 下 `clang-18` + `lld-link-18` 能直接编出可加载的 Storport `.sys`。
3. **核查 SM8750 UFS 交接状态与 SCM Call IDs**：梳理 `AuxiliaryOS/kernel/drivers/storage/ufs/ufs-qcom/` 与 `qcom-scm/` 中的精确寄存器、SMC 函数号与 SHM Bridge 调用序列，沉淀为 `dada-winufs` 接口规范。

---

## 6. 实机验收记录（M7.1 – M7.5 全部通过，2026-12-29）

### 6.1 端到端实机里程碑结果（Xiaomi 15 `dada`, SM8750-AB, Micron 512 GB UFS 4.0 4Kn, HyperOS 4 / Android 17）

| 里程碑 | 状态 | 实机验证关键证据 |
| :--- | :---: | :--- |
| **M7.1** (`dada_winufs.sys` Boot-Start Storport) | **DONE** | 绑定 `ACPI\CLFN8750`（`Start=0`, `Group=SCSI Miniport`），完整接管 SM8750 UFS 4.0 LUN 0..5 并正常引导 Windows 11 ARM64。 |
| **M7.2** (`UFKH` v2 + ARM64 SMC HWKM v2 ICE) | **DONE** | 消费上游 64 KiB `UFKH` v2 并清零；SHM Bridge + `QCOM_SCM_ES_CONFIG_SET_ICE_KEY_V2` 成功编程全部 4 个 ICE Keyslots（`ice_mask=0xF`, `sw_mask=0xE`），对物理 `userdata` 强制写保护（`write_blocked > 0`）。 |
| **M7.3** (路线 A 只读 F2FS/fscrypt v2/VHDX 虚拟 LUN) | **DONE** | 零修改 `UFKH` v2 协议，驱动内置只读 F2FS + fscrypt v2 + VHDX 解析器，在 Bus 1 暴露 `DADA WINUFS VHDX` 虚拟 SCSI 盘。 |
| **M7.4** (`write_ranges` 写白名单 + 6 项边界自测) | **DONE** | `write_ranges=5456`（50 GiB 4Kn `/data/win11.vhdx`, `ino=861443`, `F2FS_PIN_FILE=1`）；6/6 写门禁自测通过（`F2FS_SUPERBLOCK_0=0`, `IN_RANGE_FIRST/LAST=1`, `OOB_BEFORE/AFTER/STRADDLE=0`）。 |
| **M7.5** (免分区、无物理 ESP 直接从 `/data/win11.vhdx` 启动 Win11) | **DONE** | 原生 **4Kn (`4096/4096`)** 50 GiB `/data/win11.vhdx`（内部 320 MiB FAT32 ESP + 49.67 GiB NTFS）由 AuxiliaryOS UEFI 直接引导进入完整 Windows 11 ARM64 桌面：`C:` 位于 **`Disk 6 (DADA WINUFS VHDX, 4096/4096, 50 GiB)`**，`bcdedit /enum {current}` 为 **`Xiaomi 15 Windows 11 VHDX`**，`verify_m74.ps1` 确认 `write_blocked=1` 且 6/6 白名单门禁通过，重启回 Android 17 `userdata` 完好无损。 |

### 6.2 关键踩坑与修复汇总

1. **4Kn VHDX 扇区对齐**：AuxiliaryOS `dm-9` 继承 UFS LUN 0 的 `logical_block_size = 4096`，UEFI `BlockIo` 与 GPT 解析按 4096 字节寻址；因此 `.vhdx` 必须创建为原生 **4Kn (`logical_sec=4096, physical_sec=4096, chunk_ratio=1024`)**，内部 FAT32 ESP 需 `>= 260 MiB`（实测使用 `320 MiB`）。
2. **高速镜像部署与 Defender 干扰**：Windows 11 26300 `dism /Capture-Image` 叠加 Defender 实时扫描会触发严重卡顿；改用 `wimlib-imagex 1.14.5` (`--compress=XPRESS`, 8 线程，关闭实时防护) 5 分钟抓包 `12.84 GiB`，10.8 分钟解压写入 244,548 个文件（28 GiB）至 `/data/win11.vhdx`。
3. **AuxiliaryOS 热启动下 Adreno 830 GPU TDR (`0x116 / 0xC00000B5`) 根治 (`qcdxkm8750 32.0.8750.289`)**：
   - 修复 `ResetToFence` 顺序 bug（拆出 `StopWorkerInternal(a, stopHardware)`，确保 `gpuHealthyIdle` 检查真实硬件且 `GpuStop` 持 `PlatformGpuMpssBootLockAcquire`）；
   - TDR 复位时强制 `Hardware.Fault = STATUS_IO_TIMEOUT` 走硬停路径，避免对挂死 GPU 发送 HFI `PREPARE_SLUMBER`；
   - `GpuPower(FALSE)` 无条件关断全部 12 路 GPUCC 分支时钟，清理 Android kexec 遗留时钟状态；
   - 升级 Apps RSC DRV2 `RscWriteLocked`（状态/冲突等待 + `RscWriteSync` + 超时无条件回收 TCS 槽位）；
   - kexec-safe GMU 初始化：RSCC 唤醒前置位 `FAL/FALNEXT=1`，释放 `CM3_SYSRESET=0` 前清零跨越 kexec/复位持久化的 **`REG_A8XX_GMU_GENERAL_11` (`0x1F9CB`, VRB IOVA)**、`GBIF_HALT` 与中断挂起位；
   - 硬停时清除 `GMU_PWR_COL_KEEPALIVE` / `PREEMPT_KEEPALIVE` 并对 SM8750 `sun-gx_clkctl`（`g->Registers + 0x68024`）执行 `force_off` 掉电；
   - 实测在 AuxiliaryOS 热启动高负载写入 28 GiB 及 VHDX 启动场景下稳定运行无 TDR（`Qualcomm Adreno 830 32.0.8750.289 OK`）。
