# Xiaomi 15 (`dada` / SM8750-AB) Full Hardware ISP Bring-Up Handoff (`codex/dada-isp`)

This document summarizes the standalone `codex/dada-isp` branch (branched cleanly off `night/dada-fix` in both the root repo and `sources/woa-oneplus-ace5-pro`) for handing off **full Qualcomm Titan 980 hardware ISP** bring-up on Xiaomi 15 Windows 11 ARM64.

> **Policy Reminder**: Do **not** commit private device dumps, stock Android firmware binaries (`CAMERA_ICP*`, `evass*`, `com.qti.sensormodule.*`), device serials, or signing keys. Keep all collected blobs and build/sign outputs under git-ignored `artifacts/`.

---

## 1. Scope & File Inventory

### Submodule (`sources/woa-oneplus-ace5-pro`, branch `codex/dada-isp`)
- `src/dada-isp/` — ARM64 KMDF 1.33 function driver (`ROOT\DADAISP`, `Class=Camera`, `\\.\DadaIsp`, `DriverVer = 26.12.06.30`) & freestanding CLI collector:
  - `abi.h` (`ABI = 3`) — Public IOCTL ABI (`SNAPSHOT`, `BOOT_ICP`, `HFI_PING`, `SHUTDOWN_ICP`, `PROBE_SENSOR`, `CREATE_HANDLE`, `CAPTURE_RAW`) + 512-byte live Xtensa `DBG_Q` / SFR diagnostic tail (`SfrMessage[512]`).
  - `isp.h` — SM8750 camera/ISP MMIO (`CSIPHY3 0x0ADAF000`, `CSID0 0x0AD27000`, `MC_TFE0 0x0AC86000`, `MNOC 0x01780000`, `ICP0/1`, `CCI0/1`), PAS IDs (`0x21`/`0x32`), 8 MiB carveouts (`0x9B300000`/`0x9BB00000`), CAMCC GDSC offsets (`titan_top`, `ipe0`, `ofe`, `tfe0`).
  - `hfi_proto.h`, `hfi_proto.c` — Portable C17 core verified against stock `CAMERA_ICP.elf` / `CAMERA_ICP_1.elf` DWARF + live ICP0/ICP1 hardware:
    - `HFI_QUEUE_TABLE_HEADER_TYPE` (`0x18` B), 64B-padded `HFI_QUEUE_HEADER_TYPE` (`0x03BC` B), 4-slot `qtbl_size = 0xF08`.
    - **4 strictly non-overlapping Xtensa LX7 MPU regions** inside 2 MiB `<4 GiB` `MmNonCached` contiguous memory (required by `vSYS_MemMap` / `xthal_mpu_set_region_attribute`):
      - `[0x000000 .. 0x040000)` (`256 KiB`): `FWUNCACHED` (`+0x64/+0x68`: `QTBL`, `SFR`, `16 KiB CMD`, `16 KiB MSG`, `100 KiB DBG`)
      - `[0x040000 .. 0x140000)` (`1 MiB`): `SEC_HEAP / UNCACHED_MEM` (`+0x3C/+0x40`)
      - `[0x140000 .. 0x1F0000)` (`704 KiB`): `SHARED_MEM` (`+0x30/+0x34`)
      - `[0x1F0000 .. 0x200000)` (`64 KiB`): `QDSS` (`+0x4C/+0x50`)
    - Verified Domain-0 ICP System HFI opcodes: `SYS_INIT = 0x00010001`, `SYS_PING = 0x00010005`, `SYS_RESET = 0x00010006`; replies `SYS_INIT_DONE = 0x00020001`, `SYS_PING_ACK = 0x00020006`, `SYS_RESET_ACK = 0x00020007`.
    - Verified Domain-1 (`IPE0`) & Domain-4 (`OFE`) session handle creation: `0x01010008 -> 0x01020008` and `0x04010008 -> 0x04020008` (`eHandleType`: `1=BPS, 2=RT, 3=NRT, 4=SRT`).
    - ELF32 Xtensa LX7 MDT/segment validator, CCI 16-bit read/write word-stream encoders (`DadaCciEncodeRead16`, `DadaCciEncodeWrite16x8`), and runtime `DSRG` (`0x47525344`) compact sensor register table format (`DADA_SENSOR_REG_BIN_HDR` / `DADA_SENSOR_REG_ENTRY`).
  - `icp_pas.c` — `PASSIVE_LEVEL` Dual-ICP PAS loader (`QCOM_SCM_QUIRK_A6` + `WAITQ`), SM8750 Camera Top power/PLL0/PLL1/PLL2/PLL3/CAMCC RCG (`CamRcgRestore` safe teardown), cold-boot clock-gate guard (`GCC_CAMERA_AHB_CBCR 0x00126004` bit 31 check before touching `CAMCC`), RPMh BCM (`MM0/MM1/SH1/CN0/SH0/MC0`), `CAM_CRM (0x0ADCB000)`, `CPAS (0x0AC04000)`, `CAMNOC RT/NRT AXI`, MNOC QoS, `\Device\DadaTouchDiag` SMMU broker client, live `DBG_Q` tail capture, Wide/Tele CCI sensor probes, and `DadaIspCaptureRaw` (`OVX9100 -> CSIPHY3 -> CSID0 -> MC_TFE0 WM23` with safe reverse-order teardown and `rx`/`frame`/`prime`/`qos`/`rate=`/`settle=` runtime switches).
  - `driver.c` (`__declspec(safebuffers)`, explicit Buffered IO, explicit `SY`/`BA` SDDL, `WdfSynchronizationScopeNone`), `collector.c`, `dada_isp.inf` (non-`BootCritical` `Class=Camera`, `26.12.06.30`), `README.md`.
  - `tests/dada_isp_test.c` — Host ASan/UBSan test suite (validates ABI, Domain-0/1/4 HFI opcodes, 4 non-overlapping MPU regions, HFI ring wrap/full/empty, CCI read/write encoding, `DSRG` binary header layout, and real stock `CAMERA_ICP.mdt` / `CAMERA_ICP_1.mdt` if staged locally).
