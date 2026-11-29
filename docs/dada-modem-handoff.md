# Xiaomi 15 (`dada`, SM8750-AB) Windows 11 ARM64 5G Cellular / MPSS Handoff

This document summarizes the standalone **`night/dada-fix`** work that brings up **stable, long-running 5G NR SA cellular internet** on **Xiaomi 15 (`dada`, SM8750-AB / Snapdragon X80 on-SoC MPSS)** running **Windows 11 Pro ARM64 (`26300.9457`, kernel `26100.9457`)**.

## 1. Repository & Code Layout

All three repositories track branch **`night/dada-fix`**:

- **Main repository (`xiaomi15-woa`)**:
  - `tools/test-dada-modem.py` — Host Clang ASan + UBSan protocol unit test runner (`QRTR`, `RMTFS`, `PD-Mapper`, `TQFTP`, `DMS/UIM/NAS`, `IPA/WDA/WDS/QMAP`, `QTEE-RPMB/FS/GPFS/LXCOM/QTEELS`)
  - `tools/build-dada-modem.py` — ARM64 cross-builder (`dada_modem.sys`, `dada_modem_service.exe`, `dada_modem_collector.exe`)
  - `tools/sign-dada-modem.py` — Native `osslsigncode` Authenticode + `.cat` test-signer & 4-way verifier
  - `tools/build-dada-wwan.py` / `tools/sign-dada-wwan.py` — ARM64 `NetAdapterCx 2.5` 5G NIC driver (`dada_wwan.sys`) cross-builder and signer
  - `tools/collect-dada-modem-android.py` — Strictly read-only Android asset/EFS extractor
  - `tools/windows11/install-modem.ps1`, `rollback-modem.ps1`, `read-modem.ps1` — Modem driver & service deployment/diagnostics
  - `tools/windows11/install-wwan.ps1`, `rollback-wwan.ps1`, `connect-5g.ps1` — 5G NIC deployment and one-click `DPM/WDA/WDS` + IP/DNS/route bringup
  - `docs/dada-modem-handoff.md` — This handoff guide
