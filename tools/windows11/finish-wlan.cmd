@echo off
setlocal
if /i not "%PROCESSOR_ARCHITECTURE%"=="ARM64" exit /b 1
set "DADA=%SystemDrive%\Dada"
set "DADA_LOG=%DADA%\logs"
if not exist "%DADA%\dada-image.marker" exit /b 1
reg query HKLM\SYSTEM\Setup /v SystemSetupInProgress | findstr /r /c:"0x0$" >nul
if errorlevel 1 exit /b 1
pnputil /enum-devices /deviceid "ACPI\DADW7861" > "%DADA_LOG%\wlan-after-logon.txt" 2>&1
findstr /l /i /c:"ACPI\DADW7861" "%DADA_LOG%\wlan-after-logon.txt" >nul
if errorlevel 1 exit /b 1
"%DADA%\DadaESPPath.exe" > "%DADA_LOG%\esp-path.txt"
if errorlevel 1 exit /b 1
call :start_wlan > "%DADA_LOG%\wlan-first-logon.txt" 2>&1
call :collect
exit /b 0

:start_wlan
echo Start full Windows WLAN after setup: %date% %time%
"%DADA%\DadaWlanServiceStart.exe" WlanSvc
if errorlevel 1 (
 echo WLAN service start needs review.
 exit /b 1
)
netsh wlan show interfaces > "%DADA_LOG%\interfaces.private.txt" 2>&1
if errorlevel 1 exit /b 1
echo DADA_WLANSVC_RUNNING_AFTER_LOGON
exit /b 0

:collect
sc query WlanSvc > "%DADA_LOG%\wlansvc.txt" 2>&1
"%DADA%\DadaWlanStatus.exe" > "%DADA_LOG%\wlan-status.json" 2>&1
start "" /b "%DADA%\DadaWlanRuntimeProbe.exe" > "%DADA_LOG%\runtime-load.jsonl" 2>&1
wevtutil qe Microsoft-Windows-WLAN-AutoConfig/Operational /c:16 /rd:true /f:text > "%DADA_LOG%\wlansvc-events.txt" 2>&1
set /p DADA_ESP=<"%DADA_LOG%\esp-path.txt"
set "DADA_ESP_LOG=%DADA_ESP%EFI\DADA\WIN11\logs"
if not exist "%DADA_ESP_LOG%" mkdir "%DADA_ESP_LOG%"
copy "%DADA_LOG%\*" "%DADA_ESP_LOG%\" >nul
exit /b 0
