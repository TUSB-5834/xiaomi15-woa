# `qcdx8750` Official Driver Bundle vs. Open-Source `qcdxkm8750` KMD — Comprehensive Engineering Audit Report

- **Target Proprietary Bundle:** `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8750/` (**41 files on disk**: 36 `qcdx8750` `32.0.141.366` / `32.0.141.0` / `DX.50.35.00` artifacts + 5 `qcdx8480` `32.0.172.2` reference artifacts)
- **Open-Source KMD & Tooling Baseline:** `/home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/sources/woa-oneplus-ace5-pro/src/` (`qcom-gpu/wddm/*`, `qcom-gpu/*`, `dada-accelerators/*`, `dada-display/*`) and `/home/night/AI/Codex/WOA/xiaomi15-woa-qcom-adreno/tools/qcdx_m3/` (`gsl_proxy.c`, `qcdx_vk_layer.c`)
- **Target Hardware & OS:** Xiaomi 15 (`dada`), Qualcomm Snapdragon 8 Elite (SM8750-AB / Adreno 830 R1, `chip_id = 0x44050001`, `QCT chipId = 0x70D500`, `rev_id = 0xD5000014`), Windows 11 ARM64
- **Audit Mode:** Strictly read-only offline reverse engineering & decompilation (`pefile`, `capstone`, `llvm-objdump`, `rea`, `openssl`) cross-checked directly against open-source C/INF/headers. **Zero source files or reference binaries were modified.**

---

## 1. Executive Summary & Prioritized Risk Matrix

### 1.1 Architectural Comparison Summary

The reference directory `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8750/` contains **41 files** representing two distinct Qualcomm Windows-on-ARM driver generations:
1. **36 files belonging to the `qcdx8750` (`32.0.141.366`, `DriverVer=10/16/2026,32.0.141.366`, `ACPI\VEN_QCOM&DEV_F18F`) package:** `qcdxkm8750.sys` (WDDM 3.2 `0x11008`, 129 DDI slots, compiled from `qcdxkm8480.sys` lineage), `qcdxkmbase8750.bin` (23,049-byte `AeoB` ACPI/PEP/clock/registry/OPP configuration blob), `qcdx8750.inf`, `qcdx8750.cat` (custom-signed `CN = ClassFun Windows Driver Sign Certificate`), and **32 UMD/runtime/compiler/config files** (`32.0.141.0` UMDs, `DX.50.35.00` compilers, Khronos Vulkan loader/vulkaninfo `1.3.288.0`/`1.3.283.0`).
2. **5 `qcdx8480`-only (`32.0.172.2`, Sep 2026 Microsoft WHQL-signed) reference files** mixed into the same folder: `qcdxkm8480.sys` (WDDM 3.2 `0x11008`, 132 DDI slots), `qcdx8480.inf`, `qcdx8480.cat`, `qcav1e8480.mbn` (Blackfin AV1 encoder HFI firmware), and `qcvss8480.mbn` (Xtensa Iris VPU AV1 decoder firmware).

In contrast, the open-source KMD (`qcdxkm8750.sys`, `DriverVer=12/08/2026,31.0.8750.88`) targets **WDDM 2.9** (`DXGKDDI_INTERFACE_VERSION == 0xE003`, `qcdx_miniport.c:1717`) directly on bare-metal ACPI/UEFI without Qualcomm's proprietary PEP/HAL ACPI SMMU/clock providers (`qcdxkmbase8750.bin`). Because the open-source KMD owns SMMUv2 stage-1 page tables (`mmu.c`, 39-bit VA), LLCC slice activation (`gpu.c`, `sid=9`/`11`), GMU HFI/DCVS (`gmu.c`), RPMh/GCC clocks (`power.c`), and SM8750 DPU 12.0 direct scanout + LTPO/DSPP (`qcdx_dpu.c`, `qcdx_display.c`), its core graphics/compute/display path is genuinely functional — **provided** a small set of critical UMD bugs and KMD/INF boundary gaps are respected:

- **Asymmetric `0x70D500` (Adreno 830) Support Across UMDs:**
  - `qcvkarm64xum.dll`, `qcvkarm64xcompiler.dll`, `CB.dll`, `kcl.dll`, `qcclarm64xcompiler.dll`, `adreno_utils.dll`, `qcgpu*compilercore.dll` (all 3 archs), `qcdx11*um.dll` (all 3 archs), `qcdx12arm64xum.dll` (`ARM64` + `ARM64EC`), and `qcdxdmlarm64x.dll` natively support Adreno 830 (`0x44050001` / `0x70D500`). In fact, `qcdxdmlarm64x.dll` **rejects `0x70D600`** (`error 2`) and requires `0x70D500` or `0x70D700`.
  - Conversely, `qcdx12chpeum.dll`, `qcdx12x86um.dll`, `libgsluser.dll`, and all 3 `qcdxsd*` stats DLLs **omit `0x70D500` / `0xD5000014`**. This makes KMD's `IoIs32bitProcess(NULL)` `0x70D600` split (`qcdx_adapter_info.c:259-268`), `CmRegisterCallbackEx` WoW64 registry redirect (`qcdx_miniport.c:319-439`), and `gsl_proxy.c` (`0xD600020A` spoof + `0x44050001` restoration + `STATUS_PENDING` paging-fence fix) **load-bearing**.
- **INF Discovery Gaps for Vulkan, OpenCL, & 64-bit GPU Stats:** `qcdxkm8750.inf:33-51` omits `VulkanDriverName` (Critical for standard `vulkan-1.dll` ICD discovery), `OpenCLDriverName` (High for inbox `System32\OpenCL.dll`), `GpuStatisticsDriverName` (High for 64-bit `qcdxsdarm64x.dll`), and registers dead `32.0.181.0`-only `0xdb692cfd = 0` under `Dx12UMD`.
- **WDDM 3.2 & Escape Surface Gaps:** `qcdxkm8750.sys` (`32.0.141.366`) implements WDDM 3.2 (`HwQueue`, `CreateNativeFence`, `UpdateGpuVirtualAddress`, PoFx runtime F-states, `DxgkDdiSetBrightness`, 4-plane MPO3, 8 Miniport escapes, all 17 GfxLib escapes `0x10000000..0x10000010`, and DispLib `0x2*` escapes). Open-source `qcdx_escape.c` lacks `0x10000002..0x1000000A` (including `perfcounter_select`/`deselect` called by `libgsluser.dll` and `qcdxsd*`), zeroes `timeInState`/`states` in `0x1000000E`/`0x1000000F`, stubs `0x0000000D`/`0x0000000E` and `0x2*`, while `qcdx_miniport.c` runs WDDM 2.9 legacy contexts (`SubmitCommandVirtual`, 1-plane MPO3, `DXGK_BRIGHTNESS_INTERFACE` v1).
- **D3D12 Advanced Feature Caps Explicitly Disabled in `32.0.141.0`:** While `qcvkarm64xum.dll` exposes DXR raytracing (`VK_KHR_ray_tracing_pipeline`, `VK_KHR_ray_query`), VRS (`VK_KHR_fragment_shading_rate`), and Mesh Shaders (`VK_EXT_mesh_shader`), `qcdx12arm64xum.dll` (`32.0.141.0`) explicitly zeroes DXR, VRS, Mesh Shaders, Sampler Feedback, Work Graphs, and Enhanced Barriers in `GetCaps` (`0x180010e34..0x180010e50`, `0x180013f10`) even though `qcgpu*compilercore.dll` (`DX.50.35.00`) contains compiler backend passes for them.

---

### 1.2 Consolidated Risk & Discrepancy Matrix (All Findings)

**Classification Legend:** `Missing` (absent from KMD/INF) | `Stubbed` (present in KMD/UMD but returns no-op/zero/error) | `Mismatched` (different version, semantics, or value) | `Suboptimal` (works with functional/perf limit) | `Workaround-Required` (UMD defect masked by KMD/proxy) | `Parity-OK` (verified aligned or intentionally superseded)

