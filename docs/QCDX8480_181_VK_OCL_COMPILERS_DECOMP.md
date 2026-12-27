# Qualcomm Adreno Driver `32.0.181.0` (`qcdx8480`) — Vulkan, OpenCL, CLML & Compiler Core Decompilation Analysis

> **Scope**: Binary reverse engineering and decompiled/reconstructed C/C++ analysis of all **15 Vulkan, OpenCL, OpenCL-ML (CLML/KCL), and GPU shader/kernel compiler binaries** in `qcdx8480/` (`32.0.181.0`), diffed against `qcdx8750/` (`32.0.141.0` / `DX.50.35.00`) and evaluated for **Adreno 830 R1** (`GSL_CHIPID = 0x44050001`, `ChipId = 0x70D500`, `RevId = 0xD5000014`, Snapdragon 8 Elite `SM8750`) vs `0x70D600` (`0x44060010..30`), `0x70D700` (`0x44070010..41`), and `A850` (`0x50010010..0x50050080` / `0x850100..0x850500`) support.
>
> **Deliverable Target**: Standalone technical reference (strictly offline static PE/ELF parsing + IDA Pro `idalib` / Hex-Rays decompilation + Capstone ARM64/x86/ARM64EC-32 instruction reconstruction).

---

## Executive Summary: `32.0.141.0` → `32.0.181.0` Architectural Shifts

1. **OpenCL Compiler Backend Split (`51.8 MB` → `250 KB` + `127.48 MB`)**:
   - In `32.0.141.0`, `qcclarm64xcompiler.dll` (`51,802,096 B`) embedded the entire LLVM/QCLC OpenCL compiler statically. In `32.0.181.0`, `qcclarm64xcompiler.dll` shrinks to a `250,160 B` wrapper (`21` exports) that dynamically loads the newly introduced **`qcclarm64xcompilercore.dll`** (`127,476,016 B`, `LoadQCLC` + `LoadLLC`, `"E17.52.13.01"`).
2. **CLML Precompiled Kernel Archive Consolidation (`CB.dll` `-20.72 MB`, `kcl.dll` `78 → 23` exports)**:
   - `CB.dll` shrunk from `32.88 MB` (`25.47 MB` `.rdata`) to `12.16 MB` (`4.50 MB` `.rdata`), offloading its OpenCL-ML precompiled `.rdata` shader/kernel tables while `kcl.dll` (`32.26 MB`, of which `31.70 MB` is `.rdata`) refactored `56` per-operator `KclCreate*Kernels` exports into unified `KclCreateKernels(opCode, ...)` (`0x101..0x142`) dispatched by `kernelmanager.dll`.
3. **Vulkan Loader/ICD Upgrade (`1.3.288` → `1.4.357.0`) & Compiler Discovery**:
   - `vulkan-1.dll` and `vulkaninfo.exe` advance to Khronos Vulkan `1.4.357.0` (`+19` loader exports). `qcvkarm64xum.dll` advances from `344` to `349` exports (`+5`: `vkCmdDecompressMemoryEXT`, `vkCmdDecompressMemoryIndirectCountEXT`, `vkGetRenderAreaGranularity2EXT`, `vkWaitForPresentKHR`, `vkWaitForPresent2KHR`), switches from Win32 sync handles to DRM-FD `gsl_syncobj_create`, and retains native `0x44050001 -> 0x70D500` (`RevId 0xD5000014`) + ARM64EC stepping remaps.
4. **Cross-Architecture Compiler Core & Linux WSL2 Parity Gap**:
   - All three Windows QCC compiler cores (`qcgpuarm64xcompilercore.DLL`, `qcgpuchpecompilercore.dll`, `qcgpux86compilercore.DLL`) plus `qcvkarm64xcompiler.dll` expose `QCCGetLLVMVersion() == 170` (`E17.52.13.01`) and `QCCIsChipIDSupported(uint32_t)` backed by a **byte-identical 146-DWORD GSL chip-ID table** covering `0x44050001`, `0x44060010..30`, `0x44070010..41`, and `0x50010010..0x50050080`.
   - Newly added **`qcgpuarm64compilercore.so`** (`89.18 MB`, WSL2 ELF64 AArch64) carries the **exact same 146-DWORD set** at `0x2386070..0x23862b8` (with 5 entries reordered: `indices 109–110` swapped and `indices 125–127` rotated) plus unstripped LLVM/QCC C++ metadata (`11,617` `.dynsym` entries), **but its `QCCGetLLVMVersion()` returns `31` (`E031.52.13.01`)** rather than `170` (`E17.52.13.01`).

### Partial-Decompilation Policy for `>30 MB` Binaries
Six binaries in this milestone exceed `30 MB`: `kcl.dll` (`32.26 MB`), `qcclarm64xcompilercore.dll` (`127.48 MB`), `qcgpuarm64xcompilercore.DLL` (`73.90 MB`), `qcgpuchpecompilercore.dll` (`40.54 MB`), `qcgpux86compilercore.DLL` (`31.18 MB`), and `qcgpuarm64compilercore.so` (`89.18 MB`). Because IDA `idalib` runs synchronous whole-binary auto-analysis on open (timing out at `300,000 ms` once `.text` reaches `~22 MB`, as observed directly on `qcgpux86compilercore.DLL`), **targeted slice decompilation/reconstruction** is applied to all six:
- For `kcl.dll` (`0.50 MB` `.text` + `31.70 MB` `.rdata`), IDA Pro opened and decompiled the entry/dispatch logic directly.
- For the five LLVM/QCC/QCLC compiler cores (`22.8 MB`–`93 MB` executable `.text`), PE/ELF headers, export directories, `.hexpthk` / CHPE v4 `CodeMap` tables, chip-ID `.rdata`/`.rodata` arrays, and exported entry-point machine code (`LoadQCC`, `LoadLLC`, `LoadQCLC`, `QCCGetLLVMVersion`, `QCCIsChipIDSupported`, `compile`) were directly disassembled with Capstone (ARM64, x86, ARM64EC-32) and reconstructed into exact C/C++ signatures and logic.

---

## 1. `qcvkarm64xum.dll` (Qualcomm Vulkan ICD User-Mode Driver)

### 1.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcvkarm64xum.dll` (`26,802,480 B`, SHA-256 `8fd972d0731fda81104e2bad9ed6fbc657066939bb7080418589f94817f6e32e`)
- **Comparison (`141.0`)**: `qcdx8750/qcvkarm64xum.dll` (`30,426,096 B`, SHA-256 `9dea192b66904821a41edd538a727c193b53c3eabc2e7943cf0005c01ce029d3`) — **`-3.62 MB` (`-11.9%`)**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `Magic=0x20B`, `ImageBase=0x180000000`, `SizeOfImage=0x19c4000`, `EntryPoint=0x1805b0be0`, `CHPE=0x180bf11c8`)
- **Executable Sections & CodeMap**:
  - `.text`: `0x180001000..0x180bdaa76` (`t0` ARM64 `0x180001000..0x1805c8af8`, `t1` ARM64EC `0x1805c9000..0x180bd9a3c`, `t2` `0x180bda000..0x180bdc5e0`)
  - `.hexpthk`: `0x180bdb000..0x180bdc5e0`, `fothk`: `0x180bdd000..0x180bde000`
- **Version Info**: `FileVersion="32.0.181.0"`, `ProductVersion="0897.3.0.0.0"`
- **Exports**: `349` (`+5` vs `344` in `141.0`)
  - Added exports: `vkCmdDecompressMemoryEXT` (`0x180067b70`), `vkCmdDecompressMemoryIndirectCountEXT` (`0x180067cc0`), `vkGetRenderAreaGranularity2EXT` (`0x180053b60`), `vkWaitForPresentKHR` (`0x180060e10`), `vkWaitForPresent2KHR` (`0x180060e50`).
- **Key Imports (`17` DLLs)**: `libgsluser.dll` (`65`), `adreno_utils.dll` (`4`), `WS2_32.dll` (`13`), `KERNEL32.dll` (`83`), `USER32.dll` (`5`), `ADVAPI32.dll` (`10`), UCRT (`11` DLLs).

### 1.2 Internal Architecture & Entry Points
- **Khronos ICD Negotiation**: `vk_icdNegotiateLoaderICDInterfaceVersion @ 0x1800695b0` clamps `*pSupportedVersion` to `7` (Vulkan ICD interface v7).
- **Chip-ID Mapping (`sub_18010F6A8` native ARM64 / `sub_1806C82B0` ARM64EC)**: Translates `GSL_CHIPID` into internal `(ChipId, RevId, GpuFamily)`:
  - `0x44050001` (`Adreno 830 R1 / SM8750`) → `ChipId = 0x70D500`, `RevId = 0xD5000014` (`"Adreno 830"` / `70D5` family).
  - `0x44060010..0x44060030` → `0x70D600` (`Adreno 830/840` derivative).
  - `0x44070010..0x44070041` → `0x70D700`.
  - `0x50010010..0x50050080` → `0x850100..0x850500` (next-gen Adreno 850 family).
  - ARM64EC path (`sub_1806C82B0`) additionally normalizes pre-production steppings (`0x44050432 -> 0x44050431`, `0x44050422 -> 0x44050421`, `0x44050E30 -> 0x44050E31`, `0x44050E20 -> 0x44050E21`) before invoking `LoadACC`.
- **Compiler Bridge Loading (`sub_1807240A8`, `sub_180724270`)**: Dynamically calls `LoadLibraryA("qcvkarm64xcompiler.dll")` and resolves `LoadACC`, `QCCGetLLVMVersion`, and `QCCIsChipIDSupported`.
- **WDDM 3.2 / DRM-FD Syncobj Transition (`sub_180707250`)**: Uses `gsl_syncobj_create` from a POSIX/DRM file descriptor (`"gsl_syncobj_create from an FD failed"`) and queries `gsl_get_device_drm_properties` alongside GSL WDDM paths.

### 1.3 Key Decompiled Pseudocode
```c
// vk_icdNegotiateLoaderICDInterfaceVersion @ 0x1800695b0
uint32_t __fastcall vk_icdNegotiateLoaderICDInterfaceVersion(uint32_t *pSupportedVersion) {
    if (!pSupportedVersion)
        return 0;
    if (*pSupportedVersion > 7)
        *pSupportedVersion = 7;
    return 0; // VK_SUCCESS
}

// sub_18010F6A8 @ 0x18010f6a8 — Native ARM64 GSL_CHIPID -> Adreno ChipId/RevId decoder
int __fastcall sub_18010F6A8(uint32_t gsl_chipid, uint32_t *out_chip_id, uint32_t *out_rev_id) {
    switch (gsl_chipid) {
    case 0x44050001u: // Adreno 830 R1 (SM8750 / X1E80100 class)
        *out_chip_id = 0x70D500u;
        *out_rev_id  = 0xD5000014u;
        return 1;
    case 0x44060010u:
    case 0x44060020u:
    case 0x44060030u:
        *out_chip_id = 0x70D600u;
        *out_rev_id  = 0xD6000000u | (gsl_chipid & 0xFFu);
        return 1;
    case 0x44070010u:
    case 0x44070020u:
    case 0x44070030u:
    case 0x44070040u:
    case 0x44070041u:
        *out_chip_id = 0x70D700u;
        *out_rev_id  = 0xD7000000u | (gsl_chipid & 0xFFu);
        return 1;
    case 0x50010010u: case 0x50010020u: case 0x50010310u:
    case 0x50020010u: case 0x50020020u:
    case 0x50030010u: case 0x50030020u: case 0x50030030u:
    case 0x50050010u: case 0x50050080u:
        *out_chip_id = 0x850000u | ((gsl_chipid >> 16) & 0xFu) << 8;
        *out_rev_id  = gsl_chipid;
        return 1;
    default:
        return 0;
    }
}

// vkCmdDecompressMemoryEXT @ 0x180067b70 -> sub_1800C64D8 @ 0x1800c64d8
void __fastcall vkCmdDecompressMemoryEXT(void *cmdBuf, uint32_t regionCount, const void *pRegions) {
    if (cmdBuf && regionCount && pRegions)
        sub_1800C64D8(cmdBuf, regionCount, pRegions, 0 /* direct */);
}

// sub_1806C82B0 @ 0x1806c82b0 — ARM64EC stepping normalization + LoadACC init
uint32_t __fastcall sub_1806C82B0(uint32_t gsl_chipid, HMODULE hCompiler) {
    uint32_t norm = gsl_chipid;
    if (norm == 0x44050432u) norm = 0x44050431u;
    else if (norm == 0x44050422u) norm = 0x44050421u;
    else if (norm == 0x44050E30u) norm = 0x44050E31u;
    else if (norm == 0x44050E20u) norm = 0x44050E21u;
    auto pLoadACC = (int (*)(void *))GetProcAddress(hCompiler, "LoadACC");
    return pLoadACC ? sub_1807240A8(norm, pLoadACC) : 0xFFFFFFFFu;
}
```

