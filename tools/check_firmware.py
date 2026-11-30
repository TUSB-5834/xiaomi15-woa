"""Validate the actual Android payload, nested FV and ACPI from a final image."""
import argparse
import hashlib
import json
import lzma
import struct
import uuid
import zlib
from pathlib import Path

LZMA_GUID = uuid.UUID('ee4e5898-3914-4259-9d6e-dc7bd79403cf')
DADA_BOOT = uuid.UUID('34ac578b-13e4-4512-898a-90a7ee246254')
ACPI_FILE = uuid.UUID('7e374e25-8e01-4fee-87f2-390c23c606cd')


def sections(data):
    cursor = 0
    while cursor + 4 <= len(data):
        size = int.from_bytes(data[cursor:cursor+3], 'little')
        kind = data[cursor+3]
        header = 4
        if size == 0xffffff:
            size = struct.unpack_from('<I', data, cursor+4)[0]
            header = 8
        assert header <= size <= len(data)-cursor, 'Bad section length'
        section = data[cursor:cursor+size]
        yield kind, section, header
        cursor = (cursor + size + 3) & ~3


def firmware_files(volume):
    assert volume[40:44] == b'_FVH'
    length = struct.unpack_from('<Q', volume, 32)[0]
    header = struct.unpack_from('<H', volume, 48)[0]
    assert length <= len(volume) and header % 2 == 0
    assert sum(struct.unpack(f'<{header//2}H', volume[:header])) & 0xffff == 0, 'Bad FV checksum'
    cursor = (header + 7) & ~7
    result = {}
    while cursor + 24 <= length:
        if volume[cursor:cursor+24] == b'\xff'*24:
            break
        guid = uuid.UUID(bytes_le=volume[cursor:cursor+16])
        kind = volume[cursor+18]
        size = int.from_bytes(volume[cursor+20:cursor+23], 'little')
        file_header = 24
        if size == 0xffffff:
            size = struct.unpack_from('<Q', volume, cursor+24)[0]
            file_header = 32
        assert file_header <= size <= length-cursor, 'Bad FFS length'
        if kind != 0xf0:
            result[guid] = volume[cursor+file_header:cursor+size]
        cursor = (cursor+size+7) & ~7
    return result


