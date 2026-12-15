"""Transparent result overlay and status toast."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

import winutil
from overlay_layout import LayoutResult
from overlay_paint import draw_placed


class ResultOverlay(QWidget):
    """Full-screen transparent window drawing the laid-out boxes.

    Interactive mode: click a box = copy, click elsewhere / right-click / Esc = close.
    Click-through mode: ignores the mouse and never takes focus (closed by the dismiss hotkey or auto-hide).
    """

    closed = Signal()

    def __init__(self, geometry: QRect, result: LayoutResult, cfg, previous_hwnd: int = 0, hint: str = "",
                 no_focus: bool = False) -> None:
        super().__init__()
        # no_focus: the source is a full-screen window. Activating our window would deactivate the game (an exclusive
        # full-screen game drops to the desktop), so the overlay is shown without ever taking focus. Mouse still works.
        self._no_focus = bool(no_focus)
        self._click_through = bool(cfg.click_through)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        if self._click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        if self._click_through or self._no_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if self._click_through or self._no_focus:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        else:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(geometry)

        self._cfg = cfg
        self._result: LayoutResult | None = result
        self._prev_hwnd = previous_hwnd
        self._hint = hint or ("Click a box to copy  •  right-click to close" if self._no_focus else
                              "Click a box to copy  •  Esc / right-click to close" if not self._click_through else "")
        QTimer.singleShot(4000, self._clear_hint)
        if cfg.overlay_autohide_seconds > 0:
            QTimer.singleShot(int(cfg.overlay_autohide_seconds * 1000), self.close)

    def open(self) -> None:
        self.show()
        self.raise_()
        if not (self._click_through or self._no_focus):
            self.activateWindow()
            self.setFocus()

    def _clear_hint(self) -> None:
        self._hint = ""
        self.update()

    def _all(self):
        r = self._result
        return (r.placed + r.panel) if r else []

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))                      # alpha 1 keeps empty areas clickable on Windows
        for pl in self._all():
            draw_placed(p, pl, self._cfg)
        if self._hint:
            f = QFont(); f.setPixelSize(13)
            p.setFont(f)
            w = QFontMetrics(f).horizontalAdvance(self._hint) + 28
            r = QRect((self.width() - w) // 2, 16, w, 28)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 190))
            p.drawRoundedRect(r, 8, 8)
            p.setPen(QColor(255, 255, 255))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._hint)

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            self.close()
            return
        pos = e.position().toPoint()
        for pl in reversed(self._all()):
            if pl.rect.contains_point(pos.x(), pos.y()):
                QGuiApplication.clipboard().setText(pl.text)
                self._hint = "Copied to clipboard"
                self.update()
                QTimer.singleShot(1500, self._clear_hint)
                return
        self.close()

    def wheelEvent(self, e) -> None:
        self.close()                       # the user is scrolling: the translation no longer matches the page

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close()

    def closeEvent(self, e) -> None:
        self._result = None                                              # release layout data with the window
        if not (self._click_through or self._no_focus) and self._prev_hwnd:
            QTimer.singleShot(0, lambda h=self._prev_hwnd: winutil.restore_foreground_window(h))
        self.closed.emit()
        super().closeEvent(e)


class Toast(QWidget):
    """Small non-interactive pill at the top of the screen."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._text = ""
        self._font = QFont()
        self._font.setPixelSize(14)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, geo: QRect, ms: int = 2500) -> None:
        self._text = text
        br = QFontMetrics(self._font).boundingRect(QRect(0, 0, 560, 1000), int(Qt.TextFlag.TextWordWrap), text)
        w, h = br.width() + 36, br.height() + 20
        self.setGeometry(geo.x() + (geo.width() - w) // 2, geo.y() + 40, w, h)
        self.show()
        self.raise_()
        self.update()
        self._timer.stop()
        if ms > 0:
            self._timer.start(ms)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 205))
        p.drawRoundedRect(self.rect(), 10, 10)
        p.setPen(QColor(255, 255, 255))
        p.setFont(self._font)
        p.drawText(self.rect().adjusted(18, 10, -18, -10),
                   int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self._text)
