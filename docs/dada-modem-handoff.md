# Xiaomi 15 (`dada`, SM8750-AB) Windows 11 ARM64 Baseband / MPSS Handoff

This document summarizes the standalone **`codex/dada-modem`** branch work for bringing up the integrated **Snapdragon X80 on-SoC MPSS** baseband on **Xiaomi 15 (`dada`, SM8750-AB)** running **Windows 11 ARM64 (`26300.9457`, kernel `26100.9457`)**.

## 1. Branch & Code Layout

Both repositories use the dedicated branch **`codex/dada-modem`**:

- **Main repository (`xiaomi15-woa`, branch `codex/dada-modem`)**:
  - `tools/test-dada-modem.py` — Host Clang ASan + UBSan protocol unit test runner
  - `tools/build-dada-modem.py` — ARM64 cross-builder (`dada_modem.sys`, `dada_modem_service.exe`, `dada_modem_collector.exe`)
  - `tools/sign-dada-modem.py` — Native `osslsigncode` Authenticode + `.cat` test-signer & verifier
  - `tools/collect-dada-modem-android.py` — Strictly read-only Android asset/EFS extractor (supports standard `adb` or local ADB SmartSocket `--adb-server 127.0.0.1:5037`)
  - `tools/windows11/install-modem.ps1` — Installs `ROOT\DEVGEN\DADAMODEM`, purges stale `dada_modem.inf` DriverStore packages, and verifies DriverStore `dada_modem.sys` SHA-256
  - `tools/windows11/read-modem.ps1` — Captures snapshot / QMI probe / AT command output
  - `tools/windows11/rollback-modem.ps1` — Cleanly stops service and removes `ROOT\DEVGEN\DADAMODEM`
  - `docs/dada-modem-handoff.md` — This handoff guide
- **Driver submodule (`sources/woa-oneplus-ace5-pro`, branch `codex/dada-modem`)**:
  - `src/dada-modem/abi.h` — Shared IOCTL & snapshot ABI
  - `src/dada-modem/modem.h` — Hardware constants verified against stock `live.dtb` & `sun_q6v5_pas.c`
  - `src/dada-modem/driver.c` — KMDF 1.33 entry, `\\.\DadaModem` device & IOCTL dispatcher
  - `src/dada-modem/mpss_pas.c` — `PASSIVE_LEVEL` MPSS PAS loader, `HYP_MEM_PROTECT_ASSIGN`, AOSS QMP & RPMh rail/BCM voting
  - `src/dada-modem/transport.c` — SMEM private (`0/1`) & global (`0xFFFE/0xFFFE`) lookup, SMP2P (`435/428`), GLINK-SMEM (`478/479/480`), `IPCRTR` (QRTR) & `DS` (AT)
  - `src/dada-modem/proto.h`, `src/dada-modem/proto.c` — Portable C17 QRTR v1/v2, QMI TLV, RMTFS (`14`), PD-Mapper / `SERVREG_LOC` (`0x40`), TQFTP (`4096`, RRQ + CoW WRQ), and Phase 2 DMS/UIM/NAS decoders
  - `src/dada-modem/service.c` — Freestanding Win32 `dada_modem_service.exe` (CoW EFS RMTFS + PD-Mapper + TQFTP)
  - `src/dada-modem/collector.c` — Freestanding Win32 CLI `dada_modem_collector.exe`
  - `src/dada-modem/dada_modem.inf` — Signed package INF (`DriverVer=11/28/2026,26.11.28.5`)
  - `src/dada-modem/tests/dada_modem_test.c` — Host ASan/UBSan tests

## 2. Verified Hardware Contract (Stock `live.dtb` + Live Android `dada`)

All fixed physical regions for Phases 1–2 are already reserved by UEFI (`MemoryMapLib.c` `Dada_Reserved_4` / `Dada_Reserved_5`); **zero UEFI/ESP changes are needed** for Phases 1–2.

