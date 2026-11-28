# Xiaomi 15 (`dada` / SM8750-AB) Full Hardware ISP Bring-Up Handoff (`codex/dada-isp`)

This document summarizes the standalone `codex/dada-isp` branch (branched cleanly off `night/dada-fix` in both the root repo and `sources/woa-oneplus-ace5-pro`) for handing off **full Qualcomm Titan 980 hardware ISP** bring-up on Xiaomi 15 Windows 11 ARM64.

> **Policy Reminder**: Do **not** commit private device dumps, stock Android firmware binaries (`CAMERA_ICP*`, `evass*`, `com.qti.sensormodule.*`), device serials, or signing keys. Keep all collected blobs and build/sign outputs under git-ignored `artifacts/`.

---

## 1. Scope & File Inventory

### Submodule (`sources/woa-oneplus-ace5-pro`, branch `codex/dada-isp`)
- `src/dada-isp/` — ARM64 KMDF 1.33 function driver (`ROOT\DADAISP`, `\\.\DadaIsp`) & freestanding CLI collector:
  - `abi.h` — Public IOCTL ABI (`SNAPSHOT`, `BOOT_ICP`, `HFI_PING`, `SHUTDOWN_ICP`, `PROBE_SENSOR`).
  - `isp.h` — SM8750 camera/ISP MMIO, PAS IDs (`0x21`/`0x32`), 8 MiB carveouts (`0x9B300000`/`0x9BB00000`), CAMCC GDSC offsets.
  - `hfi_proto.h`, `hfi_proto.c` — Portable C17 core verified against stock `CAMERA_ICP.elf` / `CAMERA_ICP_1.elf` DWARF + SM8750 `hfi_reg.h`/`cam_icp_v2_dev.c`:
    - `HFI_QUEUE_TABLE_HEADER_TYPE` (`0x18` B), 64B-padded `HFI_QUEUE_HEADER_TYPE` (`0x03BC` B), 4-slot `qtbl_size = 0xF08`.
    - 2 MiB non-overlapping HFI layout: `1.5 MiB FWUNCACHED` (`QTBL`, `SFR`, `16 KiB CMD`, `16 KiB MSG`, `100 KiB DBG`, `1 MiB SEC_HEAP`) + `512 KiB SHARED`.
    - ELF32 Xtensa LX7 MDT/segment validator & CCI 16-bit read word-stream encoder.
  - `icp_pas.c` — `PASSIVE_LEVEL` Dual-ICP PAS loader (`QCOM_SCM_QUIRK_A6` + `WAITQ`), SM8750 Camera Top power/PLL0/CAMCC RCG (`CamRcgRestore` safe teardown), RPMh BCM (`MM0/MM1/SH1/CN0/SH0/MC0`), `CAM_CRM (0x0ADCB000)`, `CPAS (0x0AC04000)`, `CAMNOC RT/NRT AXI`, `\Device\DadaTouchDiag` SMMU broker client, and Wide/Tele CCI sensor probes.
  - `driver.c`, `collector.c`, `dada_isp.inf` (`DriverVer = 26.11.28.6`), `README.md`.
  - `tests/dada_isp_test.c` — Host ASan/UBSan test suite (validates ABI, HFI ring wrap/full/empty, CCI encoding, and real stock `CAMERA_ICP.mdt` / `CAMERA_ICP_1.mdt` if staged locally).
- `src/dada-touch/` — Additive single-owner Apps SMMU broker extension (`DriverVer = 26.11.28.1`):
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
| **Wide** | `cam-sensor0` | Ofilm `OVX9100` (OV50H) | `CCI0 M1 (0x0AC7B000)` (`gpio115/116`) | `CSIPHY3 (0x0ADAF000)` | `0x10` (8b `0x20`) | `0x300A -> 0x5650` | C-PHY 3L |
| **Front** | `cam-sensor1` | Sunny `OV32B40` | `QUP I2C 0x00884000` | `CSIPHY4 (0x0ADB1000)` | `0x10` (8b `0x20`) | `0x300B -> 0x3242` | D-PHY 4L |
| **Ultra-Wide** | `cam-sensor2` | Sunny `S5KJN1` | `QUP I2C 0x00880000` | `CSIPHY2 (0x0ADAD000)` | `0x3D` (8b `0x7A`) | `0x0000 -> 0x38E1` | D-PHY 4L |
| **Tele 3x** | `cam-sensor3` | Sunny `S5KJN5` | `CCI1 M0 (0x0AC7C000)` (`gpio117/118`) | `CSIPHY1 (0x0ADAB000)` | `0x2D` (8b `0x5A`) | `0x0000 -> 0x38E5` | D-PHY 4L |

