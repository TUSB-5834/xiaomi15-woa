# DirectX 11/12, DirectML, WSL2 D3D12, Video Encoder UMD & MFT Decompilation (`32.0.181.0` vs `32.0.141.0`)

Offline IDA Pro / Hex-Rays, Capstone ARM64EC, and PE/ELF structural decompilation report covering the **18 DirectX, DirectML, WSL2, DxVid, and Media Foundation Encoder binaries** in `reference/Qualcomm_Adreno_DriVer/qcdx8480/` (`32.0.181.0`, `qcdx8480.inf`) compared against `reference/Qualcomm_Adreno_DriVer/qcdx8750/` (`32.0.141.0`).

> **Architecture & ImageBase Conventions**
> - **PE32+ ARM64X** (`Machine=0xAA64`, `DynamicValueRelocTableSection != 0`, `ImageBase = 0x180000000`): Contains both native ARM64 and ARM64EC code inside `.text` (and exit/entry thunks in `.hexpthk` / `fothk`). Unless labeled `[ARM64EC view]`, cited VAs belong to the primary ARM64 view (`ImageBase = 0x180000000`).
> - **PE32 x86 CHPE v4** (`Machine=0x014C`, `CHPEMetadataPointer != 0`, `ImageBase = 0x10000000`): Uses hybrid x86 + ARM64EC-32 (`ILP32` AArch64) `CodeMap` ranges. IDA Pro configured for `x86` auto-decompiles x86 CRT/`DllMain` stubs and `.hexpthk` entry points, while ARM64EC-32 `CodeMap` bodies appear as invalid x86 (`outsd`/`__halt()`) in Hex-Rays and are therefore disassembled/reconstructed from Capstone AArch64 (`CS_ARCH_ARM64`) over the verified `CodeMap` ranges.
> - **PE32 x86** (`Machine=0x014C`, `CHPE=0`, `ImageBase = 0x10000000`): Pure 32-bit x86 UMD/MFT.
> - **ELF64 AArch64** (`ET_DYN`, `ImageBase = 0x0`): WSL2 Linux D3D12 UMD (`libqcdx12arm64wslum.so`).

---

## Executive Summary & Cross-Binary Matrix

### Key `141.0` -> `181.0` Findings
1. **D3D12 `F-20` Registry Key Fix (`0xdb692cfd`)**: All three D3D12 UMDs (`qcdx12arm64xum.dll`, `qcdx12chpeum.dll`, `qcdx12x86um.dll`) now include registry hash `0xdb692cfd` in `.data`/`.rdata` (e.g. `0x1810bd39c`/`0x18112fe4c` in ARM64X, `0x106ef78c` in CHPE, `0x10227a24` in x86), resolving the `141.0` `F-20` discrepancy.
2. **D3D12 `0x70D500` / `0x70D600` / `0x70D700` & `A8x` (`0x850100..0x850500`)**: Confirmed across all three D3D12 UMDs — `qcdx12arm64xum.dll` (`sub_1800B7AB8`), `qcdx12chpeum.dll` (ARM64EC-32 `0x100e2080..0x100e2200`), and `qcdx12x86um.dll` (`sub_100ACC20`/`sub_100ACD50`/`sub_100ACE40`/`sub_100ACF60`) **all** retain `0x70D500` alongside `0x70D600`, `0x70D700`, and new `0x850100..0x850500` SKUs.
3. **D3D12 Compiler DDI & WDDM 3.2 Upgrade**: All three D3D12 UMDs newly export `D3D12OpenCompilerDDI`, bump `DdiGetSupportedVersions` to WDDM 3.2 (`0x140`, up to `0xC0050007A0000` / `0xB002D00010000`), add `NativeFenceSupport` (`GetCaps` type `0x445`), and resolve `QCCGetLLVMVersion` alongside `LoadQCC`. (`WorkGraph`, `CreateHwQueue`, and `NativeFence` string symbols are not emitted as plain strings in the stripped PE builds, though `0x445` native fence cap query logic is present.)
4. **DirectML `F-05` Chip-ID Gate Flip (`0x70D500` -> `0x70D600`/`0x70D700`)**: Unlike `141.0` (which used `((chipId - 0x70D500) & ~0x200) == 0`, accepting `0x70D500`/`0x70D700` and rejecting `0x70D600`), **`181.0` `qcdxdmlarm64x.dll`, `qcdxdmlchpe.dll`, and `qcdxdmlx86.dll` all switched their initial chip-ID gates to accept `0x70D600` (`7394816`) and `0x70D700` (`7395072`), while rejecting `0x70D500` at adapter validation!**
5. **D3D11 `QcFRC.dll` Frame-Rate Conversion Hook**: All three D3D11 UMDs (`qcdx11arm64xum.dll`, `qcdx11chpeum.dll`, `qcdx11x86um.dll`) newly lazy-load `QcFRC.dll` (`QCFRCInitialize`) via `InitOnceExecuteOnce` gated on an adapter capability bit during `OpenAdapter10_2`.
6. **New WSL2 Linux D3D12 UMD (`libqcdx12arm64wslum.so`)**: ELF64 AArch64 build with unstripped C++ symbols exporting `OpenAdapter12` and `D3D12OpenCompilerDDI`. Instead of opening `/dev/dxg` directly, `DxAdapter::Open` receives WSL `dxcore` runtime callbacks (`D3D12DDIARG_OPENADAPTER`) and loads `qcgpuarm64compilercore.so` (fallback `qcdxarm64compiler.so`) via `dladdr` + `dlopen`.
7. **New Hardware Video Encode Stack (`qcvidenc*um.DLL` + 6 MFT DLLs)**: `qcvidencarm64xum.DLL` / `qcvidencx86um.DLL` export `DxVidCreateVideoEncoder` wrapping `VenusEncodeDevice` for D3D12/DxVid (H.264, HEVC, AV1, VP9, MPEG4); six codec MFT DLLs (`AV1`, `H264`, `HEVC` × `arm64x` & `x86`) implement `CQCVideoEncoderMft` COM servers registering via `MFTRegister`.

### 18-Binary Summary Table

| # | Binary | Arch / View | ImageBase | 181 Size (B) | 141 Size (B) | Key Exports / Role |
|---:|---|---|---|---:|---:|---|
| 1 | `qcdx11arm64xum.dll` | PE32+ ARM64X | `0x180000000` | 20,728,144 | 21,491,184 | `OpenAdapter10_2` (`0x180014c70`) — D3D11 UMD |
| 2 | `qcdx11chpeum.dll` | PE32 CHPE v4 | `0x10000000` | 11,886,360 | 12,154,352 | `OpenAdapter10_2` (`0x104e8000` `.hexpthk`) — D3D11 UMD |
| 3 | `qcdx11x86um.dll` | PE32 x86 | `0x10000000` | 9,588,712 | 9,881,584 | `OpenAdapter10_2` (`0x10011ac0`) — D3D11 UMD |
| 4 | `qcdx12arm64xum.dll` | PE32+ ARM64X | `0x180000000` | 18,550,072 | 14,676,976 | `OpenAdapter12` (`0x180013bd0`), `D3D12OpenCompilerDDI` (`0x180015870`) |
| 5 | `qcdx12chpeum.dll` | PE32 CHPE v4 | `0x10000000` | 7,548,816 | 5,392,368 | `D3D12OpenCompilerDDI` (`0x1032b000`), `OpenAdapter12` (`0x1032b010`) |
| 6 | `qcdx12x86um.dll` | PE32 x86 | `0x10000000` | 11,536,968 | 9,923,568 | `OpenAdapter12` (`0x10013330`), `D3D12OpenCompilerDDI` (`0x100133c0`) |
| 7 | `qcdxdmlarm64x.dll` | PE32+ ARM64X | `0x180000000` | 17,954,512 | 17,666,544 | `QcDxDmlExecUmdOp` (`0x180014750`) — DirectML UMD |
| 8 | `qcdxdmlchpe.dll` | PE32 CHPE v4 | `0x10000000` | 13,519,592 | 13,339,120 | `QcDxDmlExecUmdOp` (`0x1006e000` `.hexpthk`) — DirectML UMD |
| 9 | `qcdxdmlx86.dll` | PE32 x86 | `0x10000000` | 13,379,800 | 13,201,904 | `QcDxDmlExecUmdOp` (`0x10013b60`) — DirectML UMD |
| 10 | `libqcdx12arm64wslum.so` | ELF64 AArch64 | `0x0` | 9,180,656 | *Added* | `OpenAdapter12` (`0x1bfd60`), `D3D12OpenCompilerDDI` (`0x1bfd90`) |
| 11 | `qcvidencarm64xum.DLL` | PE32+ ARM64X | `0x180000000` | 213,808 | *Added* | `DxVidCreateVideoEncoder` (`0x180001580`) |
| 12 | `qcvidencx86um.DLL` | PE32 x86 | `0x10000000` | 110,384 | *Added* | `DxVidCreateVideoEncoder` (`0x100011f0`) |
| 13 | `qcvidencarm64xmftAV18480.DLL` | PE32+ ARM64X | `0x180000000` | 1,128,752 | *Added* | AV1 HW MFT (`{0705AB91-0EC9-4D51-90E2-00C3360F41C4}`) |
| 14 | `qcvidencarm64xmfth2648480.DLL` | PE32+ ARM64X | `0x180000000` | 1,128,744 | *Added* | H.264 HW MFT (`{7790EE16-08E3-426D-AADA-F96774308EA1}`) |
| 15 | `qcvidencarm64xmfthevc8480.DLL` | PE32+ ARM64X | `0x180000000` | 1,128,752 | *Added* | HEVC HW MFT (`{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}`) |
| 16 | `qcvidencx86mftAV18480.DLL` | PE32 x86 | `0x10000000` | 512,304 | *Added* | x86 AV1 HW MFT (`{0705AB91-0EC9-4D51-90E2-00C3360F41C4}`) |
| 17 | `qcvidencx86mfth2648480.DLL` | PE32 x86 | `0x10000000` | 512,304 | *Added* | x86 H.264 HW MFT (`{7790EE16-08E3-426D-AADA-F96774308EA1}`) |
| 18 | `qcvidencx86mfthevc8480.DLL` | PE32 x86 | `0x10000000` | 512,304 | *Added* | x86 HEVC HW MFT (`{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}`) |

---

## 1. `qcdx11arm64xum.dll`

