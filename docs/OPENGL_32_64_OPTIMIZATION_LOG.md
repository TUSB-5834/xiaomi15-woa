# 小米 15（`dada` / Adreno 830）Windows 11 ARM64 64 位 / 32 位 OpenGL 逆向排查与性能优化记录

**目标平台**：Xiaomi 15（`dada`，SM8750-AB / Adreno 830 R1 `chipRevId=0xD5000014`，16 GB RAM）  
**系统与驱动基线**：Windows 11 ARM64 `26300.9974` + 开源 WDDM 3.2 内核驱动 `qcdxkm8750.sys` `32.0.8750.203`（`oem133.inf`，HAGS + UBWC 5.0 + 4-Ring 硬件抢占 + 8 节点 + HDR FP16 + DRR 60↔120 Hz + LTPO 10 Hz）+ 高通原装 `32.0.181.0` UMD  
**关联文档**：[dada-qcom-gpu-fix-log.md](./dada-qcom-gpu-fix-log.md)、[QCDX181_VULKAN_PERF_DIFF.md](./QCDX181_VULKAN_PERF_DIFF.md)、[QCDX8480_181_VK_OCL_COMPILERS_DECOMP.md](./QCDX8480_181_VK_OCL_COMPILERS_DECOMP.md)  
**记录日期**：2026-12-13

---

## 核心成果总览

通过 **REA MCP 二进制逆向审计**、**Adreno 830 29 项硬件性能计数器（`QcdxPerfMon`）定位**、**Mesa 26.2.4 源码定向修复** 以及 **Windows `opengl32.dll` 汇编级根因排查**，最终将小米 15 上 **64 位（ARM64/x64）与 32 位（x86 WoW64）全局 OpenGL** 全部打通至 **OpenGL 4.6 / GLSL 4.60 + Adreno Macro-Tiling / UBWC 5.0 + ~99% `CP_BUSY` 满载**：

| 维度 | 优化前（WDDM 3.2 微软原版 `OpenGLOn12`） | 阶段性优化（`OpenGLFlags=1` + 32 位降级 GL 4.2） | **最终状态（`OpenGLFlags=3` + 全平台 GL 4.6）** | 相对微软原版 / 初版提升 |
|---|---|---|---|---|
| **64 位 OpenGL 链路** | 微软 `OpenGLOn12` → `qcdx12`（退化 `LINEAR`） | `zink_gl.dll` → `qcvk` Vulkan 1.4（每帧 `glFinish`） | **`zink_gl.dll` (Mesa 26.2.4) → 原生 `181.0` Vulkan 1.4.351** | 绕开 D3D12 + 消除帧同步气泡 |
| **64 位 GL 版本** | OpenGL 4.6 | OpenGL 4.6 / GLSL 4.60 | **OpenGL 4.6 / GLSL 4.60** | — |
| **64 位 FurMark 1080p** | — | 295 帧 / 29 FPS（`CP_BUSY 92.3%`） | **321–322 帧 / 32 FPS（min 32, max 35）** | **+9.2%**，已达原生 Vulkan (`326` 帧) 的 **98.8%** |
| **64 位 FurMark 720p** | 333–357 帧 / 33–35 FPS（`TP_ST_UCHE 18,515 M/s`） | 541–546 帧 / 55 FPS | **546 帧 / 57 FPS（max 66，832 MHz 热机，`CP_BUSY 99.6%`）** | 相对微软原版 **+64% ~ +72%**，`TP_ST_UCHE` 降 **~185×** |
| **32 位 OpenGL 链路** | 微软 `OpenGLOn12` → `qcdx12x86`（退化 `LINEAR`） | `d3d12_gl_x86.dll`（关 `RelaxedFormatCasting` + 每帧 `glFinish`） | **`d3d12_gl_x86.dll` (Mesa 26.2.4 同族过滤) → 原生 `181.0` 32 位 DX12** | 恢复 GL 4.6 + 完整保留 UBWC 5.0 + 消除每帧 `glFinish` |
| **32 位 GL 版本** | OpenGL 4.6 | OpenGL 4.2 / GLSL 4.20（功能降级） | **OpenGL 4.6 / GLSL 4.60** | 完整恢复 OpenGL 4.6 |
| **32 位 FurMark 1.39 1080p** | — | 395 帧 / 39.5 FPS（1017 MHz，`CP_BUSY 71.9%`） | **525 帧 / 52.5 FPS（832–967 MHz，`CP_BUSY 99.0%`）** | **+32.9%**（热机降频下仍反超满频初版 130 帧） |
| **32 位 FurMark 1.39 720p** | 481–485 帧 / 48.3 FPS（`TP_ST_UCHE 19,530 M/s`） | 592 帧 / 59.2 FPS | **736 帧 / 73.6 FPS（832 MHz 热机，`CP_BUSY 98.5%`）** | 相对微软原版 **+52.4%**，相对初版 **+24.3%**，`TP_ST_UCHE` 降 **~200×** |
| **KMD 稳定性 (`QcdxTraceDump`)** | — | `fault=0` | **`fault=0`，`ubwcErr=0x0`，`gopFallbacks=0`，`preempt 100%`** | 全程零异常 |

