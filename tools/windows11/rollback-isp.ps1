param(
    [switch]$KeepOemDrivers
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$avInstance = 'ROOT\DEVGEN\DADACAM_AVSTREAM'
if (Get-PnpDevice -InstanceId $avInstance -ErrorAction SilentlyContinue) {
    & pnputil.exe /remove-device $avInstance
    Start-Sleep -Milliseconds 300
}

if (Test-Path 'C:\Dada\dada_isp_collector.exe') {
    & C:\Dada\dada_isp_collector.exe shutdown 2>$null | Out-Null
}
$ispInstance = 'ROOT\DEVGEN\DADAISP'
if (Get-PnpDevice -InstanceId $ispInstance -ErrorAction SilentlyContinue) {
    & pnputil.exe /remove-device $ispInstance
}

if (!$KeepOemDrivers) {
    $enumOut = & pnputil.exe /enum-drivers
    $currentPub = $null
    $targets = @('dada_cam_avstream.inf', 'dada_isp.inf')
    foreach ($line in $enumOut) {
        if ($line -match ':\s*(oem\d+\.inf)\s*$') {
            $currentPub = $Matches[1]
        } elseif ($currentPub -and $line -match ':\s*(dada_cam_avstream\.inf|dada_isp\.inf)\s*$') {
            if ($targets -contains $Matches[1].ToLower()) {
                Write-Host "Removing OEM driver $currentPub ($($Matches[1]))"
                & pnputil.exe /delete-driver $currentPub /uninstall | Out-Null
            }
            $currentPub = $null
        }
    }
}

Write-Host "dada_cam_avstream and dada_isp rolled back cleanly (Android UFS partitions untouched)."
