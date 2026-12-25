# Qualcomm Adreno (`qcdx8480`) WDDM KMD ↔ UMD Private ABI Specification

**Driver Package:** Qualcomm Adreno `qcdx8480` v32.0.181.0 (ARM64 / ARM64X Windows on ARM)
**Scope:** Complete KMD ↔ UMD private WDDM ABI reverse-engineered across `qcdxkm8480.sys` (KMD), `libgsluser.dll` (GSL thunk), `qcvkarm64xum.dll` (Vulkan ICD), `qcdx12arm64xum.dll` (D3D12 UMD), and `qcdx11arm64xum.dll` (D3D11 UMD), with Adreno 830 (`0x44050001` / `0x70D500`) compatibility analysis.

> **ARM64X / Addressing Note:** All four UMDs are ARM64X PE images (`0xA64E` hybrid metadata, native ARM64 machine `0xAA64`, `ImageBase = 0x180000000`). All UMD virtual addresses (VAs) cited in this document are **native ARM64** paths (`0x180000000`-based), never x64/EC thunks. `qcdxkm8480.sys` is a native ARM64 kernel driver (`ImageBase = 0x140000000`).

---

## 1. Analyzed Artifacts & Entry Points

| Binary | Role | Machine / ImageBase | SHA-256 | Key Entry Points (Native ARM64 VA) |
|---|---|---|---|---|
| `qcdxkm8480.sys` | WDDM 3.x KMD | ARM64 (`0x140000000`) | `53b2aa3db16fd53874809caaeb4c6a140b705f3173cd63710dd37781db4bb588` | `DriverEntry = 0x140224380` -> `sub_140015D70` |
| `libgsluser.dll` | GSL WDDM thunk (`gdi32.dll` `D3DKMT*`) | ARM64X (`0x180000000`) | `ab22be99c8dfeb0862d5703cac1882b26062d7a85d64b8b649d8ae489a388241` | `ioctl_win_on_arm_query_adapter_info` (`0x1802B5990`), `conv_revid_to_chipid` (`0x1802B0838`) |
| `qcvkarm64xum.dll` | Vulkan UMD ICD | ARM64X (`0x180000000`) | `8fd972d0731fda81104e2bad9ed6fbc657066939bb7080418589f94817f6e32e` | `vk_*` exports; GSL table `sub_18011E4D8` |
| `qcdx12arm64xum.dll` | Direct3D 12 UMD | ARM64X (`0x180000000`) | `5f29375e057e4acae3e24f99f72613cad46dc8e84294f56ca72e3557d2ef465d` | `OpenAdapter12 = 0x180013BD0` |
| `qcdx11arm64xum.dll` | Direct3D 11 UMD | ARM64X (`0x180000000`) | `dde38bcf814bb983c0e7e2ea3866097087af550d9894d6102affd8a0665c3af0` | `OpenAdapter10_2 = 0x180014C70` |

### 1.1 `qcdxkm8480.sys` `DRIVER_INITIALIZATION_DATA` & HWL Table

`sub_140015D70` (`0x140015D70`) fills a `0x11008` (`69640`)-byte `DRIVER_INITIALIZATION_DATA` struct and registers it via `DxgkInitialize` (`sub_140224CB8` at `0x140016D44`):

| WDDM DDI | Native ARM64 VA | Evidence / Sub-dispatcher |
|---|---|---|
| `DxgkDdiQueryAdapterInfo` | `0x140736BC0` | Cases `0, 1, 5, 6, 7, 9..11, 13..17, 19, 20, 23..27, 29, 34, 37` |
| `DxgkDdiEscape` | `0x14073A7B0` | Top nibble dispatch: Miniport (`0x1407433E8`), GfxLib (`0x1407551F0`), DispLib |
| `DxgkDdiCreateAllocation` | `0x1406F3B00` | `QCTALLOCATIONINFO` (`304 + 76*(n-1)` bytes) |
| `DxgkDdiGetStandardAllocationDriverData` | `0x1406F6110` | Returns `304`-byte private driver data for SharedPrimary/Shadow/Staging/GDI |
| `DxgkDdiOpenAllocation` | `0x1406F6FA0` | Opens shared `QCTALLOCATIONINFO` |
| `DxgkDdiCreateContext` | `0x1407094C0` | Dispatches engines `0..7`; parses `64`-byte `PrivateDriverData` |
| `DxgkDdiCreateHwContext` | `0x140746210` | Copies `16`-byte private data + `Flags & 1` when `Flags & 8` |
| `DxgkDdiCreateHwQueue` | `0x1407462D0` -> `sub_140754E20` | Allocates `184`-byte HW queue object |
| `DxgkDdiSubmitCommand` | `0x140018220` | Non-virtual DMA + optional `32`-byte header + IB1 chaining |
| `DxgkDdiSubmitCommandVirtual` | `0x140744500` | `0xCCAABBEE` TLV envelope -> `0xFADCAB02` -> `A8xHwlDeviceSubmitCommandsVirtual` (`0x140042A50`) |
| `DxgkDdiSubmitCommandToHwQueue` | `0x14001A7A0` -> `sub_14001CC70` -> `sub_140044AF0` | `A8xHwlDeviceSubmitCommandToHwQueue` (`0x140044AF0`); writes `0x15CA1AB1E` descriptor + `0xCCCC0001` IB1s |
| `DxgkDdiPreemptCommand` | `0x14001CED0` | Ring preemption tracking |
| `DxgkDdiRender` | `0x14073B3A0` | Magic `0x13579024`, footer `0x86420135`, patch `0xEEEEEEEE` |
| `DxgkDdiPatch` | `0x140739390` | DMA buffer patching |

`GfxLib__AddEngine` (`sub_14075C400`, `0x14075C400`) probes `off_1402D80C8` (3 HWL descriptors):
- `Hwl[0]`: `"Adreno6X"`, init `0x14076AB70`
- `Hwl[1]`: `"Adreno7X"`, init `0x14077AC30`
- `Hwl[2]`: `"Adreno8X"`, init `0x140790070` -> `A8xHwlDeviceStart` (`0x140785320`) -> `A8xHwlDeviceGetChipInfo` (`0x1407847E8`)

---

## 2. Vulkan UMD (`qcvkarm64xum.dll` → `libgsluser.dll` → `gdi32.dll` `D3DKMT*`) Call Chain

Unlike D3D11/D3D12 (which invoke runtime `pfn*Cb` tables), `qcvkarm64xum.dll` imports **65 GSL functions** directly from `libgsluser.dll` (IAT entries include `gsl_library_open`, `gsl_device_open`, `gsl_device_getinfo_ext`, `gsl_context_create`, `gsl_memory_alloc_pure_64`, `gsl_memory_phys_alloc_pure`, `gsl_memory_virt_alloc_pure`, `gsl_memory_bind`, `gsl_memory_bind_sync`, `gsl_memory_mmap`, `gsl_command_issueib_sync`, `gsl_command_issueib_timeline_sync`, `gsl_syncobj_*`, `gsl_timeline_*`).

1. **`qcvkarm64xum.dll` GSL table binding (`sub_18011E4D8`, `0x18011E4D8`)**:
   Called from `sub_180074140` / `sub_180074268`, populates a 72-slot function-pointer table at `VkDevice + 568` (`0x238`) backed by `libgsluser.dll` exports. When `*(VkDevice + 8492) == 7` (Adreno Family 7), `qcvkarm64xum.dll` selects vtable `off_1811D3A18`. Chip ID checks inside `sub_18010F6A8` explicitly match `0x70D500` at `0x180110C94` (Adreno 830).
2. **`libgsluser.dll` WDDM thunk initialization (`initialize_function_pointers`)**:
   Dynamically resolves **35 `D3DKMT*` entry points** from `gdi32.dll` (`D3DKMTOpenAdapterFromLuid` / `D3DKMTOpenAdapterFromHdc`, `D3DKMTQueryAdapterInfo`, `D3DKMTCreateDevice`, `D3DKMTCreateContextVirtual`, `D3DKMTDestroyContext`, `D3DKMTCreateHwQueue`, `D3DKMTSubmitCommand`, `D3DKMTSubmitCommandToHwQueue`, `D3DKMTEscape`, `D3DKMTCreateAllocation2`, `D3DKMTCreatePagingQueue`, `D3DKMTReserveGpuVirtualAddress`, `D3DKMTMapGpuVirtualAddress`, `D3DKMTFreeGpuVirtualAddress`, `D3DKMTMakeResident`, `D3DKMTEvict`, `D3DKMTLock2`, `D3DKMTUnlock2`, `D3DKMTCreateSynchronizationObject2`, `D3DKMTSignalSynchronizationObjectFromGpu2`, `D3DKMTWaitForSynchronizationObjectFromGpu`, `D3DKMTWaitForSynchronizationObjectFromCpu`, `D3DKMTUpdateGpuVirtualAddress`).
   All GSL IOCTLs route through `ioctl_win_on_arm_*` vtable (`off_180681340`).
