# 小米 15（`dada` / SM8750-AB / Adreno 830）高通官方 GPU 驱动适配与修复记录

本文档系统记录了在 **小米 15（`dada`，SM8750-AB / Adreno 830 `0x44050001`）** 运行 **Windows 11 ARM64 (`26300`)** 平台上，通过**开源 WDDM 2.9 内核驱动 `qcdxkm8750.sys` + 原装未修改高通官方 UMD（DX11 / DX12 / Vulkan）+ 开源用户态转发代理 `libgsluser.dll`**，从零打通桌面合成（DWM）、DX11/DX12、OpenGL-on-D3D12 以及原生 Vulkan 1.4.351 硬件加速与性能优化的完整排查过程、关键根因、已排除弯路与后续继续修复路线图。

> 更细粒度的二进制结构体偏移与报文布局规范见英文 ABI 规格书：[QCOM_ADRENO_KMD_UMD_ABI.md](./QCOM_ADRENO_KMD_UMD_ABI.md)。

---

## 1. 总体架构与仓库模块划分

全部改动严格限定于独立开发仓库 `xiaomi15-woa-qcom-adreno`（分支 `feat/dada-qcom-adreno`）及其子仓库 `sources/woa-oneplus-ace5-pro`（分支 `feat/dada-qcom-adreno`），**不触碰只读基线仓库 `xiaomi15-woa` 及受保护驱动文件**。

| 层级 | 文件 / 路径 | 职责说明 |
| --- | --- | --- |
| 开源 WDDM KMD 核心 | `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c` | WDDM 2.9 驱动入口、服务注册表参数加载、`QcdxEnsureUmdRegistryDefaults`、`CmRegisterCallbackEx` 32 位 WoW64 注册表透明重定向、`QcdxVsyncWorker`、`QcdxDisplayWorker` |
| 适配器与 ABI 上报 | `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter_info.c`<br>`sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_abi.h` | `DxgkDdiQueryAdapterInfo`、`1840B` `UMDRIVERPRIVATE`、`400B` MPO、Segment 1/2 布局、39-bit SMMU 能力上报 |
| 内存与 SMMU 页表 | `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_memory.c`<br>`sources/woa-oneplus-ace5-pro/src/qcom-gpu/mmu.c` | `QCTALLOCATIONINFO` 解析、`OpenAllocation` 回写、`FlagsWddm2` 缓存标志、`QcdxGpuPte`、ARM64 显式 `dc cvac` 页表刷写 |
| 提交与调度器 | `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_scheduler.c`<br>`sources/woa-oneplus-ace5-pro/src/qcom-gpu/gpu.c` | `0xCCAABBEE -> 0xFADCAB02 -> 0xCCCC0001` IB1 链式提交、跨进程 `TTBR0` 切换与 TLB 刷新、Gen8 跨 API `PREA` 寄存器隔离、DIRQL Fence |
| 显示与 DPU 路径 | `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_display.c`<br>`sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_dpu.c` | SM8750 DPU 12.0 原生零拷贝 120 Hz TE 直扫（支持线性 `mode=1` 与全链路 UBWC 5.0 硬件解压直扫 `mode=2`，异常自动回退 UEFI GOP），以及小米 15 DSI OLED 面板开关屏（`DadaPanelPower` `0x28`/`0x29`）与原生 Windows 亮度接口（`DXGK_BRIGHTNESS_INTERFACE`） |
| 调试 Escape | `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_escape.c`<br>`tools/qcdx_m3/qcdx_trace_dump.c` | `0xDD87` 环形 trace 读取工具 `QcdxTraceDump.exe`（实时查看频率、fault、分配、提交、DPU 状态） |
| 驱动 INF | `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf` | 当前最新已验证版本：`31.0.8750.81`（匹配 `ACPI\QCOM0F36` / `ACPI\DADG0830`，完整注册 64/32 位 UMD、默认开启 DPU12 120 Hz 直扫、支持原生 UBWC 5.0 全链路直扫、24–120 Hz 多刷新率与 LTPO 10/1 Hz 自动降频、按刷新率保位类 DC 调光/HBM 以及 SM8750 DPU12 DSPP 全硬件色彩管线（`REG_DMA v3.0 / LUTDMA` + `GAMUT v4.3` 17×17×17 3D LUT + `PCC v6.0` + `GC v2.0` + `PP Dither`），`NOCLOBBER` 保护升级不覆写注册表参数） |
| GSL 转发代理 | `tools/qcdx_m3/gsl_proxy.c` | 开源 ARM64 / x64 `libgsluser.dll` 代理，完整转发 228 个导出至原装 `libgsluser_qcom.dll`，仅在内存中修复 6 处 ABI/GSL 兼容问题 |
| Vulkan 隐式兼容层 | `tools/qcdx_m3/qcdx_vk_layer.c` | 为缺失的 `vkCmd*EXT` 扩展命令提供安全空桩、并对重复枚举的同一 Adreno 830 物理设备去重 |
| 构建、签名与校验 | `tools/package-qcdxkm8750-m3.py`<br>`tools/check_qcdxkm8750.py` | 一键编译 `qcdxkm8750.sys`、测试签名 `.cat`、打包官方未改动 Vulkan DLL + 代理层、执行 C17 ABI / 静态不变量 / PE 完整性检查 |

---

## 2. 硬件契约与必须遵守的安全红线

- **目标硬件**：Qualcomm Snapdragon 8 Elite (`SM8750-AB`) / Adreno 830 (`chip_id = 0x44050001`, `chipId = 0x70D500`, `chipRevId = 0xD5000014`, 12 MiB GMEM, 6 Shader Pipes, `highest_bank_bit = 16`, 39-bit SMMUv2, 最高频率 `1100 MHz`)。
- **PnP 要求**：高通官方 `libgsluser.dll` 要求 `VendorID == 0x4D4F4351` (`"QCOM"`)，因此 UEFI/DSDT 暴露 `ACPI\QCOM0F36\0`（同时 INF 兼容 `ACPI\DADG0830`）。
- **严格红线**：
  1. **严禁部署任何闭源高通 KMD**（如小米平板 8 Pro 提取的闭源 `qcdxkm8750.sys`），仅允许作离线静态逆向参考；
  2. **严禁对闭源高通 UMD DLL 做二进制打补丁**（`qcdx11arm64xum.dll`、`qcdx12arm64xum.dll`、`qcvkarm64xum.dll`、`libgsluser_qcom.dll` 等必须原封不动）；
  3. **严禁直接部署无代理的 `libgsluser_qcom.dll` 冒充 `libgsluser.dll`**，必须经由开源 `gsl_proxy.c` 转发；
  4. **每次修改 Windows 磁盘文件、驱动或注册表后必须执行 `Write-VolumeCache C`**，防止硬重启丢配置；
  5. **打包后必须跑通 `python3 tools/check_qcdxkm8750.py --artifact artifacts/m3-qcdxkm8750-stage/driver`（输出 `ALL CHECKS PASSED`）** 才允许部署到实机。

---

## 3. 分阶段排查与修复全历程（M1 → `31.0.8750.74`）

### 阶段一：KMD/UMD 二进制 ABI 逆向与开源原型（M1 + M2，`81cfa08` / `efcfb58`）
- 逆向分析高通官方 `qcdxkm8480.sys` / `qcdxkm8750.sys` 与 `qcdx11/12`、`qcvk`、`libgsluser.dll`，完整建立 [QCOM_ADRENO_KMD_UMD_ABI.md](./QCOM_ADRENO_KMD_UMD_ABI.md) 协议文档与编译期静态断言头文件 `qcdx_abi.h`：
  - `DXGKQAITYPE_UMDRIVERPRIVATE` 精确 `1840B` (`0x730`)，`abiMajor = 4, abiMinor = 0x3F`；
  - `QCTALLOCATIONINFO` 精确 `304B`（含多子资源扩展 `228 + 76 * N`）；
  - `SubmitCommandVirtual` 私有数据三层 TLV：`0xCCAABBEE` → `0xFADCAB02` → `0xCCCC0001`（IB1 链式提交，支持 `flags & 4` 打包偏移）、`0xCCCC0002`（时间戳）、`0xEEEE0002`（TLB 刷新）。
- 搭建独立开源 WDDM 2.9 驱动 `qcdxkm8750.sys`，并新增 `tools/check_qcdxkm8750.py` 与 `tools/package-qcdxkm8750-m3.py`。

### 阶段二：打通 WDDM 2.9 启动、崩溃修复与桌面点亮（M3.0–M3.2，`edd8597` → `af3dcf7`）
- **新增诊断通道（`edd8597`）**：实现内核环形日志 Escape `0xDD87` 与用户态抓取工具 `QcdxTraceDump.exe`，使每次 `QueryAdapterInfo`、`CreateAllocation`、`SubmitCommandVirtual`、GPU 频率与 `gpuFault` 均可无串口实时观测。
- **修复 `0x3B` VidMm 空指针蓝屏（`cde8a17`）**：修复 GpuMmu Node 0 上 VidMm DMA 池初始化空引用崩溃。
- **修复 Aperture 段集合与系统上下文 Present（`0e12388`）**：无条件配置 `DmaBufferSegmentSet = 2`，支持 `SystemContext` Present。
- **统一 UEFI GOP 线性显示层（`372052f` / `af3dcf7`）**：整合线性帧缓冲扫描输出；实现 `OpenAllocation` 私有数据回写（仅在 `Flags.Create` 时重写，避免破坏跨 API 共享纹理布局）；对齐 `FlagsWddm2`（`CpuVisible`、`Cached`、`AccessedPhysically`、`HardwareProtected`、共享主表面不可 CPU 可见不变量）。
- **解决官方 DX11/DX12 编译器芯片 ID 兼容**：公开版 `qcdx8480` 的 `qcgpuarm64xcompilercore.DLL` 缺少 `0x70D500` 分支，直接报 `0x70D500` 会导致 DX11/DX12 着色器编译失败。在 KMD 中配对上报 `chipId = 0x70D600` + 真实 `chipRevId = 0xD5000014`，并在 `Dx11UMD`/`Dx12UMD` 默认关闭 `0x8fc519b3 = 0`（禁用 gen2 UBWC 6.0，避免与物理 Adreno 830 UBWC 5.0 硬件不匹配导致 DWM 花屏/TDR），同时上报 `hwFeatureBits = 0`（宣告 Feature Level `12_1`，匹配 39-bit SMMU 限制）和 `gpuVaMode = 49`（关闭 DX12 47-bit 1:1 SVM，彻底解决 `VirtualAlloc2` 死循环泄漏 VAD）。

### 阶段三：打通 `libgsluser.dll` 转发代理与 `vulkaninfo`（`31.0.8750.4`，`893722e`）
- **根因定位**：
  1. 官方 `libgsluser.dll` 的 `conv_revid_to_chipid`（`0x1802B0838`）不包含 `0xD5000014`，导致 GSL 打开设备直接失败；
  2. 官方 `libgsluser.dll` 存在两处 `STATUS_PENDING` (`0x103`) Bug（`0x180598e70` 与 `0x180598b78`：`tbnz w0, #0x1f` 在检查 `0x103` 之前，因 `NT_SUCCESS(STATUS_PENDING) == TRUE` 导致永不等待 `PagingFenceValue`，GPU 抢先读未写完的页表引发 SMMU Fault）；
  3. `VKUMD` 与 `Dx11UMD`/`Dx12UMD`（`REG_DWORD`）不同，`qcvkarm64xum.dll` 严格要求注册表项类型为 **`REG_SZ`**。
- **开源修复（`tools/qcdx_m3/gsl_proxy.c`）**：
  - 通过 IAT / ARM64EC AuxIAT 仅拦截 `libgsluser_qcom.dll` 内部的 `D3DKMTQueryAdapterInfo`、`D3DKMTCreatePagingQueue`、`D3DKMTReserveGpuVirtualAddress`、`D3DKMTMapGpuVirtualAddress`、`D3DKMTOpenResourceFromNtHandle`；
  - 仅对 `libgsluser_qcom.dll` 改写兼容 `rev_id`，随后在 `gsl_device_getinfo(_ext)` 中恢复真实 Adreno 830 身份（`0x44050001`、12 MiB GMEM、`highest_bank_bit = 16`）；
  - 拦截 `STATUS_PENDING` 并等待 `PagingFenceValue` 后再返回 `0`；为 `[0x140000000, +64 MiB)` 零页保留区加护栏，防止与同进程 D3D12 WSI 冲突。
