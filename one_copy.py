"""How a copy of the app starts: only one per port, and never in a terminal window of its own."""
import os
import subprocess
import sys
import time

_handle = None  # Windows frees the claim when this process ends


def port():
    return int(os.environ.get('MEDIA_GRABBER_PORT') or 5000)


def claim(wait_seconds=8):
    """False when another copy keeps running. The wait covers a copy that is closing or restarting."""
    global _handle
    if os.name != 'nt':
        return True
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _handle = kernel32.CreateMutexW(None, False, f'Local\\MediaGrabber-{port()}')
    if not _handle:
        return True  # never keep the app from starting because of this check
    return kernel32.WaitForSingleObject(_handle, int(wait_seconds * 1000)) != 0x102  # WAIT_TIMEOUT


def _started_hidden():
    """True when whoever started this process asked for a hidden window, as the shortcut's script does."""
    import ctypes
    from ctypes import wintypes

    class StartupInfo(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('reserved', wintypes.LPWSTR), ('desktop', wintypes.LPWSTR), ('title', wintypes.LPWSTR),
                    ('place', wintypes.DWORD * 7), ('flags', wintypes.DWORD), ('show', wintypes.WORD), ('reserved_size', wintypes.WORD),
                    ('reserved_bytes', ctypes.c_void_p), ('handles', wintypes.HANDLE * 3)]
    info = StartupInfo()
    ctypes.WinDLL('kernel32').GetStartupInfoW(ctypes.byref(info))
    return bool(info.flags & 1) and info.show == 0  # STARTF_USESHOWWINDOW with SW_HIDE


def _own_terminal(wait_seconds):
    """True when Windows opened a terminal window just for this process. One that a person uses has a shell in it too."""
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32')
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    kernel32.GetConsoleProcessList.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    if not kernel32.GetConsoleWindow() or _started_hidden():
        return False  # no console, or one that nobody sees
    until = time.monotonic() + wait_seconds
    # The process that applied the update shares the terminal until it has ended.
    while kernel32.GetConsoleProcessList((wintypes.DWORD * 2)(), 2) != 1:
        if time.monotonic() >= until:
            return False
        time.sleep(0.05)
    return True


def leave_terminal(script, arguments, wait_seconds=2):
    """True when the app was started again without a window, so this process has to end.

    Versions up to 1.1.0 restart into a visible terminal, and it is their code that restarts after an update.
    """
    if os.name != 'nt' or os.environ.get('MEDIA_GRABBER_NO_TERMINAL'):
        return False
    if not any(item == '--no-browser' or item.startswith('--open=') for item in arguments):
        return False  # started by hand
    if not _own_terminal(wait_seconds):
        return False
    # The mark makes sure that this happens once, whatever Windows says about the new process.
    subprocess.Popen([sys.executable, script, *arguments], cwd=os.path.dirname(script),
                     env={**os.environ, 'MEDIA_GRABBER_NO_TERMINAL': '1'}, creationflags=subprocess.CREATE_NO_WINDOW)
    return True
