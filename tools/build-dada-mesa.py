"""Build the native ARM64 Turnip ICD and Freedreno WGL driver for the Dada WDDM ABI."""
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


def overlay(path):
    if path.is_file():
        return {'type': 'file', 'name': path.name, 'external-contents': str(path)}
    return {'type': 'directory', 'name': path.name,
            'contents': [overlay(p) for p in sorted(path.iterdir()) if p.is_file() or p.is_dir()]}


def module_info(path, interface):
    with path.open('rb') as image:
        if image.read(2) != b'MZ':
            raise ValueError(f'{path.name} has no DOS header')
        image.seek(0x3c)
        image.seek(struct.unpack('<I', image.read(4))[0])
        signature, machine, _, timestamp = struct.unpack('<4sHHI', image.read(12))
        image.seek(10, 1)
        characteristics, optional_magic = struct.unpack('<HH', image.read(4))
    if (signature, machine, optional_magic) != (b'PE\0\0', 0xaa64, 0x20b) or not characteristics & 0x2000:
        raise ValueError(f'{path.name} is not an ARM64 PE32+ DLL')
    exports = subprocess.check_output(['llvm-readobj-18', '--coff-exports', path], text=True)
    names = set(re.findall(r'^  Name: (.+)$', exports, re.M))
    required = set(re.findall(r'^(\w+)@\d+$', interface.read_text(), re.M))
    if not required or not required.issubset(names):
        raise ValueError(f'Missing ICD exports in {path.name}: {sorted(required - names)}')
    imports = subprocess.check_output(['llvm-readobj-18', '--coff-imports', path], text=True)
    libraries = sorted(set(re.findall(r'^  Name: (.+)$', imports, re.M)))
    return {'machine': 'ARM64', 'format': 'PE32+ DLL', 'coffTimestamp': timestamp, 'imports': libraries,
            'icdExports': sorted(required), 'sha256': digest(path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path, help='extracted mesa-26.2.4 next to the original tar.xz')
    parser.add_argument('--vc', required=True, type=Path, help='MSVC root containing include and lib/arm64')
    parser.add_argument('--sdk-include', required=True, type=Path, help='SDK versioned shared/um/ucrt root')
    parser.add_argument('--wdk-shared', required=True, type=Path)
    parser.add_argument('--sdk-libs', required=True, type=Path, help='ARM64 SDK and UCRT import library directory')
    parser.add_argument('--clang-cl', default='clang-cl', help='ARM64-capable clang-cl executable')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--jobs', default=min(os.cpu_count() or 1, 8), type=int)
    args = parser.parse_args()
    src = args.source.resolve(strict=True)
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(exist_ok=True, parents=True)
    if digest(src.parent/'mesa-26.2.4.tar.xz') != MESA_SHA:
        parser.error('Mesa 26.2.4 archive digest differs')
    # The kernel and user-mode modules use a shared private ABI from this checkout.
    driver_inputs = ['src/mesa', 'src/qcom-gpu/uapi.h', 'src/qcom-gpu/wddm/abi.h']
    changes = subprocess.check_output(['git', '-C', DRIVER, 'status', '--porcelain', '--', *driver_inputs])
    commit = subprocess.check_output(['git', '-C', DRIVER, 'rev-parse', 'HEAD'], text=True).strip()
    backend = DRIVER/'src/mesa'
    patch = backend/'mesa.patch'
    # git apply from a subdirectory of the parent checkout can skip every hunk.
    # Isolate the extracted Mesa tree just as the upstream build.cmd does.
    if not (src/'.git').exists():
        subprocess.run(['git', 'init', '--quiet', str(src)], check=True)
    apply = ['git', 'apply', '--ignore-whitespace']
    if subprocess.run(apply + ['--reverse', '--check', str(patch)], cwd=src,
                      capture_output=True).returncode:
        subprocess.run(apply + ['--check', str(patch)], cwd=src, check=True)
        subprocess.run(apply + [str(patch)], cwd=src, check=True)
    vulkan = src/'src/freedreno/vulkan'
    drm = src/'src/freedreno/drm'
    abi = (DRIVER/'src/qcom-gpu/wddm/abi.h').read_text().replace('#include "../uapi.h"', '#include "qcom_gpu_uapi.h"')
    for destination in (vulkan, drm):
        for name in ('a830_windows.h', 'a830_host.h', 'a830_completion.h'):
            write(destination/name, (backend/name).read_text())
        write(destination/'qcom_gpu_uapi.h', (DRIVER/'src/qcom-gpu/uapi.h').read_text())
        write(destination/'a830_wddm_abi.h', abi)
    write(vulkan/'tu_knl_windows.cc', (backend/'tu_knl_windows.cc').read_text())
    write(drm/'fd_windows.c', (backend/'fd_windows.c').read_text())

    vc = args.vc.resolve(strict=True)
    sdk = args.sdk_include.resolve(strict=True)
    headers = [vc/'include', sdk/'ucrt', sdk/'shared', sdk/'um', args.wdk_shared.resolve(strict=True)]
    libs = [vc/'lib/arm64', args.sdk_libs.resolve(strict=True)]
    for path in [*headers, *libs]:
        if not path.is_dir():
            parser.error('Missing toolchain directory '+str(path))
    roots = []
    for path in headers:
        tree = overlay(path)
        tree['name'] = str(path)
        roots.append(tree)
    vf = output/'windows-headers.json'
    write(vf, json.dumps({'version': 0, 'case-sensitive': False, 'roots': roots}))
    clang_cl = shutil.which(args.clang_cl)
    if not clang_cl:
        parser.error('Could not find clang-cl: ' + args.clang_cl)
    compiler = [clang_cl, '--target=aarch64-pc-windows-msvc', '-fuse-ld=lld',
                '-vfsoverlay', str(vf)]
    # Meson's MS rc wrapper cannot separate clang-cl's fixed target/overlay
    # arguments. GNU windres mode emits a native ARM64 COFF resource directly.
    resource = ['llvm-windres-18', '--target=aarch64-w64-mingw32',
                '--preprocessor=clang-18', '--preprocessor-arg=-E',
                '--preprocessor-arg=-x', '--preprocessor-arg=c',
                '--preprocessor-arg=-DRC_INVOKED', '--preprocessor-arg=-ivfsoverlay',
                '--preprocessor-arg='+str(vf)]
    for h in headers:
        compiler += ['/imsvc', str(h)]
        resource += ['--include-dir='+str(h)]
    link = ['/LIBPATH:'+str(p) for p in libs]
    cross = output/'cross.ini'
    write(cross, f"""[binaries]
c = {compiler!r}
cpp = {compiler!r}
ar = 'llvm-lib'
strip = 'llvm-strip'
windres = {resource!r}
[host_machine]
system = 'windows'
cpu_family = 'aarch64'
cpu = 'arm64'
endian = 'little'
[properties]
needs_exe_wrapper = true
[built-in options]
c_link_args = {link!r}
cpp_link_args = {link!r}
""")
    options = [
        '--buildtype=release', '--wrap-mode=nofallback', '--force-fallback-for=zlib,DirectX-Headers',
        '-Dplatforms=windows', '-Dvulkan-drivers=freedreno', '-Dfreedreno-kmds=windows',
        '-Dgallium-drivers=freedreno', '-Dgallium-wgl-dll-name=a830_gl', '-Dllvm=disabled', '-Dglx=disabled',
        '-Degl=disabled', '-Dgbm=disabled', '-Dgles1=disabled', '-Dgles2=disabled', '-Dopengl=true',
        '-Dshader-cache=disabled', '-Dexpat=disabled', '-Dzlib=enabled', '-Dzstd=disabled',
        '-Db_vscrt=mt', '-Dbuild-tests=false', '-Dspirv-tools=disabled', '-Dtools=[]', '-Ddefault_library=static',
        '-Dtu-build-id='+hashlib.sha256(MESA_REV.encode()+patch.read_bytes()).hexdigest()]
    build = output/'build'
    setup = ['meson', 'setup']
    if (build/'build.ninja').is_file():
        cache = build/'meson-private/coredata.dat'
        # Meson caches the detected compiler in coredata across reconfigures.
        setup.append('--wipe' if cross.stat().st_mtime_ns > cache.stat().st_mtime_ns else '--reconfigure')
    subprocess.run(setup+[str(build), str(src), '--cross-file', str(cross)]+options, check=True)
    targets = ['src/freedreno/vulkan/vulkan_freedreno.dll', 'src/gallium/targets/wgl/a830_gl.dll']
    subprocess.run(['ninja', '-C', str(build), '-j', str(args.jobs), *targets], check=True)
    package = output/'arm64'
    package.mkdir(exist_ok=True)
    definitions = (src/'src/vulkan/vulkan_api.def.in',
                   src/'src/gallium/targets/wgl/gallium_wgl.def.in')
    modules = {}
    for target, interface in zip(targets, definitions):
        path = build/target
        modules[path.name] = module_info(path, interface)
        shutil.copyfile(path, package/path.name)
    manifest = package/'freedreno_icd.json'
    # A relative path containing a separator selects the DLL beside this manifest.
    subprocess.run([sys.executable, src/'src/vulkan/util/vk_icd_gen.py',
                    '--api-version', '1.4', '--xml', src/'src/vulkan/registry/vk.xml',
                    '--icd-lib-path', '.', '--icd-filename', './vulkan_freedreno.dll', '--use-backslash',
                    '--sizeof-pointer', '8', '--out', manifest], check=True)
    shutil.copyfile(src/'docs/license.rst', package/'LICENSE.Mesa')
    shutil.copyfile(src/'licenses/MIT', package/'LICENSE.MIT')
    shutil.copyfile(src/'subprojects/zlib-1.3.1/LICENSE', package/'LICENSE.zlib')
    shutil.copyfile(src/'subprojects/DirectX-Headers-1.0/LICENSE', package/'LICENSE.DirectX-Headers')
    # Bind the smoke test to this exact ICD and run it directly on WinPE or Windows.
    digest_bytes = bytes.fromhex(modules['vulkan_freedreno.dll']['sha256'])
    write(output/'adreno-icd-digest.h', 'static const unsigned char expected_icd_sha256[32] = {' +
          ', '.join(hex(x) for x in digest_bytes) + '};\n')
    probe = ROOT/'tools/pe_io_probe/adreno_vulkan_smoke.c'
    obj = output/'adreno_vulkan_smoke.obj'
    subprocess.run(compiler + ['/nologo', '/std:c17', '/O2', '/MT', '/W4', '/WX',
                   '/clang:-Wno-missing-field-initializers', '/I'+str(src/'include'),
                   '/I'+str(output), '/c', str(probe), '/Fo'+str(obj)], check=True)
    smoke = package/'DadaVulkanSmoke.exe'
    subprocess.run(['lld-link', '/machine:arm64', '/subsystem:console', '/timestamp:0',
                    '/out:'+str(smoke), *link, obj, 'kernel32.lib', 'bcrypt.lib'], check=True)
    receipt = {
        'driverCommit': commit, 'driverSourcesDirty': bool(changes),
        'mesaRevision': MESA_REV, 'mesaArchiveSha256': MESA_SHA,
        'patchSha256': digest(patch), 'compiler': subprocess.check_output(
            [clang_cl, '--version'], text=True).splitlines()[0], 'linker': subprocess.check_output(
            ['lld-link', '--version'], text=True).strip(),
        'target': 'ARM64', 'crt': 'static', 'modules': modules,
        'buildInvocation': [Path(__file__).relative_to(ROOT).as_posix(), *sys.argv[1:]],
        'builderSha256': digest(Path(__file__)),
        'smokeTest': {'sourceSha256': digest(probe), 'pinnedIcdSha256': digest_bytes.hex()},
        'files': {p.name: digest(p) for p in sorted(package.iterdir()) if p.is_file()},
        'hardwareRenderingVerified': False,
    }
    write(output/'build.json', json.dumps(receipt, indent=2)+'\n')


if __name__ == '__main__':
    main()
