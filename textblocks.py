"""OCR line cleaning, classification and grouping (Qt-free).

Three modes:
  smart      geometry + typography + punctuation + list/heading/menu awareness (default)
  paragraph  geometry only (column-safe)
  line       every OCR line is its own block
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from enum import Enum

from geometry import Rect
from langdetect_local import detect, looks_technical


class Kind(str, Enum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    BULLET = "bullet"
    NUMBERED = "numbered"
    BUTTON = "button"
    MENU = "menu"
    LABEL = "label"
    TABLE_CELL = "table_cell"
    DIALOGUE = "dialogue"
    SUBTITLE = "subtitle"
    TECHNICAL = "technical"


class GroupMode(str, Enum):
    SMART = "smart"
    PARAGRAPH = "paragraph"
    LINE = "line"


@dataclass
class Line:
    text: str
    x: float
    y: float
    w: float
    h: float
    conf: float = 1.0
    id: str = ""

    @property
    def rect(self) -> Rect: return Rect(self.x, self.y, self.w, self.h)
    @property
    def bottom(self) -> float: return self.y + self.h
    @property
    def right(self) -> float: return self.x + self.w


@dataclass
class Block:
    id: str
    text: str
    x: float
    y: float
    w: float
    h: float
    line_h: float
    n_lines: int = 1
    kind: Kind = Kind.PARAGRAPH
    align: str = "left"
    conf: float = 1.0
    lines: list = field(default_factory=list)

    @property
    def rect(self) -> Rect: return Rect(self.x, self.y, self.w, self.h)
    @property
    def cx(self) -> float: return self.x + self.w / 2
    @property
    def cy(self) -> float: return self.y + self.h / 2


# ---- text helpers --------------------------------------------------------------------------
_MARKER_CHARS = "•·●○▪■▫◦‣▸►▶*"
_BULLET = re.compile(rf"^\s*(?:[{re.escape(_MARKER_CHARS)}]\s*|[-–—]\s+)\S")
_NUMBERED = re.compile(r"^\s*(?:\(?\d{1,3}[\.\)]\s+|[A-Za-z][\.\)]\s+)\S")
_DIALOGUE = re.compile(r"^\s*(?:[\"“«‘„]|[A-Z][\w' ]{1,18}:\s+\S)")
_TERMINAL = tuple(".!?…。！？")


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xFF00 <= o <= 0xFFEF


def _join(a: str, b: str) -> str:
    if not a: return b
    if _is_cjk(a[-1]) or _is_cjk(b[0]): return a + b
    return a + " " + b


def is_bullet(text: str) -> bool: return bool(_BULLET.match(text))
def is_numbered(text: str) -> bool: return bool(_NUMBERED.match(text))
def ends_sentence(text: str) -> bool: return text.rstrip().endswith(_TERMINAL)
def starts_lower(text: str) -> bool:
    t = text.lstrip(_MARKER_CHARS + " -–—\"“(")
    return bool(t) and t[0].islower()
def starts_upper_or_digit(text: str) -> bool:
    t = text.lstrip(_MARKER_CHARS + " -–—\"“(")
    return bool(t) and (t[0].isupper() or t[0].isdigit())
def word_count(text: str) -> int: return len(text.split())


# ---- cleaning ---------------------------------------------------------------------------------
def clean_lines(lines: list[Line], min_conf: float = 0.5) -> list[Line]:
    """Drop junk, attach stray bullet glyphs to their text, remove duplicate OCR hits."""
    kept: list[Line] = []
    for ln in lines:
        t = ln.text.strip()
        if not t or ln.conf < min_conf:
            continue
        if len(t) <= 2 and ln.conf < 0.7 and not t.isalnum():
            continue
        if not any(ch.isalnum() for ch in t) and not (len(t) <= 2 and t[0] in _MARKER_CHARS + "-–—"):
            continue                                     # pure symbol noise (but keep lone bullets for attaching)
        kept.append(Line(t, ln.x, ln.y, ln.w, ln.h, ln.conf))

    # attach marker-only lines ("•") to the text box that follows on the same row
    markers = [l for l in kept if not any(c.isalnum() for c in l.text)]
    texts = [l for l in kept if any(c.isalnum() for c in l.text)]
    for m in markers:
        target = None
        for t in texts:
            same_row = abs(t.y + t.h / 2 - (m.y + m.h / 2)) < 0.6 * max(t.h, m.h)
            gap = t.x - m.right
            if same_row and -0.5 * t.h <= gap <= 3.0 * t.h and not t.text.startswith(m.text):
                if target is None or t.x < target.x:
                    target = t
        if target is not None:
            target.text = f"{m.text} {target.text}"
            nx = min(target.x, m.x)
            target.w = target.right - nx
            target.x = nx
            target.h = max(target.h, m.h)
    kept = texts                                          # unattached lone markers are dropped

    # de-duplicate: same area and one text contains the other
    kept.sort(key=lambda l: (-l.conf, -len(l.text)))
    unique: list[Line] = []
    for ln in kept:
        dup = False
        for u in unique:
            if ln.rect.iou(u.rect) > 0.6 and (ln.text.lower() in u.text.lower() or u.text.lower() in ln.text.lower()):
                dup = True
                break
        if not dup:
            unique.append(ln)
    unique.sort(key=lambda l: (l.y, l.x))
    for i, ln in enumerate(unique, 1):
        ln.id = f"L{i:03d}"
    return unique


# ---- grouping ---------------------------------------------------------------------------------
def _overlap_x(a: Line, b: Line) -> float:
    return min(a.right, b.right) - max(a.x, b.x)


def _can_continue(prev: Line, ln: Line, group: list[Line], mode: GroupMode) -> bool:
    smart = mode is GroupMode.SMART
    h = max(prev.h, 1.0)
    gap = ln.y - prev.bottom
    if gap < -0.25 * h:
        return False                                      # side by side, not below

    continuation = smart and not ends_sentence(prev.text) and starts_lower(ln.text)
    max_gap = 1.5 * h if continuation else 0.9 * h
    if gap > max_gap:
        return False
    tol = 0.65 if continuation else (0.5 if smart else 0.3)
    if abs(ln.h - prev.h) > tol * max(ln.h, prev.h):
        return False

    first = group[0]
    left_aligned = abs(ln.x - prev.x) <= 1.5 * h or abs(ln.x - first.x) <= 1.5 * h
    indented_first = len(group) == 1 and first.x <= ln.x <= first.x + 3.5 * h or \
        len(group) == 1 and ln.x <= first.x <= ln.x + 3.5 * h
    centered = abs((ln.x + ln.right) / 2 - (prev.x + prev.right) / 2) <= 1.5 * h
    right_aligned = abs(ln.right - prev.right) <= 1.5 * h
    overlap_ok = _overlap_x(ln, prev) >= 0.5 * min(ln.w, prev.w)
    if not (left_aligned or indented_first or centered or right_aligned or overlap_ok):
        return False
    if not smart:
        return True

    # ---- smart-only guards ----
    if is_bullet(ln.text) or is_numbered(ln.text):
        return False                                      # list items start new blocks
    da, db = detect(prev.text), detect(ln.text)           # never merge a reliably English line with a reliably Turkish one
    if da.reliable and db.reliable and da.lang and db.lang and da.lang != db.lang:
        return False
    if (is_bullet(first.text) or is_numbered(first.text)) and not (
            first.x + 0.3 * h <= ln.x <= first.x + 4.5 * h or left_aligned):
        return False
    if prev.text.rstrip().endswith(":") and word_count(prev.text) <= 4:
        return False                                      # label followed by value
    if _DIALOGUE.match(ln.text) and not continuation and ends_sentence(prev.text):
        return False                                      # new speaker / new quoted line
    if not continuation:
        # two short capitalised single lines in a row are separate items (menu entries, buttons, labels)
        if (len(group) == 1 and word_count(prev.text) <= 3 and word_count(ln.text) <= 3
                and not ends_sentence(prev.text) and not prev.text.rstrip().endswith((",", ";"))
                and starts_upper_or_digit(ln.text)):
            return False
        # a short title-like line followed by a longer text is a heading/label, not part of it
        if (len(group) == 1 and word_count(prev.text) <= 5 and not ends_sentence(prev.text)
                and prev.w < 0.6 * ln.w and starts_upper_or_digit(ln.text)):
            return False
        # a sentence ended on a clearly short line: paragraph break
        widest = max(g.w for g in group)
        if ends_sentence(prev.text) and starts_upper_or_digit(ln.text) and prev.w < 0.82 * widest:
            return False
        if looks_technical(prev.text) or looks_technical(ln.text):
            return False
    return True


def _alignment(lines: list[Line]) -> str:
    if len(lines) < 2:
        return "left"
    h = statistics.mean(l.h for l in lines)
    lefts = [l.x for l in lines]; rights = [l.right for l in lines]; centers = [(l.x + l.right) / 2 for l in lines]
    if max(lefts) - min(lefts) <= 0.8 * h:
        return "left"
    if max(centers) - min(centers) <= 0.8 * h:
        return "center"
    if max(rights) - min(rights) <= 0.8 * h:
        return "right"
    return "left"


def _make_block(idx: int, g: list[Line]) -> Block:
    text = g[0].text
    for l in g[1:]:
        text = _join(text, l.text)
    x0 = min(l.x for l in g); y0 = min(l.y for l in g)
    x1 = max(l.right for l in g); y1 = max(l.bottom for l in g)
    return Block(id=f"B{idx:03d}", text=text, x=x0, y=y0, w=x1 - x0, h=y1 - y0,
                 line_h=statistics.mean(l.h for l in g), n_lines=len(g), align=_alignment(g),
                 conf=statistics.mean(l.conf for l in g), lines=list(g))


def group(lines: list[Line], mode: GroupMode | str = GroupMode.SMART,
          region_size: tuple[float, float] | None = None) -> list[Block]:
    mode = GroupMode(mode)
    ordered = sorted(lines, key=lambda l: (l.y, l.x))
    groups: list[list[Line]] = []
    if mode is GroupMode.LINE:
        groups = [[l] for l in ordered]
    else:
        for ln in ordered:
            best, best_gap = None, None
            for g in groups[-12:]:
                if _can_continue(g[-1], ln, g, mode):
                    gap = ln.y - g[-1].bottom
                    if best_gap is None or gap < best_gap:
                        best, best_gap = g, gap
            if best is None:
                groups.append([ln])
            else:
                best.append(ln)

    blocks = [_make_block(i, g) for i, g in enumerate(sorted(groups, key=lambda g: (g[0].y, g[0].x)), 1)]
    if region_size and region_size[0] > 0:             # a single line centred in the capture is a centred heading/label
        rw = region_size[0]
        for b in blocks:
            if b.n_lines == 1 and abs(b.cx - rw / 2) < 0.025 * rw and b.x > 0.12 * rw:
                b.align = "center"
    if mode is GroupMode.SMART:
        _classify(blocks, ordered, region_size)
    return blocks


# ---- classification (smart mode) -------------------------------------------------------------
def _classify(blocks: list[Block], lines: list[Line], region: tuple[float, float] | None) -> None:
    if not blocks:
        return
    heights = [l.h for l in lines] or [b.line_h for b in blocks]
    med_h = statistics.median(heights)
    for b in blocks:
        first = b.lines[0].text if b.lines else b.text
        words = word_count(b.text)
        if is_bullet(first): b.kind = Kind.BULLET
        elif is_numbered(first): b.kind = Kind.NUMBERED
        elif looks_technical(b.text) or (words >= 2 and any(c in b.text for c in ("\\", "://", "{", "}"))):
            b.kind = Kind.TECHNICAL
        elif b.text.rstrip().endswith(":") and words <= 4: b.kind = Kind.LABEL
        elif _DIALOGUE.match(first) and words >= 3: b.kind = Kind.DIALOGUE
        else: b.kind = Kind.PARAGRAPH

    # heading: bigger type and/or isolated short title without terminal punctuation
    for i, b in enumerate(blocks):
        if b.kind is not Kind.PARAGRAPH or b.n_lines > 2:
            continue
        words = word_count(b.text)
        score = 0
        ratio = b.line_h / med_h if med_h else 1.0
        if ratio >= 1.25: score += 2
        elif ratio >= 1.1: score += 1
        if words <= 8 and not ends_sentence(b.text) and not b.text.rstrip().endswith((",", ";")): score += 1
        if b.text.isupper() and words <= 6 and len(b.text) > 3: score += 1
        gap_above = min([b.y - (o.y + o.h) for o in blocks if o is not b and o.y + o.h <= b.y + 1], default=1e9)
        gap_below = min([o.y - (b.y + b.h) for o in blocks if o is not b and o.y >= b.y + b.h - 1], default=1e9)
        if min(gap_above, gap_below) > 0.8 * b.line_h and (gap_above > 0.8 * b.line_h or gap_below > 0.8 * b.line_h):
            score += 1
        if score >= 3 and words <= 12:
            b.kind = Kind.HEADING

    # short single-line blocks: menu (aligned stack of >=3) or button
    short = [b for b in blocks if b.kind is Kind.PARAGRAPH and b.n_lines == 1 and word_count(b.text) <= 3
             and not ends_sentence(b.text)]
    used: set[str] = set()
    for b in short:
        if b.id in used:
            continue
        stack = [o for o in short if abs(o.x - b.x) <= 1.5 * b.line_h and abs(o.line_h - b.line_h) <= 0.25 * b.line_h]
        stack += [o for o in short if o not in stack and abs(o.cx - b.cx) <= 1.5 * b.line_h
                  and abs(o.line_h - b.line_h) <= 0.25 * b.line_h]
        if len(stack) >= 3:
            for o in stack:
                o.kind = Kind.MENU
                used.add(o.id)
    for b in short:
        if b.kind is Kind.PARAGRAPH:
            b.kind = Kind.BUTTON

    # table cells: >=3 single-line short blocks on shared rows AND shared columns
    cand = [b for b in blocks if b.kind in (Kind.PARAGRAPH, Kind.BUTTON) and b.n_lines == 1 and word_count(b.text) <= 4]
    rows: list[list[Block]] = []
    for b in sorted(cand, key=lambda b: b.cy):
        for r in rows:
            if abs(r[0].cy - b.cy) < 0.5 * b.line_h:
                r.append(b); break
        else:
            rows.append([b])
    multi = [r for r in rows if len(r) >= 2]
    if len(multi) >= 2:
        cols = [sorted(round(c.x / (1.5 * c.line_h)) for c in r) for r in multi]
        if sum(1 for c in cols[1:] if len(set(c) & set(cols[0])) >= 2) >= 1:
            for r in multi:
                for c in r:
                    c.kind = Kind.TABLE_CELL

    # subtitles: centred, low on the screen, at most 3 lines
    if region:
        rw, rh = region
        for b in blocks:
            if b.kind is Kind.PARAGRAPH and b.n_lines <= 3 and b.y > 0.62 * rh and abs(b.cx - rw / 2) < 0.08 * rw \
                    and b.align in ("center", "left") and word_count(b.text) >= 2:
                b.kind = Kind.SUBTITLE


def single_blocks(lines: list[Line]) -> list[Block]:
    return group(lines, GroupMode.LINE)