| ID | Legacy ID | Severity | Classification | Subsystem / Files | Summary of Verified Gap or Parity | Report Section |
|---|---|---|---|---|---|---|
| **F-01** | M3-01 | **Critical** | `Missing` | INF / Vulkan ICD (`qcdxkm8750.inf` vs `vulkan-1.dll`) | `qcdxkm8750.inf:33-51` omits `VulkanDriverName` and `HKLM\SOFTWARE\Khronos\Vulkan\Drivers`; `vulkan-1.dll` (`0x180123718`) cannot discover `qcvk_icd_arm64x.json` natively. | §4.6, §4.9 |
| **F-02** | M1-05 | **Critical** | `Workaround-Required` | `libgsluser.dll` (`32.0.141.0`) vs `gsl_proxy.c` | `conv_revid_to_chipid` (`0x1803da400` / `0x1801cce50`) omits `0xD5000014` (`0x44050001`) and `get_ubwc_mode_from_chip_id` (`0x1803dd6d0`) falls back to mode `2`. `gsl_proxy.c:68,485,646-659` must spoof `0xD600020A` and restore `0x44050001`. | §4.2, §4.10 |
| **F-03** | M1-06 | **Critical** | `Workaround-Required` | `libgsluser.dll` (`32.0.141.0`) vs `gsl_proxy.c` | `libgsluser.dll` truncates `UMDRIVERPRIVATE+0x19C` via `ldrh` (`0x1803dd6b4`) and treats `STATUS_PENDING` (`0x103`) as **success** (not failure) on `ReserveGpuVA`/`MapGpuVA` (`0x1803e0e98` `tbnz w0, #0x1f`, `0x1803db03c..48` `ccmp w0, #0x103, #4, lt; b.eq`), skipping `wait_paging_fence` before returning `0`. `gsl_proxy.c:357-406,486,660-662` patches both. | §4.2, §4.4, §4.10 |
| **F-04** | M2-01 | **Critical** | `Workaround-Required` | `qcdx12chpeum.dll`, `qcdx12x86um.dll` vs `qcdx_adapter_info.c` | 32-bit/CHPE DX12 UMDs omit `0x70D500` (`0x100fd43c`, `0x100c12be`) -> `E_NOTIMPL` + NULL deref (`0x10010200`/`0x100127b3`). KMD `IoIs32bitProcess(NULL)` (`qcdx_adapter_info.c:259-268`) masks via `0x70D600`. | §4.2, §4.9 |
| **F-05** | M2-02 | **Critical** | `Mismatched` | `qcdxdmlarm64x.dll` vs `qcdxdml{chpe,x86}.dll` & KMD | `qcdxdmlarm64x.dll` (`0x1800139a8`) ONLY accepts `0x70D500` / `0x70D700` and rejects `0x70D600` (`error 2` at `0x180014760`). Under default `ChipIdOverride=0` (`0x70D600`), 64-bit DirectML fails; `0x70D500` must be active for 64-bit callers. | §4.2, §4.6 |
| **F-06** | M1-01 | **High** | `Mismatched` / `Missing` | WDDM Version & DDIs (`qcdxkm8750.sys` vs `qcdx_miniport.c`) | `qcdxkm8750.sys` (`0x140049718`) registers WDDM 3.2 (`0x11008`, 129 DDI slots: `HwQueue`, `CreateNativeFence`, `UpdateGpuVA`, PoFx, `SetBrightness`, ETW); KMD (`qcdx_miniport.c:1717`) is WDDM 2.9 (`0xE003`). | §4.1 |
| **F-07** | M1-03 | **High** | `Mismatched` | `UMDRIVERPRIVATE` (`0x730`) (`qcdxkm8750.sys` vs `qcdx_adapter_info.c`) | `qcdxkm8750.sys` (`0x1400a1b70`) sets `abiMinor=0x3B`, `wddmVersion=320`, populates `sqeUcodeVer`/`meUcodeVer`, `engineFlags`, `hwFeatureBits`, `secureMem*`, and `extraFlags`; KMD sets `abiMinor=0x3F`, `wddmVersion=290`, `sqeUcodeVer=0`, `engineFlags=0`, `hwFeatureBits=0`, `gpuVaMode=49`. | §4.2 |
| **F-08** | M1-04 | **High** | `Missing` / `Stubbed` | `DxgkDdiEscape` (`qcdxkm8750.sys` vs `qcdx_escape.c`) | `qcdxkm8750.sys` handles 8 Miniport (`0x0*`), all 17 GfxLib (`0x10000000..10`), and DispLib (`0x2*`) escapes. `qcdx_escape.c` omits `0x10000002..A` (incl. `perfcounter_select/deselect` used by `libgsluser`/`qcdxsd*`), zeroes `0x1000000E/F` arrays, and stubs `0x0000000D/E` & `0x2*`. | §4.3 |
| **F-09** | M1-07 | **High** | `Stubbed` / `Mismatched` | `libgsluser.dll` `HwQueue` & Stubbed GSL Calls | `libgsluser.dll` (`0x1803dcfc4`, `0x1803de9c8`) calls `D3DKMTSubmitCommandToHwQueue` if `+0x18` bit 0 is set despite **0 callers** to `D3DKMTCreateHwQueue`; 5 GSL funcs (`0x1801d2d80..3be0`) unconditionally return `-6`; `gsl_device_get_gpu_clock` (`0x180005310`) fails `w1=0x11`. | §4.1, §4.5, §4.10 |
| **F-10** | M1-09 | **High** | `Missing` / `Mismatched` | Memory, Paging, & `UpdateGpuVirtualAddress` | `qcdxkm8750.sys` implements `DxgkDdiUpdateGpuVirtualAddress` (`0x140645f10`), CRC-checked 3-mask `CreateAllocation` (`0x140653660`), and `0x20`-byte `OpenAllocation` handles (`0x1406550d0`); `qcdx_memory.c` omits `UpdateGpuVirtualAddress`, uses 2-segment placement, and `qcdx_miniport.c:1551` shares `QCDX_ALLOCATION*` directly. | §4.4 |
| **F-11** | M2-03 | **High** | `Workaround-Required` | WoW64 Registry Redirect (`qcdx1[12]*` vs `qcdx_miniport.c`) | All 6 DX11/DX12 UMDs pass `KEY_WOW64_64KEY` (`0x101`) to `RegOpenKeyExA`. KMD `CmRegisterCallbackEx` (`qcdx_miniport.c:319-439`) is mandatory to redirect 32-bit `0x70D600` callers to `WOW6432Node` (`0x8fc519b3=0`). | §4.9 |
| **F-12** | M2-04 | **High** | `Missing` / `Mismatched` | `qcdxsd*` GPU Stats & `qcdxkm8750.inf` | `qcdxkm8750.inf:40` omits 64-bit `GpuStatisticsDriverName`; all 3 `qcdxsd*` DLLs omit `0x70D500` (`0x180005884`, `0x100040fc`, `0x10002edc`), and KMD rejects `0x10000002/7/8/A` queried by `qcdxsd*`. | §4.2, §4.3, §4.9 |
| **F-13** | M3-02 | **High** | `Missing` | INF / OpenCL ICD (`qcdxkm8750.inf` vs `OpenCL.dll`) | `qcdxkm8750.inf:37-41` omits `OpenCLDriverName`. Qualcomm's `OpenCL.dll` (`0x18000F350`) masks via hardcoded `"OpenCL_adreno.dll"`, but Windows inbox `System32\OpenCL.dll` fails discovery without `OpenCLDriverName`. | §4.6, §4.9 |
| **F-14** | M3-03 | **High** | `Missing` / `Workaround-Required` | `qcvkarm64xum.dll` Disabled/Absent Extensions vs `qcdx_vk_layer.c` | `qcvkarm64xum.dll` omits `VK_EXT_extended_dynamic_state3`, `VK_KHR_external_memory_win32`, `VK_KHR_display` and disables `VK_EXT_memory_budget`, `VK_KHR_external_memory`, `VK_KHR_external_fence` on Windows (`case 7`, `0x1800f402c`). `qcdx_vk_layer.c` no-ops void `vkCmd*EXT` and deduplicates `vulkan_dzn`. | §4.6, §4.10 |
| **F-15** | M1-02 | **Medium** | `Missing` | `QueryAdapterInfo` (`0x25` `NATIVEFENCECAPS`) (`qcdxkm8480.sys` vs `qcdx_adapter_info.c`) | `qcdxkm8480.sys` (`0x1406346e0`) adds `Type 37` (`0x25`, `DXGKQAITYPE_NATIVEFENCECAPS` at `0x1406355b0`, while `0x22` returns `0xC000000D` as in `8750`); neither `qcdxkm8750.sys` (`0x14009fe70`) nor `qcdx_adapter_info.c` supports `0x25`. | §4.2 |
| **F-16** | M1-10 | **Medium** | `Mismatched` (Trap `Parity-OK`) | SMMU 39-bit vs 49-bit VA, LLCC, & `UcheTrapBase` | `qcdxkm8750.sys` delegates SMMU/LLCC to HAL/ACPI (`qcdxkmbase8750.bin` 49-bit `ENGS`); open-source KMD directly programs 39-bit SMMUv2 (`mmu.c:116-133`), `ZeroPage` (`0xE47`), LLCC `sid=9/11` (`gpu.c:290-318`), and matches `UcheTrapBase = 0x1FFFFFFFFF000ULL`. | §4.4 |
| **F-17** | M1-11 | **Medium** | `Mismatched` / `Missing` | Power, Clocks/DCVS, OPPs (`PMCL` vs `perf-table.h`), & Preemption | `qcdxkmbase8750.bin` `PMCL` lists 11 OPPs (`0..1100 MHz`), `REGR` sets `Preemption=26`, `qcdxkm8750.sys` implements PoFx (`0x140090950`); KMD `perf-table.h` has 17 speed-binned OPPs (`160..1200 MHz`), direct `power.c`/`gmu.c` DCVS+CLX, and SW preemption drain (`qcdx_scheduler.c:245-259`). | §4.5, §4.8 |
| **F-18** | M1-12 | **Medium** | `Mismatched` / `Missing` | Display / MPO3 (4-plane vs 1-plane) / Brightness3 / DispLib | `qcdxkm8750.sys` exposes 4-plane MPO3 (`0x140645810`), `DxgkDdiSetBrightness` (`+0x4a0`, `0x140628ec0`), and DispLib `0x2*` escapes; KMD (`qcdx_display.c:1706-1778,801-816` + `qcdx_dpu.c`) exceeds generic render via Xiaomi 15 DPU12 + LTPO 10 Hz + LUTDMA color, but caps MPO3 to 1-plane RGB and uses `DXGK_BRIGHTNESS_INTERFACE` v1. | §4.7 |
| **F-19** | M1-13 | **Medium** | `Missing` / `Mismatched` | INF `PETrust`, `FeatureScore`, `HwQueuedRenderPacketGroupLimit`, & Signers | `qcdx8750.inf` uses `FeatureScore=D1`, 18 `PETrust=true` DLLs, `SysWow64`/`SyChpe32` copies, `EnableFallbackToDisableSecureMode=1`; `qcdxkm8750.inf` uses `FeatureScore=F8`, omits `PETrust`/UMD copies/`HwQueuedRenderPacketGroupLimitPerNode`, and adds `RenderParameters` + `Dx11/12UMD` overrides. | §4.9 |
| **F-20** | M2-05 | **Medium** | `Mismatched` (Dead Reg) | `Dx12UMD` `0xdb692cfd` (`qcdxkm8750.inf:49-50` vs `qcdx12*um.dll`) | `0xdb692cfd` is absent from all three `32.0.141.0` `qcdx12*` DLLs (`0x8fc519b3` at `0x180d1a8f4`, `0xbf4e2477` at `0x180d65964`); it is a `32.0.181.0` Glymur setting. Harmless no-op on `32.0.141.0`. | §4.9 |
| **F-21** | M2-06 | **Medium** | `Stubbed` / `Mismatched` | D3D12 Caps (DXR/VRS/Mesh/SamplerFeedback/WorkGraphs/FL 12_2) | `qcdx12arm64xum.dll` zeroes DXR/Mesh/VRS/SamplerFeedback (`0x180010e34..50`), rejects Work Graphs (`0x433`/`0x434`), stubs Enhanced Barriers (`0x42d`/`0x42e`), and KMD `hwFeatureBits=0` caps FL at `12_1` for 39-bit SMMU. | §4.2, §4.6 |
| **F-22** | M2-07 | **Medium** | `Stubbed` / `Workaround-Required` | D3D11 Legacy `Render` (`0x13579024`) vs `SubmitCommandVirtual` | `qcdx11*` keeps legacy `Render` (`0x13579024`/`0x86420135`) alongside `SubmitCommandVirtual` (`0xCCAABBEE`); KMD `QcdxRender` (`qcdx_scheduler.c:626-638`) is a `QcdxDmaNop` stub (safe on WDDM 2.9 `SubmitCommandVirtual`). | §4.5 |
| **F-23** | M3-04 | **Medium** | `Suboptimal` / `Mismatched` | Vulkan Queue Families (Async Compute) & WSI (`qcvkarm64xum.dll`) | `qcvkarm64xum.dll` (`0x1800f88f4`) disables dedicated Async Compute queue (`bit 1`) by default (`+36644 = 0x5`) and switches WSI between DXGI shared NT handles (`sub_180138A90`) and `gsl_present` (`sub_18013A990`). | §4.5, §4.6 |
| **F-24** | M3-05 | **Medium** | `Workaround-Required` | OpenCL `CB.dll` SVM vs 39-bit SMMUv2 (`gpuVaMode=49`) | `CB.dll` probes GSL `memdesc+0x18 >> 31` (`0x180018F1C`) for `FINE_GRAIN_BUFFER | ATOMICS`; 39-bit SMMUv2 cannot support 47-bit 1:1 System SVM, so `gpuVaMode=49` + `gsl_proxy.c` 39-bit aperture must remain. | §4.4, §4.6 |
| **F-25** | M2-08 | **Low** | `Mismatched` | `wddmCaps1`, `preemptionCaps`, `VKUMD` comment, & `vulkan-1.dll` version | `qcdx_adapter_info.c:347` sets `wddmCaps1=2` (`0x448` ctx privdata vs `0x408`); `preemptionCaps=1` (0 DX12 reads); `qcvk_icd_arm64x.json` `"1.3.260"` vs `vulkan-1.dll` `1.3.283` (`"1.3.288.Dev Build"`) vs `qcvkarm64xum.dll` `1.4.0` (`0x404000` `vkEnumerateInstanceVersion`, `1.4.295` `PhysicalDeviceProperties`); `qcdx_miniport.c:215` comment says `A8xSettings+0x196c` instead of `QglSettings+0x9064`. | §4.2, §4.6, §4.9 |
| **F-26** | M1-08, M2-09, M2-10, M3-06 | **Info** | `Parity-OK` | `adreno_utils.dll`, `qcgpu*compilercore`, `qcegp*`, `OpenCL_adreno`, `CB`, `kcl`, `kernelmanager`, `qccl*`, `qcvk*compiler`, `vulkaninfo`, `qcav1e8480.mbn`, `qcvss8480.mbn` | Native `0x44050001` / `0x70D500` parity verified in `adreno_utils.dll` (`64px/64B/4096B` UBWC), `qcgpu*` (`DX.50.35.00`), `qcvkarm64xcompiler.dll`, `qcclarm64xcompiler.dll`, `kcl.dll`, `CB.dll`; `qcav1e8480.mbn` & `qcvss8480.mbn` are `qcdx8480` Iris VPU FWs correctly excluded from `qcdxkm8750`. | §4.2, §4.4, §4.6, §4.11 |

---

## 2. Complete 41-File `qcdx8750/` Binary Inventory & Decompilation Coverage Matrix

Every file present on disk in `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8750/` (**41 files**, zero subdirectories or hidden files) was inspected and accounted for below.

> **PE Architecture Legend:**
> - `PE32+ ARM64`: Native AArch64 (`Machine=0xAA64`, `Magic=0x20B`).
> - `PE32+ ARM64X`: Hybrid AArch64 + ARM64EC/x64 (`Machine=0xAA64`, `Magic=0x20B`, `CHPEMetadataPointer` v2).
> - `PE32 x86`: Pure 32-bit x86 (`Machine=0x014C`, `Magic=0x10B`). Deployed to `SysWow64`.
> - `PE32 x86 CHPE`: Hybrid x86/ARM64EC-32 (`Machine=0x014C`, `Magic=0x10B`, `CHPEMetadataPointer` v4). Deployed to `SyChpe32` as `*x86*.dll` (`qcdx8750.inf:157-163`).

