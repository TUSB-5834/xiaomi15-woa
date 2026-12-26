param(
    [Parameter(Mandatory=$true)][string]$Incoming,
    [switch]$SkipSelfTest,
    [switch]$SkipServiceRestart
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This package is for Xiaomi 15 (dada) ARM64 only.'
}

$receipt = Get-Content "$Incoming\verification.json" -Raw | ConvertFrom-Json
if (
    !$receipt.driverSignatureVerified -or
    !$receipt.cliSignatureVerified -or
    !$receipt.adaptersSignatureVerified -or
    !$receipt.catalogSignatureVerified -or
    !$receipt.catalogMembershipVerified -or
    $receipt.privateKeyPackaged
) {
    throw 'Unverified dada_fp package.'
}

$expectedRel = @(
    'package/dada_fp.sys',
    'package/dada_fp_cli.exe',
    'package/dada_fp_overlay.exe',
    'package/dada_fp_sensor.dll',
    'package/dada_fp_engine.dll',
    'package/dada_fp_storage.dll',
    'package/dada_fp.inf',
    'package/dada_fp.cat'
)
foreach ($rel in $expectedRel) {
    $expected = $receipt.files.PSObject.Properties[$rel].Value
    $path = Join-Path $Incoming ($rel -replace '/', '\')
    if (
        !$expected -or
        !(Test-Path $path) -or
        (Get-Item $path).Length -ne $expected.bytes -or
        (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -ne $expected.sha256
    ) {
        throw "Deployment hash mismatch: $rel"
    }
}

$devgen = if (Test-Path 'C:\Dada\devgen.exe') { 'C:\Dada\devgen.exe' }
          elseif (Test-Path 'C:\Dada\Tools\devgen.exe') { 'C:\Dada\Tools\devgen.exe' }
          else { throw 'Missing devgen.exe in C:\Dada or C:\Dada\Tools' }

$overlaySvc = Get-Service -Name DadaFpOverlay -ErrorAction SilentlyContinue
if ($overlaySvc -and $overlaySvc.Status -ne 'Stopped') {
    Stop-Service -Name DadaFpOverlay -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
}
Get-Process -Name dada_fp_overlay -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$wbio = Get-Service -Name WbioSrvc -ErrorAction SilentlyContinue
if ($wbio -and $wbio.Status -ne 'Stopped') {
    Stop-Service -Name WbioSrvc -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
}

$instance = 'ROOT\DEVGEN\DADAFP'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if ($existing) {
    & pnputil.exe /remove-device $instance | Out-Null
    Start-Sleep -Milliseconds 300
}

$curPub = $null
foreach ($line in (& pnputil.exe /enum-drivers)) {
    if ($line -match '^\s*(?:Published Name|发布名称)\s*:\s*(oem\d+\.inf)\s*$') {
        $curPub = $Matches[1]
    } elseif ($curPub -and $line -match '^\s*(?:Original Name|原始名称)\s*:\s*dada_fp\.inf\s*$') {
        & pnputil.exe /delete-driver $curPub /uninstall /force | Out-Null
        $curPub = $null
    }
}

New-Item -ItemType Directory -Path 'C:\Dada' -Force | Out-Null
New-Item -ItemType Directory -Path 'C:\Dada\fp' -Force | Out-Null
& icacls.exe 'C:\Dada\fp' /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Failed to harden NTFS ACL on C:\Dada\fp: $LASTEXITCODE" }
Copy-Item -Path "$Incoming\package\dada_fp_cli.exe" -Destination 'C:\Dada\dada_fp_cli.exe' -Force
Copy-Item -Path "$Incoming\package\dada_fp_overlay.exe" -Destination 'C:\Dada\fp\dada_fp_overlay.exe' -Force

& pnputil.exe /add-driver "$Incoming\package\dada_fp.inf"
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_fp stage failed: $LASTEXITCODE" }

& $devgen /add /bus ROOT /instanceid DADAFP /hardwareid 'ROOT\DADAFP'
if ($LASTEXITCODE -ne 0) { throw "devgen DADAFP failed: $LASTEXITCODE" }

& pnputil.exe /add-driver "$Incoming\package\dada_fp.inf" /install
if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "dada_fp install failed: $LASTEXITCODE" }
Write-Host "dada_fp pnputil exit code: $LASTEXITCODE"

$installedSys = Get-ChildItem 'C:\Windows\System32\DriverStore\FileRepository' -Directory -Filter 'dada_fp.inf*' |
    ForEach-Object { Get-ChildItem $_.FullName -Filter 'dada_fp.sys' -File } |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if (!$installedSys -or (Get-FileHash $installedSys.FullName -Algorithm SHA256).Hash.ToLower() -ne $receipt.files.'package/dada_fp.sys'.sha256) {
    throw 'DriverStore dada_fp.sys hash mismatch after install!'
}
Write-Host "Verified DriverStore dada_fp.sys: $($installedSys.FullName)"

$pluginsDir = Join-Path $env:SystemRoot 'System32\WinBioPlugIns'
New-Item -ItemType Directory -Path $pluginsDir -Force | Out-Null
foreach ($dll in @('dada_fp_sensor.dll', 'dada_fp_engine.dll', 'dada_fp_storage.dll')) {
    $srcDll = Join-Path "$Incoming\package" $dll
    $dstDll = Join-Path $pluginsDir $dll
    $expectedHash = $receipt.files.PSObject.Properties["package/$dll"].Value.sha256
    if (!(Test-Path $dstDll) -or (Get-FileHash $dstDll -Algorithm SHA256).Hash.ToLower() -ne $expectedHash) {
        Copy-Item -Path $srcDll -Destination $dstDll -Force
    }
    if ((Get-FileHash $dstDll -Algorithm SHA256).Hash.ToLower() -ne $expectedHash) {
        throw "WinBioPlugIns hash mismatch after copy: $dstDll"
    }
    Write-Host "Verified WinBioPlugIns DLL: $dstDll"
}

if (!$SkipServiceRestart -and $wbio) {
    if ($wbio.StartType -ne 'Automatic') {
        Set-Service -Name WbioSrvc -StartupType Automatic -ErrorAction SilentlyContinue
    }
    Start-Service -Name WbioSrvc -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
    $wbioNow = Get-Service -Name WbioSrvc -ErrorAction SilentlyContinue
    Write-Host "WbioSrvc status: $($wbioNow.Status) (StartType=$($wbioNow.StartType))"
}

if (!$SkipServiceRestart) {
    $ovBin = 'C:\Dada\fp\dada_fp_overlay.exe'
    $ovCmd = "`"$ovBin`" --service"
    $ovSvc = Get-Service -Name DadaFpOverlay -ErrorAction SilentlyContinue
    if (!$ovSvc) {
        New-Service -Name DadaFpOverlay -BinaryPathName $ovCmd -DisplayName 'Xiaomi 15 FOD Fingerprint Overlay' -StartupType Automatic | Out-Null
    } else {
        Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Services\DadaFpOverlay' -Name ImagePath -Value $ovCmd
        Set-Service -Name DadaFpOverlay -StartupType Automatic -ErrorAction SilentlyContinue
    }
    Start-Service -Name DadaFpOverlay -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 1200
    $ovNow = Get-Service -Name DadaFpOverlay -ErrorAction SilentlyContinue
    Write-Host "DadaFpOverlay status: $($ovNow.Status) (StartType=$($ovNow.StartType))"
}

if (!$SkipSelfTest -and (Test-Path "$PSScriptRoot\test-fp.ps1")) {
    & "$PSScriptRoot\test-fp.ps1"
}

if (Test-Path "$PSScriptRoot\read-fp.ps1") {
    & "$PSScriptRoot\read-fp.ps1"
}
