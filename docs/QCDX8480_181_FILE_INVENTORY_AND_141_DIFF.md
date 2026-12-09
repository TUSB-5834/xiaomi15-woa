# Qualcomm Adreno `qcdx8480` (32.0.181.0) Complete File Inventory & `qcdx8750` (141) Diff Analysis

**Milestone**: M1 (Inventory, 141-vs-181 Set Diff, Cross-Generation Comparison, Configuration/Manifest, Export/Import & Firmware Blob Analysis)  
**Target Packages (Read-Only)**:
- **181 Driver (`qcdx8480`)**: `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8480` (`DriverVer = 10/06/2026,32.0.181.0`, **65 files**, **638,347,475 bytes** / 608.78 MiB, 0 subdirectories)
- **141 Driver (`qcdx8750`)**: `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8750` (`DriverVer = 10/16/2026,32.0.141.366`, **41 files**, **430,433,479 bytes** / 410.49 MiB, 0 subdirectories — comprising **36** `qcdx8750` 141-era files + **5** `qcdx8480` `32.0.172.2` reference artifacts)
- **Target Context**: Xiaomi 15 (`dada`, Qualcomm SM8750-AB / Adreno 830 R1, `ChipId=0x70D500`, `RevId=0xD5000014`, 39-bit ARMv8 SMMUv2, 12 MiB GMEM, UBWC 5.0) running Windows 11 ARM64 (`26300.9974`) with open-source `qcdxkm8750.sys` (`32.0.8750.97`, WDDM 3.2 + HAGS).

---

## 1. Executive Summary & Architecture Breakdown

### 1.1 `qcdx8480` (32.0.181.0) Composition (65 Files Total)

`qcdx8480` targets Qualcomm Snapdragon X2 Elite / X2 Plus (**Glymur**, `SC8480` / `DEV_0F36` & `DEV_0FF5`, marketed as `Adreno X2-90`, `X2-85`, `X2-45`). Compared to the `141` Adreno 830 (`qcdx8750`) package, `181.0` expands from 41 files to **65 files**: **44 host executable/library binaries** (`2 + 24 + 6 + 10 + 2 = 44`) and **21 non-host-executable config/firmware/manifest files**.

| Category | Format / Architecture | Count | Files |
|---|---|---:|---|
| **Host PE/ELF Binaries** | **PE32+ ARM64** (`Machine=0xAA64, Magic=0x20B, CHPE=False`) | **2** | `qcdxkm8480.sys`, `qchdcpumd8480.dll` |
| **Host PE/ELF Binaries** | **PE32+ ARM64X** (`Machine=0xAA64, Magic=0x20B, CHPE=True`) | **24** | `CB.dll`, `OpenCL.dll`, `OpenCL_adreno.dll`, `adreno_utils.dll`, `kcl.dll`, `kernelmanager.dll`, `libgsluser.dll`, `q3dtools_adreno.dll`, `qcclarm64xcompiler.dll`, `qcclarm64xcompilercore.dll`, `qcdx11arm64xum.dll`, `qcdx12arm64xum.dll`, `qcdxdmlarm64x.dll`, `qcdxsdarm64x.dll`, `qcegparm64x.dll`, `qcgpuarm64xcompilercore.DLL`, `qcvidencarm64xmftAV18480.DLL`, `qcvidencarm64xmfth2648480.DLL`, `qcvidencarm64xmfthevc8480.DLL`, `qcvidencarm64xum.DLL`, `qcvkarm64xcompiler.dll`, `qcvkarm64xum.dll`, `vulkan-1.dll`, `vulkaninfo.exe` |
| **Host PE/ELF Binaries** | **PE32 x86 CHPE** (`Machine=0x014C, Magic=0x10B, CHPE=True, .hexpthk`) | **6** | `qcdx11chpeum.dll`, `qcdx12chpeum.dll`, `qcdxdmlchpe.dll`, `qcdxsdchpe.dll`, `qcegpchpe.dll`, `qcgpuchpecompilercore.dll` |
| **Host PE/ELF Binaries** | **PE32 x86** (`Machine=0x014C, Magic=0x10B, CHPE=False`) | **10** | `qcdx11x86um.dll`, `qcdx12x86um.dll`, `qcdxdmlx86.dll`, `qcdxsdx86.dll`, `qcegpx86.dll`, `qcgpux86compilercore.DLL`, `qcvidencx86mftAV18480.DLL`, `qcvidencx86mfth2648480.DLL`, `qcvidencx86mfthevc8480.DLL`, `qcvidencx86um.DLL` |
| **Host PE/ELF Binaries** | **ELF64 AArch64** (`e_machine=0x00B7`) | **2** | `libqcdx12arm64wslum.so`, `qcgpuarm64compilercore.so` |
| *Subtotal Host Binaries* | *PE + ELF64* | **44** | *100% covered in M2 (11) + M3 (18) + M4 (15)* |
| **Embedded DSP/VPU FW** | **ELF32 Blackfin** (`e_machine=0x006A`) | **1** | `qcav1e8480.mbn` |
| **Embedded DSP/VPU FW** | **ELF32 Hexagon QDSP6** (`e_machine=0x00A4`) | **1** | `qcdxkmsuc8480.mbn` |
| **Embedded DSP/VPU FW** | **ELF32 Xtensa** (`e_machine=0x005E`) | **1** | `qcvss8480.mbn` |
| **ACPI/Power Blobs** | **AeoB/.bin** (`magic=0x80807070, ntags=12`) | **14** | `qcdxkmbase8480*.bin` (14 SKU/Fmax profiles) |
| **Manifests / Config / Legal** | **UTF-16LE INF / PKCS#7 CAT / JSON / TXT** | **4** | `qcdx8480.inf`, `qcdx8480.cat`, `qcvk_icd_arm64x.json`, `VulkanRT-License.txt` |
| *Subtotal Non-Host Files* | *FW + Config + Manifests* | **21** | *Covered in M1* |
| **Total Package** | **All Files** | **65** | **638,347,475 bytes (608.78 MiB)** |

### 1.2 Key Architectural Changes from `141` (`qcdx8750`) to `181.0` (`qcdx8480`)

1. **LLVM Compiler Split & Version Bump (`DX.50.35.00` -> `E17.52.13.01`)**: `qcclarm64xcompiler.dll` shrank from **51,802,096 B** to **250,160 B** by extracting its LLVM17/QCLC backend into a new **127,476,016 B** `qcclarm64xcompilercore.dll` (`LoadLLC`, `LoadQCLC`). Correspondingly, `CB.dll` shrank from **32,878,576 B** to **12,159,792 B**, and `kcl.dll` consolidated 78 per-operator exports down to 23 exports via a unified `KclCreateKernels`. All QCC compiler cores (`qcgpu*compilercore*`, `qcvkarm64xcompiler.dll`) added `QCCGetLLVMVersion` and `QCCIsChipIDSupported`.
2. **WSL2 D3D12 User-Mode Driver**: Added `libqcdx12arm64wslum.so` and `qcgpuarm64compilercore.so` (ELF64 AArch64), registered via `UserModeDriverNameWsl`.
3. **Hardware Video Encode & Media Foundation Transforms (MFTs) + HDCP**: Added 8 video encoder DLLs (`qcvidencarm64xum.DLL`, `qcvidencx86um.DLL`, plus H.264/HEVC/AV1 MFTs for ARM64X and x86), `qchdcpumd8480.dll` (`ContentProtectionDriverName`), and `qcdxkmsuc8480.mbn` (Hexagon QDSP6 uCode) alongside `qcav1e8480.mbn` and `qcvss8480.mbn`.
4. **Vulkan 1.4 & GSL Syncobj Refactor**: Khronos loader/info bumped from `1.3.288` / `1.3.283` to `1.4.357.0` (+19 Vulkan 1.4 core exports on `vulkan-1.dll`), `qcvkarm64xum.dll` added 5 extensions (`vkCmdDecompressMemory*`, `vkWaitForPresent*KHR`, `vkGetRenderAreaGranularity2EXT`), and `libgsluser.dll` replaced 16 legacy Win32-handle syncobj/timeline exports with 16 unified `gsl_syncobj_{create_external,export,import,reset,signal_from_gpu,signal_from_source,wait_from_cpu,wait_multiple_from_cpu}` / `gsl_timeline_*` / `gsl_get_device_drm_properties` exports.
5. **D3D12 Compiler Plugin Split (`D3D12OpenCompilerDDI`) & AppProfile Fingerprinting**: `qcdx12{arm64x,chpe,x86}um.dll` added `D3D12OpenCompilerDDI` (registered via `UserModeDriverCompiler{,Wow}`), and `qcegp{arm64x,chpe,x86}.dll` expanded from 3 to 10 exports adding 7 `AppProf*` fingerprint-matching functions.
6. **14 SKU-Specific ACPI/Power Config Blobs (`qcdxkmbase8480*.bin`)**: Replaced single `qcdxkmbase8750.bin` (9 tags, 23,049 B) with 14 12-tag `AeoB` binaries covering full-die (`X2-90`) and `_ma` (`X2-85`/`X2-45` with `VIDEO3.DisableVideo=1`) bins across 915–2000 MHz GPU peak frequencies.

---

## 2. Complete Inventory of All 65 Files in `qcdx8480` (32.0.181.0)

Every file in `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8480` is listed below in alphabetical order with exact byte size, full 64-character SHA-256 digest, format/architecture, version/timestamp/symbol counts, deployment target, and functional role.