| # | Filename | Size (Bytes) | Type / PE View & `ImageBase` | FileVersion / ProductVersion | Package Role | Audit Method | Key Finding IDs |
|---:|---|---:|---|---|---|---|---|
| 1 | `qcdxkm8750.sys` | 5,650,928 | `PE32+ ARM64` (`0xAA64`, `IB=0x140000000`, `Sz=0x71f000`) | `32.0.141.366` / `0x042295DF...` (`Orig: qcdxkm8480.sys`) | `qcdx8750` KMD | `pefile` + `capstone` + `rea` | F-06, F-07, F-08, F-10, F-16, F-17, F-18 |
| 2 | `qcdxkm8480.sys` | 6,868,032 | `PE32+ ARM64` (`0xAA64`, `IB=0x140000000`, `Sz=0x7dc000`) | `32.0.172.2` / `0x047F42D8...` | `qcdx8480`-only KMD | `pefile` + `capstone` + `rea` | F-06, F-15, §4.11 |
| 3 | `qcdxkmbase8750.bin` | 23,049 | Binary `AeoB` ACPI/Engine Blob (9 tags) | — | `qcdx8750` ACPI/OPP/REGR | Custom Python `AeoB` parser | F-16, F-17, §4.8 |
| 4 | `qcdx8750.inf` | 5,186 | INF (ASCII, `10/16/2026,32.0.141.366`, 175L) | — | `qcdx8750` INF | Text diff vs `qcdxkm8750.inf` | F-01, F-12, F-13, F-19 |
| 5 | `qcdx8480.inf` | 94,304 | INF (UTF-16LE, `09/09/2026,32.0.172.2`) | — | `qcdx8480`-only INF | UTF-16 decode & diff | F-19, §4.11 |
| 6 | `qcdx8750.cat` | 2,155,845 | PKCS#7 Security Catalog (`ClassFun` self-signed) | — | `qcdx8750` Catalog | `openssl pkcs7` cert dump | F-19, §4.9 |
| 7 | `qcdx8480.cat` | 2,509,428 | PKCS#7 Security Catalog (MS WHQL signed) | — | `qcdx8480`-only Catalog | `openssl pkcs7` cert dump | §4.9, §4.11 |
| 8 | `libgsluser.dll` | 5,828,080 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x597000`, 228 exp) | `32.0.141.0` / `0858.9.0.0.0` | `qcdx8750` GSL user thunk | `pefile` + `capstone` + `rea` | F-02, F-03, F-09, §4.10 |
| 9 | `adreno_utils.dll` | 597,488 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0xa1000`, 24 exp) | `32.0.141.0` / `0858.9.0.0.0` | `qcdx8750` UBWC/tiling utils | `pefile` + `capstone` + `rea` | F-26, §4.4 |
| 10 | `qcdx12arm64xum.dll` | 14,676,976 | `PE32+ ARM64X` (`IB=0x180000000`, CHPE v2) | `32.0.141.0` / `329.0.0.0.0` | `qcdx8750` D3D12 UMD (64b) | `pefile` + `capstone` | F-07, F-11, F-20, F-21, F-25 |
| 11 | `qcdx12chpeum.dll` | 5,392,368 | `PE32 x86 CHPE` (`IB=0x10000000`, CHPE v4) | `32.0.141.0` / `329.0.0.0.0` | `qcdx8750` D3D12 UMD (CHPE) | `pefile` + `capstone` | F-04, F-11, F-20 |
| 12 | `qcdx12x86um.dll` | 9,923,568 | `PE32 x86` (`IB=0x10000000`) | `32.0.141.0` / `329.0.0.0.0` | `qcdx8750` D3D12 UMD (x86) | `pefile` + `capstone` | F-04, F-11, F-20 |
| 13 | `qcdx11arm64xum.dll` | 21,491,184 | `PE32+ ARM64X` (`IB=0x180000000`, CHPE v2) | `32.0.141.0` / `159.0.0.0.0` | `qcdx8750` D3D11 UMD (64b) | `pefile` + `capstone` | F-11, F-22, §4.2 |
| 14 | `qcdx11chpeum.dll` | 12,154,352 | `PE32 x86 CHPE` (`IB=0x10000000`, CHPE v4) | `32.0.141.0` / `159.0.0.0.0` | `qcdx8750` D3D11 UMD (CHPE) | `pefile` + `capstone` | F-11, F-22, §4.2 |
| 15 | `qcdx11x86um.dll` | 9,881,584 | `PE32 x86` (`IB=0x10000000`) | `32.0.141.0` / `159.0.0.0.0` | `qcdx8750` D3D11 UMD (x86) | `pefile` + `capstone` | F-11, F-22, §4.2 |
| 16 | `qcgpuarm64xcompilercore.dll` | 51,273,712 | `PE32+ ARM64X` (`IB=0x180000000`, CHPE v2) | `32.0.141.0` / `DX.50.35.00` | `qcdx8750` DX Compiler (64b) | `pefile` + `capstone` | F-26, §4.2, §4.6 |
| 17 | `qcgpuchpecompilercore.dll` | 30,714,352 | `PE32 x86 CHPE` (`IB=0x10000000`, CHPE v4) | `32.0.141.0` / `DX.50.35.00` | `qcdx8750` DX Compiler (CHPE) | `pefile` + `capstone` | F-26, §4.2, §4.6 |
| 18 | `qcgpux86compilercore.dll` | 24,517,616 | `PE32 x86` (`IB=0x10000000`) | `32.0.141.0` / `DX.50.35.00` | `qcdx8750` DX Compiler (x86) | `pefile` + `capstone` | F-26, §4.2, §4.6 |
| 19 | `qcdxdmlarm64x.dll` | 17,666,544 | `PE32+ ARM64X` (`IB=0x180000000`, CHPE v2) | `32.0.141.0` / `329.0.0.0.0` | `qcdx8750` DirectML (64b) | `pefile` + `capstone` | F-05, §4.2, §4.6 |
| 20 | `qcdxdmlchpe.dll` | 13,339,120 | `PE32 x86 CHPE` (`IB=0x10000000`, CHPE v4) | `32.0.141.0` / `329.0.0.0.0` | `qcdx8750` DirectML (CHPE) | `pefile` + `capstone` | F-05, §4.2, §4.6 |
| 21 | `qcdxdmlx86.dll` | 13,201,904 | `PE32 x86` (`IB=0x10000000`) | `32.0.141.0` / `329.0.0.0.0` | `qcdx8750` DirectML (x86) | `pefile` + `capstone` | F-05, §4.2, §4.6 |
| 22 | `qcdxsdarm64x.dll` | 6,316,016 | `PE32+ ARM64X` (`IB=0x180000000`, CHPE v2) | `32.0.141.0` / `70.0.0.0.0` | `qcdx8750` GPU Stats (64b) | `pefile` + `capstone` | F-12, §4.3 |
| 23 | `qcdxsdchpe.dll` | 3,850,736 | `PE32 x86 CHPE` (`IB=0x10000000`, CHPE v4) | `32.0.141.0` / `70.0.0.0.0` | `qcdx8750` GPU Stats (CHPE) | `pefile` + `capstone` | F-12, §4.3 |
| 24 | `qcdxsdx86.dll` | 1,658,352 | `PE32 x86` (`IB=0x10000000`) | `32.0.141.0` / `70.0.0.0.0` | `qcdx8750` GPU Stats (x86) | `pefile` + `capstone` | F-12, §4.3 |
| 25 | `qcegparm64x.dll` | 2,572,784 | `PE32+ ARM64X` (`IB=0x180000000`, CHPE v2) | `32.0.141.0` / `67.0.0.0.0` | `qcdx8750` App Profile (64b) | `pefile` + `capstone` | F-26, §4.9 |
| 26 | `qcegpchpe.dll` | 1,848,304 | `PE32 x86 CHPE` (`IB=0x10000000`, CHPE v4) | `32.0.141.0` / `67.0.0.0.0` | `qcdx8750` App Profile (CHPE) | `pefile` + `capstone` | F-26, §4.9 |
| 27 | `qcegpx86.dll` | 1,255,920 | `PE32 x86` (`IB=0x10000000`) | `32.0.141.0` / `67.0.0.0.0` | `qcdx8750` App Profile (x86) | `pefile` + `capstone` | F-26, §4.9 |
| 28 | `qcvkarm64xum.dll` | 30,426,096 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x1d44000`, 344 exp) | `32.0.141.0` / `0858.9.0.0.0` | `qcdx8750` Vulkan ICD | `pefile` + `rea` + `llvm-objdump` | F-14, F-23, F-25, §4.6 |
| 29 | `qcvkarm64xcompiler.dll` | 3,246,064 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x36e000`, CHPE v2) | `32.0.141.0` / `DX.50.35.00` | `qcdx8750` Vulkan Compiler | `pefile` + `rea` | F-26, §4.6 |
| 30 | `qcvk_icd_arm64x.json` | 138 | JSON ICD manifest (`1.0.0`, `"api_version": "1.3.260"`) | — | `qcdx8750` Vulkan ICD JSON | Text & schema inspection | F-01, F-25, §4.6 |
| 31 | `vulkan-1.dll` | 2,434,032 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x25d000`, 246 exp) | `1.3.288.Dev Build` | `qcdx8750` Khronos Loader | `pefile` + `rea` | F-01, F-25, §4.6 |
| 32 | `vulkaninfo.exe` | 4,217,328 | `PE32+ ARM64X` (`IB=0x140000000`, `Sz=0x411000`, CHPE v2) | `1.3.283.Dev Build` | `qcdx8750` Vulkan Info CLI | `pefile` + `rea` | F-26, §4.6 |
| 33 | `VulkanRT-License.txt` | 3,929 | Text (Apache-2.0 / MIT, Khronos/LunarG 2015–2024) | — | `qcdx8750` RT License | Text inspection | F-26, §4.6 |
| 34 | `OpenCL.dll` | 522,224 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x82000`, 192 exp) | `32.0.141.0` / `0856.5.0.0.0` | `qcdx8750` Patched OCL ICD | `pefile` + `rea` | F-13, §4.6 |
| 35 | `OpenCL_adreno.dll` | 747,504 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0xc0000`, 7 exp) | `32.0.141.0` / `0856.5.0.0.0` | `qcdx8750` OCL ICD Shim | `pefile` + `rea` | F-26, §4.6 |
| 36 | `CB.dll` | 32,878,576 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x1f86000`, 393 exp) | `32.0.141.0` / `0856.5.0.0.0` | `qcdx8750` OCL 3.0 Core | `pefile` + `rea` | F-24, F-26, §4.6 |
| 37 | `kcl.dll` | 31,231,984 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x1dcf000`, 78 exp) | `32.0.141.0` / `0856.5.0.0.0` | `qcdx8750` OpenCLML Kernels | `pefile` + `rea` | F-26, §4.6 |
| 38 | `kernelmanager.dll` | 336,368 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x58000`, 23 exp) | `32.0.141.0` / `0856.5.0.0.0` | `qcdx8750` OpenCLML Mgr | `pefile` + `rea` | F-26, §4.6 |
| 39 | `qcclarm64xcompiler.dll` | 51,802,096 | `PE32+ ARM64X` (`IB=0x180000000`, `Sz=0x3177000`, 19 exp) | `32.0.141.0` / `DX.50.35.00` | `qcdx8750` OCL Compiler | `pefile` + `llvm-objdump` | F-26, §4.6 |
| 40 | `qcav1e8480.mbn` | 4,607,848 | `ELF32 LE` (`e_machine=0x6A` Blackfin, 4 PHDRs) | AV1 Enc HFI FW | `qcdx8480`-only VPU FW | `readelf` + `strings` | F-26, §4.11 |
| 41 | `qcvss8480.mbn` | 2,511,560 | `ELF32 LE` (`e_machine=0x5E` Xtensa, 22 PHDRs) | Iris VPU AV1 Dec FW | `qcdx8480`-only VPU FW | `readelf` + `strings` | F-26, §4.11 |

---

## 3. Complete Open-Source KMD Source Map & Interface Coverage Matrix

Every requested KMD file/interface (`qcdx_abi.h`, `qcdx_adapter_info.c` [`qcdx_query.c`], `qcdx_escape.c`, `qcdx_miniport.c`, `qcdx_memory.c`, `qcdx_scheduler.c`, `qcdx_display.c`, `qcdx_dpu.c`, `gpu.c`, `gmu.c`, `mmu.c`, `power.c`, `tables.h`, `perf-table.h`, `qcdxkm8750.inf`, `tools/qcdx_m3/gsl_proxy.c`, `tools/qcdx_m3/qcdx_vk_layer.c`), plus `dada-accelerators/*`, `dada-display/*`, and `dada_adreno.sys` reference files are mapped below with exact verified line counts.

### 3.1 `qcdxkm8750.sys` & User-Mode Tooling Files

