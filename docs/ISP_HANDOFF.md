# Xiaomi 15 (`dada` / SM8750-AB) Full Hardware ISP Bring-Up Handoff (`codex/dada-isp`)

This document summarizes the standalone `codex/dada-isp` checkpoint (branched off `night/dada-fix` in both the root repo and `sources/woa-oneplus-ace5-pro`, updated through **`m4r32`**) for **full Qualcomm Titan 980 hardware ISP, standalone SMMU broker, 4-lens CSI/CCI capture, and Windows AVStream camera bring-up** on Xiaomi 15 Windows 11 ARM64.

> **Policy Reminder**: Do **not** commit private device dumps, stock Android firmware binaries (`CAMERA_ICP*`, `evass*`, `com.qti.sensormodule.*`), device serials, or signing keys. Keep all collected blobs and build/sign outputs under git-ignored `artifacts/`.

---

## 1. Scope & File Inventory

### Submodule (`sources/woa-oneplus-ace5-pro`, branch `codex/dada-isp`)
- `src/dada-isp/` — ARM64 KMDF 1.33 function driver (`ROOT\DEVGEN\DADAISP`, `Class=Camera`, `\\.\DadaIsp`, `dada_isp.inf` `DriverVer=12/16/2026,26.12.16.28`), Windows AVStream camera minidriver (`dada_cam_avstream.sys`, `dada_cam_avstream.inf` `DriverVer=12/16/2026,26.12.16.13`), and freestanding CLI collector (`dada_isp_collector.exe`):
  - `abi.h` (`DADA_ISP_ABI_VERSION = 3u`) — Public IOCTL ABI (`SNAPSHOT`, `BOOT_ICP`, `HFI_PING`, `SHUTDOWN_ICP`, `PROBE_SENSOR`, `CREATE_HANDLE`, `CAPTURE_RAW`, `OFE_FRAME`, `IPE_FRAME`, `ISP_CHAIN`, `VCM`, `OIS`, `FLASH`, `STREAM_*`) + 512-byte live Xtensa `DBG_Q` / SFR diagnostic tail (`SfrMessage[512]`).
  - `isp.h` — SM8750 camera/ISP MMIO (`CSIPHY1..4`, `CSID0..2`, `MC_TFE0..2`, `MNOC 0x01780000`, `DADA_CAM_SF_TBU_PHYS 0x017D1000`, `DADA_CAM_HF_TBU_PHYS 0x017D2000`, `DADA_CAMNOC_NRT_PHYS 0x0AC62000`, `CAM_CRM 0x0ADCB000`, `ICP0/1`, `CCI0/1`), PAS IDs (`0x21`/`0x32`), 8 MiB carveouts (`0x9B300000`/`0x9BB00000`), and CAMCC GDSC offsets.
  - `hfi_proto.h`, `hfi_proto.c` — Portable C17 HFI/CDM protocol core verified against stock `CAMERA_ICP.elf` / `CAMERA_ICP_1.elf` and live ICP0/ICP1 hardware:
    - Domain-0 (`SYS_INIT = 0x00010001`, `SYS_PING = 0x00010005`, `SYS_RESET = 0x00010006`, `SET_PROPERTY` debug + `UBWC_CONFIG_EX`), Domain-1 (`IPE0`), and Domain-4 (`OFE`) handle creation (`0x01010008` / `0x04010008`), `CONFIG_IO`, `FRAME_PROCESS` (including IPE0 ICA scaling `DadaHfiBuildIpeConfigIoScaled` / `DadaHfiBuildIpeSloutScaled` / `DadaHfiSetIpeIcaGeo`), and `DESTROY`.
    - 4 strictly non-overlapping Xtensa LX7 MPU regions inside 2 MiB `<4 GiB` `MmNonCached` contiguous memory (`FWUNCACHED` `+0x64/+0x68`, `SEC_HEAP` `+0x3C/+0x40`, `SHARED_MEM` `+0x30/+0x34`, `QDSS` `+0x4C/+0x50`).
    - Runtime `DSR2` (`0x32525344`, v1) sensor register table format (`DADA_DSR2_FLAG_16BIT_VAL`, `DADA_DSR2_FLAG_SKEW_CAL`).
  - `icp_pas.c` — `PASSIVE_LEVEL` Dual-ICP PAS loader, SM8750 Camera Top power/PLL0/PLL1/PLL2/PLL3/CAMCC RCG (`CamRcgRestore` teardown), cold-boot `GCC_CAMERA_AHB_CBCR (0x00126004)` gate guard, RPMh BCM (`MM0/MM1/SH1/CN0/SH0/MC0`), `CAM_CRM`, `CPAS`, `CAMNOC RT/NRT AXI`, `QCOM_SCM_FN_CAM_UPDATE_QOS` (Mode 0/1), TBU ATOS verification (`0x017D1000`/`0x017D2000`), `CAMNOC_NRT` `ERRLOG0..5` diagnostics (`PersistNrtDiagTrace`), `OFE_FRAME` / `IPE_FRAME` / `ISP_CHAIN`, and `\Device\DadaSmmu` / `\Device\DadaTouchDiag` SMMU client.
  - `sensor_desc.h`, `sensor_desc.c` — Static descriptors and `DadaSensorGetRegBlobName` routing for all 4 lenses (`OVX9100`, `S5KJN5`, `S5KJN1` including `s5kjn1_3456x2160_30fps.bin` / `s5kjn1_4080x3072_30fps.bin`, `OV32B40`), AE gain/exposure encoding (`DadaSensorComputeAeRegValues`), and CSIPHY reset-exit helpers.
  - `sensor_bus.h`, `sensor_bus.c` — 4-lens regulator/GPIO/MCLK/CCI + QUPv3_2 (`SE0`/`SE1` GPI DMA) control, `CSIPHY`/`CSID`/`MC_TFE` paired `RDI0/RDI1` capture pipeline, and 256B even/odd stitching.
  - `aaa_ctrl.h`, `aaa_ctrl.c`, `actuator_ois_flash.h`, `actuator_ois_flash.c` — 3A AEC/AWB/AF control loop, VCM (`AK7316` Wide, `GT9764V` Tele), OIS (`BU24619` Tele, `AK7323` Wide), and PM8550 SPMI Flash (`0x1EE`).
  - `avstream/avstream.c`, `avstream/dada_avstream.h`, `avstream/dada_cam_avstream.inf` — 4-camera Windows AVStream driver (`4K60`, native `8K30` Wide `7680x4320@30`, `50MP/32MP` still ranges, `EnableDiagnosticSensorCamera=0` default-off for WinBio/FrameServer diagnostics).
  - `driver.c`, `collector.c`, `dada_isp.inf`, `README.md`, `tests/dada_isp_test.c`.
