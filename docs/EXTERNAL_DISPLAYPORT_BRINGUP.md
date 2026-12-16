# Xiaomi 15 (`dada`, SM8750) Native USB-C External DisplayPort Bring-Up

> Date: 2026-12-16  
> Target: Xiaomi 15 (`SM8750`, Adreno 830, DPU 12.0, Windows 11 ARM64 `26300.9974`)  
> Drivers: `dada_power.sys` (`26.12.14.57`) + `qcdxkm8750.sys` (`32.0.8750.226`) + `QcdxVirtDisp.exe`

---

## 1. End-to-End Architecture

External DisplayPort over USB Type-C Alt-Mode on Xiaomi 15 is split cleanly across two cooperating open-source KMDF/WDDM kernel drivers with zero impact on the internal 120 Hz DSI0 OLED panel:

```text
Windows DWM / Desktop (VidPn Source 1 -> Target 1: D3DKMDT_VOT_DISPLAYPORT_EXTERNAL)
   │
   ├─► qcdxkm8750.sys (WDDM 3.2 KMD, 32.0.8750.224)
   │     • Segment 1 (256 MiB contiguous, SMMU 0x800/0x802 bypass) primary allocation
   │     • Dedicated DPU 12.0 external video-mode pipeline (0x0AE01000):
   │         SSPP_DMA2 (0x28000, max_linewidth=8192)
   │           ─► LM_2 (0x46000, Stage 0 opaque)
   │           ─► PINGPONG_2 (0x6B000, INTF_MUX=2)
   │           ─► INTF_0 (0x34000, INTF_DP video-mode timing engine)
   │           ─► MDP_DP_PHY_INTF_SEL (0x460 = 0x41: INTF0 <-> DP_PHY_0)
   │         Controlled exclusively by CTL_1 (0x16000, video mode CTL_TOP=0xF0000000)
   │         (Internal DSI0 keeps CTL_0 / LM_0-1 / INTF_1 / VIG0-3 / DMA0-1 / DMA4-5)
   │     • Kernel-to-kernel IOCTL via IoGetDeviceObjectPointer(\Device\DadaPower)
   │       + IoBuildDeviceIoControlRequest(DADA_POWER_DP_VIDEO_IOCTL = 0x80022018)
   │
   └─► dada_power.sys (KMDF 1.33, 26.12.14.16)
         • WCD939x@0e (I2C3 / QUP1_SE3) SBU1/SBU2 DP AUX routing (keep_usb=TRUE)
         • QMP v8 3nm Combo DP PHY/PLL (0x088E8000, phyRev=0x80000000)
         • DISPCC DPTX0 clocks (0x0AF00000: AUX / LINK / LINK_DIV / LINK_INTF / PIXEL0)
         • MDSS DP Controller (0x0AF54000, hwVer=0x10050001):
             DPCD + 256B I2C-over-AUX EDID + Link Training (CR/EQ) + MSA + SEND_VIDEO
             (TPG=0, BIST=0, TIMING_ENGINE_EN=0 so MDSS_DP consumes live DPU12 INTF_0 pixels)
```

---

## 2. Stage 1 Silicon Root Causes Solved (`dada_power.sys`)

1. **`REG_DP_INTR_STATUS` (`0x0AF54020`) ACK Bit Shift (`CONSECUTIVE_TIMEOUT`)**  
   Each AUX interrupt uses a 3-bit group `(3k=STATUS, 3k+1=ACK, 3k+2=MASK)`. Clearing interrupts with `0x09249248` wrote the STATUS bits instead of ACK bits, leaving AUX transfers stuck. Shifting to **`0x12492490` (`0x09249248 << 1`)** immediately enabled DPCD and I2C-over-AUX 256-byte EDID reads.
2. **`QMP_DP` `DP_PHY_PD_CTL` (`0x3C18`) PSR Power-Down Bit**  
   Upstream `qmp_v4_dp_aux_init()` writes `0x67`, whereas active TX (`qmp_combo_configure_dp_mode()`) explicitly omits `DP_PHY_PD_CTL_PSR_PWRDN (0x02)` (`0x65 | lane_bits`). Leaving bit 1 set kept high-speed TX lanes in PSR power-down and caused `CR=1, EQ=0`.
