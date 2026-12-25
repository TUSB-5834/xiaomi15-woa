# KMD 原生多 VidPn 虚拟 DisplayPort 显示器（方案 B）实现与验证记录

- **日期**：2026-12-14
- **平台**：Xiaomi 15 (`dada`, SM8750 / Adreno 830 / Iris VPU35)，Windows 11 ARM64 `26300.9974`
- **驱动版本**：`qcdxkm8750.sys` **`32.0.8750.211` → `32.0.8750.212`**
- **配套工具**：`C:\Dada\M3\vulkan\QcdxVirtDisp.exe`（[qcdx_vdisp_ctl.c](../tools/qcdx_m3/qcdx_vdisp_ctl.c)）

---

## 1. 背景与方案选择

### 1.1 为什么 Sunshine 自带虚拟显示器（ZakoVDD）不能直接用？
检查设备端 Sunshine 自带虚拟显示器驱动 `C:\Users\night\Desktop\Sunshine\scripts\driver\latest\ZakoVDD.inf` 与 `ZakoVDD.dll`：
- INF 仅声明 `[Standard.NTamd64]`；
- `ZakoVDD.dll` 为纯 x64 PE (`Machine = 0x8664`)；
- Windows 11 ARM64 上 UMDF2 宿主进程 `WUDFHost.exe` 为原生 ARM64，无法加载 x64 UMDF IddCx 驱动。

### 1.2 为什么选择方案 B（KMD 原生多 VidPn `Target 1` 虚拟 DisplayPort）？
相比独立 ARM64 IddCx 驱动（方案 A）：
1. **单适配器零跨卡拷贝**：`\\.\DISPLAY1` 与 `\\.\DISPLAY2` 同挂在 `Qualcomm Adreno 830 KMD Prototype (QCOM PnP)` 同一 DXGI 适配器上，Sunshine WGC/DDA 采集与 Iris VPU35 硬件编码零 CrossAdapter 拷贝开销；
2. **80% 复用给未来物理外接屏**：直接把 KMD 升级为多 `VidPnSource` / 多 `ChildTarget` 架构（`Source 0/Target 0` = 内屏 OLED，`Source 1/Target 1` = 外部 DisplayPort），未来接入 USB-C DP Alt Mode 时无需重做 WDDM 多屏骨架；
3. **开机零风险**：`Target 1` 启动默认 `Connected = FALSE`，不主动插屏时不占用额外 VRAM 也不产生 VSync 唤醒；
4. **物理 OLED 自动熄屏**：切到“仅第二屏”时可直接在 KMD 内下发 MIPI DCS `0x28`（Display Off），不断开 `mmcx`/GPU/Iris VPU 供电，同时支持切回内屏或热拔出时无闪烁恢复亮度、120Hz 与 HDR10 DSPP LUT。

---

## 2. 架构与核心改动

### 2.1 WDDM 多 VidPn 骨架与 CrossAdapter / Segment 2 隔离
- [qcdx_miniport.c](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c)：
  - 读取注册表 `EnableVirtualDisplay`（默认 `1`，见 [qcdxkm8750.inf](../sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf)）；
  - 开启时上报 `NumberOfVideoPresentSources = 2`、`NumberOfChildren = 2`，`VirtDisplay.Connected` 默认 `FALSE`；
  - `SetPowerState` 干净处理 `ChildUid == 1`（返回 `STATUS_SUCCESS`）。
- [qcdx_adapter_info.c](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter_info.c)：
  - `QcdxStandardAllocation` (`SHAREDPRIMARYSURFACE`) 允许 `VidPnSourceId < NumVidPnSources`。
- [qcdx_memory.c](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_memory.c)：
  - 为 `CrossAdapter` 标志位（`FlagsWddm2.Value & (1u << 25)`）强制走 Segment 2 并满足 `>= 64 KiB` 对齐；
  - 将 `Target 1` 虚拟屏主表面优先放进 Segment 2（`PreferredSegment.SegmentId0 = 2, SegmentId1 = 1, SupportedRead/Write = 3`），避免挤占内屏/游戏 256 MiB Segment 1 VRAM。