- **里程碑**：官方 `vulkaninfo --summary` 首次无错通过。

### 阶段四：打通原生 Vulkan 1.4.351 3D 渲染、GMEM 分块与跨 API 稳定共存（`31.0.8750.49`，`0f23618` / `a004aae`）
本阶段彻底解决了此前 Vulkan 渲染触发 GPU Fault、DWM 崩溃、花屏与应用闪退的全部关键 Bug：
1. **`pfp_ucode_ver` 16 位截断 Bug**：`libgsluser_qcom.dll` (`0x1802B69B8`) 使用 16 位 `ldrh` 读取 `UMDRIVERPRIVATE+0x19C`，把 32 位 SQE 微码版本 `0x01500081` 截断成 `0x0081`，低于 `qcvk` 阈值 `0x01500052`（`0x180429240`）导致 GMEM `CP_SET_DRAW_STATE` 缓冲未分配。在 KMD 中保持 `+0x19C = 0`，并在 `gsl_proxy.c` 的 `gsl_device_getinfo_ext` 中补回完整 32 位 `0x01500081`，原生 **12 MiB GMEM 硬件分块** 正常工作。
2. **Gen8 跨 API `PREA` 寄存器隔离（`gpu.c`）**：`qcdx11`（DWM）和 `qcdx12` 仅在创建上下文时发送一次 `PREA` 初始寄存器，而 `qcvk` 每次 3D 提交都会改写 `0xB309`/`0xAB00`/`0x980B` 及 bindless 基址。无隔离时 DWM 纹理采样必现 `TPL1 (FSYNR1 = 4)` 越界页表错误。修复方案：在 `GpuSubmitRootBatch` 上下文/根页表切换时，按 Gen8 管线归属（`CP_THREAD_CONTROL = 3` 对应 `BOTH`，`= 1` 对应 `BR`）发射 `CP_CONTEXT_REG_BUNCH (0x5C)` 恢复 DX11/DX12 默认值并清零残留指针。
3. **ARM64 SMMU 页表缓存一致性（`qcdx_memory.c`）**：SMMUv2 `CB0_TCR = 0x803019`（`IRGN0=0, ORGN0=0`）直接读 DRAM 不监听 CPU Cache，而 Windows ARM64 下 `KeFlushIoBuffers` 为空操作。新增 `QcdxFlushPageTable` 对修改过的页表逐缓存行执行 `dc cvac` + `dsb sy`，并在 `QcdxWorker` 跨进程切换 `RootPhysical` 时串行化与刷 TLB。
4. **Vulkan 隐式兼容层（`qcdx_vk_layer.c`）**：对部分应用未判空直接调用的 `vkCmdSetPolygonModeEXT` 等扩展函数提供安全空桩，并对 ARM64/x64 重复枚举的 Adreno 830 设备去重。
5. **跨 API 共享资源回填（`gsl_proxy.c` `fixup_shared_alloc_priv`）**：修复 `D3DKMTOpenResourceFromNtHandle` 跨 DXGI/Vulkan WSI 共享纹理时 `+0x20/+0x30/+0xB8/+0xC8` 为零的问题。
- **里程碑**：FurMark 2 Vulkan 720p/1080p 与桌面 DWM 稳定共存，实现 **`fault = 0`**。

### 阶段五：基础调度、120 Hz 异步扫描与 1100 MHz DCVS（`31.0.8750.52`，`3b46543`）
- 用户态根页表常驻、中断级（DIRQL）Fence 信号通知、异步 120 Hz 扫描框架与最高 1100 MHz GPU 动态调频（DCVS）。

### 阶段六：原生 Vulkan 性能深度优化（解决“Vulkan 比 OpenGL 还慢”，`31.0.8750.62`，`b622fb5` / `f34e818`）

#### 6.1 初始现象
- 同为 FurMark 2 `1280x720`，原生 `furmark-vk` 仅 **28–30 FPS**（`320x180` 仅 **33 FPS**，`furmark-knot-vk` 仅 **17 FPS**），反而远低于经 Mesa OpenGL-on-D3D12 转译的 `furmark-gl`（720p **43–49 FPS**，320p **79–82 FPS**，knot **22 FPS**）。

#### 6.2 二分隔离与根因定位
1. **先彻底排除 KMD / WSI / DXGI / DWM / Present 瓶颈**：
   - 将 120 Hz 高精度 VSync 通知线程（`QcdxVsyncWorker`）与 60 Hz 线性 GOP 拷贝线程（`QcdxDisplayWorker`）彻底解耦，并优化 `EvaluateLegacyMonitoredFences`、`QcdxWaitGpuIdleForUnmap`（`25 us`）及跳过冗余 DIRQL 同步；
   - 实测 `vk_wsi_clear` 720p 达 **4,848 FPS**（`MAILBOX`）/ **4,320 FPS**（`IMMEDIATE`）/ **119.4 FPS**（`FIFO`）；
   - 通过诊断 Vulkan 层 `vk_prof2` 跳过 128 层毛发 `vkCmdDrawIndexed(240000)`（保留全部 RenderPass、背景与真实 WSI Present），`furmark-vk` 实测达 **`320x180` = 5,090 FPS (`0.196 ms`)**、**`1280x720` = 3,068 FPS (`0.326 ms`)**、**`1920x1080` = 1,559 FPS (`0.641 ms`)**；
   - 绘制数量线性缩放测试（320p）：0 层 = `0.196 ms`、64 层 = `15.87 ms`（`0.245 ms/draw`）、128 层 = `30.30 ms`（`0.235 ms/draw`），**100% 证明瓶颈完全在 GPU 3D 执行模式，而非 KMD/WSI**。
2. **锁定主根因（+35% ~ +109% 增益）—— `qcvk` 并发分块可见性流溢出 vs `qcdx12` 自动直渲**：
   - `QcdxTrace` 抓到 `furmark-vk` 运行期间连续出现 `CREATE_ALLOC` 扩容：`1 MiB → 4 MiB → 8 MiB → 17 MiB → 34 MiB`（`a2 = 0x108000 → 0x420000 → 0x840000 → 0x1080000 → 0x2100000`），证实 1,024 万三角形撑爆可见性流（Visibility Stream）并被迫执行两遍顶点几何；
   - 逆向 `qcvkarm64xum.dll` 的 `A8xWorkload::DetermineRenderMode`（`0x180A87000..0x180A87A60`）与设置哈希函数（`h = ((h << 5) ^ (h >> 27)) ^ tolower(c)`，种子 `0x425534B3`），找到：
     - `0xe6ffd49a`（`forcePunt`）：强制全局直渲；
     - `0x25518fd7`（`enableConcurrentBinning`）：关闭并发分块仅恢复串行分块（320p 仅 33 → 42 FPS）；
     - **`0xbf4e2477`（`A8xSettings+0x196c`，默认 `0` 禁用）**：在 `0x180A875D4` 判断 `[x26+0x20] != 0` 且 `drawCount / [x26+0x20] <= threshold` 时自动切入 DirectRender（Reason 3）。设为 `"1"` 时，FurMark 类重几何纹理负载自动切直渲，而普通无纹理/混合负载保留 GMEM 分块。
3. **修复 `gsl_proxy` 与 `UMDRIVERPRIVATE` 两处 ABI 偏差**：
   - `libgsluser_qcom.dll`（`0x1802B6988`）实际从 **`UMDRIVERPRIVATE+0x36C`**（而非 `+0x388`）读取 `highest_bank_bit`；在 `qcdx_adapter_info.c` 同时填充 `+0x36C = 16`；
   - 原 `GSL_COMPAT_REVID_A8X = 0xD600010A` 经 `conv_revid_to_chipid` 映射为 `0x44060010`，未命中 `get_ubwc_mode_from_chip_id`（`0x1802B6B64`）导致打印错误日志并回落 `ubwc_mode = 2`；改为 **`0xD600020A`**（映射 `0x44060020`）后命中 A8xx 列表并正确返回 `ubwc_mode = 8`。

#### 6.3 已通过实机 A/B 验证排除的无效/负向方向（避免后续重复踩坑）
| 尝试方向 | 实机 A/B 结果 | 结论 |
| --- | --- | --- |
| `KgslRegFix = 1`（`UCHE_CACHE_WAYS=0x80000`, `TPL1_DBG_ECO_CNTL1=0x724`, 跳过 `RB_CCU_DBG_ECO_CNTL=0x2200`） | 320p CB 34→34 FPS，直渲 68→68 FPS（同频 967 MHz） | 无增益，不启用 |
| `KgslRegFix = 2`（强制全部 `Cached=0` / PTE `0xE43`） | 320p 直渲 68 → 61 FPS（**-10.3%**） | 负向；证明 `allocFlags & 0x80` 启用 `0xE47` 写回缓存有效 |
| `KgslRegFix = 4 / 12`（强制全部 Segment 2 `Cached=1` / PTE `0xE47`） | 320p 直渲 68 → 61–63 FPS（**-7% ~ -10%**） | 负向；对 `0x02000000` 流式/私有缓冲强开 CPU 缓存监听反而增加延迟，现有 `allocFlags & 0x80` 规则最优 |
| `vkAllocateMemory` 强行把 `memType=0` 重映射为 `memType=4 (HOST_CACHED)` | 320p 34 → 34 FPS | 无增益 |
| `gsl_proxy` 上报 `chip_id = 0x44060020`（gen2 编译器）代替 `0x44050001` | 320p 直渲 68 → 66 FPS | 略慢，保持原生 `0x44050001` |
| `preemptionCaps = 0`（关闭抢占能力位） | 320p CB 34→34 FPS，直渲 68→68 FPS | 无增益 |
| `VKUMD` `forceWaveSize` (`0x788644e5` = `1/2/3`)、`a8xLRZMode` (`0x3156226a` = `0/1/3`)、`enableConservativeZ` / `disableFastMath=0` | 均持平或略低于默认 `0`（自动） | 默认自动最优 |
| Mesa Dozen（`furmark-vk --gpu-index 1`，Vulkan-on-D3D12） | 720p 仅 **2 FPS**，320p 仅 **5 FPS** | 原生 `qcvk` 快 15–20 倍 |

### 阶段七：32 位（WoW64 x86 / CHPE）原生 D3D11、D3D12、OpenGL（FurMark 1）与 Vulkan 兼容性修复（`31.0.8750.63`）
- **现象**：运行 32 位 x86 图形程序（例如 FurMark 1 代 `FurMark.exe`，`Machine=0x014C`）时，GPU 不工作，程序强制回退至 CPU（WARP / GDI Generic）软件渲染。
- **定位到的 4 处根因**：
  1. **KMD 误报仅支持 64 位**：`qcdx_adapter_info.c` 中 `DXGKQAITYPE_64BITONLYCAPS` 硬编码返回 `c->SupportsOnly64Bit = 1`，导致 `dxgkrnl` 直接禁止 32 位 WoW64 进程使用硬件显卡驱动并回退 WARP；
  2. **INF 未注册 32 位 UMD**：`qcdxkm8750.inf` 的 `[ClearLegacyUmd]` 反而删除了 `UserModeDriverNameWoW`，且 `[QcdxUmdRegistry]` 未写入 `UserModeDriverNameWow`、`UserModeDriverCompilerWow`、`GpuStatisticsDriverNameWow`；
  3. **缺少 `WOW6432Node` 下的 UMD 注册表覆盖键**：32 位进程读取 `HKLM\SOFTWARE\QCOM\Drivers\...` 会被 WoW64 重定向至 `HKLM\SOFTWARE\WOW6432Node\QCOM\Drivers\...`，之前 `WOW6432Node\QCOM\Drivers\Dx12UMD` 完全缺失（缺少禁用 48-bit VA 分区的 `0xdb692cfd = 0` 和关闭 gen2 UBWC 6.0 的 `0x8fc519b3 = 0`），`Dx11UMD` 也缺失 `0xf0181c04` / `0xdc994e62`；
  4. **32 位 UMD 版本错配**：机内 `C:\Windows\SysWOW64` 与 `C:\Windows\SyChpe32` 残留旧版 `32.0.141.0`（SM8750，不认识 KMD 默认上报的 `chipId=0x70D600`），与 64 位正在使用的 `32.0.181.0`（`qcdx8480`）不匹配。
