# `qcdx8480` (32.0.181.0) Reverse Engineering: KMD, GSL, Utilities, Stats, EGP, HDCP & Q3DTools

**Driver Package:** `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8480` (`32.0.181.0`, `DriverVer = 10/06/2026,32.0.181.0`)  
**Comparison Baselines:**
- `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8750` (`32.0.141.366` KMD, `32.0.141.0` UMDs)
- `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8750/qcdxkm8480.sys` (`32.0.172.2` WHQL reference KMD)
- Baseline ABI reference: `QCOM_ADRENO_KMD_UMD_ABI.md` & `QCDX8750_UMD_KMD_AUDIT_REPORT.md`

**Scope:** Dedicated static & Hex-Rays decompilation analysis of **11 binaries** (KMD, GSL thunk, Surface/Alignment Utilities, GPU Statistics UMDs, Energy/Application Profile UMDs, HDCP OPM UMD, and Q3DTools/Snapdragon Profiler instrumentation), performed strictly offline.

---

## Architecture View & Addressing Conventions

Several UMDs in this group are hybrid ARM64X or x86 CHPE binaries. Every virtual address (VA) in this document explicitly specifies its PE `ImageBase` and architecture view, verified against the binary's PE section headers and CHPE `CodeMap` table:

1. **PE32+ Native ARM64 (`Machine = 0xAA64, Magic = 0x20B, CHPE = None`)**:
   - `qcdxkm8480.sys`: `ImageBase = 0x140000000` (all VAs `0x140001000..0x14095499a` in `DxKmdAto`, `.text`, `fothk`, `PAGE`, `INIT`).
   - `qchdcpumd8480.dll`: `ImageBase = 0x180000000` (all VAs `0x180001000..0x180008f90` in `.text`).
2. **PE32+ ARM64X Hybrid (`Machine = 0xAA64, Magic = 0x20B, CHPE v2`)** — `libgsluser.dll`, `adreno_utils.dll`, `qcdxsdarm64x.dll`, `qcegparm64x.dll`, `q3dtools_adreno.dll`:
   - `ImageBase = 0x180000000`.
   - In **CHPE v2** `CodeMap`, lower 2 tag bits encode: `0 = ARM64`, `1 = ARM64EC`, `2 = x86` (`.hexpthk` / fast-forward stubs). Unless explicitly tagged `[ARM64EC]` or `[x86 .hexpthk]`, VAs in ARM64X sections belong to the **native `ARM64`** range.
3. **PE32 x86 CHPE Hybrid (`Machine = 0x014C, Magic = 0x10B, CHPE v4`)** — `qcdxsdchpe.dll`, `qcegpchpe.dll`:
   - `ImageBase = 0x10000000`.
   - Verified via Capstone disassembly of `CodeMap` ranges: in **CHPE v4**, tag bit `0 = x86` (CRT/OS glue + `.hexpthk` export fast-forward `jmp` thunks) and `1 = ARM64EC` (the compiled implementation bodies). Both views are explicitly distinguished.
4. **PE32 Pure x86 (`Machine = 0x014C, Magic = 0x10B, CHPE = None`)** — `qcdxsdx86.dll`, `qcegpx86.dll`:
   - `ImageBase = 0x10000000` (all VAs in x86 `.text`).

### Overview Matrix (11 Binaries)

| # | Binary | Arch / View | ImageBase | Size (B) | FileVersion | Exports | `141` / `172.2` -> `181.0` Status | Adreno 830 (`0x70D500` / `0xD5000014`) vs `0x70D600` |
|---|---|---|---|---|---|---|---|---|
| 1 | `qcdxkm8480.sys` | ARM64 | `0x140000000` | 8,438,576 | `32.0.181.0` | 0 | Updated vs `141.366` (5.65 MB) & `172.2` (6.87 MB); `.bin` 9->12 tags; `4.61->4.63`; `case 34` still `0xC000000D`, `case 37` `NativeFence` | ACPI `.bin` driven (`qcdxkmbase8480*.bin`), `WDDM 3.2` (`0x3200`) + `HwQueue` (`0x15CA1AB1E`) |
| 2 | `libgsluser.dll` | ARM64X | `0x180000000` | 7,684,912 | `32.0.181.0` | 228 | Updated vs `141.0` (5.83 MB); `.qcdxw` removed; `UMDRIVERPRIVATE` `4.59 -> 4.63`; `+6` `0xD7...` RevIDs | `conv_revid_to_chipid` omits `0xD5000014` (`0x44050001`); `0xD600010A` (`0x70D600`) -> `0x44060010` (`UBWC 8`) |
| 3 | `adreno_utils.dll` | ARM64X | `0x180000000` | 649,520 | `32.0.181.0` | 25 | Updated vs `141.0` (597 KB, 24 exp); **+1 export** `adreno_get_aligned_width` | Explicitly handles `0x44050000`/`0x44050001` (`Gen8`/64-px align) AND `0x44060010` / `0x440700xx` |
| 4 | `qcdxsdarm64x.dll` | ARM64X | `0x180000000` | 6,259,432 | `32.0.181.0` | 13 | Updated vs `141.0` (12 exp); **+1 export** `metricsapi_GetCountableNameToId` | GGPM has `"Adreno(TM) 830"` (`0x70D520`/`0x70D530`) & `0x70D600`/`0x70D603`, rejects `0x70D500`/`0xD5000014` |
| 5 | `qcdxsdchpe.dll` | x86 CHPE v4 | `0x10000000` | 3,889,336 | `32.0.181.0` | 13 | Updated vs `141.0` (12 exp); `.hexpthk` -> `ARM64EC` + `metricsapi_GetCountableNameToId` | Same GGPM/Stats core compiled for `ARM64EC` (`0x10001000..`) |
| 6 | `qcdxsdx86.dll` | x86 | `0x10000000` | 1,743,040 | `32.0.181.0` | 13 | Updated vs `141.0` (12 exp); `_metricsapi_GetCountableNameToId@24` | Same GGPM/Stats core compiled for 32-bit `x86` |
| 7 | `qcegparm64x.dll` | ARM64X | `0x180000000` | 4,168,640 | `32.0.181.0` | 10 | Updated vs `141.0` (2.57 MB, 3 exp); **+7 exports**; `.rdata` `+1.64 MB` protobuf DB; Unicode | Chip-agnostic app-profile protobuf & CRC-64 fingerprint matcher |
| 8 | `qcegpchpe.dll` | x86 CHPE v4 | `0x10000000` | 2,572,184 | `32.0.181.0` | 10 | Updated vs `141.0` (1.85 MB, 3 exp); 10 `.hexpthk` stubs -> `ARM64EC`; `.rdata` `+807 KB` | Chip-agnostic app-profile matcher (`ARM64EC` + `x86` CHPE stubs) |
| 9 | `qcegpx86.dll` | x86 | `0x10000000` | 2,027,608 | `32.0.181.0` | 10 | Updated vs `141.0` (1.26 MB, 3 exp); 10 stdcall/cdecl exports; `.rdata` `+794 KB` | Chip-agnostic app-profile matcher (32-bit `x86`) |
| 10 | `qchdcpumd8480.dll` | ARM64 | `0x180000000` | 72,496 | `1.0.0.3592` | 1 | **Added in 181.0** (also referenced by INF `ContentProtectionDriverName`) | Display/SCM/TrustZone HDCP 2.x OPM UMD (`OemHdcp.dll` + `{41C66D2A-...}`) |
| 11 | `q3dtools_adreno.dll` | ARM64X | `0x180000000` | 1,428,272 | `32.0.181.0` | 377 | **Added in 181.0** (Snapdragon Profiler / QXProfiler / `281 qCLShimAPI_*` exports) | Uses `libgsluser.dll` (`21` imports); metrics/bin callbacks stubbed in OEM release |

---

## 1. `qcdxkm8480.sys` (Kernel-Mode WDDM 3.2 Display Miniport Driver)

### 1.1 Metadata

| Property | `181.0` (`qcdx8480/qcdxkm8480.sys`) | `172.2` (`qcdx8750/qcdxkm8480.sys`) | `141.366` (`qcdx8750/qcdxkm8750.sys`) |
|---|---|---|---|
| **File Size** | 8,438,576 B | 6,868,032 B | 5,650,928 B |
| **SHA-256** | `53b2aa3db16fd53874809caaeb4c6a140b705f3173cd63710dd37781db4bb588` | `8e4b314b3f71204af89039e97b6ec4926c53294397dc871dbbb1dab4715278ca` | `4efc06c133e6f4f90c2c1a1850bcad379a616447c432b088e0cdad4021b25100` |
| **Machine / Magic** | `0xAA64` / `0x20B` (PE32+ ARM64, no CHPE) | `0xAA64` / `0x20B` (PE32+ ARM64, no CHPE) | `0xAA64` / `0x20B` (PE32+ ARM64, no CHPE) |
| **ImageBase** | `0x140000000` | `0x140000000` | `0x140000000` |
| **SizeOfImage / EP** | `0x95a000` / `0x140224380` | `0x7dc000` / `0x1401fe1a0` | `0x71f000` / `0x140247460` |
| **FileVersion** | `32.0.181.0` | `32.0.172.2` | `32.0.141.366` |
| **ProductVersion** | `0x49822CE.0000C6.0000CC.00004B` | `0x047F42D8.0000BD.0000C7.00004B` | `0x042295DF.0000A2.0000A5.000049` |
| **OriginalFilename** | `qcdxkm8480.sys` | `qcdxkm8480.sys` | `qcdxkm8480.sys` (internal string; file `qcdxkm8750.sys`) |
| **Exports / Imports** | 0 exports / 205 imports (`ntoskrnl.exe`: 173, `ksecdd.sys`: 12, `HAL.dll`: 5, `WDFLDR.SYS`: 5, `WppRecorder.sys`: 5, `ext-ms-win-ntos-werkernel-l1-1-1.dll`: 5) | 0 exports / 203 imports (`ntoskrnl.exe`: 171, others identical) | 0 exports / 222 imports (`ntoskrnl.exe`: 190, others identical) |
| **Executable Sections (`181.0`)** | `DxKmdAto` (`0x140001000..0x1400010e0`), `.text` (`0x140002000..0x1402c7e90`), `fothk` (`0x1402c8000..0x1402c9000`), `PAGE` (`0x1406ef000..0x140950cd8`), `INIT` (`0x140953000..0x14095499a`) | `DxKmdAto` (`0x140001000..0x1400010e0`), `.text` (`0x140002000..0x140231088`), `fothk` (`0x140232000..0x140233000`), `PAGE` (`0x1405f5000..0x1407d2178`), `INIT` (`0x1407d5000..0x1407d6946`) | `.text` (`0x140001000..0x14027809c`), `DxKmdAto` (`0x140279000..0x1402790cc`), `PAGE` (`0x14054f000..0x140716a28`), `INIT` (`0x140719000..0x14071ad22`) |

### 1.2 Internal Architecture, Key Entry Points & Subsystems

`qcdxkm8480.sys` (`181.0`, 6,952 procedures, 25,843 strings in IDA) is Qualcomm's monolithic ARM64 WDDM 3.2 display/GPU kernel-mode miniport driver for Snapdragon X2 (`Glymur` / `8480`). Key subsystems (all VAs in **native ARM64** view, `ImageBase = 0x140000000`):

1. **Initialization & `DRIVER_INITIALIZATION_DATA` (`0x140015D70`, `.text`)**:
   `DriverEntry` (`0x140224380`) calls `sub_140015D70`, which initializes WPP trace recorder (`sub_14072B6A8`), reads registry parameters via `sub_14071D730`, allocates and populates a **`69640`-byte (`0x11008`) `DRIVER_INITIALIZATION_DATA`** struct (`132` populated QWORD slots `v127..v258`), and invokes `DxgkInitialize` (`sub_140224CB8` at `0x140016D44`) followed by `WdfDriverCreate` (`qword_140595E18 + 928` at `0x140016E08`, pool tag `1115178097` / `'BtrA'`).