---

## 一、REA MCP 逆向审计：确认高通 `32.0.181.0` 无原生 Windows OpenGL ICD

在尝试寻找“是否能直接走高通原生 OpenGL 而无需转译”时，使用 **REA MCP**（PE 导出/导入表检查 + IDA Pro / Hex-Rays 反编译）对 `artifacts/m3-qcdxkm8750-stage/` 中 `32.0.181.0` 全套高通官方 UMD 进行了系统审计，得出决定性结论：**高通在 Windows on ARM 上并未实现原生 Windows OpenGL ICD（WGL 驱动），官方架构即依赖 Mesa 转译层**。

### 1.1 全驱动包 0 个 Windows OpenGL ICD (`Drv*`) 导出

Windows 原生 OpenGL ICD 必须导出 `DrvCreateContext` / `DrvCreateLayerContext` / `DrvSetPixelFormat` / `DrvSwapBuffers` / `DrvValidateVersion` 等 WGL 入口，并在 INF 中注册 `OpenGLDriverName`。清查 `32.0.181.0` 全部核心 DLL：

| 二进制文件 | 架构 | 导出统计与结论 |
|---|---|---|
| `qcdx11arm64xum.dll` / `qcdx11x86um.dll` | ARM64X / x86 | 仅 1 个导出：`OpenAdapter10_2`（纯 DX11 UMD） |
| `qcdx12arm64xum_qcom.dll` / `qcdx12x86um.dll` | ARM64X / x86 | 仅 2 个导出：`OpenAdapter12`、`D3D12OpenCompilerDDI`（纯 DX12 UMD） |
| `qcvkarm64xum.dll` | ARM64X | 共 349 个导出：4 个 `vk_icd*` + 345 个 `vk*`；**0 个 `Drv*`/`wgl*`/`gl*`**，导入表不链接 `opengl32.dll` |
| `OpenCL_adreno.dll` / `CB.dll` | ARM64X | OpenCL ICD 与 Compute Backend |
| `libgsluser_qcom.dll` / `qcgpuarm64xcompilercore_qcom.DLL` / `qcvkarm64xcompiler.dll` / `qcegparm64x.dll` / `adreno_utils.dll` | ARM64X | 底层 GSL、LLVM-17 编译器核心与辅助库，无任何 WGL/OpenGL ICD 导出 |

### 1.2 高通官方 OpenCL 共享模块明确面向 Mesa GL Interop

在 `CB.dll`（OpenCL 后端）中检索到源文件路径 `cb_khr_gl_sharing.cpp` 及函数 `WindowsOnArm::load_gl_interop_function_pointers`，其显式向 `opengl32.dll` 查询以下三个 Mesa 专属扩展接口：
- `wglMesaGLInteropQueryDeviceInfo`
- `wglMesaGLInteropExportObject`
- `wglMesaGLInteropFlushObjects`

这直接证明高通在 Windows on ARM 上的 OpenGL-OpenCL 互操作就是直接围绕 **Mesa WGL ICD** 设计的。

### 1.3 高通 Vulkan UMD 内置转译层识别逻辑（`qcvkarm64xum.dll!sub_180638AE0`）

通过 IDA Pro + Hex-Rays 反编译 `qcvkarm64xum.dll` 的 `sub_180638AE0`，可见高通 Vulkan 驱动会读取 `VkApplicationInfo::pEngineName`：
- 识别到 `"ANGLE"` 时自动开启编译器 Workaround：`WAMathFunctionAbs=True,WAIgnoreVSRelaxedPDecoration=True,EnableSoftwareConstDemotionInBinaryOps=FALSE`；
- 识别到 `"DXVK"` 或 `"vkd3d"` 时自动调整管线标志；
- 同一 `.rdata` 常量池紧邻处（ARM64 `0x1811ddda8` / ARM64EC `0x181783b48`）也存在 `"mesa zink"` 字面量。

### 1.4 澄清二进制中的 `opengl\qgl\` 与 `QGLC` 字符串

`qcvkarm64xum.dll` 中出现的路径 `...\adrenoSC-promo-auto-glymur-llvm17\opengl\qgl\core\qglshadercompiler.cpp` 以及编译器中的 `QGLC` / `GLSLShader`，是高通历史沿用的内部代号——**`QGL` 即高通 Vulkan 驱动组件名**，`QGLC` 为跨 API（SPIR-V / GLSL / DXIL）共享着色器编译器前端，并非 Windows OpenGL 运行时。

### 1.5 64 位与 32 位最优技术路线决策