- **32 位 Vulkan 架构说明（重要透明结论）**：
  - 核查高通官方 `Qualcomm_Adreno_Driver-v2026.10.1.exe`（`qcdx8480` 与 `qcdx8380` 全部 143 个文件）及 SM8750 `32.0.141.0` 后确认：**高通在 Windows on ARM64 上从未发布过 32 位原生 `qcvk` ICD 或 32 位 `libgsluser.dll`**（仅提供 64 位 ARM64/x64 `qcvkarm64xum.dll`）；
  - 因此在 WoA 平台上，**32 位 Vulkan** 通过系统自带的 `Microsoft.D3DMappingLayers`（Mesa Dozen `dzn_icd.x86.json` → `x86\vulkan_dzn.dll`）运行于原生 32 位 `qcdx12x86um.dll`（CHPE ARM64 加速）之上，由 `SysWOW64\vulkan-1.dll` 自动发现，无需额外手工配置；而 32 位 D3D11、D3D12 均为**原生高通 CHPE 硬件驱动**，32 位 OpenGL（含 FurMark 1）经 `x86\OpenGLOn12.dll` 走原生 32 位 D3D12 硬件渲染。
  - 注意：`vulkan_dzn.dll` 的 `wsi_win32_init_wsi` 会调用 `dcomp.dll!DCompositionCreateDevice`，因此 32 位 Dozen Vulkan 必须在交互式桌面会话（Session 1）中运行（在无 DWM 的 SSH Session 0 下会静默返回 `VK_ERROR_INITIALIZATION_FAILED` `-3`）。
- **核心修复（`31.0.8750.63`）**：
  1. `qcdx_adapter_info.c`：`DXGKQAITYPE_64BITONLYCAPS` 改为 `c->SupportsOnly64Bit = 0`；
  2. `qcdx_miniport.c`：`QcdxEnsureUmdRegistryDefaults` 抽离为对称函数 `QcdxSyncUmdRegistryTree`，同时同步 64 位 `SOFTWARE\QCOM\Drivers\{Dx11UMD,Dx12UMD,VKUMD}` 与 32 位 `SOFTWARE\WOW6432Node\QCOM\Drivers\{Dx11UMD,Dx12UMD,VKUMD}`；
  3. `qcdxkm8750.inf`：移除删除 `UserModeDriverNameWoW`，以 `NOCLOBBER` 注册 `UserModeDriverNameWow`（`"<>","qcdx11x86um","qcdx11x86um","qcdx12x86um"`）、`UserModeDriverCompilerWow`（`"qcdx12x86um"`）、`GpuStatisticsDriverNameWow`（`"qcdxsdx86"`），并同步写入 `WOW6432Node` 基线项；
  4. `tools/package-qcdxkm8750-m3.py`：打包时从官方驱动包同步提取原装未改动的 12 个 `32.0.181.0` 32 位 x86 + CHPE DLL 至 `artifacts/m3-qcdxkm8750-stage/wow64/{syswow64,sychpe32}/`（按 `qcdx8480.inf` 命名规则，将 `*chpe*.dll` 映射为 `SyChpe32\*x86*.dll` 启用 ARM64 混合原生加速）。

### 阶段八：长稳烤机黑线闪动与 1 分钟断崖降频修复（`31.0.8750.64`）
- **现象**：运行 FurMark 1 约 1 分钟后，帧率降至初始 ~70%，且物理屏幕出现黑线闪动。
- **实证诊断**：
  1. 在烤机 60 秒时刻于 Session 1 连拍 6 张全分辨率桌面截图，确认 **DWM 渲染画面本身完全正常（0 行黑线）**；
  2. 定位到黑线根因位于 `qcdx_display.c` 的 UEFI GOP 扫描竞态：`QcdxNotifyVsync`（120 Hz）不等 `QcdxDisplayCopyScanout`（60 Hz，从 `MmWriteCombined` 读取 12.8 MB）完成就直接向 `dxgkrnl` 上报新主表面地址 `ScanoutAddress`，导致 DWM 误判旧主表面已空闲并立即将其清黑重绘，清黑横条被拷贝至物理屏帧缓冲；
  3. 每 2 秒高频采样抓到 `policy.h` 在 `108°C` 时从 `660 MHz`（Band 3）直接骤降至 **`160 MHz`**（Band 4，4.1 倍断崖），随后反复在 `832 <-> 160 MHz` 之间锯齿震荡，拖累 1 分钟后帧率暴跌至 29–35 FPS。
- **核心修复（`31.0.8750.64`）**：
  1. `qcdx_adapter.h` + `qcdx_display.c`：新增 `PresentedAddress`，仅在 `QcdxDisplayCopyScanout` 完整拷完主表面并执行 `KeMemoryBarrier()` 后才在 DIRQL 推进 `PresentedAddress`，`QcdxNotifyVsync` 在 GOP 模式下仅上报 `PresentedAddress`，彻底消除 DWM 中途清黑复写竞态；同时将 `QcdxDisplayWorker` 优先级提至 `LOW_REALTIME_PRIORITY - 2` 防止烤机时拷贝线程被用户态抢占；
  2. `policy.h`（仅 `#ifdef QCDX_KM_8750`，不改动 `dada_adreno`）：使用 `perf-table.h` 真实低压高效频点构建 7 档平滑温控阶梯（`967 / 832 / 734 / 660 / 525 / 389 / 160 MHz`，其中 `525 MHz` 电压档从 `144` 降至 `80` 显著降温同时维持高吞吐，`113°C` 保留 `160 MHz` 硬安全底线）。
- **72 秒实机对比验收**：
  - FurMark 1 72 秒总渲染帧数：`2,957` 帧（41.1 FPS，频繁跌至 `160 MHz`）→ **`3,790` 帧（52.6 FPS，+28.2%）**，40–70 秒全程平滑收敛在 **`525 MHz`**、`0` 次跌入 `160 MHz`、`fault = 0`；
  - 紧接 72 秒烤鸡热机状态回归 64 位 FurMark 2 (`furmark-vk` 720p)：**35 FPS（max 43）**，`fault = 0`。

### 阶段九：原生 Adreno 830 全局 UBWC 5.0 压缩与 DPU 12.0 全链路硬件压缩直扫打通（`31.0.8750.67` → `31.0.8750.72`）
- **背景与突破**：
  - 配套原装未改动的 SM8750 官方 UMD（`32.0.141.366`，含原生 `0x70D500` Adreno 830 编译器及 64/x64/32 位 WoW64/CHPE 完整组件）后，设置 `ChipIdOverride = 0x70D500` 与 `EnableVerifiedNative830Ubwc = 1`，首先打通了 Segment 2 离屏与跨 API 共享表面全链路 **UBWC 5.0**（此时 `EnableDpuUbwc = 0`，主表面保持线性供 DPU 12.0 直扫）。
  - 随后推进 **阶段 4（`EnableDpuUbwc = 1`，主平面也开启 UBWC 5.0 硬件解压直扫，`mode = 2`）**，通过联合逆向 `qcdx11arm64xum.dll`、`qcdxkm8750.sys`、`qcdxkm8480.sys`、上游 Linux `msm_mdss_setup_ubwc_dec_50` 与实机 Segment 1 内存探针，一次性定位并修复了全部 3 处关键硬件/ABI 根因：
    1. **`QCTALLOCATIONINFO` Plane 0 UBWC 5.0 元数据偏移解析（`qcdx_display.c`、`qcdx_abi.h`）**：
       - 实证 SM8750 DX11 主表面在 `subresources[0]` 中将 Plane 0 UBWC 5.0 标志缓冲大小与步长放在 **`planarOffset1 (+0x110) = 0x00015000`**（即像素载荷起始偏移）与 **`planarPitch1 (+0x114) = 0x80`（128 字节）**，而 `offsetBytes (+0x100) = 0x0` 指向标志缓冲起始地址；
       - 修正 `QcdxAllocIsUbwc()`、`QcdxAllocIsTiled()`（同步支持 `QCT_ALLOC_FLAG_MACROTILE = 1u << 25`）及 `SetVidPnSourceAddress()`，令 `SRC2_ADDR (+0x1C) = segPhys + candOff`（`+0x00000`）、`SRC0_ADDR (+0x14) = segPhys + candOff + planarOffset1`（`+0x15000`）、`YSTRIDE0 = 4864`、`YSTRIDE1 = 128`；并在 `ProgramFlipPipes()` 中同步写入完整 `SSPP_SRC_IMG_SIZE (+0x04) = (2670 << 16) | 1200`。
    2. **MDSS 全局 UBWC 5.0 解码器版本寄存器（`qcdx_dpu.c`）**：
       - 小米 15 UEFI 默认把 `REG_MDSS_UBWC_CTRL_2`（`0xAE00150`）留在 **`3`（UBWC 4.3）**，导致 DPU 12.0 仅能正确解出单色常量块（如纯白背景），而所有经过 UBWC 5.0 压缩的 `16×4` 图像块全部变黑灰块；
       - 映射 `0xAE00000`（`d->Mdss`），在 SM8750 DPU 12.0（`HwVersion == 0xC0000000`）启用 `EnableDpuUbwc` 且 `ChipIdOverride == 0x70D500` 时，保留 UEFI 已校验的 `0xAE00144`（`MDSS_UBWC_STATIC = 0x0000103E`），将 **`0xAE00150` 编程为 `4`（UBWC 5.0）**、**`0xAE00154`（`MDSS_UBWC_PREDICTION_MODE`）编程为 `1`**，并在 `QcdxDpuRestoreRegisters()` / `QcdxDpuStop()` 中无泄漏还原原值与释放映射。
    3. **DPU 12.0 UBWC 5.0 `SSPP_SRC_UNPACK_PATTERN (+0x34)` 通道顺序（`qcdx_dpu.c`）**：
       - 对齐 `qcdxkm8750.sys`（`0x1401670c0..0x140167104` + `0x1400f7530`，`UBWC_VER == 2` 时交换字节 0 与字节 2：`0x03020001 → 0x03010002`），更新 `ComputeUbwcUnpack()` 统一输出 `0x03010002`；
       - 同时修复 `SSPP_UBWC_ERROR_STATUS (+0x138)` 锁存逻辑（清零前先读取上一帧硬件错误状态并在 `QcdxDpuFillInfo()` 合并实时读值），`qcdxkm8750.inf` 升级至 `31.0.8750.72` 并对关键参数改用 `NOCLOBBER` (`0x00010003`)，`UbwcBootAttempts` 守卫触发回滚时同步清零 `EnableDpuUbwc`。
- **实机全链路 UBWC 5.0 验收结果（`31.0.8750.72` + `32.0.141.366` UMD，小米 15 肉眼确认桌面清晰、色彩准确、120 Hz 丝滑无异常）**：
  - 实时 DPU 硬件遥测：`DPU: enabled=1 ubwc=1 initSt=0x00000000 proof=0x00001FFF mode=2 tile=0x00000291 fmt=87 pitch=4864 mpitch=128 ubwcErr=0x00000000`、`hwVer=0xC0000000 mdssUbwc=0x0000103E ctrl2=0x00000004 bwc=0x00000001`；
  - 完整 5 项基准回归后累计计数器：**`submit = 24,758`、`alloc = 7,249`、`fault = 0`、`ubwcFlips = 8,228 / 8,229`、`ubwcErr = 0x00000000`、`gopFallbacks = 0`、`tePeriod ≈ 8.17 ms`（120 Hz 硬件 TE 稳定锁步）**：