3. **Vulkan Memory & Command Submission Flow**:
   - **Device open**: `gsl_library_open` -> `D3DKMTOpenAdapterFrom*` -> `D3DKMTQueryAdapterInfo(KMTQAITYPE_UMDRIVERPRIVATE, 0x730)` -> `D3DKMTCreateDevice` -> `D3DKMTCreatePagingQueue` (`D3DDDI_PAGINGQUEUE_PRIORITY_NORMAL`) -> `D3DKMTReserveGpuVirtualAddress` (if 48-bit / `gpuVaMode` configured).
   - **Context creation**: `gsl_context_create` -> `D3DKMTCreateContextVirtual` with `64`-byte `PrivateDriverData` (`VirtualContext` flag `bit 0 = 1`, `UmdApiType = 5` Vulkan/GSL), plus `D3DKMTCreateSynchronizationObject2` (`D3DDDI_MONITORED_FENCE` / `D3DDDI_NATIVEFENCE`) and optionally `D3DKMTCreateHwQueue`.
   - **Buffer / Image allocation**: `qcvkarm64xum.dll` builds `QCTALLOCATIONINFO` in `sub_18014E168` (`228 + 76 * numPlanes`, setting `Size = 304`, `ApiCacheMode = 3` at `+0xA0`) and `sub_18014E810` (`304` bytes), passing it through `gsl_memory_alloc_pure_64` / `gsl_memory_phys_alloc_pure` -> `D3DKMTCreateAllocation2` -> `D3DKMTMapGpuVirtualAddress` -> `D3DKMTMakeResident` (with `D3DKMTLock2` / `D3DKMTUnlock2` for host-visible mappings).
   - **Command submission**: `gsl_command_issueib_sync` / `gsl_command_issueib_timeline_sync` packages IB1 GPUVAs + DWORD counts + wait/signal monitored fences into `0xCCAABBEE` + `0xFADCAB02` + `0xCCCC0001` (or `D3DKMTSubmitCommandToHwQueue` when HW scheduling is active), invoking `D3DKMTSubmitCommand`.

---

## 3. `DXGKQAITYPE_UMDRIVERPRIVATE` (`0x730` = 1840 Bytes)

**KMD Handler:** `DxKmDdiQueryAdapterInfo` (`qcdxkm8480.sys` `0x140736BC0`, `case 0`).
If `PrivateDriverDataSize == 400` (`0x190`), KMD writes an MPO capabilities struct (`+0x00 = 1`, `+0x04 = 0x16`, `+0x08 = 4`, `+0x0C = 0x3F`, rest zeroed; `0x140737590..0x1407375C0`) and returns `STATUS_SUCCESS`. For normal adapter initialization, **all UMDs require `PrivateDriverDataSize == 1840` (`0x730`)**.

### 3.1 Complete `qct_umdriverprivate_t` Layout (1840 Bytes)

| Offset | Hex | Type | Field | KMD Source (`0x140736BC0`) | UMD Consumers |
|---|---|---|---|---|---|
| `0` | `+0x000` | `uint32_t` | `size` | Input/checked `== 1840` (`0x730`) | `libgsluser`, `qcdx12` (`OpenAdapter12 + 376`), `qcdx11` (`OpenAdapter10_2 + 128`) |
| `4` | `+0x004` | `uint32_t` | `abiMajor` | `4` (`0x140736c40`) | Hard-validated `== 4` by `libgsluser`, `qcdx12` (`0x180013d04`), `qcdx11` (`0x180014df4`) |
| `8` | `+0x008` | `uint32_t` | `abiMinor` | `0x3F` (`63`, `0x140736c40`) | Checked `== 63` (ETW warn if mismatch); `qcdx12` checks `>= 0x39` for AQE (`0x180074054`) |
| `12` | `+0x00C` | `qct_umdriverprivate_engine_t[8]` | `engines[8]` | Loop `i=0..7`, stride `48` bytes (`384` B total) | Engine 0 (`3D`) read by all UMDs |
| `↳ +0x00` | — | `uint32_t` | `chipFamily` | `*(a1+2132+1968*i - 4)` -> `7` on A8x (`3,6` default `1`) | `qcdx12` (`a1[97]`, `==6` or `7..8`), `qcdx11` (`*(v2+140)`), `qcvk` (`*(Device+8492)==7`) |
| `↳ +0x04` | — | `uint32_t` | `chipId` | `*(a1+2132+1968*i)` -> e.g. `0x70D700` (`0x70D500` on 830); `3,6` default `2` | `qcdx12` (`0x1800b7c04`), `qcdx11`, `qcvk` (`0x180110C94` checks `0x70D500`) |
| `↳ +0x08` | — | `uint32_t` | `chipRevId` | `*(a1+2136+1968*i)`: Qualcomm internal `rev_id` (e.g. `0xD7000114`, NOT GSL `chip_id` `0x44050001`; `3,6` default `0x20050000`) | `qcdx12` (`a1[99]`, masks `& 0x3FFFFFFF` when `family == 5`), `libgsluser` (`0x1802B6FDC` -> `conv_revid_to_chipid` `0x1802B0838`) |
| `↳ +0x0C` | — | `uint32_t` | `engineFlags` | `bit 0`: HwQueue/HwSched (`v7+8140`), `bit 1`: `v7+8144`, `bit 2`: `v7+8148` | `libgsluser`, `qcdx12` (`bit 0` -> HW scheduling) |
| `↳ +0x10` | — | `uint8_t[32]` | `reservedEngine[32]` | Zeroed | Reserved (total `48` B per engine) |
| `396` | `+0x18C` | `uint32_t` | `adapterStructVersion` | `1` (`0x140736c48`) | — |
| `400` | `+0x190` | `uint32_t` | `gmemSizeBytes` | `*(v7+1024)` (`0xC00000` = 12 MiB on Adreno 830) | `libgsluser` (`gsl_devinfo_ext` / `gmem_sizebytes`) |
| `404` | `+0x194` | `uint32_t` | `systemMemSizeMb` | `(uint32_t)*(a1+17416)` (`0x140736e40`) | `libgsluser` |
| `408` | `+0x198` | `uint32_t` | `activeEngineMask` | `\|= (1 << i)` for each populated engine (`0x140736c7c`) | Engine presence bitmask |
| `412` | `+0x19C` | `uint16_t` | `chipRevLow` | `*(uint16_t*)(v7+1040)` (`0x140736e8c`) | `libgsluser` (`gsl_devinfo_ext + 56`) |
| `414` | `+0x19E` | `uint16_t` | `reserved_19e` | `0` | Padding |
| `416` | `+0x1A0` | `uint8_t[372]` | `videoAdapterInfo[372]` | `sub_14007B148` + `VidLib2__QueryAdapterInfo` (`+0x1A0..+0x313`) | Video UMD |
| `788` | `+0x314` | `uint32_t` | `videoTrailingZero` | `0` (`*(v9+788) = 0`) | Video UMD |
| `792` | `+0x318` | `uint32_t` | `displayCaps` | `bit 0`: MPO/Display controller cap (`0x140737358`) | Display / DXGI |
| `796` | `+0x31C` | `uint8_t[60]` | `reserved_31c[60]` | `0` | Reserved |
| `856` | `+0x358` | `uint32_t` | `gmemBaseAddr` | `*(v7+4188)` (`0x140736df4`) | `libgsluser` |
| `860` | `+0x35C` | `uint32_t` | `cuSimdInfo` | `*(v7+4184)` (`0x140736dec`) | `libgsluser` reads `& 0x7F` / `>> 11` |
| `864` | `+0x360` | `uint32_t` | `memCfgCaps` | `*(v7+4192)` (`0x140736e08`) | `libgsluser` |
| `868` | `+0x364` | `uint32_t` | `gmemFlags` | `\|= 0x11` (`0x140736e00`, `0x140736fa8`) | `libgsluser` |
| `872` | `+0x368` | `uint8_t[20]` | `hwProductInfo[20]` | `16` B at `a1+20592` + `4` B at `a1+20608` (`0x140736e20`) | Adapter identification |
| `892` | `+0x37C` | `uint32_t` | `simdConfig` | `*(v7+1052)` (`0x140736e9c`) | `libgsluser` |
| `896` | `+0x380` | `uint32_t` | `shaderCoreMask` | `*(v7+1056)` (`0x140736ea4`) | `libgsluser` reads `& 0xFFF` |
| `900` | `+0x384` | `uint32_t` | `gpuRegBase` | `*(v7+4528)` (`0x140736dc8`) | Register/MMIO metadata |
| `904` | `+0x388` | `uint32_t` | `highestBankBit` | `*(v7+1060)` (`0x140736eac`) | UBWC / tiling config |
| `908` | `+0x38C` | `uint32_t` | `gpuMaxFreqKhz` | `freqHz / 1000` (`0x140736f48`) | `libgsluser`, Vulkan properties |
| `912` | `+0x390` | `uint32_t` | `numShaderPipes` | `*(v7+1064)` (`0x140736f9c`) | UMD shader limits |
| `916` | `+0x394` | `uint32_t` | `timerCaps` | `\|= 3` (`0x140736f94`) | Timestamp support |
| `920` | `+0x398` | `uint32_t` | `qpcFreqKhz` | `qpcFreq / 1000` (`0x140736f70`) | Timestamp calibration |
| `924` | `+0x39C` | `uint32_t` | `alwaysOnTimerKhz` | `sub_14000BEC0(...) / 1000` (`0x140736f88`) | Always-on timer |
| `928` | `+0x3A0` | `uint32_t` | `ucodeVersionCaps` | `*(v7+1088)` (`0x140736eb4`) | Microcode capabilities |
| `932` | `+0x3A4` | `uint32_t` | `reserved_3a4` | `0` | Alignment pad |
| `936` | `+0x3A8` | `uint64_t` | `gpuVaBase` | `*(a1+20584)` (`0x140736e2c`) | GPU VA allocator base |
| `944` | `+0x3B0` | `uint32_t` | `gpuVaApertureInfoLo` | `*(a1+17456)` low DWORD (`0x140736e78`) | Copied with `+0x3B4` as `uint64_t` into `gsl_devinfo_ext + 80` (`libgsluser` `0x1802B7040` / `0x18059DBB4`) |
| `948` | `+0x3B4` | `uint32_t` | `gpuVaApertureInfoHi` | `*(a1+17456)` high DWORD (`0x140736e84`) | `libgsluser` (`gsl_devinfo_ext + 84`) |
| `952` | `+0x3B8` | `uint64_t` | `gpuVaRangeSize` | `*(a1+17464)` (`0x140736e50`) | `libgsluser` |
| `960` | `+0x3C0` | `uint32_t` | `gpuVaMode` | `*(uint8_t*)(v5+2685) - 1` (`0x140736fb8`, ACPI IORT max VA bit width minus 1: `47`, `48`, `2`, or `0`; cf. `0x14072E43C`, `0x140751970..C88`) | `libgsluser` (`0x1802B5CAC`, `0x1802B5E4C`, `0x1805974C0`) VA range & `VirtualAlloc` reservation |
| `964` | `+0x3C4` | `uint32_t` | `hwFeatureBits` | Bits `0..2` from `*(v7+1096)` (`0x140736ef4..0x140736f24`) | `qcdx12` checks `bit 2` (`& 4`) at `0x1800b7c6c` |
| `968` | `+0x3C8` | `uint32_t` | `smmuCaps` | `*(v7+1104)` (`0x140736dd0`) | IOMMU/SMMU capabilities |
| `972` | `+0x3CC` | `uint32_t` | `preemptionCaps` | `*(v7+1092)` (`0x140736e94`) | Context preemption level |
| `976` | `+0x3D0` | `uint8_t[92]` | `reserved_3d0[92]` | `0` | Reserved |
| `1068` | `+0x42C` | `uint32_t` | `secureMemSize` | `*(v7+3896)` (`0x140737374`) | `libgsluser` |
| `1072` | `+0x430` | `uint32_t` | `secureMemParam0` | `*(a1+1416)` (`0x14073737c`) | `libgsluser` |
| `1076` | `+0x434` | `uint32_t` | `secureMemParam1` | `*(a1+1420)` (`0x140737384`) | `libgsluser` |
| `1080` | `+0x438` | `uint32_t` | `secureMemFlags` | `bit 0 = 1`, `bit 1 = secureMemEnabled`, `bit 2` (`0x14073738c..0x1407373d4`) | `libgsluser` checks `bit 1` |
| `1084` | `+0x43C` | `uint32_t` | `secureMemAddrLo` | Low 32 bits of `*(uint64_t*)(v9+1084)` (`0x1407373e4`) | `libgsluser` (unaligned 64-bit split) |
| `1088` | `+0x440` | `uint32_t` | `secureMemAddrHi` | High 32 bits of `*(uint64_t*)(v9+1084)` | `libgsluser` |
| `1092` | `+0x444` | `uint8_t[32]` | `reserved_444[32]` | `0` | Reserved |
| `1124` | `+0x464` | `uint32_t` | `wddmCaps0` | `bit 0`: `a2[9] & 1`, `bit 1`: `*(a1+1620) != 0` (`0x140737404..0x14073743c`) | Scheduling/display flags |
| `1128` | `+0x468` | `uint32_t` | `wddmCaps1` | `(a2[9] & 2) ? 2 : 1` when `a2[9] & 1` (`0x14073742c`) | — |
| `1132` | `+0x46C` | `uint8_t[320]` | `reserved_46c[320]` | `0` | Reserved |
| `1452` | `+0x5AC` | `uint32_t` | `featureFlags` | `0x645F` base \| bit 7 \| bit 8 \| bit 9 \| bit 11 \| bit 12 \| bit 15 \| bit 17 (`*(v7+6824) != 1`) \| bit 18 (`0x140736d28..0x140736ee0`) | `libgsluser` (`&0x20`, `&0x800`, `&0x1000`, `&0x8000`), `qcdx12` (`&0x1000`, `&0x20000`) |
| `1456` | `+0x5B0` | `uint32_t` | `wddmVersion` | `*(a1+1592)` (`290` / `320`, `0x140736dd8`) | WDDM version tag |
| `1460` | `+0x5B4` | `uint8_t[100]` | `reserved_5b4[100]` | `0` | Reserved |
| `1560` | `+0x618` | `uint32_t` | `extraFlags` | `&= ~1u` (`0x140736de4`) | Extra feature mask |
| `1564` | `+0x61C` | `uint8_t[16]` | `reserved_61c[16]` | `0` | Reserved |
| `1580` | `+0x62C` | `char[260]` | `registryPathAnsi[260]` | Stripped `\\REGISTRY\\MACHINE\\` prefix via `RtlUnicodeStringToAnsiString` (`0x14073744c..0x140737530`) | `qcdx12`, `qcdx11`, `libgsluser` |

