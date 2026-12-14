# Xiaomi 15 (`dada`, SM8750) Native USB-C External DisplayPort Bring-Up

> Date: 2026-12-14  
> Target: Xiaomi 15 (`SM8750`, Adreno 830, DPU 12.0, Windows 11 ARM64 `26300.9974`)  
> Drivers: `dada_power.sys` (`26.12.14.16`) + `qcdxkm8750.sys` (`32.0.8750.224`) + `QcdxVirtDisp.exe`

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
