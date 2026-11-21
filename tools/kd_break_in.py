"""Send Ctrl+C only to a debugger's separately created hidden console."""
import argparse
import ctypes
from ctypes import wintypes
import time

parser = argparse.ArgumentParser()
parser.add_argument('--pid', type=int, required=True)
args = parser.parse_args()
assert args.pid > 0
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
kernel32.AttachConsole.argtypes = [wintypes.DWORD]
kernel32.AttachConsole.restype = wintypes.BOOL
kernel32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL
kernel32.GenerateConsoleCtrlEvent.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.GenerateConsoleCtrlEvent.restype = wintypes.BOOL
kernel32.FreeConsole.argtypes = []
kernel32.FreeConsole.restype = wintypes.BOOL
# Some Python launchers attach a console even with CREATE_NO_WINDOW. Detach
# only this helper before joining the dedicated target console.
kernel32.FreeConsole()
if not kernel32.AttachConsole(args.pid):
    raise ctypes.WinError(ctypes.get_last_error())
try:
    # Ignore the event in this helper. Broadcast is confined to the debugger's
    # own console; the capture process created it with CREATE_NEW_CONSOLE.
    if not kernel32.SetConsoleCtrlHandler(None, True):
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel32.GenerateConsoleCtrlEvent(0, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.15)
finally:
    kernel32.FreeConsole()
print('Ctrl+C dispatched to the dedicated hidden debugger console')