| File Path (relative to `sources/woa-oneplus-ace5-pro/src/` unless noted) | Lines | Requested Interface Mapping & Role | Audit Section(s) |
|---|---:|---|---|
| `qcom-gpu/wddm/qcdx_abi.h` | 1,087 | **`qcdx_abi.h`**: KMD↔UMD wire ABI (`1840B` `UMDRIVERPRIVATE`, `304B+76*(N-1)` `QCTALLOCATIONINFO`, `0xCCAABBEE` TLV, Escape IDs, `0xDD87`..`0xDD89` traces) | §4.2, §4.3, §4.4, §4.5 |
| `qcom-gpu/wddm/qcdx_adapter.h` | 495 | Adapter, device, allocation, context, DPU, LTPO, DSPP, and trace ring state structures (`QCDX_ADAPTER`, `QCDX_ALLOCATION`, etc.) | §4.1, §4.4, §4.7 |
| `qcom-gpu/wddm/qcdx_adapter_info.c` | 493 | **Maps to requested `qcdx_query.c`**: `QcdxQueryAdapterInfo` (`DXGKQAITYPE_*` 0,1,10,11,13,14,15,16,24,25,26,27,29,47), `QcdxStandardAllocation` | §4.2, §4.4, §4.6 |
| `qcom-gpu/wddm/qcdx_escape.c` | 408 | **`qcdx_escape.c`**: `QcdxEscape` (`0x0000DD87..89` custom trace/DPU/thermal + `0x0*`/`0x1*`/`0x2*` private escapes) | §4.3, §4.8 |
| `qcom-gpu/wddm/qcdx_miniport.c` | 1,790 | **`qcdx_miniport.c`**: WDDM 2.9 `DriverEntry` (`0xE003`), UMD registry defaults, `CmRegisterCallbackEx` WoW64 redirect, `OpenAllocation`, `CreateContext`, `SetPowerState`, `QueryInterface`, `CollectDbgInfo` | §4.1, §4.4, §4.7, §4.9 |
| `qcom-gpu/wddm/qcdx_memory.c` | 1,115 | **`qcdx_memory.c`**: `QcdxCreateAllocation`, `QcdxBuildPagingBuffer`, `UpdatePageTableLocked`, `QcdxGpuPte` (`0xE47`/`0xE4B`/`Contig64K`), `dc cvac` PT flush | §4.4 |
| `qcom-gpu/wddm/qcdx_scheduler.c` | 887 | **`qcdx_scheduler.c`**: `QcdxSubmitCommandVirtual` (`0xCCAABBEE`), `QcdxRender` (NOP stub), `QcdxWorker`, SW `TakePreemption`, `QcdxWaitGpuIdleForUnmap` | §4.5 |
| `qcom-gpu/wddm/qcdx_display.c` | 2,075 | **`qcdx_display.c`**: VidPn modes (`24..120Hz`), LTPO idle (`10Hz`), `SetVidPnSourceAddress`, 1-plane MPO3 (`OverlayCaps`/`OverlaySupport3`), `QcdxBrightnessInterface` v1, GOP fallback | §4.7 |
| `qcom-gpu/wddm/qcdx_dpu.c` | 2,134 | **`qcdx_dpu.c`**: SM8750 DPU 12.0 linear/UBWC 5.0 scanout, 10 SSPPs, RegDMA `0x0AF80000`, DSPP 3D LUT/PCC/GC/Dither, TE | §4.4, §4.7 |
| `qcom-gpu/gpu.c` | 492 | **`gpu.c`**: Ringbuffer submission (`GpuSubmitRootBatch`), Gen8 `PREA` + `0x56` `CtxSave` isolation, `gen80000_{sqe,aqe}.fw`, LLCC `sid=9/11`, `UcheTrapBase`, DIRQL fences | §4.4, §4.5, §4.8 |
| `qcom-gpu/gmu.c` | 416 | **`gmu.c`**: GMU HFI boot, `gen80000_gmu.bin`, dynamic CN0/SH0/MC0/ACV bandwidth voting, ACD/CLX, `GpuStepWiseCooling` + `GpuDelayDown8750` DCVS | §4.8 |
| `qcom-gpu/mmu.c` | 193 | **`mmu.c`**: SMMUv2 stage-1 39-bit (`T0SZ=25`), `CB0_TCR` (`0x00803419`), `MAIR0` (`0x00F4FF44`), `Prr` zero page, streams `{0,1,5}` | §4.4 |
| `qcom-gpu/power.c` | 174 | **`power.c`**: RPMh RSC (`0x16520000`), GCC (`0x71150`/`0x71010`), GX GDSC (`0x9080`), GPU PLL, branch clocks, SMC `0xC2002801` (skips `lcx.lvl`/`lmx.lvl` on 8750) | §4.8 |
| `qcom-gpu/hardware.c` | 103 | MMIO bind (`0x03D00000`, GCC, RSC, Db, Thermal `0x0C228000..A000`), interrupts (RBBM, GMU, SMMU), `GpuTimestamp` (19.2 MHz) | §4.8 |
| `qcom-gpu/tables.h` | 44 | **`tables.h`**: 40-entry Gen8 non-context register init table (`GpuRegisters[]`, `REG_A8XX_CP_SMMU_STREAM_ID_LPAC=0x101`, `RB_CCU_DBG_ECO_CNTL`, etc.) | §4.6, §4.8 |
| `qcom-gpu/perf-table.h` | 12 | **`perf-table.h`**: 17-entry `GpuOpps[]` (`160..1200 MHz`) + `GpuSpeedMask` fuse bins (`0/252, 242, 232, 221, 190`) | §4.8 |
| `qcom-gpu/{gpu.h,regs.h,uapi.h,policy.h,context-protocol.h,deferred-free.h,mmu-table.h}` | 471 | Shared GPU headers (`gpu.h` 105L, `regs.h` 129L, `policy.h` 115L, `context-protocol.h` 49L, `uapi.h` 38L, `deferred-free.h` 19L, `mmu-table.h` 16L) | §4.4, §4.5, §4.8 |
| `dada-accelerators/qcdxkm8750.inf` | 104 | **`qcdxkm8750.inf`**: `DriverVer=31.0.8750.88`, PnP IDs (`DADG0830`/`QCOM0F36`), `FeatureScore=F8`, UMD keys, `Dx11/12UMD` overrides, `RenderParameters` | §4.9 |
| `dada-accelerators/{entry.c,gpu-render.c,gpu-render.h,gpu-pas.c,gpu-pas.h,gpu-trace.c,gpu-smc.S,driver-version.rc}` | 448 | `DadaAcceleratorEntry` (20L), `gpu-render.c/h` (141L), `gpu-pas.c/h` (179L, ZAP auth), `gpu-trace.c` (52L), `gpu-smc.S` (29L), `driver-version.rc` (27L) | §4.1, §4.8 |
| `dada-display/{command.c,te.c,packet.h,rates.h,dod/target-mode.h}` | 501 | MIPI DSI DCS commands (`command.c` 353L: DBV `0x51/52`, DC `0x6c`, rate `0x71`), TE (`te.c` 51L), `packet.h` (37L), `rates.h` (45L), `target-mode.h` (15L) | §4.7 |
| `tools/qcdx_m3/gsl_proxy.c` (superproject) | 675 | **`libgsluser` forwarding proxy**: 228-export forwarder to `libgsluser_qcom.dll` + 6 IAT hooks (`QAI`, `CreatePQ`, `ReserveGpuVA`, `MapGpuVA`, `OpenNtRes`) + `gsl_*` overrides | §4.10 |
| `tools/qcdx_m3/qcdx_vk_layer.c` (superproject) | 481 | **Vulkan implicit compat layer**: no-ops unsupported void `vkCmd*EXT` (`k_void_cmds[]`) + deduplicates/hides `vulkan_dzn` (`0x4D4F4351`) | §4.6, §4.10 |

### 3.2 Reference-Only / Probe / Separate Build Files (Unmodified)

- **`dada_adreno.sys` WDDM backend (protected reference only, 6,007 lines):** `qcom-gpu/wddm/{miniport.c(685), bridge.c(646), display.c(682), display-power.c(438), dpu.c(644), gpu-scanout.c(416), memory.c(299), present.c(124), scanout.c(85), scheduler.c(621), shared-memory.c(181), adapter-info.c(247), abi.h(31), adapter.h(238), color-config.h(82), dpu-completion.h(10), dpu.h(18), fence-order.h(11), gpu-color-shader-bin.h(143), gpu-scanout-builder.h(241), gpu-scanout.h(22), gpuva.h(43), memory-layout.h(23), scanout.h(9)}` + `dada-accelerators/dada_adreno.inf(68)`.
- **Other `dada-accelerators/` & `dada-display/` targets/probes/tests (unused by `qcdxkm8750.sys`, 2,869 lines):** `dada-accelerators/{dada_cdsp.inf(51), dada_npu_mcdm.inf(43), gpu-pas-probe.c(57)}` + `dada-display/{README.md(99), dada_display.inf(42), dada_display.rc(29), dada_display_probe.inf(30), probe.c(242), dod/*(1133), tests/*(261)}`.

---

## 4. Subsystem-by-Subsystem Deep-Dive Audit

### 4.1 WDDM Versioning, `DriverEntry` DDIs, & `HwQueue` / Native Fence / `UpdateGpuVirtualAddress`

- **Binary Evidence (`qcdxkm8750.sys` `32.0.141.366` vs `qcdxkm8480.sys` `32.0.172.2`, `PE32+ ARM64`, `IB=0x140000000`):**
  - `qcdxkm8750.sys` `DriverEntry` (`0x140247460 -> 0x140247498 -> 0x140048c40 -> DxgkInitialize 0x140248090`) and `qcdxkm8480.sys` (`0x1401fe1a0 -> 0x1401fe1d8 -> 0x1400146d0 -> DxgkInitialize 0x1401fead8`) both register `DRIVER_INITIALIZATION_DATA.Version = 0x11008` (**WDDM 3.2** at `0x140049718` / `0x140014fb4`), followed by `DxgkCbQueryFeatureInterface` (`[DXGKRNL+0x3a0]` magic `0x42784471` at `0x140049e50` / `0x140015734`).
  - `qcdxkm8750.sys` populates **129** `DRIVER_INITIALIZATION_DATA` slots (`+0x000..+0x5f0`); `qcdxkm8480.sys` populates **132** slots (`+0x000..+0x5f0`, adding 3 PoFx power-component slots `+0x430` `0x140018a30`, `+0x440` `0x1400190c0`, `+0x448` `0x1400191e0`).
  - Key WDDM 2.x/3.x DDI slots verified in `qcdxkm8750.sys`:
    - `+0x080`: `DxgkDdiControlEtwLogging` (`0x140635ed0`)
    - `+0x3a0`: `DxgkDdiCreateHwContext` (`0x140632010`)
    - `+0x3e0`: `DxgkDdiMapGpuVirtualAddress` (`0x140643f70`)
    - `+0x3e8`: `DxgkDdiUpdateGpuVirtualAddress` (`0x140645f10`)
    - `+0x3f0`: `DxgkDdiCheckMultiPlaneOverlaySupport3` (`0x1406457e0`)
    - `+0x3f8`: `DxgkDdiGetMultiPlaneOverlayCaps` (`0x140645810`)
    - `+0x400`: `DxgkDdiGetPostCompositionCaps` (`0x1406459d0`, `1.0f`)
    - `+0x420`: `DxgkDdiSetPowerComponentFState` (`0x140090950`)
    - `+0x428`: `DxgkDdiPowerRuntimeControlRequest` (`0x140090a70`)
    - `+0x478`: `DxgkDdiCreateHwQueue` (`0x140632600`)
    - `+0x480`: `DxgkDdiSubmitCommandToHwQueue` (`0x140632b90`)
    - `+0x488`: `DxgkDdiPresentToHwQueue` (`0x140652510 -> 0x140651720`)
    - `+0x4a0`: `DxgkDdiSetBrightness` (`0x140628ec0`, `0..100`)
    - `+0x4d0..+0x4e8`: 4 WPP-log + `STATUS_SUCCESS` stubs
    - `+0x5f0`: `DxgkDdiCreateNativeFence` (`0x14009ea00` in `8750`, `0x1400175b0` in `8480`)
  - **`libgsluser.dll` (`32.0.141.0`) `HwQueue` Hazard:** `libgsluser.dll` resolves `D3DKMTCreateHwQueue` (`0x180589f98`) with **0 direct callers**, yet `0x1803dcfc4` (`CreateContext`) sets `HwQueueSupported` bit 4 and `0x1803deaf4`/`0x1803e35c8` call `D3DKMTSubmitCommandToHwQueue` (`0x18058a000`) whenever `UMDRIVERPRIVATE+0x18` (`engineFlags`) bit 0 is set!
- **KMD Source Evidence:**
  - `qcdx_miniport.c:1712-1790` asserts `C_ASSERT(DXGKDDI_INTERFACE_VERSION == 0xE003)` (**WDDM 2.9** at `:1717`) and registers `CreateContext`, `SubmitCommandVirtual`, `Render`/`RenderKm`, `Patch`, `SubmitCommand`, `Escape`, `BuildPagingBuffer`, `PreemptCommand`, `QueryCurrentFence`, `GetNodeMetadata`, `ResetEngine`, plus display DDIs via `QcdxDisplayRegisterDdi` (`:1779`, `qcdx_display.c:2050-2075`).
  - `qcdx_adapter_info.c:78,123,272,358` reports `DXGKDDI_WDDMv2_9` / `wddmVersion = 290u` and explicitly leaves `engines[0].engineFlags = 0` (`:272`).
- **Assessment (`F-06`, `F-09` — `High`, `Mismatched`/`Missing`):** Staying on WDDM 2.9 (`0xE003`) with `engineFlags = 0` is internally consistent and prevents `libgsluser.dll` from entering its broken `HwQueue` submit path. Upgrading to WDDM 3.2 requires implementing `UpdateGpuVirtualAddress`, `CreateHwContext`/`CreateHwQueue`/`SubmitCommandToHwQueue`, `CreateNativeFence`, and PoFx DDIs together.

---

### 4.2 `DxgkDdiQueryAdapterInfo`, `UMDRIVERPRIVATE` (`0x730`), & Chip ID / `0x70D500` Matrix