- `src/dada-touch/` — Additive single-owner Apps SMMU broker extension (`DriverVer = 26.12.06.1`, clean `night/dada-fix` base with NO `PoRegisterPowerSettingCallback`):
  - `drv/smmu_broker.h`, `drv/smmu_broker.c`, `drv/driver.c`, `tests/smmu_broker_test.c`, `dada_touch.inf`:
    - Added `DADA_SMMU_CAMERA_IOCTL` (`0x00222014u`) routing the 6 fixed Xiaomi 15 camera SIDs (`0x80001820`, `0x80C01800`, `0x80001980`, `0x80001C00`, `0x80001860`, `0x800018A0`), plus `DADA_SMMU_SET_ROUTE_IOCTL` (`0x00222608u`) and `DADA_SMMU_STAGE1_IOCTL` (`0x0022260Cu`, `DsbConfigureStage1` configuring unused HLOS bank `CB63` with `CB_TCR2 = 0x00038071` and direct `S2CR` update while `SMR` remains valid so `hyp.bin` unjails nested Stage-1+Stage-2 translation). `dada-isp` targets `\Device\DadaSmmu` primary and falls back to `\Device\DadaTouchDiag`.

### Root Repo (`xiaomi15-woa`, branch `codex/dada-isp`)
- `tools/collect-dada-isp-android.py` & `tools/test-dada-isp-collector.py` — Read-only Android baseline extractor (CLI `adb` or TCP `127.0.0.1:5037`) + mock-ADB unit test.
- `tools/parse-dada-sensormodule.py` — Qualcomm `QTI Chromatix Header / Parameter Parser V5.2.1` decoder for `com.qti.sensormodule.*.bin`, including generic `initSettings` extraction (`p1+0x248`) and `--export-dsrg` exporter for staging local runtime sensor mode tables (never committed to git).
- `tools/test-dada-isp.py`, `tools/build-dada-isp.py`, `tools/sign-dada-isp.py` — Host ASan/UBSan test, native Linux LLVM ARM64 build, and `osslsigncode` test-sign + catalog verification pipeline.
- `tools/sign-dada-touch.py` — Added opt-in `--allow-dirty` and local `asn1crypto` wheel fallback.
- `tools/windows11/install-isp.ps1`, `read-isp.ps1`, `rollback-isp.ps1` — Windows 11 ARM64 installation, graduated probing, and clean rollback scripts.

---

## 2. Verified Xiaomi 15 (`dada`) Hardware Contract

