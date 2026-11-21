param([string]$Compiler = '', [string]$Linker = '', [string]$OutputDirectory = '')
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskKit = Join-Path $taskRoot 'environment\windows-driver-kit'
$taskSource = Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro\src\dada-usb-power'
if (-not $Compiler) { $Compiler = Join-Path $taskKit 'zig\zig-x86_64-windows-0.17.1\zig.exe' }
if (-not $Linker) { $Linker = Join-Path $taskKit 'vs-linker\Contents\VC\Tools\Llvm\x64\bin\lld-link.exe' }
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $taskRoot 'artifacts\windows-usb-diag-arm64' }
if (-not (Test-Path -LiteralPath $Compiler -PathType Leaf)) { throw "Missing portable compiler: $Compiler" }
if (-not (Test-Path -LiteralPath $Linker -PathType Leaf)) { throw "Missing portable linker: $Linker" }
$null = New-Item -ItemType Directory -Path $OutputDirectory -Force
$taskCache = Join-Path $taskKit 'zig-cache'
$null = New-Item -ItemType Directory -Path $taskCache -Force
# Zig's cache also stays in the dedicated workspace environment.
$env:ZIG_GLOBAL_CACHE_DIR = $taskCache
$env:ZIG_LOCAL_CACHE_DIR = Join-Path $OutputDirectory 'zig-cache'
$taskManifest = Get-Content -LiteralPath (Join-Path $taskKit 'zig\manifest.json') -Raw | ConvertFrom-Json
if (-not $taskManifest.wholeArchiveVerified -or
    (Get-FileHash -LiteralPath $Compiler).Hash.ToLowerInvariant() -ne $taskManifest.executableSha256) {
    throw 'Portable compiler does not match its verified archive receipt.'
}
foreach ($taskPackage in 'sdk','wdk','sdk-arm64','vs-linker') {
    $taskPackageRoot = Join-Path $taskKit $taskPackage
    $taskReceipt = Get-Content -LiteralPath (Join-Path $taskPackageRoot 'manifest.json') -Raw | ConvertFrom-Json
    foreach ($taskMember in $taskReceipt.files) {
        $taskMemberPath = Join-Path $taskPackageRoot $taskMember.path
        if (-not (Test-Path -LiteralPath $taskMemberPath) -or
            (Get-FileHash -LiteralPath $taskMemberPath).Hash.ToLowerInvariant() -ne $taskMember.sha256) {
            throw "SDK/WDK member failed verification: $taskMemberPath"
        }
    }
}
$taskShared = Join-Path $taskKit 'sdk\c\Include\10.0.26100.0\shared'
$taskUm = Join-Path $taskKit 'sdk\c\Include\10.0.26100.0\um'
$taskKm = Join-Path $taskKit 'wdk\c\Include\10.0.26100.0\km'
$taskKmCrt = Join-Path $taskKm 'crt'
$taskClangIncludes = Join-Path (Split-Path -Parent $Compiler) 'lib\include'
$taskWdf = Join-Path $taskKit 'wdk\c\Include\wdf\kmdf\1.33'
$taskKernelLib = Join-Path $taskKit 'wdk\c\Lib\10.0.26100.0\km\ARM64'
$taskWdfLib = Join-Path $taskKit 'wdk\c\Lib\wdf\kmdf\ARM64\1.33'
$taskUmLib = Join-Path $taskKit 'sdk-arm64\c\um\arm64'
$taskCommon = @('cc','-target','aarch64-windows-msvc','-std=c11','-Os','-Wall','-Wextra','-Werror',
    '-nostdlib','-nostdinc','-ffreestanding',
    '-fno-stack-protector','-ffunction-sections','-D_ARM64_=1','-D_WIN64=1','-DUNICODE','-D_UNICODE',
    '-D_WIN32_WINNT=0x0a00','-DNTDDI_VERSION=0x0a000000','-I',$taskSource,
    '-isystem',$taskClangIncludes,'-isystem',$taskShared,'-isystem',$taskKmCrt)
$taskKernelArgs = $taskCommon + @('-fstack-protector-strong','-D_KERNEL_MODE=1','-DKMDF_VERSION_MAJOR=1','-DKMDF_VERSION_MINOR=33',
    '-isystem',$taskKm,'-isystem',$taskWdf)