#### A. `DXGKQAITYPE_*` Coverage (`qcdxkm8750.sys` / `qcdxkm8480.sys` vs `qcdx_adapter_info.c`, `F-15`)
- **Binary Evidence:** `qcdxkm8750.sys` (`0x14009fe70`) handles `DXGKQAITYPE` bitmask `0x2c01e000` (bits `13` `GPUMMUCAPS`, `14` `PAGETABLELEVELDESC`, `15` `PHYSICALADAPTERCAPS`, `16` `DISPLAY_DRIVERCAPS_EXTENSION`, `26` `ADAPTERPERFDATA_CAPS`, `27` `GPUVERSION`, `29` `WDDMDEVICECAPS`) plus explicit cases `0` (`UMDRIVERPRIVATE`), `1` (`DRIVERCAPS`), `5` (`QUERYSEGMENT3`), `6`, `7`, `9` (`STATUS_NOT_IMPLEMENTED`), `0xA` (`HISTORYBUFFERPRECISION`), `0xB` (`QUERYSEGMENT4`), `0x11`, `0x13`, `0x14` (`DISPLAYID_DESCRIPTOR`), `0x17`, `0x18`, `0x19` (`ADAPTERPERFDATA`), and `0x22` (branches to `0x1400a007c`, returning `0xC000000D` `STATUS_INVALID_PARAMETER`). `qcdxkm8480.sys` (`0x1406346e0`) adds `0x25` (`Type 37`, `DXGKQAITYPE_NATIVEFENCECAPS` at `0x1406355b0`, size `0x38`, `{+0x00=8, +0x04=1}`), while its `0x22` jump table slot (`0x140636a54[0x22]`) likewise returns `0xC000000D` (`0x140636a28 -> ldr w19, #0x140636ba4`).
- **KMD Evidence:** `qcdx_adapter_info.c:36-399` handles exact WDK `d3dkmddi.h` types `0` (`UMDRIVERPRIVATE`, both `0x730`-byte adapter and `0x190`-byte MPO), `1` (`DRIVERCAPS`), `10` (`HISTORYBUFFERPRECISION`), `11` (`QUERYSEGMENT4`), `13` (`GPUMMUCAPS`, 39-bit), `14` (`PAGETABLELEVELDESC`), `15` (`PHYSICALADAPTERCAPS`), `16` (`DISPLAY_DRIVERCAPS_EXTENSION`), `24` (`NODEPERFDATA`), `25` (`ADAPTERPERFDATA`), `26` (`ADAPTERPERFDATA_CAPS`), `27` (`GPUVERSION`, `L"Adreno 830"`), `29` (`WDDMDEVICECAPS`, `DXGKDDI_WDDMv2_9`), and `47` (`64BITONLYCAPS`, `SupportsOnly64Bit = 0`).

#### B. `UMDRIVERPRIVATE` (`0x730` Bytes) Field-by-Field Comparison (`F-07`, `F-04`)

| Offset | Field (`qcdx_abi.h`) | `qcdxkm8750.sys` (`0x1400a1b70`) | UMD Consumer Behavior | KMD (`qcdx_adapter_info.c`) | Status |
|---|---|---|---|---|---|
| `+0x000` | `size` | `0x730` (1840 B) | Checked by `libgsluser` (`0x1803dc6f0`), `qcdx12*` (`0x180010c00`), `qcdx11*` | `qcdx_adapter_info.c:241`: `0x730` | `Parity-OK` |
| `+0x004` | `abiMajor` | `4` | Must be `4` (`libgsluser` `0x1803dc6f0`, `qcdx12*` `0x180010c7c`) | `qcdx_adapter_info.c:242`: `4` | `Parity-OK` |
| `+0x008` | `abiMinor` | `0x3B` (59) | `libgsluser` logs warn if `!= 0x3B`; `qcdx12*` warns if `!= 0x3C`, gates AQE on `>= 0x39` (`0x180066498`) | `qcdx_adapter_info.c:243`: `0x3F` (`63`) | `Mismatched` (Low) |
| `+0x00C` | `engines[0].chipFamily` | `7` (`A8X`) | `qcdx12*` (`0x180010cdc`) accepts `{6,7,8}` | `qcdx_adapter_info.c:269`: `7` | `Parity-OK` |
| `+0x010` | `engines[0].chipId` | `0x70D500` | See §4.2.C Matrix below | `qcdx_adapter_info.c:254-270`: `0x70D500` (64b) / `0x70D600` (32b or default) | `Workaround-Required` |
| `+0x014` | `engines[0].chipRevId` | `0xD5000014` | `libgsluser` omits `0xD5000014` (`gsl_proxy.c:485` spoofs `0xD600020A`) | `qcdx_adapter_info.c:253,271`: `0xD5000014` | `Workaround-Required` |
| `+0x018` | `engines[0].engineFlags` | `[x20+0x1ec4]` (bit 0 = HwQueue) | `libgsluser` (`0x1803dcfc4`) enters broken `HwQueue` submit if bit 0 set | `qcdx_adapter_info.c:272`: `0` (intentional) | `Mismatched` (Safe) |
| `+0x190` | `gmemSizeBytes` | `0x00C00000` (12 MiB) | Read by `libgsluser`, `qcdx12*`, `qcdx11*` | `qcdx_adapter_info.c:275`: `0x00C00000` | `Parity-OK` |
| `+0x19C..19E` | `sqeUcodeVer`/`meUcodeVer` | Populated via `strh` | `libgsluser` truncates `+0x19C` via `ldrh` (`0x1803dd6b4`); `qcvk` checks `< 0x01500052` unless `0` | `qcdx_adapter_info.c:285-286`: `0u / 0u` (`gsl_proxy.c:661` sets `0x01500081`) | `Workaround-Required` |
| `+0x318` | `displayCaps` | DPU UBWC cap bit 0 | `qcdx11*` (`0x1800b7e30`) gates primary UBWC/Macrotile on bit 0 | `qcdx_adapter_info.c:292`: `QcdxDpuUbwcActive(a) ? 1 : 0` | `Parity-OK` |
| `+0x35C` | `cuSimdInfo` | Populated | `qcdx12*` (`0x180011a38`) checks `== 0x57` legacy branch | `qcdx_adapter_info.c:294`: `0x00001803` | `Parity-OK` |
| `+0x36C, +0x388` | `hwProductInfo[4..7]`, `highestBankBit` | Populated | `libgsluser` reads `+0x36C & 0x7F` (`highest_bank_bit`) | `qcdx_adapter_info.c:300-305`: `16u` in both | `Parity-OK` |
| `+0x38C` | `gpuMaxFreqKhz` | Populated from clocks | Static GPU max freq | `qcdx_adapter_info.c:306`: `maxKhz` | `Parity-OK` |
| `+0x3B0..3BF` | `gpuVaApertureInfoLo/Hi`, `gpuVaRangeSize` | `UcheTrapBase` + `GmemVA` | `libgsluser` (`0x1803ddb08`) copies to `devinfo_ext+80` | `qcdx_adapter_info.c:321-323`: `0x1FFFFFFFFF000ULL`, `0x04000000ULL` | `Parity-OK` |
| `+0x3C0` | `gpuVaMode` | `47` / `48` (ACPI 49b VA) | `<= 48` triggers `VirtualAlloc2` 1:1 SVM loop in `qcdx12*` & `VirtualAlloc(0x140000000)` in `libgsluser` | `qcdx_adapter_info.c:334`: `49` (`>48` disables SVM on 39-bit SMMU) | `Parity-OK` (Intentional) |
| `+0x3C4` | `hwFeatureBits` | Populated (bit 2 for FL `12_2`) | `qcdx12*` (`0x180010ea0`, `tbz w8, #2`) gates FL `12_2` (`0xb`) vs `12_1` (`0xa`) | `qcdx_adapter_info.c:341`: `0u` (intentional; `D3D12Core` requires >=40-bit VA for `12_2`) | `Parity-OK` (Intentional) |
| `+0x3CC` | `preemptionCaps` | Preemption cap bitmask | **0 reads** in `qcdx12arm64xum.dll` `ARM64` `.text` | `qcdx_adapter_info.c:343`: `1u` | `Mismatched` (Low) |
| `+0x42C..440` | `secureMem*` | Populated from carveout | Checked by `libgsluser` (`+0x438` bit 1) | `qcdx_adapter_info.c:345`: `secureMemFlags = 1` (`SUPPORTED`), rest `0` | `Mismatched` (No secure carveout) |
| `+0x464, +0x468` | `wddmCaps0`, `wddmCaps1` | Both bit 0 set | `qcdx12*` (`0x18002ffe4`): both set -> `0x408`-byte `CreateContextVirtual` privdata, else `0x448` | `qcdx_adapter_info.c:346-347`: `wddmCaps0=1`, `wddmCaps1=2` (`0x448`) | `Mismatched` (Low) |
| `+0x5AC` | `featureFlags` | `0x5F\|0x420\|0x6000/26000\|7..9,11,12,15,18` + `19,20` | Bit 5 MonitoredFence; Bit 11 `RESERVE_ZERO`; Bit 12 `CacheCoherentUMA`; Bit 17 `GetCaps 0x424`; Bit 18 `DX11 0x80` | `qcdx_adapter_info.c:349-357`: `BASE_MASK(0x645F)\|7\|8\|9\|11\|12\|15\|17\|18` (omits bits 19, 20) | `Mismatched` (Minor) |
| `+0x5B0` | `wddmVersion` | `320` (WDDM 3.2) | Runtime/UMD version check | `qcdx_adapter_info.c:358`: `290u` (WDDM 2.9) | `Mismatched` |
| `+0x618` | `extraFlags` | Cleared (`&= ~1`) | — | `qcdx_adapter_info.c:359`: `0u` | `Parity-OK` |
| `+0x62C` | `registryPathAnsi` | Driver service path | Read by `0x0e217d39` in `qcdx11*`/`qcdx12*` | `qcdx_adapter_info.c:361-366` | `Parity-OK` |

#### C. Complete Chip ID (`0x70D500` / `0x44050001` / `0xD5000014`) Support Matrix Across All Binaries

| Binary | Arch / View | `0x70D500` / `0x44050001` / `0xD5000014` Supported? | Exact Evidence (RVA/VA & Observed Behavior) |
|---|---|---|---|
| `libgsluser.dll` | `ARM64` & `ARM64EC` | **NO** (`rev_id` missing) | `conv_revid_to_chipid` (`0x1803da400` / `0x1801cce50`) only accepts `0xD600010A..0xD7000414`; `gsl_proxy.c` required. |
| `adreno_utils.dll` | `ARM64X` | **YES** (`0x44050001`) | `init_gpu_info` (`0x18000d778` -> `0x18000dd18`) maps `0x44050001` -> `chip_family = 7`. |
| `qcdx12arm64xum.dll` | `ARM64` & `ARM64EC` | **YES** (`0x70D500`) | `0x180010eb8`, `0x180010f7c`, `0x1800c7eac` (`ARM64`); `0x180241ca0`, `0x1802e88c4` (`ARM64EC`); maps `0x70D500 -> 0x44050001` (`0x1800fd798`). |
| `qcdx12chpeum.dll` | `ARM64EC` (32b) | **NO** (`E_NOTIMPL` crash) | `0x100fd43c..0x100fd494` omits `0x70D500` -> returns `0x80004001` -> NULL deref at `0x10010200`. Masked by `qcdx_adapter_info.c:259-268`. |
| `qcdx12x86um.dll` | `x86` (32b) | **NO** (`E_NOTIMPL` crash) | `0x100c12be..0x100c12ea` omits `0x70D500` -> NULL deref at `0x100127b3`. Masked by `qcdx_adapter_info.c:259-268`. |
| `qcdx11arm64xum.dll` | `ARM64` & `ARM64EC` | **YES** (`0x70D500`) | `0x1800f348c` (`ARM64`) + `ARM64EC` view natively support `0x70D500`. |
| `qcdx11chpeum.dll` | `ARM64EC` (32b) | **YES** (`0x70D500` & `0x70D600`) | `0x10110d6c` (`ARM64EC`) supports both; safe under KMD's 32-bit `0x70D600` + `WOW6432Node` `0x8fc519b3=0`. |
| `qcdx11x86um.dll` | `x86` (32b) | **YES** (`0x70D500` & `0x70D600`) | `0x100cbbd1` (`x86`) supports both. |
| `qcgpu{arm64x,chpe,x86}compilercore.dll` | `ARM64`, `EC`, `x86` | **YES** (`0x44050001`) | `0x1807cf22c` (`ARM64`), `0x181994edc` (`EC`), `0x108cf838` (`CHPE`), `0x106acd86` (`x86`) all handle `0x44050001`. |
| `qcdxdmlarm64x.dll` | `ARM64` (64b) | **YES — REQUIRED** (`0x70D500` only!) | `0x180013980..0x1800139ec` ONLY supports `0x70D500` & `0x70D700`; **rejects `0x70D600`** (`error 2` at `0x180014760`). |
| `qcdxdml{chpe,x86}.dll` | `ARM64EC`, `x86` | **YES** (`0x70D500/600/700`) | `0x100156e0`/`0x1000d5b6` (`D500`), `0x100153a8`/`0x1000d3af` (`D600`), `0x10015408`/`0x1000d3db` (`D700`). |
| `qcdxsd{arm64x,chpe,x86}.dll` | `ARM64`, `EC`, `x86` | **NO** (all 3 omit `0x70D500`) | `0x180005884`, `0x100040fc`, `0x10002edc` only accept `0x60C512`, `0x70D600`, `0x70D700`. |
| `qcvkarm64xum.dll` | `ARM64X` | **YES** (`0x44050001` / `0x70D500`) | `sub_1800F4408` (`0x1800f4fe8`) & `sub_180538A60` (`0x18053af34`) natively match `0x44050001`. |
| `qcvkarm64xcompiler.dll` | `ARM64X` | **YES** (`0x44050001`) | `sub_18003D8F8` (`0x18004DFD8`) explicitly matches `0x44050001`. |
| `CB.dll`, `kcl.dll`, `qcclarm64xcompiler.dll` | `ARM64X` | **YES** (`0x44050001` / `0x70D500`) | `CB.dll` (`0x1800167C8`, `0x180021714`), `kcl.dll` (`0x180001398`), `qcclarm64xcompiler.dll` (`0x180027D4C`). |

