"""Cross-build x64/x86/ARM64X Mesa Turnip Vulkan and Freedreno WGL OpenGL ICDs."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'sources/woa-oneplus-ace5-pro'
MESA_SHA = 'bce5f7fbebb934373b86c999a064d52fb5065878dc57f287f95346648ec832e9'
MESA_REV = '96cb43121031992b85767f9c1be8f3f48e22b1d2'


def write(path, text):
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def check_pe(path, expected_machine):
    with path.open('rb') as image:
        if image.read(2) != b'MZ':
            raise ValueError(f'{path.name} has no DOS header')
        image.seek(0x3c)
        image.seek(struct.unpack('<I', image.read(4))[0])
        sig, machine = struct.unpack('<4sH', image.read(6))
    if (sig, machine) != (b'PE\0\0', expected_machine):
        raise ValueError(f'{path.name} has unexpected PE machine 0x{machine:04x}')


def coff_exports(path):
    out = subprocess.check_output(['llvm-readobj-18', '--coff-exports', str(path)], text=True)
    return re.findall(r'^  Name: (.+)$', out, re.M)


def write_cross(path, clang_cl, target_triple, windres_target, cpu_family, cpu, vf, headers, libs, extra_flags=()):
    compiler = [clang_cl, f'--target={target_triple}', '-fuse-ld=lld', '-vfsoverlay', str(vf), *extra_flags]
    resource = ['llvm-windres-18', f'--target={windres_target}',
                '--preprocessor=clang-18', '--preprocessor-arg=-E',
                '--preprocessor-arg=-x', '--preprocessor-arg=c',
                '--preprocessor-arg=-DRC_INVOKED', '--preprocessor-arg=-ivfsoverlay',
                '--preprocessor-arg=' + str(vf)]
    for h in headers:
        compiler += ['/imsvc', str(h)]
        resource += ['--include-dir=' + str(h)]
    link = ['/LIBPATH:' + str(p) for p in libs]
    write(path, f"""[binaries]