- **64 位（ARM64 / x64）**：高通原生提供了 `qcvkarm64xum.dll`（ARM64X Vulkan 1.4.351），因此最优解是 **Mesa 26.2.4 Zink ARM64X ICD（`zink_gl.dll`）→ 高通原生 Vulkan**，完全绕开 D3D12 层的状态与布局限制。
- **32 位（x86 WoW64）**：高通驱动包**没有提供 32 位 x86 Vulkan UMD**，但提供了原装 32 位 DX12 UMD（`qcdx12x86um.dll`）。因此 32 位无法走原生 Zink，最优解是 **定制版 Mesa 26.2.4 Gallium D3D12 WGL ICD（`d3d12_gl_x86.dll`）→ 高通原生 32 位 DX12**。

---

## 二、WDDM 2.9 → WDDM 3.2 下微软 `OpenGLOn12` 性能雪崩根因

此前实测发现一个反直觉现象：同样使用微软官方“OpenCL™、OpenGL® 和 Vulkan® 兼容包”（`OpenGLOn12`），**从 WDDM 2.9 升级到 WDDM 3.2 后，OpenGL 帧率反而暴跌 20%–35%**。通过 `QcdxPerfMon` 硬件计数器与 Mesa D3D12 源码对照，彻底锁定根因：

1. **WDDM 2.9 下为何反而更快**：
   - WDDM 2.9 不支持 WDDM 3.0+ 引入的 `D3D12_FEATURE_DATA_D3D12_OPTIONS12.RelaxedFormatCastingSupported`（`ID3D12Device10::CreateCommittedResource3` + `pCastableFormats`）。
   - 微软 `OpenGLOn12` 只能走老路径 `CreateCommittedResource`（对外暴露 OpenGL 4.2），高通 `qcdx12` UMD 正常对渲染目标和纹理启用 **Macro-Tiling + UBWC 5.0 硬件无损压缩**。
2. **升到 WDDM 3.2 后触发高通 UMD 保守回退坑**：
   - WDDM 3.2 下，高通 `qcdx12arm64xum.dll` / `qcdx12x86um.dll` 向上层上报 **`RelaxedFormatCastingSupported = TRUE`**。
   - 微软 `OpenGLOn12` 随即升级到 OpenGL 4.6，并在 `d3d12_create_committed_resource` 中改调 `CreateCommittedResource3`，将 `d3d12_format.c` 中长达 **22 项的 `cast_table_32bit`**（混杂了 `R8G8B8A8_*`、`R16G16_*`、`R32_*`、`R11G11B10_FLOAT` 甚至 `D32_FLOAT`）一并传入 `pCastableFormats`。
   - **高通 `qcdx12` UMD 面对跨通道布局/深度格式混杂的 `pCastableFormats` 列表时，为保证位级别名语义安全，直接放弃 Macro-Tiling 与 UBWC，将整张纹理退化为未压缩 `LINEAR` 线性内存**。
3. **硬件计数器铁证（1280×720 对比）**：

| 测试项（1280×720） | WDDM 2.9 + 微软 `OpenGLOn12` | WDDM 3.2 + 微软 `OpenGLOn12` | 变化倍数与根因解读 |
|---|---:|---:|---|
| **64 位 `furmark-gl`** | `47 ~ 52 FPS` | **`33 ~ 35 FPS`** | 退化 `LINEAR` 导致带宽打爆 |
| **64 位 `TP_ST_UCHE`（纹理等 UCHE 停顿）** | `40.3 M/s` | **`18,515 M/s`** | **暴涨 460 倍**，纹理采样局部性彻底崩溃 |
| **32 位 `FurMark 1.39`** | `58.0 ~ 59.5 FPS` | **`48.0 FPS`** | 同样踩中 `LINEAR` 回退 |
| **32 位 `TP_ST_UCHE` / `UFC_VB_RD`** | 正常 | **`19,530 M/s` / `0.27 M/s`** | UBWC 完全失效，几乎无压缩带宽节省 |

---

## 三、64 位与 32 位 Mesa 26.2.4 源码优化

所有源码修改位于 `artifacts/mesa-zink-26.2.4/src-qcom/`（基于 Mesa `26.2.4`）。

### 3.1 64 位全局 Zink ARM64X ICD（`zink_gl.dll`）

为了同时覆盖原生 ARM64 进程和 x64 (ARM64EC/x64 仿真) 进程，构建了 ARM64X 转发器 `zink_gl.dll` 分别加载 `zink_gl_arm64.dll` 与 `zink_gl_x64.dll`，并打入两项关键低延迟补丁：

1. **移除 Zink 帧尾强制同步等待**（`src/gallium/frontends/wgl/stw_st.c:431-436`）：
   ```c
   if (flags & ST_FLUSH_END_OF_FRAME && !stwfb->fb->winsys_framebuffer
   #ifdef GALLIUM_ZINK
       && !stw_dev->zink
   #endif
      )
      flags |= ST_FLUSH_WAIT;
   ```
   避免 WGL 前端在每帧结束时对 Zink 上下文强加 `ST_FLUSH_WAIT`。