---

### 4.3 `DxgkDdiEscape` (`0x0*` Miniport, `0x1*` GfxLib, `0x2*` DispLib) & `qcdxsd*` Stats Escapes (`F-08`, `F-12`)

- **Binary Evidence:**
  - `qcdxkm8750.sys` (`0x140641680`) dispatches by top nibble: Miniport `0x0*` (`0x140640830`: `0x3, 8, 9, A, B, C, D, E`), GfxLib `0x1*` (`0x140568108` + jump table `0x14056a128`, **all 17 codes** `0x10000000..0x10000010`), and DispLib `0x2*` (`0x1400d7170`, `0x20000002, 0x20000100, 0x20000101`).
  - **Actual UMD Escape Callers Verified:**
    - `libgsluser.dll`: `0x10000002` (`perfcounter_select`, `0x1803dd8b0`), `0x10000003` (`perfcounter_deselect`, `0x1803ddd40`), `0x1000000B` (`readCalibratedtimestamp`, `0x1803e1930`).
    - `qcdx12arm64xum.dll`: `0x00000008` (`0x1800318b0`), `0x10000000` (`0x1800319cc`), `0x1000000C` (`0x180070ff4`), `0x20000004` (`0x180070bfc`), `0x10002001..0x10002003` (`0x180130550..0x180131364`), `0x10000002` (`.rdata` ref `0x1800f866c`).
    - `qcdxsd*` (`qcdxsdx86.dll` `0x10000039..0x100f2f59` + `qcdxsdarm64x.dll`): calls `0x10000000`, `0x10000001`, `0x10000002`, `0x10000007`, `0x10000008`, `0x1000000A`, `0x1000000B`, `0x1000000C`, `0x1000000D`, `0x1000000E`, `0x10000010`.
- **KMD Evidence (`qcdx_escape.c:1-408`):**

| Escape Code | `qcdxkm8750.sys` | `qcdx_escape.c` (`file:line`) | Impact / Classification |
|---|---|---|---|
| `0x00000003, 9, A, B, C` | Implemented (`0x140640830`) | Not implemented (`:3-22` omits) | `Missing` (`Medium`) |
| `0x00000008` (`GET_SUPPORTED_ESC`) | Full query (`0x140640830`) | Implemented (`:120-138`) for KMD subset | `Parity-OK` (subset) |
| `0x0000000D` (`GET_ENGINE_VA_RESERVATION`) | Implemented (`0x140640830`) | Stubbed: `gpuVa=0`, `hdr->status=1` (`:169-172`) | `Stubbed` (`Medium`) |
| `0x0000000E` (`GET_SECUREMEM_IN_USE`) | Implemented (`0x140640830`) | Stubbed: `secureMemInUse=0`, `status=0` (`:182-185`) | `Stubbed` (`Low`) |
| `0x0000DD87..0x0000DD89` | Absent | Custom trace/DPU/thermal escapes (`:57-118`) | Custom `Info` |
| `0x10000000, 1, B, C, D, 10` | Implemented (`0x140568108`) | Implemented (`:201-284, 334-368`) | `Parity-OK` |
| `0x10000002..0x1000000A` | Implemented (`0x140568108`) | **Rejected** (`hdr->status=1` at `:3-22, 370-373`) | `Missing` (`High` — breaks `libgsluser` perfcounter & `qcdxsd*`) |
| `0x1000000E, 0x1000000F` | Implemented (`0x140568108`) | `RtlZeroMemory(timeInState)` / `states` (`:313, 329`) | `Stubbed` (`Medium` — zeroed residency) |
| `0x10002001..0x10002003` | Engine 0 sub-escapes | Rejected (`QCT_ESCAPE_ENGINE_INDEX == 0` -> hits `default:` at `:370-373`) | `Missing` (`Low`) |
| `0x20000002, 0x20000100, 0x20000101` (+`0x20000004`) | DispLib (`0x1400d7170`) | All `DISPLIB` return `hdr->status = 1` (`:397-401`) | `Stubbed` (`Medium`) |

---

### 4.4 Memory, `CreateAllocation`/`OpenAllocation`, SMMU/VA, UBWC, LLCC, & `adreno_utils`

1. **`CreateAllocation`, `GetStandardAllocationDriverData`, & `OpenAllocation` (`F-10`):**
   - `qcdxkm8750.sys` `CreateAllocation` (`0x140653660`) validates `QCTALLOCATIONINFO` (`0x130 + 0x4C*(N-1)`), CRC32 (`0x1400a6230`), allocates a `0x190`-byte private object, and routes across 3 segment masks (`+0xFC4/+0xFC8/+0xFCC`); `OpenAllocation` (`0x1406550d0`) allocates a `0x20`-byte per-device handle.
   - Open-source `qcdx_memory.c:495-718` and `qcdx_adapter_info.c:401-493` preserve the exact `304 + 76*(N-1)` wire ABI and CRC32 check (`qcdx_memory.c:472-537`), `FlagsWddm2` semantics (`:626-658`), 2-segment routing (Segment 1 `PopulatedFromSystemMemory` <4 GiB contiguous for DPU scanout, Segment 2 `CacheCoherent` Aperture, `qcdx_adapter_info.c:185-218`), and `qcdx_miniport.c:1551-1597` implements `OpenAllocation` by returning `QCDX_ALLOCATION*` directly and writing `+0x20=0xFC000000`, `+0x30=AlignedSize`, `+0xB8=TotalAlignedSize`, `+0xC8=UniqueHandle`.
2. **`BuildPagingBuffer`, `MapGpuVirtualAddress`, & `UpdateGpuVirtualAddress` (`F-10`):**
   - `qcdxkm8750.sys` natively implements `DxgkDdiUpdateGpuVirtualAddress` (`0x140645f10 -> 0x140645fe8`) alongside `MapGpuVirtualAddress` (`0x140643f70`) and `BuildPagingBuffer` (`0x14064e980`).
   - Open-source `qcdx_memory.c:805-1115` implements `UpdatePageTableLocked` + `QcdxBuildPagingBuffer` (including `dc cvac` page-table cache clean `:11-36`, `ZeroPage` `PRR` PTEs `0x60000000000E47ULL` `:50-62,343`, `Contig64K` bit 52 `:846-862`, and `QcdxWaitGpuIdleForUnmap` before PTE replacement `:943-944`), but **omits `DxgkDdiUpdateGpuVirtualAddress`**, forcing `libgsluser.dll` (`0x1803dc150`, `0x1803e16f8`) onto VidMm paging fallback.
3. **SMMU VA (`39-bit` vs `49-bit`), `gpuVaMode`, & OpenCL SVM (`F-16`, `F-24`):**
   - `qcdxkm8750.sys` (`0x1405885d8`) delegates SMMU mapping to an ACPI/HAL vtable backed by `qcdxkmbase8750.bin` `ENGS` (**49-bit VA `0x31`**).
   - Open-source `mmu.c:102-147` programs bare-metal SMMUv2 3-level 4K page tables (`T0SZ=25` -> **39-bit GPU VA**, `CB0_TCR=0x00803419u`, `MAIR0=0x00F4FF44u`). Because Windows ARM64 CPU VA is 47-bit, `qcdx_adapter_info.c:325-334` sets `gpuVaMode = 49` (`QCT_GPUVA_MODE_NON_SVM_39BIT`) so `qcdx12*` skips 1:1 SVM `VirtualAlloc2` loops and `libgsluser.dll` skips `VirtualAlloc(0x140000000, 512M)`, while `qcdx_miniport.c:1337-1373` reserves `[64KiB..4GiB)` total (`[64KiB..2MiB)`, `[2MiB..1GiB)`, and `[1GiB..4GiB)` at `:1366-1372`, protecting GMEM `[0x04000000, 0x04C00000)`). Note `libgsluser.dll` also treats `STATUS_PENDING` (`0x103`) as success on `ReserveGpuVA`/`MapGpuVA` (`0x1803e0e98` `tbnz w0, #0x1f`, `0x1803db03c..48` `ccmp w0, #0x103, #4, lt; b.eq`), skipping `wait_paging_fence` unless wrapped by `gsl_proxy.c` (`F-03`). Note `CB.dll` (`0x180018F1C`, `0x1800C1D40`) probes a 100-byte GSL buffer to gate `CL_DEVICE_SVM_FINE_GRAIN_BUFFER | ATOMICS`; 39-bit SMMUv2 supports coarse-grain `clSVMAlloc` within GSL VA, not 47-bit 1:1 System SVM.
4. **LLCC System Cache & `UcheTrapBase` (`F-16`):**
   - `gpu.c:269-318,370-376` activates SM8750 `LLCC_GPU` (`sid=9`, 5632 KiB, `GBIF_SCACHE_CNTL1/0` `0x09249249`/`0x02492500`, `Attr2=0xF4` `0xE4B` leaf PTEs in `qcdx_memory.c:73-74`) and `LLCC_GPUHTW` (`sid=11`, 512 KiB), and sets `UcheTrapBase = 0x1FFFFFFFFF000ULL`, matching `qcdxkmbase8750.bin` `ENGS`/`REGR` (`Parity-OK`).
5. **`adreno_utils.dll` & UBWC (`F-26`):**
   - `adreno_utils.dll` (`32.0.141.0`, `ARM64X`, `IB=0x180000000`) `init_gpu_info` (`0x18000d778 -> 0x18000dd18`) natively recognizes `0x44050001` -> `chip_family = 7`, enabling `isUBWCSupportedByGpu` (`0x180017420`), `64 px` pixel alignment (`0x180011648`), `64 B` pitch alignment (`0x18000f580`), `4096 B` slice alignment (`0x180011c80`), and `5536 B` metadata blob (`0x180018650`).

---

### 4.5 Command Submission (`0xCCAABBEE` vs `Render`), Preemption, Async Compute, & Context Isolation

1. **Command Submission (`F-22`):**
   - `qcdx12*` (`0x180066680..0x18013d1c8`), `qcdx11*` (`0x18017c420`), `CB.dll`, and `qcvkarm64xum.dll` (`sub_1800B9828` -> `0xCCCB0002` / `0xFADCCA00`) emit virtual IB submissions (`0xCCAABBEE` -> `0xFADCAB02` -> `0xCCCC0001`/`0xCCCC0002`/`0xEEEE0002`/`0xFADCAB00`, AQE gated by `abiMinor >= 0x39` at `0x180066498`). `qcdx11*` also retains the legacy `Render` magic (`0x13579024`/`0x86420135` at `0x180177f50` `ARM64`, `0x101a64a8` `CHPE`, `0x10119744` `x86`).
   - Open-source `qcdx_scheduler.c:21-133, 732-887` (`ParsePrivDataSubmit` + `QcdxSubmitCommandVirtual`) cleanly executes `0xCCAABBEE` IB chains and never returns failing `NTSTATUS` to VidSch; `QcdxRender` (`:626-638`) is a safe `QcdxDmaNop` stub under WDDM 2.9.
2. **Preemption & Context Isolation (`F-17`):**
   - `qcdxkmbase8750.bin` `REGR` sets `Preemption = 26` (`0x1A`), `DisableLpac = 0`, `DisableAqe = 0`, while `gpu.c:106-182` implements Gen8 `PREA` (`CP_SET_MARKER 0x101`, `kBothZeroRegs`, `kBothRestorePairs`, `kBrZeroRegs`, `kBrRestorePairs`, `CP_SET_CTXSWITCH_IB` `0x56` with `2 MiB` `CtxSave` at `0x40100000`, plus `gen80000_aqe.fw` at `0x40030000` and `CP_SMMU_STREAM_ID_LPAC=0x101` in `tables.h:4`). However, `qcdx_scheduler.c:245-259` (`TakePreemption`) drains pending/inflight work in software at DMA-buffer boundaries rather than hardware mid-draw preemption (`Level 26`).
3. **Async Compute (`F-23`):**
   - `qcdx_adapter_info.c:77,178` exposes `QCDX_NODE_COUNT = 2` (Node 0 `3D`, Node 1 `Paging`, `qcdx_miniport.c:1670-1673`), without a separate Compute-only WDDM node. In Vulkan, `qcvkarm64xum.dll` (`sub_180064610` `0x180064a58`, `sub_1800F8868` `0x1800f88f4`) leaves `+36644 = 0x5` (Graphics|Compute|Transfer|Sparse + Sparse-only) and disables dedicated Async Compute (`bit 1`) by default.

---

### 4.6 Hardware Rendering & Compute Features (GMEM, LRZ, DXR, VRS, Mesh, Sampler Feedback, DML, Vulkan, OpenCL)