### Active Physical Cameras (decoded from stock Android sensor modules & `live.dtb`)
| Role | DT Node | Module / Sensor | Control Bus | CSIPHY | 7-bit Addr | ID Reg -> Value | PHY |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Wide** | `cam-sensor0` | Ofilm/Sunny `OVX9100` (OV50H) | `CCI0 M1 (0x0AC7B000)` (`gpio115/116`) | `CSIPHY3 (0x0ADAF000)` | `0x10` (8b `0x20`) | `0x300A -> 0x5650` | C-PHY 3L |
| **Front** | `cam-sensor1` | Sunny `OV32B40` | `QUP I2C 0x00884000` | `CSIPHY4 (0x0ADB1000)` | `0x10` (8b `0x20`) | `0x300B -> 0x3242` | D-PHY 4L |
| **Ultra-Wide** | `cam-sensor2` | Sunny `S5KJN1` | `QUP I2C 0x00880000` | `CSIPHY2 (0x0ADAD000)` | `0x3D` (8b `0x7A`) | `0x0000 -> 0x38E1` | D-PHY 4L |
| **Tele 3x** | `cam-sensor3` | Sunny `S5KJN5` | `CCI1 M0 (0x0AC7C000)` (`gpio117/118`) | `CSIPHY1 (0x0ADAB000)` | `0x2D` (8b `0x5A`) | `0x0000 -> 0x38E5` | D-PHY 4L |

### Dual Hardware ICP Cores (`qcom,cam-icp_v2_1`)
| Core | CSR MMIO | PAS ID | Firmware | Carveout (in UEFI `Dada_Reserved_5`) | Downstream Engine |
| --- | --- | --- | --- | --- | --- |
| **ICP0** | `0x0AC06000` (`0x1000`) | `0x21` | `CAMERA_ICP.mdt/.b00..b20` (`CICP.FW.8.0-00002`) | `0x9B300000` (8 MiB) | `IPE0 (0x0AC42000)` + CDM |
| **ICP1** | `0x0AC16000` (`0x1000`) | `0x32` | `CAMERA_ICP_1.mdt/.b00..b20` (`CICP.FW.8.0-00002.2`) | `0x9BB00000` (8 MiB) | `OFE (0x0AC2A000)` + CDM |

- **Critical Cold-Boot Clock-Gate Rule**: On SM8750, **never read `CAMCC (0x0ADE0000)` unless `(Rd32(GCC, 0x26004) & 0x80000000u) == 0u`** (`GCC_CAMERA_AHB_CBCR` `CLK_OFF == 0`). Reading unclocked `CAMCC` on cold boot stalls the AHB/NOC bus and hangs the SoC. Fixed in `DadaIspFillSnapshot` (`v8+`).
- **ICP v2.1 IRQ/Doorbell live inside `icp_csr`** (`0x0AC06000` / `0x0AC16000`): `OB_IRQ_MASK=+0x200` (`0x14`), `OB_IRQ_CLEAR=+0x204`, `OB_IRQ_STATUS=+0x20C`, `OB_IRQ_CMD=+0x210` (`0x02`), **`HOST2ICPINT=+0x300`**, `PFAULT_INFO=+0x400`. **Do NOT access `0x0AC08000`/`0x0AC18000` from Apps CPU** (Xtensa-internal only; causes SError/XPU fault).
- **CAMCC (`0x0ADE0000`) verified offsets (`camcc-sm8750.c`)**:
  - `PLL0 = 0x0000` (`L=0x3E`, `ALPHA=0x8000`, `USER=0x8400` -> 1200 MHz VCO / 600 MHz even)
  - `titan_top_gdsc = 0x1134C`, `ipe0_gdsc = 0x1017C`, `ofe_gdsc = 0x100C8`, `slow_ahb = 0x10100`, `fast_ahb = 0x100DC`
  - `CCI0 = 0x1126C/0x11284`, `CCI1 = 0x11288/0x112A0`
  - `ICP0 = 0x11214/0x1122C/0x11264`, `ICP1 = 0x1123C/0x11254/0x11268`
  - `CAMNOC RT/NRT AXI = 0x11300/0x11310` (must only be enabled after BCM + CRM)
  - **Mandatory Teardown Rule**: Every CAMCC RCG must be parked back onto its original XO source via `FORCE_ENABLE | UPDATE` poll (`CamRcgRestore`) **before** powering down `PLL0`.

---

## 3. On-Device Hardware Verification Status (Xiaomi 15 Windows 11 ARM64)