### Dual Hardware ICP Cores (`qcom,cam-icp_v2_1`)
| Core | CSR MMIO | PAS ID | Firmware | Carveout (in UEFI `Dada_Reserved_5`) | Downstream Engine |
| --- | --- | --- | --- | --- | --- |
| **ICP0** | `0x0AC06000` (`0x1000`) | `0x21` | `CAMERA_ICP.mdt/.b00..b20` (`CICP.FW.8.0-00002`) | `0x9B300000` (8 MiB) | `IPE0 (0x0AC42000)` + CDM |
| **ICP1** | `0x0AC16000` (`0x1000`) | `0x32` | `CAMERA_ICP_1.mdt/.b00..b20` (`CICP.FW.8.0-00002.2`) | `0x9BB00000` (8 MiB) | `OFE (0x0AC2A000)` + CDM |

- **ICP v2.1 IRQ/Doorbell live inside `icp_csr`** (`0x0AC06000` / `0x0AC16000`): `OB_IRQ_MASK=+0x200`, `OB_IRQ_CLEAR=+0x204`, `OB_IRQ_STATUS=+0x20C`, `OB_IRQ_CMD=+0x210`, **`HOST2ICPINT=+0x300`**, `PFAULT_INFO=+0x400`. **Do NOT access `0x0AC08000`/`0x0AC18000` from Apps CPU** (Xtensa-internal only; causes SError/XPU fault).
- **CAMCC (`0x0ADE0000`) verified offsets (`camcc-sm8750.c`)**:
  - `PLL0 = 0x0000` (`L=0x3E`, `ALPHA=0x8000`, `USER=0x8400` -> 1200 MHz VCO / 600 MHz even)
  - `titan_top_gdsc = 0x1134C`, `slow_ahb = 0x10100`, `fast_ahb = 0x100DC`
  - `CCI0 = 0x1126C/0x11284`, `CCI1 = 0x11288/0x112A0`
  - `ICP0 = 0x11214/0x1122C/0x11264`, `ICP1 = 0x1123C/0x11254/0x11268`
  - `CAMNOC RT/NRT AXI = 0x11300/0x11310` (must only be enabled after BCM + CRM)
  - **Mandatory Teardown Rule**: Every CAMCC RCG must be parked back onto its original XO source via `FORCE_ENABLE | UPDATE` poll (`CamRcgRestore`) **before** powering down `PLL0`.

---

## 3. On-Device Hardware Verification Status (Xiaomi 15 Windows 11 ARM64)

### Already Hardware-Verified (v1–v5)
1. **Driver & Carveouts**: `ROOT\DEVGEN\DADAISP` loads cleanly; `0x9B300000` (ICP0) and `0x9BB00000` (ICP1) confirmed excluded from Windows RAM (`carveoutReservedOk = 1`).
2. **SMMU Camera Broker (`dada_touch` `26.11.28.1`)**: Live-verified with touch healthy (`Status = OK`); `DADA_SMMU_CAMERA_IOCTL` successfully programmed all 6 camera SIDs (`smmuIcpRouteFound = 1`, `smmuIfeRouteFound = 1`).
3. **Tele 3x Sensor (`Sunny S5KJN5`, `CCI1 M0`, `0x2D`)**: Live-verified full power-up, MCLK3, reset, CCI1 readback **`observedChipId = 0x38E5` (`matched = 1`, `ntStatus = 0x00000000`)**, and clean power-down restore.
4. **SM8750 Titan 980 Subsystem**: Live-verified `titanTopGdsc = 0x04070000`, `cpasHwVersion = 0x00090800`, `crmVersion = 0x00020000`, `csid0Version = 0x30000006`, `cci0Version = 0x10070000`.
5. **Dual ICP0/ICP1 PAS & Live Xtensa Execution**:
   - Both `PAS 0x21` (11 segments, `564,116 B`) and `PAS 0x32` (11 segments, `315,740 B`) pass TrustZone `PAS_INIT_IMAGE`, `PAS_MEM_SETUP`, `PAS_AUTH_AND_RESET`, and `PAS_SHUTDOWN` (`scmStatus = 0x00000000`).
   - On v5 (with SMMU + BCM + CRM + CPAS + CAMNOC AXI active), Xtensa LX7 `CAMERA_ICP` firmware **executed live** and reported **`hfiVersion = 0x01000100`**, **`apiVersion = 0x03000016`**, **`pfaultInfo = 0x00000000`**!
   - v5 returned `icpInitResp = 2` (`ICP_INIT_RESP_FAILED`) because `SECONDARY_HEAP` (`+0x3C/+0x40`), `FWUNCACHED_REGION` (`+0x64/+0x68`), and `DEVICE_REGION` (`+0x6C/+0x70`) were zeroed.