def validate(image_path, fd_path, shim_path, dtb_path, check_buttons=False, check_gic_probe=False, check_kernel_eem=False, check_amu_compat=False, amu_label='R13', check_ufs=False, ufs_mmio_size=0x3000, amu_version='26100.1', check_usb_host=False, check_usb_power_probe=False, check_ucsi_probe=False, check_ucsi_open=False, check_ucsi_stage=False, check_adsp_init=False, check_adsp_nc=False, check_otg_pmic=False, check_gpio10=False, check_touch=False, check_wlan=False):
    image, fd, shim, dtb = [path.read_bytes() for path in (image_path, fd_path, shim_path, dtb_path)]
    assert image[:8] == b'ANDROID!'
    kernel_size, ramdisk_size = struct.unpack_from('<II', image, 8)
    assert struct.unpack_from('<I', image, 40)[0] == 4
    assert struct.unpack_from('<I', image, 20)[0] == 1584
    kernel = image[4096:4096+kernel_size]
    decompressor = zlib.decompressobj(31)
    payload = decompressor.decompress(kernel) + decompressor.flush()
    assert decompressor.eof and decompressor.unused_data == dtb, 'Appended DTB mismatch'
    assert payload == shim + fd, 'Final FD/BootShim mismatch'
    assert len(fd) == 0x300000
    compact_start = fd.find(b'_FVH') - 40
    assert compact_start >= 0
    compact_files = firmware_files(fd[compact_start:])
    main = None
    for data in compact_files.values():
        for kind, section, header in sections(data):
            if kind == 2 and uuid.UUID(bytes_le=section[header:header+16]) == LZMA_GUID:
                offset = struct.unpack_from('<H', section, header+16)[0]
                expanded = lzma.decompress(section[offset:])
                for inner_kind, inner_section, inner_header in sections(expanded):
                    if inner_kind == 0x17:
                        main = firmware_files(inner_section[inner_header:])
    assert main is not None and DADA_BOOT in main, 'Missing DadaBoot in final FD'
    for kind, section, header in sections(main[DADA_BOOT]):
        if kind == 0x10:
            executable = section[header:]
            pe_offset = struct.unpack_from('<I', executable, 0x3c)[0]
            assert executable[pe_offset:pe_offset+4] == b'PE\0\0'
            assert struct.unpack_from('<H', executable, pe_offset+4)[0] == 0xaa64, 'Wrong DadaBoot architecture'
    if check_gic_probe:
        assert b'gic probe complete cpu_count=' in executable, 'Missing GIC probe in final DadaBoot'
        assert 'BASELINE-R7.TXT'.encode('utf-16le') in executable, 'Wrong GIC probe log filename'
        assert b'automatic standard WinPE attempt' not in executable, 'Windows auto boot remains enabled'
        assert b'before StartImage bootmgfw' not in executable, 'Windows loader remains in diagnostic build'
    if check_usb_power_probe:
        assert not (check_kernel_eem or check_amu_compat or check_usb_host), 'Probe does not attempt Windows'
        for marker in (b'usb power probe fixed owner and ABI validated revision=0x10003',
                       b'usb power sample=', b'usb power probe complete; no Windows attempt'):
            assert marker in executable, 'Missing guarded USB power observation'
        log_name = 'BASELINE-R33.TXT' if check_gpio10 else ('BASELINE-R32.TXT' if check_otg_pmic else 'BASELINE-R26.TXT')
        assert log_name.encode('utf-16le') in executable
        for marker in (b'before StartImage bootmgfw', b'automatic standard WinPE attempt'):
            assert marker not in executable, 'Windows remains active in observation build'
        power_guid = uuid.UUID('11faed4c-b21f-4d88-8e48-c4c28a1e50df')
        power_images = [s[h:] for k, s, h in sections(main[power_guid]) if k == 0x10]
        assert len(power_images) == 1
        assert hashlib.sha256(power_images[0]).hexdigest() == '799081f98d4de355fdb30f912081a4a34b65b79a998c261ee524fcc545553bb3', 'Getter ABI binary changed'
    if check_otg_pmic:
        assert check_usb_power_probe and not check_ucsi_probe
        label = b'R33' if check_gpio10 else b'R32'
        for marker in (b'pmic ' + label + b' fixed owner/ABI validated revision=0x10003 read-rva=0x141c',
                       b'pmic ' + label + b' read tick=', b'pmic ' + label + b' GPIO identity differs from Android; stopped'):
            assert marker in executable, 'Missing guarded PMIC observation'
        assert b'adsp R31 before SCM' not in executable, 'ADSP probe remains active'
        spmi_guid = uuid.UUID('2a7b4bef-80cd-49e1-b473-374ba4d673fc')
        spmi_images = [s[h:] for k, s, h in sections(main[spmi_guid]) if k == 0x10]
        assert len(spmi_images) == 1
        assert hashlib.sha256(spmi_images[0]).hexdigest() == '718ef88af427a8f931c8bbe1bd75f2e323e45c3669df91cf25552ae140c18fa8', 'SPMI read ABI binary changed'
    if check_gpio10:
        assert check_otg_pmic
        for marker in (b'gpio10 R33 Android direction/output applied and readback verified',
                       b'gpio10 R33 original configuration restored and readback verified',
                       b'gpio10 R33 baseline differs; no writes'):
            assert marker in executable, 'Missing guarded GPIO10 apply/restore path'
    assert not check_ucsi_open or check_ucsi_probe, 'GLINK open check requires UCSI probe'
    assert not check_ucsi_stage or check_ucsi_open, 'GLINK stage check requires open probe'
    assert not check_adsp_init or check_ucsi_stage, 'ADSP init check requires GLINK stage probe'
    assert not check_adsp_nc or check_adsp_init, 'Normal NC metadata check requires ADSP init'
    if check_ucsi_probe:
        assert not (check_kernel_eem or check_amu_compat or check_usb_host or check_usb_power_probe)
        for marker in (b'ucsi probe fixed owner and ABI validated revision=0x1000b',
                       b'ucsi probe before read48', b'ucsi probe complete; no command or role writes'):
            assert marker in executable
        ucsi_label = 'R31' if check_adsp_nc else 'R30' if check_adsp_init else 'R29' if check_ucsi_stage else 'R28' if check_ucsi_open else 'R27'
        assert f'BASELINE-{ucsi_label}.TXT'.encode('utf-16le') in executable
        if check_ucsi_open:
            for marker in (b'ucsi backend before open flags=', b'ucsi probe before GLINK open',
                           b'ucsi GLINK open=', b'ucsi probe zero version after open; stopped'):
                assert marker in executable
            if check_ucsi_stage:
                for marker in (b'ucsi stage before dependency=', b'ucsi stage after dependency=', b'elapsed-ticks='):
                    assert marker in executable
        else:
            assert b'ucsi probe before GLINK open' not in executable
        assert b'before StartImage bootmgfw' not in executable and b'automatic standard WinPE attempt' not in executable
        glink_guid = uuid.UUID('6d4a9cf7-cc0c-42b0-aa89-f6a6a8d99273')
        glink_images = [s[h:] for k, s, h in sections(main[glink_guid]) if k == 0x10]
        assert len(glink_images) == 1
        assert hashlib.sha256(glink_images[0]).hexdigest() == '2039d221d43291c002fbb19fc617a6ae343a6764840c472171192cf8bbd9469a', 'UCSI ABI binary changed'
        transport_guid = uuid.UUID('7942a7eb-b7d5-4e2e-b908-831e4de55b58')
        transport_images = [s[h:] for k, s, h in sections(main[transport_guid]) if k == 0x10]
        assert len(transport_images) == 1
        assert hashlib.sha256(transport_images[0]).hexdigest() == 'b3a9713625d71fa1c104541b6fcce9c564a6b737cf0afbc860a13dfe3bbc6fe8', 'GLINK transport binary changed'
        if check_adsp_init:
            for marker in (f'adsp {ucsi_label} step='.encode(), f'adsp {ucsi_label} scm='.encode(),
                           f'adsp {ucsi_label} failed; no GLINK or UCSI calls'.encode()):
                assert marker in executable
            assert '\\EFI\\DADA\\ADSP-R30'.encode('utf-16le') in executable
            assert b'lcx.lvl\0' in executable and b'lmx.lvl\0' in executable
            assert b'{class: image, res: load_state, name: adsp, val: on}' in executable
            assert b'gen80000_zap' not in executable, 'GPU loading outside ADSP experiment'
            scm_images = [s[h:] for k, s, h in sections(main[uuid.UUID('4b4973ee-401b-4f36-a6a9-533dfccdfc33')]) if k == 0x10]
            assert len(scm_images) == 1
            assert hashlib.sha256(scm_images[0]).hexdigest() == '75a1b163d6a0d9bdea480e2bb9c0972a045ab4f882e5b0c02a213e9972f21415', 'SCM ABI binary changed'
            if check_adsp_nc:
                for marker in (b'adsp R31 SCM table=', b'adsp R31 SCM owner base=', b'fixed SCM owner/ABI',
                               b'adsp R31 before SCM id=', b'adsp R31 metadata before address=',
                               b'adsp R31 metadata normal-nc status=', b'adsp R31 metadata restore address='):
                    assert marker in executable, 'Missing R31 SCM/metadata observation'
    if check_kernel_eem:
        for marker in (b'usb before StopDevice', b'usb before StartController', b'before StartImage bootmgfw'):
            assert marker in executable, 'Missing USB handoff/standard Windows entry'
        assert (f'BASELINE-{amu_label}.TXT' if check_amu_compat else 'BASELINE-R8.TXT').encode('utf-16le') in executable
    if check_amu_compat:
        assert check_kernel_eem, 'R13 retains the audited R8 USB/ACPI configuration'
        if amu_version == 'signature-auto':
            assert f'AMU compat {amu_label} armed; signature-based ARM64 kernel matching'.encode() in executable
            for name in (b'ntoskrnl.exe', b'KeBugCheckEx', b'PsGetCurrentProcess', b'RtlInitUnicodeString'):
                assert name in executable, 'Missing mapped-kernel identity guard'
        else:
            assert f'AMU compat {amu_label} armed; fixed ARM64 {amu_version} kernel only'.encode() in executable
        assert f'AMU compat {amu_label} probes='.encode() in executable
        signature = bytes.fromhex('00008052080438d508b56cd3c8000034a8d23bd5080d00121f3d00710820805200019f1a080538d5082d08531f05007104294f7aa0000054089c3bd5083d0b534800003400000032c0035fd6')
        assert signature in executable, 'Fixed full AMU function signature missing'
    if check_usb_host:
        assert check_kernel_eem and amu_label in ('R22', 'R23')
        for marker in (b'usb host before GCTL=', b'usb host after DCTL='):
            assert marker in executable, 'Missing conditional host handoff diagnostics'
        if amu_label == 'R22':
            assert b'usb host clocks power=' in executable
            assert b'usb host conditional ACPI handoff ready; ROLE change deferred to _INI' in executable
        else:
            assert b'usb host GCC check deferred to ACPI _STA' in executable
            assert b'usb device halted; clock eligibility and ROLE change deferred to ACPI' in executable
            assert b'usb host clocks power=' not in executable
    assert uuid.UUID('aab3207e-c482-4d64-a5b9-cc4b87214b35') not in main, 'OnePlus WindowsBoot included'
    if check_buttons:
        buttons_guid = uuid.UUID('33bd5a15-798a-4c9b-a45e-ef1ba72b2550')
        assert buttons_guid in main, 'Missing dada-only button driver'
        assert uuid.UUID('5bd181db-0487-4f1a-ae73-820e165611b3') not in main, 'Original button driver still packaged'
        assert uuid.UUID('68a710ab-a58d-4c0b-be1e-5f6ee2c36ad8') not in main, 'OplusProject still packaged'
        button_images = [s[h:] for k,s,h in sections(main[buttons_guid]) if k == 0x10]
        assert len(button_images) == 1
        button_pe = button_images[0]
        pe = struct.unpack_from('<I', button_pe, 0x3c)[0]
        assert button_pe[pe:pe+4] == b'PE\0\0' and struct.unpack_from('<H', button_pe, pe+4)[0] == 0xaa64
        count = struct.unpack_from('<H', button_pe, pe+6)[0]
        section_start = pe+24+struct.unpack_from('<H', button_pe, pe+20)[0]
        def instruction(rva):
            for index in range(count):
                offset = section_start+40*index
                _, start, size, raw = struct.unpack_from('<IIII', button_pe, offset+8)
                if start <= rva < start+size:
                    return button_pe[raw+rva-start:raw+rva-start+4]
            raise AssertionError(f'Unmapped button RVA {rva:#x}')
        assert instruction(0x39e0) == bytes.fromhex('0d000014'), 'Oplus lookup patch missing'
        assert instruction(0x3a94) == bytes.fromhex('92000014'), 'Oplus callbacks patch missing'
        assert instruction(0x3cf4) == bytes.fromhex('00013fd6'), 'PMIC extended lookup modified'
        assert instruction(0x3d0c) == bytes.fromhex('00013fd6'), 'PMIC battery check modified'
    assert ACPI_FILE in main
    tables = []
    for kind, section, header in sections(main[ACPI_FILE]):
        if kind != 0x19:
            continue
        table = section[header:]
        size = struct.unpack_from('<I', table, 4)[0]
        assert size == len(table), 'Bad ACPI length'
        packaged_sum = sum(table) % 256
        # AcpiPlatformDxe computes byte 9 before InstallAcpiTable. C-generated
        # tables legitimately carry a zero placeholder; AML already has a sum.
        if packaged_sum:
            assert table[9] == 0 and table[:4] != b'DSDT', 'Unexpected ACPI checksum'
        normalized = bytearray(table)
        normalized[9] = 0
        normalized[9] = (-sum(normalized)) & 255
        assert sum(normalized) % 256 == 0
        assert table[10:16] == b'XIAOMI', 'Wrong ACPI OEM'
        if table[:4] == b'APIC':
            cursor = 44
            processors = []
            while cursor < size:
                kind, length = table[cursor:cursor+2]
                assert length >= 2 and cursor+length <= size, 'Invalid MADT subtable'
                if kind == 11:
                    assert length == 80
                    processors.append(struct.unpack_from('<I', table, cursor+8)[0])
                cursor += length
            assert sorted(processors) == list(range(8)), 'Invalid MADT CPU UID set'
        if table[:4] == b'PPTT':
            cursor = 36
            parents = {}
            caches = {}
            proc_refs = []
            processors = []
            while cursor < size:
                kind, length = table[cursor:cursor+2]
                assert length >= 4 and cursor+length <= size, 'Invalid PPTT node length'
                if kind == 0:
                    assert length >= 20
                    flags, parent, uid, resources = struct.unpack_from('<IIII', table, cursor+4)
                    assert length == 20 + 4 * resources, 'Invalid PPTT processor resource length'
                    parents[cursor] = parent
                    if resources:
                        proc_refs.extend(struct.unpack_from(f'<{resources}I', table, cursor+20))
                    if flags & 2:
                        processors.append(uid)
                elif kind == 1:
                    assert length == 28, 'Invalid ACPI 6.4 PPTT cache node length'
                    cache_flags, _, cache_size, _, _, _, _, cache_id = struct.unpack_from('<IIIIBBHI', table, cursor+4)
                    assert cache_size > 0
                    if cache_flags & 0x80:
                        assert cache_id != 0, 'ACPI 6.4 reserves PPTT CacheId 0'
                    caches[cursor] = cache_id
                else:
                    raise AssertionError(f'Unexpected PPTT node type {kind}')
                cursor += length
            assert sorted(processors) == list(range(8))
            assert all(ref in caches for ref in proc_refs), 'Invalid PPTT private cache reference'
            if caches:
                assert len(caches) == len(set(caches.values())), 'Duplicate PPTT CacheId'
            for offset, parent in parents.items():
                chain = {offset}
                while parent:
                    assert parent in parents and parent not in chain, 'Invalid PPTT parent graph'
                    chain.add(parent)
                    parent = parents[parent]
        if table[:4] == b'DBG2':
            assert check_kernel_eem or check_usb_power_probe or check_ucsi_probe, 'Unexpected debug table in normal baseline'
            offset, count = struct.unpack_from('<II', table, 36)
            assert offset == 44 and count == 1 and size == 144
            info = table[offset:]
            assert struct.unpack_from('<H', info, 1)[0] == len(info) and info[3] == 2
            assert struct.unpack_from('<HH', info, 12) == (0x8003, 0x5143)
            bar, sizes = struct.unpack_from('<HH', info, 18)
            assert bar == 22 and sizes == 46
            assert [struct.unpack_from('<Q', info, bar+12*i+4)[0] for i in range(2)] == [0xA600000]*2
            assert struct.unpack_from('<II', info, sizes) == (0x100000, 0x1000)
            assert struct.unpack_from('<H', info, 6)[0] == 54 and info[54:56] == b'.\0'
            assert struct.unpack_from('<III', info, 56) == (5, int.from_bytes(b'2XIF','little'), 2)
            assert struct.unpack_from('<BBHIII', info, 68) == (0,2,0,0xF8810,0xFFFFFFFF,(1<<20)|(1<<28))
            assert struct.unpack_from('<BBHIII', info, 84) == (0,2,0,0xF8830,0xFFFFFFFF,1<<24)
        if table[:4] == b'DSDT' and check_ufs:
            assert table.count(b'QCOM24A5\0') == 1, 'Require one UFS binding ID'
            assert b'\x86\x09\x00\x01' + struct.pack('<II', 0x1D84000, ufs_mmio_size) in table, 'Wrong UFS MMIO resource'
            assert b'\x89\x06\x00\x01\x01' + struct.pack('<I', 297) in table, 'Wrong UFS IRQ resource'
            assert b'\x08_CCA\x01' in table, 'Coherent UFS declaration missing'
        if table[:4] == b'DSDT' and (check_usb_host or check_usb_power_probe or check_ucsi_probe):
            assert table.count(b'PNP0D10\0') == 1, 'Require one xHCI binding ID'
            assert b'\x86\x09\x00\x01' + struct.pack('<II', 0xA600000, 0x8000) in table, 'Wrong xHCI aperture'
            assert b'\x89\x06\x00\x01\x01' + struct.pack('<I', 165) in table, 'Wrong xHCI IRQ'
            for field in (b'UCLK', b'UCOR', b'PWUP', b'CHLT', b'AHLT', b'ROLE', b'DRUN', b'DHLT', b'_STA', b'_INI'):
                assert field in table, 'Missing conditional xHCI power/role field'
        if table[:4] == b'DSDT' and check_touch:
            assert table.count(b'DAD3910\0') == 1 and table.count(b'TCH0') == 1
            touch_revision = struct.unpack_from('<I', table, 24)[0]
            assert touch_revision in (3, 4, 5, 6), 'Wrong touch OEM revision'
            resources = [(0xA88000, 0x4000), (0xA14000, 0x10000),
                         (0xF128000, 0x4000), (0x100000, 0x60000),
                         (0x16520000, 0x10000), (0x81C60000, 0x20000),
                         (0x15000000, 0x1000), (0xF1A1000, 0x2000)]
            if touch_revision >= 4:
                resources.append((0x15001000, 0xff000))
            contract = b''.join(b'\x86\x09\x00' + bytes([0 if i in (5, 8) else 1]) +
                                struct.pack('<II', base, length)
                                for i, (base, length) in enumerate(resources))
            assert contract in table, 'Touch resources/order/permissions differ'
        if table[:4] == b'DSDT' and check_wlan:
            assert table.count(b'DADW7861\0') == 1 and table.count(b'WLN0') == 1
            wlan_revision = struct.unpack_from('<I', table, 24)[0]
            assert wlan_revision in (5, 6), 'Wrong WLAN OEM revision'
            wlan_resources = [(0x40400000, 0x200000), (0x40100000, 0x1000),
                              (0x40000000, 0x1000), (0x1c00000, 0x3000)]
            if wlan_revision == 5:
                wlan_resources += [(0x15000000, 0x1000), (0x15001000, 0xff000)]
            wlan_contract = b''.join(b'\x86\x09\x00' + bytes([0 if i == 5 else 1]) +
                                     struct.pack('<II', base, length)
                                     for i, (base, length) in enumerate(wlan_resources))
            assert wlan_contract in table, 'WLAN resource order or permissions differ'
            assert b'\x89\x06\x00\x01\x01' + struct.pack('<I', 173) in table, 'Wrong WLAN MSI IRQ'
            if wlan_revision == 6:
                for flags, base, length in [(1, 0x15000000, 0x1000), (0, 0x15001000, 0xff000)]:
                    assert table.count(b'\x86\x09\x00' + bytes([flags]) + struct.pack('<II', base, length)) == 1, 'SMMU resources must have one MMIO owner'
        tables.append({'signature': table[:4].decode(), 'length': size,
                       'packaged_sum': packaged_sum, 'checksum_at_install': 'AcpiPlatformDxe'})
    expected_tables = {'DSDT','FACP','GTDT','APIC','PPTT'} | ({'DBG2'} if check_kernel_eem or check_usb_power_probe or check_ucsi_probe else set())
    assert {table['signature'] for table in tables} == expected_tables
    return {'boot_sha256': hashlib.sha256(image).hexdigest(), 'boot_size': len(image),
            'fd_sha256': hashlib.sha256(fd).hexdigest(), 'fd_size': len(fd),
            'header_version': 4, 'kernel_size': kernel_size, 'ramdisk_size': ramdisk_size,
            'dtb_sha256': hashlib.sha256(dtb).hexdigest(), 'main_fv_file_count': len(main),
            'dada_boot_present': True, 'oneplus_windows_boot_absent': True, 'acpi': tables,
            'dada_buttons_patch_verified': check_buttons,
            'gic_probe_only_verified': check_gic_probe,
            'kernel_eem_candidate_verified': check_kernel_eem,
            'fixed_26100_amu_candidate_verified': check_amu_compat and amu_version != 'signature-auto',
            'signature_amu_candidate_verified': check_amu_compat and amu_version == 'signature-auto',
            'fixed_amu_kernel_version': amu_version if check_amu_compat and amu_version != 'signature-auto' else None,
            'dada_ufs_resource_candidate_verified': check_ufs,
            'dada_ufs_mmio_size': ufs_mmio_size if check_ufs else None,
            'dada_usb_host_candidate_verified': check_usb_host,
            'dada_touch_resources_verified': check_touch,
            'dada_wlan_resources_verified': check_wlan,
            'dada_usb_power_observation_verified': check_usb_power_probe,
            'dada_otg_pmic_observation_verified': check_otg_pmic,
            'dada_gpio10_comparison_verified': check_gpio10,
            'dada_ucsi_read_observation_verified': check_ucsi_probe,
            'dada_ucsi_open_observation_verified': check_ucsi_open,
            'dada_ucsi_stage_observation_verified': check_ucsi_stage,
            'dada_adsp_initialization_candidate_verified': check_adsp_init,
            'dada_adsp_normal_nc_candidate_verified': check_adsp_nc,
            'hardware_result': 'not-verified', 'windows_result': 'not-verified'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('image', type=Path)
    parser.add_argument('fd', type=Path)
    parser.add_argument('shim', type=Path)
    parser.add_argument('dtb', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--dada-buttons', action='store_true', help='Verify the R5 dada-only driver and retained PMIC check')
    parser.add_argument('--gic-probe', action='store_true', help='Require the R7 probe and disabled Windows loader in final DadaBoot')
    parser.add_argument('--kernel-eem', action='store_true', help='Verify R8 handoff and single Qualcomm DBG2 entry')
    parser.add_argument('--amu-compat', action='store_true', help='Require R13 fixed-kernel AMU compatibility code and log')
    parser.add_argument('--amu-label', choices=('R13', 'R14', 'R17', 'R18', 'R21', 'R22', 'R23'), default='R13', help='Expected AMU candidate log label')
    parser.add_argument('--amu-version', choices=('26100.1', '26100.9457'), default='26100.1')
    parser.add_argument('--ufs', action='store_true', help='Verify the R17 UFS ACPI resources in final DSDT')
    parser.add_argument('--ufs-mmio-size', type=lambda value: int(value, 0), choices=(0x3000, 0x1c000), default=0x3000, help='Expected UFS aperture: R17 0x3000 or R18 0x1c000')
    parser.add_argument('--usb-host', action='store_true', help='Verify R22 conditional xHCI host handoff and resources')
    parser.add_argument('--usb-power-probe', action='store_true', help='Verify R26 guarded getters and no Windows attempt')
    parser.add_argument('--otg-pmic-probe', action='store_true', help='Verify R32 guarded SPMI reads and no ADSP/Windows attempt')
    parser.add_argument('--gpio10-test', action='store_true', help='Verify R33 GPIO10-only comparison and rollback paths')
    parser.add_argument('--ucsi-probe', action='store_true', help='Verify R27 guarded UCSI read and fixed transport binary')
    parser.add_argument('--ucsi-open', action='store_true', help='Require R28 GLINK initialization and readiness flags')
    parser.add_argument('--ucsi-stage', action='store_true', help='Require R29 registration handle and open timing')
    parser.add_argument('--adsp-init', action='store_true', help='Require R30 fixed stock ADSP initialization')
    parser.add_argument('--adsp-normal-nc', action='store_true', help='Require R31 Normal NC metadata and fixed SCM owner observation')
    parser.add_argument('--touch', action='store_true', help='Verify the ordered dada S3910 ACPI memory contract')
    parser.add_argument('--wlan', action='store_true', help='Verify dada WLAN BAR/config/MSI/SMMU resource contract')
    args = parser.parse_args()
    result = validate(args.image, args.fd, args.shim, args.dtb, args.dada_buttons, args.gic_probe, args.kernel_eem, args.amu_compat, args.amu_label, args.ufs, args.ufs_mmio_size, args.amu_version, args.usb_host, args.usb_power_probe, args.ucsi_probe, args.ucsi_open, args.ucsi_stage, args.adsp_init, args.adsp_normal_nc, args.otg_pmic_probe, args.gpio10_test, args.touch, args.wlan)
    text = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(text+'\n', encoding='utf-8')
    print(text)