### 3.2 Adreno 830 Required Values & Validation Checks

- **UMD Validation:**
  - `libgsluser.dll` (`0x1802B5BD0` / `0x1805973E0`), `qcdx12arm64xum.dll` (`0x180013d04`), and `qcdx11arm64xum.dll` (`0x180014df4`) **hard-fail** if `abiMajor != 4`.
  - All three check `abiMinor == 0x3F` (`63`) and emit ETW traces on mismatch; `qcdx12arm64xum.dll` (`0x180074054`) additionally gates AQE submission flags on `(abiMajor > 4) || (abiMajor == 4 && abiMinor >= 0x39)`.
  - `engines[0].chipFamily == 7` selects the Family 7 / A8x hardware backend in `qcvkarm64xum.dll` (`*(Device+8492) == 7`), `qcdx12arm64xum.dll` (`sub_180018BF0` line 113 `v2 - 7 <= 1` -> `sub_1800B7AB8`), and `qcdx11arm64xum.dll` (`OpenAdapter10_2` line 208 `(v11 - 7) <= 1` -> `off_180D1B1F8`).
  - **`gpuVaMode` (`+0x3C0`) handling in `libgsluser.dll` (`0x1802B5CAC..0x1802B5E8C` / `0x1805974C0`):**
    - `gpuVaMode == 47`: sets `vaMax = 0x7FFEFFFFFFFF` (`> 39`-bit user VA) and calls `VirtualAlloc(0x7FFF00000000, ..., MEM_RESERVE, PAGE_READONLY)` — **fails on 39-bit ARM64 Windows user VA**.
    - `gpuVaMode == 48`: sets `[0x800000000000, 0xFFFEFFFFFFFF]` (48-bit SVM upper aperture).
    - `gpuVaMode == 0`: sets `vaMin = 0x160000000`, `vaMax = SystemInfo.lpMaximumApplicationAddress` (safe on 39-bit user VA) and calls `VirtualAlloc(0x140000000, 0x20000000, MEM_RESERVE, PAGE_READONLY)`.
    - `gpuVaMode == 2` (or any value other than `0`, `47`, `48`): skips the `VirtualAlloc` reservation at `0x1802B5E4C..0x1802B5E8C` and sets `vaMin = 0x160000000`, `vaMax = SystemInfo.lpMaximumApplicationAddress` (note: under x64/47-bit processes `lpMaximumApplicationAddress == 0x7FFEFFFFFFFF`, whereas on 39-bit ARM64 user VA it stays within 39-bit bounds). For 39-bit Windows ARM64 guests, `gpuVaMode == 0` (or `2`) avoids the out-of-range `0x7FFF00000000` `VirtualAlloc`.
  - **`engines[0].chipRevId` (`+0x014`) vs GSL `chip_id` (`0x44050001`):**
    - `UMDRIVERPRIVATE.engines[0].chipRevId` (`+0x014`) holds a Qualcomm internal **`rev_id`** code, **NOT** a GSL `chip_id` (`0x44050001`). `libgsluser.dll` copies `+0x014` into `dword_18074C154`, and `ioctl_win_on_arm_device_getfeatures` (`0x1802B6F90` / `0x18059DB00`) calls `conv_revid_to_chipid` (`0x1802B0838` ARM64 / `0x180596D58` EC) to populate `gsl_devinfo_ext.chip_id` (`+0x10`).
    - Passing `0x44050001` at `+0x014` causes `conv_revid_to_chipid` to fail (`"Unsupported rev_id = 1141178369"`), returning `chip_id = 0` and zeroing device feature flags!
    - Complete `qcdx8480` `libgsluser.dll` `conv_revid_to_chipid` (`0x1802B0838`) A6x/A7x/A8x `rev_id -> gsl_chip_id` mapping:
      - `0x0100010A..0x0500080A` -> `0x50010010..0x50050080` (A5x); `0x027B000A` -> `0x06030500`; `0x02B2000A` -> `0x06090000`
      - `0xC312000A` -> `0x43030C00`; `0xC314000A` -> `0x43030E00`; `0xC512000A` -> `0x43050C00`; `0xC5120014` -> `0x43050C01` (A7x)
      - `0xD310010A` -> `0x44030A10`; `0xD310020A` -> `0x44030A20`; `0xD420020A` -> `0x44041420`; `0xD420030A` -> `0x44041430`
      - `0xD600010A..0xD600030A` -> `0x44060010..0x44060030`; `0xD603020A` -> `0x44060320`; `0xD603030A` -> `0x44060330` (Adreno 8440)
      - `0xD700010A` -> `0x44070010`; `0xD7000114` -> `0x44070011`; `0xD700020A` -> `0x44070020`; `0xD7000214` -> `0x44070021`; `0xD700030A` -> `0x44070030`; `0xD7000314` -> `0x44070031`; `0xD700040A` -> `0x44070040`; `0xD7000414` -> `0x44070041` (Adreno 8480)
    - **Note:** `qcdx8480`'s `libgsluser.dll` omits `0xD500000A`/`0xD5000014` (Adreno 830's `0x44050000`/`0x44050001`), whereas `qcvkarm64xum.dll` (`0x180110270`) explicitly maps `gsl_chip_id = 0x44050001` (`1141178369`) -> `chipFamily = 7, chipId = 0x70D500, rev_id = 0xD5000014`. On `qcdx8480` `libgsluser.dll`, `engines[0].chipRevId` must be a `rev_id` present in `conv_revid_to_chipid` (e.g. `0xD7000114` or `0xD310010A` for `qcdx8480` `libgsluser.dll`, or an Adreno 830 `libgsluser.dll` carrying `0xD5000014 -> 0x44050001`), while `engines[0].chipId = 0x70D500`, `gmemSizeBytes = 0xC00000` (`12 MiB`), and `hwFeatureBits |= 0x4` (`0x1800B7C6C`).

