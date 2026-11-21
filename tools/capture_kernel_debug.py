"""Run the portable Microsoft KD listener with private output and a bounded lifetime."""
import argparse
import datetime
import json
import re
import subprocess
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--seconds', type=int, default=180)
parser.add_argument('--experiment', default='EXP-20261120-R8')
parser.add_argument('--candidate', default='r8')
parser.add_argument('--initial-commands', type=Path)
parser.add_argument('--break-console', action='store_true', help='Use a separate hidden console that supports an audited Ctrl+C break-in')
parser.add_argument('--initial-break', action='store_true', help='Request the Microsoft KD initial breakpoint')
args = parser.parse_args()
assert 30 <= args.seconds <= 600
assert re.fullmatch(r'EXP-\d{8}-R\d+', args.experiment)
assert re.fullmatch(r'r\d+', args.candidate)
workspace = Path(__file__).resolve().parent.parent
connection = json.loads((workspace / 'artifacts' / ('dada-kernel-debug-' + args.candidate) / 'connection.private.json').read_text())
assert connection['port'] == 50005 and re.fullmatch(r'[a-z0-9]+(?:\.[a-z0-9]+){3}', connection['key'])
kd = workspace / 'environment/windbg/portable-x64/amd64/kd.exe'
log_dir = workspace / 'logs' / args.experiment / 'debugger'
log_dir.mkdir(parents=True, exist_ok=True)
output = log_dir / 'output.private.txt'
initial = args.initial_commands.read_text(encoding='ascii').strip() if args.initial_commands else '.echo DADA_R8_KD_COMMANDS; vertarget; r; kv'
if output.exists():
    raise SystemExit('Preserve prior debugger output')
with output.open('wb') as stream:
    startup = None
    flags = subprocess.CREATE_NO_WINDOW
    if args.break_console:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        flags = subprocess.CREATE_NEW_CONSOLE
    process = subprocess.Popen([str(kd)] + (['-b'] if args.initial_break else []) + ['-y', 'srv*' + str(workspace / 'environment/windbg/symbols') + '*https://msdl.microsoft.com/download/symbols',
                                '-k', 'net:port=50005,key=' + connection['key'],
                                '-c', initial],
                               stdin=subprocess.PIPE, stdout=stream, stderr=subprocess.STDOUT,
                               creationflags=flags, startupinfo=startup)
    receipt = dict(pid=process.pid, started=datetime.datetime.now().astimezone().isoformat(),
                   port=50005, seconds=args.seconds, output=str(output), connection='pending',
                   dedicated_hidden_console=args.break_console, initial_break=args.initial_break)
    (log_dir / 'listener.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print('Microsoft KD listener started; PID=' + str(process.pid), flush=True)
    deadline = time.monotonic() + args.seconds
    connected = False
    try:
        while process.poll() is None and time.monotonic() < deadline:
            data = output.read_bytes().decode(errors='replace')
            if not connected and re.search(r'Connected to (?:Windows|target)|^DADA_R8_KD_COMMANDS\s*$', data, re.MULTILINE):
                connected = True
                receipt['connection'] = 'connection output observed; inspect captured stack'
                print('KD connection output observed; registers and stack requested', flush=True)
                (log_dir / 'listener.json').write_text(json.dumps(receipt, indent=2) + '\n')
            if (log_dir / 'continue').exists():
                process.stdin.write(b'g\n')
                process.stdin.flush()
                (log_dir / 'continue').unlink()
            if (log_dir / 'break').exists():
                if not args.break_console:
                    raise RuntimeError('Break request requires the dedicated hidden console option')
                result = subprocess.run([sys.executable, str(workspace / 'tools/kd_break_in.py'), '--pid', str(process.pid)],
                                        capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
                receipt['last_break'] = dict(time=datetime.datetime.now().astimezone().isoformat(),
                                            returncode=result.returncode,
                                            output=(result.stdout + result.stderr).decode(errors='replace'))
                (log_dir / 'listener.json').write_text(json.dumps(receipt, indent=2) + '\n')
                (log_dir / 'break').rename(log_dir / ('break-' + str(time.time_ns()) + '.sent'))
                if result.returncode:
                    raise RuntimeError('Dedicated debugger console break-in failed; see listener receipt')
            for command_file in sorted(log_dir.glob('command-*.txt')):
                if not re.fullmatch(r'command-\d+\.txt', command_file.name):
                    continue
                command = command_file.read_text(encoding='ascii').strip()
                process.stdin.write((command + '\n').encode('ascii'))
                process.stdin.flush()
                command_file.rename(command_file.with_suffix('.sent'))
            if (log_dir / 'stop').exists():
                break
            time.sleep(1)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        receipt['ended'] = datetime.datetime.now().astimezone().isoformat()
        receipt['returncode'] = process.returncode
        receipt['connection'] = 'observed; review raw output' if connected else 'not-established'
        (log_dir / 'listener.json').write_text(json.dumps(receipt, indent=2) + '\n')
        print('KD capture finished; connection=' + receipt['connection'], flush=True)
