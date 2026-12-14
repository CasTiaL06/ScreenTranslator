"""Micro-benchmarks of the Qt-free core (grouping, language filter, layout, colour sampling, cache, pipeline).

Run:  python tools/benchmark.py [--ocr]
These numbers describe THIS machine only. They are not Windows application benchmarks:
cold/warm start, idle RAM/CPU of the packaged app, OCR model load and Qt painting must be measured
on Windows with tools/measure_windows.ps1 and the in-app Diagnostics page.
"""
from __future__ import annotations

import gc
import json
import os
import platform
import statistics
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from cache import CacheEntry, CacheKey, TranslationCache
from colorsample import sample_style
from config import Config
from geometry import Rect
from langdetect_local import classify
from metrics import process_rss_mb
from overlay_layout import LayoutItem, LayoutSettings, Mode, layout
from pipeline import Pipeline
from retry import CancelToken
from textblocks import GroupMode, Line, clean_lines, group
from translation_service import TranslationService
from providers.base import Provider, TranslatedItem


def timed(fn, repeat=20):
    xs = []
    for _ in range(repeat):
        t = time.perf_counter(); fn(); xs.append((time.perf_counter() - t) * 1000)
    return {"median_ms": round(statistics.median(xs), 3), "max_ms": round(max(xs), 3), "runs": repeat}


class EchoProvider(Provider):
    name, label, max_items, max_chars = "gemini", "echo", 60, 9000
    def is_configured(self): return True
    @property
    def model_id(self): return "bench"
    def translate_batch(self, items, tn, tc, cancel):
        return [TranslatedItem(i.id, "TR " + i.text, True, "en", provider="gemini") for i in items]


class FakeOcr:
    loaded, last_init_ms = True, 0.0
    def __init__(self, lines): self.lines = lines
    def recognize(self, rgb, cfg): return [Line(l.text, l.x, l.y, l.w, l.h, l.conf) for l in self.lines]


def main() -> None:
    rnd = np.random.default_rng(3)
    words = "the game files have been verified successfully you can now launch and enjoy an improved experience".split()
    lines = []
    for i in range(200):
        text = " ".join(rnd.choice(words, int(rnd.integers(3, 10))))
        lines.append(Line(text, 80 + (i % 2) * 700, 20 + (i // 2) * 28, 120 + len(text) * 7, 22, 0.95))
    texts = [l.text for l in lines] * 5

    out = {"platform": platform.platform(), "python": platform.python_version(), "note": "synthetic, this machine only"}
    out["clean+group 200 lines (smart)"] = timed(lambda: group(clean_lines(lines), GroupMode.SMART, (1920, 1080)))
    out["classify 1000 texts"] = timed(lambda: [classify(t, "tr") for t in texts], 5)

    # 60 separate text boxes on a 6 x 10 grid (a busy menu/settings screen), long Turkish-like translations
    items = []
    for r in range(10):
        for c in range(6):
            w = int(rnd.integers(90, 260))
            items.append(LayoutItem(f"B{r}{c}", Rect(30 + c * 310, 30 + r * 100, w, 24),
                                    "Çevrilmiş metin " * int(rnd.integers(1, 6)), line_h=24))
    for mode in Mode:
        out[f"layout {len(items)} items ({mode.value})"] = timed(lambda m=mode: layout(items, Rect(0, 0, 1920, 1080), LayoutSettings(mode=m)), 10)
    dense = [LayoutItem(f"D{i}", Rect(20 + (i % 8) * 230, 20 + (i // 8) * 36, 200, 24), "Çok uzun bir çeviri metni burada yer alıyor " * 3, line_h=24) for i in range(160)]
    out["layout 160 dense items, tight rows (replace)"] = timed(lambda: layout(dense, Rect(0, 0, 1920, 1080), LayoutSettings(mode=Mode.REPLACE)), 3)
    blocks = group(clean_lines(lines[:80]), GroupMode.SMART)

    img = rnd.integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
    out["colour sampling 60 boxes (1080p)"] = timed(lambda: [sample_style(img, (i.rect.x, i.rect.y, i.rect.w, i.rect.h)) for i in items], 10)

    cache = TranslationCache(); key = CacheKey("gemini", "m", "auto", "tr", "p2", "hello")
    cache.put(key, CacheEntry("merhaba", True, "en"))
    t = time.perf_counter()
    for _ in range(100_000): cache.get(key)
    out["cache hit latency (us/op)"] = round((time.perf_counter() - t) / 100_000 * 1e6, 3)

    # 20 consecutive pipeline runs (fake OCR + echo provider): memory must not grow
    svc = TranslationService(TranslationCache(), lambda n, c: EchoProvider(), sleep=lambda d: None)
    pipe = Pipeline(FakeOcr(lines[:40]), svc)
    cfg = Config(engine="gemini")
    rgb = np.zeros((1080, 1920, 3), np.uint8)
    for _ in range(3): pipe.run(rgb, cfg, (0, 0), 1.0, 1.0, CancelToken())     # warm up
    gc.collect(); tracemalloc.start(); before = tracemalloc.take_snapshot(); rss0 = process_rss_mb()
    for i in range(20):
        svc.cache.clear()
        pipe.run(rgb, cfg, (0, 0), 1.0, 1.0, CancelToken())
    gc.collect(); after = tracemalloc.take_snapshot(); rss1 = process_rss_mb()
    growth = sum(s.size_diff for s in after.compare_to(before, "filename"))
    tracemalloc.stop()
    out["20 pipeline runs: python heap growth (KiB)"] = round(growth / 1024, 1)
    out["20 pipeline runs: RSS before/after (MB)"] = [round(rss0 or 0, 1), round(rss1 or 0, 1)]
    out["pipeline run (40 lines, fake OCR/provider)"] = timed(lambda: (svc.cache.clear(), pipe.run(rgb, cfg, (0, 0), 1.0, 1.0, CancelToken())), 10)

    if "--ocr" in sys.argv:
        try:
            from ocr_engine import OcrEngine
            e = OcrEngine(); t = time.perf_counter(); e.warmup(cfg); out["OCR init (ms)"] = round((time.perf_counter() - t) * 1000)
            out["OCR 1080p blank (ms)"] = timed(lambda: e.recognize(rgb, cfg), 5)
        except Exception as exc:
            out["ocr"] = f"skipped: {type(exc).__name__}: {exc}"
    else:
        out["ocr"] = "not measured (run with --ocr where rapidocr is installed)"
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
