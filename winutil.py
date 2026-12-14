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
