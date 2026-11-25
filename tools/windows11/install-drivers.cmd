@echo off
setlocal
set "DADA=%SystemDrive%\Dada"
set "DADA_LOG=%DADA%\logs"
if not exist "%DADA%\dada-image.marker" exit /b 0
if /i not "%PROCESSOR_ARCHITECTURE%"=="ARM64" exit /b 0
if not exist "%DADA_LOG%" mkdir "%DADA_LOG%"
pnputil /enum-devices /deviceid "ACPI\DAD3910" > "%DADA_LOG%\touch-before.txt" 2>&1
findstr /l /i /c:"ACPI\DAD3910" "%DADA_LOG%\touch-before.txt" >nul
if errorlevel 1 exit /b 0
pnputil /enum-devices /deviceid "ACPI\DADW7861" > "%DADA_LOG%\wlan-before.txt" 2>&1
findstr /l /i /c:"ACPI\DADW7861" "%DADA_LOG%\wlan-before.txt" >nul
if errorlevel 1 exit /b 0
"%DADA%\DadaESPPath.exe" > "%DADA_LOG%\esp-path.txt"
if errorlevel 1 exit /b 0
call :install > "%DADA_LOG%\install.txt" 2>&1
call :collect
exit /b 0

:install
echo Initial dada driver installation: %date% %time%
powershell.exe -NoProfile -NonInteractive -Command "$p=$env:SystemDrive+'\Dada'; $c=[System.Security.Cryptography.X509Certificates.X509Certificate2]::new($p+'\dada-test.cer'); $now=Get-Date; if ($now -lt $c.NotBefore -or $now -gt $c.NotAfter) { $prepared=(Get-Item ($p+'\install-drivers.cmd')).LastWriteTime; if ($prepared -ge $c.NotBefore -and $prepared -le $c.NotAfter) { Set-Date -Date $prepared >$null } else { exit 1 } }"
if errorlevel 1 goto install_failed
certutil -addstore -f Root "%DADA%\dada-test.cer"
if errorlevel 1 goto install_failed
certutil -addstore -f TrustedPublisher "%DADA%\dada-test.cer"
if errorlevel 1 goto install_failed
powercfg /h off
pnputil /add-driver "%DADA%\touch\dada_touch.inf" /install
if errorlevel 1 goto install_failed
for /l %%N in (1,1,15) do (
 sc query dada_touch > "%DADA_LOG%\touch-service.txt" 2>&1
 findstr /c:"RUNNING" "%DADA_LOG%\touch-service.txt" >nul
 if not errorlevel 1 goto touch_ready
 "%DADA%\DadaWlanDelay.exe"
)
echo Touch broker did not start; WLAN installation is deferred.
goto install_failed
:touch_ready
pnputil /add-driver "%DADA%\wlan\dada_wlan.inf" /install
if errorlevel 1 goto install_failed
echo DADA_INITIAL_DRIVERS_INSTALLED > "%DADA_LOG%\drivers-installed.txt"
exit /b 0
:install_failed
echo Initial driver installation needs review. > "%DADA_LOG%\driver-install-failed.txt"
exit /b 0

:collect
sc query WlanSvc > "%DADA_LOG%\wlansvc.txt" 2>&1
pnputil /enum-devices /deviceid "ACPI\DAD3910" /drivers > "%DADA_LOG%\touch-after.txt" 2>&1
pnputil /enum-devices /deviceid "ACPI\DADW7861" /drivers > "%DADA_LOG%\wlan-after.txt" 2>&1
"%DADA%\DadaWlanStatus.exe" > "%DADA_LOG%\wlan-status.json" 2>&1
rem Network service start and RPC-based diagnostics run after first logon.
"%DADA%\DadaESPPath.exe" > "%DADA_LOG%\esp-path.txt"
if errorlevel 1 exit /b 0
set /p DADA_ESP=<"%DADA_LOG%\esp-path.txt"
set "DADA_ESP_LOG=%DADA_ESP%EFI\DADA\WIN11\logs"
if not exist "%DADA_ESP_LOG%" mkdir "%DADA_ESP_LOG%"
copy "%DADA_LOG%\*" "%DADA_ESP_LOG%\" >nul
exit /b 0
