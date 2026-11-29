$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$instance = 'ROOT\DEVGEN\DADAWWAN'
if (Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue) {
    & pnputil.exe /remove-device $instance | Out-Null
}
$oldOems = Get-WindowsDriver -Online -All -ErrorAction SilentlyContinue | Where-Object { $_.OriginalFileName -like '*dada_wwan.inf' }
foreach ($d in $oldOems) {
    & pnputil.exe /delete-driver $d.Driver /uninstall /force | Out-Null
}
Write-Host 'dada_wwan removed.'