| 基准测试项（每轮 10 秒，Session 1 交互桌面） | GPU UBWC 5.0 + 线性主平面 (`EnableDpuUbwc=0`) | 全链路 DPU 12.0 UBWC 5.0 直扫 (`EnableDpuUbwc=1`, `mode=2`) | 相对提升 |
| --- | --- | --- | --- |
| FurMark 2 `furmark-vk` `1280×720` | Score `395`（40 FPS，min 37 / max 46） | **Score `452`（45 FPS，min 44 / max 49）** | **+14.4%** |
| FurMark 2 `furmark-gl` `1280×720` | Score `462`（47 FPS，min 44 / max 54） | **Score `519`（52 FPS，min 51 / max 55）** | **+12.3%** |
| FurMark 2 `furmark-knot-vk` `1280×720` | Score `198`（20 FPS，min 19 / max 26） | **Score `224`（23 FPS，min 22 / max 28）** | **+13.1%** |
| FurMark 2 `furmark-vk` `1920×1080` | Score `265`（27 FPS，min 26 / max 32） | **Score `290`（30 FPS，min 28 / max 34）** | **+9.4%** |
| 32 位 WoW64 `FurMark 1.39.3.0` (`1254×649`, 10s) | — | **`595` 帧（`59.5 FPS`），`fault = 0`** | PASS（零回归） |

### 阶段十：32 位 WoW64（FurMark 1 / 32 位 DX11 & DX12）背景与图块花屏根因定位与彻底修复（`31.0.8750.73`）
- **故障现象**：
  - 开启 64 位原生 Adreno 830（`ChipIdOverride = 0x70D500` + `EnableVerifiedNative830Ubwc = 1`）后，无论 `EnableDpuUbwc` 为 `0` 或 `1`，32 位 WoW64 `FurMark 1.39.3.0`（OpenGL-on-D3D12）背景出现严重 `4×4`/`8×4` 像素块花屏（甜甜圈主体正常）；同机编写最小无头复现器 `D3d11Suite32.exe`（纯 32 位原生 DX11 离屏 RT → Staging 回读）与 `Gl2Fast32.exe`（32 位 OpenGLOn12 `glReadPixels`）均在进入 DWM/DPU 前即复现同样图块错误（纯色通过，含多插值变量的非纯色图块出错 `5,302 ~ 6,112 / 16,384` 像素），100% 排除 DPU、DWM 与 `OpenGLOn12` DXIL 问题。
- **真正根因**：
  - 高通 32 位 `qcdx12x86um.dll` / `qcdx12chpeum.dll` 在 `A8xSettings::InitChipOverrides`（`0x100c3142`）及 `qcdx11x86um.dll` 的芯片映射表（`0x1011ec41`）中均未编译 `0x70D500`（`a8xx_gen1` / UBWC 5.0），故 KMD 在 `qcdx_adapter_info.c` 通过 `IoIs32bitProcess(NULL)` 为 32 位进程返回兼容 ID `0x70D600`（`a8xx_gen2` / **UBWC 6.0**），并在 `HKLM\SOFTWARE\WOW6432Node\QCOM\Drivers\{Dx11UMD,Dx12UMD}` 写入 `0x8fc519b3 = 0` 以期关闭 32 位 UBWC 6.0。
  - 然而反汇编证实：`qcdx11x86um.dll` 与 `qcdx12x86um.dll` 中全部 `RegOpenKeyExA("Software\\QCOM\\Drivers\\Dx1[12]UMD", ...)` 均显式传入 **`samDesired = 0x101`（`KEY_QUERY_VALUE | KEY_WOW64_64KEY`）**，**直接绕过 `WOW6432Node`** 读取了 64 位原生 UBWC 5.0 注册表树（其中 `0x8fc519b3` 已删除 = 默认开启 UBWC）！
  - 于是 32 位进程在物理 Adreno 830（UBWC 5.0）硬件上错误启用了 `a8xx_gen2` **UBWC 6.0** 压缩：纯色块走常量快速清除元数据不暴露，非纯色块在 UBWC 6.0 编码与物理 UBWC 5.0 解压间失配，表现为 `4×4`/`8×4` 块花屏。
- **修复方案（零 UMD 魔改、零 64 位性能妥协）**：
  - 在 `qcdx_miniport.c` 中注册微软 WDK 标准内核注册表回调 `CmRegisterCallbackEx`（`QcdxWow64UmdRegCallback` + `RegNtPreOpenKeyEx` + `STATUS_CALLBACK_BYPASS`，卸载时由 `CmUnRegisterCallback` 干净注销）：
    - 仅当 `ChipIdOverride == 0x70D500`、调用方为 32 位用户态进程（`CheckAccessMode == UserMode && IoIs32bitProcess(NULL)`）且为只读打开精确的 64 位键 `\REGISTRY\MACHINE\SOFTWARE\QCOM\Drivers\{Dx11UMD,Dx12UMD,VKUMD}` 时，透明重定向至 `\REGISTRY\MACHINE\SOFTWARE\WOW6432Node\QCOM\Drivers\{Dx11UMD,Dx12UMD,VKUMD}`（其中 `0x8fc519b3 = 0`）；
    - 对 64 位进程、内核打开及写操作零拦截零开销，64 位继续完整保持原生 Adreno 830 UBWC 5.0 + DPU 12.0 全链路 UBWC 5.0 硬件解压直扫。
- **实机验收结果（`31.0.8750.73` + `32.0.141.366` UMD，`ChipIdOverride=0x70D500`、`EnableVerifiedNative830Ubwc=1`、`EnableDpuUbwc=1`）**：
  - 32 位 `D3d11Suite32.exe` 全部 7/7 项：`ok = 16384 / 16384`（`badR = badG = badB = badA = 0`）；
  - 64 位 `D3d11Suite64.exe` 全部 7/7 项：`ok = 16384 / 16384`（零错误）；
  - 32 位 Session 1 `Gl2Fast32.exe`（OpenGLOn12）：从 `bad = 5302` 降至 **`bad = 0`**；
  - 32 位 `FurMark 1.39.3.0`（`800×600`，`72 FPS`）实机截屏验证：金色立体隧道背景、甜甜圈主体、左下角标志与半透明 HUD 框完全清晰锐利、零花屏；
  - 紧接 64 位 `FurMark 2`（VK + GL）与全套验收后 `QcdxTraceDump` 遥测：**`submit = 19,877`、`fault = 0`、`mode = 2`、`ubwcFlips = 5,128 / 5,129`、`ubwcErr = 0x00000000`、`gopFallbacks = 0`**。
- **补充修复（`qcdx_vk_layer.c`：`FurMark_GUI.exe` 闪退修复）**：
  - 崩溃转储定位到 `FurMark_GUI.exe`（x64）在枚举所有 Vulkan 物理设备后逐一调用 `vkCreateDevice`，其中微软兼容包注册的冗余 `Microsoft Direct3D12 (Qualcomm Adreno 830)`（`vulkan_dzn.dll`，因 DXGI `vendorID = 0x4D4F4351` 与原生 `qcvk` 的 `0x5143` 不同而未被微软 `dzn_layer` 自动去重）在初始化/销毁时调用了 `ID3D12CommandQueue::ExecuteCommandLists(0, NULL)`，触发高通 `qcdx12arm64xum.dll + 0x3422c0`（`DxCmdQueue::ExecuteCommandLists` 漏判 `NumCommandLists == 0` 直接解引用 `ppCommandLists[0]`）空指针崩溃（`0xC0000005`）；
  - 在开源隐式层 `tools/qcdx_m3/qcdx_vk_layer.c` 的 `layer_EnumeratePhysicalDevices` 中，当原生 Adreno 830（`0x5143 / 0x36334630`）存在时，同步隐藏冗余的 `vulkan_dzn` Adreno 830 设备（`0x4D4F4351 / 0x36334630`）；重编部署 `qcdx_vk_layer_{arm64,x64}.dll` 后，实机直接启动 `FurMark_GUI.exe` 完整弹出主界面（`Geeks3D FurMark 2.10.2`，正确识别 `Qualcomm Adreno 830 KMD Prototype`），`scripts INIT execution: OK`，`CrashCount = 0`。

### 阶段十一：锁屏/熄屏面板下电（MIPI DCS `0x28`/`0x29`）与原生亮度接口打通（`31.0.8750.74`）
- **故障现象**：按电源键锁屏/息屏时，屏幕不会真正变黑，而是定格在锁屏前的最后一帧；同时系统 `WmiMonitorBrightness` 亮度滑块未暴露。
- **根因**：`qcdx_miniport.c` 的 `SetPowerState(uid == 0, PowerDeviceD3)` 此前仅将软件标志 `a->Visible` 置为 `FALSE` 就直接返回，未向小米 15 DSI0 控制器（`0xAE94000`）发送 MIPI DCS `0x28`（Display Off）/ `0x29`（Display On）；`QueryInterface` 也直接返回 `STATUS_NOT_SUPPORTED`。
- **修复**：
  - 在 `tools/build-dada-accelerators.py` 中为 `qcdxkm8750` 链接复用同仓库已硬件验证的 `src/dada-display/command.c` 与 `te.c`；
  - 在 `qcdx_display.c` 中实现 `QcdxDisplaySetPower()` 与 `QcdxBrightnessInterface()`（接入 `qcdx_miniport.c` 的 `SetPowerState` 与 `QueryInterface`）：
    - 息屏（`D3`）前先暂停新 DPU 提交并通过 `QcdxDpuPreparePanelOff()` 排空在途翻页事务（防止面板停发 TE 后触发 DPU 超时回退 GOP），再带忙重试发送 `DadaPanelPower(FALSE)`（MIPI DCS `0x28`）；
    - 唤醒（`D0`）时发送 `DadaPanelPower(TRUE)`（MIPI DCS `0x29`）、恢复当前硬件 DBV 亮度并通过 `QcdxDpuNotifyPanelOn()` 立即拉起 DPU 12.0 翻页；
    - 通过 `DXGK_BRIGHTNESS_INTERFACE` 暴露 0–100 共 101 级亮度控制，首次读取直接从面板 DCS `0x52` 同步真实亮度。
- **实机验收（`31.0.8750.74`）**：
  - `WmiMonitorBrightness` 正常上线（`Active = True`、`Levels = 101`、实时同步面板当前亮度 `CurrentBrightness = 9`）；
  - Session 1 触发显示器熄屏（`SC_MONITORPOWER = 2`）2 秒后自动唤醒，唤醒后 `QcdxTraceDump` 保持 `DPU: enabled=1 ubwc=1 mode=2`、`ubwcFlips = 78 / 79`、`ubwcErr = 0x00000000`、`gopFallbacks = 0`、`fault = 0`、`tePeriod ≈ 8.20 ms`（120 Hz）。

### 阶段十二：多刷新率切换（`24 / 30 / 40 / 60 / 90 / 120 Hz`）与 LTPO 静置自动降频（`24 / 10 / 1 Hz`）（`31.0.8750.77`）
- **背景与面板 DT 调研**：
  - 小米 15 O3 面板设备树（`mdss_dsi_o3_42_0d_0a_dsc_cmd`）在 `0x71 01 <skip> 00` 帧跳过编码（`120 / (skip + 1)`）下，除固定档 `24 / 30 / 40 / 60 / 90 / 120 Hz` 外，原生支持 **`10 Hz`（`skip = 0x0b`）**与 **`1 Hz`（`skip = 0x77`）**。