c = {compiler!r}
cpp = {compiler!r}
ar = 'llvm-lib'
strip = 'llvm-strip'
windres = {resource!r}
[host_machine]
system = 'windows'
cpu_family = {cpu_family!r}
cpu = {cpu!r}
endian = 'little'
[properties]
needs_exe_wrapper = true
[built-in options]
c_link_args = {link!r}
cpp_link_args = {link!r}
""")
    return compiler, link


def build_mesa_arch(src, build_dir, cross_file, wgl_name, build_vulkan, patch, jobs):
    options = [
        '--buildtype=release', '--wrap-mode=nofallback', '--force-fallback-for=zlib,DirectX-Headers',
        '-Dplatforms=windows',
        '-Dvulkan-drivers=' + ('freedreno' if build_vulkan else ''),
        '-Dfreedreno-kmds=windows',
        '-Dgallium-drivers=freedreno',
        f'-Dgallium-wgl-dll-name={wgl_name}',
        '-Dllvm=disabled', '-Dglx=disabled', '-Degl=disabled', '-Dgbm=disabled',
        '-Dgles1=disabled', '-Dgles2=disabled', '-Dopengl=true',
        '-Dshader-cache=disabled', '-Dexpat=disabled', '-Dzlib=enabled', '-Dzstd=disabled',
        '-Db_vscrt=mt', '-Dbuild-tests=false', '-Dspirv-tools=disabled', '-Dtools=[]',
        '-Ddefault_library=static',
        '-Dtu-build-id=' + hashlib.sha256(MESA_REV.encode() + patch.read_bytes()).hexdigest(),
    ]
    setup = ['meson', 'setup']
    if (build_dir / 'build.ninja').is_file():
        cache = build_dir / 'meson-private/coredata.dat'
        setup.append('--wipe' if cross_file.stat().st_mtime_ns > cache.stat().st_mtime_ns else '--reconfigure')
    subprocess.run(setup + [str(build_dir), str(src), '--cross-file', str(cross_file)] + options, check=True)
    targets = [f'src/gallium/targets/wgl/{wgl_name}.dll']
    if build_vulkan:
        targets.insert(0, 'src/freedreno/vulkan/vulkan_freedreno.dll')
    subprocess.run(['ninja', '-C', str(build_dir), '-j', str(jobs), *targets], check=True)


def build_arm64x_gl_forwarder(work_dir, out_dll, clang_cl, vf, headers, exports):
    work_dir.mkdir(parents=True, exist_ok=True)
    forward_src = DRIVER / 'src/mesa/d3d12_forward.c'
    objects = []
    for arch, triple, machine, target_dll in [
        ('arm64', 'aarch64-pc-windows-msvc', 'arm64', 'a830_gl_arm64'),
        ('x64', 'arm64ec-pc-windows-msvc', 'x64', 'a830_gl_x64'),
    ]:
        def_path = work_dir / f'{arch}.def'
        write(def_path, 'EXPORTS\n' + ''.join(f'{name}={target_dll}.{name}\n' for name in exports))
        obj_path = work_dir / f'{arch}.obj'
        cmd = [clang_cl, f'--target={triple}', '-vfsoverlay', str(vf), '/nologo', '/c', '/Zl', '/GS-']
        for h in headers:
            cmd += ['/imsvc', str(h)]
        cmd += [f'/Fo{obj_path}', str(forward_src)]
        subprocess.run(cmd, check=True)
        lib_path = work_dir / f'{arch}.lib'
        subprocess.run(['lld-link', '/lib', f'/machine:{machine}', f'/def:{def_path}', f'/out:{lib_path}'], check=True)
        objects += [obj_path, lib_path]
    subprocess.run([
        'lld-link', '/dll', '/noentry', '/nodefaultlib', '/machine:arm64x', '/timestamp:0',
        f'/defarm64native:{work_dir / "arm64.def"}',
        f'/def:{work_dir / "x64.def"}',
        *objects,
        f'/out:{out_dll}',
        f'/implib:{work_dir / "a830_gl.lib"}',
    ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--mesa-arm64', required=True, type=Path, help='output of build-dada-mesa.py')
    parser.add_argument('--vc', required=True, type=Path, help='MSVC root containing include and lib/{x64,x86}')
    parser.add_argument('--sdk-include', required=True, type=Path)
    parser.add_argument('--wdk-shared', required=True, type=Path)
    parser.add_argument('--sdk-libs-x64', required=True, type=Path)
    parser.add_argument('--sdk-libs-x86', required=True, type=Path)
    parser.add_argument('--clang-cl', default='clang-cl')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--jobs', default=min(os.cpu_count() or 1, 8), type=int)
    args = parser.parse_args()

    src = args.source.resolve(strict=True)
    mesa_arm64 = args.mesa_arm64.resolve(strict=True)
    arm64_receipt = json.loads((mesa_arm64 / 'build.json').read_text())
    arm64_gl = mesa_arm64 / 'arm64/a830_gl.dll'
    if digest(arm64_gl) != arm64_receipt['files']['a830_gl.dll']:
        raise ValueError('ARM64 a830_gl.dll differs from its build receipt')

    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=True)
    pkg = output / 'package'
    pkg.mkdir(exist_ok=True)

    vc = args.vc.resolve(strict=True)
    sdk = args.sdk_include.resolve(strict=True)
    headers = [vc / 'include', sdk / 'ucrt', sdk / 'shared', sdk / 'um', args.wdk_shared.resolve(strict=True)]
    vf = mesa_arm64 / 'windows-headers.json'
    if not vf.is_file():
        raise ValueError('Missing windows-headers.json in mesa-arm64 build dir')
    clang_cl = shutil.which(args.clang_cl)
    if not clang_cl:
        parser.error('Could not find clang-cl: ' + args.clang_cl)

    patch = DRIVER / 'src/mesa/mesa.patch'

    # 1. Build x64 Vulkan + OpenGL WGL
    cross_x64 = output / 'cross-x64.ini'
    write_cross(cross_x64, clang_cl, 'x86_64-pc-windows-msvc', 'x86_64-w64-mingw32',
                'x86_64', 'x86_64', vf, headers, [vc / 'lib/x64', args.sdk_libs_x64.resolve(strict=True)])
    build_x64 = output / 'build-x64'
    build_mesa_arch(src, build_x64, cross_x64, 'a830_gl_x64', True, patch, args.jobs)

    # 2. Build x86 OpenGL WGL
    cross_x86 = output / 'cross-x86.ini'
    write_cross(cross_x86, clang_cl, 'i686-pc-windows-msvc', 'i686-w64-mingw32',
                'x86', 'i686', vf, headers, [vc / 'lib/x86', args.sdk_libs_x86.resolve(strict=True)],
                extra_flags=('-mfxsr',))
    build_x86 = output / 'build-x86'
    build_mesa_arch(src, build_x86, cross_x86, 'a830_gl_x86', False, patch, args.jobs)

    # 3. Stage files & build ARM64X a830_gl.dll forwarder
    shutil.copyfile(arm64_gl, pkg / 'a830_gl_arm64.dll')
    shutil.copyfile(build_x64 / 'src/gallium/targets/wgl/a830_gl_x64.dll', pkg / 'a830_gl_x64.dll')
    shutil.copyfile(build_x86 / 'src/gallium/targets/wgl/a830_gl_x86.dll', pkg / 'a830_gl_x86.dll')
    shutil.copyfile(build_x64 / 'src/freedreno/vulkan/vulkan_freedreno.dll', pkg / 'vulkan_freedreno_x64.dll')

    manifest_x64 = pkg / 'freedreno_icd_x64.json'
    subprocess.run([sys.executable, src / 'src/vulkan/util/vk_icd_gen.py',
                    '--api-version', '1.4', '--xml', src / 'src/vulkan/registry/vk.xml',
                    '--icd-lib-path', '.', '--icd-filename', './vulkan_freedreno_x64.dll', '--use-backslash',
                    '--sizeof-pointer', '8', '--out', manifest_x64], check=True)

    arm64_exports = coff_exports(pkg / 'a830_gl_arm64.dll')
    x64_exports = set(coff_exports(pkg / 'a830_gl_x64.dll'))
    common_exports = [name for name in arm64_exports if name in x64_exports]
    if 'DrvValidateVersion' not in common_exports or 'DrvCreateContext' not in common_exports:
        raise ValueError('Missing required WGL ICD exports in ARM64/x64 builds')

    build_arm64x_gl_forwarder(output / 'gl-forwarder', pkg / 'a830_gl.dll', clang_cl, vf, headers, common_exports)

    check_pe(pkg / 'a830_gl.dll', 0xaa64)
    check_pe(pkg / 'a830_gl_arm64.dll', 0xaa64)
    check_pe(pkg / 'a830_gl_x64.dll', 0x8664)
    check_pe(pkg / 'a830_gl_x86.dll', 0x014c)
    check_pe(pkg / 'vulkan_freedreno_x64.dll', 0x8664)

    names = ['a830_gl.dll', 'a830_gl_arm64.dll', 'a830_gl_x64.dll', 'a830_gl_x86.dll',
             'vulkan_freedreno_x64.dll', 'freedreno_icd_x64.json']
    receipt = {
        'mesaArm64ReceiptSha256': digest(mesa_arm64 / 'build.json'),
        'mesaRevision': MESA_REV,
        'mesaArchiveSha256': MESA_SHA,
        'glForwarderExports': common_exports,
        'files': {name: digest(pkg / name) for name in names},
    }
    write(output / 'multiarch-build.json', json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt['files'], indent=2))


if __name__ == '__main__':
    main()