3. **`QMP_COM_PHY_MODE_CTRL` (`0x0000`) Mode Isolation**  
   Switching `QMP_COM_PHY_MODE_CTRL` to **`0x02` (`DP_MODE` only)** while pulsing `QMP_COM_RESET_OVRD_CTRL` around mode entry resolved high-speed TX equalization failure (`0x11` -> `0x07` full lock).
4. **TSYNC (`DP_PHY_CFG = 0x18 -> 2 ms -> 0x19`) Ordering vs `DISPCC`**  
   TX driver enable and TSYNC pulse must execute **after** `DISPCC_DPTX0_LINK_CBCR` and `DISPCC_DPTX0_LINK_INTF_CBCR` are active.
5. **`DISPCC_DPTX0_LINK_DIV` (`0x8200`) Default Divider**  
   Reset default was `0x03` (`div4`), preventing mainlink symbol clock lock. Setting `0x00` (`div1`) made `REG_DP_MAINLINK_READY` report `TPS1 (0x08)` and `TPS2 (0x10)` immediately.
6. **`REG_DP_TU` (`0x104C`) & Non-Widebus Live Pixel Input**  
   `REG_DP_TU` expects `tu_size - 1` (`63`, not `64`). For live DPU 12.0 `INTF_0` video, `REG_DP_TPG_MAIN_CONTROL=0`, `REG_DP_BIST_ENABLE=0`, `REG_DP_TIMING_ENGINE_EN=0`, and `REG_DP_INTF_CONFIG &= ~0x10` (non-widebus) are required before asserting `REG_DP_STATE_CTRL = 0x80 (SEND_VIDEO)`.
7. **HBR2 5.4 Gbps × 1-Lane Link Training**  
   On the tested Type-C USB 3.0 + HDMI dock, Lane 0 achieves full CR + EQ + Symbol Lock (`DPCD 0x202 = 0x07`, `0x204 = 0x01`) at **HBR2 5400 Mbps × 1-lane** (`4.32 Gbps` effective payload > `3.56 Gbps` required for `1920×1080@60Hz` 8bpc RGB888).
8. **`METHOD_BUFFERED` IOCTL Aliasing (`26.12.14.15` -> `.16`)**  
   In `DADA_POWER_DP_VIDEO_IOCTL`, input and output buffers alias `Irp->AssociatedIrp.SystemBuffer`; copying `DADA_POWER_DP_VIDEO_REQ` to a local struct before zeroing `rep` fixed `op=4` corruption.

---

## 3. Stage 2 DPU 12.0 & WDDM Integration (`qcdxkm8750.sys`)

### 3.1 Dedicated DPU 12.0 Pipeline (`qcdx_dpu.c`)

| Block | MDP Offset (`0x0AE01000+`) | Key Registers / Bits |
|---|---|---|
| `MDP_DP_PHY_INTF_SEL` | `0x00460` | `0x41` (`INTF0 = DP_PHY_0`, `PHY0 = INTF_0`) |
| `CTL_1` | `0x16000` | `CTL_TOP=0xF0000000` (video mode), `CTL_INTF_ACTIVE=BIT(0)`, `CTL_LAYER_ACTIVE=BIT(2)`, `CTL_PIPE_ACTIVE=BIT(2)`, `CTL_FETCH_PIPE_ACTIVE=BIT(2)`, `CTL_INTF_FLUSH=BIT(0)`, `CTL_FLUSH=BIT(24)\|BIT(8)\|BIT(31)\|BIT(17)` |
| `SSPP_DMA2` | `0x28000` | Single-pipe up to 8192 px wide, linear RGB + UBWC 5.0 Macrotile support, QoS/CDP initialized via `InitColdSsppPipe()` |
| `LM_2` | `0x46000` | `LM_OUT_SIZE=(H<<16)\|W`, `LM_BG_SRC_SEL_V12=0xC0C0`, Stage 0 `LM_BLEND0_OP=0x40000100`, `LM_BLEND0_FG_SRC_SEL_V12=0x0000C002` (`DMA2`), `LM_BLEND0_CONST_ALPHA_V12=0x03FF0000` |
| `INTF_0` (`INTF_DP`) | `0x34000` | `INTF_MUX(0x25C)=2` (`PINGPONG_2`), `INTF_PANEL_FORMAT=0x213F` (8bpc RGB888), `INTF_CONFIG=BIT(29)\|BIT(30)`, `INTF_CONFIG2=BIT(4)`, `INTF_FRAME_LINE_COUNT_EN=0x3`, `INTF_TIMING_ENGINE_EN=1` |