- **核心改动**：
  - **`src/dada-display/command.c`**：增加 `TransferRetry`（`STATUS_DEVICE_BUSY` 最多 16×1 ms 重试）、`DadaPanelSetRateSkip()`（支持 `120 / 90 / 60 / 40 / 30 / 24 / 10 / 1 Hz`）以及原厂 ADFR 序列 `DadaPanelSetAutoLtpo(10 / 1)`；
  - **`src/qcom-gpu/wddm/qcdx_display.c`**：
    - 使用 `DXGK_VIDPN_INTERFACE_VERSION_V1`（`DadaInitializeTargetModeV1`）在 `TargetModes` 与 `RecommendMonitorModes` 中暴露 `24 / 30 / 40 / 60 / 90 / 120 Hz` 六档模式（`TotalSize = 1264×2760`，与小米 15 EDID 对齐）；
    - `CommitVidPn` 读取固定目标刷新率并调用 `QcdxDisplaySetTargetRate`（冷启动首次 120 Hz 走零 DSI I/O 的 `SyncOnly` 路径，并实时热重载 LTPO 注册表参数 `QcdxReloadLtpoConfig`）；
    - `QcdxDisplayWorker` 周期执行 `QcdxDisplayLtpoTick`（带 20 秒开机保护窗口，避免启动阶段操作面板 DSI）：无翻页超过 `LtpoIdleDelayMs` 后自动降至 `LtpoIdleHz`，`SetVidPnSourceAddress` 收到新帧翻页时立刻置 `LtpoWakePending` 唤醒回目标刷新率；`QcdxDisplayStop` 卸载前自动恢复 `120 Hz`；
    - 冷启动安全加固：`QcdxBrightnessGet` 不再在开机早期主动触发 DSI/DISPCC I/O，`SetPowerState` 显式跳过关机/重启电源动作（`PowerActionShutdown*`）。
  - **`src/qcom-gpu/wddm/qcdx_dpu.c`**：
    - 将 `DpuTimerPoll` 的 `d->Period` 接受范围拓宽至 `60,000..12,000,000`（`166 Hz..0.83 Hz`）并支持大幅频率跳变即时跟踪；
    - **关键修复（跨升频周期超时保护）**：MIPI 命令模式 `0x71` 跳过数在**下一个 TE 沿**才锁存，从 `10 Hz`（≤100 ms）或 `1 Hz`（≤1000 ms）唤醒回 `120 Hz` 时，若立即将 `TxDeadline` 缩回 60 ms 会导致 `AdvanceTransaction` 误判 `STATUS_IO_TIMEOUT` 回退 GOP；新增 `PrevSlowPeriod` / `SlowPeriodHoldUntil` 在升频过渡期保持安全超时下限并延长在途事务截止时间，同时修正基准余量为真 `200 ms`（`2,000,000` × 100 ns）。
  - **`src/qcom-gpu/wddm/qcdx_miniport.c` & `qcdxkm8750.inf`**：新增 `EnableLtpoIdle`、`LtpoIdleHz`、`LtpoIdleDelayMs` 参数（默认 `EnableLtpoIdle=1`、`LtpoIdleHz=10`、`LtpoIdleDelayMs=1500`，支持切换 `1 / 10 / 24 / 30 / 40 / 60 Hz`，均带 `NOCLOBBER` 升级保护）。
- **实机验收（小米 15，`31.0.8750.77` + DPU 12.0 UBWC 5.0 `mode=2`，连续两次冷启动通过）**：
  - **6 档显示模式枚举与切换（Session 2 `EnumDisplaySettingsEx` / `ChangeDisplaySettingsEx`，`TOTAL=6`，全部 `rc=0`、`gopFallbacks=0`、`fault=0`）**：
    - `120 Hz`：`tePeriod = 81,622`（`122.5 Hz`）
    - `90 Hz`：`tePeriod = 110,714`（`90.3 Hz`）
    - `60 Hz`：`tePeriod = 163,402`（`61.2 Hz`）
    - `40 Hz`：`tePeriod = 246,691`（`40.5 Hz`）
    - `30 Hz`：`tePeriod = 328,795`（`30.4 Hz`）
    - `24 Hz`：`tePeriod = 409,764`（`24.4 Hz`）
  - **LTPO 静置自动降频 + UBWC 5.0（`mode=2`）实测**：
    - **`24 Hz` 档**：静置 `tePeriod ≈ 409,764`（`24.4 Hz`），翻页即刻回升 `120 Hz`，`gopFallbacks = 0`；
    - **`10 Hz` 档**：静置实测 **`dEdges = 10/s`**、`tePeriod = 985,748`（**`10.14 Hz`**），唤醒回 `120 Hz`（`tePeriod = 81,958`），全程 **`mode = 2`、`ubwcErr = 0`、`gopFallbacks = 0`、`fault = 0`**；
    - **`1 Hz` 档**：静置实测 **`dEdges = 1/s`**、`tePeriod = 9,999,010`（**`1.0001 Hz`**），唤醒回 `120 Hz`（`tePeriod = 82,426`），全程 **`mode = 2`、`ubwcFlips = 1,971`、`ubwcErr = 0`、`gopFallbacks = 0`、`fault = 0`**；
    - **选型建议**：因手动 `0x71` 跳过模式在下一次 TE 沿才锁存新刷新率，`1 Hz` 档在极端相位下首帧唤醒延迟最长可达 ~1000 ms，而 **`10 Hz` 档最长仅 ~100 ms（平均 ~50 ms）且已降低 12× TE/DPU 刷新带宽**，日常推荐 `LtpoIdleHz = 10`（追求极致顺滑可选 `24`，极限省电可选 `1`）。

### 阶段十三：高亮度激发（HBM）、按刷新率保位类 DC 调光与 `Xiaomi15Display` 协议打通（`31.0.8750.78`）
- **背景与硬件发现**：
  - 分析小米 15 O3 面板设备树 `active-panel.dts` 发现，寄存器 `0x6c` 为 2-bit 位域：`bit 0` 表示基础时序族（`0` = 120/60/40/30/24/10/1 Hz，`1` = 90 Hz），`bit 1` 表示类 DC 调光（`1` = DC ON，`0` = DC OFF；120 Hz 族 `0x02/0x00`，90 Hz 族 `0x03/0x01`）；若切刷新率/LTPO 时硬编码 `0x6c`，会悄然覆写用户的 DC 调光状态或打乱 90 Hz 模式。
- **核心改动**：
  - **`src/dada-display/command.c`**：新增按刷新率保位的 `DadaPanelSetDcDimmingForRate(enable, hz, irq)`（LP 模式 + 忙重试，完全对齐原厂 DT）与 `DadaPanelSetRateSkipEx(hz, dcDimming, completed, irq)`，保证多刷新率切换与 LTPO 120↔10↔1 Hz 全程保持 `0x6c bit 1` DC 调光状态不被覆写。
  - **`src/qcom-gpu/wddm/qcdx_display.c` & `qcdx_adapter.h`**：
    - 复用 `color-config.h`（`DADA_COLOR_CONFIG` / `DADA_COLOR_STATUS`），兼容现有 `C:\ProgramData\Xiaomi15Display\config.bin` 与 `status.bin` 协议（含 15 秒冷启动延迟保护，开机早期零文件/DSI I/O；活动期 250 ms、LTPO 静置期 500 ms 仅读 16B 头部检查 `Generation` 变化，仅在状态变化时回写 `status.bin`）；
    - `QcdxPanelApplyStateLocked()` 升级调用 `DadaPanelBrightnessEx(dbv, allowHbm, ...)`（SDR `DBV 25..2731`，开启 `DADA_COLOR_FLAG_VIDEO_HBM` + `VideoBoostPct` 后最高激发至 `DBV 5200`，并回读 DCS `0x52` 校验实际硬件 DBV）及 `DadaPanelSetDcDimmingForRate()`；
    - 首次初始化先读硬件 DCS `0x52` 同步真实亮度，避免冷启动 15 秒后首次轮询导致亮度跳变；熄屏（`D3`）唤醒（`D0`）后自动恢复当前亮度/HBM 与类 DC 调光状态；记录 `0xFA` trace 事件。
  - **配套 CLI 工具（`tools/qcdx_m3/qcdx_te_mon.c` & `qcdx_panel_ctl.c`）**：新增零依赖原生 ARM64 命令行工具 `QcdxTeMon.exe`（SSH 实时观测物理 TE 频率/周期/翻页率/UBWC 状态，零翻页不唤醒 LTPO）与 `QcdxPanelCtl.exe`（`status` / `dc on|off` / `hbm 0..100`），并接入 `tools/package-qcdxkm8750-m3.py` 自动构建。
- **实机验收（小米 15，`31.0.8750.78` + DPU 12.0 UBWC 5.0 `mode=2` + LTPO 10 Hz，冷启动一次通过）**：
  - 开机自动同步 `config.bin` 并回写 `status.bin`：`Brightness=14% DBV=404 PeakNits=100 HBM=OFF DC=ON AppliedGen=2798`（零亮度闪跳）；
  - 类 DC 调光实测：`dc off` → `DC=OFF (Gen 2799, Flags=0x08)`，`dc on` → `DC=ON (Gen 2800, Flags=0x48)`；
  - HBM 高亮度激发实测（80% 亮度下）：
    - `SDR 80%`：`DBV = 2190`，`PeakNits = 481`，`HBM = OFF`；
    - `HBM 50%`：**`DBV = 3425`**，**`PeakNits = 803`**，`HBM = ON`（DCS `0x52` 硬件回读校验通过）；
    - `HBM 100%`：**`DBV = 4659`**，**`PeakNits = 1165`**，`HBM = ON`（DCS `0x52` 硬件回读校验通过）；
    - `HBM OFF`：平稳退回 `DBV = 2190`，`HBM = OFF`；
  - 全程共存体检（`QcdxTraceDump` + `QcdxTeMon`）：**`DPU: enabled=1 ubwc=1 mode=2`、`ubwcFlips = 2,128 / 2,131`、`ubwcErr = 0x00000000`、`gopFallbacks = 0`、`fault = 0`**，LTPO 持续在 **`10.05–10.17 Hz ↔ 120.88 Hz`** 之间平稳升降。

### 阶段十四：SM8750 DPU 12.0 DSPP 硬件色彩管理（`REG_DMA v3.0 / LUTDMA` 3D GAMUT 17×17×17 + `PCC v6.0` + `GC v2.0` + `PP Dither`，`31.0.8750.81`）
- **目标**：在不破坏零拷贝 UBWC 5.0 硬件直扫（`mode=2`）和 LTPO 10 Hz/1 Hz 的前提下，完全用 SM8750 DPU 12.0 DSPP 硬件替代旧版 Mesa `dada_scanout.comp` 着色器管线（`IGC -> 17×17×17 Lut3D -> SdrMatrix -> Dither`），实现与 `Xiaomi15DisplayApp`（`config.bin`/`status.bin`）的色彩一致性与零 GPU 额外开销。
- **通过小米 15 Android HyperOS 实机（Device Tree + `msm_drm.ko` + `libsdm-color.so` + `libqdcm-json-mode-parser.so` + `qdcm_calib_data_xiaomi_o3_42_0d_0a_cmd_mode_dsc_dsi_panel.json`）定位并修复的 4 处核心硬件差异**：
  1. **`PCC v6.0`（`DSPP + 0x1700`）列主序转置修复**：硬件寄存器按输入通道分列排布（`+0x10/+0x14/+0x18 = R_in` 列、`+0x1C/+0x20/+0x24 = G_in` 列、`+0x28/+0x2C/+0x30 = B_in` 列，同时清零 `+0x34..+0x84` 高次项），修复首版行主序写入导致的偏绿/偏青问题。
  2. **`CTL_DSPP_n_FLUSH` 位表纠正**（来自 `msm_drm.ko` `dspp_sub_blk_flush_tbl`）：SM8750 上 **`IGC = BIT(2)`、`GAMUT = BIT(3)`（`0x08`）、`PCC = BIT(4)`（`0x10`）、`GC = BIT(5)`（`0x20`）**（`BIT(1)` 实为 `VLUT`，`.80` 误写 `BIT(1)` 导致 3D GAMUT 从未提交生效）。
  3. **`GAMUT v4.3`（`0x00040003`）必须走 `REG_DMA v3.0 / LUTDMA`（`0x0AF80000`）**：`msm_drm.ko` 的 `dspp_gamut` 对 `v4.2`/`v4.3` 不再提供 AHB 路径，而是通过 `BLOCK_LUT_WRITE`（`op=6`，包头 `0x60000001 / 0x000604CD`，4916×3×uint16 左移 4 位 + 3 个 NOP + `0x10001000 / 1` 写 `GAMUT_OP_MODE`）经 `DECODE_SEL (0x18180114)` 同步广播到 `DSPP0 | DSPP1`（`0x00060000`），并触发 `CTL_0 + 0xD4`。DT 确认 unsecure MDSS/REG_DMA 共享 `SID 0x800/0x802`（UEFI SMMU bypass），因此 Windows 下可直接从 32 KiB 物理连续非缓存内存（`< 4 GiB`）一次 DMA 完成（并保留超时后自动复位队列 + AHB 回退保护）。
  4. **3D LUT 轴序与通道顺序修正**（来自小米 15 `expert_srgb` 校准表 + `FillRgbInEntries` + `SetConfig` + `ConvertGamutCoeff`）：硬件 17×17×17 线性索引为 **`idx = b * 289 + g * 17 + r`**（R 最快、G 次之、B 最慢，与 `Xiaomi15DisplayApp` 的 `r*289 + g*17 + b` 相反），通道顺序为 **`c0 / dst[0] = R`、`c2 / dst[1] = G`、`c1 / dst[2] = B`**；无 3D LUT 路径使用 `PCC v6.0` + `GC v2.0`（512 DWORD = 1024×10-bit 双打包，GBR 顺序 `C0=G, C1=B, C2=R`）。
