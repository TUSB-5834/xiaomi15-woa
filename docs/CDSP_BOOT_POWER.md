# 小米 15 CDSP 启动与电源资源

适用设备为小米 15 `dada`。板级数据来自运行 Android 时导出的 DTB，SHA-256 为 `ce1dc5696c76263c59cd6b0bd49df66c6f7e3683b497bdbb3cc9dafb1e37d742`。下述供应商调用顺序取自 OnePlusOSS 固定提交 `187434be26bc0b2b66c327173115cd53fc6a8ea5`。小米固件的装载布局由项目内 `tools/prepare-dada-cdsp-package.py` 按本机 MDT 计算。

## R59 实机观察

2026-11-28 通过 USB 临时 `fastboot boot` 启动内置 Windows 11 Pro 26300.9457（内核 26100.9457）。UEFI 提交为 `4733e81151ab0070b561c56b4acdab6a6f303f10`，启动镜像 SHA-256 为 `5d1a6e52b8123d2836dab3c6e07b2ff28506e777e79f72114ea0c25d15ffa1eb`。CDSP 采样驱动提交为 `239c961e7c2d3409d1f19b64dda5b0b80bda1a10`，已签名 SYS 的 SHA-256 为 `d31c3bd345803ff570632e569e629d5959bf56c02ad9f4a122210d601f3f14c4`。PnP 将 `oem16.inf` 绑定到 `ACPI\DADN8750\0`，问题码为 0。

首个异常出现在读取 SMEM 入站项 94 时。驱动找到了大小为 `0x20000` 的 APSS/CDSP 私有分区，查找该项返回 `0xc0000225`（`STATUS_NOT_FOUND`）。按驱动时间戳，七次独立读取距首读分别为 0、1.013、2.024、5.026、10.040、20.051、209.238 秒，均得到相同结果。Android 早先读取的 `32300000.remoteproc-cdsp` 为 `running`，固件名是 `cdsp.mdt`。Windows 的安全固件认证、GLINK 握手、FastRPC 回包及 NPU 推理均待实测。

