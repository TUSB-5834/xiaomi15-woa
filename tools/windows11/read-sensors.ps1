$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$pnp = Get-PnpDevice -InstanceId 'ROOT\DEVGEN\DADASENSORS' -ErrorAction SilentlyContinue
$svc = Get-Service -Name 'dada_sensors_service' -ErrorAction SilentlyContinue
$hidChildren = Get-PnpDevice -Class Sensor -ErrorAction SilentlyContinue | Select-Object InstanceId, FriendlyName, Status

Write-Host "=== PnP & Service ==="
[PSCustomObject]@{
    RootDeviceStatus = if ($pnp) { $pnp.Status } else { 'Absent' }
    ServiceStatus    = if ($svc) { $svc.Status.ToString() } else { 'Absent' }
    SensorDevices    = $hidChildren
} | ConvertTo-Json -Depth 4

Write-Host "=== Collector Snapshot ==="
if (Test-Path 'C:\Dada\dada_sensors_collector.exe') {
    & C:\Dada\dada_sensors_collector.exe --poll 3
}
