"""Exercise the actual CE register programmer against QCC2072 source-ring rules."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import os
import resource

ROOT = Path(__file__).resolve().parent.parent


def function_body(source, name):
    start = source.index('static\nNTSTATUS\n' + name)
    opening = source.index('{', start)
    depth = 1
    end = opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--linux-reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    ce = ROOT / 'sources/woa-oneplus-ace5-pro/src/qcom-wlan/ce.c'
    header = ce.with_name('wcn7861.h')
    source = ce.read_text()
    reference = (args.linux_reference / 'wifi7/hal.c').read_text()
    ring_types = (args.linux_reference / 'wifi7/hal_qcn9274.c').read_text()
    destination = ring_types.split('[HAL_CE_DST] = {', 1)[1].split('},', 1)[0]
    assert '.ring_dir = HAL_SRNG_DIR_SRC' in destination
    src_init = reference.split('void ath12k_wifi7_hal_srng_src_hw_init', 1)[1].split('\nvoid ', 1)[0]
    assert 'val |= HAL_TCL1_RING_MISC_MSI_LOOPCNT_DISABLE;' in src_init
    defines = '\n'.join(line for line in header.read_text().splitlines() if line.startswith('#define WCN_CE_'))
    directions = re.search(r'static const BOOLEAN CeSource\[[^]]+\] = \{[^}]+\};', source).group()
    program = function_body(source, 'WcnCeProgramRing')
    preamble = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t ULONG;
typedef uint64_t ULONG64;
typedef int BOOLEAN;
typedef int32_t NTSTATUS;
#define _In_
#define TRUE 1
#define FALSE 0
#define DADA_WLAN 1
#define STATUS_SUCCESS 0
#define STATUS_DEVICE_HARDWARE_ERROR ((NTSTATUS)0xc0000185u)
typedef struct { ULONG64 La; } WCN_DMA, *PWCN_DMA;
typedef struct { struct { WCN_DMA Rdp; } Ce; } WCN_DEVICE, *PWCN_DEVICE;
static ULONG registers[0x10000 / 4];
static int reject_enable;
static unsigned trace_count;
static void WcnWrite(PWCN_DEVICE d, ULONG address, ULONG value)
{
    (void)d;
    assert(address >= 0x01b80000 && address < 0x01b90000 && !(address & 3));
    registers[(address - 0x01b80000) / 4] = value;
}
static ULONG WcnRead(PWCN_DEVICE d, ULONG address)
{
    (void)d;
    assert(address >= 0x01b80000 && address < 0x01b90000 && !(address & 3));
    ULONG value = registers[(address - 0x01b80000) / 4];
    return reject_enable ? value & ~64u : value;
}
static void DadaTrace(ULONG stage, NTSTATUS status)
{
    (void)status;
    assert(stage == 911);
    trace_count++;
}
/* Independent QCC2072 model: RX buffer rings are SRC rings. Their
 * descriptors have no software loop count, so the check must be disabled.
 * Completion rings remain DST rings and retain hardware loop counts. */
static int receive_can_progress(unsigned pipe)
{
    unsigned base = 0x1000 + pipe * 0x2000;
    return (registers[(base + 0x10) / 4] & 66u) == 66u &&
           (registers[(base + 0x68) / 4] & 66u) == 64u;
}
'''
    tests = r'''
int main(void)
{
    WCN_DEVICE d = { .Ce.Rdp.La = 0xcc000000 };
    WCN_DMA dma = { .La = 0xd0000000 };
    for (unsigned pipe = 0; pipe < 5; pipe++) {
        memset(registers, 0, sizeof(registers));
        unsigned base = (pipe == 1 || pipe == 2 ? 0x1000 : 0) + pipe * 0x2000;
        assert(WcnCeProgramRing(&d, pipe, FALSE, &dma, 16, pipe == 1 || pipe == 2 ? 8 : 16) == 0);
        assert(registers[(base + 0x0c) / 4] == 0); /* RING_STATUS is untouched. */
        assert((registers[(base + 0x10) / 4] & 66u) == 66u);
        unsigned id = (pipe == 1 || pipe == 2 ? 81 : 64) + pipe;
        assert(registers[(base + 0x1c) / 4] == 0xcc000000 + id * 4);
        if (pipe == 1 || pipe == 2) {
            assert(!receive_can_progress(pipe));
            assert(WcnCeProgramRing(&d, pipe, TRUE, &dma, 16, 16) == 0);
            assert(registers[(base + 0x64) / 4] == 0);
            assert(registers[(base + 0x6c) / 4] == 0xcc000000 + (100 + pipe) * 4);
            assert(receive_can_progress(pipe));
        }
    }
    reject_enable = 1;
    assert(WcnCeProgramRing(&d, 1, FALSE, &dma, 16, 8) == STATUS_DEVICE_HARDWARE_ERROR);
    assert(WcnCeProgramRing(&d, 1, TRUE, &dma, 16, 16) == STATUS_DEVICE_HARDWARE_ERROR);
    assert(trace_count == 9);
    return 0;
}
'''
    unit = output / 'ce-register-test.c'
    binary = output / 'ce-register-test'
    unit.write_text(preamble + defines + '\n' + directions + '\n' + program + tests)
    flags = ['/usr/bin/clang-18', '-std=c17', '-Wall', '-Wextra', '-Werror', '-g',
             '-fsanitize=address,undefined']
    subprocess.run(flags + [str(unit), '-o', str(binary)], check=True)
    env = dict(os.environ, ASAN_OPTIONS='detect_leaks=0')
    subprocess.run([str(binary)], env=env, check=True)
    # Demonstrate that the preceding production condition fails the hardware
    # model specifically on receive buffers, rather than merely testing constants.
    old_program = program.replace('!StatusRing ? (1u << 1)', 'CeSource[Pipe] ? (1u << 1)')
    regression = output / 'ce-register-old-condition.c'
    old_binary = output / 'ce-register-old-condition'
    regression.write_text(preamble + defines + '\n' + directions + '\n' + old_program + tests)
    subprocess.run(flags + [str(regression), '-o', str(old_binary)], check=True)
    result = subprocess.run([str(old_binary)], env=env, capture_output=True, text=True,
                            preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)))
    assert result.returncode != 0
    (output / 'old-condition-failure.txt').write_text(result.stderr)
    receipt = {'actualProgramSha256': hashlib.sha256(program.encode()).hexdigest(),
               'sourceSha256': hashlib.sha256(ce.read_bytes()).hexdigest(),
               'allFivePipesPassed': True, 'receiveBufferAndStatusRulesPassed': True,
               'readbackFailureRejected': True, 'oldConditionFailsModel': True,
               'asanUbsanPassed': True, 'hardwareAcceptancePending': True}
    (output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
