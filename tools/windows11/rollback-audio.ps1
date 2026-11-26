$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This rollback script is for Xiaomi 15 (dada) ARM64 only.'
}
$instance = 'ROOT\DEVGEN\DADAAUDIO'
if (Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue) {
    & pnputil.exe /disable-device $instance
}
Write-Host 'ROOT\DEVGEN\DADAAUDIO disabled and CS35L43 / WCD9395 streams stopped.'
