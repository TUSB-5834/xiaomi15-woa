#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copy extracted Xiaomi 15 firmware & per-device calibration (windows-overlay/)
# onto a mounted Windows partition or VHDX root directory.
#
# Usage:
#   sh apply_windows_overlay.sh <EXTRACTED_DIR> <MOUNTED_WINDOWS_ROOT>
# Example:
#   su -c "sh apply_windows_overlay.sh /sdcard/Download/Dada_fw_extracted /mnt/win"

set -eu

if [ "$#" -lt 2 ]; then
    echo "Usage: $0 <EXTRACTED_DIR> <MOUNTED_WINDOWS_ROOT>" >&2
    exit 1
fi

SRC="$1"
WIN_ROOT="$2"
case "$SRC" in
    /sdcard)   SRC="/data/media/0" ;;
    /sdcard/*) SRC="/data/media/0/${SRC#/sdcard/}" ;;
esac

OVERLAY="$SRC/windows-overlay"
if [ ! -d "$OVERLAY/Windows" ] || [ ! -d "$OVERLAY/ProgramData" ]; then
    echo "ERROR: invalid extracted directory (missing windows-overlay/Windows or ProgramData): $SRC" >&2
    exit 1
fi
if [ ! -d "$WIN_ROOT/Windows/System32" ]; then
    echo "ERROR: target does not look like a Windows root (missing Windows/System32): $WIN_ROOT" >&2
    exit 1
fi

echo "[*] Copying firmware & per-device calibration overlay to $WIN_ROOT ..."
(cd "$OVERLAY" && find . -type d | while IFS= read -r d; do
    mkdir -p "$WIN_ROOT/$d"
done)
(cd "$OVERLAY" && find . -type f | while IFS= read -r f; do
    cp -f "$OVERLAY/$f" "$WIN_ROOT/$f"
done)

echo "[*] Done! Installed files:"
echo "  - $WIN_ROOT/Windows/System32/drivers/dada-{gpu,wlan,bt,cdsp}/"
echo "  - $WIN_ROOT/ProgramData/Dada/{Fp,Isp,Sensors,Modem}/"
echo "  - WLAN MAC (wlan_mac.bin) is auto-loaded by dada_wlan.sys (and optional .reg is in $SRC/device/wlan/dada-wlan-mac.reg)."