### 1.4 `32.0.141.0` vs `32.0.181.0` Diff
- Binary shrank by `3.62 MB` due to compiler/utility deduplication while adding **5 Vulkan 1.4 / EXT / KHR entry points** (`vkCmdDecompressMemoryEXT`, `vkCmdDecompressMemoryIndirectCountEXT`, `vkGetRenderAreaGranularity2EXT`, `vkWaitForPresentKHR`, `vkWaitForPresent2KHR`).
- **Sync & Properties**: `181.0` introduces DRM-FD syncobj import (`sub_180707250`) and `gsl_get_device_drm_properties` alongside native WDDM 3.2 handles, plus explicit `0x50010010..0x50050080` (`0x850xxx`) chip support while keeping **`0x44050001 -> 0x70D500 / 0xD5000014` (`Adreno 830 R1`) intact**.

---

## 2. `qcvkarm64xcompiler.dll` (Qualcomm Vulkan SPIR-V / QCC Compiler Bridge)

### 2.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcvkarm64xcompiler.dll` (`4,875,056 B`, SHA-256 `04e9e438713104398d61d07fbacedd0d1256eb07929c1a3e12fe8030eb11cdbc`)
- **Comparison (`141.0`)**: `qcdx8750/qcvkarm64xcompiler.dll` (`3,246,064 B`, SHA-256 `7bb448be6127a3ac75933c8191b0148475fbce43394183c39c9a4deb52a3b484`) — **`+1.63 MB` (`+50.2%`)**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x4fb000`, `EntryPoint=0x1801b5560`, `CHPE=0x1803b8d28`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x1803b0056)` (`t0:0x180001000..0x1801c935c`, `t1:0x1801ca000..0x1803aff8c`, `t2:0x1803b0000..0x1803b1040`), `.hexpthk(0x1803b1000..0x1803b1040)`
- **Version Info**: `FileVersion="E17.52.13.01"`, `InternalName="qcgpucompiler"`
- **Exports (`3`)**: `LoadACC @ 0x1801b2430`, `QCCGetLLVMVersion @ 0x180395680`, `QCCIsChipIDSupported @ 0x180395690` (`+2` vs `1` export `LoadACC` in `141.0`)
- **Imports (`12` DLLs)**: `KERNEL32.dll` (`79`), `SHELL32.dll` (`1`), `ole32.dll` (`1`), UCRT (`9` DLLs).

### 2.2 Internal Architecture & Entry Points
- `qcvkarm64xcompiler.dll` translates Vulkan SPIR-V into Qualcomm Compiler Common (QCC) IR/descriptors and delegates final LLVM 17 backend codegen to **`qcgpuarm64xcompilercore.dll`** via `LoadQCC(size=48, version=5)` inside `sub_18001B8C8`.
- `LoadACC @ 0x1801b2430` takes a 48-byte `LoadQCC`-style request (`flags` at `+0x04`, `version == 5` at `+0x08`) and writes 4 ACC callback pointers into `+0x10..+0x28` (`sub_18001BD30`, `sub_18001C620`, `sub_1801B2570`, `sub_1801B37E0`).
- New export `QCCGetLLVMVersion @ 0x180395680` returns `170` (`0xAA`), identifying LLVM 17 (`E17.52.13.01`).
- New export `QCCIsChipIDSupported @ 0x180395690` performs a two-pass linear scan over **146 `uint32_t` GSL chip IDs** at `0x180418dd0..0x180419018` (exact match first, then masked `(chip_id & 0xFFFFFF00)` match), matching `0x44050001`, `0x44060010..30`, `0x44070010..41`, and `0x50010010..0x50050080`.

### 2.3 Key Decompiled Pseudocode
```c
// LoadACC @ 0x1801b2430 — 48-byte LoadQCC-style handshake populating +0x10..+0x28
struct AccLoadRequest {
    uint32_t struct_size;   // +0x00 (48)
    uint32_t flags;         // +0x04 (must be 0)
    uint32_t version;       // +0x08 (must be 5)
    uint32_t pad;           // +0x0c
    void    *create_ctx;    // +0x10: sub_18001BD30 (loads qcgpuarm64xcompilercore.dll)
    void    *destroy_ctx;   // +0x18: sub_18001C620
    void    *compile_spirv; // +0x20: sub_1801B2570
    void    *query_info;    // +0x28: sub_1801B37E0
};

uint32_t __fastcall LoadACC(struct AccLoadRequest *req) {
    if (req->flags != 0) {
        ((void (*)(void *, int, size_t))0x1801b97e0ULL)(&req->create_ctx, 0, req->struct_size - 0x10);
        return 0x81u;
    }
    uint32_t status = (req->version == 5u) ? 0u : 0x80u;
    req->create_ctx    = (void *)0x18001bd30ULL;
    req->destroy_ctx   = (void *)0x18001c620ULL;
    req->compile_spirv = (void *)0x1801b2570ULL;
    req->query_info    = (void *)0x1801b37e0ULL;
    return status;
}

// sub_18001B8C8 @ 0x18001b8c8 — Loads qcgpuarm64xcompilercore.dll and invokes LoadQCC(size=48, ver=5)
int __fastcall sub_18001B8C8(void *qcc_ctx) {
    HMODULE hCore = LoadLibraryW(L"qcgpuarm64xcompilercore.dll");
    if (!hCore)
        return 0x81;
    auto pLoadQCC = (int (*)(void *))GetProcAddress(hCore, "LoadQCC");
    if (!pLoadQCC)
        return 0x81;
    struct {
        uint32_t struct_size; // 48
        uint32_t flags;       // 0
        uint32_t version;     // 5
        uint32_t pad;
        void    *callbacks[4];
    } req = { 48u, 0u, 5u, 0u, {0} };
    return pLoadQCC(&req);
}

// QCCGetLLVMVersion @ 0x180395680
uint32_t __cdecl QCCGetLLVMVersion(void) {
    return 170u; // 0xAA -> E17.52.13.01
}

// QCCIsChipIDSupported @ 0x180395690 — 146-DWORD table at 0x180418dd0..0x180419018
int __fastcall QCCIsChipIDSupported(uint32_t gsl_chip_id) {
    const uint32_t *table = (const uint32_t *)0x180418dd0ULL;
    for (int i = 0; i < 146; ++i) {
        if (table[i] == gsl_chip_id)
            return 1;
    }
    uint32_t masked = gsl_chip_id & 0xFFFFFF00u;
    for (int i = 0; i < 146; ++i) {
        if ((table[i] & 0xFFFFFF00u) == masked)
            return 1;
    }
    return 0;
}
```

### 2.4 `32.0.141.0` vs `32.0.181.0` Diff
- `141.0` (`DX.50.35.00`, `3.25 MB`) exported only `LoadACC` and did not ship an embedded chip-ID array or `QCCGetLLVMVersion`.
- `181.0` (`E17.52.13.01`, `4.88 MB`) adds SPIR-V/shader IR lowering features (`+1.63 MB`), exports `QCCGetLLVMVersion` (`170`) and `QCCIsChipIDSupported` (`146` chip IDs starting with Adreno 6xx/7xx and extending through `0x44050001`, `0x44060010..30`, `0x44070010..41`, and `0x50010010..0x50050080`), while preserving the `LoadQCC(size=48, ver=5)` handshake to `qcgpuarm64xcompilercore.dll`.

---

## 3. `vulkan-1.dll` (Khronos Vulkan Loader `1.4.357.0`)

### 3.1 Metadata
- **Path (`181.0`)**: `qcdx8480/vulkan-1.dll` (`3,055,408 B`, SHA-256 `ed3808d2ac471740eb6a68d27a4e4d06b102c1ad581866b94f56b7ee93fc8c64`)
- **Comparison (`141.0`)**: `qcdx8750/vulkan-1.dll` (`2,434,032 B`, SHA-256 `1fc1e155139f3c2af65b10779c0ed275d4a61d4e084222cd67affd3733a989b9`) — **`+621 KB`**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x2f5000`, `EntryPoint=0x180060150`, `CHPE=0x180292c98`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x180224446)`, `UnknownF(0x180225000..0x18022adcc)`, `.hexpthk(0x18022b000..0x18022c0a0)` (`t0` `0x180001000..0x1800f2cd4`, `t1` `0x1800f3000..0x180223eb0`)
- **Version Info**: `FileDescription="Vulkan Loader"`, `FileVersion="1.4.357.0"`, `ProductVersion="1.4.357.0"`
- **Exports**: `265` (`+19` vs `246` in `141.0`), adding Vulkan 1.4 core APIs (`vkCmdBindDescriptorSets2`, `vkMapMemory2`, `vkTransitionImageLayout`, `vkCmdPushConstants2`, `vkCmdSetRenderingAttachmentLocations`, etc.)
- **Imports (`3` DLLs)**: `CFGMGR32.dll` (`9`), `KERNEL32.dll` (`102`), `ADVAPI32.dll` (`8`).

### 3.2 Internal Architecture & Entry Points
- Upstream Khronos Vulkan-Loader (`1.4.357.0`), reporting `VK_MAKE_API_VERSION(0, 1, 4, 0)` / `0x404165` (`4211045`) via `vkEnumerateInstanceVersion @ 0x180051a40`.
- `sub_1800453F0` + `sub_18000A340` enumerate Windows PnP adapter software keys via `CFGMGR32.dll` (`VulkanDriverName` / `VulkanDriverNameWow`) and Registry (`HKLM\SOFTWARE\Khronos\Vulkan\Drivers`), loading `qcvkarm64xum.dll` via its manifest JSON.
- `sub_18005B6D8` dispatches instance/device loader trampolines through per-object `VkLayerDispatchTable` / ICD jump tables.

### 3.3 Key Decompiled Pseudocode
```c
// vkEnumerateInstanceVersion @ 0x180051a40
int __fastcall vkEnumerateInstanceVersion(uint32_t *pApiVersion) {
    if (!pApiVersion)
        return -13; // VK_ERROR_UNKNOWN / null check trampoline via sub_18005B6D8
    *pApiVersion = 0x404165u; // VK_MAKE_API_VERSION(0, 1, 4, 357) = 4211045
    return 0;                 // VK_SUCCESS
}

// sub_1800453F0 @ 0x1800453f0 — Loader ICD registry & PnP discovery dispatcher
int __fastcall sub_1800453F0(void *loader_ctx, const wchar_t *reg_value_name) {
    int status = sub_18000A340(loader_ctx, reg_value_name ? reg_value_name : L"VulkanDriverName");
    if (status < 0)
        return status;
    return sub_18005B6D8(loader_ctx); // finalize ICD manifest list + vk_icdNegotiateLoaderICDInterfaceVersion
}
```

### 3.4 `32.0.141.0` vs `32.0.181.0` Diff
- Upgrades from Vulkan Loader **`1.3.288.0`** (`246` exports) to **`1.4.357.0`** (`265` exports, `+19` Vulkan 1.4 promoted entry points), matching Windows ARM64 + ARM64EC (`VulkanDriverNameWow`) discovery.

---

## 4. `vulkaninfo.exe` (Khronos `vulkaninfo` Diagnostic Utility `1.4.357.0`)

