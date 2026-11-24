param([Parameter(Mandatory=$true)][string]$Incoming)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This package is for dada ARM64 only.'
}
$Incoming = (Resolve-Path -LiteralPath $Incoming).Path
$signature = Get-Content -LiteralPath "$Incoming\verification.json" -Raw | ConvertFrom-Json
if (!$signature.driverSignatureVerified -or !$signature.catalogMembershipVerified -or $signature.privateKeyPackaged) {
    throw 'Package verification receipt is invalid.'
}
foreach ($name in @('dada_bluetooth.sys', 'dada_bluetooth.cat', 'dada_bluetooth.inf')) {
    $path = Join-Path "$Incoming\package" $name
    $entry = $signature.files.PSObject.Properties["package/$name"].Value
    if (!$entry -or (Get-Item -LiteralPath $path).Length -ne $entry.bytes -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower() -ne $entry.sha256) {
        throw "Driver deployment hash differs: $name"
    }
}
$firmware = Get-Content -LiteralPath "$Incoming\firmware\manifest.private.json" -Raw | ConvertFrom-Json
if (!$firmware.androidAddressSourcesAgree -or $firmware.addressSynthesized) { throw 'Unverified Bluetooth address.' }
foreach ($item in $firmware.files.PSObject.Properties) {
    if ($item.Name -notmatch '^(brh(perifw20\.mbn|perinv20\.bin|btfw20\.mbn|btnv20\.(bin|b[0-9a-f]{2}))|tmel_peach_20\.elf|address\.bin)$') {
        throw 'Unexpected firmware filename.'
    }
    $path = Join-Path "$Incoming\firmware" $item.Name
    if ((Get-Item -LiteralPath $path).Length -ne $item.Value.bytes -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower() -ne $item.Value.sha256) {
        throw "Firmware deployment hash differs: $($item.Name)"
    }
}
$instance = 'ROOT\DEVGEN\DADABLUETOOTH'
$existing = Get-PnpDevice -InstanceId $instance -ErrorAction SilentlyContinue
if (!$existing) {
    & C:\Dada\devgen.exe /add /bus ROOT /instanceid DADABLUETOOTH /hardwareid 'ROOT\DADABLUETOOTH'
    if ($LASTEXITCODE -ne 0) { throw "devgen failed: $LASTEXITCODE" }
} else {
    & pnputil.exe /disable-device $instance
    if ($LASTEXITCODE -ne 0) { throw "Disable failed: $LASTEXITCODE" }
}
$parameters = 'HKLM:\SYSTEM\CurrentControlSet\Services\dada_bluetooth\Parameters'
New-Item -Path $parameters -Force | Out-Null
New-ItemProperty -Path $parameters -Name EnableBluetooth -Value 0 -PropertyType DWord -Force | Out-Null
& "$Incoming\prepare-bluetooth-root.ps1"
$destination = "$env:SystemRoot\System32\drivers\dada-bt"
New-Item -Path $destination -ItemType Directory -Force | Out-Null
foreach ($item in $firmware.files.PSObject.Properties) {
    Copy-Item -LiteralPath (Join-Path "$Incoming\firmware" $item.Name) -Destination $destination -Force
    if ((Get-FileHash -LiteralPath (Join-Path $destination $item.Name) -Algorithm SHA256).Hash.ToLower() -ne $item.Value.sha256) {
        throw "Installed firmware hash differs: $($item.Name)"
    }
}
& pnputil.exe /add-driver "$Incoming\package\dada_bluetooth.inf" /install
if ($LASTEXITCODE -notin @(0, 3010)) { throw "Driver install failed: $LASTEXITCODE" }
if ($existing) {
    & pnputil.exe /enable-device $instance
    if ($LASTEXITCODE -notin @(0, 3010)) { throw "Enable failed: $LASTEXITCODE" }
}
& "$Incoming\read-bluetooth.ps1"
