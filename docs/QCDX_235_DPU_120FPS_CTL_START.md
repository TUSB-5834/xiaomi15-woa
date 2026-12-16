# qcdxkm8750.sys 32.0.8750.235 — Full 120 FPS DPU Command-Mode On-Demand `CTL_START` & Zero-Coalescing Timers

- **Date**: 2026-12-16
- **Target**: Xiaomi 15 (`dada`, SM8750-AB, Adreno 830 R1 `0xD5000014`, DPU 12.0 `0xC0000000`, `1200x2670 @ 120 Hz` LTPO OLED CMD mode), Windows 11 ARM64 `26300.9974`
- **Driver**: `qcdxkm8750.sys 32.0.8750.235` (`oem222.inf`, SHA256 `fe6940453ca184f0052391541ccb13aa2eed32eac09f6c531906c5d08410976d`)

## 1. Problem & Root Cause Analysis

On `.230`, the panel TE hardware ran at `~121.6 Hz` (`tePeriod ≈ 82,000` in 100 ns = `8.2 ms`) and Windows DisplayConfig / `DWM_TIMING_INFO` reported `1200x2670 @ 120.00 Hz`, yet `testufo.com` only achieved **30–40 FPS** (`+101` flips / `+368` TEs in 3.03 s = `33.3 FPS`).

Systematic live-silicon instrumentation across `.231`–`.234` isolated **three stacked bottlenecks** in `qcdx_dpu.c`:

1. **Windows Battery Timer Coalescing (`33 FPS -> 60.4 FPS`)**:
   - Every `ExSetTimer()` call in `qcdx_dpu.c` passed `Parameters = NULL` instead of `EXT_SET_PARAMETERS.NoWakeTolerance = 0`.
   - On battery, Windows timer coalescing delayed the 150 µs `DpuTimerPoll` callback past the ~2.4 ms blanking window, causing flips to miss multiple TEs (3–4 TEs/flip = 30–40 FPS).
   - Replacing all 11 `ExSetTimer` calls with `DpuSetTimerExact()` (`NoWakeTolerance = 0`) immediately stabilized the flip rate to exact **`60.4 FPS`** (`1:2` of hardware TE).

2. **UEFI `INTF_TEAR_AUTOREFRESH_CONFIG = 0x80000001` Skipping Every 2nd TE (`60.4 FPS -> 121.6 FPS`)**:
   - Session-1 `DwmFlush()` measured **`121.59 Hz`** (`DWM_TIMING_INFO.rateRefresh = 19200000/159999 = 120.00 Hz`), proving VSync interrupts and DWM were running at full 120 Hz, while native fullscreen D3D11 Independent Flip (`DwmSwapProbe.exe`, `Present(1, 0)`) still capped at **`61.70 FPS`**.
   - Live silicon register dump (`0xF7` / `0xF6` in `.234`) of `INTF_1 (0x35000)` revealed:
     - `INTF_TEAR_TEAR_CHECK_EN (+0x284) = 0x00000009`
     - `INTF_TEAR_SYNC_CONFIG_VSYNC (+0x288) = 0x00180039` (`VSYNC_COUNT = 57`, already 120 Hz)
     - `INTF_TEAR_SYNC_CONFIG_HEIGHT (+0x28C) = 0xFFFFFFF0`
     - `INTF_TEAR_VSYNC_INIT_VAL (+0x290) = 0x00000A73` (`2675`), `RD_PTR_IRQ (+0x294) = 0x00000A6E` (`2670`), `START_POS (+0x298) = 0x00000C6B` (`3179`)
     - `INTF_TEAR_SYNC_THRESH (+0x29C) = 0x00040004`, `SYNC_WRCOUNT (+0x2A0) = 0x00000A6E`
     - `INTF_TEAR_AUTOREFRESH_CONFIG (+0x2B4) = 0x80000001` (`ENABLE | frame_count = 1`)
   - With UEFI's `AUTOREFRESH_CONFIG = 0x80000001` active (even without gating `0x288`/`0x2B4`), SM8750 DPU 12 only triggered a DSI frame transfer on **every 2nd TE** (`60.8 Hz`, leaving `CTL_FLUSH = 0x000600C3` uncleared on odd TEs and clearing only on even TEs).
   - Switching to standard Linux `dpu_encoder_phys_cmd` **on-demand command-mode kickoff** — clearing `AUTOREFRESH_EN` (`Intf + 0x2B4 &= ~(1u << 31)`) while keeping `TEAR_CHECK_EN (+0x284)` and `SYNC_CONFIG_VSYNC (+0x288)` continuously enabled, and issuing `CTL_FLUSH` + `CTL_START (+0x1C = 1)` during blanking — kicks off every single frame **1:1 on the very next TE (`121.6 Hz`)**, while the panel DDIC GRAM retains static frames with zero idle DSI bandwidth.