### Ready to Test Next (`v6`, `DriverVer = 26.11.28.6` — compiled, signed, host-tested, awaiting on-device run)
- `v6` adds the 2 MiB non-overlapping `FWUNCACHED (1.5 MiB)` + `SHARED (512 KiB)` + `1 MiB SEC_HEAP` + `DEVICE (0x01F4A000/0x2000)` CSR configuration, matches 4-slot `struct hfi_qtbl` (`0xF08`) & `100 KiB` debug ring, and immediately runs `PAS_SHUTDOWN + IcpBusRelease` if `icpInitResp != 1` so Xtensa WDT0 can never bite.

---

## 4. Build, Test, Sign & Next-Step Roadmap

### Reproduce Offline Verification & Builds (Linux Host)
```bash
# 1. Host ASan/UBSan & collector tests
python3 tools/test-dada-isp-collector.py
python3 tools/test-dada-touch.py --output artifacts/dada-touch-host-tests-check
python3 tools/test-dada-isp.py --output artifacts/dada-isp-host-tests-check

# 2. Build & local test-sign ARM64 packages (supply local WDK kit path)
KIT="/mnt/c/Users/TUSB/Documents/ChatGPT/woa win11适配/environment/windows-driver-kit/wdk/c"
python3 tools/build-dada-touch.py --kit "$KIT" --output artifacts/dada-touch-build-cam
python3 tools/sign-dada-touch.py --build artifacts/dada-touch-build-cam --output artifacts/dada-touch-signed-cam
python3 tools/build-dada-isp.py --kit "$KIT" --output artifacts/dada-isp-build-v6
python3 tools/sign-dada-isp.py --build artifacts/dada-isp-build-v6 --output artifacts/dada-isp-signed-v6
```

### Immediate On-Device Next Steps (Xiaomi 15 Windows 11 ARM64)
1. **Verify `v6` Dual ICP HFI Handshake & Ping**:
   - Stage stock `CAMERA_ICP.mdt/.b*` and `CAMERA_ICP_1.mdt/.b*` into `C:\ProgramData\Dada\Isp\firmware\` (collected via `tools/collect-dada-isp-android.py`).
   - Install `dada-isp-signed-v6` via `install-isp.ps1`.
   - Run `dada_isp_collector.exe boot-icp 0`, `ping 0`, `shutdown 0`, then `boot-icp 1`, `ping 1`, `shutdown 1`.
   - Target: `icpInitResp = 0x00000001`, `pingReplyType = 0x02000004`, `echoClientData = 0x4441444149535031`.
   - If `icpInitResp` is still `2`, dump `sfr_buf->msg` (`base + 0x1004`, populated by `SendSfrMessage()` in `CAMERA_ICP.elf`) and verify `IO_REGION` (`+0x54/+0x58`, `0xF1600000`) / `global_sync` (`0x82600000`) requirements.
2. **Resolve Wide `OVX9100` (`CCI0 M1`) NACK (`0x20000000`)**:
   - Both `0x10` and `0x36` NACKed on `CCI0 M1`. Audit `ldoi1` (`pm_v8i_l1`, 1.2V VDIG) parent rail (`smpi*`) and verify `gpio127` (`wide_avdd`) + `gpio6` (`rst1`) voltage/readback under TLMM.
3. **Full Hardware ISP Pipeline**:
   - Once Dual ICP HFI `SYS_INIT`/`SYS_PING` + `IPEBPS_CREATE_HANDLE` (`0x01010008`) pass, bring up `CSIPHY` + `CSID` + `MC_TFE` -> `IPE0/OFE` + `RT-CDM` (`qcom-cam` already provides SM8750 CSIPHY/CSID/TFE/CDM reference code), and expose frames via a Windows AVStream / Frame Server virtual camera driver.
