param(
    [string]$Apn = 'ctnet',
    [switch]$DisableWifiForTest
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$svc = Get-Service -Name 'dada_modem_service' -ErrorAction Stop
if ($svc.Status -ne 'Running') {
    Start-Service -Name 'dada_modem_service'
}
for ($i = 0; $i -lt 40; $i++) {
    $ipaRaw = & C:\ProgramData\Dada\Modem\dada_modem_collector.exe --ipa-status 2>$null
    $snapRaw = & C:\ProgramData\Dada\Modem\dada_modem_collector.exe --snapshot 2>$null
    if ($ipaRaw -and $snapRaw) {
        try {
            $ipa = $ipaRaw | ConvertFrom-Json
            $snap = $snapRaw | ConvertFrom-Json
            if ($ipa.dataEnabled -eq 1 -and $snap.serverCount -ge 30) { break }
        } catch {}
    }
    Start-Sleep -Milliseconds 500
}

$raw = & C:\ProgramData\Dada\Modem\dada_modem_collector.exe --net-up $Apn
Write-Host $raw
$res = $raw | ConvertFrom-Json
if (!$res.dialOk -or !$res.wwanLinkUp -or !$res.ipv4 -or $res.ipv4 -eq '0.0.0.0') {
    throw "5G connect failed: dialOk=$($res.dialOk) wwanLinkUp=$($res.wwanLinkUp) wwanError=$($res.wwanError)"
}

$nic = Get-NetAdapter | Where-Object { $_.InterfaceDescription -like '*Xiaomi 15 5G*' } | Select-Object -First 1
if (!$nic) {
    throw 'Xiaomi 15 5G Cellular Adapter not found! Install dada_wwan first.'
}
$ifIdx = $nic.ifIndex

# Configure static IPv4, synthetic on-link /30 (or smallest valid) gateway, MTU, and carrier DNS
Set-NetIPInterface -InterfaceIndex $ifIdx -AddressFamily IPv4 -Dhcp Disabled -InterfaceMetric 15 -ErrorAction SilentlyContinue
Get-NetIPAddress -InterfaceIndex $ifIdx -AddressFamily IPv4 -ErrorAction SilentlyContinue | Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue
Get-NetRoute -InterfaceIndex $ifIdx -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.DestinationPrefix -eq '0.0.0.0/0' } | Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue

New-NetIPAddress -InterfaceIndex $ifIdx -IPAddress $res.ipv4 -PrefixLength ([int]$res.prefix) -DefaultGateway $res.synthGateway -ErrorAction Stop | Out-Null
$dnsList = @()
if ($res.dns1 -and $res.dns1 -ne '0.0.0.0') { $dnsList += $res.dns1 }
if ($res.dns2 -and $res.dns2 -ne '0.0.0.0') { $dnsList += $res.dns2 }
if ($dnsList.Count -gt 0) {
    Set-DnsClientServerAddress -InterfaceIndex $ifIdx -ServerAddresses $dnsList
}
& netsh interface ipv4 set subinterface $ifIdx mtu=$($res.mtu) store=active | Out-Null

Write-Host "Configured $($nic.Name) (ifIndex=$ifIdx): $($res.ipv4)/$($res.prefix) gw=$($res.synthGateway) dns=$($dnsList -join ',') mtu=$($res.mtu)"
& C:\ProgramData\Dada\Modem\dada_modem_collector.exe --net-status
