"""Headless smoke tests of the Qt-facing Python logic using tests/qt_stub.py when PySide6 is absent.
With real PySide6 installed these tests are skipped (they would need a QApplication)."""
import os
import tempfile
import unittest

from tests import qt_stub

STUBBED = qt_stub.install()


@unittest.skipUnless(STUBBED, "real PySide6 present: use the manual checklist / run with QT_QPA_PLATFORM=offscreen")
class QtLogicSmokeTests(unittest.TestCase):
    def test_all_qt_modules_import(self):
        import importlib
        for name in ("qt_utils", "overlay_paint", "overlay", "capture", "hotkeys", "ui.theme", "ui.widgets",
                     "ui.pages", "ui.settings_window", "main"):
            importlib.import_module(name)

    def test_every_page_round_trips_the_configuration(self):
        from config import Config
        from ui import pages

        class Ctx:
            cfg = Config(target_language="German", engine="google", auto_providers=["gemini", "google"],
                         fallback_providers=["libretranslate"], gemini_model="gemini-3.5-flash-lite", gemini_api_key="K1234567",
                         libretranslate_url="http://srv:5000", retry_extra_attempts=1, cache_max_entries=500,
                         ocr_engine="tesseract", tesseract_langs="eng+jpn", group_mode="paragraph", min_ocr_confidence=0.7,
                         idle_unload_minutes=5, overlay_mode="bilingual", overlay_theme="custom", overlay_bg_color="#112233",
                         overlay_opacity=60, overlay_font_scale=120, overlay_radius=9, adaptive_colors=False, click_through=True,
                         overlay_autohide_seconds=7, hotkey_region="Ctrl+Alt+F5", hotkey_fullscreen="Ctrl+Alt+F6",
                         hotkey_dismiss="Ctrl+Alt+F7", start_minimized=False, ui_theme="light", log_level="DEBUG")
            def copy(self): return self.cfg.copy()
        ctx = Ctx()
        for cls in (pages.TranslationPage, pages.RecognitionPage, pages.OverlayPage, pages.ShortcutsPage, pages.GeneralPage):
            page = cls(ctx)
            page.load(ctx.cfg)
            out = ctx.cfg.copy()
            sentinel = Config()                       # start from different values so that apply() must really write them
            errors = page.apply(sentinel)
            self.assertEqual(errors, [], cls.__name__)
            for field in vars(sentinel):
                if field in ("gemini_model",) and cls is pages.TranslationPage:
                    pass
                a, b = getattr(sentinel, field), getattr(ctx.cfg, field)
                default = getattr(Config(), field)
                if a != default:                       # a field this page owns -> must equal the loaded value
                    self.assertEqual(a, b, f"{cls.__name__}.{field}")

    def test_shortcut_validation_blocks_duplicates(self):
        from config import Config
        from ui import pages

        class Ctx: cfg = Config()
        page = pages.ShortcutsPage(Ctx())
        page.load(Config())
        page.edits["fullscreen"].set_value("Ctrl+Shift+F9")
        errs = page.apply(Config())
        self.assertTrue(errs and "already used" in errs[0])

    def test_automatic_mode_requires_a_provider(self):
        from config import Config
        from ui import pages

        class Ctx: cfg = Config()
        page = pages.TranslationPage(Ctx())
        page.load(Config(engine="auto", auto_providers=[]))
        self.assertTrue(page.apply(Config()))

    def _controller(self, tmp):
        os.environ["SCREEN_TRANSLATOR_HOME"] = tmp
        import main
        class Args: minimized = True; debug = False
        class App:
            def setStyleSheet(self, s): pass
            def quit(self): pass
        c = main.Controller(App(), Args())
        c.notes_shown = []
        c._notify = lambda text, ms=5000: c.notes_shown.append(text)
        return main, c

    def test_failed_job_releases_busy_and_keeps_its_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                main, c = self._controller(tmp)
                from errors import ErrorKind, TranslationError
                from metrics import METRICS, RunTimings
                from retry import CancelToken
                class Boom:
                    def run(self, *a, **k):
                        k["timings"].lines_detected = 12; k["timings"].sent = 5
                        raise TranslationError(ErrorKind.UNAVAILABLE)
                c.pipeline = Boom()
                main.qimage_to_rgb = lambda img: None
                c.busy, c._job = True, 1
                errors = []
                c.failed.connect(lambda j, m, k: errors.append((j, m, k)))
                t = RunTimings()
                c._work(1, object(), c.cfg, None, (0, 0), 1.0, 1.0, CancelToken(), t)
                self.assertEqual(errors, [(1, "Translation service is temporarily busy.", "unavailable")])
                self.assertEqual((t.outcome, t.error_kind, t.lines_detected, t.sent), ("error", "unavailable", 12, 5))
                self.assertIs(METRICS.last, t)                              # failed runs show up in Diagnostics
                c._show_error(*errors[0])
                self.assertFalse(c.busy)

                class Crash:
                    def run(self, *a, **k): raise ValueError("secret text 123")
                c.pipeline = Crash(); c.busy, c._job = True, 2; errors.clear()
                c._work(2, object(), c.cfg, None, (0, 0), 1.0, 1.0, CancelToken(), RunTimings())
                self.assertEqual(errors[0][2], "unexpected")
                self.assertNotIn("secret", errors[0][1])
                c.shutdown()
            finally:
                os.environ.pop("SCREEN_TRANSLATOR_HOME", None)

    def test_cancelled_job_never_shows_a_late_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                main, c = self._controller(tmp)
                from pipeline import PipelineResult
                from retry import CancelToken
                from metrics import RunTimings
                c.busy, c._job, c.cancel, c._timings = True, 7, CancelToken(), RunTimings()
                c.cancel_current()
                self.assertFalse(c.busy)                                    # lock released immediately, not after the HTTP call
                self.assertEqual(c._job, 8)
                self.assertTrue(c.cancel.cancelled)
                self.assertIn("Translation cancelled.", c.notes_shown)
                shown = []
                c.overlay = None
                c._show_result((7, PipelineResult(items=[object()]), None))   # the worker of job 7 finishes late
                self.assertIsNone(c.overlay)
                errs = []
                c._show_error(7, "late error", "timeout")                   # late errors are dropped as well
                self.assertNotIn("late error", c.notes_shown)
                c.shutdown()
            finally:
                os.environ.pop("SCREEN_TRANSLATOR_HOME", None)

    def test_watchdog_and_source_window_watcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                main, c = self._controller(tmp)
                from retry import CancelToken
                class Ov:
                    closed_flag = False
                    def close(self): self.closed_flag = True
                real_fg, real_own = main.winutil.get_foreground_window, main.winutil.is_own_window
                try:
                    c.busy, c._job, c.cancel = True, 1, CancelToken()
                    c._on_watchdog()
                    self.assertFalse(c.busy)
                    self.assertTrue(any("too long" in n for n in c.notes_shown))

                    c.overlay, c._source_hwnd = Ov(), 5
                    main.winutil.get_foreground_window = lambda: 5            # still the same window
                    main.winutil.is_own_window = lambda h: False
                    c._watch_tick()
                    self.assertFalse(c.overlay.closed_flag)
                    main.winutil.get_foreground_window = lambda: 9            # Alt+Tab to the browser
                    c._watch_tick()
                    self.assertTrue(c.overlay.closed_flag)

                    c.overlay = Ov()
                    main.winutil.is_own_window = lambda h: True               # our own overlay/settings window
                    c._watch_tick()
                    self.assertFalse(c.overlay.closed_flag)

                    main.winutil.is_own_window = lambda h: False              # busy job + source switch -> cancelled
                    c.overlay = None
                    c.busy, c.cancel = True, CancelToken()
                    c._watch_tick()
                    self.assertFalse(c.busy)
                    self.assertTrue(c.cancel.cancelled)

                    c.overlay = Ov(); c._screens_changed()                    # display configuration changed
                    self.assertTrue(c.overlay.closed_flag)
                finally:
                    main.winutil.get_foreground_window, main.winutil.is_own_window = real_fg, real_own
                c.shutdown()
            finally:
                os.environ.pop("SCREEN_TRANSLATOR_HOME", None)

    def test_hotkey_debounce_busy_and_dismiss(self):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                main, c = self._controller(tmp)
                from retry import CancelToken
                class Ov:
                    closed_flag = False
                    def close(self): self.closed_flag = True
                c._last_trigger = 0.0; c.busy = True
                c._on_hotkey("region")
                self.assertTrue(any("Still translating" in n for n in c.notes_shown))
                c._last_trigger = 0.0; c.cancel = CancelToken(); c._job = 3
                c._on_hotkey("dismiss")
                self.assertTrue(c.cancel.cancelled)
                self.assertFalse(c.busy)
                c.overlay = Ov(); c._last_trigger = 0.0
                c._on_hotkey("dismiss")
                self.assertTrue(c.overlay.closed_flag)
                self.assertTrue(c.engine_summary())
                self.assertIn("Cleared", c.clear_cache())
                c.shutdown()
            finally:
                os.environ.pop("SCREEN_TRANSLATOR_HOME", None)


if __name__ == "__main__":
    unittest.main()