| # | Exact Filename | Size (Bytes) | SHA-256 (Full 64 Hex) | Format / Arch | FileVersion / ProductVersion | TimeDateStamp (UTC) | Exports / Imports (DLLs) | Target | Concrete Functional Role & Purpose |
|---:|---|---:|---|---|---|---|---|---|---|
| 1 | `CB.dll` | 12,159,792 | `bfb34f3d36ce53eed710f70327a5e2fdd67637ea8357ff1e0c4c42d488354d3b` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4EDB` (2026-09-07 05:42:51 UTC) | 416 exp / 272 imp (14 DLLs) | `%13%` (DriverStore) | OpenCL & CLML host runtime implementation (`cb_*`, `qCLMLRedirAPI_*`, `mlb*`); refactored in 181.0 (32.9 MB -> 12.2 MB) with LLVM17 compiler wrapper hooks (`cl_compiler_wrapper_is_using_llvm17`). |
| 2 | `OpenCL.dll` | 547,632 | `b134c3f4286b3ac2f16c6b6e056585fc93dae24997d5218ecc87a6d19fc78bd0` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4F00` (2026-09-07 05:43:28 UTC) | 185 exp / 83 imp (25 DLLs) | `%11%` (System32) | Khronos OpenCL ICD loader (`cl*` 185 exports) installed into System32; routes OpenCL calls to `OpenCL_adreno.dll`. |
| 3 | `OpenCL_adreno.dll` | 614,704 | `529a44fc4f94989a88f6cc6337b20f75c8ea9a6fd653401e691ea34811e88cb2` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4EF7` (2026-09-07 05:43:19 UTC) | 7 exp / 61 imp (6 DLLs) | `%13%` (DriverStore) | Qualcomm Adreno OpenCL ICD adapter (`clGetICDLoaderInfoOCLICD`, `clIcdGetPlatformIDsKHR`, 7 exports) registered via `OpenCLDriverName`. |
| 4 | `VulkanRT-License.txt` | 4,008 | `404deb98dabf3e54bf9070d59676b31d69a3da2f9f6e56bdf09ad315c04c718c` | TXT | - | - | - | `%13%` (DriverStore) | Khronos / LunarG / Valve open-source license notice for bundled Vulkan Runtime (`vulkan-1.dll`, `vulkaninfo.exe`); copyright updated `2015-2024` -> `2015-2026`. |
| 5 | `adreno_utils.dll` | 649,520 | `e9b7cfe8011211f88ee96174c205d21113ef884c251a7094c459754684d25cfe` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4D67` (2026-09-07 05:36:39 UTC) | 25 exp / 57 imp (7 DLLs) | `%13%` (DriverStore) | Shared Adreno user-mode hardware/GSL/surface utility library (memory alignment, UBWC/tile layout, device UUID, `adreno_get_aligned_width` added in 181.0). |
| 6 | `kcl.dll` | 32,264,496 | `fc8e6e4d3b664ccb3593a9377454f99f0760f11fc9c92e7b95d741d9bddf64fb` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4DC5` (2026-09-07 05:38:13 UTC) | 23 exp / 52 imp (6 DLLs) | `%13%` (DriverStore) | OpenCL Machine Learning (CLML) Kernel Compiler Library (`Kcl*`); consolidated in 181.0 from 78 per-op exports to 23 exports centered on unified `KclCreateKernels`. |
| 7 | `kernelmanager.dll` | 344,880 | `e109c70b4a9e21e062790a1556209513790f1a064a66dc0ec7e7783fc3154e87` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4DD2` (2026-09-07 05:38:26 UTC) | 23 exp / 54 imp (6 DLLs) | `%13%` (DriverStore) | CLML Kernel Manager runtime (`KclCreateInstance`, tensor storage & work-size management) orchestrating `kcl.dll` ML operator kernels. |
| 8 | `libgsluser.dll` | 7,684,912 | `ab22be99c8dfeb0862d5703cac1882b26062d7a85d64b8b649d8ae489a388241` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4D59` (2026-09-07 05:36:25 UTC) | 228 exp / 120 imp (11 DLLs) | `%13%` (DriverStore) | Qualcomm Graphics Support Layer (GSL) user-mode shim bridging VK/OCL/Q3DTools to WDDM KMD escapes (`D3DKMTEscape`) and DRM/syncobj/timeline primitives. |
| 9 | `libqcdx12arm64wslum.so` | 9,180,656 | `ecb309190c1d21cc9be67a2e26dd79c96449fa937764949f018976869e7d7200` | ELF64 AArch64 | - | - | 12750 dynexp / 94 dynimp (5 libs) | `%13%` (DriverStore) | WSL2 Linux AArch64 Direct3D 12 User-Mode Driver (`UserModeDriverNameWsl`) over `/dev/dxg` (`dxgkrnl` paravirtualization) for Adreno A7x/A8x. |
| 10 | `q3dtools_adreno.dll` | 1,428,272 | `893b4a6e377d9bd21118e0e1f312ede77ec5c654968f81781c19cc6c72ee257f` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E4F83` (2026-09-07 05:45:39 UTC) | 377 exp / 111 imp (8 DLLs) | `%13%` (DriverStore) | Snapdragon Profiler / Q3DTools GPU profiling, metric capture, and trace library (`Q3DToolsBuffer`, `q3dToolsDriverProfileEnter`, 377 exports). |
| 11 | `qcav1e8480.mbn` | 4,607,848 | `4c117024d786a15b12c830a56954e9f7208030b61043ea4678a09fb8f48779f6` | ELF32 Blackfin | - | - | 0 dynexp / 0 dynimp (0 libs) | `%13%` (DriverStore) | Embedded Blackfin (`e_machine=0x006A`) firmware for Ved2 AV1 hardware video encoder (`VIDEO2`, HFI protocol). |
| 12 | `qcclarm64xcompiler.dll` | 250,160 | `55ee35162d56cd25f05031309afd4a82608be57fb6b8a9989621f026bc5339b5` | PE32+ ARM64X | `E17.52.13.01` / `E17.52.13.01` | `0x6AA52425` (2026-09-12 10:06:29 UTC) | 21 exp / 82 imp (7 DLLs) | `%13%` (DriverStore) | OpenCL/SPIR-V compiler front-end wrapper (ARM64X, `E17.52.13.01`); shrunk from 51.8 MB to 250 KB in 181.0 by delegating LLVM/QCLC backend to `qcclarm64xcompilercore.dll`. |
| 13 | `qcclarm64xcompilercore.dll` | 127,476,016 | `8980ef388b4a51b5ece42416b8033587a989f2b6f59e31712ddc9d2e2c327ade` | PE32+ ARM64X | `E17.52.13.01` / `E17.52.13.01` | `0x6AA5238F` (2026-09-12 10:03:59 UTC) | 2 exp / 245 imp (16 DLLs) | `%13%` (DriverStore) | Monolithic OpenCL/SPIR-V LLVM17 compiler backend core (127.5 MB ARM64X, `E17.52.13.01`), dynamically loaded by `qcclarm64xcompiler.dll` via `LoadLLC`/`LoadQCLC`. |
| 14 | `qcdx11arm64xum.dll` | 20,728,144 | `dde38bcf814bb983c0e7e2ea3866097087af550d9894d6102affd8a0665c3af0` | PE32+ ARM64X | `32.0.181.0` / `199.0.0.0.0` | `0x6AA8CE35` (2026-09-15 04:48:53 UTC) | 1 exp / 147 imp (4 DLLs) | `%13%` (DriverStore) | Direct3D 11 / 10 / 9 User-Mode Driver (ARM64X, `OpenAdapter10_2`), registered in `UserModeDriverName` (`PETrust`). |
| 15 | `qcdx11chpeum.dll` | 11,886,360 | `3b8ec49ad2f82625f3ac73d0eeec05efec79c0192e9e7f1c35c9db315818fe89` | PE32 x86 CHPE | `32.0.181.0` / `199.0.0.0.0` | `0x6AA8D49C` (2026-09-15 05:16:12 UTC) | 1 exp / 148 imp (36 DLLs) | `%10%\SyChpe32` | Direct3D 11 / 10 / 9 User-Mode Driver (x86 CHPE / hybrid ARM64EC-32), deployed to `SyChpe32\qcdx11x86um.dll` (`PETrust`). |
| 16 | `qcdx11x86um.dll` | 9,588,712 | `11aff098a0a28b78d377a8dbf5aa5027e0b2fec2ab69436fb42fbb497b594638` | PE32 x86 | `32.0.181.0` / `199.0.0.0.0` | `0x6AA8D09A` (2026-09-15 04:59:06 UTC) | 1 exp / 147 imp (4 DLLs) | `%10%\SysWow64` | Direct3D 11 / 10 / 9 User-Mode Driver (32-bit x86 WoW64), deployed to `SysWow64` and referenced by `UserModeDriverNameWow` (`PETrust`). |
| 17 | `qcdx12arm64xum.dll` | 18,550,072 | `5f29375e057e4acae3e24f99f72613cad46dc8e84294f56ca72e3557d2ef465d` | PE32+ ARM64X | `32.0.181.0` / `368.1.0.0.0` | `0x6AA8DABB` (2026-09-15 05:42:19 UTC) | 2 exp / 119 imp (5 DLLs) | `%13%` (DriverStore) | Direct3D 12 User-Mode Driver & Compiler Plugin (`OpenAdapter12`, `D3D12OpenCompilerDDI`, ARM64X), registered in `UserModeDriverName` and `UserModeDriverCompiler` (`PETrust`). |
| 18 | `qcdx12chpeum.dll` | 7,548,816 | `0bc84ed3ec9332963538ad8aa73dedd79152d19b42697c61d26eed8fce18b45b` | PE32 x86 CHPE | `32.0.181.0` / `368.1.0.0.0` | `0x6AA8DCE0` (2026-09-15 05:51:28 UTC) | 2 exp / 120 imp (31 DLLs) | `%10%\SyChpe32` | Direct3D 12 User-Mode Driver & Compiler Plugin (x86 CHPE), deployed to `SyChpe32\qcdx12x86um.dll` (`PETrust`). |
| 19 | `qcdx12x86um.dll` | 11,536,968 | `8e9b67aee0bf6922ace254d4ad12a4792b13c429c1c8285802793d837486e859` | PE32 x86 | `32.0.181.0` / `368.1.0.0.0` | `0x6AA8DB80` (2026-09-15 05:45:36 UTC) | 2 exp / 120 imp (5 DLLs) | `%10%\SysWow64` | Direct3D 12 User-Mode Driver & Compiler Plugin (32-bit x86 WoW64), deployed to `SysWow64` and referenced by `UserModeDriverNameWow` / `UserModeDriverCompilerWow` (`PETrust`). |
| 20 | `qcdx8480.cat` | 2,579,362 | `9b63db5b3b9dc309128dc063a85fa4aaf7912b5ded1b86bfbcbaa1a964de4917` | PKCS#7 CAT | - | - | - | Package root | Microsoft WHQL-signed PKCS#7 security catalog (`CatalogFile`) covering all 65 driver package files with `PETrust` attributes (108 member entries). |
| 21 | `qcdx8480.inf` | 94,452 | `02f79fd4d539b29a569eab57d5995d71394b077e93137e544535554050e60553` | UTF-16LE INF | - | - | - | Package root | Windows Setup Information manifest (UTF-16LE, 697 lines) targeting Glymur `DEV_0F36` / `DEV_0FF5` (`Adreno X2-90/X2-85/X2-45`), deploying all 65 files, MFT CLSIDs, and registry keys. |
| 22 | `qcdxdmlarm64x.dll` | 17,954,512 | `a40cfebcf7cece71a6cc7267e743eadd3a60973fdc6f6ed60f3b4e32b199079c` | PE32+ ARM64X | `32.0.181.0` / `368.1.0.0.0` | `0x6AA8DA94` (2026-09-15 05:41:40 UTC) | 1 exp / 80 imp (2 DLLs) | `%13%` (DriverStore) | Qualcomm DirectML MCDM/D3D12 machine-learning operator accelerator library (`OpenAdapter12`, ARM64X, `PETrust`). |
| 23 | `qcdxdmlchpe.dll` | 13,519,592 | `78b0cb7046010d2611ed1ac38df1992d92732fb8356627db88325c07838285c1` | PE32 x86 CHPE | `32.0.181.0` / `368.1.0.0.0` | `0x6AA8DC17` (2026-09-15 05:48:07 UTC) | 1 exp / 82 imp (23 DLLs) | `%10%\SyChpe32` | Qualcomm DirectML library (x86 CHPE), deployed to `SyChpe32\qcdxdmlx86.dll` (`PETrust`). |
| 24 | `qcdxdmlx86.dll` | 13,379,800 | `7e1eaa17746596ee3847bf7bb37f45db425bf939fbf2566f94d910b6c9fa9881` | PE32 x86 | `32.0.181.0` / `368.1.0.0.0` | `0x6AA8DB1A` (2026-09-15 05:43:54 UTC) | 1 exp / 81 imp (2 DLLs) | `%10%\SysWow64` | Qualcomm DirectML library (32-bit x86 WoW64), deployed to `SysWow64` (`PETrust`). |
| 25 | `qcdxkm8480.sys` | 8,438,576 | `53b2aa3db16fd53874809caaeb4c6a140b705f3173cd63710dd37781db4bb588` | PE32+ ARM64 | `32.0.181.0` / `0x49822CE.0000C6.0000CC.00004B` | `0x6AC4F9DB` (2026-10-06 13:38:35 UTC) | 0 exp / 205 imp (6 DLLs) | `%13%` (DriverStore) | WDDM Kernel-Mode Display/Render Miniport Driver (PE32+ ARM64, `32.0.181.0`) managing GPU/GMU, 48-bit SMMU, display/DPU, video VPU (`qcvss`/`qcav1e`), and `fothk` kernel hotpatching. |
| 26 | `qcdxkmbase8480.bin` | 187,045 | `e4b54c120078ab0d7903aec97e6b9d318f2519e1b2f1d3adb8f12e6091953c85` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_8480`, 12 tags, full-die `VIDEO3` enabled, Fmax 1550 MHz, 15 PMCL freq entries); commented out in INF (`QCDX_Inst_Base_8480`). |
| 27 | `qcdxkmbase8480_135.bin` | 186,894 | `43a83381cf7b67de39e1d12212ea65770760b76c4a67e8c1af7b80f63771083b` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_135_8480`, 12 tags, full-die `VIDEO3` enabled, Fmax 1350 MHz); commented out in INF. |
| 28 | `qcdxkmbase8480_170.bin` | 187,196 | `b80487a42f07830d8154c4c7178a5934029c4c8d1db041e59e4909ec2a938fbc` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_170_8480`, 12 tags, full-die `VIDEO3` enabled, Fmax 1700 MHz); commented out in INF. |
| 29 | `qcdxkmbase8480_185.bin` | 187,347 | `74753a012797de589f0993dd05b60c72970d972b0cb3bd36a68f9d7435c3b19e` | AeoB/.bin | - | - | - | `%13%` (DriverStore) | AeoB ACPI/power/board config (`base_185_8480`, 12 tags, full-die `VIDEO3` enabled, Fmax 1850 MHz); **ACTIVE** for `DEV_0F36` (`Adreno X2-90`). |
| 30 | `qcdxkmbase8480_200.bin` | 187,498 | `8eb0c728cdd33c940ab20fe0c48fe2643ab8a9786522a224307bd1a308965e37` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_200_8480`, 12 tags, full-die `VIDEO3` enabled, Fmax 2000 MHz); commented out in INF. |
| 31 | `qcdxkmbase8480_ma.bin` | 116,450 | `b0faf1ce0080fe46d9ad172def8498d703bf6c2d0b64f9390bdd809bfbd10125` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_ma_8480`, 12 tags, `VIDEO3.DisableVideo=1`, reduced `G2MD`/`G6MD`, Fmax 1550 MHz); commented out in INF. |
| 32 | `qcdxkmbase8480_ma_091.bin` | 115,846 | `17d5361ed52dc2f13ab993289b4967a1da18388ccdc15dda0dfad0d36d181ba1` | AeoB/.bin | - | - | - | `%13%` (DriverStore) | AeoB ACPI/power/board config (`base_ma_091_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 915 MHz); **ACTIVE** for `DEV_0FF5&REV_0033/004B/0098` (`X2-45`). |
| 33 | `qcdxkmbase8480_ma_096.bin` | 115,997 | `471a76989e7adfe443680526ad9baf16f565682098ba5170d152d0d972c26c8d` | AeoB/.bin | - | - | - | `%13%` (DriverStore) | AeoB ACPI/power/board config (`base_ma_096_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 960 MHz); **ACTIVE** for `DEV_0F36&REV_00A3..00A5`, `DEV_0FF5&REV_003C` (`X2-45`). |
| 34 | `qcdxkmbase8480_ma_107.bin` | 115,997 | `23123ad0668b70a8b21a57e6d88c15b0caf0f555ae411709d952f4f3a1d95185` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_ma_107_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 1070 MHz); commented out in INF. |
| 35 | `qcdxkmbase8480_ma_118.bin` | 116,148 | `608ee2dcfc3e74eb1989498f296eddea6927f98618e89f04a7d20437349a01b1` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_ma_118_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 1185 MHz); commented out in INF. |
| 36 | `qcdxkmbase8480_ma_135.bin` | 116,299 | `eafd3992ef2128b363de589e6eaa01757206521b6ed6f55d3593f74add86f53a` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_ma_135_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 1350 MHz); commented out in INF. |
| 37 | `qcdxkmbase8480_ma_170.bin` | 116,601 | `11c3648b9cda15d83416364ef1e1de030df0b0bf2fd720b64c157e25f8d15c06` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_ma_170_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 1700 MHz); commented out in INF. |
| 38 | `qcdxkmbase8480_ma_185.bin` | 116,752 | `695483bb104879179a98a8b9c42e6eedd729c58b8b5ebc98e6af0e8d00dfc369` | AeoB/.bin | - | - | - | `%13%` (DriverStore) | AeoB ACPI/power/board config (`base_ma_185_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 1850 MHz); **ACTIVE** for `DEV_0F36&REV_*` (`X2-85`/`X2-45`) and `DEV_0FF5`. |
| 39 | `qcdxkmbase8480_ma_200.bin` | 116,903 | `8fab7d23c6a867f3fe85e9194e8d47e8f31873168eb3e98e1f65121bbe9415ec` | AeoB/.bin | - | - | - | `%13%` (uninstalled in INF) | AeoB ACPI/power/board config (`base_ma_200_8480`, 12 tags, `VIDEO3.DisableVideo=1`, Fmax 2000 MHz); commented out in INF. |
| 40 | `qcdxkmsuc8480.mbn` | 12,088 | `c5ecea4f033a530282a3c51d612c1a21c82f906a2c0b6459de03a43e4b83fa75` | ELF32 Hexagon QDSP6 | - | - | 0 dynexp / 0 dynimp (0 libs) | `%11%` (System32) | Hexagon QDSP6 (`e_machine=0x00A4`) Startup/Security microcode (`SUC`) image loaded by `qcdxkm8480.sys` from System32. |
| 41 | `qcdxsdarm64x.dll` | 6,259,432 | `e4b91485a549e9925bbed6364b9135260de331a568d27aa7dc984a88f9dea630` | PE32+ ARM64X | `32.0.181.0` / `101.0.0.0.0` | `0x6AA8DA2D` (2026-09-15 05:39:57 UTC) | 13 exp / 126 imp (4 DLLs) | `%13%` (DriverStore) | DirectX GPU Statistics Driver (`Adreno Insight Statistics`, ARM64X, 13 `metricsapi_*` exports) registered via `GpuStatisticsDriverName` (`PETrust`). |
| 42 | `qcdxsdchpe.dll` | 3,889,336 | `4205c0c6a19ecfaccfaf431de92e01e4c26664a1dde150cad057f941e5fe2adf` | PE32 x86 CHPE | `32.0.181.0` / `101.0.0.0.0` | `0x6AA8DBA9` (2026-09-15 05:46:17 UTC) | 13 exp / 127 imp (32 DLLs) | `%10%\SyChpe32` | DirectX GPU Statistics Driver (x86 CHPE), deployed to `SyChpe32\qcdxsdx86.dll` (`PETrust`). |
| 43 | `qcdxsdx86.dll` | 1,743,040 | `b5e9ac5393db51f000f0a0c2ed84ffe72843f9c17106ce98569f4bb47d9d560d` | PE32 x86 | `32.0.181.0` / `101.0.0.0.0` | `0x6AA8DAED` (2026-09-15 05:43:09 UTC) | 13 exp / 125 imp (4 DLLs) | `%10%\SysWow64` | DirectX GPU Statistics Driver (32-bit x86 WoW64), deployed to `SysWow64` and referenced by `GpuStatisticsDriverNameWow` (`PETrust`). |
| 44 | `qcegparm64x.dll` | 4,168,640 | `ffa6a3e5f2f3e5e7f64acbce224e252c3b66621eb74a06b3eda49da35ea5a8e6` | PE32+ ARM64X | `32.0.181.0` / `106.0.0.0.0` | `0x6AA8CC3C` (2026-09-15 04:40:28 UTC) | 10 exp / 84 imp (2 DLLs) | `%13%` (DriverStore) | Adreno Embedded Graphics Profiles (`AppProfile` protobuf engine, ARM64X, 10 exports) providing per-application fingerprint & game optimization rules (`PETrust`). |
| 45 | `qcegpchpe.dll` | 2,572,184 | `b3e20a27ad4dee2b8b2cdc656bfa82a2906109efa58a34705fb9d2ccdc62b5b3` | PE32 x86 CHPE | `32.0.181.0` / `106.0.0.0.0` | `0x6AA8CC91` (2026-09-15 04:41:53 UTC) | 10 exp / 86 imp (24 DLLs) | `%10%\SyChpe32` | Adreno Embedded Graphics Profiles (`AppProfile`, x86 CHPE), deployed to `SyChpe32\qcegpx86.dll` (`PETrust`). |
| 46 | `qcegpx86.dll` | 2,027,608 | `2193d85e4c2382975ab91a85b8d7a385a0a95e876bdfd2d4c54b7177a143121c` | PE32 x86 | `32.0.181.0` / `106.0.0.0.0` | `0x6AA8CC59` (2026-09-15 04:40:57 UTC) | 10 exp / 84 imp (2 DLLs) | `%10%\SysWow64` | Adreno Embedded Graphics Profiles (`AppProfile`, 32-bit x86 WoW64), deployed to `SysWow64` (`PETrust`). |
| 47 | `qcgpuarm64compilercore.so` | 89,183,856 | `76c2f614cf5adff4cb71cdc6bdd4abf5021577bd03b4171718a51e2c4a399dbc` | ELF64 AArch64 | - | - | 11617 dynexp / 541 dynimp (7 libs) | `%13%` (DriverStore) | WSL2 Linux AArch64 QCC/LLVM17 shader compiler core (`LoadQCC`, `LoadLLC`, `QCCGetLLVMVersion`) paired with `libqcdx12arm64wslum.so`. |
| 48 | `qcgpuarm64xcompilercore.DLL` | 73,902,848 | `066d9ae79e1e439fcb1c5335d656412f784fe4ad5f364884a0428244a2b2908f` | PE32+ ARM64X | `E17.52.13.01` / `E17.52.13.01` | `0x6AA51A4D` (2026-09-12 09:24:29 UTC) | 5 exp / 251 imp (16 DLLs) | `%13%` (DriverStore) | Windows ARM64X QCC/LLVM17 DX11/DX12 shader compiler core (`LoadQCC`, `LoadLLC`, `LoadQCLC`, `QCCIsChipIDSupported`, `QCCGetLLVMVersion`, `PETrust`); case-renamed from `.dll`. |
| 49 | `qcgpuchpecompilercore.dll` | 40,542,792 | `412f715897ec7a2d3d58a15e8789f378cae7fee2ddeb40f084b39bf519d1f442` | PE32 x86 CHPE | `E17.52.13.01` / `E17.52.13.01` | `0x6AA5215B` (2026-09-12 09:54:35 UTC) | 5 exp / 252 imp (40 DLLs) | `%10%\SyChpe32` | Windows x86 CHPE QCC/LLVM17 shader compiler core (5 exports, `E17.52.13.01`), deployed to `SyChpe32\qcgpux86compilercore.DLL` (`PETrust`). |
| 50 | `qcgpux86compilercore.DLL` | 31,183,496 | `432e43720617fdfcd865533df758e9856ef82fea6fb72c6f82d23018035f8b2b` | PE32 x86 | `E17.52.13.01` / `E17.52.13.01` | `0x6AA51518` (2026-09-12 09:02:16 UTC) | 5 exp / 255 imp (16 DLLs) | `%10%\SysWow64` | Windows 32-bit x86 QCC/LLVM17 shader compiler core (5 exports, `E17.52.13.01`), deployed to `SysWow64` (`PETrust`); case-renamed from `.dll`. |
| 51 | `qchdcpumd8480.dll` | 72,496 | `0377c36a198b7596e41bd41325b10d0d1e2bb5af623eda7364c59d25431463a8` | PE32+ ARM64 | `1.0.0.3592` / `1.0.0.3592` | `0x6AC4F8ED` (2026-10-06 13:34:37 UTC) | 1 exp / 64 imp (6 DLLs) | `%11%` (System32) | ARM64 High-bandwidth Digital Content Protection (HDCP) UMD (`QueryHDCPDriverInterface`, `1.0.0.3592`) registered via `ContentProtectionDriverName`. |
| 52 | `qcvidencarm64xmftAV18480.DLL` | 1,128,752 | `a123be3e69d7c63f138cda203e89a3134ab39e04f8bfd81043b588d7ddd8d497` | PE32+ ARM64X | `11.18.0.3504` / `11.18.0.3504` | `0x6A67AE84` (2026-07-27 19:16:20 UTC) | 4 exp / 102 imp (11 DLLs) | `%13%` (DriverStore) | Media Foundation Transform (MFT) hardware AV1 video encoder COM DLL (ARM64X, CLSID `{0705AB91-0EC9-4D51-90E2-00C3360F41C4}`). |
| 53 | `qcvidencarm64xmfth2648480.DLL` | 1,128,744 | `11da19cba9d1933e0c4343349df7f65029f4498fdbdc91f0ac7e54bb80af1525` | PE32+ ARM64X | `11.18.0.3504` / `11.18.0.3504` | `0x6A67AE84` (2026-07-27 19:16:20 UTC) | 4 exp / 102 imp (11 DLLs) | `%13%` (DriverStore) | Media Foundation Transform (MFT) hardware H.264 video encoder COM DLL (ARM64X, CLSID `{7790EE16-08E3-426D-AADA-F96774308EA1}`). |
| 54 | `qcvidencarm64xmfthevc8480.DLL` | 1,128,752 | `6b509c5be49573becc0bdce3de5aeba95a818397c9c75d1c19f9d25998b9bf50` | PE32+ ARM64X | `11.18.0.3504` / `11.18.0.3504` | `0x6A67AE81` (2026-07-27 19:16:17 UTC) | 4 exp / 102 imp (11 DLLs) | `%13%` (DriverStore) | Media Foundation Transform (MFT) hardware HEVC video encoder COM DLL (ARM64X, CLSID `{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}`). |
| 55 | `qcvidencarm64xum.DLL` | 213,808 | `acdc3601de1b81534745e5843d02a676b0c2322b900432abda18fd6af96626df` | PE32+ ARM64X | `1.0.0.4403` / `1.0.0.4403` | `0x6A5F3F9D` (2026-07-21 09:45:01 UTC) | 1 exp / 49 imp (4 DLLs) | `%13%` (DriverStore) | DirectX Video Encode User-Mode Driver (`DxVidCreateVideoEncoder`, `VenusEncodeDevice`, ARM64X) supporting H.264/HEVC/AV1. |
| 56 | `qcvidencx86mftAV18480.DLL` | 512,304 | `1d759e828003b0f00fe5659790e474cdb92b62991dd5cf1c83ef55ccf895373e` | PE32 x86 | `11.18.0.3502` / `11.18.0.3502` | `0x691D71FE` (2025-11-19 07:30:06 UTC) | 4 exp / 102 imp (11 DLLs) | `%13%` (DriverStore) | Media Foundation Transform (MFT) hardware AV1 video encoder COM DLL (32-bit x86, Wow6432Node CLSID `{0705AB91-...}`). |
| 57 | `qcvidencx86mfth2648480.DLL` | 512,304 | `205b31786c29055c3761cb8994e3acb192b56e008d0b041536ebf044b2dd5d15` | PE32 x86 | `11.18.0.3502` / `11.18.0.3502` | `0x691D71E5` (2025-11-19 07:29:41 UTC) | 4 exp / 102 imp (11 DLLs) | `%13%` (DriverStore) | Media Foundation Transform (MFT) hardware H.264 video encoder COM DLL (32-bit x86, Wow6432Node CLSID `{7790EE16-...}`). |
| 58 | `qcvidencx86mfthevc8480.DLL` | 512,304 | `5ec93c2e25876677b8b60bb6474476376808e0fb1c1f701e670e078cfbbd91a6` | PE32 x86 | `11.18.0.3502` / `11.18.0.3502` | `0x691D71F4` (2025-11-19 07:29:56 UTC) | 4 exp / 102 imp (11 DLLs) | `%13%` (DriverStore) | Media Foundation Transform (MFT) hardware HEVC video encoder COM DLL (32-bit x86, Wow6432Node CLSID `{5AAFFE75-...}`). |
| 59 | `qcvidencx86um.DLL` | 110,384 | `c7333096b49f621135a88ac805ca0dbe13e0354e998d28a5e7d655de9c2f2630` | PE32 x86 | `1.0.0.4402` / `1.0.0.4402` | `0x684818BD` (2025-06-10 11:36:29 UTC) | 1 exp / 53 imp (4 DLLs) | `%10%\SysWow64` | DirectX Video Encode User-Mode Driver (`DxVidCreateVideoEncoder`, 32-bit x86 WoW64), deployed to `SysWow64\qcvidencum.DLL`. |
| 60 | `qcvk_icd_arm64x.json` | 144 | `f221640b66629913e21b3cc2effdfe7fb085353c706be54a6f4cff7130dc0c30` | JSON | - | - | - | `%13%` (DriverStore) | Vulkan ICD manifest JSON (`api_version: 1.3.260`, `library_path: .\qcvkarm64xum.dll`) referenced by `VulkanDriverName`. |
| 61 | `qcvkarm64xcompiler.dll` | 4,875,056 | `04e9e438713104398d61d07fbacedd0d1256eb07929c1a3e12fe8030eb11cdbc` | PE32+ ARM64X | `E17.52.13.01` / `E17.52.13.01` | `0x6AA51DC1` (2026-09-12 09:39:13 UTC) | 3 exp / 140 imp (12 DLLs) | `%13%` (DriverStore) | Vulkan SPIR-V -> Adreno QISA offline/pipeline shader compiler (`qcc_vk_compile`, `QCCIsChipIDSupported`, `QCCGetLLVMVersion`, `E17.52.13.01`, ARM64X). |
| 62 | `qcvkarm64xum.dll` | 26,802,480 | `8fd972d0731fda81104e2bad9ed6fbc657066939bb7080418589f94817f6e32e` | PE32+ ARM64X | `32.0.181.0` / `0897.3.0.0.0` | `0x6A9E5178` (2026-09-07 05:54:00 UTC) | 349 exp / 299 imp (17 DLLs) | `%13%` (DriverStore) | Qualcomm Adreno Vulkan 1.3/1.4 Installable Client Driver (`vk_icdGetInstanceProcAddr`, 349 exports, ARM64X). |
| 63 | `qcvss8480.mbn` | 2,515,656 | `f6f275d4dcb47a9da73270234bbeb8d289c7d95c3106bc33619d62cc72186b34` | ELF32 Xtensa | - | - | 0 dynexp / 0 dynimp (0 libs) | `%13%` (DriverStore) | Embedded Xtensa (`e_machine=0x005E`) firmware for Venus Video Subsystem (`VSS` / H.264/HEVC/AV1/VP9 decode & encode). |
| 64 | `vulkan-1.dll` | 3,055,408 | `ed3808d2ac471740eb6a68d27a4e4d06b102c1ad581866b94f56b7ee93fc8c64` | PE32+ ARM64X | `1.4.357.0` / `1.4.357.0` | `0x6A67B42E` (2026-07-27 19:40:30 UTC) | 265 exp / 119 imp (3 DLLs) | `%11%` (System32) | Khronos Vulkan Loader (`1.4.357.0`, ARM64X, 265 exports), deployed to System32 (plus `vulkan-1-999-0-0-0.dll` copy). |
| 65 | `vulkaninfo.exe` | 5,292,328 | `b0cc9576bece4721c08d6d575b3dd9ce33c4b3c84e76f6c85ca9a96832ed5529` | PE32+ ARM64X | `1.4.357.0` / `1.4.357.0` | `0x6A67B464` (2026-07-27 19:41:24 UTC) | 0 exp / 106 imp (3 DLLs) | `%11%` (System32) | Khronos Vulkan diagnostics CLI (`1.4.357.0`, ARM64X), deployed to System32 (plus `vulkaninfo-1-999-0-0-0.exe` copy). |

