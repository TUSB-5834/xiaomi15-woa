#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# 小米 15 (dada) 私有固件与本机一机一码校准自包含检查/提取/签名脚本
# 直接放在 dada_firmware/ 目录内执行。
#
# 功能说明：
#   1. 逐项检查同机型固定通用固件（7 组）与本机一机一码校准数据（5 组）是否已存在且非空；
#   2. 仅提取缺失项（传 --force 时强制重新提取全部 5 组本机一机一码数据）；
#   3. 仅当文件有更新、.cat 缺失或传入 --force / --resign 时，原地重建 dada_firmware.inf 并重签 dada_firmware.cat。
#
# 用法（任意存放路径下，在 Android 以 root 运行均可，自动识别脚本所在目录）：
#   cd <驱动目录>/dada_firmware && su -c "sh setup_firmware.sh"
#   无参数运行时会显示交互菜单（输入 1~5 选择功能，0 退出）；
#   也可直接传入数字或参数非交互执行：
#     1 / --auto          检查并补齐缺失的固件与校准并签名（默认推荐）
#     2 / --force, -f     强制重提本机一机一码并重签（换机时使用）
#     3 / --resign        仅重建 INF 并重新签名 CAT
#     4 / --clean-device  仅清理本机隐私/一机一码文件（保留通用固件，分享用）
#     5 / --clean-all     清理全部通用固件与本机一机一码文件（仅保留脚本与 tools/）

set -eu

