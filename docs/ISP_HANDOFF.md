# Xiaomi 15 (`dada` / SM8750-AB) Full Hardware ISP Bring-Up Handoff (`codex/dada-isp`)

This document summarizes the standalone `codex/dada-isp` branch (branched cleanly off `night/dada-fix` in both the root repo and `sources/woa-oneplus-ace5-pro`) for handing off **full Qualcomm Titan 980 hardware ISP** bring-up on Xiaomi 15 Windows 11 ARM64.

> **Policy Reminder**: Do **not** commit private device dumps, stock Android firmware binaries (`CAMERA_ICP*`, `evass*`, `com.qti.sensormodule.*`), device serials, or signing keys. Keep all collected blobs and build/sign outputs under git-ignored `artifacts/`.

---

## 1. Scope & File Inventory

### Submodule (`sources/woa-oneplus-ace5-pro`, branch `codex/dada-isp`)
- `src/dada-isp/` — ARM64 KMDF 1.33 function driver (`ROOT\DADAISP`, `Class=Camera`, `\\.\DadaIsp`, `DriverVer = 26.11.29.18`) & freestanding CLI collector:
  - `abi.h` (`ABI = 3`) — Public IOCTL ABI (`SNAPSHOT`, `BOOT_ICP`, `HFI_PING`, `SHUTDOWN_ICP`, `PROBE_SENSOR`, `CREATE_HANDLE`) + 512-byte live Xtensa `DBG_Q` / SFR diagnostic tail (`SfrMessage[512]`).
  - `isp.h` — SM8750 camera/ISP MMIO, PAS IDs (`0x21`/`0x32`), 8 MiB carveouts (`0x9B300000`/`0x9BB00000`), CAMCC GDSC offsets.
  - `hfi_proto.h`, `hfi_proto.c` — Portable C17 core verified against stock `CAMERA_ICP.elf` / `CAMERA_ICP_1.elf` DWARF + live ICP0/ICP1 hardware:
    - `HFI_QUEUE_TABLE_HEADER_TYPE` (`0x18` B), 64B-padded `HFI_QUEUE_HEADER_TYPE` (`0x03BC` B), 4-slot `qtbl_size = 0xF08`.
    - **4 strictly non-overlapping Xtensa LX7 MPU regions** inside 2 MiB `<4 GiB` `MmNonCached` contiguous memory (required by `vSYS_MemMap` / `xthal_mpu_set_region_attribute`):
      - `[0x000000 .. 0x040000)` (`256 KiB`): `FWUNCACHED` (`+0x64/+0x68`: `QTBL`, `SFR`, `16 KiB CMD`, `16 KiB MSG`, `100 KiB DBG`)
      - `[0x040000 .. 0x140000)` (`1 MiB`): `SEC_HEAP / UNCACHED_MEM` (`+0x3C/+0x40`)
      - `[0x140000 .. 0x1F0000)` (`704 KiB`): `SHARED_MEM` (`+0x30/+0x34`)
      - `[0x1F0000 .. 0x200000)` (`64 KiB`): `QDSS` (`+0x4C/+0x50`)
    - Verified Domain-0 ICP System HFI opcodes: `SYS_INIT = 0x00010001`, `SYS_PING = 0x00010005`, `SYS_RESET = 0x00010006`; replies `SYS_INIT_DONE = 0x00020001`, `SYS_PING_ACK = 0x00020006`, `SYS_RESET_ACK = 0x00020007`.
    - ELF32 Xtensa LX7 MDT/segment validator & CCI 16-bit read word-stream encoder.
  - `icp_pas.c` — `PASSIVE_LEVEL` Dual-ICP PAS loader (`QCOM_SCM_QUIRK_A6` + `WAITQ`), SM8750 Camera Top power/PLL0/CAMCC RCG (`CamRcgRestore` safe teardown), cold-boot clock-gate guard (`GCC_CAMERA_AHB_CBCR 0x00126004` bit 31 check before touching `CAMCC`), RPMh BCM (`MM0/MM1/SH1/CN0/SH0/MC0`), `CAM_CRM (0x0ADCB000)`, `CPAS (0x0AC04000)`, `CAMNOC RT/NRT AXI`, `\Device\DadaTouchDiag` SMMU broker client, live `DBG_Q` tail capture, and Wide/Tele CCI sensor probes.
  - `driver.c` (`__declspec(safebuffers)`, explicit Buffered IO, explicit `SY`/`BA` SDDL, `WdfSynchronizationScopeNone`), `collector.c`, `dada_isp.inf` (non-`BootCritical` `Class=Camera`, `26.11.29.18`), `README.md`.
  - `tests/dada_isp_test.c` — Host ASan/UBSan test suite (validates ABI, Domain-0 HFI opcodes, 4 non-overlapping MPU regions, HFI ring wrap/full/empty, CCI encoding, and real stock `CAMERA_ICP.mdt` / `CAMERA_ICP_1.mdt` if staged locally).