### 2.1 Detailed PE/ELF Header Summary for `qcdx8480` Binaries

For automated verification and downstream M2–M4 reference, all 44 host binaries plus 3 `.mbn` ELF32 blobs have exact `ImageBase` / `Machine` / `Magic` / `CHPE` metadata:
- **CHPE Metadata Verification**: All 24 `PE32+ ARM64X` binaries report `Machine=0xAA64`, `Magic=0x020B`, and non-zero `IMAGE_LOAD_CONFIG_DIRECTORY.CHPEMetadataPointer`. All 6 `PE32 x86 CHPE` binaries report `Machine=0x014C`, `Magic=0x010B`, non-zero `CHPEMetadataPointer`, and contain a `.hexpthk` section. All 2 `PE32+ ARM64` and 10 `PE32 x86` binaries have `CHPEMetadataPointer = 0` and no `.hexpthk` section.
- **ImageBase**: `qcdxkm8480.sys` uses `0x140000000`; ARM64X/ARM64 DLLs/EXEs use `0x180000000` (or `0x140000000` for `vulkaninfo.exe`); x86/CHPE DLLs use `0x10000000`.

---

## 3. Programmatic 141-vs-181 Set Diff (`qcdx8750` 41 Files vs `qcdx8480` 65 Files)

### 3.1 Dual Set Reconciliation: POSIX Case-Sensitive vs. Windows Case-Insensitive

Because Linux/POSIX treats filenames case-sensitively whereas Windows/NTFS/INF is case-insensitive, two files (`qcgpuarm64xcompilercore.dll` -> `.DLL` and `qcgpux86compilercore.dll` -> `.DLL`) appear as `REMOVED` + `ADDED` under strict POSIX matching, or `COMMON-UPDATED` under Windows matching. **Both** reconciliations match 100% programmatically:

| Set Metric | POSIX Case-Sensitive Union | Windows/NTFS Case-Insensitive Union | Notes |
|---|---:|---:|---|
| Files in `qcdx8750/` | 41 | 41 | 36 `141` files + 5 `172.2` `qcdx8480` reference files |
| Files in `qcdx8480/` | 65 | 65 | Complete `32.0.181.0` package |
| **Union Size** | **71** | **69** | Difference of 2 = the 2 `.dll` -> `.DLL` case-renames |
| `COMMON-IDENTICAL` | **0** | **0** | Zero byte-identical files across both directories |
| `COMMON-UPDATED` | **35** | **37** | Under POSIX: 30 `141->181` + 5 `172.2->181`; under Win CI: +2 compiler cores |
| `ADDED` (in `qcdx8480` only) | **30** | **28** | Under POSIX: 28 genuinely new + 2 `.DLL` case-renamed cores |
| `REMOVED` (in `qcdx8750` only) | **6** | **4** | Under POSIX: 4 genuinely removed `8750` files + 2 `.dll` predecessors |

#### Explicit Notes on Anomalies in `qcdx8750/`
1. **2 Case-Only `.dll` -> `.DLL` Renames**:
   - `qcgpuarm64xcompilercore.dll` (`8750`, 51,273,712 B, `DX.50.35.00`) -> `qcgpuarm64xcompilercore.DLL` (`8480`, 73,902,848 B, `E17.52.13.01`).
   - `qcgpux86compilercore.dll` (`8750`, 24,517,616 B, `DX.50.35.00`) -> `qcgpux86compilercore.DLL` (`8480`, 31,183,496 B, `E17.52.13.01`).
   - Note: `qcdx8480.inf` itself still lists `.dll` lowercase under `[SignatureAttributes]` (lines 146–147) while using `.DLL` uppercase under `[SourceDisksFiles]`, `[QCDX.Files.NTarm_13]`, `[QCDX.Files.NTarm_10]`, and `[QCDX.Files.NTarm_10_3]`.
2. **5 `qcdx8480` (`32.0.172.2`, `09/09/2026`) Reference Artifacts Mixed Inside `qcdx8750/`**:
   - `qcdxkm8480.sys` (6,868,032 B, `32.0.172.2`, SHA-256 `8e4b314b3f71204a...`)
   - `qcdx8480.inf` (94,304 B, `DriverVer = 09/09/2026,32.0.172.2`, SHA-256 `7ba19733492728de...`)
   - `qcdx8480.cat` (2,509,428 B, WHQL-signed `2026-09-17`, SHA-256 `57cfaca208c980dd...`)
   - `qcav1e8480.mbn` (4,607,848 B — **identical byte size** to `181.0` `4,607,848 B`, but **different SHA-256**: `075bee47a9d9db83...` vs `4c117024d786a15b...`)
   - `qcvss8480.mbn` (2,511,560 B, SHA-256 `148b3a8676f855a8...`)

### 3.2 Complete Inventory & Classification of All 41 Files in `qcdx8750/`