2. **Device Startup, ACPI / `qcdxkmbase8480*.bin` Tag Parsing & NativeFence Feature Probe (`0x14072E740`, `PAGE`)**:
   `DxgkDdiStartDevice` (`sub_14072E740`, `0x5ff0` bytes) loads ACPI / binary configuration tables (`qcdxkmbase8480*.bin` + optional extension binary), evaluates tags (`ENGS`, `PMCL`, `REGR`, `TMDT`, `G4MD`, etc.), maps UEFI framebuffer (`MmMapIoSpaceEx`), initializes Display/Gfx/Vid engines, and queries `EnableNativeFences` (`sub_140706838` at `0x14072f998`), logging `"NativeFence Enabled for engines: 0x%08X"`.
   - **`qcdxkmbase8480*.bin` Tag Layout vs `qcdxkmbase8750.bin`**: Binary inspection confirms both use little-endian magic `0x80807070`, `hdr_sz = 0x34`, `ver = 1`, followed by 12-byte `{fourcc, offset, length}` directory records at `+0x34`:
     - `qcdxkmbase8750.bin` (`141`, 23,049 B): `ntags = 9` (`CHDV`, `ENGS`, `G1MD`, `G2MD`, `G3MD`, `GPMD`, `PMCL`, `REGR`, `TMDT`).
     - `qcdxkmbase8480.bin` (`181.0`, 187,045 B) & `_ma.bin` (116,450 B): `ntags = 12` with header ASCII `"base_8480"` / `"base_ma_8480"` at `+0x14..+0x23`; **`CHDV` was removed** and replaced by **`G4MD`, `G5MD`, `G6MD`, `GOMD`** (`ENGS`, `G1MD..G6MD`, `GOMD`, `GPMD`, `PMCL`, `REGR`, `TMDT`). In `qcdxkm8480.sys`, `"Failed to evaluate ENGS method in Extension binary file."` (`0x1408c3798`) is xreffed at `0x140731f80` inside `sub_14072E740`.
3. **`DxgkDdiQueryAdapterInfo` (`0x140736BC0`, `PAGE`)**:
   Handles 22 `KMTQAITYPE` cases (`0, 1, 5, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 19, 20, 23, 24, 25, 26, 27, 29, 34, 37`):
   - `case 0` (`KMTQAITYPE_UMDRIVERPRIVATE`, `1840 = 0x730` B): writes `*(uint64_t*)(v15 + 4) = 0x3F00000004LL` (**version `4.63`**) at `0x140736c40`.
   - `case 13` (`DXGKQAITYPE_GPUMMUCAPS`): sets `VirtualAddressBitCount = 9 * num_levels + 12` (`0x140737c40`) and page size `4096`.
   - `case 29` (`DXGKQAITYPE_WDDMDEVICECAPS`): defaults to `10496` (`0x2900` WDDM 2.9, `*(a1+1592)=290`), promoting to **`12800` (`0x3200`, WDDM 3.2, `*(a1+1592)=320`)** when OS capabilities allow.
   - `case 34`: jump table `0x14073921c` (base `0x140738264`, entry `995`) routes to `0x1407391f0`, loading `0xC000000D` (`STATUS_INVALID_PARAMETER`) from `0x14073936c` and returning immediately (**identical to `172.2`**).
   - `case 37` (`DXGKQAITYPE_NATIVE_FENCE_CAPS`, `56 = 0x38` B): jump table `0x14073921c` (entry `-447`) routes to `0x140737b68`/`0x140737b6c`, checking `*(DWORD*)(a1 + 24528)` (set by `EnableNativeFences`) and outputting capability mask `8` and byte flag at `+4`.
4. **WDDM 3.2 Hardware Scheduling (`HwQueue`), Submission & NativeFence / TDR**:
   - `DxgkDdiCreateHwContext` (`0x140746210`, `PAGE`), `DxgkDdiCreateHwQueue` (`0x1407462D0`), `DxgkDdiDestroyHwQueue` (`0x140746440`).
   - `DxgkDdiSubmitCommandToHwQueue` (`0x14001A7A0`, `.text`) validates queue (`max engine = 7`), logs ETW (`0x140012340`), and dispatches to `A8xHwlDeviceSubmitCommandToHwQueue` (`0x140044AF0`, `.text`), which writes a `56`-byte (`14`-DWORD) ring descriptor beginning with magic **`0x15CA1AB1E`** (`0x140044bec`).
   - `DxgkDdiSignalMonitoredFence` (`0x140746550`, `PAGE`) enforces `ringBufferFenceReleaseCap != 1` on GFX/Compute (`(v7 & ~4) == 0`).
   - `DxgkDdiSubmitCommandVirtual` (`0x140744500`, `PAGE`) parses `0x34`-byte (`52`-B) TLV private submission packet (`sub_14000BC88`) with LFSR/CRC check (`79764919` = `0x4C11DB7` polynomial at `0x140744698`).
   - `DxgkDdiEscape` (`0x14073A7B0`) -> Miniport Escape (`0x1407433E8`, `PAGE`) and GfxLib Escape (`0x1407551F0`, `PAGE`).
   - `DxKmDdiCreateProcess` (`0x140744C80`, `PAGE`, `184`-B pool `'qcmK'`) & `DxKmDdiCollectDbgInfo2` (`0x140019000`, `.text`).

### 1.3 Key Decompiled Pseudocode

```c
// qcdxkm8480.sys (181.0) | Native ARM64 | ImageBase = 0x140000000
// sub_140015D70 (.text @ 0x140016744..0x140016d48): WDDM 3.2 DRIVER_INITIALIZATION_DATA registration
v127 = 69640;                  // sizeof(DRIVER_INITIALIZATION_DATA) = 0x11008 @ 0x140016744
v128 = sub_14072D7F0;          // DxgkDdiAddDevice
v129 = sub_14072E740;          // DxgkDdiStartDevice (ACPI/extension .bin parser + EnableNativeFences)
// ...
v144 = sub_140736BC0;          // DxgkDdiQueryAdapterInfo
v161 = sub_14073A7B0;          // DxgkDdiEscape
v207 = sub_140744500;          // DxgkDdiSubmitCommandVirtual
v211 = sub_140744C80;          // DxgkDdiCreateProcess
v245 = sub_140746210;          // DxgkDdiCreateHwContext
v221 = sub_1407462D0;          // DxgkDdiCreateHwQueue
v222 = sub_140746440;          // DxgkDdiDestroyHwQueue
v223 = sub_14001A7A0;          // DxgkDdiSubmitCommandToHwQueue
v224 = sub_14073CDC0;          // PreResetEngine / Engine reset handler
v247 = sub_140746550;          // DxgkDdiSignalMonitoredFence
v258 = sub_140019000;          // DxgkDdiCollectDbgInfo2
v75 = sub_140224CB8(a1, a2, &v127); // DxgkInitialize @ 0x140016d44
```

```c
// qcdxkm8480.sys (181.0) | Native ARM64 | ImageBase = 0x140000000
// sub_140736BC0 (PAGE @ 0x140736c18, 0x140737b6c, 0x140738e08): DxgkDdiQueryAdapterInfo excerpts
case 0: // KMTQAITYPE_UMDRIVERPRIVATE
    if ((_DWORD)a2[8] == 1840) {               // 0x730 bytes
        v15 = *((_QWORD *)a2 + 3);
        sub_1402C8050(v15, 0, 1840);           // 0x140736c34
        *(_QWORD *)(v15 + 4) = 0x3F00000004LL; // Major=4, Minor=63 (0x3F) @ 0x140736c40
        *(_DWORD *)(v15 + 396) = 1;
        // ... engine masks & caps @ +408, +1452, +1456
    }
    break;
case 29: // DXGKQAITYPE_WDDMDEVICECAPS
    *v241 = 10496;                             // 0x2900 (WDDM 2.9) @ 0x140738e40
    *(_DWORD *)(a1 + 1592) = 290;
    if (*(_DWORD *)(a1 + 23200) > 0x55F0u && *(unsigned __int8 *)(a1 + 23160) >= 4u) {
        *v241 = 12800;                         // 0x3200 (WDDM 3.2) @ 0x140738e74
        *(_DWORD *)(a1 + 1592) = 320;
    }
    return v12;
case 34: // Jump table 0x14073921c[34] -> 0x1407391f0 (identical to 172.2)
    return 0xC000000D;                         // STATUS_INVALID_PARAMETER @ 0x14073936c
case 37: // DXGKQAITYPE_NATIVE_FENCE_CAPS (jump table 0x14073921c[37] -> 0x140737b68)
    v118 = *((_QWORD *)a2 + 3);
    if (a2[8] < 0x38) return -1073741811;      // 0x140737b74
    memset((void *)v118, 0, 0x38);
    v120 = (*(_DWORD *)(a1 + 24528) != 0) ? 8 : 0;
    *(_DWORD *)v118 = v120;                    // 0x140737bc0
    *(_BYTE *)(v118 + 4) = (*(_DWORD *)(a1 + 24528) != 0);
    return v12;
```

```c
// qcdxkm8480.sys (181.0) | Native ARM64 | ImageBase = 0x140000000
// sub_140044AF0 (.text @ 0x140044b7c..0x140044c40): A8xHwlDeviceSubmitCommandToHwQueue
v13 = ((v4 + 3) >> 2) + 14; // 14-DWORD header + IB1 payload DWORDS @ 0x140044b7c
if (v13 > v8[1]) {
    sub_140012768("A8xHwlDeviceSubmitCommandToHwQueue: numDwordsToAdd (%d) is greater than User Queue data size (%d)",
                  v13, v8[1]);
    return sub_1402275F0(0);
}
v42[0] = 0x15CA1AB1ELL;                        // Ring descriptor magic @ 0x140044bec
LODWORD(v42[1]) = ((v4 + 3) >> 2) + 14;        // Total DWORDs
HIDWORD(v42[1]) = 1;                           // Version/packet count
*(_QWORD *)((char *)&v42[2] + 4) = v1;         // Progress fence / GPU VA
*(_QWORD *)((char *)&v42[3] + 4) = v6;
HIDWORD(v42[4]) = v5;
v42[5] = v2;
LODWORD(v42[6]) = v3 >> 2;                     // IB1 size in DWORDs
HIDWORD(v42[6]) = v4 >> 2;
```

### 1.4 `141.366` & `172.2` vs `181.0` Logic Changes & Compatibility Notes

1. **Three-Way Version Evolution (`141.366` -> `172.2` -> `181.0`)**:
   - **PE / Section Growth**: `5,650,928 B` (`141.366`, 11 sections, no `fothk`) -> `6,868,032 B` (`172.2`, adds `fothk` @ `0x140232000`, moves `DxKmdAto` to `0x140001000`) -> `8,438,576 B` (`181.0`, `fothk` @ `0x1402c8000`, `.text` grows `+0x96e08` B).
   - **UMD/KMD Private ABI Minor Bump (`UMDRIVERPRIVATE` `1840` B)**: `141.0` expected **`4.59`** -> `172.2` (`0x140634760` / `0x140635050`) emitted **`4.61` (`0x3D00000004`)** -> `181.0` (`0x140736c40`) emits **`4.63` (`0x3F00000004`)**.
   - **WDDM 3.2 & `NativeFence`**: All three declare `sizeof(DRIVER_INITIALIZATION_DATA) = 69640` (`0x11008`, `141.366` at `0x140719018`, `172.2` at `0x140014fb8`, `181.0` at `0x140016744`) and expose `WDDMDEVICECAPS = 0x3200` (WDDM 3.2) when supported by OS build. In both `172.2` (`0x1406346E0` L1547) and `181.0` (`0x14073921c`[34] -> `0x1407391f0`), `DxgkDdiQueryAdapterInfo` `case 34` returns `STATUS_INVALID_PARAMETER` (`0xC000000D`), while **`case 37` (`0x140737b68`/`0x140737b6c`) handles `DXGKQAITYPE_NATIVE_FENCE_CAPS`**.
   - **`UpdateGpuVirtualAddress` / `MapGpuVirtualAddress`**: String searches confirm `qcdxkm8480.sys` implements page-table updates via `MMUMapVirtualAddressWithPTR` / `UpdateGPUPageTablesState` and `ReserveGpuVirtualAddressRange` rather than named `UpdateGpuVirtualAddress` strings.
   - **ACPI / `.bin` Extension Parsing**: `141.366` paired with 9-tag `qcdxkmbase8750.bin` (`CHDV` present, `G1MD..G3MD`), whereas `172.2` and `181.0` pair with 12-tag `qcdxkmbase8480*.bin` (`CHDV` dropped; `G4MD`, `G5MD`, `G6MD`, `GOMD` added) plus extension binary `ENGS`/`PMCL` fallback paths (`0x140731f80`).
2. **Xiaomi 15 (`dada`, Adreno 830 `0x70D500` / `0xD5000014`) Compatibility**:
   - `qcdxkm8480.sys` reads GPU `ChipID`/`RevID` dynamically from ACPI/HW (`A8xHwlDeviceGetChipInfo`) rather than a hardcoded `0x70D500` literal, so `qcdxkm8480.sys` itself targets Glymur (`0x0F36`/`0x0FF5` ACPI boards + `.bin` tables) rather than SM8750 (`dada`). Open-source `qcdxkm8750.sys` (`32.0.8750.97`) bridges this gap on `dada` by implementing WDDM `0x11007` + `HwQueue` (`0x15CA1AB1E`) and defaulting `ChipIdOverride` to `0x70D600` for `181.0` UMDs.

