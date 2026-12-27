# Xiaomi 15 (`dada`, SM8750-AB) Windows 11 ARM64 Fingerprint Bring-Up Specification (`dada_fp`)

**Status**: Stage 0 (Read-Only Android Capture) + Stage 1 (Control-Plane & QTEE Protocol RE + Windows Architecture Audit) Complete; Ready for Stage 2 Implementation  
**Target Device**: Xiaomi 15 (`dada`, model `24129PN74C`, Qualcomm SM8750 / SM8750-AB)  
**Sensor & Stack**: Qualcomm 3D Sonic Ultrasonic Under-Display Fingerprint (`qfs4008`, `chip_id = 0x02400100`, `UID = 1420301000002A4BD0B497`)  
**Worktree**: `/home/night/AI/Codex/WOA/xiaomi15-woa-fp` (branch `fix/dada-fp`), submodule `sources/woa-oneplus-ace5-pro` (branch `fix/dada-fp`)

> **Compliance Notice**: This specification contains **metadata, device-tree paths, sizes, register offsets, and wire protocol definitions only**. No proprietary firmware images, TrustZone applets, or factory calibration payloads are embedded.

---

## 1. Hardware Topology & Control Plane

### 1.1 Identified Sensor & FOD Geometry

Verified from Android system properties (`persist.vendor.sys.fp.*`), device tree (`/sys/firmware/fdt`), `mfp-daemon` sensor table (`0x245a0..0x246f0`), and `/data/vendor/fpdump/qfs4008/VersionInfo/version.txt`:

| Attribute | Observed Value | Source / Notes |
| --- | --- | --- |
| **Sensor IC / HAL Name** | `qfs4008` (`qcom_us`, `persist.vendor.qfp = true`) | `persist.vendor.sys.fp.vendor = qcom_us` |
| **Expected `chip_id`** | `0x02400100` (`u64` in `CheckSensorID_QCOM`) | `mfp-daemon` entry `0xd`, Xiaomi HW code `"431"` |
| **Sensor UID** | `1420301000002A4BD0B497` | `persist.vendor.sys.fp.uid`; read via `Qfp` cmd `335` (`field_id = 100`) |
| **Module / Variant** | `OMS` / `O3_n2_431_131` / `SM8750 O2` | `xiaomi,vendor_names`, `persist.vendor.sys.fp.{module,info}` |
| **Calibration Status** | `calistate = 1`, `norm = 179` | `persist.vendor.sys.fp.{calistate,norm}` |
| **TA Version** | `ta-4008.15.3.0.6.58836361.6447.0.0.0.20241225.1564.0` | `/vendor/firmware_mnt/image/fpapp.mdt` + `.b00..b08` |
| **FOD Origin & Size** | `(518, 1954)`, `164 x 164` px | `persist.vendor.sys.fp.fod.{location.X_Y,size.width_height}` |
| **Ultrasonic Target Rect** | `[509, 1936, 690, 2135]` | `persist.vendor.sys.fp.fod.us.target` (no optical green illumination required) |
| **DT `sensor-loc`** | `<480, 1906, 719, 2165>` (`<0x1e0 0x772 0x2cf 0x875>`) | `/soc/xiaomi_fingerprint` FOD bounding box |

### 1.2 Active Android DT (`/soc/xiaomi_fingerprint`) vs Unused Legacy (`/soc/qcom,qbt_handler`)

Android binds **`mi_fp.ko`** (`xiaomi-fp`, char major `483`) to `/soc/xiaomi_fingerprint`, **not** the legacy Qualcomm reference node `/soc/qcom,qbt_handler`.

1. **Active Node — `/soc/xiaomi_fingerprint` (`compatible = "xiaomi,xiaomi-fp"`, `status = "ok"`)**:
   - Exposes char major `483`: `/dev/xiaomi-fp` (`483, 0`), `/dev/mifp_id` (`483, 1`), `/dev/qbt_ipc` (`483, 2`), `/dev/qbt_fd` (`483, 3`).
   - `fp_3v3_vreg-supply` -> `/soc/rsc@16500000/drv@2/rpmh-regulator-ldob9/regulator-pm-humu-l9` (`pm_humu_l9`, 3.3 V).
   - `fp_1v8_vreg-supply` -> `/soc/fingerprint_1v8_vdd` (`regulator-fixed`, 1.8 V, TLMM GPIO `76`).
   - `xiaomi,gpio_irq` = `xiaomi,gpio_ipc` = TLMM GPIO `85` (`0x55`).
   - `xiaomi,gpio_intr2` = TLMM GPIO `111` (`0x6f`), with pinctrl states `reset_high` (note DT typo `function = "gpi111"`), `reset_low` (`function = "gpio"`, `output-low`, `bias-disable`, `2mA`), and `irq_default` (GPIO `85`, `function = "gpio"`, `bias-pull-down`, `2mA`).
   - `netlink-event = <25>` (Netlink protocol `25`; `fp_screen_state_for_fingerprint_callback` sends `2` on screen-on, `3` on screen-off).

2. **Unused Legacy Node — `/soc/qcom,qbt_handler` (`compatible = "qcom,qbt-handler"`, `phandle = 0x646`)**:
   - **Unbound** on Android (`debugfs/gpio` confirms GPIOs `78` and `99` read `in low` unused).
   - **CRITICAL GPIO 79 CONFLICT**: `qcom,qbt_handler` specifies `qcom,finger-detect-gpio = GPIO 79` (`0x4f`), alongside `qcom,intr2-gpio = GPIO 78` (`0x4e`) and `qcom,ipc-gpio = GPIO 99` (`0x63`). In live Android runtime, **TLMM GPIO 79 is actively claimed by `soc:xiaomi_wifi_gpio` (IRQ `246`)**. Windows (`dada_fp.sys`) **must never touch GPIOs 78, 79, or 99**.

3. **Supporting DT Nodes**:
   - `/firmware/qcom_smcinvoke` (`smcinvoke_dlkm.ko`, `/dev/smcinvoke`, char `471, 0`).
   - `/soc/fingerprint-screen` (`panel` phandles for display/FOD callback).
   - `/reserved-memory/qseecom_region` (`64 MiB`, `/dev/dma_heap/qcom,qseecom`) and `/reserved-memory/qseecom_ta_region` (`56 MiB`, `/dev/dma_heap/qcom,qseecom_ta`).

### 1.3 Power Rails, TLMM GPIOs, & Per-Pin MMIO Mapping Constraint

| Resource | Physical Identity | Windows Access Mechanism | Configuration & Invariants |
| --- | --- | --- | --- |
| **3.3 V Rail (`vreg3v3`)** | PMIC `pm_humu` (PM8550, SPMI SID `0x1`) LDO9 (`ldob9`), `3,300,000 uV` | Apps RSC (`0x16520000`, `0x10000`) + CmdDB (`0x81C60000`, `0x20000`, entry **`0x41700`** `"ldob9"` `[01 41 00 00]`), serialized by `PlatformLockAcquire(&guard, FALSE)` (`\Device\DadaWoa.AppsRsc.Drv2.Serialization.v1`) | Implement generalized **`FpRpmhVoteLdo(ctx, "ldob9", 3300, BOOLEAN Enable)`**: `Values[0] = Enable ? 3300u : 0u`, `Values[1] = 7u` (HPM), **`Values[2] = Enable ? 1u : 0u`**. **Never** reuse `hummer_rpmh.c`'s `HrVote(..., 0)` which hardcodes `ENABLE = 1`. |
| **1.8 V Rail (`vreg1v8`)** | `/soc/fingerprint_1v8_vdd` (`enable-active-high`) on **TLMM GPIO 76** (`0x4c`) | Map **only** the `0x1000`-byte pin page **`0x0F14C000`** (`MmMapIoSpaceEx`, `PAGE_READWRITE \| PAGE_NOCACHE`); run `ClaimAppsEgpio` (`BIT(12)` if `BIT(11)` set) | `func = 0`, `OE = 1 (BIT(9))`, `2 mA`; output `LOW` (`0`) or `HIGH` (`BIT(1)` at `+0x04`). |
| **Reset / `intr2`** | `xiaomi,gpio_intr2` on **TLMM GPIO 111** (`0x6f`) | Map **only** the `0x1000`-byte pin page **`0x0F16F000`** (`ClaimAppsEgpio`) | `func = 0`, `OE = 1`, `bias-disable`, `2 mA`. **Idle state MUST be `LOW` (`0`)** (`out low` in `debugfs/gpio` & `enable_intr2_report`). `HIGH` (`1`) is pulsed ONLY during finger-down/`intr2` signaling or reset; never leave GPIO 111 `HIGH` post-reset. |
| **IPC / IRQ (`qbt_ipc`)** | `xiaomi,gpio_irq` / `xiaomi,gpio_ipc` on **TLMM GPIO 85** (`0x55`), Android IRQ `272` | Map **only** the `0x1000`-byte pin page **`0x0F155000`** (`func = 0`, `OE = 0`, `pull-down`, `2 mA`) | Poll `+0x04` bit 0 and/or `+0x0C` `INTR_STATUS` on a `PASSIVE_LEVEL` worker thread (avoids XPU-protected PDC `0x0B220000`). Reads `in high` on Android idle. |

