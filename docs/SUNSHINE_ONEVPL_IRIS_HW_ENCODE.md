# Sunshine 零修改硬件编码适配（开源 oneVPL 插件 → SM8750 Iris VPU35）

> **目标**：不修改 Sunshine 源码、不覆盖官方 Sunshine 目录内任何 DLL、不伪装 GPU `VendorId`（保持高通 `0x4D4F4351` 以兼容 `libgsluser.dll`），让原版 Windows Sunshine 直接走 VRAM 零拷贝链路调用小米 15（SM8750）的 Iris VPU35 进行 H.264 / HEVC（含 10-bit P010 HDR10）硬件编码。
>
> **验证日期**：2026-12-14  
> **测试环境**：小米 15 (`dada`, SM8750, Adreno 830, Iris VPU35 `32.0.8750.210`)，Windows 11 ARM64 `26300.9974`，未修改版 Sunshine（`C:\Users\night\Desktop\Sunshine\sunshine.exe`，x64 运行于 Prism）。

---

## 一、Sunshine Windows 编码路径分析与方案选型

核查 Sunshine Windows 端编码器实现（`src/video.cpp`、`src/platform/windows/display_vram.cpp`、`src/platform/windows/display_base.cpp`）及预编译 FFmpeg 库（`libavutil.a` / `libavcodec.a`）：

| 编码器后端 | 源码/二进制限制实证 | 结论 |
|---|---|---|
| **`quicksync` (`h264_qsv` / `hevc_qsv`)** | • `display_vram.cpp:4787-4791` 对未知 `VendorId`（`0x4D4F4351`）直接返回 `true` 放行。<br>• 反汇编 `libavutil.a(hwcontext_qsv.o)` 的 `qsv_d3d11_update_config` 证实：**不检查 `adapterDesc.VendorId == 0x8086`**，仅提取真实 GPU 的 `DeviceId` 与 `AdapterLuid` 传给 `libvpl` 过滤器。<br>• `libvpl` 调度器静态链接进 `sunshine.exe`，自动在 `PATH`（含 `C:\Windows\System32`）扫描并加载硬件插件 `libmfx64-gen.dll`。 | **主方案（已实现并验证）**<br>零改 Sunshine、零改 `VendorId`、纯 VRAM 硬件链路 |
| `nvenc` / `amdvce` | `display_vram.cpp:4825-4908` 硬编码遍历 DXGI 适配器，强制要求 `VendorId == 0x10DE` 或 `0x1002`。 | 备选（需额外做进程级 DXGI 伪装，风险高） |
| `vulkan` (`h264_vulkan` / `hevc_vulkan`) | `display_base.cpp:1297` 与 `video.cpp:1968` 在 Windows 上仅允许 `mem_type_e::dxgi` / `system`，`mem_type_e::vulkan` 在 `reset_display` 阶段直接被拒。 | 不可行（不改源码无法进入初始化） |
| `software` (`libx264` / `libx265`) | 纯 CPU 软编，且内置 `libx265` 无 10-bit HDR 支持。 | 兜底 |

---

## 二、总体架构与数据流

```text
DXGI Desktop Duplication / WGC (Adreno 830 VRAM)
  └─▶ Sunshine d3d_avcodec_encode_device_t (HLSL RGB → NV12 / P010 ID3D11Texture2D)
        └─▶ FFmpeg AV_HWDEVICE_TYPE_D3D11VA ──derive──▶ AV_HWDEVICE_TYPE_QSV
              └─▶ libvpl 2.17 静态调度器 (内置于原版 sunshine.exe)
                    └─▶ [新增开源插件] C:\Windows\System32\libmfx64-gen.dll (x64, tools/qcdx_m3/qcom_vpl_iris.c)
                          └─▶ 接收真实 ID3D11Device* + mfxHDLPair(ID3D11Texture2D*)
                                └─▶ IMFDXGIDeviceManager + MFCreateDXGISurfaceBuffer
                                      └─▶ qcvidencarm64xmfth2648480.DLL / qcvidencarm64xmfthevc8480.DLL (ARM64X)
                                            └─▶ qcdxkm8750.sys Iris VPU35 硬编引擎 (.206/.208 动态 7 档 DVFS + 5s 空闲断电)
```