- **Driver submodule (`sources/woa-oneplus-ace5-pro`)**:
  - `src/dada-modem/abi.h` — Shared IOCTL, snapshot, IPA, and QTEE ABI
  - `src/dada-modem/modem.h` — Hardware constants verified against stock `live.dtb` & Linux SM8750 drivers
  - `src/dada-modem/driver.c` — KMDF 1.33 entry, `\\.\DadaModem` device & IOCTL dispatcher (lazy init at boot)
  - `src/dada-modem/mpss_pas.c` — `PASSIVE_LEVEL` MPSS & IPA PAS loader, `HYP_MEM_PROTECT_ASSIGN`, AOSS QMP, RPMh votes, and waitq-aware `DadaScmCall4Ex`
  - `src/dada-modem/transport.c` — SMEM private (`0/1`) & global (`0xFFFE/0xFFFE`), SMP2P (`435/428`), GLINK-SMEM (`478/479/480`), `IPCRTR` (QRTR) & `DS` (AT)
  - `src/dada-modem/ipa.c` — IPA v5.5 + GSI v5.5 hardware bringup, `apps_smmu` broker (`0x4A0`/`0x4A2`), SMEM 497, QMAP v5 TX/RX rings
  - `src/dada-modem/qtee.c` — EL1 QTEE 5.2 SMCINVOKE bridge (`SHM_BRIDGE`, persistent `KMUTEX`-serialized invoke buffers, listener slot table, clean `DadaQteeCleanup()` release on driver unload)
  - `src/dada-modem/qtee_proto.h`, `src/dada-modem/qtee_proto.c` — Pure C, OS-independent **read-only** RPMB (`8192`) dispatcher, pure in-memory **read-only** SecureFS (`10`) & GPFS (`28672`), MINK-over-QRTR (`5013` `lxcom`), and symmetric 4-TLV `QTEELS` (`1059`) codec
  - `src/dada-modem/qtee_svc.h`, `src/dada-modem/qtee_svc.c` — User-mode QTEE listener thread (`GUID_DEVINTERFACE_UNIFIED_ACCESS_RPMB` / `IOCTL_STORAGE_RPMB_COMMAND` read-only UFS RPMB + memory-loaded PFM licenses + `IPFM uid=119` warm-up)
  - `src/dada-modem/proto.h`, `src/dada-modem/proto.c` — Portable C17 QRTR, QMI TLV, RMTFS (`14`), PD-Mapper (`0x40`), TQFTP (`4096`), IPA QMI, DPM/WDA/WDS, QMAP v5, and DMS/UIM/NAS decoders
  - `src/dada-modem/mbim.h`, `src/dada-modem/mbim.c` — Pure C17 MBIM 1.0 Errata + Microsoft MBIMEx 2.0 protocol engine (Basic Connect, SMS, MS Basic Connect Extensions multi-SIM/5G)
  - `src/dada-modem/mbim_bridge.h`, `src/dada-modem/mbim_bridge.c` — User-mode MBBCx (`\\.\DadaWwan`) ↔ QRTR QMI (`\\.\DadaModem`) bridge thread inside `dada_modem_service.exe`
  - `src/dada-modem/service.c` — Freestanding Win32 `dada_modem_service.exe` (QTEE RO listeners + `IPFM` warm-up → IPA-first → MPSS boot / live-MPSS auto-attach → RMTFS/PD-Mapper/TQFTP/IPA-QMI/MINK-5013/QTEELS-1059 + MBBCx MBIM bridge)
  - `src/dada-modem/collector.c` — Freestanding Win32 CLI `dada_modem_collector.exe` (`--snapshot`, `--probe`, `--pfm-test`, `--qtee-probe`, `--net-up`, `--net-status`, etc.)
  - `src/dada-modem/dada_modem.inf` — Signed package INF (`DriverVer=11/29/2026,26.11.29.24`)
  - `src/dada-wwan/` — Native **MBBCx 1.0 + NetAdapterCx 2.5 Raw IP** 5G Cellular Adapter (`ROOT\DEVGEN\DADAWWAN`, `DriverVer=26.11.29.4`, `*IfType=243`, `*MediaType=9`, `*PhysicalMediaType=8`, `flpp4, flpp6` / `ppip`)
  - `src/dada-modem/tests/dada_modem_test.c` — Host ASan/UBSan test suite (incl. MBIMEx 2.0 & SIM BCD)
- **UEFI submodule (`sources/uefi-sm8750-woa`, commit `f5d3dfb`)**:
  - `Mu_Basecore/MdeModulePkg/Core/Dxe/DxeMain/DxeMain.c` — Signals Qualcomm vendor SCM ExitBootServices cleanup event group `{ 0xC1E2200D, 0xEF9D, 0x448B, { 0xB6, 0x46, 0xCD, 0x6E, 0x5D, 0x27, 0x83, 0xE9 } }` immediately after `gEfiEventExitBootServicesGuid`, releasing UEFI's QTEE objects & `lid=8192` RPMB listener before OS handoff (`dada-woa-r54`).

## 2. Verified Hardware & Protocol Contract (`dada`, SM8750-AB)