| # | Exact Filename (`qcdx8750/`) | Size (Bytes) | SHA-256 (Full 64 Hex) | Format / Arch | Version | Timestamp (UTC) | Exp / Imp | Diff Status vs `qcdx8480` (POSIX / Win-CI) | Size Delta (`8480 - 8750`) |
|---:|---|---:|---|---|---|---|---|---|---:|
| 1 | `CB.dll` | 32,878,576 | `232ab58e85ee3b3ea56f0382fdccddf23e1c239223908832b2af0beea239f9e6` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 06:07:28 UTC | 393 / 261 | `COMMON-UPDATED` (`141 -> 181.0`) | -20,718,784 |
| 2 | `OpenCL.dll` | 522,224 | `0c6b72ac98735ade4a2608904bf1863ecb5fdec7d759545f2b8852bb2de64065` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 06:07:47 UTC | 192 / 82 | `COMMON-UPDATED` (`141 -> 181.0`) | +25,408 |
| 3 | `OpenCL_adreno.dll` | 747,504 | `1ad2d228e469bc7e14c94b6cfe37ade9d8a70017ada20e56ff0ec5ec990ae1ed` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 06:07:40 UTC | 7 / 64 | `COMMON-UPDATED` (`141 -> 181.0`) | -132,800 |
| 4 | `VulkanRT-License.txt` | 3,929 | `7fd8fb86bfdf788bf57a41a0eff934fe7aa55f0b47cdc0ecf70b06500bf55ae4` | TXT | `-` | - | - | `COMMON-UPDATED` (`141 -> 181.0`) | +79 |
| 5 | `adreno_utils.dll` | 597,488 | `a64a409b5d937120d30f3d47788af4e6214a875bc448f622d149acac20d5b8a7` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 05:24:33 UTC | 24 / 56 | `COMMON-UPDATED` (`141 -> 181.0`) | +52,032 |
| 6 | `kcl.dll` | 31,231,984 | `bef2bc96ff77eb29e5aab611b0fdd7c6adecbdb8cd04dcd18fa66128ed618f56` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 06:02:30 UTC | 78 / 53 | `COMMON-UPDATED` (`141 -> 181.0`) | +1,032,512 |
| 7 | `kernelmanager.dll` | 336,368 | `033276fb17f5c660e17f8d6aac60593596b21e0829a2c3ed2207e77c133b1649` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 06:02:49 UTC | 23 / 53 | `COMMON-UPDATED` (`141 -> 181.0`) | +8,512 |
| 8 | `libgsluser.dll` | 5,828,080 | `2052fc8ebe955482c360b9e7e8d23f7240412b8da1535fbffa576ef50dcea54f` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 05:24:17 UTC | 228 / 115 | `COMMON-UPDATED` (`141 -> 181.0`) | +1,856,832 |
| 9 | `qcav1e8480.mbn` | 4,607,848 | `075bee47a9d9db8345a145919e0df92e1ee15d94eb6ad8cd34954f6569211090` | ELF32 Blackfin | `-` | - | - | `COMMON-UPDATED` (`172.2 -> 181.0`) | +0 |
| 10 | `qcclarm64xcompiler.dll` | 51,802,096 | `7f97c388248a71085ccb7e7d905b7ee1d629f124ca03f2899487f8ea1d135cc9` | PE32+ ARM64X | `DX.50.35.00` | 2025-12-09 08:58:55 UTC | 19 / 134 | `COMMON-UPDATED` (`141 -> 181.0`) | -51,551,936 |
| 11 | `qcdx11arm64xum.dll` | 21,491,184 | `ece703246053ec49be9b7be80213cc524b501b4dfcaee9cc207f30dbe21710a6` | PE32+ ARM64X | `32.0.141.0` | 2025-12-16 12:27:57 UTC | 1 / 145 | `COMMON-UPDATED` (`141 -> 181.0`) | -763,040 |
| 12 | `qcdx11chpeum.dll` | 12,154,352 | `7df74dfca74b06577cb0d2c8b11eeca8af71492944e49493b2844d46f75a414c` | PE32 x86 CHPE | `32.0.141.0` | 2025-12-16 12:44:41 UTC | 1 / 146 | `COMMON-UPDATED` (`141 -> 181.0`) | -267,992 |
| 13 | `qcdx11x86um.dll` | 9,881,584 | `edc858b2a022c5d115c4e34bd4bf5a4aa1615d24ec204f796506a4b2a56b92be` | PE32 x86 | `32.0.141.0` | 2025-12-16 12:34:36 UTC | 1 / 145 | `COMMON-UPDATED` (`141 -> 181.0`) | -292,872 |
| 14 | `qcdx12arm64xum.dll` | 14,676,976 | `12675d6d67275dc6f0d0d8ce2eaa2c4fad9e097d9e2c71950a8da28fc1fb0827` | PE32+ ARM64X | `32.0.141.0` | 2025-12-16 12:24:55 UTC | 1 / 112 | `COMMON-UPDATED` (`141 -> 181.0`) | +3,873,096 |
| 15 | `qcdx12chpeum.dll` | 5,392,368 | `fe3947a7484dac7c10892c6e482746c7aba02b99825cbef0916d96ebf9b39566` | PE32 x86 CHPE | `32.0.141.0` | 2025-12-16 12:33:04 UTC | 1 / 114 | `COMMON-UPDATED` (`141 -> 181.0`) | +2,156,448 |
| 16 | `qcdx12x86um.dll` | 9,923,568 | `22ed050ae2a2155e7a6183e858edba006acb00520645f7e087240f25f67c0c53` | PE32 x86 | `32.0.141.0` | 2025-12-16 12:27:56 UTC | 1 / 113 | `COMMON-UPDATED` (`141 -> 181.0`) | +1,613,400 |
| 17 | `qcdx8480.cat` | 2,509,428 | `57cfaca208c980ddc103a47097955003af2e9d6a3d97e1c9bd9a416792d04f20` | PKCS#7 CAT | `-` | - | - | `COMMON-UPDATED` (`172.2 -> 181.0`) | +69,934 |
| 18 | `qcdx8480.inf` | 94,304 | `7ba19733492728dea7e00476f6f508f8b64c5d7033913f2416499e714bfde59a` | UTF-16LE INF | `-` | - | - | `COMMON-UPDATED` (`172.2 -> 181.0`) | +148 |
| 19 | `qcdx8750.cat` | 2,155,845 | `579a03cc1136aaa18c4b107df3787177cc94af5f69d65b1019c45218e44e6f88` | PKCS#7 CAT | `-` | - | - | `REMOVED` | - |
| 20 | `qcdx8750.inf` | 5,186 | `86f1b08b16dfebb70dc5f70e47e2bae0721db278b1d29c1ece0364f370ebe802` | ASCII/UTF-8 INF | `-` | - | - | `REMOVED` | - |
| 21 | `qcdxdmlarm64x.dll` | 17,666,544 | `1d7e9a423a641059830740dd61fdc0ed1fa10911faaf6b1e34f257e195912b26` | PE32+ ARM64X | `32.0.141.0` | 2025-12-16 12:26:39 UTC | 1 / 80 | `COMMON-UPDATED` (`141 -> 181.0`) | +287,968 |
| 22 | `qcdxdmlchpe.dll` | 13,339,120 | `bd18aa4bc015c18b89ce17c334189b945b9985833a341350954a2f94576f24f0` | PE32 x86 CHPE | `32.0.141.0` | 2025-12-16 12:35:11 UTC | 1 / 82 | `COMMON-UPDATED` (`141 -> 181.0`) | +180,472 |
| 23 | `qcdxdmlx86.dll` | 13,201,904 | `21bbceb2b79e8a820171e697d13736fc8fc5531936f444006f60bfefef2c1bd2` | PE32 x86 | `32.0.141.0` | 2025-12-16 12:29:39 UTC | 1 / 81 | `COMMON-UPDATED` (`141 -> 181.0`) | +177,896 |
| 24 | `qcdxkm8480.sys` | 6,868,032 | `8e4b314b3f71204af89039e97b6ec4926c53294397dc871dbbb1dab4715278ca` | PE32+ ARM64 | `32.0.172.2` | 2026-09-10 05:47:05 UTC | 0 / 203 | `COMMON-UPDATED` (`172.2 -> 181.0`) | +1,570,544 |
| 25 | `qcdxkm8750.sys` | 5,650,928 | `4efc06c133e6f4f90c2c1a1850bcad379a616447c432b088e0cdad4021b25100` | PE32+ ARM64 | `32.0.141.366` | 2026-10-16 09:43:04 UTC | 0 / 222 | `REMOVED` | - |
| 26 | `qcdxkmbase8750.bin` | 23,049 | `bdc5d9669f3f76f938f9f64ba40af0a9ae69007b866126bd7534ec247f6943a2` | AeoB/.bin | `-` | - | - | `REMOVED` | - |
| 27 | `qcdxsdarm64x.dll` | 6,316,016 | `be19e90d93196d9a64f8dfd64a5c7a7b8306080f0cbb071052170700bd29ad51` | PE32+ ARM64X | `32.0.141.0` | 2025-12-16 12:26:18 UTC | 12 / 126 | `COMMON-UPDATED` (`141 -> 181.0`) | -56,584 |
| 28 | `qcdxsdchpe.dll` | 3,850,736 | `1fbe8e8e9043ce2b2017a7d60314b4bb280d4e100a06a8c01a5a08989bdcfe45` | PE32 x86 CHPE | `32.0.141.0` | 2025-12-16 12:32:16 UTC | 12 / 127 | `COMMON-UPDATED` (`141 -> 181.0`) | +38,600 |
| 29 | `qcdxsdx86.dll` | 1,658,352 | `279d97cea3cb7dabc0d7b0b763059e6dcf7eb4ce37cc5b2359744236e0935da6` | PE32 x86 | `32.0.141.0` | 2025-12-16 12:29:19 UTC | 12 / 125 | `COMMON-UPDATED` (`141 -> 181.0`) | +84,688 |
| 30 | `qcegparm64x.dll` | 2,572,784 | `4bf465ef5cbc6477cd1522ede778e8fee2d5566ce8e80995c8f8f65bac90adba` | PE32+ ARM64X | `32.0.141.0` | 2025-12-16 12:21:21 UTC | 3 / 86 | `COMMON-UPDATED` (`141 -> 181.0`) | +1,595,856 |
| 31 | `qcegpchpe.dll` | 1,848,304 | `6cf19f33c6b18b4f30a5d5f52920f34dc4e4f9324502907cdb110eeb05612b7c` | PE32 x86 CHPE | `32.0.141.0` | 2025-12-16 12:23:50 UTC | 3 / 88 | `COMMON-UPDATED` (`141 -> 181.0`) | +723,880 |
| 32 | `qcegpx86.dll` | 1,255,920 | `0437d7dfdb040a51c7446eb29b67135fe6b176323121fd4daa979c9e6a74ba83` | PE32 x86 | `32.0.141.0` | 2025-12-16 12:22:16 UTC | 3 / 86 | `COMMON-UPDATED` (`141 -> 181.0`) | +771,688 |
| 33 | `qcgpuarm64xcompilercore.dll` | 51,273,712 | `715fb22261cb8ecd22db8484dde6c544fe5ae4a49c810dfb6b1035458aa8aaba` | PE32+ ARM64X | `DX.50.35.00` | 2025-12-09 08:06:19 UTC | 3 / 120 | POSIX: `REMOVED` (case); Win-CI: `COMMON-UPDATED` -> `qcgpuarm64xcompilercore.DLL` | +22,629,136 |
| 34 | `qcgpuchpecompilercore.dll` | 30,714,352 | `2581c3aa1286fe8b2d7b55c6f025c08e5b73d0918e28bd05b919dccee08bee1f` | PE32 x86 CHPE | `DX.50.35.00` | 2025-12-09 08:06:55 UTC | 3 / 122 | `COMMON-UPDATED` (`141 -> 181.0`) | +9,828,440 |
| 35 | `qcgpux86compilercore.dll` | 24,517,616 | `dfb615a1d6f059053684d484550283c7716d3a7bf7a63e5a8d7c1441d05d62bc` | PE32 x86 | `DX.50.35.00` | 2025-12-09 08:06:00 UTC | 3 / 121 | POSIX: `REMOVED` (case); Win-CI: `COMMON-UPDATED` -> `qcgpux86compilercore.DLL` | +6,665,880 |
| 36 | `qcvk_icd_arm64x.json` | 138 | `4e70bc37af23de1bb58f736e74b73cfd81c5a847593d3647040a35637f012b07` | JSON | `-` | - | - | `COMMON-UPDATED` (`141 -> 181.0`) | +6 |
| 37 | `qcvkarm64xcompiler.dll` | 3,246,064 | `7bb448be6127a3ac75933c8191b0148475fbce43394183c39c9a4deb52a3b484` | PE32+ ARM64X | `DX.50.35.00` | 2025-12-09 07:57:02 UTC | 1 / 102 | `COMMON-UPDATED` (`141 -> 181.0`) | +1,628,992 |
| 38 | `qcvkarm64xum.dll` | 30,426,096 | `9dea192b66904821a41edd538a727c193b53c3eabc2e7943cf0005c01ce029d3` | PE32+ ARM64X | `32.0.141.0` | 2025-12-15 05:27:52 UTC | 344 / 283 | `COMMON-UPDATED` (`141 -> 181.0`) | -3,623,616 |
| 39 | `qcvss8480.mbn` | 2,511,560 | `148b3a8676f855a8f73294d327d0a1915f8a82250881b682a43147bcae7844d9` | ELF32 Xtensa | `-` | - | - | `COMMON-UPDATED` (`172.2 -> 181.0`) | +4,096 |
| 40 | `vulkan-1.dll` | 2,434,032 | `1fc1e155139f3c2af65b10779c0ed275d4a61d4e084222cd67affd3733a989b9` | PE32+ ARM64X | `1.3.288.0 (`Vulkan Loader - Dev Build`)` | 2024-06-21 21:36:12 UTC | 246 / 115 | `COMMON-UPDATED` (`141 -> 181.0`) | +621,376 |
| 41 | `vulkaninfo.exe` | 4,217,328 | `d4c6d0bb5fe3db51b58b15cfacc437e110d026d7222d734c6d08775fcbd8c237` | PE32+ ARM64X | `1.3.283.Dev Build` | 2024-06-21 22:15:40 UTC | 0 / 103 | `COMMON-UPDATED` (`141 -> 181.0`) | +1,075,000 |

### 3.3 Summary List of `ADDED` Files in `qcdx8480` (30 POSIX / 28 Win-CI)

- **28 Strictly New Files**:
  1. `libqcdx12arm64wslum.so` (9,180,656 B, ELF64 AArch64 — WSL2 D3D12 UMD)
  2. `qcgpuarm64compilercore.so` (89,183,856 B, ELF64 AArch64 — WSL2 shader compiler core)
  3. `qcclarm64xcompilercore.dll` (127,476,016 B, PE32+ ARM64X — extracted OpenCL/SPIR-V LLVM17 compiler core)
  4. `q3dtools_adreno.dll` (1,428,272 B, PE32+ ARM64X — Snapdragon Profiler / Q3DTools)
  5. `qchdcpumd8480.dll` (72,496 B, PE32+ ARM64 — HDCP content protection UMD)
  6. `qcdxkmsuc8480.mbn` (12,088 B, ELF32 Hexagon QDSP6 — GPU SUC microcode)
  7–14. **8 Video Encode UMD & MFT DLLs**: `qcvidencarm64xum.DLL`, `qcvidencx86um.DLL`, `qcvidencarm64xmftAV18480.DLL`, `qcvidencarm64xmfth2648480.DLL`, `qcvidencarm64xmfthevc8480.DLL`, `qcvidencx86mftAV18480.DLL`, `qcvidencx86mfth2648480.DLL`, `qcvidencx86mfthevc8480.DLL`
  15–28. **14 `qcdxkmbase8480*.bin` ACPI/power blobs**: `qcdxkmbase8480.bin`, `qcdxkmbase8480_135.bin`, `qcdxkmbase8480_170.bin`, `qcdxkmbase8480_185.bin`, `qcdxkmbase8480_200.bin`, `qcdxkmbase8480_ma.bin`, `qcdxkmbase8480_ma_091.bin`, `qcdxkmbase8480_ma_096.bin`, `qcdxkmbase8480_ma_107.bin`, `qcdxkmbase8480_ma_118.bin`, `qcdxkmbase8480_ma_135.bin`, `qcdxkmbase8480_ma_170.bin`, `qcdxkmbase8480_ma_185.bin`, `qcdxkmbase8480_ma_200.bin`
- **2 Case-Renamed Files (POSIX `ADDED` / Win-CI `COMMON-UPDATED`)**:
  29. `qcgpuarm64xcompilercore.DLL` (73,902,848 B, +22,629,136 B vs `.dll`)
  30. `qcgpux86compilercore.DLL` (31,183,496 B, +6,665,880 B vs `.dll`)

### 3.4 Summary List of `REMOVED` Files from `qcdx8750` (6 POSIX / 4 Win-CI)

1. `qcdxkm8750.sys` (5,650,928 B, `32.0.141.366`) — replaced by `qcdxkm8480.sys` (`32.0.181.0`)
2. `qcdx8750.inf` (5,186 B, `10/16/2026,32.0.141.366`) — replaced by `qcdx8480.inf` (`10/06/2026,32.0.181.0`)
3. `qcdx8750.cat` (2,155,845 B, `ClassFun` self-signed) — replaced by `qcdx8480.cat` (Microsoft WHQL)
4. `qcdxkmbase8750.bin` (23,049 B, 9-tag `AeoB`) — replaced by 14 `qcdxkmbase8480*.bin` (12-tag `AeoB`)
5. `qcgpuarm64xcompilercore.dll` (51,273,712 B) — case-renamed to `qcgpuarm64xcompilercore.DLL`
6. `qcgpux86compilercore.dll` (24,517,616 B) — case-renamed to `qcgpux86compilercore.DLL`