- **Resource isolation**: When physical DP is active, `QcdxDpuMaxMpoPlanes()` caps internal DSI0 to 3 MPO planes (`VIG0/1`, `VIG2/3`, `DMA0/1` + HW cursor `DMA4/5`), reserving `SSPP_DMA2` exclusively for `CTL_1 / LM_2 / INTF_0`.
- **IRQL-safe flipping**: `QcdxDpuDpFlip()` uses an atomic `Dp.Busy` fast-path (safe at `PASSIVE_LEVEL`, `DISPATCH_LEVEL`, and `DIRQL`) with a lock-free `PendingFlip` fallback drained by `QcdxDpuWork()`.
- **Clean shutdown ordering**: `QcdxPhysDpDisableStream()` always stops DPU `INTF_0` (`TIMING_ENGINE_EN=0` + 20 ms frame latch) *before* asking `dada_power.sys` to gate off `DISPCC` pixel/link clocks.

### 3.2 WDDM `Target 1` Integration (`qcdx_display.c`, `qcdx_memory.c`)

- **Cross-driver IOCTL**: Uses `IoGetDeviceObjectPointer(L"\\Device\\DadaPower")` + `IoBuildDeviceIoControlRequest` + `IoCallDriver` + `KeWaitForSingleObject` (matching `qcdx_iris_vpu.c` -> `\Device\DadaSmmu`; `ZwCreateFile` failed on the KMDF device object).
- **Segment 1 placement (`qcdx_memory.c`)**: When `a->VirtDisplay.PhysDpMode` is active, Target 1 primaries are placed in contiguous 256 MiB **Segment 1** (instead of Segment 2 Aperture) so `SSPP_DMA2` scans them out directly via SMMU bypass.
- **Real EDID & Modes**: `QcdxDisplayDeviceDescriptor(child == 1)` returns the 128/256-byte physical monitor EDID read over DP AUX; `VirtSourceModes` / `VirtTargetModes` expose the monitor's exact EDID timing as preferred mode.
- **Virtual Display Preserved**: When `PhysDpMode == FALSE`, existing `QcdxVirtDisp.exe on / stream / extend / restore` virtual display behavior remains 100% unchanged.

---

## 4. Live Silicon Verification Results (Xiaomi 15)

Hardware under test: Type-C USB 3.0 + HDMI dock + 1080p60 HDMI EDID sink (`EQV1080`) attached to Xiaomi 15 running Windows 11 ARM64.

- **Windows Monitor Enumeration (`WmiMonitorID`)**:
  - `DISPLAY\XMI0830\3&13031351&0&UID0_0` (`Xiaomi 15`, internal 1200×2670@120 Hz OLED)
  - `DISPLAY\EQV1080\3&13031351&0&UID1_0` (`EQV`, external 1920×1080@60 Hz physical DP/HDMI)
- **Live Telemetry (`QcdxVirtDisp.exe status`, 2.2 s apart)**:
  ```text
  VDISP: enabled=1 connected=1 active=1 visible=1 hdr=0 vsync=1 panelOn=1 oledBlank=0
         mode=1920x1080@60Hz flips=1255 vsyncs=26430 presentId=1256
  PHYDP: mode=1 active=1 edid=1 dpuIntf0=1 dma2Pipe=1 link=5400Mbpsx1 intfFrames=7701

  VDISP: enabled=1 connected=1 active=1 visible=1 hdr=0 vsync=1 panelOn=1 oledBlank=0
         mode=1920x1080@60Hz flips=1255 vsyncs=26563 presentId=1256
  PHYDP: mode=1 active=1 edid=1 dpuIntf0=1 dma2Pipe=1 link=5400Mbpsx1 intfFrames=7834
  ```
  - `intfFrames`: `+133` frames in `~2.2 s` (**exact 60.0 Hz**, matching `vsyncs` `+133` 1:1).
  - `dma2Pipe=1`: DWM Segment 1 primary surface actively attached to `SSPP_DMA2`.