- `src/dada-touch/` — Additive single-owner Apps SMMU broker extension (`DriverVer = 26.11.29.3`, clean `night/dada-fix` base with NO `PoRegisterPowerSettingCallback`):
  - `drv/smmu_broker.h`, `drv/smmu_broker.c`, `drv/driver.c`, `tests/smmu_broker_test.c`, `dada_touch.inf`:
    - Added `DADA_SMMU_CAMERA_IOCTL` (`0x00222014u`) routing the 6 fixed Xiaomi 15 camera SIDs (`0x80001820`, `0x80C01800`, `0x80001980`, `0x80001C00`, `0x80001860`, `0x800018A0`) to the existing identity/bypass context bank with conflict detection, idempotence, and partial-write rollback.

### Root Repo (`xiaomi15-woa`, branch `codex/dada-isp`)
- `tools/collect-dada-isp-android.py` & `tools/test-dada-isp-collector.py` — Read-only Android baseline extractor (CLI `adb` or TCP `127.0.0.1:5037`) + mock-ADB unit test.
- `tools/parse-dada-sensormodule.py` — Qualcomm `QTI Chromatix Header / Parameter Parser V5.2.1` decoder for `com.qti.sensormodule.*.bin`.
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

### Live Hardware-Verified (`dada_isp` `26.11.29.18` + `dada_touch` `26.11.29.3`)
1. **Boot Hang Root-Cause Fixed & Cold-Boot Verified**:
   - Reproduced and fixed the cold-boot SoC freeze caused by reading unclocked `CAMCC (0x0ADE0000)` in `DadaIspFillSnapshot` when `GCC_CAMERA_AHB_CBCR (0x00126004)` `CLK_OFF` (bit 31) was set; also hardened `dada_isp.inf` from `BootCritical Class=System` to non-`BootCritical Class=Camera`, added `__declspec(safebuffers)` + explicit Buffered IO + SDDL, and kept `dada_touch` `26.11.29.3` free of `PoRegisterPowerSettingCallback`.
   - Verified clean cold boots (`2026-11-29 17:50:03` on v8, `2026-11-29 19:16:00` on v14, `0` `Kernel-Power 41`, `0` BugCheck): `ACPI\DAD3910\0` (`26.11.29.3`, `Status = OK`) and `ROOT\DEVGEN\DADAISP` (`Class = Camera`, `Status = OK`), cold-boot `snapshot` returns cleanly (`titanTopGdsc = 0x00000000`), and cold-boot `boot-icp both -> ping 0/1 -> shutdown both` passes immediately.
2. **SMMU Camera Broker (`dada_touch` `26.11.29.3`, `oem21.inf`)**:
   - Live-verified with touch healthy (`Status = OK`); `DADA_SMMU_CAMERA_IOCTL` programmed all 6 camera SIDs (`smmuIcpRouteFound = 1`, `smmuIfeRouteFound = 1`).