3. **Zero-UBWC-Race Completion Guard (`!active`)**:
   - Completing `TxState == 2` as soon as `flushed && (teDelta > 0 || frameDelta > 0)` without checking `!active` hit `121.98 FPS` but allowed a double-buffered fullscreen↔MPO mode transition to reuse a UBWC surface mid-scanout (`ubwcErr = 0x00FF0001`).
   - Requiring **`flushed && !active && (teDelta > 0u || frameDelta > 0u)`** completes right as the ~5.8 ms DSI transfer finishes (`line == 0`, still ~2.4 ms before the next TE), sustaining full **120 FPS** with **`ubwcErr = 0x00000000`** across fullscreen/MPO transitions.

## 2. Code Changes

- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h`:
  - Added hot-reloadable `ULONG EnableFastDpuFlip;`.
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c`:
  - Hot-reloads `EnableFastDpuFlip` (`0` = legacy gated UEFI autorefresh 60 FPS, `1` = default on-demand `CTL_START` + `!active` 120 FPS, `2` = immediate latch) in `QcdxReloadGpuThermalConfig()`.
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_dpu.c`:
  - Added `DpuSetTimerExact()` (`EXT_SET_PARAMETERS.NoWakeTolerance = 0`) for all 11 `ExSetTimer` calls.
  - Moved hardware TE edge polling (`Intf + 0x804 & 8` → `TeCounter++`) before `AdvanceTransaction()` in `DpuTimerPoll()`.
  - Saved `d->OrigAutoRefresh` (`0x80000001`) at init and restored it on `FallbackToGopOnError()` / shutdown / mode `0`.
  - When `EnableFastDpuFlip != 0`, clears `INTF_TEAR_AUTOREFRESH_CONFIG` bit 31, programs shadow SSPP/LM + `CTL_FLUSH` + `CTL_START (+0x1C = 1)` during blanking (`!active`) without gating `0x288`/`0x2B4`, and completes on `flushed && !active && (teDelta > 0 || frameDelta > 0)` (also issues `CTL_START` on overlay/cursor timeout recovery flushes).
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_display.c`:
  - Calls `QcdxDpuWork(a)` at the top of `QcdxDisplayWorker()` before slower background ticks (`LTPO`/`Color`/`DP` polling).
- `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf`:
  - Bumped `DriverVer=12/16/2026,32.0.8750.235` and added default `HKR,Parameters,EnableFastDpuFlip,0x00010003,1`.

## 3. Live Silicon Verification Results (Xiaomi 15, `.235`)

| Metric | `.230` (Before) | `.231/.232` (NoWakeTol only) | **`.235` (Default `EnableFastDpuFlip=1`)** |
|---|---|---|---|
| `testufo.com` Live Readout | 30–40 FPS | 60 FPS | **Stable 120 FPS** |
| 3s DPU MPO/UBWC Flip Rate | `+101 / +368` TE (`33.3 FPS`) | `+185 / +371` TE (`60.4 FPS`) | **`+374 / +380` TE (`120.6 FPS`, 98.4% 1:1)** |
| Fullscreen D3D11 `Present(1,0)` (`DwmSwapProbe`) | — | `61.70 FPS` (`155 / 2.512s`) | **`117.08 FPS` (`293 / 2.503s`)** |
| `DwmFlush()` Rate (Session 1) | — | `121.59 Hz` | **`121.49 Hz`** |
| Post-Test `ubwcErr` (12,405 flips + fullscreen↔MPO switch) | `0x00000000` | `0x00000000` | **`0x00000000` (0 errors)** |
| `gopFallbacks` / GPU `fault` / Preempt Fault | `0 / 0 / 0` | `0 / 0 / 0` | **`0 / 0 / 0` (`2859/2859` preempts OK)** |
| `GPU-HTW` (48-bit Coherent HTW) | `tcr=0x00803510` | `tcr=0x00803510` | **`tcr=0x00803510`, `skipCnt=13414`, `flushLines=256`** |