### 2.2 Target 1 虚拟 DisplayPort、EDID 1.4 + HDR10 与独立软件 VSync
- [qcdx_display.c](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_display.c)：
  - **256 字节动态 EDID 1.4 + CTA-861-G HDR10/BT.2020 生成器** (`QcdxBuildVirtEdid`)：
    - 厂商/型号标识：`QVD8750` / `"Dada Virtual"`（27 寸 60×34 cm）；
    - 内置 12 档常用分辨率刷新率：`1920×1080`、`2560×1440`、`2560×1600`、`2670×1200`、`3840×2160`、`1280×720` × `120Hz / 60Hz`；
    - 支持通过 Escape 注入任意自定义首选模式（`640..4096 × 480..2160 @ 30..144Hz`），热插拔时自动写入 EDID Preferred DTD 并在 `RecommendMonitorModes` 标为 Preferred。
  - **完整双通道 VidPn & 色彩回调**：
    - `QcdxDisplayChildRelations`（`ChildUid 0` Internal AlwaysConnected + `ChildUid 1` External DisplayPort `HpdAwarenessInterruptible`）、`QcdxDisplayChildStatus`、`QcdxDisplayDeviceDescriptor`；
    - `QcdxUpdateMonitorLinkInfo`（为 `Target 1` 上报 WideColorSpace / HighColorSpace / DynamicColorSpace / 8&10bpc）、`SetTargetAdjustedColorimetry2`、`SetTargetGamma`；
    - `IsSupportedVidPn`、`EnumVidPnCofuncModality`、`RecommendMonitorModes`、`QcdxApplyFunctionalVidPn`、`CommitVidPn`、`SetTimingsFromVidPn`、`SetVidPnSourceVisibility`、`UpdateActiveVidPnPresentPath`、`QueryVidPnHWCapability`、`GetScanLine`；
    - `SetPointerPosition` / `SetPointerShape` 对 `Source 1` 返回 `STATUS_NOT_SUPPORTED`，强制 DWM 走软件光标以保证 Sunshine WGC/DDA 录屏完整捕捉鼠标光标。
  - **双通道独立 VSync 与 DIRQL 无锁 Flip**：
    - `ControlInterrupt3` 支持 `VidPnSourceId == 1`；
    - `QcdxVsyncWorker` 升级为双 deadline 调度（`Target 1` 未连接或未开启 VSync 时零额外唤醒）；
    - `OverlayAddress3` / `SetVidPnSourceAddressEx` 对 `Source 1` 走 DIRQL 无锁原子记录（`QcdxVirtHandleFlip`），由 `QcdxNotifyVirtVsync` 上报 `DXGK_INTERRUPT_CRTC_VSYNC_WITH_MULTIPLANE_OVERLAY2` (`VidPnTargetId = 1`)；
    - `OverlaySupport3` 对混合源（同时含 Source 0 与 Source 1 平面）的 MPO3 探测做了独立分区校验，确保扩展模式下不破坏内屏硬件 MPO。

### 2.3 物理 OLED 自动熄屏与恢复（`.212`）
- [qcdx_adapter.h](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h) / [qcdx_display.c](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_display.c)：
  - 新增 `Target0VidPnOff` 状态，统一并入 `QcdxDisplaySyncPanelPowerLocked`：`wantOn = AdapterOn && MonitorOn && !Target0VidPnOff`；
  - 当 `SetTimingsFromVidPn` 收到“仅第二屏”（`VirtDisplay.Connected && active1 && !active0`）时，自动先排空 DPU 再下发 MIPI DCS `0x28`（Display Off）熄灭物理 OLED，**完全不关断 `mmcx`、GPU 与 Iris VPU35**；
  - 当切回内屏/扩展/复制，或执行 `QcdxVirtDisp.exe off` / `restore`，或 `QcdxDisplayStop` 时，立即清除 `Target0VidPnOff`、下发 MIPI DCS `0x29`（Display On），并自动恢复原亮度 DBV、120Hz 刷新率与 HDR10/DSPP LUT。

### 2.4 热插拔 Escape 与命令行工具 `QcdxVirtDisp.exe`
- [qcdx_abi.h](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_abi.h) / [qcdx_escape.c](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_escape.c)：新增 `QCT_ESCAPE_DADA_VDISP_CTL` (`0x0000DD8Du`)，通过 `DxgkCbIndicateChildStatus` 实时触发 HPD 上线/下线，并在 `reserved0` 返回 `panelOn`（bit 0）与 `oledBlank`（bit 1）。
- [qcdx_vdisp_ctl.c](../tools/qcdx_m3/qcdx_vdisp_ctl.c)：无 CRT 依赖的原生 ARM64 CLI（6 KiB），内置 `user32!SetDisplayConfig` 同步拓扑切换：
  - `QcdxVirtDisp.exe status`：查询虚拟屏与物理 OLED 电源状态；
  - `QcdxVirtDisp.exe on [W H [Hz]]`：热插入虚拟屏（可选指定自定义首选分辨率与刷新率）；
  - `QcdxVirtDisp.exe off`：热拔出虚拟屏并自动唤醒物理 OLED；
  - `QcdxVirtDisp.exe stream [W H [Hz]]`：一键热插屏 + 切“仅第二屏” + 自动熄灭物理 OLED（可直接配进 Sunshine `Global Prep Commands` 的 **Do Command**）；
  - `QcdxVirtDisp.exe extend [W H [Hz]]`：一键热插屏 + 切扩展模式；
  - `QcdxVirtDisp.exe restore`：一键切回“仅内屏”亮起物理 OLED + 热拔出虚拟屏（可直接配进 Sunshine `Global Prep Commands` 的 **Undo Command**）。

