"""Build the native ARM64 Adreno D3D10 user-mode driver against the matching Mesa ICD."""
import argparse
import ast
import configparser
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile


VKD3D_SHA = 'c94015d59ebe8ae72c4d802af5ca1517d9744548842a4e776534612a8d905485'
OPEN_ADAPTER = ('OpenAdapter10', 'OpenAdapter10_2')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def write(path, text):
    path.write_text(text, encoding='utf-8')


def module(path):
    header = output('llvm-readobj-18', '--file-headers', path)
    if 'Machine: IMAGE_FILE_MACHINE_ARM64 ' not in header or 'IMAGE_FILE_DLL ' not in header:
        raise ValueError(f'Expected a native ARM64 PE DLL at {path}')
    imports = output('llvm-readobj-18', '--coff-imports', path)
    exports = output('llvm-readobj-18', '--coff-exports', path)
    return dict(sha256=sha(path), imports=sorted(set(re.findall(r'^  Name: (.+)$', imports, re.M))),
                exports=sorted(re.findall(r'^  Name: (.+)$', exports, re.M)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--drivers', required=True, type=Path, help='Windows adaptation Git checkout')
    parser.add_argument('--revision', required=True, help='full Git commit of the D3D and shared ABI sources')
    parser.add_argument('--mesa-source', required=True, type=Path, help='extracted Mesa paired with the ICD')
    parser.add_argument('--mesa-build', required=True, type=Path, help='build-dada-mesa.py output directory')
    parser.add_argument('--vkd3d', required=True, type=Path, help='upstream vkd3d-1.14.tar.xz')
    parser.add_argument('--wdk-um', required=True, type=Path, help='directory containing WDK d3d10umddi.h and d3dumddi.h')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--jobs', default=6, type=int)
    args = parser.parse_args()

    repo = args.drivers.resolve(strict=True)
    if not re.fullmatch('[0-9a-f]{40}', args.revision) or output(
            'git', '-C', repo, 'rev-parse', args.revision + '^{commit}') != args.revision:
        parser.error('The driver revision must identify an exact commit')
    src = args.mesa_source.resolve(strict=True)
    mesa_build = args.mesa_build.resolve(strict=True)
    receipt = json.loads((mesa_build/'build.json').read_text())
    icd = mesa_build/'arm64/vulkan_freedreno.dll'
    if sha(icd) != receipt['files']['vulkan_freedreno.dll'] or \
            sha(src.parent/'mesa-26.2.4.tar.xz') != receipt['mesaArchiveSha256']:
        parser.error('The Mesa binaries or archive differ from their build receipt')
    for name in ('src/mesa/a830_host.h', 'src/mesa/tu_knl_windows.cc',
                 'src/qcom-gpu/wddm/abi.h', 'src/qcom-gpu/uapi.h'):
        if output('git', '-C', repo, 'rev-parse', receipt['driverCommit']+':'+name) != \
                output('git', '-C', repo, 'rev-parse', args.revision+':'+name):
            parser.error(f'Mismatched D3D and Turnip ABI input {name}')
    if sha(args.vkd3d) != VKD3D_SHA:
        parser.error('vkd3d 1.14 archive SHA-256 differs')
    dest = args.output.resolve()
    build = dest/'build'
    work = build/'dada-sources'
    objdir = build/'obj'
    package = dest/'arm64'
    for path in (work, objdir, package):
        path.mkdir(exist_ok=True, parents=True)
    source_tar = build/'driver-inputs.tar'
    subprocess.run(['git', '-C', repo, 'archive', args.revision, '-o', source_tar, '--',
                    'build.cmd', 'src/mesa', 'src/qcom-gpu/wddm/abi.h', 'src/qcom-gpu/uapi.h'], check=True)
    with tarfile.open(source_tar) as inputs:
        inputs.extractall(work, filter='data')
    with tarfile.open(args.vkd3d) as inputs:
        inputs.extractall(build, filter='data')
    wine = build/'vkd3d-1.14'
    local = work/'src/mesa'
    umd = local/'umd'
    config = configparser.ConfigParser()
    config.read(mesa_build/'cross.ini', encoding='utf-8')
    compiler = ast.literal_eval(config['binaries']['cpp'])
    link = ast.literal_eval(config['built-in options']['cpp_link_args'])
    write(build/'config.h', '\n'.join([
        '#define PACKAGE_VERSION "1.14"', '#define PACKAGE_STRING "vkd3d 1.14"',
        *['#define '+feature+' 1' for feature in (
            'HAVE_BUILTIN_CLZ', 'HAVE_BUILTIN_CLZLL', 'HAVE_BUILTIN_ADD_OVERFLOW',
            'HAVE_BUILTIN_MUL_OVERFLOW', 'HAVE_SYNC_ADD_AND_FETCH', 'HAVE_SYNC_BOOL_COMPARE_AND_SWAP',
            'HAVE_SPIRV_UNIFIED1_SPIRV_H', 'HAVE_SPIRV_UNIFIED1_GLSL_STD_450_H',
            'HAVE_STDINT_H', 'HAVE_INTTYPES_H')], '']))
    write(build/'unistd.h', '#pragma once\n#include <io.h>\n#include <process.h>\n'
          '#define isatty _isatty\n#define fileno _fileno\n#define getpid _getpid\n')
    write(build/'vkd3d_version.h', '#define VKD3D_VCS_ID "1.14"\n')
    spirv = build/'spirv/unified1'
    spirv.mkdir(exist_ok=True, parents=True)
    for name in ('spirv.h', 'GLSL.std.450.h'):
        shutil.copyfile(src/'src/compiler/spirv'/name, spirv/name)
    shader = wine/'libs/vkd3d-shader'
    for name in ('hlsl', 'preproc'):
        subprocess.run(['bison', '-d', '-o', build/(name+'.tab.c'), shader/(name+'.y')], check=True)
        subprocess.run(['flex', '-o', build/(name+'.yy.c'), shader/(name+'.l')], check=True)
    includes = [build, wine/'include', wine/'include/private', shader,
                src/'include', local, work/'src/qcom-gpu/wddm', umd, args.wdk_um.resolve(strict=True)]
    common = ['/nologo', '/O2', '/MT', '/DNDEBUG', '/D_CRT_SECURE_NO_WARNINGS', '/D_USE_MATH_DEFINES',
              '/DLIBVKD3D_SHADER_SOURCE', '/DVKD3D_NO_TRACE_MESSAGES', '/DVKD3D_NO_DEBUG_MESSAGES',
              '/DUSE_GCC_ATOMIC_BUILTINS', *['/I'+str(path) for path in includes]]
    units = sorted(shader.glob('*.c'))
    units += [build/(name+suffix) for name in ('hlsl', 'preproc') for suffix in ('.tab.c', '.yy.c')]
    units += [wine/'libs/vkd3d-common'/(name+'.c') for name in ('debug', 'memory', 'error', 'utf8')]
    units += [umd/(name+'.cpp') for name in ('core', 'driver', 'pipeline', 'query', 'resource', 'shader', 'state')]

    def compile_unit(path):
        obj = objdir/(path.parent.name+'-'+path.name+'.obj')
        flags = (['/std:c++17', '/EHa', '/W4', '/WX', '/clang:-Wno-unused-parameter',
                  '/clang:-Wno-missing-field-initializers', '/clang:-Wno-cast-function-type-mismatch']
                 if path.suffix == '.cpp' else ['/std:c11', '/w'])
        subprocess.run([*compiler, *common, *flags, '/c', path, '/Fo'+str(obj)], check=True)
        return obj

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        objects = list(pool.map(compile_unit, units))
    backend = package/'a830_umd_arm64.dll'
    entry = package/'a830_umd.dll'
    impl_def = build/'backend.def'
    write(impl_def, 'EXPORTS\n'+'\n'.join(OPEN_ADAPTER)+'\n')
    subprocess.run(['lld-link', '/dll', '/machine:arm64', '/timestamp:0', '/def:'+str(impl_def),
                    '/out:'+str(backend), '/implib:'+str(build/'backend.lib'), *link, *objects,
                    'kernel32.lib', 'user32.lib', 'gdi32.lib', 'advapi32.lib', 'oldnames.lib', 'uuid.lib'], check=True)
    entry_def = build/'entry.def'
    write(entry_def, 'EXPORTS\n'+''.join(f'{n}=a830_umd_arm64.{n}\n' for n in OPEN_ADAPTER))
    forward = build/'forward.obj'
    subprocess.run([*compiler, '/nologo', '/c', '/Zl', '/GS-', '/Fo'+str(forward),
                    local/'d3d12_forward.c'], check=True)
    subprocess.run(['lld-link', '/dll', '/machine:arm64', '/timestamp:0', '/noentry', '/nodefaultlib',
                    '/out:'+str(entry), '/def:'+str(entry_def), '/implib:'+str(build/'entry.lib'), forward], check=True)
    shutil.copyfile(icd, package/icd.name)
    modules = {p.name: module(p) for p in (entry, backend, package/icd.name)}
    forwarding = output('llvm-objdump-18', '-p', entry)
    for n in OPEN_ADAPTER:
        if n not in modules[backend.name]['exports'] or ('a830_umd_arm64.'+n) not in forwarding:
            raise ValueError('Missing D3D entry or native forwarder: '+n)
    if not {'A830SetHost', 'vk_icdGetInstanceProcAddr'}.issubset(modules[icd.name]['exports']):
        raise ValueError('Turnip lacks the paired UMD entry points')
    shutil.copyfile(wine/'LICENSE', package/'LICENSE.vkd3d')
    shutil.copyfile(wine/'COPYING', package/'COPYING.vkd3d')
    for license_file in (mesa_build/'arm64').glob('LICENSE.*'):
        shutil.copyfile(license_file, package/license_file.name)
    results = dict(driverCommit=args.revision, sourceArchiveSha256=sha(source_tar),
                   vkd3dArchiveSha256=VKD3D_SHA, mesaBuildReceiptSha256=sha(mesa_build/'build.json'),
                   compiler=output(compiler[0], '--version').splitlines()[0], linker=output('lld-link', '--version'),
                   architecture='native ARM64', renderingVerified=False,
                   wdkUmHeaders={name:sha(args.wdk_um/name) for name in ('d3d10umddi.h','d3dumddi.h')},
                   ddiVersions=['D3D10_0_DDI_SUPPORTED', 'D3D10_0_x_DDI_SUPPORTED', 'D3D10_0_7_DDI_SUPPORTED'],
                   exportForwarders={n:'a830_umd_arm64.'+n for n in OPEN_ADAPTER}, modules=modules)
    write(dest/'build.json', json.dumps(results, indent=2)+'\n')


if __name__ == '__main__':
    main()
