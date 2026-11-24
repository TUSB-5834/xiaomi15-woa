$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$null=& "$PSScriptRoot\read-display-probe.ps1"
$samples=@()
for($i=0;$i -lt 21;$i++) {
    $w=[DadaDisplayProbeRead]::Read()
    if($w[3] -ne 0){throw ('Display observer status 0x{0:x8}'-f $w[3])}
    $samples += [ordered]@{Ticks=([uint64]$w[6]*4294967296+[uint64]$w[5]);Frame=$w[99];Line=$w[106];DsiStatus=$w[21]}
    if($i -lt 20){Start-Sleep -Milliseconds 100}
}
$seconds=($samples[-1].Ticks-$samples[0].Ticks)/10000000.0
$frames=([uint64]$samples[-1].Frame+4294967296-[uint64]$samples[0].Frame)%4294967296
[ordered]@{Time=(Get-Date).ToString('o');Seconds=$seconds;Frames=$frames;HardwareHz=$frames/$seconds;Samples=$samples}|ConvertTo-Json -Depth 5