**Mandatory Per-Pin MMIO Mapping Constraint**:
- TLMM base is `0x0F100000` (`0x0F100000 + pin * 0x1000`, registers `+0x00 CTL`, `+0x04 IN_OUT`, `+0x08 INTR_CFG`, `+0x0C INTR_STATUS`).
- Because TLMM also contains TZ-reserved pins (e.g., QUP SE1/SE4), `dada_fp.sys` **MUST map ONLY the 3 individual `0x1000`-byte pin pages** (`0x0F14C000`, `0x0F155000`, `0x0F16F000`) and **NEVER** map the full TLMM aperture (`0x0F100000..0x0F302000`).
- Save original `CTL` and `IN_OUT` on `PrepareHardware`/`PowerOn` and restore safe idle state (`GPIO 76 = LOW`, `GPIO 111 = LOW`, `ldob9` disabled) on `D0Exit` / `ReleaseHardware` (skipping pin writes if lazy init failed before pins were configured).

### 1.4 Exact Power-On, Power-Off, Power-Cycle & Reset Timing Sequences

Derived from `mi_fp.ko` (`fp_power_on` `0x3d88`, `fp_power_off` `0x3f18`, `fp_hw_reset` `0x404c`, `enable_intr2_report` `0x2120`), `libqc_hal.so` (`QfpTz::enablePower`/`disablePower` `0x8a7a0`/`0x8a9a0`), and `mfp-daemon` (`CheckSensorID_QCOM` `0x255a0`). All delays execute at `IRQL == PASSIVE_LEVEL` via `KeDelayExecutionThread`:

1. **Power-On Sequence**:
   - Step 1: `FpRpmhVoteLdo(..., "ldob9", 3300, TRUE)` -> delay **`>= 10 ms`** (`__const_udelay(0x418958)`).
   - Step 2: Configure TLMM GPIO 76 (`vreg1v8`) as output, drive **`LOW` (`0`)** -> delay **`10 ms`**.
   - Step 3: Drive TLMM GPIO 76 **`HIGH` (`1`)**.
   - Step 4: Configure TLMM GPIO 111 (`intr2`) as output **`LOW` (`0`)** (idle state).
2. **Power-Off Sequence**:
   - Step 1: Drive TLMM GPIO 111 **`LOW` (`0`)** and TLMM GPIO 76 **`LOW` (`0`)**.
   - Step 2: `FpRpmhVoteLdo(..., "ldob9", 0, FALSE)`.
3. **Power-Cycle Sequence**:
   - Executed by `mfp-daemon` `CheckSensorID_QCOM` after loading `fpapp` and before probing `chip_id`: `Power-Off` -> `Power-On` (and `Power-Off` after `shutDownTA`).
4. **Hardware Reset Pulse (to idle `LOW`)**:
   - Drive GPIO 111 **`HIGH`** (`1`) -> delay **`>= 10 ms`** -> drive GPIO 111 **`LOW` (`0`)** (idle `intr2`) -> delay **`>= 10 ms`**.

### 1.5 TZ-Exclusive QUPv3 Wrap 1 SE1/SE4 Ownership & Zero HLOS SPI/Clock Voting

- **DT & Pinctrl Evidence**:
  - TLMM `qcom,gpios-reserved = <0x24 0x25 0x26 0x27 0x4a 0x30 0x31 0x32 0x33>` reserves **GPIOs `36..39`** (`qupv3_se1_spi_pins`, `spi@a84000`), **GPIO `74`**, and **GPIOs `48..51`** (`qupv3_se4_spi_pins`, `spi@a90000`).
  - All 9 pins are omitted from `debugfs/gpio` and marked `(MUX UNCLAIMED) (GPIO UNCLAIMED)` in `pinctrl_debug.txt`.
  - Both `spi@a84000` and `spi@a90000` have `status = "disabled"` in AP DT; `gcc_qupv3_wrap1_s1_clk` (`2,048,000 Hz`) and `gcc_qupv3_wrap1_s4_clk` (`3,200,000 Hz`) both show `enable_cnt = 0`.
  - One SE hosts `qfs4008`, and the other hosts the `ST54L-CeSE-1.1` eSE (`stm_st54se_gpio.ko` only toggles GPIO `46` reset and contains zero SPI/clock code). Exact SE1 vs SE4 assignment is **TA-internal** (`devcfg`/`qupfw`/`fpapp`).
- **XPU Protection & Zero HLOS SPI Rule**:
  - `mi_fp.ko` `FP_IOC_DISABLE_SPI_CLK` (`0x6706` at `0x12a8`) is a no-op stub (`ret 0`).
  - QUPv3 Wrapper 1 RCG (`0x00118014`) and PDC (`0x0B220000`) are **XPU/Stage-2 protected** on `dada`.
  - **HLOS performs ZERO SPI MMIO transfers and ZERO QUP SE clock votes.** All ultrasonic SPI I/O executes exclusively inside TrustZone TA `fpapp`. (On Windows, ensure UEFI/ACPI does not power-gate `qupv3_1` AHB/clocks out from under TZ.)

### 1.6 `mi_fp.ko` Control Surface & Live Dynamic Unlock Findings

- `mi_fp.ko` implements `fp_ioctl` (`'g'` = `0x67`: jump-table `0x6701..0x6729` + `_IOR/_IOW` `0x80016700`, `0x40016707` [copies 10B supply name], `0x40016708` [copies 10B], `0x80016728` [copies 30B `DEV_INFO`], `0x6727` `FP_IOC_REQUEST_INTR2`), `xiaomifp_input_event` (hooking `Xiaomi_Touch_Input_0` inside `sensor-loc`), and `/dev/qbt_fd` (`5128` B = `8` B header + `128 * 40` B `{s64 tv_sec, s64 tv_usec, s32 x, s32 y, s32 id, s32 state, u8 touch_valid, u8 pad[7]}`).
- **Live Dynamic Unlock Capture (`runtime/finger_press_5194_capture.txt`, lines 1–544)**:
  - **GPIO 85 (`qbt_ipc`, IRQ `272`) stayed at `0` across all CPUs** throughout both a failed finger press (`17:29:21`) and a successful unlock (`17:29:22`).
  - Instead, **Touchscreen FOD (`gxzw_touch` / `fod_press_status`)** drives finger presence:
    1. On finger down, `mfp-daemon` invokes `setQcomUsIntr2 -> 1` (writing `/sys/class/xiaomi_fp/xiaomi-fp/device/intr2`, driving GPIO 111) and `QfpServiceWrapper::onPointerDown` -> `QFP::reportFingerEvent`.
    2. `QfpEventTarget::readEvent` reads `/dev/qbt_fd` (`Number of fd_events: 1`, `id: 0 state: 0 x: 0 y: 0`) -> triggers `identifyCapture` (`300`).
    3. On finger up (`read sensor 0 UP`, `intr2 -> 0`), `QfpQdbTarget` executes `airImageCaptureV2` (`318`).
- **Decoy Binaries Confirmed Unrelated**: `libmisfpsop.so` is `MisoundFX_FpsOp` (Xiaomi audio FX); `stm_st54se_gpio.ko` is eSE GPIO 46 reset only.

---

## 2. QTEE / SMCInvoke / `CAppLoader` / `Qfp` Protocol & Calibration

### 2.1 EL1 SCM Transport & `IMemRegion` SHM Bridge (`qtee_fp.c`)

Adapted from `sources/woa-oneplus-ace5-pro/src/dada-modem/{qtee.c,mpss_pas.c}` and `src/platform/lock.h`:

1. **Cross-Driver Serialization & Waitqueue Handling (`IRQL == PASSIVE_LEVEL`)**:
   - Acquire `PlatformPilLockAcquire(&pil_guard)` (`\Device\DadaWoa.QcomScmPil.Serialization.v1`, 30s timeout) around **every** individual `smc #0` transaction (`DadaScmCall4Ex`), releasing it before waiting for user-mode callbacks or finger touches.
   - `SmcDoQuirkLoop`: retries `QCOM_SCM_INTERRUPTED (1)` up to `500,000` iterations (`cur_fn = res.a0, a6 = res.a6`).
   - `DadaScmCall4Ex`: retries `QCOM_SCM_V2_EBUSY (-12)` up to 20 times (`30 ms` sleep); handles `QCOM_SCM_WAITQ_SLEEP (2)` and `WAKE (3)` via `WAITQ_GET_WQ_CTX (0xC2002403)`, `WAITQ_ACK (0x42002401)`, and `WAITQ_RESUME (0x42002402)` (`1 ms` poll up to `500 ms`, abort after `wq_timeouts >= 2`).

2. **SCM Function IDs & Packed Wire Structures**:
   - `QCOM_SCM_FN_SHM_BRIDGE_ENABLE = 0x42000C1CULL` (`arginfo = 0`; `SHMBRIDGE_RESULT_NOTSUPP = 4`)
   - `QCOM_SCM_FN_SHM_BRIDGE_DELETE = 0x42000C1DULL` (`arginfo = 0x0001ULL`, `arg0 = ShmHandle`)
   - `QCOM_SCM_FN_SHM_BRIDGE_CREATE = 0x42000C1EULL` (`arginfo = 0x0004ULL`: `pa|0x6`, `pa|0x6`, `aligned|(1ULL<<9)`, `VMID_HLOS = 3`; returns `a2 = ShmHandle`)
   - `QCOM_SCM_FN_SMCINVOKE_CB_RSP  = 0x72000601ULL` (`arginfo = 0x0022ULL`: `OutBuf.Paddr, OutBuf.Size, 0, 0`)
   - `QCOM_SCM_FN_SMCINVOKE_INVOKE  = 0x72000602ULL` (`arginfo = 0x0224ULL`: `InBuf.Paddr, InBuf.Size, OutBuf.Paddr, OutBuf.Size`)
   - `QTEE_MSG_ARG` (8 B): `union { struct { u32 Offset; u32 Size; } b; u32 Obj; }`
   - `QTEE_MSG_INVOKE`: `{ u32 Cxt; u32 Op; u32 Counts; QTEE_MSG_ARG Args[]; }` (`Counts = n_ib | (n_ob << 4) | (n_io << 8) | (n_oo << 12)`)
   - `QTEE_MSG_CALLBACK`: `{ u32 Result; u32 Cxt; u32 Op; u32 Counts; QTEE_MSG_ARG Args[]; }` (`QTEE_RESULT_INBOUND_REQ_NEEDED = 3`)
   - `QTEE_MAPPING_INFO` (20 B): `{ u64 Paddr; u64 Len; u32 Perms; }` (`Perms = 6` RW)

