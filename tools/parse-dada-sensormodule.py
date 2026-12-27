"""Deterministic parser for Qualcomm QTI Chromatix V5.2.1 sensormodule binaries on Xiaomi 15 (dada).

Extracts exact hardware bring-up tables from `com.qti.sensormodule.*.bin`:
  - I2C/CCI 8-bit & 7-bit slave address, address/data width, Chip ID reg/value, I2C speed mode
  - Power-up & power-down sequences (regulator/MCLK/RESET types, values, delays)
  - Stream-on, stream-off, group-hold-on/off register sequences
  - Complete resolution/mode table (width, height, MIPI DT, bit-width, FPS, C-PHY/D-PHY,
    lane count, settle time, binning, data rate, and exact per-mode register write count)
  - Optional export of decoded (regAddr, regData, delay) register arrays for a chosen mode.
"""
import argparse
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SENSORMODULE_DIR = ROOT / 'artifacts/isp-android-baseline-20261128/ro/sensor-modules/odm/lib64/camera'

DADA_DSR2_MAGIC = 0x32525344  # 'DSR2'
DADA_DSR2_VERSION = 1
DADA_DSR2_FLAG_16BIT_VAL = 1 << 0
DADA_DSR2_FLAG_SKEW_CAL = 1 << 1
DADA_SENSOR_MAX_REG_ENTRIES = 65536
DADA_SENSOR_MAX_REG_BLOB_BYTES = 512 * 1024

BAYER_ORDERS = {
    'ovx9100': 0,  # RGGB
    's5kjn5': 1,   # GRBG
    's5kjn1': 1,   # GRBG
    'ov32b40': 2,  # BGGR
}

# Exact SPEC.md §3.1 mapping table:
# variant -> [(sensormodule_filename, [(out_blob_name, mode_index, expected_w, expected_h), ...]), ...]
DADA_EXPORT_SPECS = {
    'i': [
        ('com.qti.sensormodule.dada_ofilm_ovx9100_wide_i.bin', [
            ('ovx9100_mode24.bin', 24, 2560, 1920),
            ('ovx9100_4096x2304_30fps.bin', 8, 4096, 2304),
            ('ovx9100_4096x2304_60fps.bin', 31, 4096, 2304),
            ('ovx9100_4096x2560_60fps.bin', 25, 4096, 2560),
            ('ovx9100_7680x4320_30fps.bin', 26, 7680, 4320),
            ('ovx9100_8192x6144_12fps.bin', 30, 8192, 6144),
            ('ovx9100_8192x6144_30fps.bin', 0, 8192, 6144),
        ]),
        ('com.qti.sensormodule.dada_sunny_s5kjn5_tele3x_i.bin', [
            ('s5kjn5_tele3x.bin', 10, 4096, 2560),
            ('s5kjn5_4096x3072_30fps.bin', 2, 4096, 3072),
            ('s5kjn5_4096x2560_60fps.bin', 10, 4096, 2560),
            ('s5kjn5_8192x6144_15fps.bin', 0, 8192, 6144),
        ]),
        ('com.qti.sensormodule.dada_sunny_s5kjn1_ultra_i.bin', [
            ('s5kjn1_ultra.bin', 7, 2560, 1920),
            ('s5kjn1_3456x2160_30fps.bin', 3, 3456, 2160),
            ('s5kjn1_3456x2160_60fps.bin', 4, 3456, 2160),
            ('s5kjn1_4080x3072_30fps.bin', 1, 4080, 3072),
            ('s5kjn1_8160x6144_10fps.bin', 0, 8160, 6144),
        ]),
        ('com.qti.sensormodule.dada_sunny_ov32b40_front_i.bin', [
            ('ov32b40_front.bin', 2, 3264, 2448),
            ('ov32b40_1632x1224_10fps.bin', 7, 1632, 1224),
            ('ov32b40_3264x1836_60fps.bin', 5, 3264, 1836),
            ('ov32b40_6528x4896_15fps.bin', 0, 6528, 4896),
        ]),
    ],
    'ii': [
        ('com.qti.sensormodule.dada_sunny_ovx9100_wide_ii.bin', [
            ('ovx9100_mode24.bin', 24, 2560, 1920),
            ('ovx9100_4096x2304_30fps.bin', 8, 4096, 2304),
            ('ovx9100_4096x2304_60fps.bin', 31, 4096, 2304),
            ('ovx9100_4096x2560_60fps.bin', 25, 4096, 2560),
            ('ovx9100_7680x4320_30fps.bin', 26, 7680, 4320),
            ('ovx9100_8192x6144_12fps.bin', 30, 8192, 6144),
            ('ovx9100_8192x6144_30fps.bin', 0, 8192, 6144),
        ]),
        ('com.qti.sensormodule.dada_ofilm_s5kjn5_tele3x_ii.bin', [
            ('s5kjn5_tele3x.bin', 10, 4096, 2560),
            ('s5kjn5_4096x3072_30fps.bin', 2, 4096, 3072),
            ('s5kjn5_4096x2560_60fps.bin', 10, 4096, 2560),
            ('s5kjn5_8192x6144_15fps.bin', 0, 8192, 6144),
        ]),
        ('com.qti.sensormodule.dada_ofilm_s5kjn1_ultra_ii.bin', [
            ('s5kjn1_ultra.bin', 7, 2560, 1920),
            ('s5kjn1_3456x2160_30fps.bin', 3, 3456, 2160),
            ('s5kjn1_3456x2160_60fps.bin', 4, 3456, 2160),
            ('s5kjn1_4080x3072_30fps.bin', 1, 4080, 3072),
            ('s5kjn1_8160x6144_10fps.bin', 0, 8160, 6144),
        ]),
        ('com.qti.sensormodule.dada_ofilm_ov32b40_front_ii.bin', [
            ('ov32b40_front.bin', 2, 3264, 2448),
            ('ov32b40_1632x1224_10fps.bin', 7, 1632, 1224),
            ('ov32b40_3264x1836_60fps.bin', 5, 3264, 1836),
            ('ov32b40_6528x4896_15fps.bin', 0, 6528, 4896),
        ]),
    ],
}

