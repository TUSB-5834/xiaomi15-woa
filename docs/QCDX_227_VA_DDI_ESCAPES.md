# qcdxkm8750.sys 32.0.8750.227 — GPU VA ZeroPte/CopyPte + WDDM 2.1/3.2 DDIs + Residual UMD Escapes

Date: 2026-12-16
Target: Xiaomi 15 (`dada`, SM8750-AB, Adreno 830 R1 `0x70D500` / `0xD5000014`, Windows 11 ARM64 `26300.9974`)
Driver: `qcdxkm8750.sys 32.0.8750.227` (`oem214.inf` on `ACPI\QCOM0F36\0`)

## 1. Summary of Changes

1. **GPU MMU `ZeroInPteSupported` (`EnableZeroPte`, default `1`)**
   - Enabled `DXGK_GPUMMUCAPS.ZeroInPteSupported = a->EnableZeroPte ? 1u : 0u` in `qcdx_adapter_info.c`, matching official `0x407` capability bits (`ReadOnly | NoExecute | ZeroInPte | InvalidTlbEntriesNotCached`) and backing zero PTEs with the pre-allocated `ZeroPage` / `ZeroL0Table` / `ZeroL1Table`.
   - Added `SchedZeroPteCnt` telemetry in `UpdatePageTableLocked()`.

2. **`DXGK_OPERATION_COPY_PAGE_TABLE_ENTRIES` (`14`)**
   - Added pure host-testable helper `QcdxCopyPteRangePure()` in `qcdx_abi.h` (bounds check, overlap-safe copy via temporary buffer, ARMv8 64KB `PTE_CONT` bit 52 stripping, partial 16-slot `PTE_CONT` Break-Before-Make detection & sibling clearing).
   - Wired `CopyPageTableEntries()` in `qcdx_memory.c` for both `!p->pDmaBuffer` (`CPU_VIRTUAL` direct path) and `p->pDmaBuffer != NULL`, synchronizing `QcdxWaitGpuIdleForUnmap()` when breaking `PTE_CONT` and flushing page tables + SMMU TLB when overwriting valid entries.

3. **WDDM 2.1 / 3.2 Allocation & Context DDIs**
   - Registered `DxgkDdiValidateUpdateAllocationProperty` (`QcdxValidateUpdateAllocationProperty` in `qcdx_memory.c`): validates `hAllocation`, `PropertyMaskValue` (`bits 0..2`), `SetAccessedPhysically` (protects Segment 1 scanout primaries), `SetSupportedSegmentSet` (bits `0..1`), and `SetPreferredSegment` (5-bit `SegmentId <= 2`).
   - Registered WDDM 3.2 `DxgkDdiNotifyContextPriorityChange` (`QcdxNotifyContextPriorityChange` in `qcdx_scheduler.c`): clamps `SchedulingPriority` to `0..31` and updates `c->Priority` / `c->InProcessPriority` under `ContextLock`.
   - Note: `DxgkDdiUpdateHwContextState` (WDDM 2.3 HwSched v1) was intentionally **not** registered after verifying WDK 26100 and `qcdxkm8480.sys` `DriverEntry` — HwSched v2 uses `SetContextSchedulingProperties` / `SuspendContext` / `ResumeContext` without `DxgkDdiCreateHwContext`.

