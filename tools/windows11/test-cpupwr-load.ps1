param([string]$Output = "$PSScriptRoot\cpu-load-$(Get-Date -Format yyyyMMdd-HHmmss).json")
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$initial = (& "$PSScriptRoot\read-cpupwr.ps1") | ConvertFrom-Json
if ($initial.Error -or $initial.Mode -ne 1 -or $initial.Fault -ne 0 -or
    $initial.RegisteredMask -ne 255 -or $initial.SnapshotVersion -ne 2 -or $initial.ObservationAgeMs -gt 500) {
    throw 'Require the healthy, registered, current CPU governor before a load test.'
}
Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
public static class DadaCpuShortLoad {
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentThread();
    [DllImport("kernel32.dll",SetLastError=true)] static extern UIntPtr SetThreadAffinityMask(IntPtr thread,UIntPtr mask);
    static volatile bool stop;
    static Thread[] threads=new Thread[8];
    public static long[] Counts=new long[8];
    public static string[] Errors=new string[8];
    public static void Start(uint mask) {
        stop=false;Counts=new long[8];Errors=new string[8];threads=new Thread[8];
        long deadline=Stopwatch.GetTimestamp()+4*Stopwatch.Frequency;
        for(int c=0;c<8;c++) {
            if((mask&(1u<<c))==0)continue;
            int core=c;
            threads[c]=new Thread(()=> {
                UIntPtr old=SetThreadAffinityMask(GetCurrentThread(),new UIntPtr(1ul<<core));
                if(old==UIntPtr.Zero){Errors[core]="Affinity error="+Marshal.GetLastWin32Error();return;}
                try {
                    uint value=(uint)(core+1);long count=0;
                    while(!stop && Stopwatch.GetTimestamp()<deadline) {
                        for(int i=0;i<4096;i++){value^=value<<13;value^=value>>17;value^=value<<5;}
                        count+=4096;
                    }
                    Counts[core]=count+(value&1);
                }finally{SetThreadAffinityMask(GetCurrentThread(),old);}
            });
            threads[c].IsBackground=true;threads[c].Start();
        }
    }
    public static void Stop() {
        stop=true;foreach(var thread in threads)if(thread!=null&&!thread.Join(1000))throw new Exception("Load thread failed to finish");
    }
}
'@
$samples = [Collections.Generic.List[object]]::new()
$loads = [Collections.Generic.List[object]]::new()
$aborted = $null
function Take-Sample([string]$Stage) {
    $w = [DadaCpuPowerRead]::Read()
    $domains = @(for ($d=0; $d -lt 2; $d++) {
        [ordered]@{Domain=$d;Level=$w[14+$d];Khz=$w[16+$d];RequestedLevel=[DadaCpuPowerRead]::Signed($w[18+$d]);Busy=$w[22+$d];Ceiling=$w[20+$d];CoolingBand=$w[24+$d];TemperatureDeciC=[DadaCpuPowerRead]::Signed($w[26+$d]);SensorMask=$w[28+$d]}
    })
    $entry = [ordered]@{Time=(Get-Date).ToString('o');Stage=$Stage;Fault=$w[4];Errors=$w[31];Recoveries=$w[35];ObservationAgeMs=$w[95];Domains=$domains}
    $samples.Add($entry)
    return $entry
}
try {
    foreach ($case in @(@{Name='performance-core';Mask=1}, @{Name='prime-core';Mask=64}, @{Name='all-cores';Mask=255})) {
        for ($i=0; $i -lt 8; $i++) { $null = Take-Sample 'idle'; Start-Sleep -Milliseconds 250 }
        $ready = Take-Sample 'before-load'
        if ($ready.Fault -ne 0 -or $ready.ObservationAgeMs -gt 500 -or
            @($ready.Domains | Where-Object {$_.TemperatureDeciC -ge 800 -or $_.SensorMask -eq 0}).Count) {
            $aborted='Governor not ready or temperature at least 80 C'; break
        }
        [DadaCpuShortLoad]::Start($case.Mask)
        try {
            for ($i=0; $i -lt 16; $i++) {
                $sample = Take-Sample $case.Name
                if ($sample.Fault -ne 0 -or $sample.ObservationAgeMs -gt 500 -or
                    @($sample.Domains | Where-Object {$_.TemperatureDeciC -ge 800 -or $_.SensorMask -eq 0}).Count) {
                    $aborted='Load stopped: governor fault, stale observation, or thermal guard'; break
                }
                Start-Sleep -Milliseconds 250
            }
        } finally { [DadaCpuShortLoad]::Stop() }
        $loads.Add([ordered]@{Name=$case.Name;CoreMask=$case.Mask;Counts=[DadaCpuShortLoad]::Counts;Errors=[DadaCpuShortLoad]::Errors})
        if (@([DadaCpuShortLoad]::Errors | Where-Object {$_}).Count) { $aborted='CPU affinity failed' }
        if ($aborted) { break }
    }
    # Observe recovery and downclocking after every load thread has ended.
    for ($i=0; $i -lt 24; $i++) { $null = Take-Sample 'after-load'; Start-Sleep -Milliseconds 250 }
} finally {
    [DadaCpuShortLoad]::Stop()
    [ordered]@{Initial=$initial;Aborted=$aborted;Loads=$loads.ToArray();Samples=$samples.ToArray()} |
        ConvertTo-Json -Depth 8 | Set-Content $Output -Encoding UTF8
}
Write-Output "CPU load trace saved: $Output"