3. **SHM Buffer Sizing & General `IMemRegion` Slot Table**:
   - Raise `QTEE_MAX_SHM_SIZE` to **`2 MiB`** (`2u * 1024u * 1024u`).
   - Lazy-allocate persistent **`InBuf = 768 KiB`** (`192 * PAGE_SIZE`) and **`OutBuf = 384 KiB`** (`96 * PAGE_SIZE`) via `MmAllocateContiguousMemorySpecifyCache(..., low=0, high=0xFFFFFFFFULL, MmNonCached)` + `SHM_BRIDGE_CREATE`.
     - *Rationale*: `QSEECom_send_cmd` (`counts = 0x0424`) passes `req_buf` + `rsp_buf` inline inside `IB[0..1]` and `OB[0..1]`. `scanV1 (1101)` transfers `262,144` B in `IB[1]` and receives `262,144` B in `OB[1]` (`512 KiB` total in `InBuf`/`OutBuf` plus headers). For `updateTovfs`/`updateFromvfs (313)`, Stage 2 enforces a **`<= 4096` B** chunk cap per transaction to stay cleanly within `InBuf`/`OutBuf`.
   - Maintain a general `QTEE_MEM_SLOT` table (`>= 16` slots, up to `2 MiB` each) for listener SHMs and the `fpapp` split-ELF load buffer (`IMemRegion` `MemObjId`).
   - **`QTEE_PRIM_OP_MAP_REGION` (`cxt = 0x80000000, op = 0`) & Separate Refcounting Invariant**:
     - `QteeHandleCallback` resolves `MAP_REGION` across **all** active `QTEE_MEM_SLOT`s, returning `QTEE_MAPPING_INFO` and creating a distinct `map_id` whose `RefCount` is tracked **separately from `MemObjId`**.
     - `QTEE_OBJ_OP_RETAIN (0xFFFE)` and `QTEE_OBJ_OP_RELEASE (0xFFFF)` adjust only the targeted `map_id` or `MemObjId` refcount. `SHM_BRIDGE_DELETE` + `MmFreeContiguousMemorySpecifyCache` occurs **only** on explicit `DadaFpQteeFreeMemObj` or `DadaFpQteeCleanup()`—never inside a TZ callback `RELEASE`, preventing premature use-after-free of host DMA memory.

### 2.2 `CAppLoader` (`UID 122`), Split-ELF Reassembly, & `QSEECom_send_cmd`

Disassembled from `libQSEEComAPI.so` (`0x9d90..0xab9c`, `0xbe80..0xbee8`):

1. **TA Naming Discrepancy (`fpapp` vs `fingerpr_da`)**:
   - `libqc_hal.so` `get_qfp_tz_fname()` (`0x856fc`) contains a static map `"dada" -> "fingerpr_da"`. However, `/vendor/firmware_mnt/image/` on retail `dada` contains **only `fpapp.mdt` (`4,752` B) + `fpapp.b00..b08`** (9 ELF64 `ET_DYN` segments: `b00` 568 B, `b01` 45,580 B R/E, `b02` 212 B RW, `b03` 432 B RW, `b04` 6,344 B RW, `b05` 304 B DYNAMIC, `b06` 14,016 B RW, `b07` 432 B, `b08` 4,184 B sig/hash), and `mfp-daemon` `CheckSensorID_QCOM` explicitly loads `"fpapp"`. **On Windows, always lookup/load `"fpapp"`.**

2. **Session & TA Load Sequence**:
   - `QTEE_ROOT_OP_REG_WITH_CRED` (`obj = 1, op = 5, counts = 0x1100`: `OI[0] = 0 -> OO[0] = ClientEnvId`).
   - `IClientEnv::open` (`obj = ClientEnvId, op = 0, IB[0] = u32 122 (0x7A) -> OO[0] = AppLoaderId`).
   - **`lookupTA`** (`obj = AppLoaderId, op = 2, counts = 0x1011`):
     - `IB[0]`: `"fpapp"` (**5 bytes, NO trailing NUL**)
     - `OB[0]`: `u32 state_out` (`2 -> 1`, `1 -> 2`, else `0`)
     - `OO[0]`: `AppObjId`
   - **Split-ELF `p_offset` Reassembly (`FpProtoReassembleSplitElf`)**:
     - Read `.mdt` (or `.b00`, which contains the ELF header + program headers).
     - Inspect `e_ident[4]`: `EI_CLASS == 1` (ELF32: `e_phoff@0x1C`, `e_phnum@0x2C`, 32 B phdr, `p_offset@0x04`) or `EI_CLASS == 2` (ELF64: `e_phoff@0x20`, `e_phnum@0x38`, 56 B phdr, `p_offset@0x08`).
     - Place each segment `i = 1 .. e_phnum - 1` (`.b%02d`, `.b01..b08`) at exact **`phdr[i].p_offset`** (zero-filling any gaps up to `p_offset + seg_len`; rejecting `e_phnum == 0`, integer overflow, or OOB header offsets). Never use `p_vaddr` or sequential concatenation without `p_offset`.
   - **`loadFromBuffer`** (`obj = AppLoaderId, op = 0, counts = 0x1101`):
     - Allocate `QTEE_MEM_SLOT` (`TaMemObjId`) holding the reassembled ELF, then invoke `CAppLoader`:
     - `IB[0]`: `"fpapp"` (5 bytes, **no NUL**), `IO[0] = TaMemObjId`, `OO[0] = AppObjId`.

3. **`QSEECom_send_cmd` (`op = 0, counts = 0x0424` = `4 BI, 2 BO, 4 IO, 0 OO`)**:
   Invoked on `AppObjId` (with optional fallback probe via `IAppClient::getAppObject` `op = 0, counts = 0x0101` / `0x1101` if `AppObjId` needs unwrapping):
   - `IB[0] = { req_buf, req_len }`
   - `IB[1] = { rsp_buf, rsp_len }` (zeroed or pre-filled `rsp_buf`, e.g., `56` B for `CheckSensorID_QCOM`, `262,144` B for `scanV1`)
   - `IB[2] = { NULL, 0 }`
   - `IB[3] = { &u32_is64, 4 }` (`u32_is64 = 1u` for AArch64 TA)
   - `OB[0] = { req_out_buf, req_len }`
   - `OB[1] = { rsp_out_buf, rsp_len }`
   - `IO[0..3] = { QTEE_OBJ_NULL, QTEE_OBJ_NULL, QTEE_OBJ_NULL, QTEE_OBJ_NULL }` (only `send_modified_cmd` populates `IO[0..3]`).

### 2.3 `CheckSensorID_QCOM`, `Qfp` Wire Framing, OpCode Table, & Stage 2 Codecs

#### A. `CheckSensorID_QCOM` (`mfp-daemon` `0x255f8..0x25730`)
Uses a `56`-byte zero-initialized buffer in-place (`req_len = rsp_len = 56`):
- **Request**: `+0x08 u64 = 4` (probe sub-command), `+0x10 u32 = 1` (sensor index).
- **Response**: `+0x18 u64 chip_id` (expected **`0x02400100`** for `qfs4008`; success determined by `QSEECom_send_cmd == 0`).

#### B. `Qfp` Common Wire Framing (`libqc_hal.so` `QfpTz::qfpCommand` `0x8a1b0`)
- `QfpTz::qfpCommand` executes `ldrh w9, [x23]; str w9, [x23]`, masking `+0x00..+0x03` to the **16-bit `cmd_id`** (zero-extended `u32`).
- Request header: `+0x00 u32 cmd_id`, `+0x04 u32 version`, payload, trailing `u64 request_id` (`getTimeMs()`).
- Common response prefix: `+0x00 s32 status` (`0 = QFP_SUCCESS`), `+0x04 u32 supported_version`.
- Side effects: `300` (`identifyCapture`) and `309` (`generateChallenge`) trigger `setEncapsulatedKey()` if unset; `379`/`100` are allowed in container state `2`; `909`/`910` are gated by `IVV_ENABLE`.

#### C. Complete `QfpCommand` OpCode Table (`libqc_hal.so`)