- **核心改动**：
  - **`src/qcom-gpu/wddm/qcdx_dpu.c` & `qcdx_adapter.h` & `qcdx_display.c`**：
    - 实现 `BuildDpuColorFromConfig`（将 `IGC -> 17×17×17 Lut3D -> SdrMatrix` 精确烘焙至 12-bit 硬件 3D GAMUT，无 3D LUT 时走原生 `PCC v6.0` + `GC v2.0`）、指针交换无锁 `PendingColor`/`RetiredColor`（DIRQL 零 `memcpy`）、`ProgramGamutLutDma`（映射 `0x0AF80000` + `MDP+0x2BC bit 20` 时钟门控 + 32 KiB 非缓存 DMA 缓冲 + 2 ms 完成轮询）以及 `0xFB`/`0xFC` 硬件回读诊断 trace；
    - 面板唤醒/卸载时自动同步/复位 DSPP 寄存器与 `MDP+0x2BC`。
  - **`tools/qcdx_m3/qcdx_panel_ctl.c`**：扩展 `cct <3000..8000>`、`sat <0..150>`、`dither on|off`、`reset` 命令行控制。
- **实机验收（小米 15，`31.0.8750.81` + DPU 12.0 UBWC 5.0 `mode=2` + LTPO 10 Hz，冷启动一次通过）**：
  - `QcdxTraceDump` 硬件回读 **`#18397 (0xFC)`**：`a0 = 0x00010008`（**`REG_DMA v3.0 / LUTDMA` 首次即 `QUEUE_0_DONE (BIT3)` 完成，零超时、未回退 AHB**）、`a1 = 0x00000001`（`DSPP_0 GAMUT_OP_MODE` 锁存开启）、`st = 0x00000038`（`CTL_DSPP_0_FLUSH = GAMUT|PCC|GC`）；
  - `Xiaomi15DisplayApp` 各项 3D LUT 色彩预设、观影预设、色温与饱和度切换均实时生效，肉眼观感与原 Mesa 驱动一致；
  - 共存体检：**`DPU: enabled=1 ubwc=1 mode=2`、`ubwcFlips = 5,361 / 5,364`、`ubwcErr = 0x00000000`、`gopFallbacks = 0`、`fault = 0`**，LTPO 持续在 `10 Hz ↔ 120 Hz` 稳定切换，`DC=ON`、`DpuColor=ON`。

### 阶段十五：对齐小米 15 安卓实机的 GPU 温控/能效深度优化（`5.5 MiB` GPU LLCC + GMU CLX + `105°C step_wise` + `160 MHz` 空闲底频 + `QcdxGpuMon.exe` 全遥测，`31.0.8750.82` → `31.0.8750.84`）
- **问题与安卓实机基线对比**：
  - 用户反馈 Windows 下烤机比安卓更快掉到 `660 MHz` 以下。通过 ADB 在小米 15 Android HyperOS 实机抓取 `msm_kgsl.ko`、设备树 `qcom,gpu-pwrlevels-2`（bin `0xe8 = 232`）与 **75 秒 3DMark Wild Life Extreme 实时曲线**：
    - 确认 Windows [`perf-table.h`](../sources/woa-oneplus-ace5-pro/src/qcom-gpu/perf-table.h) 14 档频点/电压角/ACD 与安卓完全一致，`tsens2` 传感器 `1..8`（`0x0C22A000 + 0xA4..0xC0`）精确对应 `gpuss0..gpuss7`；
    - 实证安卓跑 3DMark 同样 4 秒冲上 `100.4°C`，但安卓 `thermal_zone23..30` 采用 **`step_wise`（目标 `105.0°C`）** 逐档微调，在 `103.5–105.8°C` / `12.3–14.5 W` 稳态下持续维持 `967–1050 MHz`；而原 Windows `policy.h` 从 `94°C` 即开始砍频、`104°C` 直接砍到 `660 MHz` 且跳过 `1050/900 MHz`；
    - 同时定位到 Windows 端 4 处同频功耗高出 `2–3 W` 的底层差异：空闲托底 `342 MHz`（且导致 `QcdxWorker` 空闲时 50 Hz 持续唤醒）、`power.c` 对无关 LPASS 轨 `lcx.lvl`/`lmx.lvl` 常驻投 `MAXULONG`、未激活 SM8750 `5.5 MiB` GPU LLCC 系统缓存、未开启 GMU CLX（Feature 21）与 AO HWCG（`0x23B09 = 0x20000`）。
- **核心改动（`31.0.8750.82` → `31.0.8750.84`，均严格 `#ifdef QCDX_KM_8750` 隔离，零改动 `dada_adreno`）**：
  1. **对齐安卓 `105°C step_wise` 14 档温控 + `160 MHz` 空闲底频**（`policy.h`、`gmu.c`、`gpu.h`、`qcdx_adapter_info.c`）：`GpuStepWiseCooling()` 在 `105.0°C` 起每 `250 ms` 逐档微调全部 14 个硬件 OPP，`<= 101.5°C` 逐档回升、`<= 90.0°C` 立即复位，`>= 110.0°C` 双步保护、`>= 115.0°C` 硬降 `160 MHz`；空闲下限从 `342 MHz` 降至 `160 MHz`（`PerfIndex = 1`），消除空闲期 50 Hz 内核唤醒；`TemperatureWarning` 对齐至 `105.0°C`。
  2. **移除无关 LPASS `lcx.lvl`/`lmx.lvl = MAXULONG` 投票**（`power.c`）：不再把 LPASS CX/MX 常驻锁在最高电压角。
  3. **开启 SM8750 LLCC v6 `5.5 MiB` GPU 系统缓存 + `512 KiB` GPUHTW 缓存**（`gpu.c` `ActivateGpuLlcc`）：映射 `0x26800000` / `0x26C00000`，验证 `LLCC_COMMON_HW_INFO = 0x06000000`，按 `sm8750_data` 配置并激活 `slice 9`（`5632 KiB`, `WRS_EN|WRS_CACHEABLE_EN`）与 `slice 11`（`512 KiB`）（`ACT_CTRL = 3 -> 2` 触发并轮询 `ACT_COMPLETE`），随后对齐 `msm_kgsl.ko` `gen8_start` 写入 `GBIF_SCACHE_CNTL1 (0x3C02) = 0x09249249` 与 `GBIF_SCACHE_CNTL0 (0x3C01) = 0x02492500`。
  4. **开启 GMU CLX + ACD 补充配置 + AO HWCG**（`gmu.c`、`gpu.c`）：发送 Feature 21（CLX）+ 14 字 Gen8 CLX 阈值表（msg 8）+ ACD `SET_VALUE(0x70, 0x2C)`（msg 13）；`0x23B09..0x23B0B` 对齐安卓 `gen8_ao_hwcg_regs`（`0x20000 / 0x10111 / 0x5555`）。
  5. **新增 `QCT_ESCAPE_DADA_THERMAL_INFO`（`0x0000DD89`）并升级 `QcdxGpuMon.exe`**（`qcdx_abi.h`、`qcdx_escape.c`、`hardware.c`、`tools/qcdx_m3/qcdx_gpu_mon.c`）：映射只读 `tsens0 (0x0C228000)` + `tsens1 (0x0C229000)` 上报 8 核 Oryon CPU 结温、GMU 硬件真实 `Gpu%`、`ThL` 温控档、LLCC/CLX 状态，并通过标准 Windows 电池 IOCTL 读取 `dada-battery` 实时电池温度（`BatT`）与整机充/放电瓦数（`BattW`）。
- **实机验收结果（小米 15，`31.0.8750.84`，`fault = 0`）**：
  - 硬件状态：`Power : LLCC=ON(5.5MiB) mask=0x00000007 hw=0x06000000 | CLX=0x00000007`、`TempWarn=105.0C`；
  - 桌面空载：`160 MHz`、`Gpu% = 0%`、`TE = 10 Hz`、整机功耗低至 **`1.9–2.0 W`**；
  - **1080p `furmark-gl` 60 秒烤机**：同在 `660 MHz` 整机功耗由 `14.1–15.4 W`（`.82`）降至 **`11.9–12.9 W`（实降 `2.0–2.5 W`）**，即使 CPU 伴随 Prism+OpenGLOn12 升至 `90–96°C` 且起点机身热了 `+4.3°C`，全程 1 分钟稳态频率仍由 `607–660 MHz` 提升至 **`660–734 MHz`**（`734 MHz` 仅 `12.1–14.2 W`）；
  - **1080p `furmark-vk` 30 秒烤机**：稳态由 `660–734 MHz`（24–26 FPS）提升至全程 **`832–1100 MHz`（`0` 次掉下 `832 MHz`，28.5–29.9 FPS）**。

---

## 4. 实机冷机验收结果（`31.0.8750.62` / `.63` / `.64`，全局 UBWC 关闭）

测试环境：小米 15 Windows 11 ARM64 (`26300`)、可见桌面 Session 1、每轮 10 秒压测、轮间冷却 12 秒、零手工注册表改动、累计 `14,107` 次 GPU 提交 **`fault = 0`**、零 TDR/蓝屏：

| 测试项 | 优化前 `furmark-vk` | 优化后 `furmark-vk` (`31.0.8750.62`) | 对比 `furmark-gl` (Mesa D3D12) | 变化说明 |
| --- | --- | --- | --- | --- |
| `furmark 320x180` | 33 FPS | **69 FPS**（min 66 / max 74） | 79 FPS | **+109%** |
| `furmark 1280x720` | 28–30 FPS | **38 FPS**（**min 33** / max 45，Score **366**） | 43 FPS（min 28 / max 52，Score 392） | **+35%**，最低帧反超 GL |
| `furmark-knot 1280x720` | 17 FPS（max 18） | **21 FPS**（min 16 / **max 26**，Score **196**） | 22 FPS（min 19 / max 26，Score 213） | 峰值 **+44%**，追平 GL |
| `furmark 1920x1080` | 24 FPS | **25 FPS**（min 24 / max 31，Score **243**） | 28 FPS（min 25 / max 34，Score 253） | 分数差收窄至 4% |

> **剩余 ~4%–6.6% `furmark` 差距说明**：`furmark-gl` 在 trace 中每帧仅提交单个 `0x30E` 字 IB（经 Mesa NIR 优化后转译 DXIL），而 `furmark-vk` 显式提交 128 次独立 `vkCmdDrawIndexed(240000)`；两者在更复杂的 `furmark-knot` 上峰值已完全持平（26 FPS）。

### 32 位（WoW64 x86 / CHPE）验收结果（`31.0.8750.63`，Session 1 桌面，累计 `23,641` 提交 `fault = 0`）

