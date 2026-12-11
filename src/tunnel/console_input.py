"""Type commands into an existing console window (Windows only).

Run as a helper process: python console_input.py <pid> <command>
The helper attaches to the target console, so the calling script keeps its own console.
"""
import ctypes
import sys
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
    wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
kernel32.AttachConsole.argtypes = [wintypes.DWORD]
kernel32.WriteConsoleInputW.argtypes = [
    wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
KEY_EVENT = 0x0001
VK_RETURN = 0x0D


class KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("bKeyDown", wintypes.BOOL),
        ("wRepeatCount", wintypes.WORD),
        ("wVirtualKeyCode", wintypes.WORD),
        ("wVirtualScanCode", wintypes.WORD),
        ("uChar", wintypes.WCHAR),
        ("dwControlKeyState", wintypes.DWORD),
    ]


class _EventUnion(ctypes.Union):
    _fields_ = [("KeyEvent", KEY_EVENT_RECORD), ("_pad", ctypes.c_byte * 16)]


class INPUT_RECORD(ctypes.Structure):
    _fields_ = [("EventType", wintypes.WORD), ("Event", _EventUnion)]


def send_to_console(pid: int, command: str) -> None:
    """Type `command` followed by Enter into the console owned by process `pid`."""
    kernel32.FreeConsole()
    if not kernel32.AttachConsole(pid):
        raise ctypes.WinError(ctypes.get_last_error())
    handle = kernel32.CreateFileW(
        "CONIN$", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
        None, OPEN_EXISTING, 0, None,
    )
    if handle in (None, INVALID_HANDLE_VALUE):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        records = []
        for ch in command + "\r":
            for key_down in (True, False):
                rec = INPUT_RECORD()
                rec.EventType = KEY_EVENT
                key = rec.Event.KeyEvent
                key.bKeyDown = key_down
                key.wRepeatCount = 1
                key.uChar = ch
                key.wVirtualKeyCode = VK_RETURN if ch == "\r" else 0
                records.append(rec)
        buf = (INPUT_RECORD * len(records))(*records)
        written = wintypes.DWORD()
        if not kernel32.WriteConsoleInputW(handle, buf, len(buf), ctypes.byref(written)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(handle)
        kernel32.FreeConsole()


if __name__ == "__main__":
    send_to_console(int(sys.argv[1]), sys.argv[2])