PKG_DIR="$(cd "$(dirname "$0")" && pwd)"
# 在 Android 11+ 上，若通过 /data/media/0 直接写入底层文件系统会绕过 FUSE，
# 导致文件管理器/QQ/App 通过 /sdcard 读取时命中过期的 FUSE 文件大小缓存或无法删除；
# 因此只要 /storage/emulated/0 可访问，就优先统一经由 FUSE 路径读写。
case "$PKG_DIR" in
    /data/media/0)
        if [ -d "/storage/emulated/0" ]; then PKG_DIR="/storage/emulated/0"; fi
        ;;
    /data/media/0/*)
        _fuse_cand="/storage/emulated/0/${PKG_DIR#/data/media/0/}"
        if [ -d "$_fuse_cand" ]; then PKG_DIR="$_fuse_cand"; fi
        ;;
esac

FORCE_DEV=0
FORCE_RESIGN=0
CLEAN_DEV=0
CLEAN_ALL=0

show_help() {
    echo "用法: su -c \"sh $0 [1|2|3|4|5 | --auto | --force | --resign | --clean-device | --clean-all]\""
    echo "  (无参数)              打开交互式菜单选择操作"
    echo "  1 / --auto            检查固件与校准文件，仅提取缺失项并按需重签"
    echo "  2 / --force, -f       强制重新提取本机一机一码校准数据并原地重签"
    echo "  3 / --resign          不重新提取，仅重建 dada_firmware.inf 并重签 .cat"
    echo "  4 / --clean-device    仅清除本机一机一码隐私文件，保留同机型通用固件"
    echo "  5 / --clean-all       清除全部通用固件与本机一机一码文件（仅保留脚本与 tools/）"
}

if [ "$#" -eq 0 ]; then
    echo "================================================"
    echo "  小米 15 (dada) 私有固件与校准管理工具"
    echo "  目录: $PKG_DIR"
    echo "================================================"
    echo "  1. 检查并补齐缺失的固件/校准并签名（推荐）"
    echo "  2. 强制重新提取本机一机一码校准并重签（换机用）"
    echo "  3. 仅重建 dada_firmware.inf 并重新签名 .cat"
    echo "  4. 仅清理本机一机一码隐私文件（保留通用固件，分享用）"
    echo "  5. 清理全部通用固件与本机一机一码文件"
    echo "  0. 退出"
    echo "------------------------------------------------"
    printf "请输入选项 [1-5, 0退出]: "
    if ! IFS= read -r choice; then
        echo ""
        echo "已取消。"
        exit 0
    fi
    choice="$(printf '%s' "$choice" | tr -d ' \t\r\n')"
    case "$choice" in
        1) ;;
        2) FORCE_DEV=1 ;;
        3) FORCE_RESIGN=1 ;;
        4) CLEAN_DEV=1 ;;
        5) CLEAN_ALL=1 ;;
        0|"")
            echo "已退出。"
            exit 0
            ;;
        *)
            echo "错误：无效选项 '$choice'，请输入 0~5。" >&2
            exit 1
            ;;
    esac
else
    for arg in "$@"; do
        case "$arg" in
            1|--auto)             ;;
            2|--force|-f)         FORCE_DEV=1 ;;
            3|--resign)           FORCE_RESIGN=1 ;;
            4|--clean-device)     CLEAN_DEV=1 ;;
            5|--clean-all)        CLEAN_ALL=1 ;;
            --help|-h)
                show_help
                exit 0
                ;;
            *)
                echo "错误：未知参数: $arg" >&2
                show_help >&2
                exit 1
                ;;
        esac
    done
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "错误：需要 root 权限（请使用: su -c \"sh $0 $*\"）" >&2
    exit 1
fi

fix_sdcard_perms() {
    target="$1"
    case "$target" in
        /data/media/0/*)
            parent_ug="$(stat -c '%u:%g' "$(dirname "$target")" 2>/dev/null || echo 'media_rw:media_rw')"
            chown -R "$parent_ug" "$target" 2>/dev/null || chown -R media_rw:media_rw "$target" 2>/dev/null || true
            find "$target" -type d -exec chmod 2770 {} + 2>/dev/null || true
            find "$target" -type f -exec chmod 660 {} + 2>/dev/null || true
            restorecon -R "$target" 2>/dev/null || true
            ;;
    esac
}

if [ "$CLEAN_ALL" -eq 1 ]; then
    echo "[*] 正在清理全部通用固件与本机一机一码文件: $PKG_DIR ..."
    rm -f  "$PKG_DIR/manifest.txt" \
           "$PKG_DIR/../manifest.txt" \
           "$PKG_DIR/dada_firmware.cat"
    rm -rf "$PKG_DIR/dada-wlan" \
           "$PKG_DIR/dada-bt" \
           "$PKG_DIR/cdsp" \
           "$PKG_DIR/npu" \
           "$PKG_DIR/fp" \
           "$PKG_DIR/isp" \
           "$PKG_DIR/sensors" \
           "$PKG_DIR/modem"
    if [ -f "$PKG_DIR/tools/dada_firmware.inf.tpl" ]; then
        cp -f "$PKG_DIR/tools/dada_firmware.inf.tpl" "$PKG_DIR/dada_firmware.inf"
    fi
    fix_sdcard_perms "$PKG_DIR"
    echo "[完成] 全部固件与本机校准数据已清除（仅保留脚本、模板与 tools/）。"
    exit 0
fi

if [ "$CLEAN_DEV" -eq 1 ]; then
    echo "[*] 正在清理本机一机一码校准与身份文件: $PKG_DIR ..."
    rm -f  "$PKG_DIR/dada-wlan/wlan_mac.bin" \
           "$PKG_DIR/dada-bt/address.bin" \
           "$PKG_DIR/manifest.txt" \
           "$PKG_DIR/../manifest.txt" \
           "$PKG_DIR/dada_firmware.cat"
    rm -rf "$PKG_DIR/fp/persist" \
           "$PKG_DIR/sensors/ro/mnt" \
           "$PKG_DIR/sensors/ro/sys" \
           "$PKG_DIR/modem/ro/efs" \
           "$PKG_DIR/modem/ro/pfm"
    if [ -f "$PKG_DIR/tools/dada_firmware.inf.tpl" ]; then
        cp -f "$PKG_DIR/tools/dada_firmware.inf.tpl" "$PKG_DIR/dada_firmware.inf"
    fi
    fix_sdcard_perms "$PKG_DIR"
    echo "[完成] 本机隐私数据已清除且权限已修复，当前目录可安全复制/分享。"
    exit 0
fi

TOOLS_DIR="$PKG_DIR/tools"
BIN_SRC="$TOOLS_DIR/dada-pack-cat-arm64"
CERT_DER="$TOOLS_DIR/dada-test.der"
KEY_DER="$TOOLS_DIR/dada-test-key.der"
BASE_INF="$TOOLS_DIR/dada_firmware.inf.tpl"

for req in "$BIN_SRC" "$CERT_DER" "$KEY_DER" "$BASE_INF"; do
    if [ ! -f "$req" ]; then
        echo "错误：缺少必需工具文件: $req" >&2
        exit 1
    fi
done

copy_tree() {
    src_dir="$1"
    dst_dir="$2"
    if [ ! -d "$src_dir" ]; then
        echo "  [警告] 源目录不存在: $src_dir" >&2
        return 1
    fi
    (cd "$src_dir" && find . -type f | while IFS= read -r f; do
        if [ -s "$src_dir/$f" ]; then
            d="$(dirname "$dst_dir/$f")"
            mkdir -p "$d"
            cp -f "$src_dir/$f" "$dst_dir/$f"
        fi
    done)
    return 0
}

copy_glob_if_nonempty() {
    dst_dir="$1"
    shift
    mkdir -p "$dst_dir"
    for f in "$@"; do
        if [ -f "$f" ] && [ -s "$f" ]; then
            cp -f "$f" "$dst_dir/"
        fi
    done
}

CHANGED=0

echo "=== [1/3] 检查同机型通用固件 ($PKG_DIR) ==="

# 1. Wi-Fi 通用固件 (7 个文件)
wlan_ok=1
for f in amss.bin aux_ucode.bin board.bin m3.bin qdss_trace_config.bin regdb.bin tmel.bin; do
    if [ ! -s "$PKG_DIR/dada-wlan/$f" ]; then wlan_ok=0; break; fi
done
if [ "$wlan_ok" -eq 1 ]; then
    echo "  [已就绪] Wi-Fi 通用固件 (7/7)"
else
    echo "  [缺失]   Wi-Fi 通用固件 -> 正在从安卓固件分区提取..."
    for f in amss.bin aux_ucode.bin board.bin m3.bin qdss_trace_config.bin regdb.bin tmel.bin; do
        if [ ! -s "$PKG_DIR/dada-wlan/$f" ]; then
            for cand in "/vendor/firmware_mnt/image/wlan/$f" "/vendor/firmware/wlan/qca_cld/kiwi_v2/$f" "/vendor/firmware_mnt/image/$f"; do
                if [ -s "$cand" ]; then
                    mkdir -p "$PKG_DIR/dada-wlan"
                    cp -f "$cand" "$PKG_DIR/dada-wlan/$f"
                    CHANGED=1
                    break
                fi
            done
        fi
    done
fi

# 2. 蓝牙通用固件
if [ -s "$PKG_DIR/dada-bt/brhbtfw20.mbn" ] && [ -s "$PKG_DIR/dada-bt/tmel_peach_20.elf" ] && [ -s "$PKG_DIR/dada-bt/brhbtnv20.bin" ]; then
    echo "  [已就绪] 蓝牙通用固件"
else
    echo "  [缺失]   蓝牙通用固件 -> 正在从 /vendor/firmware_mnt/image/ 提取..."
    copy_glob_if_nonempty "$PKG_DIR/dada-bt" /vendor/firmware_mnt/image/brhbtfw20.mbn /vendor/firmware_mnt/image/brhbtnv20.* /vendor/firmware_mnt/image/brhperifw20.mbn /vendor/firmware_mnt/image/brhperinv20.bin /vendor/firmware_mnt/image/tmel_peach_20.elf
    CHANGED=1
fi

# 3. CDSP + NPU 通用固件（注意：CDSP 校验哈希为固定版本）
if [ -s "$PKG_DIR/cdsp/cdsp.mdt" ] && [ -s "$PKG_DIR/cdsp/cdsp_dtb.mdt" ] && [ -s "$PKG_DIR/npu/fastrpc_shell_unsigned_3" ]; then
    echo "  [已就绪] CDSP + NPU 通用固件"
else
    echo "  [缺失]   CDSP / NPU 通用固件 -> 正在提取（提示：CDSP 驱动校验固定哈希）..."
    copy_glob_if_nonempty "$PKG_DIR/cdsp" /vendor/firmware_mnt/image/cdsp.mdt /vendor/firmware_mnt/image/cdsp.b* /vendor/firmware_mnt/image/cdsp_dtb.mdt /vendor/firmware_mnt/image/cdsp_dtb.b*
    if [ -s /vendor/dsp/cdsp/fastrpc_shell_unsigned_3 ]; then
        mkdir -p "$PKG_DIR/npu"
        cp -f /vendor/dsp/cdsp/fastrpc_shell_unsigned_3 "$PKG_DIR/npu/fastrpc_shell_unsigned_3"
    fi
    CHANGED=1
fi

# 4. 指纹 TA 通用固件
if [ -s "$PKG_DIR/fp/firmware/fingerpr_da.mdt" ] && [ -s "$PKG_DIR/fp/firmware/fpapp.mdt" ]; then
    echo "  [已就绪] 指纹 TA 通用固件"
else
    echo "  [缺失]   指纹 TA 通用固件 -> 正在从 /vendor/firmware_mnt/image/ 提取..."
    copy_glob_if_nonempty "$PKG_DIR/fp/firmware" /vendor/firmware_mnt/image/fingerpr_da.* /vendor/firmware_mnt/image/fpapp.* /vendor/firmware_mnt/image/3D08821C-*
    CHANGED=1
fi

# 5. 相机 ISP 通用固件 + OIS + 传感器初始化表
if [ -s "$PKG_DIR/isp/firmware/CAMERA_ICP.mdt" ] && [ -s "$PKG_DIR/isp/firmware/CAMERA_ICP_1.mdt" ] && [ -s "$PKG_DIR/isp/ovx9100_mode24.bin" ]; then
    echo "  [已就绪] 相机 ISP 固件 + OIS + 传感器初始化表"
else
    echo "  [缺失]   相机 ISP / OIS 通用固件 -> 正在提取..."
    copy_glob_if_nonempty "$PKG_DIR/isp/firmware" /vendor/firmware_mnt/image/CAMERA_ICP.* /vendor/firmware_mnt/image/CAMERA_ICP_1.*
    copy_glob_if_nonempty "$PKG_DIR/isp" /odm/lib64/camera/*.coeff /odm/lib64/camera/*.mem /odm/lib64/camera/*.prog
    CHANGED=1
fi

# 6. 传感器通用固件 (ADSP + odm 配置 + vendor/dsp)
if [ -s "$PKG_DIR/sensors/adsp/adsp.mdt" ] && [ -s "$PKG_DIR/sensors/ro/odm/etc/sensors/sns_reg_config" ] && [ -d "$PKG_DIR/sensors/ro/vendor/dsp/adsp" ]; then
    echo "  [已就绪] 传感器通用固件 (ADSP + odm + dsp)"
else
    echo "  [缺失]   传感器通用固件 -> 正在提取..."
    copy_glob_if_nonempty "$PKG_DIR/sensors/adsp" /vendor/firmware_mnt/image/adsp.mdt /vendor/firmware_mnt/image/adsp.b* /vendor/firmware_mnt/image/adsp_dtb.mdt /vendor/firmware_mnt/image/adsp_dtb.b* /vendor/firmware_mnt/image/adsp*.jsn
    copy_tree /odm/etc/sensors "$PKG_DIR/sensors/ro/odm/etc/sensors" || true
    copy_tree /vendor/dsp/adsp "$PKG_DIR/sensors/ro/vendor/dsp/adsp" || true
    CHANGED=1
fi

# 7. 基带通用固件 (MPSS + IPA + PD + RFS + voice-graph)
if [ -s "$PKG_DIR/modem/ro/firmware/modem.mdt" ] && [ -s "$PKG_DIR/modem/ro/firmware/ipa_fws.mdt" ] && [ -s "$PKG_DIR/modem/ro/pd/modemr.jsn" ] && [ -s "$PKG_DIR/modem/ro/rfs/server_info.txt" ]; then
    echo "  [已就绪] 基带通用固件 (MPSS + IPA + PD + RFS + voice-graph)"
else
    echo "  [缺失]   基带通用固件 -> 正在提取..."
    copy_glob_if_nonempty "$PKG_DIR/modem/ro/firmware" /vendor/firmware_mnt/image/modem.mdt /vendor/firmware_mnt/image/modem.b* /vendor/firmware_mnt/image/modem_dtb.mdt /vendor/firmware_mnt/image/modem_dtb.b* /vendor/firmware_mnt/image/ipa_fws.* /vendor/firmware_mnt/image/fw_ipa_gsi_*.elf
    copy_glob_if_nonempty "$PKG_DIR/modem/ro/pd" /vendor/firmware_mnt/image/battmgr.jsn /vendor/firmware_mnt/image/cdspr.jsn /vendor/firmware_mnt/image/modemr.jsn /vendor/firmware_mnt/image/modemuo.jsn
    for j in adspr.jsn adsps.jsn adspua.jsn; do
        if [ -s "/vendor/firmware_mnt/image/$j" ]; then
            mkdir -p "$PKG_DIR/modem/ro/pd"
            cp -f "/vendor/firmware_mnt/image/$j" "$PKG_DIR/modem/ro/pd/pd_$j"
        fi
    done
    copy_tree /vendor/rfs/msm/mpss/readonly "$PKG_DIR/modem/ro/rfs" || true
    CHANGED=1
fi

echo "=== [2/3] 检查并提取本机一机一码校准与身份数据 ==="

# 一机一码 1: Wi-Fi MAC
if [ "$FORCE_DEV" -eq 0 ] && [ -s "$PKG_DIR/dada-wlan/wlan_mac.bin" ]; then
    echo "  [已就绪] Wi-Fi 本机 MAC (dada-wlan/wlan_mac.bin)"
else
    if [ -s /mnt/vendor/persist/wlan/wlan_mac.bin ]; then
        echo "  [提取]   Wi-Fi 本机 MAC <- /mnt/vendor/persist/wlan/wlan_mac.bin"
        mkdir -p "$PKG_DIR/dada-wlan"
        cp -f /mnt/vendor/persist/wlan/wlan_mac.bin "$PKG_DIR/dada-wlan/wlan_mac.bin"
        CHANGED=1
    else
        echo "  [警告] 未找到 /mnt/vendor/persist/wlan/wlan_mac.bin" >&2
    fi
fi

# 一机一码 2: 蓝牙 address.bin (6 字节小端 WLAN_MAC + 1)
bt_sz=0
if [ -f "$PKG_DIR/dada-bt/address.bin" ]; then
    bt_sz="$(wc -c < "$PKG_DIR/dada-bt/address.bin" | tr -d ' ')"
fi
if [ "$FORCE_DEV" -eq 0 ] && [ "$bt_sz" -eq 6 ]; then
    echo "  [已就绪] 蓝牙本机地址 (dada-bt/address.bin, 6 字节)"
else
    if [ -s "$PKG_DIR/dada-wlan/wlan_mac.bin" ]; then
        raw_mac="$(grep -m 1 '[0-9a-fA-F]' "$PKG_DIR/dada-wlan/wlan_mac.bin" | tr -d '\r\n ')"
        case "$raw_mac" in *=*) raw_mac="${raw_mac#*=}" ;; esac
        clean_mac="$(printf '%s' "$raw_mac" | tr -cd '0-9a-fA-F' | cut -c1-12 | tr 'A-F' 'a-f')"
        if [ "${#clean_mac}" -eq 12 ]; then
            b0="$(printf '%s' "$clean_mac" | cut -c1-2)"
            b1="$(printf '%s' "$clean_mac" | cut -c3-4)"
            b2="$(printf '%s' "$clean_mac" | cut -c5-6)"
            b3="$(printf '%s' "$clean_mac" | cut -c7-8)"
            b4="$(printf '%s' "$clean_mac" | cut -c9-10)"
            b5="$(printf '%s' "$clean_mac" | cut -c11-12)"
            v5=$((0x$b5 + 1)); c=0; if [ "$v5" -ge 256 ]; then v5=$((v5 - 256)); c=1; fi
            v4=$((0x$b4 + c)); c=0; if [ "$v4" -ge 256 ]; then v4=$((v4 - 256)); c=1; fi
            v3=$((0x$b3 + c)); c=0; if [ "$v3" -ge 256 ]; then v3=$((v3 - 256)); c=1; fi
            v2=$((0x$b2 + c)); c=0; if [ "$v2" -ge 256 ]; then v2=$((v2 - 256)); c=1; fi
            v1=$((0x$b1 + c)); c=0; if [ "$v1" -ge 256 ]; then v1=$((v1 - 256)); c=1; fi
            v0=$((0x$b0 + c));      if [ "$v0" -ge 256 ]; then v0=$((v0 - 256)); fi
            o5="$(printf '%03o' "$v5")"; o4="$(printf '%03o' "$v4")"; o3="$(printf '%03o' "$v3")"
            o2="$(printf '%03o' "$v2")"; o1="$(printf '%03o' "$v1")"; o0="$(printf '%03o' "$v0")"
            mkdir -p "$PKG_DIR/dada-bt"
            printf "\\${o5}\\${o4}\\${o3}\\${o2}\\${o1}\\${o0}" > "$PKG_DIR/dada-bt/address.bin"
            echo "  [提取]   蓝牙本机地址 (由 WLAN MAC + 1 生成 dada-bt/address.bin)"
            CHANGED=1
        fi
    else
        echo "  [警告] 缺少 wlan_mac.bin，无法生成 dada-bt/address.bin" >&2
    fi
fi

# 一机一码 3: 指纹 BGE 校准数据
fp_ok=1
for f in QFPtest.txt bge_counters.bin persist_storage.bin meta/bge_00000000.dat; do
    if [ ! -s "$PKG_DIR/fp/persist/fingerprint/$f" ]; then fp_ok=0; break; fi
done
if [ "$FORCE_DEV" -eq 0 ] && [ "$fp_ok" -eq 1 ]; then
    echo "  [已就绪] 指纹本机 BGE 校准数据 (fp/persist/fingerprint)"
else
    echo "  [提取]   指纹本机 BGE 校准数据 <- /mnt/vendor/persist/fingerprint"
    rm -rf "$PKG_DIR/fp/persist/fingerprint"
    copy_tree /mnt/vendor/persist/fingerprint "$PKG_DIR/fp/persist/fingerprint" || true
    CHANGED=1
fi

# 一机一码 4: 传感器本机校准 + OLED 屏幕信息 panel_info
sns_reg="$PKG_DIR/sensors/ro/mnt/vendor/persist/sensors/registry/registry/reg_sns_reg_config"
sns_panel="$PKG_DIR/sensors/ro/sys/class/mi_display/disp-DSI-0/panel_info"
if [ "$FORCE_DEV" -eq 0 ] && [ -s "$sns_reg" ] && [ -s "$sns_panel" ]; then
    echo "  [已就绪] 传感器本机校准 + OLED panel_info"
else
    echo "  [提取]   传感器本机校准 + OLED panel_info"
    if [ "$FORCE_DEV" -eq 1 ] || [ ! -s "$sns_reg" ]; then
        rm -rf "$PKG_DIR/sensors/ro/mnt/vendor/persist/sensors"
        copy_tree /mnt/vendor/persist/sensors "$PKG_DIR/sensors/ro/mnt/vendor/persist/sensors" || true
        if [ -f "$PKG_DIR/sensors/ro/mnt/vendor/persist/sensors/registry/registry/sns_reg_config" ]; then
            mv -f "$PKG_DIR/sensors/ro/mnt/vendor/persist/sensors/registry/registry/sns_reg_config" "$sns_reg"
        fi
    fi
    if [ "$FORCE_DEV" -eq 1 ] || [ ! -s "$sns_panel" ]; then
        if [ -f /sys/class/mi_display/disp-DSI-0/panel_info ]; then
            mkdir -p "$PKG_DIR/sensors/ro/sys/class/mi_display/disp-DSI-0"
            cat /sys/class/mi_display/disp-DSI-0/panel_info > "$sns_panel"
        fi
    fi
    CHANGED=1
fi

# 一机一码 5: 基带 EFS (fsc, fsg, modemst1, modemst2) + PFM 平台许可
efs_ok=1
for part in fsc fsg modemst1 modemst2; do
    if [ ! -s "$PKG_DIR/modem/ro/efs/$part" ]; then efs_ok=0; break; fi
done
pfm_cnt=0
if [ -d "$PKG_DIR/modem/ro/pfm/licenses" ]; then
    pfm_cnt="$(find "$PKG_DIR/modem/ro/pfm/licenses" -type f -size +0c | wc -l | tr -d ' ')"
fi
if [ "$FORCE_DEV" -eq 0 ] && [ "$efs_ok" -eq 1 ] && [ "$pfm_cnt" -gt 0 ]; then
    echo "  [已就绪] 基带本机 EFS (4/4) + PFM 许可 ($pfm_cnt 个文件)"
else
    if [ "$FORCE_DEV" -eq 1 ] || [ "$efs_ok" -eq 0 ]; then
        echo "  [提取]   基带本机 EFS (fsc, fsg, modemst1, modemst2，只读 dd)"
        mkdir -p "$PKG_DIR/modem/ro/efs"
        for part in fsc fsg modemst1 modemst2; do
            if [ "$FORCE_DEV" -eq 1 ] || [ ! -s "$PKG_DIR/modem/ro/efs/$part" ]; then
                blk=""
                for cand_blk in "/dev/block/by-name/$part" "/dev/block/bootdevice/by-name/$part"; do
                    if [ -e "$cand_blk" ]; then blk="$cand_blk"; break; fi
                done
                if [ -n "$blk" ]; then
                    dd if="$blk" of="$PKG_DIR/modem/ro/efs/$part" bs=65536 2>/dev/null
                else
                    echo "  [警告] 未找到块设备分区: $part" >&2
                fi
            fi
        done
        CHANGED=1
    fi
    if [ "$FORCE_DEV" -eq 1 ] || [ "$pfm_cnt" -eq 0 ]; then
        echo "  [提取]   基带 PFM 平台许可 <- /mnt/vendor/persist/data/pfm/licenses"
        rm -rf "$PKG_DIR/modem/ro/pfm/licenses"
        copy_tree /mnt/vendor/persist/data/pfm/licenses "$PKG_DIR/modem/ro/pfm/licenses" || true
        CHANGED=1
    fi
fi

echo "=== [3/3] 更新 dada_firmware.inf 并签名 dada_firmware.cat ==="
if [ "$CHANGED" -eq 0 ] && [ "$FORCE_RESIGN" -eq 0 ] && [ -s "$PKG_DIR/dada_firmware.cat" ] && [ -s "$PKG_DIR/dada_firmware.inf" ]; then
    echo "  [跳过] 所有固件与本机校准均已齐全且已签名，无需重复处理！"
    echo "         （可重新运行脚本选择 2:强制重提本机 | 3:仅重签 | 4:清理本机数据 | 5:清理全部）"
    exit 0
fi

WORK="/data/local/tmp/dada_fw_setup_work_$$"
rm -rf "$WORK"
mkdir -p "$WORK"
cp -f "$BIN_SRC" "$WORK/dada-pack-cat"
chmod 755 "$WORK/dada-pack-cat"

"$WORK/dada-pack-cat" gen-inf  "$PKG_DIR" "$BASE_INF" "$PKG_DIR/dada_firmware.inf" dada_firmware.cat
"$WORK/dada-pack-cat" sign-cat "$PKG_DIR" dada_firmware.cat "$CERT_DER" "$KEY_DER"
rm -rf "$WORK"

fix_sdcard_perms "$PKG_DIR"

ZERO_CNT="$(find "$PKG_DIR" -path "$TOOLS_DIR" -prune -o -type f -size 0 -print | wc -l | tr -d ' ')"
echo "=== 全部完成：dada_firmware 已就绪，可直接用于 AuxOS 离线安装（0 字节文件数=$ZERO_CNT）==="
du -sh "$PKG_DIR"