| 测试项（32 位 x86 `0x014C`） | 实际后端路径 | 实测结果 | 状态 |
| --- | --- | --- | --- |
| 32 位 DXGI 枚举 | `qcdxkm8750.sys` (`SupportsOnly64Bit=0`) | 硬件主卡 `Qualcomm Adreno 830 KMD Prototype (QCOM PnP)` (`vid=0x4D4F4351, flags=0`) | PASS |
| 32 位原生 D3D11 探针 | `qcdx11x86um.dll` (CHPE `32.0.181.0`) | `FL 11_1 (0xB100)`，RenderTarget Clear + Staging 回读 `RGBA=64,128,191,255` 精确一致 | PASS |
| 32 位原生 D3D12 探针 | `qcdx12x86um.dll` (CHPE `32.0.181.0`) | Direct Queue + Fence + Readback 回读 `RGBA=32,191,64,255` 精确一致 | PASS |
| 32 位 Vulkan 探针 | `SysWOW64\vulkan-1.dll` → `dzn_icd.x86.json` (`x86\vulkan_dzn.dll`) → 原生 32 位 `qcdx12x86um.dll` | 枚举 `Microsoft Direct3D12 (Qualcomm Adreno 830...)`（Vulkan 1.2），`vkCmdFillBuffer` + `vkQueueSubmit` 回读 `0x11223344` 精确一致 | PASS |
| **FurMark 1.39.3.0（32 位 OpenGL）** | `x86\OpenGLOn12.dll` → 原生 32 位 `qcdx12x86um.dll` | 正确识别 `Qualcomm Adreno 830 KMD Prototype (QCOM PnP)`，720p 窗口 10 秒 **574–580 帧（~58 FPS）**，GPU 频率动态拉升至 **832 MHz**，提交 `+1,560`，`fault = 0` | PASS |
| 64 位 FurMark 2 (`furmark-vk` 720p) 回归 | 原生 64 位 `qcvkarm64xum.dll` (`Vulkan 1.4.351`) | **41 FPS**（min 39 / max 46，8 秒 322 帧），`fault = 0` | PASS（零回归） |

---

## 5. 常用构建、校验、部署与调试速查表

### 5.1 本地一键构建与校验（Linux 宿主机）
```bash
cd /home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno
python3 tools/package-qcdxkm8750-m3.py
python3 tools/check_qcdxkm8750.py --artifact artifacts/m3-qcdxkm8750-stage/driver
```
产物位于 `artifacts/m3-qcdxkm8750-stage/`：
- `driver/`：`qcdxkm8750.sys`、`qcdxkm8750.inf`、`qcdxkm8750.cat`
- `vulkan/`：ARM64 官方原装 Vulkan DLL + 开源 `libgsluser.dll` 代理 + 兼容层
- `vulkan_x64/`：x64 官方原装 Vulkan DLL + 开源 `libgsluser.dll` 代理 + 兼容层
- `wow64/`：`syswow64/`（6 个 32 位 x86 官方 UMD）与 `sychpe32/`（6 个 32 位 CHPE 混合加速官方 UMD，均版本对齐 `32.0.181.0`）
- `QcdxTraceDump.exe`：内核 trace 读取工具

### 5.2 实机热部署与状态检查（Windows 11 ARM64）
```powershell
# 同步 32 位 x86 与 CHPE 官方 UMD（与 64 位版本保持一致）：
Copy-Item C:\Dada\M3\wow64\syswow64\* C:\Windows\SysWOW64\ -Force
Copy-Item C:\Dada\M3\wow64\sychpe32\* C:\Windows\SyChpe32\ -Force
pnputil /add-driver C:\Dada\M3\driver\qcdxkm8750.inf /install
Write-VolumeCache C
# 如需不重启重新加载驱动参数：
pnputil /restart-device "ACPI\QCOM0F36\0"
# 实时查看 GPU 状态、频率与 fault 计数：
C:\Dada\M3\vulkan\QcdxTraceDump.exe
```

### 5.3 高通官方 GPU 驱动与开源 KMD 注册表完整说明

> **重要提醒**：
> 1. `Dx11UMD` 与 `Dx12UMD` 下的哈希键类型为 **`REG_DWORD`**，而 **`VKUMD` 下的哈希键严格要求为 `REG_SZ`（字符串）**；如果错建成 `REG_DWORD`，`qcvkarm64xum.dll` 会直接忽略。
> 2. **64 位与 32 位（WoW64）镜像路径**：64 位进程读取 `HKLM\SOFTWARE\QCOM\Drivers\{Dx11UMD,Dx12UMD,VKUMD}`，32 位进程由 Windows 自动重定向读取 **`HKLM\SOFTWARE\WOW6432Node\QCOM\Drivers\{Dx11UMD,Dx12UMD,VKUMD}`**；`31.0.8750.63` 起 `QcdxEnsureUmdRegistryDefaults` 会自动保持两棵子树完全同步。
> 3. 开源 KMD 的运行参数全部读取自 **`...\Services\qcdxkm8750\Parameters`**（子键 `Parameters`），**不要写到父键 `...\Services\qcdxkm8750` 下**。
> 4. 任何注册表修改完成后，必须执行 **`Write-VolumeCache C`** 刷盘；修改 KMD `Parameters` 后需执行 `pnputil /restart-device "ACPI\QCOM0F36\0"` 或重启系统生效；修改 UMD 键只需重启目标 3D 应用（修改 `Dx11UMD` 影响 DWM 时需重启显卡或系统）。

#### A. 高通官方 DX11 UMD 配置（`HKLM\SOFTWARE\QCOM\Drivers\Dx11UMD`，`REG_DWORD`）

| 键名 | 类型 | 默认值 | 写入方式 | 作用说明 |
| --- | --- | --- | --- | --- |
| `0x8fc519b3` | `REG_DWORD` | `0` | KMD 自动维护 | **A8x 硬件 UBWC 压缩总开关**（对应 `A8xSettings` UBWC 位）。当 KMD 为兼容 `qcdx8480` 编译器上报 `chipId=0x70D600`（a8xx_gen2 / UBWC 6.0）时必须为 `0`，否则 gen2 UBWC 6.0 布局与物理 Adreno 830（UBWC 5.0）不匹配，会导致 DWM 桌面花屏或 TDR。仅当 `EnableVerifiedNative830Ubwc=1` 且 `ChipIdOverride=0x70D500` 时由 KMD 自动删除此项以开启原生 UBWC 5.0。 |
| `0xf0181c04` | `REG_DWORD` | `0` | INF + KMD | **DX11 DWM / Explorer / WinUI 渲染稳定性基线项**。由 `qcdxkm8750.inf` 与 `QcdxEnsureUmdRegistryDefaults` 默认置 `0`，避免 `qcdx11arm64xum.dll` 启用不兼容的桌面合成优化路径导致 DWM 异常。 |
| `0xdc994e62` | `REG_DWORD` | `0` | INF + KMD | **DX11 DWM / WinUI 渲染稳定性基线项**。与 `0xf0181c04` 配套，由 INF 与 KMD 默认置 `0`，保障 Adreno 830 上 Windows 11 26300 DWM 合成与资源管理器稳定运行。 |

#### B. 高通官方 DX12 UMD 配置（`HKLM\SOFTWARE\QCOM\Drivers\Dx12UMD`，`REG_DWORD`）

| 键名 | 类型 | 默认值 | 写入方式 | 作用说明 |
| --- | --- | --- | --- | --- |
| `0xdb692cfd` | `REG_DWORD` | `0` | INF + KMD | **禁用 48-bit Glymur GPU VA 分区预留**。Adreno 830 的 SMMUv2 仅支持 **39-bit（512 GiB）** GPU 虚拟地址；官方 `qcdx8480` 的 `qcdx12arm64xum.dll` 默认面向 48-bit Glymur 架构，不置 `0` 会尝试预留超出 39-bit 范围的 VA 分区，导致 DX12 / Mesa OpenGL-on-D3D12 设备创建或映射失败。 |
| `0x8fc519b3` | `REG_DWORD` | `0` | KMD 自动维护 | **A8x 硬件 UBWC 压缩总开关**（同 `Dx11UMD`）。必须与 `Dx11UMD`、`VKUMD` 保持一致（全关或全开），否则 DXGI Swapchain 与 DWM / Vulkan WSI 跨 API 共享纹理会因压缩格式不一致而花屏或 Fault。 |

#### C. 高通官方 Vulkan UMD 配置（`HKLM\SOFTWARE\QCOM\Drivers\VKUMD`，严格要求 `REG_SZ`）

| 键名 | 对应设置名 / 位置 | 类型 | 默认值 | 作用说明 |
| --- | --- | --- | --- | --- |
| `0x8fc519b3` | `A8xSettings+0x36b0 bit 25`（UBWC） | `REG_SZ` | `"0"` | **Vulkan A8x UBWC 开关**。当前全局 UBWC 暂停期间固定由 KMD 默认置 `"0"`，确保与线性 GOP 扫描及非 UBWC 的 D3D12 WSI Swapchain 互通无误。 |
| `0xbf4e2477` | `A8xSettings+0x196c`（高顶点纹理比直渲阈值） | `REG_SZ` | `"1"` | **自动高顶点直渲切换开关（`31.0.8750.62` 新增默认项）**。位于 `A8xWorkload::DetermineRenderMode` (`0x180A875D4`)，驱动默认 `0`（禁用）。设为 `"1"` 后，当通道包含纹理重几何绘制且 `drawCount / [x26+0x20] <= 1` 时自动切入 DirectRender（Reason 3），消除 FurMark 2 等超高顶点数负载的并发分块可见性流溢出（320p +109%、720p +35%、knot 峰值 +44%）；同时对无纹理或低顶点混合通道保留 12 MiB GMEM 分块渲染。 |

**已破译的 `VKUMD` 常用调试哈希**（均使用高通 5 位循环左移异或哈希 `h = ((h << 5) ^ (h >> 27)) ^ tolower(c)`，种子 `0x425534B3`；日常无需写入，仅调试排查时临时使用）：

| 哈希键名 | 原始设置名 | 类型 | 常用调试值与作用 |
| --- | --- | --- | --- |
| `0xe6ffd49a` | `forcePunt` | `REG_SZ` | `"1"`：**强制全局直渲（DirectRender）**，跳过所有 GMEM 分块。用于 A/B 对比某款游戏/基准在分块与直渲下的帧率差异（不建议日常全局开启，普通高过绘游戏会掉帧）。 |
| `0x25518fd7` | `enableConcurrentBinning` | `REG_SZ` | `"0"`：**关闭并发分块（Concurrent Binning）**，退回串行硬件分块（HW Binning），用于排查 BV/BR 双管线并发分块异常。 |
| `0x1fd41fd8` | `RenderMode` | `REG_SZ` | 手动覆盖默认渲染模式枚举（`0`=Direct、`1`=自动/分块等）。 |
| `0xda809592` | `gpuPuntThresholdFactor` | `REG_SZ` | 浮点字符串（如 `"0.1"`）：调整驱动内置直渲切换启发式系数。 |
| `0x788644e5` | `forceWaveSize` | `REG_SZ` | `"0"`=自动（实测最优），`"1"`/`"2"`/`"3"` 强制单/双波前宽度（Wave64 / Wave128）。 |
| `0x3156226a` | `a8xLRZMode` | `REG_SZ` | 控制 Adreno 8xx 低分辨率深度缓冲（LRZ）模式（`"0"` 关闭，默认自动）。 |
| `0xd9dc9b44` | `GmemSize` | `REG_SZ` | 覆盖驱动使用的 GMEM 字节大小（Adreno 830 硬件默认 `12 MiB = 0xC00000`）。 |
| `0x7bcbc3c3` | `enableConservativeZ` | `REG_SZ` | `"0"`/`"1"`：保守深度测试开关。 |
| `0x09d76f07` | `disableFastMath` | `REG_SZ` | `"0"`/`"1"`：禁用/允许着色器快速数学优化。 |
| `0xec29e6de` | `enableShaderPreamble` | `REG_SZ` | `"0"`/`"1"`：着色器 Preamble 预计算开关。 |

