# SM8750 Iris VPU35 视频编解码优化记录（编码质量增强 + 动态 DVFS / 空闲断电 + 自适应轮询）

- **目标平台**：小米 15 (`dada`) / Qualcomm Snapdragon 8 Elite (`SM8750`, Iris VPU35 `vpu35_4v.mbn`)
- **系统环境**：Windows 11 ARM64 (`26300.9974`) + 开源 KMD `qcdxkm8750.sys` (`32.0.8750.204` → `.205` → `.206` → `.209` → `.210`)
- **完成日期**：2026-12-14

---

## 一、优化背景与目标

在 `32.0.8750.203` 之前的 Iris VPU35 实现中，视频硬件编解码已具备 H.264 / HEVC 8/10-bit / VP9 / AV1 解码与 H.264 / HEVC 编码能力，但在**编码控制**与**功耗/CPU 效率**上存在三项关键短板：

1. **编码质量与专业模式未闭环（第 3 项）**：
   - `EncRcMode` 线协议映射错误，导致 CBR / VBR / Quality (CQP) 模式未能区分；
   - CQP 模式使用硬编码 `QP=20`，未响应调用方 QP；
   - 缺少 B 帧 6-slot 重排流水线（`StagingIn`、PTS→cookie 匹配、单调 DTS 队列）及 `MinQP`/`MaxQP`/动态码率支持。
2. **固定满频满压且空闲不断电（第 1 项）**：
   - 只要创建任意视频会话（即使是 720p/1080p 播放），KMD 即通过 RPMh 锁定最高频率 **`1890 MHz`**、`mmcx.lvl = 384`、`mxc.lvl = 256` 以及 **`8 GB/s`** 内存/总线带宽；
   - 关闭视频后，VPU35 的 PAS 固件、`MVS0`/`MVS0C` GDSC 电源域和 `VCC_PLL0` 持续上电空转，产生额外静态功耗。
3. **高耗时 CPU 忙等轮询（第 2 项）**：
   - `IrisDrainMessages`（最长 `5 ms`）、`IrisDrainSessionPipeLocked`（`1.5 ms`）与 `QcdxIrisPollVideoCompletions`（`500 µs`）在所有负载下均执行 `KeStallExecutionProcessor(10)` 忙等，且后续以固定 `120 µs` 高频唤醒，导致 1080p60 播放期间内核 `System` 进程占用偏高。

---

## 二、排查与实现过程

### 1. 编码质量与专业特性（`.204` → `.205` → `.206`）

#### 1.1 关键逆向与实测发现
- **Qualcomm HW MFT `ICodecAPI` 时序**：`qcvidencarm64xmfth2648480.DLL` 在 `SetOutputType` / `START_OF_STREAM` 阶段提交 `DX_VED_PROP_ENC_FULL_CONFIG` 与 `VED_CMD_START_SESSION`，因此 `RateControlMode`、`VideoMinQP`、`VideoMaxQP`、`MeanBitRate` 必须在 `SetOutputType` **之前**设置（且 HEVC UnconstrainedVBR `rc=2` 下不能设置 `MaxBitRate`，否则返回 `E_INVALIDARG`）。
- **线协议 `EncRcMode`（`rawEsc + 0x138`）实测映射**：`qcvidencarm64xum.DLL` 会对 Windows `CODECAPI_AVEncCommonRateControlMode` 加 `1`：
  - MFT `0` (`CBR`) → `rawEsc+0x138 = 1` → HFI `1` (`CBR_CFR`, `STAGE_1`)
  - MFT `1` (`PeakConstrainedVBR`) → `rawEsc+0x138 = 2` → HFI `0` (`VBR_CFR`, `STAGE_2`)
  - MFT `2` (`UnconstrainedVBR`) → `rawEsc+0x138 = 3` → HFI `0` (`VBR_CFR`, `STAGE_2`)
  - MFT `3` (`Quality`/CQP) → `rawEsc+0x138 = 4` → HFI `3` (`OFF`/CQP, `STAGE_2`)
