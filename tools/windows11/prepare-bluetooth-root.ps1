param([switch]$WithInterrupt)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$model = Get-CimInstance Win32_ComputerSystem
if ($model.Manufacturer -ne 'Xiaomi' -or $model.Model -ne 'Xiaomi 15' -or $env:PROCESSOR_ARCHITECTURE -ne 'ARM64') {
    throw 'This resource contract is for dada only.'
}
$instance = 'ROOT\DEVGEN\DADABLUETOOTH'
Get-PnpDevice -InstanceId $instance | Out-Null
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DadaBluetoothResources {
    [StructLayout(LayoutKind.Sequential, Pack=1)] public struct MemRange {
        public ulong Align; public uint Bytes; public ulong Min, Max; public uint Flags, Reserved;
    }
    [StructLayout(LayoutKind.Sequential, Pack=1)] public struct MemResource {
        public uint Count, Type; public ulong Base, End; public uint Flags, Reserved; public MemRange Range;
    }
    [StructLayout(LayoutKind.Sequential, Pack=1)] public struct IrqRange {
        public uint Min, Max, Flags;
    }
    [StructLayout(LayoutKind.Sequential, Pack=1)] public struct IrqResource {
        public uint Count, Type, Flags, Number; public ulong Affinity; public IrqRange Range;
    }
    [DllImport("cfgmgr32.dll")] static extern uint CM_Get_First_Log_Conf(out UIntPtr log, uint dev, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Get_Next_Res_Des(out UIntPtr resource, UIntPtr previous, uint type, out uint actual, uint flags);
    [DllImport("cfgmgr32.dll", CharSet=CharSet.Unicode)] static extern uint CM_Locate_DevNodeW(out uint dev, string id, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Add_Empty_Log_Conf(out UIntPtr log, uint dev, uint priority, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Add_Res_Des(out UIntPtr resource, UIntPtr log, uint type, IntPtr data, uint size, uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Free_Log_Conf_Handle(UIntPtr log);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Free_Res_Des_Handle(UIntPtr resource);
    static void Check(uint result, string action) { if (result != 0) throw new Exception(action+" CR="+result); }
    public static string Configure(string instance, bool withInterrupt) {
        uint dev; Check(CM_Locate_DevNodeW(out dev, instance, 0), "Locate");
        UIntPtr log; uint exists=CM_Get_First_Log_Conf(out log, dev, 4);
        if (exists!=0) {
            if (exists!=14) Check(exists,"Get forced configuration");
            Check(CM_Add_Empty_Log_Conf(out log, dev, 0x3000, 4|8), "Create forced configuration");
        }
        try {
            UIntPtr found; uint actual;
            bool hasMemory=CM_Get_Next_Res_Des(out found,log,1,out actual,0)==0;
            if(hasMemory) CM_Free_Res_Des_Handle(found);
            ulong[] bases={0x00898000}; uint[] sizes={0x4000};
            for(int i=0;i<1 && !hasMemory;i++) {
                var m=new MemResource(); m.Count=1; m.Type=(uint)Marshal.SizeOf(typeof(MemRange));
                m.Base=bases[i]; m.End=bases[i]+sizes[i]-1; m.Flags=3;
                m.Range.Align=0xfffffffffffff000; m.Range.Bytes=sizes[i]; m.Range.Min=m.Base;
                m.Range.Max=m.End; m.Range.Flags=m.Flags;
                int length=Marshal.SizeOf(typeof(MemResource)); IntPtr p=Marshal.AllocHGlobal(length);
                try { Marshal.StructureToPtr(m,p,false); UIntPtr resource;
                      Check(CM_Add_Res_Des(out resource,log,1,p,(uint)length,0),"Add memory range "+i);
                      CM_Free_Res_Des_Handle(resource); }
                finally { Marshal.FreeHGlobal(p); }
            }
            if(withInterrupt) {
                bool hasIrq=CM_Get_Next_Res_Des(out found,log,4,out actual,0)==0;
                if(hasIrq) CM_Free_Res_Des_Handle(found);
                else {
                    var irq=new IrqResource(); irq.Count=1; irq.Type=12;
                    irq.Number=493; irq.Affinity=1; irq.Range.Min=493; irq.Range.Max=493;
                    int length=Marshal.SizeOf(typeof(IrqResource)); IntPtr p=Marshal.AllocHGlobal(length);
                    try { Marshal.StructureToPtr(irq,p,false); UIntPtr resource;
                          Check(CM_Add_Res_Des(out resource,log,4,p,(uint)length,0),"Add SE14 GSI 493");
                          CM_Free_Res_Des_Handle(resource); }
                    finally { Marshal.FreeHGlobal(p); }
                }
            }
        } finally { CM_Free_Log_Conf_Handle(log); }
        return "DADA_BLUETOOTH_SE14_RESOURCES_ASSIGNED";
    }
}
'@
[DadaBluetoothResources]::Configure($instance, $WithInterrupt.IsPresent)