4. **Residual Qualcomm 32.0.181.0 UMD Escapes**
   - `0x20000002` (`QCT_DISPLAYESCAPE_CHECKPRESENTDURATION`, 160B, `QcdxHandleDispLibEscape` in `qcdx_escape.c`): validates `size == 0xA0`, `inStructSize == 8`, `outStructSize == 8`, `vidPnSourceId < NumVidPnSources`, computes `closestSmaller100ns` / `closestLarger100ns` via `QcdxComputePresentDurationPure()` using Target 0 LTPO rates `{120, 90, 60, 40, 30, 24, 10} Hz` (or active `RefreshRate` if LTPO disabled) and Target 1 active external DP refresh rate when connected.
   - `0x0000000C` (`QCT_ESCAPE_PRESENTINFO2`, 1252B, `QcdxHandleMiniportEscape`): validates `size == 1252`, `inStructSize == 0x4A0`, `vidPnSourceId < NumVidPnSources`, `numLayers <= 10`, returns `hdr->status = 0`.
   - Advertised both `0x0000000C` and `0x20000002` in `0x00000008` (`QCT_ESCAPE_GET_SUPPORTED_ESC`) when `a->DisplayActive` is true.
   - Extended `QCT_ESCAPE_DADA_SCHED_STATS` (`+48B` payload `ext[6..11]`) and `tools/qcdx_m3/qcdx_trace_dump.c` with `copyPt`, `copyEnt`, `zeroPte`, `valAlloc`, `presDur`, `presInfo2`.

## 2. Verification Results

### 2.1 Host ASan/UBSan Unit Tests
- `tools/qcdx_va_escape_test.c` (`clang-18 -fsanitize=address,undefined -Wall -Wextra -Werror`): **PASS**
  - Verified `qct_escape_present_info2_t` (1252B) & `qct_escape_display_check_present_duration_t` (160B) offsets.
  - Verified `QcdxComputePresentDurationPure()` for exact 120/60/24Hz hits, 50Hz bracket (`166666`/`250000`), above-max/below-min clamping, and zero/empty resilience.
  - Verified `QcdxCopyPteRangePure()` for bounds rejection, `PTE_CONT` bit 52 stripping, partial 16-slot `PTE_CONT` break-before-make sibling clearing, and same-table forward/backward overlapping copies.

### 2.2 Live Xiaomi 15 Hardware Verification (`32.0.8750.227`)
- Device `ACPI\QCOM0F36\0`: `DriverVersion = 32.0.8750.227`, `ProblemCode = 0`.
- `QcdxTraceDump.exe` post-boot baseline:
  - `gpuOnline=1`, `lastFailed=0x00000000`, `gpuFault=0x00000000`, `fault=0`, `resets=0`.
  - Real Windows/UMD boot traffic already hit `zeroPte=528` (growing to `2208`) and `presInfo2=3` (from real Qualcomm UMD before probe execution) with zero faults.
- `VaEscapeProbe.exe` (`tools/qcdx_m3/VaEscapeProbe.c`): **PASS (fails=0)**
  - `GET_SUPPORTED_ESC`: `0x0000000C=1, 0x20000002=1`
  - `CHECKPRESENTDURATION`: 60Hz exact (`166666/166666`), 24Hz exact (`416666/416666`), 120Hz exact (`83333/83333`), 50Hz bracket (`166666/250000`), bad source `9` rejected (`hdr.status=1`)
  - `PRESENTINFO2`: 1252B `numLayers=2` accepted (`hdr.status=0`), `numLayers=11` rejected (`hdr.status=1`)
  - `D3DKMTCreateContextVirtual(node=2)` + `D3DKMTSetContextSchedulingPriority` -> `0x00000000`
  - `D3DKMTCreateAllocation2` + `D3DKMTMakeResident` + `D3DKMTUpdateAllocationProperty(SetAccessedPhysically=1)` -> `STATUS_PENDING` (`valAlloc +1`)
  - `D3DKMTUpdateGpuVirtualAddress #1 (MAP 64KB + UNMAP_ZERO 64KB)` + `#2 (COPY 128KB [MAP+ZERO])` -> `0x00000000`, fence signaled (`wr=0`), `zeroPte +32` (confirming `dxgmms2` under `CPU_VIRTUAL` lowers single-process VA copy to `UPDATE_PAGE_TABLE` and duplicated all 16 ZeroPte entries cleanly).
- `ComputeNodeProbe.exe`: **PASS** (8 WDDM nodes active, D3D12 Direct <-> Compute cross-queue execution + 4096 UAV compute + 64x64 RTV clear).
