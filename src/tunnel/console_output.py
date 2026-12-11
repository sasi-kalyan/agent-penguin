"""Read the text shown in a console window (Windows only).

Run as a helper process: python console_output.py <pid>
The helper prints the console's screen buffer as UTF-8 to stdout.
"""
import ctypes
import sys
from ctypes import wintypes


class COORD(ctypes.Structure):
    _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", wintypes.SHORT), ("Top", wintypes.SHORT),
                ("Right", wintypes.SHORT), ("Bottom", wintypes.SHORT)]


class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD), ("wAttributes", wintypes.WORD),
                ("srWindow", SMALL_RECT), ("dwMaximumWindowSize", COORD)]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
    wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
kernel32.AttachConsole.argtypes = [wintypes.DWORD]
kernel32.GetConsoleScreenBufferInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(CONSOLE_SCREEN_BUFFER_INFO)]
kernel32.ReadConsoleOutputCharacterW.argtypes = [
    wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, COORD, ctypes.POINTER(wintypes.DWORD),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


def read_console(pid: int) -> str:
    """Return the text currently in the console owned by process `pid`."""
    kernel32.FreeConsole()
    if not kernel32.AttachConsole(pid):
        raise ctypes.WinError(ctypes.get_last_error())
    handle = kernel32.CreateFileW(
        "CONOUT$", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
        None, OPEN_EXISTING, 0, None,
    )
    if handle in (None, INVALID_HANDLE_VALUE):
        error = ctypes.get_last_error()
        kernel32.FreeConsole()
        raise ctypes.WinError(error)
    try:
        info = CONSOLE_SCREEN_BUFFER_INFO()
        if not kernel32.GetConsoleScreenBufferInfo(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        width = info.dwSize.X
        lines = []
        # Rows below the cursor are empty, so stop there.
        for y in range(info.dwCursorPosition.Y + 1):
            buf = ctypes.create_unicode_buffer(width + 1)
            read = wintypes.DWORD()
            kernel32.ReadConsoleOutputCharacterW(handle, buf, width, COORD(0, y), ctypes.byref(read))
            lines.append(buf.value[:read.value].rstrip())
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines)
    finally:
        kernel32.CloseHandle(handle)
        kernel32.FreeConsole()


if __name__ == "__main__":
    sys.stdout.buffer.write(read_console(int(sys.argv[1])).encode("utf-8"))