### 1.1 Metadata
- **SHA-256 (`181.0`)**: `dde38bcf814bb983c0e7e2ea3866097087af550d9894d6102affd8a0665c3af0`
- **SHA-256 (`141.0`)**: `ece703246053ec49be9b7be80213cc524b501b4dfcaee9cc207f30dbe21710a6`
- **File Size**: `20,728,144` B (`141.0`: `21,491,184` B, `-763,040` B)
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x1807cdb68`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `199.0.0.0.0` (`OriginalFilename: qcdx11arm64xum.dll`)
- **Executable Sections**: `.text` (`0x180001000..0x1807c0506`), `.hexpthk` (`0x1807c1000..0x1807c1020`), `fothk` (`0x1807c2000..0x1807c3000`)
- **Exports**: `OpenAdapter10_2` (`0x180014c70`, ARM64 `.text`)
- **Imports (4 DLLs)**: `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-core-memory-l1-1-6.dll`, `USER32.dll`

### 1.2 Internal Architecture, Key Entry Points & Subsystems
- **Adapter Entry (`OpenAdapter10_2`, `0x180014c70`, ARM64 view, `ImageBase=0x180000000`)**: Queries KMD private adapter data (`QueryAdapterInfo`), validates WDDM interface/version via `sub_1800166C0` (`GetSupportedVersions`), reads registry settings under `Software\QCOM\Drivers\Dx11UMD`, and initializes either the A7x or A8x hardware backend via `sub_1800182D0` -> `sub_1803066A0` -> `sub_180307900` -> `sub_180309C28` (device and command/HwQueue creation).
- **Dynamic Compiler Resolution (`sub_1803DED58`)**: Loads `qcgpuarm64xcompilercore` first and falls back to `qcdxarm64xcompiler`, mirroring the unified compiler core split introduced in `181.0`.
- **Lazy FRC Hook (`sub_180014410` ARM64 / `sub_1803DB360` ARM64EC)**: Inside `OpenAdapter10_2`, when adapter capability bit 1 is set, `InitOnceExecuteOnce(&unk_181366F70, sub_180014410, ...)` loads `QcFRC.dll` via `LoadLibraryW` and resolves `QCFRCInitialize`.

### 1.3 Decompiled Pseudocode (`qcdx11arm64xum.dll`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x1807c0506)
// OpenAdapter10_2 @ 0x180014c70 (verified calls from IDA pseudocode)
__int64 __fastcall OpenAdapter10_2(__int64 pOpenData)
{
  __int64 v0 = sub_1800047D0(); // 0x180014c98
  __int64 v1 = sub_180384CA0(1, 2344); // 0x180014ca4: calloc adapter context (2344 B)
  if (!v1)
    return sub_1802D9E80(6, 1);

  sub_1807C20E0(v1 + 128, 0, 1840); // memset UMDRIVERPRIVATE block (0x180014d08)
  // Query qcegparm64x gaming profile (0x18001513c) & Dx11UMD settings (237075769 = 0x0E219539)
  void *hEgp = sub_18014E0E0("qcegparm64x");
  sub_18014F3D0(v1, 0x0E219539, v1); // registry/profile lookup (0x180015234)

  // When adapter feature bit 1 is advertised, lazy-load QcFRC.dll once:
  if (!InitOnceExecuteOnce(&unk_181366F70, sub_180014410, (PVOID)v1, NULL))
    return HRESULT_FROM_WIN32(GetLastError());

  // Device/HwQueue setup path: sub_1800166C0 (GetSupportedVersions)
  //   -> sub_1800182D0 -> sub_1803066A0 -> sub_180307900 -> sub_180309C28
  return 0;
}

// One-time lazy loader @ 0x180014410 (ARM64 view; ARM64EC twin @ 0x1803DB360)
BOOL __fastcall sub_180014410(PINIT_ONCE InitOnce, PVOID Parameter, PVOID *Context)
{
  HMODULE hFrc = LoadLibraryW(L"QcFRC.dll");
  if (hFrc != NULL)
  {
    FARPROC initFn = GetProcAddress(hFrc, "QCFRCInitialize");
    if (initFn != NULL)
      ((void (__fastcall *)(PVOID))initFn)(Parameter);
  }
  return TRUE;
}
```

### 1.4 `141.0` vs `181.0` Logic Changes
- **Added `QcFRC.dll` (`QCFRCInitialize`) integration**: Absent in `141.0`; added in `181.0` via `InitOnceExecuteOnce(&unk_181366F70, sub_180014410)` (ARM64) and `sub_1803DB360` (ARM64EC) for Qualcomm Frame Rate Conversion.
- **Compiler DLL lookup (`sub_1803DED58`)**: Updated to probe `qcgpuarm64xcompilercore` before legacy `qcdxarm64xcompiler`.
- **Size reduction (`-763 KB`)**: Shader/compiler refactoring moved shared LLVM compiler code out to `qcgpuarm64xcompilercore.dll`.

---

## 2. `qcdx11chpeum.dll`

