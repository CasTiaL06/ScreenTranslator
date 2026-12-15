"""Collision-free placement of translated text boxes (Qt-free; text measurement is injected).

Guarantees checked by tests: no overlap between placed boxes, nothing outside the screen, no text
taller than its box. When an item cannot be placed in-context it goes to a readable side panel;
nothing is dropped or clipped.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from geometry import Rect

# measure(text, font_px, max_width, bold) -> (used_width, height)
Measurer = Callable[[str, int, float, bool], tuple[float, float]]


class Mode(str, Enum):
    REPLACE = "replace"
    FLOATING = "floating"
    BELOW = "below"
    BILINGUAL = "bilingual"


@dataclass
class LayoutItem:
    id: str
    rect: Rect                       # original text area (overlay-local logical px)
    text: str                        # translation
    orig_text: str = ""
    line_h: float = 20.0
    align: str = "left"
    kind: str = "paragraph"
    bg: tuple | None = None
    fg: tuple | None = None
    flat: bool = False
    bold: bool = False


@dataclass
class LayoutSettings:
    mode: Mode = Mode.REPLACE
    font_scale: float = 1.0
    min_font_px: int = 10
    max_font_px: int = 64
    pad: float = 4.0
    gap: float = 3.0
    margin: float = 6.0
    em_ratio: float = 0.84           # estimated font em size / OCR line height


@dataclass
class Placed:
    id: str
    rect: Rect
    font_px: int
    text: str
    orig_text: str = ""
    placement: str = "replace"       # replace | below | above | right | left | panel
    align: str = "left"
    bg: tuple | None = None
    fg: tuple | None = None
    flat: bool = False
    bold: bool = False
    covers_original: bool = False
    sub_px: int = 0                  # bilingual: size of the original-text line
    pad: float = 4.0                 # inner padding used by this box (scales with the text height)


@dataclass
class LayoutResult:
    placed: list = field(default_factory=list)
    panel: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


COVER_MIN_OPACITY = 92


def box_alpha(opacity_pct: int, covers_original: bool, placement: str) -> int:
    """0-255 alpha for a theme-coloured box. Boxes that sit on top of original text are never more transparent
    than 92 %: otherwise the English text shows through and hurts readability (Floating Box complaint)."""
    if placement == "panel":
        return 245
    pct = max(opacity_pct, COVER_MIN_OPACITY) if covers_original else opacity_pct
    return int(255 * min(100, max(0, pct)) / 100)


def approx_measure(text: str, px: int, max_w: float, bold: bool = False) -> tuple[float, float]:
    """Deterministic stand-in for QFontMetrics (tests, benchmarks)."""
    cw = px * (0.58 if bold else 0.54)
    lh = px * 1.25
    max_chars = max(1, int(max_w // cw))
    lines = 0
    used = 0
    for para in text.split("\n"):
        cur = 0
        n = 1
        for word in para.split(" "):
            wl = len(word)
            while wl > max_chars:                     # break very long words
                if cur: n += 1; cur = 0
                used = max(used, max_chars); wl -= max_chars; n += 1
            add = wl + (1 if cur else 0)
            if cur + add > max_chars:
                n += 1; cur = wl
            else:
                cur += add
            used = max(used, cur)
        lines += n
    return used * cw, lines * lh


def px_ladder(base: int, minimum: int) -> list[int]:
    out, v = [], base
    while v > minimum:
        out.append(v)
        v -= 1 if len(out) < 4 else 2
    out.append(minimum)
    return sorted(set(out), reverse=True)


# ---- free-space queries -----------------------------------------------------------------------
def _free_right(r: Rect, obs: list[Rect], limit_x: float, gap: float) -> float:
    x = limit_x
    for o in obs:
        if o.bottom <= r.y or o.y >= r.bottom:
            continue
        if o.x >= r.right - 1e-6:
            x = min(x, o.x - gap)
    return max(r.right, x)


def _free_left(r: Rect, obs: list[Rect], limit_x: float, gap: float) -> float:
    x = limit_x
    for o in obs:
        if o.bottom <= r.y or o.y >= r.bottom:
            continue
        if o.right <= r.x + 1e-6:
            x = max(x, o.right + gap)
    return min(r.x, x)


def _room_down(x0: float, x1: float, y_top: float, obs: list[Rect], limit_y: float, gap: float) -> float:
    y = limit_y
    for o in obs:
        if o.right <= x0 or o.x >= x1:
            continue
        if o.y >= y_top - 1e-6:
            y = min(y, o.y - gap)
    return y


def _room_up(x0: float, x1: float, y_bottom: float, obs: list[Rect], limit_y: float, gap: float) -> float:
    y = limit_y
    for o in obs:
        if o.right <= x0 or o.x >= x1:
            continue
        if o.bottom <= y_bottom + 1e-6:
            y = max(y, o.bottom + gap)
    return y


def _widths(base_w: float, room_w: float, natural_w: float) -> list[float]:
    cands = [base_w, base_w * 1.2, base_w * 1.45, base_w * 1.8, base_w * 2.5, room_w]
    if base_w <= natural_w <= room_w:
        cands.append(natural_w)
    out = sorted({round(min(max(w, base_w), max(room_w, base_w)), 1) for w in cands})
    return out


class _Engine:
    def __init__(self, items: list[LayoutItem], bounds: Rect, s: LayoutSettings, measure: Measurer) -> None:
        self.items, self.bounds, self.s, self.measure = items, bounds, s, measure
        self.inner = Rect(bounds.x + s.margin, bounds.y + s.margin,
                          max(1.0, bounds.w - 2 * s.margin), max(1.0, bounds.h - 2 * s.margin))

    # text height for an item at a font size and box width (includes the bilingual original line)
    def pad_of(self, it: LayoutItem) -> float:
        """Padding grows with the text height so tall glyph rows (headings) are fully covered."""
        return max(self.s.pad, round(0.15 * it.line_h, 1))

    def _text_metrics(self, it: LayoutItem, px: int, box_w: float) -> tuple[float, float]:
        pad = self.pad_of(it)
        inner_w = max(1.0, box_w - 2 * pad)
        w, h = self.measure(it.text, px, inner_w, it.bold)
        if self.s.mode is Mode.BILINGUAL and it.orig_text:
            sub = max(self.s.min_font_px - 2, int(px * 0.78))
            w2, h2 = self.measure(it.orig_text, sub, inner_w, False)
            w, h = max(w, w2), h + h2 + 4          # +4: divider line and gap drawn between the two texts
        return w + 2 * pad, h + 2 * pad

    def base_px(self, it: LayoutItem) -> int:
        est = it.line_h * self.s.em_ratio * self.s.font_scale
        return int(max(self.s.min_font_px, min(self.s.max_font_px, round(est))))

    def place_in_context(self, it: LayoutItem, obstacles: list[Rect]) -> Placed | None:
        """REPLACE / FLOATING / BILINGUAL: grow from the original rectangle into free space."""
        s = self.s
        r = it.rect.inset(-self.pad_of(it))
        b = self.bounds                                     # the cover patch may reach the very edge, never beyond
        x0, y0 = max(r.x, b.x), max(r.y, b.y)
        r = Rect(x0, y0, max(1.0, min(r.right, b.right) - x0), max(1.0, min(r.bottom, b.bottom) - y0))
        right_x = _free_right(r, obstacles, self.inner.right, s.gap)
        left_x = _free_left(r, obstacles, self.inner.x, s.gap)
        if it.align == "center":
            grow = min(right_x - r.right, r.x - left_x)
            left_x, right_x = r.x - grow, r.right + grow
        elif it.align == "right":
            right_x = r.right
        else:
            left_x = r.x
        room_w = max(r.w, right_x - left_x)
        for px in px_ladder(self.base_px(it), s.min_font_px):
            nat_w, _ = self._text_metrics(it, px, 1e6)
            for wc in _widths(r.w, room_w, nat_w):
                x0 = left_x if it.align == "left" else (right_x - wc if it.align == "right" else r.cx - wc / 2)
                x0 = min(max(x0, left_x), right_x - wc)
                lim = _room_down(x0, x0 + wc, r.y, obstacles, self.inner.bottom, s.gap)
                avail_h = lim - r.y
                if avail_h < r.h - 1e-6 and wc > r.w + 1e-6:
                    continue                      # widening exposed another element below: not allowed
                _, need_h = self._text_metrics(it, px, wc)
                if need_h <= avail_h + 1e-6 or (wc <= r.w + 1e-6 and need_h <= r.h + 1e-6):
                    h = max(need_h, r.h)
                    cand = Rect(x0, r.y, wc, h)
                    if h > avail_h + 1e-6 and wc > r.w + 1e-6:
                        continue
                    if any(cand.intersects(o, 0.0) for o in obstacles):
                        continue
                    return self._mk(it, cand, px, "replace", covers=True)
        return None

    def place_adjacent(self, it: LayoutItem, obstacles: list[Rect],
                       sides: tuple = ("below", "above", "right", "left")) -> Placed | None:
        s, r = self.s, it.rect
        for side in sides:
            for px in px_ladder(self.base_px(it), s.min_font_px):
                base_w = max(r.w, 60.0)
                wide = min(self.inner.w * 0.6, max(base_w * 2.5, 320.0))
                nat_w, _ = self._text_metrics(it, px, 1e6)
                for wc in _widths(base_w, wide, nat_w):
                    wc = min(wc, self.inner.w)
                    if side in ("below", "above"):
                        x0 = r.cx - wc / 2 if it.align == "center" else r.x
                        x0 = min(max(x0, self.inner.x), self.inner.right - wc)
                        _, need_h = self._text_metrics(it, px, wc)
                        if side == "below":
                            y0 = r.bottom + s.gap
                            if y0 + need_h > self.inner.bottom + 1e-6:
                                continue
                            lim = _room_down(x0, x0 + wc, y0, obstacles, self.inner.bottom, s.gap)
                            if lim - y0 < need_h - 1e-6:
                                continue
                        else:
                            y0 = r.y - s.gap - need_h
                            if y0 < self.inner.y - 1e-6:
                                continue
                            lim = _room_up(x0, x0 + wc, r.y - s.gap, obstacles, self.inner.y, s.gap)
                            if y0 < lim - 1e-6:
                                continue
                        cand = Rect(x0, y0, wc, need_h)
                    else:
                        _, need_h = self._text_metrics(it, px, wc)
                        y0 = min(max(r.y, self.inner.y), self.inner.bottom - need_h)
                        if y0 < self.inner.y - 1e-6:
                            continue
                        if side == "right":
                            x0 = r.right + s.gap
                            if x0 + wc > self.inner.right + 1e-6:
                                continue
                        else:
                            x0 = r.x - s.gap - wc
                            if x0 < self.inner.x - 1e-6:
                                continue
                        cand = Rect(x0, y0, wc, need_h)
                    if any(cand.intersects(o, 0.0) for o in obstacles):
                        continue
                    if cand.intersects(r, 0.0):
                        continue
                    return self._mk(it, cand, px, side, covers=False)
        return None

    def _mk(self, it: LayoutItem, rect: Rect, px: int, placement: str, covers: bool) -> Placed:
        sub = max(self.s.min_font_px - 2, int(px * 0.78)) if (self.s.mode is Mode.BILINGUAL and it.orig_text) else 0
        return Placed(id=it.id, rect=rect, font_px=px, text=it.text, orig_text=it.orig_text if sub else "",
                      placement=placement, align=it.align, bg=it.bg, fg=it.fg, flat=it.flat, bold=it.bold,
                      covers_original=covers, sub_px=sub, pad=self.pad_of(it))


def _mostly_inside(a: Rect, b: Rect) -> bool:
    """True when `a` overlaps `b` for more than 30 % of the smaller one (an obstacle that IS the item itself)."""
    ix = max(0.0, min(a.right, b.right) - max(a.x, b.x))
    iy = max(0.0, min(a.bottom, b.bottom) - max(a.y, b.y))
    smaller = max(1.0, min(a.w * a.h, b.w * b.h))
    return ix * iy > 0.3 * smaller


def layout(items: list[LayoutItem], bounds: Rect, settings: LayoutSettings | None = None,
           measure: Measurer = approx_measure, extra_obstacles: list[Rect] | tuple = ()) -> LayoutResult:
    """`extra_obstacles`: text that stays visible but is not being translated (already-Turkish blocks, numbers,
    blocks the provider did not answer). v0.2.0 ignored them, so Below/Replace boxes could cover other text."""
    s = settings or LayoutSettings()
    eng = _Engine(items, bounds, s, measure)
    result = LayoutResult()
    ordered = sorted(items, key=lambda i: (round(i.rect.y / max(i.line_h, 1.0)), i.rect.x))
    placed_rects: list[Rect] = []
    overflow: list[LayoutItem] = []
    extra = list(extra_obstacles)

    for it in ordered:
        mine = [o for o in extra if not _mostly_inside(o, it.rect)]
        raw = [o.rect for o in items if o is not it] + mine
        padded = [o.rect.inset(-s.pad) for o in items if o is not it] + [o.inset(-s.pad) for o in mine]
        if s.mode is Mode.BELOW:
            p = eng.place_adjacent(it, padded + placed_rects)
        else:
            # in context: may grow up to (not over) neighbouring text; relocation keeps a pad of clearance
            p = eng.place_in_context(it, raw + placed_rects) or eng.place_adjacent(it, padded + placed_rects)
        if p is None:
            overflow.append(it)
            continue
        result.placed.append(p)
        placed_rects.append(p.rect)

    if overflow:
        _build_panel(overflow, eng, result)
    return result


def _build_panel(items: list[LayoutItem], eng: _Engine, result: LayoutResult) -> None:
    s, b = eng.s, eng.inner
    panel_w = min(max(b.w * 0.34, 260.0), 560.0, b.w)
    px = max(s.min_font_px + 1, 14)
    for _ in range(4):                                       # shrink a little if needed, never below readable
        cards = []
        for it in items:
            _, h = eng.measure(it.text, px, panel_w - 2 * s.pad, False)
            cards.append((it, h + 2 * s.pad))
        col_h, cols, cur_h = b.h, [[]], 0.0
        for it, h in cards:
            if cur_h + h > col_h and cols[-1]:
                cols.append([]); cur_h = 0.0
            cols[-1].append((it, h)); cur_h += h + s.gap
        if len(cols) * (panel_w + s.gap) <= b.w or px <= s.min_font_px:
            break
        px -= 1
    if len(cols) * (panel_w + s.gap) > b.w:
        result.warnings.append("panel needs more than the available screen width; cards may overlap")
    for ci, col in enumerate(cols):
        x = b.right - panel_w - ci * (panel_w + s.gap)
        y = b.y
        for it, h in col:
            p = Placed(id=it.id, rect=Rect(max(b.x, x), y, panel_w, h), font_px=px, text=it.text,
                       placement="panel", align="left")
            result.panel.append(p)
            y += h + s.gap
    result.warnings.append(f"{len(items)} item(s) shown in the side panel")


def check_layout(result: LayoutResult, bounds: Rect, measure: Measurer = approx_measure,
                 pad: float = 4.0, obstacles: list[Rect] | tuple = ()) -> list[str]:
    """Return a list of problems (empty == valid). Used by tests and debug diagnostics."""
    problems: list[str] = []
    ps = result.placed
    for i, a in enumerate(ps):
        if not bounds.contains(a.rect, eps=0.6):
            problems.append(f"{a.id}: outside screen")
        for b in ps[i + 1:]:
            if a.rect.intersects(b.rect, 0.0):
                problems.append(f"{a.id}/{b.id}: overlap")
    for a in ps:
        for o in obstacles:
            if a.rect.intersects(o, 0.0) and not _mostly_inside(o, a.rect.inset(a.pad)):
                problems.append(f"{a.id}: covers visible text")
    for a in ps + result.panel:
        pd = a.pad if a.pad else pad
        _, h = measure(a.text, a.font_px, a.rect.w - 2 * pd, a.bold)
        extra = 0.0
        if a.sub_px and a.orig_text:
            extra = measure(a.orig_text, a.sub_px, a.rect.w - 2 * pd, False)[1] + 4
        if h + extra + 2 * pd > a.rect.h + 0.6:
            problems.append(f"{a.id}: text clipped")
    return problems
