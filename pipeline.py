"""OCR -> clean/group -> local language filter -> translate -> overlay items. Qt-free.

Every stage records how many blocks it saw, so a missing translation can be traced to the stage that lost it:
detected lines -> blocks -> skipped (target language / non-linguistic) -> sent -> translated -> displayed.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np

from colorsample import fallback_box_colors, sample_style
from errors import ErrorKind
from geometry import Rect, pixel_to_local
from langdetect_local import Verdict, classify, has_spaceless_token
from metrics import RunTimings, Stopwatch
from overlay_layout import LayoutItem
from providers.base import RequestItem
from retry import CancelToken
from textblocks import Kind, clean_lines, group

log = logging.getLogger("screen_translator.pipeline")


@dataclass
class PipelineResult:
    items: list = field(default_factory=list)       # LayoutItem list (overlay-local logical coords)
    obstacles: list = field(default_factory=list)   # Rects of text that stays visible (skipped / unanswered blocks)
    message: str = ""                               # set when there is nothing to show
    warning: str = ""                               # set when the result is partial or doubtful
    timings: RunTimings = field(default_factory=RunTimings)


def partial_warning(sent: int, translated: int, missing: int, suspect: int, error_kind: str) -> str:
    parts = []
    if missing:
        parts.append(f"{missing} not translated")
    if suspect:
        parts.append(f"{suspect} possibly incomplete")
    if error_kind:
        try:
            parts.append(ErrorKind(error_kind).value.replace("_", " ") + " error")
        except ValueError:
            parts.append("service error")
    if not parts:
        return ""
    return f"Partial result: {translated} of {sent} text blocks shown ({', '.join(parts)})."


class Pipeline:
    def __init__(self, ocr, service) -> None:
        self.ocr = ocr
        self.service = service

    def run(self, rgb: np.ndarray, cfg, crop_origin_logical: tuple[float, float], sx: float, sy: float,
            cancel: CancelToken, on_status=None, timings: RunTimings | None = None) -> PipelineResult:
        t = timings if timings is not None else RunTimings()     # caller may pass one so failures keep their numbers
        total = time.perf_counter()
        sw = Stopwatch()

        # ---- OCR ----
        was_loaded = self.ocr.loaded
        raw_lines = self.ocr.recognize(rgb, cfg)
        ocr_total = sw.lap_ms()
        t.ocr_init_ms = 0.0 if was_loaded else self.ocr.last_init_ms
        t.ocr_ms = max(0.0, ocr_total - t.ocr_init_ms)
        t.lines_detected = len(raw_lines)
        cancel.raise_if_cancelled()

        # ---- clean + group ----
        lines = clean_lines(raw_lines, cfg.min_ocr_confidence)
        h, w = rgb.shape[:2]
        blocks = group(lines, cfg.group_mode, (w, h))
        t.group_ms = sw.lap_ms()
        t.blocks = len(blocks)
        to_local = lambda b: pixel_to_local(Rect(b.x, b.y, b.w, b.h), crop_origin_logical, sx, sy)
        if not blocks:
            return self._done(PipelineResult(message="No text was detected in the selected area.", timings=t), t, total, "no_text")

        # ---- local language filter ----
        to_send: list[RequestItem] = []
        sent_ids: set[str] = set()
        for b in blocks:
            verdict = classify(b.text, cfg.target_code)
            if verdict is Verdict.TARGET:
                t.skipped_target += 1
            elif verdict is Verdict.NON_LINGUISTIC:
                t.skipped_non_linguistic += 1
            else:
                to_send.append(RequestItem(b.id, b.text, b.kind.value, fix_spacing=has_spaceless_token(b.text)))
                sent_ids.add(b.id)
        t.sent = len(to_send)
        log.info("lines=%d blocks=%d skipped_target=%d skipped_other=%d sent=%d", t.lines_detected, t.blocks,
                 t.skipped_target, t.skipped_non_linguistic, t.sent)
        obstacles = [to_local(b) for b in blocks if b.id not in sent_ids]     # visible text that must not be covered
        if not to_send:
            return self._done(PipelineResult(message="No text requiring translation was found.", timings=t, obstacles=obstacles),
                              t, total, "nothing_to_translate")
        cancel.raise_if_cancelled()

        # ---- translate ----
        outcome = self.service.translate(cfg, to_send, cancel, on_status)
        t.translate_ms = sw.lap_ms()
        t.cache_hits, t.cache_misses = outcome.cache_hits, outcome.cache_misses
        t.provider, t.model, t.retries, t.fallback_used = outcome.provider, outcome.model, outcome.retries, outcome.fallback_used
        t.api_ms, t.retry_wait_ms = outcome.api_ms, outcome.retry_wait_ms
        t.thought_tokens, t.output_tokens = outcome.usage.get("thoughts", 0), outcome.usage.get("output", 0)
        t.missing, t.suspect, t.error_kind = len(outcome.missing_ids), len(outcome.suspect), outcome.error_kind
        cancel.raise_if_cancelled()

        # ---- overlay items ----
        items: list[LayoutItem] = []
        for b in blocks:
            if b.id not in sent_ids:
                continue
            tr = outcome.items.get(b.id)
            unchanged = tr is None or not tr.needs_translation or \
                " ".join(tr.translation.lower().split()) == " ".join(b.text.lower().split())
            if unchanged:
                if tr is not None:
                    t.unchanged_kept += 1
                obstacles.append(to_local(b))                      # stays visible: never cover it with another box
                continue
            style = sample_style(rgb, (b.x, b.y, b.w, b.h)) if cfg.adaptive_colors else None
            bg = fg = None
            flat = bold = False
            if style:
                flat, bold = style.flat, style.bold
                bg, fg = (style.bg, style.fg) if style.flat else fallback_box_colors(style)
            items.append(LayoutItem(id=b.id, rect=to_local(b), text=tr.translation, orig_text=tr.source_text or b.text,
                                    line_h=b.line_h / sy, align=b.align, kind=b.kind.value, bg=bg, fg=fg, flat=flat,
                                    bold=bold and b.kind in (Kind.HEADING, Kind.BUTTON, Kind.MENU, Kind.LABEL)))
        t.translated_blocks = len(items)
        warning = partial_warning(t.sent, len(items) + t.unchanged_kept, t.missing, t.suspect, t.error_kind)
        if not items:
            msg = "The translation service returned no usable result." if t.missing else "No text requiring translation was found."
            return self._done(PipelineResult(message=msg, warning="" if not t.missing else warning, timings=t, obstacles=obstacles),
                              t, total, "incomplete" if t.missing else "nothing_to_translate")
        return self._done(PipelineResult(items=items, obstacles=obstacles, warning=warning, timings=t), t, total,
                          "partial" if (t.missing or t.suspect or t.error_kind) else "ok")

    @staticmethod
    def _done(result: PipelineResult, t: RunTimings, total_start: float, outcome: str) -> PipelineResult:
        t.total_ms = (time.perf_counter() - total_start) * 1000.0
        t.outcome = outcome
        return result
