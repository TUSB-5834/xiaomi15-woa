"""Cross-build the Adreno WDDM and Hexagon KMDF/MCDM kernel components in WoA-Dev."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess

from native_kernel_imports import kernel_import_definition

ROOT = Path(__file__).resolve().parents[1]
DRIVERS = ROOT / 'sources/woa-dada'
SRC = DRIVERS / 'src'
KIT_VER = '10.0.26100.0'
GPU = SRC / 'qcom-gpu'
NPU = SRC / 'qcom-npu'
BOARD = SRC / 'dada-accelerators'
PE_PROBES = {'cdsp-status': 'DadaCdspStatus.exe', 'cdsp-prepare': 'DadaCdspPrepare.exe', 'cdsp-tool': 'DadaCdspTool.exe'}


def run(*args):
    return subprocess.run([str(arg) for arg in args], check=True, stdout=subprocess.PIPE,
                          text=True).stdout


def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def vfs(path):
    if path.is_file():
        return {'type': 'file', 'name': path.name, 'external-contents': str(path)}
    return {'type': 'directory', 'name': path.name, 'contents': [vfs(p) for p in sorted(path.iterdir())]}


def check_pe_machine(path, expected_hdr):
    with path.open('rb') as dll:
        dll.seek(60)
        dll.seek(struct.unpack('<I', dll.read(4))[0])
        if dll.read(6) != expected_hdr:
            raise ValueError(f'Unexpected PE machine header in {path.name}')


def package_native_render(inf, directories, out, multiarch=None):
    mesa, d3d = (directory.resolve(strict=True) for directory in directories)
    mesa_receipt = json.loads((mesa/'build.json').read_text())
    d3d_receipt = json.loads((d3d/'build.json').read_text())
    if sha(mesa/'build.json') != d3d_receipt['mesaBuildReceiptSha256']:
        raise ValueError('Direct3D and Mesa builds do not form a verified pair')
    files = {}
    base_items = [(d3d, 'a830_umd_arm64.dll', 'a830_umd.dll'),
                  (d3d, 'a830_umd_arm64.dll', 'a830_umd_arm64.dll'),
                  (mesa, 'vulkan_freedreno.dll', 'vulkan_freedreno.dll'),
                  (mesa, 'freedreno_icd.json', 'freedreno_icd.json')]
    if multiarch is None:
        base_items.append((mesa, 'a830_gl.dll', 'a830_gl.dll'))
    for component, src_name, dst_name in base_items:
        source = component/'arm64'/src_name
        digest = sha(source)
        expected = (mesa_receipt['files'][src_name] if component == mesa else
                    d3d_receipt['modules'][src_name]['sha256'])
        if digest != expected:
            raise ValueError('User-mode driver differs from its build receipt: ' + src_name)
        if dst_name.endswith('.dll'):
            check_pe_machine(source, b'PE\0\0\x64\xaa')
        shutil.copyfile(source, out/dst_name)
        files[dst_name] = digest
    if multiarch is not None:
        multi = multiarch.resolve(strict=True)
        multi_receipt = json.loads((multi/'multiarch-build.json').read_text())
        multi_pkg = multi/'package'
        if sha(multi_pkg/'a830_gl_arm64.dll') != mesa_receipt['files']['a830_gl.dll']:
            raise ValueError('a830_gl_arm64.dll does not match verified ARM64 Mesa build')
        multi_items = [
            ('a830_gl.dll', b'PE\0\0\x64\xaa'),
            ('a830_gl_arm64.dll', b'PE\0\0\x64\xaa'),
            ('a830_gl_x64.dll', b'PE\0\0\x64\x86'),
            ('a830_gl_x86.dll', b'PE\0\0\x4c\x01'),
            ('vulkan_freedreno_x64.dll', b'PE\0\0\x64\x86'),
            ('freedreno_icd_x64.json', None),
        ]
        for name, expected_hdr in multi_items:
            source = multi_pkg/name
            digest = sha(source)
            if digest != multi_receipt['files'][name]:
                raise ValueError('Multiarch user-mode file differs from receipt: ' + name)
            if expected_hdr is not None:
                check_pe_machine(source, expected_hdr)
            shutil.copyfile(source, out/name)
            files[name] = digest
    if files['vulkan_freedreno.dll'] != d3d_receipt['modules']['vulkan_freedreno.dll']['sha256']:
        raise ValueError('D3D backend expects a different Turnip DLL')
    inserts = {
        'CopyFiles=DriverFiles': 'AddReg=Render.NativeRegistry',
        '[SourceDisksFiles]': '\n'.join(name + '=1' for name in files),
        '[DriverFiles]': '\n'.join(files),
    }
    lines = inf.splitlines()
    for marker, extra in inserts.items():
        if lines.count(marker) != 1:
            raise ValueError('Expected one GPU INF section or directive: ' + marker)
        lines.insert(lines.index(marker) + 1, extra)
    return '\n'.join(lines) + '\n', files


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--kit', type=Path, required=True)
    options.add_argument('--sdk', type=Path, help='Windows SDK root (contains c/Include/<KIT_VER>)')
    options.add_argument('--kernel', type=Path, help='installed ARM64 ntoskrnl.exe (kernel components)')
    options.add_argument('--output', type=Path, required=True)
    options.add_argument('--fastrpc-import', type=Path, help='MCDM import library produced by the paired FastRPC build')
    options.add_argument('--native-umd', type=Path, nargs=2, metavar=('MESA_BUILD', 'D3D_BUILD'),
                         help='include the matched ARM64 user-mode drivers in the GPU package')
    options.add_argument('--multiarch-mesa', type=Path,
                         help='include matched x86/x64/ARM64X OpenGL and Vulkan ICDs')
    options.add_argument('--unified', action='store_true',
                         help='build unified Display+Render WDDM driver (-DDADA_UNIFIED_GPU) for R60 ACPI\\DADG0830')
    options.add_argument('--stock-zap', type=Path, help='stock Xiaomi gen80000_zap.mbn for the Adreno driver or PAS probe')
    options.add_argument('--stock-zap-header', type=Path, help='pre-extracted stock-zap.h header containing DadaZapMetadata and DadaZapShader')
    options.add_argument('--runtime-fw-dir', type=Path, help='directory containing gen80000_gmu.bin, gen80000_sqe.fw, gen80000_aqe.fw')
    options.add_argument('--allow-device-stock-firmware', action='store_true',
                         help='accept signed Xiaomi 15 device-extracted ZAP/GMU/SQE/AQE firmware from other HyperOS builds after ELF/MDT structure checks')
    options.add_argument('component', choices=('gpu', 'qcdxkm8750', 'fastrpc', 'mcdm', 'zap-probe', *PE_PROBES))
    args = options.parse_args()
    if args.native_umd and args.component != 'gpu':
        options.error('--native-umd is only valid for gpu')
    if args.unified and args.component != 'gpu':
        options.error('--unified is only valid for gpu')
    kit = args.kit.resolve(strict=True)
    if args.component not in PE_PROBES and args.kernel is None:
        options.error('--kernel is required for kernel components')
    out = args.output.resolve()
    out.relative_to(ROOT / 'artifacts')
    out.mkdir(parents=True, exist_ok=True)
    sdk_root = args.sdk or (ROOT / 'environment/windows-driver-kit/sdk')
    sdk = (sdk_root / 'c/Include' / KIT_VER).resolve(strict=True)
    inc = kit / 'Include' / KIT_VER
    wdf = kit / 'Include/wdf/kmdf/1.33'
    libs = kit / 'Lib' / KIT_VER / 'km/arm64'
    wdflib = kit / 'Lib/wdf/kmdf/arm64/1.33'
    overlay = []
    for path in (sdk, inc, wdf):
        item = vfs(path)
        item['name'] = str(path)
        overlay.append(item)
    vf = out / 'vfs.json'
    vf.write_text(json.dumps({'version': 0, 'case-sensitive': False, 'roots': overlay}))
    if args.component in PE_PROBES:
        unit = ROOT / 'tools/pe_io_probe' / (args.component.replace('-', '_') + '.c')
        obj = out / (args.component + '.obj')
        binary = out / PE_PROBES[args.component]
        definition = out / 'kernel32.def'
        symbols = ['CloseHandle', 'CreateFileW', 'DeviceIoControl', 'ExitProcess',
                   'FlushFileBuffers', 'GetLastError', 'GetStdHandle', 'Sleep', 'WriteFile']
        if args.component == 'cdsp-prepare':
            symbols.append('GetFileType')
        if args.component == 'cdsp-tool':
            symbols.extend(['GetCommandLineA', 'GetCurrentProcessId', 'ReadFile', 'GetFileSize', 'VirtualAlloc', 'VirtualFree'])
        definition.write_text('LIBRARY kernel32.dll\nEXPORTS\n' + '\n'.join(symbols) + '\n')
        run('llvm-dlltool-18', '-m', 'arm64', '-d', definition, '-l', out / 'kernel32.lib')
        run('clang-18', '--target=aarch64-windows-msvc', '-ivfsoverlay', vf,
            '-std=c17', '-Os', '-Wall', '-Werror', '-ffreestanding', '-fno-builtin',
            '-nostdinc', '-fno-stack-protector', '-D_WIN64=1', '-D_ARM64_=1', '-DUNICODE',
            '-D_UNICODE', '-D_WIN32_WINNT=0x0a00', '-isystem', run('clang-18','-print-resource-dir').strip()+'/include',
            '-isystem', sdk/'um', '-isystem', sdk/'shared', '-isystem', inc/'km/crt', '-c', unit, '-o', obj)
        run('lld-link-18', obj, out/'kernel32.lib', '/entry:mainCRTStartup', '/subsystem:console',
            '/nodefaultlib', '/machine:arm64', '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:'+str(binary))
        receipt = {'component': args.component, 'sourceSha256': sha(unit),
                   'abiSha256': sha(NPU/'uapi.h'), 'sha256': sha(binary), 'output': binary.name}
        (out/'build.json').write_text(json.dumps(receipt, indent=2)+'\n')
        print(binary, receipt['sha256'])
        return
    kernel = args.kernel.resolve(strict=True)
    common = ['clang-18', '--target=aarch64-windows-msvc', '-ivfsoverlay', vf, '-std=c17',
              '-Os', '-ffreestanding', '-fno-builtin', '-fstack-protector-strong', '-nostdinc',
              '-D_ARM64_=1', '-D_WIN64=1', '-D_KERNEL_MODE=1', '-DUNICODE', '-D_UNICODE',
              '-DNTDDI_VERSION=0x0a000010', '-D_WIN32_WINNT=0x0a00',
              '-DKMDF_VERSION_MAJOR=1', '-DKMDF_VERSION_MINOR=33',
              '-Wno-sizeof-array-div', '-Werror=implicit-function-declaration', '-Werror=incompatible-pointer-types']
    for path in (Path(run('clang-18', '-print-resource-dir').strip()) / 'include',
                 sdk/'shared', inc/'shared', inc/'km', inc/'km/crt', wdf):
        common.extend(['-isystem', path])
    objects = []
    units = [BOARD/'entry.c']
    libraries = [libs/'hal.lib', libs/'BufferOverflowFastFailK.lib']
    if args.component == 'gpu':
        name = 'dada_adreno'
        common.append('-DDADA_UNIFIED_GPU' if args.unified else '-DDADA_RENDER_ONLY')
        units += [GPU/(n+'.c') for n in ('hardware', 'power', 'mmu', 'gmu', 'gpu')]
        units += [GPU/'wddm'/(n+'.c') for n in
                  ('miniport', 'bridge', 'display', 'display-power', 'dpu', 'gpu-scanout', 'scanout',
                   'adapter-info', 'memory', 'scheduler', 'present', 'shared-memory')]
        if args.unified:
            units += [SRC/'dada-display'/'command.c', SRC/'dada-display'/'te.c']
        libraries.append(libs/'displib.lib')
        units += [BOARD/'gpu-render.c']
    elif args.component == 'qcdxkm8750':
        name = 'qcdxkm8750'
        common.append('-DQCDX_KM_8750')
        units += [GPU/(n+'.c') for n in ('hardware', 'power', 'mmu', 'gmu', 'gpu')]
        units += [GPU/'wddm'/(n+'.c') for n in
                  ('qcdx_miniport', 'qcdx_display', 'qcdx_dpu', 'qcdx_iris_vpu',
                   'qcdx_adapter_info', 'qcdx_memory', 'qcdx_escape', 'qcdx_scheduler')]
        units += [SRC/'dada-display'/'command.c', SRC/'dada-display'/'te.c']
        libraries.append(libs/'displib.lib')
        units += [BOARD/'gpu-render.c']
    elif args.component == 'zap-probe':
        name = 'dada_zap_probe'
        units += [BOARD/'gpu-pas-probe.c']
    elif args.component == 'fastrpc':
        name = 'dada_cdsp'
        common.extend(['-DDADA_KMDF', '-DDADA_CDSP'])
        units += [NPU/(n+'.c') for n in ('driver','client','link','memory','iommu','rpc','heap','scheduler')]
        units.extend([NPU/'dada-cdsp-stage.c', NPU/'dada-cdsp-pas.c'])
        libraries.extend([wdflib/'wdfdriverentry.lib', wdflib/'wdfldr.lib', libs/'cng.lib'])
    else:
        name = 'dada_npu_mcdm'
        units += [NPU/'mcdm/miniport.c']
        libraries.append(libs/'displib.lib')
    if args.component in ('gpu', 'qcdxkm8750', 'zap-probe'):
        if args.stock_zap_header:
            shutil.copyfile(args.stock_zap_header.resolve(strict=True), out / 'stock-zap.h')
        else:
            if not args.stock_zap or (not args.allow_device_stock_firmware and
                    sha(args.stock_zap) != '4d3ef8ddd30be546c131ff2cf75d10196cc174bdbdb46255b3b1545bdc44a475'):
                raise ValueError('Supply the verified Xiaomi 15 stock ZAP')
            zap = args.stock_zap.read_bytes()
            if zap[:5] != b'\x7fELF\x01':
                raise ValueError('Expected ELF32 signed ZAP image')
            phoff, = struct.unpack_from('<I', zap, 28)
            header, shader, hashes = struct.unpack_from('<8I', zap, phoff), struct.unpack_from('<8I', zap, phoff+32), struct.unpack_from('<8I', zap, phoff+64)
            if (shader[0] != 1 or shader[4] != shader[5] or not 0 < shader[5] <= 4096 or
                    (hashes[6] >> 24) & 7 != 2 or not shader[6] & (1 << 27)):
                raise ValueError('Unexpected signed ZAP layout')
            buffers = {'DadaZapMetadata': zap[:header[4]] + zap[hashes[1]:hashes[1]+hashes[4]],
                       'DadaZapShader': zap[shader[1]:shader[1]+shader[4]]}
            (out/'stock-zap.h').write_text('\n'.join('static const UCHAR '+key+'[] = {' +
                ','.join(hex(byte) for byte in data)+'};' for key,data in buffers.items()))
        common.extend(['-I', out])
        units += [BOARD/'gpu-pas.c', BOARD/'gpu-trace.c']
        asm = out/'smc.obj'
        run('clang-18','--target=aarch64-windows-msvc','-c',BOARD/'gpu-smc.S','-o',asm)
        objects.append(asm)
    for unit in units:
        obj = out/(unit.parent.name+'-'+unit.stem+'.obj')
        run(*common, '-c', unit, '-o', obj)
        objects.append(obj)
    if args.component in ('gpu', 'qcdxkm8750', 'mcdm'):
        # Static WDK display support objects use these ARM64 GS routines.
        seen = set()
        for archive, symbol in [(libs/'ntoskrnl.lib', '__GSHandlerCheck'),
                                (libs/'libcntpr.lib', '__security_push_cookie'),
                                (libs/'libcntpr.lib', '__security_pop_cookie')]:
            matches = re.findall('^' + re.escape(str(archive)) + r':(.+): [0-9a-fA-F]+ T '
                                 + re.escape(symbol) + '$', run('llvm-nm-18','-A','--defined-only',archive),re.M)
            if len(matches) != 1:
                raise ValueError('Missing WDK security implementation for ' + symbol)
            if (archive, matches[0]) in seen:
                continue
            seen.add((archive, matches[0]))
            raw = out/(symbol+'.raw.obj')
            raw.write_bytes(subprocess.check_output(['llvm-ar-18','p',str(archive),matches[0]]))
            obj = out/(symbol+'.obj')
            run('llvm-objcopy-18','--remove-section=.impcall',raw,obj)
            objects.append(obj)
    if args.component == 'mcdm':
        provider = args.fastrpc_import or out.parent/'fastrpc/dada_cdsp.lib'
        libraries.append(provider.resolve(strict=True))
    definition = out/'ntoskrnl.def'
    exports = re.findall(r'^  Name: (.+)$', run('llvm-readobj-18','--coff-exports',kernel),re.M)
    if not {'ExAllocatePool2', 'memcpy', 'memset'}.issubset(exports):
        raise ValueError('Expected ARM64 Windows kernel export source')
    definition.write_text(kernel_import_definition(exports, libs/'ntoskrnl.lib'))
    imports = out/'ntoskrnl-native.lib'
    run('llvm-dlltool-18','-m','arm64','-d',definition,'-l',imports)
    linklibs = [imports]
    for lib in libraries:
        if b'.impcall' in lib.read_bytes():
            filtered = out/lib.name
            run('llvm-objcopy-18','--remove-section=.impcall',lib,filtered)
            lib = filtered
        linklibs.append(lib)
    # Dxgkrnl compares the miniport's fixed file version with the PnP INF version.
    if args.component in ('gpu', 'qcdxkm8750', 'mcdm'):
        raw_inf = (BOARD / (name + '.inf')).read_bytes()
        installed_inf = (raw_inf.decode('utf-16') if raw_inf.startswith((b'\xff\xfe', b'\xfe\xff'))
                         else raw_inf.decode('utf-8'))
        versions = re.findall(r'(?im)^DriverVer\s*=\s*[^,\r\n]+,\s*(\d+\.\d+\.\d+\.\d+)\s*$', installed_inf)
        if len(versions) != 1 or any(int(part) > 65535 for part in versions[0].split('.')):
            raise ValueError('Expected a single four-part DriverVer in ' + name + '.inf')
        version = versions[0]
        if args.component == 'qcdxkm8750':
            description = 'Qualcomm Adreno 830'
        elif args.component == 'gpu':
            description = ('Qualcomm Adreno 830 Unified Display and Render' if args.unified else
                           'Qualcomm Adreno 830 Render')
        else:
            description = 'Qualcomm Hexagon Compute'
        resource = out / 'driver-version.obj'
        script = out / 'driver-version.rc'
        compiled = out / 'driver-version.res'
        run('clang-18', '-E', '-P', '-x', 'c', '-DRC_INVOKED', '-I', sdk/'um', '-I', sdk/'shared',
            '-DDADA_FILE_VERSION=' + version.replace('.', ','),
            '-DDADA_VERSION_TEXT="' + version + '"',
            '-DDADA_FILENAME="' + name + '.sys"',
            '-DDADA_DESCRIPTION="' + description + '"', BOARD/'driver-version.rc', '-o', script)
        run('llvm-rc-18', '/no-preprocess', '/fo', compiled, script)
        run('llvm-cvtres-18', '/machine:arm64', '/timestamp:0', '/out:' + str(resource), compiled)
        objects.append(resource)
    binary = out/(name+'.sys')
    run('lld-link-18',*objects,*linklibs,'/entry:DadaAcceleratorEntry','/machine:ARM64',
        '/alternatename:WdmlibIoCreateDeviceSecure=IoCreateDeviceSecure',
        '/subsystem:native,10.0','/driver','/nodefaultlib','/dynamicbase','/nxcompat',
        '/integritycheck','/release','/tsaware:no','/opt:ref','/timestamp:0','/out:'+str(binary))
    data = binary.read_bytes()
    pe = struct.unpack_from('<I', data, 60)[0]
    if (data[pe:pe+4] != b'PE\0\0' or struct.unpack_from('<H',data,pe+4)[0]!=0xaa64 or
            struct.unpack_from('<H',data,pe+24+68)[0]!=1 or struct.unpack_from('<H',data,pe+24+70)[0]&0x8000):
        raise ValueError('Invalid ARM64 kernel image')
    receipt = {'component': args.component, 'sourceCommit': run('git','-C',DRIVERS,'rev-parse','HEAD').strip(),
               'sourceDirty': bool(run('git','-C',DRIVERS,'status','--porcelain').strip()),
               'kernelExportSource': sha(kernel), 'output': binary.name, 'sha256': sha(binary),
               'windowsLoadTested': False}
    if args.component in ('gpu', 'qcdxkm8750', 'mcdm'):
        receipt['fileVersion'] = version
    if args.component == 'gpu':
        receipt['unifiedDisplayRender'] = bool(args.unified)
    device_ids = {'fastrpc': r'ACPI\DADN8750', 'mcdm': r'ROOT\DADANPU',
                  'gpu': r'ACPI\DADG0830', 'qcdxkm8750': r'ACPI\DADG0830'}
    if args.component in device_ids:
        inf = out/(name+'.inf')
        raw_tpl = (BOARD/inf.name).read_bytes()
        template = (raw_tpl.decode('utf-16') if raw_tpl.startswith((b'\xff\xfe', b'\xfe\xff'))
                    else raw_tpl.decode('utf-8'))
        if args.native_umd:
            template, receipt['nativeUserMode'] = package_native_render(template, args.native_umd, out, args.multiarch_mesa)
        normalized = template.replace('\r\n', '\n').replace('\n', '\r\n')
        inf.write_bytes(normalized.encode('ascii') if normalized.isascii() else (b'\xff\xfe' + normalized.encode('utf-16-le')))
        receipt['hardwareId'] = device_ids[args.component]
        receipt['infSha256'] = sha(inf)
    if args.component == 'mcdm':
        receipt['fastRpcLibrarySha256'] = sha(provider)
    if args.component in ('gpu', 'qcdxkm8750', 'zap-probe'):
        receipt['stockZapSha256'] = sha(args.stock_zap_header) if args.stock_zap_header else sha(args.stock_zap)
    if args.component in ('gpu', 'qcdxkm8750'):
        stock = args.runtime_fw_dir.resolve(strict=True) if args.runtime_fw_dir else args.stock_zap.parent
        receipt['runtimeFirmware'] = {}
        if args.allow_device_stock_firmware:
            for fw_name in ('gen80000_gmu.bin', 'gen80000_sqe.fw', 'gen80000_aqe.fw'):
                src_fw = stock / fw_name
                if not src_fw.is_file() or src_fw.stat().st_size == 0:
                    raise ValueError('Missing runtime GPU firmware: ' + fw_name)
                shutil.copyfile(src_fw, out / fw_name)
                receipt['runtimeFirmware'][fw_name] = sha(out / fw_name)
            if args.component == 'qcdxkm8750':
                vpu_fw = stock / 'vpu35_4v.mbn'
                if vpu_fw.is_file() and vpu_fw.stat().st_size > 0:
                    shutil.copyfile(vpu_fw, out / 'vpu35_4v.mbn')
                    receipt['runtimeFirmware']['vpu35_4v.mbn'] = sha(out / 'vpu35_4v.mbn')
        else:
            manifest_file = stock.parent/'stock-firmware.json'
            if sha(manifest_file) != 'c99f944f84517f483a3bbf582ed4bdf0e42f8f8a8b7fd0a5c4117fc437b61019':
                raise ValueError('Unexpected Xiaomi 15 firmware manifest')
            manifest = {Path(k).name: v for k,v in json.loads(manifest_file.read_text()).items()}
            for fw_name in ('gen80000_gmu.bin', 'gen80000_sqe.fw', 'gen80000_aqe.fw'):
                if sha(stock/fw_name) != manifest[fw_name]['sha256']:
                    raise ValueError('Firmware hash mismatch for '+fw_name)
                shutil.copyfile(stock/fw_name, out/fw_name)
                receipt['runtimeFirmware'][fw_name] = sha(out/fw_name)
    receipt['builderSha256'] = sha(Path(__file__))
    (out/'build.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(binary, receipt['sha256'])


if __name__ == '__main__':
    main()