---

## 3. 真机验证结果（小米 15，`.211` / `.212`）

| 测试项 | 命令 / 场景 | 实测结果 |
| :--- | :--- | :--- |
| 开机零回归 | 重启至 `32.0.8750.212` | `enabled=1 connected=0 active=0 vsync=0 panelOn=1 oledBlank=0`；`fault=0`、`gpuFault=0`、`ubwcErr=0`、`DPU flips queued=1418 applied=1418` |
| 热插拔与单适配器确认 | `QcdxVirtDisp.exe on` + Sunshine `dxgi-info.exe` | 识别出 `DISPLAY\QVD8750\3&13031351&0&UID1_0`（`Dada Virtual`）；`\\.\DISPLAY1` 与 `\\.\DISPLAY2` 同属 `Qualcomm Adreno 830 KMD Prototype (QCOM PnP)`，枚举全部 12 档 60/120Hz 模式 |
| 多分辨率热切换 | `1920×1080@120`、`2560×1440@120`、`3840×2160@120` | 全部 `ChangeDisplaySettingsEx rc=0`，虚拟屏独立 VSync/Flip 持续递增 |
| 自定义分辨率 | `QcdxVirtDisp.exe on 1920 1200 120` | 生效 `mode=1920x1200@120Hz` |
| 独立 HDR10 开关 | CCD `SetAdvColor(1/0)` on Target 1 | `Target 1` 成功切入 `G2084_P2020`（`hdr=1`）并干净切回 SDR（`hdr=0`） |
| 一键串流 + OLED 自动熄屏 | `QcdxVirtDisp.exe stream 2560 1440 120` | `connected=1 active=1 visible=1 vsync=1 panelOn=0 oledBlank=1 mode=2560x1440@120Hz flips=111 vsyncs=2794`；`fault=0`、`gpuFault=0`、`ubwcErr=0` |
| 熄屏期间 Iris VPU35 硬件编码 | `panelOn=0 oledBlank=1` 下运行 `test_moonlight_2670.exe` | `PACED 120FPS 2670x1200 HEVC: out=60/60 exactZeroLagTs=60/60`，**`p50 = 4.26 ms`**（`min 3.92 ms`, `avg 4.91 ms`），完全不受 OLED 熄屏影响 |
| 一键恢复内屏 + 热拔出 | `QcdxVirtDisp.exe restore` | `connected=0 active=0 vsync=0 panelOn=1 oledBlank=0`；`PanelStatus` 精确恢复 `Brightness=10% DBV=464 DpuColor=ON`；`DPU flips queued=1602 applied=1602 tePeriod=82191`（120Hz）；全程 **`fault=0`、`gpuFault=0`、`ubwcErr=0`、`PREEMPT fault=0`** |

---

## 4. Sunshine 一键串流用法（无需修改 Sunshine 源码）

在 Sunshine Web 控制台 → **Configuration → General → Command Preparations (Global Prep Commands)** 中添加一条全局命令：
- **Do Command**：
  `C:\Dada\M3\vulkan\QcdxVirtDisp.exe stream %SUNSHINE_CLIENT_WIDTH% %SUNSHINE_CLIENT_HEIGHT% %SUNSHINE_CLIENT_FPS%`
  （或固定分辨率例如 `C:\Dada\M3\vulkan\QcdxVirtDisp.exe stream 2560 1440 120`）
- **Undo Command**：
  `C:\Dada\M3\vulkan\QcdxVirtDisp.exe restore`
- 同时在 Sunshine **Audio/Video → Output Name** 留空（自动选择唯一活跃显示器 `\\.\DISPLAY2`）或显式指定虚拟显示器。

连接 Moonlight 时手机会自动插入对应分辨率/刷新率的虚拟显示器、切换为“仅第二屏”并熄灭手机 OLED 屏幕以 `< 5 ms` 硬件编码串流；断开 Moonlight 时手机自动恢复内屏亮屏并拔出虚拟显示器。
