"""Build the native ARM64 Xiaomi 15 D3D10 render and UMD export probe."""

import argparse
import ast
import configparser
import hashlib
import json
from pathlib import Path
import subprocess


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(*args):
    return subprocess.check_output(args, text=True).strip()


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mesa-build', required=True, type=Path, help='directory with native ARM64 cross.ini')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    cross_path = args.mesa_build/'cross.ini'
    config = configparser.ConfigParser()
    with cross_path.open() as cross:
        config.read_file(cross)
    compiler = ast.literal_eval(config['binaries']['cpp'])
    link_args = ast.literal_eval(config['built-in options']['cpp_link_args'])
    driver = root/'sources/woa-oneplus-ace5-pro'
    revision = capture('git', '-C', root, 'rev-parse', 'HEAD:sources/woa-oneplus-ace5-pro')
    source = root/'tools/pe_io_probe/adreno_d3d10_smoke.cpp'
    dest = args.output.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    includes = dest/'include'
    abi = includes/'wddm/abi.h'
    abi.parent.mkdir(exist_ok=True, parents=True)
    for path in ('wddm/abi.h', 'uapi.h'):
        (includes/path).write_bytes(subprocess.check_output(
            ['git', '-C', driver, 'show', f'{revision}:src/qcom-gpu/{path}']))
    obj = dest/'adreno_d3d10_smoke.obj'
    exe = dest/'DadaD3d10Smoke.exe'
    subprocess.run([*compiler, '/nologo', '/std:c++17', '/MT', '/EHsc', '/O2', '/W4', '/WX',
                    '/c', '/I'+str(abi.parent), '/Fo'+str(obj), source], check=True)
    subprocess.run(['lld-link', '/subsystem:console', '/machine:arm64', '/timestamp:0',
                    '/out:'+str(exe), *link_args, obj, 'kernel32.lib'], check=True)
    headers = capture('llvm-readobj-18', '--file-headers', exe)
    if 'IMAGE_FILE_MACHINE_ARM64 ' not in headers or 'IMAGE_SUBSYSTEM_WINDOWS_CUI ' not in headers:
        raise RuntimeError('Expected a native ARM64 console executable')
    report = dict(executable=exe.name, sha256=sha(exe), sourceSha256=sha(source), crossSha256=sha(cross_path),
                  driverRevision=revision,
                  abiSha256=sha(abi), uapiSha256=sha(abi.parent.parent/'uapi.h'),
                  compiler=capture(compiler[0], '--version').splitlines()[0],
                  linker=capture('lld-link', '--version'), architecture='native ARM64',
                  imports=[line.strip()[6:] for line in capture('llvm-readobj-18', '--coff-imports', exe)
                           .splitlines() if line.startswith('  Name: ')])
    (dest/'build.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(f'{sha(exe)}  {exe}')


if __name__ == '__main__':
    main()