---

## 2. `libgsluser.dll` (User-Mode GSL Thunk / D3DKMT Bridge)

### 2.1 Metadata

| Property | `181.0` (`qcdx8480/libgsluser.dll`) | `141.0` (`qcdx8750/libgsluser.dll`) |
|---|---|---|
| **File Size** | 7,684,912 B | 5,828,080 B |
| **SHA-256** | `ab22be99c8dfeb0862d5703cac1882b26062d7a85d64b8b649d8ae489a388241` | `2052fc8ebe955482c360b9e7e8d23f7240412b8da1535fbffa576ef50dcea54f` |
| **Machine / Magic / CHPE** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** |
| **ImageBase / EP** | `0x180000000` / `0x1802bbc40` | `0x180000000` / `0x1801d6f20` |
| **FileVersion / ProdVer** | `32.0.181.0` / `0897.3.0.0.0` | `32.0.141.0` / `0858.9.0.0.0` |
| **Exports / Imports** | 228 exports / `KERNEL32(59)`, `ADVAPI32(6)`, `USER32(2)`, UCRT(54) | 228 exports / `KERNEL32(59)`, `USER32(2)`, UCRT(55) — **no `ADVAPI32`**, had `.qcdxw` (`0x180596000`) |
| **CHPE v2 `CodeMap` (`181.0`)** | `[0] ARM64 0x180001000..0x1802cd834`; `[1] ARM64EC 0x1802ce000..0x1805bdbd8`; `[2] x86 0x1805be000..0x1805bfe10`; `[3] ARM64EC 0x1805c0000..0x1805c0090` | `[0] ARM64 0x180001000..`; `.hexpthk 0x180402000`; `fothk 0x180403000`; `.qcdxw 0x180596000` |

### 2.2 Internal Architecture, Key Entry Points & Subsystems

`libgsluser.dll` is the ARM64X user-mode GSL (Graphics Support Library) thunk used by Vulkan (`qcvkarm64xum.dll`), OpenCL (`OpenCL_adreno.dll`, `CB.dll`), `adreno_utils.dll`, and `q3dtools_adreno.dll`. Key native ARM64 (`ImageBase = 0x180000000`) subsystems:

1. **Dynamic `D3DKMT*` Binder (`initialize_function_pointers` @ `0x1802AF9F0`)**: Loads `gdi32.dll` and resolves `D3DKMT*` entry points via `GetProcAddress`, including `D3DKMTQueryAdapterInfo`, `D3DKMTCreateDevice`, `D3DKMTCreateContextVirtual`, `D3DKMTCreateHwQueue`, `D3DKMTSubmitCommandToHwQueue`, `D3DKMTCreatePagingQueue`, `D3DKMTCreateAllocation`, `D3DKMTMapGpuVirtualAddress`, `D3DKMTMakeResident`, etc.
2. **Adapter Enumeration & `UMDRIVERPRIVATE` Validation (`ioctl_win_on_arm_query_adapter_info` @ `0x1802B5990`)**: Enumerates WDDM adapters, queries `KMTQAITYPE_UMDRIVERPRIVATE` (`1840` bytes) and `KMTQAITYPE_ADAPTERTYPE` (`15`, checking `flags & 1`), checks major version `4` and minor version **`63` (`0x3F`)**, and configures GPU VA bounds (`v24 == 47 -> [minApp, 0x7FFEFFFFFFFF]`, `v24 == 48 -> [0x800000000000, 0xFFFEFFFFFFFF]`, else `[0x160000000, maxApp]`).
3. **RevID -> ChipID & UBWC Mode Mapping (`conv_revid_to_chipid` @ `0x1802B0838`, `sub_1802B6940`)**:
   - Maps `37` hardware `rev_id` values to canonical `chip_id`s: Adreno 5xx/6xx (`0x0100010A..0x0500080A`), 7xx (`0xC312000A..0xC5120014`), 8xx (`0xD310010A -> 0x44030A10`, `0xD420020A -> 0x44041420`, `0xD600010A -> 0x44060010`, `0xD600020A -> 0x44060020`, `0xD600030A -> 0x44060030`, `0xD603020A/030A`, and `0xD700010A..0xD7000414 -> 0x44070010..0x44070041`).
   - `sub_1802B6940` (`get_ubwc_mode_from_chip_id`) maps all `0x4403xxxx..0x4407xxxx` Adreno 8xx IDs to UBWC mode `8`, `0x43030C00/0x43050C0x` to `9`, and logs `"Unknown chip id (%u) when getting UBWC mode"` (fallback `2`) otherwise.
4. **GSL API & WDDM 3.2 Context/HwQueue/Syncobj (`0x1800168a0`..`0x1802ba9d0`)**: Implements `gsl_library_open` (`0x1800168a0`), `gsl_device_open` (`0x180017070` -> `0x180017080`), `gsl_device_getinfo_ext` (`0x180019120`), `gsl_context_create` (`0x180019fe0` -> `0x1802ba200` calling `D3DKMTCreateContextVirtual` + `D3DKMTCreateHwQueue` when `dword_18074C158 & 1`), and `gsl_syncobj_create_external` (`0x1800158e0`).

### 2.3 Key Decompiled Pseudocode

```c
// libgsluser.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_1802B5990 (.text @ 0x1802b5b78..0x1802b5dc8): ioctl_win_on_arm_query_adapter_info
v47 = 1840;                                    // UMDRIVERPRIVATE size = 0x730
*((_QWORD *)&v26 + 1) = &v47;
DWORD1(v26) = 0;                               // KMTQAITYPE_UMDRIVERPRIVATE
LODWORD(v27) = 1840;
v10 = qword_18074BF68(&v26);                   // D3DKMTQueryAdapterInfo @ 0x1802b5ba8
if (v48 != 4) {
    os_alog(2, "Adreno-GSL", 0, 649, "ioctl_win_on_arm_query_adapter_info",
            "Warning: UMD/KMD major version mismatch! o/p: %u, expected: %u\n", v48, 4);
    return 0;
}
if (v49 != 63)                                 // 181.0 expects 4.63 (141.0 expected 4.59)
    os_alog(2, "Adreno-GSL", 0, 658, "ioctl_win_on_arm_query_adapter_info",
            "Warning: UMD/KMD minor version mismatch! o/p: %u, expected: %u\n", v49, 63);
if (v24 == 47)      { v12 = 0x7FFEFFFFFFFFLL; v18 = v13; v19 = v12; }
else if (v24 == 48) { v18 = 0x800000000000LL; v19 = 0xFFFEFFFFFFFFLL; }
else                { v13 = 0x160000000LL;    v18 = v13; v19 = v12; }
```

```c
// libgsluser.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_1802B0838 (.text @ 0x1802b0838..0x1802b0f04): conv_revid_to_chipid (tail + fallback)
case 0xD700010A: return 0x44070010; // 1141309456
case 0xD7000114: return 0x44070011; // 1141309457
case 0xD700020A: return 0x44070020; // 1141309472
case 0xD7000214: return 0x44070021; // 1141309473
case 0xD700030A: return 0x44070030; // 1141309488 (NEW in 181.0)
case 0xD7000314: return 0x44070031; // 1141309489 (NEW in 181.0)
case 0xD700040A: return 0x44070040; // 1141309504 (NEW in 181.0)
case 0xD7000414: return 0x44070041; // 1141309505 (NEW in 181.0)
default:
    // Note: 141.0 called .qcdxw sub_180596000() here; removed in 181.0!
    os_alog(2, "Adreno-GSL", 0, 560, "conv_revid_to_chipid", "Unsupported rev_id = %u", a1);
    return 0;
```

```c
// libgsluser.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_1802BA200 (.text @ 0x1802ba2ac..0x1802ba330): d3dkmt_context_create (WDDM HwQueue path)
v14 = dword_18074C158 & 1;                     // HAGS / HwQueue enabled flag
v19 = 64;                                      // sizeof(PrivateDriverData) = 64 B
v18[2] = v33;
HIDWORD(v18[1]) = ((v4 & 0x10000) != 0) | (4 * (((v4 & 0x1000) != 0) | (4 * v14) & 7));
qword_18074C010(v18, v8);                      // D3DKMTCreateContextVirtual @ 0x1802ba2f0
if (v14 != 0) {
    v22[0] = HIDWORD(v20);                     // hHwContext
    v22[1] = (v4 & 0x1000) != 0;               // Scheduling priority/flags
    v22[2] = 64;                               // PrivateDriverDataSize
    v22[3] = v33;
    if ((qword_18074BF78(v22) & 0x80000000) != 0) // D3DKMTCreateHwQueue @ 0x1802ba328
        os_alog(2, "Adreno-GSL", 0, 987, "d3dkmt_context_create",
                "Warning: D3DKMTCreateHwQueue failed");
}
```

### 2.4 `141.0` vs `181.0` Logic Changes & Adreno 830 (`0x70D500` / `0xD5000014`) Impact

1. **`.qcdxw` Shim Section Removed**: `141.0` carried a custom executable section `.qcdxw` (`0x180596000`, `sub_180596000`) invoked as the fallback inside `conv_revid_to_chipid` (`0x1801CCD00`). `181.0` stripped `.qcdxw` completely; unknown `rev_id` values immediately log `"Unsupported rev_id = %u"` and return `0`.
2. **`UMDRIVERPRIVATE` Version Bump (`4.59` -> `4.63`) & Registry Imports**: `181.0` added `ADVAPI32.dll` (`6` imports) and bumped the expected `UMDRIVERPRIVATE` minor version from `59` (`141.0` at `0x1801cefa0`) to `63` (`181.0` at `0x1802b5ba8`), matching `qcdxkm8480.sys` `181.0`.
3. **New `0xD7...` Silicon IDs, Still Missing `0xD5000014` (`Adreno 830` R1)**: `181.0` added 4 new `0xD70003xx`/`0xD70004xx` revisions (`0x44070030..41`), **but neither `141.0` nor `181.0` includes `0xD5000014` (`0x44050001`)**. Consequently, on Xiaomi 15 (`dada`), `qcdxkm8750.sys` (`32.0.8750.97`) must spoof `RevID` / `ChipId` (`0x70D600` -> `0xD600010A` -> `0x44060010`) so `conv_revid_to_chipid` and `get_ubwc_mode_from_chip_id` (returning UBWC mode `8`) succeed cleanly.

---

## 3. `adreno_utils.dll` (Surface Alignment & GPU Memory Layout Library)

### 3.1 Metadata

| Property | `181.0` (`qcdx8480/adreno_utils.dll`) | `141.0` (`qcdx8750/adreno_utils.dll`) |
|---|---|---|
| **File Size / SHA-256** | 649,520 B / `e9b7cfe8011211f88ee96174c205d21113ef884c251a7094c459754684d25cfe` | 597,488 B / `a64a409b5d937120d30f3d47788af4e6214a875bc448f622d149acac20d5b8a7` |
| **Machine / Magic / CHPE** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** |
| **ImageBase / EP** | `0x180000000` / `0x18001f7e0` | `0x180000000` / `0x18001dd70` |
| **FileVersion / ProdVer** | `32.0.181.0` / `0897.3.0.0.0` | `32.0.141.0` / `0858.9.0.0.0` |
| **Exports / Imports** | **25** exports / `libgsluser(9)`, `KERNEL32(25)`, UCRT(23) | **24** exports / `libgsluser(9)`, `KERNEL32(25)`, UCRT(22) |
| **CHPE v2 `CodeMap` (`181.0`)** | `[0] ARM64 0x180001000..0x180030e3c`; `[1] ARM64EC 0x180031000..0x18006b91c`; `[2] x86 0x18006c000..0x18006d1a0`; `[3] ARM64EC 0x18006e000..0x18006e070` | `[0] ARM64 0x180001000..`; `.hexpthk 0x18006c000`; `fothk 0x18006d000` |

### 3.2 Internal Architecture, Key Entry Points & Subsystems

`adreno_utils.dll` computes Adreno-specific pitch/height/slice alignments, UBWC metadata offsets, and UUID generation for Vulkan/OpenCL/D3D UMDs (`ImageBase = 0x180000000`, native `ARM64` view):

