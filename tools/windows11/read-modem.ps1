param(
    [switch]$Boot,
    [switch]$ProbeQmi,
    [string]$At = ""
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$col = 'C:\Dada\dada_modem_collector.exe'
if (!(Test-Path $col)) { throw "Missing $col" }

if ($Boot) {
    Write-Host "=== MPSS Boot ==="
    & $col --boot
}
Write-Host "=== Modem Snapshot ==="
& $col --snapshot
if ($ProbeQmi) {
    Write-Host "=== QMI Probe (DMS/UIM/NAS) ==="
    & $col --probe-qmi
}
if ($At -ne "") {
    Write-Host "=== AT ($At) ==="
    & $col --at $At
}
if (Test-Path 'C:\ProgramData\Dada\Modem\mpss-boot-trace.txt') {
    Write-Host "=== Boot Trace (tail 25) ==="
    Get-Content 'C:\ProgramData\Dada\Modem\mpss-boot-trace.txt' -Tail 25
}