- **GMEM / Binning / LRZ (`F-26`):** `qcdx_adapter_info.c:275,321-323` exposes 12 MiB GMEM (`0x00C00000`) at `0x04000000` + `UcheTrapBase = 0x1FFFFFFFFF000ULL`, and `qcdx_miniport.c:214-224` tunes `VKUMD` `0xbf4e2477="1"` (`QglSettings+0x9064`, DirectRender punt threshold) and `0x8fc519b3` (UBWC 5.0 vs 6.0, `A8xSettings+0xA5B8` bit 3 in `qcvk` `0x1805854f8`) so GMEM binning & LRZ work cleanly on Adreno 830.
- **D3D12 Feature Caps (`F-21`):**
  - `qcdx12arm64xum.dll` (`GetSupportedVersions` `0x180012dd0`: up to `0x000c005000740000`; `GetCaps` `0x1800132e0` jump table `0x3ea..0x446`): exposes `TileBasedRenderer=1`, `UMA=1`, `CacheCoherentUMA=1` (`featureFlags` bit 12), `IsolatedMMU=1`, `ResourceBindingTier=3`, `ConservativeRasterizationTier=3`, `TiledResourcesTier=3`, `ShaderModels 5.1..6.8`, and `MaxSupportedFeatureLevel = 12_1` (`0xa`, gated by `hwFeatureBits=0` for 39-bit SMMU).
  - **Explicitly disabled in `32.0.141.0` `qcdx12arm64xum.dll`:** `0x180010e34..0x180010e50` zeroes VRS, Mesh Shaders, Sampler Feedback, and Raytracing (`[+0xa2c..+0xa48]=0`); `0x180013f10` rejects Work Graphs (`0x433`, `0x434`); `0x180013a9c` zeroes Enhanced Barriers (`0x42d`/`0x42e`); and `DEVICE_FUNCS_B5610` stubs 17 slots (`0x180241740`, `0x18024bad0`, `0x180254cb0`, `0x180255980`). Yet `qcgpu*compilercore.dll` (`DX.50.35.00`) already contains DXR, Mesh Shader, VRS, Wave64/128, and `EnableAQEUCHEAccess` passes across all 3 archs (`F-26`).
- **DirectML (`qcdxdml{arm64x,chpe,x86}.dll`, `F-05`):** Exports `QcDxDmlExecUmdOp` (`A8xMetaDataManager` + 16-byte capability GUID). `qcdxdmlarm64x.dll` (`0x180013980..0x1800139ec`) strictly requires `0x70D500` or `0x70D700` (rejects `0x70D600` -> `error 2`), whereas `chpe`/`x86` accept `{0x70D500, 0x70D600, 0x70D700}`.
- **Vulkan Stack (`qcvkarm64xum.dll`, `qcvkarm64xcompiler.dll`, `qcvk_icd_arm64x.json`, `vulkan-1.dll`, `vulkaninfo.exe`, `VulkanRT-License.txt`, `F-01`, `F-14`, `F-25`):**
  - **Version drift:** `qcvk_icd_arm64x.json` declares `"1.3.260"`, `vulkan-1.dll` (`FileDescription="1.3.288.Dev Build"`) hardcodes `1.3.283` (`0x40311B` at `0x18003BBE8`, matching `vulkaninfo.exe`), and `qcvkarm64xum.dll` returns `1.4.0` (`0x00404000` at `0x1800327ec` in `vkEnumerateInstanceVersion`) while dynamically computing `PhysicalDeviceProperties.apiVersion = 1.4.295` (`0x400000 | 0x4000 | 0x127`) via `sub_1800ED438` (`0x1800f0a60..78`: `minor=4`, `patch=0x127`) + `sub_1800F3720` (`0x1800f3794..a0`).
  - **Extensions:** `qcvkarm64xum.dll` (`off_180E5FAA0`, 221 entries) **enables** `VK_KHR_ray_tracing_pipeline`, `VK_KHR_ray_query`, `VK_KHR_acceleration_structure`, `VK_KHR_ray_tracing_maintenance1`, `VK_KHR_ray_tracing_position_fetch`, `VK_KHR_fragment_shading_rate`, `VK_EXT_mesh_shader`, `VK_KHR_timeline_semaphore`, `VK_KHR_external_semaphore_win32`, `VK_KHR_win32_surface`, `VK_KHR_swapchain`, **disables** `VK_EXT_memory_budget` (`0x1800f408c`), `VK_KHR_external_memory` (`0x1800f40bc`), `VK_KHR_external_fence` (`0x1800f40a4`), `VK_QCOM_data_graph_model`/`recurring_workload_submit` in Windows `case 7`, and **omits** `VK_KHR_external_memory_win32`, `VK_EXT_extended_dynamic_state3` (`vkCmdSetPolygonModeEXT`), and `VK_KHR_display` from its 492-entry dispatch table (`off_181C2D1B0`).
  - **Discovery blocker:** `qcdxkm8750.inf` omits `VulkanDriverName` (`sub_180123718` in `vulkan-1.dll`).
- **OpenCL / OpenCLML Stack (`OpenCL.dll`, `OpenCL_adreno.dll`, `CB.dll`, `kcl.dll`, `kernelmanager.dll`, `qcclarm64xcompiler.dll`, `F-13`, `F-24`, `F-26`):**
  - `OpenCL.dll` (`32.0.141.0`) patches `cb\src\loader\icd.c:408` (`0x18000F350`) to fall back to `"OpenCL_adreno.dll"` before DXGK (`KMTQAITYPE_QUERYREGISTRY` `"OpenCLDriverName"`), DevNode HKR, AppPackage (`OpenCLOn12.dll`), and `Khronos\OpenCL\Vendors`. Standard inbox `System32\OpenCL.dll` fails without `OpenCLDriverName` in `qcdxkm8750.inf`.
  - `OpenCL_adreno.dll` (`0x180029250`) calls `SetDefaultDllDirectories(4864)` + `SetDllDirectoryA`, loads `libgsluser.dll` (`os_strncmp`, `get_panel_settings`, `os_strlcpy`, `os_alog`) and `CB.dll`.
  - `CB.dll` imports 80 functions from `libgsluser.dll` + 4 from `adreno_utils.dll`, dynamically loads `qcclarm64xcompiler.dll`, `kernelmanager.dll` (which loads `kcl.dll` 78 `Kcl*` OpenCLML kernels), and optional `qcegparm64x.dll`, builds `304`-byte `QCTALLOCATIONINFO` (`0x1800F3DA0`), and uses `libgsluser.dll` `get_panel_settings()` instead of any `CLUMD` registry tree (`Parity-OK`).

---

### 4.7 Display, Flip/Present, MPO, Brightness, VRR/LTPO, & DPU

- **Binary Evidence (`qcdxkm8750.sys` & `qcdxkmbase8750.bin`):**
  - `qcdxkm8750.sys` implements `CheckMultiPlaneOverlaySupport3` (`0x1406457e0`), `GetMultiPlaneOverlayCaps` (`0x140645810`, up to **4 planes**, `cmp w8, #4`), `GetPostCompositionCaps` (`0x1406459d0`, `1.0f`), `SetBrightness` (`0x140628ec0`, `0..100` at `+0x4a0`), `PresentToHwQueue` (`0x140652510`), and DispLib escapes (`0x20000002`, `0x20000100`, `0x20000101` at `0x1400d7170`), backed by `qcdxkmbase8750.bin` `REGR\DISPLAY` (`DisableMiracast=1`, `DisableExternal=0`, `EnableSystemCache=1`).
- **KMD Evidence (`qcdx_display.c`, `qcdx_dpu.c`, `qcdx_miniport.c`, `dada-display/`):**
  - Open-source KMD **exceeds** generic render-focused features on Xiaomi 15's MIPI DSI panel: `qcdx_display.c:1-2075` + `qcdx_dpu.c:1-2134` + `dada-display/{command.c,te.c}` implement UEFI GOP takeover (`0xFC800000`, `1200x2670`), SM8750 DPU 12.0 dual-SSPP zero-copy direct scanout (linear + UBWC 5.0/Macrotile), RegDMA `0x0AF80000` LUTDMA 17x17x17 3D gamut / PCC / GC / dither, 24/30/40/60/90/120 Hz + LTPO 10 Hz idle floor, and panel power/TE.
  - **Verified Deltas (`F-18`):**
    1. **MPO3:** `qcdx_display.c:1655-1778, 2061-2067` implements `OverlayAddress{,2,3}`, `OverlayCaps`, and `OverlaySupport{,2,3}`, but caps `MaxPlanes = MaxRGBPlanes = 1` (`MaxYUVPlanes = 0`, `1.0f` scale, no sub-rect/PostComposition), whereas `qcdxkm8750.sys` exposes 4 planes and `qcdx_dpu.c:59-70` already describes 10 SSPPs.
    2. **Brightness:** `qcdx_miniport.c:1085-1087` + `qcdx_display.c:621-668, 801-816` implement `DXGK_BRIGHTNESS_INTERFACE` v1 (`QueryInterface`, `0..100` DCS DBV `0x51/52`), omitting `DxgkDdiSetBrightness` (`+0x4a0`) / `Brightness3` millinit smooth transitions.
    3. **DispLib Escapes:** `qcdx_escape.c:397-401` stubs all `0x2*` escapes (`hdr->status = 1`).

---

### 4.8 Power, Clocks/DCVS, GMU, Thermal, `tables.h`, `perf-table.h`, & `qcdxkmbase8750.bin`

- **Binary / Config Evidence:**
  - `qcdxkm8750.sys` hooks WDDM PoFx Runtime Power (`SetPowerComponentFState` `0x140090950`, `PowerRuntimeControlRequest` `0x140090a70`; `qcdxkm8480.sys` adds 3 more power DDIs at `+0x430/+0x440/+0x448`), delegating rails/clocks/ICBs to `qcdxkmbase8750.bin` `G1MD`/`G2MD`/`G3MD`/`GPMD` (`\_SB.GPU0`).
  - `qcdxkmbase8750.bin` `PMCL` defines **11 GPU OPPs** (`0, 222, 342, 443, 607, 734, 832, 900, 967, 1050, 1100 MHz`) and **12 BW levels** (`0..19.0464 GB/s`), while `REGR\GRAPHICS\DCVS` sets `TargetBusyPct=85, SampleRate=60, GpuResetValue=410 MHz, BusResetValue=2726` and `TMDT` maps `THERMAL_DOMAINS/GPU`.
- **KMD Evidence (`perf-table.h`, `power.c`, `gmu.c`, `gpu.c`, `hardware.c`, `tables.h`, `qcdx_miniport.c`):**
  - Open-source KMD directly controls RPMh RSC (`0x16520000`), GCC (`0x71150`/`0x71010`), GX GDSC (`0x9080`), GPU PLL, branch clocks, SMC `0xC2002801` (`power.c:113-174`, skipping LPASS `lcx.lvl`/`lmx.lvl` on 8750 `:127-133`), GMU HFI (`gen80000_gmu.bin`, CN0/SH0/MC0/ACV BW voting, ACD `SET_VALUE(0x70,0x2C)`, CLX feat `21` + table msg `8`, `gmu.c:103-235`), and TSENS2/TSENS0/TSENS1 closed-loop thermal governance (`GpuStepWiseCooling` + `GpuDelayDown8750` `gmu.c:277-347`, defaults `110 C` target / `118 C` emerg / `832 MHz` floor in `qcdx_miniport.c:661-699`).
  - `perf-table.h:3-12` defines **17 speed-binned OPPs (`160..1200 MHz`)** via `GpuSpeedMask` (`0/252->1200 MHz`, `242->1150 MHz`, `232->1100 MHz`, `221->1050 MHz`, `190->900 MHz`), extending both above (`1200 MHz`) and below (`160 MHz`) `PMCL`'s `222..1100 MHz` table (`F-17`).
  - **Missing PoFx (`F-06`, `F-17`):** KMD handles adapter D0/D3 (`SetPowerState`, `qcdx_miniport.c:1036-1069`) but omits WDDM PoFx `F-state` runtime power components (`SetPowerComponentFState`).

---

### 4.9 INF, Catalogs (`.cat`), Registry Overrides, WoW64, & `qcegp*` App Profiles

1. **INF & Catalog Comparison (`qcdx8750.inf` / `qcdx8750.cat` vs `dada-accelerators/qcdxkm8750.inf`, `F-19`):**
   - `qcdx8750.inf` (`DriverVer=10/16/2026,32.0.141.366`) matches `ACPI\VEN_QCOM&DEV_F18F`, `FeatureScore=D1`, marks **18 UMD/compiler/SD/EGP/DML DLLs** `PETrust=true` (`lines 55-76`), deploys x86 to `SysWow64` and CHPE to `SyChpe32` (`lines 149-163`), sets `EnableFallbackToDisableSecureMode=1`, and registers `VulkanDriverName`, `OpenCLDriverName`, `GpuStatisticsDriverName`, `GpuStatisticsDriverNameWow`, and `HwQueuedRenderPacketGroupLimitPerNode=4` (`lines 103-114`). `qcdx8750.cat` is self-signed by `ClassFun Windows Driver Sign Certificate`.
   - `qcdxkm8750.inf:1-104` uses `ACPI\VEN_QCOM&DEV_0F36` / `ACPI\QCOM0F36` / `ACPI\DADG0830`, `FeatureScore=F8`, omits `PETrust` and UMD file copies, omits `VulkanDriverName` (`F-01`), `OpenCLDriverName` (`F-13`), 64-bit `GpuStatisticsDriverName` (`F-12`), and `HwQueuedRenderPacketGroupLimitPerNode`, while adding `RenderParameters` (`ChipRevIdOverride`, `ChipIdOverride`, `EnableUnifiedDisplay`, `EnableDpuDirectScanout`, `EnableDpuUbwc`, `EnableLtpoIdle`, `LtpoIdleHz`, `LtpoIdleDelayMs`).
