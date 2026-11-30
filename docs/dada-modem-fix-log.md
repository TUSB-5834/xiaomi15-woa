# 小米 15（`dada` / SM8750-AB）Windows 11 ARM64 基带与通话音频详细修复过程

本文档完整记录了在 **小米 15（`dada`，SM8750-AB / Snapdragon X80 5G Modem-RF / WCN7861 蓝牙）** 运行 **Windows 11 Pro ARM64 (`26300.9457`)** 平台上，从零打通 **5G NR SA 原生蜂窝上网、QTEE 长稳授权、Windows 原生 MBBCx 1.0/MBIMEx 2.0 管理、IMS VoNR/VoLTE 双向短信与通话音频、以及蓝牙耳机 A2DP/HFP 全双工通话** 的全部根因定位、修复方案、关键代码改动与实机验收结果。

---

## 1. 总体架构与仓库模块划分

本次修复涉及主仓库 `xiaomi15-woa`、驱动子仓库 `sources/woa-oneplus-ace5-pro`（`woa-dada-windows`）以及 UEFI 子仓库 `sources/uefi-sm8750-woa`，均统一维护于 `night/dada-fix` 与 `fix/dada-modem` 分支：

| 层级 | 模块 / 路径 | 职责说明 |
| --- | --- | --- |
| UEFI 固件 | `sources/uefi-sm8750-woa/.../DxeMain.c` (`r54`) | `ExitBootServices` 触发高通 SCM 清理事件，释放 UEFI 占用的 QTEE RPMB listener (`lid=8192`) |
| 基带内核驱动 | `src/dada-modem/{driver,mpss_pas,transport,ipa,qtee}.c` | MPSS/IPA PAS 加载、SMEM/SMP2P/GLINK-SMEM、`IPCRTR` (QRTR)、IPA v5.5/GSI v5.5 QMAP v5 数据面、QTEE 5.2 SMCINVOKE 桥接 |
| 原生 5G 网卡 | `src/dada-wwan/` | Windows 原生 **MBBCx 1.0 + NetAdapterCx 2.5 Raw IP** 蜂窝适配器（无模拟以太网/ARP） |
| 基带守护服务 | `src/dada-modem/{service,qtee_svc,mbim_bridge,ims_dcm_svc,wms,voice,voice_audio,phone_ipc}.c` | QTEE 只读监听与 `IPFM` 授权、RMTFS/PD-Mapper/TQFTP、MBIMEx 2.0 桥接、IMS-DCM 中继、双向中英文/UDH 长短信、`QMI_VOICE` 呼叫控制、5G 通话音频与蓝牙全双工桥接 |
| ADSP FastRPC | `src/dada-sensors/{vfs_core,transport,service}.c` | ADSP `audiopd` 静态 FastRPC 反向监听、12 MiB 远端堆、VFS 协议与 5 MiB 动态 DMA 槽 |
| 音频内核驱动 | `src/dada-audio/{audio_engine,audioreach_pkt,mic_wcd9395,i2c_cs35l43}.c`, `{wavert,bth_hfp}.cpp` | AudioReach 媒体/通话图管理、播歌通话自动恢复、`SPLITTER` Host-RX 下行分路、`SAL` Host-TX 上行混音注入、Windows 原生蓝牙 HFP SCO-Bypass WaveRT 麦克风/听筒端点 |
| 蓝牙内核驱动 | `src/dada-bluetooth/{h4.h,sco.h,bluetooth.h,driver.c}` | WCN7861 GENI SE14 H4 UART 传输、H4 `type=0x03` SCO 语音帧通道、`0x043D`/`0x0428` HCI 路径改写与 `\Device\DadaBtSco` 内核 Broker |
| 构建/签名/部署 | `tools/{build,test,sign}-dada-{modem,wwan,audio,bluetooth,sensors}.py` | Linux 原生 Clang 18 / LLD 18 交叉编译、ASan/UBSan 主机单测、本地测试签名与 Windows 11 部署脚本 |

---

## 2. 硬件契约与安全红线