---

## 4. Cross-Generation Comparisons: `141` (`32.0.141.366`) AND `172.2` vs. `181.0`

Because `qcdx8750/` contains both `32.0.141.366` (`qcdx8750`-named) and `32.0.172.2` (`qcdx8480`-named) artifacts, below is an explicit 3-way comparison of KMD, INF, CAT, and ACPI `.bin` blobs:

| Component | `141` (`qcdx8750`-named in `qcdx8750/`) | `172.2` (`qcdx8480`-named in `qcdx8750/`) | `181.0` (`qcdx8480/`) |
|---|---|---|---|
| **KMD Binary** | `qcdxkm8750.sys` (5,650,928 B, `32.0.141.366`, `2026-10-16 09:43:04 UTC`, 222 imports, no `fothk`) | `qcdxkm8480.sys` (6,868,032 B, `32.0.172.2`, `2026-09-10 05:47:05 UTC`, 203 imports, has `fothk`) | `qcdxkm8480.sys` (8,438,576 B, `32.0.181.0`, `2026-10-06 13:38:35 UTC`, 205 imports, has `fothk`) |
| **KMD PE Sections** | `.text` `0x27709C`, `.rdata` `0xE60A0`, `.data` `0x1DF948` (raw `0x29000`), `PAGE` `0x1C7A28`, `SizeOfImage=0x71F000` | `.text` `0x22F088`, `fothk` `0x1000`, `.rdata` `0x1E4380`, `.data` `0x1CF5E0` (raw `0x84000`), `PAGE` `0x1DD178`, `SizeOfImage=0x7DC000` | `.text` `0x2C5E90`, `fothk` `0x1000`, `.rdata` `0x1F43AC`, `.data` `0x223FE0` (raw `0xD7C00`), `PAGE` `0x261CD8`, `SizeOfImage=0x95A000` |
| **INF Manifest** | `qcdx8750.inf` (5,186 B, ASCII/UTF-8, 175 lines, `10/16/2026,32.0.141.366`, `DEV_F18F`, 34 `SourceDisksFiles`) | `qcdx8480.inf` (94,304 B, UTF-16LE BOM, 695 lines, `09/09/2026,32.0.172.2`, `DEV_0F36`/`DEV_0FF5`, 64 `SourceDisksFiles`) | `qcdx8480.inf` (94,452 B, UTF-16LE BOM, 697 lines, `10/06/2026,32.0.181.0`, `DEV_0F36`/`DEV_0FF5`, 65 `SourceDisksFiles`) |
| **CAT Catalog** | `qcdx8750.cat` (2,155,845 B, `ClassFun` self-signed, DigiCert TSA, 70 member entries) | `qcdx8480.cat` (2,509,428 B, MS WHQL, signed `2026-09-17`, 106 member entries) | `qcdx8480.cat` (2,579,362 B, MS WHQL, signed `2026-10-09`, 108 member entries) |
| **ACPI `.bin`** | `qcdxkmbase8750.bin` (23,049 B, 9 tags incl. `CHDV`, 11 GPU OPPs `222–1100 MHz`, `SupportsSecureInAperture=0`, `ZeroPageLowAddr=0`) | *(none in `qcdx8750/`, though `172.2` INF already references all 14 `qcdxkmbase8480*.bin`)* | 14 `qcdxkmbase8480*.bin` (115,846–187,498 B, 12 tags incl. `G4MD..G6MD` & `GOMD`, 7–14 GPU OPPs `310–2000 MHz`, `SupportsSecureInAperture=1`, `ZeroPageLowAddr=0x81D08000`) |

#### `qcdxkm8480.sys` Import Delta: `181.0` vs. `172.2` vs. `141.366` (`qcdxkm8750.sys`)
- **`181.0` vs. `172.2` (`qcdxkm8480.sys`)**: Only **+2** `ntoskrnl.exe` imports added (`MmAllocateContiguousMemorySpecifyCache`, `MmFreeContiguousMemory`; 0 removed), while `.text` expanded by `+0x96E08` (~618 KB) and `PAGE` by `+0x84B60` (~531 KB).
- **`181.0` vs. `141.366` (`qcdxkm8750.sys`)**: **+4** `ntoskrnl.exe` imports added (`MmAllocateContiguousMemorySpecifyCache`, `MmFreeContiguousMemory`, `RtlCompareUnicodeStrings`, `ZwSetInformationFile`) and **-21** `ntoskrnl.exe` imports removed (`ExAcquirePushLockExclusiveEx`, `ExQueueWorkItem`, `ExReleasePushLockExclusiveEx`, `IoGetCurrentProcess`, `KeExpandKernelStackAndCallout`, `KeFlushQueuedDpcs`, `KeGetCurrentProcessorNumberEx`, `KeSetTargetProcessorDpc`, `MmAllocateContiguousNodeMemory`, `MmCopyMemory`, `MmGetVirtualForPhysical`, `MmIsAddressValid`, `MmLockPagableDataSection`, `MmUnlockPagableImageSection`, `MmUserProbeAddress`, `ProbeForRead`, `ProbeForWrite`, `PsGetCurrentProcessId`, `PsGetProcessImageFileName`, `PsThreadType`, `ZwFlushKey`). All other 5 imported kernel modules (`HAL.dll`, `ksecdd.sys`, `WDFLDR.SYS`, `WppRecorder.sys`, `ext-ms-win-ntos-werkernel-l1-1-1.dll`) remain unchanged.

---

## 5. Deep Configuration & Manifest Diffs (INF, CAT, JSON, TXT)

### 5.1 INF Diff: `qcdx8480/qcdx8480.inf` (`181.0`) vs. `qcdx8750/qcdx8480.inf` (`172.2`)

The `181.0` INF (697 lines) differs from the `172.2` INF (695 lines) in **strictly 3 places** (+2 lines, 1 modified line):
```diff
--- qcdx8750/qcdx8480.inf (172.2)
+++ qcdx8480/qcdx8480.inf (181.0)
@@ -16,7 +16,7 @@
 Class       = Display
 ClassGUID   = {4d36e968-e325-11ce-bfc1-08002be10318}
 Provider    = %QC%
-DriverVer = 09/09/2026,32.0.172.2
+DriverVer = 10/06/2026,32.0.181.0
 CatalogFile = qcdx8480.cat
 PnpLockDown = 1
@@ -125,6 +125,7 @@
 OpenCL.dll                             = 0,,
 OpenCL_adreno.dll                      = 0,,
 qcclarm64xcompiler.dll                 = 0,,
+qcclarm64xcompilercore.dll             = 0,,
@@ -583,6 +584,7 @@
 CB.dll
 OpenCL_adreno.dll
 qcclarm64xcompiler.dll
+qcclarm64xcompilercore.dll
```

### 5.2 INF Diff: `qcdx8480/qcdx8480.inf` (`181.0`) vs. `qcdx8750/qcdx8750.inf` (`141.366`)

| INF Section / Directive | `qcdx8750.inf` (`32.0.141.366`) | `qcdx8480.inf` (`32.0.181.0`) |
|---|---|---|
| **Encoding / Size** | ASCII/UTF-8, 175 lines, 5,186 B | UTF-16LE with BOM (`0xFF 0xFE`), 697 lines, 94,452 B |
| **`DriverVer` / `CatalogFile`** | `10/16/2026,32.0.141.366`, `qcdx8750.cat` | `10/06/2026,32.0.181.0`, `qcdx8480.cat` |
| **Hardware IDs (`[QC.NTARM64.10.0...16299]`)** | Single entry: `ACPI\VEN_QCOM&DEV_F18F` -> `Qualcomm(R) Adreno(TM) 830 GPU` | **37 PnP entries** across `ACPI\VEN_QCOM&DEV_0F36` (`X2-90` / `X2-85` / `X2-45`) and `ACPI\VEN_QCOM&DEV_0FF5` (`X2-85` / `X2-45`) |
| **`[DestinationDirs]`** | `13` (DriverStore), `11` (System32), `10, SysWow64`, `10, SyChpe32` | Same 4 + `10, SysArm32` (empty stub) + 14 `QCDX.Files.NTarm_13_*` SKU sections (`= 13`) |
| **`[SourceDisksFiles]`** | 34 files (missing video, HDCP, WSL2, profiler, MBNs, `qcclarm64xcompilercore.dll`, and 14 `.bin` SKUs) | All **65 files** (note `[SignatureAttributes]` lists `qcgpuarm64xcompilercore.dll` & `qcgpux86compilercore.dll` in lowercase, while `[SourceDisksFiles]`/`[CopyFiles]` use `.DLL`) |
| **`[QCDX.Files.NTarm_11]` (`System32`)** | `OpenCL.dll`, `vulkan-1.dll` (+`-999-0-0-0`), `vulkaninfo.exe` (+`-999-0-0-0`) | Adds `qchdcpumd8480.dll` (`0x4000`) and `qcdxkmsuc8480.mbn` (`0x4020`) |
| **`[QCDX.Files.NTarm_10]` (`SysWow64`)** | 6 x86 DLLs (`qcdx11`, `qcdxdml`, `qcdx12`, `qcgpu*core`, `qcdxsd`, `qcegp`) | Adds `qcvidencum.DLL, qcvidencx86um.DLL` (renamed on copy) and `.DLL` casing on `qcgpux86compilercore.DLL` |
| **`[SignatureAttributes]` (`PETrust=true`)** | 18 UMD/compiler/stats/EGP binaries (`qcdx11*`, `qcdxdml*`, `qcdx12*`, `qcgpu*compilercore`, `qcdxsd*`, `qcegp*`) | Same 18 UMD/compiler/stats/EGP binaries (`PETrust = true`) |
| **`[QCDX_SoftwareDeviceSettings]`** | `InstalledDisplayDrivers`, `VgaCompatible=0`, `UserModeDriverName{,Wow}`, `GpuStatisticsDriverName{,Wow}`, `HwQueuedRenderPacketGroupLimitPerNode=00,00,00,04`, `VulkanDriverName`, `OpenCLDriverName`, `AcpiBaseBootCount=0` | Preserves all `8750` keys and **adds**: `UserModeDriverNameWsl = %13%\libqcdx12arm64wslum.so`, `ContentProtectionDriverName = qchdcpumd8480.dll`, `UserModeDriverCompiler = %13%\qcdx12arm64xum.dll`, `UserModeDriverCompilerWow = qcdx12x86um.dll` |
| **`[QCDX_StaticConfig]`** | `HKLM\Software\QCOM\Drivers\DxKMD\A8x\EnableFallbackToDisableSecureMode = 1` | **Removed** (not present in `qcdx8480.inf`) |
| **MFT COM Registration (`[QCDX_MftRegistration]`)** | None | Registers 3 HW encoder COM CLSIDs under both `HKLM\SOFTWARE\Classes` (`arm64x`) and `Wow6432Node` (`x86`): H.264 `{7790EE16-08E3-426D-AADA-F96774308EA1}`, HEVC `{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}`, AV1 `{0705AB91-0EC9-4D51-90E2-00C3360F41C4}` under MF encoder category `{f79eac7d-e545-4387-bdee-d647d7bde42a}`, plus `MiracastPreserveVideoEncoderMBRate = 0x2C7EA0` (8K@30 encode / 4K@30 Miracast) |
| **Software Component (`NT.Components`)** | None | `AddComponent = QDCMLibrary,, QDCMlib_Inst{,_ma}` (`VEN_QCOM&DEV_0F36&SWC_QDCM8480` / `DEV_0FF5&SWC_QDCM8480`) |

#### `qcdx8480.inf` Hardware ID -> Active `.bin` Profile Mapping

Out of the 14 `qcdxkmbase8480*.bin` files shipped in `qcdx8480/` and declared in `[SourceDisksFiles]`, **only 4** are active in `[QC.NTARM64.10.0...16299]` (the other 10 install sections are `;`-commented out):

| Active Install Section | Device Marketing Name | Mapped ACPI HWIDs / Revisions | Active `.bin` File |
|---|---|---|---|
| `QCDX_Inst_Base_185_8480` | `Qualcomm(R) Adreno(TM) X2-90 GPU` | `ACPI\VEN_QCOM&DEV_0F36` (catch-all) | `qcdxkmbase8480_185.bin` |
| `QCDX_Inst_Base_8480_ma_185` | `X2-85` & `X2-45` | `DEV_0F36&REV_0001/0002/0005/0006/0027/0087/0088/0089/00A0/00A1/00A2/00A7/00A8/00AA/00AB/00C1/00C2/00C4/00C5`; `DEV_0FF5` (catch-all) & `REV_003B/004A/004C/004D/004F/0051/0095/0096/009C/009D` | `qcdxkmbase8480_ma_185.bin` |
| `QCDX_Inst_Base_8480_ma_096` | `Qualcomm(R) Adreno(TM) X2-45 GPU` | `DEV_0F36&REV_00A3/00A4/00A5`; `DEV_0FF5&REV_003C` | `qcdxkmbase8480_ma_096.bin` |
| `QCDX_Inst_Base_8480_ma_091` | `Qualcomm(R) Adreno(TM) X2-45 GPU` | `DEV_0FF5&REV_0033/004B/0098` | `qcdxkmbase8480_ma_091.bin` |

### 5.3 PKCS#7 Security Catalog (`.cat`) Signature Diffs

| Attribute | `qcdx8480/qcdx8480.cat` (`181.0`) | `qcdx8750/qcdx8480.cat` (`172.2`) | `qcdx8750/qcdx8750.cat` (`141.366`) |
|---|---|---|---|
| **File Size** | 2,579,362 B | 2,509,428 B | 2,155,845 B |
| **`CAT_MEMBERINFO` Count** | **108** | **106** | **70** |
| **Leaf Signer CN** | `Microsoft Windows Hardware Compatibility Publisher` (Redmond, WA) | `Microsoft Windows Hardware Compatibility Publisher` (Redmond, WA) | `ClassFun Windows Driver Sign Certificate` (`O=ClassFun, ST=Fujian, C=CN`) |
| **Issuer Chain** | `Microsoft Windows Third Party Component CA 2012` -> `Microsoft Root Certificate Authority 2010` | `Microsoft Windows Third Party Component CA 2012` -> `Microsoft Root Certificate Authority 2010` | `ClassFun Root CA` (`L=Quanzhou, ST=Fujian, C=CN`) |
| **Leaf Serial / Validity** | `0x330000013c4a61fb3578d2b6dd00000000013c` (`2025-11-13` – `2026-11-10 UTC`) | `0x330000013c4a61fb3578d2b6dd00000000013c` (`2025-11-13` – `2026-11-10 UTC`) | `0x1b` (`2026-11-17` – `2036-11-14 UTC`) |
| **Catalog `UTCTIME`** | `2026-10-09 16:25:50 UTC` | `2026-09-17 14:55:53 UTC` | `2026-11-17 12:25:19 UTC` (`signingTime` `12:25:21 UTC`) |
| **Timestamp Authority** | `Microsoft Time-Stamp Service` (`Microsoft Time-Stamp PCA 2010`, TSA leaf `2026-10-12`–`2026-10-13`) | `Microsoft Time-Stamp Service` (`Microsoft Time-Stamp PCA 2010`, TSA leaf `2026-09-21`–`2026-09-22`) | `DigiCert SHA256 RSA4096 Timestamp Responder 2026 1` (`DigiCert Trusted G4 TimeStamping RSA4096 SHA256 2025 CA1`) |

### 5.4 `qcvk_icd_arm64x.json` & `VulkanRT-License.txt` Exact Diffs

- **`qcvk_icd_arm64x.json`**: `141` (`138 B`, SHA-256 `4e70bc37af23de1b...`) uses UNIX `LF` (`\n`) line endings; `181.0` (`144 B`, SHA-256 `f221640b66629913...`) converts the 6 line endings to Windows `CRLF` (`\r\n`). Content is otherwise identical (`"file_format_version": "1.0.0"`, `"library_path": ".\\qcvkarm64xum.dll"`, `"api_version": "1.3.260"` — note the ICD JSON still advertises `1.3.260` even though `vulkan-1.dll` is `1.4.357.0`).
- **`VulkanRT-License.txt`**: `141` (`3,929 B`, SHA-256 `7fd8fb86bfdf788b...`) vs. `181.0` (`4,008 B`, SHA-256 `404deb98dabf3e54...`) updates copyright end-years from `2015-2024` to `2015-2026` for `The Khronos Group Inc.`, `LunarG, Inc.`, and `Valve Corporation` across the header and MIT license blocks (plus minor line-ending/wrapping delta accounting for +79 bytes).

