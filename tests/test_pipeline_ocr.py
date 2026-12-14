import unittest

import numpy as np

from cache import TranslationCache
from colorsample import contrast_ratio, fallback_box_colors, sample_style
from config import Config
from errors import ErrorKind, TranslationError
from ocr_engine import MAX_SIDE, OcrEngine, downscale
from ocr_languages import available_profiles, profile_or_default
from overlay_layout import LayoutSettings, Mode, check_layout, layout
from geometry import Rect
from pipeline import Pipeline
from retry import CancelToken
from textblocks import Line
from translation_service import TranslationService
from tests.helpers import FakeProvider


class FakeOcr:
    loaded = True
    last_init_ms = 0.0
    def __init__(self, lines): self.lines = lines
    def recognize(self, rgb, cfg): return [Line(l.text, l.x, l.y, l.w, l.h, l.conf) for l in self.lines]


def make_pipeline(lines, provider):
    svc = TranslationService(TranslationCache(), lambda n, c: provider, sleep=lambda d: None)
    return Pipeline(FakeOcr(lines), svc), provider


def cfg(**kw):
    c = Config(engine="gemini", fallback_providers=[])
    for k, v in kw.items():
        setattr(c, k, v)
    return c


IMG = np.full((720, 1280, 3), (20, 40, 80), dtype=np.uint8)


class PipelineTests(unittest.TestCase):
    def test_regression_example_sentence_sent_as_one_block_and_layout_is_clean(self):
        """FAZ01 §7 regression, end to end: OCR -> grouping -> provider -> overlay layout."""
        lines = [Line("All game files have been verified successfully. You can now launch the", 100, 100, 520, 22, .97),
                 Line("game and enjoy an improved gaming experience.", 100, 126, 340, 22, .96),
                 Line("Play", 100, 300, 60, 24, .95)]
        pipe, prov = make_pipeline(lines, FakeProvider("gemini"))
        res = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        sent = [i.text for i in prov.calls[0]]
        self.assertIn("All game files have been verified successfully. You can now launch the game and enjoy an improved gaming experience.", sent)
        self.assertEqual(len(res.items), 2)
        for mode in Mode:
            lay = layout(res.items, Rect(0, 0, 1280, 720), LayoutSettings(mode=mode))
            self.assertEqual(check_layout(lay, Rect(0, 0, 1280, 720)), [])

    def test_target_language_text_never_sent(self):
        lines = [Line("Tüm oyun dosyaları başarıyla doğrulandı. Artık oyunu başlatabilirsiniz.", 100, 100, 600, 22, .97),
                 Line("Welcome to the game, we hope you enjoy it a lot.", 100, 300, 500, 22, .97),
                 Line("1920x1080", 100, 400, 100, 22, .97), Line("RTX4090", 100, 450, 100, 22, .97)]
        pipe, prov = make_pipeline(lines, FakeProvider("gemini"))
        res = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        sent = [i.text for c in prov.calls for i in c]
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith("Welcome"))
        self.assertEqual(len(res.items), 1)

    def test_nothing_to_translate_never_calls_provider(self):
        lines = [Line("Tüm oyun dosyaları başarıyla doğrulandı. Artık oyunu başlatabilirsiniz.", 100, 100, 600, 22, .97)]
        pipe, prov = make_pipeline(lines, FakeProvider("gemini"))
        res = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        self.assertEqual(prov.calls, [])
        self.assertEqual(res.message, "No text requiring translation was found.")
        self.assertEqual(res.timings.outcome, "nothing_to_translate")

    def test_no_text_detected(self):
        pipe, prov = make_pipeline([], FakeProvider("gemini"))
        res = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        self.assertEqual(res.message, "No text was detected in the selected area.")

    def test_coordinates_mapped_to_overlay_space(self):
        lines = [Line("Welcome to the game, we hope you enjoy it a lot.", 200, 100, 400, 40, .97)]
        pipe, _ = make_pipeline(lines, FakeProvider("gemini"))
        res = pipe.run(IMG, cfg(), (100.0, 50.0), 2.0, 2.0, CancelToken())
        r = res.items[0].rect
        self.assertEqual((r.x, r.y, r.w, r.h), (200.0, 100.0, 200.0, 20.0))
        self.assertEqual(res.items[0].line_h, 20.0)

    def test_provider_error_propagates_typed(self):
        lines = [Line("Welcome to the game, we hope you enjoy it a lot.", 100, 100, 400, 22, .97)]
        pipe, _ = make_pipeline(lines, FakeProvider("gemini", script=[TranslationError(ErrorKind.AUTH)]))
        with self.assertRaises(TranslationError) as cm:
            pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        self.assertIs(cm.exception.kind, ErrorKind.AUTH)

    def test_cancel_before_translation(self):
        lines = [Line("Welcome to the game, we hope you enjoy it a lot.", 100, 100, 400, 22, .97)]
        pipe, prov = make_pipeline(lines, FakeProvider("gemini"))
        token = CancelToken(); token.cancel()
        with self.assertRaises(TranslationError) as cm:
            pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, token)
        self.assertIs(cm.exception.kind, ErrorKind.CANCELLED)
        self.assertEqual(prov.calls, [])

    def test_second_run_served_from_cache(self):
        lines = [Line("Welcome to the game, we hope you enjoy it a lot.", 100, 100, 400, 22, .97)]
        pipe, prov = make_pipeline(lines, FakeProvider("gemini"))
        a = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        b = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken())
        self.assertEqual(len(prov.calls), 1)
        self.assertEqual((a.timings.cache_hits, b.timings.cache_hits), (0, 1))

    def test_timings_recorded(self):
        lines = [Line("Welcome to the game, we hope you enjoy it a lot.", 100, 100, 400, 22, .97)]
        pipe, _ = make_pipeline(lines, FakeProvider("gemini"))
        t = pipe.run(IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken()).timings
        self.assertEqual((t.outcome, t.blocks, t.translated_blocks, t.provider), ("ok", 1, 1, "gemini"))
        self.assertGreater(t.total_ms, 0)