| Operation / Method | Cmd ID (dec / hex) | Req Size (B) | Rsp Size (B) | Notes |
| --- | ---: | ---: | ---: | --- |
| `identifyCaptureV1..V4` | `300` (`0x12c`) | `128 / 224 / 224 / 232` | `1008 / 1016 / 1032 / 1032` | Triggers `setEncapsulatedKey` |
| `enrollBeginV3` | `301` (`0x12d`) | `144` (V0/1/2: `64/136/136`) | `96` (V0/1/2: `20/92/96`) | Up to 5 `finger_ids` |
| `resetRecovery` / `V2` | `302` (`0x12e`) | `12 / 24` | `12 / 12` | Recovery reset |
| `setTS` | `306` (`0x132`) / `1000` | `52` | `8` | Timestamp sync |
| `getSensorPropsV2` / `V3` | `308` (`0x134`) | `8 / 16` | `492 / 492` | `V1`: `8 / 492` |
| `generateChallengeV2` | `309` (`0x135`) | `16` (V0: `8`) | `16` (V0: `16`) | Triggers `setEncapsulatedKey` |
| `revokeChallengeV2` | `310` (`0x136`) | `24` (V0: `16`) | `8` (V0: `8`) | |
| `updateTovfs` / `updateFromvfs` | `313` (`0x139`) | `344 + N` | `344 + N` | VFS calib/BGE/template sync |
| `enrollCancelContinue` / `V2` | `317` (`0x13d`) | `8 / 16` | `8 / 8` | |
| `airImageCaptureV2` | `318` (`0x13e`) | `24` | `268` | Verified in live unlock trace |
| `enrollCaptureV1..V3` | `322` (`0x142`) | `8 / 56 / 64` (V0: `4`) | `276` (V0: `272`) | Includes `touch_info[40]` |
| `enrollCommitV1` / `V2` | `323` (`0x143`) | `16 / 24` (V0: `16`) | `8 / 8` (V0: `4`) | Commits enrolled slot mask |
| `enrollCancelV1` / `V2` | `324` (`0x144`) | `8 / 16` (V0: `4`) | `8 / 8` (V0: `4`) | Cancels enrollment |
| `retrieveEnrolleeV1` / `V2` | `325` (`0x145`) | `48 / 56` (V0: `44`) | `144` | |
| `deleteEnrolleeV1` / `V2` | `326` (`0x146`) | `48 / 56` (V0: `44`) | `8` (V0: `4`) | |
| `deleteFingerV1` / `V2` | `327` (`0x147`) | `64 / 72` (V0: `60`) | `8` (V0: `4`) | |
| `closeFrameworkV1` / `V2` | `332` (`0x14c`) | `8 / 16` (V0: `4`) | `8` (V0: `4`) | Teardown |
| `calibAndTestV1` / `V2` | `335` (`0x14f`) | `32 + data_len` | `12 + data_len` | `ctrl=21, field=100` reads UID |
| `preEnrollV1` / `postEnrollV1` | `336` / `339` | `8` / `8` | `16` / `8` | Enrollment auth window |
| `retrieveIPCV1` / `V2` | `348` (`0x15c`) | `8 / 16` (V0: `4`) | `1292` (V0: `1288`) | Pulls `1280` B IPC msg buffer |
| `checkAsicStatusV1` / `V2` | `357` (`0x165`) | `8 / 16` (V0: `4`) | `12 / 12` (V0: `8`) | |
| `identifyFinalV1` / `V2` | `363` (`0x16b`) | — | — | Bio context teardown |
| `enrollTapInitV1` / `FinalV1` | `364` / `365` | `28 / 40` | `292` | |
| `preTieV1`/`postTieV1`, `preUntieV1`/`postUntieV1` | `368`/`370`, `371`/`373` | `12` | `24` / `12` | |
| `retrieveEnrolleeTiedFingerListV1/2` | `374` (`0x176`) | `52 / 64` | `216 / 216` | |
| `preUpdateQfsSettingV1` / `post...` | `375` / `376` | `12` | `24` / `12` | |
| `updateQfsSettingV1` / `V2` | `377` (`0x179`) | `168 / 176` | `12 / 12` | |
| `retrieveQfsSettingV1` / `V2` | `378` (`0x17a`) | `24 / 32` | `168 / 168` | |
| `openFrameworkV1` / `V2` | `379` (`0x17b`) | `1036 / 40` (V0: `1032`) | `148 / 160` (V0: `144`) | Multi-stage init loop |
| `loadBGEBins` / `unloadBGEBins` | `384` / `385` | `8 / 16` | `12` / `8` | `384` skipped if `vendorCode==15` |
| `activateContainer` / `queryInitStatus` | `403` / `404` | `8` | `8` | Multi-container control |
| `scanV0` | `900` (`0x384`) | `12` | `262144` | Legacy raw scan |
| `saveEnrollee` / `getEnrollee` | `905` / `906` | `63928 / 44` | `4 / 63928` | Raw template backup/restore |
| `getAsicConfig` / `setAsicConfig` | `907` / `908` | `8 / 748` | `744 / 4` | |
| `isIvvEnabled` / `setIvvConfig` | `909` / `910` | `4 / 8` | `8 / 4` | Gated by `IVV_ENABLE` |
| `getDebugData` / `V1` | `998` / `1107` | `68 / 72` | `131072` | Gated by `IVV_ENABLE` |
| `scanV1` / `scanV2` | `1101` (`0x44d`) / `255` | `16 / 20` | `262144` | Raw image export (`calibTest`) |
| `runDebugTestV1` | `1106` (`0x452`) | `2060` | `2060` | |

#### D. Exact Stage 2 Struct Offsets (Little-Endian ARM64)

1. **`calibAndTestV2` (`335 = 0x14f`) — Read Sensor UID**:
   - Req (`70` B when `data_len = 38`): `+0x00 u32 cmd_id=335`, `+0x04 u32 version=2`, `+0x08 u32 deviceId=1`, `+0x0c u32 controlId=21`, `+0x10 u32 data_len=38`, `+0x14 u32 pad=0`, `+0x18 u64 request_id`, `+0x20..+0x45` `field_mfg_accessor_format` (`+0x00 u16 op=11`, `+0x02 u16 progress=0`, `+0x04 u16 field_id=100`, `+0x06..+0x25 char uid[32]`).
   - Rsp (`50` B): `+0x00 s32 status`, `+0x04 u32 supported_ver`, `+0x08 u32 out_length=38`, `+0x0c..+0x31` `out_data[38]` (NUL-terminated `uid[32]` at **`rsp + 0x12`**).

2. **`openFrameworkV2` (`379 = 0x17b`)**:
   - Req (`40` B): `+0x00 u32 cmd_id=379`, `+0x04 u32 version=2`, `+0x08 u32 stage` (starts at `1`), `+0x0c u32 0`, `+0x10 u64 0`, `+0x18 u32 retry_counter`, `+0x1c u32 0`, `+0x20 u64 request_id`.
   - Rsp (`160` B): `+0x00 s32 status`, `+0x04 u32 supported_ver`, **`+0x08..+0x93 u8 framework_info[140]`** (whose **first 4 bytes `+0x08..+0x0B` are `uint8_t tz_version[4]`**), **`+0x94 u32 next_stage`**, **`+0x98 s32 retry_counter`**, `+0x9c u32 reserved`. Loop updates `stage = next_stage` (or `retry_counter` if `next_stage == stage`) until `next_stage == 0` or `status != 0`.

3. **`getSensorPropsV3` (`308 = 0x134`)**:
   - Req (`16` B): `cmd_id=308, version=3, request_id`.
   - Rsp (`492` B): `status, supported_ver`, `+0x08..+0x1eb` `sensor_properties_v2[484]` (`+0x08 u32 chip_id`, `+0x0c char serial_no[32]`, `+0x2c char otp_serial[32]`, `+0x4c u32 strength`, `+0x50 u32 nav_gestures`, `+0x54 s32 max_enrollments`, `+0x58 char hw_ver[64]`, `+0x98 char fw_ver[64]`, `+0xd8 char sw_ver[256]`, `+0x1d8..+0x1e8 s32 loc_x, loc_y, loc_w, loc_h, shape`).

4. **`retrieveIPCV2` (`348 = 0x15c`)**:
   - Req (`16` B): `cmd_id=348, version=2, request_id`. Rsp (`1292` B): `status, supported_ver, +0x08 u32 num_msg, +0x0c..+0x50b u8 msg_buf[1280]`.

5. **`identifyCaptureV4` (`300 = 0x12c`)**:
   - Req (`232` B): `cmd_id=300, version=4`, `+0x08 u32 flags`, `+0x0c..+0x4f u8 fido_request[68]` (opaque), `+0x50..+0x74 char enrollee_id[37]`, `+0x75..+0x77 pad[3]`, `+0x78 u64 timeout_or_challenge`, `+0x80 u32 identify_type`, `+0x84 u32 touch_or_wakeup`, `+0x88..+0xd7 u8 auth_token[80]`, `+0xd8 u32 num_touch_info`, `+0xdc u32 lock_mode`, `+0xe0 u64 request_id`.
   - Rsp (`1032` B): `status, supported_ver`, `+0x08..+0x18f match_response[392]` (`+0x08 u32 matched`, `+0x0c char enrollee_id[37]`, `+0x31 char finger_id[16]`, remainder opaque), `+0x190..+0x39f fido_result[528]` (opaque), `+0x3a0..+0x3ef auth_token[80]`, `+0x3f0 u32 identify_type`, `+0x3f4 u32 tz_h2fm_state`, `+0x3f8 u32 lockout_type`, `+0x3fc pad`, `+0x400 u64 lockout_remaining_ms`.

6. **Enrollment (`301`, `322`, `323`, `324`)**:
   - `enrollBeginV3` (`301`): Req `144` B (`cmd_id=301, version=3, +0x08 s32 session_mode, +0x0c u32 num_fingers<=5, +0x10 char enrollee_id[37], +0x35 char finger_ids[5][16], pad[3], +0x88 u64 request_id`); Rsp `96` B (`status, supported_ver, num_fingers, finger_ids[5][16], +0x5c s32 info`).
   - `enrollCaptureV3` (`322`): Req `64` B (`cmd_id=322, version=3, +0x08 u32 flags, +0x0c 0, +0x10 u8 touch_info[40], +0x38 u64 request_id`); Rsp `276` B (`status, supported_ver, +0x08..+0x113 u8 enroll_result[268]` opaque at HAL boundary).
   - `enrollCommitV2` (`323`): Req `24` B (`cmd_id=323, version=2, +0x08 u64 slot_mask, +0x10 u64 request_id`); Rsp `8` B.
   - `enrollCancelV2` (`324`): Req `16` B (`cmd_id=324, version=2, +0x08 u64 request_id`); Rsp `8` B.