#### D. Vulkan Loader 注册表与 WDDM 显示类驱动绑定

| 注册表路径 | 键名与值 | 作用说明 |
| --- | --- | --- |
| `HKLM\SOFTWARE\Khronos\Vulkan\Drivers` | `C:\Dada\M3\vulkan\qcvk_icd_arm64x.json = 0` (`REG_DWORD`)<br>`C:\Dada\M3\vulkan_x64\qcvk_icd_x64.json = 0` (`REG_DWORD`) | 向 Windows Vulkan Loader 注册原生 ARM64 与 x64 高通 ICD 清单（**值为 `0` 表示启用**，非 `0` 表示禁用）。清单同目录放置开源 `libgsluser.dll` 转发代理和未改动 `libgsluser_qcom.dll`。 |
| `HKLM\SOFTWARE\Khronos\Vulkan\ImplicitLayers` | `C:\Dada\M3\vulkan\qcdx_vk_layer_arm64.json = 0` (`REG_DWORD`)<br>`C:\Dada\M3\vulkan_x64\qcdx_vk_layer_x64.json = 0` (`REG_DWORD`) | 注册开源隐式兼容层（**值为 `0` 表示启用**），为缺失的 `vkCmd*EXT` 命令兜底空函数并去重重复枚举的 Adreno 830 物理设备。 |
| 显示适配器设备键（由 `qcdxkm8750.inf` `[QcdxUmdRegistry]` 写入） | `UserModeDriverName = "<>","qcdx11arm64xum","qcdx11arm64xum","qcdx12arm64xum"`<br>`UserModeDriverNameWow = "<>","qcdx11x86um","qcdx11x86um","qcdx12x86um"`<br>`UserModeDriverCompilerWow = "qcdx12x86um"`<br>`GpuStatisticsDriverNameWow = "qcdxsdx86"`<br>`InstalledDisplayDrivers = "qcdx11arm64xum",...,"qcdx12arm64xum"` | WDDM 2.9 同时绑定 64 位（ARM64X）与 32 位（WoW64 x86 / CHPE）官方 DX11 / DX12 用户态驱动名（使用 `NOCLOBBER` 不覆盖已有自定义路径）；同时清理残留的 `OpenGLDriverName` / `OpenGLDriverNameWow` 避免与第三方/Mesa 冲突。 |

#### E. 开源 KMD 服务参数（`HKLM\SYSTEM\CurrentControlSet\Services\qcdxkm8750\Parameters`，`REG_DWORD`）

| 键名 | 默认值 | 作用说明 |
| --- | --- | --- |
| `EnableUnifiedDisplay` | `1` | 启用统一显示路径（UEFI r62+ 上 `ACPI\QCOM0F36\0` 作为 POST 设备拥有 `0xFC800000` GOP 帧缓冲，必须为 `1`）；设为 `0` 则退回纯 Render-Only 模式。 |
| `GopScanoutHz` | `60` | 线性 UEFI GOP 帧缓冲拷贝线程（`QcdxDisplayWorker`）的目标扫描频率（Hz），与 120 Hz 高精度 VSync 通知线程完全解耦。 |
| `EnableVerifiedNative830Ubwc` | `0` | **原生 Adreno 830 全局 UBWC 5.0 开关（`31.0.8750.72` 已实机验证通过）**。搭配原生 SM8750 `32.0.141.366` UMD 与 `ChipIdOverride = 0x70D500` 置 `1` 开启；附带 **120 秒启动守卫**：若启动后 120 秒内发生 TDR/蓝屏重启，计数器 `UbwcBootAttempts` 累加并在超限后自动清零本项与 `EnableDpuUbwc` 并写入 `UbwcAutoDisabled = 1`，安全回退到非 UBWC 配置。 |
| `UbwcBootAttempts` / `UbwcAutoDisabled` | `0` / `0` | 由 KMD 启动守卫自动维护的故障回退计数与状态标记，无需手动修改。 |
| `ChipIdOverride` | `0` | 覆盖 `UMDRIVERPRIVATE` 中的 `engines[0].chipId`。`0` = 默认安全模式（上报 `0x70D600` 兼容 `32.0.181.0` DX11/DX12 编译核心）；`0x70D500` = 原生 Adreno 830 ID（配合完整 SM8750 `32.0.141.366` UMD 与 `EnableVerifiedNative830Ubwc=1` 使用；INF 已采用 `NOCLOBBER` 升级保护）。 |
| `ChipRevIdOverride` | `0` | 覆盖 `engines[0].chipRevId`。`0` = 上报真实 Adreno 830 R1 `0xD5000014`（带防错自愈：若误填 `0xD600010A` 会被自动复位为 `0`，以免破坏 DWM）。 |
| `EnableDpuDirectScanout` | `1` | **SM8750 DPU12 原生零拷贝 120 Hz 硬件直扫开关**（`qcdx_dpu.c`，`31.0.8750.66` 起默认 `1`，INF 使用 `NOCLOBBER`）。`1` = 开启 DPU12 零拷贝直扫与真 120 Hz 硬件 TE VSync（异常/超时自动回退 UEFI GOP）；`0` = 强制退回 UEFI GOP CPU 拷贝扫描；`2` = 只读体检模式（仅 `PAGE_READONLY` 采集寄存器与主显示段峰值）。 |
| `EnableDpuUbwc` | `0` | **SM8750 DPU 12.0 主平面 UBWC 5.0 硬件解压直扫开关（`31.0.8750.72` 已实机验证通过）**。在 `ChipIdOverride = 0x70D500`、`EnableVerifiedNative830Ubwc = 1` 且 `EnableDpuDirectScanout = 1` 时置 `1` 即可启用全链路 UBWC 5.0 硬件解压直扫（`mode=2`，自动配置 `MDSS_UBWC_CTRL_2=4`、`PREDICTION_MODE=1`、`UNPACK_PATTERN=0x03010002` 并向 UMD 置位 `displayCaps bit 0`；INF 使用 `NOCLOBBER` 保护升级不覆写）。 |
| `EnableLtpoIdle` | `1` | **LTPO 静置自动降频开关（`31.0.8750.77` 已实机验证通过）**。默认 `1` 开启静置自动降频（自带开机 20 秒保护窗口，更改后切换一次刷新率即可实时热重载生效，无需重启；INF 使用 `NOCLOBBER` 保护升级不覆写）。 |
| `LtpoIdleHz` | `10` | LTPO 静置降频目标底频（Hz），默认 `10`，支持随时切换 `60 / 40 / 30 / 24 / 10 / 1`。实机验证各档均与 DPU 12.0 UBWC 5.0 零回退兼容：`10`（12× 降频、唤醒 ≤100 ms）、`24`（≤42 ms）、`1`（真 1.000 Hz TE，首帧唤醒最长 ~1000 ms）。 |
| `LtpoIdleDelayMs` | `1500` | 进入 LTPO 静置降频前的无翻页等待时间（毫秒，有效范围 `500..10000`）。 |
| `KgslRegFix` | `0` | 位掩码调试项：`bit 0 (1)` 启用 Linux KGSL 风格 `UCHE_CACHE_WAYS=0x80000` / `TPL1_DBG_ECO_CNTL1=0x724` / 跳过 `RB_CCU_DBG_ECO_CNTL=0x2200`；`bit 1 (2)` 强制关闭全部 `FlagsWddm2.Cached`（`PTE 0xE43`）。实测默认 `0` 性能最佳。 |
| `EnableRefRegInit` | `0` | 启用参考驱动的 `RB_CCU_DBG_ECO_CNTL` 读-改-写与 `TPL1` 双三次滤波权重表初始化（`0xB606..0xB619`），默认 `0`。 |
| `RecordStartup` | `0` | 启动阶段详细诊断记录开关，日常保持 `0`。 |

---

## 6. 当前已知限制与后续继续修复路线图

为方便后续随时接续推进，按优先级列出尚未完成或暂停的模块：

### 路线 1：全局 UBWC 5.0 硬件压缩恢复 — **已完成实机验证（`31.0.8750.72` + SM8750 `32.0.141.366` UMD）**
- 配套完整原生 SM8750 `32.0.141.366` UMD（原生支持 `0x70D500` Adreno 830 编译器），启用 `ChipIdOverride = 0x70D500` + `EnableVerifiedNative830Ubwc = 1` 后，DX11（DWM）、DX12、Vulkan 及 32 位 WoW64 全面启用 UBWC 5.0 硬件压缩，零花屏、零 TDR、零 `fault`。
- 保留了 120 秒启动守卫（`UbwcBootAttempts` 超限自动回退清零 `EnableVerifiedNative830Ubwc` 与 `EnableDpuUbwc`）以及 `32.0.181.0` 默认非 UBWC 兼容模式（`ChipIdOverride = 0`）。

### 路线 2：SM8750 DPU12 原生硬件直扫（`qcdx_dpu.c`）— **阶段 1–4 全部完成实机验证（`31.0.8750.72`）**
- **阶段 1–3（`31.0.8750.66`，默认线性直扫）**：
  - 确认小米 15 上 `hwVer = 0xC0000000`（DPU 12.0.0）、双分屏 SSPP 管道 `Pipe[0]/Pipe[1]`（`0x4000/0x6000`，`600×2670`）、`INTF1` 真 120 Hz 硬件 TE Autorefresh 与 `apps_smmu CB2` 直通，72 秒 FurMark 1 压测总计 `4,173` 帧（`58 FPS`），`8,148 / 8,148` 次翻页零回退；
- **阶段 4（`31.0.8750.72`，全链路 UBWC 5.0 硬件解压直扫 `mode=2`）**：
  - 修复 `QCTALLOCATIONINFO` Plane 0 UBWC 偏移（`+0x110 = 0x15000` / `+0x114 = 128B`）、编程 `MDSS_UBWC_CTRL_2 (+0x150) = 4`（UBWC 5.0）与 `MDSS_UBWC_PREDICTION_MODE (+0x154) = 1`（保留 UEFI `0xAE00144 = 0x0000103E`）、对齐 `SSPP_SRC_UNPACK_PATTERN = 0x03010002` 与 `SSPP_SRC_IMG_SIZE`；
  - 实机肉眼确认桌面清晰、色彩准确、120 Hz 丝滑，FurMark 2 全线再提速 **`+9.4% ~ +14.4%`**（`furmark-vk` 720p `452` / `45 FPS`、`furmark-gl` 720p `519` / `52 FPS`、`furmark-knot-vk` `224` / `23 FPS`、`furmark-vk` 1080p `290` / `30 FPS`），32 位 FurMark 1 `595` 帧（`59.5 FPS`），累计 **`8,228` 次硬件 UBWC 5.0 翻页、`ubwcErr = 0x00000000`、`gopFallbacks = 0`、`fault = 0`**。

### 路线 3：更多真实 3D 游戏与图形基准验证
- 在 3DMark、DXVK/vkd3d、GravityMark、真实 PC/ARM64 游戏等负载下持续检验：
  - 验证 `VKUMD\0xbf4e2477 = "1"` 对典型游戏（大量低顶点数绘制 + 高过绘场景）是否如预期保留 GMEM 分块，若个别游戏需微调阈值，可结合 `DetermineRenderMode` 的高顶点数阈值（`A8x+0x2bf8`）进一步精细化；
  - 评估 Shader 磁盘缓存命中率与首帧编译卡顿；
  - 观测高负载温控降频曲线（当前约 10–20 秒内从 `1100 → 967 → 832 → 660 MHz`），在安全温度范围内评估散热/温控策略。

### 路线 4：WDDM 硬件调度（`HwQueue`）与并发抢占
- 当前 `engines[0].engineFlags = 0` 走经典 `SubmitCommandVirtual` 路径，已非常稳定（`fault = 0`）；后续可在功能稳定后按需评估 `SubmitCommandToHwQueue` 硬件队列调度以进一步降低高 DrawCall 场景的 CPU 提交开销。
