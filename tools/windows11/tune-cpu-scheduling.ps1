param([switch]$Reset)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

# Subgroups and setting GUIDs verified on Xiaomi 15 Windows 11 26300 (SCHEME_BALANCED):
# Note: dada_battery reports DC (PowerLineStatus=Offline) on battery/USB, so both AC and DC
# indices must be configured.
#   - Stock DC SCHEDPOLICY=5 (Auto) enables Heterogeneous Containment, locking 8-thread
#     unpinned workloads out of Prime cores (CPU 6-7 = 0%).
#   - SCHEDPOLICY=0 (All processors) unlocks 8-thread all-core, but with CPMINCORES1=0%
#     single-thread workloads (e.g. CPU-Z single-core) do not unpark CPU 6-7 and stay on 3.53 GHz.
#   - SCHEDPOLICY=2 + SHORTSCHEDPOLICY=2 (Prefer performant processors) on both AC and DC:
#       * Single-thread workloads automatically unpark and run 95%+ on Prime cores (4.09 GHz)
#       * Multi-thread 8T workloads scale across all 8 cores (CPU 0-5 + CPU 6-7) simultaneously
#       * Idle still parks CPU 6-7 (CPMINCORES1=0%) at 1017.6 MHz to save power
#   SCHEDPOLICY            = 93b8b6dc-0698-4d1c-9ee4-0644e900c85d (0=All, 2=Prefer Perf, 5=Auto)
#   SHORTSCHEDPOLICY       = bae08b81-2d5e-4688-ad6a-13243356654b (0=All, 2=Prefer Perf, 5=Auto)
#   PROCTHROTTLEMIN1       = 893dee8e-2bef-41e0-89c6-b55d0929964d (Class 1 min %)
#   HETEROCLASS1INITIALPERF= 1facfc65-a930-4bc5-9f38-504ec097bbc0 (Class 1 unpark initial %)
if ($Reset) {
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR SCHEDPOLICY 2
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR SCHEDPOLICY 5
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR SHORTSCHEDPOLICY 2
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR SHORTSCHEDPOLICY 5
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMIN1 45
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMIN1 45
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR HETEROCLASS1INITIALPERF 45
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR HETEROCLASS1INITIALPERF 45
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR CPMINCORES 100
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_VIDEO VIDEOIDLE 0
} else {
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR SCHEDPOLICY 2
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR SCHEDPOLICY 2
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR SHORTSCHEDPOLICY 2
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR SHORTSCHEDPOLICY 2
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMIN1 25
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMIN1 25
    & powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR HETEROCLASS1INITIALPERF 35
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR HETEROCLASS1INITIALPERF 35
    # Allow idle performance cores to park into PSCI C4 on battery while keeping instant unpark.
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR CPMINCORES 17
    # Turn off display after 3 min on battery to engage cpupwr standby cap + AMOLED blanking.
    & powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_VIDEO VIDEOIDLE 180
}
& powercfg.exe /setactive SCHEME_CURRENT
$mode = if ($Reset) { 'reset-to-stock' } else { 'tuned' }
Write-Output "CPU heterogeneous powercfg applied: $mode"
foreach ($alias in @('SCHEDPOLICY','SHORTSCHEDPOLICY','PROCTHROTTLEMIN1','HETEROCLASS1INITIALPERF')) {
    & powercfg.exe /qh SCHEME_CURRENT SUB_PROCESSOR | Select-String -Pattern "GUID .*: $alias$" -Context 0,14
}
