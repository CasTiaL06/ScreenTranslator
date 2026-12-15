"""Screen Translator v0.2 - tray app: hotkey -> capture -> OCR -> translate -> overlay."""
from __future__ import annotations

import argparse
import logging
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QDir, QLockFile, QObject, QRect, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QCursor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import paths
import winutil
from cache import TranslationCache
from capture import RegionSelector
from config import load_config
from errors import ErrorKind, TranslationError
from geometry import Rect, logical_to_pixel, scale_factors
from hotkeys import HotkeyService
from log_setup import get_logger, setup_logging
from metrics import METRICS, RunTimings, Stopwatch
from ocr_engine import OcrEngine, OcrError
from overlay import ResultOverlay, Toast
from overlay_layout import LayoutSettings, Mode, layout
from pipeline import Pipeline
from providers import build_provider
from qt_utils import make_app_icon, qimage_to_rgb, qt_measure
from retry import CancelToken
from translation_service import ProviderHealth, TranslationService
from ui import theme
from ui.settings_window import SettingsWindow
from version import APP_NAME, __version__

_T0 = time.perf_counter()
log = get_logger("app")
HOTKEY_NAMES = {"region": "Select area", "fullscreen": "Whole screen", "dismiss": "Close overlay"}


class Controller(QObject):
    result_ready = Signal(object)          # (job id, PipelineResult, QRect geometry)
    failed = Signal(int, str, str)         # job id, user message, error kind
    status = Signal(str)                   # progress text (e.g. retrying)

    def __init__(self, app: QApplication, args) -> None:
        super().__init__()
        self.app = app
        self.quitting = False
        loaded = load_config()
        self.cfg = loaded.config
        self.first_run = loaded.first_run
        self.notes = loaded.notes
        setup_logging(self.cfg.log_level, paths.log_dir(), console=args.debug)
        log.info("%s %s starting (python %s, %s, portable=%s)", APP_NAME, __version__, platform.python_version(),
                 platform.platform(), paths.is_portable())
        for n in self.notes:
            log.info("config note: %s", n)

        theme.set_theme(self.cfg.ui_theme)
        app.setStyleSheet(theme.stylesheet())

        self.cache = TranslationCache(self.cfg.cache_max_entries)
        self.ocr = OcrEngine()
        self.service = TranslationService(self.cache, lambda name, cfg: build_provider(name, cfg), ProviderHealth())
        self.pipeline = Pipeline(self.ocr, self.service)
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="st")   # a hung request must not block the next job
        self.toast = Toast()
        self.selector: RegionSelector | None = None
        self.overlay: ResultOverlay | None = None
        self.busy = False
        self.cancel = CancelToken()
        self._prev_hwnd = 0
        self._capture_ms = 0.0
        self._last_trigger = 0.0
        self._job = 0                       # bumped on start AND cancel: results of older jobs are dropped
        self._timings: RunTimings | None = None
        self._source_hwnd = 0               # window the translation belongs to (0 = unknown / our own)
        self._no_focus = False              # source is full screen: never take focus from it
        self._overlay_geo: QRect | None = None
        self._overlay_screen = None
        self._screens_hooked: set = set()
        self._watch = QTimer(self)
        self._watch.setInterval(400)
        self._watch.timeout.connect(self._watch_tick)
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._on_watchdog)
        gapp = QGuiApplication.instance()
        for sig in ("screenAdded", "screenRemoved", "primaryScreenChanged"):
            getattr(gapp, sig).connect(self._screens_changed)

        self.result_ready.connect(self._show_result)
        self.failed.connect(self._show_error)
        self.status.connect(self._show_status)

        self.hotkeys = HotkeyService(self)
        self.hotkeys.triggered.connect(self._on_hotkey)

        self.window = SettingsWindow(self)
        self.window.saved.connect(self._on_saved)
        self._build_tray()
        self._apply_hotkeys(announce=True)

        self._idle = QTimer(self)
        self._idle.setInterval(60_000)
        self._idle.timeout.connect(self._maybe_unload_ocr)
        self._idle.start()

        if self.first_run or not (self.cfg.start_minimized or args.minimized):
            QTimer.singleShot(200, self.show_window)
        if self.cfg.api_key:
            self.pool.submit(self._prewarm_model)       # resolve the Gemini model in the background (no RAM cost)
        METRICS.startup_ms = (time.perf_counter() - _T0) * 1000.0
        log.info("ready in %.0f ms", METRICS.startup_ms)
        if any("WARNING" in n for n in self.notes):
            QTimer.singleShot(800, lambda: self._notify("Your API key could not be moved to secure storage. See Settings."))

    # ---------------------------------------------------------------- context API used by the UI
    def hotkey_status(self) -> dict:
        return self.hotkeys.status

    def engine_summary(self) -> str:
        cfg = self.cfg
        if cfg.engine == "auto":
            return "Automatic (" + ", ".join(cfg.auto_providers or ["none selected"]) + ")"
        names = {"gemini": "Gemini API", "google": "Google Translate (unofficial)", "libretranslate": "LibreTranslate",
                 "argos": "Argos (local)"}
        extra = " + fallback: " + ", ".join(cfg.fallback_providers) if cfg.fallback_providers else ""
        warn = " — API key missing" if cfg.engine == "gemini" and not cfg.api_key else ""
        return names.get(cfg.engine, cfg.engine) + extra + warn

    def clear_cache(self) -> str:
        n = self.cache.stats()["entries"]
        self.cache.clear()
        return f"Cleared {n} cached translation(s)."

    def unload_ocr(self) -> str:
        return "OCR model unloaded." if self.ocr.unload() else "OCR model was not loaded."

    def open_logs(self) -> None:
        d = paths.log_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def quick_translate(self, full: bool) -> None:
        self.window.hide()                                  # keep our own window out of the screenshot
        QTimer.singleShot(300, lambda: self._trigger(full))

    # ---------------------------------------------------------------- tray / window
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_app_icon(), self.app)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        self.act_open = QAction("Open Screen Translator", menu)
        self.act_region = QAction("Translate selected area", menu)
        self.act_full = QAction("Translate whole screen", menu)
        self.act_cancel = QAction("Cancel current translation", menu)
        act_quit = QAction("Quit", menu)
        self.act_open.triggered.connect(self.show_window)
        self.act_region.triggered.connect(lambda: self.quick_translate(False))
        self.act_full.triggered.connect(lambda: self.quick_translate(True))
        self.act_cancel.triggered.connect(lambda *_: self.cancel_current())   # triggered(bool) must not become `reason`
        act_quit.triggered.connect(self.quit)
        for a in (self.act_open, None, self.act_region, self.act_full, self.act_cancel, None, act_quit):
            menu.addSeparator() if a is None else menu.addAction(a)
        self._menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    @Slot()
    def show_window(self) -> None:
        self.window.reload() if not self.window.isVisible() else None
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _notify(self, text: str, ms: int = 5000) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.toast.show_message(text, screen.geometry(), ms)

    # ---------------------------------------------------------------- settings / hotkeys
    def _apply_hotkeys(self, announce: bool = False) -> None:
        cfg = self.cfg
        mapping = {"region": cfg.hotkey_region, "fullscreen": cfg.hotkey_fullscreen, "dismiss": cfg.hotkey_dismiss}
        status = self.hotkeys.apply(mapping)
        self.act_region.setText(f"Translate selected area ({cfg.hotkey_region})")
        self.act_full.setText(f"Translate whole screen ({cfg.hotkey_fullscreen})")
        bad = {k: r.message for k, r in status.items() if not r.ok}
        log.info("hotkeys registered: %s", {k: r.ok for k, r in status.items()})
        if bad:
            text = "; ".join(f"{HOTKEY_NAMES[k]} ({mapping[k]}): {m}" for k, m in bad.items())
            self.tray.showMessage("Shortcut not active", text + ". Change it in Settings > Shortcuts.",
                                  QSystemTrayIcon.MessageIcon.Warning, 8000)
            QTimer.singleShot(400, lambda: self._notify("Shortcut not active: " + text, 7000))

    def _on_saved(self, cfg) -> None:
        old, self.cfg = self.cfg, cfg
        theme.set_theme(cfg.ui_theme)
        self.app.setStyleSheet(theme.stylesheet())
        self.window.retheme()
        self.cache.resize(cfg.cache_max_entries)
        setup_logging(cfg.log_level, paths.log_dir())
        if (old.ocr_engine, old.ocr_profile) != (cfg.ocr_engine, cfg.ocr_profile):
            self.ocr.unload()
        if old.target_language != cfg.target_language:
            pass                                            # cache keys include the target language already
        self._apply_hotkeys()
        if old.start_with_windows != cfg.start_with_windows:
            if getattr(sys, "frozen", False):
                if not winutil.set_start_with_windows(cfg.start_with_windows, sys.executable):
                    self._notify("Could not change the Windows startup setting.")
            else:
                self._notify("Start with Windows is available in the installed / portable build.")
        log.info("settings saved")

    # ---------------------------------------------------------------- hotkey actions
    @Slot(str)
    def _on_hotkey(self, action: str) -> None:
        now = time.monotonic()
        if now - self._last_trigger < 0.3:
            return                                          # key auto-repeat / double fire
        self._last_trigger = now
        if action == "dismiss":
            self.dismiss()
        elif action in ("region", "fullscreen"):
            self._trigger(action == "fullscreen")

    def dismiss(self) -> None:
        if self.overlay is not None:
            self.overlay.close()
        elif self.busy:
            self.cancel_current()
        elif self.selector is not None:
            self.selector.close()

    # ---- job lifecycle -----------------------------------------------------------------------
    def _finish_job(self) -> None:
        """Single place that releases the busy state (success, error, cancel, timeout)."""
        self.busy = False
        self._watchdog.stop()
        self.toast.hide()
        if self.overlay is None:
            self._watch.stop()

    @Slot()
    def cancel_current(self, reason: str = "Translation cancelled.") -> None:
        if not self.busy:
            return
        self.cancel.cancel()
        self._job += 1                                   # whatever the worker still produces is now stale
        t = self._timings
        if t is not None:
            t.outcome, t.error_kind = "cancelled", "cancelled"
            METRICS.record(t)
        self._finish_job()
        self._notify(reason, 2500)
        if not self._no_focus:
            winutil.restore_foreground_window(self._prev_hwnd)

    def _on_watchdog(self) -> None:
        if self.busy:
            log.warning("translation watchdog fired")
            self.cancel_current("Translation took too long and was stopped.")

    def _watch_tick(self) -> None:
        """Runs every 400 ms ONLY while a job or an overlay exists. Cheap polling, no hooks, no screen capture."""
        if not (self.busy or self.overlay is not None):
            self._watch.stop()
            return
        src = self._source_hwnd
        if src:
            fg = winutil.get_foreground_window()
            if winutil.foreground_changed(src, fg, winutil.is_own_window(fg) if fg else False):
                self._source_gone("Translation closed: you switched to another window.")
                return
            if winutil.window_state(src) != "ok":
                self._source_gone("Translation closed: the source window was minimized or closed.")
                return
        if self.overlay is not None and self._overlay_screen is not None:
            try:
                if self._overlay_screen.geometry() != self._overlay_geo:
                    self._source_gone("Translation closed: the display configuration changed.")
            except RuntimeError:                         # the QScreen object is gone
                self._source_gone("Translation closed: the display configuration changed.")

    def _source_gone(self, why: str) -> None:
        log.info("source changed: %s", why)
        if self.overlay is not None:
            self.overlay.close()
        if self.busy:
            self.cancel_current(why)

    def _screens_changed(self, *_args) -> None:
        if self.overlay is not None or self.busy:
            self._source_gone("Translation closed: the display configuration changed.")

    def _hook_screen(self, screen) -> None:
        if id(screen) in self._screens_hooked:
            return
        self._screens_hooked.add(id(screen))
        screen.geometryChanged.connect(self._screens_changed)

    # ---- capture -----------------------------------------------------------------------------
    def _trigger(self, full: bool) -> None:
        if self.overlay is not None:                        # same shortcut again = toggle off
            self.overlay.close()
            return
        if self.selector is not None:
            return
        if self.busy:
            self._notify(f"Still translating… press {self.cfg.hotkey_dismiss} to cancel.", 2500)
            return

        self._prev_hwnd = winutil.get_foreground_window()
        own = winutil.is_own_window(self._prev_hwnd) if self._prev_hwnd else False
        self._source_hwnd = 0 if own else self._prev_hwnd
        self._no_focus = winutil.is_fullscreen_window(self._source_hwnd)
        self.pool.submit(self._warmup, self.cfg.copy())     # load the OCR model while the user selects
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.geometry()
        sw = Stopwatch()
        pix = screen.grabWindow(0)
        self._capture_ms = sw.lap_ms()
        if pix.isNull():
            log.error("screen capture returned an empty image")
            self._notify("Screen capture failed. If the game is in exclusive full screen, switch it to Borderless / "
                         "Windowed. (macOS: allow Screen Recording; Linux: use an X11 session.)")
            return
        pix.setDevicePixelRatio(1.0)                        # raw physical pixels from here on
        self._screen_name = screen.name()
        self._overlay_screen = screen
        self._overlay_geo = QRect(geo)
        self._hook_screen(screen)
        if full:
            self._process(pix, geo, QRect(0, 0, geo.width(), geo.height()))
            return
        sel = RegionSelector(pix, geo, no_focus=self._no_focus)
        self.selector = sel
        sel.selected.connect(lambda r: self._on_selected(pix, geo, r))
        sel.cancelled.connect(self._on_cancelled)
        sel.open()

    def _warmup(self, cfg) -> None:
        try:
            self.ocr.warmup(cfg)
        except Exception:
            log.warning("OCR warm-up failed", exc_info=False)

    def _prewarm_model(self) -> None:
        try:
            p = build_provider("gemini", self.cfg.copy())
            if p is not None and p.is_configured():
                _ = p.model_id
        except Exception:
            pass

    def _on_selected(self, pix, geo: QRect, rect: QRect) -> None:
        self.selector = None
        self._process(pix, geo, rect)

    def _on_cancelled(self) -> None:
        self.selector = None
        if not self._no_focus:
            winutil.restore_foreground_window(self._prev_hwnd)

    # ---- pipeline ----------------------------------------------------------------------------
    def _process(self, pix, geo: QRect, sel: QRect) -> None:
        try:
            sx, sy = scale_factors(pix.width(), pix.height(), geo.width(), geo.height())
            px = logical_to_pixel(Rect(sel.x(), sel.y(), sel.width(), sel.height()), sx, sy, pix.width(), pix.height())
            if px.w < 4 or px.h < 4:
                self._notify("The selected area is too small.", 2000)
                return
            crop = pix.copy(QRect(int(px.x), int(px.y), int(px.w), int(px.h))).toImage()
            t = RunTimings()
            t.capture_ms = self._capture_ms
            t.capture_info = f"{pix.width()}x{pix.height()} px, scale {sx:.2f}x{sy:.2f}, area {int(px.w)}x{int(px.h)}, {getattr(self, '_screen_name', '?')}"
            self._timings = t
            self._job += 1
            job = self._job
            self.busy = True
            self.cancel = CancelToken()
            self._notify("Recognizing and translating…", 0)
            self._watch.start()
            self._watchdog.start(int((self.cfg.operation_timeout_seconds + 5) * 1000))
            self.pool.submit(self._work, job, crop, self.cfg.copy(), geo, (px.x / sx, px.y / sy), sx, sy, self.cancel, t)
        except Exception:
            log.exception("could not start translation")
            self._finish_job()
            self._notify("Something went wrong. Details are in the log file.")

    def _work(self, job: int, crop, cfg, geo: QRect, origin, sx: float, sy: float, cancel: CancelToken, t: RunTimings) -> None:
        started = time.perf_counter()
        try:
            rgb = qimage_to_rgb(crop)
            del crop
            result = self.pipeline.run(rgb, cfg, origin, sx, sy, cancel, on_status=lambda s: job == self._job and self.status.emit(s),
                                       timings=t)
            if job != self._job or cancel.cancelled:
                return                                       # cancelled or superseded while we were working: drop silently
            self.result_ready.emit((job, result, geo))
        except TranslationError as exc:
            log.warning("translation failed: %s", exc.log_line())
            self._record_failure(job, t, started, exc.kind.value)
            if job == self._job and exc.kind is not ErrorKind.CANCELLED:
                self.failed.emit(job, exc.user_message, exc.kind.value)
        except OcrError as exc:
            log.error("ocr failed: %s", exc)
            self._record_failure(job, t, started, "ocr")
            if job == self._job:
                self.failed.emit(job, str(exc), "ocr")
        except Exception:
            log.exception("unexpected error in worker")
            self._record_failure(job, t, started, "unexpected")
            if job == self._job:
                self.failed.emit(job, "Something went wrong. Details are in the log file.", "unexpected")

    @staticmethod
    def _record_failure(job: int, t: RunTimings, started: float, kind: str) -> None:
        """Failed runs keep their numbers too (Diagnostics shows where the time went and what was counted)."""
        t.outcome = "cancelled" if kind == "cancelled" else "error"
        t.error_kind = kind
        t.total_ms = (time.perf_counter() - started) * 1000.0
        METRICS.record(t)

    @Slot(str)
    def _show_status(self, text: str) -> None:
        if self.busy:
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            self.toast.show_message(text, screen.geometry(), 0)

    @Slot(object)
    def _show_result(self, payload) -> None:
        job, result, geo = payload
        if job != self._job or not self.busy:
            return                                           # stale result (cancelled / window changed): never shown
        try:
            self._finish_job()
            t = result.timings
            if result.message:
                METRICS.record(t)
                self._notify(result.message, 3500)
                if not self._no_focus:
                    winutil.restore_foreground_window(self._prev_hwnd)
                return
            sw = Stopwatch()
            cfg = self.cfg
            lay = layout(result.items, Rect(0, 0, geo.width(), geo.height()),
                         LayoutSettings(mode=Mode(cfg.overlay_mode), font_scale=cfg.overlay_font_scale / 100.0), qt_measure,
                         extra_obstacles=result.obstacles)
            t.layout_ms = sw.lap_ms()
            t.displayed, t.panel_items = len(lay.placed) + len(lay.panel), len(lay.panel)
            hint = f"Click-through is on - press {cfg.hotkey_dismiss} to close" if cfg.click_through else ""
            self.overlay = ResultOverlay(geo, lay, cfg, self._prev_hwnd, hint, no_focus=self._no_focus)
            self.overlay.closed.connect(self._overlay_closed)
            self.overlay.open()
            self._watch.start()
            t.overlay_ms = sw.lap_ms()
            METRICS.record(t)
            log.info("done: outcome=%s lines=%d blocks=%d skipped=%d/%d sent=%d translated=%d kept=%d missing=%d suspect=%d "
                     "displayed=%d ocr=%.0fms api=%.0fms retries=%d wait=%.0fms total=%.0fms cache=%d/%d provider=%s%s",
                     t.outcome, t.lines_detected, t.blocks, t.skipped_target, t.skipped_non_linguistic, t.sent,
                     t.translated_blocks, t.unchanged_kept, t.missing, t.suspect, t.displayed, t.ocr_ms, t.api_ms, t.retries,
                     t.retry_wait_ms, t.total_ms, t.cache_hits, t.cache_hits + t.cache_misses, t.provider,
                     " fallback" if t.fallback_used else "")
            for w in lay.warnings:
                log.info("layout: %s", w)
            if result.warning:
                self._notify(result.warning, 7000)
        except Exception:
            log.exception("could not show the result")
            self._finish_job()
            self._notify("Something went wrong. Details are in the log file.")

    @Slot()
    def _overlay_closed(self) -> None:
        self.overlay = None
        if not self.busy:
            self._watch.stop()

    @Slot(int, str, str)
    def _show_error(self, job: int, message: str, kind: str) -> None:
        if job != self._job:
            return                                           # error of a cancelled/superseded job
        self._finish_job()
        self._notify(message, 6000)
        if not self._no_focus:
            winutil.restore_foreground_window(self._prev_hwnd)

    def _maybe_unload_ocr(self) -> None:
        mins = self.cfg.idle_unload_minutes
        if mins > 0 and self.ocr.loaded and not self.busy and self.ocr.idle_seconds() > mins * 60:
            self.ocr.unload()

    # ---------------------------------------------------------------- shutdown
    @Slot()
    def quit(self) -> None:
        self.quitting = True
        self.app.quit()

    def shutdown(self) -> None:
        log.info("shutting down")
        self.cancel.cancel()
        self.hotkeys.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.tray.hide()