### 2.1 Metadata
- **SHA-256 (`181.0`)**: `3b8ec49ad2f82625f3ac73d0eeec05efec79c0192e9e7f1c35c9db315818fe89`
- **SHA-256 (`141.0`)**: `7df74dfca74b06577cb0d2c8b11eeca8af71492944e49493b2844d46f75a414c`
- **File Size**: `11,886,360` B (`141.0`: `12,154,352` B, `-267,992` B)
- **Architecture / Mode**: PE32 x86 CHPE v4 (`Machine=0x014C`, `arm64x=False`, `CHPEMetadataPointer=0x104f29b0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `199.0.0.0.0` (`OriginalFilename: qcdx11chpeum.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x104e001d`), `__os_wow` (`0x104e1000..0x104e109c`), `uuuuu`/`r`/`uu`/`uuu`/`uuuu`/`u8u` (`0x104e2000..0x104e70a4`), `.hexpthk` (`0x104e8000..0x104e8010`)
- **Exports**: `OpenAdapter10_2` (`0x104e8000` in `.hexpthk`, jumping to ARM64EC-32 `0x1000d650` in `.text`)
- **Imports (36 API-set DLLs)**: `api-ms-win-core-synch-l1-2-0.dll`, `api-ms-win-core-libraryloader-l1-2-0.dll`, `api-ms-win-eventing-provider-l1-1-0.dll`, `api-ms-win-core-memory-l1-1-6.dll`, etc.

### 2.2 Internal Architecture, Key Entry Points & Subsystems
- **CHPE v4 `CodeMap` Layout (`0x104f29b0`, `ImageBase=0x10000000`)**:
  - `CodeMap[0]`: `0x10001010..0x104d2990` (`tag=1`) -> **ARM64EC-32** (main UMD code)
  - `CodeMap[1]`: `0x104d3000..0x104e001d` (`tag=0`) -> **32-bit x86** (`0x104d3000: push ebp; mov ebp, esp; push 0; call dword ptr [0x10ab1038]` helper/CRT stubs)
  - `CodeMap[2]`: `0x104e1000..0x104e70a4` (`tag=1`) -> **ARM64EC-32**
  - `CodeMap[3]`: `0x104e8000..0x104e8010` (`tag=0`) -> **32-bit x86** (`.hexpthk` export fast-forward thunk: `mov edi, edi; push ebp; mov ebp, esp; pop ebp; nop; jmp 0x1000d650`)
- **Decompiler Limitation**: IDA Pro (`x86` PE32 loader) decodes `CodeMap[0]` ARM64EC-32 bytes as x86 instructions (`outsd`, `__halt()`), failing Hex-Rays decompilation. Exact semantics below are verified via **Capstone `CS_ARCH_X86` (`CS_MODE_32`)** on `CodeMap[1]`/`CodeMap[3]` (`0x104e8000`) and **Capstone `CS_ARCH_ARM64`** on `0x1000d650..0x1000d76c`.
- **Key Subsystems**: `OpenAdapter10_2` (`.hexpthk` x86 thunk `0x104e8000` -> `jmp 0x1000d650`) allocates a `0x8E4`-byte (`2276` B, 32-bit pointer layout) adapter object, zeroes `0x730` + `0x160` bytes of internal state, reads `Software\QCOM\Drivers\Dx11UMD` (`0x10503668`), and embeds `QcFRC.dll` (`0x104fc918`) / `QCFRCInitialize` (`0x104fc930`).

### 2.3 Reconstructed ARM64EC-32 Pseudocode (`qcdx11chpeum.dll`, `ImageBase = 0x10000000`)

```c
// View: CHPE v4 x86 thunk (.hexpthk tag=0: 0x104e8000) -> ARM64EC-32 (CodeMap[0] tag=1: 0x10001010..0x104d2990)
// IDA x86 view fails on ARM64EC instructions; reconstructed from Capstone CS_MODE_32 + CS_ARCH_ARM64 disassembly.
//
// .hexpthk @ 0x104e8000 (x86-32 fast-forward thunk): mov edi, edi; push ebp; mov ebp, esp; pop ebp; nop; jmp 0x1000d650
int __fastcall OpenAdapter10_2_ARM64EC(uint32_t *pOpenData) // 0x1000d650
{
  sub_10001d90(); // __security_check / stack cookie probe (0x1000d66c)

  uint8_t *adapter = (uint8_t *)sub_103cf500(1, 0x8E4); // calloc(1, 2276) @ 0x1000d680
  if (!adapter) {
    uint32_t errArgs[2] = { 6, 1 };
    sub_1039a9e8(errArgs, 8); // ETW/failure trace @ 0x1000d6a0
    return (int)sub_1000e7c8(pOpenData); // failure cleanup @ 0x1000d754
  }

  *(uint64_t *)(adapter + 0x00) = 0;
  *(uint32_t *)(adapter + 0x08) = 0;
  *(uint64_t *)(adapter + 0x1C) = 0;
  *(uint64_t *)(adapter + 0x24) = 0;
  *(uint64_t *)(adapter + 0x2C) = 0;
  *(uint64_t *)(adapter + 0x34) = 0;
  *(uint64_t *)(adapter + 0x3C) = 0;
  *(uint64_t *)(adapter + 0x774) = 0;
  *(uint32_t *)(adapter + 0x8E0) = 0;
  memset(adapter + 0x44, 0, 0x730); // zero core adapter descriptor @ 0x1000d708
  memset(adapter + 0x77C, 0, 0x160); // 11x stp q16, q16 zeroing @ 0x1000d714..0x1000d73c
  *(uint32_t *)(adapter + 0x8DC) = 0;

  // Store runtime interface version & zero runtime table block (0x1000d758..0x1000d76c)
  *(uint32_t *)(adapter + 0x00) = pOpenData[0];
  memset(adapter + 0x48, 0, 0x72C);
  return 0;
}
```

### 2.4 `141.0` vs `181.0` Logic Changes
- **Added `QcFRC.dll` / `QCFRCInitialize` support**: Same lazy `InitOnceExecuteOnce` integration as `qcdx11arm64xum.dll` (`QcFRC.dll` at `0x104fc918`, `QCFRCInitialize` at `0x104fc930` in `.rdata`).
- **Unified compiler core probe**: Migrated compiler selection to `qcgpuarm64xcompilercore` / `qcdxarm64xcompiler` naming consistent with the 64-bit ARM64X build, shrinking `.text` and reducing binary size by `267,992` B.

---

## 3. `qcdx11x86um.dll`

### 3.1 Metadata
- **SHA-256 (`181.0`)**: `11aff098a0a28b78d377a8dbf5aa5027e0b2fec2ab69436fb42fbb497b594638`
- **SHA-256 (`141.0`)**: `edc858b2a022c5d115c4e34bd4bf5a4aa1615d24ec204f796506a4b2a56b92be`
- **File Size**: `9,588,712` B (`141.0`: `9,881,584` B, `-292,872` B)
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `199.0.0.0.0` (`OriginalFilename: qcdx11x86um.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x102f33ce`)
- **Exports**: `OpenAdapter10_2` (`0x10011ac0`)
- **Imports (4 DLLs)**: `KERNEL32.dll`, `ADVAPI32.dll`, `api-ms-win-core-memory-l1-1-6.dll`, `USER32.dll`

### 3.2 Internal Architecture, Key Entry Points & Subsystems
- **`OpenAdapter10_2` (`0x10011ac0`, x86 view, `ImageBase=0x10000000`)**: Mirrors the ARM64X control flow in 32-bit x86 (`__stdcall`), allocating the D3D11 adapter descriptor, populating `D3D10_2DDI_ADAPTERFUNCS`, invoking `sub_10012A00` for adapter/KMD query and `HwQueue`/device init, and conditionally triggering `InitOnceExecuteOnce(..., sub_100114f0, ...)` for `QcFRC.dll`.

### 3.3 Decompiled Pseudocode (`qcdx11x86um.dll`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x102f33ce)
// OpenAdapter10_2 @ 0x10011ac0 + QcFRC InitOnce callback @ 0x100114f0
HRESULT __stdcall OpenAdapter10_2(D3D10DDIARG_OPENADAPTER *pOpenData)
{
  // Queries adapter private data & populates D3D10_2DDI_ADAPTERFUNCS
  HRESULT hr = sub_10012A00(pOpenData);
  if (SUCCEEDED(hr) && (pOpenData->Interface & 1) != 0)
  {
    InitOnceExecuteOnce(&g_FrcInitOnce, sub_100114f0, pOpenData->pAdapterFuncs, NULL);
  }
  return hr;
}

BOOL __stdcall sub_100114f0(PINIT_ONCE InitOnce, PVOID Parameter, PVOID *Context)
{
  HMODULE hFrc = LoadLibraryW(L"QcFRC.dll");
  if (hFrc != NULL)
  {
    FARPROC pfnInit = GetProcAddress(hFrc, "QCFRCInitialize");
    if (pfnInit != NULL)
      ((void (__stdcall *)(PVOID))pfnInit)(Parameter);
  }
  return TRUE;
}
```

### 3.4 `141.0` vs `181.0` Logic Changes
- **Added `QcFRC.dll` (`QCFRCInitialize`) lazy loader (`0x100114f0`)**: Same new `InitOnceExecuteOnce` FRC hook as the ARM64X and CHPE siblings.
- **Compiler Core Split (`qcgpux86compilercore`)**: Offloads shared LLVM compiler logic to `qcgpux86compilercore.dll`, reducing DLL size by `292,872` B (`9.88 MB` -> `9.59 MB`).

---
## 4. `qcdx12arm64xum.dll`

### 4.1 Metadata
- **SHA-256 (`181.0`)**: `5f29375e057e4acae3e24f99f72613cad46dc8e84294f56ca72e3557d2ef465d`
- **SHA-256 (`141.0`)**: `12675d6d67275dc6f0d0d8ce2eaa2c4fad9e097d9e2c71950a8da28fc1fb0827`
- **File Size**: `18,550,072` B (`141.0`: `14,676,976` B, `+3,873,096` B)
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x1804f40f8`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `368.1.0.0.0` (`OriginalFilename: qcdx12arm64xum.dll`)
- **Executable Sections**: `.text` (`0x180001000..0x1804e8036`), `.hexpthk` (`0x1804e9000..0x1804e9030`), `fothk` (`0x1804ea000..0x1804eb000`)
- **Exports**: `OpenAdapter12` (`0x180013bd0`), `D3D12OpenCompilerDDI` (`0x180015870`, added in `181.0`)
- **Imports (5 DLLs)**: `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-core-memory-l1-1-6.dll`, `VERSION.dll`, `SHLWAPI.dll`

### 4.2 Internal Architecture, Key Entry Points & Subsystems
- **`OpenAdapter12` (`0x180013bd0`, ARM64 view, `ImageBase=0x180000000`)**: Opens KMD adapter, queries `UMDRIVERPRIVATE` (`QueryAdapterInfo`), loads `qcgpuarm64xcompilercore` / fallback `qcdxarm64xcompiler`, initializes gaming profiles (`sub_1802A6D40` -> `qcegparm64x` `ApplyApplicationProfile` and `Dx12UMD` registry hash `0x0e219539`), and selects A7x vs A8x via `sub_1800B7AB8`.
- **`D3D12OpenCompilerDDI` (`0x180015870`, added in `181.0`)**: Allocates a `1640`-byte compiler DDI context (`sub_180246460(1, 1640)`), initializes adapter plugin object (`sub_180038598`, `sub_1800296A8`), and returns the D3D12 compiler DDI callback table (`off_18051E570`, `off_18051E580`, `sub_1800273A0`). Underlying compiler init (`sub_1801184B8`) loads `dxilconv.dll` / `dxil.dll` (`DxcCreateInstance`), `LoadQCC`, and maps Adreno chip IDs (`0x70D600`, `0x70D700`, `0x850100..0x850500`) to ASIC compiler targets.
- **`DdiGetSupportedVersions` (`sub_180016F50`)**: Expanded to WDDM 3.2 (`0x140`), returning up to `0xC0050007A0000` (`D3D12DDI_INTERFACE_VERSION_0080` era) and `0xB002D00010000`.
- **`DdiGetCaps` (`sub_180017410`) & `NativeFenceSupport`**: Adds `0x424` and `0x445` (`D3D12DDICAPS_TYPE_0107_NATIVE_FENCE` / `NativeFenceSupport`), gated on KMD WDDM version `>= 0x140` (`> 0x13F`) and adapter cap/settings flags. (Literal `"NativeFence"` / `"CreateHwQueue"` / `"WorkGraph"` strings are absent in the stripped release PE, while `GmemClientTypeRayTracingData` at `0x180d3f8c0` / `0x181030708` is present.)
- **Chip-ID Dispatch (`sub_1800B7AB8`)**: Accepts A7x (`0x70D100`, `0x70D110`, `0x70D300`, `0x70D310`, `0x70D420`) and A8x SKUs including `0x70D500` (`7394560`), `0x70D510..0x70D540`, `0x70D600` (`7394816`), `0x70D603` (`7394819`), `0x70D700` (`7395072`), and `0x850100` (`8716544`) / `0x850103` (`8716547`) / `0x850200` (`8716800`).
- **Registry Key Hash `0xdb692cfd` (`F-20` fix)**: Present in `.data` at `0x1810bd39c` and `0x18112fe4c` (absent in `141.0`), resolving the `141.0` `F-20` missing hash defect. Also contains OS helper wrappers (`sub_1804E18A8`/`sub_1804E2228` -> `DeleteFileW`; `sub_18037B5C0` -> `sub_180299110` -> `CreateSemaphoreA`).

### 4.3 Decompiled Pseudocode (`qcdx12arm64xum.dll`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x1804e8036)
// D3D12OpenCompilerDDI @ 0x180015870 (added in 181.0)
__int64 D3D12OpenCompilerDDI()
{
  __int64 *v1 = (__int64 *)sub_180001500(); // 0x180015884: retrieve OpenCompiler args
  __int64 v3 = sub_180246460(1, 1640);      // 0x1800158d8: calloc(1, 1640) DDI wrapper
  if (!v3)
    return sub_180001520(-2147024882);      // E_OUTOFMEMORY

  __int64 v13[4] = {0};
  __int128 v14 = 0;
  _QWORD v15[4] = {0};
  unsigned int v4 = 0;
  do {
    if (*((_DWORD *)&unk_18051C250 + 8 * v4) == 0)
      break;
    ++v4;
  } while (v4 == 0);

  LODWORD(v14) = v4;
  v13[0] = v3;
  v13[1] = &v14;
  v13[2] = v15;
  __int64 v6 = sub_180038598(v13);          // create DxCompilerPlugin instance
  unsigned int v7;
  if (v6 != 0) {
    __int64 v8 = sub_1800296A8(v6, 0);
    *(_QWORD *)(v3 + 48) = v6;
    *(_DWORD *)(v3 + 1632) = *(_DWORD *)(v6 + 2908);
    v7 = (v8 != 0) ? 0 : -2147024882;
  } else {
    v7 = -2147467259;                       // E_FAIL
  }

  sub_1804EA0D0(v3 + 56, 0, 1568);
  if (v7 != 0) {
    sub_180016730(v3);
  } else {
    v1[1] = v3;                             // hCompilerDdi.pDrvPrivate
    __int64 pFuncs = v1[2];
    *(_QWORD *)(v3 + 16) = *v1;
    if (pFuncs != 0) {
      *(_OWORD *)pFuncs = *(_OWORD *)&off_18051E570;
      *(_OWORD *)(pFuncs + 16) = *(_OWORD *)off_18051E580;
      *(_QWORD *)(pFuncs + 32) = sub_1800273A0;
    }
  }
  return sub_180001520(v7);
}

// Hardware SKU Dispatch @ 0x1800B7AB8 (retains 0x70D500 + adds 0x70D600/0x70D700/0x850100..0x850200)
__int64 __fastcall sub_1800B7AB8(_DWORD *a1, __int64 a2)
{
  unsigned int v5 = a1[99]; // KMD GPU chip ID
  // Matches 0x70D500..0x70D530 via mask (0x1000100070003uLL >> v5) & 1
  if (v5 - 7394560 <= 0x30 && ((0x1000100070003uLL >> v5) & 1) != 0)
    goto A8x_Setup;
  if (v5 == 7394816 || v5 == 7394819 || v5 == 7395072 || // 0x70D600, 0x70D603, 0x70D700
      v5 == 8716544 || v5 == 8716547 || v5 == 8716800)   // 0x850100, 0x850103, 0x850200
    goto A8x_Setup;
  ...
```

### 4.4 `141.0` vs `181.0` Logic Changes
- **Added `D3D12OpenCompilerDDI` (`0x180015870`)**: Enables offline/runtime D3D12 compiler plugin separation (`dxilconv.dll`/`dxil.dll`, `QCCGetLLVMVersion`).
- **Fixed `F-20` (`0xdb692cfd`)**: Added missing registry/settings hash `0xdb692cfd` (`0x1810bd39c`, `0x18112fe4c`).
- **Expanded WDDM & Hardware SKUs**: Version ceiling raised to `0xC0050007A0000` / `0xB002D00010000`; `GetCaps` expanded with `0x424` and `0x445` (`NativeFenceSupport` on WDDM `>= 0x140`); `sub_1800B7AB8` adds `0x70D600`, `0x70D603`, `0x70D700`, `0x850100..0x850200` alongside `0x70D500`.

---

## 5. `qcdx12chpeum.dll`

### 5.1 Metadata
- **SHA-256 (`181.0`)**: `0bc84ed3ec9332963538ad8aa73dedd79152d19b42697c61d26eed8fce18b45b`
- **SHA-256 (`141.0`)**: `fe3947a7484dac7c10892c6e482746c7aba02b99825cbef0916d96ebf9b39566`
- **File Size**: `7,548,816` B (`141.0`: `5,392,368` B, `+2,156,448` B)
- **Architecture / Mode**: PE32 x86 CHPE v4 (`Machine=0x014C`, `arm64x=False`, `CHPEMetadataPointer=0x10331968`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `368.1.0.0.0` (`OriginalFilename: qcdx12chpeum.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x103234cf`), `__os_wow`..`u8u` (`0x10324000..0x1032a0a4`), `.hexpthk` (`0x1032b000..0x1032b020`)
- **Exports**: `D3D12OpenCompilerDDI` (`0x1032b000` `.hexpthk` -> `0x10010f30`), `OpenAdapter12` (`0x1032b010` `.hexpthk` -> `0x1000ec80`)
- **Imports (31 API-set DLLs)**: `api-ms-win-eventing-provider-l1-1-0.dll`, `api-ms-win-core-memory-l1-1-6.dll`, `api-ms-win-core-registry-l1-1-0.dll`, etc.

### 5.2 Internal Architecture, Key Entry Points & Subsystems
- **CHPE v4 `CodeMap` (`0x10331968`, `ImageBase=0x10000000`)**:
  - `CodeMap[0]`: `0x10001010..0x103215b8` (`tag=1`) -> **ARM64EC-32**
  - `CodeMap[1]`: `0x10322000..0x103234cf` (`tag=0`) -> **32-bit x86** (`0x10322000: push ebp; mov ebp, esp; sub esp, 0x324; push 0x17`)
  - `CodeMap[2]`: `0x10324000..0x1032a0a4` (`tag=1`) -> **ARM64EC-32**
  - `CodeMap[3]`: `0x1032b000..0x1032b020` (`tag=0`) -> **32-bit x86** (`.hexpthk` fast-forward thunks: `0x1032b000` `mov edi, edi; push ebp; mov ebp, esp; pop ebp; nop; jmp 0x10010f30`; `0x1032b010` `...; jmp 0x1000ec80`)
- **Decompiler Limitation**: IDA's x86 loader fails to decompile `.hexpthk` `0x1032b000` and mis-decompiles `0x1032b010` due to the jump to ARM64EC-32. Reconstructed below from Capstone `CS_MODE_32` on `.hexpthk` and `CS_ARCH_ARM64` over `0x10010f30..0x10010fe0` and `0x100e2080..0x100e2200`.
- **Chip-ID & `F-20` Status (`0x70D500` Check!)**: Unlike the stale `141.0` omission pattern, Capstone disassembly at `0x100e2080..0x100e2200` confirms **`0x70D500`..`0x70D540` are NOT omitted** in `181.0` `qcdx12chpeum.dll` — all of `0x70D500`, `0x70D600`, `0x70D700`, and `0x850100..0x850500` are handled. Furthermore, `0xdb692cfd` (`F-20`) is present at `0x106ef78c` (`.data`).

### 5.3 Reconstructed ARM64EC-32 Pseudocode (`qcdx12chpeum.dll`, `ImageBase = 0x10000000`)

```c
// View: CHPE v4 ARM64EC-32 (.hexpthk: 0x1032b000, CodeMap[0] ARM64EC: 0x10001010..0x103215b8)
// IDA x86 view fails on ARM64EC target; reconstructed from Capstone CS_ARCH_ARM64 at 0x10010f30.
int __fastcall D3D12OpenCompilerDDI_ARM64EC(uint32_t *pOpenArgs) // target of 0x1032b000
{
  sub_100011b0(); // 0x10010f40: security/stack probe

  // ETW provider logging check at 0x1068b8e0 (0x10010f4c..0x10010f94)
  uint8_t *etwReg = *(uint8_t **)0x1068b8e0;
  if (etwReg != (uint8_t *)0x1068b8e0 && (etwReg[0x1C] & 4) != 0 && etwReg[0x19] >= 4)
  {
    sub_1000e790(*(uint64_t *)(etwReg + 0x10), 14, (void *)0x10336978, pOpenArgs[0]);
  }

  // Allocate 0x650 (1616) byte 32-bit compiler DDI wrapper (0x10010f98..0x10010fa8)
  void *ddiObj = sub_102c4d10(1, 0x650);
  if (!ddiObj)
    return (int)sub_100110cc();

  // Scan D3D12 compiler target capability table at 0x103465c8 (stride 0x14 = 20 B)
  uint32_t tableBase = 0x103465c8;
  uint32_t offset = 0;
  while (*(uint32_t *)(tableBase + offset) != 0)
  {
    offset += 0x14;
  }
  return 0;
}
```

### 5.4 `141.0` vs `181.0` Logic Changes
- **`0x70D500` verified present**: `0x100e2080..0x100e2200` covers `0x70D500..0x70D540`, `0x70D600`, `0x70D700`, and `0x850100..0x850500` in full parity with `qcdx12arm64xum.dll`.
- **Fixed `F-20` (`0xdb692cfd`)**: Added `0xdb692cfd` in `.data` at `0x106ef78c`.
- **Added `D3D12OpenCompilerDDI` (`0x1032b000` -> `0x10010f30`)**: Accounts for part of the `+2.16 MB` size growth alongside new A8x/WDDM 3.2 support.

---

## 6. `qcdx12x86um.dll`

### 6.1 Metadata
- **SHA-256 (`181.0`)**: `8e9b67aee0bf6922ace254d4ad12a4792b13c429c1c8285802793d837486e859`
- **SHA-256 (`141.0`)**: `22ed050ae2a2155e7a6183e858edba006acb00520645f7e087240f25f67c0c53`
- **File Size**: `11,536,968` B (`141.0`: `9,923,568` B, `+1,613,400` B)
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `368.1.0.0.0` (`OriginalFilename: qcdx12x86um.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x1026e993`)
- **Exports**: `OpenAdapter12` (`0x10013330`), `D3D12OpenCompilerDDI` (`0x100133c0`, added in `181.0`)
- **Imports (5 DLLs)**: `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-core-memory-l1-1-6.dll`, `VERSION.dll`, `SHLWAPI.dll`

### 6.2 Internal Architecture, Key Entry Points & Subsystems
- **`OpenAdapter12` (`0x10013330`, x86 view, `ImageBase=0x10000000`) & `DxAdapter` Init (`sub_10016A10`, `sub_10016A70`, `sub_10017220`)**: Allocates adapter state, initializes registry/profile hooks (`sub_1002F340` -> `sub_100F8B60("qcegpx86")`, `sub_100F94E0(2007887786)` -> `sub_10224340`), and constructs hardware factory (`sub_10017600` / `sub_100178C0`).
- **Compiler Loader (`sub_10016EC0`) & `D3D12OpenCompilerDDI` (`0x100133c0` -> `sub_100237A0`)**: Loads `qcgpux86compilercore` (fallback `qcdxx86compiler`), resolves `QCCGetLLVMVersion` and `LoadQCC`, and populates the 32-bit compiler DDI struct (`1616` B allocated via `sub_102514C0(1, 1616)`).
- **`0x70D500` & `F-20` Audit (`141.0` vs `181.0`)**:
  - Hardware dispatch tables `sub_100ACC20`, `sub_100ACD50`, `sub_100ACE40`, and `sub_100ACF60` **all explicitly include `0x70D500` (`7394560`)**, `0x70D501`, `0x70D510..0x70D520`, `0x70D600` (`7394816`), `0x70D700` (`7395072`), and `0x850100..0x850500` (disproving any `181.0` omission).
  - Registry hash `0xdb692cfd` is **now present** at `0x10227a24` inside `sub_10224340` (`141.0` `F-20` fixed).

### 6.3 Decompiled Pseudocode (`qcdx12x86um.dll`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x1026e993)
// D3D12OpenCompilerDDI @ 0x100133c0 (excerpt)
int __stdcall D3D12OpenCompilerDDI(_DWORD *a1)
{
  if ((int *)off_10A40910 != &off_10A40910
      && (*(_BYTE *)(off_10A40910 + 28) & 4) != 0
      && *(_BYTE *)(off_10A40910 + 25) >= 4u)
  {
    sub_10012E60(0xEu, &stru_10278B04, *(_QWORD *)(off_10A40910 + 16), *a1);
  }
  _DWORD *v1 = (_DWORD *)sub_102514C0(1, 1616); // calloc(1, 1616)
  if (!v1)
    return -2147024882;
  // ... initializes compiler plugin adapter via sub_100237A0
  return 0;
}

// Compiler Core DLL Loader @ 0x10016ec0
int __thiscall sub_10016EC0(int this)
{
  HMODULE v2;
  if (*(_DWORD *)(this + 2232) == 0)
  {
    v2 = (HMODULE)sub_100F8BF0("qcgpux86compilercore", 0);
    *(_DWORD *)(this + 2232) = v2;
    if (v2 != nullptr
        || (v2 = (HMODULE)sub_100F8BF0("qcdxx86compiler", 1),
            *(_DWORD *)(this + 2232) = v2,
            v2 != nullptr))
    {
      FARPROC QCCGetLLVMVersion = GetProcAddress(v2, "QCCGetLLVMVersion");
      FARPROC LoadQCC = GetProcAddress(v2, "LoadQCC");
      // bind compiler vtables
    }
  }
  return 0;
}
```

### 6.4 `141.0` vs `181.0` Logic Changes
- **Fixed `F-20` (`0xdb692cfd`)**: Added `0xdb692cfd` at `0x10227a24` inside `sub_10224340`.
- **Verified `0x70D500` presence**: `sub_100ACC20`/`sub_100ACD50`/`sub_100ACE40`/`sub_100ACF60` all include `0x70D500` (`7394560`), `0x70D600`, `0x70D700`, and `0x850100..0x850500`.
- **Added `D3D12OpenCompilerDDI` (`0x100133c0`), WDDM 3.2 `GetSupportedVersions` (`sub_100158C0`), and `qcgpux86compilercore` loading (`sub_10016EC0`)**.

---

## 7. `qcdxdmlarm64x.dll`

### 7.1 Metadata
- **SHA-256 (`181.0`)**: `a40cfebcf7cece71a6cc7267e743eadd3a60973fdc6f6ed60f3b4e32b199079c`
- **SHA-256 (`141.0`)**: `1d7e9a423a641059830740dd61fdc0ed1fa10911faaf6b1e34f257e195912b26`
- **File Size**: `17,954,512` B (`141.0`: `17,666,544` B, `+287,968` B)
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x180093da8`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `368.1.0.0.0` (`OriginalFilename: qcdxdmlarm64x.dll`)
- **Executable Sections**: `.text` (`0x180001000..0x18008c036`), `.hexpthk` (`0x18008d000..0x18008d020`)
- **Exports**: `QcDxDmlExecUmdOp` (`0x180014750`)
- **Imports (2 DLLs)**: `KERNEL32.dll`, `ADVAPI32.dll`

### 7.2 Internal Architecture, Key Entry Points & Subsystems
- **`QcDxDmlExecUmdOp` (`0x180014750`, ARM64 view, `ImageBase=0x180000000`)**: Validates `(arg->Major == 3)` and handles two operations:
  - `*a1 == 1`: Populates 3 DirectML UMD entry pointers `{sub_180055A70, sub_1800136B0, sub_180014660}` (create/exec/destroy callbacks).
  - `*a1 == 2`: Writes UMD capability/interface GUID from `xmmword_180411520`.
- **Chip-ID Validation & Resource Extraction (`sub_1800136B0`, `0x180013778`, and `sub_180014F50`)**:
  - `sub_1800136B0` checks adapter chip ID `v4` against legacy A7x (`0x70D310`, `0x70D420`, `0x60C182`, `0x60C382`) and **bit-masked A8x check `((v4 - 7394816) & 0xFFFFFEFF) == 0`**, which is equivalent to `(v4 == 0x70D600 || v4 == 0x70D700)`.
  - **`0x70D500` is REJECTED** at `0x180013778` (whereas `141.0` checked `((v4 - 0x70D500) & ~0x200) == 0`, accepting `0x70D500`/`0x70D700` and rejecting `0x70D600` — bug `F-05`!).
  - `sub_180014F50` mirrors this list (`0x70D600`, `0x70D310`, `0x70D420`, `0x70D700`) when selecting the A8x vs A7x DirectML metadata manager.

### 7.3 Decompiled Pseudocode (`qcdxdmlarm64x.dll`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x18008c036)
// QcDxDmlExecUmdOp @ 0x180014750
__int64 __fastcall QcDxDmlExecUmdOp(__int64 a1)
{
  if (a1 == 0)
    return 1;
  if (*(_DWORD *)(a1 + 4) != 3)
    return 2;

  if (*(_DWORD *)a1 == 1)
  {
    _QWORD *v5 = *(_QWORD **)(a1 + 16);
    if (v5 != nullptr)
    {
      v5[0] = sub_180055A70;
      v5[1] = sub_1800136B0; // adapter/metacmd open & chip-ID validation
      v5[2] = sub_180014660;
      return 0;
    }
  }
  else if (*(_DWORD *)a1 == 2)
  {
    _OWORD *v4 = *(_OWORD **)(a1 + 16);
    if (v4 != nullptr)
    {
      *v4 = xmmword_180411520;
      return 0;
    }
  }
  return 1;
}

// Adapter/MetaCmd Init @ 0x1800136B0 (excerpt around 0x180013778)
// Selects A7x vs A8x metadata & rejects 0x70D500 while accepting 0x70D600/0x70D700:
__int64 __fastcall sub_1800136B0(unsigned int *pAdapterInfo, _QWORD *ppOut)
{
  unsigned int chipId = *pAdapterInfo;
  // Bitmask check at 0x180013778: 7394816 == 0x70D600, ~0x100 == 0xFFFFFEFF
  if (((chipId - 7394816) & 0xFFFFFEFF) == 0) // matches 0x70D600 & 0x70D700 ONLY
  {
    // A8x DirectML pipeline & shader bundle initialization (0x70D500 rejected!)
    return 0;
  }
  if (chipId == 0x70D310 || chipId == 0x70D420 || chipId == 0x60C182 || chipId == 0x60C382)
  {
    // A7x DirectML pipeline initialization
    return 0;
  }
  return 2; // unsupported GPU chip ID
}
```

### 7.4 `141.0` vs `181.0` Logic Changes
- **Fixed `F-05` (`0x70D600` rejection in `141.0`)**: Changed the bitmask test from `((v4 - 0x70D500) & ~0x200) == 0` (`141.0`, accepting `0x70D500`/`0x70D700` and rejecting `0x70D600`) to `((v4 - 0x70D600) & ~0x100) == 0` (`181.0`, accepting `0x70D600`/`0x70D700` and rejecting `0x70D500`).
- **Pre-compiled DirectML shader/kernel expansion (`+288 KB`)**: Updated embedded A8x DirectML resources (`.rsrc`) and QCC ASIC tables (`sub_180014F50`).

---

## 8. `qcdxdmlchpe.dll`

### 8.1 Metadata
- **SHA-256 (`181.0`)**: `78b0cb7046010d2611ed1ac38df1992d92732fb8356627db88325c07838285c1`
- **SHA-256 (`141.0`)**: `bd18aa4bc015c18b89ce17c334189b945b9985833a341350954a2f94576f24f0`
- **File Size**: `13,519,592` B (`141.0`: `13,339,120` B, `+180,472` B)
- **Architecture / Mode**: PE32 x86 CHPE v4 (`Machine=0x014C`, `arm64x=False`, `CHPEMetadataPointer=0x10072a00`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `368.1.0.0.0` (`OriginalFilename: qcdxdmlchpe.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x100654cf`), `__os_wow`..`uu` (`0x10066000..0x1006d0a4`), `.hexpthk` (`0x1006e000..0x1006e010`)
- **Exports**: `QcDxDmlExecUmdOp` (`0x1006e000` in `.hexpthk` -> jumps to ARM64EC-32 `0x100161f0`)
- **Imports (23 API-set DLLs)**: `api-ms-win-core-libraryloader-l1-2-0.dll`, `api-ms-win-core-synch-l1-2-0.dll`, etc.

### 8.2 Internal Architecture, Key Entry Points & Subsystems
- **CHPE v4 `CodeMap` (`0x10072a00`, `ImageBase=0x10000000`)**: `CodeMap[0]` (`0x10001000..0x10063a80`, `tag=1`) and `CodeMap[2]` (`0x10066000..0x1006d0a4`, `tag=1`) are **ARM64EC-32**; `CodeMap[1]` (`0x10064000..0x100654cf`, `tag=0`) and `CodeMap[3]` (`0x1006e000..0x1006e010`, `tag=0`) are **32-bit x86** (`.hexpthk` `0x1006e000` `QcDxDmlExecUmdOp`: `mov edi, edi; push ebp; mov ebp, esp; pop ebp; nop; jmp 0x100161f0`).
- **Decompiler Limitation**: IDA x86 fails on ARM64EC-32 `.text`; verified via **Capstone `CS_ARCH_ARM64`** over `0x10015200..0x10015380`, `0x100161f0..0x1001641c`, `0x10017300..0x10017354`, and `0x10050e70..0x10050ed0`.
- **Chip-ID Gates (`0x10017300` & `0x10050e70`)**: Capstone confirms `sub w8, w1, #0x70d, lsl #12; cmp w8, #0x600` (`0x70D600`), followed by `ccmp` against `0x70D310`, `0x70D420`, and `0x70D700`. Matches `qcdxdmlarm64x.dll`: `0x70D600`/`0x70D700` are accepted and `0x70D500` is rejected at the adapter gate, while the internal QCC TLV ASIC string table (`0x10015250..0x100152b8`) still maps `0x70D500`/`0x70D501`/`0x70D600`/`0x70D700`.

### 8.3 Reconstructed ARM64EC-32 Pseudocode (`qcdxdmlchpe.dll`, `ImageBase = 0x10000000`)

```c
// View: CHPE v4 ARM64EC-32 (CodeMap[0] ARM64EC: 0x10001000..0x10063a80, .hexpthk: 0x1006e000)
// Reconstructed from Capstone CS_ARCH_ARM64 disassembly at 0x10017300 and 0x10050e70.
int __fastcall MatchDmlChipId_ARM64EC(void *self, uint32_t chipId, uint32_t *outPtr) // 0x10017300
{
  // sub w8, w1, #0x70d, lsl #12 ; cmp w8, #0x600 -> chipId == 0x70D600
  if (chipId == 0x70D600 ||
      chipId == 0x70D310 ||
      chipId == 0x70D420 ||
      chipId == 0x70D700)
  {
    *outPtr = 0x10307D50; // adrp x8, #0x10307000; add w8, w8, #0xd50; str w8, [x2]
    return 0;             // STATUS_SUCCESS / supported
  }
  return 2;               // unsupported chipId (0x70D500 falls through here!)
}
```

### 8.4 `141.0` vs `181.0` Logic Changes
- **Synced `F-05` Chip-ID Gate**: Switched adapter validation (`0x10017300`, `0x10050e70`) from `0x70D500`/`0x70D700` to `0x70D600`/`0x70D700` (and A7x `0x70D310`/`0x70D420`), rejecting `0x70D500`.

---

## 9. `qcdxdmlx86.dll`

### 9.1 Metadata
- **SHA-256 (`181.0`)**: `7e1eaa17746596ee3847bf7bb37f45db425bf939fbf2566f94d910b6c9fa9881`
- **SHA-256 (`141.0`)**: `21bbceb2b79e8a820171e697d13736fc8fc5531936f444006f60bfefef2c1bd2`
- **File Size**: `13,379,800` B (`141.0`: `13,201,904` B, `+177,896` B)
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `32.0.181.0` / `368.1.0.0.0` (`OriginalFilename: qcdxdmlx86.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x1004146b`)
- **Exports**: `QcDxDmlExecUmdOp` (`0x10013b60`)
- **Imports (2 DLLs)**: `KERNEL32.dll`, `ADVAPI32.dll`

### 9.2 Internal Architecture, Key Entry Points & Subsystems
- **`QcDxDmlExecUmdOp` (`0x10013b60`, x86 view, `ImageBase=0x10000000`)**: Mirrors the ARM64X export (`a1[1] == 3`, `*a1 == 1` returning `{Create, Open, Destroy}` table, `*a1 == 2` returning GUID).
- **Instance Factory & Metadata Manager (`sub_100138E0`)**: Allocates a `20`-byte `DmlInstance`, extracts embedded `.rsrc` kernel blobs (IDs `101..108`) and TLV QCC targets via `sub_1000D390` + `sub_10014A20`, and instantiates either `A7xMetaDataManager` (`7394336`=`0x70D420`, `7394064`=`0x70D310`, `6341394`=`0x60C312`/`6341906`) or `A8xMetaDataManager` (`7394816`=`0x70D600`, `7395072`=`0x70D700`). `sub_100148C0` applies the same `0x70D600`/`0x70D700`/`0x70D310`/`0x70D420` filter.

### 9.3 Decompiled Pseudocode (`qcdxdmlx86.dll`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x1004146b)
// DmlInstance::Open @ 0x100138E0 (chip-ID dispatch -> A7xMetaDataManager vs A8xMetaDataManager)
int __stdcall sub_100138E0(unsigned int *a1, unsigned int **a2)
{
  _BYTE v9[256];
  unsigned int *v2 = (unsigned int *)sub_1002E4A2(20); // allocate DmlInstance
  *(_OWORD *)v2 = 0;
  v2[4] = 0;
  *v2 = (unsigned int)&DmlInstance::`vftable';
  v2[3] = *a1; // adapter GPU chipId

  sub_1002FE30(v9, 0, 256);
  int v3 = sub_1000D390(v2, (int)v9); // load resource blobs & TLV config
  if (v3 != 0)
    return v3;
  int v4 = sub_10014A20(v9);
  if (v4 == 0)
    return 1;
  v2[2] = v4;

  unsigned int v5 = v2[3];
  if (v5 <= 0x70D420)
  {
    if (v5 == 7394336 || v5 == 7394064 || v5 == 6341394 || v5 == 6341906) // A7x + 0x70D310/0x70D420
    {
      v3 = sub_1002E4A2(4);
      *(_DWORD *)v3 = &A7xMetaDataManager::`vftable';
      return 0;
    }
    return 2;
  }
  else if (v5 != 7394816 && v5 != 7395072) // != 0x70D600 && != 0x70D700 (rejects 0x70D500!)
  {
    return 2;
  }
  *(_DWORD *)v3 = &A8xMetaDataManager::`vftable';
  return 0;
}
```

### 9.4 `141.0` vs `181.0` Logic Changes
- **Fixed `F-05` (`0x70D600` acceptance)**: `sub_1000D390` (`0x1000d3e6`), `sub_100138E0` (`0x10013a43`), and `sub_100148C0` (`0x100148d4`) all switched from `0x70D500` to `0x70D600` (`7394816`) and `0x70D700` (`7395072`), rejecting `0x70D500`.

---
## 10. `libqcdx12arm64wslum.so`

### 10.1 Metadata
- **SHA-256 (`181.0`)**: `ecb309190c1d21cc9be67a2e26dd79c96449fa937764949f018976869e7d7200`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `9,180,656` B
- **Architecture / Mode**: ELF64 AArch64 (`ET_DYN`, unstripped dynamic symbols `12,750` entries), `ImageBase = 0x0`
- **Executable Sections**: `.init` (`0x19ca10..0x19ca28`), `.plt` (`0x19ca30..0x1b51e0`), `.text` (`0x1b51e0..0x4328cc`), `.fini` (`0x4328cc..0x4328e0`)
- **Key Exports**: `OpenAdapter12` (`0x1bfd60`), `D3D12OpenCompilerDDI` (`0x1bfd90`), `Dx12UmdInit` (`0x1bfd50`)
- **`DT_NEEDED` Shared Libraries**: `libstdc++.so.6`, `libm.so.6`, `libgcc_s.so.1`, `libc.so.6`, `ld-linux-aarch64.so.1`

### 10.2 Internal Architecture, Key Entry Points & Subsystems
- **WSL2 Runtime Bridge (No Direct `/dev/dxg` `ioctl`s)**: Contrary to standalone KMD callers, `libqcdx12arm64wslum.so` contains zero `/dev/dxg` device-open strings. Instead, `OpenAdapter12` (`0x1bfd60`) -> `DxAdapter::Create` (`0x1c26a0`) -> `DxAdapter::Open` (`0x1c2480`) stores the D3D12 runtime adapter handle (`*a2`) and callback table (`a2[2]`, copied `32` B at `0x1c24bc..0x1c24c0`) provided by Microsoft's Linux `libdxcore.so` / `libd3d12core.so` runtime (`pfnQueryAdapterInfoCb`, etc.).
- **`DxAdapter::QueryAdapterInfo` (`0x1c10e0`)**: Calls into the runtime's `QueryAdapterInfoCb` to obtain the `1840`-byte `UMDRIVERPRIVATE` struct and verifies `abiMajor == 4` (identical private ABI to Windows WDDM).
- **Shared Linux Compiler Resolution (`DxAdapter::LoadCompilerDll`, `0x1c0ca0`)**: Invokes `Win32LoadLibraryWithAsicIdFromCurrDir` (`0x2d38b0`) -> `Win32GetUserModeDriverPath` (`0x2d36e0`), which uses `dladdr()` on the current `.so`, strips the filename, and calls `dlopen(..., RTLD_NOW | RTLD_LOCAL /* 258 */)` to load `qcgpuarm64compilercore.so` (fallback `qcdxarm64compiler.so`) and resolve `QCCGetLLVMVersion`, `LoadQCC`, and `QNGCGetCompilerVersion`.
- **Hardware & Capabilities Dispatch**:
  - `DxAdapter::InitHw` (`0x1c11a0`) -> `DxHwFactory::Create` (`0x1e9700`): `chipFamily == 6` invokes `A7xInit`, `7..8` invokes `A8xInit` (`A8xEnv`, `A7xEnv`, plus `VenusEncodeDevice` / `VenusDecodeDevice` video classes built in).
  - `DxAdapter::DdiGetSupportedVersions` (`0x1bfdb0`): Returns up to `31` DDI version entries (including `0xB002D00010000` and `0xC005000660000` for WDDM `300`/`310`+).
  - `DxAdapter::DdiGetCaps` (`0x1c1820`): Routes `0x3EA..0x424+` and `DxAdapter::NativeFenceSupport` (`0x1c16c0`, `case 0x445`), enabling native fences when `(settings[8] & 0x10) != 0 && wddm > 0x13F` (`>= 0x140`, WDDM 3.2).
  - `D3D12OpenCompilerDDI` (`0x1bfd90`): Instantiates `DxCompilerPlugin::Create` (`0x1c2c20`) -> `DxCompilerPlugin::Init` (`0x1c27d0`) -> `DxCompilerPlugin::Open` (`0x1c28a0`).

### 10.3 Decompiled Pseudocode (`libqcdx12arm64wslum.so`, `ImageBase = 0x0`)

```cpp
// View: ELF64 AArch64 (.text: 0x1b51e0..0x4328cc, ImageBase = 0x0)
// DxAdapter::Open @ 0x1c2480
__int64 __fastcall DxAdapter::Open(__int64 a1, _QWORD *a2)
{
  *(_QWORD *)(a1 + 2304) = *a2;          // hRTAdapter from dxcore/libd3d12core
  _OWORD *v4 = (_OWORD *)a2[2];          // D3DDDI_ADAPTERCALLBACKS (32 B)
  *(_OWORD *)(a1 + 2320) = v4[0];
  *(_OWORD *)(a1 + 2336) = v4[1];
  *(_QWORD *)(a1 + 2224) = 0;

  unsigned int status = DxAdapter::QueryAdapterInfo((DxAdapter *)a1); // 0x1c10e0
  if (status != 0)
    return status;

  DxAdapter::LoadCompilerDll((DxAdapter *)a1); // 0x1c0ca0 -> dlopen(qcgpuarm64compilercore.so)
  status = (unsigned int)DxAdapter::InitHw((DxAdapter *)a1); // 0x1c11a0 -> DxHwFactory::Create (0x1e9700)
  if (status != 0)
    return status;

  __int64 reg = DxRegistry::Create(nullptr);
  *(_QWORD *)(a1 + 2192) = reg;
  return (reg != 0) ? 0 : 0x8007000E;
}

// DxAdapter::DdiGetCaps @ 0x1c1820 (showing WDDM 3.2 NativeFenceSupport hook)
__int64 __fastcall DxAdapter::DdiGetCaps(__int64 a1, _DWORD *a2)
{
  switch (*a2)
  {
    case 0x3EA: return DxAdapter::Dx12MemoryArchCaps();
    case 0x3EE: return DxAdapter::Dx12OptionsCaps();
    case 0x3F1: return DxAdapter::Dx12GpuVaCaps();
    case 0x3F4: return DxAdapter::Dx12ShaderModels();
    case 0x421: return DxAdapter::Dx12ProtectedResourceSessionsCaps();
    // case 0x445 routes to DxAdapter::NativeFenceSupport (0x1c16c0):
    // checks (settings[8] & 0x10) != 0 && wddmVersion > 0x13F
    default:    return 0;
  }
}
```

### 10.4 Added in `181.0` Analysis
- Enables hardware-accelerated Direct3D 12 inside **WSL2 ARM64 Linux guests** (`\Device\Dxgk` kernel paravirtualization via `libdxcore.so`), sharing the exact `UMDRIVERPRIVATE` (`1840` B, `abiMajor == 4`), A7x/A8x HAL, and `qcgpuarm64compilercore.so` compiler architecture with Windows `qcdx12arm64xum.dll`.

---

## 11. `qcvidencarm64xum.DLL`

### 11.1 Metadata
- **SHA-256 (`181.0`)**: `acdc3601de1b81534745e5843d02a676b0c2322b900432abda18fd6af96626df`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `213,808` B
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x1800293d8`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `1.0.0.4403` / `1.0.0.4403` (`OriginalFilename: qcvidencx86um8380.dll`)
- **Executable Sections**: `.text` (`0x180001000..0x180026036`), `.hexpthk` (`0x180027000..0x180027020`)
- **Exports**: `DxVidCreateVideoEncoder` (`0x180001580`)
- **Imports (4 DLLs)**: `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`

### 11.2 Internal Architecture, Key Entry Points & Subsystems
- **`DxVidCreateVideoEncoder` (`0x180001580`, ARM64 view, `ImageBase=0x180000000`)**: Qualcomm's D3D12/DxVid hardware video encoder DDI (`VenusEncodeDevice`).
  - Validates interface header `*(a1+4) == 3`, `*(a1+8) == 9`, and struct size `*a1 == 392` (`0x188`) bytes.
  - Allocates a `5904`-byte `VenusEncodeDevice` instance and maps 6 codec GUIDs to internal codec enums `{0, 2, 3, 1, 6, 12}` (covering H.264, HEVC, AV1, VP9, MPEG4 via `FillH264ProfileAndLevel`, `FillHEVCProfileAndLevel`, `FillAV1ProfileAndLevel`, etc., confirmed across 72 `VenusEncodeDevice::*` diagnostic strings).
  - Instantiates `VideoEncodeCmdMgr`, `VideoEncodeCbMgr`, `VideoEncodeCaps`, and `VideoEncodeCmdBldr`, invokes `VenusEncodeDevice::HwInit` (`sub_18001B730`), and populates the `88`-byte output DDI table (`a2`) with encoder callbacks including `sub_180004630`, `DdiVideoEncodeFrame` (`sub_180005FD0`), `sub_180006320`, `DdiDestroyVideoEncoder` (`sub_180018AD0`), and version tag `0x900000003`.
- **`VideoEncodeDevice::DdiVideoEncodeFrame` (`sub_180005FD0`) & `Destroy` (`sub_1800063D0`)**: Validates command/callback manager pointers and frame extension data size (`176` bytes), builds Venus firmware encode packets (`HwEncodeFrame`, `SendEncodeCommand`), and cleanly tears down command managers (`sub_1800063D0`).

### 11.3 Decompiled Pseudocode (`qcvidencarm64xum.DLL`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x180026036)
// DxVidCreateVideoEncoder @ 0x180001580 (condensed structural flow from verified decompilation)
__int64 __fastcall DxVidCreateVideoEncoder(_DWORD *pCreateArgs, _QWORD *pOutDdiTable)
{
  if (!pCreateArgs || !pOutDdiTable)
    return 0x80070057; // E_INVALIDARG

  // Validate DxVid video encoder DDI ABI (major=3, minor=9, structSize=392 B)
  if (pCreateArgs[1] != 3 || pCreateArgs[2] != 9 || pCreateArgs[0] != 392)
    return 0x80004005; // E_FAIL

  // Allocate 5904-byte VenusEncodeDevice, match 6 codec GUIDs -> {0,2,3,1,6,12},
  // initialize CommandManagerUtil (sub_180003908) & VenusEncodeDevice::HwInit (sub_18001B730).
  // Populate 88-byte output function table with callbacks:
  //   sub_180004630, sub_180005FD0 (DdiVideoEncodeFrame), sub_180006320, tag 0x900000003.
  return 0;
}

// VideoEncodeDevice::DdiVideoEncodeFrame @ 0x180005FD0
__int64 __fastcall sub_180005FD0(__int64 a1, __int64 a2, __int64 a3, __int64 a4)
{
  if (a1 == 0 || a2 == 0)
    return (unsigned int)-2147024809; // E_INVALIDARG

  if (*(_QWORD *)(a1 + 32) == 0 || *(_QWORD *)(a1 + 48) == 0 || *(_QWORD *)(a1 + 40) == 0)
  {
    sub_180001358(*((_QWORD *)off_1800310F0 + 2), 15, &unk_18002C9A0);
    return (unsigned int)-2147024809;
  }
  // Checks frame extension size == 176 B and submits HwEncodeFrame command buffer
  return 0;
}
```

### 11.4 Added in `181.0` Analysis
- New standalone ARM64X DxVid Video Encoder UMD decoupling D3D12/MF video encode hardware submission (`VenusEncodeDevice`) from the monolithic graphics UMD (`qcdx12arm64xum.dll`), supporting H.264, HEVC, AV1, VP9, and MPEG4.

---

## 12. `qcvidencx86um.DLL`

### 12.1 Metadata
- **SHA-256 (`181.0`)**: `c7333096b49f621135a88ac805ca0dbe13e0354e998d28a5e7d655de9c2f2630`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `110,384` B
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `1.0.0.4402` / `1.0.0.4402` (`OriginalFilename: qcvidencx86um8380.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x10011d0e`)
- **Exports**: `DxVidCreateVideoEncoder` (`0x100011f0`)
- **Imports (4 DLLs)**: `ADVAPI32.dll`, `KERNEL32.dll`, `api-ms-win-crt-runtime-l1-1-0.dll`, `api-ms-win-crt-heap-l1-1-0.dll`

### 12.2 Internal Architecture, Key Entry Points & Subsystems
- **`DxVidCreateVideoEncoder` (`0x100011f0`, x86 view, `ImageBase=0x10000000`)**: 32-bit x86 counterpart of `qcvidencarm64xum.DLL`. Checks `a1[1] == 3` (`0x10001245`), `a1[2] == 9`, and 32-bit create-struct size `*a1 == 340` (`0x154`, vs `392` B on 64-bit), then delegates to `sub_100037F0` to instantiate `VenusEncodeDevice`. Frame encoding dispatches through `VideoEncodeDevice::DdiVideoEncodeFrame` (`sub_100044C0`).

### 12.3 Decompiled Pseudocode (`qcvidencx86um.DLL`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x10011d0e)
// DxVidCreateVideoEncoder @ 0x100011f0
int __stdcall DxVidCreateVideoEncoder(_DWORD *a1, int a2)
{
  void *v2 = off_10015088;
  if ((*((_BYTE *)off_10015088 + 28) & 0x10) != 0 && *((_BYTE *)off_10015088 + 25) >= 5u)
  {
    sub_1000FD80(0xAu, *((_QWORD *)off_10015088 + 2), (int)"DxVidCreateVideoEncoder");
    v2 = off_10015088;
  }
  if (a1 == nullptr || a2 == 0)
    return (int)sub_10001040(10, &stru_10012B9C, *((_QWORD *)v2 + 2), 0);

  if (a1[1] != 3 || a1[2] != 9 || *a1 != 340) // 32-bit DxVid ABI v3.9, 340 B
  {
    if ((*((_BYTE *)v2 + 28) & 8) != 0 && *((_BYTE *)v2 + 25) >= 2u)
      sub_10001040(0xBu, &stru_10012B9C, *((_QWORD *)v2 + 2), a1[1]);
    return -2147467259; // E_FAIL
  }
  return sub_100037F0(a1, a2); // VenusEncodeDevice + DdiVideoEncodeFrame (sub_100044C0)
}
```

### 12.4 Added in `181.0` Analysis
- Provides WoW64 / 32-bit x86 `DxVidCreateVideoEncoder` support (`340`-byte input struct, `1.0.0.4402`) matching `qcvidencarm64xum.DLL`.

---
## 13. `qcvidencarm64xmftAV18480.DLL`

### 13.1 Metadata
- **SHA-256 (`181.0`)**: `a123be3e69d7c63f138cda203e89a3134ab39e04f8bfd81043b588d7ddd8d497`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `1,128,752` B
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x1800eb508`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `11.18.0.3504` / `11.18.0.3504` (`OriginalFilename: qcvidencx86mftAV18380.dll`, internal PDB `EncMftDev\ARM64EC\wp\Release\qcvidencarm64xmftAV18480.pdb`)
- **Executable Sections**: `.text` (`0x180001000..0x1800e7036`), `.hexpthk` (`0x1800e8000..0x1800e8050`)
- **Exports (4 COM Entry Points)**: `DllCanUnloadNow` (`0x180001870`), `DllGetClassObject` (`0x180001890`), `DllRegisterServer` (`0x1800019c0`), `DllUnregisterServer` (`0x180002410`)
- **Imports (11 DLLs)**: `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `ADVAPI32.dll`, `KERNEL32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, CRT API sets

### 13.2 Internal Architecture, Key Entry Points & Subsystems
- **COM Class & Media Foundation Registration**:
  - **CLSID**: `{0705AB91-0EC9-4D51-90E2-00C3360F41C4}` (`bswap64` check in `DllGetClassObject` `0x180001890`: `0x91AB0507C90E514D` + `0x90E200C3360F41C4`).
  - **`DllRegisterServer` (`0x1800019c0`)**: Registers `HKLM\Software\Classes\CLSID\{0705AB91-0EC9-4D51-90E2-00C3360F41C4}\InProcServer32` (`ThreadingModel = "Both"`, FriendlyName = `"QCOM Hardware Encoder - AV1"`), sets `MFT_ENUM_HARDWARE_VENDOR_ID_Attribute` (`"VEN_QCOM"`), and calls `MFTRegister(..., "QCOM Hardware Encoder - AV1", flags=4, cInputTypes=2 {"vids"/"NV12", "vids"/"P010"}, cOutputTypes=1 {"vids"/"AV01"}, pAttributes)`.
  - **`DllUnregisterServer` (`0x180002410`)**: Calls `RegDeleteTreeW` on the CLSID key and `MFTUnregister`.
- **Encoder Pipeline (`CQCVideoEncoderMft` / `CQVETransformAV1` / `CQVEICODECAV1`)**:
  - `sub_180002EC0` (`CQCVideoEncoderMft::CreateInstance`) allocates `6872` B (`sub_18006D010(6872)`), initializes 7 COM/MF vtables (`off_1800EEF70` et al.), 3 critical sections, 2 Win32 events, `MFCreateAttributes(..., 50)` (`VEN_QCOM`), `432`-byte `CQVETransformAV1` and `432`-byte caps objects, then calls `sub_180003D50`, `sub_1800045D8` (`InitializeDefaultConfiguration`), and `sub_180012D00`.
  - **`InitializeDefaultConfiguration` (`sub_1800045D8`)**: Reads registry overrides `VEncDisableEncoding`, `VEncDisableUbwc`, `ForcedMinMeanBitRateVal` from `HKLM\Software\QCOM\MFTs\VideoEncoder` and `EnableCryptoVA` from `HKLM\Software\QCOM\Drivers\DxKMD\CRYPTO`.
  - **`InitializeHardware` (`sub_18000C6E8`, ARM64EC twin `sub_18007D9C0`)**: Calls `CreateEncoderDevice` (`sub_18000CD18` -> `InitVideoDecoderDescription` `sub_18002DC50` -> D3D11/encoder device interface `(*(v0+352)+8)`), and updates frame rate (`NotifyFrameRateChange`, `sub_18003FF38`).

### 13.3 Decompiled Pseudocode (`qcvidencarm64xmftAV18480.DLL`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x1800e7036)
// DllGetClassObject @ 0x180001890
__int64 __fastcall DllGetClassObject(unsigned __int64 *a1, __int64 a2, _QWORD *a3)
{
  *a3 = 0;
  unsigned int v5 = -2147221231; // CLASS_E_CLASSNOTAVAILABLE
  if (bswap64(*a1) == 0x91AB0507C90E514DuLL
      && bswap64(a1[1]) == 0x90E200C3360F41C4uLL) // {0705AB91-0EC9-4D51-90E2-00C3360F41C4}
  {
    __int64 v11 = sub_18006C710(24, &unk_1800EBB28);
    if (v11 != 0)
    {
      *(_QWORD *)v11 = off_1800EED98;
      *(_DWORD *)(v11 + 8) = 1;
      *(_QWORD *)(v11 + 16) = sub_180002EC0; // CQCVideoEncoderMft::CreateInstance
      sub_180001120(&dword_18010D850);
      v5 = (**(__int64 (__fastcall ***)(__int64, __int64, _QWORD *))v11)(v11, a2, a3);
      (*(void (__fastcall **)(__int64))(*(_QWORD *)v11 + 16LL))(v11);
    }
    else
    {
      return (unsigned int)-2147024882; // E_OUTOFMEMORY
    }
  }
  return v5;
}

// CQCVideoEncoderMft::InitializeDefaultConfiguration @ 0x1800045D8 (excerpt)
__int64 __fastcall sub_1800045D8(__int64 a1)
{
  HKEY hKey = NULL;
  DWORD type = 0, cbData = 4, val = 0;
  if (RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"Software\\QCOM\\MFTs\\VideoEncoder", 0, 131353, &hKey) == 0)
  {
    if (RegQueryValueExW(hKey, L"VEncDisableEncoding", 0, &type, (LPBYTE)&val, &cbData) == 0)
      *(_DWORD *)(a1 + 5924) = (val != 0);
    if (RegQueryValueExW(hKey, L"VEncDisableUbwc", 0, &type, (LPBYTE)&val, &cbData) == 0)
      *(_DWORD *)(a1 + 5928) = (val != 0);
    RegCloseKey(hKey);
  }
  return sub_180061610(*(_QWORD *)(a1 + 344));
}
```

### 13.4 Added in `181.0` Analysis
- New ARM64X Media Foundation AV1 Hardware Encoder MFT (`AV01`, `NV12`/`P010` input), backed by D3D11/DxVid encoder interfaces (`D3D11CreateDevice` / `qcvidencarm64xum.DLL`).

---

## 14. `qcvidencarm64xmfth2648480.DLL`

### 14.1 Metadata
- **SHA-256 (`181.0`)**: `11da19cba9d1933e0c4343349df7f65029f4498fdbdc91f0ac7e54bb80af1525`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `1,128,744` B
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x1800eb508`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `11.18.0.3504` / `11.18.0.3504` (`OriginalFilename: qcvidencx86mfth2648380.dll`)
- **Executable Sections**: `.text` (`0x180001000..0x1800e7036`), `.hexpthk` (`0x1800e8000..0x1800e8050`)
- **Exports (4 COM Entry Points)**: `DllCanUnloadNow` (`0x180001870`), `DllGetClassObject` (`0x180001890`), `DllRegisterServer` (`0x1800019c0`), `DllUnregisterServer` (`0x180002420`)
- **Imports (11 DLLs)**: Identical to `qcvidencarm64xmftAV18480.DLL` (`MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, etc.)

### 14.2 Internal Architecture, Key Entry Points & Subsystems
- **COM Class & Registration**:
  - **CLSID**: `{7790EE16-08E3-426D-AADA-F96774308EA1}` (`0x16EE9077E3086D42` + `0xAADAF96774308EA1` in `DllGetClassObject` `0x180001890`).
  - **`DllRegisterServer` (`0x1800019c0`)**: Friendly name `"QCOM Hardware Encoder - H264"`, attributes `"QC H264 Encode HW-MFT"` and `"VEN_QCOM"`, `MFTRegister(..., flags=4, cInputTypes=1 {"vids"/"NV12"}, cOutputTypes=2 {"vids"/"H264", ...})`.
  - **`DllUnregisterServer` (`0x180002420`)**: Deletes `HKLM\Software\Classes\CLSID\{7790EE16-08E3-426d-AADA-F96774308EA1}` and calls `MFTUnregister`.
- **H.264 Codec Implementation**: Shares the `6872`-byte `CQCVideoEncoderMft` framework (`sub_180002ED0` -> `sub_180003D60`, `sub_1800045E8`, `sub_180012D10`) paired with `CQVETransformH264` / `CQVEICODECH264` (`HandleH264CABACEnable`, `ValidateMarkLTRFrame`, `ValidateForceKeyFrame`, `MFVideoFormat_H264`).

### 14.3 Decompiled Pseudocode (`qcvidencarm64xmfth2648480.DLL`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x1800e7036)
// DllGetClassObject @ 0x180001890 & DllUnregisterServer @ 0x180002420
__int64 __fastcall DllGetClassObject(unsigned __int64 *a1, __int64 a2, _QWORD *a3)
{
  *a3 = 0;
  unsigned int v5 = -2147221231;
  if (bswap64(*a1) == 0x16EE9077E3086D42LL
      && bswap64(a1[1]) == 0xAADAF96774308EA1uLL) // {7790EE16-08E3-426D-AADA-F96774308EA1}
  {
    __int64 v11 = sub_18006C720(24, &unk_1800EBB28);
    if (v11 != 0)
    {
      *(_QWORD *)v11 = off_1800EED98;
      *(_DWORD *)(v11 + 8) = 1;
      *(_QWORD *)(v11 + 16) = sub_180002ED0; // CQCVideoEncoderMft::CreateInstance
      sub_180001120(&dword_18010D850);
      v5 = (**(__int64 (__fastcall ***)(__int64, __int64, _QWORD *))v11)(v11, a2, a3);
      (*(void (__fastcall **)(__int64))(*(_QWORD *)v11 + 16LL))(v11);
    }
    else
    {
      return (unsigned int)-2147024882;
    }
  }
  return v5;
}

__int64 DllUnregisterServer() // 0x180002420
{
  __int64 result = RegDeleteTreeW((HKEY)-2147483646LL,
      L"Software\\Classes\\CLSID\\{7790EE16-08E3-426d-AADA-F96774308EA1}");
  if (result == 2 || result == 0)
  {
    result = MFTUnregister(0x426D08E37790EE16LL, 0xA18E307467F9DAAAuLL);
    if ((_DWORD)result == -2147024894)
      return 0;
  }
  return (unsigned int)result;
}
```

### 14.4 Added in `181.0` Analysis
- New ARM64X Media Foundation H.264/AVC Hardware Encoder MFT (`NV12` input, CABAC & Long-Term Reference frame support).

---

## 15. `qcvidencarm64xmfthevc8480.DLL`

### 15.1 Metadata
- **SHA-256 (`181.0`)**: `6b509c5be49573becc0bdce3de5aeba95a818397c9c75d1c19f9d25998b9bf50`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `1,128,752` B
- **Architecture / Mode**: PE32+ ARM64X (`Machine=0xAA64`, `arm64x=True`, `CHPEMetadataPointer=0x1800eb508`), `ImageBase = 0x180000000`
- **FileVersion / ProductVersion**: `11.18.0.3504` / `11.18.0.3504` (`OriginalFilename: qcvidencx86mfthevc8380.dll`)
- **Executable Sections**: `.text` (`0x180001000..0x1800e7036`), `.hexpthk` (`0x1800e8000..0x1800e8050`)
- **Exports (4 COM Entry Points)**: `DllCanUnloadNow` (`0x180001870`), `DllGetClassObject` (`0x180001890`), `DllRegisterServer` (`0x1800019c0`), `DllUnregisterServer` (`0x180002430`)
- **Imports (11 DLLs)**: Identical to `qcvidencarm64xmftAV18480.DLL`

### 15.2 Internal Architecture, Key Entry Points & Subsystems
- **COM Class & Registration**:
  - **CLSID**: `{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}` (`0x75FEAF5AA44E4C42` + `0x89E34A1E3F9A570D` in `DllGetClassObject` `0x180001890`).
  - **`DllRegisterServer` (`0x1800019c0`)**: Friendly name `"QCOM Hardware Encoder - HEVC"`, attribute `"QC HEVC Encode HW-MFT"`, `MFTRegister(..., flags=4, cInputTypes=2 {"vids"/"NV12", "vids"/"P010"}, cOutputTypes=2 {"vids"/"HEVC", ...})`.
- **HEVC Codec Implementation**: Allocates `6872` B `CQCVideoEncoderMft` in `sub_180002EE0` (`sub_180003D70`, `sub_1800045F8`, `sub_180012D20`), exposing `CQVEICODECHEVC` (`HandleIDRfreq`, `HandleMaxCTBSize`, `HandleCTBSize`, `MFVideoFormat_HEVC`, `MFVideoFormat_HEVC_HDCP`).

### 15.3 Decompiled Pseudocode (`qcvidencarm64xmfthevc8480.DLL`, `ImageBase = 0x180000000`)

```c
// View: PE32+ ARM64 (.text: 0x180001000..0x1800e7036)
// DllGetClassObject @ 0x180001890
__int64 __fastcall DllGetClassObject(unsigned __int64 *a1, __int64 a2, _QWORD *a3)
{
  *a3 = 0;
  unsigned int v5 = -2147221231;
  if (bswap64(*a1) == 0x75FEAF5AA44E4C42LL
      && bswap64(a1[1]) == 0x89E34A1E3F9A570DuLL) // {5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}
  {
    __int64 v11 = sub_18006C730(24, &unk_1800EBB28);
    if (v11 != 0)
    {
      *(_QWORD *)v11 = off_1800EED98;
      *(_DWORD *)(v11 + 8) = 1;
      *(_QWORD *)(v11 + 16) = sub_180002EE0; // CQCVideoEncoderMft::CreateInstance
      sub_180001120(&dword_18010D850);
      v5 = (**(__int64 (__fastcall ***)(__int64, __int64, _QWORD *))v11)(v11, a2, a3);
      (*(void (__fastcall **)(__int64))(*(_QWORD *)v11 + 16LL))(v11);
    }
    else
    {
      return (unsigned int)-2147024882;
    }
  }
  return v5;
}
```

### 15.4 Added in `181.0` Analysis
- New ARM64X Media Foundation HEVC Hardware Encoder MFT supporting 8-bit (`NV12`), 10-bit (`P010`), and HDCP protected HEVC output.

---

## 16. `qcvidencx86mftAV18480.DLL`

### 16.1 Metadata
- **SHA-256 (`181.0`)**: `1d759e828003b0f00fe5659790e474cdb92b62991dd5cf1c83ef55ccf895373e`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `512,304` B
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `11.18.0.3502` / `11.18.0.3502` (`OriginalFilename: qcvidencx86mftAV18380.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x10062d00`)
- **Exports (4 COM Entry Points)**: `DllCanUnloadNow` (`0x10001430`), `DllGetClassObject` (`0x10001440`), `DllRegisterServer` (`0x10001510`), `DllUnregisterServer` (`0x10001c80`)
- **Imports (11 DLLs)**: `MFPlat.DLL`, `d3d11.dll`, `PROPSYS.dll`, `KERNEL32.dll`, `ADVAPI32.dll`, `OLEAUT32.dll`, `ole32.dll`, `bcrypt.dll`, CRT API sets

### 16.2 Internal Architecture, Key Entry Points & Subsystems
- **32-bit COM Server (`QVideoEncClassFactory`)**: `DllGetClassObject` (`0x10001440`) validates CLSID `{0705AB91-0EC9-4D51-90E2-00C3360F41C4}` (`xmmword_10064BB8`), constructs a `0xC`-byte `QVideoEncClassFactory` pointing to `sub_10002340` (`Encoder_CreateInstance`), which invokes `sub_100023D0` (`CQCVideoEncoderMft::CreateInstance`). `sub_100023D0` allocates a `0x918`-byte (`2328` B, vs `6872` B on 64-bit) `CQCVideoEncoderMft` object via `sub_10002AB0`, configures MFT attributes (`sub_100025B0`), loads `HKLM\Software\QCOM\MFTs\VideoEncoder` settings (`sub_10003830`), and initializes codec state (`sub_10009B00`).
- **`DllRegisterServer` (`0x10001510`) & `DllUnregisterServer` (`0x10001c80`)**: Registers/unregisters the identical AV1 CLSID, `"QCOM Hardware Encoder - AV1"`, and `"QC AV1 Encode HW-MFT"` for 32-bit WoW64 processes.

### 16.3 Decompiled Pseudocode (`qcvidencx86mftAV18480.DLL`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x10062d00)
// DllCanUnloadNow @ 0x10001430 & Factory Entry @ 0x10002340
HRESULT __stdcall DllCanUnloadNow()
{
  return dword_100720BC != 0;
}

int __stdcall sub_10002340(int a1, int a2, __int128 a3)
{
  if ((*(_BYTE *)(off_10071100 + 28) & 0x20) != 0 && *(_BYTE *)(off_10071100 + 25) >= 5u)
    sub_10001E70(0xEu, &stru_10064C28, *(_QWORD *)(off_10071100 + 16), 0, (int)"Encoder_CreateInstance");

  int v3 = sub_100023D0(a1, (_DWORD *)a2, a3); // allocates 0x918 B CQCVideoEncoderMft
  if ((*(_BYTE *)(off_10071100 + 28) & 0x40) != 0 && *(_BYTE *)(off_10071100 + 25) >= 5u)
    sub_10001E70(0xFu, &stru_10064C28, *(_QWORD *)(off_10071100 + 16), 0, (int)"Encoder_CreateInstance");
  return v3;
}
```

### 16.4 Added in `181.0` Analysis
- WoW64 32-bit x86 AV1 hardware encoder MFT pairing with `qcvidencx86um.DLL`.

---

## 17. `qcvidencx86mfth2648480.DLL`

### 17.1 Metadata
- **SHA-256 (`181.0`)**: `205b31786c29055c3761cb8994e3acb192b56e008d0b041536ebf044b2dd5d15`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `512,304` B
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `11.18.0.3502` / `11.18.0.3502` (`OriginalFilename: qcvidencx86mfth2648380.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x10062d00`)
- **Exports (4 COM Entry Points)**: `DllCanUnloadNow` (`0x10001430`), `DllGetClassObject` (`0x10001440`), `DllRegisterServer` (`0x10001510`), `DllUnregisterServer` (`0x10001c80`)
- **Imports (11 DLLs)**: Identical to `qcvidencx86mftAV18480.DLL`

### 17.2 Internal Architecture, Key Entry Points & Subsystems
- **32-bit COM Server (`QVideoEncClassFactory`)**: `DllGetClassObject` (`0x10001440`) checks CLSID `{7790EE16-08E3-426D-AADA-F96774308EA1}` (`xmmword_10064990`), creates `QVideoEncClassFactory` pointing to `sub_10002340` (`Encoder_CreateInstance` -> `sub_100023D0`). `DllRegisterServer` (`0x10001510`) registers `"QCOM Hardware Encoder - H264"` / `"QC H264 Encode HW-MFT"`.

### 17.3 Decompiled Pseudocode (`qcvidencx86mfth2648480.DLL`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x10062d00)
// DllGetClassObject @ 0x10001440 & DllUnregisterServer @ 0x10001c80
HRESULT __stdcall DllGetClassObject(const IID *const rclsid, const IID *const riid, LPVOID *ppv)
{
  __int128 *v4 = &xmmword_10064990; // {7790EE16-08E3-426D-AADA-F96774308EA1}
  unsigned int v5 = 12;
  *ppv = nullptr;
  const IID *cur = rclsid;
  bool v6;
  do {
    if (cur->Data1 != *(_DWORD *)v4)
      return -2147221231; // CLASS_E_CLASSNOTAVAILABLE
    cur = (const IID *)((char *)cur + 4);
    v4 = (__int128 *)((char *)v4 + 4);
    v6 = v5 < 4;
    v5 -= 4;
  } while (!v6);

  void **v7 = (void **)operator new(0xCu, (const struct std::nothrow_t *)&unk_10063C50);
  if (!v7)
    return -2147024882;
  v7[0] = &QVideoEncClassFactory::`vftable';
  v7[1] = (void *)1;
  v7[2] = (void *)sub_10002340;
  _InterlockedIncrement(&dword_100720BC);
  HRESULT hr = ((HRESULT (__stdcall *)(void **, const IID *const, LPVOID *))(*(void ***)v7)[0])(v7, riid, ppv);
  ((void (__stdcall *)(void **))(*(void ***)v7)[2])(v7);
  return hr;
}
```

### 17.4 Added in `181.0` Analysis
- WoW64 32-bit x86 H.264 hardware encoder MFT pairing with `qcvidencx86um.DLL`.

---

## 18. `qcvidencx86mfthevc8480.DLL`

### 18.1 Metadata
- **SHA-256 (`181.0`)**: `5ec93c2e25876677b8b60bb6474476376808e0fb1c1f701e670e078cfbbd91a6`
- **Status (`141.0` vs `181.0`)**: **ADDED IN `181.0`** (absent from `141.0`)
- **File Size**: `512,304` B
- **Architecture / Mode**: Pure PE32 x86 (`Machine=0x014C`, `arm64x=False`, `CHPE=0`), `ImageBase = 0x10000000`
- **FileVersion / ProductVersion**: `11.18.0.3502` / `11.18.0.3502` (`OriginalFilename: qcvidencx86mfthevc8380.dll`)
- **Executable Sections**: `.text` (`0x10001000..0x10062d00`)
- **Exports (4 COM Entry Points)**: `DllCanUnloadNow` (`0x10001430`), `DllGetClassObject` (`0x10001440`), `DllRegisterServer` (`0x10001510`), `DllUnregisterServer` (`0x10001c90`)
- **Imports (11 DLLs)**: Identical to `qcvidencx86mftAV18480.DLL`

### 18.2 Internal Architecture, Key Entry Points & Subsystems
- **32-bit COM Server (`QVideoEncClassFactory`)**: `DllGetClassObject` (`0x10001440`) checks CLSID `{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}` (`xmmword_10064A50`), installs factory callback `sub_10002350` (`Encoder_CreateInstance` -> `sub_100023E0`), and registers `"QCOM Hardware Encoder - HEVC"` / `"QC HEVC Encode HW-MFT"` via `DllRegisterServer` (`0x10001510`). `DllUnregisterServer` (`0x10001c90`) deletes the CLSID tree and calls `MFTUnregister`.

### 18.3 Decompiled Pseudocode (`qcvidencx86mfthevc8480.DLL`, `ImageBase = 0x10000000`)

```c
// View: PE32 x86 (.text: 0x10001000..0x10062d00)
// Factory Entry @ 0x10002350 & DllUnregisterServer @ 0x10001c90
int __stdcall sub_10002350(int a1, int a2, __int128 a3)
{
  if ((*(_BYTE *)(off_10071100 + 28) & 0x20) != 0 && *(_BYTE *)(off_10071100 + 25) >= 5u)
    sub_10001E80(0xEu, &stru_10064C28, *(_QWORD *)(off_10071100 + 16), 0, (int)"Encoder_CreateInstance");

  int v3 = sub_100023E0(a1, (_DWORD *)a2, a3); // HEVC CQCVideoEncoderMft::CreateInstance
  if ((*(_BYTE *)(off_10071100 + 28) & 0x40) != 0 && *(_BYTE *)(off_10071100 + 25) >= 5u)
    sub_10001E80(0xFu, &stru_10064C28, *(_QWORD *)(off_10071100 + 16), 0, (int)"Encoder_CreateInstance");
  return v3;
}

HRESULT __stdcall DllUnregisterServer() // 0x10001c90
{
  HRESULT result = RegDeleteTreeW(HKEY_LOCAL_MACHINE,
      L"Software\\Classes\\CLSID\\{5AAFFE75-4EA4-424C-89E3-4A1E3F9A570D}");
  if (result == 2 || result == 0)
  {
    result = MFTUnregister((CLSID)xmmword_10064A50);
    if (result == -2147024894)
      return 0;
  }
  return result;
}
```

### 18.4 Added in `181.0` Analysis
- WoW64 32-bit x86 HEVC hardware encoder MFT pairing with `qcvidencx86um.DLL`.