---

## 4. Other `D3DKMTQueryAdapterInfo` (`DXGKQAITYPE_*`) Queries

Inspected in `qcdxkm8480.sys` `DxKmDdiQueryAdapterInfo` (`0x140736BC0`) and UMDs:

| `DXGK_QUERYADAPTERINFOTYPE` | Value | KMD Behavior (`0x140736BC0`) | UMD Callers |
|---|---|---|---|
| `DXGKQAITYPE_UMDRIVERPRIVATE` | `0` | Writes `1840`-byte `qct_umdriverprivate_t` (or `400`-byte MPO caps) | `libgsluser`, `qcdx12`, `qcdx11` |
| `DXGKQAITYPE_DRIVERCAPS` | `1` | Populates `DXGK_DRIVERCAPS` (VirtualAddress, Scheduling, Preemption, PageFlip, GPUVA bit counts) | WDDM / `dxgkrnl` / UMDs |
| `DXGKQAITYPE_QUERYSEGMENT` / `QUERYSEGMENT3` / `QUERYSEGMENT4` | `5, 7, 15` | Reports aperture & local memory segments, `PagedPool`/contiguous/secure segments | `dxgkrnl` / `libgsluser` (`gsl_memory_*`) |
| `DXGKQAITYPE_NUMA_CAPS` / `ADAPTER_PERFDATA` / `ADAPTER_PERFDATACAPS` / `GPUVERSION` | `6, 24, 25, 26` | Returns GPU engine/thermal/freq perf data & version strings (`L"Adreno..."`) | `dxgkrnl` / DX12 / `libgsluser` (`KMTQAITYPE_ADAPTERPERFDATA` etc.) |
| `DXGKQAITYPE_DISPLAYCAPS` / `DISPLAY_DRIVERCAPS_EXTENSION` | `17, 34` | Display / MPO caps | `dxgkrnl` / Display |
| `DXGKQAITYPE_QUERYREGISTRY` | `19` | Registry pass-through | `dxgkrnl` |
| `DXGKQAITYPE_PHYSICALADAPTERCAPS` / `PAGINGQUEUE` / `INTEGRATED_DISPLAY_DESCRIPTOR` / `NODEPERFDATA` / `HYBRID_DLIST` / `HARDWARE_SCHEDULING` / `FRAMEBUFFER_SAVE_INFO` | `9, 10, 11, 13, 14, 16, 20, 23, 27, 29, 37` | Virtual GPUVA cap (`47`/`48`-bit), `DXGK_NODEMETADATA`, HW scheduling caps (`case 27` / `29`), WDDM 3.x native fence (`case 37`) | `dxgkrnl`, `qcdx12` (`OpenAdapter12`), `qcdx11` (`OpenAdapter10_2`), `libgsluser` |
| `KMTQAITYPE_ADAPTERTYPE` | `15` (`0x0F`) | Handled by `dxgkrnl` (bit 0 `RenderSupported` required) | `libgsluser` (`0x1802B5BF4..0x1802B5C38`) |
| `KMTQAITYPE_PHYSICALADAPTERDEVICEIDS` | `31` (`0x1F`) | Handled by `dxgkrnl` from PnP IDs; `libgsluser` requires **`DeviceIds.VendorID == 0x4D4F4351` (`"QCOM"`, `1297040209`)** | `libgsluser` (`0x1802B5B30..0x1802B5B5C`) |

---

## 5. `DxgkDdiEscape` Envelope & Complete Control Code Catalog

**KMD Entry:** `DxKmDdiEscape` (`0x14073A7B0`) validates `pEscape != NULL`, `pEscape->hDevice != NULL` (or adapter context), `PrivateDriverDataSize >= 0x40` (`64` bytes), and `pPrivateDriverData != NULL`, then switches directly on `escapeCode >> 28` (`+0x0C`) **without** gating on `hdr->headerSize == 0x40` or `hdr->version == 3` in the top-level dispatcher (UMDs always populate `headerSize = 0x40`, `version = 3`, `clientId = 0x0A`):

### 5.1 Escape Header (`qct_escape_header_t`, `64` bytes)

| Offset | Type | Field | Description |
|---|---|---|---|
| `+0x00` | `uint32_t` | `headerSize` | Must be `0x40` (`64`) |
| `+0x04` | `uint32_t` | `version` | Must be `3` |
| `+0x08` | `uint32_t` | `clientId` | Caller ID (`0x0A` in `libgsluser` and `qcdx12` `sub_180113AE8`) |
| `+0x0C` | `uint32_t` | `escapeCode` | `(target << 28) \| (engineIdx << 24) \| opcode` |
| `+0x10` | `uint32_t` | `subCommand` | Sub-opcode / flags (`0` when unused) |
| `+0x14` | `uint32_t` | `status` | Output status: `0` = success, `1` = invalid size/param, `2..5` = error |
| `+0x18..+0x3F` | `uint8_t[40]` | `reserved[40]` | Zeroed padding to `64` bytes |

### 5.2 Escape Code Catalog

#### Target `0x0` — Miniport (`sub_1407433E8` at `0x1407433E8` & `OPMEscape` `sub_1407497C8`)

| Code | Name | Total Buf Size | Payload / Behavior |
|---|---|---|---|
| `0x00000003` | `QCT_ESCAPE_MINIPORT_RESERVED_3` | — | Returns unsupported (`status = 1`) |
| `0x00000008` | `QCT_ESCAPE_GET_SUPPORTED_ESC` | `272` (`0x110`) | Queries supported escape bitmap / query code (`+0x40`..`+0x10F`) |
| `0x00000009` | `QCT_ESCAPE_OPM_CREATE` | `208` (`0xD0`) | Output Protection Manager (`OPMEscape`) |
| `0x0000000A` | `QCT_ESCAPE_OPM_CONFIGURE` | `136` (`0x88`) | Output Protection Manager |
| `0x0000000B` | `QCT_ESCAPE_OPM_GET_INFO` | `1224` (`0x4C8`) | Output Protection Manager |
| `0x0000000C` | `QCT_ESCAPE_PRESENTINFO2` | `1252` (`0x4E4`) | Present info query/update |
| `0x0000000D` | `QCT_ESCAPE_GET_ENGINE_VA_RESERVATION` | `528` (`0x210`) | KMD (`0x140743a80`) checks `total == 528`, `+0x40` `inSize == 384`, `+0x1C8` `outSize == 64`; `qcdx12` (`0x180113AE8`) passes `+0x48` `u64 sharedAllocHandle`, `+0x50` `u32 allocHint` (`2`), `+0x58` embedded `QCTALLOCATIONINFO` (`304` B), checks `+0x1D0` `u32 outStatus == 2`, reads `+0x1E0` `u64 gpuVa` |
| `0x0000000E` | `QCT_ESCAPE_GET_SECUREMEM_IN_USE` | `96` (`0x60`) | Checks `+0x40 >= 8`, `+0x4C >= 0x10`; returns `u32 status` at `+0x50` and `u64 secureMemInUse` at `+0x58` |

#### Target `0x1` — Engine `N = (code >> 24) & 0xF` (`N < 8`; Engine 0 = `GfxLib__Escape`, `0x1407551F0`)

| Code | Name | Behavior (`0x1407551F0` & `0x140757630`) |
|---|---|---|
| `0x10000000` | `QCT_ESCAPE_GFX_NULL_0` | Supported probe / no-op (`0x1407551F0`) |
| `0x10000001` | `QCT_ESCAPE_GFX_NULL_1` | Supported probe |
| `0x10000002` | `QCT_ESCAPE_PERFCOUNTER_SELECT` | Select HW perf counters (gated on `*(a1+5920) != 0`) |
| `0x10000003` | `QCT_ESCAPE_PERFCOUNTER_DESELECT` | Deselect HW perf counters |
| `0x10000004` | `QCT_ESCAPE_PERFCOUNTER_READ` | Read HW perf counters |
| `0x10000005` | `QCT_ESCAPE_PERFCOUNTER_QUERY` | Query perf counter availability |
| `0x10000006` | `QCT_ESCAPE_PERFCOUNTER_CONFIG` | Configure perf counters |
| `0x10000007`..`0x1000000A` | `QCT_ESCAPE_POWER_STATE_*` | Power/clock state queries/overrides (gated on `*(a1+10568) & 1`) |
| `0x1000000B` | `QCT_ESCAPE_READ_CALIBRATED_TIMESTAMPS` | `224` (`0xE0`) B (`0x1407566A0..E4`, `libgsluser` `0x1805A02E0`): `subCommand = 8`, `+0x40` `inStructSize = 64`, `+0x84` `outStructSize = 88`, returns `u64 gpuAlwaysOnTimestamp` (`+0x88`), `u64 cpuQpc` (`+0x90`), `u64 qpcDelta` (`+0x98`) |
| `0x1000000C` | `QCT_ESCAPE_GET_GPU_STATIC_INFO` | `8*(numLevels+12)` B (`104` when `numLevels==0`; `0x1407566EC..990`): `+0x44` `u32 numLevels`; outputs `+0x50` `u32 maxFreqKhz`, `+0x54` `u32 minFreqKhz`, `+0x58` `u32 numDomains`, `+0x5C` `u32 outNumLevels`, `+0x60` `u64 freqKhz[]` (`count` at `+0x60` when `numLevels==0`) |
| `0x1000000D` | `QCT_ESCAPE_GET_GPU_FREQUENCY` | `112` (`0x70`) B (`0x1407569A4..CA0`): outputs `+0x58` `u64 maxOrLastFreqKhz`, `+0x60` `u64 curFreqKhz`, `+0x68` `u32 throttleFlags` (`0`/`1`/`2`/`4`) |
| `0x1000000E` | `QCT_ESCAPE_GET_GPU_FREQUENCY_INFO` | `8*(numLevels+12)` B (`104` when `numLevels==0`; `0x140756CAC..EF0`): `+0x44` `u32 numLevels`; outputs `+0x50` `u64 totalTimestamp`, `+0x58` `u32 outNumLevels`, `+0x60` `u64 timeInState[]` (`count` at `+0x60` when `numLevels==0`) |
| `0x1000000F` | `QCT_ESCAPE_GET_GPU_POWER_INFO` | `160` (`0xA0`) B (`0x140756F2C..080`): `+0x44` `u32 powerStateCount` (`== 4`); outputs `+0x50` `u64 totalTimestamp`, `+0x58` `u32 outPowerStateCount` (`4`), `+0x60` `qct_gpu_power_state_entry_t states[4]` (`u64 activeTime`, `u64 residency` each `16` B) |
| `0x10000010` | `QCT_ESCAPE_GET_GPU_STATIC_INFO_V2` | `8*(numFreq+numBw+24)` B (`200` when both `0`; `0x140757084..4FC`): `+0x44` `u32 numFreqLevels`, `+0x48` `u32 numBwLevels`, `+0x4C` `u32 version` (`<= 2`); outputs `+0x80` `u32 maxFreqKhz`, `+0x84` `u32 minFreqKhz`, `+0x88` `u32 numDomains`, `+0x8C` `u32 outNumFreqLevels`, `+0x90` `u32 outNumBwLevels`, `+0x94` `u32 maxBwOrFlags`, `+0xC0` `u64 levels[numFreq+numBw]` (`freqKhz[]` then `bwMb[]`) |

