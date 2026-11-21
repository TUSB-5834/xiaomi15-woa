"""Compile the actual firmware predicate and test it against a selected kernel."""
import argparse, json, subprocess
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('--kernel',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
a=p.parse_args(); w=Path(__file__).resolve().parent.parent
out=a.output if a.output.is_absolute() else w/a.output; out.mkdir(parents=True,exist_ok=False)
kernel=a.kernel if a.kernel.is_absolute() else w/a.kernel
source=w/'sources/uefi-sm8750-woa/Platforms/Xiaomi/dadaPkg/Tests/AmuMatchTest.c'
exe=out/'amu-match-test'; records=[]
for argv in (['cc','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',str(source),'-o',str(exe)], [str(exe),str(kernel)]):
    r=subprocess.run(argv,capture_output=True,text=True)
    records.append(dict(argv=argv,returncode=r.returncode,output=r.stdout+r.stderr))
    (out/'test.json').write_text(json.dumps(records,indent=2)+'\n')
    assert r.returncode==0,r.stdout+r.stderr
print(records[-1]['output'])