证据根目录为 `G:\dada-woa-media\gpu-npu-dada-20261128\`。启动记录为 `desktop-ssh\r59-desktop-boot.json`，Windows 原始数据为 `desktop-ssh\r59-results\cdsp-samples.json`（SHA-256 `9f1834e6ebee848390c8d8143e6dc751c77509b9e78c2b99252793e5ac18aa9e`），Android 原始记录为 `hardware\android-cdsp-state.txt`。公开源码指纹存于 `cdsp-power-sources.json`。

## 板级供电、XO 与互联

`/soc/remoteproc-cdsp@32300000` 将每一路调压器的启动请求设为工作级别 384、负载 100000 µA。下表的 command-db 名取自各供电父节点自身的 `qcom,resource-name` 属性。

| CDSP 供电名 | Linux 调压器 | RPMh ARC 资源 |
| --- | --- | --- |
| `cx` | `pm_v6j_s1_level` | `cx.lvl` |
| `mx` | `pm_v8i_s6_level` | `mxc.lvl` |
| `nsp` | `pm_v8g_s7_level` | `nsp.lvl` |

供应商驱动分别读取每个 ARC 的小端 16 位级别表，去除末尾补零，按消费者请求的下限选择可用级别。实际发送给 RPMh 的是该级别的索引。三个调压器的 `qcom,set` 均为 3，提供程序分别聚合各用户的活动和睡眠投票。XO 位于 Apps RSC DRV2 的 `clock-controller` 索引 0，SM8750 将它映射到 `pineapple_bi_tcxo`，其父时钟 `xo_pad` 使用 `xo.lvl`。[调压器映射](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/regulator/rpmh-regulator.c#L1450) · [时钟索引和父时钟](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/clk/qcom/clk-rpmh.c#L828)

| Android ICC 路径 | HLOS 节点顺序 | 对应 BCM |
| --- | --- | --- |
| `rproc_ddr`，25 → 513 | `qnm_nsp → qns_nsp_gemnoc → qnm_nsp_gemnoc → qns_llcc → llcc_mc → ebi` | `CO0`（前两站）、`SH1`、`SH0`、末站 `ACV/MC0` |
| `crypto_ddr`，41 → 513 | `qxm_crypto → qns_a2noc_snoc → qnm_aggre2_noc → qns_gemnoc_sf → qnm_snoc_sf → qns_llcc → llcc_mc → ebi` | `CE0`、`SN3`、`SN0`、`SH1`、`SH0`、末站 `ACV/MC0` |

两条路径的 `llcc_mc` 以及第二条路径的 `qns_a2noc_snoc` 均未直接挂 HLOS BCM。Linux 结合共享节点上各用户的请求与每个 BCM 的 command-db 参数计算投票，按虚拟时钟域 VCD 分批提交。BCM 附加数据的 8 字节依次为小端 32 位 unit、小端 16 位 width、8 位 VCD 和 8 位保留字段。[Sun 节点和 BCM](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/interconnect/qcom/sun.c#L2567) · [BCM 字段](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/interconnect/qcom/icc-rpmh.h#L51) · [共享投票和提交](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/interconnect/qcom/bcm-voter.c#L96)

## 供应商启动顺序与 Windows 接口

1. `adsp_load` 请求 `crypto_ddr` 满额带宽，准备 DTB 元数据和段，随后撤销该路径的投票。小米 DTB 固件 PAS ID 为 37，地址为 `0x9eb00000`，保留大小 `0x80000`，本机 MDT 所需 PAS 长度为 `0x8000`。[装载逻辑](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5_pas.c#L648) · [crypto 带宽辅助函数](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5.h#L54)
2. `qcom_q6v5_prepare` 请求 `rproc_ddr` 满额带宽，随后通过 AOSS QMP 将 `cdsp` 的 `load_state` 设为 `on`。首次启动时，Sun CDSP 对设备树第 3 个内存区域 Global_SYNC 调用 SCM 共享操作。供应商代码给出的初始所有者为 HLOS（VMID 3），目标为 HLOS 和 CDSP（VMID 30），各有读写权限。小米板预留 `0x82600000+0x100000`。共享成功后驱动会记住该状态，共享模式的清理函数直接返回。Windows 启动时该区域的实际所有权仍待平台确认。[QMP 与 rproc_ddr](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5.c#L209) · [区域共享](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5_pas.c#L754) · [Sun CDSP 配置](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5_pas.c#L2378)
3. `adsp_start` 启用板上的 XO 和三路供电，再次请求 `crypto_ddr` 带宽，先认证 DTB，再准备并认证主固件（PAS 18，基址 `0x9d200000`，长度 `0x1900000`）。正常超时配置下等待 ready 中断最多 5 秒。函数退出时撤销 `crypto_ddr` 投票。handover 中断负责释放临时供电、时钟及 `rproc_ddr` 投票。[认证与等待](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5_pas.c#L828) · [handover](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/187434be26bc0b2b66c327173115cd53fc6a8ea5/drivers/remoteproc/qcom_q6v5.c#L576)

R59 ACPI 的 `DSPC._CRS` 提供 SMEM、TCSR 互斥锁和 Apps IPCC。当前 `src/dada-cpupwr/scmi.c` 的 SCMI PERF 服务仅处理 CPU 域 0/1。 `src/platform/lock.h` 的命名事件负责 Apps RSC 与 SMMU 寄存器互斥，各驱动的工作级别与带宽需求仍需要集中聚合和撤票。现有 `src/dada-sensors/adsp_pas.c` 中的时钟、电源和消息代码为 LPASS 专用。Windows 侧接下来可分别核验共享资源提供程序、Global_SYNC 所有权交接和通过 Qualcomm PAS 认证的启动路径。

## Android 只读采集

在已开启 USB 调试并允许 root 的小米 15 上运行，输出目录须为新目录。Windows PowerShell 在能访问 WSL 项目和 `adb` 的电脑上可执行以下命令。

```powershell
$collector = '\\wsl.localhost\WoA-Dev\home\woa\woa\xiaomi15-woa\tools\collect-dada-cdsp-power.py'
python $collector --serial '<ADB_SERIAL>' --output 'G:\dada-woa-media\gpu-npu-dada-20261128\android-cdsp-power'
```

采集器将脚本通过 ADB 标准输入传入，仅查询 Android 已提供的远端处理器、command-db、调压器、时钟、互联、相关中断和内核消息。主机目录中的 `android.txt` 保存过滤后的原始输出，`power.json` 提供 ARC 索引、BCM 参数、ICC 汇总、缺失项和原始数据哈希。已完成 handover 的 Android 系统可能显示 CDSP 临时带宽投票为零。该时点的数据只反映当前消费者和聚合状态；启动瞬间的实际投票顺序仍需要启动期证据。

## 2026-11-28 Android 上电对照

同一台小米 15 在 Android 运行 517 秒时，用私有挂载命名空间中的只读 debugfs 取得全部 12 个 command-db 资源及 11 个互联节点。原始记录位于证据根目录的 `android-cdsp-power-r59h-debugfs/android.txt`，SHA-256 为 `2a911b8e219a074f13fb361644fa466020d3f76f0a480c39e91d440897f6593b`。`power.json` 保存每个资源的原始地址、附加字节、解码和各节点快照。

| 项目 | 实测 |
| --- | --- |
| Android 启动 | `3.350503 s` 报告 CDSP online，`3.475690 s` 报告已打开 CDSP 的 FastRPC rpmsg 通道 |
| 三路 ARC | `cx.lvl`、`mxc.lvl`、`nsp.lvl` 的 384 均映射到索引 7。活动快照内 CDSP 自身的三个调压器消费者引用数均为 0，CX 整体仍有 3 个用户 |
| XO | `bi_tcxo` 为 19.2 MHz，CDSP 的连接名为 `xo` |
| 启动后的带宽 | 两条路径上 CDSP 自身的带宽请求均为 0，`ebi` 的全系统汇总平均/峰值仍为 6160032/6220000 kB/s |
| Global_SYNC | 本次 Android 快照未提供该区域的 VMID 所有权 |

## Windows 驱动内的固件准备实验

FastRPC 驱动 `26.11.28.2` 新增按需调用的 `DADA_CDSP_PREPARE_IMAGES`。它从已绑定驱动自己的 Driver Store 目录读取 `CDSP\cdsp_dtb.mdt`、`CDSP\cdsp.mdt` 及各有效 LOAD 段，在普通分页内存中构造重定位后的映像。该路径先校验固定小米版 MDT 的 SHA-256，再校验包含 BSS 和间隙的整份映像，返回失败的阶段和分段索引。请求结束时释放缓冲区。原有传输和 peer 状态接口继续独立工作。

| 映像 | PAS ID | MDT 字节 | 映像字节 | LOAD 段 | 复制的字节 | 段内 BSS 字节 | 整份映像 SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CDSP DTB | 37 | 4044 | 32768 | 1 | 29916 | 0 | `caf953858e8a80aabe37e328c2645d3155c7741e046c2a9584b59d65d749767d` |
| CDSP | 18 | 5084 | 26214400 | 14 | 3826309 | 21568891 | `6584cc5c3fbc3d9f1347833544869139acc9dd7fe5aa1f2ff06fa5734a1f64c0` |

驱动提交为 `b18d1644063e7cce6fff5a7441927d1245f80e38`。这两个完整映像已在主机模拟中用真实小米文件重建，另通过十种文件错误、分配失败和调用层级用例。构建时从对应 Windows 磁盘映像提取内核、CNG 和 WDF 装载器，逐一匹配了驱动的全部 62 个导入。签名包路径为 `G:\dada-woa-media\gpu-npu-dada-20261128\cdsp-firmware-stage-r59h`。已核验 CAT 的 22 个 SHA-256 成员、20 个固件文件的内容，以及各文件的 Driver Store 源、目标子目录。已签名 SYS 的 SHA-256 为 `e7dc55e1186ab7f2aa8a558669167e82a7c1d3ad16984b7c975646fd9ee4cb1b`，CAT 为 `8c9382944a3a5a6fba22e2b82a1b5a0467f418b09557e3226c14d6ae73aa1213`。完整记录见包目录的 `validated.json`、`imports.json` 和 `host-tests.log`。

把包目录复制到手机 Windows 后，在该目录的管理员 PowerShell 中执行。成功回执应同时满足 `status = 0x00000000`、`stage = complete`、`completedImages = 2`，且两个哈希与上表一致。固件准备成功后，后续仍需单独观察硬件资源投票、安全认证完成及 Windows 下的 FastRPC 回包。

```powershell
pnputil /add-driver .\package\dada_cdsp.inf /install
.\test-dada-cdsp-firmware.ps1 -ResultPath .\firmware.json
```

## 2026-11-29 完整 CDSP PAS 启动、Stage-1 分页 IOMMU 与 MCDM 实机验收（`26.11.29.6`）

### 实机验证闭环

在小米 15（`dada` / SM8750-AB）Windows 11 ARM64（`26300.9457`，内核 `26100.9457`）上完成从冷启动 PAS 认证到 MCDM 计算加速器的全链路实机验证：

| 验证阶段 | 实机结果 |
| --- | --- |
| DriverStore 固件重建 (`DADA_CDSP_PREPARE_IMAGES`) | `StageStatus=0x0`，`Completed=2`，DTB（PAS 37，`0x8000`）与 CDSP（PAS 18，`0x1900000`）重定位整份映像 SHA-256 均与主机预期一致 |
| `Global_SYNC` + QMP + RPMh + PAS 启动 (`dada-cdsp-pas.c`) | `Global_SYNC` (`0x82600000+0x100000`) `HYP_MEM_PROTECT_ASSIGN` `{HLOS(3), CDSP(30)}` RW 返回 `0`；AOSS QMP `load_state=cdsp on`、ARC `xo/cx/mxc/nsp`（`>=384` → 索引 7）、BCM `CO0/CE0/SN3/SN0/SH1/SH0/MC0` 均返回 `0`；`cdsp_dtb`（PAS 37 → `0x9EB00000`）与 `cdsp`（PAS 18 → `0x9D200000`）`PAS_INIT`/`PAS_MEM_SETUP`/WC 装载+解除映射/`PAS_AUTH_AND_RESET` 全通过 |
| SMP2P + GLINK `fastrpcglink-apps-dsp` | CDSP 创建入站项 94（`Version=1`）后等待 APSS 分配出站项 432 并触发 IPCC 信号 2；在 `PAS_AUTH_AND_RESET` 后立即执行 `NpuLinkStart` 即可完成握手，`PeerState=0x06`（`ready \| handover`，无 `fatal`），GLINK `VersionReady=1`、`Acked=1`、`Rcid=3` |
| Apps SMMU 独立 Stage-1 分页 IOMMU | 经与 `dada_touch` 共享的平台锁 `PlatformLockAcquire(&guard, TRUE)` 扫描全部 128 个 Context Bank，分配独立 Bank 4（`IommuBank=4`、`PagedMemory=1`），开启 `1.75 GiB` IOVA 窗口（`0x70000000`）与 `~13.8 GiB` 分页系统内存预算 |
| FastRPC 内核 PD 与 Hexagon V79 User-PD | `QCOM_NPU_ATTACH`、`QCOM_NPU_INVOKE` 往返通过；装载原厂 `fastrpc_shell_unsigned_3` 创建无签名 User-PD（`QCOM_NPU_CREATE`）、分配并映射 1 MiB 分页共享 DMA 缓冲（`QCOM_NPU_SHARED_ALLOCATE` / `QCOM_NPU_MAP_SHARED`）全部成功（`Flags=0xdf`、`Requests=6`、`Responses=6`） |
| MCDM `ComputeAccelerator` (`dada_npu_mcdm`) | `dxgkrnl!DpiAddDevice` 对 `ROOT` 枚举 MCDM 设备检查 `DevicePropertyCompatibleIDs`（枚举 2）是否包含 `MCDMTestDevice`（测试签名模式下）；使用 `/hardwareid ROOT\DADANPU /compatibleid MCDMTestDevice` 创建 `ROOT\DEVGEN\DADAHEXAGON` 后，`dada_npu_mcdm` `26.11.29.6` 以 `CM_PROB_NONE` 启动并注册到 `dxgkrnl` / `GPU Adapter Memory` |
| 自动拉起（`NpuEnter`） | `dada_cdsp` `26.11.29.6` 在 `EvtDeviceD0Entry` 自动执行 CDSP 启动与快路径恢复，无需手动触发 `DADA_CDSP_BOOT`；支持 `ACPI\DADN8750` 与 `ROOT\DADACDSP` 双绑定 |

### 构建、签名与部署命令

```bash
# 1. 构建 ARM64 驱动与 CLI 工具（需提供本地 WDK 与 ntoskrnl.exe 导出源）
python3 tools/build-dada-accelerators.py --kit "$WDK" --kernel "$NTOSKRNL" --output artifacts/npu/fastrpc fastrpc
python3 tools/build-dada-accelerators.py --kit "$WDK" --kernel "$NTOSKRNL" --fastrpc-import artifacts/npu/fastrpc/dada_cdsp.lib --output artifacts/npu/mcdm mcdm
python3 tools/build-dada-accelerators.py --kit "$WDK" --output artifacts/npu/tool cdsp-tool

# 2. 暂存原厂 20 个 CDSP 分段固件并本地测试签名（固件与私钥不入 Git）
python3 tools/prepare-dada-cdsp-package.py --hardware "$HW_DIR" --dtb "$LIVE_DTB" --build artifacts/npu/fastrpc --output artifacts/npu/cdsp-staged
python3 tools/sign-dada-npu.py --package-dir artifacts/npu/cdsp-staged/package --name dada_cdsp --output artifacts/npu/cdsp-signed
python3 tools/sign-dada-npu.py --package-dir artifacts/npu/mcdm --name dada_npu_mcdm --output artifacts/npu/mcdm-signed
```

```powershell
# Windows 11 ARM64 管理员 PowerShell 安装与验证
.\install-npu.ps1 -Incoming C:\Dada\incoming\npu
.\DadaCdspTool.exe status
.\DadaCdspTool.exe rpc
.\DadaCdspTool.exe userpd
```