关键架构要点：
- **x64 Prism → ARM64X 原生硬编**：官方 Windows 版 Sunshine 为 x64 进程，运行在 Windows 11 ARM64 Prism 下；高通闭源硬件编码 MFT（`qcvidencarm64xmfth2648480.DLL` / `qcvidencarm64xmfthevc8480.DLL`）为 **ARM64X** 混合 PE，x64 进程内可直接通过 COM/Media Foundation 以原生速度调用，无任何跨进程或 CPU 像素拷贝。
- **零替换官方文件**：部署仅需在 `C:\Windows\System32\` 新增 1 个 `libmfx64-gen.dll`（185 KB），无需替换或拷贝任何文件到 Sunshine 安装目录，且 FFmpeg (`h264_qsv`/`hevc_qsv`)、OBS 等支持 oneVPL 的软件也可同步直接受益。

---

## 三、实现与调试过程中定位的关键问题及修复

代码位置：
- 核心实现：`tools/qcdx_m3/qcom_vpl_iris.c`
- 独立构建脚本：`tools/build-qcom-vpl-iris.py`（同时编译 x64 `libmfx64-gen.dll` 与 ARM64 `libmfx64-gen_arm64.dll`）
- MIT 许可 oneVPL 头文件：`tools/qcdx_m3/vpl_headers/vpl/`
- M3 打包集成：`tools/package-qcdxkm8750-m3.py`（自动编入 `system32/libmfx64-gen.dll`）

调试并解决的 6 个核心技术问题：

1. **oneVPL 2.x 导出函数表完整性**：
   - `libvpl` 2.17 在 `MFXEnumImplementations` 与 `MFXCreateSession`（`MFXInitEx2`）阶段要求插件完整导出 55 个 `MFX*` 符号（包含 `MFXInit` / `MFXInitEx` 以及 DECODE/VPP/Memory 占位函数返回 `MFX_ERR_UNSUPPORTED`），并在 `MFXQueryImplsDescription(format=1/2/4)` 中返回 `VendorID=0x8086` + 动态 DXGI 枚举得到的真实 Adreno 830 `DeviceID`（`0x4630`）和 `AdapterLuid`。
2. **`frame_get_hdl` 的 16 字节 `mfxHDLPair` 写回约定**：
   - 反汇编 `hwcontext_qsv.o` 的 `frame_get_hdl` 确认 FFmpeg 会向 `handle` 写入完整的 16 字节 `mfxHDLPair { ID3D11Texture2D*, subresourceIndex }`，必须传入 `mfxHDLPair` 结构体指针而非 8 字节单指针。
3. **16 像素对齐纹理与零 CPU 拷贝裁剪**：
   - FFmpeg `qsv_init_child_ctx` 为 1080p 分配的是 `1920×1088` `D3D11_BIND_RENDER_TARGET` 纹理，而实际有效画面为 `CropW×CropH = 1920×1080`。当输入纹理尺寸与 MFT 尺寸一致时直接零拷贝包装 `MFCreateDXGISurfaceBuffer`；当存在对齐余量（如 `1920×1088 → 1920×1080`）时通过 4 槽 GPU 纹理环执行纯显存侧 `CopySubresourceRegion`，全程零 CPU 触碰像素。
4. **高通 HW MFT 1 帧流水线预热与 SPS/PPS 提取**：
   - 实测 `qcvidencarm64xmft*.DLL` 在未收到 `COMMAND_DRAIN` 前需要 2 帧在途（1 帧 lookahead）才吐出第 0 帧输出，且启动前不提供 `MF_MT_MPEG_SEQUENCE_HEADER`。
   - 修复：
     - `MFXVideoENCODE_GetVideoParam` 请求 `SPSPPS`/`VPS` 时，在 `WarmupAndCacheHeaders` 中送入 1 帧空 GPU 纹理 + `MFT_MESSAGE_COMMAND_DRAIN`，提取真实硬件 VPS/SPS/PPS 缓存后重启干净 MFT。
     - `MFXVideoENCODE_EncodeFrameAsync` 跟踪 `inFlight`：第 0 帧（`inFlight < 2`）采用零等待 `NO_WAIT` 立即返回 `MFX_ERR_MORE_DATA`（FFmpeg/Sunshine 原生支持），`inFlight >= 2` 后直接阻塞等待输出，同时用 `tsQueue` FIFO 严格保序回填调用方 `TimeStamp`，并向 MFT 提供严格单调递增的内部 PTS（避免 Sunshine `validate_config` 重复 `frame_nr=1` 被 MFT 丢帧）。
5. **HEVC SDR `SetOutputType` `0x80070057` 修复**：
   - Sunshine 探测 `hevc_qsv` 时携带 `CBR_WITH_VBR`（`TargetKbps=999, MaxKbps=1000`）以及 SDR Rec.601 Full-Range 色彩属性；高通 HEVC MFT 在 `PeakVBR(rc=1)` 且 `MaxBitRate≈MeanBitRate` 或非 HDR 色彩属性下会返回 `E_INVALIDARG (0x80070057)`。
   - 修复：将紧边界 VBR（`MaxKbps <= TargetKbps * 1.1`）映射至 `CBR(rc=0)`，并在 `SetOutputType` / `SetInputType` 中增加色彩属性回退（保留 HDR10 BT.2020/PQ）。
6. **消除 Windows 15.6 ms `Sleep(1)` 瓶颈（性能提升 4.3×）**：
   - 早期 `PollForOutput` 使用 `NO_WAIT + Sleep(1)` 轮询，受 Windows 默认 15.6 ms 计时器粒度限制，1080p 仅 51.6 FPS（19.4 ms/帧）。
   - 改为 `inFlight >= 2` 时调用内核阻塞式 `IMFMediaEventGenerator::GetEvent(0, &ev)`，零空转、微秒级唤醒，1080p 直接跃升至 **216–228 FPS（4.4–4.6 ms/帧）**，4K 达到 **108.5 FPS（9.2 ms/帧）**。

---

## 四、小米 15 真机实测验证结果

### 1. 原版未修改 Sunshine 编码器探测（`C:\Users\night\Desktop\Sunshine\sunshine.exe`）
总耗时 **2860 ms**，关键日志输出：
```text
[2026-12-14 10:25:00.731]: Debug: PASSED: supported
[2026-12-14 10:25:00.731]: Debug: REF_FRAMES_RESTRICT: supported
[2026-12-14 10:25:00.731]: Debug: DYNAMIC_RANGE: unsupported
[2026-12-14 10:25:00.731]: Debug: YUV444: unsupported
[2026-12-14 10:25:00.732]: Debug: VUI_PARAMETERS: supported
[2026-12-14 10:25:00.732]: Info: Found H.264 encoder: h264_qsv [quicksync]
[2026-12-14 10:25:00.733]: Debug: PASSED: supported
[2026-12-14 10:25:00.733]: Debug: REF_FRAMES_RESTRICT: supported
[2026-12-14 10:25:00.733]: Debug: DYNAMIC_RANGE: supported
[2026-12-14 10:25:00.733]: Debug: YUV444: unsupported
[2026-12-14 10:25:00.733]: Debug: VUI_PARAMETERS: supported
[2026-12-14 10:25:00.734]: Info: Found HEVC encoder: hevc_qsv [quicksync]
[2026-12-14 10:25:00.736]: Info: Encoder probe completed in 2860ms
```
- 自动正确拒绝 AV1 与 YUV 4:4:4（SM8750 Iris VPU35 硬件不支持），自动启用 H.264 SDR + HEVC SDR + **HEVC 10-bit P010 HDR10**。
- 在零环境变量、零自定义 `PATH` 下，实测 `C:\Windows\System32\libmfx64-gen.dll` 被 `libvpl` 2.17 自动发现并通过全部 6 项 FFmpeg 过滤条件（`MFXCreateSession=0`）。

### 2. oneVPL 端到端连续编码吞吐量与动态调码率测试（x64 Prism → `C:\Windows\System32\libmfx64-gen.dll` → Iris VPU35）

| 测试用例 | 分辨率 | 帧数 | 优化前 (`Sleep(1)`) | 优化后 (阻塞 `GetEvent(0)`) | 单帧耗时 | 状态 |
|---|---|---:|---:|---:|---:|---|
| H.264 (NV12, 1920×1088→1080) | 1920×1080 | 120 | 51.4 FPS | **222.4 FPS** | **4.50 ms/f** | PASS（含动态 `Reset` 调码率） |
| HEVC 8-bit (NV12) | 1920×1080 | 120 | 51.6 FPS | **227.8 FPS** | **4.39 ms/f** | PASS（含动态 `Reset` 调码率） |
| HEVC 10-bit HDR10 (P010+PQ) | 1920×1080 | 120 | 51.6 FPS | **223.9 FPS** | **4.47 ms/f** | PASS（含动态 `Reset` 调码率） |
| HEVC 8-bit (NV12) | 3840×2160 | 60 | 42.2 FPS | **109.0 FPS** | **9.17 ms/f** | PASS |
| HEVC 8-bit (NV12, Moonlight 原生参数 `Rec.601 JPEG`, 15.8 Mbps, 空闲断电冷唤醒) | 2670×1200 @ 120fps | 60 | — | **363.6 FPS** | **2.75 ms/f** | PASS（`.209` 含 `2672→2670` GPU 裁剪） |
| HEVC 8-bit (NV12, **真实 120fps 节拍实时编码**, `.210` 零帧前瞻 + 1890 MHz) | 2670×1200 @ 120fps | 60 | 12+ ms/f（1 帧缓冲） | **60/60 零帧滞后** | **p50 = 4.42 ms/f**<br>(`min 4.05 / avg 4.59`) | **PASS（端到端编码延迟降低 ~63%）** |

### 3. `.209` 空闲断电后 Moonlight 串流二次唤醒修复
- 首次接入 Moonlight 时发现：Sunshine 启动探测通过后 5 秒，`.206` 空闲断电触发 `IrisShutdownLocked()`；随后 Moonlight 连接触发二次唤醒时在 `qcdx_iris_vpu.c` 的 `step=42` (`IrisSetRcg`) 超时返回 `0xC00000B5`，导致 `hevc_qsv` 报错 `device failed (-17)`。
- 在 `32.0.8750.209` 中修复 `IrisSetRcg()` 的 `CMD_ROOT_EN` 强制使能、保留 VideoCC 关键时钟常开及 `PLL0` 唤醒前 `RESET_N` 复位后，实机连续 3 轮「空闲断电 → 冷唤醒编码 → 7 秒再断电」100% 通过（`step=99, initSt=0, fault=0`），详见 [IRIS_VPU35_ENCODE_DVFS_POWER_OPT.md](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/docs/IRIS_VPU35_ENCODE_DVFS_POWER_OPT.md)。

### 4. `.210` 实时串流低延迟优化（Moonlight Encode 时间 `12+ ms` → `~4.4 ms`）
- **根因定位**：
  1. 实机 KMD 追踪证实 Iris VPU35 在 `STAGE_1 (CBR)` 下无前瞻缓冲，第 0 帧在硬件内 `~2.5 ms` 即已编完；但 KMD `qcdx_iris_vpu.c` 原先统一按 `STAGE_2` 处理，第 0 帧提交时只执行 `0 ms` 非阻塞轮询，未在 submit fence 返回前入队 `DX_VED_EVT_FRAME_DONE`，导致 `qcvidencarm64xum` 直到第 1 帧到达才取回第 0 帧，进而迫使 `libmfx64-gen.dll` 设 `inFlight < 2` 缓存 1 帧——引入整整 **+1 帧间隔延迟（120fps 下 +8.33 ms，60fps 下 +16.67 ms）**；
  2. `2670×1200 @ 120fps` 串流原选档 `1600 MHz` 且轮询退避至 `250–800 µs`，叠加约 `1.0–1.5 ms` 额外延迟。
- **双侧修复**：
  - **KMD `.210`**（[qcdx_iris_vpu.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_iris_vpu.c)）：`STAGE_1 (AppliedHfiRc == 1)` 采用 `minLookahead = 0`（第 0 帧起同步等待硬件输出与 DirectIn 释放完成再返回），实时 `>= 60 fps` CBR 串流自动升至 `1890 MHz` + `100 µs` 紧轮询，并修正 `gop` 上限为 `3600`。
  - **oneVPL 插件**（[qcom_vpl_iris.c](file:///home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/tools/qcdx_m3/qcom_vpl_iris.c)）：将 `AVEncCommonLowLatency=TRUE` / `BFrames=0` 提前至 `SetOutputType` 之前，并在 `CBR (rcMode == 0)` 下启用 `minInFlight = 1`（严格 1 进 1 出，0 帧缓冲）。
- **实测结果**：单帧测试（无第 2 帧、无 drain）H.264 & HEVC 均 100% 立即输出 `METransformHaveOutput`；真实 120fps 节拍 `2670×1200` HEVC 编码 `60/60` 帧时间戳严格 1:1 零滞后，**p50 = 4.42 ms、min = 4.05 ms、稳态均值 = 4.59 ms**；**Moonlight 实机客户端统计的端到端 Encode 时间由优化前 `12+ ms` 降至 `6 ms 以内`**（远低于 120fps 的 `8.33 ms` 帧预算），断流 5 秒后仍正常触发空闲断电（`state=0`）。

---

## 五、部署方式与已知注意点

- **部署**：仅需将 `libmfx64-gen.dll` 放置在 `C:\Windows\System32\libmfx64-gen.dll`（已部署至当前小米 15，并已集成进 `tools/package-qcdxkm8750-m3.py` 打包脚本的 `system32/` 目录）。安装/升级任意原版官方 Sunshine 均无需替换其目录内任何文件。
- **调试开关**：默认完全静默零日志开销；排障时可设环境变量 `QCOM_VPL_LOG=C:\path\to\vpl.log` 输出详细会话与编码日志。
- **已知观察**：高通闭源 `qcvidencarm64xmft*.DLL` 对运行期 `ICodecAPI(CODECAPI_AVEncVideoForceKeyFrame)` 返回 `S_OK` 但未主动下发立即 IDR（依赖约每 60 帧 / 1 秒周期 IDR），首帧 IDR 与动态码率调整均正常；后续如有 Moonlight 极端弱网秒级以内恢复需求，可在 KMD 侧进一步排查 `VED_CMD_PROCESS_FRAME` 的强制关键帧标志位。
