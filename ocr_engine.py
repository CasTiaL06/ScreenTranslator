"""OCR back-ends (RapidOCR default, optional Tesseract). Qt-free: works on numpy RGB arrays."""
from __future__ import annotations

import gc
import logging
import threading
import time

import numpy as np

from ocr_languages import profile_or_default
from textblocks import Line

log = logging.getLogger("screen_translator.ocr")

MAX_SIDE = 2200          # larger captures are downscaled before OCR; boxes are scaled back


class OcrError(Exception):
    pass


def downscale(rgb: np.ndarray, max_side: int = MAX_SIDE) -> tuple[np.ndarray, float]:
    h, w = rgb.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return rgb, 1.0
    scale = max_side / longest
    new = (max(1, int(w * scale)), max(1, int(h * scale)))
    try:
        import cv2                                                  # shipped with rapidocr's dependencies
        return cv2.resize(rgb, new, interpolation=cv2.INTER_AREA), scale
    except ImportError:
        pass
    try:
        from PIL import Image
        return np.asarray(Image.fromarray(rgb).resize(new, Image.LANCZOS)), scale
    except ImportError:
        log.warning("no image library for downscaling; running OCR at full size")
        return rgb, 1.0


class OcrEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rapid = None
        self._rapid_profile = None
        self.last_used = 0.0
        self.last_init_ms = 0.0
        self.load_count = 0

    @property
    def loaded(self) -> bool:
        return self._rapid is not None

    # -- lifecycle -------------------------------------------------------------------------------
    def warmup(self, cfg) -> float:
        if cfg.ocr_engine == "rapidocr":
            self._get_rapid(cfg)
        return self.last_init_ms

    def unload(self) -> bool:
        with self._lock:
            had = self._rapid is not None
            self._rapid = None
            self._rapid_profile = None
        if had:
            gc.collect()
            log.info("OCR model unloaded")
        return had

    def idle_seconds(self) -> float:
        return time.monotonic() - self.last_used if self.last_used else 0.0

    def _get_rapid(self, cfg):
        profile = profile_or_default(getattr(cfg, "ocr_profile", "default"))
        with self._lock:
            if self._rapid is not None and self._rapid_profile == profile.key:
                return self._rapid
            t0 = time.perf_counter()
            kind, engine = self._create_rapid(profile)
            self._rapid, self._rapid_profile = (kind, engine), profile.key
            self.last_init_ms = (time.perf_counter() - t0) * 1000.0
            self.load_count += 1
            log.info("OCR model loaded in %.0f ms (profile=%s)", self.last_init_ms, profile.key)
            return self._rapid

    @staticmethod
    def _create_rapid(profile):
        if profile.rapid_lang is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
                return "legacy", RapidOCR()
            except ImportError:
                pass
        try:
            from rapidocr import RapidOCR
            if profile.rapid_lang is None:
                return "new", RapidOCR()
            return "new", RapidOCR(params={"Rec.lang_type": profile.rapid_lang})
        except ImportError as exc:
            raise OcrError("RapidOCR is not installed (pip install rapidocr-onnxruntime).") from exc

    # -- recognition -----------------------------------------------------------------------------
    def recognize(self, rgb: np.ndarray, cfg) -> list[Line]:
        small, scale = downscale(rgb)
        if cfg.ocr_engine == "tesseract":
            lines = self._tesseract(small, cfg)
        else:
            lines = self._rapidocr(small, cfg)
        self.last_used = time.monotonic()
        if scale != 1.0:
            for l in lines:
                l.x /= scale; l.y /= scale; l.w /= scale; l.h /= scale
        return lines

    def _rapidocr(self, rgb: np.ndarray, cfg) -> list[Line]:
        kind, engine = self._get_rapid(cfg)
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        if kind == "legacy":
            result, _ = engine(bgr)
            items = [(b, t, float(s)) for b, t, s in (result or [])]
        else:
            out = engine(bgr)
            boxes = getattr(out, "boxes", None)
            items = [] if boxes is None else list(zip(boxes, out.txts, out.scores))
        lines = []
        for box, text, score in items:
            pts = np.asarray(box, dtype=float)
            x0, y0 = pts.min(axis=0); x1, y1 = pts.max(axis=0)
            lines.append(Line(str(text), float(x0), float(y0), float(x1 - x0), float(y1 - y0), float(score)))
        return lines

    def _tesseract(self, rgb: np.ndarray, cfg) -> list[Line]:
        try:
            import pytesseract
            from PIL import Image
        except ImportError as exc:
            raise OcrError("Tesseract backend needs: pip install pytesseract Pillow (and the Tesseract program).") from exc
        try:
            d = pytesseract.image_to_data(Image.fromarray(rgb), lang=cfg.tesseract_langs,
                                          output_type=pytesseract.Output.DICT)
        except Exception as exc:
            raise OcrError(f"Tesseract failed: {type(exc).__name__}") from exc
        grouped: dict[tuple, list[tuple]] = {}
        for i, word in enumerate(d["text"]):
            word = str(word).strip()
            try:
                conf = float(d["conf"][i])
            except ValueError:
                continue
            if not word or conf < 0:
                continue
            key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            grouped.setdefault(key, []).append((word, d["left"][i], d["top"][i], d["width"][i], d["height"][i], conf / 100.0))
        lines = []
        for words in grouped.values():
            x0 = min(w[1] for w in words); y0 = min(w[2] for w in words)
            x1 = max(w[1] + w[3] for w in words); y1 = max(w[2] + w[4] for w in words)
            lines.append(Line(" ".join(w[0] for w in words), x0, y0, x1 - x0, y1 - y0,
                              sum(w[5] for w in words) / len(words)))
        return lines
