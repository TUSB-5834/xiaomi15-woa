param([ValidateSet(0,24,30,40,60,90,120)][int]$SetHz=0)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$user=(Get-CimInstance Win32_ComputerSystem).UserName
if(!$user){throw 'Log into the Windows desktop before querying its display modes.'}
$task='DadaDisplayConsoleAudit'
$output=Join-Path $PSScriptRoot 'console-modes.json'
$script=Join-Path $PSScriptRoot 'console-audit.ps1'
$failure=Join-Path $PSScriptRoot 'console-modes-error.txt'
Remove-Item $output,$failure -ErrorAction SilentlyContinue
$text=@'
$ErrorActionPreference='Stop'
try {
    & "$PSScriptRoot\read-display-modes.ps1" -SetHz SET_HZ | Set-Content "$PSScriptRoot\console-modes.json" -Encoding UTF8
}catch { $_|Out-String|Set-Content "$PSScriptRoot\console-modes-error.txt" -Encoding UTF8 }
'@
$text.Replace('SET_HZ',[string]$SetHz)|Set-Content $script -Encoding UTF8
$action=New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings -Force|Out-Null
try {
    Start-ScheduledTask $task
    for($i=0;$i -lt 100;$i++) {
        if(Test-Path $failure){throw (Get-Content $failure -Raw)}
        if(Test-Path $output){Get-Content $output -Raw;break}
        Start-Sleep -Milliseconds 100
    }
    if(!(Test-Path $output)){throw 'Console mode query did not complete within ten seconds.'}
}finally {Unregister-ScheduledTask $task -Confirm:$false}
