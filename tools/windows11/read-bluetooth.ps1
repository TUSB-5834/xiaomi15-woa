$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$instance = 'ROOT\DEVGEN\DADABLUETOOTH'
$acpi = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like 'ACPI\DADB7861\*' })
if ($acpi.Count) {
    $device = $acpi[0]
    $instance = $device.InstanceId
} else {
    $device = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
}
$properties = Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_bluetooth\Parameters' -ErrorAction SilentlyContinue
$trace = @()
if ($properties.DadaBtTrace) {
    for ($index = 0; $index + 7 -lt $properties.DadaBtTrace.Length; $index += 8) {
        $trace += [ordered]@{
            Stage = [BitConverter]::ToUInt32($properties.DadaBtTrace, $index)
            Status = '0x{0:x8}' -f [BitConverter]::ToUInt32($properties.DadaBtTrace, $index + 4)
        }
    }
}
$probe = @()
$lastStatus = $null
if ($null -ne $properties.DadaBtStatus) {
    $lastStatus = '0x{0:x8}' -f $properties.DadaBtStatus
}
if ($properties.DadaBtProbe) {
    foreach ($index in 0..7) {
        $probe += '0x{0:x8}' -f [BitConverter]::ToUInt32($properties.DadaBtProbe, $index * 4)
    }
}
$interrupt = @()
if ($properties.DadaBtInterruptResource -and $properties.DadaBtInterruptResource.Length -eq 32) {
    foreach ($offset in @(0, 16)) {
        $kind = 'Translated'
        if ($offset -eq 0) { $kind = 'Raw' }
        $interrupt += [ordered]@{
            Kind = $kind
            Vector = [BitConverter]::ToUInt32($properties.DadaBtInterruptResource, $offset)
            Level = [BitConverter]::ToUInt32($properties.DadaBtInterruptResource, $offset + 4)
            Flags = [BitConverter]::ToUInt32($properties.DadaBtInterruptResource, $offset + 8)
            Affinity = [BitConverter]::ToUInt32($properties.DadaBtInterruptResource, $offset + 12)
        }
    }
}
[ordered]@{
    Controller = $device | Select-Object Status, Class, FriendlyName, InstanceId
    Enabled = $properties.EnableBluetooth
    Stage = $properties.DadaBtStage
    Status = $lastStatus
    ProbeFields = @('Se14Branch', 'GccVotes', 'Se14Root', 'Se14Dfs', 'SpmiVersion', 'GpioMode', 'GpioEnable', 'GpioValue')
    Probe = $probe
    Trace = $trace
    RomVersion = $properties.DadaBtRomVersion
    BoardId = $properties.DadaBtBoardId
    InterruptResource = $interrupt
    Bluetooth = @(Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | Select-Object Status, FriendlyName, InstanceId)
    Services = @(Get-Service -Name bthserv, BluetoothUserService*, WlanSvc -ErrorAction SilentlyContinue | Select-Object Name, @{Name='Status'; Expression={$_.Status.ToString()}})
    KernelDrivers = @(Get-CimInstance Win32_SystemDriver | Where-Object { $_.Name -in @('dada_bluetooth', 'dada_wlan', 'dada_battery', 'dada_touch', 'BthMini', 'BTHPORT') } | Select-Object Name, State)
} | ConvertTo-Json -Depth 6
