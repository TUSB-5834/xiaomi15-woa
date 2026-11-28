$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

Stop-Service -Name 'dada_modem_service' -Force -ErrorAction SilentlyContinue
if (Test-Path 'C:\Dada\dada_modem_collector.exe') {
    & C:\Dada\dada_modem_collector.exe --shutdown 2>$null | Out-Null
}
$instance = 'ROOT\DEVGEN\DADAMODEM'
if (Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue) {
    & pnputil.exe /remove-device $instance
}
Write-Host "dada_modem rolled back cleanly (Android UFS partitions untouched)."