- **`MDSS_DP` & `QMP` Status (`dada_power_cli.exe dpstat`)**:
  - `conn=1 active=1 cc=2 rate=5400Mbps lanes=1`
  - `mode=1920x1080@60Hz pclk=148500kHz H(bl=280,fp=88,sw=44) V(bl=45,fp=4,sw=5) edidLen=256`
  - `mlRdy=0x00008001` (`READY_FOR_VIDEO=1`), `intr2=0x10000001`
- **Internal 120 Hz OLED & System Stability (`QcdxTraceDump.exe`)**:
  - `DPU: enabled=1 ubwc=1 ubwcErr=0x00000000 gopFallbacks=0 fault=0` (`applied=24362 / queued=24362`)
  - Battery & PD charging healthy (`GAUGE(src=1)`, `Win32_Battery` active, `tbat=35.4 C`).

---

## 5. Usage & Known Notes

- **Connect external DP/HDMI monitor (Extended / Second Screen Only / Disconnect)**:
  ```cmd
  C:\Dada\M3\vulkan\QcdxVirtDisp.exe dpextend
  C:\Dada\M3\vulkan\QcdxVirtDisp.exe dpstream
  C:\Dada\M3\vulkan\QcdxVirtDisp.exe dpoff
  C:\Dada\M3\vulkan\QcdxVirtDisp.exe status
  ```
- **Warm-reboot with dock attached**: If Xiaomi 15 reboots while a bus-powered Type-C dock stays plugged in, the dock's PD controller may not re-enter DP Alt-Mode until the Type-C dock is unplugged for ~2 s and replugged (triggering a fresh ADSP USB-PD DP Alt-Mode negotiation).
- **Hot-reloading `qcdxkm8750.sys` without reboot**: Always run `pnputil /disable-device "ACPI\QCOM0F36\0"` *before* `pnputil /add-driver ... /install` (so the driver cleanly falls back to UEFI GOP and unloads without setting `DN_NEED_RESTART`), then `pnputil /enable-device "ACPI\QCOM0F36\0"`.

---

## 6. 2026-12-16 Production Hardening: USB 3.0 Coexistence, Hardware HPD (`USBC_PAN`), Reversible `CC1`/`CC2`, and OLED Sleep Fix

### 6.1 External DisplayPort + USB 3.0 Dock Coexistence & Hotplug (`dada_power.sys 26.12.14.57`)

1. **SM8750 3nm Combo DP PHY Parity with Android Golden (`0x088EB000`–`0x088EBC00`)**  
   - Captured full live 2-lane HBR2 register dump on stock Android (`CC2` Pin Assignment D) and achieved **0 diffs across all 139 non-zero registers** (`dp_phy` 33/33, `dp_ln_tx0` 39/39, `dp_ln_tx1` 0/0, `dp_pll` 67/67).
   - Identified mandatory SM8750 3nm registers missing from generic V6 tables:
     - `dp_ln_tx0/1`: `+0x034 = 0x60`, `+0x038 = 0x60` (3nm TX lane calibration), stock Xiaomi 15 `live.dts` swing/pre-emphasis tables.
     - `dp_phy`: `+0x074 = 0x10` and **`+0x0C8 = 0x22`** (required for `CC2`/`TX0` equalization lock; without `+0x0C8 = 0x22`, `CC2` fails EQ `0x11` while `CC1` passes `0x17`).
   - Preserved `QMP_COM_PHY_MODE_CTRL = 0x03` (Pin Assignment D: USB 3.0 + DP) and SW orientation `QMP_COM_TYPEC_CTRL = 0x02 (CC1) / 0x03 (CC2)` across AUX/EDID probe and video enable so live USB 3.0 dock devices (`PORTSC2 = 0x00000e03`) stay uninterrupted on both plug orientations.
