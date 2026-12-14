"""Reusable widgets: cards, toggle switch, hotkey recorder, status pill, icons, background tasks."""
from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel,
                               QPushButton, QSlider, QVBoxLayout, QWidget)

from ui import theme


# ---- icons (drawn, no image assets) ---------------------------------------------------------------
def nav_icon(name: str, color_hex: str, size: int = 20) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color_hex), 1.6)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = size
    if name == "overview":
        for x, y in ((3, 3), (11, 3), (3, 11), (11, 11)):
            p.drawRoundedRect(x, y, 6, 6, 1.5, 1.5)
    elif name == "translation":
        p.drawRoundedRect(2, 3, 10, 9, 2, 2)
        p.drawRoundedRect(8, 8, 10, 9, 2, 2)
    elif name == "recognition":
        for (x1, y1, x2, y2) in ((2, 2, 7, 2), (2, 2, 2, 7), (13, 2, 18, 2), (18, 2, 18, 7),
                                 (2, 18, 7, 18), (2, 13, 2, 18), (13, 18, 18, 18), (18, 13, 18, 18)):
            p.drawLine(x1, y1, x2, y2)
        p.drawLine(5, 10, 15, 10)
    elif name == "overlay":
        p.drawRoundedRect(2, 2, 12, 12, 2, 2)
        p.drawRoundedRect(6, 6, 12, 12, 2, 2)
    elif name == "shortcuts":
        p.drawRoundedRect(1, 5, 18, 11, 2, 2)
        for x in (4, 8, 12):
            p.drawLine(x, 9, x + 1, 9)
        p.drawLine(5, 13, 15, 13)
    elif name == "general":
        for y, kx in ((5, 7), (10, 13), (15, 5)):
            p.drawLine(2, y, 18, y)
            p.setBrush(QColor(color_hex))
            p.drawEllipse(QPoint(kx, y), 2, 2)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif name == "diagnostics":
        pts = [(1, 10), (5, 10), (7, 4), (11, 16), (13, 10), (19, 10)]
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a[0], a[1], b[0], b[1])
    p.end()
    return QIcon(pm)


# ---- containers ------------------------------------------------------------------------------------
class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = "") -> None:
        super().__init__()
        self.setObjectName("Card")
        self._v = QVBoxLayout(self)
        self._v.setContentsMargins(18, 16, 18, 16)
        self._v.setSpacing(10)
        if title:
            t = QLabel(title); t.setObjectName("CardTitle")
            self._v.addWidget(t)
        if subtitle:
            s = QLabel(subtitle); s.setObjectName("Muted"); s.setWordWrap(True)
            self._v.addWidget(s)
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(16)
        self._grid.setVerticalSpacing(10)
        self._grid.setColumnStretch(1, 1)
        self._v.addLayout(self._grid)
        self._row = 0

    def row(self, label: str, widget: QWidget, hint: str = "") -> QWidget:
        lab = QLabel(label)
        lab.setMinimumWidth(150)
        self._grid.addWidget(lab, self._row, 0, Qt.AlignmentFlag.AlignTop)
        box = QVBoxLayout(); box.setSpacing(3); box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(widget)
        if hint:
            h = QLabel(hint); h.setObjectName("Muted"); h.setWordWrap(True)
            box.addWidget(h)
        holder = QWidget(); holder.setLayout(box)
        self._grid.addWidget(holder, self._row, 1)
        self._row += 1
        return holder

    def full(self, widget: QWidget) -> None:
        self._grid.addWidget(widget, self._row, 0, 1, 2)
        self._row += 1


class StatusPill(QLabel):
    def __init__(self, text: str = "", kind: str = "muted") -> None:
        super().__init__(text)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_state(text, kind)

    def set_state(self, text: str, kind: str) -> None:
        col = theme.color(kind if kind in ("ok", "warn", "bad", "accent", "muted") else "muted")
        self.setText(text)
        self.setStyleSheet(f"QLabel {{ color: {col}; border: 1px solid {col}; border-radius: 9px; padding: 2px 10px; background: transparent; }}")


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(40, 22)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        track = QColor(theme.color("accent") if on else theme.color("border"))
        if not self.isEnabled():
            track.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(self.rect(), 11, 11)
        p.setBrush(QColor("#ffffff"))
        x = 20 if on else 2
        p.drawEllipse(QRect(x, 2, 18, 18))


class SliderRow(QWidget):
    valueChanged = Signal(int)

    def __init__(self, lo: int, hi: int, value: int, suffix: str = "") -> None:
        super().__init__()
        self._suffix = suffix
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi); self.slider.setValue(value)
        self.label = QLabel(f"{value}{suffix}"); self.label.setMinimumWidth(48)
        self.label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.slider, 1); lay.addWidget(self.label)
        self.slider.valueChanged.connect(self._changed)

    def _changed(self, v: int) -> None:
        self.label.setText(f"{v}{self._suffix}")
        self.valueChanged.emit(v)

    def value(self) -> int: return self.slider.value()
    def setValue(self, v: int) -> None: self.slider.setValue(v)


class HotkeyEdit(QWidget):
    """Records a key combination (click, then press the keys). Shows the registration status."""
    changed = Signal()

    def __init__(self, value: str = "") -> None:
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(3)
        top = QHBoxLayout(); top.setContentsMargins(0, 0, 0, 0)
        self.edit = QKeySequenceEdit(QKeySequence(value))
        if hasattr(self.edit, "setMaximumSequenceLength"):
            self.edit.setMaximumSequenceLength(1)
        self.clear_btn = QPushButton("Clear")
        top.addWidget(self.edit, 1); top.addWidget(self.clear_btn)
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        lay.addLayout(top); lay.addWidget(self.status)
        self.edit.keySequenceChanged.connect(lambda *_: self.changed.emit())
        self.clear_btn.clicked.connect(self._clear)

    def _clear(self) -> None:
        self.edit.clear()
        self.changed.emit()

    def value(self) -> str:
        text = self.edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return text.split(",")[0].strip()

    def set_value(self, text: str) -> None:
        self.edit.setKeySequence(QKeySequence(text))

    def set_status(self, ok: bool | None, message: str = "") -> None:
        if ok is None:
            self.status.setText(""); return
        col = theme.color("ok" if ok else "bad")
        self.status.setStyleSheet(f"color: {col};")
        self.status.setText(("Active" if ok and not message else message) if ok else f"Not active: {message}")


# ---- background tasks (network calls must never block the UI thread) ---------------------------------
class BackgroundTask(QObject):
    finished_ok = Signal(object)
    failed = Signal(object)

    def __init__(self, fn: Callable[[], object], parent=None) -> None:
        super().__init__(parent)
        self._fn = fn

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="settings-task").start()

    def _run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:                          # delivered to the GUI thread as an object
            self.failed.emit(exc)
        else:
            self.finished_ok.emit(result)
