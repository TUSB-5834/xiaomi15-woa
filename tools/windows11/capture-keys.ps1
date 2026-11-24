param([int]$Seconds=45,[Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$source=Get-Content "$PSScriptRoot\read-keys.ps1" -Raw
$match=[regex]::Match($source,"(?s)@'\r?\n(.*?)\r?\n'@")
Add-Type -TypeDefinition $match.Groups[1].Value
$names='Size','Version','Status','Online','InputMask','Raw','Stable','Armed','PonStatus','GpioStatus','PonSubtype','GpioType','GpioSubtype','GpioMode','GpioEnable','GpioPull','GpioVin','PonApid','GpioApid','SpmiVersion','Samples','Failures','TotalFailures','PressPower','PressUp','PressDown','ReleasePower','ReleaseUp','ReleaseDown','Repeats','ReportsSent','QueueDepth'
$events=[Collections.Generic.List[object]]::new()
$clock=[Diagnostics.Stopwatch]::StartNew()
$last=''
do {
    $bytes=[DadaKeysRead]::Read($false,0)
    $snapshot=[ordered]@{}
    for($i=0;$i -lt $names.Count;$i++){$snapshot[$names[$i]]=[BitConverter]::ToUInt32($bytes,$i*4)}
    $signature=@($snapshot.Raw,$snapshot.Stable,$snapshot.InputMask,$snapshot.Status,$snapshot.TotalFailures,$snapshot.PressPower,$snapshot.PressUp,$snapshot.PressDown,$snapshot.ReleasePower,$snapshot.ReleaseUp,$snapshot.ReleaseDown,$snapshot.Repeats,$snapshot.ReportsSent,$snapshot.QueueDepth)-join ','
    if($signature -ne $last){$events.Add([ordered]@{Milliseconds=$clock.ElapsedMilliseconds;Snapshot=$snapshot});$last=$signature}
    Start-Sleep -Milliseconds 50
} while($clock.Elapsed.TotalSeconds -lt $Seconds)
[ordered]@{DurationSeconds=$Seconds;Events=@($events.ToArray())}|ConvertTo-Json -Depth 6|Set-Content -LiteralPath $OutputPath -Encoding UTF8
$snapshot|ConvertTo-Json -Depth 4