---

## 6. Binary ACPI/Power Config Blobs: All 14 `qcdxkmbase8480*.bin` vs. `qcdxkmbase8750.bin`

### 6.1 Binary Container Format (`0x80807070` Header + Tag Directory + `AeoB` Payloads)

Every `.bin` file begins with a `0x34`-byte (52-byte) little-endian header, followed immediately by `ntags` 12-byte tag directory entries (`uint32 tag_id`, `uint32 offset`, `uint32 size`), followed by contiguous `AeoB`-encoded ACPI object payloads:

- `+0x00`: `hdr_sz = 0x00000034` (52 bytes)
- `+0x04`: `magic = 0x80807070`
- `+0x08`: `ver = 1`
- `+0x0C`: `ntags` — **`9`** in `qcdxkmbase8750.bin` (directory ends at `0x34 + 9*12 = 0xA0`) vs. **`12`** in all 14 `qcdxkmbase8480*.bin` (directory ends at `0x34 + 12*12 = 0xC4`)
- `+0x10`: `0x0000000C` (12)
- `+0x14..+0x33`: Null-terminated ASCII profile name in `8480` (e.g., `base_8480`, `base_185_8480`, `base_ma_091_8480`); all zeros in `qcdxkmbase8750.bin`.

### 6.2 Tag Table Comparison: `qcdxkmbase8750.bin` (9 Tags) vs. `qcdxkmbase8480.bin` Baseline (12 Tags)

| FourCC | Tag ID (LE) | `8750.bin` Offset / Size | `8480.bin` Offset / Size | Functional Meaning & Key Payload Diff |
|---|---|---|---|---|
| `CHDV` | `0x56444843` | `0x00A0` / 24 B | *Absent* | Chip/Device header version (`8750` only) |
| `ENGS` | `0x53474E45` | `0x00B8` / 2,277 B | `0x00C4` / 5,400 B (5,246 B in `_ma`) | `ENGINES` table: `8750` defines **2** engines; `8480` defines **6** engines |
| `G1MD` | `0x444D3147` | `0x099D` / 2,468 B | `0x15DC` / 2,286 B | `DM1G` ACPI method data |
| `G2MD` | `0x444D3247` | `0x1341` / 239 B | `0x1ECA` / 62,392 B (58,766 B in `_ma`) | `DM2G` ACPI method data (massively expanded in `8480`; trimmed in `_ma`) |
| `G3MD` | `0x444D3347` | `0x1430` / 10,145 B | `0x11282` / 24,704 B | `DM3G` ACPI method data |
| `G4MD` | `0x444D3447` | *Absent* | `0x17302` / 818 B | `DM4G` ACPI method data (**added in `8480`**) |
| `G5MD` | `0x444D3547` | *Absent* | `0x17634` / 643 B | `DM5G` ACPI method data (**added in `8480`**) |
| `G6MD` | `0x444D3647` | *Absent* | `0x178B7` / 58,661 B (759 B in `_ma`) | `DM6G` ACPI method data (**added in `8480`**; stripped in `_ma` SKUs) |
| `GOMD` | `0x444D4F47` | *Absent* | `0x25DDC` / 239 B | `DMOG` ACPI method data (**added in `8480`**) |
| `GPMD` | `0x444D5047` | `0x3BD1` / 46 B | `0x25ECB` / 91 B | `METHOD_LIST`: `8750` lists `DM1G, DM2G`; `8480` lists `DM1G..DM6G, DMOG` |
| `PMCL` | `0x4C434D50` | `0x3BFF` / 6,083 B | `0x25F26` / 30,008 B (varies by SKU) | `GRAPHICS_POWER_STATES` / OPP clock/voltage tables (see Section 6.3) |
| `REGR` | `0x52474552` | `0x53C2` / 1,497 B | `0x2D45E` / 1,497 B | Registry/config overrides: `SupportsSecureInAperture`: `0` -> `1`; `ZeroPageLowAddr`: `0` -> `0x81D08000` (`2177892352`); `VIDEO3.DisableVideo`: `0` (`base`) vs `1` (`_ma`) |
| `TMDT` | `0x54444D54` | `0x599B` / 110 B | `0x2DA37` / 110 B | `THERMAL_DOMAINS` (`1` domain; byte-identical SHA-256 `f0efb595ba98ec43`) |

### 6.3 Complete Matrix Across All 14 `qcdxkmbase8480*.bin` SKUs (vs. `qcdxkmbase8750.bin`)

Decoding the `PMCL` `AeoB` table proves the filename suffixes encode the **GPU peak frequency cap (`Fmax`)** in 10 MHz units (`_091` = 915 MHz through `_200` = 2000 MHz), with each added OPP increasing `PMCL` size by **151 bytes**:

| Filename | Size (B) | Profile String (`+0x14`) | `ENGS` (B) | `G2MD` (B) | `G6MD` (B) | `PMCL` (B) | `VIDEO3.DisableVideo` | GPU OPP Peak (`MHz`) & INF Status |
|---|---:|---|---:|---:|---:|---:|---:|---|
| `qcdxkmbase8750.bin` | 23,049 | *(empty, 9 tags)* | 2,277 | 239 | *—* | 6,083 | `0` | **1100 MHz** (`222..1100`, 11 OPPs) — *REMOVED* |
| `qcdxkmbase8480.bin` | 187,045 | `base_8480` | 5,400 | 62,392 | 58,661 | 30,008 | `0` | **1550 MHz** (`310..1550`) — *commented out* |
| `qcdxkmbase8480_135.bin` | 186,894 | `base_135_8480` | 5,400 | 62,392 | 58,661 | 29,857 | `0` | **1350 MHz** (`310..1350`) — *commented out* |
| `qcdxkmbase8480_170.bin` | 187,196 | `base_170_8480` | 5,400 | 62,392 | 58,661 | 30,159 | `0` | **1700 MHz** (`310..1700`) — *commented out* |
| `qcdxkmbase8480_185.bin` | 187,347 | `base_185_8480` | 5,400 | 62,392 | 58,661 | 30,310 | `0` | **1850 MHz** (`310..1850`) — **ACTIVE (`X2-90`)** |
| `qcdxkmbase8480_200.bin` | 187,498 | `base_200_8480` | 5,400 | 62,392 | 58,661 | 30,461 | `0` | **2000 MHz** (`310..2000`) — *commented out* |
| `qcdxkmbase8480_ma.bin` | 116,450 | `base_ma_8480` | 5,246 | 58,766 | 759 | 21,095 | `1` | **1550 MHz** (`310..1550`) — *commented out* |
| `qcdxkmbase8480_ma_091.bin` | 115,846 | `base_ma_091_8480` | 5,246 | 58,766 | 759 | 20,491 | `1` | **915 MHz** (`310..915`) — **ACTIVE (`X2-45`)** |
| `qcdxkmbase8480_ma_096.bin` | 115,997 | `base_ma_096_8480` | 5,246 | 58,766 | 759 | 20,642 | `1` | **960 MHz** (`310..960`) — **ACTIVE (`X2-45`)** |
| `qcdxkmbase8480_ma_107.bin` | 115,997 | `base_ma_107_8480` | 5,246 | 58,766 | 759 | 20,642 | `1` | **1070 MHz** (`310..1070`) — *commented out* |
| `qcdxkmbase8480_ma_118.bin` | 116,148 | `base_ma_118_8480` | 5,246 | 58,766 | 759 | 20,793 | `1` | **1185 MHz** (`310..1185`) — *commented out* |
| `qcdxkmbase8480_ma_135.bin` | 116,299 | `base_ma_135_8480` | 5,246 | 58,766 | 759 | 20,944 | `1` | **1350 MHz** (`310..1350`) — *commented out* |
| `qcdxkmbase8480_ma_170.bin` | 116,601 | `base_ma_170_8480` | 5,246 | 58,766 | 759 | 21,246 | `1` | **1700 MHz** (`310..1700`) — *commented out* |
| `qcdxkmbase8480_ma_185.bin` | 116,752 | `base_ma_185_8480` | 5,246 | 58,766 | 759 | 21,397 | `1` | **1850 MHz** (`310..1850`) — **ACTIVE (`X2-85`/`X2-45`)** |
| `qcdxkmbase8480_ma_200.bin` | 116,903 | `base_ma_200_8480` | 5,246 | 58,766 | 759 | 21,548 | `1` | **2000 MHz** (`310..2000`) — *commented out* |

---

## 7. Embedded Non-Host ELF32 Firmware Blobs (`.mbn`)

> **R3 Scope Accounting Note**: The 3 `.mbn` files below are **embedded non-host DSP/VPU firmware images** (Blackfin `0x006A`, Hexagon QDSP6 `0x00A4`, Xtensa `0x005E`), stripped of ELF section headers (`e_shnum=0`) and signed with Qualcomm MBN RSA/X.509 trailers (`PT_NULL` segment). Because IDA/Hex-Rays in M2–M4 targets the **44 host PE/ELF64 binaries** (`ARM64`, `ARM64X`, `x86 CHPE`, `x86`, `AArch64`), these 3 embedded firmware images are documented completely here via ELF32 header/segment/string inspection and excluded from M2–M4 host decompilation.

### 7.1 `qcav1e8480.mbn` (ELF32 Blackfin `e_machine=0x006A`)
- **Header**: `4,607,848 B`, SHA-256 `4c117024d786a15b...`, `ELF32` LE, `ET_EXEC`, `e_machine=0x006A` (`EM_BLACKFIN`), `e_entry=0x00000000`, `e_phnum=4`, `e_shnum=0`.
- **Program Headers**: `PH[0]` `PT_NULL` (MBN hash table `0x0000B4` B), `PH[1]` `PT_LOAD` RX `off=0x001000` `vaddr=0x00000000` `filesz=0x200000` `flags=0x8000005`, `PH[2]` `PT_LOAD` RW `off=0x201000` `vaddr=0x00200000` `filesz=0x262F40` / `memsz=0x26475C` `flags=0x8000006`, `PH[3]` `PT_NULL` (Qualcomm cert/signature `off=0x464000` `filesz=0x0F68`).
- **Embedded Strings / Role**: Ved2 hardware AV1 Encoder firmware (`VIDEO2`, `Ved2Av1eHwio*` in `qcdxkm8480.sys`), `fw/fw_com/fw_com_util.c`, `HFI_PROP_AV1_TILE_ROWS_COLUMNS`, `HFI_PROP_AV1_MAX_LOOK_AHEAD_FRAMES`, `HFI_PROP_TIME_DELTA_BASED_RATE_CONTROL`, `HFI_DX_ARCH_VERSION_DX11`/`DX12`.
- **`172.2` vs. `181.0` Diff**: Identical byte size (`4,607,848 B`), differing at **1,694 bytes** (`0x12A78..0x4649B9`): Qualcomm signing timestamp updated `260917113642Z` -> `261009110857Z` plus minor code/data patches.

### 7.2 `qcdxkmsuc8480.mbn` (ELF32 Hexagon QDSP6 `e_machine=0x00A4`)
- **Header**: `12,088 B`, SHA-256 `c5ecea4f033a5302...`, `ELF32` LE, `ET_EXEC`, `e_machine=0x00A4` (`EM_HEXAGON`), `e_entry=0x00001000`, `e_flags=0x00000003`, `e_phnum=3`, `e_shnum=0`. **Added in `8480`** (absent in `qcdx8750/`).
- **Program Headers**: `PH[0]` `PT_NULL` (`0x000094` B), `PH[1]` `PT_LOAD` RWX `off=0x001000` `vaddr=paddr=0x00001000` `filesz=memsz=0x0003FC` `flags=0x8000007`, `PH[2]` `PT_NULL` (Qualcomm cert/signature `off=0x002000` `filesz=0x0F38`, signed `261009110904Z`).
- **Role**: Compact (1,020-byte payload) GPU Startup/Security microcode (`SUC`) deployed to `System32` and referenced alongside `qcdxkmsuc8380.mbn`/`qcdxkmsuc850.mbn` inside `qcdxkm8480.sys`.

### 7.3 `qcvss8480.mbn` (ELF32 Xtensa `e_machine=0x005E`)
- **Header**: `2,515,656 B`, SHA-256 `f6f275d4dcb47a9d...`, `ELF32` LE, `ET_EXEC`, `e_machine=0x005E` (`EM_XTENSA`), `e_entry=0x0F500000`, `e_flags=0x00000300`, `e_phnum=22`, `e_shnum=0`.
- **Program Headers**: `PH[0]` `PT_NULL` (`0x0002F4` B), `PH[1..20]` 20 `PT_LOAD` segments spanning `paddr=0x0F500000..0x100FF020` (main code `PH[8]` at `off=0x1001B0`, `vaddr=0x00001000`, `paddr=0x0F501000`, `filesz=0x1603B8`; initialized data `PH[9]` `filesz=0x003F70`), `PH[21]` `PT_NULL` (Qualcomm cert/signature `off=0x265000` `filesz=0x12C8`).
- **Embedded Strings / Role**: Venus Video Subsystem (`VSS`) firmware (`venus_firmware.c`, `vfw_av1_main.c`, `dx_av1_decoder.c`, `dx_av1_frmHdr.c`, `memheap.c`, `AV1SendErrorMsg`).
- **`172.2` vs. `181.0` Diff**: Grows `+4,096 B` (`2,511,560` -> `2,515,656 B`), expanding `PH[8]` code by `0x1350` bytes (`0x15F068` -> `0x1603B8`). New strings in `181.0` confirm additions for **AV1/VP9 DX missing-reference recovery** (`AV1 DX: ref[%d]->DPB[%d]=0xFF (empty). Searching sibling refs...`, `VP9 DX: frame_refs[%d] invalid...`), **HFI_PROP_VBV_DELAY CBR rate-control checks**, `CONFIG_FLAG_MISSING`, and per-`core_id` HW register reprogramming (`Reprograme HW module resgister: %x, reg_count: %d, core_id:%d`).

---

## 8. Programmatic PE & ELF Export / Import Diffs Across All Binaries

### 8.1 `COMMON-UPDATED` PE Binaries (`141` -> `181.0` Export & Import Changes)

All 32 `COMMON-UPDATED` PE binaries (Win-CI view, including the 2 case-renamed compiler cores) were diffed programmatically via `pefile`. Binaries with unchanged export counts and unchanged DLL dependency lists (`qcdx11arm64xum.dll`, `qcdx11x86um.dll`, `qcdxdml*`, `kernelmanager.dll`) are also noted below.

#### `adreno_utils.dll` (vs. `adreno_utils.dll`) — Exports `24` -> `25`
- **Added Exports (+1)**: `adreno_get_aligned_width`
- **Function Import Deltas**: `api-ms-win-crt-string-l1-1-0.dll`: +1 (`strlen`)

