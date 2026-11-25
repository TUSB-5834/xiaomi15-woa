$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This rollback script is for Xiaomi 15 (dada) ARM64 only.'
}
Stop-Service -Name 'dada_sensors_service' -Force -ErrorAction SilentlyContinue
Set-Service -Name 'dada_sensors_service' -StartupType Manual -ErrorAction SilentlyContinue
$instance = 'ROOT\DEVGEN\DADASENSORS'
if (Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue) {
    & pnputil.exe /disable-device $instance
}
Write-Host 'Dada sensors service stopped and ROOT\DEVGEN\DADASENSORS disabled.'