#### Target `0x2` — DispLib (`DxKmDdiEscape` -> `DispLib_Escape`)

| Code | Name | Notes |
|---|---|---|
| `0x20000002` | `QCT_ESCAPE_DISPLIB_2` | Display controller escape |
| `0x20000100`..`0x20000102` | `QCT_ESCAPE_DISPLIB_100..102` | Display capabilities / panel configuration |

---

## 6. `CreateAllocation` (`QCTALLOCATIONINFO`, `304 + 76*(N-1)` Bytes)

All three UMDs (`libgsluser.dll` -> `D3DKMTCreateAllocation2`, `qcdx12arm64xum.dll` `0x1801121B8` -> `0x180112760`, `qcdx11arm64xum.dll` `0x18016F9C0` -> `0x180170538`) emit the identical `QCTALLOCATIONINFO` descriptor validated by `DxKmDdiCreateAllocation` (`0x1406F3B00`), `DxKmDdiOpenAllocation` (`0x1406F6FA0`), and `DxKmDdiGetStandardAllocationDriverData` (`0x1406F6110`).
- **Size Rule (`0x1406F3B7C..BB8`, `0x18014E1E0..210`):** `req.size` (`+0x000`) is **always `304`** (`QCT_ALLOC_MIN_SIZE`) even when `numSubresources >= 2`, while `PrivateDriverDataSize == 228 + 76 * max(1, numSubresources)` (`304 + 76 * (numSubresources - 1)`).
- **CRC-32 Verification (`0x1406F3BC0..0x1406F3C10`):** When `req.crc32 != 0`, KMD copies the `PrivateDriverDataSize`-byte buffer, temporarily zeroes four transient ranges before hashing `PrivateDriverDataSize / 4` DWORDs with initial seed `1` and polynomial `0x04C11DB7`:
  1. `+0x004` (`4` B): `crc32`
  2. `+0x020..+0x037` (`24` B): `reserved_020`, `sharedPrivateHandle`, `totalMultiChunkSize`
  3. `+0x0B8..+0x0C7` (`16` B): `reserved_0b8` (`transient0`)
  4. `+0x0D8..+0x0DF` (`8` B): `crcTransient_0d8` (`transient1`)
  Notice `+0x0C8` (`allocMetadata`, `uint64_t`) is **not** zeroed during CRC calculation.

### 6.1 `qct_allocation_info_t` (`304` Bytes, 1 Subresource)

| Offset | Hex | Type | Field | Evidence |
|---|---|---|---|---|
| `0` | `+0x000` | `uint32_t` | `size` | Always `304` (`0x130`), even if `numSubresources > 1`: `qcdxkm` `0x1406F3B7C`, `qcvk` `0x18014E1F4`, `qcdx12` `0x1801127c0`, `qcdx11` `0x1801705a0` |
| `4` | `+0x004` | `uint32_t` | `crc32` | Optional CRC-32 (`0x04C11DB7`, seed `1`); `0` disables CRC check in KMD `0x1406F3BC4` |
| `8` | `+0x008` | `uint32_t` | `flags0` | Bit 0: valid surface descriptor; bits 2,3: plane/usage flags (`0x180170e64`) |
| `12` | `+0x00C` | `uint32_t` | `reserved_00c` | Zero |
| `16` | `+0x010` | `uint64_t` | `allocationSize` | Byte size (`qcdx12` `0x1801127b4`, `qcdx11` `0x180170580`; split into `<= 3 GiB` `0xC0000000` chunks in DX12 `0x1801123c4`) |
| `24` | `+0x018` | `uint32_t` | `alignment` | Required GPU alignment in bytes |
| `28` | `+0x01C` | `uint32_t` | `reserved_01c` | Zero |
| `32` | `+0x020` | `uint64_t` | `reserved_020` | Zeroed before `pfnAllocateCb` (`0x18011235c`) |
| `40` | `+0x028` | `uint64_t` | `sharedPrivateHandle` | `0` or existing resource handle (`0x180170e00`) |
| `48` | `+0x030` | `uint64_t` | `totalMultiChunkSize` | `0` or cumulative size (`0x180112548`) |
| `56` | `+0x038` | `uint32_t` | `numSubresources` | Number of `76`-byte `qct_subresource_info_t` trailing entries (`>= 1`) |
| `60` | `+0x03C` | `uint32_t` | `allocFlags` | Bit 0: tiled/staging; bits 2,3,4,7,9,10,14,17,18,20,21,25,26,27 (`0x1801127ec..0x180112ab0`) |
| `64` | `+0x040` | `uint32_t` | `resourceType` | `0` = Buffer, `2` = Texture2D/3D, `3` = Cube/Special (`0x180112b84`) |
| `68` | `+0x044` | `uint32_t` | `format` | `61` = `R8_UNORM` / raw buffer; DXGI `106` mapped to `506` (`0x180112888`, `0x1801705f0`) |
| `72` | `+0x048` | `uint32_t` | `bpp` | Bytes per pixel / plane (`0x18011289c`) |
| `76` | `+0x04C` | `uint32_t` | `primaryWidth` | Primary width (`0x180112bc8`) |
| `80` | `+0x050` | `uint32_t` | `primaryHeight` | Primary height (`0x180112bd4`) |
| `84` | `+0x054` | `uint32_t` | `vidPnSourceOrDepth` | Passed in `D3DDDI_ALLOCATIONINFO2.VidPnSourceId` (`0x1801123ac`, `0x180112be0`) |
| `88` | `+0x058` | `uint8_t[52]` | `reserved_058[52]` | Zeroed |
| `140` | `+0x08C` | `uint32_t` | `tileUbwcFlags` | Bits 0..1: tile mode; bit 2..4: UBWC compress/meta; bits 6,7,8,9,14 (`0x180170628..0x180170740`) |
| `144` | `+0x090` | `uint32_t` | `mipLevels` | Mipmap count (`0x180112958`) |
| `148` | `+0x094` | `uint32_t` | `arraySize` | Array slice count (`1` for buffers, `0x180170d70`) |
| `152` | `+0x098` | `uint32_t` | `sampleCount` | MSAA sample count (`0x180112964`) |
| `156` | `+0x09C` | `uint32_t` | `reserved_09c` | Zero |
| `160` | `+0x0A0` | `uint32_t` | `apiCacheMode` | `3` in `qcvk` (`sub_18014E168`) and `qcdx11` (`0x180170d7c`) |
| `164` | `+0x0A4` | `uint8_t[16]` | `reserved_0a4[16]` | Zero |
| `180` | `+0x0B4` | `uint32_t` | `extraTailSize` | Additional trailing private metadata size |
| `184` | `+0x0B8` | `uint8_t[16]` | `reserved_0b8[16]` | Zeroed during CRC32 (`0x1406F3BDC`) |
| `200` | `+0x0C8` | `uint64_t` | `allocMetadata` | Preserved across CRC; read by `libgsluser` `create_large_allocation` (`0x18059B5B0`), `qcdx12` (`0x180113B4C`), and `qcdxkm8480.sys` (`0x1406F4890`) |
| `208` | `+0x0D0` | `uint32_t` | `cpuMemFlags` | Bit 0: GPUVA residency; bits 1,2: CPU visible/cached (`0x180112830`); bits 3,4: shareable |
| `212` | `+0x0D4` | `uint32_t` | `reserved_0d4` | Zero |
| `216` | `+0x0D8` | `uint64_t` | `crcTransient_0d8` | Zeroed during CRC32 (`0x1406F3BD8`) |
| `224` | `+0x0E0` | `uint32_t` | `reserved_0e0` | Zero |
| `228` | `+0x0E4` | `qct_subresource_info_t` | `subresources[1]` | `76` bytes (`228 + 76 = 304`); array of `numSubresources` entries |

### 6.2 `qct_subresource_info_t` (`76` Bytes, Starting at `+0xE4`)

Verified in `qcdx11arm64xum.dll` `sub_180170538` (`0x180170bc4..0x180170cfc`):