3. **Full Dual-Core Hardware ISP (`ICP0` + `ICP1`) + Sub-Engines (`IPE0` + `OFE`) Bring-Up (`v15`/`v16`)**:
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
   - Live-verified while TopPower active: `titanTopGdsc = 0x04070000`, `ipe0Gdsc = 0x04070000`, `ofeGdsc = 0x04070000`, `cpasHwVersion = 0x00090800`, `crmVersion = 0x00020000`, `csid0Version = 0x30000006`, `cci0Version = 0x10070000`.
5. **BOTH Rear CCI Sensors Live-Verified (`Wide OVX9100` + `Tele 3x S5KJN5`)**:
   - **Wide Main (`Ofilm/Sunny OVX9100`, `CCI0 M1`, `0x10`)**: Live-verified full power-up (`bobb2` + `ldob2` + `gpio127 VANA` + `ldob10` + `smpi7 1.3V` + `ldoi1 1.2V` + `MCLK1` + `gpio6 RESET1` with `SM8750 BIT(11) EGPIO_PRESENT -> BIT(12) EGPIO_ENABLE` claim), CCI0 M1 readback **`observedChipId = 0x5650` (`matched = 1`, `cciIrq = 0x00001000`, `ntStatus = 0x00000000`)**, and clean restore!
   - **Tele 3x (`Sunny S5KJN5`, `CCI1 M0`, `0x2D`)**: Live-verified full power-up, MCLK3, reset, CCI1 M0 readback **`observedChipId = 0x38E5` (`matched = 1`, `cciIrq = 0x00000001`, `ntStatus = 0x00000000`)**, and clean restore!

---

## 4. Build, Test, Sign & Next-Step Roadmap

### Reproduce Offline Verification & Builds (Linux Host)
```bash
# 1. Host ASan/UBSan & collector tests
python3 tools/test-dada-isp-collector.py --output artifacts/dada-isp-collector-tests-check
python3 tools/test-dada-touch.py --output artifacts/dada-touch-host-tests-check
python3 tools/test-dada-isp.py --output artifacts/dada-isp-host-tests-check

# 2. Build & local test-sign ARM64 packages (supply local WDK kit path)
KIT="/mnt/c/Users/TUSB/Documents/ChatGPT/woa win11适配/environment/windows-driver-kit/wdk/c"
python3 tools/build-dada-touch.py --kit "$KIT" --output artifacts/dada-touch-build-cam
python3 tools/sign-dada-touch.py --build artifacts/dada-touch-build-cam --output artifacts/dada-touch-signed-cam
python3 tools/build-dada-isp.py --kit "$KIT" --output artifacts/dada-isp-build-v16
python3 tools/sign-dada-isp.py --build artifacts/dada-isp-build-v16 --output artifacts/dada-isp-signed-v16
```

### Next Hardware Bring-Up Steps (for Continuation)
1. **Real-Time Front-End RAW10 Capture (`CSIPHY3` + `CSID0` + `MC_TFE0`)**:
   - Program `OVX9100` Mode 1 (`4096×3072@30fps`, C-PHY 3L, 447 registers already decoded in `parsed-sensors.json`) over `CCI0 M1`, bring up `CSIPHY3 (0x0ADAF000)` + `CSID0 (0x0AD27000)` + `MC_TFE0 (0x0AC86000)` + `RT-CDM0` (leveraging `qcom-cam` SM8750 reference code) and capture live RAW10 frames to RAM.
2. **Hardware ISP Frame Processing (`CONFIG_IO` + `FRAME_PROCESS`) -> Windows Camera Frame Server**:
   - Feed `MC_TFE0` RAW10 frames into `ICP1/OFE` (`0x0401000A` `CONFIG_IO`/`FRAME_PROCESS` for Demosaic/ABF/HDR/3A) -> `ICP0/IPE0` (`0x0101000A` for ANR/LTM/ASF/NV12), and expose rendered frames via a Windows AVStream / Frame Server virtual camera driver.