- **Lazy ChipID Probe (`sub_18000FCF8` -> `ReadGpuID_from_kgsl`)**: Opens `libgsluser.dll` (`gsl_library_open` -> `gsl_device_open` -> `gsl_device_getinfo`), caches `chip_id` in `dword_18009813C`, and classifies GPU Family (`7` for Gen8 `0x44xxxxxx`, etc.).
- **Surface Alignment & Memory Layout Engine**: `adreno_init_memory_layout` (`0x18001a070`), `adreno_init_single_level_surface` (`0x18001e0c0`), `adreno_init_multi_level_surface` (`0x18001ebb0`), `compute_fmt_aligned_width_and_height` (`0x180016060`), `get_gpu_pixel_alignment` (`0x180019fe0` -> `0x180012780`).
- **UBWC Support Predicate (`isUBWCSupportedByGpu` @ `0x180018be0`)**: Evaluates format ID (`a1`) and `chip_id` (`dword_18009813C`) / family (`dword_18009AF74`).
- **NEW 25th Export `adreno_get_aligned_width` (`0x18001a030`)**: Queries the aligned pixel width field directly from an initialized Adreno memory-layout descriptor (`magic == 0xDA7ACA5E` = `(int32_t)-629487010`).

### 3.3 Key Decompiled Pseudocode

```c
// adreno_utils.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// adreno_get_aligned_width (.text @ 0x18001a030..0x18001a068): NEW 25th export in 181.0
__int64 __fastcall adreno_get_aligned_width(__int64 a1)
{
    unsigned int v1 = 0;                       // 0x18001a030
    if (a1 != 0) {
        _DWORD *v2 = (_DWORD *)(a1 + *(unsigned int *)(a1 + 16)); // header offset
        if (*v2 == 0xDA7ACA5E /* -629487010 */ && v2[17] != 0) // 0x18001a03c..0x18001a040
            return (unsigned int)v2[28];       // aligned width @ layout+0x70
    }
    return v1;
}
```

```c
// adreno_utils.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_18000FCF8 (.text @ 0x18000fcf8..0x18001036c): ReadGpuID_from_kgsl & Adreno 8xx classification
// Reads GSL device info -> caches dword_18009813C; maps Adreno 830 (0x44050000/0x44050001) & 8xx -> Family 7
if (dword_18009813C > 1140917248 /* 0x44010000 */) {
    if ( /* ... */
        && (unsigned int)(dword_18009813C - 1141178368 /* 0x44050000 */) > 1 // includes 0x44050001!
        && (unsigned int)(dword_18009813C - 1141309456 /* 0x44070010 */) > 0x31
        && (unsigned int)(dword_18009813C - 1141243920 /* 0x44060010 */) > 0x20
        /* ... */ )
        goto fallback;
    v3 = 7; // Gen8 / Adreno 8xx family @ 0x1800100f4
}
```

```c
// adreno_utils.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// get_device_uuid (.text @ 0x180013440..0x1800134a4): Vendor-prefixed 16-byte device UUID builder
if (a2 < 16) {
    os_alog(1, "Adreno-UNKNOWN", 0, 2667, "get_device_uuid", "Length of uuid array is too small");
    return 0xFFFFFFFFLL;
}
a1[0] = 20803;   // 0x5143 ('QC')
a1[1] = a3;      // chip_id
a1[2] = a4;      // slice / variant
a1[3] = a5;      // revision
return 0;
```

### 3.4 `141.0` vs `181.0` Logic Changes & Adreno 830 (`0x70D500` / `0x44050001`) Support

1. **New 25th Export `adreno_get_aligned_width` (`0x18001a030`)**: `141.0` had 24 exports; `181.0` adds `adreno_get_aligned_width`, reading `v2[28]` from the `0xDA7ACA5E` memory-layout block for callers needing aligned pixel pitch without walking internal layout fields.
2. **Expanded `0x4407xxxx` Coverage & Full `0x44050001` Retention**: Both `141.0` and `181.0` explicitly handle Adreno 830 (`0x44050000` / `0x44050001` = `1141178368..1141178369`) in `sub_18000FCF8` (family `7`), `get_gpu_pixel_alignment_0` (`0x180012780` -> `64`-pixel alignment), and `isUBWCSupportedByGpu` (`0x180018be0`), while `181.0` widens the `0x44070010..0x44070041` range (`> 0x31` bitmask) to cover new `0xD7...` variants.

---

## 4. `qcdxsdarm64x.dll` (GPU Statistics & GGPM/Metrics UMD — ARM64X)

### 4.1 Metadata

| Property | `181.0` (`qcdx8480/qcdxsdarm64x.dll`) | `141.0` (`qcdx8750/qcdxsdarm64x.dll`) |
|---|---|---|
| **File Size / SHA-256** | 6,259,432 B / `e4b91485a549e9925bbed6364b9135260de331a568d27aa7dc984a88f9dea630` | 6,316,016 B / `be19e90d93196d9a64f8dfd64a5c7a7b8306080f0cbb071052170700bd29ad51` |
| **Machine / Magic / CHPE** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** |
| **ImageBase / EP** | `0x180000000` / `0x1800e84f0` | `0x180000000` / `0x1800eafc0` |
| **FileVersion / ProdVer** | `32.0.181.0` / `101.0.0.0.0` | `32.0.141.0` / `70.0.0.0.0` |
| **Exports / Imports** | **13** exports / `KERNEL32(116)`, `ADVAPI32(6)`, `WINMM(3)`, `SHLWAPI(1)` | **12** exports / `KERNEL32(116)`, `ADVAPI32(6)`, `WINMM(3)`, `SHLWAPI(1)` |
| **CHPE v2 `CodeMap` (`181.0`)** | `[0] ARM64 0x180001000..0x1801dfbd8`; `[1] ARM64EC 0x1801e0000..0x1803cb66c`; `[2] x86 0x1803cc000..0x1803cd0e0` | `[0] ARM64 0x180001000..`; `.hexpthk 0x1803e5000..0x1803e50d0` |

### 4.2 Internal Architecture, Key Entry Points & Subsystems

`qcdxsdarm64x.dll` implements Qualcomm's GPU Statistics UMD (`GpuStatisticsDriverName` in INF) and GGPM (Global GPU Performance Monitor) metrics engine (native `ARM64` view, `ImageBase = 0x180000000`):

1. **Statistics UMD Interface (`InitializeQcSd` @ `0x180031d80`, `QcExecUmdOp` @ `0x180031b30`)**:
   `InitializeQcSd` (`version == 1`, sub-ops `1..4`) fills an 11-to-19 slot callback table gated by interface level `>= 0xA / 0xB / 0xC` (`sub_18000A3C0`..`sub_18000BD00`) and reports version `{1, 14}` in `case 3`. `QcExecUmdOp` (`*(a1+8) == 9, *(a1+16) == 1`) copies a `224`-byte (`14 * 16`) `D3DKMT*` function-pointer table into the global adapter state (`v3+8..v3+232`), including `D3DKMTEscape` at `qword_18058F268`.
2. **GGPM / MetricsAPI (`metricsapi_init` @ `0x180052770`, `metricsapi_GetCountableNameToId` @ `0x180054100`)**:
   Initializes `PerformanceMonitorFactory` (`sub_18004AB08` @ `0x18004ab08` -> `sub_18005D1E0`), enumerates active blocks/countables, and optionally honors `"GGPM_BLOCKING_PIPE"` (`sub_1800106f0`).
3. **Power/Thermal Escape Queries (`sub_1800E1778`, `sub_1800E27A8`, `sub_1800E3240`)**:
   Issues `D3DKMTEscape` (`0x300000040`, `0x1000000800000003`) for power-state descriptors (`getPowerStateDescriptor`), returning developer-mode errors (`status == 3`) when restricted.
4. **ChipID Lookup & Per-Chip Block/Metric Tables (`sub_1800E40A0`, `sub_1800710D8`, `sub_1800106F0`)**:
   `sub_1800E40A0` translates raw `ChipID` (`*(a1+8)`) into an internal GGPM device enum (`1..63`), which `sub_1800710D8` maps to 4 block descriptor tables (`&unk_180405F50` for `1..30`, `&unk_180406980` for `31..32`, `&unk_18040FFC0` for `33..45`, `&unk_180418DA0` for `46..63`).

### 4.3 Key Decompiled Pseudocode

```c
// qcdxsdarm64x.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_1800E40A0 (.text @ 0x1800e40a0..0x1800e4244): ChipID -> GGPM Device Enum Mapper
unsigned int v2 = *(_DWORD *)(a1 + 8);
if (v2 > 0x60C523) {
    if (v2 > 0x70D530) {
        if (v2 == 0x70D600 /* 7394816 */) { *a2 = 61; return a2; } // 141.0: 55
        if (v2 == 0x70D603 /* 7394819 */) { *a2 = 62; return a2; } // NEW in 181.0!
        if (v2 != 0x70D700 /* 7395072 */) { *a2 = 0;  return a2; } // 141.0: 56
        v4 = 63;
    } else {
        switch (v2) {
        case 0x70D314u: *a2 = 52; return a2;   // 141.0: 47
        case 0x70D430u: v4 = 54;  break;       // NEW in 181.0!
        case 0x70D520u: v4 = 59;  break;       // Adreno 830 desktop/variant (141.0: 53)
        case 0x70D530u: *a2 = 60; return a2;   // Adreno 830 variant (141.0: 54)
        default:        *a2 = 0;  return a2;   // 0x70D500 / 0xD5000014 returns 0!
        }
    }
}
```

```c
// qcdxsdarm64x.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_1800106F0 (.text @ 0x18001076c..0x180010890): GGPM Performance Monitor Device Gate
v4 = *(_DWORD *)(v0 + 108);                    // Adapter ChipID
if (v4 == 0x5002B2 /* 5243570 */) {
    // Legacy Adreno 5xx/6xx path
} else {
    if (v4 != 0x60C312 /* 6341394 */ && v4 != 0x60C512 /* 6341906 */
     && v4 != 0x70D600 /* 7394816 */ && v4 != 0x70D700 /* 7395072 */)
        goto LABEL_34;                         // E_FAIL (0x80004005): 0x70D500 rejected!
    *(_DWORD *)(v0 + 328) = 1;
    // Initializes off_180588F90 PerformanceMonitorFactory & "GGPM_BLOCKING_PIPE"
}
```

```c
// qcdxsdarm64x.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// metricsapi_GetCountableNameToId (.text @ 0x180054100): NEW 13th export in 181.0
__int64 metricsapi_GetCountableNameToId(__int64 *a1, char *a2, __int64 a3, ...)
{
    if (*a1 == 0) return -2;                   // Handle not initialized
    // Normalizes countable string -> looks up hash/tree -> resolves GL/KGSL block & countable IDs
    GLMappedBlockId = metricsapi_GetGLMappedBlockId(...);
    // ... returns mapped blockId + countableId
}
```

### 4.4 `141.0` vs `181.0` Logic Changes & Adreno 830 (`0x70D500` / `0xD5000014`) Check

1. **New 13th Export `metricsapi_GetCountableNameToId` (`0x180054100`)**: Added across all three architectures (`qcdxsdarm64x.dll`, `qcdxsdchpe.dll`, `qcdxsdx86.dll`) to translate human-readable counter names directly into `(block_id, countable_id)` pairs.
2. **Expanded ChipID Tables**: `sub_1800E40A0` (`181.0`) vs `sub_1800E47D8` (`141.0`) adds `0x60C523` (`45`), `0x70D430` (`54`), and `0x70D603` (`62`), shifting `0x70D520`/`0x70D530`/`0x70D600`/`0x70D700` to enum IDs `59..63`.
3. **Adreno 830 (`0x70D500` / `0xD5000014`) vs `0x70D600`**: Even though `"Qualcomm(R) Adreno(TM) 830"` / `"Adreno (TM) 830"` exist in `.rdata` (`0x180434040` / `0x18046c150`, for `0x70D520`/`0x70D530`), regex/code search confirms **zero occurrences of `0x70D500`, `0xD5000014`, or `0x44050001`** in `qcdxsdarm64x.dll`. Both `sub_1800E40A0` and the GGPM gate `sub_1800106F0` reject `0x70D500`, while `0x70D600` (`7394816`) succeeds in both!

---

## 5. `qcdxsdchpe.dll` (GPU Statistics & Metrics UMD — x86 CHPE v4)

### 5.1 Metadata