#### `CB.dll` (vs. `CB.dll`) — Exports `393` -> `416`
- **Added Exports (+23)**: `?cl_compiler_wrapper_is_using_llvm17@@YA_NXZ`, `?qCLMLRedirAPI_clCreateMLOpScaledDotProductAttentionBackwardQCOM@@YAHPEAU_cl_context@@PEB_JPEBU_cl_ml_op_scaled_dot_product_attention_bwd_desc_qcom@@PEAU_cl_ml_tensor_qcom@@3333333333PEAPEAU_cl_ml_op_qcom@@PEAU_cl_ml_tuning_cache_qcom@@@Z`, `?qCLMLRedirAPI_clCreateMLOpScaledDotProductAttentionForwardTrainingQCOM@@YAHPEAU_cl_context@@PEB_JPEBU_cl_ml_op_scaled_dot_product_attention_desc_qcom@@PEAU_cl_ml_tensor_qcom@@3333333333PEAPEAU_cl_ml_op_qcom@@PEAU_cl_ml_tuning_cache_qcom@@@Z`, `cb_enqueue_nd_range_kernel_with_properties_qcom`, `cb_get_command_buffer_info_qcom`, `cb_get_debug_metadata_qcom`, `cb_get_device_cooperative_matrix_info_khr`, `cb_get_shader_debugger_extension_version_qcom`, `cb_get_source_line_mappings_qcom`, `cb_get_svm_pointer_info_khr`, `cb_get_svm_suggested_type_index_khr`, `cb_logger_systrace_begin`, `cb_logger_systrace_end`, `cb_reset_context_qcom`, `cb_set_kernel_arg_device_pointer_ext`, `cb_set_program_breakpoints_qcom`, `cb_svm_alloc_with_properties_khr`, `cb_svm_free_with_properties_khr`, `cb_tune_kernel_wg_size_internal`, `cb_tune_kernel_wg_size_qcom`, `cb_update_recording_qcom`, `mlbCreateOpScaledDotProductAttentionBackwardQCOM`, `mlbCreateOpScaledDotProductAttentionForwardTrainingQCOM`
- **Function Import Deltas**: `KERNEL32.dll`: +3 (`GetFullPathNameA`, `RemoveDllDirectory`, `SetDefaultDllDirectories`); -1 (`GetModuleHandleA`) | `api-ms-win-crt-stdio-l1-1-0.dll`: +1 (`__stdio_common_vsscanf`) | `api-ms-win-crt-string-l1-1-0.dll`: +2 (`strlen`, `wcslen`) | `libgsluser.dll`: +11 (`gsl_context_destroy_fast`, `gsl_get_pagesize`, `gsl_syncobj_signal_from_source`, `gsl_timeline_create_external`, `gsl_timeline_export`, `gsl_timeline_import`, `gsl_timeline_wait_multiple_from_cpu`, `os_event_create`, `os_event_destroy`, `os_event_signal` *(+1 more)*); -5 (`gsl_multiple_wait_timelines`, `gsl_syncobj_signal`, `gsl_timeline_export_shared_handle`, `gsl_timeline_import_from_shared_win32_handle`, `gsl_timeline_import_from_shared_win32_handle_name`)

#### `kcl.dll` (vs. `kcl.dll`) — Exports `78` -> `23`
- **Added Exports (+1)**: `KclCreateKernels`
- **Removed Exports (-56)**: `KclCreateActivationBwdKernels`, `KclCreateActivationKernels`, `KclCreateActivationParamGradKernels`, `KclCreateArgMaxKernels`, `KclCreateBatchNormBwdKernels`, `KclCreateBatchNormKernels`, `KclCreateBatchNormMeanGradKernels`, `KclCreateBatchNormParamGradsKernels`, `KclCreateBatchNormStatisticsKernels`, `KclCreateBatchNormVarGradKernels`, `KclCreateBinaryOpBwdKernels`, `KclCreateBinaryOpKernels`, `KclCreateClipKernels`, `KclCreateConvolutionBwdKernels`, `KclCreateConvolutionFwdKernels`, `KclCreateConvolutionGradsKernels`, `KclCreateCopyKernels`, `KclCreateDepthToSpaceKernels`, `KclCreateEmbeddingKernels`, `KclCreateFillKernels`, `KclCreateFullyConnectedKernels`, `KclCreateFusedReshapePermuteKernels`, `KclCreateGLUFwdKernels`, `KclCreateGatherBwdKernels`, `KclCreateGatherKernels`, `KclCreateGroupNormFwdKernels`, `KclCreateGruKernels`, `KclCreateLSTMKernels`, `KclCreateLayerNormFwdKernels`, `KclCreateLocalResponseNormBwdKernels`, `KclCreateLocalResponseNormKernels`, `KclCreateLossBwdKernels`, `KclCreateLossFwdKernels`, `KclCreateMultiHeadAttnFwdKernels`, `KclCreateMvnKernels`, `KclCreateOneHotKernels`, `KclCreatePadBackwardKernels`, `KclCreatePadKernels`, `KclCreatePermuteKernels`, `KclCreatePoolingBwdKernels`, `KclCreatePoolingKernels`, `KclCreateRMSNormFwdKernels`, `KclCreateRNNKernels`, `KclCreateResizeBilinearBwdKernels`, `KclCreateResizeBilinearKernels`, `KclCreateResizeKernels`, `KclCreateScaledDotProductAttnFwdKernels`, `KclCreateSliceBwdKernels`, `KclCreateSliceKernels`, `KclCreateSoftmaxBwdKernels`, `KclCreateSoftmaxKernels`, `KclCreateSpaceToDepthKernels`, `KclCreateTransposeKernels`, `KclCreateUnaryOpKernels`, `KclCreateUpdateParamADAMKernels`, `KclCreateUpdateParamSGDKernels`
- **Function Import Deltas**: `KERNEL32.dll`: -2 (`GetModuleFileNameA`, `GetModuleHandleA`) | `api-ms-win-crt-string-l1-1-0.dll`: +1 (`strlen`)

#### `kernelmanager.dll` (vs. `kernelmanager.dll`) — Exports `23` -> `23`
- **Function Import Deltas**: `api-ms-win-crt-string-l1-1-0.dll`: +1 (`strlen`)

#### `libgsluser.dll` (vs. `libgsluser.dll`) — Exports `228` -> `228`
- **Added Exports (+16)**: `gsl_context_destroy_fast`, `gsl_get_device_drm_properties`, `gsl_get_pagesize`, `gsl_syncobj_create_external`, `gsl_syncobj_export`, `gsl_syncobj_import`, `gsl_syncobj_reset`, `gsl_syncobj_signal_from_gpu`, `gsl_syncobj_signal_from_source`, `gsl_syncobj_wait_from_cpu`, `gsl_syncobj_wait_multiple_from_cpu`, `gsl_timeline_create_external`, `gsl_timeline_export`, `gsl_timeline_import`, `gsl_timeline_signal_from_cpu`, `gsl_timeline_wait_multiple_from_cpu`
- **Removed Exports (-16)**: `gsl_multiple_wait_timelines`, `gsl_syncobj_create_from_fd`, `gsl_syncobj_create_from_shared_win32_handle`, `gsl_syncobj_create_from_win32_handle`, `gsl_syncobj_dup_fd`, `gsl_syncobj_external_create`, `gsl_syncobj_external_create_win32`, `gsl_syncobj_external_signal`, `gsl_syncobj_get_win32_shared_handle`, `gsl_syncobj_signal`, `gsl_syncobj_wait`, `gsl_syncobj_wait_multiple`, `gsl_timeline_export_shared_handle`, `gsl_timeline_import_from_shared_win32_handle`, `gsl_timeline_import_from_shared_win32_handle_name`, `gsl_timeline_signal`
- **Added Import DLLs**: `ADVAPI32.dll`
- **Function Import Deltas**: `api-ms-win-crt-runtime-l1-1-0.dll`: -2 (`_errno`, `strerror`) | `api-ms-win-crt-string-l1-1-0.dll`: +1 (`strlen`)

#### `OpenCL.dll` (vs. `OpenCL.dll`) — Exports `192` -> `185`
- **Added Exports (+4)**: `clGetSVMPointerInfoKHR`, `clGetSVMSuggestedTypeIndexKHR`, `clSVMAllocWithPropertiesKHR`, `clSVMFreeWithPropertiesKHR`
- **Removed Exports (-11)**: `clCreatePerfMonitorQCOM`, `clDataExtensionQCOM`, `clEnqueueBeginPerfMonitorQCOM`, `clEnqueueEndPerfMonitorQCOM`, `clEnqueueReadPerfMonitorQCOM`, `clEnqueueXNDRangeKernelQCOM`, `clGetPerfMonitorCounterInfoQCOM`, `clGetPerfMonitorGroupInfoQCOM`, `clGetPerfMonitorInfoQCOM`, `clReleasePerfMonitorQCOM`, `clRetainPerfMonitorQCOM`
- **Function Import Deltas**: `api-ms-win-crt-string-l1-1-0.dll`: +1 (`strlen`)

#### `OpenCL_adreno.dll` (vs. `OpenCL_adreno.dll`) — Exports `7` -> `7`
- **Removed Import DLLs**: `ADVAPI32.dll`
- **Function Import Deltas**: `api-ms-win-crt-string-l1-1-0.dll`: +1 (`strlen`)

#### `qcclarm64xcompiler.dll` (vs. `qcclarm64xcompiler.dll`) — Exports `19` -> `21`
- **Added Exports (+4)**: `?cl_compiler_validate_precompiled_binary_obj_format_version@@YAHPEBD_KW4cl_compiler_target@@I@Z`, `cl_compiler_compile_il`, `cl_compiler_query_spirv_env`, `cl_get_device_cooperative_matrix_info`
- **Removed Exports (-2)**: `cl_compiler_repackage_binary`, `cl_compiler_validate_precompiled_binary_obj_format_version`
- **Added Import DLLs**: `SHELL32.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `ole32.dll`
- **Removed Import DLLs**: `USER32.dll`
- **Function Import Deltas**: `KERNEL32.dll`: +6 (`FormatMessageA`, `GetLocaleInfoEx`, `K32EnumProcessModulesEx`, `LoadLibraryW`, `LocalFree`, `RtlCaptureContext`); -87 (`CompareStringW`, `CreateDirectoryA`, `CreateDirectoryW`, `CreateHardLinkW`, `CreateThread`, `DecodePointer`, `DeleteFileA`, `DeleteFileW`, `EnumSystemLocalesW`, `ExitProcess` *(-77 more)*)

#### `qcdx11arm64xum.dll` (vs. `qcdx11arm64xum.dll`) — Exports `1` -> `1`
- **Function Import Deltas**: `KERNEL32.dll`: +2 (`InitOnceExecuteOnce`, `LoadLibraryW`)

#### `qcdx11chpeum.dll` (vs. `qcdx11chpeum.dll`) — Exports `1` -> `1`
- **Added Import DLLs**: `api-ms-win-core-libraryloader-l1-2-1.dll`
- **Function Import Deltas**: `api-ms-win-core-synch-l1-2-0.dll`: +1 (`InitOnceExecuteOnce`)

#### `qcdx11x86um.dll` (vs. `qcdx11x86um.dll`) — Exports `1` -> `1`
- **Function Import Deltas**: `KERNEL32.dll`: +2 (`InitOnceExecuteOnce`, `LoadLibraryW`)

#### `qcdx12arm64xum.dll` (vs. `qcdx12arm64xum.dll`) — Exports `1` -> `2`
- **Added Exports (+1)**: `D3D12OpenCompilerDDI`
- **Added Import DLLs**: `VERSION.dll`
- **Function Import Deltas**: `KERNEL32.dll`: +4 (`CreateSemaphoreA`, `DeleteFileW`, `HeapQueryInformation`, `ReleaseSemaphore`)

#### `qcdx12chpeum.dll` (vs. `qcdx12chpeum.dll`) — Exports `1` -> `2`
- **Added Exports (+1)**: `D3D12OpenCompilerDDI`
- **Added Import DLLs**: `api-ms-win-core-synch-ansi-l1-1-0.dll`, `api-ms-win-core-versionansi-l1-1-0.dll`, `api-ms-win-core-versionansi-l1-1-1.dll`
- **Function Import Deltas**: `api-ms-win-core-file-l1-1-0.dll`: +1 (`DeleteFileW`) | `api-ms-win-core-synch-l1-1-0.dll`: +1 (`ReleaseSemaphore`)

#### `qcdx12x86um.dll` (vs. `qcdx12x86um.dll`) — Exports `1` -> `2`
- **Added Exports (+1)**: `D3D12OpenCompilerDDI`
- **Added Import DLLs**: `VERSION.dll`
- **Function Import Deltas**: `KERNEL32.dll`: +4 (`CreateSemaphoreA`, `DeleteFileW`, `HeapQueryInformation`, `ReleaseSemaphore`)

#### `qcdxkm8480.sys` (vs. `qcdxkm8480.sys`) — Exports `0` -> `0`
- **Function Import Deltas**: `ntoskrnl.exe`: +2 (`MmAllocateContiguousMemorySpecifyCache`, `MmFreeContiguousMemory`)

#### `qcdxsdarm64x.dll` (vs. `qcdxsdarm64x.dll`) — Exports `12` -> `13`
- **Added Exports (+1)**: `metricsapi_GetCountableNameToId`

#### `qcdxsdchpe.dll` (vs. `qcdxsdchpe.dll`) — Exports `12` -> `13`
- **Added Exports (+1)**: `metricsapi_GetCountableNameToId`

#### `qcdxsdx86.dll` (vs. `qcdxsdx86.dll`) — Exports `12` -> `13`
- **Added Exports (+1)**: `_metricsapi_GetCountableNameToId@24`

#### `qcegparm64x.dll` (vs. `qcegparm64x.dll`) — Exports `3` -> `10`
- **Added Exports (+7)**: `AppProfApplyEmbeddedProfile`, `AppProfApplyFallbackEmbeddedProfile`, `AppProfApplyLateBoundAppProfile`, `AppProfApplyNonEmbeddedProfiles`, `AppProfGetFingerprintProfileCount`, `AppProfGetFingerprintProfileCountForApi`, `AppProfLookupAppByFingerprint`
- **Function Import Deltas**: `KERNEL32.dll`: -2 (`CreateFileA`, `GetModuleFileNameA`)

#### `qcegpchpe.dll` (vs. `qcegpchpe.dll`) — Exports `3` -> `10`
- **Added Exports (+7)**: `AppProfApplyEmbeddedProfile`, `AppProfApplyFallbackEmbeddedProfile`, `AppProfApplyLateBoundAppProfile`, `AppProfApplyNonEmbeddedProfiles`, `AppProfGetFingerprintProfileCount`, `AppProfGetFingerprintProfileCountForApi`, `AppProfLookupAppByFingerprint`
- **Function Import Deltas**: `api-ms-win-core-file-l1-1-0.dll`: -1 (`CreateFileA`) | `api-ms-win-core-libraryloader-l1-2-0.dll`: -1 (`GetModuleFileNameA`)

#### `qcegpx86.dll` (vs. `qcegpx86.dll`) — Exports `3` -> `10`
- **Added Exports (+7)**: `AppProfApplyEmbeddedProfile`, `AppProfApplyFallbackEmbeddedProfile`, `AppProfApplyLateBoundAppProfile`, `AppProfApplyNonEmbeddedProfiles`, `AppProfGetFingerprintProfileCount`, `AppProfGetFingerprintProfileCountForApi`, `AppProfLookupAppByFingerprint`
- **Function Import Deltas**: `KERNEL32.dll`: -2 (`CreateFileA`, `GetModuleFileNameA`)

#### `qcgpuarm64xcompilercore.DLL` (vs. `qcgpuarm64xcompilercore.dll`) — Exports `3` -> `5`
- **Added Exports (+2)**: `QCCGetLLVMVersion`, `QCCIsChipIDSupported`
- **Added Import DLLs**: `ADVAPI32.dll`, `SHELL32.dll`, `api-ms-win-crt-convert-l1-1-0.dll`, `api-ms-win-crt-environment-l1-1-0.dll`, `api-ms-win-crt-filesystem-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-locale-l1-1-0.dll`, `api-ms-win-crt-math-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `api-ms-win-crt-time-l1-1-0.dll`, `api-ms-win-crt-utility-l1-1-0.dll`, `ole32.dll`
- **Function Import Deltas**: `KERNEL32.dll`: +28 (`AcquireSRWLockShared`, `CreateDirectoryW`, `CreateFileMappingW`, `CreateProcessW`, `DuplicateHandle`, `GetCurrentThread`, `GetDriveTypeW`, `GetEnvironmentVariableW`, `GetExitCodeProcess`, `GetFinalPathNameByHandleW` *(+18 more)*); -42 (`CompareStringW`, `CreateDirectoryA`, `DeleteFileA`, `EnumSystemLocalesW`, `ExitProcess`, `FindFirstFileA`, `FindNextFileA`, `FreeEnvironmentStringsW`, `GetACP`, `GetCPInfo` *(-32 more)*)