| Subsystem / Resource | Verified Value on Xiaomi 15 (`dada`) |
| --- | --- |
| Baseband | Snapdragon X80 on-SoC MPSS (`MPSS.DE.7.0.c5-00042-PAKALA_GEN_PACK-1.119719.115`, dual SIM) |
| `modem_dtb.mdt` / `modem.mdt` | PAS `0x26` (`0x9B000000`, 512 KiB) & PAS `0x04` (`0x8BA00000`, 246 MiB) |
| `dsm_partition_1` / `_2` | `0x84A00000` (73 MiB) & `0x89300000` (10.5 MiB) -> `HYP_MEM_PROTECT_ASSIGN` to `MSS_MSA (0x0F)` |
| RMTFS shared memory | 4 MiB `<4GB` `MmNonCached`, assigned `{HLOS (0x03), MSS_MSA (0x0F)}` RW |
| SMEM / SMP2P / GLINK | SMEM `0/1` (`0xE7000`, 496 KiB), global crash item `421`; SMP2P `435/428` (IPCC `2/2`); GLINK `478/479/480` (IPCC `2/0`, `IPCRTR` & `DS`) |
| IPA v5.5 / GSI v5.5 | `ipa@3e00000`, `gsi@3e040000`, `ipa_fws` PAS `0x0F`, `apps_smmu` broker SIDs `0x4A0`/`0x4A2`, QMAP v5 |
| UEFI `r54` QTEE handoff | `DxeMain.c` signals `C1E2200D-EF9D-448B-B646-CD6E5D2783E9` at `ExitBootServices`, yielding clean `clientEnvId=2` in OS |
| QTEE 5.2 Listeners (RO) | `10` (`SecureFS`, 20480B SHM), `28672` (`GPFS`, 516096B SHM), `8192` (`RPMB`, 20480B SHM); `CRegisterListenerCBO` kept alive until `DadaQteeCleanup()` |
| Windows UFS RPMB Path | `\\?\ACPI#QCOM24A5#0#{27447c21-bcc3-4d07-a05b-a3395bb4eee7}` (`GUID_DEVINTERFACE_UNIFIED_ACCESS_RPMB`, `IOCTL_STORAGE_RPMB_COMMAND = 0x002D1C98`), double-layer read-only enforced |
| QTEE / QRTR Licensing | `IPFM uid=119` warm-up (`op=5` 65B, `op=6` 191B, `op=2` 416B), QRTR `5013` (`MINK_MODEM_OPENER`, `uid=124`), QRTR `1059` (`QTEELS`, symmetric 4-TLV `0x01/0x02/0x03/0x04`, max 1052B = `0x41c`, invokes `IPFM op=4/7`) |

## 3. Live On-Device Verification Results (Xiaomi 15, Windows 11 `26300.9457`)

### Milestone 3A & 3B — 5G Data Plane & Native `NetAdapterCx 2.5` NIC
- Full `IPA v5.5` / `GSI v5.5` bringup + `DPM`/`WDA`/`WDS` dial-up + QMAP v5 TX/RX bridged to `Xiaomi 15 5G Cellular Adapter` (`ROOT\DEVGEN\DADAWWAN`, `DriverVer=26.11.29.2`).

### Milestone 4 — QTEE Smart Transmit Licensing & Long-Running 5G Stability
- **Root Cause Solved**: Without UEFI `r54`'s `C1E2200D-EF9D-448B-B646-CD6E5D2783E9` signal at `ExitBootServices`, UEFI's QTEE RPMB listener (`lid=8192`) remained registered and blocked Windows from registering `8192` (`-99`), causing MPSS to hit `rtsar_framework.c:3546:Smart Transmit License Check Failure Code (1, 1, 1)` ~3m40s after going Online.
- **Exact Linux Parity on Windows 11 (`r54` UEFI, `--pfm-test`)**:
  - `clientEnvId = 2`, `regRpmb = 0`, `regFs = 0`, `regGpfs = 0`
  - `IPFM` warm-up: `op5 = (0, 65B)`, `op6 = (0, 191B)`, `op2 = (0, 416B)` (byte-for-byte identical to Linux!)
  - `cbTotal = 207` (`rpmbReadCalls = 31`, `rpmbReadFrames = 640`, `rpmbRejectedWrites = 0`, `fsCalls = 176`, `fsReadBytes = 1290240`, `fsRejectedWrites = 0`)