- **MFT 侧行为边界（实测确认）**：
  - `qcvidencarm64xmfth2648480.DLL` 在 `Quality` (CQP) 模式下会将 `VideoMinQP`/`VideoMaxQP` 写入 `ENC_FULL_CONFIG`，KMD 在 `IRIS_HFI_PORT_RAW` 下发 `IRIS_HFI_PROP_QP_PACKED` 后可产生 **7.4×** 码率变化；在 VBR 模式下该闭源 MFT 虽对 `ICodecAPI` 返回 `S_OK`，但未把 `MinQP/MaxQP` 或每帧 `DynMeanBitRate` 写入 `0x1003`（`subtag=13/14` 均为 0）；
  - B 帧支持方面，KMD 6-slot 重排流水线、`QcdxIrisDecodeVedBFramesPure`（`rawEsc+0x144` 位域 `[31:1]`）、`ENC_GET_EXT_CAPS` (`maxMbCount = 3888000`) 已就绪，但 MFT 侧 `IsBFrameSupportLimited` 校验 `h264_encExtCaps[12..35]` / `hevc_encExtCaps[8..31]` 保留字段（当前全 0，后续补全后可从 MFT 侧放开）。

#### 1.2 核心代码修改
- [qcdx_iris_vpu.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.h)：新增 `QcdxIrisMapVedEncRcModePure`、`QcdxIrisDecodeVedBFramesPure`、`QcdxIrisClampEncBFramesPure`、`QcdxIrisPackCqpPure`、`QcdxIrisPackMinMaxQpPure` 及扩展 `qcdx_iris_enc_0x1003_info_t`。
- [qcdx_iris_vpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c)：修正 `EncRcMode` 到 HFI RC/Stage 映射；支持 CQP 动态 QP 与 `IRIS_HFI_PROP_MIN_QP_PACKED` / `MAX_QP_PACKED`（均经 `IRIS_HFI_PORT_RAW` 下发）；实现 6-slot 编码重排、PTS→cookie 映射与单调 DTS 队列。
- [VideoEncodeProbe.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/tools/qcdx_m3/VideoEncodeProbe.c)：升级高纹理熵 NV12 测试帧生成、支持 `--rc` / `--qp` / `--minqp` / `--maxqp` / `--bframes` / `--dynbr` / `--gop` 参数、Annex-B I/P/B 帧解析与码率统计。

---

### 2. 动态 7 档 DVFS + 空闲自动断电挂起（`.206`）

