"""Qt-free hotkey logic: parsing, validation and the Windows RegisterHotKey backend.

The Win32 calls go through a tiny `api` object so the lifecycle (register -> message loop ->
unregister) can be unit-tested with a fake on any OS.
"""
from __future__ import annotations

import logging
import queue
import sys
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger("screen_translator.hotkeys")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_NAMED = {"esc": 0x1B, "escape": 0x1B, "return": 0x0D, "enter": 0x0D, "space": 0x20, "tab": 0x09,
          "backspace": 0x08, "del": 0x2E, "delete": 0x2E, "ins": 0x2D, "insert": 0x2D, "pgup": 0x21,
          "pgdown": 0x22, "home": 0x24, "end": 0x23, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
          "print": 0x2C, "pause": 0x13}


class HotkeyError(ValueError):
    pass


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Shift+F9' -> (modifiers, virtual-key). Raises HotkeyError when unusable."""
    parts = [p.strip() for p in (text or "").split("+") if p.strip()]
    if not parts:
        raise HotkeyError("empty shortcut")
    mods, key = 0, None
    for p in parts:
        low = p.lower()
        if low in ("ctrl", "control"): mods |= MOD_CONTROL
        elif low == "alt": mods |= MOD_ALT
        elif low == "shift": mods |= MOD_SHIFT
        elif low in ("meta", "win", "cmd"): mods |= MOD_WIN
        else:
            if key is not None:
                raise HotkeyError("more than one non-modifier key")
            key = low
    if key is None:
        raise HotkeyError("no key")
    if len(key) == 1 and key.isalpha():
        vk = ord(key.upper())
    elif len(key) == 1 and key.isdigit():
        vk = ord(key)
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif key in _NAMED:
        vk = _NAMED[key]
    else:
        raise HotkeyError(f"unsupported key '{p}'")
    is_fkey = key.startswith("f") and key[1:].isdigit()
    if mods == 0 and not is_fkey:
        raise HotkeyError("add Ctrl, Alt or Shift (a bare key would break typing)")
    return mods, vk


def validate_hotkeys(mapping: dict[str, str]) -> dict[str, str | None]:
    """action -> error text (None = fine). Detects invalid and duplicate combinations."""
    out: dict[str, str | None] = {}
    seen: dict[tuple, str] = {}
    for action, text in mapping.items():
        try:
            spec = parse_hotkey(text)
        except HotkeyError as exc:
            out[action] = str(exc)
            continue
        if spec in seen:
            out[action] = f"already used for '{seen[spec]}'"
        else:
            seen[spec] = action
            out[action] = None
    return out


@dataclass
class RegResult:
    ok: bool
    message: str = ""