2. **Win32 Kopper Swapchain 启用三缓冲**（`src/gallium/drivers/zink/zink_kopper.c:316-318`）：
   ```c
   if (cdt->type == KOPPER_WIN32 &&
       (cdt->caps.maxImageCount == 0 || cdt->caps.maxImageCount >= 3))
      cswap->scci.minImageCount = MAX2(cdt->caps.minImageCount, 3u);
   ```
   允许 CPU 与 Adreno 830 GPU 在呈现队列中并行流水线化，避免双缓冲等待 `vkAcquireNextImageKHR` 空泡。

### 3.2 32 位 `d3d12_gl_x86.dll`：恢复 OpenGL 4.6 并完整保住 UBWC 5.0 + Macro-Tiling

- **第一版折中方案（已淘汰）**：在 `d3d12_screen.cpp` 中针对高通（`0x5143` / `0x4D4F4351`）直接将 `screen->opts12.RelaxedFormatCastingSupported = FALSE`。该方案虽将 `TP_ST_UCHE` 从 `19,530 M/s` 降回 `170.7 M/s`，但代价是 32 位 OpenGL 被限制在 **OpenGL 4.2 / GLSL 4.20**。
- **最终精准修复**：恢复 `RelaxedFormatCastingSupported`，改为在 `src/gallium/drivers/d3d12/d3d12_resource.cpp` 创建资源时，仅对高通 GPU 将 `pCastableFormats` 过滤为**与基础格式同属一个 DXGI typeless 族（`d3d12_get_typeless_format` 相同）的格式集合**（例如 `R8G8B8A8_UNORM` 仅保留 `R8G8B8A8_UNORM / UNORM_SRGB / UINT / SNORM / SINT`，彻底剔除混入的 `D32_FLOAT`、`R32_FLOAT`、`R16G16_*`、`R11G11B10_*` 等跨通道布局项）：

```diff
--- a/src/gallium/drivers/d3d12/d3d12_screen.cpp
+++ b/src/gallium/drivers/d3d12/d3d12_screen.cpp
@@ -1671,11 +1671,6 @@
       return false;
    }
    screen->dev->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS12, &screen->opts12, sizeof(screen->opts12));
-   if (screen->vendor_id == 0x5143 || screen->vendor_id == 0x4D4F4351) {
-      screen->opts12.RelaxedFormatCastingSupported = FALSE;
-   }
    screen->dev->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS14, &screen->opts14, sizeof(screen->opts14));

--- a/src/gallium/drivers/d3d12/d3d12_resource.cpp
+++ b/src/gallium/drivers/d3d12/d3d12_resource.cpp
@@ -286,10 +286,36 @@
 
    const DXGI_FORMAT *format_cast_list = NULL;
    uint32_t num_castable_formats = 0;
+   DXGI_FORMAT qcom_cast_list[8];
 
    if (screen->opts12.RelaxedFormatCastingSupported) {
       /* All formats that fall into a cast set need to be castable and accessible as a shader image. */
       format_cast_list = d3d12_get_format_cast_list(templ->format, &num_castable_formats);
+      if (format_cast_list != nullptr &&
+          (screen->vendor_id == 0x5143 || screen->vendor_id == 0x4D4F4351)) {
+         /* Qualcomm qcdx12 UMD falls back to LINEAR whenever pCastableFormats mixes
+          * incompatible channel layouts / depth / packed formats (e.g. R8G8B8A8 + R32 + D32).
+          * Restrict pCastableFormats to formats sharing the same DXGI typeless family so
+          * Adreno preserves Macro-Tiling + UBWC while keeping OpenGL 4.6 active. */
+         DXGI_FORMAT base_typeless = d3d12_get_typeless_format(templ->format);
+         uint32_t filtered = 0;
+         for (uint32_t i = 0; i < num_castable_formats && filtered < ARRAY_SIZE(qcom_cast_list); ++i) {
+            enum pipe_format pf = d3d12_get_pipe_format(format_cast_list[i]);
+            bool same_family = (base_typeless != DXGI_FORMAT_UNKNOWN &&
+                                pf != PIPE_FORMAT_NONE &&
+                                d3d12_get_typeless_format(pf) == base_typeless);
+            if (same_family || format_cast_list[i] == desc.Format) {
+               qcom_cast_list[filtered++] = format_cast_list[i];
+            }
+         }
+         if (filtered > 0) {
+            format_cast_list = qcom_cast_list;
+            num_castable_formats = filtered;
+         } else {
+            format_cast_list = NULL;
+            num_castable_formats = 0;
+         }
+      }
```