- `src/dada-smmu/` — Standalone single-owner Apps SMMU broker driver (`dada_smmu.inf` `DriverVer=12/19/2026,26.12.19.4`, `\Device\DadaSmmu`):
  - `abi.h`, `core.h`, `core.c`, `driver.c`, `tests/dada_smmu_test.c`:
    - `DADA_SMMU_SNAPSHOT_IOCTL` (`0x00222600u`), `DADA_SMMU_MAP_STREAMS_IOCTL` (`0x00222604u`), `DADA_SMMU_MAP_ISOLATED_IOCTL` (`0x00222610u` on `CB8..CB63` with `CB0..CB7` and `0x15000074` guards), `DADA_SMMU_SET_STAGE1_IOCTL` (`0x00222614u` `T0SZ=28` Stage-1 `M=1` 2 MiB whitelist + `FULL_DDR_2G` + `FLAG_SINKHOLE`), and `DADA_SMMU_QUERY_CB_FAULT_IOCTL` (`0x00222618u` dual-CB fault query/clear + `OverlappingSmrCount`).

### Root Repo (`xiaomi15-woa`, branch `codex/dada-isp`)
- `tools/collect-dada-isp-android.py` & `tools/test-dada-isp-collector.py` — Read-only Android baseline extractor + mock-ADB unit test.
- `tools/parse-dada-sensormodule.py` — Qualcomm `QTI Chromatix Header / Parameter Parser V5.2.1` decoder and `--export-dsrg` / `--export-dsr2` / `--export-all-dada` (`DSR2`) exporter (`DADA_EXPORT_SPECS` for `i` and `ii` sensor variants, covering `OVX9100`, `S5KJN5`, `S5KJN1`, and `OV32B40` modes).
- `tools/test-dada-isp.py`, `tools/build-dada-isp.py`, `tools/sign-dada-isp.py` — Host ASan/UBSan test, native Linux LLVM ARM64 build (`dada_isp.sys`, `dada_cam_avstream.sys`, `dada_isp_collector.exe`), and `osslsigncode` test-sign + catalog verification pipeline.
- `tools/sign-dada-touch.py`, `tools/windows11/{install,read,rollback}-isp.ps1` — Signing helper and Windows 11 installation/verification scripts.