7. **`scanV1` (`1101 = 0x44d`)**:
   - Req (`16` B): `cmd_id=1101, version=1, +0x08 s32 arg1, +0x0c s32 arg2`.
   - Rsp (`262,144` B): `0x264` (`612` B) header (`+0x00 s32 status, +0x04 u32 reserved, +0x08 u32 image_count <= 10, +0x0c..+0x14b image_v1 images[10]` [32 B stride: `+0x04 u32 frame_id, +0x0c u32 data_len, +0x10 u64 data_offset`], `+0x14c..+0x263 scan_touch_s touch[10]` [28 B stride]).
   - **Mandatory Bounds Checks**: Validate `rsp_len >= 0x264`, `image_count <= 10`, **`data_offset >= 0x264`**, and overflow-safe 64-bit bounds **`data_offset <= rsp_len && data_len <= rsp_len - data_offset`**.

8. **`airImageCaptureV2` (`318 = 0x13e`) — Live Wire Confirmed**:
   - Req (`24` B): `+0x00 u32 cmd_id=318`, `+0x04 u32 version=2`, `+0x08 u32 flags`, `+0x0c u32 0`, `+0x10 u64 request_id`.
   - Matches live capture hex `3e010000 02000000 00000000 00000000 23654f00 00000000` (`flags=0`) and `... 10000000 ...` (`flags=0x10`); Rsp `268` B (`status=0, supported_ver=2, payload[260]`).

9. **`updateTovfs` / `updateFromvfs` (`313 = 0x139`)**:
   - Header (`344` B = `0x158`): `+0x00 u32 cmd_id=313` (req) / `s32 status` (rsp), `+0x04 u32 file_id`, `+0x08 u32 file_id_dup`, `+0x0c u32 total_size`, `+0x10 u32 vfs_mode` (`3`=delete), `+0x14 u32 vfs_state` (`1=START, 2=RETRY, 3=NEXT, 4=END`), `+0x20 file_name[32]`, `+0x40 file_path[256]`, `+0x140 u32 file_size` (`<= 0x708000`), `+0x148 u32 offset`, `+0x14c u32 buffer_size`, `+0x150 u64 tail_flag` (non-zero in valid `updateFromvfs` rsp), `+0x158..` `chunk_data[buffer_size]`. Validate `offset + buffer_size <= file_size`; cap Stage 2 chunk size at `<= 4096` B.

#### E. Explicitly Flagged TA-Internal Unknowns
Because the signed `fpapp` ELF was not disassembled, three behaviors remain **TA-internal / unverified until live Stage 2 SMCInvoke trace on Windows**:
1. Exact QUP SE1 (`36..39`) vs SE4 (`48..51`) assignment inside `fpapp`.
2. Exact runtime listener IDs invoked by `fpapp` during `QSEECom_start_app` / `openFrameworkV2` (e.g., FS `10`, GPFS `28672`, Time `11`, RPMB `8192`).
3. Whether production-fused retail `fpapp` permits `scanV1 (1101)` / `getDebugDataV1 (1107)` raw image export outside factory calibration mode.

### 2.4 `qseecomd` Listener Registry, `dada_modem` Coexistence, & Calibration/BGE Flow

1. **Complete `qseecomd` Listener Table (`CListenerCBO` UID `87 = 0x57`, `op = 0, counts = 0x0201`)**:

| Listener ID (dec / hex) | SHM Size (B) | Service Name | Android Backing Lib | HLOS Role |
| ---: | ---: | --- | --- | --- |
| `10` (`0x000a`) | `20,480` | File System Services | `libdrmfs.so` | Maps `/mnt/vendor/persist`, `/data/vendor/tzstorage/` |
| `11` (`0x000b`) | `20,480` | Time Services | `libdrmtime.so` | `clock_gettime`, `gmtime_r`, `libtime_genoff.so` |
| `4352` (`0x1100`) | `20,480` | GP Request Cancel | `libGPreqcancel.so` | GlobalPlatform cancellation |
| `8192` (`0x2000`) | `25,600` | RPMB System Services | `librpmb.so` | UFS RPMB BSG frames |
| `8193` (`0x2001`) | `262,144` | GPT System Services | `libgpt.so` | GPT partition queries |
| `12288` (`0x3000`) | `20,480` | SSD System Services | `libssd.so` | Secure Software Download keystore |
| `28672` (`0x7000`) | `516,096` | GPFS Services | `libdrmfs.so` | GP Trusted Storage |
| `36864` (`0x9000`) | `25,600` | Interrupt Services | `libqisl.so` | `QISListener` |
| `45056` (`0xb000`) | `1,024` | Secure Processor | `libspl.so` | SPU listener |
| `49152` (`0xc000`) | `25,600` | Output Protection | `libops.so` | Display/HDCP OPS |

*(Note: `hlosminkdaemon` only serves `/dev/socket/hlos_mink_opener`, and `ssgtzd` handles modem/QRTR Mink services; neither registers fingerprint `/dev/qseecom` listeners.)*

2. **`dada_modem` Coexistence & Concurrency Rules**:
   - QTEE listener IDs are **system-wide singletons**. If `dada_modem_service.exe` already registered `10`/`8192`/`28672`, a second driver calling `QCOM_SCM_FN_QSEOS_DEREG_LISTENER(8192)` would break `dada_modem`, and a second `register_listener` returns `-99`.
   - **Rule**: `dada_fp.sys` **NEVER** blindly calls `QSEOS_DEREG_LISTENER(8192)`. Listener creation is opt-in/dynamic via `DADA_FP_DIAG_LISTENER_CREATE_IOCTL`, records exact `QteeResult`, and logs every inbound `QTEE_MSG_CALLBACK` `(Cxt, Op, Counts, ListenerId, cmd_id)` into a kernel diagnostic ring buffer exposed by `DADA_FP_DIAG_SNAPSHOT_IOCTL`.
   - **Concurrency Rule**: Hold `InvokeMutex` only during a single `DadaFpQteeInvoke()` transaction—**never** while waiting on finger touch or `qbt_ipc`.