- **Live MPSS Service Bringup & 20+ Minute Stability Acceptance**:
  - `QTEE_READY reg=(0,0,0) op5=(0,65) op6=(0,191) op2=(0,416)` → `IPA_START started=1` → `MPSS boot IOCTL succeeded` → `IPA_HANDSHAKE_COMPLETE dataEnabled=1 chTx=2 chRx=2`
  - `MINK5013` served 3x `MODEM_OPEN uid=124` (`ok=1, res=0`); `QTEELS (1059)` served `msg=32 txn=1` via `IPFM op=4` (`ok=1, res=0, in=140, out=155`)
  - **20+ minutes after Online (25 minutes after MPSS boot, >5x past the 3m40s Smart Transmit deadline)**:
    - `mpssAlive = 1`, `smp2pSlaveBits = 0x6` (`ready | handover`, **zero `0x01 fatal`**, **zero `rtsar_framework` Assert**)
    - 5G NR SA registered: `radioIf=[12], mcc=460, mnc=11, hasNr5g=1, nr5gRsrp=-89, nr5gSnr=215`
    - Default-route pure-5G (`NextHop = 10.23.114.230`, no `-S` / `--interface`): `ping 223.5.5.5` 4/4 (0% loss, 31–47ms), `https://www.baidu.com` `HTTP/1.1 200 OK`, public IP `183.9.101.114` (`Chinanet`, Guangzhou)
    - Zero regression across `dada_touch` (`ACPI\DAD3910\0`, `26.11.28.2`), `dada_smmu` (`ROOT\DEVGEN\DADASMMU`, `26.11.28.2`), `dada_wwan` (`ROOT\DEVGEN\DADAWWAN`, `26.11.29.2`), and `dada_modem` (`ROOT\DEVGEN\DADAMODEM`).
- **`v24` (`DriverVer=26.11.29.20`)**: Refactored `QTEELS (1059)` symmetric 4-TLV (`0x01/0x02/0x03/0x04`, max 1052B = `0x41c`) into `qtee_proto.c` with host ASan/UBSan tests using the exact captured live Xiaomi 15 MPSS request frame.

### Milestone 5 — Native Windows 11 MBBCx 1.0 + MBIMEx 2.0 Cellular & SIM Management
- **Upgraded `dada_wwan.sys` (`v4`, `26.11.29.4`) to native MBBCx 1.0 + NetAdapterCx 2.5 Raw IP**:
  - Eliminated synthetic Ethernet headers & ARP responder (`NetPacketLayer2TypeNull`, direct Raw IPv4/IPv6 over QMAP v5).
  - Pre-service in-kernel MBIM fallback keeps `WwanSvc` responsive during cold boot before `dada_modem_service` starts.
- **Full MBIM 1.0 + MBIMEx 2.0 ↔ QRTR QMI bridge (`v28`, `26.11.29.24`)**:
  - Verified live in Windows 11 `netsh mbn` & `Microsoft-Windows-WWAN-SVC-Events/Operational`:
    - Real IMEI (`QMI DMS GET_IDS`), MPSS firmware revision (strictly capped to MBIM 1.0 30-char limit), real IMSI & ICCID (`QMI UIM READ_TRANSPARENT`), dual-SIM slot mapping/switching (`QMI UIM SWITCH_SLOT`), `LTE, 5G` (`WWAN_DATA_CLASS_5G = 0x40`), `Wwan5GFrequencyRange1`, `RegisterState = Home` (`PreferredDataClasses = 0x60`), real RSRP/SNR signal bars.
  - **Zero-script native OS dial & Raw IP 5G internet**: Windows 11 natively activated `MBIM_CID_CONNECT (apn=ctnet)`, auto-configured IPv4 (`10.23.114.229/30`), default route (`0.0.0.0/0 -> 10.23.114.230`), and operator DNS (`202.96.128.86`, `202.96.134.133`), passing `ping 223.5.5.5` (4/4, 32–48ms), `https://www.baidu.com` (`HTTP/1.1 200 OK`), and `Chinanet` public IP (`183.9.101.114`) with `txArpReplies = 0`, `txDropped = 0`, `rxDropped = 0`.
