"""Small Windows-only helpers (all are safe no-ops elsewhere)."""
from __future__ import annotations

import logging
import sys

log = logging.getLogger("screen_translator.win")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "ScreenTranslator"


def _winreg():
    if sys.platform != "win32":
        return None
    import winreg
    return winreg


def get_foreground_window() -> int:
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


def restore_foreground_window(hwnd: int, own_hwnd: int = 0) -> bool:
    """Give focus back to the window that was active before our overlay appeared (best effort;
    Windows may refuse if another app grabbed the foreground in the meantime)."""
    if sys.platform != "win32" or not hwnd or hwnd == own_hwnd:
        return False
    try:
        import ctypes
        u = ctypes.windll.user32
        if not u.IsWindow(hwnd):
            return False
        return bool(u.SetForegroundWindow(hwnd))
    except Exception:
        return False


def startup_command(exe: str, minimized: bool = True) -> str:
    return f'"{exe}"' + (" --minimized" if minimized else "")


def is_start_with_windows(reg=None) -> bool:
    reg = reg or _winreg()
    if reg is None:
        return False
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_READ) as k:
            reg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


def set_start_with_windows(enabled: bool, exe: str = "", reg=None) -> bool:
    reg = reg or _winreg()
    if reg is None:
        return False
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as k:
            if enabled:
                reg.SetValueEx(k, RUN_NAME, 0, reg.REG_SZ, startup_command(exe or sys.executable))
            else:
                try:
                    reg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        log.warning("autostart change failed: %s", type(exc).__name__)
        return False


# ---------------------------------------------------------------------------------------------------
# Source-window tracking (v0.2.1). Plain polling of the foreground window: no hooks, no injection.
# ---------------------------------------------------------------------------------------------------
import os


def rect_covers_monitor(win: tuple, mon: tuple, tol: int = 2) -> bool:
    """(left, top, right, bottom) tuples. A window that spans its whole monitor is treated as full screen."""
    return all(abs(a - b) <= tol for a, b in zip(win, mon))


def foreground_changed(source: int, foreground: int, foreground_is_own: bool) -> bool:
    """Pure decision used by the overlay watcher: did the user move to ANOTHER application?
    Our own windows (overlay, selector, settings) and a momentarily empty foreground never count."""
    if not source or not foreground or foreground_is_own:
        return False
    return foreground != source


def get_window_pid(hwnd: int) -> int:
    if sys.platform != "win32" or not hwnd:
        return 0
    try:
        import ctypes
        from ctypes import wintypes
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def is_own_window(hwnd: int) -> bool:
    pid = get_window_pid(hwnd)
    return bool(pid) and pid == os.getpid()


def window_state(hwnd: int) -> str:
    """'ok' | 'gone' | 'minimized' (always 'ok' where it cannot be determined)."""
    if sys.platform != "win32" or not hwnd:
        return "ok"
    try:
        import ctypes
        u = ctypes.windll.user32
        if not u.IsWindow(hwnd):
            return "gone"
        if u.IsIconic(hwnd):
            return "minimized"
    except Exception:
        pass
    return "ok"


def is_fullscreen_window(hwnd: int) -> bool:
    """True if `hwnd` covers its whole monitor (games in fullscreen / borderless mode). The shell desktop is excluded.
    Only reads window geometry - nothing is injected into or hooked from the other process."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]
        u = ctypes.windll.user32
        u.MonitorFromWindow.restype = wintypes.HANDLE
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(wintypes.HWND(hwnd), cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return False
        r = wintypes.RECT()
        if not u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
            return False
        mon = u.MonitorFromWindow(wintypes.HWND(hwnd), 2)        # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not u.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return False
        m = mi.rcMonitor
        return rect_covers_monitor((r.left, r.top, r.right, r.bottom), (m.left, m.top, m.right, m.bottom))
    except Exception:
        return False