---

## 2. Verified Xiaomi 15 (`dada`) Hardware Contract

### Active Physical Cameras & Verified Modes (`com.qti.sensormodule.dada_*.bin`)
| Role | DT Node | Module / Sensor | Control Bus | CSIPHY | 7-bit Addr | ID Reg -> Value | Default / Max Modes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Wide** | `cam-sensor0` | Ofilm/Sunny `OVX9100` | `CCI0 M1 (0x0AC7B000)` | `CSIPHY3 (0x0ADAF000)` | `0x10` | `0x300A -> 0x5650` | `2560x1920@30`, `4096x2304@60`, native `7680x4320@30` (8K30), `8192x6144@30` |
| **Front** | `cam-sensor1` | Sunny `OV32B40` | `QUPv3_2 SE1 (0x00884000)` | `CSIPHY4 (0x0ADB1000)` | `0x10` | `0x300B -> 0x3242`/`0x5632` | `3264x2448@30`, max 60fps `3264x1836@60`, `6528x4896@15` |
| **Ultra-Wide** | `cam-sensor2` | Sunny `S5KJN1` | `QUPv3_2 SE0 (0x00880000)` | `CSIPHY2 (0x0ADAD000)` | `0x3D` | `0x0000 -> 0x38E1` | `2560x1920@30`, `4080x3072@30`, max 60fps `3456x2160@60.44`, `8160x6144@10.13` |
| **Tele 3x** | `cam-sensor3` | Sunny `S5KJN5` | `CCI1 M0 (0x0AC7C000)` | `CSIPHY1 (0x0ADAB000)` | `0x2D` | `0x0000 -> 0x38E5` | `4096x2560@60`, `4096x3072@30`, `8192x6144@15.13` (`8192x4608@15.13`) |

### Dual Hardware ICP Cores (`qcom,cam-icp_v2_1`)
| Core | CSR MMIO | PAS ID | Firmware | Carveout (`Dada_Reserved_5`) | Downstream Engine |
| --- | --- | --- | --- | --- | --- |
| **ICP0** | `0x0AC06000` (`0x1000`) | `0x21` | `CAMERA_ICP.mdt/.b00..b20` (`CICP.FW.8.0-00002`) | `0x9B300000` (8 MiB) | `IPE0 (0x0AC42000)` + CDM |
| **ICP1** | `0x0AC16000` (`0x1000`) | `0x32` | `CAMERA_ICP_1.mdt/.b00..b20` (`CICP.FW.8.0-00002.2`) | `0x9BB00000` (8 MiB) | `OFE (0x0AC2A000)` + CDM |

### Hardware Safety Red Lines (`SPEC.md` §1.3 & `hyp.bin` Stage-2 Verified)
- **Cold-Boot Clock-Gate Rule**: Never touch `CAMCC (0x0ADE0000)` unless `(Rd32(GCC, 0x26004) & 0x80000000u) == 0u`.
- **Forbidden MMIO Ranges**: Never sweep unimplemented MMIO (`0..0x1000`); never read Xtensa-internal MMIO (`0x0AC2A000`, `0x0AC08000`, `0x0AC18000`) or unsafe ranges (`0x01784000+`, `0x017A9018..48`, `0x01FD9000`, `0x15000074`, `0x01780000..0x01781FFF`, `0x017B1000`, `0x0AD92000..0x0AD93FFF`, `0x0AD98000+`, `0x24138000`).
- **Shared Rails / SMMU / Wedged Cores**: Never disable shared `APPS_RSC DRV2` (`0x16520000`) ARC/BCM/`ldof1`/`ldog3` votes on release; never write Apps SMMU `0x15000000` directly from `dada_isp.sys` (route through `\Device\DadaSmmu`); avoid `CAM_CRM 4000/perf=3`; never call `PAS_SHUTDOWN` or `DadaIspIcpBusRelease()` or free DMA buffers when an ICP core is marked `HwWedged=TRUE`.
- **Win11 Boot**: Boot Windows 11 ONLY via `fastboot -s <serial> boot artifacts/dada-woa-r59/boot.img < /dev/null` (never `r55`, never `fastboot flash`).

