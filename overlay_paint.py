"""Drawing of placed translation boxes. Shared by the real overlay and the settings preview."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from colorsample import readable_on
from overlay_layout import Placed
from qt_utils import qt_measure

PAD = 4
_FLAGS = {
    "left": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
    "center": Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
    "right": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
}


def theme_colors(cfg) -> tuple[tuple, tuple]:
    if cfg.overlay_theme == "light":
        return (250, 250, 250), (20, 20, 24)
    if cfg.overlay_theme == "custom":
        c = QColor(cfg.overlay_bg_color)
        bg = (c.red(), c.green(), c.blue())
        return bg, readable_on(bg)
    return (24, 26, 32), (245, 245, 245)


def _font(px: int, bold: bool) -> QFont:
    f = QFont()
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def draw_placed(p: QPainter, pl: Placed, cfg, highlight: bool = False) -> None:
    r = QRect(int(pl.rect.x), int(pl.rect.y), int(round(pl.rect.w)), int(round(pl.rect.h)))
    patch = pl.covers_original and pl.placement == "replace" and cfg.overlay_mode == "replace" and pl.bg is not None
    if patch:
        bg, fg = pl.bg, (pl.fg or readable_on(pl.bg))
        alpha, radius, border = 255, (0 if pl.flat else 3), False       # opaque: the original must not show through
    else:
        bg, fg = theme_colors(cfg)
        alpha = 245 if pl.placement == "panel" else int(255 * cfg.overlay_opacity / 100)
        radius, border = int(cfg.overlay_radius), True

    p.setPen(QPen(QColor(255, 255, 255, 60), 1) if border else Qt.PenStyle.NoPen)
    p.setBrush(QColor(bg[0], bg[1], bg[2], alpha))
    p.drawRoundedRect(r, radius, radius) if radius else p.drawRect(r)
    if highlight:
        p.setPen(QPen(QColor(76, 141, 255), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)

    inner = r.adjusted(PAD, PAD, -PAD, -PAD)
    flags = _FLAGS.get(pl.align, _FLAGS["left"])
    if pl.sub_px and pl.orig_text:                                        # bilingual: dim original on top
        _, h1 = qt_measure(pl.orig_text, pl.sub_px, inner.width(), False)
        p.setFont(_font(pl.sub_px, False))
        p.setPen(QColor(fg[0], fg[1], fg[2], 150))
        p.drawText(QRect(inner.x(), inner.y(), inner.width(), int(h1)), flags, pl.orig_text)
        body = QRect(inner.x(), inner.y() + int(h1) + 2, inner.width(), max(1, inner.height() - int(h1) - 2))
    else:
        body = inner
    p.setFont(_font(pl.font_px, pl.bold))
    p.setPen(QColor(fg[0], fg[1], fg[2]))
    p.drawText(body, flags, pl.text)