| Property | `181.0` (`qcdx8480/qcdxsdchpe.dll`) | `141.0` (`qcdx8750/qcdxsdchpe.dll`) |
|---|---|---|
| **File Size / SHA-256** | 3,889,336 B / `4205c0c6a19ecfaccfaf431de92e01e4c26664a1dde150cad057f941e5fe2adf` | 3,850,736 B / `1fbe8e8e9043ce2b2017a7d60314b4bb280d4e100a06a8c01a5a08989bdcfe45` |
| **Machine / Magic / CHPE** | `0x014C` / `0x10B` / **x86 CHPE v4** | `0x014C` / `0x10B` / **x86 CHPE v4** |
| **ImageBase / EP** | `0x10000000` / `0x1004ecc0` | `0x10000000` / `0x1004da70` |
| **FileVersion / ProdVer** | `32.0.181.0` / `101.0.0.0.0` | `32.0.141.0` / `70.0.0.0.0` |
| **Exports / Imports** | **13** exports (`.hexpthk` `0x10296000..0x102960c0`) / 32 API-set DLLs | **12** exports (`.hexpthk` `0x1028e000..0x1028e0b0`) / 32 API-set DLLs |
| **CHPE v4 `CodeMap` (`181.0`)** | `[0] ARM64EC (bits=1) 0x10001000..0x10283d70`; `[1] x86 (bits=0) 0x10284000..0x1028f8af`; `[2] ARM64EC (bits=1) 0x10290000..0x102950a4`; `[3] x86 .hexpthk (bits=0) 0x10296000..0x102960d0` | Equivalent 4-region CHPE v4 layout (`ImageBase = 0x10000000`) |

### 5.2 Internal Architecture, Key Entry Points & Subsystems

