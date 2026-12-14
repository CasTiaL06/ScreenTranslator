"""Qt-free geometry helpers: rectangles and DPI / multi-monitor coordinate conversion."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float: return self.x + self.w
    @property
    def bottom(self) -> float: return self.y + self.h
    @property
    def cx(self) -> float: return self.x + self.w / 2
    @property
    def cy(self) -> float: return self.y + self.h / 2

    def inset(self, d: float) -> "Rect":
        return Rect(self.x + d, self.y + d, max(0.0, self.w - 2 * d), max(0.0, self.h - 2 * d))

    def intersects(self, o: "Rect", gap: float = 0.0) -> bool:
        return not (self.right + gap <= o.x or o.right + gap <= self.x or
                    self.bottom + gap <= o.y or o.bottom + gap <= self.y)

    def contains(self, o: "Rect", eps: float = 0.01) -> bool:
        return (o.x >= self.x - eps and o.y >= self.y - eps and
                o.right <= self.right + eps and o.bottom <= self.bottom + eps)

    def contains_point(self, px: float, py: float) -> bool:
        return self.x <= px <= self.right and self.y <= py <= self.bottom

    def union(self, o: "Rect") -> "Rect":
        x, y = min(self.x, o.x), min(self.y, o.y)
        return Rect(x, y, max(self.right, o.right) - x, max(self.bottom, o.bottom) - y)

    def iou(self, o: "Rect") -> float:
        ix = max(0.0, min(self.right, o.right) - max(self.x, o.x))
        iy = max(0.0, min(self.bottom, o.bottom) - max(self.y, o.y))
        inter = ix * iy
        union = self.w * self.h + o.w * o.h - inter
        return inter / union if union > 0 else 0.0


def scale_factors(pix_w: int, pix_h: int, geo_w: int, geo_h: int) -> tuple[float, float]:
    """Physical pixels per logical pixel (derived from real sizes, so rounding of fractional
    DPI scales such as 125 % / 150 % cannot drift)."""
    return pix_w / geo_w, pix_h / geo_h


def logical_to_pixel(r: Rect, sx: float, sy: float, pix_w: int, pix_h: int) -> Rect:
    """Selection rectangle (logical, local to the screen) -> crop rectangle in screenshot pixels."""
    x0 = max(0, min(pix_w, int(round(r.x * sx))))
    y0 = max(0, min(pix_h, int(round(r.y * sy))))
    x1 = max(0, min(pix_w, int(round(r.right * sx))))
    y1 = max(0, min(pix_h, int(round(r.bottom * sy))))
    return Rect(x0, y0, max(0, x1 - x0), max(0, y1 - y0))


def pixel_to_local(r: Rect, crop_origin_logical: tuple[float, float], sx: float, sy: float) -> Rect:
    """OCR rectangle (crop pixels) -> overlay-local logical coordinates."""
    return Rect(crop_origin_logical[0] + r.x / sx, crop_origin_logical[1] + r.y / sy, r.w / sx, r.h / sy)


def local_to_global(x: float, y: float, screen_origin: tuple[int, int]) -> tuple[float, float]:
    """Overlay-local -> global desktop coordinates (screen origin may be negative on multi-monitor setups)."""
    return x + screen_origin[0], y + screen_origin[1]


def clamp_rect(r: Rect, bounds: Rect) -> Rect:
    w = min(r.w, bounds.w)
    h = min(r.h, bounds.h)
    x = min(max(r.x, bounds.x), bounds.right - w)
    y = min(max(r.y, bounds.y), bounds.bottom - h)
    return Rect(x, y, w, h)