#### 2.1 动态 7 档 DVFS 设计
- 在 [qcdx_iris_vpu.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.h#L1290-L1319) 新增纯 C17 决策函数 `QcdxIrisComputeTargetPllMhzPure` 与 `QcdxIrisComputeTargetBwBytesPure`，按所有活跃会话的加权像素吞吐量（`w × h × fps × weight`，其中 8-bit 解码 `1.0×`、10-bit/AV1 解码 `1.25×`、8-bit 编码 `1.5×`、10-bit 编码 `1.75×`）自动选档，并受注册表 `IrisVpuPllMhz` 上限约束：

| 加权吞吐量 (`weightedPxPerSec`) | 典型场景 | 目标 PLL 频率 | `mxc.lvl` | `mmcx.lvl` | `MM0/SH0/MC0` 带宽 |
|---|---|---:|---:|---:|---:|
| `<= 136 Mpx/s` | 1080p60 SDR 解码 / 1080p30 编码 | **720 MHz** | 基线（无升压） | 基线（无升压） | 0（无额外投票） |
| `<= 290 Mpx/s` | 4K30 SDR / 1080p60 10-bit/AV1 | **1014 MHz** | 192 | 128 | 2.5 GB/s |
| `<= 540 Mpx/s` | 4K60 SDR 解码 / 4K30 编码 | **1332 MHz** | 192 | 192 | 4.0 GB/s |
| `<= 830 Mpx/s` | 4K60 10-bit / AV1 / 4K60 编码 | **1600 MHz** | 192 | 256 | 6.0 GB/s |
| `<= 1160 Mpx/s` | 8K30 SDR / 4K120 | **1710 MHz** | 256 | 320 | 7.0 GB/s |
| `> 1160 Mpx/s` | 8K60 / 8K 10-bit / 多路并发 | **1890 MHz** | 256 | 384 | 8.0 GB/s |

- 在 [qcdx_iris_vpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c#L1302-L1574) 中：
  - `IrisRpmhVoteArc` 与 `IrisRpmhVoteBcm` 改为**按 RPMh 地址原地去重更新**，跨多次动态升降频始终保留初始 `Original` 基线值，杜绝 `RpmhVotes[6]` 数组溢出和退出后电压无法还原的问题；
  - `IrisUpdatePerfLevelLocked` 严格遵守**升频先升压/提带宽再升 PLL、降频先降 PLL 再降压/降带宽**；在会话创建、`DEC_SESSION_DESC`、`ENC_FULL_CONFIG`、解码 PSC 分辨率变更及会话销毁时自动重算。

#### 2.2 空闲自动断电挂起（0 次/秒定时唤醒）
- **安全边界**：`mmcx.lvl` 与 DPU 显示域共享，因此**绝不**将基础 `mmcx.lvl` 投票清零，仅恢复 DVFS 增量投票并关闭 VPU 独享资源：
  - 调用 `IRIS_SCM_PAS_SHUTDOWN` 关闭 PAS 9 固件；
  - 依次关闭 `MVS0` / `MVS0C` 分支时钟并塌陷对应 GDSC 电源域；
  - 将 `VCC_MVS0_CMD_RCGR` 切回 XO (`0x000`) 安全源，再将 Taycan Elu `VCC_PLL0` 置入待机 (`OPMODE=0`, 关闭输出) 并关闭 `VCC_AHB/SLEEP/XO_CBCR`；
  - 唤醒路径 `IrisPowerAndClocksOn` 同时校验 `LOCK_DET`、`MODE.OUTCTRL`、`USER_CTL.PLLOUT_MAIN`，确保从待机恢复时可靠重新锁相。
- **零周期唤醒机制**：
  - [qcdx_iris_vpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c#L7508-L7553) 新增 `QcdxIrisCheckIdleCollapse(a, &nextTimeoutMs)`，[qcdx_scheduler.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_scheduler.c#L1270-L1281) 的 `QcdxVideoWorker` 仅在 VPU 已上电且 `ActiveSessionCount == 0` 时设置**单次相对超时**（默认 `IrisIdleCollapseMs = 5000 ms`，已在 [qcdxkm8750.inf](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf#L99-L100) 注册）；
  - 到点断电后写 `0xF9` 追踪记录（`a0 = 0x49444C45 ('IDLE')`），`nextTimeoutMs` 归零，`KeWaitForSingleObject` 回到 `NULL` 无限休眠（**0 次/秒 CPU 唤醒**）。

---

### 3. 自适应轮询消除 CPU 忙等（`.206`）

- 在 [qcdx_iris_vpu.h](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.h#L1324-L1350) 新增 `QcdxIrisComputePollDelayUsPure(currentPllMhz, emptyPolls, &spinUs)`：
  - `<= 1014 MHz`（1080p / 4K30）：**`0 µs` 忙等**，高分辨率定时器睡眠退避 `500 → 1000 → 1500 µs`；
  - `1260–1600 MHz`（4K60 / 4K HDR / 编码）：**`0 µs` 忙等**，退避 `250 → 500 → 800 µs`；
  - `>= 1710 MHz`（8K60）：仅首轮空轮询保留 **`60 µs`** 微自旋，随后退避 `120 → 250 → 500 µs`。
- 统一替换 [qcdx_iris_vpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c) 中的 4 处轮询点：`QcdxIrisPollVideoCompletions`、`IrisDrainMessages`、`IrisDrainSessionPipeLocked` 与编码槽满等待；每次新提交帧或收到完成包立即清零 `ConsecutiveEmptyPolls`。

---

## 三、单元测试与实机验证结果（小米 15）

### 1. 主机 C17 单元测试与构建检查
- [qcdx_iris_vpu_test.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/tools/qcdx_iris_vpu_test.c#L744-L804) 覆盖全部新增纯函数（RC 映射、B 帧解码/限幅、CQP/MinMaxQP 打包、7 档 DVFS 选档/限幅/带宽、自适应轮询退避）：`qcdx_iris_vpu_test: ALL TESTS PASSED`。
- WDK ARM64 编译、测试签名、`check_artifact` PE/COFF 校验全部通过（`32.0.8750.206`, `oem136.inf`）。

### 2. 编码模式与硬件 CQP 实测（1920×1080 高熵纹理帧，`fault = 0`）

| 测试项 | 帧数 | 总字节数 | 实测码率 | 编码速度 | 结论 |
|---|---:|---:|---:|---:|---|
| H.264 CBR (`--rc 0`, `hfiRc=1, STAGE_1`) | 60 | `1,983,355 B` | `7,933 kbps` | ~200 FPS (`.205`) | Frame0 = `267 KB`，CBR 生效 |
| H.264 Unconstrained VBR (`--rc 2`, `hfiRc=0, STAGE_2`) | 60 | `1,717,885 B` | `6,871 kbps` | ~200 FPS (`.205`) | Frame0 = `398 KB`，VBR 生效 |
| H.264 CQP (`--rc 3`, `hfiRc=3, STAGE_2`) | 60 | `2,351,424 B` | `9,406 kbps` | ~196 FPS (`.205`) | Frame0 = `685 KB`，CQP 生效 |
| H.264 CQP `QP=18` (`--minqp 18 --maxqp 18`) | 20 | `1,615,169 B` | **`19,382 kbps`** | PASS | 硬件 QP 精确响应 |
| H.264 CQP `QP=38` (`--minqp 38 --maxqp 38`) | 20 | `219,433 B` | **`2,633 kbps`** | PASS | **7.4× 码率比**，验证真实硬件 CQP |
| H.264 1080p30 VBR (`.206` @ `720 MHz`) | 30 | `605,023 B` | `4,840 kbps` | **`91.8 FPS`** | `720 MHz` 无升压即达 3× 实时 |
| HEVC 4K30 VBR (`.206` @ `1332 MHz`) | 20 | `1,929,631 B` | `23,156 kbps` | **`52.6 FPS`** | 自动升至 `1332 MHz`，1.75× 实时 |

### 3. 动态 7 档 DVFS 实机追踪验证（`.205` vs `.206`）

通过 `Bench-MFVideoDecode.ps1` + `QcdxTraceDump.exe`（读取 `0xFA` 的 `a2 >> 16 & 0x7FFF` 实时硬件 `CurrentPllMhz`）：

| 测试片源 | `.205` PLL / 极限 FPS | `.206` 实测 `0xFA` PLL | `.206` 极限 FPS | 像素校验 (`PixelHash`) |
|---|---|---|---|---|
| `h264_1080p_8b.mp4` (NV12) | 固定 1890 MHz / `505.9 FPS` | **`720 MHz`** (`0x02D0`, 无升压) | **`227.7 FPS`** (3.8× 实时) | `0x84312D06EBC230AE`（完全一致） |
| `hevc_4k_8b.mp4` (NV12) | 固定 1890 MHz / `393.0 FPS` | **`1332 MHz`** (`0x0534`) | **`256.3 FPS`** (4.3× 实时) | `0x5CCA1E91F3C6006B`（完全一致） |
| `hevc_4k_10b.mp4` (P010) | 固定 1890 MHz | **`1600 MHz`** (`0x0640`) | **`302.1 FPS`** (5.0× 实时) | `0xA7C6C3E6107E1B11`（完全正确） |
| `hevc_8k60_8b.mp4` (NV12) | 固定 1890 MHz / `70.1 FPS` | **`1890 MHz`** (`0x0762`, 8 GB/s) | **`66.0 FPS`** (> 60 FPS) | `0x1CF22E143E87F325`（完全一致） |

### 4. 自适应轮询内核 CPU 对比（1080p60 稳态播放 180 帧 / 3.0 s）

| 指标 | `.205`（固定 1890 MHz + 500 µs/5 ms 忙等） | `.206`（720 MHz + 0 µs 忙等自适应轮询） | 变化 |
|---|---:|---:|---|
| 实测帧率 / DXGI 零拷贝帧 | `59.90 FPS` (`180/180`) | `59.90 FPS` (`180/180`) | 无退化，像素哈希完全一致 |
| `System` (PID 4) 3 秒 CPU 时间 | `0.7031 s` | **`0.4688 s`** | **-33.3% 总内核 CPU** |
| 扣除空闲基线 (`0.2656 s`) 净增量 | `0.4375 s` (~14.6% 单核) | **`0.2032 s`** (~6.8% 单核) | **-53.6% 播放净内核 CPU 占用** |

### 5. 空闲自动断电与无缝唤醒验证（含 `.209` RCG/PLL 二次唤醒死锁修复）
- **`.206` 暴露出的休眠唤醒死锁根因（在 Sunshine 开机探测后空闲 5s 再连接 Moonlight 时复现）**：
  - 现象：开机后首次编码正常，空闲 5 秒触发 `IrisShutdownLocked()` 后，下一次唤醒在 `IrisPowerAndClocksOn()` 的 `step=42` (`IrisSetRcg`) 超时返回 `0xC00000B5`（`STATUS_IO_TIMEOUT`），VPU 锁定在 `state=3` 直至重启。
  - 根因（3 点）：
    1. `IrisSetRcg()` 未按 Linux `clk_rcg2_set_force_enable()` 规范在切换前临时置位 `CMD_ROOT_EN (BIT 1)`；在 `MVS0/MVS0C` 分支已关闭（`CMD_ROOT_OFF=1`）的情况下切回 XO 导致 `CMD_UPDATE (BIT 0)` 卡死，随后关停 `PLL0` 直接锁死无毛刺多路选择器；
    2. `.206` 在 `IrisShutdownLocked()` 中错误关闭了 `VCC_AHB_CBCR` / `VCC_SLEEP_CBCR` / `VCC_XO_CBCR`（SM8750 `videocc-sm8750.c` 中属于常开关键时钟 `CRITICAL`）；
    3. 二次唤醒重配 `VCC_PLL0` 前未拉低 `PLL_RESET_N (BIT 2)` 复位。
- **`.209` 修复（[qcdx_iris_vpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c)）**：
  - `IrisSetRcg()` 切换前后严格执行 `CMD_ROOT_EN (BIT 1)` 置位 → 等待 `CMD_ROOT_OFF==0` → 写 `CFG` + `CMD_UPDATE` → 轮询 `CMD_UPDATE==0` → 清除 `CMD_ROOT_EN`；
  - `IrisShutdownLocked()` 仅在 `VCC_MVS0_CMD_RCGR` 成功泊回 XO (`0x000`) 后才关闭 `VCC_PLL0` 并拉低 `RESET_N`，同时保持 `VCC_AHB_CBCR`/`VCC_SLEEP_CBCR`/`VCC_XO_CBCR` 常开；
  - `IrisPowerAndClocksOn()` 重配 `PLL0` 前显式复位 `RESET_N=0`，并将 `step=42` 拆分为 `421` (`AHB`) / `422` (`XO`) / `423` (`MVS0`) 细粒度诊断步号。
- **`.209` 真机连续休眠-唤醒实测**：
  - 连续执行 **3 轮「空闲断电 (`state=0, pll=0, mvs0c=0, mvs0=0`) → 冷唤醒 → H.264 + HEVC 1080p 硬件编码 → 静置 7 秒自动断电」**，3/3 全部一次通过（`step=99, initSt=0x00000000, fault=0`），H.264 `133.0–133.6 FPS`、HEVC `130.5–134.7 FPS`；
- **`.210` 实时串流零帧前瞻低延迟优化**：
  - `STAGE_1 (CBR)` 启用 `minLookahead = 0`（第 0 帧起同步等待硬件输出与 DirectIn 释放完成后再返回 submit），实时 `>= 60 fps` CBR 自动满频 `1890 MHz` + `100 µs` 紧轮询，并修正 `gop` 上限为 `3600`；配合 `libmfx64-gen.dll` `minInFlight = 1`，真实 120fps 节拍 `2670×1200` HEVC 单帧端到端编码延迟从 `12+ ms` 降至 **`p50 = 4.42 ms`**（`60/60` 帧零帧滞后），结束 5 秒后仍正常空闲断电至 `state=0`。

---

## 四、可配置注册表参数

路径：`HKLM\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters`

| 参数名 | 默认值 | 说明 |
|---|---:|---|
| `EnableIrisVpu` | `2`（INF 默认 `0`，实机启用 `2`） | `2` = 启用完整 8 节点 VPU35 硬解/硬编 |
| `IrisVpuPllMhz` | `1890` | 动态 DVFS 最高频率上限（`720` = 禁用升频） |
| `IrisIdleCollapseMs` | `5000` | 无活跃会话后自动关闭 PAS/GDSC/PLL0 的延迟毫秒数（`0` = 禁用空闲断电，范围 `1000–600000`） |