---

## 3. On-Device Hardware Status (`m4r1`–`m4r32`)

### Verified Working Components
- **SMMU Isolation (`dada_smmu.sys`)**: Standalone `ROOT\DADASMMU` routes camera/NRT SIDs onto isolated non-stalling `CB63`/`CB62` (`ovl=0`, off shared Windows UFS `CB0`) with working SF/HF QTB ATOS (`TbuTranslateAccess` passes on `0x1860`/`0x18E0`/`0x1800` & `0x1C00`).
- **Dual ICP PAS + HFI + Handle Config**: `ICP0` (`0x21`) and `ICP1` (`0x32`) boot to `step=10`, `icpInitResp=1`, `SYS_PING` succeeds, `OFE_CREATE_HANDLE` / `IPEBPS_CREATE_HANDLE` + `CONFIG_IO` succeed (`CONFIG_IO_DONE rc=0` in local git-ignored `artifacts/dada-isp-m4r27-logs/06_rxonly_and_cfgonly.txt`), and dryrun/cfgonly complete without reset.
- **4-Lens Sensors & Paired RDI Capture**: Wide `OVX9100` (`2560x1920`, `6,144,000 B` stitched RAW10) and Tele `S5KJN5` (`8192x6144`, `4096x3072`, `4096x2560`) RAW10 captures, 4-lens ID probes, VCM/OIS/Flash, and AVStream enumeration verified.

### Active Hardware ISP Findings (`m4r14..m4r32`, Pending Resolution)
1. **`OFE` (`ofe-frame 320x240`) `qtb` Clock-Gating vs `CAMNOC_NRT` `Address decode error`**:
   - In local git-ignored `artifacts/dada-isp-m4r23-logs/05_ofe_320x240_icp1solo.txt` (`boot-icp 1` solo preceded by `capture-raw rxonly`, where `qtb=00000001` & `hf=00000001` had `CLK_OFF=0`), `CAMERA_ICP_1.elf` executed `OFE` CDM in `0.067 ms` with `frameResult=0` and **zero `PS_HOLD` reset**, `cb63`/`cb62` had zero SMMU faults (`fsr=0x400`), and `CAMNOC_NRT` logged `nrtErr=00000001/00000104/000000ff` (`ERRCODE=1` = `Address decode error`, master `0x22`) with `yChg=0, uvChg=0`.
   - In local git-ignored `artifacts/dada-isp-m4r28-logs/02_boot1_solo.txt` (`boot-icp 1` solo without prior `capture-raw`), `GCC_HLOS1_VOTE_MMNOC_MMU_QTB_SF_CLK (0x7D014)` and `QTB_HF01_CLK (0x7D018)` stayed `0x80000001` (`CLK_OFF=1`), and `ofe-frame 320x240` triggered `PS_HOLD HARD_RESET`.
2. **`ICP0` / `IPE0` (`CAMERA_ICP.elf`) `DMI_STATUS` Polling Timeout**:
   - Confirmed in local git-ignored `artifacts/dada-isp-m4r29-logs/06_boot0_solo.txt` (`boot-icp 0` solo): `cpas+0x40` and `cpas+0x100` clear cleanly (`pc=00000004/00000000,00000004/00000000`), `ipe=08000001/08000001`, yet `ICP0` logs `CICP_FW_E : HWDRV_:DMI_STATUS polling timed out at hardwaredriver_ipebps.c:41` during `PostPCInitCore` over IPE0 DMI table `0x04423a80` (`0x04046004..0x04057904`), whereas `CAMERA_ICP_1.elf` (`OFE`) passes `PostPCInitCore`.