### Live Hardware-Verified (`dada_isp` `26.11.29.18`–`26.11.29.20` + `dada_touch` `26.11.29.3`)
1. **Boot Hang Root-Cause Fixed & Cold-Boot Verified**:
   - Reproduced and fixed the cold-boot SoC freeze caused by reading unclocked `CAMCC (0x0ADE0000)` in `DadaIspFillSnapshot` when `GCC_CAMERA_AHB_CBCR (0x00126004)` `CLK_OFF` (bit 31) was set; also hardened `dada_isp.inf` from `BootCritical Class=System` to non-`BootCritical Class=Camera`, added `__declspec(safebuffers)` + explicit Buffered IO + SDDL, and kept `dada_touch` `26.11.29.3` free of `PoRegisterPowerSettingCallback`.
   - Verified clean cold boots (`2026-11-29 17:50:03` on v8, `2026-11-29 19:16:00` on v14, `0` `Kernel-Power 41`, `0` BugCheck): `ACPI\DAD3910\0` (`26.11.29.3`, `Status = OK`) and `ROOT\DEVGEN\DADAISP` (`Class = Camera`, `Status = OK`), cold-boot `snapshot` returns cleanly (`titanTopGdsc = 0x00000000`), and cold-boot `boot-icp both -> ping 0/1 -> shutdown both` passes immediately.
2. **SMMU Camera Broker (`dada_touch` `26.11.29.3`, `oem21.inf`)**:
   - Live-verified with touch healthy (`Status = OK`); `DADA_SMMU_CAMERA_IOCTL` programmed all 6 camera SIDs (`smmuIcpRouteFound = 1`, `smmuIfeRouteFound = 1`).
3. **Full Dual-Core Hardware ISP (`ICP0` + `ICP1`) + Sub-Engines (`IPE0` + `OFE`) Bring-Up (`v15`/`v16`/`v18`)**:
   - `PLL0 (600 MHz)` + `PLL1 (332.5 MHz)` + `PLL2 (338.8 MHz)`, `titanTopGdsc = 0x04070000`, `ipe0Gdsc = 0x04070000`, `ofeGdsc = 0x04070000`, and all 16 `IPE0` / `OFE` CAMCC branches brought up cleanly with reverse-order teardown.
   - **ICP0 (`PAS 0x21`, `CICP.FW.8.0-00002`, 11 segs / `564,116 B`)**:
     `booted = 1`, `ntStatus = 0x00000000`, `hfiVersion = 0x01000100`, `apiVersion = 0x03000016`, **`icpInitResp = 0x00000001`**, `pfaultInfo = 0x00000000`, `IpeBpsDomainCreate` passed (no `InitIpeModule failed`), `initDoneError = 0x00000000`, **`pingReplyType = 0x00020006` (`HFI_MSG_SYS_PING_ACK`)**, **`echoClientData = 0x4441444149535031`**.
   - **ICP1 (`PAS 0x32`, `CICP.FW.8.0-00002.2`, 11 segs / `315,740 B`)**:
     `booted = 1`, `ntStatus = 0x00000000`, `hfiVersion = 0x01000100`, `apiVersion = 0x03000016`, **`icpInitResp = 0x00000001`**, `pfaultInfo = 0x00000000`, `OfeDomainCreate` initialized with **zero errors**, `initDoneError = 0x00000000`, **`pingReplyType = 0x00020006` (`HFI_MSG_SYS_PING_ACK`)**, **`echoClientData = 0x4441444149535031`**.
   - **Dual-Core Concurrent (`boot-icp both`) & Clean Teardown (`shutdown both`)**: `overallStatus = 0x00000000` with zero watchdog resets or hangs.
   - **Domain-1 (`IPE0`) & Domain-4 (`OFE`) Hardware ISP Session Handles (`v18`, `create-handle`)**:
     - `ICP0` / `IPE0` (`0x01010008 -> 0x01020008`): `RT (type=2)` -> **`handle = 0x003af4c0`**, `NRT (type=3)` -> **`handle = 0x003b4190`** (`errorType = 0`, `echoUserArg1 = 0x4441444149504530`).
     - `ICP1` / `OFE` (`0x04010008 -> 0x04020008`): `RT (type=2)` -> **`handle = 0x003af450`**, `NRT (type=3)` -> **`handle = 0x003b97a0`** (`errorType = 0`, `echoUserArg1 = 0x444144414f464531`).
4. **SM8750 Titan 980 Subsystem**:
   - Live-verified while TopPower active: `titanTopGdsc = 0x04070000`, `ipe0Gdsc = 0x04070000`, `ofeGdsc = 0x04070000`, `cpasHwVersion = 0x00090800`, `crmVersion = 0x00020000`, `csid0Version = 0x30000006`, `tfe0Version = 0x10000000`, `cci0Version = 0x10070000`.