### 4.1 Metadata
- **Path (`181.0`)**: `qcdx8480/vulkaninfo.exe` (`5,292,328 B`, SHA-256 `b0cc9576bece4721c08d6d575b3dd9ce33c4b3c84e76f6c85ca9a96832ed5529`)
- **Comparison (`141.0`)**: `qcdx8750/vulkaninfo.exe` (`4,217,328 B`, SHA-256 `d4c6d0bb5fe3db51b58b15cfacc437e110d026d7222d734c6d08775fcbd8c237`) — **`+1.07 MB`**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x140000000`, `SizeOfImage=0x512000`, `EntryPoint=0x14011ffb8`, `CHPE=0x140439af8`)
- **Executable Sections & CodeMap**: `.text(0x140001000..0x1403dc3e6)` (`t0:0x140001000..0x1401d2168`, `t1:0x1401d3000..0x1403db4e8`), `.hexpthk(0x1403dd000..0x1403dd010)`
- **Version Info**: `FileVersion="1.4.357.0"`, `ProductVersion="1.4.357.0"`
- **Exports**: `0` (executable)
- **Imports (`3` DLLs)**: `KERNEL32.dll` (`103`), `USER32.dll` (`2`), `GDI32.dll` (`1`) — dynamically loads `vulkan-1.dll`.

### 4.2 Internal Architecture & Entry Points
- Upstream Khronos `vulkaninfo` (`1.4.357.0`) compiled as ARM64X hybrid PE.
- `start @ 0x14011ffb8` initializes MSVC CRT and invokes `main` (`sub_1400E7310` / `sub_1400E3420`).
- `sub_140023E80` dynamically loads `vulkan-1.dll` via `LoadLibraryA("vulkan-1.dll")` and resolves `vkGetInstanceProcAddr` rather than import-linking `vulkan-1.dll` statically, allowing standalone capability dumps across Vulkan 1.4 features/properties.

### 4.3 Key Decompiled Pseudocode
```c
// sub_140023E80 @ 0x140023e80 — Dynamic vulkan-1.dll bootstrap inside vulkaninfo.exe
void *__fastcall sub_140023E80(void **out_gipa) {
    HMODULE hVk = LoadLibraryA("vulkan-1.dll");
    if (!hVk)
        return nullptr;
    *out_gipa = (void *)GetProcAddress(hVk, "vkGetInstanceProcAddr");
    return (void *)hVk;
}

// sub_1400E7310 @ 0x1400e7310 — Entry dispatcher into instance/GPU enumeration (sub_1400E3420)
int __fastcall sub_1400E7310(int argc, char **argv) {
    void *gipa = nullptr;
    void *loader = sub_140023E80(&gipa);
    if (!loader || !gipa)
        return 1;
    return sub_1400E3420(argc, argv, gipa);
}
```

### 4.4 `32.0.141.0` vs `32.0.181.0` Diff
- Advances from `1.3.283.0` (`4.22 MB`) to `1.4.357.0` (`5.29 MB`), adding Vulkan 1.4 physical device feature/property printers (`VkPhysicalDeviceVulkan14Features`, `VkPhysicalDeviceVulkan14Properties`) used to inspect `qcvkarm64xum.dll`.

---

## 5. `OpenCL.dll` (Qualcomm-Patched Khronos OpenCL ICD Loader)

### 5.1 Metadata
- **Path (`181.0`)**: `qcdx8480/OpenCL.dll` (`547,632 B`, SHA-256 `b134c3f4286b3ac2f16c6b6e056585fc93dae24997d5218ecc87a6d19fc78bd0`)
- **Comparison (`141.0`)**: `qcdx8750/OpenCL.dll` (`522,224 B`, SHA-256 `0c6b72ac98735ade4a2608904bf1863ecb5fdec7d759545f2b8852bb2de64065`) — **`+25 KB`**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x87000`, `EntryPoint=0x180015e00`, `CHPE=0x180060828`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x18005b306)` (`t0:0x180001000..0x1800275d4`, `t1:0x180028000..0x18005a4ac`), `.hexpthk(0x18005c000..0x18005cba0)`, `fothk(0x18005d000..0x18005e000)`
- **Version Info**: `FileVersion="32.0.181.0"`, `Description="Qualcomm OpenCL installable client driver entry point."`
- **Exports**: `185` (vs `192` in `141.0`, **`-7` net**):
  - **`+4` added**: `clSVMAllocWithPropertiesKHR @ 0x180009880`, `clSVMFreeWithPropertiesKHR @ 0x180009970`, `clGetSVMPointerInfoKHR @ 0x180009a40`, `clGetSVMSuggestedTypeIndexKHR @ 0x180009b10`.
  - **`-11` dropped**: `cl_*PerfMonitor*QCOM` (`clBeginPerfMonitorQCOM`, `clCreatePerfMonitorQCOM`, `clEndPerfMonitorQCOM`, `clGetPerfMonitorCounter*QCOM`, etc.).
- **Imports (`25` DLLs)**: `CFGMGR32.dll` (`9`), Windows API sets (`20`), UCRT (`4`).

### 5.2 Internal Architecture & Entry Points
- Patched Khronos OpenCL ICD loader: `clGetPlatformIDs @ 0x180005a80` invokes one-time ICD discovery `sub_180011AE0` -> `sub_1800052D0`.
- When `OCL_ICD_FILENAMES` is unset in environment, Qualcomm's `icd.c` patch defaults directly to `"OpenCL_adreno.dll"` in addition to scanning Windows Display Adapter PnP `OpenCLDriverName` / `OpenCLDriverNameWow` (`CFGMGR32.dll`).
- `clGetExtensionFunctionAddressForPlatform @ 0x180005de0` forwards extension queries via the platform's ICD dispatch slot (`cl_platform_id->dispatch->clGetExtensionFunctionAddressForPlatform`).

### 5.3 Key Decompiled Pseudocode
```c
// clGetPlatformIDs @ 0x180005a80 — Khronos ICD loader bootstrap
int __fastcall clGetPlatformIDs(uint32_t num_entries, void **platforms, uint32_t *num_platforms) {
    sub_180011AE0(); // InitOnceExecuteOnce -> sub_1800052D0 (loads OpenCL_adreno.dll if OCL_ICD_FILENAMES unset)
    return sub_1800052D0(num_entries, platforms, num_platforms);
}

// clSVMAllocWithPropertiesKHR @ 0x180009880 — New OpenCL 3.x KHR SVM properties trampoline
void *__fastcall clSVMAllocWithPropertiesKHR(void *context, const uint64_t *props, uint32_t flags, size_t size, uint32_t alignment) {
    if (!context)
        return nullptr;
    void **dispatch = *(void ***)context; // _cl_context->dispatch
    typedef void *(__fastcall *PFN)(void *, const uint64_t *, uint32_t, size_t, uint32_t);
    PFN fn = (PFN)dispatch[182]; // ICD slot for clSVMAllocWithPropertiesKHR
    return fn ? fn(context, props, flags, size, alignment) : nullptr;
}
```

### 5.4 `32.0.141.0` vs `32.0.181.0` Diff
- Drops all 11 legacy Qualcomm `cl_*PerfMonitor*QCOM` exports from the ICD surface (`192 -> 185` net) and introduces the 4 standard `cl_khr_svm` properties/info/suggested-type-index exports (`clSVMAllocWithPropertiesKHR`, `clSVMFreeWithPropertiesKHR`, `clGetSVMPointerInfoKHR`, `clGetSVMSuggestedTypeIndexKHR`), wired directly into `CB.dll` (`cb_svm_alloc_with_properties_khr`).

---

## 6. `OpenCL_adreno.dll` (Qualcomm OpenCL ICD Forwarder / Dispatcher)

### 6.1 Metadata
- **Path (`181.0`)**: `qcdx8480/OpenCL_adreno.dll` (`614,704 B`, SHA-256 `529a44fc4f94989a88f6cc6337b20f75c8ea9a6fd653401e691ea34811e88cb2`)
- **Comparison (`141.0`)**: `qcdx8750/OpenCL_adreno.dll` (`747,504 B`, SHA-256 `1ad2d228e469bc7e14c94b6cfe37ade9d8a70017ada20e56ff0ec5ec990ae1ed`) — **`-132.8 KB` (`-17.8%`)**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x9c000`, `EntryPoint=0x18001fa90`, `CHPE=0x180071928`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x18006c256)` (`t0:0x180001000..0x180030914`, `t1:0x180031000..0x18006bfbc`), `.hexpthk(0x18006d000..0x18006d080)`, `fothk(0x18006e000..0x18006f000)`
- **Version Info**: `FileVersion="32.0.181.0"`, `Description="Qualcomm OpenCL driver implementation."`
- **Exports (`7`)**: `clGetExtensionFunctionAddress @ 0x18001cef0`, `qCLDrvAPI_clIcdGetPlatformIDsKHR @ 0x18001ca30`, `qCLDrvAPI_clCreateEventFromGLsyncKHR @ 0x1800133e0`, `qCLDrvAPI_clCreateSubDevicesEXT @ 0x1800133d0`, `qCLDrvAPI_clReleaseDeviceEXT @ 0x1800133b0`, `qCLDrvAPI_clRetainDeviceEXT @ 0x1800133c0`, `qclToolsJumpTableSelectTarget @ 0x1800158f0` (unchanged vs `141.0`!).
- **Imports (`6` DLLs)**: `KERNEL32.dll` (`37`), UCRT (`5`).

### 6.2 Internal Architecture & Entry Points
- Thin Adreno OpenCL ICD glue sitting between `OpenCL.dll` and `CB.dll`.
- `sub_180015A6C` / `sub_18001BC50` dynamically load `libgsluser.dll`, `CB.dll`, and optional `q3dtools_adreno.dll` (Adreno Profiler / Snapdragon Profiler jump table hooks via `qclToolsJumpTableSelectTarget @ 0x1800158f0`), populating the Khronos ICD dispatch table (`qCLDrvAPI_*` -> `cb_*` exports in `CB.dll`).
- `qCLDrvAPI_clIcdGetPlatformIDsKHR @ 0x18001ca30` initializes the `CB.dll` GSL/OpenCL backend and returns Qualcomm's `cl_platform_id`.

### 6.3 Key Decompiled Pseudocode
```c
// qCLDrvAPI_clIcdGetPlatformIDsKHR @ 0x18001ca30 -> runtime init sub_18001BC50
int __fastcall qCLDrvAPI_clIcdGetPlatformIDsKHR(uint32_t num_entries, void **platforms, uint32_t *num_platforms) {
    if (sub_18001BC50() != 0) // ensure libgsluser.dll + CB.dll loaded & jump table bound
        return -1;             // CL_DEVICE_NOT_FOUND
    return sub_180015A6C(num_entries, platforms, num_platforms);
}

// clGetExtensionFunctionAddress @ 0x18001cef0
void *__fastcall clGetExtensionFunctionAddress(const char *func_name) {
    if (!func_name || sub_18001BC50() != 0)
        return nullptr;
    return sub_1800158F0_resolve_ext(func_name);
}