- **基带与内存映射**：Snapdragon X80 MPSS（`MPSS.DE.7.0.c5-00042-PAKALA_GEN_PACK`），`modem_dtb.mdt`（PAS `0x26` @ `0x9B000000`, 512 KiB）、`modem.mdt`（PAS `0x04` @ `0x8BA00000`, 246 MiB）、`dsm_partition_1/2`（`0x84A00000`/`0x89300000` 分配至 `MSS_MSA 0x0F`）、RMTFS 4 MiB 共享内存（`<4GB` `MmNonCached`）。
- **IPC 与数据面**：SMEM `0/1`（`0xE7000`）、SMP2P `435/428`（IPCC `2/2`）、GLINK `478/479/480`（IPCC `2/0`，通道 `IPCRTR` & `DS`）；IPA v5.5（`0x03e00000`）/ GSI v5.5（`0x03e04000`）、`ipa_fws` PAS `0x0F`、`apps_smmu` SID `0x4A0`/`0x4A2`、QMAP v5。
- **严格安全红线**：
  1. **严禁向原始 Android UFS LUN 或 RPMB 执行任何写入**：`qtee_proto.c` 与 `qtee_svc.c` 双层硬拦截所有非读 RPMB 请求，SecureFS (`10`) / GPFS (`28672`) 仅从内存只读快照提供服务，EFS 写入完全隔离在 `C:\ProgramData\Dada\Modem\rw\efs\`；
  2. **不触碰冻结的 `dada_touch` / `dada_smmu` (`26.11.28.2`)**；
  3. **不向 Git 提交任何私有固件、`.mbn`/`.bin`/`.so.1`、EFS 快照、PFM 授权块或签名私钥**。

---

## 3. 分阶段问题排查与详细修复过程

### 阶段一：MPSS 拉起、IPA v5.5 5G 数据面与高吞吐零丢包优化

#### 1.1 基带拉起与基础通信（`dada_modem.sys` + `dada_modem_service.exe`）
- **实现**：在 `mpss_pas.c` 中实现 `PASSIVE_LEVEL` MPSS & IPA PAS 鉴权加载、`HYP_MEM_PROTECT_ASSIGN`、AOSS QMP 与 RPMh 投票及 waitq 感知的 `DadaScmCall4Ex`；在 `transport.c` 实现 SMEM / SMP2P / GLINK-SMEM `IPCRTR`；在 `service.c` 实现 `RMTFS (14)`、`PD-Mapper (0x40)`、`TQFTP (4096)` 与 `IPA-QMI` 握手，并支持检测到存活 MPSS（`mpssAlive=1, ipcrtrOpen=1`）时免重启热附着。
- **修复**：修复 `ipa.c` 中 `IpaPollModemTxCompletions` 未加锁读取 `rp` 的竞态问题；解决 `STATUS_IO_TIMEOUT` 导致 IPA RX 中断与 UIM AID 偏移错误。

#### 1.2 5G 高吞吐与零丢包优化（`dada_wwan v6` `26.11.29.6` + `dada_modem v34/v35`）
- **现象**：早期版本单流下行仅 `1.93 Mbps`，受限于 Windows 默认 `15.625 ms` 系统时钟节拍（吞吐天花板 ~98 Mbps）和小队列丢包。
- **修复**：
  - `dada_wwan.c`：扩容环形队列（`WWAN_RX_SLOTS=2048`、`WWAN_TX_SLOTS=512`），单次自旋锁批量出队/入队 QMAP RX 帧并合并单次 `NetRxQueueNotifyMoreReceivedPacketsAvailable`，工作线程提升至 `LOW_REALTIME_PRIORITY`，处理 TX `STATUS_DEVICE_BUSY` 重试，上报 `2.5 Gbps` 链路速率以释放 TCP 自动调优窗口；
  - `ipa.c`：扩容 GSI DMA 池（`128` modem RX / `128` modem TX / `256` RX 队列槽）、启用 `7 KB / 200 µs` QMAP v5 聚合，并加入 NAPI 风格 **`50 µs` 自适应活跃窗口轮询**（活跃期绕开 15.625 ms 节拍，空闲期 CPU 0%）；
  - `dada_modem.inf` (`v35`)：将 `ModemDaemonService` 改为立即 `StartType=2`（`AUTO_START`，去除 120 秒 `DelayedAutoStart`），配置 5s/10s/30s 崩溃自恢复。
- **实机验收结果**：1 / 4 / 8 / 12 并发下载达 `23.49 → 98.50 → 200.66 →` **`238.89 Mbps`**（`28.48 MB/s`），4 流上传 **`14.53 Mbps`**；累计收发 `737,240` RX / `198,858` TX 包（约 1.1 GB）实现 **`rxDropped = 0`、`txDropped = 0`、`gsiErrorLog = 0x0`**。

---

### 阶段二：QTEE 5.2 Smart Transmit 授权与长稳运行（根治 3 分 40 秒基带崩溃）

- **现象**：基带上线（Online）约 3 分 40 秒后必现 MPSS 致命断言：`rtsar_framework.c:3546:Smart Transmit License Check Failure Code (1, 1, 1)`，随后基带掉线。
- **根因**：
  1. UEFI 阶段注册的 QTEE RPMB listener (`lid=8192`) 在 `ExitBootServices` 时未通知 TrustZone 释放，导致 Windows OS 侧注册 `8192` 返回 `-99`；
  2. MPSS 在线后会经 QRTR `5013` (`MINK_MODEM_OPENER`, `uid=124`) 与 QRTR `1059` (`QTEELS`) 校验 Smart Transmit PFM 授权，依赖 OS 侧提供只读 RPMB (`8192`) / SecureFS (`10`) / GPFS (`28672`) 监听器和 `IPFM uid=119` 服务。
- **修复**：
  - **UEFI (`r54`, commit `f5d3dfb`)**：在 `DxeMain.c` `ExitBootServices` 后立即触发高通清理事件组 `{C1E2200D-EF9D-448B-B646-CD6E5D2783E9}`，OS 侧获取干净的 `clientEnvId=2`；
  - **内核 `qtee.c`**：实现 QTEE 5.2 `SMCINVOKE` 桥接、`SHM_BRIDGE`、`KMUTEX` 串行化持久缓冲与卸载时的 `DadaQteeCleanup()` 资源归还；
  - **用户态 `qtee_proto.c` / `qtee_svc.c`**：通过 `GUID_DEVINTERFACE_UNIFIED_ACCESS_RPMB` (`IOCTL_STORAGE_RPMB_COMMAND = 0x002D1C98`) 实现严格只读 RPMB 代理，内存只读服务 SecureFS/GPFS，冷启执行 `IPFM uid=119` 预热（`op=5` 65B、`op=6` 191B、`op=2` 416B，与 Linux 逐字节一致），并在 `qtee_proto.c` 中实现对称 4-TLV（`0x01/0x02/0x03/0x04`, 最大 `1052B`）`QTEELS (1059)` 编解码，调用 `IPFM op=4/7` 完成校验。
- **实机验收结果**：上线 25 分钟+（超过 3 分 40 秒超时阈值 5 倍以上）稳定零崩溃（`mpssAlive=1, smp2pSlaveBits=0x6`，零 `fatal`），双层只读拦截计数 `rpmbRejectedWrites=0, fsRejectedWrites=0`。

---

### 阶段三：Windows 11 原生 MBBCx 1.0 / MBIMEx 2.0 蜂窝 UI 与连接稳定性修复

- **改造**：`dada_wwan.sys` 升级至原生 **MBBCx 1.0 + NetAdapterCx 2.5 Raw IP**（`NetPacketLayer2TypeNull`，直通 Raw IPv4/IPv6 over QMAP v5，彻底移除模拟以太网与 ARP），并保留服务启动前的内核级 MBIM 兜底响应，防止 `WwanSvc` 冷启超时。
- **关键 Bug 修复（根治“无服务”、信号归零、2.5 分钟卡死与拨号中断 `0xC0040003`）**：
  1. **SMS 配置头长度偏差**：`MBIM_SMS_CONFIGURATION_INFO` 固定头从 `20B` 修正为 USB-IF MBIM 1.0 Table 10-108 精确的 **`24B`**，根治 `mbbcx.sys` 查询短信配置卡死 2.5 分钟；
  2. **RSRP/SNR 字段乱序**：按 MBIMEx 2.0 规范修正 `MBIM_RSRP_SNR_INFO` 字段顺序（`RSRP, SNR, RsrpThreshold, SnrThreshold, SystemType`），根治 `CID_SIGNAL_STATE` 后信号条瞬间跌至 `0% (-113 dBm)`；
  3. **句柄争抢与 7–30 秒卡顿**：`mbim_bridge` 改为打开独立的 `\\.\DadaModem` 句柄，不再与主线程同步 100 ms `QRTR_RX_IOCTL` 串行排队，并对状态查询实行 5 秒刷新缓存，MBIM 响应耗时降至 **`0 ms`**；
  4. **运行期 MTU 重建中断拨号**：移除 `DADA_WWAN_SET_LINK_IOCTL` 中对 `NetAdapterSetLinkLayerMtuSize` 的运行期调用，避免重建队列导致正在进行的 `MBIM_CID_CONNECT` 以 `0xC0040003` 中断；
  5. **冷开机自动入网**：新增冷开机自动 USIM provision 与 Online 切换、补齐 `MBIM_CID_EMERGENCY_MODE (24)`、`MBIMRegistrationFlagPacketServiceAutomaticAttach (0x02)`、`WDS START_NET` 5 秒超时与 `WwanSvc` 单次刷新机制。
- **实机验收结果**：Windows 11 设置与快捷面板原生显示 `China Telecom (46011) / 5G / 已连接`，无需脚本原生拨号 `ctnet`，自动获取 IPv4/默认路由/运营商 DNS。

---

### 阶段四：IMS-DCM 中继、双向中英文/长短信与 `QMI_VOICE` 通话控制面（`v36` / `v37` / `v38d`）

- **IMS-DCM 与短信/通话控制面**：
  - `ims_dcm.c` / `ims_dcm_svc.c`：实现 `IMS-DCM` (`0x302`/`0x101`) 中继，自动响应 MPSS 蜂窝 IMS PDN 建链请求，使 5G VoNR / VoLTE IMS 注册成功；
  - `wms.c` / `mbim_bridge.c`：实现 `QMI_WMS` ↔ Windows 原生 `MBIM UUID_SMS` 双向中英文短信（GSM-7 / UCS-2）及 UDH 多段长短信重组；
  - `voice.c` / `phone_ipc.c`：实现 `QMI_VOICE (svc 9)` 拨号/接听/挂断/保持/DTMF/多卡状态同步，暴露双卡命名管道 `\\.\pipe\DadaPhone` 对接独立 WinUI 3 应用 `DadaPhone`。
- **冷开机回归修复（`v38d`, commit `2811454`）**：
  - **现象**：手机冷重启后前几分钟拨打电话秒挂、发送短信超时失效。
  - **根因 1**：`ims_dcm_svc.c` 将 `DADA_IMSDCM_WIFI_DISCONNECT (0x33 = 51)` 与蜂窝 `PDP_DEACTIVATE (0x21)` 合并处理；冷开机刚拉起 5G IMS PDN 约 1 秒后收到 Wi-Fi 断开事件，误把刚建立的蜂窝 IMS PDN 拆掉，导致 VoNR/IMS 掉网。
  - **根因 2**：冷开机时 `WMS_INIT` 过早查询短信中心号码得到 `smsc=none` 后不再重试，导致发短信一直缺 SMSC。
  - **修复**：在 `ims_dcm_svc.c` 中将 `WIFI_DISCONNECT (0x33)` 拆离，不再拆毁蜂窝 IMS PDN；在 `mbim_bridge.c` 新增 `refresh_wms_smsc_if_empty()`，网络注册就绪后及发短信前若 SMSC 为空自动重新读取并同步给 `WwanSvc` 与 `DadaPhone`。
- **实机验收结果**：冷开机后秒级就绪，双向中英文及长短信、拨号/来电/挂断全部稳定工作。

---

### 阶段五：5G VoNR/VoLTE 双向通话音频（`dada_sensors` + `dada_audio` + `dada_modem v38b/v38c/v39`）

#### 5.1 ADSP `audiopd` 反向 FastRPC 加载 `.so.1` 语音算法模块（`dada_sensors 26.11.29.5`）
- **背景**：ADSP 加载 `voice-rx` / `voice-tx` AudioReach 图（含 `smecns_v2_module_fvxiii.so.1` 等语音回声消除/降噪模块）时，需要 `audiopd` 通过反向 FastRPC 向主机请求读取 `ro/vendor/dsp/adsp/*.so.1`。
- **修复 1（静态监听与远端堆）**：在 `dada_sensors` 中建立静态 `audiopd` FastRPC 反向监听并由 SCM 分配 12 MiB 远端堆，补齐 RFSA ADSP 路径别名与精确 OOB 参数错误码保留。
- **修复 2（`apps_std` 错误码语义修复，commit `01d9752`）**：
  - **根因**：`vfs_core.c` 对未实现的 `apps_std` 方法（尤其是 `id=34/35/36` `*_fd` 系列）原先返回 POSIX `ENOSYS = 38`，但在高通 AEE 错误表中 **`38` 代表 `AEE_EBUFFERTOOSMALL`**，导致 `audiopd` 误以为缓冲不够而不是接口不支持，阻断了降级路径！
  - **修复**：统一改为返回 **`DADA_VFS_EUNSUPPORTED = 20`**（高通 `AEE_EUNSUPPORTED`），同时支持前导 `./` 剥离与相对路径 `stat`，`audiopd` 立刻与 Linux `hexagonrpcd` 一致自动降级走 `fopen_with_env (19)` + `fread (4)`。
- **修复 3（动态 FastRPC DMA 扩容）**：`audiopd` 单次 `fread(fd, 213178)` 超出原先固定 64 KB FastRPC DMA 槽；将 `transport.c` / `service.c` 升级为 64 KB 起步、按需扩容至 **5 MiB (`DADA_RPC_MAX_SIZE`)**（`audiopd` 缓冲 4.5 MiB），完美容纳 208 KB–4 MB 的 `.so.1` 动态加载，并清理刷屏调试日志（`26.11.29.5`）。

#### 5.2 真通话“双方无声”修复（`dada_modem v38c`, commit `47fe077`）
- **现象**：无外呼离线 `VOICE_PROBE` 全部成功，但真机拨号后双方均无声音，日志报 `VOICE_AUDIO_START ioOk=0 st=0xc000000e`。
- **根因**：`dada_modem_service.exe` 以 `LocalSystem` 运行，其令牌中的 `SeLoadDriverPrivilege` 默认处于 **Disabled** 状态；打开 `\\.\DadaAudioDiag` 时内核 `SeSinglePrivilegeCheck` 拒绝返回 `ERROR_ACCESS_DENIED`。
- **修复**：在 `voice_audio.c` 打开 `\\.\DadaAudioDiag` 前调用 `OpenProcessToken` + `AdjustTokenPrivileges` 显式启用 `SE_LOAD_DRIVER_PRIVILEGE`（LUID `{10, 0}`）。

#### 5.3 扬声器播歌时接打电话、挂断后音乐永久无声修复（`dada_audio 26.11.30.1`, commit `26d6270`）
- **根因**：`StartVoiceSession` 切通话时清空了 `dev->RunningMask`，但 Windows `Audiosrv` 认为 WaveRT 流仍处于 `KSSTATE_RUN`，挂断后不会重新下发 `KSSTATE_RUN`，导致音乐播放永久卡死无声。
- **修复**：通话期间保留 `dev->RunningMask` 并通过 `AdvanceSilentStream` 按 48 kHz 静音节奏持续推进 WaveRT 位置与通知事件；通话结束 `StopVoiceSession` 后工作线程自动无缝重建媒体播放图并重新拉起双 CS35L43 功放。
- **实机验收结果**：双向清晰通话、听筒/免提切换、硬件静音、播歌时接打电话挂断后音乐自动恢复——**全部用户实机验收通过**！

---

### 阶段六：蓝牙耳机 A2DP 下行分路 & HFP SCO 全双工麦克风（`dada_bluetooth 26.11.30.1` + `dada_audio 26.11.30.8` + `dada_modem v40`）

#### 6.1 蓝牙 A2DP / USB 耳机接收通话下行（`dada_audio 26.11.30.2` + `dada_modem v39`）
- **方案**：在 `dada-audio` 的 `PlayBackend (0x4002)` 中实现 `DadaArBuildGraphOpenPlayBackendWithTap`：在 `0x6010 (LOG_BE)` 与 `0x6011 (I2S_SINK)` 之间插入 **`MODULE_ID_SPLITTER (0x07001011, miid=0x6012)`**——`out1=1` 继续接 `0x6011` 保留硬件 VFR/CTRL 定时主控，`out2=3` 分流至 `SG 0x4003 (RD_SH_MEM_EP 0x6024)` 写入 64 KB `VoiceRxRing`；在 `DADA_VOICE_ROUTE_HOST_PCM (2)` 路由下硬件静音双 CS35L43 功放，新增特权 IOCTL `DADA_AUDIO_VOICE_RX_READ_IOCTL (0x00222414)` 由 `dada_modem_service` 经 `winmm` 6 槽 20 ms 低延迟桥接至系统默认外部输出设备（如 `ROSE Ceramics X`）。
- **实机验收结果**：蓝牙耳机接听通话下行清晰流畅，通话中切换免提/听筒/静音正常联动（用户实机验收通过）。

#### 6.2 Windows 11 识别不到蓝牙耳机麦克风的根因与 SCO-over-HCI 完整打通
- **根因定位**：
  1. Windows 串口蓝牙框架 `BTHMINI` 的 `BTHX_HCI_PACKET_TYPE` 仅定义 Command (`0x01`) / ACL (`0x02`) / Event (`0x04`)，不包含 SCO (`0x03`)；`dada-bluetooth` 声明了 `ScoSupportHCIBypass`，`BthHFEnum` 已正常枚举 `ROSE Ceramics X Hands-Free AG` 并暴露 `GUID_DEVINTERFACE_BLUETOOTH_HFP_SCO_HCIBYPASS`（`\scohcibypass`），但原音频驱动未对接该接口；
  2. 原 `dada-bluetooth` 的 `h4.h` 未支持 `type=0x03` SCO 帧（收到即触发 `STATUS_DEVICE_PROTOCOL_ERROR`），且 `BthPort` 在 `ScoSupportHCIBypass` 模式下下发 `HCI_Enhanced_Setup_Synchronous_Connection (0x043D)` 时会填 `Input/Output_Data_Path = 0x01`（旁路 PCM/SLIMbus）。
- **底层实现（`dada_bluetooth 26.11.30.1`）**：
  - [h4.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa/sources/woa-oneplus-ace5-pro/src/dada-bluetooth/h4.h)：新增 `case 3: header = 4;` 解析 `[0x03, handle_lo, handle_hi, len, payload[len]]`；
  - [sco.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa/sources/woa-oneplus-ace5-pro/src/dada-bluetooth/sco.h) & [driver.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa/sources/woa-oneplus-ace5-pro/src/dada-bluetooth/driver.c)：
    - 在 HCI TX 路径拦截 `0x043D` / `0x043E`（以及兼容升级 `0x0428 → 0x043D` 并在 `evt 0x0F` 回译 opcode），将 `Input/Output_Data_Path` 与 `Transport_Unit_Size` 改写为 **`0x00` (HCI UART)**，CVSD 空中编码由 WCN7861 硬件实时转码为 8 kHz 16-bit 线性 PCM（零软件编解码开销）；
    - 在 HCI RX 路径监听 `evt 0x2C (Synchronous_Connection_Complete)` / `evt 0x05 (Disconnection_Complete)`，过滤 `evt 0x13 (Number_Of_Completed_Packets)` 中的 SCO handle 避免干扰 `BthPort` 流控；
    - 新增控制设备 `\Device\DadaBtSco`（`GET_STATUS` / `READ_RX` / `WRITE_TX` / `SET_CONFIG`）与 16 KB RX 环形缓冲、32 槽非分页 TX 队列（与 IBS 休眠唤醒联动）。
- **Windows 原生 HFP 音频端点（`dada_audio` [bth_hfp.cpp](file:///home/night/AI/Codex/WOA/xiaomi15-woa/sources/woa-oneplus-ace5-pro/src/dada-audio/bth_hfp.cpp)）**：
  - 监听 `GUID_DEVINTERFACE_BLUETOOTH_HFP_SCO_HCIBYPASS`（过滤 `0000111e` 蓝牙耳机），使用 **`KMUTEX` + 不依赖 Special Kernel APC 的 `IoAllocateIrp`/`IoCompletionRoutine`**（彻底规避此前调试版中 `FAST_MUTEX` 抬高至 `APC_LEVEL` 与 `IoBuildDeviceIoControlRequest` 的 APC 死锁）；
  - 发送 `INDICATE_AUDIO_DEVICE_CAPABILITIES (Supports16kHz=FALSE)`、`GET_DESCRIPTOR2`（缓冲扩至 256 WCHAR 修复 `@System32\drivers\bthhfenum.sys,#2;...` 间接名截断）、`GET_CONNECTION_STATUS_UPDATE` 异步监听（连接变化触发 `KSEVENT_PINCAPS_JACKINFOCHANGE`），动态注册 PortCls HFP Speaker & Mic WaveRT 端点；
  - 修复 `AllocateAudioBuffer` / `AllocateBufferWithNotification` 向下对齐至 16 B（1 ms）避免返回 `actual > req` 被 `Audiosrv` 拒收；
  - 优化 HFP SCO 音频泵：1:1 锁定 WCN7861 7.5 ms（120 B）硬件 RX 包节奏避免静音填充咔哒声，TX 侧按 `KeQueryInterruptTime()` 精确 16,000 B/s 节拍发送。
- **实机验证结果（已实测通过）**：
  - `BthPort` 发送 `0x043D (DataPath=0x01)` → 驱动改写为 `0x00` → WCN7861 与 `ROSE Ceramics X` 成功建立 eSCO（`linkType=2, airMode=2 CVSD, rxLen=60, txLen=60`）；
  - Windows 11 原生识别 **`耳麦 (ROSE Ceramics X Hands-Free)`** 与 **`耳机 (ROSE Ceramics X Hands-Free)`**；
  - 通过 Windows 原生 `waveInOpen`/`waveInStart` 实录 1 秒蓝牙耳机麦克风音频，成功采集 `16,000` 字节真实环境语音采样（累计 `2,402` 个 H4 `0x03` SCO 包，`good=2402, bad=0`，TX `118,160` 字节正常收发）。

#### 6.3 5G 通话上行 Host-TX 混音注入与蓝牙全双工实机验收（`dada_audio 26.11.30.10` + `dada_modem v42` + `dada_bluetooth 26.11.30.2`，已实机验收）
- **AudioReach 上行注入与机身麦彻底硬件切断（`audioreach_pkt.c` / `audio_engine.c` / `mic_wcd9395.c`）**：
  - 经分析 `voice-tx/connections.bin`，`0x60C0 (CODEC_DMA_SOURCE)` 带有两条连往 `0x4199` 和 `0x41B0` 的 VFR/同步 CTRL 链路，不可移除；
  - 新增 `DadaArBuildGraphOpenCapBackendWithHostTx`：在 `SG 0x4009` 内插入 **`MODULE_ID_SAL (0x07001010, miid=0x6092)`**（`PARAM_ID_SAL_OUTPUT_CFG = 16`, `PARAM_ID_SAL_LIMITER_ENABLE = 1`），`in1=2` 接 `0x60C0` 保持硬件 VFR/CTRL 定时，`in2=4` 接 `SG 0x4001 (WR_SH_MEM_EP 0x6001..0x6006)`，`out=1` 接 `0x6091 → voice-tx 0x43AF:2`；
  - 加固 `DadaMicSetMute()`：在 `DADA_VOICE_ROUTE_HOST_DUPLEX (3)` 蓝牙全双工模式下，除写 `0x0400/0x0480 = 0x34`（PGA 静音）外，同步断开 `TX SMIC MUX (0x0100/0x0108 = 0x00)` 并将 `DEC0/DEC1` 数字增益降至 `-84 dB`（`0x040C/0x048C = 0xAC`），确保零机身麦漏音同时保持 SoundWire/TX 时钟与 VFR 存活；切回免提/听筒时即时恢复机身麦。
- **实机暴露的两处关键缺陷与根治**：
  1. **通话起呼路由被误压为 `EARPIECE (0)`**：`voice_audio_proto.c` 的 `DadaVoiceAudioPackStartReq()` 曾仅区分 `SPEAKER`/`EARPIECE`，丢弃了 `HOST_PCM (2)` 与 `HOST_DUPLEX (3)`；已修复为完整保留 4 种路由并在 `dada_modem_test.c` 增加回归单测，离线双工探针实测 `VOICE_PROBE_DUPLEX ioOk=1 st=0x00000000 route=3 persist=5 spf=1`；
  2. **通话 2 秒后蓝牙掉线（Code 43 / `CM_PROB_FAILED_POST_START`）**：原 `bth_hfp.cpp` 按 4 ms 定时发送非对齐长度片（`64 B/74 B`），导致 `dada_bluetooth` 切出零碎尾包（如 `14 B`）并以 2×–3× 速率无流控灌入 WCN7861 引发 TX 卡死超时；已在 `bth_hfp.cpp`（`26.11.30.9+`）和 `dada-bluetooth`（`26.11.30.2`）双重加固——等待首个 WCN7861 SCO RX 包确认 eSCO 链路就绪后，将 SCO TX 严格 1:1 锁定到 WCN7861 的 7.5 ms 硬件 RX 节拍按定长整包（`60 B` 整数倍）发送，并在 `dada-bluetooth` 中捕获 `HCI_Read_Buffer_Size (0x1005)`、SCO 活跃期间禁止 IBS 休眠、补充持久化 Fault 诊断快照。
- **实机验证结果（已实测全通）**：
  - 10 秒离线全双工压测全绿：`rxPkt=1422 good=1422 bad=0 rxDrop=0`，`txPkt=2710 txBytes=162600`（严格 `60.00 B/包`，零零碎包、零掉线）；
  - 真机 5G VoNR 蓝牙全双工通话实测通过：蓝牙耳机清晰收听对方、对方清晰听到蓝牙耳机麦克风且机身麦无漏音，蓝牙全程稳态不断连（65+ 秒实测 `rxPkt=10089 good=10089 bad=0 rxDrop=0`，ADSP `WR_SH_MEM_EP -> SAL` 零错误完成 `12,529,920 B`），挂断自动恢复 A2DP 立体声。

---

## 4. 验证状态汇总

| 功能模块 | 主机 ASan/UBSan 单测 | 实机验证状态 |
| --- | --- | --- |
| 5G NR SA 数据面 & IPA v5.5 / QMAP v5 | 通过 | **已验收**（238.89 Mbps / 0 丢包） |
| QTEE 5.2 Smart Transmit 授权 & UEFI `r54` | 通过 | **已验收**（25+ 分钟零断言，双层只读） |
| Win11 原生 MBBCx 1.0 / MBIMEx 2.0 & 双卡 | 通过 | **已验收**（原生 5G UI/信号/拨号正常） |
| IMS-DCM & `QMI_WMS` 双向中英文/UDH 长短信 | 通过 | **已验收**（含冷开机修复 `v38d`） |
| `QMI_VOICE` 控制面 & 5G VoNR/VoLTE 双向通话音频 | 通过 | **已验收**（听筒/免提/静音/播歌恢复全通） |
| 蓝牙耳机 A2DP 下行通话音频 | 通过 | **已验收**（`ROSE Ceramics X` 实测通过） |
| WCN7861 H4 `0x03` SCO & Win11 蓝牙 HFP 麦克风识别/录音 | 通过 | **已验收**（原生识别 + 10 秒全双工压测零坏包零掉线） |
| 5G 通话上行 `SAL` Host-TX 蓝牙全双工联动（`26.11.30.10` + `v42`） | 通过 | **已验收**（蓝牙听 + 蓝牙麦说话 + 机身麦硬件切断 + 挂断恢复 A2DP 全通） |

---

## 5. 主机单测与构建命令参考

```bash
# 1. 基带协议栈 ASan/UBSan 单测
clang-18 -std=c17 -Wall -Wextra -Werror -fsanitize=address,undefined \
  sources/woa-oneplus-ace5-pro/src/dada-modem/{proto,qtee_proto,ims_dcm,wms,voice,phone_ipc_proto,voice_audio_proto,mbim}.c \
  sources/woa-oneplus-ace5-pro/src/dada-modem/tests/dada_modem_test.c -o /tmp/dada-modem-test && /tmp/dada-modem-test

# 2. 音频 AudioReach/Voice 图与 SAL/SPLITTER ASan/UBSan 单测
clang-18 -std=c17 -Wall -Wextra -Werror -fsanitize=address,undefined \
  sources/woa-oneplus-ace5-pro/src/dada-audio/audioreach_pkt.c \
  sources/woa-oneplus-ace5-pro/src/dada-audio/tests/dada_audio_test.c -o /tmp/dada-audio-test && /tmp/dada-audio-test

# 3. 蓝牙 H4/SCO/IBS/NVM ASan/UBSan 单测
clang-18 -std=c17 -Wall -Wextra -Werror -fsanitize=address,undefined \
  sources/woa-oneplus-ace5-pro/src/dada-bluetooth/tests/protocol_test.c -o /tmp/dada-bt-protocol-test && /tmp/dada-bt-protocol-test

# 4. ARM64 交叉构建
python3 tools/build-dada-modem.py --kit "<WDK-10>" --output artifacts/dada-modem-build
python3 tools/build-dada-audio.py --kit "<WDK-10>" --output artifacts/dada-audio-build
python3 tools/build-dada-bluetooth.py --kit "<WDK-10>" --output artifacts/dada-bluetooth-build
```
