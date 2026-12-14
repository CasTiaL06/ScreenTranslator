"""Qt wrapper around the hotkey back-ends. Emits `triggered(action)` on the GUI thread."""
from __future__ import annotations

import sys

from PySide6.QtCore import QObject, Signal

from hotkey_core import (PynputBackend, RegResult, WinHotkeyBackend, parse_hotkey, validate_hotkeys)

ACTIONS = ("region", "fullscreen", "dismiss")


class HotkeyService(QObject):
    triggered = Signal(str)            # action name; queued to the GUI thread automatically

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._backend = None
        self.status: dict[str, RegResult] = {}

    def apply(self, mapping: dict[str, str]) -> dict[str, RegResult]:
        """Replace all registrations. Returns per-action success/failure (also kept in .status)."""
        self.stop()
        problems = validate_hotkeys(mapping)
        status: dict[str, RegResult] = {a: RegResult(False, p) for a, p in problems.items() if p}
        valid = {a: t for a, t in mapping.items() if not problems.get(a)}
        if valid:
            if sys.platform == "win32":
                self._backend = WinHotkeyBackend()
                status.update(self._backend.start({a: parse_hotkey(t) for a, t in valid.items()}, self.triggered.emit))
            else:
                self._backend = PynputBackend()
                status.update(self._backend.start_text(valid, self.triggered.emit))
        self.status = status
        return status

    def stop(self) -> None:
        if self._backend is not None:
            self._backend.stop()
            self._backend = None
