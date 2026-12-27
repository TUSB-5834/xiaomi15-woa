# qcdxkm8750.sys 32.0.8750.237 — Hardware Cursor Rotation under `VirtualModeSupport=1` (`CursorRotMode=2` Default)

- **Date**: 2026-12-16
- **Target**: Xiaomi 15 (`dada`, SM8750-AB, DPU 12.0 `STAGE_6` HW cursor via `DMA4/DMA5`), Windows 11 ARM64 `26300.9974`
- **Driver**: `qcdxkm8750.sys 32.0.8750.237` (`oem224.inf`, SHA256 `d1970a687a0510c06c51ea38978295b1227cc796b37e32015b6d0d41e6bb5a90`)

## 1. Root Cause

When `.192`/`.195` originally verified `STAGE_6` hardware cursor rotation across 0°/90°/180°/270°, `DXGK_DISPLAY_DRIVERCAPS_EXTENSION.VirtualModeSupport` was `0`, so Windows 11 passed **unrotated logical** cursor bitmaps (`SetPointerShape`) and logical `(X, Y)` coordinates (`SetPointerPosition`) to the KMD, requiring `EncodeCursorBufferLocked` + `TransformCursorLogicalPos` to rotate both by `a->VidPnRotation`.

In `.202` (`c83fbdf`), `ext->VirtualModeSupport = 1` was enabled alongside `VirtualRefreshRateSupport = 1` (required by Windows 11 `dxgkrnl` to unlock 60/120 Hz DRR). Under `VirtualModeSupport = 1`, Windows 11 **pre-rotates both the `SetPointerShape` pixel buffer AND the `SetPointerPosition` `(X, Y)` coordinates into physical panel space** across all four orientations (0°/90°/180°/270°):

- With the old driver rotation (`CursorRotMode=0`): the driver rotated bitmap & position a second time, cancelling 90°/180°/270° back to a 0° portrait arrow (leaving only 0° correct).
- With `CursorRotMode=1` (bitmap passthrough, position rotated): arrow orientation became correct across all angles, while movement direction was inverted/rotated — confirming Windows pre-rotates **both** bitmap and coordinates.
- With **`CursorRotMode=2`** (physical passthrough for both bitmap and coordinates): **arrow orientation, movement direction, and click hotspot are all 100% accurate across 0° / 90° / 180° / 270°**, with zero extra registry rotation polling wakeups.

## 2. Changes

- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_adapter.h`:
  - Added hot-reloadable `ULONG CursorRotMode;` (`0` = driver-rotate pos+bmp, `1` = pos only, `2` = passthrough physical pos+bmp, `3` = bmp only).
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_miniport.c`:
  - Auto-defaults `CursorRotMode = (a->EnableLtpoVrr != 0u) ? 2u : 0u` before reading optional registry override `CursorRotMode`, and refreshes the cursor live on hot-reload changes.
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_dpu.c`:
  - Honors `a->CursorRotMode` in `TransformCursorLogicalPos()`, `EncodeCursorBufferLocked()`, and `QcdxDpuSetCursorPosition()`.
- `sources/woa-oneplus-ace5-pro/src/qcom-gpu/wddm/qcdx_display.c`:
  - Skips `QcdxSyncRotationFromRegistry()` and `RotSyncPending` worker wakeups when `a->CursorRotMode == 2u`; filters out multi-display `+`/`*` configuration keys when Target 1 is disconnected in legacy mode.
- `sources/woa-oneplus-ace5-pro/src/dada-accelerators/qcdxkm8750.inf`:
  - Bumped `DriverVer=12/16/2026,32.0.8750.237` and added default `HKR,Parameters,CursorRotMode,0x00010003,2`.

## 3. Live Verification

- Verified live on Xiaomi 15 across **0° / 90° / 180° / 270°**:
  - `CursorRotMode=1`: bitmap orientation correct, movement direction rotated (proving OS pre-rotates both bitmap and `(X, Y)` under `VirtualModeSupport=1`).
  - `CursorRotMode=2`: hot-switched live without reboot — arrow orientation, movement direction, and click hotspot all 100% correct across all 4 orientations; persisted as default in `.237` code and INF.