class ColorTests(unittest.TestCase):
    def text_image(self, bg=(30, 60, 120), fg=(255, 255, 255), fill=0.15, noise=0):
        rng = np.random.default_rng(1)
        img = np.zeros((80, 240, 3), dtype=np.uint8); img[:] = bg
        if noise:
            img = np.clip(img + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8)
        ys, xs = np.nonzero(rng.random((30, 160)) < fill)
        img[25 + ys, 40 + xs] = fg
        return img

    def test_flat_background_and_text_colour(self):
        s = sample_style(self.text_image(), (40, 25, 160, 30))
        self.assertTrue(s.flat)
        self.assertTrue(all(abs(a - b) <= 3 for a, b in zip(s.bg, (30, 60, 120))))
        self.assertGreater(s.fg[0], 200)
        self.assertGreaterEqual(contrast_ratio(s.fg, s.bg), 3.0)

    def test_noisy_background_not_flat(self):
        s = sample_style(self.text_image(noise=45), (40, 25, 160, 30))
        self.assertFalse(s.flat)
        bg, fg = fallback_box_colors(s)
        self.assertGreaterEqual(contrast_ratio(fg, bg), 4.5)

    def test_low_contrast_text_gets_readable_colour(self):
        s = sample_style(self.text_image(fg=(35, 62, 122)), (40, 25, 160, 30))
        self.assertGreaterEqual(contrast_ratio(s.fg, s.bg), 3.0)

    def test_box_at_image_edge_does_not_crash(self):
        s = sample_style(self.text_image(), (0, 0, 240, 80))
        self.assertIsNotNone(s.bg)
        sample_style(self.text_image(), (230, 70, 50, 50))

    def test_bold_estimate(self):
        self.assertTrue(sample_style(self.text_image(fill=0.6), (40, 25, 160, 30)).bold)
        self.assertFalse(sample_style(self.text_image(fill=0.1), (40, 25, 160, 30)).bold)


class OcrEngineTests(unittest.TestCase):
    class Rapid:
        def __init__(self): self.seen = None
        def __call__(self, img):
            self.seen = img.shape
            h, w = img.shape[:2]
            return [([[10, 10], [w - 10, 10], [w - 10, 50], [10, 50]], "Hello world", "0.93"),
                    ([[10, 60], [100, 60], [100, 90], [10, 90]], "low", 0.2)], None

    def engine(self):
        e = OcrEngine(); fake = self.Rapid()
        e._rapid, e._rapid_profile = ("legacy", fake), "default"
        return e, fake

    def test_boxes_converted_and_confidence_kept(self):
        e, fake = self.engine()
        lines = e.recognize(np.zeros((300, 600, 3), np.uint8), Config())
        self.assertEqual(len(lines), 2)
        self.assertEqual((lines[0].x, lines[0].y, lines[0].w, lines[0].h), (10, 10, 580, 40))
        self.assertAlmostEqual(lines[0].conf, 0.93)
        self.assertEqual(fake.seen, (300, 600, 3))

    def test_large_capture_downscaled_and_scaled_back(self):
        e, fake = self.engine()
        big = np.zeros((2160, 3840, 3), np.uint8)
        lines = e.recognize(big, Config())
        self.assertLessEqual(max(fake.seen[:2]), MAX_SIDE)
        scale = MAX_SIDE / 3840
        self.assertAlmostEqual(lines[0].x, 10 / scale, delta=1.0)
        self.assertAlmostEqual(lines[0].w, (fake.seen[1] - 20) / scale, delta=1.0)

    def test_downscale_noop_for_small(self):
        img = np.zeros((100, 100, 3), np.uint8)
        out, s = downscale(img)
        self.assertEqual((s, out.shape), (1.0, img.shape))

    def test_unload_releases_model(self):
        e, _ = self.engine()
        self.assertTrue(e.loaded)
        self.assertTrue(e.unload())
        self.assertFalse(e.loaded)
        self.assertFalse(e.unload())

    def test_language_profiles_never_advertise_unavailable_models(self):
        self.assertEqual([p.key for p in available_profiles(False)], ["default"])
        self.assertIn("japan", [p.key for p in available_profiles(True)])
        self.assertEqual(profile_or_default("nope").key, "default")
        self.assertFalse(profile_or_default("default").needs_download)


if __name__ == "__main__":
    unittest.main()
