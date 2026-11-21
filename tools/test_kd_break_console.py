"""Verify console isolation/interrupt delivery with a benign hidden mock target."""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

workspace = Path(__file__).resolve().parent.parent
parser = argparse.ArgumentParser()
parser.add_argument('--label', default='r17')
args = parser.parse_args()
assert re.fullmatch(r'[a-z0-9-]+', args.label)
output = workspace / 'logs' / ('break-console-selftest-' + args.label)
assert not output.exists(), 'Preserve prior self-test'
output.mkdir(parents=True)
mock = output / 'mock.py'
mock.write_text("import pathlib, signal, time\n"
                "root = pathlib.Path(__file__).parent\n"
                "hit = False\n"
                "def interrupt(*args):\n    global hit\n    hit = True\n"
                "signal.signal(signal.SIGINT, interrupt)\n"
                "(root / 'ready').write_text('ready')\n"
                "while not hit:\n    time.sleep(0.05)\n"
                "(root / 'observed').write_text('Ctrl+C received')\n")
startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = subprocess.SW_HIDE
with (output / 'mock-output.txt').open('wb') as stream:
    target = subprocess.Popen([sys.executable, str(mock)], stdout=stream, stderr=stream,
                              creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup)
    try:
        deadline = time.monotonic() + 10
        while not (output / 'ready').exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert (output / 'ready').exists()
        result = subprocess.run([sys.executable, str(workspace / 'tools/kd_break_in.py'), '--pid', str(target.pid)],
                                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert target.wait(timeout=10) == 0
        assert (output / 'observed').read_text() == 'Ctrl+C received'
        (output / 'result.json').write_text(json.dumps(dict(result='passed',
          delivery='Ctrl+C observed in separately created hidden console', target_pid=target.pid), indent=2) + '\n')
        print('PASS: isolated hidden-console Ctrl+C delivery; mock target exited normally')
    finally:
        if target.poll() is None:
            target.terminate()
            target.wait(timeout=10)
