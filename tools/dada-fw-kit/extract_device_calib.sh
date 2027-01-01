#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Extract ONLY per-device unique calibration & identity data on Xiaomi 15 (dada)
# (pure POSIX sh + toybox/busybox, root required, runs in ~5 seconds).
#
# Common per-model firmware is pinned in base-drivers/ so it works reliably
# across different HyperOS ROM versions (e.g. CDSP hash checks, GPU/VPU parity).
#
# Usage:
#   su -c "sh extract_device_calib.sh [/data/media/0/Download/Dada_device_calib]"

set -eu

OUT="${1:-/data/media/0/Download/Dada_device_calib}"
case "$OUT" in
    /sdcard)   OUT="/data/media/0" ;;
    /sdcard/*) OUT="/data/media/0/${OUT#/sdcard/}" ;;
esac

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: root required (run via: su -c \"sh $0 $OUT\")" >&2
    exit 1
fi

rm -rf "$OUT"
mkdir -p "$OUT"

copy_tree() {
    src_dir="$1"
    dst_dir="$2"
    if [ ! -d "$src_dir" ]; then
        echo "  [WARN] missing dir: $src_dir" >&2
        return 0
    fi
    mkdir -p "$dst_dir"
    (cd "$src_dir" && find . -type d | while IFS= read -r d; do
        mkdir -p "$dst_dir/$d"
    done)
    (cd "$src_dir" && find . -type f | while IFS= read -r f; do
        if [ -s "$src_dir/$f" ]; then
            cp -f "$src_dir/$f" "$dst_dir/$f"
        fi
    done)
}

echo "[*] Extracting per-device unique calibration & identity -> $OUT"

# 1. WLAN MAC + derived BT address.bin (little-endian WLAN_MAC + 1) + optional .reg
WLAN_MAC_HEX=""
BT_MAC_HEX=""
if [ -f /mnt/vendor/persist/wlan/wlan_mac.bin ]; then
    echo "  - WLAN MAC (/mnt/vendor/persist/wlan/wlan_mac.bin) & BT address.bin"
    mkdir -p "$OUT/wlan" "$OUT/bt"
    cp -f /mnt/vendor/persist/wlan/wlan_mac.bin "$OUT/wlan/wlan_mac.bin"
    raw_mac="$(tr -d '\r\n ' < /mnt/vendor/persist/wlan/wlan_mac.bin)"
    case "$raw_mac" in
        *=*) raw_mac="${raw_mac#*=}" ;;
    esac
    clean_mac="$(printf '%s' "$raw_mac" | tr -cd '0-9a-fA-F' | cut -c1-12 | tr 'A-F' 'a-f')"
    if [ "${#clean_mac}" -eq 12 ]; then
        WLAN_MAC_HEX="$clean_mac"
        b0="$(printf '%s' "$clean_mac" | cut -c1-2)"
        b1="$(printf '%s' "$clean_mac" | cut -c3-4)"
        b2="$(printf '%s' "$clean_mac" | cut -c5-6)"
        b3="$(printf '%s' "$clean_mac" | cut -c7-8)"
        b4="$(printf '%s' "$clean_mac" | cut -c9-10)"
        b5="$(printf '%s' "$clean_mac" | cut -c11-12)"

        printf 'Windows Registry Editor Version 5.00\r\n\r\n[HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Services\\dada_wlan\\Parameters]\r\n"FactoryMacAddress"=hex:%s,%s,%s,%s,%s,%s\r\n' \
            "$b0" "$b1" "$b2" "$b3" "$b4" "$b5" > "$OUT/wlan/dada-wlan-mac.reg"

        v5=$((0x$b5 + 1)); c=0; if [ "$v5" -ge 256 ]; then v5=$((v5 - 256)); c=1; fi
        v4=$((0x$b4 + c)); c=0; if [ "$v4" -ge 256 ]; then v4=$((v4 - 256)); c=1; fi
        v3=$((0x$b3 + c)); c=0; if [ "$v3" -ge 256 ]; then v3=$((v3 - 256)); c=1; fi
        v2=$((0x$b2 + c)); c=0; if [ "$v2" -ge 256 ]; then v2=$((v2 - 256)); c=1; fi
        v1=$((0x$b1 + c)); c=0; if [ "$v1" -ge 256 ]; then v1=$((v1 - 256)); c=1; fi
        v0=$((0x$b0 + c));      if [ "$v0" -ge 256 ]; then v0=$((v0 - 256)); fi

        BT_MAC_HEX="$(printf '%02x%02x%02x%02x%02x%02x' "$v0" "$v1" "$v2" "$v3" "$v4" "$v5")"
        o5="$(printf '%03o' "$v5")"
        o4="$(printf '%03o' "$v4")"
        o3="$(printf '%03o' "$v3")"
        o2="$(printf '%03o' "$v2")"
        o1="$(printf '%03o' "$v1")"
        o0="$(printf '%03o' "$v0")"
        printf "\\${o5}\\${o4}\\${o3}\\${o2}\\${o1}\\${o0}" > "$OUT/bt/address.bin"
    else
        echo "  [WARN] unexpected wlan_mac.bin format: $raw_mac" >&2
    fi
else
    echo "  [WARN] /mnt/vendor/persist/wlan/wlan_mac.bin not found" >&2
fi

# 2. Fingerprint BGE calibration (/mnt/vendor/persist/fingerprint)
echo "  - Fingerprint BGE calibration"
mkdir -p "$OUT/fp/persist/fingerprint/meta"
for f in QFPtest.txt bge_counters.bin persist_storage.bin; do
    if [ -f "/mnt/vendor/persist/fingerprint/$f" ] && [ -s "/mnt/vendor/persist/fingerprint/$f" ]; then
        cp -f "/mnt/vendor/persist/fingerprint/$f" "$OUT/fp/persist/fingerprint/$f"
    fi
done
if [ -d /mnt/vendor/persist/fingerprint/meta ]; then
    copy_tree /mnt/vendor/persist/fingerprint/meta "$OUT/fp/persist/fingerprint/meta"
fi

# 3. Modem EFS snapshots (READ-ONLY dd from UFS block partitions!)
echo "  - Modem EFS (fsc, fsg, modemst1, modemst2)"
mkdir -p "$OUT/modem/ro/efs"
for part in fsc fsg modemst1 modemst2; do
    blk="/dev/block/by-name/$part"
    if [ -e "$blk" ]; then
        dd if="$blk" of="$OUT/modem/ro/efs/$part" bs=65536 2>/dev/null
    else
        echo "  [WARN] missing block partition: $blk" >&2
    fi
done

# 4. Modem PFM platform licenses
echo "  - PFM platform licenses"
if [ -d /mnt/vendor/persist/data/pfm/licenses ]; then
    copy_tree /mnt/vendor/persist/data/pfm/licenses "$OUT/modem/ro/pfm/licenses"
fi

# 5. Sensors persist calibration + registry + OLED panel_info
echo "  - Sensors calibration & OLED panel_info"
if [ -d /mnt/vendor/persist/sensors ]; then
    copy_tree /mnt/vendor/persist/sensors "$OUT/sensors/ro/mnt/vendor/persist/sensors"
fi
if [ -f /sys/class/mi_display/disp-DSI-0/panel_info ]; then
    mkdir -p "$OUT/sensors/ro/sys/class/mi_display/disp-DSI-0"
    cat /sys/class/mi_display/disp-DSI-0/panel_info > "$OUT/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info"
fi

DEV_CNT="$(find "$OUT" -type f | wc -l | tr -d ' ')"
ZERO_CNT="$(find "$OUT" -type f -size 0 | wc -l | tr -d ' ')"
PANEL_INFO=""
if [ -f "$OUT/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info" ]; then
    PANEL_INFO="$(tr -d '\r\n' < "$OUT/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info")"
fi

cat > "$OUT/manifest.txt" <<EOF
device=xiaomi-15-dada
mode=pinned-common-fw+per-device-calib
device_files=$DEV_CNT
zero_byte_files=$ZERO_CNT
wlan_mac=$WLAN_MAC_HEX
bt_mac=$BT_MAC_HEX
panel_info=$PANEL_INFO
EOF

case "$OUT" in
    /data/media/0/*)
        chown -R media_rw:media_rw "$OUT" 2>/dev/null || true
        find "$OUT" -type d -exec chmod 770 {} + 2>/dev/null || true
        find "$OUT" -type f -exec chmod 660 {} + 2>/dev/null || true
        ;;
esac

echo "=== DEVICE CALIBRATION EXTRACTION COMPLETE ==="
cat "$OUT/manifest.txt"
du -sh "$OUT"