**验证结果**：32 位 `FurMark 1.39` 成功识别为 `OpenGL 4.6 (Compatibility Profile) Mesa 26.2.4 / GLSL 4.60`，同时 `TP_ST_UCHE` 稳定在 `85–261 M/s`、`UFC_VB_RD` 达 `5.9–12.2 M/s`——既拿回完整的 OpenGL 4.6，又 100% 保留了 Adreno 830 的 Macro-Tiling 与 UBWC 5.0 压缩！

---

## 四、重大突破：反汇编 `opengl32.dll` 消除全局每帧 `glFinish()` 气泡（`OpenGLFlags = 1 → 3`）

### 4.1 异常现象与控制变量定位

在注册初版 ICD 后，1920×1080 硬件计数器暴露了一个关键疑点：
- 32 位 `FurMark 1.39` 走系统 `C:\Windows\SysWOW64\opengl32.dll` 路由至 `d3d12_gl_x86.dll` 时，虽然 GPU 频率高达 `1017 MHz`，但 **`CP_BUSY` 只有 `71.9%`**（存在约 `28%` 命令处理器空闲气泡），仅跑出 `395 帧 / 39.5 FPS`；
- 64 位 `furmark-gl`（Zink）的 `CP_BUSY` 也停在 **`92.3%`**，略低于满载。

进行两步控制变量实验后迅速缩小范围：
1. **局部 `opengl32.dll` 对照**：使用同一份 `d3d12_gl_x86.dll.orig`，绕开系统 `SysWOW64\opengl32.dll` 直接调用 WGL 前端后，即便 GPU 热机降频到 `832 MHz`，1080p 帧数直接飙升至 **`533 帧 / 53.3 FPS`，`CP_BUSY` 跃升至 `99.4%`**（+35%）。
2. **CPU 占用采样**：系统 `SysWOW64\opengl32.dll` 路径下进程 CPU 占用仅 **`0.29` 核**，说明 71% 的时间都在**阻塞等待同步原语**，绝非 x86/CHPE 仿真计算瓶颈。

### 4.2 反汇编 `SysWOW64\opengl32.dll` 实锤根因

使用 `objdump -d` 反汇编 Windows 系统 `SysWOW64\opengl32.dll` 的 ICD 加载函数（`pgldrvLoadInstalledDriver` `0x10024cec`）与 `wglSwapBuffers` 内部助手（`0x10026fa7`），真相一览无余：

1. **加载注册表 `OpenGLFlags` / `OpenGLFlagsWow` 到 `GLDRIVER + 0x4`**（`0x10024d77–0x10024d7f`）：
   ```asm
   10024d77: 8b 06                mov    (%esi), %eax         ; 读取注册表 OpenGLFlags / OpenGLFlagsWow
   10024d7f: 89 43 04             mov    %eax, 0x4(%ebx)      ; 存入 GLDRIVER->dwFlags (+0x4)
   ```
2. **微软内置加载 `OpenGLOn12` 时硬编码 `dwFlags = 3`**（`0x10025040–0x10025059`）：
   ```asm
   10025040: ... c7 44 24 18 03 00 00 00   movl   $0x3, 0x18(%esp)  ; OpenGLFlags = 0x1 | 0x2
   10025055: 8d 4c 24 18                   lea    0x18(%esp), %ecx
   10025059: e8 8e fc ff ff                call   0x10024cec        ; pgldrvLoadInstalledDriver
   ```
3. **`wglSwapBuffers` 根据 `bit 1 (0x2)` 决定是否强插 `glFinish()`**（`0x10026fc4–0x10026fe7`）：
   ```asm
   10026fc4: f6 43 04 01          testb  $0x1, 0x4(%ebx)      ; bit 0: 是否允许调用 ICD DrvSwapBuffers
   10026fc8: 74 1f                je     0x10026fe9
   10026fca: 85 ff                test   %edi, %edi           ; bFinish 标志（wglSwapBuffers 传入 1）
   10026fcc: 74 0b                je     0x10026fd9
   10026fce: f6 43 04 02          testb  $0x2, 0x4(%ebx)      ; ★ bit 1: 跳过每帧 DrvSwapBuffers 前的 glFinish() ★
   10026fd2: 75 05                jne    0x10026fd9           ; 若 bit 1 == 1，直接跳过 glFinish()！
   10026fd4: e8 27 3d 00 00       call   0x1002ad00           ; 若 bit 1 == 0，强制调用 glFinish() 排空 GPU 流水线！
   10026fd9: 56                   push   %esi
   10026fda: 8b 73 4c             mov    0x4c(%ebx), %esi     ; GLDRIVER->DrvSwapBuffers
   10026fdd: 8b ce                mov    %esi, %ecx
   10026fdf: ff 15 d8 93 0d 10    call   *0x100d93d8          ; __guard_check_icall_fptr
   10026fe5: ff d6                call   *%esi                ; DrvSwapBuffers(hdc)
   ```