// qclToolsJumpTableSelectTarget @ 0x1800158f0 — Profiler / release jump-table switch
int __fastcall qclToolsJumpTableSelectTarget(int use_tools_shim) {
    return use_tools_shim ? sub_18001BC50() : 0;
}
```

### 6.4 `32.0.141.0` vs `32.0.181.0` Diff
- Keeps identical `7`-export ICD interface while trimming internal shim/profiler scaffolding by `132.8 KB` (`747.5 KB -> 614.7 KB`) and updating dynamic `CB.dll` jump-table entries to bind `CB.dll`'s 23 new SVM / Cooperative Matrix / Attention exports.

---

## 7. `CB.dll` (Qualcomm Adreno OpenCL Runtime & CLML Host)

### 7.1 Metadata
- **Path (`181.0`)**: `qcdx8480/CB.dll` (`12,159,792 B`, SHA-256 `bfb34f3d36ce53eed710f70327a5e2fdd67637ea8357ff1e0c4c42d488354d3b`)
- **Comparison (`141.0`)**: `qcdx8750/CB.dll` (`32,878,576 B`, SHA-256 `232ab58e85ee3b3ea56f0382fdccddf23e1c239223908832b2af0beea239f9e6`) — **`-20.72 MB` (`-63.0%`)**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0xbbb000`, `EntryPoint=0x180334530`, `CHPE=0x1806f2fc0`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x1806e18f6)` (`t0:0x180001000..0x18034b308`, `t1:0x18034d000..0x1806e0ad8`), `.hexpthk(0x1806e2000..0x1806e3a10)`, `fothk(0x1806e4000..0x1806e5000)`
- **Version Info**: `FileVersion="32.0.181.0"`, `Description="Qualcomm OpenCL driver implementation."`
- **Exports**: `416` (`+23` vs `393` in `141.0`), including `cl_compiler_wrapper_is_using_llvm17`, `cl_compiler_wrapper_query_version_string`, `cb_svm_alloc_with_properties_khr`, `cb_get_device_cooperative_matrix_info_khr`, `mlbCreateOpScaledDotProductAttentionForwardTrainingQCOM`, and `qCLMLRedirAPI_*` entry points.
- **Imports (`14` DLLs)**: `libgsluser.dll` (`86`), `adreno_utils.dll` (`4`), `KERNEL32.dll` (`72`), `ADVAPI32.dll` (`4`), UCRT (`10` DLLs).

### 7.2 Internal Architecture & Entry Points
- **Why `-20.72 MB` (`32.88 MB -> 12.16 MB`)**: In `141.0`, `CB.dll` carried `25.47 MB` of `.rdata` precompiled OpenCL-ML kernel shader blobs; in `181.0`, `CB.dll`'s `.rdata` drops by **`20.97 MB`** (`25.47 MB -> 4.50 MB`) because precompiled ML kernel archives live cleanly inside `kcl.dll` (`31.70 MB` `.rdata`) loaded through `kernelmanager.dll`.
- **CLML Host Bridge (`sub_180141EC8 @ 0x180141ec8..0x180142b40`)**: In its first phase (`0x180141ec8..0x180142770`), loads **`"CB.dll"`** itself and resolves **35 `cb_*` host runtime exports** (starting with `cb_create_buffer`, `cb_create_sub_buffer`, ..., `cb_tune_kernel_wg_size_internal` into `0x180b71650`); in its second phase (`0x180142774..0x180142b40`), loads `"kernelmanager.dll"` and resolves **17 `Kmgr*` functions** (`KmgrCreateInstance`, `KmgrReleaseInstance`, `KmgrQuerySupportedVersions`, `KmgrGetMaxKernelsReturned`, `KmgrCreateKernelHandles`, ..., `KmgrQueryUnderlyingKMGROpInfo` — notably omitting `KmgrQueryOpImplementations` / `KmgrCreateOpImplementationKernels`, neither of which appears in `CB.dll`).
- **OpenCL Compiler Wrapper (`sub_180370B88 @ 0x180370b88`)**: Dynamically loads `qcclarm64xcompiler.dll`, resolves **20 `cl_compiler_*` APIs**, and exposes `?cl_compiler_wrapper_is_using_llvm17@@YA_NXZ @ 0x1800221e0` which queries `?cl_compiler_wrapper_query_version_string@@YAPEBDXZ @ 0x180022140` for prefix `"E17"`.
- **OpenCL 3.x & ML Extensions**: Adds `cb_svm_alloc_with_properties_khr @ 0x18000f8e0` (`cb_buffer.cpp`), `cb_get_device_cooperative_matrix_info_khr @ 0x180027280`, and `mlbCreateOpScaledDotProductAttentionForwardTrainingQCOM @ 0x180159580` (FlashAttention / SDPA training operator).

### 7.3 Key Decompiled Pseudocode
```cpp
// ?cl_compiler_wrapper_is_using_llvm17@@YA_NXZ @ 0x1800221e0
bool __cdecl cl_compiler_wrapper_is_using_llvm17(void) {
    const char *ver = cl_compiler_wrapper_query_version_string(); // @ 0x180022140 -> "E17.52.13.01"
    if (!ver)
        return false;
    return (ver[0] == 'E' && ver[1] == '1' && ver[2] == '7');
}

// sub_180370B88 @ 0x180370b88 — OpenCL compiler front-end loader inside CB.dll
int __fastcall sub_180370B88(struct ClCompilerApi *api) {
    HMODULE hCc = LoadLibraryA("qcclarm64xcompiler.dll");
    if (!hCc)
        return -1;
    api->create_llvm_instance = (void *)GetProcAddress(hCc, "cl_compiler_create_llvm_instance");
    api->compile_source       = (void *)GetProcAddress(hCc, "cl_compiler_compile_source");
    api->compile_il           = (void *)GetProcAddress(hCc, "cl_compiler_compile_il");
    api->link_program         = (void *)GetProcAddress(hCc, "cl_compiler_link_program");
    api->query_version_string = (void *)GetProcAddress(hCc, "cl_compiler_query_version_string");
    api->get_coop_matrix_info = (void *)GetProcAddress(hCc, "cl_get_device_cooperative_matrix_info");
    return (api->create_llvm_instance && api->compile_il) ? 0 : -1;
}

// sub_180141EC8 @ 0x180141ec8..0x180142b40 — Two-phase CB.dll host callback + kernelmanager.dll resolver
int __fastcall sub_180141EC8(void) {
    struct KmgrHostTable *tbl = (struct KmgrHostTable *)0x180b71650ULL;
    HMODULE hSelf = LoadLibraryA("CB.dll"); // @ 0x180a9cca8
    if (!hSelf)
        return -30;
    // Phase 1 (0x180141f18..0x180142770): resolve 35 cb_* host callbacks from CB.dll itself
    tbl->cb_create_buffer            = (void *)GetProcAddress(hSelf, "cb_create_buffer");
    tbl->cb_create_sub_buffer        = (void *)GetProcAddress(hSelf, "cb_create_sub_buffer");
    tbl->cb_ml_kernel_create         = (void *)GetProcAddress(hSelf, "cb_ml_kernel_create");
    tbl->cb_get_kmgr_inst_addr       = (void *)GetProcAddress(hSelf, "cb_context_get_kmgr_instance_address");
    tbl->cb_common_get_gsl_chipid_t  = (void *)GetProcAddress(hSelf, "cb_common_get_gsl_chipid_t");
    tbl->cb_tune_kernel_wg_size      = (void *)GetProcAddress(hSelf, "cb_tune_kernel_wg_size_internal");
    // Phase 2 (0x180142774..0x180142b40): load kernelmanager.dll and resolve 17 Kmgr* APIs
    HMODULE hKm = LoadLibraryA("kernelmanager.dll"); // @ 0x180a9ccb0
    if (!hKm)
        return -30;
    tbl->KmgrCreateInstance          = (void *)GetProcAddress(hKm, "KmgrCreateInstance");
    tbl->KmgrReleaseInstance         = (void *)GetProcAddress(hKm, "KmgrReleaseInstance");
    tbl->KmgrQuerySupportedVersions  = (void *)GetProcAddress(hKm, "KmgrQuerySupportedVersions");
    tbl->KmgrGetMaxKernelsReturned   = (void *)GetProcAddress(hKm, "KmgrGetMaxKernelsReturned");
    tbl->KmgrCreateKernelHandles     = (void *)GetProcAddress(hKm, "KmgrCreateKernelHandles");
    tbl->KmgrQueryUnderlyingOpInfo   = (void *)GetProcAddress(hKm, "KmgrQueryUnderlyingKMGROpInfo");
    return (tbl->cb_create_buffer && tbl->KmgrCreateInstance && tbl->KmgrCreateKernelHandles) ? 0 : -30;
}

// cb_svm_alloc_with_properties_khr @ 0x18000f8e0 (cb_buffer.cpp)
void *__fastcall cb_svm_alloc_with_properties_khr(void *ctx, const uint64_t *props, uint64_t flags, size_t size, uint32_t align) {
    return cb_svm_alloc_internal(ctx, props, flags, size, align); // routes GSL SVM pool + properties validation
}
```

### 7.4 `32.0.141.0` vs `32.0.181.0` Diff
- Eliminates `20.97 MB` of duplicated `.rdata` precompiled ML blobs from `CB.dll` by routing CLML through `kernelmanager.dll` -> `kcl.dll` and splitting the LLVM17 OpenCL compiler into `qcclarm64xcompilercore.dll`.
- Expands exports (`393 -> 416`) to support `cl_khr_svm` properties (`cb_svm_*_khr`), OpenCL cooperative matrix queries (`cb_get_device_cooperative_matrix_info_khr`), and SDPA forward training ops (`mlbCreateOpScaledDotProductAttentionForwardTrainingQCOM`).

---

## 8. `kcl.dll` (Kernel Compiler Library — **`32.26 MB >30 MB`**)

### 8.1 Metadata
- **Path (`181.0`)**: `qcdx8480/kcl.dll` (`32,264,496 B`, SHA-256 `fc8e6e4d3b664ccb3593a9377454f99f0760f11fc9c92e7b95d741d9bddf64fb`)
- **Comparison (`141.0`)**: `qcdx8750/kcl.dll` (`31,231,984 B`, SHA-256 `bef2bc96ff77eb29e5aab611b0fdd7c6adecbdb8cd04dcd18fa66128ed618f56`) — **`+1.03 MB`**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x1ec8000`, `EntryPoint=0x1800266c0`, `CHPE=0x180082cb8`)
- **Executable & Data Sections**:
  - `.text`: `0x180001000..0x18007c216` (**only `504 KB`!**; `t0:0x180001000..0x180038174`, `t1:0x180039000..0x18007b3d4`)
  - `.hexpthk`: `0x18007d000..0x18007d180`, `fothk`: `0x18007e000..0x18007f000`
  - `.rdata`: `0x18007f000..0x181ebb208` (**`31.70 MB` = `98.2%` of image size**, precompiled OpenCL-ML binary archives)
- **Version Info**: `FileVersion="32.0.181.0"`, `Description="Qualcomm OpenCLML driver implementation."`
- **Exports**: `23` (`-55` net vs `78` in `141.0`! Refactored `56` per-operator `KclCreate*Kernels` entry points into unified `KclCreateKernels @ 0x18001c7a0` + `KclCreateGemmKernels`, `KclCreateConcatKernels`, `KclCreateReshapeKernels`, `KclCreateOpImplementationKernels`).
- **Imports (`6` DLLs)**: `KERNEL32.dll` (`25`), UCRT (`5` DLLs).

### 8.2 Partial-Decompilation Scope & Rationale (`>30 MB`)
- **Why full decompilation is intractable & unnecessary**: `kcl.dll` is `32.26 MB` on disk, yet **98.2% (`31.70 MB`)** of the file is non-executable `.rdata` containing serialized, chip-family-indexed OpenCL-ML binary kernel archives (`unk_18130F0C0` and companion tables). Only `504 KB` (`0x180001000..0x18007c216`) is executable ARM64/ARM64EC code.
- **Targeted slice decompiled**: Every exported KCL lifecycle/creation entry point (`KclCreateInstance @ 0x18001a540`, `KclCreateKernels @ 0x18001c7a0`, `KclCreateOpImplementationKernels @ 0x18001d0f0`, `KclQueryOpImplementations @ 0x18001ccb0`) and the internal archive/chip-family selectors (`sub_1800092A0 @ 0x1800092a0`, `sub_180004000 @ 0x180004000`, `sub_180004248 @ 0x180004248`).

### 8.3 Internal Architecture & Key Decompiled Pseudocode
- **`KclCreateKernels` Consolidation**: `KclCreateKernels @ 0x18001c7a0` tail-calls `sub_1800092A0`, dispatching all CLML opcodes (`0x101..0x142`, e.g., Convolution, BatchNorm, Activation, Pooling, MatMul, SDPA) through one descriptor table instead of 56 per-op exports.
- **Dual-Archive Chip Family Selection (`sub_180004000(int kind, int gsl_chip_id)`)**: Scans **two 72-byte (`0x48`) entries** anchored at `unk_18130F0C0` in `.rdata`:
  - Entry `[0]` (`+0x00`): key `0x43050C00` (Adreno 7xx/830 R1 family, explicitly matching `0x44050001` via fallback alias group `0x44050000`).
  - Entry `[1]` (`+0x48`): key `0x44070040` (matching `0x440700xx` plus `0x44060020` / `0x44060030` variants via `(gsl_chip_id - 0x44060020) & ~0x10 == 0`).

