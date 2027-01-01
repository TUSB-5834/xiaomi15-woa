#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Extract Xiaomi 15 (dada / SM8750) Windows-on-ARM firmware & per-device calibration
# directly on Android (root required, pure POSIX sh + toybox/busybox).
#
# Usage (on Android as root):
#   su -c "sh /data/local/tmp/extract_dada_fw.sh [/data/media/0/Download/Dada_fw_extracted]"
#
# Output structure:
#   <OUT>/common/           Per-model Xiaomi 15 (dada) firmware (shareable per ROM)
#   <OUT>/device/           Per-device unique calibration & identity (DO NOT SHARE!)
#   <OUT>/windows-overlay/  Merged C:\ overlay ready to copy onto Windows / VHDX root
#   <OUT>/manifest.txt      Summary of extracted items and device IDs

set -eu

OUT="${1:-/data/media/0/Download/Dada_fw_extracted}"
# Normalize /sdcard -> /data/media/0 so root writes bypass FUSE restrictions
case "$OUT" in
    /sdcard)      OUT="/data/media/0" ;;
    /sdcard/*)    OUT="/data/media/0/${OUT#/sdcard/}" ;;
esac

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: root required (run via: su -c \"sh $0 $OUT\")" >&2
    exit 1
fi

COMMON="$OUT/common"
DEVICE="$OUT/device"
WIN="$OUT/windows-overlay"

echo "[*] Preparing output directory: $OUT"
rm -rf "$OUT"
mkdir -p "$COMMON" "$DEVICE" "$WIN"

copy_file() {
    src="$1"
    dst="$2"
    if [ ! -f "$src" ]; then
        echo "  [WARN] missing file: $src" >&2
        return 1
    fi
    mkdir -p "$(dirname "$dst")"
    cp -f "$src" "$dst"
}

copy_glob() {
    src_dir="$1"
    pattern="$2"
    dst_dir="$3"
    mkdir -p "$dst_dir"
    found=0
    for f in "$src_dir"/$pattern; do
        if [ -f "$f" ] && [ -s "$f" ]; then
            cp -f "$f" "$dst_dir/"
            found=$((found + 1))
        fi
    done
    if [ "$found" -eq 0 ]; then
        echo "  [WARN] no match for $src_dir/$pattern" >&2
    fi
}

copy_tree() {
    src_dir="$1"
    dst_dir="$2"
    if [ ! -d "$src_dir" ]; then
        echo "  [WARN] missing dir: $src_dir" >&2
        return 1
    fi
    mkdir -p "$dst_dir"
    (cd "$src_dir" && find . -type d | while IFS= read -r d; do
        mkdir -p "$dst_dir/$d"
    done)
    (cd "$src_dir" && find . -type f | while IFS= read -r f; do
        cp -f "$src_dir/$f" "$dst_dir/$f"
    done)
}

# ==============================================================================
# 1. COMMON (Per-model Xiaomi 15 firmware)
# ==============================================================================
echo "[1/3] Extracting common per-model firmware..."

# 1.1 GPU & Iris VPU35 (qcdxkm8750)
echo "  - GPU & Iris VPU35"
copy_file /vendor/firmware/gen80000_gmu.bin "$COMMON/gpu/gen80000_gmu.bin"
copy_file /vendor/firmware/gen80000_sqe.fw  "$COMMON/gpu/gen80000_sqe.fw"
copy_file /vendor/firmware/gen80000_aqe.fw  "$COMMON/gpu/gen80000_aqe.fw"
copy_file /odm/firmware/vpu35_4v.mbn        "$COMMON/gpu/vpu35_4v.mbn"

# 1.2 WLAN (WCN7850 / Peach v2, Xiaomi 15 o3)
echo "  - WLAN (WCN7850)"
copy_file /vendor/firmware_mnt/image/peach/amss20.bin                "$COMMON/wlan/amss.bin"
copy_file /vendor/firmware_mnt/image/peach/aux_ucode20.elf           "$COMMON/wlan/aux_ucode.bin"
copy_file /vendor/firmware_mnt/image/peach/bd_o3.elf                 "$COMMON/wlan/board.bin"
copy_file /vendor/firmware_mnt/image/peach/phy_ucode20.elf           "$COMMON/wlan/m3.bin"
copy_file /vendor/firmware_mnt/image/peach/qdss_trace_config_v2.cfg  "$COMMON/wlan/qdss_trace_config.bin"
copy_file /vendor/firmware_mnt/image/peach/regdb_xiaomi.bin          "$COMMON/wlan/regdb.bin"
copy_file /vendor/firmware_mnt/image/tmel_peach_20.elf               "$COMMON/wlan/tmel.bin"

# 1.3 Bluetooth (FastConnect 7900 / brhbt v20)
echo "  - Bluetooth (brhbt v20)"
copy_file /vendor/bt_firmware/image/brhbtfw20.mbn       "$COMMON/bt/brhbtfw20.mbn"
copy_glob /vendor/bt_firmware/image "brhbtnv20.*"       "$COMMON/bt"
copy_file /vendor/bt_firmware/image/brhperifw20.mbn     "$COMMON/bt/brhperifw20.mbn"
copy_file /vendor/bt_firmware/image/brhperinv20.bin     "$COMMON/bt/brhperinv20.bin"
copy_file /vendor/firmware_mnt/image/tmel_peach_20.elf  "$COMMON/bt/tmel_peach_20.elf"

# 1.4 CDSP / Hexagon NPU (dada_cdsp)
echo "  - CDSP & FastRPC shell"
copy_glob /vendor/firmware_mnt/image "cdsp.mdt"         "$COMMON/cdsp/cdsp"
copy_glob /vendor/firmware_mnt/image "cdsp.b*"          "$COMMON/cdsp/cdsp"
copy_glob /vendor/firmware_mnt/image "cdsp_dtb.mdt"     "$COMMON/cdsp/cdsp"
copy_glob /vendor/firmware_mnt/image "cdsp_dtb.b*"      "$COMMON/cdsp/cdsp"
copy_file /vendor/dsp/cdsp/fastrpc_shell_unsigned_3     "$COMMON/cdsp/npu/fastrpc_shell_unsigned_3"

# 1.5 Fingerprint Trusted Applications (dada_fp)
echo "  - Fingerprint TAs (QFS4008 / fingerpr_da)"
copy_glob /vendor/firmware_mnt/image "3D08821C-33A6-11E6-A1FA-089E01C83AA2.*" "$COMMON/fp/firmware"
copy_glob /vendor/firmware_mnt/image "fingerpr_da.*"    "$COMMON/fp/firmware"
copy_glob /vendor/firmware_mnt/image "fpapp.*"          "$COMMON/fp/firmware"

# 1.6 Camera ISP & OIS firmware (dada_isp)
echo "  - Camera ISP (CAMERA_ICP) & OIS"
copy_glob /odm/firmware "CAMERA_ICP.*"                  "$COMMON/isp/firmware"
copy_glob /odm/firmware "CAMERA_ICP_1.*"                "$COMMON/isp/firmware"
copy_glob /odm/firmware "dada_*_ois_*.prog"             "$COMMON/isp/ois"
copy_glob /odm/firmware "dada_*_ois_*.coeff"            "$COMMON/isp/ois"
copy_glob /odm/firmware "dada_*_ois_*.mem"              "$COMMON/isp/ois"

# 1.7 Sensors & ADSP (dada_sensors)
echo "  - Sensors & ADSP firmware"
copy_glob /vendor/firmware_mnt/image "adsp.mdt"         "$COMMON/sensors/adsp"
copy_glob /vendor/firmware_mnt/image "adsp.b*"          "$COMMON/sensors/adsp"
copy_glob /vendor/firmware_mnt/image "adsp_dtb.mdt"     "$COMMON/sensors/adsp"
copy_glob /vendor/firmware_mnt/image "adsp_dtb.b*"      "$COMMON/sensors/adsp"
for j in adspr.jsn adsps.jsn adspua.jsn; do
    copy_file "/vendor/firmware_mnt/image/$j" "$COMMON/sensors/adsp/$j"
done
if [ -f /odm/etc/sensors/sns_reg_config ]; then
    copy_file /odm/etc/sensors/sns_reg_config           "$COMMON/sensors/ro/odm/etc/sensors/sns_reg_config"
elif [ -f /vendor/etc/sensors/sns_reg_config ]; then
    copy_file /vendor/etc/sensors/sns_reg_config        "$COMMON/sensors/ro/odm/etc/sensors/sns_reg_config"
fi
copy_tree /odm/etc/sensors/config                       "$COMMON/sensors/ro/odm/etc/sensors/config"
copy_tree /vendor/dsp/adsp                              "$COMMON/sensors/ro/vendor/dsp/adsp"

# 1.8 Modem MPSS / IPA / PD-Mapper / RFS (dada_modem)
echo "  - Modem MPSS / IPA / PD / RFS"
copy_glob /vendor/modem_firmware/image "modem.mdt"      "$COMMON/modem/ro/firmware"
copy_glob /vendor/modem_firmware/image "modem.b*"       "$COMMON/modem/ro/firmware"
copy_glob /vendor/modem_firmware/image "modem_dtb.mdt"  "$COMMON/modem/ro/firmware"
copy_glob /vendor/modem_firmware/image "modem_dtb.b*"   "$COMMON/modem/ro/firmware"
copy_glob /vendor/firmware_mnt/image   "ipa_fws.mdt"    "$COMMON/modem/ro/firmware"
copy_glob /vendor/firmware_mnt/image   "ipa_fws.b*"     "$COMMON/modem/ro/firmware"
copy_file /vendor/firmware_mnt/image/fw_ipa_gsi_5.5_p.elf "$COMMON/modem/ro/firmware/fw_ipa_gsi_5.5_p.elf"

for j in adspr.jsn adsps.jsn adspua.jsn battmgr.jsn cdspr.jsn; do
    copy_file "/vendor/firmware_mnt/image/$j" "$COMMON/modem/ro/pd/$j"
done
copy_file /vendor/modem_firmware/image/modemr.jsn       "$COMMON/modem/ro/pd/modemr.jsn"
copy_file /vendor/modem_firmware/image/modemuo.jsn      "$COMMON/modem/ro/pd/modemuo.jsn"

mkdir -p "$COMMON/modem/ro/rfs/firmware/image"
printf 'TFTP_SERVER.1.0' > "$COMMON/modem/ro/rfs/server_info.txt"
copy_file /vendor/modem_firmware/image/qdsp6m.qdb       "$COMMON/modem/ro/rfs/firmware/image/qdsp6m.qdb"
copy_tree /vendor/modem_firmware/image/modem_oem        "$COMMON/modem/ro/rfs/firmware/image/modem_oem"
copy_tree /vendor/modem_firmware/image/modem_pr         "$COMMON/modem/ro/rfs/firmware/image/modem_pr"

# ==============================================================================
# 2. DEVICE (Per-device unique calibration & identity - DO NOT SHARE)
# ==============================================================================
echo "[2/3] Extracting per-device unique calibration & identity..."

# 2.1 WLAN MAC + derived BT address.bin (little-endian WLAN_MAC + 1) + Windows .reg
WLAN_MAC_HEX=""
BT_MAC_HEX=""
if [ -f /mnt/vendor/persist/wlan/wlan_mac.bin ]; then
    echo "  - WLAN MAC & BT address.bin"
    copy_file /mnt/vendor/persist/wlan/wlan_mac.bin "$DEVICE/wlan/wlan_mac.bin"
    raw_mac="$(tr -d '\r\n ' < /mnt/vendor/persist/wlan/wlan_mac.bin)"
    # Extract 12 hex chars after '=' if present (e.g. wlan0=7438229779e4)
    case "$raw_mac" in
        *=*) raw_mac="${raw_mac#*=}" ;;
    esac
    # Strip colons/dashes and keep first 12 hex digits
    clean_mac="$(printf '%s' "$raw_mac" | tr -cd '0-9a-fA-F' | cut -c1-12 | tr 'A-F' 'a-f')"
    if [ "${#clean_mac}" -eq 12 ]; then
        WLAN_MAC_HEX="$clean_mac"
        b0="$(printf '%s' "$clean_mac" | cut -c1-2)"
        b1="$(printf '%s' "$clean_mac" | cut -c3-4)"
        b2="$(printf '%s' "$clean_mac" | cut -c5-6)"
        b3="$(printf '%s' "$clean_mac" | cut -c7-8)"
        b4="$(printf '%s' "$clean_mac" | cut -c9-10)"
        b5="$(printf '%s' "$clean_mac" | cut -c11-12)"

        # Write ready-to-import Windows .reg for dada_wlan FactoryMacAddress
        mkdir -p "$DEVICE/wlan"
        printf 'Windows Registry Editor Version 5.00\r\n\r\n[HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Services\\dada_wlan\\Parameters]\r\n"FactoryMacAddress"=hex:%s,%s,%s,%s,%s,%s\r\n' \
            "$b0" "$b1" "$b2" "$b3" "$b4" "$b5" > "$DEVICE/wlan/dada-wlan-mac.reg"

        # Compute BT MAC = WLAN MAC + 1 (with carry across bytes), write 6-byte LE address.bin
        v5=$((0x$b5 + 1)); c=0; if [ "$v5" -ge 256 ]; then v5=$((v5 - 256)); c=1; fi
        v4=$((0x$b4 + c)); c=0; if [ "$v4" -ge 256 ]; then v4=$((v4 - 256)); c=1; fi
        v3=$((0x$b3 + c)); c=0; if [ "$v3" -ge 256 ]; then v3=$((v3 - 256)); c=1; fi
        v2=$((0x$b2 + c)); c=0; if [ "$v2" -ge 256 ]; then v2=$((v2 - 256)); c=1; fi
        v1=$((0x$b1 + c)); c=0; if [ "$v1" -ge 256 ]; then v1=$((v1 - 256)); c=1; fi
        v0=$((0x$b0 + c));      if [ "$v0" -ge 256 ]; then v0=$((v0 - 256)); fi

        BT_MAC_HEX="$(printf '%02x%02x%02x%02x%02x%02x' "$v0" "$v1" "$v2" "$v3" "$v4" "$v5")"
        mkdir -p "$DEVICE/bt"
        # Pure POSIX octal printf to emit exact 6 raw bytes in little-endian order
        o5="$(printf '%03o' "$v5")"
        o4="$(printf '%03o' "$v4")"
        o3="$(printf '%03o' "$v3")"
        o2="$(printf '%03o' "$v2")"
        o1="$(printf '%03o' "$v1")"
        o0="$(printf '%03o' "$v0")"
        printf "\\${o5}\\${o4}\\${o3}\\${o2}\\${o1}\\${o0}" > "$DEVICE/bt/address.bin"
    else
        echo "  [WARN] unexpected wlan_mac.bin format: $raw_mac" >&2
    fi
else
    echo "  [WARN] /mnt/vendor/persist/wlan/wlan_mac.bin not found" >&2
fi

# 2.2 Fingerprint BGE calibration (/mnt/vendor/persist/fingerprint)
echo "  - Fingerprint BGE calibration"
mkdir -p "$DEVICE/fp/persist/fingerprint/meta"
for f in QFPtest.txt bge_counters.bin persist_storage.bin; do
    if [ -f "/mnt/vendor/persist/fingerprint/$f" ]; then
        cp -f "/mnt/vendor/persist/fingerprint/$f" "$DEVICE/fp/persist/fingerprint/$f"
    fi
done
if [ -d /mnt/vendor/persist/fingerprint/meta ]; then
    copy_tree /mnt/vendor/persist/fingerprint/meta "$DEVICE/fp/persist/fingerprint/meta"
fi

# 2.3 Modem EFS snapshots (READ-ONLY dd from UFS block partitions!)
echo "  - Modem EFS (fsc, fsg, modemst1, modemst2)"
mkdir -p "$DEVICE/modem/ro/efs"
for part in fsc fsg modemst1 modemst2; do
    blk="/dev/block/by-name/$part"
    if [ -e "$blk" ]; then
        dd if="$blk" of="$DEVICE/modem/ro/efs/$part" bs=65536 2>/dev/null
    else
        echo "  [WARN] missing block partition: $blk" >&2
    fi
done

# 2.4 Modem PFM platform licenses
echo "  - PFM platform licenses"
if [ -d /mnt/vendor/persist/data/pfm/licenses ]; then
    copy_tree /mnt/vendor/persist/data/pfm/licenses "$DEVICE/modem/ro/pfm/licenses"
fi

# 2.5 Sensors persist calibration + registry + OLED panel_info
echo "  - Sensors calibration & OLED panel_info"
if [ -d /mnt/vendor/persist/sensors ]; then
    copy_tree /mnt/vendor/persist/sensors "$DEVICE/sensors/ro/mnt/vendor/persist/sensors"
fi
if [ -f /sys/class/mi_display/disp-DSI-0/panel_info ]; then
    mkdir -p "$DEVICE/sensors/ro/sys/class/mi_display/disp-DSI-0"
    cat /sys/class/mi_display/disp-DSI-0/panel_info > "$DEVICE/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info"
fi

# ==============================================================================
# 3. Assemble merged Windows C:\ overlay (common + device)
# ==============================================================================
echo "[3/3] Assembling merged Windows C:\\ overlay..."

# Windows/System32/drivers/dada-gpu
copy_tree "$COMMON/gpu" "$WIN/Windows/System32/drivers/dada-gpu"

# Windows/System32/drivers/dada-wlan (common + device wlan_mac.bin)
copy_tree "$COMMON/wlan" "$WIN/Windows/System32/drivers/dada-wlan"
if [ -f "$DEVICE/wlan/wlan_mac.bin" ]; then
    cp -f "$DEVICE/wlan/wlan_mac.bin" "$WIN/Windows/System32/drivers/dada-wlan/wlan_mac.bin"
fi

# Windows/System32/drivers/dada-bt (common + device address.bin)
copy_tree "$COMMON/bt" "$WIN/Windows/System32/drivers/dada-bt"
if [ -f "$DEVICE/bt/address.bin" ]; then
    cp -f "$DEVICE/bt/address.bin" "$WIN/Windows/System32/drivers/dada-bt/address.bin"
fi

# Windows/System32/drivers/dada-cdsp
copy_tree "$COMMON/cdsp" "$WIN/Windows/System32/drivers/dada-cdsp"

# ProgramData/Dada/Fp (common TAs + device BGE calibration)
copy_tree "$COMMON/fp" "$WIN/ProgramData/Dada/Fp"
copy_tree "$DEVICE/fp" "$WIN/ProgramData/Dada/Fp"

# ProgramData/Dada/Isp (CAMERA_ICP in firmware/, OIS blobs directly in Isp/)
copy_tree "$COMMON/isp/firmware" "$WIN/ProgramData/Dada/Isp/firmware"
copy_tree "$COMMON/isp/ois"      "$WIN/ProgramData/Dada/Isp"

# ProgramData/Dada/Sensors (common ADSP/odm/dsp + device persist/panel_info)
copy_tree "$COMMON/sensors" "$WIN/ProgramData/Dada/Sensors"
copy_tree "$DEVICE/sensors" "$WIN/ProgramData/Dada/Sensors"

# ProgramData/Dada/Modem (common firmware/pd/rfs + device efs/pfm)
copy_tree "$COMMON/modem" "$WIN/ProgramData/Dada/Modem"
copy_tree "$DEVICE/modem" "$WIN/ProgramData/Dada/Modem"

# Manifest
COMMON_CNT="$(find "$COMMON" -type f | wc -l | tr -d ' ')"
DEVICE_CNT="$(find "$DEVICE" -type f | wc -l | tr -d ' ')"
WIN_CNT="$(find "$WIN" -type f | wc -l | tr -d ' ')"
ZERO_CNT="$(find "$OUT" -type f -size 0 | wc -l | tr -d ' ')"
PANEL_INFO=""
if [ -f "$DEVICE/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info" ]; then
    PANEL_INFO="$(tr -d '\r\n' < "$DEVICE/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info")"
fi

cat > "$OUT/manifest.txt" <<EOF
device=xiaomi-15-dada
common_files=$COMMON_CNT
device_files=$DEVICE_CNT
windows_overlay_files=$WIN_CNT
zero_byte_files=$ZERO_CNT
wlan_mac=$WLAN_MAC_HEX
bt_mac=$BT_MAC_HEX
panel_info=$PANEL_INFO
EOF

# Fix permissions if placed on shared storage (/data/media/0)
case "$OUT" in
    /data/media/0/*)
        chown -R media_rw:media_rw "$OUT" 2>/dev/null || true
        find "$OUT" -type d -exec chmod 770 {} + 2>/dev/null || true
        find "$OUT" -type f -exec chmod 660 {} + 2>/dev/null || true
        ;;
esac

echo "=== EXTRACTION COMPLETE ==="
cat "$OUT/manifest.txt"
du -sh "$COMMON" "$DEVICE" "$WIN"