**根因一锤定音**：历史注册表沿用了 `OpenGLFlags = 1` / `OpenGLFlagsWow = 1`（漏掉了 `bit 1 = 0x2`），导致 Windows `opengl32.dll` 在**每一帧 `wglSwapBuffers()` 中都先执行一次同步排空整条 GPU 管线的 `glFinish()`**，随后才调用驱动的 `DrvSwapBuffers()`！

将注册表 `Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0003` 中的：
- `OpenGLFlags` 从 `1` 改为 **`3`**（`0x1 | 0x2`）
- `OpenGLFlagsWow` 从 `1` 改为 **`3`**（`0x1 | 0x2`）

**零代码风险、一次修改同时彻底解放 64 位 Zink 与 32 位 `d3d12_gl_x86`！**

---

## 五、已排除的弯路（避免后续重复踩坑）

1. **不要改动 `d3d12_wgl_framebuffer.cpp` 绕过 DirectComposition 或强改 `FLIP_DISCARD` + 3 缓冲**：
   - 排查 32 位 `CP_BUSY 71.9%` 初期，曾尝试将 `d3d12_wgl_framebuffer.cpp` 从 DComp (`CreateSwapChainForComposition` + `FLIP_SEQUENTIAL` + `num_buffers=2`) 改为 `CreateSwapChainForHwnd` + `FLIP_DISCARD` + `num_buffers=3`。
   - **实测结果**：
     - `num_buffers=3` + `FLIP_DISCARD` 在首帧 `d3d12_descriptor_pool.cpp`（偏移 `0x005c9957`）因 `CreateDescriptorHeap` 返回 `NULL` 崩溃；
     - 单独测试 `CreateSwapChainForHwnd` + `FLIP_SEQUENTIAL` + `num_buffers=2` 虽不崩溃，但性能反而**明显倒退**（1080p `395 → 334` 帧 / `CP_BUSY 57.6%`，720p `592 → 398` 帧 / `CP_BUSY 43.6%`），证实 DComp 呈现路径反而是有利项。
   - **最终处置**：将 `d3d12_wgl_framebuffer.cpp`、`stw_framebuffer.c`、`d3d12_descriptor_pool.cpp`、`d3d12_format.c` 全部干净回退至上游原版；仅靠 `OpenGLFlagsWow = 3` 即稳定跑到 **99.0% `CP_BUSY`**。
2. **注意使用正确版本的 `QcdxPerfMon.exe`**：
   - `C:\Dada\M3\vulkan\QcdxPerfMon.exe`（16,384 B）为旧版，采样读数全为 `0`（`inj=0`）；
   - 必须使用 **`C:\Dada\QcdxPerfMon.exe`**（8,192 B 新版），可完整采集全部 `29/29` 项 Adreno 830 硬件性能计数器。
3. **跨 WSL2 Wi-Fi 传输大型 DLL 与文件占用**：
   - Windows 已加载 `SysWOW64\d3d12_gl_x86.dll` 时直接覆盖会被锁；应先将旧文件重命名为 `.old` 再落盘新文件，并执行 `Write-VolumeCache -DriveLetter C`。

---

## 六、重启后全量基准测试与 Adreno 830 硬件计数器验收

重启小米 15 后，核验 `Ver=32.0.8750.203`、`OpenGLDriverName=C:\Windows\System32\zink_gl.dll` (`OpenGLFlags=3`)、`OpenGLDriverNameWow=C:\Windows\SysWOW64\d3d12_gl_x86.dll` (`OpenGLFlagsWow=3`)，执行 1920×1080 与 1280×720 全量 10 秒 FurMark 基准并同步采集 `C:\Dada\QcdxPerfMon.exe` 硬件计数器。

### 6.1 FurMark 10 秒跑分演进对比

| 基准项 | 分辨率 | 微软原版 `OpenGLOn12`<br>(`181.0` WDDM 3.2) | 初版优化<br>(`Flags=1`，32 位 GL 4.2) | **最终优化版**<br>(**`Flags=3`，64/32 位均 GL 4.6**) | 原生 Vulkan 对照<br>(`furmark-vk`) |
|---|---|---:|---:|---:|---:|
| **64 位 `furmark-gl` (Zink)** | **1920×1080** | — | 295 帧 / 29 FPS (27–32) | **315 → 321 → 322 帧 / 32 FPS (32–35)** | 326 帧 / 33 FPS (32–39) |
| **64 位 `furmark-gl` (Zink)** | **1280×720** | 333–357 帧 / 33–35 FPS | 541–546 帧 / 55 FPS (max 63) | **546 帧 / 57 FPS (max 66，832 MHz 热机)** | 480–510 帧 / 49–52 FPS |
| **32 位 `FurMark 1.39` (`d3d12_gl_x86`)** | **1920×1080** (窗口 `1894×1009`) | — | 395 帧 / 39.5 FPS (1017 MHz) | **525 帧 / 52.5 FPS (832–967 MHz)** | — |
| **32 位 `FurMark 1.39` (`d3d12_gl_x86`)** | **1280×720** (窗口 `1254×649`) | 481–485 帧 / 48.3 FPS | 592 帧 / 59.2 FPS | **736 帧 / 73.6 FPS (832 MHz 热机)** | — |