POWER_TYPES = {
    0: 'MCLK',
    1: 'VANA',
    2: 'VDIG',
    3: 'VIO',
    4: 'VAF',
    5: 'VAF_PWDM',
    6: 'CUSTOM_REG1',
    7: 'CUSTOM_REG2',
    8: 'RESET',
    9: 'STANDBY',
    10: 'CUSTOM_GPIO1',
    11: 'CUSTOM_GPIO2',
    12: 'VANA1',
    13: 'VDIG1',
    14: 'BOB_OR_VIO1',
}

I2C_FREQ_MODES = {0: 'STANDARD_100K', 1: 'FAST_400K', 2: 'CUSTOM', 3: 'FAST_PLUS_1M'}


def decode_reg_array(p1, recs, count, rid):
    if not count or rid not in recs:
        return []
    ro, rs, _ = recs[rid]
    if rs != count * 56:
        return []
    out = []
    for i in range(count):
        base = ro + i * 56
        # 56-byte RegisterSetting entry:
        # +0x18: regAddr (u32), +0x1c: regDataCount (u32), +0x20: regDataRecId (u32),
        # +0x24: addrType (u32), +0x28: dataType (u32), +0x2c: delayUs (u32),
        # +0x30: operation (u32), +0x34: maskRecId (u32)
        reg_addr, data_cnt, data_rid, addr_t, data_t, delay_us, op = struct.unpack_from('<7I', p1, base + 0x18)
        vals = []
        if data_cnt and data_rid in recs:
            dro, drs, _ = recs[data_rid]
            if drs >= data_cnt * 4:
                vals = list(struct.unpack_from(f'<{data_cnt}I', p1, dro))
            elif drs >= data_cnt * 2:
                vals = list(struct.unpack_from(f'<{data_cnt}H', p1, dro))
            elif drs >= data_cnt:
                vals = list(p1[dro:dro + data_cnt])
        out.append({
            'addr': f'0x{reg_addr:04x}',
            'data': [f'0x{v:x}' for v in vals],
            'addrType': addr_t,
            'dataType': data_t,
            'delayUs': delay_us,
            'op': op,
        })
    return out


