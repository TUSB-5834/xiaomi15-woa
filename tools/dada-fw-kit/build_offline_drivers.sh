#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Decoupled Option B Builder (Dedicated dada_firmware Extension INF):
#   - All 7 code drivers (dada_wlan, dada_bluetooth, dada_cdsp, dada_fp,
#     dada_isp, dada_sensors, dada_modem) and qcdxkm8750 stay 100% pure
#     code-only packages and are NEVER modified or re-signed.
#   - GPU/VPU firmware lives inside qcadreno181_umd (Extension INF).
#   - All other proprietary common firmware lives inside ONE dedicated
#     Extension INF package: dada_firmware/.
#   - This script extracts ONLY this device's unique calibration & identity
#     (~31 MB, ~5s), injects it into dada_firmware/, and
#     updates + signs ONLY dada_firmware.inf / dada_firmware.cat.
#
# Usage (on Android as root):
#   su -c "sh /sdcard/Download/Dada_builder/build_offline_drivers.sh [/sdcard/Download/Dada_ready]"

set -eu

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:-/data/media/0/Download/Dada_ready}"

case "$SCRIPT_DIR" in
    /sdcard)   SCRIPT_DIR="/data/media/0" ;;
    /sdcard/*) SCRIPT_DIR="/data/media/0/${SCRIPT_DIR#/sdcard/}" ;;
esac
case "$OUT" in
    /sdcard)   OUT="/data/media/0" ;;
    /sdcard/*) OUT="/data/media/0/${OUT#/sdcard/}" ;;
esac

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: root required (run via: su -c \"sh $0 $OUT\")" >&2
    exit 1
fi

BASE_DRV="$SCRIPT_DIR/base-drivers"
BIN_SRC="$SCRIPT_DIR/bin/dada-pack-cat-arm64"
CERT_DER="$SCRIPT_DIR/bin/dada-test.der"
KEY_DER="$SCRIPT_DIR/bin/dada-test-key.der"
EXTRACT_SH="$SCRIPT_DIR/extract_device_calib.sh"

for req in "$BIN_SRC" "$CERT_DER" "$KEY_DER" "$EXTRACT_SH"; do
    if [ ! -f "$req" ]; then
        echo "ERROR: missing required file: $req" >&2
        exit 1
    fi
done
if [ ! -d "$BASE_DRV" ]; then
    echo "ERROR: missing base-drivers directory: $BASE_DRV" >&2
    exit 1
fi

# Android /sdcard is mounted noexec, so run binary from /data/local/tmp
WORK="/data/local/tmp/dada_builder_work"
rm -rf "$WORK"
mkdir -p "$WORK"
cp -f "$BIN_SRC" "$WORK/dada-pack-cat"
chmod 755 "$WORK/dada-pack-cat"
PACK="$WORK/dada-pack-cat"

copy_tree() {
    src="$1"
    dst="$2"
    if [ ! -d "$src" ]; then return 0; fi
    mkdir -p "$dst"
    (cd "$src" && find . -type d | while IFS= read -r d; do mkdir -p "$dst/$d"; done)
    (cd "$src" && find . -type f | while IFS= read -r f; do cp -f "$src/$f" "$dst/$f"; done)
}

echo "=== [Step 1/4] Extracting THIS device's unique calibration & identity ==="
sh "$EXTRACT_SH" "$WORK/device"
DEV_DIR="$WORK/device"

echo "=== [Step 2/4] Copying decoupled base drivers + pinned dada_firmware base ==="
rm -rf "$OUT"
mkdir -p "$OUT"
copy_tree "$BASE_DRV" "$OUT"

echo "=== [Step 3/4] Injecting per-device calibration into dada_firmware ==="
if [ -d "$OUT/dada_firmware" ]; then
    PKG_FW="$OUT/dada_firmware"
else
    PKG_FW="$(echo "$OUT"/dada_firmware.inf_arm64_*)"
fi
if [ ! -d "$PKG_FW" ]; then
    echo "ERROR: missing dada_firmware package in $OUT" >&2
    exit 1
fi

# 1. WLAN MAC -> dada-wlan/wlan_mac.bin
if [ -f "$DEV_DIR/wlan/wlan_mac.bin" ]; then
    mkdir -p "$PKG_FW/dada-wlan"
    cp -f "$DEV_DIR/wlan/wlan_mac.bin" "$PKG_FW/dada-wlan/wlan_mac.bin"
fi

# 2. BT MAC -> dada-bt/address.bin
if [ -f "$DEV_DIR/bt/address.bin" ]; then
    mkdir -p "$PKG_FW/dada-bt"
    cp -f "$DEV_DIR/bt/address.bin" "$PKG_FW/dada-bt/address.bin"
fi

# 3. Fingerprint BGE calibration -> fp/persist/fingerprint/
copy_tree "$DEV_DIR/fp/persist" "$PKG_FW/fp/persist"

# 4. Sensors persist calibration + OLED panel_info -> sensors/ro/
copy_tree "$DEV_DIR/sensors/ro" "$PKG_FW/sensors/ro"
if [ -f "$PKG_FW/sensors/ro/mnt/vendor/persist/sensors/registry/registry/sns_reg_config" ]; then
    mv -f "$PKG_FW/sensors/ro/mnt/vendor/persist/sensors/registry/registry/sns_reg_config" \
          "$PKG_FW/sensors/ro/mnt/vendor/persist/sensors/registry/registry/reg_sns_reg_config"
fi

# 5. Modem EFS (fsc/fsg/modemst1/modemst2) + PFM licenses -> modem/ro/
copy_tree "$DEV_DIR/modem/ro" "$PKG_FW/modem/ro"

echo "=== [Step 4/4] Updating dada_firmware.inf & signing dada_firmware.cat ==="
cp -f "$PKG_FW/dada_firmware.inf" "$WORK/base_dada_firmware.inf"
"$PACK" gen-inf  "$PKG_FW" "$WORK/base_dada_firmware.inf" "$PKG_FW/dada_firmware.inf" dada_firmware.cat
"$PACK" sign-cat "$PKG_FW" dada_firmware.cat "$CERT_DER" "$KEY_DER"

cp -f "$DEV_DIR/manifest.txt" "$OUT/manifest.txt"
rm -rf "$WORK"

case "$OUT" in
    /data/media/0/*)
        chown -R media_rw:media_rw "$OUT" 2>/dev/null || true
        find "$OUT" -type d -exec chmod 770 {} + 2>/dev/null || true
        find "$OUT" -type f -exec chmod 660 {} + 2>/dev/null || true
        ;;
esac

ZERO_CNT="$(find "$OUT" -type f -size 0 | wc -l | tr -d ' ')"
echo "=== READY FOR AUXOS OFFLINE INSTALL ==="
echo "Output: $OUT (zero_byte=$ZERO_CNT)"
cat "$OUT/manifest.txt"
du -sh "$OUT"
