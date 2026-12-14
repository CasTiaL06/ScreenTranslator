"""OCR -> clean/group -> local language filter -> translate -> overlay items. Qt-free."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np

from colorsample import fallback_box_colors, sample_style
from geometry import Rect, pixel_to_local
from langdetect_local import Verdict, classify
from log_setup import describe
from metrics import RunTimings, Stopwatch
from overlay_layout import LayoutItem
from providers.base import RequestItem
from retry import CancelToken
from textblocks import Kind, clean_lines, group

log = logging.getLogger("screen_translator.pipeline")


@dataclass
class PipelineResult:
    items: list = field(default_factory=list)       # LayoutItem list (overlay-local logical coords)
    message: str = ""                               # set when there is nothing to show
    timings: RunTimings = field(default_factory=RunTimings)


class Pipeline:
    def __init__(self, ocr, service) -> None:
        self.ocr = ocr
        self.service = service

    def run(self, rgb: np.ndarray, cfg, crop_origin_logical: tuple[float, float], sx: float, sy: float,
            cancel: CancelToken, on_status=None) -> PipelineResult:
        t = RunTimings()
        total = time.perf_counter()
        sw = Stopwatch()

        # ---- OCR ----
        was_loaded = self.ocr.loaded
        lines = self.ocr.recognize(rgb, cfg)
        ocr_total = sw.lap_ms()
        t.ocr_init_ms = 0.0 if was_loaded else self.ocr.last_init_ms
        t.ocr_ms = max(0.0, ocr_total - t.ocr_init_ms)
        cancel.raise_if_cancelled()

        # ---- clean + group ----
        lines = clean_lines(lines, cfg.min_ocr_confidence)
        h, w = rgb.shape[:2]
        blocks = group(lines, cfg.group_mode, (w, h))
        t.group_ms = sw.lap_ms()
        t.blocks = len(blocks)
        if not blocks:
            return self._done(PipelineResult(message="No text was detected in the selected area.", timings=t), t, total, "no_text")

        # ---- local language filter ----
        to_send: list[RequestItem] = []
        for b in blocks:
            verdict = classify(b.text, cfg.target_code)
            if verdict in (Verdict.TARGET, Verdict.NON_LINGUISTIC):
                continue
            to_send.append(RequestItem(b.id, b.text, b.kind.value))
        log.info("blocks=%d send=%d skipped_locally=%d", len(blocks), len(to_send), len(blocks) - len(to_send))
        if not to_send:
            return self._done(PipelineResult(message="No text requiring translation was found.", timings=t), t, total, "nothing_to_translate")
        cancel.raise_if_cancelled()

        # ---- translate ----
        outcome = self.service.translate(cfg, to_send, cancel, on_status)
        t.translate_ms = sw.lap_ms()
        t.cache_hits, t.cache_misses = outcome.cache_hits, outcome.cache_misses
        t.provider, t.model, t.retries, t.fallback_used = outcome.provider, outcome.model, outcome.retries, outcome.fallback_used
        cancel.raise_if_cancelled()

        # ---- overlay items ----
        items: list[LayoutItem] = []
        for b in blocks:
            tr = outcome.items.get(b.id)
            if tr is None or not tr.needs_translation:
                continue
            if " ".join(tr.translation.lower().split()) == " ".join(b.text.lower().split()):
                continue                                              # nothing visible would change
            style = sample_style(rgb, (b.x, b.y, b.w, b.h)) if cfg.adaptive_colors else None
            bg = fg = None
            flat = False
            bold = False
            if style:
                flat, bold = style.flat, style.bold
                bg, fg = (style.bg, style.fg) if style.flat else fallback_box_colors(style)
            rect = pixel_to_local(Rect(b.x, b.y, b.w, b.h), crop_origin_logical, sx, sy)
            items.append(LayoutItem(id=b.id, rect=rect, text=tr.translation, orig_text=b.text,
                                    line_h=b.line_h / sy, align=b.align, kind=b.kind.value,
                                    bg=bg, fg=fg, flat=flat, bold=bold and b.kind in (Kind.HEADING, Kind.BUTTON, Kind.MENU, Kind.LABEL)))
        t.translated_blocks = len(items)
        if not items:
            return self._done(PipelineResult(message="No text requiring translation was found.", timings=t), t, total, "nothing_to_translate")
        return self._done(PipelineResult(items=items, timings=t), t, total, "ok")

    @staticmethod
    def _done(result: PipelineResult, t: RunTimings, total_start: float, outcome: str) -> PipelineResult:
        t.total_ms = (time.perf_counter() - total_start) * 1000.0
        t.outcome = outcome
        return result
