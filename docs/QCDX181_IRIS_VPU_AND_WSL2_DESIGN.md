# QCDX 18.1 — SM8750 Iris VPU (Gen3.3 / `vpu33`) & WSL2 GPU (`/dev/dxg`) Architecture Design

**Target Platform**: Xiaomi 15 (`dada`, SM8750 / `SUN`, Adreno 830 `DADG0830`)  
**Baseline Reference Driver**: Qualcomm Adreno WDDM `qcdx8480` (`18.1` / `32.0.181.0`, `qcdxkm8480.sys`, `qcvidencarm64xum.DLL`, 6 MFT DLLs, `libqcdx12arm64wslum.so`, `qcgpuarm64compilercore.so`)  
**Target Open-Source KMD**: `qcdxkm8750.sys` (`sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/`)  
**Scope**: Phase 5 Design Specification (strictly offline reverse engineering; design only — no `.c`/`.h`/`.inf` source modifications in this document)

---

## Executive Summary & Implementation Roadmap

1. **Part 5A (Iris VPU Hardware Video Decode/Encode)**:
   - On SM8750 (`dada`), video decode/encode hardware is Qualcomm **Iris Gen3.3 (`vpu33`)** at MMIO `0x0AA00000` (`0xF0000` bytes), clocked by `video_cc@0x0AAF0000`, sharing GIC SPI `174` (GIC INTID `206`), authenticated via TZ PAS (`vpu33_4v.mbn` in `video_region@9c300000`, `8 MiB`), and isolated via ARM SMMU-v2 StreamIDs `0x1940` (`non_secure_cb`) and `0x1947` (`non_secure_pixel_cb`).
   - Current UEFI `Dsdt.asl` (`GPU0`, `DADG0830`) omits `0x0AA00000`, `0x0AAF0000`, and GSI `206`, and `qcdxkm8750.sys` omits Video Engine nodes `3`/`6`/`7` (`DXGK_ENGINE_TYPE_VIDEO_DECODE` / `VIDEO_ENCODE`), PAS/HFI v3 boot (`qcdx_iris_vpu.c`), `UMDRIVERPRIVATE+0x1A0..+0x317` (`0x178` bytes), and `0x1N001001..0x1N002007` Video Escapes.
   - `qcdx8480` splits H.264/HEVC/VP9/AV1 decode + H.264/HEVC encode (`qcvss8480.mbn` + `VedEscape` on Engines 1–2) from AV1 encode (`qcav1e8480.mbn` + `Ved2Av1eDeviceEscape` on Engine 3); SM8750 `vpu33` uses unified `vpu33_4v.mbn` with V6 register aperture (`0xA0000`/`0xB0000`/`0xC0000`/`0xE0000`).
