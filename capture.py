"""Frozen-screenshot region selector."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

ACCENT = QColor(64, 156, 255)


class RegionSelector(QWidget):
    """Shows the captured screen dimmed; drag to pick an area.

    Enter / Space = whole screen, Esc / right-click = cancel.
    `selected` emits a QRect in the widget's logical coordinates.
    """

    selected = Signal(QRect)
    cancelled = Signal()

    def __init__(self, pixmap: QPixmap, geometry: QRect, no_focus: bool = False) -> None:
        super().__init__()
        self._no_focus = bool(no_focus)      # full-screen source: never take focus away from the game
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        if self._no_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setGeometry(geometry)

        self._pix = pixmap   # raw physical pixels (device pixel ratio forced to 1)
        self._sx = pixmap.width() / geometry.width()
        self._sy = pixmap.height() / geometry.height()
        self._start = None
        self._cur = None
        self._done = False

    def open(self) -> None:
        self.show()
        self.raise_()
        if not self._no_focus:
            self.activateWindow()
            self.setFocus()

    # -- helpers ------------------------------------------------------------
    def _sel(self) -> QRect | None:
        if self._start is None or self._cur is None:
            return None
        return QRect(self._start, self._cur).normalized()

    def _finish(self, rect: QRect) -> None:
        if self._done:
            return
        self._done = True
        self.hide()
        self.selected.emit(rect)
        self.close()

    def _cancel(self) -> None:
        if self._done:
            return
        self._done = True
        self.hide()
        self.cancelled.emit()
        self.close()

    # -- events -------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._pix)
        p.fillRect(self.rect(), QColor(0, 0, 0, 120))

        sel = self._sel()
        if sel and sel.width() > 0 and sel.height() > 0:
            src = QRect(int(sel.x() * self._sx), int(sel.y() * self._sy),
                        int(sel.width() * self._sx), int(sel.height() * self._sy))
            p.drawPixmap(sel, self._pix, src)          # un-dimmed selection
            p.setPen(QPen(ACCENT, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sel)

            label = f"{int(sel.width() * self._sx)} × {int(sel.height() * self._sy)}"
            p.setFont(QFont(self.font().family(), 10))
            p.setPen(QColor(255, 255, 255))
            p.fillRect(QRect(sel.x(), max(0, sel.y() - 22), 90, 20), QColor(0, 0, 0, 170))
            p.drawText(sel.x() + 6, max(14, sel.y() - 7), label)

        hint = ("Drag to select an area   •   Right-click: cancel" if self._no_focus else
                "Drag to select an area   •   Enter: whole screen   •   Esc: cancel")
        p.setFont(QFont(self.font().family(), 12))
        w = p.fontMetrics().horizontalAdvance(hint) + 32
        box = QRect((self.width() - w) // 2, 24, w, 32)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 190))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, hint)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.RightButton:
            self._cancel()
        elif e.button() == Qt.MouseButton.LeftButton:
            self._start = self._cur = e.position().toPoint()
            self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._start is not None:
            self._cur = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        sel = self._sel()
        if sel and sel.width() >= 6 and sel.height() >= 6:
            self._finish(sel)
        else:
            self._start = self._cur = None
            self.update()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._finish(self.rect())