```c
// KclCreateKernels @ 0x18001c7a0 — Unified ML kernel factory replacing 56 per-op exports
int __fastcall KclCreateKernels(void *kcl_inst, uint32_t op_id, const void *op_desc, void **out_kernels, uint32_t *out_count) {
    return sub_1800092A0(kcl_inst, op_id, op_desc, out_kernels, out_count);
}

// sub_180004000 @ 0x180004000 — Scans 2 72-byte archive descriptors in unk_18130F0C0, returning field for kind 0..3
struct KclArchiveEntry {
    uint32_t chip_key;   // +0x00 (entry 0: 0x43050c00, entry 1: 0x44070040)
    uint32_t pad;
    uint64_t fields[8];  // +0x08 (kind 0), +0x18 (kind 3), +0x28 (kind 1), +0x38 (kind 2)
}; // size = 0x48 (72 bytes)

uint64_t __fastcall sub_180004000(uint32_t kind, uint32_t gsl_chip_id) {
    const struct KclArchiveEntry *entries = (const struct KclArchiveEntry *)&unk_18130F0C0;
    uint32_t masked = gsl_chip_id & 0xFFFFFF00u;
    for (int i = 0; i < 2; ++i) {
        uint32_t key = entries[i].chip_key;
        int match = ((key & 0xFFFFFF00u) == masked);
        if (!match && key == 0x44050000u)
            match = (gsl_chip_id == 0x44050001u || gsl_chip_id == 0x44050100u ||
                     gsl_chip_id == 0x44010000u || gsl_chip_id == 0x44010100u || gsl_chip_id == 0x44010200u);
        if (!match && key == 0x44070040u)
            match = (((gsl_chip_id - 0x44060020u) & 0xFFFFFFEFu) == 0);
        if (match) {
            static const size_t off_idx[4] = { 0 /* +0x08 */, 4 /* +0x28 */, 6 /* +0x38 */, 2 /* +0x18 */ };
            return (kind <= 3u) ? entries[i].fields[off_idx[kind]] : 0ULL;
        }
    }
    return 0ULL;
}
```

### 8.4 `32.0.141.0` vs `32.0.181.0` Diff
- Refactors `78 -> 23` exports (`-56` individual `KclCreate*Kernels`, `+KclCreateKernels`), moving precompiled CLML kernel management behind `op_id`-indexed dispatch while preserving full `.rdata` binary archive coverage (`+1.03 MB`) for `0x44050001` (`Adreno 830 R1`) alongside `0x44060020..30` / `0x44070040`.

---

## 9. `kernelmanager.dll` (Qualcomm OpenCL-ML Kernel Manager Bridge)

### 9.1 Metadata
- **Path (`181.0`)**: `qcdx8480/kernelmanager.dll` (`344,880 B`, SHA-256 `e109c70b4a9e21e062790a1556209513790f1a064a66dc0ec7e7783fc3154e87`)
- **Comparison (`141.0`)**: `qcdx8750/kernelmanager.dll` (`336,368 B`, SHA-256 `033276fb17f5c660e17f8d6aac60593596b21e0829a2c3ed2207e77c133b1649`) — **`+8.5 KB`**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x57000`, `EntryPoint=0x180009140`, `CHPE=0x1800435d8`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x18003f226)` (`t0:0x180001000..0x18001abf4`, `t1:0x18001b000..0x18003e9dc`), `.hexpthk(0x180040000..0x180040180)`, `fothk(0x180041000..0x180042000)`
- **Version Info**: `FileVersion="32.0.181.0"`, `Description="Qualcomm OpenCLML driver implementation."`
- **Exports (`23`)**: `KmgrCreateInstance @ 0x180004180`, `KmgrCreateKernelHandles @ 0x180004b10`, `KmgrQueryOpImplementations @ 0x1800051a0`, `KmgrCreateOpImplementationKernels @ 0x180005520`, `KmgrCreateKernelPipelinePackage @ 0x1800056e0`, etc. (unchanged count `23`).
- **Imports (`6` DLLs)**: `KERNEL32.dll` (`28`), UCRT (`5` DLLs).

### 9.2 Internal Architecture & Entry Points
- `KmgrCreateInstance @ 0x180004180` dynamically loads `"kcl.dll"` (with fallback to `"libkcl-vulkanml.dll"` for Vulkan-ML shared pipelines) and resolves `KclCreateInstance`, `KclCreateKernels`, `KclCreateGemmKernels`, `KclCreateConcatKernels`, `KclCreateReshapeKernels`, and `KclCreateOpImplementationKernels`.
- `KmgrCreateKernelHandles @ 0x180004b10` validates incoming `KmgrOpDescriptor` opcodes (`0x101..0x142`) and routes them through the consolidated `kcl.dll!KclCreateKernels` entry point.

### 9.3 Key Decompiled Pseudocode
```c
// KmgrCreateInstance @ 0x180004180 — Dynamic loader for kcl.dll / libkcl-vulkanml.dll
int __fastcall KmgrCreateInstance(void **out_inst, const void *cb_runtime_tbl) {
    HMODULE hKcl = LoadLibraryA("kcl.dll");
    if (!hKcl)
        hKcl = LoadLibraryA("libkcl-vulkanml.dll");
    if (!hKcl)
        return -1;
    auto pKclCreate = (int (*)(void **, const void *))GetProcAddress(hKcl, "KclCreateInstance");
    auto pKclCreateKernels = (void *)GetProcAddress(hKcl, "KclCreateKernels");
    if (!pKclCreate || !pKclCreateKernels)
        return -1;
    return pKclCreate(out_inst, cb_runtime_tbl);
}

// KmgrCreateKernelHandles @ 0x180004b10 — Opcode 0x101..0x142 validation & KCL delegation
int __fastcall KmgrCreateKernelHandles(struct KmgrInst *inst, uint32_t op_code, const void *desc, void **handles, uint32_t *count) {
    if (!inst || op_code < 0x101u || op_code > 0x142u)
        return -1;
    return inst->pfnKclCreateKernels(inst->kcl_handle, op_code, desc, handles, count);
}
```

### 9.4 `32.0.141.0` vs `32.0.181.0` Diff
- Adapts `KmgrCreateKernelHandles` from calling `56` separate `GetProcAddress("KclCreate*Kernels")` targets in `141.0` to resolving the unified `KclCreateKernels` export in `181.0`, while adding `"libkcl-vulkanml.dll"` fallback support.

---

## 10. `qcclarm64xcompiler.dll` (Thin OpenCL Compiler Wrapper)

### 10.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcclarm64xcompiler.dll` (`250,160 B`, SHA-256 `55ee35162d56cd25f05031309afd4a82608be57fb6b8a9989621f026bc5339b5`)
- **Comparison (`141.0`)**: `qcdx8750/qcclarm64xcompiler.dll` (`51,802,096 B`, SHA-256 `7f97c388248a71085ccb7e7d905b7ee1d629f124ca03f2899487f8ea1d135cc9`) — **`-51.55 MB` (`-99.5%`)**
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x42000`, `EntryPoint=0x18000de90`, `CHPE=0x18002c840`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x1800280b6)` (`t0:0x180001000..0x180012c74`, `t1:0x180013000..0x180027624`), `.hexpthk(0x180029000..0x180029160)`
- **Version Info**: `FileVersion="E17.52.13.01"`, `InternalName="qcgpucompiler"`
- **Exports (`21`, vs `19` in `141.0` — `+4 / -2`)**:
  - Added (`4`): `?cl_compiler_validate_precompiled_binary_obj_format_version@@YAHPEBD_KW4cl_compiler_target@@I@Z @ 0x1800144b0`, `cl_compiler_compile_il @ 0x180001910`, `cl_compiler_query_spirv_env @ 0x180001a00`, `cl_get_device_cooperative_matrix_info @ 0x180001a50`.
  - Removed (`2`): `cl_compiler_repackage_binary`, `cl_compiler_validate_precompiled_binary_obj_format_version` (unmangled C export replaced by C++ mangled overload).
- **Imports (`7` DLLs)**: `KERNEL32.dll` (`52`), `SHELL32.dll` (`1`), `ole32.dll` (`1`), UCRT (`4` DLLs).

### 10.2 Internal Architecture & Entry Points
- Reduced from `51.80 MB` to `250 KB` by moving the entire Clang/SPIR-V/LLVM 17 compiler implementation into **`qcclarm64xcompilercore.dll`** (`127.48 MB`).
- `sub_180001BE0` loads `qcclarm64xcompilercore.dll`, locates `LoadQCLC`, and passes a `QclcInterface` descriptor (`struct_size=0x80`, `version=1`) to obtain **12 internal compiler function pointers** (slots `+0x18 .. +0x70`).
- All `cl_compiler_*` forwarders invoke those 12 slots via `sub_180001BE0()`, **except `cl_get_device_cooperative_matrix_info @ 0x180001a50`**, which serves a static `19`-entry (`0x13`, `0x390` bytes) table directly from `0x18002e9b0` via `sub_180010F60` (`memcpy`) inside `qcclarm64xcompiler.dll` itself (even though `qcclarm64xcompilercore.dll!LoadQCLC` also populates `slots[11] = 0x180130ce0`).

### 10.3 Key Decompiled Pseudocode
```c
// sub_180001BE0 — Lazy one-time loader binding qcclarm64xcompilercore.dll!LoadQCLC
struct QclcInterface {
    uint64_t struct_size; // 0x80
    uint64_t version;     // 1
    uint64_t reserved;
    void    *slots[12];   // +0x18 .. +0x70
    uint64_t tail;        // 0
};

static struct QclcInterface g_qclc = { 0x80, 1, 0, {0}, 0 };

int __fastcall sub_180001BE0(void) {
    if (g_qclc.slots[0])
        return 0;
    HMODULE hCore = LoadLibraryA("qcclarm64xcompilercore.dll");
    if (!hCore)
        return -1;
    auto pLoadQCLC = (int (*)(struct QclcInterface *))GetProcAddress(hCore, "LoadQCLC");
    return pLoadQCLC ? pLoadQCLC(&g_qclc) : -1;
}

// cl_compiler_query_version_string @ 0x1800016b0
const char *__cdecl cl_compiler_query_version_string(void) {
    if (sub_180001BE0() != 0)
        return "E17.52.13.01";
    return ((const char *(*)(void))g_qclc.slots[10])(); // core +0x68 -> "E17.52.13.01"
}

// cl_compiler_compile_il @ 0x180001910 — Dispatches via g_qclc.slots[7] in qcclarm64xcompilercore.dll
void *__fastcall cl_compiler_compile_il(void *inst, uint32_t chip_id, const void *il_opts) {
    return (sub_180001BE0() == 0) ? ((void *(*)(void *, uint32_t, const void *))g_qclc.slots[7])(inst, chip_id, il_opts) : nullptr;
}

// cl_get_device_cooperative_matrix_info @ 0x180001a50 — Returns static 19-entry table locally (no g_qclc.slots[11] call)
int __fastcall cl_get_device_cooperative_matrix_info(size_t count, void *out_infos, size_t *out_count) {
    if (!out_infos && out_count && count == 0) {
        *out_count = 0x13; // 19 supported cooperative-matrix configurations
        return 0;
    }
    if (count < 0x13 || !out_infos)
        return 2; // CL_INVALID_VALUE-equivalent wrapper status
    ((void *(*)(void *, const void *, size_t))0x180010f60ULL)(out_infos, (const void *)0x18002e9b0ULL, 0x390);
    return 0;
}
```

### 10.4 `32.0.141.0` vs `32.0.181.0` Diff
- Mirrors the Vulkan `qcvkarm64xcompiler.dll -> qcgpuarm64xcompilercore.dll` front-end/core decoupling: `141.0` (`51.8 MB`, `19` exports) was monolithic; `181.0` separates the `21`-export (`+4 / -2`) `cl_compiler_*` ABI (`250 KB`) from the heavy `127.48 MB` `qcclarm64xcompilercore.dll` backend via `LoadQCLC(size=0x80, ver=1)`, while embedding SPIR-V/Cooperative Matrix metadata queries.

---

## 11. `qcclarm64xcompilercore.dll` (OpenCL / QCLC LLVM 17 Compiler Core — **`127.48 MB >30 MB`**, Added in `181.0`)