def self_test() -> int:
    """Build/CI check: Qt imports, OCR model bundled and loadable, OCR works on a generated image.
    Writes the result to <data dir>/selftest.txt (a windowed .exe has no console)."""
    lines, ok = [f"{APP_NAME} {__version__} self-test"], True
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from config import Config
        img = Image.new("RGB", (520, 110), "white")
        ImageDraw.Draw(img).text((20, 25), "Hello World", fill="black", font=ImageFont.load_default(size=44))
        engine = OcrEngine()
        t0 = time.perf_counter()
        found = engine.recognize(np.asarray(img), Config())
        lines.append(f"ocr ok in {(time.perf_counter() - t0) * 1000:.0f} ms, init {engine.last_init_ms:.0f} ms, "
                     f"lines={len(found)} text={' | '.join(l.text for l in found)!r}")
        if not any("hello" in l.text.lower() for l in found):
            lines.append("WARNING: expected text not recognised")
    except Exception as exc:
        ok = False
        lines.append(f"FAILED: {type(exc).__name__}: {exc}")
    lines.append("RESULT: " + ("OK" if ok else "FAIL"))
    try:
        paths.data_dir().mkdir(parents=True, exist_ok=True)
        (paths.data_dir() / "selftest.txt").write_text("\n".join(lines), "utf-8")
    except OSError:
        pass
    print("\n".join(lines))
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--minimized", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args, qt_args = parser.parse_known_args()
    if args.self_test:
        return self_test()

    app = QApplication([sys.argv[0]] + qt_args)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(make_app_icon())
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ScreenTranslator.App")
        except Exception:
            pass

    lock = QLockFile(QDir.temp().filePath("screen_translator.lock"))
    if not lock.tryLock(100):
        return 0                                            # already running

    def hook(exc_type, exc, tb):
        logging.getLogger("screen_translator").critical("unhandled exception", exc_info=(exc_type, exc, tb))
    sys.excepthook = hook

    controller = Controller(app, args)
    app.aboutToQuit.connect(controller.shutdown)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