class Win32Api:
    """Real implementation (Windows only)."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes
        self._ct, self._wt = ctypes, wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        self.user32.RegisterHotKey.restype = wintypes.BOOL
        self.user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        self.user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    def thread_id(self) -> int: return int(self.kernel32.GetCurrentThreadId())

    def register(self, hid: int, mods: int, vk: int) -> tuple[bool, int]:
        ok = bool(self.user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk))
        return ok, (0 if ok else self._ct.get_last_error())

    def unregister(self, hid: int) -> None: self.user32.UnregisterHotKey(None, hid)

    def get_message(self) -> tuple[int, int, int]:
        msg = self._wt.MSG()
        r = self.user32.GetMessageW(self._ct.byref(msg), None, 0, 0)
        return int(r), int(msg.message), int(msg.wParam)

    def post_quit(self, tid: int) -> None: self.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)


class WinHotkeyBackend:
    """RegisterHotKey on a dedicated thread with its own message loop (hotkeys are per-thread)."""

    def __init__(self, api=None) -> None:
        self.api = api if api is not None else Win32Api()
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ids: dict[int, str] = {}
        self._registered: list[int] = []
        self.results: dict[str, RegResult] = {}

    def start(self, bindings: dict[str, tuple[int, int]], callback: Callable[[str], None]) -> dict[str, RegResult]:
        self.stop()
        self.results = {}
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(bindings, callback, ready), daemon=True,
                                        name="hotkeys")
        self._thread.start()
        ready.wait(3.0)
        return dict(self.results)

    def _run(self, bindings, callback, ready: threading.Event) -> None:
        self._tid = self.api.thread_id()
        self._ids = {}
        self._registered = []
        try:
            for n, (action, (mods, vk)) in enumerate(bindings.items(), start=1):
                ok, err = self.api.register(n, mods, vk)
                if ok:
                    self._ids[n] = action
                    self._registered.append(n)
                    self.results[action] = RegResult(True)
                else:
                    msg = ("already used by another application" if err == ERROR_HOTKEY_ALREADY_REGISTERED
                           else f"Windows error {err}")
                    self.results[action] = RegResult(False, msg)
                    log.warning("hotkey '%s' not registered: %s", action, msg)
            ready.set()
            while True:
                code, message, wparam = self.api.get_message()
                if code <= 0:
                    break
                if message == WM_HOTKEY and wparam in self._ids:
                    try:
                        callback(self._ids[wparam])
                    except Exception:                              # never kill the loop
                        log.exception("hotkey callback failed")
        finally:
            for n in self._registered:
                self.api.unregister(n)
            self._registered = []
            ready.set()

    def stop(self) -> None:
        t = self._thread
        if t and t.is_alive():
            self.api.post_quit(self._tid)
            t.join(2.0)
        self._thread = None


class PynputBackend:
    """Used on non-Windows systems (development). Same interface, no registration feedback."""

    def __init__(self) -> None:
        self._listener = None

    @staticmethod
    def _to_pynput(text: str) -> str:
        mac = sys.platform == "darwin"
        out = []
        for part in (p.strip() for p in text.split("+") if p.strip()):
            low = part.lower()
            if low == "ctrl": out.append("<cmd>" if mac else "<ctrl>")
            elif low == "meta": out.append("<ctrl>" if mac else "<cmd>")
            elif low in ("alt", "shift"): out.append(f"<{low}>")
            elif len(low) == 1: out.append(low)
            else: out.append(f"<{ {'esc':'esc','return':'enter','pgup':'page_up','pgdown':'page_down','del':'delete','ins':'insert','print':'print_screen'}.get(low, low)}>")
        return "+".join(out)

    def start_text(self, texts: dict[str, str], callback: Callable[[str], None]) -> dict[str, RegResult]:
        self.stop()
        try:
            from pynput import keyboard
            mapping = {self._to_pynput(t): (lambda a=a: callback(a)) for a, t in texts.items()}
            self._listener = keyboard.GlobalHotKeys(mapping)
            self._listener.daemon = True
            self._listener.start()
            return {a: RegResult(True) for a in texts}
        except Exception as exc:
            return {a: RegResult(False, f"{type(exc).__name__}") for a in texts}

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None


class FakeWin32Api:
    """Test double: records calls, delivers scripted messages."""

    def __init__(self, taken: set[tuple[int, int]] | None = None) -> None:
        self.taken = taken or set()
        self.registered: dict[int, tuple[int, int]] = {}
        self.unregistered: list[int] = []
        self._q: "queue.Queue[tuple[int,int,int]]" = queue.Queue()

    def thread_id(self) -> int: return 4242

    def register(self, hid, mods, vk):
        if (mods, vk) in self.taken:
            return False, ERROR_HOTKEY_ALREADY_REGISTERED
        self.registered[hid] = (mods, vk)
        return True, 0

    def unregister(self, hid): self.unregistered.append(hid)
    def get_message(self): return self._q.get()
    def post_quit(self, tid): self._q.put((0, WM_QUIT, 0))
    def fire(self, hid): self._q.put((1, WM_HOTKEY, hid))