2. **True Hardware HPD via ADSP `USBC_PAN` (`0xFF010016`) + Bare-Dock Phantom Display Fix**  
   - Parsed ADSP `USBC_PAN` `USBC_NOTIFY_IND` (`orient`, `mux`, `svid=0xFF01`, `pin=4`, `hpd`, `irq`) in `driver.c` / `pmic_client.c`.
   - Fixed ADSP lockstep `PAN` stall across driver reload by sending `DP_ALTMODE_PAN_ACK` before `DP_ALTMODE_PAN_EN`, retrying `UCSI` init when needed, and forcing `PanHpdState = 0` for detached / USB-only (`mux = 1`) / non-DP notifications.
   - Added bare-dock safeguard in `dp_phy_ctrl.c` (`DPCD[0x005]` branch + `DPCD[0x200]` `sink_cnt == 0` with no EDID) and gated `DADA_DP_VID_OP_STATUS` / `PROBE_EDID` on `PanHpdState` so a powered Type-C HDMI dock with cached bridge EDID never triggers a phantom monitor when no HDMI sink is attached.
3. **Real Multi-Mode EDID Parsing (`qcdx_edid.h`, `qcdx_display.c`)**  
   - Extracts real DTD + CTA-861 VIC + Standard/Established Timings from 128/256-byte EDID blocks and filters modes against active link capacity (`5400 Mbps × 1-lane = 4.32 Gbps`, max pixel clock `180 MHz`: supports up to `1920×1200@60Hz` and `1920×1080@72Hz`).
4. **Live Silicon Verification (`dada_power 26.12.14.57` + `qcdxkm8750 32.0.8750.226`)**  
   - **Live video + USB 3.0 coexistence**: `PHYDP: mode=1 active=1 edid=1 dpuIntf0=1 dma2Pipe=1 link=5400Mbpsx1 intfFrames=9212`, `mlRdy=0x00008001`, `PORTSC2=0x00000e03`, Windows enumerates `Generic Monitor (AOC28E850.HDR)` (`DISPLAY\IDVED11`) at `1920×1080@72Hz` alongside live Kingston USB 3.0 flash drive.
   - **Bare-dock & HDMI hotplug/unplug verified on hardware**:
     - Bare dock attached (no HDMI plug) → `USBC_PAN: orient=0 mux=3 svid=0xff01 pin=4 hpd=0 known=1`, `VDISP: connected=0`, U-disk online (`PORTSC2=0x00000e03`), zero phantom monitor.
     - Plug HDMI dummy plug into live dock → `AOC28E850.HDR` auto-detected within ~2 s, U-disk unaffected.
     - Unplug HDMI dummy plug from live dock → `AOC28E850.HDR` auto-removed within ~2 s (`USBC_PAN cnt=4 hpd=0`), `QMP` returns to `mode00=0x01`, U-disk unaffected.