5. **BOTH Rear CCI Sensors Live-Verified (`Wide OVX9100` + `Tele 3x S5KJN5`)**:
   - **Wide Main (`Ofilm/Sunny OVX9100`, `CCI0 M1`, `0x10`)**: Live-verified full power-up (`bobb2` + `ldob2` + `gpio127 VANA` + `ldob10` + `smpi7 1.3V` + `ldoi1 1.2V` + `MCLK1` + `gpio6 RESET1` with `SM8750 BIT(11) EGPIO_PRESENT -> BIT(12) EGPIO_ENABLE` claim), CCI0 M1 readback **`observedChipId = 0x5650` (`matched = 1`, `cciIrq = 0x00001000`, `ntStatus = 0x00000000`)**, and clean restore!
   - **Tele 3x (`Sunny S5KJN5`, `CCI1 M0`, `0x2D`)**: Live-verified full power-up, MCLK3, reset, CCI1 M0 readback **`observedChipId = 0x38E5` (`matched = 1`, `cciIrq = 0x00000001`, `ntStatus = 0x00000000`)**, and clean restore!
6. **Live Real-Time Front-End MIPI C-PHY 3-Trio Streaming (`OVX9100 -> CSIPHY3 -> CSID0 -> MC_TFE0`, `v19`/`v20`)**:
   - Programmed all **1,689** `OVX9100` Mode 24 (`2560×1920@30fps` RAW10) registers (`1229 init + 447 mode24 + 13 streamOn`) over `CCI0 M1` (`sensorChipId = 0x5650`, `regsWritten = 1689`) from locally staged `C:\ProgramData\Dada\Isp\ovx9100_mode24.bin`.
   - Verified `CSIPHY3 (0x0ADAF000)` C-PHY 3-trio (`PhyRate17`, `2.265 Gsps × 2.28 = 5.164 Gbps/trio`) -> `CSID0/1/2` -> `MC_TFE0/1/2` WM23 live streaming (`2,402` packets/frame, `measuredSize = 0x07800c80` = `1920 × 3200 B`).
   - **Desktop Black-Screen Reboot Bug Fixed (`v52+`)**: Keeping shared `APPS_RSC DRV2` (`0x16520000`) ARC/BCM/`ldof1`/`ldog3` votes enabled on capture release (`restore_on_release = FALSE`) completely eliminated post-capture Windows desktop black-screen reboots.
   - **Live DDR Pixel Writeout (`CAM_HF_0` Verified) & `CAM_HF_1` (`IOVA[8]==1`) Root-Cause Bisection (`v25`–`v55` / `26.12.06.30`)**:
     - `CAM_HF_0` (`IOVA[8]==0`, even 256-byte blocks) writes valid OVX9100 RAW10 pixels (`even256NonZero > 0`) into DDR RAM across both `<4 GiB` and `>4 GiB` physical buffers, under both Identity Bypass (`CB0/CB1`) and nested Stage-1 LPAE (`CB63`, `CB_TCR2 = 0x00038071`, `IOVA = 0x0FF0000000`).
     - `CAM_HF_1` (`IOVA[8]==1`, odd 256-byte blocks) receives external AXI `BRESP = DECERR` (`CAMNOC_RT ERRLOG0_LOW = 0x00000114`, `err_code = 1` Address Decode Error, `BID = 0x29` on `TFE0` / `0x09` on `TFE2`).
     - **Apps SMMU (`0x15000000` TCU) 100% Ruled Out**: Live test with `SMMU_sCR0 = 0x00220400` (`GFRE=0, GFIE=0`) produced `sGFSR = 0`, `CB63_FSR = 0x00000400`, `smmuAnyFaultBank = 0xffffffff`, while `nocRtErrLog0 = 0x00000114` still fired immediately.
     - **Active Android Camera vs Windows Register-by-Register Diff Completed**: `GCC`, `CAMCC`, `CPAS`, `CAM_CRM` (`0x15c/0x1dc/0x1fc = 1`), `CRPMH`, `CAMNOC_RT` SBM (`SenseIn0 = 0x0000005b` on both Android and Windows!), `MNOC_CAM_HF` (`0x00..0x10`), and `CAM_HF_QTB` (`0x017D2000`: `[000]=0x003546eb, [c00]=0x3, [c08]=0x000f0f17, [410..c20]=0`) are 100% identical.
     - **Hardware Safety Rules**: Never sweep unimplemented MMIO offsets (`0..0x1000`); access `QTB500` (`0x017D0000..0x017D2FFF`) `0x410..0xC20` strictly via 64-bit `READ_REGISTER_ULONG64` while `gcc_hlos1_vote_mmnoc_mmu_qtb_hf01_clk/gds` + `gcc_camera_hf_axi_clk` are enabled; only read `CAMNOC_RT` (`0x0AD90000..0x0AD91FFF`, `0x0AD94000..0x0AD97FFF` RO) while `cpasRtStatus & 1`; never touch `0x01FD9000`, `0x15000074`, `0x01780000..0x01781FFF`, `0x017B1000`, `0x0AD92000..0x0AD93FFF`, `0x0AD98000+`, or `0x24138000`.

