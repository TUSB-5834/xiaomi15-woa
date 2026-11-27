$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This rollback script is for Xiaomi 15 (dada) ARM64 only.'
}

foreach ($instance in @('ROOT\DEVGEN\DADANFC', 'ROOT\DEVGEN\DADANFCHW')) {
    $existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
    if ($existing) {
        & pnputil.exe /remove-device $instance
        Start-Sleep -Milliseconds 300
    }
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_nfc(?:_hw)?\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force
        $curPub = $null
    }
}

Write-Host 'dada_nfc and dada_nfc_hw rolled back cleanly.'