5. **Known Follow-Up (2-Lane HBR2 Physical Lane 1 — `.58`–`.62` Systematic Elimination)**:  
   - Physical Lane 0 (`SSTX2` on `CC1`, `SSTX1` on `CC2`) locks `CR+EQ+SYM_LOCK` (`0x07`) at 5400 Mbps on both orientations, whereas Physical Lane 1 (`SSRX2` on `CC1`, `SSRX1` on `CC2`) currently stops at `CR=1, EQ=0` (`0x17`) on Windows across RBR/HBR/HBR2 despite 0 diffs across all 139 `dp_phy`/`dp_ln_tx0`/`dp_pll` registers and `LANE_MAPPING` (`0xE4`/`0xE1`) proving `MDSS_DP` outputs valid TPS2 on both logical lanes.
   - **Verified Negative Results (`.58`–`.62`, all returned `0x17` with USB 3.0 `PORTSC2=0x00000e03` preserved)**:
     - `dp_link 0x200..0x76C` & `usb3_dp_com 0x000..0x01F`: 0 functional diffs vs Android 2-lane HBR2 golden dump.
     - **RPMh Power Rails (`.60`–`.61`)**: `ldod2` (`0x43000`, `vdda-0p9`) voted `912 mV` (`rc=0`), `ldog3` (`0x44000`, `vdda-1p2`) voted `1200 mV` (`rc=0`), and `mx.lvl` (`0x30010`, `vdd_mx`) voted ARC level `7` (`>= 0x180`, `rc=0`) — all still `0x17`.
     - **QMP USB3 / PCS / GPIO61 / Reset / Order (`.60`–`.62`)**: `GPIO 61` alt func 1 + `QMP_COM_TYPEC_CTRL=0x00`, `COM_MODE=0x02` + `USB3_PCS` SW reset (`0x1E00=0x01`) & powerdown (`0x1E14=0x00`), `live.dts` `USB3_TXB/RXB` (`0x1800..0x1BFF`) + `0x14E4=0x21`/`0x18E4=0x05`/`0x2118=0xF8`/`0x213C=0x07`, `GCC_USB3_DP_PHY_PRIM_BCR` (`0x50008`) pulse, `DP_PHY+0x0C8` sweep (`0x11/0x22/0x33/0x44/0x88/0xFF`), upstream `TX_HIGHZ/TX_BIAS/TX_POL_INV` pre-`DP_PHY_CFG` order, and `1620/2700/5400 Mbps` — all still `0x17`.
     - **Key Signal Observation (`.62`)**: At TPS1 (`vs=0, pe=0`), `DPCD[0x202] = 0x00` (both lanes `CR=0`); at TPS2 (`vs=2, pe=0`), `DPCD[0x202] = 0x17` (Lane 0 `CR+EQ+SYM=7`, **Lane 1 transitions `0 -> 1` = real CR lock, only EQ/SYM fails**).
     - **Next Diagnostic Needed**: One-time stock Android `adb` live capture (while 2-lane HBR2 `0x77` is active) of the uncaptured blocks: `QMP USB3 (0x088E9000..0x088EAFFF)`, `DISPCC DPTX0 (0x0AF08040..0x0AF08250)`, `TCSR_USB3 (0x0F207000..0x0F207100)`, `GPIO 61 (0x0F13D000)`, and `DPCD 0x100..0x215` / `dmesg` LT log. `PROBE_EDID` remains safely at `ActiveLanes = 1` (up to `1920×1200@60Hz` / `1920×1080@72Hz`) on production `.57` until resolved.

### 6.2 Lock-Screen / Modern Standby OLED Black-Screen Fix (`qcdxkm8750.sys 32.0.8750.226`)

- **Root Cause**: When Windows locked the screen / entered Modern Standby (`DISPLAY\XMI0830` → `D3`), the LTPO command-mode panel could be idling at 10 Hz (`tePeriod = 100 ms`), exceeding `QcdxDpuPreparePanelOff()`'s fixed 35 ms drain wait and causing `DadaPanelPower(FALSE)` to fail/skip without retry—leaving the OLED frozen on the last frame (`panelOn=1 oledBlank=0`).
- **Fix (`qcdx_dpu.c`, `qcdx_display.c`, `qcdx_miniport.c`)**:
  - Extended `QcdxDpuPreparePanelOff()` drain wait to `max(200 ms, 2 * Period + 20 ms)` (capped at 1.5 s).
  - Updated `QcdxDisplaySyncPanelPowerLocked()` to drain DPU *before* DSI I/O, require only `QcdxPanelStartClocksLocked()` to issue MIPI DCS `0x28`, retry `DadaPanelPower(FALSE)` up to `25 × 10 ms` on `BUSY`/`TIMEOUT`, and add rate-limited worker retries (`250 ms`, max 10).
  - Blanked OLED in `SetTimingsFromVidPn` whenever `PathCount == 0` or `!active0` regardless of Target 1 state, and added `0xFC` power-transition trace events.
- **Verification**: User-verified on Xiaomi 15 (`qcdxkm8750.sys 32.0.8750.226`, `ConfigFlags=0`, `UbwcBootAttempts=0`): lock-screen cleanly powers off the OLED (`panelOn=0 oledBlank=1`) and wakes seamlessly with `gpuFault=0`, `ubwcErr=0`, `gopFallbacks=0`.
