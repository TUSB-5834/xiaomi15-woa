@echo off
setlocal
if /i not "%PROCESSOR_ARCHITECTURE%"=="ARM64" exit /b 1
if not exist "%SystemDrive%\Dada\dada-image.marker" exit /b 1
set "LOG=%SystemDrive%\Dada\logs\setup-repair3.txt"
if not exist "%SystemDrive%\Dada\logs" mkdir "%SystemDrive%\Dada\logs"
pnputil /enum-devices /deviceid "ACPI\DAD3910" > "%SystemDrive%\Dada\logs\repair-device.txt" 2>&1
findstr /l /i /c:"ACPI\DAD3910" "%SystemDrive%\Dada\logs\repair-device.txt" >nul
if errorlevel 1 exit /b 1
rem Only retry the failed first-boot installation before a user profile exists.
reg query HKLM\SYSTEM\Setup /v SystemSetupInProgress | findstr /r /c:"0x1$" >nul
if errorlevel 1 exit /b 1
reg query HKLM\SYSTEM\Setup /v SetupPhase | findstr /r /c:"0x4$" >nul
if errorlevel 1 exit /b 1
reg query "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList" > "%SystemDrive%\Dada\logs\repair-profiles.txt" 2>&1
if errorlevel 1 exit /b 1
findstr /l /i /c:"S-1-5-21-" "%SystemDrive%\Dada\logs\repair-profiles.txt" >nul
if not errorlevel 1 exit /b 1
findstr /l /c:"Could not locate saved 'MainQueueOnline'" "%SystemRoot%\Panther\setupact.log" >nul
if errorlevel 1 exit /b 1
call :repair > "%LOG%" 2>&1
if errorlevel 1 (
 type "%LOG%"
 echo Repair failed; retain the log for review.
 exit /b 1
)
type "%LOG%"
echo DADA_SETUP_FRESH_QUEUE_READY_V3
echo Now manually restart with: shutdown /r /t 0
exit /b 0

:repair
echo Repair failed first-boot queue: %date% %time%
reg query HKLM\SYSTEM\Setup
reg query HKLM\SYSTEM\Setup\Status /s
rem PrepareSetupForFirstBootPhase tests SetupInfo existence, independently of
rem WorkingDirectory. Keep the failed blackboard and spool under new names.
if exist "%SystemRoot%\Panther\SetupInfo.dada-failed-queue" exit /b 1
if exist "%SystemRoot%\Panther\SetupInfo.4d53424c4b425244.spl.dada-failed-queue" exit /b 1
if not exist "%SystemRoot%\Panther\SetupInfo" exit /b 1
if exist "%SystemRoot%\Panther\SetupInfo.4d53424c4b425244.spl" (
 ren "%SystemRoot%\Panther\SetupInfo.4d53424c4b425244.spl" "SetupInfo.4d53424c4b425244.spl.dada-failed-queue"
 if errorlevel 1 exit /b 1
)
ren "%SystemRoot%\Panther\SetupInfo" "SetupInfo.dada-failed-queue"
if errorlevel 1 exit /b 1
if exist "%SystemRoot%\Panther\SetupInfo" exit /b 1
reg add HKLM\BCD00000000\Description /v System /t REG_DWORD /d 1 /f
if errorlevel 1 exit /b 1
reg add HKLM\SYSTEM\Setup /v SetupType /t REG_DWORD /d 1 /f
if errorlevel 1 exit /b 1
reg add HKLM\SYSTEM\Setup\Status\SysprepStatus /v GeneralizationState /t REG_DWORD /d 4 /f
if errorlevel 1 exit /b 1
reg query HKLM\SYSTEM\Setup /v WorkingDirectory >nul 2>&1
if not errorlevel 1 (
 reg delete HKLM\SYSTEM\Setup /v WorkingDirectory /f
 if errorlevel 1 exit /b 1
)
reg query HKLM\SYSTEM\Setup\Status\ChildCompletion >nul 2>&1
if not errorlevel 1 (
 reg delete HKLM\SYSTEM\Setup\Status\ChildCompletion /f
 if errorlevel 1 exit /b 1
)
powercfg /h off
reg query HKLM\BCD00000000\Description /v System
reg query HKLM\SYSTEM\Setup /v SetupType
reg query HKLM\SYSTEM\Setup\Status\SysprepStatus /v GeneralizationState
if errorlevel 1 exit /b 1
if exist "%SystemRoot%\Panther\SetupInfo" exit /b 1
echo Failed blackboard retained as SetupInfo.dada-failed-queue; next boot creates a fresh queue.
exit /b 0