| Rel Offset | Abs Offset | Type | Field | Source (`0x180170538`) |
|---|---|---|---|---|
| `+0x00` | `228` (`+0x0E4`) | `uint32_t` | `width` | `*v18` |
| `+0x04` | `232` (`+0x0E8`) | `uint32_t` | `height` | `v18[2]` |
| `+0x08` | `236` (`+0x0EC`) | `uint32_t` | `depth` | `v18[6]` |
| `+0x0C` | `240` (`+0x0F0`) | `uint32_t` | `alignedWidth` | `v18[1]` |
| `+0x10` | `244` (`+0x0F4`) | `uint32_t` | `alignedHeight` | `v18[3]` |
| `+0x14` | `248` (`+0x0F8`) | `uint32_t` | `sliceOrPlaneCount` | `v18[4]` |
| `+0x18` | `252` (`+0x0FC`) | `uint32_t` | `pitchBytes` | `v18[9]` (or `v18[23] + v18[9]`) |
| `+0x1C` | `256` (`+0x100`) | `uint32_t` | `offsetBytes` | `v20` |
| `+0x20` | `260` (`+0x104`) | `uint32_t` | `slicePitchBytes` | `pitchBytes * v18[5]` |
| `+0x24` | `264` (`+0x108`) | `uint32_t` | `ubwcFlagPitch` | `v18[10]` (when `v18[12] != 0`) |
| `+0x28` | `268` (`+0x10C`) | `uint32_t` | `ubwcFlagOffset` | `flagBase - offsetBytes` |
| `+0x2C` | `272` (`+0x110`) | `uint32_t` | `planarOffset1` | `v18[22]` |
| `+0x30` | `276` (`+0x114`) | `uint32_t` | `planarPitch1` | `v18[20]` |
| `+0x34` | `280` (`+0x118`) | `uint32_t` | `planarFlagOffset1` | `v18[26]` |
| `+0x38` | `284` (`+0x11C`) | `uint32_t` | `planarFlagPitch1` | `v18[24]` |
| `+0x3C` | `288` (`+0x120`) | `uint32_t[4]` | `reserved[4]` | Trailing `16` bytes (`76` B total) |

---

## 7. `CreateContext` / `CreateContextVirtual` (`64` Bytes)

Handled by `DxKmDdiCreateContext` (`0x1407094C0`), `GfxLib__CreateContext` (`0x140754840`), and `GfxLib__SetClientId` (`0x140754A80`).
Both `libgsluser.dll` (`D3DKMTCreateContextVirtual`) and DX11/DX12 UMDs pass a `64`-byte `PrivateDriverData` buffer:

### 7.1 `qct_create_context_privdata_t` (`64` Bytes, In/Out)

| Offset | Type | Field | Description |
|---|---|---|---|
| `+0x00` | `uint32_t` | `enginePrivate` | Engine-specific handle/flags (`0` on input; KMD may write context metadata) |
| `+0x04` | `uint32_t` | `flags` | `bit 0`: `VirtualContext` (required on Engine 0 & Engine 4); `bit 1`: preemption/secure |
| `+0x08` | `uint32_t` | `umdApiType` | Client API ID (`5` = Vulkan/GSL, `3` = DX12, `2` = DX11, `0` = Internal; checked in `0x140042d50`) |
| `+0x0C` | `uint32_t` | `dmaBufferSize` | Requested DMA buffer size (returned rounded in `DXGK_CONTEXTINFO.DmaBufferSize`) |
| `+0x10` | `uint32_t` | `allocationListSize` | Requested allocation list entries |
| `+0x14` | `uint32_t` | `patchLocationListSize` | Requested patch location list entries |
| `+0x18` | `uint32_t` | `priority` | Context priority / band |
| `+0x1C` | `uint32_t` | `dmaBufferPrivateDataSize` | Requested DMA buffer private data size (`>= 64` B for `Render` path) |
| `+0x20..+0x3F` | `uint8_t[32]` | `reserved[32]` | Zeroed padding to `64` bytes |

---

## 8. `SubmitCommand` / `SubmitCommandVirtual` / `SubmitCommandToHwQueue` / `Render` & IB1 Chaining

### 8.1 `SubmitCommandVirtual` `0xCCAABBEE` TLV Envelope (`0x140744500`, `0x140042A50`)

Both `libgsluser.dll` (`D3DKMTSubmitCommand`), `qcvkarm64xum.dll` (`0x1800C93C4..42C`, `0x180152BF4..C5C`), `qcdx12arm64xum.dll` (`sub_1800741C8` `0x1800741C8`, `sub_180073F9C` `0x180073F9C`), and `qcdx11arm64xum.dll` (`sub_18017BD70`, `sub_18017BFF4`) emit the **exact same** two-tier TLV container:

1. **Outer Header (`qct_privdata_header_t`, `52` = `0x34` bytes, parsed by `PrivDataGetHeader` at `0x14000BC88`)**:
   - `+0x00`: `magic = 0xCCAABBEE` (`-861226002` at `0x14000BCC4`)
   - `+0x04`: `flags` (`bit 0 = 1` enables CRC32 over entire `totalSize` with `crc32` field zeroed using polynomial `0x04C11DB7` at `0x140744698`)
   - `+0x08`: `totalSize` (total byte length including this `52`-byte header)
   - `+0x0C`: `crc32`
   - `+0x10`: `blockCount` (number of outer `qct_privdata_block_header_t` blocks, e.g. `2` in `0x18007423c`: `0xFADCAB02` + `0xFADCAB00`, or single block + terminator check `0x1407446f4`)
   - `+0x14..+0x33`: `reserved[8]` (`32` bytes zero)

2. **Outer Block Headers (`qct_privdata_block_header_t`, `8` bytes)**:
   - `+0x00`: `blockId`, `+0x04`: `blockSize` (inclusive of this 8-byte header)
   - `0xFADCAB00` (`-86201600`): **Terminator** (`blockSize == 8`, must end remaining data, `0x140744760`).
   - `0xFADCAB01` (`-86201599`): **Metadata** (`blockSize == 52`, `44`-byte payload: `payload[0] <= 6` client hint, `payload[2]` metadata dword, `0x14074476c..0x140744870`).
   - `0xFADCAB02` (`-86201598`): **HWL Sub-TLV Container** (`0x140744778`). Its payload (`blockSize - 8` bytes) is passed verbatim to `A8xHwlDeviceSubmitCommandsVirtual` (`0x140042A50`).

3. **Inner A8x/A7x HWL Sub-Blocks (`0x140042A50` `0x140042cd8..0x140042e98`)**:
   Each inner block also starts with an `8`-byte `qct_privdata_block_header_t`:
   - **`0xCCCC0001` (`-859045887`) — `QCT_A8X_IB1_CHAINING_BLOCK`**:
     Total block size = `8 + 72 + 24 * max(1, numCmdBuffers)` (`104` B when `numCmdBuffers == 1`; payload minimum `96` B = `0x60`).
     - Payload `+0x00`: `flags` (`bit 1`: perf hint, `bit 2` = `0x04`: packed offset mode checked at `0x140044524`, `bit 3`: `0x08` secure submission, `bit 4`: `0x10` AQE enabled when `abiMinor >= 0x39`, `bit 5`: `0x20` preemption hint, `(flags >> 6) & 0x7F`: freq/power hint)
     - Payload `+0x04..+0x1F`: `reserved0[7]` (`28` bytes)
     - Payload `+0x20`: `numCmdBuffers` (`1 .. maxCmdBuffers`)
     - Payload `+0x24..+0x47`: `reserved1[9]` (`36` bytes)
     - Payload `+0x48`: `qct_ib1_cmdbuf_entry_t entries[numCmdBuffers]` (`24` bytes each):
       - Entry `+0x00`: `entryFlags` (UMD entry metadata; KMD checks block-level `flags & 4`, not `entryFlags`)
       - Entry `+0x04`: `numDwords` (or `(startOffsetDwords << 20) | (numDwords & 0xFFFFF)` when `block->flags & 4` at `0x140044524`, where KMD computes `gpuVa + 4 * (val >> 20)` at `0x140044538`)
       - Entry `+0x08`: `gpuVaLo`, Entry `+0x0C`: `gpuVaHi` (`uint64_t` IB1 GPUVA, 4-byte aligned in packet)
       - Entry `+0x10..+0x17`: `reserved[2]` (`8` bytes)
   - **`0xCCCC0002` (`-859045886`) — `QCT_A8X_TIMESTAMP_BLOCK`**:
     Total block size = `24` bytes (`8`-byte header + `16`-byte payload):
     - Payload `+0x00..+0x07`: `timestampGpuVaLo` / `timestampGpuVaHi` (`uint64_t` GPUVA)
     - Payload `+0x08`: `timestampDataSize` (must equal `40` bytes; KMD writes 4 pre-IB `u64` timestamps at `+0..+24` and 1 post-IB `u64` timestamp at `+32`, `0x1400440c0..0x14004478c`)
     - Payload `+0x0C`: `reserved`
   - **`0xEEEE0002` — `QCT_A8X_TLB_FLUSH_BLOCK`**:
     Total block size = `32` bytes (`8`-byte header + `24`-byte payload); validates `*(ctx + 716) == 0` (`umdApiType == QCT_UMD_API_INTERNAL`, rejecting non-zero clients with `"Unexpected Client Id : 0x%x requesting PageTable Flush."`) and sets page-table/TLB flush flag (`v164 = 1`, `0x140042D44..0x140042D7C`).

### 8.2 `SubmitCommandToHwQueue` (`0x14001A7A0` -> `0x140044AF0`)

When WDDM Hardware Scheduling is active, `DxKmDdiSubmitCommandToHwQueue` (`0x14001A7A0`) forwards `DXGKARG_SUBMITCOMMANDTOHWQUEUE` to `A8xHwlDeviceSubmitCommandToHwQueue` (`0x140044AF0`):
- Validates `pHwQueue`, `Commands` GPUVA, and `pPrivateDriverData` (`PrivData` `0xCCAABBEE` -> `0xFADCAB02` -> `0xCCCC0001` IB1 chaining or direct DMA command buffer), writing a 14-DWORD (`0x000000015CA1AB1EULL` 64-bit magic) descriptor into the kernel-mapped HW queue ring (`HwQueue->pKModeAddr`).