---

## 4. Build, Test, Sign & Next-Step Roadmap

### Reproduce Offline Verification & Builds (Linux Host)
```bash
# 1. Host ASan/UBSan & collector tests
python3 tools/test-dada-isp-collector.py --output artifacts/dada-isp-collector-tests-check
python3 tools/test-dada-touch.py --output artifacts/dada-touch-host-tests-check
python3 tools/test-dada-isp.py --output artifacts/dada-isp-host-tests-check

# 2. Export local OVX9100 Mode 24 DSRG register table (from your own phone's sensormodule dump; never commit!)
python3 tools/parse-dada-sensormodule.py <path-to>/com.qti.sensormodule.dada_ofilm_ovx9100_wide_i.bin \
  --export-mode-regs 24 --export-dsrg artifacts/dada-isp-capture/ovx9100_mode24.bin

# 3. Build & local test-sign ARM64 packages (supply local WDK kit path)
KIT="/mnt/c/Users/TUSB/Documents/ChatGPT/woa win11适配/environment/windows-driver-kit/wdk/c"
python3 tools/build-dada-touch.py --kit "$KIT" --output artifacts/dada-touch-build-cam
python3 tools/sign-dada-touch.py --build artifacts/dada-touch-build-cam --output artifacts/dada-touch-signed-cam
python3 tools/build-dada-isp.py --kit "$KIT" --output artifacts/dada-isp-build-v30
python3 tools/sign-dada-isp.py --build artifacts/dada-isp-build-v30 --output artifacts/dada-isp-signed-v30
```

### Next Hardware Bring-Up Steps (for Continuation)
1. **Run `MMSS_NOC` Error Logger Discriminator (`mnocerr` + `gemread`, `26.12.06.30`) & Fix `CAM_HF_1` Odd 256-Byte Writeout**:
   - Install `dada_isp` `26.12.06.30` on `DADA-WOA` and run `dada_isp_collector.exe capture-raw frame prime s1pt nocread gemread mnocerr`.
   - Inspect `mnocErrRegs` (`0x01782000` RO: QNoC4 `ERL` `0x00,0x04,0x08,0x10,0x20..0x3C` + `SBM` `0x200..0x248` + `0x01784008,0x01784088`), `mnocHf0Ext`/`mnocHf1Ext` (`0x017A9000`/`0x017AA000` `0x18..0x48`), and `gemHf0Regs`/`gemHf1Regs`/`gemHf0Ext`/`gemHf1Ext` (`0x24133000`/`0x241B3000` `0x00..0x48`) to isolate whether `DECERR` originates downstream in `MMSS_NOC`/`GEM_NOC` (`ERRVLD != 0`) or at `CAM_HF_QTB` Port 1 (`ERRVLD == 0`).
   - Once `ntStatus = 0x00000000`, `tfeBusIrq = 0x00010000`, `nocRtErrVld = 0`, and both `even256NonZero > 0` and `odd256NonZero > 0` across all `6,144,000 B`, pull `C:\ProgramData\Dada\Isp\capture_raw10.bin`, verify pixel continuity across `[255..256]` 256-byte boundaries, save a Bayer RGGB PNG preview in git-ignored `artifacts/`, and strip temporary diagnostic switches so bare `dada_isp_collector.exe capture-raw` works with zero arguments.
2. **Hardware ISP Frame Processing (`CONFIG_IO` + `FRAME_PROCESS`) -> Windows Camera Frame Server**:
   - Feed `MC_TFE0` RAW10 frames into `ICP1/OFE` (`0x0401000A` `CONFIG_IO`/`FRAME_PROCESS` for Demosaic/ABF/HDR/3A) -> `ICP0/IPE0` (`0x0101000A` for ANR/LTM/ASF/NV12), and expose rendered frames via a Windows AVStream / Frame Server virtual camera driver.
