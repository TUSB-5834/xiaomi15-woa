param([switch]$Apply)
# Hide Android-owned UFS LUNs (Linux sdb..sdf = Windows Disk 1..5) from Windows:
#   1. remove drive letters (e.g. D: = sde7 modem_a)
#   2. set Windows read-only attribute on each LUN disk
#   3. disable each LUN disk device (disk.sys/partmgr no longer load)
# Only Windows registry state changes. No GPT, partition or file content is written.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This script is for Xiaomi 15 (dada) ARM64 only.'
}

function Get-GptName([int]$DiskNumber, [int]$EntryIndex) {
    $disk = Get-Disk -Number $DiskNumber
    $ss = [int]$disk.LogicalSectorSize
    $f = [IO.FileStream]::new("\\.\PhysicalDrive$DiskNumber", [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    try {
        $h = New-Object byte[] $ss
        $f.Position = $ss
        [void]$f.Read($h, 0, $ss)
        if ([Text.Encoding]::ASCII.GetString($h, 0, 8) -ne 'EFI PART') { throw 'GPT signature differs' }
        $lba = [BitConverter]::ToUInt64($h, 72)
        $es = [BitConverter]::ToUInt32($h, 84)
        $offset = [long]$EntryIndex * $es
        $start = [long][Math]::Floor($offset / $ss) * $ss
        $b = New-Object byte[] ($ss * 2)
        $f.Position = [long]$lba * $ss + $start
        [void]$f.Read($b, 0, $b.Length)
        return [Text.Encoding]::Unicode.GetString($b, [int]($offset - $start) + 56, 72).Trim([char]0)
    } finally { $f.Dispose() }
}

# Disk 0 (sda, Windows C:, ESP, Android userdata) must never be touched.
$systemDiskNumber = (Get-Partition -DriveLetter ($env:SystemDrive.TrimEnd(':'))).DiskNumber
$systemDisk = Get-Disk -Number $systemDiskNumber
if ($systemDisk.BusType -ne 'UFS' -or $systemDisk.Size -ne 526825553920) { throw 'Unexpected system disk' }

$ufs = @(Get-Disk | Where-Object { $_.BusType -eq 'UFS' })
$targets = @($ufs | Where-Object { $_.Number -ne $systemDiskNumber -and -not $_.IsBoot -and -not $_.IsSystem } | Sort-Object Number)
$expected = @(8388608, 12582912, 12582912, 67108864, 2067791872)
$actual = @($targets | ForEach-Object { [long]$_.Size } | Sort-Object)
if ($ufs.Count -ne 6 -or $targets.Count -ne 5 -or (Compare-Object $expected $actual)) {
    throw "Unexpected UFS LUN layout: ufs=$($ufs.Count) targets=$($targets.Count) sizes=$($actual -join ',')"
}
$fw = @($targets | Where-Object Size -eq 2067791872)[0]
$modem = Get-Partition -DiskNumber $fw.Number -PartitionNumber 7
if ($modem.Offset -ne 20471808 -or $modem.Size -ne 211812352 -or
    $modem.GptType -ne '{ebd0a0a2-b9e5-4433-87c0-68b6b72699c7}' -or (Get-GptName $fw.Number 6) -ne 'modem_a') {
    throw 'Firmware LUN partition 7 is not the recorded Android modem_a'
}

$drives = @{}
Get-CimInstance Win32_DiskDrive | ForEach-Object { $drives[[int]$_.Index] = $_.PNPDeviceID }
$rows = foreach ($d in $targets) {
    $id = $drives[[int]$d.Number]
    if (-not $id) { throw "No PnP device for disk $($d.Number)" }
    $pnp = Get-PnpDevice -InstanceId $id
    [ordered]@{
        Disk = $d.Number; SizeBytes = $d.Size; Location = $d.Location; InstanceId = $id
        DriveLetters = @(Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue | Where-Object DriveLetter | ForEach-Object { "$($_.DriveLetter):" })
        IsReadOnly = $d.IsReadOnly; IsOffline = $d.IsOffline; PnpStatus = [string]$pnp.Status
    }
}

$report = [ordered]@{ Apply = [bool]$Apply; SystemDisk = $systemDiskNumber; Targets = @($rows) }

if ($Apply) {
    $steps = @()
    foreach ($r in $rows) {
        foreach ($p in @(Get-Partition -DiskNumber $r.Disk | Where-Object DriveLetter)) {
            Remove-PartitionAccessPath -DiskNumber $r.Disk -PartitionNumber $p.PartitionNumber -AccessPath "$($p.DriveLetter):\"
            $steps += "disk $($r.Disk) partition $($p.PartitionNumber): removed $($p.DriveLetter):"
        }
    }
    foreach ($r in $rows) {
        $diskObj = Get-Disk -Number $r.Disk
        if (-not $diskObj.IsReadOnly) {
            Set-Disk -Number $r.Disk -IsReadOnly $true
            $steps += "disk $($r.Disk): read-only"
        }
        if (-not $diskObj.IsOffline) {
            Set-Disk -Number $r.Disk -IsOffline $true
            $steps += "disk $($r.Disk): offline"
        }
    }
    $rebootRequired = $false
    foreach ($r in $rows) {
        $out = & pnputil.exe /disable-device $r.InstanceId 2>&1
        if ($LASTEXITCODE -in @(0, 3010, 50)) {
            if ($LASTEXITCODE -in @(3010, 50)) { $rebootRequired = $true }
            $steps += "disabled $($r.InstanceId)"
        } else {
            throw "Disable failed for $($r.InstanceId): $LASTEXITCODE $out"
        }
    }
    $report.Steps = $steps
    $report.RebootRequired = $rebootRequired
    $report.After = [ordered]@{
        Devices = @($rows | ForEach-Object { $p = Get-PnpDevice -InstanceId $_.InstanceId; [ordered]@{ InstanceId = $_.InstanceId; Status = [string]$p.Status; Problem = [string]$p.Problem } })
        VisibleDisks = @(Get-Disk | ForEach-Object { [ordered]@{ Number = $_.Number; Size = $_.Size; IsReadOnly = $_.IsReadOnly } })
        DriveLetters = @(Get-Volume | Where-Object DriveLetter | ForEach-Object { [ordered]@{ DriveLetter = [string]$_.DriveLetter; FileSystem = $_.FileSystem; Size = $_.Size } })
    }
    New-Item -ItemType Directory -Force -Path 'C:\Dada\logs' | Out-Null
    $report | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 'C:\Dada\logs\hide-android-luns.json'
}
$report | ConvertTo-Json -Depth 6