3. **Calibration & BGE Flow (`/mnt/vendor/persist/fingerprint/`) & Per-Device Private Asset Policy**:
   - **CRITICAL — Per-Device Private Data (NEVER Commit or Push to Git)**:
     - Everything under `/mnt/vendor/persist/fingerprint/` is **factory-calibrated per individual phone** (bound to each unit's OLED panel + ultrasonic `qfs4008` assembly, sensor UID, and BGE background profiles) and may contain per-device biometric calibration/storage state.
     - `/vendor/firmware_mnt/image/fpapp.mdt` + `fpapp.b00..b08` are proprietary Qualcomm/Xiaomi signed TA images.
     - **Strict Repository Rule**: Neither `persist/fingerprint/*` nor `fpapp.*` may **ever** be `git add`ed, committed, or pushed to any remote repository. Always stage local copies exclusively under gitignored `/scratch/` (verified `.gitignore: /scratch/`) and deploy them directly to the target device's local Windows path (e.g., `C:\Dada\fp\firmware\` and `C:\Dada\fp\persist\fingerprint\`). Every user/device must extract their own unit's files from their own Android installation.
   - **Verified Per-Unit Calibration File Inventory (`/mnt/vendor/persist/fingerprint/`)**:
     | Relative Path | Size (B) | Role | Scope |
     | --- | ---: | --- | --- |
     | `persist_storage.bin` | `1,472` | QFP persistent state & calibration metadata (updated on auth) | Per-device private (NEVER commit) |
     | `bge_counters.bin` | `72` | Background-estimation (BGE) slot counters | Per-device private (NEVER commit) |
     | `meta/bge_00000000.dat` .. `bge_00000007.dat` | `8 x 292,936` | Factory & adaptive ultrasonic BGE reference frames | Per-device private (NEVER commit) |
     | `QFPtest.txt` | `7` | Factory QFP test marker | Per-device private (NEVER commit) |
     | `jiiov/` | dir (empty) | Unused optical vendor placeholder on `qcom_us` units | N/A |
   - **Verified TA Firmware Inventory (`/vendor/firmware_mnt/image/fpapp.*`)**:
     - `fpapp.mdt` (`4,752` B) + `fpapp.b00..b08` (`568`, `45,580`, `212`, `432`, `6,344`, `304`, `14,016`, `432`, `4,184` B; proprietary signed TA — NEVER commit).
   - **Self-Extraction Command (from each user's own rooted Android via ADB)**:
     ```bash
     mkdir -p scratch/fp-android-dump/runtime_assets/{firmware,persist_fingerprint}
     adb shell "su -c 'tar -cf - -C /vendor/firmware_mnt/image fpapp.mdt fpapp.b00 fpapp.b01 fpapp.b02 fpapp.b03 fpapp.b04 fpapp.b05 fpapp.b06 fpapp.b07 fpapp.b08'" \
       | tar -xf - -C scratch/fp-android-dump/runtime_assets/firmware
     adb shell "su -c 'tar -cf - -C /mnt/vendor/persist/fingerprint .'" \
       | tar -xf - -C scratch/fp-android-dump/runtime_assets/persist_fingerprint
     ```
   - **Runtime Loading Behavior**: `QfpConfig::init()` sets `mVendorCode = 15`. Inside `QfpTz::qfp_init` (`0x86b14`), when `vendorCode == 15`, `libqc_hal.so` **skips `loadBGEBins (384)`** and relies on `updateTovfs`/`updateFromvfs (313)` (`vfs_calib.dat`, `vfs_bge.dat`, `vfs_tmplt.dat`) plus TZ-side persist storage (`libdrmfs` listener `10` / `28672` mapping `/mnt/vendor/persist/fingerprint/`).

---

## 3. Architecture Recommendation (Route A vs Route B) & Blocker Analysis

### 3.1 Comparison Matrix

| Dimension | Route A: Match-in-TEE (`fpapp` + Custom WBDI & WinBio Adapters) | Route B: Raw 500 DPI 8-bit Grayscale Export (`scanV1` + Built-in Windows Adapters) |
| --- | --- | --- |
| **Biometric Pipeline Quality** | **Full Qualcomm ultrasonic pipeline** in `fpapp`: applies factory BGE calibration (`bge_00000000..0007.dat`, `persist_storage.bin`), thermal/aging compensation, and anti-spoofing. | Requires `scanV1 (1101)` / `getDebugDataV1 (1107)` export **plus** reverse-engineering/re-applying BGE background subtraction & 500 DPI normalization if frames are raw/uncalibrated. |
| **Production TA Gating** | **Guaranteed active path**: `openFramework (379)`, `enroll* (301/322/323/324)`, `identifyCapture (300)`, `retrieveIPC (348)` are the live retail unlock path on `dada`. | **High risk**: `fingerprint.qcom_us.so` marks `onCaptureImage` / `onCaptureDebugData` unsupported on Android T+; `getDebugData*` is `IVV_ENABLE`-gated; retail fused `fpapp` may deny `scanV1 (1101)`. |
| **QUP SPI & Clocks** | Handled inside TZ (`fpapp`); zero HLOS SPI driver. | Same (TZ owns SPI). |
| **Power / GPIO / QTEE** | `dada_fp.sys` implements `ldob9` + GPIOs `76/111/85` + `SMCINVOKE` + `CAppLoader` + CBO listeners. | Same QTEE/power stack needed to load `fpapp` and run `scanV1`. |
| **`WbioSrvc` Complexity** | Custom `dada_fp_{sensor,engine,storage}.dll` (`SensorMode=2`, `SystemSensor=1`, `VirtualSecureMode=0`). | Built-in `WinBio{Sensor,Engine,Storage}Adapter.dll` (`SensorMode=1`) using standard `WINBIO_BIR` + `WINBIO_BDB_ANSI_381_*` **if** `scanV1` yields clean 500 DPI frames. |

### 3.2 Evidence-Backed Recommendation

1. **Primary Architecture: Route A (Match-in-TEE via `fpapp` + Custom WBDI + WinBio Sensor/Engine/Storage Adapters)**.
   - Retail `dada` ships `fpapp`, `bge_00000000..0007.dat`, and `persist_storage.bin` specifically for `fpapp` Match-in-TEE, avoiding re-implementation of Qualcomm's proprietary ultrasonic BGE subtraction and anti-spoof pipeline.
2. **Early Stage 2 Fallback Gate (`scanV1 (1101)` Probe)**:
   - Immediately after Stage 2 brings up power, `fpapp` load, `openFrameworkV2 (379)`, `getSensorPropsV3 (308)`, and `calibAndTestV2 (335)` UID verification (`1420301000002A4BD0B497`), run **`dada_fp_cli.exe scan-probe`** (`scanV1 1101`).
   - `fp_wbdi_codec.{h,c}` already implements a `WINBIO_BIR` + `WINBIO_BDB_ANSI_381_{HEADER,RECORD}` builder, so if `scanV1` returns clean 500 DPI 8-bit grayscale frames on retail `dada`, Route B can be toggled in `dada_fp.inf` (`SensorMode = 1` + built-in Microsoft adapters) as a rapid Stage 3 bring-up fallback.

### 3.3 Concrete Blocker Analysis & Mitigations

| Blocker | Root Cause | Concrete Mitigation |
| --- | --- | --- |
| **1. Power / GPIO / PDC & SPI** | Legacy `qcom,qbt_handler` conflicts with Wi-Fi GPIO `79`; TLMM contains TZ-reserved QUP SE1/SE4 pins; PDC `0x0B220000` is XPU-protected; `HrVote` hardcodes `ENABLE=1`. | Use `/soc/xiaomi_fingerprint` pins only; map only the 3 `0x1000` pin pages (`76, 111, 85`); poll GPIO `85` at `PASSIVE_LEVEL`; implement `FpRpmhVoteLdo` with explicit `Enable`; never touch QUP SE1/SE4 or `0x00118014`. |
| **2. TA Filename Discrepancy** | `libqc_hal.so` references `"fingerpr_da"`, which does not exist on device. | Always load `/vendor/firmware_mnt/image/fpapp.mdt` + `.b00..b08` (`"fpapp"`, 5B no NUL) via `CAppLoader` (`UID 122`). |
| **3. QTEE Buffer & Refcount Limits** | `dada-modem/qtee.c` uses `16 KiB` `InBuf`, lacks `CAppLoader`, only maps listener slots in `MAP_REGION`, and does not separate `map_id` vs `MemObjId` refcounts. | Implement `qtee_fp.c` with `768 KiB`/`384 KiB` persistent SHMs, `2 MiB` `IMemRegion` slot table, full `MAP_REGION` resolution, and separate `map_id` refcounts (free DMA only in `FreeMemObj`/`Cleanup`). |
| **4. Runtime CBO Listeners & `dada_modem`** | Exact `fpapp` listener calls (FS/Time/RPMB) are TA-internal; listener IDs are global singletons shared with `dada_modem`. | Never deregister `8192` unconditionally; support opt-in dynamic listeners (`dada_fp_cli.exe listener`), log all inbound `QTEE_MSG_CALLBACK` entries in a ring buffer, map FS listener (`10`/`28672`) to backed-up `persist_storage.bin`/`bge_*.dat`, and bridge RPMB to UFS RPMB if requested. |
| **5. `WbioSrvc` Match-in-TEE** | `VirtualSecureMode=1` fails because VBS is disabled (`prepare-dada-windows11.py`); custom DLLs must be installed outside `%13%`. | Set `SensorMode=2, SystemSensor=1, VirtualSecureMode=0`; deploy custom `dada_fp_{sensor,engine,storage}.dll` to `%SystemRoot%\System32\WinBioPlugIns\`, omit `PnpLockdown=1` in INF, and register `WbioSrvc\Databases\{...}`. |

---

## 4. Windows 11 ARM64 WBDI / WinBio Adapter & Driver Design

### 4.1 Driver Topology (`dada_fp.sys`, KMDF 1.33, `ROOT\DADAFP`)

`dada_fp.sys` is installed as `ROOT\DADAFP` (`devgen /add /bus ROOT /instanceid DADAFP /hardwareid ROOT\DADAFP`) with two device interfaces (`ExecutionLevel = WdfExecutionLevelPassive`, `SynchronizationScope = WdfSynchronizationScopeNone`):

1. **WBDI Interface (`GUID_DEVINTERFACE_BIOMETRIC_READER = {E2B5183A-99EA-4CC3-AD6B-80CA8D715B80}`)**:
   - `FILE_DEVICE_BIOMETRIC (0x44)`, `FILE_AUTOGENERATED_DEVICE_NAME | FILE_DEVICE_SECURE_OPEN`, `WdfDeviceIoBuffered`, SDDL `D:P(A;;GA;;;SY)(A;;GA;;;BA)`.
   - **KMDF SDK Header Shim**: `<winbio_ioctl.h>` references Win32 types absent from `<ntddk.h>`; define `DWORD`, `BYTE`, `HRESULT`, `BOOL`, `POINT`, `RECT`, and `SECURITY_MAX_SID_SIZE (68)` prior to `#include <winbio_ioctl.h>`.
2. **Diagnostic Control Device (`\Device\DadaFpDiag`, `\DosDevices\DadaFpDiag`)**:
   - `METHOD_BUFFERED` `CTL_CODE(FILE_DEVICE_UNKNOWN = 0x22, 0x800..0x80D, 0, 0)` defined in fixed-width `dada_fp_abi.h`:
     - `0x800` `SNAPSHOT` (power, GPIOs `76/111/85`, QTEE handles, listener trace ring, capture state, `chip_id`, `uid[32]`)
     - `0x801` `POWER` (`Enable`, `ResetPulse`, `PowerCycle`)
     - `0x802` `QTEE_INIT`
     - `0x803` `LOAD_TA` (`Name[32], ElfSize, ElfData[]`)
     - `0x804` `SEND_CMD` (`ReqLen, RspLen, Data[]`)
     - `0x805` `PROBE_ID` (`56` B `CheckSensorID_QCOM`)
     - `0x806` `READ_UID` (`335` `calibAndTestV2`)
     - `0x807` `SCAN_PROBE` (`1101` `scanV1`)
     - `0x808` `TRIGGER_FINGER` (software/FOD touch injection for Stage 2 capture tests)
     - `0x809` `LISTENER_CREATE`, `0x80A` `CB_WAIT`, `0x80B` `CB_REPLY`, `0x80C` `SHM_READ`, `0x80D` `SHM_WRITE` (max `65,536` B).

### 4.2 WBDI IOCTLs & Two-Step `PayloadSize` Probing

All WBDI IOCTLs enforce the **Two-Step `Output()` Probing Contract**: if `out_len < sizeof(ULONG)`, complete with `STATUS_BUFFER_TOO_SMALL`; if `sizeof(ULONG) <= out_len < needed_bytes`, write `*(PULONG)out = (ULONG)needed_bytes` and complete with `STATUS_SUCCESS`, `Information = sizeof(ULONG)`; otherwise copy `needed_bytes` and complete with `STATUS_SUCCESS`, `Information = needed_bytes`.

| IOCTL | Hex Code | Input (`sizeof`) | Output (`sizeof` on ARM64) | Behavior |
| --- | :---: | --- | --- | --- |
| `IOCTL_BIOMETRIC_GET_ATTRIBUTES` | `0x00440004` | None | `WINBIO_SENSOR_ATTRIBUTES` (`1580` B) | `ManufacturerName=L"Qualcomm/Xiaomi"`, `ModelName=L"QFS4008"`, `SerialNumber` (live UID or `L"1420301000002A4BD0B497"`), `FirmwareVersion={15,3}`, `SensorType=WINBIO_TYPE_FINGERPRINT`, `SensorSubType=WINBIO_FP_SENSOR_SUBTYPE_TOUCH`, `Capabilities=WINBIO_CAPABILITY_SENSOR`, **`SupportedFormatEntries >= 1`** (`{0x001B, 0x0401}` or vendor format matching `StorageAdapter::GetDataFormat`). |
| `IOCTL_BIOMETRIC_RESET` | `0x00440008` | None | `WINBIO_BLANK_PAYLOAD` (`8` B) | Cancels pending captures, resets sensor state. |
| `IOCTL_BIOMETRIC_CALIBRATE` | `0x0044000C` | None | `WINBIO_CALIBRATION_INFO` (`16` B) | Returns `PayloadSize = 16`, `WinBioHresult = S_OK` (or status). |
| `IOCTL_BIOMETRIC_GET_SENSOR_STATUS` | `0x00440010` | None | `WINBIO_DIAGNOSTICS` (`20` B) | Reports `WINBIO_SENSOR_READY` / `WINBIO_SENSOR_FAILURE` based on power & TA state. |
| `IOCTL_BIOMETRIC_CAPTURE_DATA` | `0x00440014` | `WINBIO_CAPTURE_PARAMETERS` (`32` B) | `WINBIO_CAPTURE_DATA` (`24` B + 8B-aligned `WINBIO_BIR` `32` B + `WINBIO_BIR_HEADER` `48` B + Vendor/ANSI-381 block) | Async cancelable capture; `WINBIO_BIR` sub-blocks strictly 8-byte aligned (`WINBIO_BIR_ALIGN_SIZE = 8`). |
| `IOCTL_BIOMETRIC_UPDATE_FIRMWARE` / `GET_SUPPORTED_ALGORITHMS` | `0x00440018` / `0x0044001C` | `WINBIO_UPDATE_FIRMWARE` / None | `WINBIO_BLANK_PAYLOAD` (`8` B) / `WINBIO_SUPPORTED_ALGORITHMS` (`20` B) | Structured `WINBIO_E_UNSUPPORTED_FIRMWARE_UPDATE` / `E_NOTIMPL`. |

### 4.3 Race-Free Cancelable `IOCTL_BIOMETRIC_CAPTURE_DATA`

`WbioSrvc` routinely cancels `IOCTL_BIOMETRIC_CAPTURE_DATA` on lockscreen dismissal, credential switch, or Modern Standby (`D0Exit`):
- **Queue / Cancel Pattern**: Validate `WINBIO_CAPTURE_PARAMETERS` and output buffer capacity first, then either:
  1. Forward to a dedicated **`WdfIoQueueDispatchManual`** (`PowerManaged = WdfFalse`, `EvtIoCanceledOnQueue`), with the `PASSIVE_LEVEL` worker pulling via `WdfIoQueueRetrieveNextRequest`; **and/or**
  2. Guard `dev->PendingCapture` with `WDFWAITLOCK` (`WdfExecutionLevelPassive`), call **`WdfRequestMarkCancelableEx(req, FpEvtCaptureCancel)`**, and on completion call **`WdfRequestUnmarkCancelable(req)`** under the lock—completing `req` **only if `unmark != STATUS_CANCELLED`** (if `STATUS_CANCELLED`, `FpEvtCaptureCancel` owns completion; **never double-complete**).
- **`D0Exit` / `IOCTL_BIOMETRIC_RESET` / `FileCleanup`**: Immediately signal abort event and purge/cancel all pending capture requests before returning.

### 4.4 `WbioSrvc` Custom Adapter DLLs, INF Rules, & Registry Layout

1. **Adapter DLLs (`dada_fp_sensor.dll`, `dada_fp_engine.dll`, `dada_fp_storage.dll`)**:
   - Export `WbioQuerySensorInterface` (`WINBIO_SENSOR_INTERFACE`, `280` B, V1), `WbioQueryEngineInterface` (`WINBIO_ENGINE_INTERFACE`, `360` B, V1), and `WbioQueryStorageInterface` (`WINBIO_STORAGE_INTERFACE`, `272` B, V1); `WINBIO_PIPELINE` is `80` B.
   - Route A Engine Adapter delegates `VerifyFeatureSet` / `IdentifyFeatureSet` / `CreateEnrollment` / `UpdateEnrollment` / `CommitEnrollment` to `fpapp` (`300`, `301`, `322`, `323`, `336`, `339`), while Storage Adapter maps WinBio `WINBIO_IDENTITY` + `WINBIO_BIOMETRIC_SUBTYPE` to `fpapp` `enrollee_id` / `finger_id`.
2. **INF Deployment (`dada_fp.inf`)**:
   - `[DestinationDirs]`: `DriverCopy = 13` (`dada_fp.sys` in DriverStore); `PlugInsCopy = 11,WinBioPlugIns` (`dada_fp_{sensor,engine,storage}.dll` in **`%SystemRoot%\System32\WinBioPlugIns\`**, where `WbioSrvc` resolves custom adapters).
   - **CRITICAL INF RULE**: **`dada_fp.inf` MUST OMIT `PnpLockdown=1`** because copying files to `%11%\WinBioPlugIns` outside `%13%` is rejected by `infverif`/PnP when `PnpLockdown=1` is present.
3. **Required Registry Keys**:
   - Under `[DadaFp.NT.HW]` (`AddReg=WinBio_AddReg`, `HKR,"WinBio\Configurations",...`):
     - `DefaultConfiguration` (`REG_DWORD`): `0`
     - `Configurations\0\SensorMode` (`REG_DWORD`): **`2`** (`WINBIO_SENSOR_ADVANCED_MODE`; toggle to `1` for Route B fallback)
     - `Configurations\0\SystemSensor` (`REG_DWORD`): **`1`** (required for Windows Hello logon/unlock)
     - `Configurations\0\VirtualSecureMode` (`REG_DWORD`): **`0`** (mandatory: VBS is disabled in `prepare-dada-windows11.py`)
     - `Configurations\0\DatabaseId` (`REG_SZ`): `"{7F2B4D10-8A54-4C9E-B1D3-90E1C2D4F5A0}"`
     - `Configurations\0\SensorAdapterBinary` (`REG_SZ`): `"dada_fp_sensor.dll"`
     - `Configurations\0\EngineAdapterBinary` (`REG_SZ`): `"dada_fp_engine.dll"`
     - `Configurations\0\StorageAdapterBinary` (`REG_SZ`): `"dada_fp_storage.dll"`
   - Under `HKLM,"SYSTEM\CurrentControlSet\Services\WbioSrvc\Databases\{7F2B4D10-8A54-4C9E-B1D3-90E1C2D4F5A0}"`:
     - `BiometricType = 8` (`WINBIO_TYPE_FINGERPRINT`), `Attributes = 1`, `AutoCreate = 1`, `AutoName = 1`, `InitialSize = 32`, `Format = "{7F2B4D11-8A54-4C9E-B1D3-90E1C2D4F5A0}"` (matching `StorageAdapter::GetDataFormat`), `FilePath = ""`, `ConnectionString = ""`.

### 4.5 Build, ARM64 PE Linker Rules, & Test-Signing Constraints

- **Kernel Driver (`dada_fp.sys`)**: `clang-18 --target=aarch64-windows-msvc -ivfsoverlay ... -std=c17 -Os -Wall -Wextra -Werror -ffreestanding -fno-builtin -nostdinc -fstack-protector-strong`; `ntoskrnl-native.lib` via `native_kernel_imports.py` + `llvm-dlltool-18 -m arm64`; strip `.impcall` from static libs; link `lld-link-18 /entry:DadaFpEntry /machine:ARM64 /subsystem:native,10.0 /driver /nodefaultlib /dynamicbase /nxcompat /integritycheck /release /tsaware:no /opt:ref /timestamp:0`.
- **Console CLI (`dada_fp_cli.exe`)**: freestanding C17, import libs via `llvm-dlltool-18 -m arm64` (`kernel32`, `ucrtbase`, `setupapi`/`cfgmgr32`, `winbio` — **never** link the hybrid ARM64X/EC `WinBio.lib` directly), `/machine:ARM64 /entry:mainCRTStartup /subsystem:console /nodefaultlib`.
- **WinBio Adapter DLLs (`dada_fp_{sensor,engine,storage}.dll`)**: freestanding C17 + minimal GS shim (`__security_cookie`/`__security_check_cookie`), `.def` exports, **`lld-link-18 /dll /entry:_DllMainCRTStartup /merge:.edata=.edat /machine:ARM64 /subsystem:windows`** (**NO `,10.0`** — explicit `,10.0` causes `STATUS_INVALID_IMAGE_FORMAT` on ARM64!), `/integritycheck`, verify 4-byte aligned export/import/IAT RVAs.
- **Test-Signing (`tools/sign-dada-fp.py`)**: Target Windows runs `bcdedit /set {default} testsigning on` with `dada-test.cer` in `LocalMachine\Root` & `LocalMachine\TrustedPublisher`. `osslsigncode` signs all PEs (`.sys`, `.exe`, `.dll`) with SHA256 and builds + signs a sorted ASN.1/DER CTL `dada_fp.cat` (`OSAttr = 2:10.0`). **Guardrail**: write temporary PEM key/cert files strictly inside `output/` (never inside `xiaomi15-woa/environment/diag-signing/`).

### 4.6 Stage 2 & Stage 3 Verification Plan

1. **Pre-Switch Host Verification (Linux)**:
   - Run `python3 tools/test-dada-fp.py --output artifacts/fp-host-tests-r1` (`clang-18 -fsanitize=address,undefined` covering split-ELF reassembly, all `Qfp` codecs, `fp_wbdi_codec`, and `fp_state` cancel/reset transitions).
   - Run `python3 tools/build-dada-fp.py --kit '/mnt/d/Windows Kits/10' --output artifacts/fp-build-r1`.
   - Run `python3 tools/sign-dada-fp.py --build artifacts/fp-build-r1 --output artifacts/fp-signed-r1 --allow-dirty`.
2. **Stage 2 Live Windows Bring-Up (after explicit user confirmation to switch to Windows)**:
   - Install `ROOT\DADAFP` + `dada_fp.inf` via `tools/windows11/install-fp.ps1`.
   - Run `dada_fp_cli.exe snapshot`, `power on`, `qtee-init`, `load-ta fpapp` (staged `.mdt` + `.b00..b08`), `probe` (`chip_id == 0x02400100`), `uid` (`1420301000002A4BD0B497`), `open-framework`, `props`, and `scan-probe` (`1101`).
   - Run `dada_fp_cli.exe listener` if `fpapp` emits CBO requests and inspect `DADA_FP_CB_TRACE` ring logs to confirm exact runtime listener IDs (FS/Time/RPMB).
   - Exercise WBDI IOCTLs (`0x00440004..0x00440014`) + async capture cancellation via `dada_fp_cli.exe wbdi-test`.
3. **Stage 3 Windows Hello Verification**:
   - Restart `WbioSrvc`, verify `WinBioEnumBiometricUnits` enumerates `QFS4008` (`SystemSensor=1`), test `WinBioCaptureSample` / `WinBioEnrollBegin`/`Capture`/`Commit` / `WinBioIdentify`, and verify Windows Hello Settings enrollment + lockscreen unlock (`rollback-fp.ps1` available for clean uninstall).

---

## 5. Live Bring-Up Verification & Production Implementation Notes (Completed)

All Stage 2 (QFS4008 hardware/QTEE) and Stage 3 (Windows Hello `WbioSrvc` + FOD visual overlay) milestones have been implemented and verified live on Xiaomi 15 (`dada`, Windows 11 ARM64). Several critical real-hardware discoveries differed from static Android predictions and are recorded below for maintainability:

### 5.1 Actual TrustZone TA Binary (`fingerpr_da`, NOT `fpapp`)
- Although `/vendor/firmware_mnt/image/fpapp.*` exists on `dada`, the **QFS4008 QFP TA** actually executed on `dada` is **`fingerpr_da`** (`fingerpr_da.mdt` + `.b00..b08`, TZ version **`3.0.3.40`**), matching `libqc_hal.so`'s `"dada" -> "fingerpr_da"` mapping.
- Both `fingerpr_da.*` and per-device `/mnt/vendor/persist/fingerprint/*` remain strictly **uncommitted** local runtime assets staged on Windows under `C:\Dada\fp\firmware\` and `C:\Dada\fp\storage\`.

### 5.2 Cross-Driver QTEE CBO Forwarding & `cb_iter` Callback Limit
- `dada_modem_service.exe` owns the global singleton QTEE CBO listeners (`10` FS, `8192` RPMB, `28672` GPFS). `dada_fp.sys` forwards inbound CBO requests to `dada_modem.sys` via `DADA_MODEM_QTEE_DISPATCH_CBO_IOCTL` (`0x80022060`).
- **Critical `tz_stat` 96-byte ABI**: `libdrmfs` (`lid=10`) expects a 96-byte `stat` response structure, and `dada_modem_service` maps `/mnt/vendor/persist/fingerprint` and `/data/vendor/misc/qti_fp/templates` under `C:\Dada\fp\storage\`.
- **RPMB Security Gate**: `dada_modem_service` permits read-only/authenticated RPMB command `0x0003` (`READ_DATA`) / write-counter queries needed by QTEE while **strictly blocking `0x0001` (`KEY_PROVISION`)**.
- **Cold-Boot Callback Budget (`cb_iter = 16384`)**: During `openFrameworkV2` (`stage=3`) on cold boot, `fingerpr_da` reads `8 x 292,936 B` BGE calibration files plus all enrolled `.QFS` templates (`~162 KB` each) and `contents.dat` (`~33 KB`) in `~16 KB` listener-10 chunks. With even 1 enrolled finger, total CBO callbacks exceed `256`. Both `dada_fp/qtee_fp.c` and `dada_modem/qtee.c` enforce a `16384`-iteration callback budget so cold boot never aborts mid-CBO (which would otherwise leave the TZ TA wedged in `qtee = -99`).

### 5.3 Hardware Finger-Down Signaling (`GPIO 111 / intr2`) & `qfp_touchinfo`
- `enrollCaptureV3 (322)` returns `resSt = -100` (`0x9c`) unless **both** of the following are satisfied:
  1. `num_touch_info = 1` with a valid 40-byte `qfp_touchinfo` (`touch_id = 1..10`, `state = 1`, `x = 679, y = 2488`, Unix ms timestamp).
  2. **TLMM GPIO 111 (`xiaomi,gpio_intr2`) is driven `HIGH` (`1`) during active capture and returned `LOW` (`0`) at idle** (`DADA_FP_POWER_REQ.Intr2Mode`, `FpHwSetIntr2`). QFS4008 polls this pin over SPI (`EriePlus_GetSensorState`).

### 5.4 KeyMint 3.0 + Isolated Windows Gatekeeper Auth Token Flow
- `fingerpr_da` enrollment (`301`/`322`/`323`) requires an HMAC-authenticated KeyMint/Gatekeeper HAT (`setEncapsulatedKey` + `verifyAuthToken`).
- **Android Isolation Rule**: Windows **never** touches Android's Gatekeeper `uid = 0`. `fp_client.c` binds KeyMint 3.0 (`UID 151 -> 150`, trying `keymaster64` `0x205` with `ver = 2` before one-shot `computeSharedHmac`) and Gatekeeper using a Windows-dedicated `uid = 0x57494E00` and handle stored in `C:\Dada\fp\storage\gk_handle.bin`.
- Every fresh TA load must invoke `SetStoragePath("0", "/data/vendor/misc/qti_fp/templates/")` (accepting `0` or `-300` before first `contents.dat`) so `EnrollCommit (323)` persists sealed `.QFS` templates cleanly.
- **Enrollment Lifecycle Hygiene**: `EnrollCommit (323)` receives `hat.user_id` (`*(uint64_t *)(hat + 0x10)`, matching `libqc_hal.so` `0x6bdbc`), and every enrollment completion, cancellation, or error calls `postEnrollV1 (339)` (+ `enrollCancelV2 (324)` on failure). If `EnrollBegin (301)` returns transient `-160` after an earlier session, `EngineCreateEnrollment` automatically resets via `enrollCancel` + `postEnroll` and retries `AuthVerify` + `EnrollBegin`.

### 5.5 WinBio Adapter & FOD Visual Indicator Overlay (`DadaFpOverlay`)
- All 3 WinBio Adapter DLLs (`dada_fp_sensor.dll`, `dada_fp_engine.dll`, `dada_fp_storage.dll`) share freestanding `fp_client.{h,c}` (using custom `fp_vfmt` instead of `ucrtbase` `snprintf`/`_vsnprintf`, which are absent on Windows ARM64 and cause `0x8007007F`).
- **`identifyCapture (300)` `match_response.matched` Codes** (verified against `libqc_hal.so` `QfpThreadMatch` `0x6fe00..0x6fee0`): `1` = matched enrolled finger; **`-1`** (`NO_MATCH`) / **`-12`** = real non-matching finger touch (must be forwarded as `WINBIO_E_UNKNOWN_ID` so Windows Hello "Add another finger" advances from duplicate-check into enrollment and lockscreen flashes rejection); `-16` = empty glass; `-3` = partial/low coverage; `-2`/`-100` = idle (keep polling).
- Samples are packed into `WINBIO_BIR->VendorDataBlock` (`DADA_FP_SAMPLE_PAYLOAD`); persistent WinBio records live in `C:\Dada\fp\storage\winbio_db.bin` and synchronize deletions with TZ `deleteFinger (327)`.
- **`dada_fp_overlay.exe` (`DadaFpOverlay` SYSTEM Service)**: Polls `DADA_FP_DIAG_OVERLAY_IOCTL` (`0x00222048`) and spawns click-through `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST` `PerMonitorV2` UI workers on **both** `winsta0\default` (Desktop/Settings) and `winsta0\winlogon` (Lock Screen / Sign-in), rendering the ultrasonic FOD ring & 0%–100% enrollment progress arc at native `(600, 2036)` across all 4 `DMDO_*` screen orientations (`DMDO_90`: `sx = (1 - ny) * W, sy = nx * H`; `DMDO_270`: `sx = ny * W, sy = (1 - nx) * H`).