- **Win11 Settings / Quick Settings "No Service" & Signal Drop Root-Cause Fixes (`dada_wwan v5` `26.11.29.5` + `dada_modem v33` `26.11.29.29`)**:
  - Fixed `MBIM_SMS_CONFIGURATION_INFO` fixed header from `20B` to exact `24B` (USB-IF MBIM 1.0 Table 10-108, eliminating `mbbcx.sys` 2.5-minute stall on SMS config query).
  - Fixed `MBIM_RSRP_SNR_INFO` field order (`RSRP, SNR, RsrpThreshold, SnrThreshold, SystemType` per MBIMEx 2.0, preventing signal dropping to `0% (-113 dBm)` after `CID_SIGNAL_STATE`).
  - Eliminated 7–30s MBIM command stalls & `WwanSvc` timeouts: `mbim_bridge` now opens a dedicated `\\.\DadaModem` handle (no longer serializing behind the main thread's synchronous 100ms `QRTR_RX_IOCTL` `FileObject` lock) and answers MBIM queries in `0 ms` from cached state refreshed every 5s.
  - Added `MBIM_CID_EMERGENCY_MODE (24)`, `MBIM_PIN_INFO` `0xFFFFFFFF` remaining attempts when unlocked, `MBIMRegistrationFlagPacketServiceAutomaticAttach (0x02)` + `LTE|5G` `AvailableDataClasses`, `5000ms` timeout for `WDS START_NET`, and automatic one-shot `WwanSvc` refresh when cold-boot kernel fallback was used.
  - Removed runtime `NetAdapterSetLinkLayerMtuSize` call inside `DADA_WWAN_SET_LINK_IOCTL` in `dada_wwan.c` (calling it after `NetAdapterStart` tore down and rebound queues, aborting in-flight `MBIM_CID_CONNECT` with `0xC0040003`).
  - **Live WinRT + `netsh mbn` + 5G verification**: `MobileBroadbandModem` sustained `Status=DeviceReady`, `MEID=866673074333102`, `FW=MPSS.DE.7.0.c5-00042-PAKALA_GE`, `NetRegState=Home`, `RegProviderName=China Telecom (46011)`, `RegDataClass=NewRadioNonStandalone`, `Signal=45% (-85 dBm)`, `netsh mbn show connection` = `已连接 / 主页 / 5G / ctnet`, `ping 223.5.5.5` 4/4 (30–46ms, 0% loss), `https://www.baidu.com` `HTTP/1.1 200 OK`.
- **5G High-Throughput & Zero-Drop Data-Plane Optimization (`dada_wwan v6` `26.11.29.6` + `dada_modem v34` `26.11.29.30`)**:
  - `dada_wwan.c`: enlarged rings (`WWAN_RX_SLOTS=2048`, `WWAN_TX_SLOTS=512`), batched QMAP RX dequeue/enqueue under a single spinlock + single `NetRxQueueNotifyMoreReceivedPacketsAvailable`, `LOW_REALTIME_PRIORITY` workers, TX `STATUS_DEVICE_BUSY` retry, and `2.5 Gbps` link-speed reporting for generous TCP auto-tuning.
  - `ipa.c` (`v34`): enlarged GSI DMA pools (`128` modem RX / `128` modem TX / `256` RX queue slots), `7KB / 200us` QMAP v5 aggregation, and NAPI-style `50 µs` adaptive active-window polling (bypassing Windows' default `15.625 ms` timer tick while keeping idle CPU at `0%`).
  - **Live benchmark after hot-upgrading `dada_wwan v6`** (still on pre-reboot `dada_modem.sys`, hitting its `~98 Mbps` 15.6ms-tick ceiling):
    - Single-stream Tencent CDN: `1.93 Mbps` -> **`24.15 Mbps`** (`12.5×`); Aliyun single: **`25.27 Mbps`**;
    - 4-stream concurrent Tencent CDN: **`96.64 Mbps` (`11.52 MB/s`, `146.96 MB` in `12.76s`)**; Aliyun 4-stream: **`86.50 Mbps`**;
    - Kernel counters across `173,192` RX packets / `33,837` TX packets: **`rxDropped = 0`**, **`txDropped = 0`**, IPA **`rxDropped = 0`**; latency `25–46 ms` (0% loss across 191 pings).
  - **Live benchmark after cold boot onto `dada_modem v34` + `dada_wwan v6`** (50 µs NAPI poll + 128 DMA pools active):
    - 1 / 4 / 8 / 12-stream Tencent CDN scaling: `23.49 Mbps` → `98.50 Mbps` → `200.66 Mbps` → **`238.89 Mbps` (`28.48 MB/s`, `290.91 MB` in `10.22s`)**; 4-stream Cloudflare upload: **`14.53 Mbps`**;
    - Cumulative `737,240` RX packets / `198,858` TX packets (~1.1 GB): **`rxDropped = 0`**, **`txDropped = 0`**, IPA **`rxDropped = 0`**, `gsiErrorLog = 0x0`.
  - **`dada_modem v35` (`26.11.29.31`)**: Fixed `IpaPollModemTxCompletions` unlocked `rp` read race in `ipa.c`, and switched `dada_modem.inf` (`ModemDaemonService`) to `StartType=2` (`AUTO_START`, immediate without 120s delayed wait) so Windows SCM natively starts `dada_modem_service.exe` from DriverStore on every boot (with `5s / 10s / 30s` crash auto-restart recovery).

## 4. Safety Red Lines

- **NEVER write to raw Android UFS LUNs or RPMB** from Windows:
  - RPMB writes (`0x103` and any JEDEC request outside `{0x0002, 0x0004, 0x0005}`) are hard-rejected in both `qtee_proto.c` and `qtee_svc.c`.
  - SecureFS (`10`) and GPFS (`28672`) serve strictly from an in-memory read-only snapshot; all write/create/unlink/rename commands return `EROFS`.
  - EFS writes stay isolated in `C:\ProgramData\Dada\Modem\rw\efs\`.
- **NEVER modify or reinstall frozen `dada_touch` / `dada_smmu` (`26.11.28.2`)**.
- **NEVER commit** private extracted firmware, EFS snapshots, PFM license blobs, `manifest.private.json`, or signing private keys to Git.
- Keep `dada_modem.sys` and `dada_wwan.sys` lazy-initialized at boot (`dada_modem_service` runs via Windows `AUTO_START` from DriverStore).

## 5. Build, Test, Sign, and Deploy Commands

```bash
# 1. Host Clang ASan + UBSan protocol tests
python3 tools/test-dada-modem.py --output artifacts/dada-modem-host-tests

# 2. ARM64 modem driver + service + collector cross-build
python3 tools/build-dada-modem.py \
  --kit "<path-to-wdk-26100>" \
  --output artifacts/dada-modem-build

# 3. Native osslsigncode Authenticode + .cat signing & 4-way verification
PYTHONPATH=environment/diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl \
python3 tools/sign-dada-modem.py \
  --build artifacts/dada-modem-build \
  --output artifacts/dada-modem-signed

# 4. ARM64 NetAdapterCx 2.5 5G NIC build & sign
python3 tools/build-dada-wwan.py --kit "<path-to-wdk-26100>" --output artifacts/dada-wwan-build
PYTHONPATH=environment/diag-packaging/asn1crypto-1.5.1-py2.py3-none-any.whl \
python3 tools/sign-dada-wwan.py --build artifacts/dada-wwan-build --output artifacts/dada-wwan-signed
```

### On-Device Windows 11 Deployment (UEFI `r54`+, Elevated PowerShell)
```powershell
# Stage read-only Android assets once at C:\ProgramData\Dada\Modem\ro\{firmware,pd,rfs,efs,pfm\licenses}

# Install / upgrade modem driver + service & 5G NIC
.\install-modem.ps1 -Incoming C:\Dada\incoming\modem-v24 -StartService
.\install-wwan.ps1 -Incoming C:\Dada\incoming\wwan-v2

# Dial 5G and configure IPv4 / DNS / route
.\connect-5g.ps1 -Apn ctnet

# Diagnostics
C:\Dada\dada_modem_collector.exe --snapshot
C:\Dada\dada_modem_collector.exe --probe
C:\Dada\dada_modem_collector.exe --net-status
```