### 8.3 Legacy `SubmitCommand` (`0x140018220`) & `Render` / `Patch` (`0x14073B3A0` / `0x140739390`)

- **`DxKmDdiSubmitCommand` (`0x140018220`)**: Optional `32`-byte private header + `4 * numCommandDwords` inline IB1 command data if engine flags bit 0 is set and not `NullRendering`.
- **`DxKmDdiRender` (`0x14073B3A0`) & `qcdx11arm64xum.dll` `sub_180177D68`**: Command buffer starts with an embedded render private header (`>= 0x5C` = `92` bytes): `+0x00` `magic = 0x13579024` (`324505636`), `+0x04` `payloadSize` (`allocSize - 4`), optional CRC flag `bit 3` (`8`), footer `0x86420135` (`-2042494667`) at `payload + 0x5C` (or `0x58 + 4*n`), copied into `DmaBufferPrivateData` (`magic = 1`). Patching uses sentinel `QCT_PATCH_OFFSET_SET_TILEMODE_LINEAR = 0xEEEEEEEE`.

---

## 9. Adreno 830 (`0x44050001` / `0x70D500`) Compatibility Notes

1. **KMD (`qcdxkm8480.sys`) vs UMDs (`qcdx12arm64xum.dll`, `qcdx11arm64xum.dll`, `qcvkarm64xum.dll`, `libgsluser.dll`)**:
   - The `qcdx8480` UMDs **already explicitly include Adreno 830 (`0x70D500`..`0x70D540`)**:
     - `qcvkarm64xum.dll` (`0x180110270`, `0x180110C94`) checks `chipId == 0x70D500` (and maps `gsl_chip_id = 0x44050001` -> `family = 7, chipId = 0x70D500, rev_id = 0xD5000014`) and enables Family 7 (`off_1811D3A18`) whenever `engines[0].chipFamily == 7`.
     - `qcdx12arm64xum.dll` (`0x1800B7C04`, `0x1800BAF30`) explicitly matches `0x70D500` (`7394560`), `0x70D501`, `0x70D510`..`0x70D530`, alongside `0x70D600` (8440) and `0x70D700` (8480).
   - **Critical finding in `qcdxkm8480.sys`**: `A8xHwlDeviceGetChipInfo` (`0x1407847E8`) only recognizes TCSR/HW chip families `167` (`SDM8845` `0x44030000`/`0x70D310`), `173` (`0x44040C00`/`0x70D420`), `168` (`SDM8440` `0x44060000`/`0x70D600`), and `161` (`SDM8480` `0x44070000`/`0x70D700`). **`0x44050001` / `0x70D500` (Adreno 830) is omitted from `qcdxkm8480.sys`'s `A8xHwlDeviceGetChipInfo` switch**, causing `qcdxkm8480.sys` alone to emit `"A8xHwlDeviceGetChipInfo failed to detect valid chip ID"` (`0x140784bcc`).
   - **Critical finding in `qcdx8480` `libgsluser.dll`:**
     - `libgsluser.dll` (`0x1802B5B30..0x1802B5B5C`) filters adapters via `KMTQAITYPE_PHYSICALADAPTERDEVICEIDS` (`0x1F`) requiring **`VendorID == 0x4D4F4351` (`"QCOM"`, little-endian)** and `KMTQAITYPE_ADAPTERTYPE` (`0x0F`) `RenderSupported` (`bit 0`).
     - `libgsluser.dll` (`0x1802B6F90` / `0x1802B0838`) passes `engines[0].chipRevId` (`+0x014`) to `conv_revid_to_chipid`. **Passing `0x44050001` fails `conv_revid_to_chipid`**, and `qcdx8480`'s `libgsluser.dll` also omits `0xD500000A`/`0xD5000014` (`0x44050000`/`0x44050001`) from its table (while accepting `0xD700010A..0xD7000414` -> `0x44070010..0x44070041`, `0xD600010A..0xD603030A`, `0xD420020A..0xD420030A`, `0xD310010A..0xD310020A`). Thus, `qcdx8480`'s `libgsluser.dll` requires a `rev_id` present in its `conv_revid_to_chipid` table (e.g. `0xD7000114` or matching Adreno 830 `libgsluser.dll` if pairing `0xD5000014` -> `0x44050001`), never raw `0x44050001`.
     - When `gpuVaMode == 0` (`0x1802B5E80` / `0x1806845D8`), `libgsluser.dll` reserves `[0x140000000, 0x160000000)` (`512 MiB`) on the CPU via `VirtualAlloc` and starts GPU VA allocations at `0x160000000` without mapping `[0x140000000, 0x160000000)` in the SMMU page table; `gsl_proxy.c` backs the initial 64 MiB guard (`4 * 16 MiB`) via `D3DKMTReserveGpuVirtualAddress` (`D3DDDIGPUVIRTUALADDRESS_RESERVE_ZERO`, mapped to `ZeroPage` `0xE47` PTEs in `qcdxkm8750.sys`) while leaving the remaining 448 MiB free for co-resident `D3D12Swapchain` WSI allocations in the same process VA space.
     - **`pfp_ucode_ver` 16-bit Truncation Bug (`0x1802B69B8` vs `0x180429230`)**: `libgsluser_qcom.dll` reads `UMDRIVERPRIVATE+0x19C` with a 16-bit `ldrh`, truncating `0x01500081` (`gen80000_sqe.fw` header word) to `0x00000081`, whereas `qcvkarm64xum.dll` (`0x180429230..0x180429250`) compares `devinfo_ext.pfp_ucode_ver` (`+0x38`) against the full 32-bit minimum SQE version `0x01500052` (`+0xAD88`) before allocating the `[+0x1910]` GMEM `CP_SET_DRAW_STATE` buffer. Restoring `devinfo_ext->pfp_ucode_ver = 0x01500081u` in `gsl_proxy.c` enables native **12 MiB GMEM hardware binning** cleanly without disabling binning (`0x04f6865c`) or render mode (`0x1fd41fd8`).
   - **Critical finding in `qcdx8480` `qcvkarm64xum.dll` (`VKUMD` registry settings)**:
     - Unlike `Dx11UMD` / `Dx12UMD` (`REG_DWORD`), `qcvkarm64xum.dll` reads settings under `HKLM\SOFTWARE\QCOM\Drivers\VKUMD` strictly as **`REG_SZ`** (`Type == REG_SZ` check). Only `0x8fc519b3 = "0"` (`UBWC` cross-API shared surface compatibility with linear scanout / D3D12 WSI) is needed under `VKUMD`.
