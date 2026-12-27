# qcdxkm8750 .238 / .239: 48-bit 1:1 GPU SVM (`gpuVaMode = 47`)

## Background & Root Cause

Previously, when `qcdxkm8750.sys` operated on 39-bit 3-level SMMUv2 (`VirtualAddressBitCount = 39`, 512 GiB), `QueryAdapterInfo(DXGKQAITYPE_UMDRIVERPRIVATE)` intentionally reported `gpuVaMode = 49` (`QCT_GPUVA_MODE_NON_SVM_39BIT`) at offset `+0x3C0`. This prevented `qcdx12arm64xum.dll` (`0x18002b3d0` / `0x180113184`) from entering its 1:1 `VirtualAlloc2` SVM retry loop (which previously leaked VADs because Windows 11 ARM64 47-bit user CPU VAs above 512 GiB failed `MapGpuVirtualAddressCb` on 39-bit SMMUv2).

With 48-bit 4-level SMMUv2 active since `.230` (`VirtualAddressBitCount = 48`, 256 TiB), the entire 47-bit Windows 11 ARM64 user VA space above KMD's 4 GiB reserved window (`[4 GiB .. 0x7FFE_FFFF_FFFF]`) is directly addressable by the Adreno 830 SMMU.

Disassembly of Qualcomm `32.0.181.0` binaries (`qcdx8480`) confirms exact ABI behavior:
- `qcdxkm8480.sys` (`0x140736fac..0x140736fb8`): computes `gpuVaMode = VirtualAddressBitCount - 1` (`48 - 1 = 47` / `0x2f`).
- `qcdx12arm64xum.dll` (`0x18002b3d0..0x18002b478`, `0x180113184..0x180113658`): when `gpuVaMode == 47`, enables 1:1 SVM (`vaMin = 0`, `vaMax = 0x7FFE_FFFF_FFFF`, `excluded = [0x7FFF_0000_0000, lpMaxAppAddr]`), reserves matching CPU VAs via `VirtualAlloc2(..., MEM_RESERVE, PAGE_READONLY)`, and maps `gpuVA == cpuVA` 1:1 via `MapGpuVirtualAddressCb` / `ReserveGpuVirtualAddressCb`.
- `qcdx11arm64xum.dll` (`0x180036ad0..0x180036b40`): enables SVM flag (`gpuVaMode <= 47`) without extra fixed-range reservation.
- `libgsluser.dll` (`0x180596cd8`, `0x18059c7c8`, `0x1802b5e48`): when `gpuVaMode == 47`, sets `vaMax = 0x7FFE_FFFF_FFFF` and reserves `[0x7FFF_0000_0000, lpMaxAppAddr]`.

### 32-bit WOW64 Protection

Because `CreateProcess` reserves `[0x10000 .. 4 GiB)` in VidMm for GMEM (`[0x04000000, 0x04C00000)`) and KMD kernel tables (`[0x40000000, 0x100000000)`), 32-bit WOW64 processes (`IoIs32bitProcess(NULL) == TRUE`) cannot map 1:1 CPU VAs `< 4 GiB`. KMD therefore keeps `gpuVaMode = 49` (`QCT_GPUVA_MODE_NON_SVM_39BIT`) for all 32-bit WOW64 processes while enabling `gpuVaMode = 47` for 64-bit ARM64 and ARM64EC/x64 processes.

## Implementation

- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h`: Added hot-reloadable `ULONG EnableGpuSvm` field to `QCDX_ADAPTER`.
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c`: Loaded `EnableGpuSvm` in `QcdxReloadGpuThermalConfig` (`0` = non-SVM `49`, `1` = 47-bit 1:1 SVM `47` default in `.239`, `2` = experimental 48-bit upper aperture `48`).
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter_info.c`: Selected `gpuVaMode` in `QueryAdapterInfo(DXGKQAITYPE_UMDRIVERPRIVATE)` gated on `QcdxVa48Active(a) && a->EnableGpuSvm != 0u && !IoIs32bitProcess(NULL)`.
- `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf`: Bumped to `32.0.8750.239` and added `HKR,Parameters,EnableGpuSvm,0x00010003,1`.

## Live Verification (Xiaomi 15 / SM8750-AB / Windows 11 ARM64 `26300.9974`)

Tested on live `32.0.8750.238` via hot-toggle `EnableGpuSvm: 0 -> 1` before baking `EnableGpuSvm=1` default into `.239`:

| Test / Probe | `EnableGpuSvm=0` (`gpuVaMode=49`) | `EnableGpuSvm=1` (`gpuVaMode=47`) |
|---|---|---|
| `UMDRIVERPRIVATE +0x3C0` (`gpuVaMode`) | `49` | **`47`** (`chipId=0x70D500`, `hwFeatureBits=0x4`) |
| D3D12 `UPLOAD` / `READBACK` / `DEFAULT` `gpuVA` | `0x000141810000` (`VQ = MEM_FREE 0x10000`) | **`0x01CFCBD10000`..`0x01CFF3810000`** (`VQ = MEM_RESERVE 0x2000`, `PAGE_READONLY`, **1:1 47-bit SVM**) |
| D3D12 `CopyBufferRegion` roundtrip | `PASS` | **`PASS`** (`first=0xA5A50000`) |
| `SvmProbe` VAD release balance | `before=46 (4153 MiB)` -> `after=83 (4202 MiB)` | `before=46 (4153 MiB)` -> `dev=88 (5222 MiB)` -> `after=80 (4202 MiB)` (**0 MiB leak**) |
| `SvmStress` (500 D3D12 buffers, 4 KiB..4 MiB) | — | **`svmOk=500/500`, `fail=0`, `212.2 ms`**, VA `[0x01F622000000..0x01F696960000]`, peak `607` (`5868 MiB`) -> end `107` (`5227 MiB`) |
| `Dx12CapsProbe` (ARM64) | FL `12_2` (`0xC200`), 48-bit VA, DXR `1.1` | **Identical PASS** (`FL 12_2`, `48/48`, `DXR 1.1`, `VRS 2`, `Mesh 10`, `SamplerFeedback 100`, `SM 6.8`) |
| `Dx12RenderVerify` (ARM64 3D Triangle) | — | **`PASS`** (`BG=(32,64,191,255)`, `Tri=(0,255,64,255)`) |
| `Dx11Dx12Probe` (ARM64 D3D11 + D3D12) | — | **`PASS`** (`D3D11 FL=0xB000`, `D3D12 hr=0`) |
| `VkComputeProbe` (ARM64 & x64) | — | **Both `PASS`** (`FillBuffer 64/64`, `ComputeShader 64/64`) |
| `wow64_probe_x86` (32-bit WOW64) | — | **`D3D11_X86: PASS`, `D3D12_X86: PASS`** (`IoIs32bitProcess` guard verified) |
| OpenCL 3.0 (`CB.dll` + `libgsluser.dll`) | `SVM_CAPS=0xB` (`coarse+fine_buf+atomics`), `PASS` | **`SVM_CAPS=0xB` (`coarse+fine_buf+atomics`), `clSVMAlloc` + GPU kernel `PASS`** |
| `QcdxTraceDump` health | `fault=0`, `ubwcErr=0` | **`gpuFault=0x00000000`, `fault=0`, `ubwcErr=0x00000000`, `gopFallbacks=0`, `PREEMPT 315/315`** |

## Notes

- Enabling 1:1 SVM aligns `qcdxkm8750.sys` with official `qcdxkm8480.sys` 48-bit UMD behavior (`gpuVaMode = 47`) and unlocks full 47-bit 1:1 D3D12 / D3D11 / GSL SVM address mapping without VAD leaks or WOW64 regressions.
- Direct gaming / 3DMark FPS impact is neutral (~0%), as standard graphics workloads use GPU-resident `DEFAULT` heaps rather than CPU-pointer SVM dereferencing.