`qcdxsdchpe.dll` serves WOW64/CHPE callers (`GpuStatisticsDriverNameWow` = `qcdxsdchpe.dll` / `qcdxsdx86.dll` under 32-bit processes on Windows on ARM). Capstone verification of `CodeMap` (`0x102f3090`, `ImageBase = 0x10000000`) shows:
- **`x86` View (`bits=0`, `0x10284000..0x1028f8af` & `.hexpthk` `0x10296000..0x102960d0`)**: Hosts 32-bit x86 CRT startup/security helpers (e.g., `0x10284000` raising `0xC0000409` fastfail) and all **13 exported fast-forward thunks** (`mov edi, edi; push ebp; mov ebp, esp; pop ebp; nop; jmp <ARM64EC>`).
- **`ARM64EC` View (`bits=1`, `0x10001000..0x10283d70` & `0x10290000..0x102950a4`)**: Hosts `AddressOfEntryPoint` (`0x1004ecc0`) and the compiled ARM64EC ILP32 implementations of `InitializeQcSd` (`0x10032a00`, counterpart to `qcdxsdarm64x.dll`'s native `InitializeQcSd`), `QcExecUmdOp` (`0x10032ad0`), `metricsapi_GetCountableNameToId` (`0x100decf0`), and `metricsapi_init` (`0x100e0340`).
- **IDA / Hex-Rays Decompilation Constraint on PE32 CHPE v4**: Because `qcdxsdchpe.dll` carries a standard PE32 header (`Machine = 0x014C`, `Magic = 0x10B`), IDA Pro's PE loader selects the **32-bit x86 processor module** for the entire image and cannot directly auto-decompile `CodeMap` `bits=1` (`ARM64EC`) body pages (such as `0x1004ecc0`, `0x10032a00`, `0x100decf0`) without a custom CHPE v4 segment-splitting loader override (switching processor mode to AArch64 + ILP32 on `bits=1` ranges). Accordingly, the pseudocode below pairs the directly disassembled x86 `.hexpthk`/CRT dispatch with C pseudocode reconstructed from Capstone ARM64EC disassembly of the `bits=1` target routines.

### 5.3 Key Decompiled / Disassembled Export Dispatch

```c
// qcdxsdchpe.dll (181.0) | Dual View: x86 .hexpthk -> ARM64EC (ILP32) | ImageBase = 0x10000000
// Reconstructed from Capstone x86-32 (.hexpthk / 0x10284000) & ARM64EC CodeMap (bits=1)

// [x86 view @ .hexpthk 0x10296000..0x102960c0]: fast-forward export thunks
// Each 16-byte slot executes: mov edi,edi; push ebp; mov ebp,esp; pop ebp; nop; jmp <ARM64EC_target>
int __cdecl metricsapi_GetCountableNameToId_thunk(
    uint32_t *hMetrics, char *name, uint32_t a3, uint32_t a4, uint32_t outBlock, uint32_t outCnt)
{
    return ((int (*)(uint32_t *, char *, uint32_t, uint32_t, uint32_t, uint32_t))0x100decf0)(
        hMetrics, name, a3, a4, outBlock, outCnt); // @ 0x10296007 -> ARM64EC 0x100decf0
}

// Remaining .hexpthk jump targets (@ 0x10296010..0x102960c0):
//   0x10296010 -> 0x100df090 (metricsapi_GetCountablesForMetric)
//   0x10296020 -> 0x100df230 (metricsapi_GetCountablesForMetricByKey)
//   0x10296030 -> 0x100df5a0 (metricsapi_GetGLMappedBlockId)
//   0x10296040 -> 0x100df660 (metricsapi_GetKGSLMappedBlockId)
//   0x10296050 -> 0x100df720 (metricsapi_GetMetricIDByKey)
//   0x10296060 -> 0x100df960 (metricsapi_GetMetricValue)
//   0x10296070 -> 0x100dfd20 (metricsapi_GetMetricValueByKey)
//   0x10296080 -> 0x100e0270 (metricsapi_SetLopcState)
//   0x10296090 -> 0x100e02a0 (metricsapi_destroy)
//   0x102960a0 -> 0x100e0340 (metricsapi_init)
//   0x102960b0 -> 0x10032a00 (InitializeQcSd)
//   0x102960c0 -> 0x10032ad0 (QcExecUmdOp)

// [ARM64EC view @ .text 0x10032a00..0x10032aa4]: InitializeQcSd (ILP32, WPP trace + E_INVALIDARG guard)
uint32_t __fastcall InitializeQcSd_arm64ec(uint32_t pOpenAdapterData)
{
    uint32_t status;
    if (dword_1033F2A0 != (uint32_t)&dword_1033F2A0 && ((*(uint32_t *)(dword_1033F2A0 + 0x1C) >> 3) & 1))
        sub_1000bdd0(*(uint64_t *)(dword_1033F2A0 + 0x10), 0xC, &unk_102A5590); // WPP entry trace @ 0x10032a48
    if (pOpenAdapterData != 0)
        status = sub_100086a0(pOpenAdapterData);   // @ 0x10032a58 -> populates UMD callback table
    else
        status = 0x80070057u;                      // E_INVALIDARG literal @ 0x10032aa8
    if (dword_1033F2A0 != (uint32_t)&dword_1033F2A0 && ((*(uint32_t *)(dword_1033F2A0 + 0x1C) >> 3) & 1))
        sub_1000bdd0(*(uint64_t *)(dword_1033F2A0 + 0x10), 0xD, &unk_102A5590); // WPP exit trace @ 0x10032a90
    return status;
}

// [ARM64EC view @ .text 0x10032ad0..0x10032b78]: QcExecUmdOp (ILP32, op=0xA WPP + D3DKMT setup)
uint32_t __fastcall QcExecUmdOp_arm64ec(uint32_t pArgs)
{
    if (dword_1033F2A0 != (uint32_t)&dword_1033F2A0 && ((*(uint32_t *)(dword_1033F2A0 + 0x1C) >> 3) & 1))
        sub_1000bdd0(*(uint64_t *)(dword_1033F2A0 + 0x10), 0xA, &unk_102A5590); // @ 0x10032b18
    return (pArgs != 0) ? sub_10008a80(pArgs) : 0x80070057u; // @ 0x10032b28 / 0x10032b78
}

// [ARM64EC view @ .text 0x100decf0..0x100ded6c]: metricsapi_GetCountableNameToId (NEW in 181.0)
int32_t __fastcall metricsapi_GetCountableNameToId_arm64ec(uint32_t *hMetrics, const char *name)
{
    if (*hMetrics == 0)
        return -2;                                 // @ 0x100ded34: uninitialized handle
    uint32_t len = strlen_arm64ec(name);           // @ 0x100ded58 -> sub_101a2400
    if (len > 0x7FFFFFFFu)
        return -1;                                 // @ 0x100ded6c -> bounds error handler @ 0x100defc4
    return metricsapi_lookup_countable_id(*hMetrics, name, len);
}
```

### 5.4 `141.0` vs `181.0` Logic Changes

- Mirrors `qcdxsdarm64x.dll` identically: expands from **12 -> 13** `.hexpthk` exports via **`metricsapi_GetCountableNameToId` (`0x10296000` [x86] -> `0x100decf0` [ARM64EC])** and updates GGPM chip tables (`0x70D430`, `0x70D603`, `0x70D520/530`, `0x70D600`, `0x70D700`) while still lacking `0x70D500` / `0xD5000014`.

---

## 6. `qcdxsdx86.dll` (GPU Statistics & Metrics UMD — Pure x86)

### 6.1 Metadata

| Property | `181.0` (`qcdx8480/qcdxsdx86.dll`) | `141.0` (`qcdx8750/qcdxsdx86.dll`) |
|---|---|---|
| **File Size / SHA-256** | 1,743,040 B / `b5e9ac5393db51f000f0a0c2ed84ffe72843f9c17106ce98569f4bb47d9d560d` | 1,658,352 B / `279d97cea3cb7dabc0d7b0b763059e6dcf7eb4ce37cc5b2359744236e0935da6` |
| **Machine / Magic / CHPE** | `0x014C` / `0x10B` / Pure 32-bit `x86` (`CHPE = None`) | `0x014C` / `0x10B` / Pure 32-bit `x86` |
| **ImageBase / EP** | `0x10000000` / `0x10022ed0` | `0x10000000` / `0x10022760` |
| **FileVersion / ProdVer** | `32.0.181.0` / `101.0.0.0.0` | `32.0.141.0` / `70.0.0.0.0` |
| **Exports / Imports** | **13** exports (`stdcall` decorated `_metricsapi_*@N`) / `KERNEL32(115)`, `ADVAPI32(6)`, `WINMM(3)`, `SHLWAPI(1)` | **12** exports / `KERNEL32(115)`, `ADVAPI32(6)`, `WINMM(3)`, `SHLWAPI(1)` |
| **Executable Section (`181.0`)** | `.text` (`0x10001000..0x1010655a`) | `.text` (`0x10001000..0x100f088a`) |

### 6.2 Internal Architecture, Key Entry Points & Subsystems

Pure 32-bit `x86` build (`ImageBase = 0x10000000`) of the Statistics/GGPM UMD:
- `InitializeQcSd` (`0x10012f80`) -> `sub_10004750` (`0x10004750`), populating 19 callback slots (`v3[0..18]`) for interface levels `>= 0xA / 0xB / 0xC` and returning `{1, 14}` in `case 3`.
- `QcExecUmdOp` (`0x10012ff0`) -> installs 32-bit `D3DKMT*` thunk pointers (`sub_10008be0` / `sub_100ac590`).
- **New 13th Export**: `_metricsapi_GetCountableNameToId@24` (`0x10076070`).

### 6.3 Key Decompiled Pseudocode

```c
// qcdxsdx86.dll (181.0) | 32-bit x86 | ImageBase = 0x10000000
// sub_10004750 (.text @ 0x10004750..0x100048bd): InitializeQcSd internal dispatcher
if (*a1 != 1) return -2147467259; // E_FAIL @ 0x10004763
dword_1018091C = 1;
dword_10180920 = a1[1];
v2 = sub_10004AD0();
switch (a1[2]) {
case 1:
    v3 = (_DWORD *)a1[3];
    if (!v3) return -2147024809; // E_INVALIDARG
    v3[0] = sub_100052D0; v3[1] = sub_100050D0; v3[7] = sub_10005410;
    v3[2] = sub_10004E80; v3[3] = sub_10005050; v3[5] = sub_10004DC0;
    v3[6] = sub_10005010; v3[8] = sub_10004FD0; v3[9] = sub_100050B0; v3[4] = sub_10004D80;
    if ((unsigned int)dword_10180920 >= 0xA) v3[10] = sub_100051D0;
    if ((unsigned int)dword_10180920 >= 0xB) { v3[11] = sub_10004F80; v3[12] = sub_10005090; v3[13] = sub_10005510; }
    if ((unsigned int)dword_10180920 >= 0xC) { v3[14] = sub_10005730; v3[15] = sub_100055F0; v3[16] = sub_100057D0; v3[18] = sub_10005870; v3[17] = sub_10005690; }
    return 0;
case 3:
    v7 = (_DWORD *)a1[3];
    if (!v7) return -2147024809;
    v7[0] = 1; v7[1] = 14; // Stats interface version 1.14
}
```

### 6.4 `141.0` vs `181.0` Logic Changes

- Size grows `+84,688 B` (`1.66 MB -> 1.74 MB`, `.text` `+0x15cd0 B`); adds **`_metricsapi_GetCountableNameToId@24` (`0x10076070`)** and mirrors the exact same GGPM chip-ID expansion (`0x70D430`, `0x70D603`, `0x70D600`, `0x70D700`, `0x70D520`/`0x70D530`) and `0x70D500` omission seen in `qcdxsdarm64x.dll`.

---

## 7. `qcegparm64x.dll` (Energy / Application Profile UMD — ARM64X)

### 7.1 Metadata

| Property | `181.0` (`qcdx8480/qcegparm64x.dll`) | `141.0` (`qcdx8750/qcegparm64x.dll`) |
|---|---|---|
| **File Size / SHA-256** | **4,168,640 B** / `ffa6a3e5f2f3e5e7f64acbce224e252c3b66621eb74a06b3eda49da35ea5a8e6` | **2,572,784 B** / `4bf465ef5cbc6477cd1522ede778e8fee2d5566ce8e80995c8f8f65bac90adba` |
| **Machine / Magic / CHPE** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** |
| **ImageBase / EP** | `0x180000000` / `0x1800d9700` | `0x180000000` / `0x1800e5ea0` |
| **FileVersion / ProdVer** | `32.0.181.0` / `106.0.0.0.0` | `32.0.141.0` / `67.0.0.0.0` |
| **PDB String** | `C:\Jenkins\ws_cache\13\graphics\adreno-core\sharedlibs\appprofile\build\windowsonsnapdragon\built\adrenoappprofile\ARM64EC\Release\qcegparm64x.pdb` | — |
| **Exports / Imports** | **10** exports / `KERNEL32(83)`, `ADVAPI32(1)` | **3** exports / `KERNEL32(85)`, `ADVAPI32(1)` |
| **Section Delta (`.text` / `.rdata`)** | `.text`: `0x180001000..0x1801ef036` (`0x1ee036` B, **-102,400 B**); `.rdata`: `0x1801f1000..0x1803d92d8` (`0x1e82d8` B, **+1,638,384 B**) | `.text`: `0x180001000..0x180208036` (`0x207036` B); `.rdata`: `0x18020a000..0x1802622e8` (`0x582e8` B) |
| **CHPE v2 `CodeMap` (`181.0`)** | `[0] ARM64 0x180001000..0x1800fd23c`; `[1] ARM64EC 0x1800fe000..0x1801eecd4`; `[2] x86 0x1801ef000..0x1801f00b0` | `[0] ARM64 0x180001000..`; `.hexpthk 0x180209000..0x180209040` |

### 7.2 Internal Architecture, Key Entry Points & Subsystems

`qcegparm64x.dll` is Qualcomm's **Adreno Application Profile (`adrenoappprofile`)** UMD library (native `ARM64` view, `ImageBase = 0x180000000`):

1. **Explaining the 2.57 MB -> 4.17 MB Growth (`+1,595,856 B` / `+62%`)**:
   PE section comparison proves **executable `.text` actually shrank by `-102,400 B` (`-0x19000`)**, while **read-only `.rdata` grew by `+1,638,384 B` (`+0x18FFF0`, from `353 KiB` -> `1,953 KiB`)**. The growth comes entirely from expanding the dual-embedded (ARM64 + ARM64EC) **serialized `GraphicsProfilePrivate` / `GraphicsProfilePublic` protobuf game-profile database** (plus 16 protobuf table chunks referenced by CRT initializer `sub_180003B90` into `qword_1803E3E00`, and 29 executable alias CRC-64 pairs built in `sub_180003F40` into `qword_1803E3DB0`).
2. **Modularized 10-Export API Surface**:
   `181.0` decomposes `141.0`'s monolithic `ApplyApplicationProfile` (`3` exports total) into **10 granular exports**:
   - `ApplyApplicationProfile` (`0x180004f40`), `AppProfApplyNonEmbeddedProfiles` (`0x1800050a0`), `AppProfApplyEmbeddedProfile` (`0x1800050e0`), `AppProfApplyFallbackEmbeddedProfile` (`0x180005140`)
   - `AppProfLookupAppByFingerprint` (`0x180009e40`), `AppProfGetFingerprintProfileCount` (`0x180009f10`), `AppProfGetFingerprintProfileCountForApi` (`0x180009f50`), `AppProfApplyLateBoundAppProfile` (`0x180009fe0`)
   - `AppProfDestroyStruct` (`0x180009bc0`), `ShutdownProtobufLib` (`0x180009cd0`).
3. **CRC-64 Fingerprinting, Registry Profile Loader & XOR Decryptor**:
   - `sub_1800053C8`: Extracts the calling executable stem via `GetModuleHandleA(0)` + `GetModuleFileNameW` (upgraded from `141.0`'s `GetModuleFileNameA`).
   - `sub_1800058D0`: Computes 64-bit CRC-64 hash using table `qword_1802F2DF0` and resolves executable aliases in RB-tree `qword_1803E3DB0`.
   - `sub_1800061C0`: Queries `RegGetValueA` on `HKLM\Software\QCOM\AdrenoControlPanel\ProfilePath` and loads `<stem>-<hash>.bin` via `CreateFileW` + `GetFileTime` (upgraded from `141.0`'s `CreateFileA`).
   - `sub_180006E10`: Decrypts obfuscated profile payloads using a 256-byte XOR key (`byte_1802E8600`) and parses `GraphicsProfilePrivate.pb.cc` / `GraphicsProfilePublic.pb.cc` messages.

### 7.3 Key Decompiled Pseudocode

```c
// qcegparm64x.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// ApplyApplicationProfile (.text @ 0x180004f40..0x180005088): Refactored orchestrator
v7 = *(_BYTE **)(v2 + 56);                     // Optional explicit app-name override
*(_QWORD *)(v2 + 40) = 0x100000000LL;
if (v7 != nullptr && *v7 != 0) {
    *(_DWORD *)(v2 + 80) = 1;
    v8 = sub_1800058D0(v7);                    // CRC-64 + alias RB-tree lookup
    v9 = sub_180005AF0(*(unsigned int *)(v6 + 16), v8, &v18, &v19);
} else {
    *(_DWORD *)(v2 + 80) = 0;
    sub_1800053C8(v20);                        // GetModuleFileNameW -> stem extraction
    v14 = sub_1800058D0(v21 <= 0xF ? v20 : v20[0]);
    v15 = sub_180005AF0(*(unsigned int *)(v6 + 16), v14, &v18, &v19);
}
// Then checks external HKLM\Software\QCOM\AdrenoControlPanel\ProfilePath overrides:
return sub_1800061C0(v4, v5, v6);              // @ 0x180005070
```

```c
// qcegparm64x.dll (181.0) | Native ARM64 | ImageBase = 0x180000000
// sub_180003F40 (.text @ 0x180003f40..0x180004620): Alias CRC-64 RB-tree initializer
// Inserts 29 pairs (58 uint64s: v41[0..57] -> {alias_crc64, canonical_crc64}) into qword_1803E3DB0
v41[0] = 0x8B3F325E5B0EC94EuLL; v41[1] = 0x014D9AC8CD3ABED4LL; // Game alias -> canonical exe hash
v41[2] = 0x4FF658AD8A0EF417LL;  v41[3] = 0x014D9AC8CD3ABED4LL;
// ... 27 more alias->canonical 64-bit hash pairs ...
qword_1803E3DB0 = v0;                          // RB-tree root @ 0x1800040b0
```

### 7.4 `141.0` vs `181.0` Logic Changes

1. **+7 New Exports & Shader/Runtime Fingerprint Lookup**: `141.0` exported only `ApplyApplicationProfile` (`0x1800129a0`), `AppProfDestroyStruct` (`0x180016750`), and `ShutdownProtobufLib` (`0x180016860`). `181.0` adds late-bound/fingerprint lookup (`AppProfLookupAppByFingerprint`, `AppProfGetFingerprintProfileCount{,ForApi}`, `AppProfApplyLateBoundAppProfile`) backed by 5 per-API RB-trees, plus split embedded vs non-embedded profile application.
2. **Unicode Path Support**: Replaced `GetModuleFileNameA` / `CreateFileA` (`141.0`) with `GetModuleFileNameW` / `CreateFileW` (`181.0`), accounting for the `KERNEL32` import shift (`85 -> 83`).
3. **Database Growth (+1.64 MB `.rdata`)**: Nearly `5.5x` expansion of the embedded encrypted protobuf game-profile database (`0x582e8` -> `0x1e82d8` `.rdata`). Chip-ID agnostic (keyed by app/shader CRC-64 fingerprints, not GPU PCI/Chip ID), so fully compatible with `dada` (`qcdxkm8750.sys`).

---

## 8. `qcegpchpe.dll` (Energy / Application Profile UMD — x86 CHPE v4)

### 8.1 Metadata

| Property | `181.0` (`qcdx8480/qcegpchpe.dll`) | `141.0` (`qcdx8750/qcegpchpe.dll`) |
|---|---|---|
| **File Size / SHA-256** | **2,572,184 B** / `b3e20a27ad4dee2b8b2cdc656bfa82a2906109efa58a34705fb9d2ccdc62b5b3` | **1,848,304 B** / `6cf19f33c6b18b4f30a5d5f52920f34dc4e4f9324502907cdb110eeb05612b7c` |
| **Machine / Magic / CHPE** | `0x014C` / `0x10B` / **x86 CHPE v4** | `0x014C` / `0x10B` / **x86 CHPE v4** |
| **ImageBase / EP** | `0x10000000` / `0x100f8ca0` | `0x10000000` / `0x10112c90` |
| **FileVersion / ProdVer** | `32.0.181.0` / `106.0.0.0.0` | `32.0.141.0` / `67.0.0.0.0` |
| **Exports / Imports** | **10** exports (`.hexpthk` `0x1014f000..0x1014f090`) / 24 API-set DLLs | **3** exports (`.hexpthk` `0x1016b000..0x1016b020`) / 24 API-set DLLs |
| **Section Delta (`.text` / `.rdata`)** | `.text`: `0x10001000..0x1014b3ff` (`0x14a3ff` B, `-0x1c000` B); `.rdata`: `0x10150000..0x1025f1b8` (`0x10f1b8` B, **+806,904 B**) | `.text`: `0x10001000..0x101673ff` (`0x1663ff` B); `.rdata`: `0x1016c000..0x101b61c0` (`0x4a1c0` B) |
| **CHPE v4 `CodeMap` (`181.0`)** | `[0] ARM64EC (bits=1) 0x10001000..0x10149bcc`; `[1] x86 (bits=0) 0x1014a000..0x1014b3ff`; `[2] ARM64EC (bits=1) 0x1014c000..0x1014e0a4`; `[3] x86 .hexpthk (bits=0) 0x1014f000..0x1014f0a0` | Equivalent 4-region CHPE v4 layout (`ImageBase = 0x10000000`) |

### 8.2 Internal Architecture, Key Entry Points & Subsystems

`qcegpchpe.dll` is the 32-bit WOW64/CHPE v4 partner to `qcegparm64x.dll` (`ImageBase = 0x10000000`):
- **`x86` View (`bits=0`, `0x1014a000..0x1014b3ff` & `.hexpthk` `0x1014f000..0x1014f0a0`)**: Provides x86 CRT glue (e.g., `0x1014a000` checking `IsProcessorFeaturePresent(0x17)` / `__fastfail(2)`) and 10 fast-forward `.hexpthk` thunks (`0x1014f000..0x1014f090`) that jump directly into the `ARM64EC` implementation bodies.
- **`ARM64EC` View (`bits=1`, `0x10001000..0x10149bcc` & `0x1014c000..0x1014e0a4`)**: Hosts `AddressOfEntryPoint` (`0x100f8ca0`) and the single-arch `ARM64EC` (ILP32 32-bit pointer) build of the protobuf database, CRC-64 alias/fingerprint trees, and Unicode profile loader (`GetModuleFileNameW`/`CreateFileW`), explaining why `.rdata` expanded by `+806,904 B` (~half of `qcegparm64x.dll`'s dual ARM64+ARM64EC `+1,638,384 B`).
- **IDA / Hex-Rays Decompilation Constraint on PE32 CHPE v4**: Because `qcegpchpe.dll` carries `Machine = 0x014C` (PE32), IDA's default loader treats the image as 32-bit x86 and cannot directly auto-decompile `CodeMap` `bits=1` (`ARM64EC`) body pages (such as `0x100f8ca0`, `0x100051d0`, `0x1000b6b0`) without a custom CHPE v4 loader relocation/architecture override splitting `bits=0` (`x86`) and `bits=1` (`ARM64EC` ILP32) segments. The pseudocode below combines the disassembled x86 `.hexpthk`/CRT dispatch with C pseudocode reconstructed directly from Capstone ARM64EC disassembly.

### 8.3 Key Disassembled Export Dispatch & Reconstructed Pseudocode

```c
// qcegpchpe.dll (181.0) | Dual View: x86 .hexpthk -> ARM64EC (ILP32) | ImageBase = 0x10000000
// Reconstructed from Capstone x86-32 (.hexpthk / 0x1014a000) & ARM64EC CodeMap (bits=1)

// [x86 view @ .hexpthk 0x1014f000..0x1014f090]: fast-forward export thunks
// Slot 8 (@ 0x1014f080): mov edi,edi; push ebp; mov ebp,esp; pop ebp; nop; jmp 0x100051d0 [ARM64EC]
int __cdecl ApplyApplicationProfile_thunk(uint32_t pCallbacks, uint32_t a2, uint32_t pProfileState)
{
    return ((int (*)(uint32_t, uint32_t, uint32_t))0x100051d0)(pCallbacks, a2, pProfileState);
}

// Remaining .hexpthk jump targets (@ 0x1014f000..0x1014f090):
//   0x1014f000 -> 0x10005410 (AppProfApplyEmbeddedProfile)
//   0x1014f010 -> 0x10005490 (AppProfApplyFallbackEmbeddedProfile)
//   0x1014f020 -> 0x1000b7f0 (AppProfApplyLateBoundAppProfile)
//   0x1014f030 -> 0x100053b0 (AppProfApplyNonEmbeddedProfiles)
//   0x1014f040 -> 0x1000b330 (AppProfDestroyStruct)
//   0x1014f050 -> 0x1000b780 (AppProfGetFingerprintProfileCount)
//   0x1014f060 -> 0x1000b7c0 (AppProfGetFingerprintProfileCountForApi)
//   0x1014f070 -> 0x1000b6b0 (AppProfLookupAppByFingerprint)
//   0x1014f090 -> 0x1000b4a0 (ShutdownProtobufLib)

// [ARM64EC view @ .text 0x100051d0..0x10005374]: ApplyApplicationProfile (ILP32 struct validation + CRC-64 lookup)
int __fastcall ApplyApplicationProfile_arm64ec(uint32_t pOps, uint32_t ctx, uint32_t pState)
{
    uint32_t v0 = 0, v1 = 0;
    if (!pState || !pOps
     || !*(uint32_t *)(pOps + 0x10) || !*(uint32_t *)(pOps + 0x04)
     || !*(uint32_t *)(pOps + 0x08) || !*(uint32_t *)(pOps + 0x00)
     || !*(uint32_t *)(pOps + 0x0C))            // @ 0x100051f4..0x10005230
        return 0;

    const char *explicitName = *(const char **)(uintptr_t)(pState + 0x2C); // ILP32 32-bit ptr @ 0x10005238
    *(uint64_t *)(uintptr_t)(pState + 0x20) = 0x100000000ULL;              // @ 0x10005254
    if (explicitName && *explicitName) {
        *(uint32_t *)(uintptr_t)(pState + 0x38) = 1;                       // @ 0x10005260
        uint64_t crc = sub_100060a0(explicitName);                         // @ 0x10005270
        sub_10006350(*(uint32_t *)(uintptr_t)(pState + 8), crc, &v0, &v1); // @ 0x10005288
    } else {
        char exeStem[16];
        *(uint32_t *)(uintptr_t)(pState + 0x38) = 0;                       // @ 0x100052b0
        sub_10005790(exeStem);                                             // GetModuleFileNameW stem @ 0x100052b4
        uint64_t crc = sub_100060a0(exeStem);                              // @ 0x100052cc
        sub_10006350(*(uint32_t *)(uintptr_t)(pState + 8), crc, &v1, &v0); // @ 0x100052e4
    }
    return sub_10006c88(pOps, ctx, pState);                                // Apply external overrides
}

// [ARM64EC view @ .text 0x1000b6b0..0x1000b770]: AppProfLookupAppByFingerprint (NEW in 181.0, ILP32 RB-tree)
int __fastcall AppProfLookupAppByFingerprint_arm64ec(uint64_t fingerprint, uint32_t apiKind, uint32_t *outInfo)
{
    uint32_t *treePtr = (uint32_t *)sub_1000b620(apiKind, 0, (uint32_t)(uintptr_t)outInfo); // @ 0x1000b6c8
    if (!treePtr)
        return 0;
    uint32_t head = *treePtr;
    uint32_t best = head;
    uint32_t node = *(uint32_t *)(uintptr_t)(head + 4);                    // root node @ 0x1000b6dc
    while (*(int8_t *)(uintptr_t)(node + 13) == 0) {                       // !is_nil @ 0x1000b6e8
        uint64_t key = *(uint64_t *)(uintptr_t)(node + 16);                // @ 0x1000b6f8
        if (key >= fingerprint) {
            best = node;
            node = *(uint32_t *)(uintptr_t)node;                           // left child @ 0x1000b70c..0x1000b710
        } else {
            node = *(uint32_t *)(uintptr_t)(node + 8);                     // right child @ 0x1000b704..0x1000b710
        }
    }
    if (*(int8_t *)(uintptr_t)(best + 13) == 0 && fingerprint >= *(uint64_t *)(uintptr_t)(best + 16) && best != head) {
        if (outInfo) {                                                     // @ 0x1000b748..0x1000b760
            *(uint64_t *)outInfo = *(uint64_t *)(uintptr_t)(best + 24);
            outInfo[2]           = *(uint32_t *)(uintptr_t)(best + 32);
        }
        return 1;
    }
    return 0;
}
```

### 8.4 `141.0` vs `181.0` Logic Changes

- Expands from **3 -> 10** `.hexpthk` exports (`AppProfApplyEmbeddedProfile`, `AppProfApplyFallbackEmbeddedProfile`, `AppProfApplyLateBoundAppProfile`, `AppProfApplyNonEmbeddedProfiles`, `AppProfGetFingerprintProfileCount{,ForApi}`, `AppProfLookupAppByFingerprint`), shrinks `.text` by `-0x1c000 B`, and expands `.rdata` by `+806,904 B` with the same updated encrypted protobuf game-profile database.

---

## 9. `qcegpx86.dll` (Energy / Application Profile UMD — Pure x86)

### 9.1 Metadata

| Property | `181.0` (`qcdx8480/qcegpx86.dll`) | `141.0` (`qcdx8750/qcegpx86.dll`) |
|---|---|---|
| **File Size / SHA-256** | **2,027,608 B** / `2193d85e4c2382975ab91a85b8d7a385a0a95e876bdfd2d4c54b7177a143121c` | **1,255,920 B** / `0437d7dfdb040a51c7446eb29b67135fe6b176323121fd4daa979c9e6a74ba83` |
| **Machine / Magic / CHPE** | `0x014C` / `0x10B` / Pure 32-bit `x86` (`CHPE = None`) | `0x014C` / `0x10B` / Pure 32-bit `x86` |
| **ImageBase / EP** | `0x10000000` / `0x100bb830` | `0x10000000` / `0x100cacc0` |
| **FileVersion / ProdVer** | `32.0.181.0` / `106.0.0.0.0` | `32.0.141.0` / `67.0.0.0.0` |
| **Exports / Imports** | **10** exports (`_ShutdownProtobufLib@0` decorated) / `KERNEL32(83)`, `ADVAPI32(1)` | **3** exports / `KERNEL32(85)`, `ADVAPI32(1)` |
| **Section Delta (`.text` / `.rdata`)** | `.text`: `0x10001000..0x100e56ea` (`0xe46ea` B, `-0x10790` B); `.rdata`: `0x100e6000..0x101d98f2` (`0xf38f2` B, **+811,028 B**) | `.text`: `0x10001000..0x100f5e7a` (`0xf4e7a` B); `.rdata`: `0x100f6000..0x101238de` (`0x2d8de` B) |

### 9.2 Internal Architecture, Key Entry Points & Subsystems

Pure 32-bit `x86` build (`ImageBase = 0x10000000`) providing the identical 10-export application-profile API:
- `ApplyApplicationProfile` (`0x100059c0`), `AppProfApplyNonEmbeddedProfiles` (`0x10005ab0`), `AppProfApplyEmbeddedProfile` (`0x10005b00`), `AppProfApplyFallbackEmbeddedProfile` (`0x10005b50`)
- `AppProfDestroyStruct` (`0x10009380`), `_ShutdownProtobufLib@0` (`0x10009450`)
- `AppProfLookupAppByFingerprint` (`0x10009870`), `AppProfGetFingerprintProfileCount` (`0x10009930`), `AppProfGetFingerprintProfileCountForApi` (`0x10009950`), `AppProfApplyLateBoundAppProfile` (`0x100099c0`).

### 9.3 Key Decompiled Pseudocode

```c
// qcegpx86.dll (181.0) | 32-bit x86 | ImageBase = 0x10000000
// AppProfLookupAppByFingerprint (.text @ 0x10009870..0x10009917): Per-API RB-tree lookup
int __stdcall AppProfLookupAppByFingerprint(unsigned __int64 a1, int a2, _DWORD *a3)
{
    int v3 = 0, *v4;
    switch (a2) { // Selects one of 5 per-API RB-tree heads
    case 0: v4 = &dword_101DE7A8; break;
    case 1: v4 = &dword_101DE778; break;
    case 2: v4 = &dword_101DE7C0; break;
    case 3: v4 = &dword_101DE788; break;
    case 4: v4 = &dword_101DE780; break;
    default: return 0;
    }
    int v5 = *v4, v6 = *v4, v7 = *(_DWORD *)(*v4 + 4);
    while (*(_BYTE *)(v7 + 13) == 0) {         // RB-tree lower_bound on 64-bit fingerprint
        if (*(_QWORD *)(v7 + 16) >= a1) { v6 = v7; v7 = *(_DWORD *)v7; }
        else                             { v7 = *(_DWORD *)(v7 + 8); }
    }
    if (*(_BYTE *)(v6 + 13) == 0 && a1 >= *(_QWORD *)(v6 + 16) && v6 != v5) {
        if (a3) { a3[0] = *(_DWORD *)(v6+24); a3[1] = *(_DWORD *)(v6+28); a3[2] = *(_DWORD *)(v6+32); }
        v3 = 1;
    }
    return v3;
}
```

### 9.4 `141.0` vs `181.0` Logic Changes

- Mirrors `qcegparm64x.dll` / `qcegpchpe.dll`: refactored 3 -> 10 exports, `-67,472 B` smaller `.text`, and `+811,028 B` larger `.rdata` protobuf database.

---

## 10. `qchdcpumd8480.dll` (HDCP / Output Protection Management UMD — Added in 181.0)

### 10.1 Metadata

| Property | `181.0` (`qcdx8480/qchdcpumd8480.dll`) — **ADDED in 181.0** |
|---|---|
| **File Size / SHA-256** | **72,496 B** / `0377c36a198b7596e41bd41325b10d0d1e2bb5af623eda7364c59d25431463a8` |
| **Machine / Magic / CHPE** | `0xAA64` / `0x20B` / Native ARM64 (`CHPE = None`) |
| **ImageBase / SizeOfImage / EP** | `0x180000000` / `0x10000` / `0x180007350` |
| **FileVersion / ProdVer** | `1.0.0.3592` / `1.0.0.3592` (INF `ContentProtectionDriverName = qchdcpumd8480.dll`, internal branch `rel\11.1.0`) |
| **PDB String** | `Z:\b\WP\QChdcpumd\rel\11.1.0\ARM64\Release\qchdcpumd8480.pdb` |
| **Exports (1)** | `QueryHDCPDriverInterface` (`0x180004fc0`) |
| **Imports** | `KERNEL32(35)`, `ADVAPI32(9)`, `SETUPAPI(2)`, `api-ms-win-crt-runtime(12)`, `heap(4)`, `string(2)` |
| **Executable Section** | `.text` (`0x180001000..0x180008f90`, `0x7f90` B) |

### 10.2 Internal Architecture, Key Entry Points & Subsystems

`qchdcpumd8480.dll` is Qualcomm's **Content Protection / HDCP 2.x User-Mode Driver (`ContentProtectionDriverName`)**, new in `qcdx8480` (`181.0`, native `ARM64` view, `ImageBase = 0x180000000`):

1. **DDI Entry Point `QueryHDCPDriverInterface` (`0x180004fc0`)**:
   - Validates interface version `== 0x101` (`257`; returns `0xA007100A` on mismatch) and `structSize >= 8` (returns `0xA0071002` otherwise).
   - Instantiates **`SCMAdaptor` (`qword_18000CCE8`)**, locating Qualcomm's SCM device interface GUID **`{41C66D2A-A9F1-40CA-A329-AE096C03EE68}`** via `CM_Get_Device_Interface_ListW` and opening it with `CreateFileW`.
   - Returns a `32`-byte vtable: `{ size=32, CreateHDCPContext=0x180005480, DestroyHDCPContext=0x180005f50, ReceiveData=0x180006510 }`.
2. **TrustZone HDCP Loader & 13-Callback Context (`sub_180005480`)**:
   - Dynamically loads `OemHdcp.dll` (falling back to `DxHdcp_WP10_vc140_Mt.dll`), resolves `18` `ARM_HDCP_*` procedures (`ARM_HDCP_Init`, `ARM_HDCP_Deinit`, `ARM_HDCP_Start`, `ARM_HDCP_Stop`, `ARM_HDCP_OpenStream`, `ARM_HDCP_CloseStream`, `ARM_HDCP_EncryptStream`, etc.), and returns a `152`-byte, 13-callback HDCP DDI vtable.
3. **`HDCPManager` & Worker Thread (`0x180001EA0`, `0x1800026D8`, `0x180006B10`)**:
   - `sub_180001EA0` (`HDCPManager::initializeHDCPManager`) reads `C:\Windows\System32\Dx_Tsmt_HDCP.cfg` and registry `HKLM\Software\QCOM\Drivers\DxKMD\Miracast\OpenStreamBeforeAuth`, initializing a 32-slot lockless/mutex work queue (`sub_180006B10`) drained by `HDCPManThread` (`0x1800026D8`).
4. **UMD / WFD / Topology Callbacks & SCM IOCTLs (`0x180003340`..`0x180004d90`)**:
   - `UMD_DDI_WFD_ALLOCBUFF` (`0x180003340`) -> `SCMAdaptor::AllocBuff` (`DeviceIoControl` IOCTL **`0xC35140C3`** at `0x18000356c`).
   - `UMD_DDI_FREEBUFF` (`0x180003730`) -> `SCMAdaptor::FreeBuff` (`DeviceIoControl` IOCTL **`0xC35140C7`** at `0x18000397c`).
   - `UMD_DDI_RegisterCallback` (`0x180003aa0`), `UMD_DDI_WFD_OPENENCRYPTSTREAM` (`0x180003dc0`), `UMD_DDI_WFD_ENCRYPTSTREAM` (`0x1800041c0`), `UMD_DDI_TOPOLOGY` (`0x1800045b0`), `UMD_DDI_WFD_CLOSESTREAM` (`0x1800049d0`), `DDI_MFT_UNREGISTERCALLBACK` (`0x180004d90`).

### 10.3 Key Decompiled Pseudocode

```c
// qchdcpumd8480.dll (181.0, Added) | Native ARM64 | ImageBase = 0x180000000
// QueryHDCPDriverInterface (.text @ 0x180004fc0..0x180005478)
__int64 QueryHDCPDriverInterface(unsigned int version, unsigned int structSize, _QWORD *outVtbl)
{
    if (version != 257 /* 0x101 */) return 0xA007100ALL;
    if (structSize < 8 || outVtbl == nullptr) return 0xA0071002LL;
    if (qword_18000CCE8 == 0) {
        v12 = sub_180006EF8(16);               // SCMAdaptor::SCMAdaptor
        qword_18000CCE8 = v12;
    }
    if (*(_DWORD *)v12 == 0) {                 // SCMAdaptor::Init
        CM_Get_Device_Interface_List_SizeW(&v21, &GUID_QCOM_SCM /* {41C66D2A-A9F1-40CA-A329-AE096C03EE68} */, 0, 1);
        CM_Get_Device_Interface_ListW(&GUID_QCOM_SCM, 0, devPath, 260, 1);
        *(_QWORD *)(v12 + 8) = CreateFileW(devPath, GENERIC_READ | GENERIC_WRITE, 0, 0, OPEN_EXISTING, 0, 0);
        *(_DWORD *)v12 = 1;
    }
    *(_DWORD *)outVtbl      = 32;              // sizeof(HDCP_DRIVER_INTERFACE) @ 0x1800053fc
    *(_QWORD *)(outVtbl+1)  = sub_180005480;   // CreateHDCPContext
    *(_QWORD *)(outVtbl+2)  = sub_180005F50;   // DestroyHDCPContext
    *(_QWORD *)(outVtbl+3)  = sub_180006510;   // ReceiveData -> HDCPManager::HDCPDataFromOSToDX
    return 0;
}
```

### 10.4 Added in 181.0 & Xiaomi 15 (`dada`) Compatibility

- **Added in `181.0` (`qcdx8750` `141` had no HDCP UMD)**: Enables protected display/Miracast WFD encrypted streams (`OemHdcp.dll` + Qualcomm SCM `{41C66D2A-...}`).
- **Adreno 830 / `dada` Relevance**: Chip-ID independent (relies on Qualcomm SCM TEE & `OemHdcp.dll` rather than GPU 3D `ChipID`); non-DRM 3D rendering does not invoke `qchdcpumd8480.dll`.

---

## 11. `q3dtools_adreno.dll` (Snapdragon Profiler / Q3DTools & OpenCL Instrumentation — Added in 181.0)

### 11.1 Metadata

| Property | `181.0` (`qcdx8480/q3dtools_adreno.dll`) — **ADDED in 181.0** |
|---|---|
| **File Size / SHA-256** | **1,428,272 B** / `893b4a6e377d9bd21118e0e1f312ede77ec5c654968f81781c19cc6c72ee257f` |
| **Machine / Magic / CHPE** | `0xAA64` / `0x20B` / **ARM64X (CHPE v2)** |
| **ImageBase / SizeOfImage / EP** | `0x180000000` / `0x15e000` / `0x18007a3d0` |
| **FileVersion / ProdVer** | `32.0.181.0` / `0897.3.0.0.0` |
| **PDB String** | `C:\Users\divydivy\adrenoSC-promo-auto-glymur-llvm17\out\windrv\oem\Release\ARM64EC\q3dtools_adreno.pdb` |
| **Exports (377)** | `281` `qCLShimAPI_*` OpenCL interceptors, `59` `q3dTools*`/`q3DTools*`, `15` C++ `Q3DToolsBuffer`/`DriverProfile`, `14` `qclTools*`, `5` `qxp*`, `DebugPrint`, `GetLibraryPathW` |
| **Imports** | `libgsluser.dll(21)`, `WS2_32.dll(15)`, `KERNEL32(42)`, UCRT(33) |
| **CHPE v2 `CodeMap`** | `[0] ARM64 0x180001000..0x18008bdf4`; `[1] ARM64EC 0x18008c000..0x18012927c`; `[2] x86 0x18012a000..0x18012c790`; `[3] ARM64EC 0x18012d000..0x18012d080` |

### 11.2 Internal Architecture, Key Entry Points & Subsystems

`q3dtools_adreno.dll` is Qualcomm's **Snapdragon Profiler / QXProfiler User-Mode Instrumentation Library**, newly shipped in `qcdx8480` (`181.0`, native `ARM64` view at `0x180001000..0x18008bdf4`, `ImageBase = 0x180000000`):

1. **Core Profiler State & `qclTools` Loader (`q3dToolsInit` @ `0x180006cb0`, `qclToolsInit` @ `0x18001cfb0`)**:
   - `q3dToolsInit` loads OpenCL tools hooks (`qclToolsQXDecodeStream`, `qclToolsQXRegisterWithProfilerApp`, `qclToolsDrvUpdateMetrics`) via `LoadLibraryW` + `GetProcAddress`, initializes `208`-byte state `qword_1801534E8`, and manages stream/metric logging.
2. **QXProfiler TCP Server (`sub_18000CC90` @ `0x18000cc90`)**:
   - `Q3DToolsOSState::SocketThreadFunc` binds an IPv4 non-blocking TCP socket on **`htons(20718)` (`0x50EE`)**, accepts profiler connections, and exchanges `12`-byte token packets capped at `0x8000000` bytes (`128 MiB`) backed by `Q3DToolsBuffer` (`0x180007900`).
3. **281 `qCLShimAPI_*` OpenCL Interceptors (`qCLShimAPI_clEnqueueNDRangeKernel` @ `0x1800357b0`)**:
   - Captures kernel enqueue parameters/work dimensions, writes tokenized frames (`0xABCD0001` = `-1412628479` marker) into a shared `1024`-B chunked log buffer (`q3dToolsLogFlushLogBuffer`), and notifies registered callbacks under `EnterCriticalSection`.
4. **QGL/QGL2 Hooks & OEM Release Stubs (`0x180006ac0`, `0x1800090e0`, `0x18000be70`, `0x18000e4e0`)**:
   - `q3dToolsAddQGL2ToolsStateEntry` (`0x180006ac0`) & `q3dToolsMonitorQueueBeginTimeSlice` (`0x18000a5f0`) remain active; however, **`q3dToolsDrvPerfmonUpdate` (`0x1800090e0`), `q3DToolsLogBinConfiguration` (`0x18000be70`), and `qclToolsDrvUpdateMetrics` (`0x18000e4e0`) are compiled to single-instruction `RET` no-op stubs** in this `oem\Release` build.

### 11.3 Key Decompiled Pseudocode

```c
// q3dtools_adreno.dll (181.0, Added) | Native ARM64 | ImageBase = 0x180000000
// q3dToolsInit (.text @ 0x180006d74..0x180006f04): Loads qclTools hooks
LibraryW = LoadLibraryW(...);
if (!LibraryW) {
    os_alog(2, "Adreno-Prof", 0, 1072, "q3dToolsDrvInitCL",
            "PROFILER: Unable to load qclTools %s (%d)\n", v15, GetLastError());
    goto fail;
}
*(_QWORD *)&xmmword_180153510       = GetProcAddress(LibraryW, "qclToolsQXDecodeStream");
*((_QWORD *)&xmmword_180153510 + 1) = GetProcAddress(qword_1801535D8, "qclToolsQXRegisterWithProfilerApp");
ProcAddress                         = GetProcAddress(qword_1801535D8, "qclToolsDrvUpdateMetrics");
// Allocates 208-byte Q3DTools state into qword_1801534E8
```

```c
// q3dtools_adreno.dll (181.0, Added) | Native ARM64 | ImageBase = 0x180000000
// sub_18000CC90 (.text @ 0x18000cc90..0x18000cdf0): Q3DToolsOSState::SocketThreadFunc (port 20718)
LOWORD(v47) = 2;                               // AF_INET
WORD1(v47) = htons(20718);                     // 0x50EE (QXProfiler / Snapdragon Profiler port)
v8 = socket(2, 1, 6);                          // AF_INET, SOCK_STREAM, IPPROTO_TCP
setsockopt(v8, 0xFFFF, 4, &v43, 4);            // SO_REUSEADDR = 1
ioctlsocket(v8, 2147772030LL /* FIONBIO */, &v43);
bind(v8, &v47, 16);
```

```c
// q3dtools_adreno.dll (181.0, Added) | Native ARM64 | ImageBase = 0x180000000
// OEM Release metric hooks compiled as no-op stubs:
void q3dToolsDrvPerfmonUpdate()    { ; /* 0x1800090e0 (4 bytes) */ }
void q3DToolsLogBinConfiguration() { ; /* 0x18000be70 (4 bytes) */ }
void qclToolsDrvUpdateMetrics()    { ; /* 0x18000e4e0 (4 bytes) */ }
```

### 11.4 Added in 181.0 & Xiaomi 15 (`dada`) Compatibility

- **Added in `181.0`**: Bundled for OpenCL (`CB.dll` / `OpenCL_adreno.dll`) and QXProfiler live trace/telemetry (`port 20718`). Uses `libgsluser.dll` (`21` imports, OS timer/mutex/property wrappers) rather than hardcoding `ChipID = 0x70D500`.
- **OEM Release Behavior**: Hardware perfmon/binning updaters are no-op stubs (`0x1800090e0`, `0x18000be70`, `0x18000e4e0`), while OpenCL API call shims (`281` `qCLShimAPI_*`) and TCP token framing remain active when profiler attachment is enabled.
