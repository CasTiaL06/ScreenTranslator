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

    def test_controller_flow_with_fakes(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["SCREEN_TRANSLATOR_HOME"] = tmp
            try:
                import main
                from errors import ErrorKind, TranslationError
                from retry import CancelToken

                class Args: minimized = True; debug = False
                class App:
                    def setStyleSheet(self, s): pass
                    def quit(self): self.quit_called = True
                c = main.Controller(App(), Args())
                notes = []
                c._notify = lambda text, ms=5000: notes.append(text)

                # error mapping from the worker
                class Boom:
                    def run(self, *a, **k): raise TranslationError(ErrorKind.UNAVAILABLE)
                c.pipeline = Boom()
                c.busy = True
                errors = []
                c.failed.connect(lambda m, k: errors.append((m, k)))
                main.qimage_to_rgb = lambda img: None
                c._work(object(), c.cfg, None, (0, 0), 1.0, 1.0, CancelToken(), 0.0)
                self.assertEqual(errors, [("Translation service is temporarily busy.", "unavailable")])
                c._show_error(*errors[0])
                self.assertFalse(c.busy)

                class Crash:
                    def run(self, *a, **k): raise ValueError("secret text 123")
                c.pipeline = Crash()
                errors.clear()
                c._work(object(), c.cfg, None, (0, 0), 1.0, 1.0, CancelToken(), 0.0)
                self.assertEqual(errors[0][1], "unexpected")
                self.assertNotIn("secret", errors[0][0])                   # internals never reach the user

                # debounce, busy state and dismiss
                class Ov:
                    closed_flag = False
                    def close(self): self.closed_flag = True
                c._last_trigger = 0.0
                c.busy = True
                c._on_hotkey("region")
                self.assertTrue(any("Still translating" in n for n in notes))
                c._last_trigger = 0.0
                c.cancel = CancelToken()
                c._on_hotkey("dismiss")
                self.assertTrue(c.cancel.cancelled)
                c.busy = False
                c.overlay = Ov()
                c._last_trigger = 0.0
                c._on_hotkey("dismiss")
                self.assertTrue(c.overlay.closed_flag)
                c._last_trigger = 0.0
                n_before = len(notes)
                c._on_hotkey("dismiss"); c._on_hotkey("dismiss")          # second one inside the debounce window
                c.quit()
                self.assertTrue(c.quitting)
                self.assertTrue(c.engine_summary())
                self.assertIn("Cleared", c.clear_cache())
                c.shutdown()
            finally:
                os.environ.pop("SCREEN_TRANSLATOR_HOME", None)


if __name__ == "__main__":
    unittest.main()
