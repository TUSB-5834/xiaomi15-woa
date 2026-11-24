param([Parameter(Mandatory=$true)][string]$RecordPath)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$model=Get-CimInstance Win32_ComputerSystem
if($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15'){throw 'Power-key policy is for this dada test only.'}
if(Test-Path -LiteralPath $RecordPath){throw 'Use an unused policy record path.'}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaPowerKeyPolicy {
    [DllImport("powrprof.dll")] static extern uint PowerGetActiveScheme(IntPtr root,out IntPtr scheme);
    [DllImport("powrprof.dll")] static extern uint PowerReadACValueIndex(IntPtr root,ref Guid scheme,ref Guid group,ref Guid setting,out uint value);
    [DllImport("powrprof.dll")] static extern uint PowerReadDCValueIndex(IntPtr root,ref Guid scheme,ref Guid group,ref Guid setting,out uint value);
    [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr memory);
    public static uint[] Read(out Guid scheme) {
        IntPtr p; uint error=PowerGetActiveScheme(IntPtr.Zero,out p);
        if(error!=0)throw new Exception("Active scheme error="+error);
        try {scheme=(Guid)Marshal.PtrToStructure(p,typeof(Guid));} finally {LocalFree(p);}
        Guid group=new Guid("4f971e89-eebd-4455-a8de-9e59040e7347");
        Guid setting=new Guid("7648efa3-dd9c-4e3e-b566-50f929386280");
        uint ac,dc;
        error=PowerReadACValueIndex(IntPtr.Zero,ref scheme,ref group,ref setting,out ac);
        if(error!=0)throw new Exception("Read AC error="+error);
        error=PowerReadDCValueIndex(IntPtr.Zero,ref scheme,ref group,ref setting,out dc);
        if(error!=0)throw new Exception("Read DC error="+error);
        return new uint[]{ac,dc};
    }
}
'@
$scheme=[Guid]::Empty
$before=[DadaPowerKeyPolicy]::Read([ref]$scheme)
[ordered]@{Time=(Get-Date).ToString('o');Scheme=$scheme.ToString();BeforeAC=$before[0];BeforeDC=$before[1];RequestedAC=4;RequestedDC=4}|ConvertTo-Json|Set-Content -LiteralPath $RecordPath -Encoding UTF8
& powercfg.exe /setacvalueindex $scheme.ToString() SUB_BUTTONS PBUTTONACTION 4
if($LASTEXITCODE -ne 0){throw "Set AC failed: $LASTEXITCODE"}
& powercfg.exe /setdcvalueindex $scheme.ToString() SUB_BUTTONS PBUTTONACTION 4
if($LASTEXITCODE -ne 0){throw "Set DC failed: $LASTEXITCODE"}
& powercfg.exe /setactive $scheme.ToString()
if($LASTEXITCODE -ne 0){throw "Apply scheme failed: $LASTEXITCODE"}
$after=[DadaPowerKeyPolicy]::Read([ref]$scheme)
if($after[0] -ne 4 -or $after[1] -ne 4){throw 'Power-key policy verification failed.'}
[ordered]@{Scheme=$scheme.ToString();BeforeAC=$before[0];BeforeDC=$before[1];AfterAC=$after[0];AfterDC=$after[1]}|ConvertTo-Json