> 注：64 位 `furmark-gl` 1080p 连续三次复测（`315` → `321` → `322` 帧），均值 **32 FPS（min 32 / max 35）**，几乎追平高通原生 Vulkan `furmark-vk`（`326` 帧 / `33` FPS，差距仅 **1.2%**）。

### 6.2 Adreno 830 硬件性能计数器实测明细（`C:\Dada\QcdxPerfMon.exe` 满载稳态）

| 硬件计数器 | 含义 | 微软原版 `OpenGLOn12`<br>(`LINEAR` 退化对照) | 32 位 1080p (`Flags=1`)<br>3 秒均值 | **32 位 1080p (`Flags=3`, GL 4.6)**<br>5 秒稳态区间 | **32 位 720p (`Flags=3`, GL 4.6)**<br>5 秒稳态区间 | **64 位 Zink (`Flags=3`, GL 4.6)**<br>6 秒稳态区间 |
|---|---|---:|---:|---:|---:|---:|
| **`FREQ_MHZ`** | GPU 实时频率 | 1100 MHz | 1017 MHz | **967 → 832 MHz**（温控） | **832 MHz**（热机） | **832 MHz**（热机） |
| **`CP_BUSY / CP_ALWAYS`** | 命令处理器利用率 | — | **71.9%** | **98.8% – 99.1%** | **97.4% – 98.9%** | **99.5% – 99.6%** |
| **`PC_BUSY`** | 图元控制活跃 | — | 703.0 M/s | **806.0 – 998.1 M/s** | **760.5 – 854.1 M/s** | **804.4 – 810.0 M/s** |
| **`TP_ST_UCHE`** | 纹理等 UCHE 停顿 | **18,515 – 19,530 M/s** | 170.7 M/s | **120.2 – 261.0 M/s** | **84.8 – 122.6 M/s** | **96.6 – 103.9 M/s** |
| **`TP_BUSY`** | 纹理管线活跃 | — | 7.71 G/s | **9.03 – 10.92 G/s** | **8.43 – 9.50 G/s** | **8.70 – 8.76 G/s** |
| **`TP_L1 命中率`** | 纹理 L1 缓存命中 | 崩溃 | 70.5% | **70.5%** (`10.3–10.9G` Req) | **61.5%** (`7.9–8.7G` Req) | **76.5%** (`7.4–7.6G` Req) |
| **`SP_ALU`** | 着色器 ALU 吞吐 | — | — | **16.52 – 17.86 G/s** | **12.36 – 13.63 G/s** | *(抢占非持久化槽清零)* |
| **`SP_BUSY`** | 着色器核心活跃 | — | — | **9.86 – 12.37 G/s** | **9.16 – 10.27 G/s** | *(同上)* |
| **`UCHE_BUSY`** | 统一 L2 缓存活跃 | — | 1.43 G/s | **1.64 – 2.03 G/s** | **1.53 – 1.72 G/s** | **1.62 – 1.63 G/s** |
| **`RB_BUSY` / `CCU_BUSY`** | 渲染后端 / 色彩缓存 | — | 4.34 / 4.23 G/s | **4.98–6.17 / 4.83–6.02 G/s** | **4.61–5.18 / 4.49–5.04 G/s** | **4.96–4.99 / 4.87–4.90 G/s** |
| **`LRZ_BUSY`** | 低分辨率深度剔除 | — | 2.15 G/s | **2.47 – 3.06 G/s** | **2.29 – 2.57 G/s** | **2.46 – 2.47 G/s** |
| **`UFC_BUSY`** | UBWC 压缩单元活跃 | 极低 | — | **809.5 – 1,014.4 M/s** | **744.8 – 835.5 M/s** | *(抢占非持久化槽清零)* |
| **`UFC_VB_RD`** | UBWC 元数据压缩读 | **0.27 M/s** | — | **11.30 – 12.17 M/s** (**45×**) | **5.88 – 6.46 M/s** (**24×**) | *(同上)* |

> 注：64 位 Zink 采样期间因并发 4 环硬件抢占，部分非持久化选择器寄存器（`HLSQ_BUSY` / `SP_*` / `UFC_*`）在首秒之后随抢占切换被清零；核心管线计数器（`CP_BUSY=99.6%`、`TP_ST_UCHE=96.6–103.9 M/s`、`TP_L1=76.5%`、`UCHE`/`RB`/`CCU`/`LRZ`）全程完整有效。

### 6.3 内核稳定性验证（`QcdxTraceDump.exe`）

