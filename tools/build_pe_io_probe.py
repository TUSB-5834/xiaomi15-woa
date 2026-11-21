"""Build the ARM64 file probe and a disk-free x64 guard self-test with existing LLVM."""
import argparse
import hashlib
import json
import re
import struct
import subprocess
import zlib
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--audit', type=Path, required=True)
parser.add_argument('--output', type=Path, help='Use a new directory when preserving a failed attempt')
parser.add_argument('--candidate', default='r20')
parser.add_argument('--esp-path-only', action='store_true')
parser.add_argument('--windows-build', default='26100.1 ARM64')
parser.add_argument('--firmware-commit', default='3b5c9bf6c2a99461ab8916be47d4f31c5651157a')
args = parser.parse_args()
assert re.fullmatch(r'r[0-9]+', args.candidate)
workspace = Path(__file__).resolve().parent.parent
output = args.output or workspace / ('artifacts/pe-io-' + args.candidate)
if not output.is_absolute():
    output = workspace / output
assert not output.exists(), 'Preserve existing build'
output.mkdir()
header = (args.audit / 'primary-gpt-header.bin').read_bytes()
entries = (args.audit / 'primary-gpt-entries.bin').read_bytes()
size = struct.unpack_from('<I', header, 12)[0]
normalized = bytearray(header[:size]); normalized[16:20] = bytes(4)
assert header[:8] == b'EFI PART' and zlib.crc32(normalized) == struct.unpack_from('<I', header, 16)[0]
count, stride, crc = struct.unpack_from('<III', header, 80)
assert zlib.crc32(entries[:count * stride]) == crc
entry = entries[34 * stride:35 * stride]
start, end = struct.unpack_from('<QQ', entry, 32)
assert start == 112988160 and end == 113281279
assert entry[56:128].decode('utf-16le').split('\0')[0] == 'esp'


def array(name, data):
    return 'static const U8 ' + name + '[16]={' + ','.join(hex(v) for v in data) + '};\n'


config = '#define EXPECTED_DISK_BYTES 526825553920ULL\n'
config += '#define EXPECTED_ESP_START 462799503360ULL\n'
assert start * 4096 == 462799503360
config += '#define EXPECTED_ESP_BYTES 1200619520ULL\n'
config += array('EXPECTED_DISK_GUID', header[56:72])
config += array('EXPECTED_ESP_TYPE', entry[:16])
config += array('EXPECTED_ESP_GUID', entry[16:32])
(output / 'probe_config.h').write_text(config)
source = workspace / 'tools/pe_io_probe/probe.c'
definition = workspace / 'tools/pe_io_probe/kernel32.def'
commands = []
for label, target, machine, dll_machine, extra in (
        ('DadaESPPath' if args.esp_path_only else 'DadaIOProbe', 'aarch64-windows-msvc', 'arm64', 'arm64', ['-DDADA_ESP_PATH_ONLY'] if args.esp_path_only else []),
        ('GuardSelfTest', 'x86_64-windows-msvc', 'x64', 'i386:x86-64', ['-DDADA_IO_SELFTEST'])):
    library = output / (label + '.lib')
    obj = output / (label + '.obj')
    exe = output / (label + '.exe')
    batch = [
        ['/usr/bin/llvm-dlltool-18', '-m', dll_machine, '-d', str(definition), '-l', str(library)],
        ['/usr/bin/clang-18', '--target=' + target, '-Oz', '-ffreestanding', '-fno-builtin',
         '-fno-stack-protector', '-ffunction-sections', '-fdata-sections', '-Wall', '-Wextra', '-Werror',
         '-I' + str(output), '-DDADA_PROBE_REVISION=' + args.candidate[1:], *extra, '-c', str(source), '-o', str(obj)],
        ['/usr/bin/lld-link-18', '/entry:MainCRTStartup', '/subsystem:console', '/nodefaultlib',
         '/machine:' + machine, '/opt:ref', '/opt:icf', '/out:' + str(exe), str(obj), str(library)],
    ]
    for argv in batch:
        result = subprocess.run(argv, capture_output=True, text=True)
        commands.append(dict(argv=argv, returncode=result.returncode, output=result.stdout + result.stderr))
        (output / 'build-log.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stderr)
    data = exe.read_bytes()
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    assert data[pe:pe + 4] == b'PE\0\0'
    assert struct.unpack_from('<H', data, pe + 4)[0] == (0xaa64 if machine == 'arm64' else 0x8664)
    assert struct.unpack_from('<H', data, pe + 24 + 68)[0] == 3

pattern = bytearray()
seed = 0x8750
for _ in range(1048576 // 4):
    seed ^= (seed << 13) & 0xffffffff
    seed ^= seed >> 17
    seed ^= (seed << 5) & 0xffffffff
    pattern += struct.pack('<I', seed)
result = dict(candidate=args.candidate, source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=workspace, text=True).strip(),
              disk_abi_sha256=hashlib.sha256((source.parent / 'disk_abi.h').read_bytes()).hexdigest(),
              source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
              config_sha256=hashlib.sha256((output / 'probe_config.h').read_bytes()).hexdigest(),
              probe_sha256=hashlib.sha256((output / ('DadaESPPath.exe' if args.esp_path_only else 'DadaIOProbe.exe')).read_bytes()).hexdigest(),
              selftest_sha256=hashlib.sha256((output / 'GuardSelfTest.exe').read_bytes()).hexdigest(),
              test_bytes=len(pattern), test_sha256=hashlib.sha256(pattern).hexdigest(),
              firmware_commit=args.firmware_commit,
              windows_build=args.windows_build, disk_writes='none; emit checked ESP path only' if args.esp_path_only else 'only a CREATE_NEW file on guarded ESP',
              esp_path_only=args.esp_path_only,
              selftest='not-run', device_result='not-tested')
(output / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