2. **Registry Hash Tables, `REG_SZ` vs `REG_DWORD`, & WoW64 (`F-11`, `F-20`, `F-25`):**
   - **DX12 (`qcdx12*um.dll`):** Seed `0x425534b3` (`0x180016290` in `sub_180016260`) -> `A8xSettings` `.data` hash entries (`0x8fc519b3` at `0x180d1a8f4`/`0x180d7dbd4`, `0x0e217d39` at `0x180d32100`/`0x180d95300`, `0x77adefaa` at `0x180d4515c`/`0x180da835c`, `0xbf4e2477` at `0x180d65964`/`0x180dc8b64`). Opens `HKLM\Software\QCOM\Drivers\Dx12UMD` with **`KEY_READ | KEY_WOW64_64KEY` (`0x101`)** across all 3 archs (`0x180011390`, `0x1000fce8`, `0x10012592`). **`0xdb692cfd` (`qcdxkm8750.inf:49-50`) is absent** across all three `32.0.141.0` `qcdx12*` DLLs.
   - **DX11 (`qcdx11*um.dll`):** Opens `HKLM\Software\QCOM\Drivers\Dx11UMD` with **`0x101`** across all 3 archs (`0x180013260`, `0x1000f260`, `0x10011c28`); reads `0xf0181c04`, `0xdc994e62`, `0x8fc519b3`, `0x77adefaa`, `0x0e217d39`.
   - **Vulkan (`qcvkarm64xum.dll`):** Opens `HKLM\Software\QCOM\Drivers\VKUMD` with `samDesired=257` (`0x101`, `0x180063ba8`), strictly requiring **`REG_SZ` (`Type==1`)** (`0x180063ce0`) for `0xbf4e2477` (`QglSettings+0x9064`), `0xe6ffd49a` (`QglSettings+0x24` bit 11), `0x25518fd7` (`QglSettings+0x0C` bit 13), and `0x8fc519b3` (`A8xSettings+0xA5B8` bit 3, `0x1805854f8`). Matches `qcdx_miniport.c:129-271` (`QcdxEnsureUmdRegistryDefaults` writes `VKUMD` as `REG_SZ`, `Dx11/12UMD` as `REG_DWORD`; minor comment typo at `:215` cites `A8xSettings+0x196c` instead of `QglSettings+0x9064`).
   - **KMD WoW64 Redirect (`qcdx_miniport.c:319-439`):** `QcdxWow64UmdRegCallback` intercepts 32-bit `UserMode` `RegNtPreOpenKeyEx` opens to `Dx11UMD`/`Dx12UMD`/`VKUMD` (defeating `KEY_WOW64_64KEY` `0x101`) and redirects them to `WOW6432Node` where `0x8fc519b3 = 0` for 32-bit `0x70D600` callers.
3. **EGP App Profiles (`qcegp{arm64x,chpe,x86}.dll`, `F-26`):** Exports `ApplyApplicationProfile`, `AppProfDestroyStruct`, `ShutdownProtobufLib`; loaded dynamically when `0x77adefaa` is set; reads `HKCU\Software\QCOM\AdrenoControlPanel` via `RegGetValueA` (`0x180012ab8`, without `KEY_WOW64_64KEY`) and decodes `GraphicsProfilePrivate/Public.proto`. Requires no KMD changes.

---

### 4.10 `libgsluser` Forwarding Proxy (`gsl_proxy.c`) & Vulkan Compat Layer (`qcdx_vk_layer.c`)

1. **`tools/qcdx_m3/gsl_proxy.c` (`1-675`, `F-02`, `F-03`, `F-09`):**
   - `k_gsl_layouts[1]` (`:107`: `{0x00597000u, 0x00404068u, 0x00587068u, 0x00586C10u}`) matches `qcdx8750/libgsluser.dll` (`32.0.141.0`) exact IAT/AuxIAT/AuxCopy RVAs.
   - Hooks `GetProcAddress` (`:495-525`) to fix: (a) `D3DKMTQueryAdapterInfo` (`+0x014 = 0xD600020A` so `conv_revid_to_chipid` hits `0x44060020` -> UBWC mode `8`, `+0x19C = 0` avoiding `ldrh` truncation, and optional `gpuVaMode = 0` when `QCDX_GSL_RESERVE_ZERO=1`, `:460-493`), (b) `D3DKMTReserveGpuVirtualAddress` / `MapGpuVirtualAddress` `STATUS_PENDING` (`0x103`) -> `wait_paging_fence` -> `0` (`:357-406`), (c) `D3DKMTOpenResourceFromNtHandle` shared private metadata (`:408-458`), and (d) `gsl_device_getinfo(_ext)` restoring `0x44050001`, `12 MiB` GMEM, `highest_bank_bit = 16`, and `pfp_ucode_ver = 0x01500081 >= 0x01500052` (`:641-666`).
   - **Remaining gaps:** Does not hook `D3DKMTCreateHwQueue` (so KMD `:272` must keep `engineFlags=0`), and cannot repair the 5 `-6` GSL stubs (`0x1801d2d80..3be0`) or `gsl_device_get_gpu_clock` (`0x180005310`).
2. **`tools/qcdx_m3/qcdx_vk_layer.c` (`1-481`, `F-14`):**
   - Intercepts `vkGetDeviceProcAddr` (`:429-442`) to return `noop_vkCmdVoid` (`:100`) for 21 unsupported `VK_EXT_extended_dynamic_state3` / vendor `vkCmd*` entry points (`k_void_cmds[]`, `:104-126`) missing from `qcvkarm64xum.dll`.
   - Intercepts `vkEnumeratePhysicalDevices` (`:272-350`) to deduplicate native Adreno (`0x5143` / `0x36334630`) and suppress Microsoft `vulkan_dzn` (`0x4D4F4351` / `0x36334630`) so multi-GPU apps do not hit `qcdx12arm64xum.dll+0x3422c0` (`ExecuteCommandLists(0, NULL)`).

---

### 4.11 Ancillary `qcdx8480` Artifacts (`qcdxkm8480.sys`, `qcdx8480.inf`, `qcdx8480.cat`, `qcav1e8480.mbn`, `qcvss8480.mbn`)

- **`qcdxkm8480.sys` (`32.0.172.2`), `qcdx8480.inf`, `qcdx8480.cat`:** Microsoft WHQL-signed (`Microsoft Windows Hardware Compatibility Publisher`) reference builds for `ACPI\VEN_QCOM&DEV_0F36` / `0FF5` (`32.0.172.2` adds WDDM 3.2 `DXGKQAITYPE` `0x25` `NATIVEFENCECAPS`, 3 extra PoFx slots, `UserModeDriverCompiler`, `UserModeDriverNameWsl`, and `AddComponent=QDCMLibrary`).
- **`qcav1e8480.mbn` (`4,607,848 B`, `ELF32` `e_machine=0x6A` Blackfin, 4 PHDRs) & `qcvss8480.mbn` (`2,511,560 B`, `ELF32` `e_machine=0x5E` Xtensa, 22 PHDRs):** Embedded strings (`s_av1_enc_*`, `HFI_PROP_AV1_TILE_ROWS_COLUMNS`, `dx_av1Dec_*`, `vfw_av1_main.c`) confirm these are **SoC Iris/VPU Video Codec firmwares**, NOT Adreno GPU/GMU firmwares. `qcdxkm8750.inf` and `gpu.c`/`gmu.c` (`gen80000_{gmu.bin,sqe.fw,aqe.fw}`) correctly exclude them (`F-26`).

---

## 5. Prioritized Actionable Remediation Roadmap (Strictly Advisory)

> **Integrity Notice:** This audit is strictly read-only. Zero files under `sources/woa-oneplus-ace5-pro/src/` or `xiaomi15-woa/` were modified.

### Tier 1 — Immediate / Low-Risk INF & ABI Alignment
1. **Register `VulkanDriverName` & `OpenCLDriverName` in `qcdxkm8750.inf` (`F-01`, `F-13`):** Add `HKR,,VulkanDriverName` (e.g., `qcvk_icd_arm64x.json` path) and `HKR,,OpenCLDriverName` (`OpenCL_adreno.dll`) alongside `UserModeDriverName` in `[QcdxUmdRegistry]` (`qcdxkm8750.inf:37-41`) so inbox `vulkan-1.dll` and `System32\OpenCL.dll` discover Adreno Vulkan/OpenCL without registry hacks.
2. **Clean Up `Dx12UMD` & `GpuStatisticsDriverName` in `qcdxkm8750.inf` (`F-12`, `F-20`):** Document or guard `0xdb692cfd` (`qcdxkm8750.inf:49-50`, `qcdx_miniport.c:186`) as `32.0.181.0`-only (no-op on `32.0.141.0`), and add 64-bit `GpuStatisticsDriverName` (`qcdxsdarm64x`) alongside `GpuStatisticsDriverNameWow` (`qcdxkm8750.inf:40`) if GPU statistics/Task Manager engine telemetry is targeted (paired with Tier 2 escape work).
3. **Update Minor Documentation & Diagnostics (`F-25`):** Correct the comment at `qcdx_miniport.c:214-215` (`0xbf4e2477` -> `QglSettings+0x9064` in `qcvkarm64xum.dll`) and verify `qcdx8750.inf`'s `PETrust` / `SignatureAttributes` when packaging Store/Protected-process UMD staging.

### Tier 2 — Medium-Term KMD Escapes, Display, & Allocation Parity
4. **Implement GfxLib PerfCounter & Power Residency Escapes (`F-08`, `F-12`):** Add `0x10000002` (`perfcounter_select`) and `0x10000003` (`perfcounter_deselect`) used by `libgsluser.dll` & `qcdxsd*`, plus `0x10000007..0x1000000A` and real residency counters in `0x1000000E` (`timeInState`) / `0x1000000F` (`states`) in `qcdx_escape.c`. Note `qcdxsd*` (`32.0.141.0`) also requires `0x70D600`/`0x70D700` (since it omits `0x70D500`).
5. **Expose Multi-Plane Hardware MPO3 & Brightness3 (`F-18`):** Extend `qcdx_display.c:1706-1778` from `MaxPlanes = 1` to 2+ RGB/YUV SSPPs (leveraging `qcdx_dpu.c`'s 10 SSPP descriptors) and wire `DxgkDdiSetBrightness` (`+0x4a0`) / `BRIGHTNESS_INTERFACE_3` alongside `QcdxBrightnessInterface` v1.
6. **Implement `DxgkDdiUpdateGpuVirtualAddress` (`F-10`):** Add `UpdateGpuVirtualAddress` (`qcdxkm8750.sys` `0x140645f10`) in `qcdx_memory.c` to optimize sparse/async VA updates (`D3DKMTUpdateGpuVirtualAddress` callers in `libgsluser.dll`).

### Tier 3 — Long-Term WDDM 3.2 & Hardware Feature Roadmap
7. **WDDM 3.2 Upgrade (`F-06`, `F-07`, `F-15`, `F-17`):** Transitioning past `0xE003` (`qcdx_miniport.c:1717`) to `0x11008` requires coordinated implementation of `CreateHwContext`, `CreateHwQueue`/`SubmitCommandToHwQueue` (plus `gsl_proxy.c` fix for `libgsluser`'s missing `D3DKMTCreateHwQueue` call), `CreateNativeFence` + `DXGKQAITYPE_NATIVEFENCECAPS` (`0x25`), PoFx `SetPowerComponentFState`, and hardware preemption (`Level 26`).
8. **48-bit SMMU & FL `12_2` (`F-16`, `F-21`):** Raising `hwFeatureBits` bit 2 (FL `12_2`) requires >=40-bit SMMU VA (e.g., 4-level 48/49-bit tables matching `qcdxkmbase8750.bin` `ENGS` `0x31`), while DXR/VRS/Mesh/WorkGraphs in D3D12 additionally require a newer UMD release than `32.0.141.0` (`qcdx12arm64xum.dll` currently hard-zeroes them).

### Tier 4 — Load-Bearing Workarounds That MUST Be Preserved on `32.0.141.0`
- **Keep `IoIs32bitProcess(NULL)` -> `0x70D600` (`qcdx_adapter_info.c:259-268`) + `QcdxWow64UmdRegCallback` (`qcdx_miniport.c:319-439`)** while keeping `0x70D500` for 64-bit processes when `ChipIdOverride = 0x0070D500` (prevents `qcdx12{chpe,x86}um.dll` crash, prevents `qcdxdmlarm64x.dll` `error 2`, and prevents 32-bit UBWC 6.0 corruption).
- **Keep `engineFlags = 0` (`qcdx_adapter_info.c:272`), `gpuVaMode = 49` (`:334`), and `hwFeatureBits = 0` (`:341`)** on WDDM 2.9 / 39-bit SMMUv2.
- **Keep `tools/qcdx_m3/gsl_proxy.c` and `tools/qcdx_m3/qcdx_vk_layer.c`** whenever running `32.0.141.0` `libgsluser.dll` / `qcvkarm64xum.dll`.