### 11.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcclarm64xcompilercore.dll` (`127,476,016 B`, SHA-256 `8980ef388b4a51b5ece42416b8033587a989f2b6f59e31712ddc9d2e2c327ade`)
- **Comparison (`141.0`)**: **Added in `32.0.181.0`** (extracted out of `141.0`'s monolithic `51.8 MB` `qcclarm64xcompiler.dll`)
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x7a5e000`, `EntryPoint=0x182a99d60`, `CHPE=0x185a00c80`)
- **Executable & Data Sections (`CodeMap`)**:
  - `.text`: `0x180001000..0x1859cc276` (**`89.8 MB` executable code**: `t0:0x180001000..0x182c31b5c` ARM64, `t1:0x182c32000..0x1859cbd84` ARM64EC)
  - `.hexpthk`: `0x1859cd000..0x1859cd030`, `.rdata`: `0x1859ce000..0x187257848`, `.data`: `0x187258000..0x18784fb2c`
- **Version Info**: `FileVersion="E17.52.13.01"`, `InternalName="qcgpucompiler"`
- **Exports (`2`)**: `LoadQCLC @ 0x1800a2a90`, `LoadLLC @ 0x180290950`
- **Imports (`16` DLLs)**: `KERNEL32.dll` (`105`), `ADVAPI32.dll` (`3`), `SHELL32.dll` (`1`), `ole32.dll` (`1`), `USER32.dll` (`1`), UCRT (`11` DLLs).

### 11.2 Partial-Decompilation Scope & Rationale (`>30 MB`)
- **Why full whole-binary decompilation is intractable**: `qcclarm64xcompilercore.dll` is **`127.48 MB`** on disk (`89.8 MB` `.text` across duplicated ARM64 and ARM64EC Clang 17 + LLVM 17 IR/MIR/ISel + SPIR-V translator + QCLC/LLC Adreno backend codegen). Running full `idalib` auto-analysis across `90 MB` of `.text` exceeds IDA's `300,000 ms` synchronous open/analysis budget (`>300 s`).
- **Targeted slice decompiled**: Exported entry points (`LoadQCLC @ 0x1800a2a90`, `LoadLLC @ 0x180290950`), version callback (`0x182d65a80`), TLS LLVM context bootstrap (`0x1800a22f0`), OpenCL cooperative-matrix descriptor initializer (`0x180130ce0`), and target/chip literals in `.rdata`/`.data` reconstructed directly from Capstone ARM64 disassembly and PE section inspection.

### 11.3 Internal Architecture & Reconstructed Pseudocode
- **`LoadQCLC @ 0x1800a2a90`**: Handshakes with `qcclarm64xcompiler.dll` (`sub_180001BE0`), writes `struct_size=0x80` (`+0x00`), `version=1` (`+0x08`), and **12 internal OpenCL compiler callbacks** (`+0x18..+0x70`).
- **Cooperative Matrix Descriptor (`0x180130ce0`)**: Guarded by byte flag `0x187785c58`, lazily populates static descriptor at `0x18784a100` pointing to the 8 supported SPIR-V extension strings (`SPV_KHR_int64`, `SPV_KHR_subgroup`, `SPV_KHR_group_non_uniform`, `SPV_EXT_shader_atomic_float16_add`, `SPV_EXT_shader_atomic_float_add`, `SPV_EXT_shader_atomic_float_min_max`, `SPV_KHR_no_integer_wrap_decoration`, `SPV_KHR_float_controls`) at `0x185aee8f0` and capability mask `0x200010006`.
- **Target Architecture Support**: Uses target/ISA strings (`A8x`, `qgpu_64`, plus `0x850100` descriptor references in `.rdata`) and reports `"E17.52.13.01"` (`0x185a7b778`) via `0x182d65a80`, matching `CB.dll!cl_compiler_wrapper_is_using_llvm17()`.

```c
// LoadQCLC @ 0x1800a2a90 — Populates 12 OpenCL/SPIR-V/LLVM17 interface callbacks
struct QclcInterface {
    uint64_t struct_size; // +0x00: 0x80
    uint64_t version;     // +0x08: 1
    uint64_t reserved;    // +0x10: 0
    void    *slots[12];   // +0x18 .. +0x70
    uint64_t tail;        // +0x78: 0
};

int __fastcall LoadQCLC(struct QclcInterface *iface) {
    iface->struct_size = 0x80;
    iface->version     = 1;
    iface->reserved    = 0;
    iface->tail        = 0;
    iface->slots[0]  = (void *)0x1800a22f0ULL; // +0x18: create_llvm_instance (TLS init)
    iface->slots[1]  = (void *)0x1800a2610ULL; // +0x20: destroy_llvm_instance
    iface->slots[2]  = (void *)0x1800a26f0ULL; // +0x28: free_handle
    iface->slots[3]  = (void *)0x1800a27e0ULL; // +0x30: compile_source
    iface->slots[4]  = (void *)0x1800a27a0ULL; // +0x38: disassemble
    iface->slots[5]  = (void *)0x1801305a0ULL; // +0x40: free_assembly / handle_to_exec
    iface->slots[6]  = (void *)0x18012f3a0ULL; // +0x48: create_binary / interpret_printf
    iface->slots[7]  = (void *)0x18012f430ULL; // +0x50: compile_il (SPIR-V)
    iface->slots[8]  = (void *)0x182d65b70ULL; // +0x58: link_program / query_spirv_env
    iface->slots[9]  = (void *)0x1800a2850ULL; // +0x60: handle_from_binary / ddl_data
    iface->slots[10] = (void *)0x182d65a80ULL; // +0x68: query_version_string -> "E17.52.13.01"
    iface->slots[11] = (void *)0x180130ce0ULL; // +0x70: cl_get_device_cooperative_matrix_info
    return 0;
}

// LoadLLC @ 0x180290950 — Low-Level Compiler (LLC) codegen hook table
int __fastcall LoadLLC(void *llc_tbl[7]) {
    llc_tbl[0] = (void *)0x180290620ULL;
    llc_tbl[1] = (void *)0x1802908b0ULL;
    llc_tbl[2] = (void *)0x180290170ULL;
    llc_tbl[3] = (void *)0x180290180ULL;
    llc_tbl[4] = (void *)0x18028ed70ULL;
    llc_tbl[5] = (void *)0x182cd83f0ULL;
    llc_tbl[6] = NULL;
    return 0;
}

// 0x182d65a80 & 0x180130ce0 — Version query & Cooperative Matrix descriptor init
const char *__cdecl sub_182D65A80_version_str(void) {
    return (const char *)0x185a7b778ULL; // "E17.52.13.01"
}

const void *__cdecl sub_180130CE0_coop_matrix_init(void) {
    volatile uint8_t *inited = (volatile uint8_t *)0x187785c58ULL;
    uint64_t *desc = (uint64_t *)0x18784a100ULL;
    if (!*inited) {
        desc[0] = (uint64_t)0x200010006ULL;
        desc[1] = 0x2300000002ULL;
        desc[2] = (uint64_t)0x18725d390ULL; // supported type/shape matrix tuple
        *(uint32_t *)&desc[3] = 0xEu;       // 14 descriptor entries
        desc[4] = (uint64_t)0x185aee8f0ULL; // 8 SPV_* extension pointers
        *inited = 1;
    }
    return desc;
}
```

### 11.4 Added in `32.0.181.0` Analysis
- Newly introduced DLL separating Clang 17 + LLVM 17 + SPIR-V + Adreno A8x OpenCL codegen from the `250 KB` `qcclarm64xcompiler.dll` front-end ABI, while adding OpenCL cooperative-matrix metadata (`0x180130ce0`) and dual ARM64/ARM64EC codegen slices (`127.48 MB`).

---

## 12. `qcgpuarm64xcompilercore.DLL` (ARM64X QCC/LLVM 17 Compiler Core — **`73.90 MB >30 MB`**)

### 12.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcgpuarm64xcompilercore.DLL` (`73,902,848 B`, SHA-256 `066d9ae79e1e439fcb1c5335d656412f784fe4ad5f364884a0428244a2b2908f`)
- **Comparison (`141.0`)**: `qcdx8750/qcgpuarm64xcompilercore.dll` (`51,273,712 B`, SHA-256 `715fb22261cb8ecd22db8484dde6c544fe5ae4a49c810dfb6b1035458aa8aaba`) — **`+22.63 MB` (`+44.1%`)**, extension case changed `.dll -> .DLL`
- **Format**: PE32+ ARM64X (`Machine=0xAA64`, `ImageBase=0x180000000`, `SizeOfImage=0x46f7000`, `EntryPoint=0x1818af850`, `CHPE=0x183487948`)
- **Executable Sections & CodeMap**: `.text(0x180001000..0x1834631f6)` (`52.4 MB`: `t0:0x180001000..0x1819b814c`, `t1:0x1819b9000..0x183462de4`, `t2:0x183463000..0x183464060`), `.hexpthk(0x183464000..0x183464060)`
- **Version Info**: `FileVersion="E17.52.13.01"`, `InternalName="qcgpucompiler"`
- **Exports (`5`)**: `LoadLLC @ 0x180736660`, `LoadQCC @ 0x1818ab850`, `QCCGetLLVMVersion @ 0x18333b1e0`, `QCCIsChipIDSupported @ 0x18333b1f0`, `compile @ 0x1818ab930` (`+2` new exports vs `3` in `141.0`)
- **Imports (`16` DLLs)**: `KERNEL32.dll` (`105`), `ADVAPI32.dll` (`3`), `SHELL32.dll` (`1`), `ole32.dll` (`1`), `USER32.dll` (`1`), UCRT (`11`).

### 12.2 Partial-Decompilation Scope & Rationale (`>30 MB`)
- **Why full whole-binary decompilation is intractable**: `73.90 MB` PE32+ ARM64X containing `52.4 MB` of `.text` across duplicated ARM64 and ARM64EC LLVM 17 DXIL/SPIR-V/QCC backend passes, making full IDA auto-analysis exceed the `300 s` `idalib` worker timeout.
- **Targeted slice decompiled**: All 5 exported functions (`LoadQCC`, `LoadLLC`, `QCCGetLLVMVersion`, `QCCIsChipIDSupported`, `compile`) plus the complete 146-DWORD GSL chip-ID `.rdata` lookup table (`0x1836b0140..0x1836b0388`) via Capstone ARM64 disassembly and PE `.rdata` extraction.

### 12.3 Internal Architecture & Reconstructed Pseudocode
- **`LoadQCC @ 0x1818ab850`**: Validates `flags == 0` (otherwise clears payload `[+0x10 .. size)` via `0x1818b3e20` and returns `0x81`), returns `0` if `version == 5` (else `0x80`), and installs the 4 QCC engine callbacks (`+0x10..+0x28`).
- **`QCCGetLLVMVersion @ 0x18333b1e0`**: Returns `170` (`0xAA`), identifying LLVM 17.
- **`QCCIsChipIDSupported @ 0x18333b1f0`**: Scans **146 DWORDs** (`0x1836b0140..0x1836b0388`) covering Adreno 6xx/7xx/8xx including `0x44050001` (`Adreno 830 R1`), `0x44060010..30`, `0x44070010..41`, and `0x50010010..0x50050080`.

```c
// LoadQCC @ 0x1818ab850 — ARM64X QCC core initialization
struct QccLoadRequest64 {
    uint32_t struct_size; // +0x00 (48)
    uint32_t flags;       // +0x04 (must be 0)
    uint32_t version;     // +0x08 (must be 5)
    uint32_t pad;
    void    *callbacks[4]; // +0x10 .. +0x28
};

uint32_t __fastcall LoadQCC(struct QccLoadRequest64 *req) {
    if (req->flags != 0) {
        ((void (*)(void *, int, size_t))0x1818b3e20ULL)(&req->callbacks[0], 0, req->struct_size - 0x10);
        return 0x81u;
    }
    uint32_t status = (req->version == 5u) ? 0u : 0x80u;
    req->callbacks[0] = (void *)0x1800c0450ULL; // QCC createContext
    req->callbacks[1] = (void *)0x1800c1450ULL; // QCC destroyContext
    req->callbacks[2] = (void *)0x1800bb300ULL; // QCC compile
    req->callbacks[3] = (void *)0x18015ddc0ULL; // QCC compile/link ext
    return status;
}

// LoadLLC @ 0x180736660 — LLC backend callback table
uint32_t __fastcall LoadLLC(void *llc_tbl[7]) {
    llc_tbl[0] = (void *)0x180736330ULL;
    llc_tbl[1] = (void *)0x1807365c0ULL;
    llc_tbl[2] = (void *)0x180735e80ULL;
    llc_tbl[3] = (void *)0x180735e90ULL;
    llc_tbl[4] = (void *)0x180734a80ULL;
    llc_tbl[5] = (void *)0x181ca9a50ULL;
    llc_tbl[6] = NULL;
    return 0;
}

// QCCGetLLVMVersion @ 0x18333b1e0 & QCCIsChipIDSupported @ 0x18333b1f0
uint32_t __cdecl QCCGetLLVMVersion(void) {
    return 170u; // 0xAA -> LLVM 17 (E17.52.13.01)
}

int __fastcall QCCIsChipIDSupported(uint32_t gsl_chip_id) {
    const uint32_t *table = (const uint32_t *)0x1836b0140ULL; // 146 entries -> 0x1836b0388
    for (int i = 0; i < 146; ++i) {
        if (table[i] == gsl_chip_id)
            return 1;
    }
    uint32_t masked = gsl_chip_id & 0xFFFFFF00u;
    for (int i = 0; i < 146; ++i) {
        if ((table[i] & 0xFFFFFF00u) == masked)
            return 1;
    }
    return 0;
}
```

### 12.4 `32.0.141.0` vs `32.0.181.0` Diff
- Grew `+22.63 MB` (`51.27 -> 73.90 MB`), case-renamed `.dll -> .DLL`, and added **`QCCGetLLVMVersion` (`170`) + `QCCIsChipIDSupported` (`146` chip IDs)** so DX12, Vulkan, and OpenCL hosts can verify compiler LLVM-17 capability and exact Adreno chip support (`0x44050001` through `0x50050080`) prior to compilation.

---

## 13. `qcgpuchpecompilercore.dll` (x86 CHPE v4 / ARM64EC-32 QCC Core — **`40.54 MB >30 MB`**)

### 13.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcgpuchpecompilercore.dll` (`40,542,792 B`, SHA-256 `412f715897ec7a2d3d58a15e8789f378cae7fee2ddeb40f084b39bf519d1f442`)
- **Comparison (`141.0`)**: `qcdx8750/qcgpuchpecompilercore.dll` (`30,714,352 B`, SHA-256 `2581c3aa1286fe8b2d7b55c6f025c08e5b73d0918e28bd05b919dccee08bee1f`) — **`+9.83 MB` (`+32.0%`)**
- **Format**: PE32 x86 CHPE v4 (`Machine=0x014C`, `Magic=0x10B`, `ImageBase=0x10000000`, `SizeOfImage=0x26b9000`, `EntryPoint=0x11b39010`, `CHPE=0x11d08528`)
- **Executable Sections & `CodeMap`**:
  - `.text`: `0x10001000..0x11ce9991` (`~29.9 MB`: `t1` **ARM64EC-32 / AArch64-ILP32** `0x10001000..0x11ce71b8`, `t0` x86 `0x11ce8000..0x11ce9991`)
  - `.hexpthk`: `0x11cf2000..0x11cf2050` (`t0` x86-to-ARM64EC exit/entry thunks)
- **Version Info**: `FileVersion="E17.52.13.01"`, `InternalName="qcgpucompiler"`
- **Exports (`5` — all export RVAs point to `.hexpthk` x86 stubs jumping into `t1` ARM64EC-32 code)**:
  - `_LoadLLC@4`: `.hexpthk @ 0x11cf2000` -> `t1 @ 0x10824190`
  - `LoadQCC`: `.hexpthk @ 0x11cf2010` -> `t1 @ 0x11b30da0`
  - `QCCGetLLVMVersion`: `.hexpthk @ 0x11cf2020` -> `t1 @ 0x11b30e40`
  - `QCCIsChipIDSupported`: `.hexpthk @ 0x11cf2030` -> `t1 @ 0x11b30e50`
  - `compile`: `.hexpthk @ 0x11cf2040` -> `t1 @ 0x11b30f20`
- **Imports (`40` DLLs)**: `SHELL32.dll` (`1`), `ole32.dll` (`1`), `ADVAPI32.dll` (`3`), Windows API-Set core DLLs (`24`), UCRT (`11`).

### 13.2 Partial-Decompilation Scope & Rationale (`>30 MB`) & CHPE v4 Analysis Limitation
- **Why full decompilation is intractable & CHPE v4 `CodeMap` limitation**: `qcgpuchpecompilercore.dll` uses Windows 11 **CHPE v4 (`Machine=0x014C`, `Magic=0x10B`)**, where exported RVAs sit inside `.hexpthk` (`t0` x86 hotpatch stubs `mov edi, edi; push ebp; mov ebp, esp; pop ebp; ...`) while the real compiler bodies sit in `t1` (`0x10001000..0x11ce71b8`), compiled as **ARM64EC-32 (AArch64 instructions operating on 32-bit ILP32 pointers, e.g. `add w8, w8, #0x890; ldr w9, [x8]`)**. Standard x86-keyed IDA PE32 auto-analysis (`Machine=0x014C`) both misinterprets `t1` without manual CHPE `CodeMap` switching and exceeds `300 s` across `29.9 MB` of code.
- **Targeted slice reconstructed**: All 5 `.hexpthk` x86 entry stubs (`0x11cf2000..0x11cf2040`), their `t1` ARM64EC-32 target functions (`0x10824190`, `0x11b30da0`, `0x11b30e40`, `0x11b30e50`), and the 146-DWORD `.rdata` chip table (`0x11eed890..0x11eedad8`).

### 13.3 Internal Architecture & Reconstructed Pseudocode
```c
// LoadQCC (ARM64EC-32 target @ 0x11b30da0, entered via .hexpthk @ 0x11cf2010)
// Note ILP32 32-bit pointer layout in CHPE v4 WoW64 space (struct_size at +0, flags at +4, version at +8, ptrs at +0x0c..+0x18)
struct QccLoadRequest32 {
    uint32_t struct_size; // +0x00
    uint32_t flags;       // +0x04 (must be 0)
    uint32_t version;     // +0x08 (must be 5)
    uint32_t callbacks[4]; // +0x0c .. +0x18 (32-bit ILP32 addresses)
};

uint32_t __stdcall LoadQCC(struct QccLoadRequest32 *req) {
    if (req->flags != 0) {
        ((void (*)(void *, int, uint32_t))0x11b40de0u)(&req->callbacks[0], 0, req->struct_size - 0xCu);
        return 0x81u;
    }
    uint32_t status = (req->version == 5u) ? 0u : 0x80u;
    req->callbacks[0] = 0x10095e40u;
    req->callbacks[1] = 0x10097340u;
    req->callbacks[2] = 0x1008ee60u;
    req->callbacks[3] = 0x10150800u;
    return status;
}

// _LoadLLC@4 (ARM64EC-32 target @ 0x10824190, entered via .hexpthk @ 0x11cf2000)
uint32_t __stdcall LoadLLC(uint32_t llc_tbl[7]) {
    llc_tbl[0] = 0x10823c00u;
    llc_tbl[1] = 0x10824020u;
    llc_tbl[2] = 0x10823770u;
    llc_tbl[3] = 0x108237b0u;
    llc_tbl[4] = 0x10822170u;
    llc_tbl[5] = 0x10824180u;
    llc_tbl[6] = 0u;
    return 0;
}

// QCCGetLLVMVersion (t1 @ 0x11b30e40) & QCCIsChipIDSupported (t1 @ 0x11b30e50)
uint32_t __cdecl QCCGetLLVMVersion(void) {
    return 170u; // mov w0, #0xaa; ret
}

int __stdcall QCCIsChipIDSupported(uint32_t gsl_chip_id) {
    const uint32_t *table = (const uint32_t *)0x11eed890u; // 146 entries -> 0x11eedad8
    for (int i = 0; i < 146; ++i) {
        if (table[i] == gsl_chip_id)
            return 1;
    }
    uint32_t masked = gsl_chip_id & 0xFFFFFF00u;
    for (int i = 0; i < 146; ++i) {
        if ((table[i] & 0xFFFFFF00u) == masked)
            return 1;
    }
    return 0;
}
```

### 13.4 `32.0.141.0` vs `32.0.181.0` Diff
- Gains `+9.83 MB` (`30.71 -> 40.54 MB`) and adds `.hexpthk` + ARM64EC-32 implementations of `QCCGetLLVMVersion` (`170`) and `QCCIsChipIDSupported` (`146` chip IDs matching `0x44050001`..`0x50050080`), bringing 32-bit WoW64 CHPE processes into full parity with native `qcgpuarm64xcompilercore.DLL`.

---

## 14. `qcgpux86compilercore.DLL` (Native x86 32-bit QCC Core — **`31.18 MB >30 MB`**)

### 14.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcgpux86compilercore.DLL` (`31,183,496 B`, SHA-256 `432e43720617fdfcd865533df758e9856ef82fea6fb72c6f82d23018035f8b2b`)
- **Comparison (`141.0`)**: `qcdx8750/qcgpux86compilercore.dll` (`24,517,616 B`, SHA-256 `dfb615a1d6f059053684d484550283c7716d3a7bf7a63e5a8d7c1441d05d62bc`) — **`+6.67 MB` (`+27.2%`)**, case-renamed `.dll -> .DLL`
- **Format**: Pure PE32 x86 (`Machine=0x014C`, `Magic=0x10B`, `ImageBase=0x10000000`, `SizeOfImage=0x1dcf000`, `EntryPoint=0x114da2c0`, `CHPE=0x0`)
- **Executable Section**: `.text(0x10001000..0x115d3d8a)` (`22.8 MB` x86 code)
- **Version Info**: `FileVersion="E17.52.13.01"`, `InternalName="qcgpucompiler"`
- **Exports (`5`)**: `_LoadLLC@4 @ 0x105ef810`, `LoadQCC @ 0x114d63f0`, `QCCGetLLVMVersion @ 0x114d6450`, `QCCIsChipIDSupported @ 0x114d6460`, `compile @ 0x114d64f0` (`+2` vs `3` in `141.0`)
- **Imports (`16` DLLs)**: `KERNEL32.dll` (`103`), `ADVAPI32.dll` (`3`), `SHELL32.dll` (`1`), `ole32.dll` (`1`), `USER32.dll` (`1`), UCRT (`11`).

### 14.2 Partial-Decompilation Scope & Rationale (`>30 MB`)
- **Observed IDA `idb_open` timeout**: Directly opening `qcgpux86compilercore.DLL` in `idalib` triggered the **300,000 ms synchronous auto-analysis timeout** while analyzing `22.8 MB` of dense LLVM 17 x86 `.text`.
- **Targeted slice reconstructed**: Bypassing whole-binary IDB construction, all 5 exported x86 entry points (`0x105ef810`, `0x114d63f0`, `0x114d6450`, `0x114d6460`, `0x114d64f0`) and the 146-DWORD `.rdata` chip-ID table (`0x117afcc0..0x117aff08`) were directly disassembled via Capstone x86 (`CS_MODE_32`).

### 14.3 Internal Architecture & Reconstructed Pseudocode
```c
// LoadQCC @ 0x114d63f0 (__stdcall, ret 4) — Pure x86 32-bit QCC handshake
uint32_t __stdcall LoadQCC(struct QccLoadRequest32 *req) {
    if (req->flags != 0) {
        ((void (__cdecl *)(void *, int, uint32_t))0x114dc7b0u)(&req->callbacks[0], 0, req->struct_size - 0xCu);
        return 0x81u;
    }
    req->callbacks[0] = 0x10080070u;
    uint32_t status   = (req->version == 5u) ? 0u : 0x80u;
    req->callbacks[1] = 0x100814f0u;
    req->callbacks[2] = 0x1007a810u;
    req->callbacks[3] = 0x100e5d60u;
    return status;
}

// _LoadLLC@4 @ 0x105ef810 (__stdcall, ret 4)
uint32_t __stdcall LoadLLC(uint32_t llc_tbl[7]) {
    llc_tbl[0] = 0x105ef730u;
    llc_tbl[1] = 0x105ef7c0u;
    llc_tbl[2] = 0x105ef6d0u;
    llc_tbl[3] = 0x105ef700u;
    llc_tbl[4] = 0x105ef6b0u;
    llc_tbl[5] = 0x105ef800u;
    llc_tbl[6] = 0u;
    return 0;
}

// QCCGetLLVMVersion @ 0x114d6450 & QCCIsChipIDSupported @ 0x114d6460
uint32_t __cdecl QCCGetLLVMVersion(void) {
    return 170u; // mov eax, 0xaa; ret
}

int __stdcall QCCIsChipIDSupported(uint32_t gsl_chip_id) {
    const uint32_t *table = (const uint32_t *)0x117afcc0u; // 146 entries -> 0x117aff08
    for (int i = 0; i < 146; ++i) {
        if (table[i] == gsl_chip_id)
            return 1;
    }
    uint32_t masked = gsl_chip_id & 0xFFFFFF00u;
    for (int i = 0; i < 146; ++i) {
        if ((table[i] & 0xFFFFFF00u) == masked)
            return 1;
    }
    return 0;
}
```

### 14.4 `32.0.141.0` vs `32.0.181.0` Diff
- Grew `+6.67 MB` (`24.52 -> 31.18 MB`), case-renamed `.dll -> .DLL`, and added `QCCGetLLVMVersion` (`170`) + `QCCIsChipIDSupported` (`146` chip IDs identical to ARM64X and CHPE v4).

---

## 15. `qcgpuarm64compilercore.so` (Linux / WSL2 ELF64 AArch64 QCC Core — **`89.18 MB >30 MB`**, Added in `181.0`)

### 15.1 Metadata
- **Path (`181.0`)**: `qcdx8480/qcgpuarm64compilercore.so` (`89,183,856 B`, SHA-256 `76c2f614cf5adff4cb71cdc6bdd4abf5021577bd03b4171718a51e2c4a399dbc`)
- **Comparison (`141.0`)**: **Added in `32.0.181.0`** (absent from `qcdx8750/`)
- **Format**: ELF64 Shared Object (`EM_AARCH64`, unstripped/export-rich `.dynsym`, `ImageBase=0x0`, `EntryPoint=0x2a54a0`)
- **Key Sections**:
  - Executable: `.init(0x27cb20..0x27cb34)`, `.plt(0x27cb40..0x2a54a0)`, `.text(0x2a54a0..0x2385d08)` (`34.8 MB` AArch64 machine code), `.fini(0x2385d08..0x2385d18)`
  - Read-only / Data: `.rodata(0x2385d20..0x26f8914)`, `.data.rel.ro(0x2ff7668..0x3058ee8)`, `.got(0x3059138..0x3059fe8)`, `.data(0x306e4e0..0x30d39f8)`
- **Dynamic Symbols & Dependencies**:
  - **`11,617` defined `.dynsym` symbols** (out of `12,161` dynamic symbol entries), exposing C++ QCC/LLVM symbols such as `LoadQCC @ 0x2b30b4`, `QCCGetLLVMVersion @ 0x2b316c`, `LoadLLC @ 0x1621850`, and `LLVM3_7_ConvertUTF*`.
  - `DT_NEEDED`: `libpthread.so.0`, `libdl.so.2`, `libstdc++.so.6`, `libm.so.6`, `libgcc_s.so.1`, `libc.so.6`, `ld-linux-aarch64.so.1`.

### 15.2 Partial-Decompilation Scope & Rationale (`>30 MB`)
- **Why full whole-binary decompilation is intractable**: `89.18 MB` ELF64 AArch64 shared library (`34.8 MB` `.text`, `~11.6k` exported symbols, `~9.1 MB` `.eh_frame`), which far exceeds IDA's `300 s` synchronous auto-analysis budget.
- **Targeted slice reconstructed**: ELF section/`.dynsym`/`.got` mapping plus full Capstone AArch64 disassembly of `LoadQCC @ 0x2b30b4`, `QCCGetLLVMVersion @ 0x2b316c`, `LoadLLC @ 0x1621850`, and verification of the `.rodata` GSL chip-ID array at `0x2386070..0x23862b8` referenced via `.data` (`0x30c5428`).

### 15.3 Internal Architecture & Reconstructed Pseudocode
- **Critical Version Finding (`LLVM 3.1/3.7` vs `LLVM 17`)**: While `qcgpuarm64compilercore.so` is added in `32.0.181.0` alongside Windows' `E17.52.13.01` DLLs and ships the **exact same 146-DWORD GSL chip-ID set** at `0x2386070..0x23862b8` (containing `0x44050001`, `0x44060010..30`, `0x44070010..41`, and `0x50010010..0x50050080`; byte-identical across the 4 Windows compilers, while `.so` reorders 5 entries: `indices 109–110` swapped between `0x44051e20`/`0x44051e31`, and `indices 125–127` rotated across `0x44070020`/`0x44070021`/`0x44070041`), its `.rodata` embeds `<CompilerVersion>E031.52.13.01</CompilerVersion>`, exports `LLVM3_7_ConvertUTF*`, and **`QCCGetLLVMVersion @ 0x2b316c` returns `31` (`0x1F`)** rather than `170` (`0xAA`)! Notably, `QCCIsChipIDSupported` is **not** exported in `.dynsym`; instead the 146-DWORD table pointer (`0x2386070`) is referenced internally via `.data @ 0x30c5428`.

```c
// LoadQCC @ 0x2b30b4 — ELF64 AArch64 QCC v5 entry (resolves 4 GOT callback pointers)
struct QccLoadRequestElf64 {
    uint32_t struct_size;   // +0x00
    uint32_t flags;         // +0x04 (must be 0)
    uint32_t version;       // +0x08 (must be 5)
    uint32_t pad;
    void    *callbacks[4];  // +0x10 .. +0x28
};

uint32_t LoadQCC(struct QccLoadRequestElf64 *req) {
    uint32_t status = 0;
    if (req->flags != 0) {
        memset(&req->callbacks[0], 0, (size_t)req->struct_size - 0x10); // PLT memset @ 0x27ee40
        return 0x81u;
    }
    if (req->version != 5u)
        status |= 0x80u;
    // Loaded via .got slots 0x3059570, 0x3059310, 0x3059198, 0x3059a50
    req->callbacks[0] = *(void *const *)0x3059570ULL; // QCC createContext
    req->callbacks[1] = *(void *const *)0x3059310ULL; // QCC destroyContext
    req->callbacks[2] = *(void *const *)0x3059198ULL; // QCC compile
    req->callbacks[3] = *(void *const *)0x3059a50ULL; // QCC compile/link ext
    return status;
}

// QCCGetLLVMVersion @ 0x2b316c — Returns 31 (E031.52.13.01) on WSL2 Linux vs 170 on Windows!
uint32_t QCCGetLLVMVersion(void) {
    return 31u; // mov w0, #0x1f; ret
}

// LoadLLC @ 0x1621850 — Populates 7 LLC slots (+0x00..+0x30) including slot 6 @ 0x1621830
uint32_t LoadLLC(void *llc_tbl[7]) {
    llc_tbl[0] = (void *)0x1621758ULL;
    llc_tbl[1] = (void *)0x16217ecULL;
    llc_tbl[2] = (void *)0x16216a0ULL;
    llc_tbl[3] = (void *)0x16216fcULL;
    llc_tbl[4] = (void *)0x1621668ULL;
    llc_tbl[5] = (void *)0x162180cULL;
    llc_tbl[6] = (void *)0x1621830ULL; // non-NULL 7th slot (NULL on Windows cores)
    return 0;
}

// 146-DWORD chip-ID table in .rodata @ 0x2386070..0x23862b8 (linked from .data @ 0x30c5428)
static const uint32_t *const g_so_supported_chip_ids = (const uint32_t *)0x2386070ULL; // ends with 0x44050001..0x50050080
```

### 15.4 Added in `32.0.181.0` Analysis
- Introduces an unstripped/export-rich native Linux AArch64 compiler core (`qcgpuarm64compilercore.so`) to serve WSL2 Linux Vulkan/D3D12-on-Linux translation (`libvulkan_adreno` / WSL D3D12 shader compiler), with full chip-ID parity (`0x44050001`..`0x50050080`) while still shipping Qualcomm's `E031` (`LLVM 31`) fork rather than `E17` (`LLVM 17`).

---

## Synthesis: Compiler ABI & Adreno 830 R1 (`0x44050001` / `0x70D500`) Compatibility Matrix

| Binary | Arch / Base | Size (`141 -> 181.0`) | Handshake / Entry ABI | LLVM Ver | `0x44050001` (`0x70D500`) Support |
|---|---|---|---|---|---|
| `qcvkarm64xum.dll` | ARM64X (`0x180000000`) | `30.43 -> 26.80 MB` | `vk_icdNegotiate*` v7, `349` exports (`+5`) | Loads `qcvkarm64xcompiler` | Native switch `0x44050001 -> 0x70D500 / 0xD5000014` |
| `qcvkarm64xcompiler.dll` | ARM64X (`0x180000000`) | `3.25 -> 4.88 MB` | `LoadACC`, `LoadQCC(48, ver=5)` | `170` (`E17.52.13.01`) | `146`-entry table `@ 0x180418dd0` |
| `vulkan-1.dll` | ARM64X (`0x180000000`) | `2.43 -> 3.06 MB` | Vulkan Loader `1.4.357.0` (`265` exports) | N/A | PnP `VulkanDriverName` / `Wow` |
| `vulkaninfo.exe` | ARM64X (`0x140000000`) | `4.22 -> 5.29 MB` | `LoadLibraryA("vulkan-1.dll")` | N/A | Enumerates `1.4.357.0` device caps |
| `OpenCL.dll` | ARM64X (`0x180000000`) | `522 -> 548 KB` | `185` exports (`+4` SVM KHR, `-11` PerfMon) | N/A | Defaults `OpenCL_adreno.dll` |
| `OpenCL_adreno.dll` | ARM64X (`0x180000000`) | `748 -> 615 KB` | `7` exports (`qCLDrvAPI_*` -> `CB.dll`) | N/A | Loads `libgsluser.dll` + `CB.dll` |
| `CB.dll` | ARM64X (`0x180000000`) | `32.88 -> 12.16 MB` | `416` exports (`+23`), `17` `Kmgr*`, `20` `cl_compiler_*` | `E17` check | Delegates ML blobs to `kcl.dll` |
| `kcl.dll` **`>30 MB`** | ARM64X (`0x180000000`) | `31.23 -> 32.26 MB` | `23` exports (`78 -> 23`, `KclCreateKernels`) | Precompiled | Bucket `0x43050C00` (covers `0x44050001`) |
| `kernelmanager.dll` | ARM64X (`0x180000000`) | `336 -> 345 KB` | `23` exports, ops `0x101..0x142` | N/A | Loads `kcl.dll` / `libkcl-vulkanml.dll` |
| `qcclarm64xcompiler.dll` | ARM64X (`0x180000000`) | `51.80 MB -> 250 KB` | `21` exports -> `LoadQCLC(0x80, ver=1)` | `E17.52.13.01` | Forwards to `qcclarm64xcompilercore.dll` |
| `qcclarm64xcompilercore.dll` **`>30 MB`** | ARM64X (`0x180000000`) | **Added** (`127.48 MB`) | `LoadQCLC` (`12` slots), `LoadLLC` (`6` slots) | `E17.52.13.01` | A8x / `qgpu_64` / `0x850xxx` + CoopMatrix |
| `qcgpuarm64xcompilercore.DLL` **`>30 MB`** | ARM64X (`0x180000000`) | `51.27 -> 73.90 MB` | `LoadQCC(ver=5)`, `LoadLLC`, `compile` | `170` (`E17.52.13.01`) | `146`-entry table `@ 0x1836b0140` |
| `qcgpuchpecompilercore.dll` **`>30 MB`** | CHPE v4 (`0x10000000`) | `30.71 -> 40.54 MB` | `.hexpthk` x86 -> `t1` ARM64EC-32 | `170` (`E17.52.13.01`) | `146`-entry table `@ 0x11eed890` |
| `qcgpux86compilercore.DLL` **`>30 MB`** | x86 (`0x10000000`) | `24.52 -> 31.18 MB` | `LoadQCC`, `_LoadLLC@4`, `compile` | `170` (`E17.52.13.01`) | `146`-entry table `@ 0x117afcc0` |
| `qcgpuarm64compilercore.so` **`>30 MB`** | ELF64 AArch64 (`0x0`) | **Added** (`89.18 MB`) | `11,617` `.dynsym`, `LoadQCC(ver=5)`, `LoadLLC` | **`31`** (`E031.52.13.01`) | `146`-entry `.rodata` table `@ 0x2386070` |
