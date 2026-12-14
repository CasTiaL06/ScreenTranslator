"""Qt helpers shared by the overlay, the selector and the settings window."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPixmap


def qimage_to_rgb(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=bpl * h)
    return buf.reshape(h, bpl)[:, : w * 3].reshape(h, w, 3).copy()


@lru_cache(maxsize=8192)
def _measure(text: str, px: int, width: int, bold: bool) -> tuple[float, float]:
    font = QFont()
    font.setPixelSize(px)
    font.setBold(bold)
    r = QFontMetrics(font).boundingRect(QRect(0, 0, max(1, width), 100000), int(Qt.TextFlag.TextWordWrap), text)
    return float(r.width()), float(r.height())


def qt_measure(text: str, px: int, max_w: float, bold: bool = False) -> tuple[float, float]:
    """Measurer for overlay_layout: same font + wrapping the overlay uses to draw."""
    return _measure(text, int(px), int(max_w), bool(bold))


def make_app_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#4c8dff"))
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(38)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "T")
    p.end()
    return QIcon(pm)