2. **Requirements for a Custom/Rehosted Adreno 830 KMD (`xiaomi15-woa`):**
   - Report PnP `VendorID == 0x4D4F4351` (`"QCOM"`).
   - Return `DXGKQAITYPE_UMDRIVERPRIVATE` size `1840` (`0x730`) with `abiMajor = 4`, `abiMinor = 0x3F` (`63`), `engines[0].chipFamily = 7`, `engines[0].chipId = 0x70D500`, `engines[0].chipRevId = 0xD5000014` (required by `qcdx11arm64xum.dll` and `qcdx12arm64xum.dll`), `gmemSizeBytes = 0xC00000` (12 MiB), `displayCaps = 0` (for linear UEFI GOP scanout), `hwFeatureBits = 0` (clearing `QCT_HW_FEATURE_BIT2` so `qcdx12arm64xum.dll` advertises Feature Level `12_1` `0xC100`, matching `D3D12Core.dll`'s rule at `0x18008ACF0` that `FL 12_2+` requires `>= 40` GPU VA bits whereas Adreno 830 SMMUv2 has 39 bits), and `gpuVaMode` (`+0x3C0`) = `49` (`QCT_GPUVA_MODE_NON_SVM_39BIT`, disabling 1:1 `VirtualAlloc2` SVM in `qcdx12arm64xum.dll`) alongside `HKLM\SOFTWARE\QCOM\Drivers\Dx12UMD\0xdb692cfd = 0` (preventing 48-bit Glymur VA partition reservations) and `libgsluser.dll` proxy rewriting `chipRevId = 0xD600010A` / `gpuVaMode = 0` exclusively for `libgsluser_qcom.dll`.
   - Accept `QCTALLOCATIONINFO` (`req.size == 304`, `PrivateDriverDataSize == 228 + 76 * max(1, numSubresources)`), `64`-byte `qct_create_context_privdata_t`, and `0xCCAABBEE` -> `0xFADCAB02` -> `0xCCCC0001` IB1 chaining packets from `libgsluser.dll`, `qcdx12arm64xum.dll`, and `qcdx11arm64xum.dll` without rejecting `0xCCCC0002` / `0xEEEE0002` blocks; guard `OpenAllocation` private-data rewrite behind `args->Flags.Create` so cross-API `NtHandle` shared-texture imports (`DWM` <-> `D3D12Swapchain` <-> `qcvkarm64xum.dll`) preserve the producer's surface layout.
   - **Gen8 Cross-API Context-Register Isolation (`gpu.c`)**:
     - `qcdx11arm64xum.dll` (DWM) and `qcdx12arm64xum.dll` emit their `PREA` context preamble **only once** at context creation (setting `0xB309 = 0x000000EC` `TPL1_NC_MODE_CNTL`, `0xAB00 = 0x00000001` `SP_MODE_CONTROL`, `0x980B = 0`, `0xB302..0xB303 = 0`, `0xB180..0xB181 = 0`, `0x810B = 2`, `0x820A = 0x00100010`, `0x820B = 0x00000010`, etc.), whereas `qcvkarm64xum.dll` re-emits its own `PREA` in every 3D submit (`0xB309 = 0x000010B2`, `0xAB00 = 5`, `0x980B = 0x00800280`, non-zero bindless bases, etc.).
     - Without hardware `PREA` save/restore, KMD must emit `CP_CONTEXT_REG_BUNCH` (`0x5C`) on context/root switches (`switched || changed`) respecting Gen8 pipe ownership (`CP_THREAD_CONTROL = 3` for `BOTH` registers such as `0xB302..0xB303`, `0xB309`, `0xAB00`, `0x980B`, and `CP_THREAD_CONTROL = 1` for `BR`-only registers such as `0xB180..0xB181`, `0xA980..0xA9B8`, `0x8800..0x88F1`, `0x90C1`, `0x9B0D`) to restore DX11/DX12 `PREA` defaults and zero stale bindless/shader/RT base pointers, preventing `TPL1` (`FSYNR1 = 4`) out-of-bounds leaf translation faults on DWM textures.
   - **ARM64 Page-Table Cache Coherency & Cross-Root SMMU Serialization (`qcdx_memory.c`, `qcdx_scheduler.c`)**:
     - Adreno 830 SMMUv2 `CB0_TCR = 0x803019` (`IRGN0 = 0`, `ORGN0 = 0`) walks page tables directly from DRAM without snooping CPU caches, while `KeFlushIoBuffers` is a no-op on Windows ARM64. `QcdxFlushPageTable` must explicitly execute `dc cvac` across every cache line of modified L2/L1/L0 and `Zero*` page-table pages followed by `dsb sy`, and `QcdxWorker` must serialize cross-process `RootPhysical` (`TTBR0`) switches and flush SMMU TLBs (`PendingTlbFlush`) while allowing same-process IBs to pipeline freely.
   - **Vulkan Performance & ABI Parity (`31.0.8750.62`, `qcdx_display.c`, `qcdx_scheduler.c`, `qcdx_miniport.c`, `qcdx_adapter_info.c`, `gsl_proxy.c`)**:
     - **120 Hz High-Res VSync & Decoupled 60 Hz GOP Scanout (`qcdx_display.c`, `qcdx_scheduler.c`)**: Splitting the high-resolution 120 Hz VSync notification worker (`QcdxVsyncWorker`) from the 60 Hz linear GOP framebuffer copy worker (`QcdxDisplayWorker`), evaluating legacy monitored fences directly (`EvaluateLegacyMonitoredFences`), reducing `QcdxWaitGpuIdleForUnmap` spin delay to `25 us`, and skipping redundant DIRQL syncs raises Vulkan WSI present throughput to **4,848 FPS** (`vk_wsi_clear` 720p `MAILBOX`) and **3,068 FPS** (`0.326 ms/frame` on FurMark 2 720p with fur draws skipped).
     - **`libgsluser_qcom.dll` `get_ubwc_mode_from_chip_id` & `UMDRIVERPRIVATE+0x36C` Parity (`gsl_proxy.c`, `qcdx_adapter_info.c`)**: `libgsluser_qcom.dll` (`0x1802B6988`) reads `highest_bank_bit` from `UMDRIVERPRIVATE+0x36C` (`hwProductInfo[4..7] & 0x7F`), and `0xD600010A` -> `0x44060010` missed `get_ubwc_mode_from_chip_id` (`0x1802B6B64`, logging an error and falling back to UBWC mode `2`). Populating `+0x36C = 16u` in KMD and switching `GSL_COMPAT_REVID_A8X` to `0xD600020A` (`0x44060020` -> mode `8`) fixes both while continuing to expose native Adreno 830 (`0x44050001`) to `qcvkarm64xum.dll`.
     - **Automatic High-Vertex-to-Texture-Ratio DirectRender Punt (`VKUMD\0xbf4e2477 = "1"`)**: In `A8xWorkload::DetermineRenderMode` (`qcvkarm64xum.dll` `0x180A875D4`), `A8xSettings+0x196c` (hash `0xbf4e2477`, default `0` = disabled) punts to DirectRender (reason `3`) when `[x26+0x20] != 0` and `drawCount / [x26+0x20] <= threshold`. Without it, extreme-geometry workloads like FurMark 2 (`128` fur shells x `240,000` indices = `10.24M` triangles) stay in Concurrent Binning (`CB=1`), repeatedly overflowing and reallocating visibility streams (`1 -> 4 -> 8 -> 17 -> 34 MiB`) and running 40–58% slower than `furmark-gl` (which `qcdx12arm64xum.dll` runs in DirectRender). Setting default `VKUMD\0xbf4e2477 = "1"` in `QcdxEnsureUmdRegistryDefaults` (with UBWC paused: `0x8fc519b3 = "0"`, `EnableVerifiedNative830Ubwc = 0`) preserves GMEM Binning for untextured/mixed passes while auto-punting FurMark-class workloads to DirectRender:
       - `furmark-vk` `320x180`: `33 FPS` -> **`69 FPS` (max `74`, +109%)**
       - `furmark-vk` `1280x720`: `28–30 FPS` -> **`38 FPS` (min `33` / max `45`, score `366`, +35%)** vs `furmark-gl` `43 FPS` (min `28` / max `52`, score `392`)
       - `furmark-knot-vk` `1280x720`: `17 FPS` (max `18`) -> **`21 FPS` (max `26`, score `196`, +44% peak)** vs `furmark-knot-gl` `22 FPS` (max `26`, score `213`)
       - `furmark-vk` `1920x1080`: **`25 FPS` (min `24` / max `31`, score `243`)** vs `furmark-gl` `28 FPS` (min `25` / max `34`, score `253`), all with `fault = 0` across 14,107 submissions.
   - **32-bit WoW64 D3D11, D3D12, OpenGL-on-D3D12 & Vulkan-on-D3D12 Compatibility (`31.0.8750.63`, `qcdx_adapter_info.c`, `qcdx_miniport.c`, `qcdxkm8750.inf`, `package-qcdxkm8750-m3.py`)**:
     - `DXGKQAITYPE_64BITONLYCAPS` (`qcdx_adapter_info.c`) must report `SupportsOnly64Bit = 0` (previously `1`, which caused `dxgkrnl` to hide the hardware adapter from 32-bit processes and force CPU/WARP fallback).
     - `qcdxkm8750.inf` now registers `UserModeDriverNameWow` (`"<>","qcdx11x86um","qcdx11x86um","qcdx12x86um"`), `UserModeDriverCompilerWow` (`"qcdx12x86um"`), and `GpuStatisticsDriverNameWow` (`"qcdxsdx86"`), paired with version-matched `32.0.181.0` official x86 + CHPE DLLs (`SysWOW64` + `SyChpe32`, staged by `package-qcdxkm8750-m3.py`).
     - `QcdxEnsureUmdRegistryDefaults` mirrors all `Dx11UMD` / `Dx12UMD` / `VKUMD` defaults symmetrically into both `HKLM\SOFTWARE\QCOM\Drivers\*` and `HKLM\SOFTWARE\WOW6432Node\QCOM\Drivers\*` so 32-bit `qcdx12x86um.dll` disables 48-bit VA partitions (`0xdb692cfd = 0`) and gen2 UBWC 6.0 (`0x8fc519b3 = 0`).
     - Qualcomm does not ship a 32-bit native `qcvk` ICD or 32-bit `libgsluser.dll` on Windows on ARM64; 32-bit Vulkan automatically runs on Adreno 830 via `Microsoft.D3DMappingLayers` (`dzn_icd.x86.json` / `x86\vulkan_dzn.dll`, Vulkan 1.2) on top of native 32-bit CHPE `qcdx12x86um.dll` in interactive Session 1 (note `wsi_win32_init_wsi` calls `DCompositionCreateDevice`, which requires a desktop session).
     - Verified live on Xiaomi 15 (`31.0.8750.63`, `fault = 0` across 23,641 submits): 32-bit D3D11 (`FL 11_1`, pixel readback PASS), 32-bit D3D12 (pixel readback PASS), 32-bit Vulkan (`Microsoft Direct3D12 (Qualcomm Adreno 830...)`, `vkCmdFillBuffer` readback `0x11223344` PASS), 32-bit FurMark 1.39.3.0 (`~58 FPS`, `574–580` frames / 10s, `gpuFreqMHz` boosted to `832 MHz`), and 64-bit FurMark 2 `furmark-vk` 720p regression (`41 FPS`, min 39 / max 46).
   - **Race-Free GOP Scanout & Smooth 7-Band Thermal Ladder (`31.0.8750.64`, `qcdx_adapter.h`, `qcdx_display.c`, `policy.h`)**:
     - Added `QCDX_ADAPTER::PresentedAddress`, committed at DIRQL only **after** `QcdxDisplayCopyScanout` finishes copying the primary into the UEFI GOP framebuffer + `KeMemoryBarrier()`, and reported by `QcdxNotifyVsync` in GOP mode (with `QcdxDisplayWorker` raised to `LOW_REALTIME_PRIORITY - 2`). Prevents 120 Hz VSync notifications from releasing an in-use primary back to DWM mid-copy (which caused DWM's black clears to flash as black lines on the physical panel while DWM screenshots remained clean).
     - Replaced the abrupt 4.1x `660 -> 160 MHz` thermal cliff at `108 C` under `#ifdef QCDX_KM_8750` in `policy.h` with a smooth 7-band OPP ladder (`967 / 832 / 734 / 660 / 525 / 389 / 160 MHz`, preserving the `160 MHz` safety floor at `113 C`). On a 72-second FurMark 1 endurance test, total frames rose from `2,957` (`41.1 FPS`, oscillating `832 <-> 160 MHz`) to **`3,790` (`52.6 FPS`, +28.2%)**, settling smoothly at `525 MHz` with zero `160 MHz` drops and `fault = 0`.