| Subsystem / Resource | Verified Value on Xiaomi 15 (`dada`) |
| --- | --- |
| Baseband | Snapdragon X80 on-SoC MPSS (`ro.baseband=msm`, `MPSS.DE.7.0-CN-6e06ff7bad`, dual SIM) |
| `modem_dtb.mdt` | PAS `0x26`, `0x9B000000` (512 KiB, span `0x1C000`), from `/vendor/modem_firmware/image/` |
| `modem.mdt` + `.b00..b42` | PAS `0x04`, `0x8BA00000` (246 MiB, span `0x0E400000` = 228 MiB), from `/vendor/modem_firmware/image/` |
| `dsm_partition_1` / `_2` | `0x84A00000` (73 MiB) & `0x89300000` (10.5 MiB) -> `HYP_MEM_PROTECT_ASSIGN (0x42000C16, 0x1117)` to `MSS_MSA (0x0F)` RW |
| RMTFS shared memory | 4 MiB `<4GB` `MmNonCached`, assigned `{HLOS (0x03), MSS_MSA (0x0F)}` RW (3-VM w/ `NAV (0x2B)` returns TZ `0x56`, 2-VM succeeds `0x0`) |
| Power / QMP / BCMs | AOSS QMP `{class: image, res: load_state, name: modem, val: on}`, RPMh `cx.lvl`, `mss.lvl`, BCMs `CE0`, `SN3`, `SH1`, `MC0` |
| SMEM partitions | APSS (`0`) ↔ MPSS (`1`) private partition at `0xE7000` (496 KiB); global `0xFFFE/0xFFFE` holds crash reason item `421` |
| SMP2P | `qcom,smem = <0x1b3 0x1ac>` -> **inbound = `435` (`0x1B3`, MPSS→APSS)**, **outbound = `428` (`0x1AC`, APSS→MPSS)**; 20-byte header; IPCC Client `2` Signal `2` |
| GLINK-SMEM | Items `478` (desc 32B) / `479` (TX 16 KiB) / `480` (RX), IPCC Client `2` Signal `0`; channels `IPCRTR` (`intents: 0x800×5, 0x2000×3, 0x4400×2`) & `DS` |
| QRTR Host Services | `RMTFS` (`14`, inst `1`), `SERVREG_LOC` / PD-Mapper (`64 / 0x40`, inst `0x0101`, `modemr.jsn`/`modemuo.jsn` use `qmi_instance_id: 180`), `TQFTP` (`4096`, inst `1`) |
| Android EFS partitions | `modemst1` (`sdf3`, 8 MiB), `modemst2` (`sdf4`, 8 MiB), `fsg` (`sdf5`, 8 MiB), `fsc` (`sdf6`, 1 MiB) |
| Phase 3 IPA v5.5+ | `qcom,ipa@3e00000` (`ipa-base=0x3E00000`, `gsi-base=0x3E040000`, `qcom,ipa-hw-ver=0x18`), `ipa_fws` PAS `0x0F` (`0x9B080000` 64 KiB + `0x9B090000` 40 KiB + `fw_ipa_gsi_5.5_p.elf`), `apps_smmu` SIDs `0x4A0`/`0x4A2` |

## 3. Live On-Device Results & Exact Current Frontier

### Already Verified on Live Xiaomi 15 (`Windows 11 26300.9457 ARM64`)
- **Full MPSS PAS boot passed with zero BSOD (`v1` & `v4`)**:
  - `RMTFS` 4 MiB assign2 (`0x0`), `DSM1`/`DSM2` assign (`0x0`), `QMP load_state=modem` (`0x0`), `cx.lvl`/`mss.lvl`/BCMs (`0x0`), `modem_dtb` (`0x26`) + `modem.mdt` (`0x04`) `PAS_INIT_IMAGE` + `PAS_MEM_SETUP` + segments + `PAS_AUTH_AND_RESET` all returned `0x0`.
- **SMP2P & GLINK verified (`v4`)**:
  - `smp2pInValid = 1`, `smp2pInEntries = 2`, `smp2pSlaveBits = 0x107` (`ready (0x02) | handover (0x04) | err_ready (0x100) | fatal (0x01)`).
  - `glinkVersionReady = 1`, `ipcrtrOpen = 1`.

### Fixed in `v5` (`DriverVer=26.11.28.5`) — Ready for Next Clean Cold Boot Test
In `v4`, MPSS reached `ready + handover` and opened `IPCRTR`, then hit `fatal (0x01)` with `qrtrTxPackets = 0 / qrtrRxPackets = 0`. Three bugs were fixed in `v5` (compiled, host-tested, and test-signed cleanly, awaiting next cold Windows boot on device):
1. `GLINK_CMD_INTENT` had been sent before `GLINK_CMD_OPEN`/`OPEN_ACK` completed -> fixed in `transport.c` (`ChanMaybeAdvertiseIntents` now posts 8 `IPCRTR` intents strictly after `OPEN + OPEN_ACK`).
2. `GLINK_CMD_RX_DONE_REUSE` and `GLINK_CMD_INTENT_REQ_ACK` now use local `Cid` (matching working SM8750 `qcom-audio/link.c`).
3. Global SMEM partition (`0xFFFE/0xFFFE`) scanning added for item `421` (`SMEM_SSR_REASON_MSS0`) so if MPSS ever hits `fatal`, `crashReason` immediately prints the exact Qualcomm fatal string.