全部 1080p/720p 压测完成后回读 KMD 状态：
```text
gpuOnline=1 activeChipRevId=0xD5000014 lastFailed=0x00000000 gpuFault=0x00000000
counts: total=20617 query=79 escape=5640 alloc=6897 ctx=90 submit=20325 fault=0
PREEMPT: multiRing=1 nrRings=4 level=1 curRing=1 state=0 gfxGran=200 cmpGran=200
PREEMPT cnt: trig=1696 done=1696 fault=0 timeout=0 avgUs=4222 maxUs=56438 lastUs=0
DPU: enabled=1 ubwc=1 initSt=0x00000000 proof=0x00001FFF mode=2 ubwcErr=0x00000000
DPU flips: queued=9350 applied=9348 directFlips=9331 mpoFlips=3629 ubwcFlips=8075 gopFallbacks=0
```
- **`gpuFault = 0`、`fault = 0`**；
- **`PREEMPT` 1,696 / 1,696 次 100% 正常完成（0 fault / 0 timeout）**；
- **DPU 12.0 全链路 UBWC 直扫 `ubwcErr = 0x0`、`gopFallbacks = 0`**。

---

## 七、部署产物清单、校验和与重注册 / 回滚指南

### 7.1 文件与 SHA-256 校验清单

| 文件 | 本地仓库路径 | 设备部署路径 | SHA-256 | 说明 |
|---|---|---|---|---|
| **`zink_gl.dll`** | `artifacts/mesa-zink-26.2.4/package/zink_gl.dll` | `C:\Windows\System32\zink_gl.dll` | `51627d52c13ccfe2bc831085e429f66407641baa10f0e3926577dffbd22b03c8` | 64 位 ARM64X 转发器 |
| **`zink_gl_arm64.dll`** | `artifacts/mesa-zink-26.2.4/package/zink_gl_arm64.dll` | `C:\Windows\System32\zink_gl_arm64.dll` | `fba8976c53ec67835a94130c37c4e739225ec4d22925cb6825651a8b9000d137` | 64 位 ARM64 Zink (GL 4.6) |
| **`zink_gl_x64.dll`** | `artifacts/mesa-zink-26.2.4/package/zink_gl_x64.dll` | `C:\Windows\System32\zink_gl_x64.dll` | `3c6b18fd3641a6569aa17e007cdc01b6f5f11b7aaa3e9e1738fd083bf7da8b43` | 64 位 x64 Zink (GL 4.6) |
| **`d3d12_gl_x86.dll`** | `artifacts/mesa-zink-26.2.4/package/d3d12_gl_x86.dll` | `C:\Windows\SysWOW64\d3d12_gl_x86.dll`<br>备份：`C:\Dada\M3\vulkan\d3d12_gl_x86.dll` | `818c182257ed575ab87f5a1cac290670140dec3f511f86cbe2d8e0daee2a7c98` | 32 位 x86 同族过滤版 (GL 4.6 + UBWC) |
| `d3d12_gl_x86.dll.orig` | — | `C:\Dada\M3\vulkan\d3d12_gl_x86.dll.orig` | `68a6ca7b...` | 旧版 32 位 GL 4.2 备份 |
| `dxil.dll` | — | `C:\Windows\SysWOW64\dxil.dll` | — | 32 位 DXIL 着色器签名器（`d3d12_gl_x86` 依赖） |

### 7.2 注册表配置与重注册命令（若后续重装驱动新建实例号如 `0004`）

`qcdxkm8750.inf` 升级覆盖同一设备实例时不会擦除 `OpenGL*` 键值；若全新安装生成了新实例号（先用 `Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\*" | Select PSChildName,DriverDesc,DriverVersion` 确认实例号，当前为 `0003`），执行以下 PowerShell 后重启即可：

```powershell
$key = "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0003"
Set-ItemProperty -Path $key -Name "OpenGLDriverName"    -Type String -Value "C:\Windows\System32\zink_gl.dll"
Set-ItemProperty -Path $key -Name "OpenGLVersion"       -Type DWord  -Value 1
Set-ItemProperty -Path $key -Name "OpenGLFlags"         -Type DWord  -Value 3
Set-ItemProperty -Path $key -Name "OpenGLDriverNameWow" -Type String -Value "C:\Windows\SysWOW64\d3d12_gl_x86.dll"
Set-ItemProperty -Path $key -Name "OpenGLVersionWow"    -Type DWord  -Value 1
Set-ItemProperty -Path $key -Name "OpenGLFlagsWow"      -Type DWord  -Value 3
Write-VolumeCache -DriveLetter C
```

### 7.3 一键回退至微软原版 `OpenGLOn12`

```powershell
$key = "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0003"
Remove-ItemProperty -Path $key -Name OpenGLDriverName,OpenGLVersion,OpenGLFlags,OpenGLDriverNameWow,OpenGLVersionWow,OpenGLFlagsWow -ErrorAction SilentlyContinue
Write-VolumeCache -DriveLetter C
```
（重启后 Windows 将自动回退至微软商店“OpenCL/OpenGL/Vulkan 兼容包”内置的 `OpenGLOn12`。）
