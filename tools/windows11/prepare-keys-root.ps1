$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This resource contract is for dada only.'
}
$instance = 'ROOT\DEVGEN\DADAKEYS'
Get-PnpDevice -InstanceId $instance | Out-Null
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaKeyResources {
    [StructLayout(LayoutKind.Sequential, Pack=1)] public struct MemRange {
        public ulong Align; public uint Bytes; public ulong Min, Max; public uint Flags, Reserved;
    }
    [StructLayout(LayoutKind.Sequential, Pack=1)] public struct MemResource {
        public uint Count, Type; public ulong Base, End; public uint Flags, Reserved; public MemRange Range;
    }
    [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)] static extern uint CM_Locate_DevNodeW(out uint dev, string id, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Add_Empty_Log_Conf(out UIntPtr log, uint dev, uint priority, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Add_Res_Des(out UIntPtr resource, UIntPtr log, uint type, IntPtr data, uint size, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Free_Log_Conf_Handle(UIntPtr log);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Free_Res_Des_Handle(UIntPtr resource);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Get_First_Log_Conf(out UIntPtr log, uint dev, uint flags);
    static void Check(uint result, string action) { if (result != 0) throw new Exception(action+" CR="+result); }
    public static string Configure(string instance) {
        uint dev; Check(CM_Locate_DevNodeW(out dev, instance, 0), "Locate");
        UIntPtr log; uint exists=CM_Get_First_Log_Conf(out log, dev, 4);
        if (exists==0) { CM_Free_Log_Conf_Handle(log); return "Existing forced configuration retained"; }
        if (exists!=14) Check(exists,"Get forced configuration");
        Check(CM_Add_Empty_Log_Conf(out log, dev, 0x3000, 4|8), "Create forced configuration");
        try {
            ulong[] bases={0x0c400000,0x0c42d000,0x0c440000}; uint[] sizes={0x3000,0x4000,0x80000};
            for(int i=0;i<3;i++) {
                var m=new MemResource(); m.Count=1; m.Type=(uint)Marshal.SizeOf(typeof(MemRange));
                m.Base=bases[i]; m.End=bases[i]+sizes[i]-1; m.Flags=(uint)(i==2?3:2);
                m.Range.Align=0xfffffffffffff000; m.Range.Bytes=sizes[i]; m.Range.Min=m.Base;
                m.Range.Max=m.End; m.Range.Flags=m.Flags;
                int length=Marshal.SizeOf(typeof(MemResource)); IntPtr p=Marshal.AllocHGlobal(length);
                try { Marshal.StructureToPtr(m,p,false); UIntPtr resource;
                      Check(CM_Add_Res_Des(out resource,log,1,p,(uint)length,0),"Add memory range "+i);
                      CM_Free_Res_Des_Handle(resource); }
                finally { Marshal.FreeHGlobal(p); }
            }
        } finally { CM_Free_Log_Conf_Handle(log); }
        return "DADA_KEYS_READ_ONLY_SPMI_OBSERVERS_ASSIGNED";
    }
}
'@
[DadaKeyResources]::Configure($instance)
