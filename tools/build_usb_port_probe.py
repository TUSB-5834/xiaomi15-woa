"""Build a live, read-only ARM64 USB hub probe with dedicated MinGW headers."""
import argparse,hashlib,json,struct,subprocess
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
w=Path(__file__).resolve().parent.parent
out=a.output if a.output.is_absolute() else w/a.output;out.mkdir(parents=True,exist_ok=False)
headers=w/'environment/mingw-headers/root/usr/share/mingw-w64/include'
source=w/'tools/usb_port_probe/probe.c'
commands=[]
def run(argv):
    r=subprocess.run(argv,capture_output=True,text=True);commands.append(dict(argv=argv,returncode=r.returncode,output=r.stdout+r.stderr))
    (out/'build-log.json').write_text(json.dumps(commands,indent=2)+'\n');assert r.returncode==0,r.stderr
libs=[]
for name,definition in (('kernel32',w/'tools/pe_io_probe/kernel32.def'),('cfgmgr32',w/'tools/usb_port_probe/cfgmgr32.def')):
    library=out/(name+'.lib');libs.append(str(library))
    run(['/usr/bin/llvm-dlltool-18','-m','arm64','-d',str(definition),'-l',str(library)])
obj=out/'probe.obj';exe=out/'DadaUsbPorts.exe'
run(['/usr/bin/clang-18','--target=aarch64-w64-windows-gnu','-isystem',str(headers),'-Oz','-ffreestanding','-fno-builtin',
     '-fno-stack-protector','-ffunction-sections','-fdata-sections','-Wall','-Wextra','-Werror','-c',str(source),'-o',str(obj)])
run(['/usr/bin/lld-link-18','/entry:MainCRTStartup','/subsystem:console','/nodefaultlib','/machine:arm64','/opt:ref','/opt:icf',
     '/out:'+str(exe),str(obj),*libs])
data=exe.read_bytes();pe=struct.unpack_from('<I',data,0x3c)[0]
assert data[pe:pe+4]==b'PE\0\0' and struct.unpack_from('<H',data,pe+4)[0]==0xaa64
receipt=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=w,text=True).strip(),
             source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),probe_sha256=hashlib.sha256(data).hexdigest(),
             headers={name:hashlib.sha256((headers/name).read_bytes()).hexdigest() for name in ('usbioctl.h','usbiodef.h','cfgmgr32.h')},
             package='mingw-w64-common 11.0.1-3build1',
             package_sha256=hashlib.sha256((w/'environment/mingw-headers/mingw-w64-common_11.0.1-3build1_all.deb').read_bytes()).hexdigest(),
             ioctl_policy='only GET_NODE_INFORMATION, GET_NODE_CONNECTION_INFORMATION_EX/V2; no reset/power/write IOCTL',
             ex_size=35,ex_status_offset=31,v2_size=16,device_result='not-tested')
(out/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2))