def parse_sensormodule(path: Path, export_mode_regs: int | None = None):
    data = path.read_bytes()
    if not data.startswith(b'QTI Chromatix Header'):
        raise ValueError(f'Not a QTI Chromatix binary: {path}')

    parser_ver = data[0x28:0x58].split(b'\0', 1)[0].decode('ascii', errors='replace')
    module_name = data[0x58:0x98].split(b'\0', 1)[0].decode('ascii', errors='replace')
    sec_off, sec_cnt = struct.unpack_from('<II', data, 0xa0)
    secs = {}
    for i in range(sec_cnt):
        stype, soff, ssz = struct.unpack_from('<III', data, sec_off + i * 12)
        secs[stype] = (soff, ssz)

    t_off, t_sz = secs[0]
    toc = []
    for i in range(t_sz // 60):
        e = data[t_off + i * 60 : t_off + (i + 1) * 60]
        eid = struct.unpack_from('<I', e, 0)[0]
        nm = e[4:36].split(b'\0', 1)[0].decode('ascii', errors='replace')
        toc.append({'id': eid, 'name': nm})

    p3_off, p3_sz = secs[3]
    p1_off, p1_sz = secs[1]
    p1 = data[p1_off:p1_off + p1_sz]
    recs = {}
    for off in range(0, p3_sz, 16):
        rid, roff, rsz, rtyp = struct.unpack_from('<4I', data, p3_off + off)
        recs[rid] = (roff, rsz, rtyp)

    slave8, addr_t, data_t, id_reg, id_val, id_mask, i2c_freq = struct.unpack_from('<7I', p1, 0x54)
    pu_cnt, pu_rid, pd_cnt, pd_rid = struct.unpack_from('<4I', p1, 0x80)

    def decode_power(cnt, rid):
        steps = []
        if cnt and rid in recs:
            ro, rs, _ = recs[rid]
            for i in range(min(cnt, rs // 12)):
                ct, cv, dl = struct.unpack_from('<3I', p1, ro + i * 12)
                steps.append({
                    'type': ct,
                    'typeName': POWER_TYPES.get(ct, f'UNKNOWN_{ct}'),
                    'value': cv,
                    'delayMs': dl,
                })
        return steps

    # Common register addresses (p1+0xa0..0xf0)
    x_out_reg, y_out_reg, vts_reg = struct.unpack_from('<3I', p1, 0xa0)
    hts_reg, exp_reg = struct.unpack_from('<2I', p1, 0xc4)
    gain_reg = struct.unpack_from('<I', p1, 0xdc)[0]

    # Stream on/off & group hold arrays + initSettings wrapper
    son_cnt, son_rid, soff_cnt, soff_rid, gho_cnt, gho_rid, ghf_cnt, ghf_rid = struct.unpack_from('<8I', p1, 0x200)
    init_set_cnt, init_set_rid = struct.unpack_from('<2I', p1, 0x248)
    init_regs = []
    if init_set_cnt and init_set_rid in recs:
        is_off, is_sz, _ = recs[init_set_rid]
        if is_sz >= 20:
            _, _, _, init_cnt, init_rid = struct.unpack_from('<5I', p1, is_off)
            init_regs = decode_reg_array(p1, recs, init_cnt, init_rid)

    # Resolution table wrapper at p1+0x15c
    res_wrap_rid = struct.unpack_from('<I', p1, 0x15c)[0]
    modes = []
    if res_wrap_rid in recs:
        rw_off, rw_sz, _ = recs[res_wrap_rid]
        if rw_sz >= 16:
            _, _, mode_cnt, mode_rid = struct.unpack_from('<4I', p1, rw_off)
            if mode_rid in recs and mode_cnt > 0:
                m_off, m_sz, _ = recs[mode_rid]
                stride = m_sz // mode_cnt
                for idx in range(mode_cnt):
                    mb = m_off + idx * stride
                    stream_cnt, stream_rid = struct.unpack_from('<2I', p1, mb + 0x1c)
                    llp, fll = struct.unpack_from('<2I', p1, mb + 0x2c)
                    data_rate = struct.unpack_from('<I', p1, mb + 0x3c)[0]
                    hbin, vbin = struct.unpack_from('<2I', p1, mb + 0x40)
                    fps = struct.unpack_from('<d', p1, mb + 0x48)[0]
                    lane_cnt = struct.unpack_from('<I', p1, mb + 0x60)[0]
                    settle_ns, is_cphy = struct.unpack_from('<2I', p1, mb + 0x7c)
                    reg_cnt, reg_rid = struct.unpack_from('<2I', p1, mb + 0x8c)

                    streams = []
                    if stream_cnt and stream_rid in recs:
                        s_off, s_sz, _ = recs[stream_rid]
                        s_stride = s_sz // stream_cnt if stream_cnt else 0
                        for si in range(stream_cnt):
                            sb = s_off + si * s_stride
                            if s_stride >= 32:
                                dt, x_start, y_start, width, height, bits = struct.unpack_from('<6I', p1, sb + 8)
                                streams.append({
                                    'mipiDataType': f'0x{dt:02x}',
                                    'xStart': x_start,
                                    'yStart': y_start,
                                    'width': width,
                                    'height': height,
                                    'bitWidth': bits,
                                })
                    entry = {
                        'modeIndex': idx,
                        'streams': streams,
                        'fps': round(fps, 2),
                        'phy': 'C-PHY' if is_cphy else 'D-PHY',
                        'laneCount': lane_cnt,
                        'settleTimeNs': settle_ns,
                        'lineLengthPclk': llp,
                        'frameLengthLines': fll,
                        'dataRateHint': data_rate,
                        'binning': [hbin, vbin],
                        'regSettingCount': reg_cnt,
                    }
                    if export_mode_regs is not None and idx == export_mode_regs:
                        entry['regSettings'] = decode_reg_array(p1, recs, reg_cnt, reg_rid)
                    modes.append(entry)

    out = {
        'file': path.name,
        'bytes': len(data),
        'parserVersion': parser_ver,
        'moduleName': module_name,
        'toc': toc,
        'slaveInfo': {
            'slaveAddress8Bit': f'0x{slave8:02x}',
            'slaveAddress7Bit': f'0x{slave8 >> 1:02x}',
            'regAddrTypeBytes': addr_t,
            'regDataTypeBytes': data_t,
            'sensorIdReg': f'0x{id_reg:04x}',
            'sensorIdValue': f'0x{id_val:04x}',
            'sensorIdMask': f'0x{id_mask & 0xffff:04x}',
            'i2cFrequencyMode': I2C_FREQ_MODES.get(i2c_freq, str(i2c_freq)),
        },
        'commonRegisters': {
            'xOutputSize': f'0x{x_out_reg:04x}',
            'yOutputSize': f'0x{y_out_reg:04x}',
            'frameLengthLines': f'0x{vts_reg:04x}',
            'lineLengthPclk': f'0x{hts_reg:04x}',
            'coarseIntTime': f'0x{exp_reg:04x}',
            'analogGain': f'0x{gain_reg:04x}',
        },
        'powerUpSequence': decode_power(pu_cnt, pu_rid),
        'powerDownSequence': decode_power(pd_cnt, pd_rid),
        'initSettingsCount': len(init_regs),
        'streamOnSettings': decode_reg_array(p1, recs, son_cnt, son_rid),
        'streamOffSettings': decode_reg_array(p1, recs, soff_cnt, soff_rid),
        'groupHoldOnCount': gho_cnt,
        'groupHoldOffCount': ghf_cnt,
        'modeCount': len(modes),
        'modes': modes,
    }
    if export_mode_regs is not None:
        out['initSettings'] = init_regs
    return out


def export_dsrg(parsed: dict, mode_index: int, out_path: Path, settle_cnt: int = 0) -> None:
    mode = parsed['modes'][mode_index]
    st0 = mode['streams'][0]
    width = int(st0['width'])
    height = int(st0['height'])
    bits = int(st0['bitWidth'])
    stride = ((width * bits // 8) + 15) & ~15
    rate_mbps = max(1, int(round(int(mode['dataRateHint']) / 1_000_000)))

    init_arr = parsed.get('initSettings', [])
    mode_arr = mode.get('regSettings', [])
    on_arr = parsed.get('streamOnSettings', [])
    off_arr = parsed.get('streamOffSettings', [])

    buf = bytearray()
    buf += struct.pack(
        '<IHHIIIHHHH',
        0x47525344,  # 'DSRG'
        width,
        height,
        stride,
        rate_mbps,
        settle_cnt,
        len(init_arr),
        len(mode_arr),
        len(on_arr),
        len(off_arr),
    )
    for arr in (init_arr, mode_arr, on_arr, off_arr):
        for entry in arr:
            if entry['addrType'] != 2 or entry['dataType'] != 1 or len(entry['data']) != 1:
                raise ValueError(f"Unsupported register entry for DSRG export: {entry}")
            addr = int(entry['addr'], 16)
            val = int(entry['data'][0], 16) & 0xFF
            delay_ms = min(255, int(entry['delayUs']) // 1000)
            buf += struct.pack('<HBB', addr, val, delay_ms)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(buf))


def infer_bayer_order(parsed: dict, override: int | None = None) -> int:
    if override is not None:
        if not 0 <= override <= 3:
            raise ValueError(f'Invalid bayer_order: {override}')
        return override
    ident = f"{parsed.get('moduleName', '')} {parsed.get('file', '')}".lower()
    for key, bayer in BAYER_ORDERS.items():
        if key in ident:
            return bayer
    return 0


def flatten_dsr2_section(entries: list[dict]) -> list[tuple[int, int, int, int]]:
    flat = []
    for entry in entries:
        if entry['addrType'] != 2:
            raise ValueError(f"Unsupported addrType for DSR2 export: {entry}")
        data_type = int(entry['dataType'])
        if data_type == 1:
            val_bytes = 1
            mask = 0xFF
        elif data_type == 2:
            val_bytes = 2
            mask = 0xFFFF
        else:
            raise ValueError(f"Unsupported dataType for DSR2 export: {entry}")
        vals = entry.get('data', [])
        if not vals:
            raise ValueError(f"Empty register data for DSR2 export: {entry}")
        base_addr = int(entry['addr'], 16)
        delay_ms = min(255, int(entry['delayUs']) // 1000)
        last_idx = len(vals) - 1
        for j, raw_val in enumerate(vals):
            addr_j = base_addr + val_bytes * j
            if addr_j > 0xFFFF:
                raise ValueError(f"Flattened register address overflow: 0x{addr_j:x}")
            val_j = int(raw_val, 16) & mask
            d_ms = delay_ms if j == last_idx else 0
            flat.append((addr_j, val_j, val_bytes, d_ms))
    return flat


def export_dsr2(
    parsed: dict,
    mode_index: int,
    out_path: Path,
    settle_cnt: int = 0,
    bayer_order: int | None = None,
    mipi_vc: int = 0,
    skew_cal: bool | None = None,
) -> dict:
    if not 0 <= mode_index < len(parsed['modes']):
        raise ValueError(f"modeIndex {mode_index} out of range (0..{len(parsed['modes']) - 1})")
    if not 0 <= mipi_vc < 32:
        raise ValueError(f"Invalid mipi_vc: {mipi_vc}")

    mode = parsed['modes'][mode_index]
    st0 = mode['streams'][0]
    width = int(st0['width'])
    height = int(st0['height'])
    bits = int(st0['bitWidth'])
    stride = ((width * bits // 8) + 15) & ~15
    rate_mbps = max(1, int(round(int(mode['dataRateHint']) / 1_000_000)))
    phy_type = 1 if mode['phy'] == 'C-PHY' else 0
    lanes = int(mode['laneCount'])
    mipi_dt = int(st0['mipiDataType'], 16) & 0xFF
    bayer = infer_bayer_order(parsed, bayer_order)

    init_flat = flatten_dsr2_section(parsed.get('initSettings', []))
    mode_flat = flatten_dsr2_section(mode.get('regSettings', []))
    on_flat = flatten_dsr2_section(parsed.get('streamOnSettings', []))
    off_flat = flatten_dsr2_section(parsed.get('streamOffSettings', []))

    for name, sec in (('init', init_flat), ('mode', mode_flat), ('on', on_flat), ('off', off_flat)):
        if len(sec) > 0xFFFF:
            raise ValueError(f"DSR2 section '{name}' exceeds uint16_t count: {len(sec)}")

    total_entries = len(init_flat) + len(mode_flat) + len(on_flat) + len(off_flat)
    if total_entries > DADA_SENSOR_MAX_REG_ENTRIES:
        raise ValueError(f"DSR2 total entries {total_entries} exceeds DADA_SENSOR_MAX_REG_ENTRIES ({DADA_SENSOR_MAX_REG_ENTRIES})")

    all_flat = init_flat + mode_flat + on_flat + off_flat
    has_16bit = any(vb == 2 for _, _, vb, _ in (init_flat + mode_flat)) or any(vb == 2 for _, _, vb, _ in all_flat)
    val_width = 2 if has_16bit else 1

    flags = DADA_DSR2_FLAG_16BIT_VAL if val_width == 2 else 0
    use_skew = skew_cal if skew_cal is not None else (phy_type == 0 and rate_mbps > 1500)
    if use_skew:
        flags |= DADA_DSR2_FLAG_SKEW_CAL

    hdr = struct.pack(
        '<IHHBBBBHHIIIHHHHBBH',
        DADA_DSR2_MAGIC,
        DADA_DSR2_VERSION,
        flags,
        val_width,
        bayer,
        phy_type,
        lanes,
        width,
        height,
        stride,
        rate_mbps,
        settle_cnt,
        len(init_flat),
        len(mode_flat),
        len(on_flat),
        len(off_flat),
        mipi_dt,
        mipi_vc,
        0,
    )
    if len(hdr) != 40:
        raise AssertionError(f"Unexpected DSR2 header size: {len(hdr)}")

    buf = bytearray(hdr)
    for addr_j, val_j, val_bytes, d_ms in all_flat:
        buf += struct.pack('<HHBB', addr_j, val_j, val_bytes, d_ms)

    if len(buf) > DADA_SENSOR_MAX_REG_BLOB_BYTES:
        raise ValueError(
            f"DSR2 blob size {len(buf)} exceeds DADA_SENSOR_MAX_REG_BLOB_BYTES ({DADA_SENSOR_MAX_REG_BLOB_BYTES})"
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(buf))
    return {
        'blob': out_path.name,
        'modeIndex': mode_index,
        'width': width,
        'height': height,
        'stride': stride,
        'fps': mode['fps'],
        'phy': mode['phy'],
        'lanes': lanes,
        'rateMbps': rate_mbps,
        'valWidth': val_width,
        'bayerOrder': bayer,
        'flags': flags,
        'counts': {
            'init': len(init_flat),
            'mode': len(mode_flat),
            'on': len(on_flat),
            'off': len(off_flat),
            'total': total_entries,
        },
        'bytes': len(buf),
    }


def export_all_dada(
    sensormodule_dir: Path,
    out_dir: Path,
    variant: str = 'i',
    settle_cnt: int = 0,
) -> list[dict]:
    if variant not in DADA_EXPORT_SPECS:
        raise ValueError(f"Unsupported sensormodule variant: {variant}")
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for sm_name, items in DADA_EXPORT_SPECS[variant]:
        sm_path = sensormodule_dir / sm_name
        if not sm_path.is_file():
            raise FileNotFoundError(f"Missing sensormodule binary: {sm_path}")
        for blob_name, mode_idx, exp_w, exp_h in items:
            parsed = parse_sensormodule(sm_path, export_mode_regs=mode_idx)
            mode = parsed['modes'][mode_idx]
            st0 = mode['streams'][0]
            if int(st0['width']) != exp_w or int(st0['height']) != exp_h:
                raise ValueError(
                    f"{sm_name} mode {mode_idx} expected {exp_w}x{exp_h}, got {st0['width']}x{st0['height']}"
                )
            info = export_dsr2(parsed, mode_idx, out_dir / blob_name, settle_cnt=settle_cnt)
            info['sourceSensormodule'] = sm_name
            manifest.append(info)
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('inputs', nargs='*', type=Path, help='One or more com.qti.sensormodule.*.bin files')
    ap.add_argument('--output', type=Path, default=None, help='Optional JSON output path')
    ap.add_argument('--export-mode-regs', type=int, default=None, help='Include decoded register table for this mode index')
    ap.add_argument('--export-dsrg', type=Path, default=None, help='Export compact DSRG binary register table for --export-mode-regs')
    ap.add_argument('--export-dsr2', type=Path, default=None, help='Export versioned DSR2 binary register table for --export-mode-regs')
    ap.add_argument('--export-all-dada', type=Path, default=None, help='Export all Xiaomi 15 (dada) DSR2 blobs to output directory')
    ap.add_argument('--sensormodule-dir', type=Path, default=DEFAULT_SENSORMODULE_DIR, help='Directory containing com.qti.sensormodule.*.bin files')
    ap.add_argument('--variant', choices=('i', 'ii'), default='i', help='Sensormodule hardware variant (default: i)')
    ap.add_argument('--settle-cnt', type=int, default=0, help='Optional CSIPHY settle_cnt override in DSRG/DSR2 header')
    ap.add_argument('--bayer-order', type=int, default=None, choices=(0, 1, 2, 3), help='Optional DSR2 Bayer order override (0=RGGB,1=GRBG,2=BGGR,3=GBRG)')
    ap.add_argument('--mipi-vc', type=int, default=0, help='Optional DSR2 MIPI virtual channel (0..31)')
    args = ap.parse_args()

    if args.export_all_dada is not None:
        manifest = export_all_dada(args.sensormodule_dir, args.export_all_dada, variant=args.variant, settle_cnt=args.settle_cnt)
        if args.output:
            args.output.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        for item in manifest:
            print(
                f"Exported DSR2: {item['blob']:32s} mode={item['modeIndex']:2d} "
                f"{item['width']}x{item['height']}@{item['fps']:5.2f}fps {item['phy']} {item['lanes']}L "
                f"w={item['valWidth']*8}b entries={item['counts']['total']:4d} bytes={item['bytes']}"
            )
        print(f"Exported {len(manifest)} DSR2 blobs (variant={args.variant}) to {args.export_all_dada}")
        return

    if not args.inputs:
        raise SystemExit('Provide at least one input .bin path or --export-all-dada <out_dir>')

    results = [parse_sensormodule(p, export_mode_regs=args.export_mode_regs) for p in args.inputs]
    if args.export_dsrg is not None:
        if args.export_mode_regs is None or len(results) != 1:
            raise SystemExit('--export-dsrg requires exactly 1 input and --export-mode-regs <N>')
        export_dsrg(results[0], args.export_mode_regs, args.export_dsrg, settle_cnt=args.settle_cnt)
        print(f'Exported DSRG blob: {args.export_dsrg} ({args.export_dsrg.stat().st_size} bytes)')
    if args.export_dsr2 is not None:
        if args.export_mode_regs is None or len(results) != 1:
            raise SystemExit('--export-dsr2 requires exactly 1 input and --export-mode-regs <N>')
        info = export_dsr2(
            results[0],
            args.export_mode_regs,
            args.export_dsr2,
            settle_cnt=args.settle_cnt,
            bayer_order=args.bayer_order,
            mipi_vc=args.mipi_vc,
        )
        print(
            f"Exported DSR2 blob: {args.export_dsr2} ({info['bytes']} bytes, "
            f"entries={info['counts']['total']}, val_width={info['valWidth']})"
        )
    text = json.dumps(results, indent=2) + '\n'
    if args.output:
        args.output.write_text(text, encoding='utf-8')
    for r in results:
        s = r['slaveInfo']
        print(f"=== {r['moduleName']} ===")
        print(f"  Slave: 8b={s['slaveAddress8Bit']} (7b={s['slaveAddress7Bit']}), ID reg={s['sensorIdReg']} val={s['sensorIdValue']}, I2C={s['i2cFrequencyMode']}")
        print(f"  PowerUp: " + ' -> '.join(f"{x['typeName']}({x['value']},{x['delayMs']}ms)" for x in r['powerUpSequence']))
        print(f"  StreamOn={len(r['streamOnSettings'])} regs, StreamOff={len(r['streamOffSettings'])} regs, Modes={r['modeCount']}")
        for m in r['modes'][:6]:
            st = ', '.join(f"{x['width']}x{x['height']}@{x['mipiDataType']}/{x['bitWidth']}b" for x in m['streams'])
            print(f"    Mode {m['modeIndex']:2d}: [{st}] {m['fps']:6.2f}fps {m['phy']} {m['laneCount']}L settle={m['settleTimeNs']}ns regs={m['regSettingCount']}")


if __name__ == '__main__':
    main()
