$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

if (Test-Path 'C:\Dada\dada_isp_collector.exe') {
    & C:\Dada\dada_isp_collector.exe shutdown 2>$null | Out-Null
}
$instance = 'ROOT\DEVGEN\DADAISP'
if (Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue) {
    & pnputil.exe /remove-device $instance
}
Write-Host "dada_isp rolled back cleanly (Android UFS partitions untouched)."