$taskObjects = foreach ($taskUnit in 'diag_driver','smem_transport') {
    $taskObject = Join-Path $OutputDirectory ($taskUnit + '.obj')
    & $Compiler @taskKernelArgs '-c' (Join-Path $taskSource ($taskUnit + '.c')) '-o' $taskObject
    if ($LASTEXITCODE -ne 0) { throw "$taskUnit ARM64 compilation failed: $LASTEXITCODE" }
    $taskObject
}
$taskDriver = Join-Path $OutputDirectory 'dada_usb_diag.sys'
$taskLinkArgs = @($taskObjects) + @(
    (Join-Path $taskKernelLib 'ntoskrnl.lib'),(Join-Path $taskKernelLib 'hal.lib'),
    (Join-Path $taskWdfLib 'wdfdriverentry.lib'),(Join-Path $taskWdfLib 'wdfldr.lib'),
    (Join-Path $taskKernelLib 'bufferoverflowfastfailk.lib'),
    '/entry:FxDriverEntry','/machine:ARM64','/subsystem:native','/driver:wdm','/nodefaultlib',
    '/dynamicbase','/nxcompat','/integritycheck','/opt:ref','/release','/timestamp:0',"/out:$taskDriver")
& $Linker @taskLinkArgs
if ($LASTEXITCODE -ne 0) { throw "KMDF ARM64 link failed: $LASTEXITCODE" }
$taskCollectorObject = Join-Path $OutputDirectory 'diag_collector.obj'
& $Compiler @taskCommon '-isystem' $taskUm '-c' (Join-Path $taskSource 'diag_collector.c') '-o' $taskCollectorObject
if ($LASTEXITCODE -ne 0) { throw "ARM64 collector compilation failed: $LASTEXITCODE" }
$taskCollector = Join-Path $OutputDirectory 'dada_usb_diag.exe'
& $Linker $taskCollectorObject (Join-Path $taskUmLib 'kernel32.lib') '/machine:ARM64' `
    '/entry:mainCRTStartup' '/subsystem:console' '/nodefaultlib' '/dynamicbase' '/nxcompat' '/timestamp:0' "/out:$taskCollector"
if ($LASTEXITCODE -ne 0) { throw "ARM64 collector link failed: $LASTEXITCODE" }
Copy-Item -LiteralPath (Join-Path $taskSource 'dada_usb_diag.inf') -Destination $OutputDirectory
$taskSourceHashes = foreach ($taskRelative in 'diag_driver.c','diag_collector.c','diag_public.h',
    'smem_transport.c','smem_transport.h','dada_usb_diag.inf','acpi\dada_usb_diag.asl') {
    @{path=$taskRelative; sha256=(Get-FileHash -LiteralPath (Join-Path $taskSource $taskRelative)).Hash.ToLowerInvariant()}
}
$taskBinaryHashes = foreach ($taskBinary in $taskDriver,$taskCollector) {
    @{path=(Split-Path -Leaf $taskBinary); sha256=(Get-FileHash -LiteralPath $taskBinary).Hash.ToLowerInvariant()}
}
$taskGit = (Get-Command git.exe -ErrorAction Stop).Source
$taskHead = & $taskGit -C (Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro') rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Cannot record source HEAD.' }
$taskSourceStatus = @(& $taskGit -C (Join-Path $taskRoot 'sources\woa-oneplus-ace5-pro') status --porcelain)
@{schemaVersion=1; builtAt=(Get-Date).ToString('o'); target='ARM64'; kmdfVersion='1.33'; entrySymbol='FxDriverEntry';
  sourceCommit=$taskHead; sourceDirty=($taskSourceStatus.Count -ne 0); sourceFiles=$taskSourceHashes;
  binaries=$taskBinaryHashes; compiler=$taskManifest;
  linker=@{path=$Linker; sha256=(Get-FileHash -LiteralPath $Linker).Hash.ToLowerInvariant()}; driverSigned=$false;
  packageLoadReady=$false; acpiIntegrated=$false; hardwareAccessed=$false; windowsVerified=$false} |
    ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $OutputDirectory 'build.json') -Encoding utf8
Write-Output 'ARM64 diagnostics built; unsigned, ACPI candidate not integrated, no hardware test.'