#### `qcgpuchpecompilercore.dll` (vs. `qcgpuchpecompilercore.dll`) — Exports `3` -> `5`
- **Added Exports (+2)**: `QCCGetLLVMVersion`, `QCCIsChipIDSupported`
- **Added Import DLLs**: `ADVAPI32.dll`, `SHELL32.dll`, `api-ms-win-core-timezone-l1-1-0.dll`, `api-ms-win-crt-convert-l1-1-0.dll`, `api-ms-win-crt-environment-l1-1-0.dll`, `api-ms-win-crt-filesystem-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-locale-l1-1-0.dll`, `api-ms-win-crt-math-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `api-ms-win-crt-time-l1-1-0.dll`, `api-ms-win-crt-utility-l1-1-0.dll`, `ole32.dll`
- **Removed Import DLLs**: `api-ms-win-core-file-l1-2-2.dll`, `api-ms-win-core-heap-l1-1-0.dll`
- **Function Import Deltas**: `api-ms-win-core-console-l1-1-0.dll`: +1 (`SetConsoleCtrlHandler`); -2 (`GetConsoleOutputCP`, `ReadConsoleW`) | `api-ms-win-core-file-l1-1-0.dll`: +7 (`CreateDirectoryW`, `GetDriveTypeW`, `GetFinalPathNameByHandleW`, `GetVolumePathNameW`, `LockFileEx`, `SetFileTime`, `UnlockFileEx`); -11 (`CreateDirectoryA`, `DeleteFileA`, `FindFirstFileA`, `FindNextFileA`, `GetFileAttributesExA`, `GetFileSizeEx`, `RemoveDirectoryA`, `SetEndOfFile`, `SetFileAttributesA`, `SetFilePointerEx` *(-1 more)*) | `api-ms-win-core-handle-l1-1-0.dll`: +1 (`DuplicateHandle`) | `api-ms-win-core-libraryloader-l1-2-0.dll`: -3 (`GetModuleHandleA`, `GetModuleHandleExW`, `LoadLibraryExW`) | `api-ms-win-core-libraryloader-l1-2-1.dll`: +1 (`LoadLibraryW`) | `api-ms-win-core-localization-l1-2-0.dll`: -8 (`EnumSystemLocalesW`, `GetACP`, `GetCPInfo`, `GetLocaleInfoW`, `GetOEMCP`, `IsValidCodePage`, `IsValidLocale`, `LCMapStringW`) | `api-ms-win-core-memory-l1-1-0.dll`: +4 (`CreateFileMappingW`, `MapViewOfFile`, `UnmapViewOfFile`, `VirtualQuery`); -1 (`VirtualProtect`) | `api-ms-win-core-processenvironment-l1-1-0.dll`: +3 (`GetEnvironmentVariableW`, `SearchPathW`, `SetCurrentDirectoryW`); -7 (`FreeEnvironmentStringsW`, `GetCommandLineA`, `GetCommandLineW`, `GetCurrentDirectoryA`, `GetEnvironmentStringsW`, `SetEnvironmentVariableW`, `SetStdHandle`) | `api-ms-win-core-processthreads-l1-1-0.dll`: +3 (`CreateProcessW`, `GetCurrentThread`, `GetExitCodeProcess`); -2 (`ExitProcess`, `GetStartupInfoW`) | `api-ms-win-core-rtlsupport-l1-1-0.dll`: +1 (`RtlCaptureContext`) | `api-ms-win-core-string-l1-1-0.dll`: -2 (`CompareStringW`, `GetStringTypeW`) | `api-ms-win-core-synch-l1-1-0.dll`: +3 (`AcquireSRWLockShared`, `ReleaseSRWLockShared`, `WaitForSingleObject`) | `api-ms-win-core-sysinfo-l1-1-0.dll`: +2 (`GetSystemInfo`, `GetSystemTime`) | `api-ms-win-core-sysinfo-l1-2-0.dll`: +1 (`GetNativeSystemInfo`)

#### `qcgpux86compilercore.DLL` (vs. `qcgpux86compilercore.dll`) — Exports `3` -> `5`
- **Added Exports (+2)**: `QCCGetLLVMVersion`, `QCCIsChipIDSupported`
- **Added Import DLLs**: `ADVAPI32.dll`, `SHELL32.dll`, `api-ms-win-crt-convert-l1-1-0.dll`, `api-ms-win-crt-environment-l1-1-0.dll`, `api-ms-win-crt-filesystem-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-locale-l1-1-0.dll`, `api-ms-win-crt-math-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `api-ms-win-crt-time-l1-1-0.dll`, `api-ms-win-crt-utility-l1-1-0.dll`, `ole32.dll`
- **Function Import Deltas**: `KERNEL32.dll`: +29 (`AcquireSRWLockShared`, `CreateDirectoryW`, `CreateFileMappingW`, `CreateProcessW`, `DuplicateHandle`, `GetCurrentThread`, `GetDriveTypeW`, `GetEnvironmentVariableW`, `GetExitCodeProcess`, `GetFinalPathNameByHandleW` *(+19 more)*); -46 (`CompareStringW`, `CreateDirectoryA`, `DeleteFileA`, `EnumSystemLocalesW`, `ExitProcess`, `FindFirstFileA`, `FindNextFileA`, `FreeEnvironmentStringsW`, `GetACP`, `GetCPInfo` *(-36 more)*)

#### `qcvkarm64xcompiler.dll` (vs. `qcvkarm64xcompiler.dll`) — Exports `1` -> `3`
- **Added Exports (+2)**: `QCCGetLLVMVersion`, `QCCIsChipIDSupported`
- **Added Import DLLs**: `SHELL32.dll`, `api-ms-win-crt-convert-l1-1-0.dll`, `api-ms-win-crt-environment-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-locale-l1-1-0.dll`, `api-ms-win-crt-math-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `api-ms-win-crt-utility-l1-1-0.dll`, `ole32.dll`
- **Function Import Deltas**: `KERNEL32.dll`: +22 (`CreateFileMappingW`, `DuplicateHandle`, `FormatMessageA`, `GetCurrentDirectoryW`, `GetDriveTypeW`, `GetFileInformationByHandle`, `GetFinalPathNameByHandleW`, `GetLocaleInfoEx`, `GetNativeSystemInfo`, `GetSystemInfo` *(+12 more)*); -45 (`DeleteFileA`, `EnumSystemLocalesW`, `ExitProcess`, `FindFirstFileA`, `FindNextFileA`, `FreeEnvironmentStringsW`, `GetACP`, `GetCPInfo`, `GetCommandLineA`, `GetCommandLineW` *(-35 more)*)

#### `qcvkarm64xum.dll` (vs. `qcvkarm64xum.dll`) — Exports `344` -> `349`
- **Added Exports (+5)**: `vkCmdDecompressMemoryEXT`, `vkCmdDecompressMemoryIndirectCountEXT`, `vkGetRenderAreaGranularity2EXT`, `vkWaitForPresent2KHR`, `vkWaitForPresentKHR`
- **Function Import Deltas**: `KERNEL32.dll`: +2 (`VerSetConditionMask`, `VerifyVersionInfoW`) | `USER32.dll`: +3 (`CallNextHookEx`, `SetWindowsHookExA`, `UnhookWindowsHookEx`) | `adreno_utils.dll`: +1 (`get_device_uuid`) | `api-ms-win-crt-convert-l1-1-0.dll`: +1 (`wcstombs_s`) | `api-ms-win-crt-filesystem-l1-1-0.dll`: +1 (`_fstat64i32`) | `api-ms-win-crt-string-l1-1-0.dll`: +2 (`strlen`, `wcslen`) | `libgsluser.dll`: +14 (`gsl_get_device_drm_properties`, `gsl_get_pagesize`, `gsl_syncobj_create_external`, `gsl_syncobj_export`, `gsl_syncobj_import`, `gsl_syncobj_reset`, `gsl_syncobj_signal_from_gpu`, `gsl_syncobj_wait_from_cpu`, `gsl_timeline_create_external`, `gsl_timeline_export` *(+4 more)*); -8 (`gsl_multiple_wait_timelines`, `gsl_syncobj_create_from_shared_win32_handle`, `gsl_syncobj_external_create`, `gsl_syncobj_external_signal`, `gsl_syncobj_get_win32_shared_handle`, `gsl_syncobj_wait`, `gsl_timeline_export_shared_handle`, `gsl_timeline_signal`)

#### `vulkan-1.dll` (vs. `vulkan-1.dll`) — Exports `246` -> `265`
- **Added Exports (+19)**: `vkCmdBindDescriptorSets2`, `vkCmdBindIndexBuffer2`, `vkCmdPushConstants2`, `vkCmdPushDescriptorSet`, `vkCmdPushDescriptorSet2`, `vkCmdPushDescriptorSetWithTemplate`, `vkCmdPushDescriptorSetWithTemplate2`, `vkCmdSetLineStipple`, `vkCmdSetRenderingAttachmentLocations`, `vkCmdSetRenderingInputAttachmentIndices`, `vkCopyImageToImage`, `vkCopyImageToMemory`, `vkCopyMemoryToImage`, `vkGetDeviceImageSubresourceLayout`, `vkGetImageSubresourceLayout2`, `vkGetRenderingAreaGranularity`, `vkMapMemory2`, `vkTransitionImageLayout`, `vkUnmapMemory2`
- **Function Import Deltas**: `KERNEL32.dll`: +8 (`GetFileSize`, `GetFullPathNameA`, `InitOnceExecuteOnce`, `IsThreadAFiber`, `LoadLibraryExA`, `VerSetConditionMask`, `VerifyVersionInfoW`, `VirtualProtect`); -4 (`InitializeCriticalSectionAndSpinCount`, `LoadLibraryA`, `SetDllDirectoryA`, `SetEndOfFile`)

#### `vulkaninfo.exe` (vs. `vulkaninfo.exe`) — Exports `0` -> `0`
- **Function Import Deltas**: `KERNEL32.dll`: +4 (`IsThreadAFiber`, `VerSetConditionMask`, `VerifyVersionInfoW`, `VirtualProtect`); -1 (`InitializeCriticalSectionAndSpinCount`)

#### Unchanged Export/DLL-List `COMMON-UPDATED` PEs
- `qcdxdmlarm64x.dll`, `qcdxdmlchpe.dll`, `qcdxdmlx86.dll`: `1` export (`OpenAdapter12`), identical import DLLs and function counts (`80`/`82`/`81`).

### 8.2 `ADDED` PE & ELF64 Binaries in `qcdx8480` (Exports & Dependencies)

| Binary | Format | Exports | Imported Libraries (`PE Imports` / `ELF DT_NEEDED`) |
|---|---|---|
| `q3dtools_adreno.dll` | PE32+ ARM64X | `??0Q3DToolsBuffer@@QEAA@AEBV0@@Z`, `??0Q3DToolsBuffer@@QEAA@XZ`, `??1Q3DToolsBuffer@@UEAA@XZ`, `??4Q3DToolsBuffer@@QEAAAEAV0@AEBV0@@Z`, `??_7Q3DToolsBuffer@@6B@`, `?AppendChunk@Q3DToolsBuffer@@QEAAXPEBX_K@Z` *(+371 more; total 377)* | `libgsluser.dll`, `WS2_32.dll`, `KERNEL32.dll`, `api-ms-win-crt-convert-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll` |
| `qcclarm64xcompilercore.dll` | PE32+ ARM64X | `LoadLLC`, `LoadQCLC` | `SHELL32.dll`, `ole32.dll`, `ADVAPI32.dll`, `KERNEL32.dll`, `USER32.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-stdio-l1-1-0.dll`, `api-ms-win-crt-math-l1-1-0.dll`, `api-ms-win-crt-convert-l1-1-0.dll`, `api-ms-win-crt-locale-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll`, `api-ms-win-crt-utility-l1-1-0.dll`, `api-ms-win-crt-filesystem-l1-1-0.dll`, `api-ms-win-crt-time-l1-1-0.dll`, `api-ms-win-crt-environment-l1-1-0.dll` |
| `qchdcpumd8480.dll` | PE32+ ARM64 | `QueryHDCPDriverInterface` | `ADVAPI32.dll`, `KERNEL32.dll`, `SETUPAPI.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `qcvidencarm64xum.DLL` | PE32+ ARM64X | `DxVidCreateVideoEncoder` | `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll` |
| `qcvidencx86um.DLL` | PE32 x86 | `DxVidCreateVideoEncoder` | `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll` |
| `qcvidencarm64xmftAV18480.DLL` | PE32+ ARM64X | `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`, `DllUnregisterServer` | `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `ADVAPI32.dll`, `KERNEL32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `qcvidencarm64xmfth2648480.DLL` | PE32+ ARM64X | `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`, `DllUnregisterServer` | `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `ADVAPI32.dll`, `KERNEL32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `qcvidencarm64xmfthevc8480.DLL` | PE32+ ARM64X | `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`, `DllUnregisterServer` | `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `ADVAPI32.dll`, `KERNEL32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `qcvidencx86mftAV18480.DLL` | PE32 x86 | `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`, `DllUnregisterServer` | `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `KERNEL32.dll`, `ADVAPI32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `qcvidencx86mfth2648480.DLL` | PE32 x86 | `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`, `DllUnregisterServer` | `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `KERNEL32.dll`, `ADVAPI32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `qcvidencx86mfthevc8480.DLL` | PE32 x86 | `DllCanUnloadNow`, `DllGetClassObject`, `DllRegisterServer`, `DllUnregisterServer` | `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `KERNEL32.dll`, `ADVAPI32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`, `api-ms-win-crt-string-l1-1-0.dll` |
| `libqcdx12arm64wslum.so` | ELF64 AArch64 | 12,750 `.dynsym` C++ D3D12/A7x/A8x/Venus/RtLib symbols (e.g. `DxCompilerPlugin::Create`, `A8xRootSignature`, `VenusEncodeDevice::HwInit`) | `DT_NEEDED`: `libstdc++.so.6`, `libm.so.6`, `libgcc_s.so.1`, `libc.so.6`, `ld-linux-aarch64.so.1` (94 undef `.dynsym`) |
| `qcgpuarm64compilercore.so` | ELF64 AArch64 | 11,617 `.dynsym` symbols incl. `LoadQCC`, `LoadLLC`, `QCCGetLLVMVersion` | `DT_NEEDED`: `libpthread.so.0`, `libdl.so.2`, `libstdc++.so.6`, `libm.so.6`, `libgcc_s.so.1`, `libc.so.6`, `ld-linux-aarch64.so.1` (541 undef `.dynsym`) |

---

## 9. Xiaomi 15 (`dada` / SM8750-AB / `qcdxkm8750.sys`) Compatibility Implications

1. **Umd-vs-Kmd Version Pairing**: On Xiaomi 15 (`dada`, Adreno 830 R1, `ChipId=0x70D500`, `RevId=0xD5000014`, 39-bit SMMUv2, 12 MiB GMEM), open-source `qcdxkm8750.sys` (`32.0.8750.97`, WDDM 3.2 + HAGS) already configures `ChipIdOverride=0 -> 0x70D600` default for `32.0.181.0` UMDs and sets `HKLM\SOFTWARE\QCOM\Drivers\Dx12UMD\0xdb692cfd = 0` to disable 48-bit Glymur VA partitions on `181.0` D3D12 UMDs.
2. **Registry Keys & Compiler Pairing**: Pairing `181.0` UMDs with `qcdxkm8750.sys` requires keeping `qcdx12arm64xum.dll` + `qcgpuarm64xcompilercore.DLL` (and `qcclarm64xcompiler.dll` + `qcclarm64xcompilercore.dll` for OpenCL, `qcvkarm64xum.dll` + `qcvkarm64xcompiler.dll` for Vulkan) together in the deployment directory (`C:\Dada\M3\vulkan` or DriverStore), and `UserModeDriverCompiler` / `UserModeDriverCompilerWow` should point to `qcdx12arm64xum.dll` / `qcdx12x86um.dll`.
3. **GSL Syncobj/Timeline ABI Shift**: `libgsluser.dll` (`181.0`) replaced 16 legacy Win32-handle `gsl_syncobj_*` / `gsl_timeline_*` exports with new `gsl_syncobj_{create_external,export,import,reset,signal_from_gpu,signal_from_source,wait_from_cpu,wait_multiple_from_cpu}` APIs consumed by `CB.dll` and `qcvkarm64xum.dll` — `libgsluser.dll` MUST be upgraded atomically with `CB.dll` and `qcvkarm64xum.dll` (never mixed with `141` `libgsluser.dll`).
4. **Non-Applicable Glymur Payloads**: `qcdxkm8480.sys`, the 14 `qcdxkmbase8480*.bin` blobs (tuned for Glymur `DEV_0F36`/`DEV_0FF5` and `ZeroPageLowAddr=0x81D08000`), `qchdcpumd8480.dll`, `qcdxkmsuc8480.mbn`, `qcav1e8480.mbn` (Ved2), and `qcvss8480.mbn` (Xtensa Venus) target SC8480/Glymur silicon and are not directly loadable on SM8750-AB without KMD/firmware adaptation.
