"""Heuristic background / text colour estimation from the captured pixels (numpy only).

This is NOT inpainting. It estimates a flat background colour around a text box and the text
colour inside it, and reports whether the background is simple enough to paint over invisibly.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

Color = tuple[int, int, int]


@dataclass(frozen=True)
class Style:
    bg: Color
    fg: Color
    flat: bool            # True: bg is uniform enough to paint an invisible patch
    bold: bool
    complexity: float     # mean channel std-dev of the ring around the box (0-255 scale)


def rel_luminance(c: Color) -> float:
    def f(v: float) -> float:
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (f(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: Color, b: Color) -> float:
    la, lb = rel_luminance(a), rel_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def readable_on(bg: Color) -> Color:
    return (20, 20, 24) if rel_luminance(bg) > 0.45 else (245, 245, 245)


def _ring(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, t: int) -> np.ndarray:
    h, w = img.shape[:2]
    parts = []
    if y0 - t >= 0: parts.append(img[y0 - t:y0, max(0, x0 - t):min(w, x1 + t)].reshape(-1, 3))
    if y1 + t <= h: parts.append(img[y1:y1 + t, max(0, x0 - t):min(w, x1 + t)].reshape(-1, 3))
    if x0 - t >= 0: parts.append(img[y0:y1, x0 - t:x0].reshape(-1, 3))
    if x1 + t <= w: parts.append(img[y0:y1, x1:x1 + t].reshape(-1, 3))
    if not parts:                                  # box touches every image edge: use the inner border
        parts.append(img[y0:y1, x0:min(x1, x0 + t)].reshape(-1, 3))
    return np.concatenate(parts, axis=0)


def sample_style(img: np.ndarray, box: tuple[float, float, float, float], ring: int = 3,
                 flat_threshold: float = 16.0) -> Style:
    """`img` is an RGB uint8 array, `box` = (x, y, w, h) in the same pixel space."""
    h, w = img.shape[:2]
    x0 = int(max(0, min(w - 1, round(box[0]))))
    y0 = int(max(0, min(h - 1, round(box[1]))))
    x1 = int(max(x0 + 1, min(w, round(box[0] + box[2]))))
    y1 = int(max(y0 + 1, min(h, round(box[1] + box[3]))))

    ring_px = _ring(img, x0, y0, x1, y1, ring).astype(np.float32)
    bg_med = np.median(ring_px, axis=0)
    bg: Color = tuple(int(v) for v in bg_med)               # type: ignore[assignment]
    complexity = float(ring_px.std(axis=0).mean()) if len(ring_px) > 1 else 0.0
    flat = complexity <= flat_threshold

    inner = img[y0:y1, x0:x1].reshape(-1, 3).astype(np.float32)
    if len(inner) > 6000:                                    # sub-sample, keeps this O(1) for big boxes
        inner = inner[:: len(inner) // 6000]
    dist = np.abs(inner - bg_med).sum(axis=1)
    fg: Color
    bold = False
    if len(dist) and dist.max() > 60:
        cut = np.percentile(dist, 85)
        sel = inner[dist >= max(cut, 60)]
        fg = tuple(int(v) for v in np.median(sel, axis=0)) if len(sel) else readable_on(bg)   # type: ignore[assignment]
        bold = float((dist > 120).mean()) > 0.30
    else:
        fg = readable_on(bg)
    if contrast_ratio(fg, bg) < 3.0:
        fg = readable_on(bg)
    return Style(bg=bg, fg=fg, flat=flat, bold=bold, complexity=round(complexity, 2))


def fallback_box_colors(style: Style) -> tuple[Color, Color]:
    """Opaque box colours for complex backgrounds: light or dark panel chosen from the local brightness."""
    if rel_luminance(style.bg) > 0.45:
        return (246, 246, 248), (20, 20, 24)
    return (24, 26, 32), (245, 245, 245)