3. **SM8750 `camera.ko` `icp_use_pil` & `addr_trans` (`m4r30` Finding)**:
   - Disassembly of SM8750 `camera.ko` shows `cam1080_cpas100_addr_trans_client_info` (`icp1` `0x8088..0x80C8` on `cam_camnoc_nrt`) is invoked by `__cam_icp_v2_power_resume` **only** in the non-PIL `cam_icp_program_fw` path; because `live.dts` sets `icp_use_pil;`, Android uses `qcom_scm_pas_auth_and_reset` / `qcom_scm_set_remote_state` and TZ XPU protects `0x0AC6A088..0x0AC6A0C8` from HLOS (confirmed by immediate reset in `m4r30`, removed in `m4r31`/`m4r32`).
4. **`m4r32` Checkpoint Status**:
   - `icp_pas.c` cleaned to comply strictly with `SPEC.md` §1.3 (all `0x8088..0x80C8` and `0x0AC2A000`/`0x0AC42000` snapshot reads removed).
   - Host tests (`test-dada-isp.py`, `test-dada-isp-collector.py`, `dada_smmu_test`) and native ARM64 build + `6/6` signing (`artifacts/dada-isp-m4r32-signed`) verified passing.
   - WinPE `chkdsk C: /f` ran cleanly (`CHKDSK_RC=0`) and clean ESP `BCD` (`360adaf6...`) + `boot.wim` (`eb9c9fd8...`) were restored prior to `m4r32`; device SSH test paused when test Wi-Fi (`<device-ssh-host>`) went offline.

---

## 4. Build, Test & Next-Step Continuation

### Verified Host Commands (Linux)
```bash
# 1. Host ASan/UBSan & collector tests
python3 tools/test-dada-isp-collector.py --output artifacts/dada-isp-collector-tests-check
python3 tools/test-dada-isp.py --output artifacts/dada-isp-host-tests-check

TMPDIR_TEST=$(mktemp -d /tmp/dada_smmu_host.XXXXXX)
clang-18 -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined \
  -I sources/woa-oneplus-ace5-pro/src/dada-smmu \
  -I sources/woa-oneplus-ace5-pro/src/dada-touch/drv \
  sources/woa-oneplus-ace5-pro/src/dada-smmu/core.c \
  sources/woa-oneplus-ace5-pro/src/dada-touch/drv/smmu_snapshot.c \
  sources/woa-oneplus-ace5-pro/src/dada-smmu/tests/dada_smmu_test.c \
  -o "$TMPDIR_TEST/dada_smmu_test"
ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=halt_on_error=1 "$TMPDIR_TEST/dada_smmu_test"
rm -rf "$TMPDIR_TEST"

# 2. Build & local test-sign ARM64 packages (supply local WDK kit path)
KIT="<path-to-wdk-arm64-kit>"
python3 tools/build-dada-isp.py --kit "$KIT" --output artifacts/dada-isp-m4r32-build
python3 tools/sign-dada-isp.py --allow-dirty --build artifacts/dada-isp-m4r32-build --output artifacts/dada-isp-m4r32-signed
```

### Next Steps When Resuming Device Testing
1. **Restore connectivity & deploy `artifacts/dada-isp-m4r32-signed`** (Wi-Fi / `<device-ssh-host>`, or reboot Xiaomi 15 back to Android/Fastboot first and boot `dada-woa-r59/boot.img`).
2. **Isolate & resolve `OFE` (`ofe-frame`)**:
   - Determine why `capture-raw rxonly` transitions `qtb`/`hf` (`0x7D014`/`0x7D018`) from `0x80000001` to `0x00000001`, ensure `TopPowerAcquireLocked` / `IcpBusAcquireLocked` achieves `qtb=00000001` standalone, and read `e4`/`e5` (`ERRLOG2_LOW`/`HIGH`) on `boot-icp 1` solo (`ofe-frame 320 240`) to pinpoint the exact `0x104` `Address decode error` address/client.
3. **Resolve `ICP0` (`IPE0`) `DMI_STATUS` timeout & verify end-to-end M1/M2**:
   - Inspect `IPE0` reset/clock/CPAS sequencing vs `OFE` (`DMI_STATUS` at `PostPCInitCore`), verify `ofe-frame`, `ipe-frame`, and `isp-chain` (`320x240` & `2560x1920`) produce `yChg > 0, uvChg > 0, nonZeroY > 0, nonZeroUV > 0` with zero `PS_HOLD HARD_RESET`, then execute full 4-lens AVStream / WMF / 3A / VCM / OIS / Flash / WinHello diagnostic validation.