2. **Part 5B (WSL2 `/dev/dxg` GPU Acceleration)**:
   - In WSL2, Linux guest `d3d12` / `libdxcore.so` loads Qualcomm's `libqcdx12arm64wslum.so` (`OpenAdapter12` / `D3D12OpenCompilerDDI`) -> `dlopen("qcgpuarm64compilercore.so")`. The guest `.so` never opens `/dev/dxg` directly; instead `libdxcore.so` invokes `/dev/dxg` IOCTLs which VMBus-forward to Windows host `dxgkrnl.sys` -> `qcdxkm8750.sys`.
   - Enabling WSL2 in `qcdxkm8750.sys` requires lifting the `STATUS_NOT_SUPPORTED` check in `QcdxCreateProcess` (`qcdx_miniport.c:1423-1425`), implementing `DxgkDdiSetVirtualMachineData`, exposing `CrossAdapterResourceLevel = Tier2` + `GpuMmuSupported` + WDDM 2.9/3.2 (`0x2900`/`0x3200`) in `DxgkDdiQueryAdapterInfo`, and staging `UserModeDriverNameWsl = %13%\libqcdx12arm64wslum.so` (which passes `tools/check_qcdxkm8750.py`'s `\.(dll|exe)\b` INF check when user-provided/external `.so` files are staged outside the open-source KMD artifact validation).

---

# Part 5A — SM8750 Iris VPU Hardware Video Decode/Encode

## 5A.1 Firmware & Hardware Resources

### 5A.1.1 Firmware Comparison: SM8750 `vpu33_4v.mbn` vs `qcdx8480` `.mbn` Images

Direct `elftools` inspection of the `qcdx8480` driver package alongside SM8750 (`dada`) DT (`live.dts`) yields:

| Property | SM8750 Iris Gen3.3 (`vpu33_4v.mbn`) | Glymur Venus (`qcvss8480.mbn`) | Glymur AV1E (`qcav1e8480.mbn`) |
|---|---|---|---|
| **Source / Role** | External SM8750 device/BSP firmware (not checked into `xiaomi15-woa` repo); unified decode/encode VPU33 | `qcdx8480/qcvss8480.mbn` (`2,515,656` B); H.264/HEVC/VP9/AV1 dec + H.264/HEVC enc | `qcdx8480/qcav1e8480.mbn` (`4,607,848` B); dedicated `Ved2` AV1 hardware encoder (`AV1E_TOP`) |
| **ELF Format / ISA** | Qualcomm signed MBN ELF32 (Xtensa `VPU33` RISC core) | ELF32 LE `EM_XTENSA` (`0x5E`) | ELF32 LE `EM_BLACKFIN` (`0x6A`) |
| **Entry / Load PAddr** | Carveout `video_region@9c300000` (`0x9C300000..0x9CB00000`, `0x800000` = `8 MiB`, `no-map`) | Entry `0x0F500000`; `PT_LOAD` `0x0F500000..0x100FF020` | Dedicated `AV1E` SRAM/DRAM carveout (`+0x100000` sub-block) |
| **PAS Auth Mechanism** | TZ PAS (`QCOM_SCM_PAS_VIDEO_ID = 0x9`) | PIL/TZ PAS (`VedTzWarmboot` / `VedInitVideoCore`) | PIL/TZ load (`Ved2Av1eHwlStart`) |
| **Internal Identifiers** | `qcom,sm8750-vidc-v2` (Linux `iris_vpu33` / 4-pipe) | `"dx_av1_decoder.c"`, `"Venus"` HFI packets | `"AV1E_TOP"`, `"HFI_CMD_START_ACTIVE_FENCE"`, `"HFI_PROP_UBWC_STRIDE_SCANLINE"` |
| **Video Engine Mapping** | Unified KMD adapter maps Video Engine 1/2 (`H.264/HEVC/VP9/AV1` dec + `H.264/HEVC` enc); AV1 enc via unified `vpu33` or disabled if absent | WDDM Nodes `3` (`Video Engine 1`) & `6` (`Video Engine 2`), `VidLib` (`0x14325678`) | WDDM Node `7` (`Video Engine 3`), `VidLib2` (`[adapter+0x3480/0x3488]`) |

### 5A.1.2 SM8750 DT / ACPI MMIO, Interrupts, `VIDEO_CC` Clocks & Power Domains

From `/home/night/AI/Codex/WOA/xiaomi15-woa/artifacts/dada-battery-android-reference/live.dts` (`qcom,vidc@aa00000`, `clock-controller@aaf0000`) and `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/dada-android-kernel/drivers/clk/qcom/videocc-sun.c`:

| Resource | Address / ID | Size / Config | Notes / ACPI DSDT Status |
|---|---|---|---|
| **Iris VPU MMIO** | `0x0AA00000` | `0xF0000` (960 KiB) | Covers V6 `CPU_BASE_V6` (`0xA0000`), `WRAPPER_BASE_V6` (`0xB0000`), `WRAPPER_TZ_BASE_V6` (`0xC0000`), `AON_BASE_V6` (`0xE0000`). **Missing from current `Dsdt.asl` `GPU0`**. |
| **Iris VPU IRQ** | GIC SPI `0xAE` (`174`) | `IRQ_TYPE_LEVEL_HIGH` (`4`), GIC INTID **`206`** (`174 + 32`) | **Missing from current `Dsdt.asl` `GPU0`**. Must be added as `Interrupt(ResourceConsumer, Level, ActiveHigh, Shared) { 206 }`. |
| **FW Carveout (`video_region`)** | `0x9C300000` | `0x800000` (8 MiB, `no-map`) | Reserved memory region for `vpu33_4v.mbn` PAS load. |
| **`video_cc` MMIO** | `0x0AAF0000` | `0x10000` (64 KiB) | `compatible = "qcom,sun-videocc-v2"` (`videocc-sun.c`). **Missing from current `Dsdt.asl`**. |
| **GDSC `iris-ctl` (`mvs0c`)** | `0x0AAF8034` (`+0x8034`) | `POLL_CFG_GDSCR \| RETAIN_FF_ENABLE`, parent `vdd_mm_mxc_voter` | Controller power domain; must power on before VPU core / register access. |
| **GDSC `vcodec` (`mvs0`)** | `0x0AAF8068` (`+0x8068`) | `HW_CTRL`, child of `mvs0c` | VCodec core power domain (supports HW collapse). |
| **PLL (`video_cc_pll0`)** | `0x0AAF0000` (`+0x0`) | Taycan Elu PLL | Primary PLL driving `mvs0_clk_src` and `ahb_clk_src`. |
| **Core Clocks** | `+0x8000`..`+0x80dc` | `mvs0_clk_src` (`+0x8000`), `ahb_clk_src` (`+0x8018`), `mvs0c_div2_div_clk_src` (`+0x8060`), `mvs0_div_clk_src` (`+0x809c`), `mvs0_clk` (`+0x807c`), `mvs0_freerun_clk` (`+0x808c`/`+0x8090`), `mvs0c_clk` (`+0x804c`), `mvs0c_freerun_clk` (`+0x805c`), `mvs0_shift_clk` (`+0x80d8`), `mvs0c_shift_clk` (`+0x80dc`) | Plus GCC branches `gcc_video_axi0_clk`, `gcc_video_axi1_clk`. `mvs0_clk_src` OPP table (`videocc-sun.c`): **720, 1014, 1260, 1332, 1600, 1710, 1890 MHz**. |
| **Resets & Interconnects** | `BCR` offsets in `videocc` / `gcc` | `video_axi0_reset`, `video_axi1_reset`, `video_mvs0c_freerun_reset`, `video_mvs0_freerun_reset` | ICC paths: `venus-cnoc` (config), `venus-ddr` (mem), `venus-llcc` (system cache). |

> **Required UEFI `Dsdt.asl` Update**: Current `GPU0` (`_HID "DADG0830"`) maps only Adreno/DPU apertures (`0x3D00000`, `0xAF08000`, `0xAE00000`, `0xAE94000`, `0xF156000`). To support Iris VPU inside `qcdxkm8750.sys`, UEFI `Dsdt.asl` must expose `0x0AA00000` (`0xF0000`), `0x0AAF0000` (`0x10000`), and GSI `206` (either appended to `GPU0` `_CRS` at deterministic `CmResourceList` indices after existing GPU/DPU resources, or via a dedicated child/PEP device queried over ACPI/registry).

### 5A.1.3 SMMU-v2 Context Banks & StreamIDs (`live.dts` + `dada_smmu`)

From `live.dts` (`qcom,vidc@aa00000` child nodes) and `smmu-validation.json` (`dada_smmu` at `0x15000000`):

| Context Bank | StreamID | Mask / VMID | IOVA / Aperture Range | Windows Integration (`dada_smmu`) |
|---|---|---|---|---|
| `non_secure_cb` | **`0x1940`** | `0x0` | `0x0..0x25800000` & `0xE0000000..0x100000000` | Command queues, bitstream buffers, DPB/ref, firmware scratch. |
| `non_secure_pixel_cb` | **`0x1947`** | `0x0` | `0x0..0x100000` & `0xE0000000..0x100000000` | Decoded/encoded YUV/NV12/P010/UBWC pixel frames. |
| `secure_bitstream_cb` | `0x1941` | mask `0x04`, VMID `9` | Secure TZ CPZ region | DRM protected bitstream (deferred until PlayReady). |
| `secure_pixel_cb` | `0x1943` | VMID `0x0A` | Secure TZ CPZ region | DRM decoded frames (deferred). |
| `secure_non_pixel_cb` | `0x1944` | VMID `0x0B` | Secure TZ CPZ region | DRM internal metadata (deferred). |

Because Windows `dada` Apps SMMU (`0x15000000`) is owned by `dada_smmu.sys`, `qcdx_iris_vpu.c` must attach `0x1940` and `0x1947` via the existing KernelMode-only `DADA_SMMU_MAP_STREAMS_IOCTL` (`0x00222604`) (using two separate `DADA_SMMU_STREAM_INFO` descriptors matching `non_secure_cb` and `non_secure_pixel_cb` page tables, analogous to `gpu-pas.c`), rather than writing SMR/S2CR registers directly.

---

## 5A.2 Kernel Iris VPU Driver (`qcdx_iris_vpu.c`) Design (Mapped from Linux `iris` Gen3.3 / `vpu33`)

Comparing `qcdxkm8480.sys` (`VedInitVideoCore` `0x1407db600..0x1407dc200`, `Configuring HFI Interface Queues` `0x1407fa5f0..0x1407faa34`, `Ved2Av1eHwioInitVpu` `0x140824810..0x140824c20`) against mainline `drivers/media/platform/qcom/venus/hfi_venus_io.h` and Qualcomm Gen3.3 `iris_vpu33` (`vpu33_4v`):

### 5A.2.1 PAS/TZ Firmware Auth & VPU33 Boot Sequence

1. **Power & Clock Enable (`iris_vpu33_power_on`)**:
   - Assert `video_cc_mvs0c_gdsc` (`0x0AAF8034`, clear `SW_COLLAPSE` bit 0, poll `PWR_ON` bit 31).
   - Configure `video_cc_pll0` (`0x0AAF0000`) and switch `video_cc_mvs0_clk_src` (`+0x8000`) to initial OPP (`720 MHz` bring-up, scaling to `1890 MHz`) + `ahb_clk_src` (`+0x8018`).
   - Enable `gcc_video_axi0_clk`, `gcc_video_axi1_clk`, `video_cc_mvs0c_clk`, `video_cc_mvs0_clk`, and assert `mvs0_gdsc` (`0x0AAF8068`).
   - Unhalt MVP NOC LPI (`AON_BASE_V6 + 0x00` = `0xE0000`).
2. **SMMU & TZ Firmware Load (`VedSmmuSetStateV3` / `VedTzWarmboot` equivalent)**:
   - Map `video_region@9C300000` (`0x800000` B) into `non_secure_cb` (`SID 0x1940`) at the VPU FW base VA (`0x0`), and allocate/map the `64 KiB` HFI Queue Table + `4 KiB` SFR (Subsystem Failure Reason) region.
   - Invoke SCM/TZ PAS (`PAS_ID = 0x9`, matching `gpu-pas.c` SMC pattern): `PAS_INIT_IMAGE` (ELF header of `vpu33_4v.mbn`), `PAS_MEM_SETUP` (`0x9C300000`, `0x800000`), `PAS_AUTH_AND_RESET` (unresets XTSS via `WRAPPER_TZ_XTSS_SW_RESET = 0xC1000`).
   - Note fallback in `qcdxkm8480.sys`: `VedInitVideoCore` (`0x1407db600..0x1407dc200`) verifies active state, calls `[adapter+0x6d20]+0x10` (`VedSmmuSetState(TRUE)` at `0x1407dbcc4`), calls `VedTzWarmboot` (`[adapter+0x66d8]` at `0x1407dbe34`) on warm resume, or reloads PIL when recovering from fatal error (`0x140923518`).
3. **V6 / `vpu33` Register Handshake (`CPU_BASE_V6 = 0xA0000`)**:
   - Note `qcdxkm8480.sys` at `0x1407fa7a0` checks chip revision (`[adapter+0x279c] - 6 <= 1`) to select either legacy `0xD2050`/`0xD2054` (`CPU_CS_SCIACMDARG1`/`2`) or **V6 `0xA0050`/`0xA0054`** (`0x1407faa28..0x1407faa34`). SM8750 `vpu33` uses the **V6 aperture**:
     - `0x0AA00000 + 0xB0010` (`WRAPPER_INTR_MASK`): unmask A2H CPU interrupt (`~BIT(2)`) and watchdog (`~BIT(3)`).
     - `0x0AA00000 + 0xA0148` (`CPU_CS_H2XSOFTINTEN_V6`): enable H2X interrupt (`1`).
     - `0x0AA00000 + 0xA0054` (`CPU_CS_SCIACMDARG2`): write `HFI_QTBL` IOVA (`dma_addr`).
     - `0x0AA00000 + 0xA0050` (`CPU_CS_SCIACMDARG1`): write `0x00000001` (enable queue interface).
     - `0x0AA00000 + 0xA005C` (`SFR_ADDR`): write SFR buffer IOVA.
     - `0x0AA00000 + 0xA0048` (`VIDC_CTRL_INIT`): set `BIT(0)` (`CTRL_INIT`) + write `0x1` to `CPU_IC_SOFTINT_V6` (`0xA0150`) (`BIT(0)`).
     - Poll `CPU_CS_SCIACMDARG0` (`0xA004C`) until `BIT(0)` (`INIT_STATUS`) == 1 and `(val & 0xFE) == 0` (no error).

### 5A.2.2 HFI v3 Shared Command / Message / Debug Queues (Exact Layout from `0x1407fa5f0`)

Disassembly of `0x1407fa5f0..0x1407fa920` (`"Configuring HFI Interface Queues"`) in `qcdxkm8480.sys` establishes the exact binary layout of the shared HFI queue memory block (which matches `hfi_queue_table_header` + 3 × `hfi_queue_header`):

| Region | Offset in Queue Mem | Size | Exact Field Initializers (`0x1407fa674..0x1407fa76c`) |
|---|---|---|---|
| **Queue Table Header** | `+0x00..+0x17` | `0x18` B (24 B) | `+0x00`: `version = 0`; `+0x04`: `size = 0xC0` (header+descriptors bytes); `+0x08`: `qhdr0_offset = 0x18` (`0x1407faa20`); `+0x0C`: `qhdr_size = 0x38` (`0x1407faa24`); `+0x10`: `num_q = 3`; `+0x14`: `num_active_q = 3` |
| **Q[0] Header (CMDQ)** | `+0x18..+0x4F` | `0x38` B (56 B) | `status = 1`; `start_addr = iova + 0xC0`; `type = 0x01010000` (ID=0, H2V); `q_size = stride_pages << 12` (uint32 words, e.g. `4096` dwords = `16 KiB` when `stride=1`); `pkt_size = 0` (variable); `rx_wm = 1`; `tx_wm = 1`; `rx_req = 1`; `tx_req = 0`; `rx/tx_irq_status = 0`; `read_idx = 0`; `write_idx = 0` |
| **Q[1] Header (MSGQ)** | `+0x50..+0x87` | `0x38` B (56 B) | Same as Q[0] with `start_addr = iova + 0xC0 + (1 * stride_16k)`, `type = 0x01010001` (`orr w8, w8, #1` at `0x1407fa788`, V2H) |
| **Q[2] Header (DBGQ)** | `+0x88..+0xBF` | `0x38` B (56 B) | Same as Q[0] with `start_addr = iova + 0xC0 + (2 * stride_16k)`, `type = 0x01010002` (`orr w8, w8, #2` at `0x1407fa798`, V2H) |
| **CMDQ Ring** | `+0xC0` | `16 KiB * stride` | Host produces (`write_idx`), issues `dmb sy` (`0x1407fa8cc`), writes `CPU_IC_SOFTINT_V6` (`0xA0150` = `1`). |
| **MSGQ Ring** | `+0x40C0` (`stride=1`) | `16 KiB * stride` | VPU produces (`write_idx`), fires GIC SPI `174` (INTID `206`). DPC advances `read_idx`, sets `tx_req` if empty. |
| **DBGQ Ring** | `+0x80C0` (`stride=1`) | `16 KiB * stride` | VPU debug strings (`HFI_MSG_SYS_DEBUG`); DPC drains into ETW / `DbgPrint` (`0x14027c77f`). |

On SM8750 Gen3.3 (`vpu33`), Linux `iris_hfi_gen2` uses identical 3-queue shared ring mechanics (`HFI_QUEUE_COMMAND = 0`, `HFI_QUEUE_MESSAGE = 1`, `HFI_QUEUE_DEBUG = 2`) with Gen2 packet payloads (`HFI_HEADER` + payload fields for `HFI_CMD_INIT`, `HFI_CMD_BEGIN` / `HFI_CMD_OPEN`, `HFI_CMD_SETTINGS_CHANGE`, `HFI_CMD_BUFFER`, `HFI_CMD_START`, `HFI_CMD_STOP`, `HFI_CMD_END` / `HFI_CMD_CLOSE`).

### 5A.2.3 Session Creation, Interrupt/DPC, & DMA Buffer Mapping

1. **System Init (`HFI_CMD_INIT`)**:
   - After `CTRL_INIT` succeeds, `qcdx_iris_vpu.c` posts `HFI_CMD_INIT` (`0x14094525f`) with `HFI_SYS_INIT_FEATURE_*` flags and awaits `HFI_MSG_SYS_INIT_DONE` (returns supported codecs/caps TLV which feeds `UMDRIVERPRIVATE+0x1A0`).
   - Also configures debug log level and `HFI_RESOURCE_SYSCACHE` (`LLCC` slice if enabled) and idle power-collapse (`HFI_CMD_POWER_COLLAPSE` / `HFI_CMD_SYS_PC_PREP` at `0x140926b94`/`0x14092673b`).
2. **Session Lifecycle**:
   - Triggered by `DX_VED_ESC_SESSION_CREATE` (`0x1N002001`, `0xC0` B at `0x140081740`): allocates a KMD session slot (`session_id`), sends `HFI_CMD_OPEN` (codec + domain: decode vs encode), waits for `HFI_MSG_SYS_SESSION_INIT_DONE` (`0x14025a464`), applies properties (`DX_VED_ESC_SESSION_SET_PROPERTY` `0x1N002003`), maps internal scratch/persist/bin buffers (`VidLib2__ReserveMemRegionEx` / `MapMemRegion` via `non_secure_cb` `0x1940`), and starts via `HFI_CMD_START`.
3. **DMA Buffer Mapping & WDDM Submission**:
   - Decoded/encoded frame surfaces (`NV12`, `P010`, `TP10`/`UBWC`) are mapped into `non_secure_pixel_cb` (`SID 0x1947`) by `qcdx_memory.c` / `DxgkDdiBuildPagingBuffer` (`DXGK_OPERATION_MAP_APERTURE_SEGMENT` or GpuMmu page-table updates); bitstream, slice/tile headers, and motion vectors are mapped into `non_secure_cb` (`SID 0x1940`).
   - On `DxgkDdiSubmitCommand` targeting Video Engine 1/2/3 (`NodeOrdinal` `3`, `6`, `7`), `libqcdx12arm64wslum.so` (`0x32e500`) and native DX11/DX12 UMDs wrap commands in a `0xCCAABBEE` TLV packet with inner opcode **`0xFADCAB02`**. `qcdx_iris_vpu.c` unwraps `0xFADCAB02`, resolves allocation IOVAs from the patch/allocation list, emits `HFI_CMD_BUFFER` (input bitstream + output recon/pixel frame) + `HFI_CMD_START` to CMDQ, and records the WDDM `SubmissionFenceId`.
   - On GIC INTID `206` ISR (`Ved2Av1eDeviceProcessInterrupt` / `VedISR`), KMD reads & clears `WRAPPER_INTR_STATUS` (`0xB000C` / `0xB0014`) and `CPU_CS_A2HSOFTINTCLR`, schedules DPC, drains MSGQ (`HFI_MSG_SESSION_DECODE_FRAME_DONE` `0x14025a5d0` / `HFI_MSG_BUFFER_DONE` / `HFI_MSG_EVENT_NOTIFY`), signals pending `DX_VED_ESC_SESSION_GET_NEXT_EVT` (`0x1N002006`) events, and calls `DxgkCbNotifyInterrupt(DXGK_INTERRUPT_DMA_COMPLETED)` with the completed fence ID.

---

## 5A.3 WDDM Video Engine 1~3 Nodes & `UMDRIVERPRIVATE+0x1A0` (`videoAdapterInfo`)

### 5A.3.1 WDDM 8-Node Topology (`0x1402d5aa0` & `DxgkDdiGetNodeMetadata` `0x140743070`)

`qcdxkm8480.sys` exposes **8 asymmetric processing nodes** (`NbAsymetricProcessingNodes = 8`). The static `DXGK_NODEMETADATA` table at `0x1402d5aa0` (8 entries, stride `0x44` = `4B EngineType + 64B WCHAR FriendlyName[32]` — wait: at `0x1407430cc` `[x8 + x10*4]` where `x8 = table + 0x40`, so each entry is `64B FriendlyName[32] + 4B EngineType = 0x44` bytes!) is queried by `DxgkDdiGetNodeMetadata` (`0x140743070`):

| Node | FriendlyName (`0x1402d5aa0`) | Static `EngineType` | Dynamic `EngineType` (`0x1407430f0..0x14074318c`) | Engine Struct (`adapter + 0x660 + n*0x7B0`) |
|---|---|---|---|---|
| **0** | `"3D Core"` | `1` (`DXGK_ENGINE_TYPE_3D`) | `1` | GFX 3D + Paging (on `qcdxkm8750` `PagingNodeIndex = 1`) |
| **1** | `"Video Processor"` | `4` (`DXGK_ENGINE_TYPE_VIDEO_PROCESSING`) | `4` | VPE / Blit |
| **2** | `"HW Rotator"` | `0` (`OTHER`) | `0` | Rotator |
| **3** | `"Video Engine 1"` | `0` | Queries `[engine+0x808]` (`*out` if `engineEnabled`) -> `5` (`VIDEO_DECODE`) or `6` (`VIDEO_ENCODE`); **Decode/VPU Core 0** | `adapter + 0x660 + 3*0x7B0` (`VidLib` `0x14325678`) |
| **4** | `"Compute"` | `0` | `0` | Compute |
| **5** | `"Decryption"` | `0` | `0` | Crypto / HDCP |
| **6** | `"Video Engine 2"` | `0` | Queries `[engine+0x808]` -> `6` (`VIDEO_ENCODE`) / `5` (`VIDEO_DECODE`); **Encode/Dual-Pipe Core 1** | `adapter + 0x660 + 6*0x7B0` (`VidLib`) |
| **7** | `"Video Engine 3"` | `0` | Queries `[engine+0x808]` -> `6` (`VIDEO_ENCODE`); **AV1E Core** (`VidLib2`, disabled when `[adapter+0x3480] == 0`) | `adapter + 0x660 + 7*0x7B0` (`VidLib2`) |

At `0x140743178..0x1407431bc`, `DxgkDdiGetNodeMetadata` also populates:
- `+0x44` (`Flags`): bit 0 = `[adapter + 0x5FCC] & (1 << node)` (`HardwareScheduling`), bit 1 = `[adapter + 0x4454] & 1`, bit 2 = per-engine dynamic flag from `[engine + 0x808]`.
- `+0x46` (`GpuMmuSupported` / context flags): `uint16_t` from `[adapter + 0x444C]`.
- `+0x48` (`MaxHwQueuedWorkItems` / `1`): `uint16_t` = `1`.

> **Design Rule for `qcdxkm8750.sys`**: Keep `QCDX_NODE_COUNT = 8`, keep `PagingNodeIndex = 1` (or `0` when matching `qcdxkm8480`), enable `engineEnabled` on Nodes `3` (`VIDEO_DECODE`) and `6` (`VIDEO_ENCODE`) backed by `qcdx_iris_vpu.c`, and keep Node `7` disabled (`[adapter+0x3480] = 0`) on SM8750 since `vpu33_4v.mbn` does not require a separate Blackfin `qcav1e` co-processor (or map Node `7` if AV1 encode is supported in `vpu33_4v.mbn` HFI caps).

### 5A.3.2 Exact `UMDRIVERPRIVATE+0x1A0` (`videoAdapterInfo[372]` + `videoTrailingZero`) Layout

In `DxgkDdiQueryAdapterInfo` (`case 0` = `DXGKQAITYPE_UMDRIVERPRIVATE`, `0x730` bytes, `0x140736c18`):
1. First (`0x140736c4c..0x140736d20`), the driver populates **`8` per-engine `0x30`-byte descriptors** at `UMDRIVERPRIVATE + 0x0C..+0x18B` (stride `0x30`) and sets **`UMDRIVERPRIVATE + 0x198` (`engineMask`)** bit `i` for each enabled engine (note `0x140736ce4` skips non-enabled engines `3` and `6` from `engineMask` if `engineEnabled == 0`).
2. Next (`0x140736fbc..0x140737090`), if `[adapter + 0x1d70] != 0` (`VidLib` initialized):
   - Calls `0x14007b450(*(adapter+0x1d78), out+0x5ac)`: ORs bit 19 (`0x80000`) from `*(vid+8)+0x6e14` into `UMDRIVERPRIVATE + 0x5AC` (`featureFlags`).
   - Calls `0x14007b5d0(*(adapter+0x1d78), out+0x5ac)`: ORs bit 20 (`0x100000`) from `*(vid+8)+0x6e18` into `UMDRIVERPRIVATE + 0x5AC`.
   - Calls `sub_14007b148(*(adapter+0x1d78), out+0x1a0)`: verifies `*(uint32_t*)vid == 0x14325678` and `*(uint32_t*)(vid+0x11cc) == 0x87652341`, zeroes `0x178` (`376`) bytes at `UMDRIVERPRIVATE + 0x1A0..+0x317`, and `memcpy`s **`0x178` bytes** from `*(vid + 8) + 0x5408` into `UMDRIVERPRIVATE + 0x1A0`.
3. Otherwise (`[adapter + 0x1d70] == 0`), `0x140737094..0x140737168` writes hardcoded defaults from literal pool `0x1407392b8..0x14073936c` directly into `UMDRIVERPRIVATE + 0x1A0..+0x317` (which matches `qcdx_abi.h:144-145`: `videoAdapterInfo[372]` at `+0x1A0..+0x313` + `videoTrailingZero` at `+0x314..+0x317`!).
4. Finally (`0x14073716c..0x140737300`), if `[adapter + 0x3480] != 0` (`AV1E` / `VidLib2`), it calls `[*(adapter+0x3488) + 0x1e8]` (`VidLib2__QueryAdapterInfo`) passing `out + 0x1a0`.

**Complete Byte-Level Map (`UMDRIVERPRIVATE + 0x1A0..+0x317`, `0x178` = 376 B)** reconstructed from `0x1407d2780..0x1407d3100` (which fills `*(vid+8) + 0x5408`), `0x140737094..0x140737168` (fallback), and `0x1407392b8..0x14073936c` (literal pool):

| `UMDRIVERPRIVATE` Offset | `*(vid+8)` Offset | Size | Default (`0x140737094`) | Field / Role (Verified from `0x1407d2808`, `0x1407d3d20`, `0x1407d4800`, `0x1407d4dc8`) |
|---|---|---|---|---|
| `+0x1A0..+0x1A3` | `+0x5408` | 4 B | `0x00000001` | Version / valid flag (`1`) |
| `+0x1A4..+0x1A7` | `+0x540C` | 4 B | `0x20050011` | Video HW family / chip capability tag |
| `+0x1A8..+0x1AF` | `+0x5410..+0x5417` | 8 B | `0x00000004_0000002d` | Decode profile/cap bitmask (`+0x5410` modified at `0x1407d2a24` bit `0x40` / `0x200` for 10-bit/B-frame caps) |
| `+0x1B0..+0x1B7` | `+0x5418..+0x541F` | 8 B | `0x00000004_0000002b` | Encode profile/cap bitmask (`0x2b`, `4`) |
| `+0x1B8..+0x1C7` | `+0x5420..+0x542F` | 16 B (`0x10`) | `00780078 00780404` / `000ef100 00040044` | **H.264 Decode** caps (`minMB_w/h` = `4/4` (`0x1407d3e94`), `maxMB_w/h` = `0x0078/0x0078`, `maxMBPerFrame/Rate`, `maxDPB/BFrames` via `0x1407d3d20` `w2=0x20, w3=2`) |
| `+0x1C8..+0x1D7` | `+0x5430..+0x543F` | 16 B (`0x10`) | `01000100 00780406` / `000ef100 00060090` | **H.264 Encode** caps (`0x1407d3d20` `w2=0x20, w3=1`) |
| `+0x1D8..+0x1E7` | `+0x5440..+0x544F` | 16 B (`0x10`) | `01000100 00780446` / `000fd200 00040090` | **HEVC Decode** caps (`0x1407d3d20` `w2=2, w3=2`) |
| `+0x1E8..+0x1F7` | `+0x5450..+0x545F` | 16 B (`0x10`) | `01000100 00780406` / `000ef100 00060090` | **HEVC Encode** caps (`0x1407d3d20` `w2=2, w3=1`, `+0x5458` saved at `[adapter+0x1470]`) |
| `+0x1F8..+0x1FF` | `+0x5460..+0x5467` | 8 B | `0x00180005_00020202` | **HEVC Encode Ext Props** (`0x1407d4800` `w2=2`: tile/B-frame/ref limits, `max_bitrate` at `+0x8`, `max_profiles` at `+0xD/E`) |
| `+0x200..+0x207` | `+0x5468..+0x546F` | 8 B | `0x00000000_00000168` (`360`) | **HEVC Encode Ext Props tail** (`0x168`) |
| `+0x208..+0x22B` | `+0x5470..+0x5493` | 36 B | `+0x20c = 0`, rest zero | Extended H.264 (`+0x5484` via `w2=0x100` at `0x1407d283c`) / common decode extension slots |
| `+0x22C..+0x23B` | `+0x5494..+0x54A3` | 16 B (`0x10`) | `01000100 00780404` / `000fd200 00040090` | **VP9 Decode** caps (`0x1407d3d20` `w2=0x2000, w3=2`) |
| `+0x23C..+0x243` | `+0x54A4..+0x54AB` | 8 B | `0x00000003_0000000b` (low nibble `3`) | Common HFI format/session caps (`0x1407d4dc8` writes `+0x0..+0x14`: bitmask flags, tile sizes, UBWC flags) |
| `+0x244..+0x253` | `+0x54AC..+0x54BB` | 16 B | `+0x244/+0x24c = 0x00140000_00002000` | Buffer alignment / max session counts (`+0x54bc` = **VP9/Other Enc** `0x1407d3d20` `w2=0x2000, w3=1` starts at `+0x254`) |
| `+0x254..+0x263` | `+0x54BC..+0x54CB` | 16 B (`0x10`) | `01000100 00780404` / `000fd200 00040090` | **Codec Encode Ext / VP9 Enc** (`0x1407d2920`, `+0x54c4` saved at `[adapter+0x14dc]`) |
| `+0x264..+0x273` | `+0x54CC..+0x54DB` | 16 B (`0x10`) | `00230009_03050207` | **VP9 / AV1 Ext Caps** (`0x1407d4800` `w2=0x2000`) |
| `+0x274..+0x2E3` | `+0x54DC..+0x554B` | 112 B | `+0x278 = 0`, rest zeroed unless filled | `+0x54EC` (**Codec 0x1000 Dec** `0x1407d28a8`), `+0x54FC` (**Codec 0x4000 Dec / AV1 Dec** `0x1407d2888`), `+0x550C` (`0x1407d2958`), `+0x553C` (**AV1 Enc `0x8000` `w3=8`** `0x1407d2990` when `[vid+0x5880] & BIT(21)`), plus `VidLib2__QueryAdapterInfo` (`0x1407371c0`) |
| `+0x2E4..+0x2F3` | `+0x554C..+0x555B` | 16 B (`0x10`) | `01000100 00780404` / `000fd200 00040090` | **AV1 Decode** default block (`0x1407370f8`) |
| `+0x2F4..+0x313` | `+0x555C..+0x557B` | 32 B | `0` | Reserved / trailing codec extension fields (`+0x2f4, +0x2fc, +0x304, +0x30c` = 0) |
| `+0x314..+0x317` | `+0x557C..+0x557F` | 4 B | `0` | `videoTrailingZero` (`str wzr, [x20, #0x314]` at `0x1407370a0`; included in `0x178` memcpy) |

Notice how `libqcdx12arm64wslum.so` (`VenusVideoCaps::HwProcessCaps` at `0x331040`) directly consumes this exact block: it copies `0x178` bytes (`mov x2, #0x178`) from `DxAdapter+0x300` (`UMDRIVERPRIVATE+0x1A0`) and extracts the swapped `uint64_t` hardware family/chip-ID tag from `DxAdapter+0x4B8` (`rev64 v0.2s, v0.2s` stored at `VenusVideoCaps+0x1310`).

---

## 5A.4 KMD / UMD / MFT Escape & Private Data Protocol

### 5A.4.1 `DxgkDdiEscape` Video Routing (`qcdxkm8480.sys`)

In `DxgkDdiEscape` (`0x14073A7B0`, branch at `0x14073acac`):
- When `(escapeCode >> 28) == 1` (`0x1NXXXXXX`), KMD extracts **`engineIdx = (escapeCode >> 24) & 0xF`**.
- For `engineIdx < 8`, it dispatches to `*(adapter + 0x7B0 * engineIdx + 0x760)`:
  - Node `3` / `6` (`Video Engine 1/2`) -> `VedEscape` (`0x14006ee80`), which normalizes the upper byte (`bfi w20, w8, #0x18, #8`) to **`0x13`** and switches via the **10-entry jump/table at `0x140367bd0`**.
  - Node `7` (`Video Engine 3`, AV1E) -> `Ved2Av1eDeviceEscape` (`0x140813e10`), which normalizes to **`0x13`** and compares against the **7-entry table at `0x1408146e0..0x1408146f8`**.

| Escape Code (`N` = Node `0`/`3`/`6`/`7`) | KMD Handler (`qcdxkm8480.sys`) | Symbolic Name / Role | Payload Size & Observed Callers (`18.1`) |
|---|---|---|---|
| `0x1N001001` | `0x1407cf8f0` | `VedEscSetDbgInfo` | Debug/ETW trace mask setup |
| `0x1N001002` | `0x1407d0770` | `DX_VED_ESC_SET_TIME_STAMP_STORE` (`VedEscSetTimeStampStore`) | Registers shared timestamp memory via MDL (`MmMapLockedPages`) |
| `0x1N001003` | `0x1407d2280` | `DX_VED_ESC_ENC_GET_EXT_CAPS` (`VedEscEncGetExtCaps`) | **`0x228` B** — called by `qcvidencarm64xum.DLL` (`0x18001affc`), returns H.264/HEVC/AV1 encoder extended capabilities |
| `0x1N002001` | `0x140081740` | `DX_VED_ESC_SESSION_CREATE` (`VedEscSessionCreate`) | **`0xC0` B** (`cmp w27, #0xc0` at `0x1400817f4`) — creates HFI session, returns `sessionHandle` at `+0x30`/`+0x68` (called by `libqcdx12arm64wslum.so` `0x32b2f0`, `qcvidenc` `0x18001b894`, `qcdx11`, `qcdx12`) |
| `0x1N002002` | `0x140082ad0` | `DX_VED_ESC_SESSION_DESTROY` (`VedEscSessionDestroy`) | **`0xC0` B** — destroys HFI session & frees KMD session slot (`qcvidenc` `0x18001e52c`) |
| `0x1N002003` | `0x1407cb550` | `DX_VED_ESC_SESSION_SET_PROPERTY` (`VedEscSessionSetProperty`) | **`0x108` B** (e.g. `0x32b3e0` sets `0x1001` decode MB rate/dims; `qcvidenc` `0x18001bd2c` sets `0x4002`) |
| `0x1N002004` | `0x1407d1100` | `DX_VED_ESC_SESSION_GET_PROPERTY` | Queries session properties (`0x1001`, `0x2001`, `0x4001`, `0x4002`) |
| `0x1N002005` | `0x1407cf780` | `VedEscSessionSetDbgInfo` | Per-session debug configuration |
| `0x1N002006` | `0x1400837c0` | `DX_VED_ESC_SESSION_GET_NEXT_EVT` | **`0x308` B** — dequeues async HFI event/EOS/reconfig notifications (`qcvidenc` `0x18001738c`, `0x18002184c`) |
| `0x1N002007` | `0x1407d1ad0` | `DX_VED_ESC_SESSION_POWER_INDICATION` | **`0xC0` B** — runtime power/clock vote hint for session |
| `0x1000200F` / `0x1000000C` | — | Video memory/timestamp/session query in `qcdx12arm64xum.dll` (`0x18009775c`) | Used by D3D12 Video UMD alongside `0x1N002001..2003` |

Note that `0x1N001001..2007` use the **`qct_escape_header_t` header** (`0x10` bytes: `{ uint32_t magic /* 0x41443F10 / qct header */, uint32_t totalSize, uint32_t opType, uint32_t escapeId }` — verified in `InitEscapeHeader` at `0x180015b60` in `qcvidencarm64xum.DLL` and `0x32b36c` in `libqcdx12arm64wslum.so`).

### 5A.4.2 `qcvidencarm64xum.DLL` & the 6 Video Encode MFT DLLs

Inventory of closed-source video encode binaries in `qcdx8480/` (all already cataloged in `QCDX8480_181_DX_DML_WSL_VIDEO_DECOMP.md` §11–18):

1. **Encoder Core UMDs**:
   - `qcvidencarm64xum.DLL` (`213,808` B, ARM64X) & `qcvidencx86um.DLL` (`110,384` B, x86): export `DxVidCreateVideoEncoder` (`0x18001B730` `VenusEncodeDevice::HwInit`). Dynamically loaded (`LoadLibrary` + `GetProcAddress("DxVidCreateVideoEncoder")`) by `qcdx11arm64xum.dll` (`0x1807e2388`), `qcdx12arm64xum.dll`, and the 6 MFT DLLs. Communicates with KMD exclusively via `D3DKMTEscape` (`0x13001003`, `0x13002001..2006`) and `D3DKMTSubmitCommand` (`0xCCAABBEE` + `0xFADCAB02`) without needing `libgsluser.dll`.
2. **6 Media Foundation Transform (`IMFTransform`) MFT DLLs** (exporting `DllGetClassObject`, `DllCanUnloadNow`, `DllRegisterServer`, `DllUnregisterServer`):
   - **ARM64X**:
     - `qcvidencarm64xmftAV18480.DLL` (`1,128,752` B) — AV1 Encoder MFT (`CLSID {E7D1D3B2-...}`)
     - `qcvidencarm64xmfth2648480.DLL` (`1,128,744` B) — H.264 Encoder MFT
     - `qcvidencarm64xmfthevc8480.DLL` (`1,128,752` B) — HEVC Encoder MFT
   - **x86 (WOW64)**:
     - `qcvidencx86mftAV18480.DLL` (`512,304` B)
     - `qcvidencx86mfth2648480.DLL` (`512,304` B)
     - `qcvidencx86mfthevc8480.DLL` (`512,304` B)

### 5A.4.3 End-to-End H.264 / HEVC / AV1 / VP9 Decode & Encode Bring-Up Sequence

1. **Adapter Enumeration**: UMD (`qcdx11` / `qcdx12` / `libqcdx12arm64wslum.so` / `qcvidenc`) receives `UMDRIVERPRIVATE` (`0x730` B) -> parses engine slots `+0x0C..+0x18B`, `engineMask` `+0x198`, `videoAdapterInfo[376]` (`+0x1A0..+0x317`), and `featureFlags` (`+0x5AC` bits 19/20) -> calls `DxgkDdiGetNodeMetadata` for Nodes `3`, `6`, `7`.
2. **Decode Bring-Up (DXVA2 / D3D11 / D3D12 Video)**:
   - UMD opens a D3D11/D3D12 device/queue on Node `3` (`Video Engine 1`).
   - Calls `D3DKMTEscape(0x13002001)` (`SESSION_CREATE`, `0xC0` B) -> KMD creates Iris HFI session (`HFI_CMD_OPEN`), allocates `non_secure_cb` internal scratch (`DPB/colocated/bin`).
   - Calls `D3DKMTEscape(0x13002003)` (`SESSION_SET_PROPERTY`, `0x108` B, e.g., `0x1001` codec/profile/dims/bit-depth) -> KMD sends `HFI_CMD_PROPERTY` + `HFI_CMD_START`.
   - Per frame: UMD builds `0xCCAABBEE` (`0xFADCAB02`) command buffer referencing bitstream + output NV12/P010 allocation handles -> `D3DKMTSubmitCommand` -> KMD sends `HFI_CMD_BUFFER` (input + output) -> Iris decodes -> GIC INTID `206` ISR/DPC completes fence.
   - On close: `D3DKMTEscape(0x13002002)` (`SESSION_DESTROY`) -> `HFI_CMD_STOP` + `HFI_CMD_CLOSE`.
3. **Encode Bring-Up (MFT / D3D11 / D3D12 / `qcvidencarm64xum.DLL`)**:
   - MFT calls `DxVidCreateVideoEncoder` -> `VenusEncodeDevice::HwInit` (`0x18001b730`): queries `0x13001003` (`ENC_GET_EXT_CAPS`, `0x228` B), creates session via `0x13002001` (`0xC0` B), sets rate-control / GOP / UBWC properties via `0x13002003` (`0x4002`), and registers timestamp store (`0x13001002`).
   - Per frame: submits YUV/NV12/P010 input + bitstream output buffers via `D3DKMTSubmitCommand` (`0xCCAABBEE` + `0xFADCAB02`), and polls/waits for async HFI events via `0x13002006` (`GET_NEXT_EVT`, `0x308` B).

---

# Part 5B — WSL2 GPU Acceleration (`/dev/dxg`)

## 5B.1 KMD Virtualization, Cross-VM Handles, SysMem Aperture & `/dev/dxg` Bridge

### 5B.1.1 WDDM Paravirtualization Architecture (`vmbus` + `/dev/dxg`)

In WSL2, the Linux guest kernel (`dxgkrnl` module exposing `/dev/dxg`) does **not** talk directly to Adreno hardware registers. Instead:
- Linux user space (`libdxcore.so` + `libd3d12.so` + `libqcdx12arm64wslum.so`) opens `/dev/dxg` inside `libdxcore.so` (`D3DKMT*` ioctls) and forwards `D3DDDI` adapter/device/allocation/command callbacks into `libqcdx12arm64wslum.so`.
- `dxgkrnl.ko` in the WSL2 VM serializes `D3DKMT*` requests over VMBus to the Windows host `dxgkrnl.sys` worker process (`VirtualMachineWorkerProcess`), which invokes the host `qcdxkm8750.sys` WDDM DDIs on behalf of the Linux guest process (`VirtualMachineProcess`).

### 5B.1.2 `qcdxkm8480.sys` Virtual-Machine & Cross-Adapter DDIs vs `qcdxkm8750.sys` Gaps

Disassembly of `qcdxkm8480.sys` establishes the exact WDDM callbacks and capability bits required:

| Component | Exact Reference (`qcdxkm8480.sys`) | Current `qcdxkm8750.sys` Status & Required Implementation |
|---|---|---|
| **`DRIVER_INITIALIZATION_DATA` VM Slots** | `0x140016ae8` (`+0x418` = `DxgkDdiCreateProcess`), `0x140016c08` (`+0x568` = `DxgkDdiSetVirtualMachineData`) | `qcdx_miniport.c:1423-1425` explicitly fails `VirtualMachineProcess \|\| VirtualMachineWorkerProcess` with **`STATUS_NOT_SUPPORTED`**; `DxgkDdiSetVirtualMachineData` is unimplemented (`NULL`). |
| **`DxgkDdiCreateProcess`** (`0x140744c80`) | Allocates `0xB8` B (`'qcmK'`), copies `Flags` bits `0..4` (`EnableVmSharedMemory`, `VirtualMachineProcess`, `VirtualMachineWorkerProcess`), stores `hDxgkProcess`, `hDxgkSharedProcess`, and UTF-16 `ProcessName`. | **Must remove the VM rejection check**, copy VM flags (`VirtualMachineProcess` bit 2, `VirtualMachineWorkerProcess` bit 3), and track the host VM worker association + per-VM GPU VA space. |
| **`DxgkDdiSetVirtualMachineData`** (`0x140746210`) | Validates `Flags.VirtualMachineWorkerProcess` (bit 3, `"Received the handle to a non-Worker process"` at `0x1408e73da`), stores the 16-byte VM **`GUID`** at `+0x28` and **`SecureVirtualMachine`** (bit 0) at `+0x38`. | **Must implement `QcdxSetVirtualMachineData`** in `qcdx_miniport.c` and populate `DxgkDdiSetVirtualMachineData` in `DRIVER_INITIALIZATION_DATA`. |
| **WDDM Version & `DRIVERCAPS`** (`0x140737840..0x140737970`, `0x140738e04`) | `case 29` (`0x140738e04`): returns `0x2900` (WDDM 2.9) or `0x3200` (WDDM 3.2); `case 1` (`DXGKQAITYPE_DRIVERCAPS` `0x1407378c0`): sets `MemoryManagementCaps` bits `0..2` (`VirtualAddressingSupported`, `GpuMmuSupported`, `IoMmuSupported`), reads `CrossAdapterResourceLevel` (`0x1408e12f8`, default `2` = **Tier 2 CASO** -> sets `MiscCaps` bit 15 `0x8000` `CrossAdapterResourceSupportTier2` at `0x140737928`). | Update `QcdxQueryAdapterInfo` (`qcdx_adapter_info.c`) to advertise WDDM `2.9+` / `3.2`, `CrossAdapterResourceLevel = Tier2` (`0x8000`), and `SupportPerEngineTDR` / `GpuMmu` capability bits consistent with `qcdxkm8480`. |
| **Cross-VM Shared Handles & Guest/Host SysMem Aperture** | `0x1408c7778` (`"CrossAdapter Resource Flags:0x%x Pitch:%d"`): `DxgkDdiCreateAllocation` / `OpenAllocation` supports `Flags.CrossAdapter` & `DXGK_SEGMENTBANKPREFERENCE` in host SysMem (`Segment 1`), allowing `dxgkrnl` to map host shared pages (`CASO` / `D3DKMTCreateAllocation2`) into the WSL2 guest IPA via Hyper-V/VMBus GPA aperture while keeping GPU SMMU mappings backed by host physical pages in `qcdx_memory.c`. | Ensure `QcdxCreateAllocation` / `QcdxOpenAllocation` handle `CrossAdapter` flags (`64 KiB` / `256 B` pitch alignment checks), support `OpenAllocation` from a `VirtualMachineProcess` targeting handles created on the host (or vice versa via `hDxgkSharedProcess`), and map `SegmentId = 1` (CPU-visible SysMem) pages cleanly across guest/host boundaries. |

> **Important Security / Lifecycle Note**: When `VirtualMachineProcess` is true, GPU VA allocations and `0xCCAABBEE` command packets originate from the Linux guest UMD (`libqcdx12arm64wslum.so`), so `qcdx_scheduler.c` and `qcdx_memory.c` must still validate all patch locations, allocation handles, and escape buffer lengths against the `virtual_machine_worker_process` quota and SMMU context bank.

---

## 5B.2 WSL2 User-Mode Stack & `qcdxkm8750.inf` Registry Design

### 5B.2.1 `libqcdx12arm64wslum.so` & `qcgpuarm64compilercore.so` ABI Inspection

Direct `elftools` + `capstone` inspection of `/home/night/AI/Codex/WOA/xiaomi15-woa/reference/Qualcomm_Adreno_DriVer/qcdx8480/` confirms:

1. **`libqcdx12arm64wslum.so`** (`9,180,656` B, ELF64 AArch64 shared object):
   - **`DT_NEEDED`**: only standard glibc/libstdc++ (`libstdc++.so.6`, `libm.so.6`, `libgcc_s.so.1`, `libc.so.6`, `ld-linux-aarch64.so.1`); **zero dependency** on `libd3d12.so` or direct `/dev/dxg` open.
   - **Exports (`12,750` `.dynsym` entries)**: **`OpenAdapter12`** (`0x1bfd60`, calls `0x1a8df0` then tail-branches to `0x1aaa70`) and **`D3D12OpenCompilerDDI`** (`0x1bfd90`, tail-branches to `0x1ab880`).
   - **DDI Handshake**: `DdiGetSupportedVersions` (`0x1bfdb0`) negotiates D3D12 DDI interface versions; `DdiGetCaps` (`0x1c1820`) exposes D3D12 feature tiers; `QueryAdapterInfo` (`0x1c10e0`) parses `UMDRIVERPRIVATE` (`0x730` B) including `videoAdapterInfo` (`+0x1A0..+0x317` via `VenusVideoCaps::HwProcessCaps` at `0x331040`).
   - **Compiler Dynamic Load**: `DxAdapter::LoadCompilerDll` (`0x1c0ca0`) -> `Win32LoadLibraryWithAsicIdFromCurrDir` (`0x2d38b0`) resolves the directory containing `libqcdx12arm64wslum.so` via `dladdr()`, constructs `"<dir>/qcgpuarm64compilercore.so"` (fallback `qcdxarm64compiler.so`), calls `dlopen(..., 258)` (`RTLD_NOW | RTLD_LOCAL`), and resolves **`QCCGetLLVMVersion`** and **`LoadQCC`** (expecting interface version **`5`**, struct size **`0x30`**).
2. **`qcgpuarm64compilercore.so`** (`89,183,856` B, ELF64 AArch64 shared object, `DT_SONAME: liba4xcompiler.so`):
   - **`QCCGetLLVMVersion`** (`0x2b316c`) returns **`0x1F` (`31`)**, embedded compiler string **`E031.52.13.01`**.
   - **`LoadQCC`** (`0x2b30b4`) exports the `v5` compiler entry table consumed by `libqcdx12arm64wslum.so`.

### 5B.2.2 Chip-ID Verification (`0x70D500` vs `0x70D600` vs `0x44050001`)

Disassembly of `libqcdx12arm64wslum.so` (`0x27a100..0x27aa20`) and `qcgpuarm64compilercore.so` (`0x23060ec`, `0x2386070..0x23862b8`) reveals:
- **`libqcdx12arm64wslum.so`**:
  - `0x27a168..0x27a174` (`sub w1, w19, #0x70d, lsl #12; sub w1, w1, #0x500; cmp w1, #1`) explicitly accepts **`0x70D500`** and **`0x70D501`** (`A8x` family).
  - `0x27a2f0` accepts `0x70D500..0x70D502`; `0x27a1b4` accepts `0x70D530`/`0x70D540`.
  - `0x27a8fc..0x27a908` & `0x27a280..0x27a2a0` also accept `0xD500000A`, `0xD5000014`, `0xD501000A`, and **`0x70D600`**, `0x70D700`, `0x850100..0x850200` (`A830` / `SM8750`).
- **`qcgpuarm64compilercore.so`**:
  - `0x23060ec` / `0x23060fc` explicitly support **`0x44050001`** (`SM8750` `0x44050000` family) across its 146-entry chip table (`0x2386070..0x23862b8`).
- **Implication for `qcdxkm8750.sys`**: Because `qcdxkm8750.sys` already defaults `ChipId = 0x70D600` (and `0x44050001` as hardware revision / `gsl_chipid`), **zero binary patching or `.so` shim is required** for `libqcdx12arm64wslum.so` / `qcgpuarm64compilercore.so` chip-ID acceptance if the user stages Qualcomm's `.so` pair alongside `qcdxkm8750`.
- **Clean-Room Open-Source `.so` Proxy Design (if closed-source `.so` cannot be redistributed)**:
  If an open-source WSL2 bring-up or Mesa/D3D12 shim is desired instead of user-staged Qualcomm `.so` files, a lightweight AArch64 ELF `libqcdx12arm64wslum.so` (or `Mesa Dozen` / Adreno Freedreno `a8xx` D3D12 UMD) only needs to export **`OpenAdapter12`** and **`D3D12OpenCompilerDDI`** matching the `D3D12DDIARG_OPENADAPTER` table, and translate `QueryAdapterInfo` (`UMDRIVERPRIVATE` `0x730` B) + `D3DDDI` command buffers into `0xCCAABBEE` TLV packets submitted via `libdxcore.so` callbacks (`pfnSubmitCommandCb`). A `.so` proxy wrapping Qualcomm's `qcgpuarm64compilercore.so` would wrap `QCCGetLLVMVersion() -> 31` (`0x1F`) and `LoadQCC(v5, 0x30)` if chip-ID override in `pContext->chipId` were ever required for an alternate SKU.

### 5B.2.3 `qcdxkm8750.inf` `UserModeDriverNameWsl` Registry Design & Validation Rules

In `qcdx8480.inf:505`:
```inf
HKR,, UserModeDriverNameWsl, %REG_MULTI_SZ%, %13%\libqcdx12arm64wslum.so
```
Windows `dxgkrnl` reads `UserModeDriverNameWsl` from the adapter software key (`HKR`) and projects the path inside `%SystemRoot%\System32\DriverStore\FileRepository\...` into WSL2 at `/usr/lib/wsl/drivers/<package>/libqcdx12arm64wslum.so`, which Linux `libdxcore.so` passes to `dlopen()`, triggering `dladdr()` -> `dlopen("<same dir>/qcgpuarm64compilercore.so", 258)`.

**Compliance with `tools/check_qcdxkm8750.py`**:
- `tools/check_qcdxkm8750.py:354-360` enforces:
  1. No `.dll` or `.exe` files (and no `"qcdx8750"`) inside `--artifact <artifact_dir>`.
  2. `qcdxkm8750.inf` non-comment lines must NOT match `re.search(r"\.(dll|exe)\b", inf_text, re.IGNORECASE)`.
- Therefore:
  - Adding `HKR,, UserModeDriverNameWsl, %REG_MULTI_SZ%, %13%\libqcdx12arm64wslum.so` in `qcdxkm8750.inf` does **not** violate the `\.(dll|exe)\b` INF regex check (`.so` is valid).
  - However, because `libqcdx12arm64wslum.so` and `qcgpuarm64compilercore.so` are closed-source Qualcomm binaries (not open-source build outputs), they must be staged via **separate user/external WSL2 driver-store overlay or open-source `.so` build**, never checked into `xiaomi15-woa-qcom-adreno` or `tools/check_qcdxkm8750.py`'s clean-room `build.json` artifact set unless built from open source.

---

## Verification Evidence Index (All Offline Disassembly & Inspection)

- `qcdxkm8480.sys`:
  - `DxgkDdiQueryAdapterInfo`: `0x140736bc0` (`UMDRIVERPRIVATE` `0x730` B, jump table `0x14073921c`, hardcoded `videoAdapterInfo` defaults `0x140737094..0x140737168`, literal pool `0x1407392b8..0x14073936c`, `DRIVERCAPS` `CrossAdapterResourceLevel` `0x1407378c0..0x140737970`, WDDM version `case 29` `0x140738e04`).
  - `sub_14007b148`, `sub_14007b450` (`0x14007b450`), `sub_14007b5d0` (`0x14007b5d0`), `0x1407d2688..0x1407d31f0` + `0x1407d3d20` / `0x1407d4800` / `0x1407d4dc8` (populates `*(vid+8)+0x5408`).
  - `DxgkDdiGetNodeMetadata`: `0x140743070` (`0x1402d5aa0` 8-entry table, stride `0x44`).
  - `Configuring HFI Interface Queues`: `0x1407fa5f0..0x1407faa34`; `VedInitVideoCore`: `0x1407db600..0x1407dc200`; `Ved2Av1eHwlStart` (`0x1409447b0`); `Ved2Av1eHwioInitVpu` (`0x140824810`).
  - `DxgkDdiEscape`: `0x14073a7b0` -> `VedEscape` (`0x14006ee80`, table `0x140367bd0`), `Ved2Av1eDeviceEscape` (`0x140813e10`, table `0x1408146e0`), `VedEscSessionCreate` (`0x140081740`).
  - `DRIVER_INITIALIZATION_DATA` VM entries: `0x140016ae8` -> `DxgkDdiCreateProcess` (`0x140744c80`); `0x140016c08` -> `DxgkDdiSetVirtualMachineData` (`0x140746210`).
- `qcvidencarm64xum.DLL`: `InitEscapeHeader` (`0x180015b60`), `VenusEncodeDevice::HwInit` (`0x18001b730`), callers at `0x18001738c` (`0x13002006`), `0x18001affc` (`0x13001003`), `0x18001b8c0` (`0x13002001`), `0x18001bd2c` (`0x13002003`), `0x18001e52c` (`0x13002002`).
- `qcdx11arm64xum.dll`: `DxVidCreateVideoEncoder` string @ `0x1807e2388`.
- `libqcdx12arm64wslum.so`: `OpenAdapter12` (`0x1bfd60`), `D3D12OpenCompilerDDI` (`0x1bfd90`), `DdiGetSupportedVersions` (`0x1bfdb0`), `DdiGetCaps` (`0x1c1820`), `LoadCompilerDll` (`0x1c0ca0`), `Win32LoadLibraryWithAsicIdFromCurrDir` (`0x2d38b0`), `Win32GetUserModeDriverPath` (`0x2d36e0`), `A8x` chip-ID checks (`0x27a168..0x27a908`), `VenusVideoCaps::HwProcessCaps` (`0x331040`), `HwInit` (`0x331080`), `VenusDecodeDevice::InitEngineDecodeSession` (`0x32b2f0`), `SubmitVideoCommand` (`0x32e500`).
- `qcgpuarm64compilercore.so`: `QCCGetLLVMVersion` (`0x2b316c` -> `0x1F`), `LoadQCC` (`0x2b30b4`), `0x44050001` checks (`0x23060ec`, `0x23060fc`).
- Device/Kernel References: `live.dts` (`qcom,vidc@aa00000`, `clock-controller@aaf0000`, `video_region@9c300000`), `videocc-sun.c`, `Dsdt.asl`, `smmu-validation.json`, `qcdx8480.inf`, `qcdxkm8750.inf`, `tools/check_qcdxkm8750.py`.