## 4. Build, Test, Sign, Extract, and Deploy Commands

### Safety Red Lines
- **NEVER write to raw Android UFS LUNs (`Disk 1..5`: `modem_a`, `modemst1`, `modemst2`, `fsg`, `fsc`)** from Windows. All EFS writes stay isolated in `C:\ProgramData\Dada\Modem\rw\efs\`.
- **NEVER commit** private extracted firmware, EFS snapshots, `manifest.private.json`, or signing private keys to Git.

### Host Tests, ARM64 Build, and Test-Signing
```bash
# 1. Host Clang ASan + UBSan protocol tests
python3 tools/test-dada-modem.py --output artifacts/dada-modem-host-tests

# 2. ARM64 driver + service + collector cross-build
python3 tools/build-dada-modem.py \
  --kit "<path-to-wdk-26100>/wdk/c" \
  --output artifacts/dada-modem-build

# 3. Native osslsigncode Authenticode + .cat signing & verification
PYTHONPATH=environment/diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl \
python3 tools/sign-dada-modem.py \
  --build artifacts/dada-modem-build \
  --output artifacts/dada-modem-signed
```

### Read-Only Asset Extraction from Rooted Android (Keep Outside Git!)
```bash
python3 tools/collect-dada-modem-android.py \
  --adb-server 127.0.0.1:5037 \
  --include-efs \
  --output /path/outside/git/modem-assets-private
```
Stage the extracted `ro/` directory (`firmware/`, `pd/`, `rfs/`, `efs/`) onto the phone at `C:\ProgramData\Dada\Modem\ro\`.

### On-Device Windows 11 Installation & Diagnostics (Elevated PowerShell)
```powershell
# Install / upgrade driver & service (purges stale dada_modem.inf and verifies DriverStore SHA-256)
.\install-modem.ps1 -Incoming C:\Dada\incoming\modem-v5 -StartService

# Inspect MPSS/SMP2P/GLINK/QRTR state, QMI DMS/UIM/NAS, and AT channel
.\read-modem.ps1 -ProbeQmi -At ATI

# Check traces
Get-Content C:\ProgramData\Dada\Modem\mpss-boot-trace.txt
Get-Content C:\ProgramData\Dada\Modem\service-log.txt

# Rollback cleanly
.\rollback-modem.ps1
```

## 5. Recommended Next Steps for Continuation

1. **Test `v5` on a clean cold Windows 11 boot** (important: `PAS_SHUTDOWN` returns TZ `-3145800` after an earlier failed boot, so always test from a clean cold Windows reboot until SMP2P `stop` / `stop-ack` graceful shutdown is wired up).
2. **Verify QRTR / RMTFS / PD-Mapper / TQFTP bringup**:
   - Confirm `smp2pSlaveBits` stays `0x106` (no `0x01 fatal` bit), `qrtrRxPackets > 0`, `service-log.txt` logs `Served RMTFS/PD-Mapper/TQFTP`, and `servers[]` lists MPSS QMI services (`DMS=2`, `NAS=3`, `UIM=11`, `WDS=1`, `WMS=5`, `WDA=26`).
   - If `0x01 fatal` still fires, read `crashReason` from `--snapshot` (now wired to global SMEM `421`) to see the exact MPSS subsystem complaint.
   - If `qrtrTxPackets` is still `0`, inspect whether MPSS uses `GLINK_FEATURE_INTENTLESS` or requires a specific `GLINK_CMD_RX_INTENT_REQ` sequence on `IPCRTR`.
3. **Phase 2 Completion**: Validate live `DMS` (`GetModel`/`GetRev`/`SetOperatingMode(0)`), `UIM` (`GetCardStatus` SIM present), `NAS` (`GetServingSystem` PLMN/4G/5G + `GetSignalInfo`), and add `WMS` SMS send/receive.
4. **Phase 3 (4G/5G Data Plane)**: Implement `IPA v5.5+` (`0x03E00000`) + `GSI` (`0x03E04000`) + `ipa_fws` (`PAS 0x0F`, `fw_ipa_gsi_5.5_p.elf`) + `dada_touch` SMMU broker (`0x4A0`/`0x4A2`) + `QMI WDS`/`WDA` + `QMAP` + `NetAdapterCx 2.5`.
5. **Phase 4 (Native Cellular UI & Dual-Boot Regression)**: Wrap control + data plane in `MBBCx` for native Windows 11 Cellular Settings/Taskbar UI, and verify Android dual-boot IMEI/5G/VoLTE remain untouched.
