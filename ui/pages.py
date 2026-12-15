"""Settings pages. Every page: load(cfg) -> show values, apply(cfg) -> write values (returns error strings)."""
from __future__ import annotations

import importlib.util
import os
import sys

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from config import LANGUAGES
from errors import TranslationError
from geometry import Rect
from hotkey_core import validate_hotkeys
import metrics
from metrics import METRICS, process_rss_mb
from ocr_languages import available_profiles, profile_or_default
from overlay_layout import LayoutItem, LayoutSettings, Mode, layout
from overlay_paint import draw_placed
from qt_utils import qt_measure
from ui import theme
from ui.widgets import BackgroundTask, Card, HotkeyEdit, SliderRow, StatusPill, ToggleSwitch
from version import __version__

ENGINES = [("Automatic", "auto"), ("Gemini API", "gemini"), ("Google Translate (unofficial)", "google"),
           ("LibreTranslate (self-hosted)", "libretranslate"), ("Argos Translate (local)", "argos")]
PROVIDERS = [("gemini", "Gemini API", "Uses your API key. On a billing-enabled project requests can be charged."),
             ("google", "Google Translate (unofficial)", "Sends the text to Google through an unofficial web endpoint."),
             ("libretranslate", "LibreTranslate server", "Only the server URL you enter below is contacted."),
             ("argos", "Argos Translate", "Runs locally; needs the package and language packs installed by you.")]
DEFAULT_HOTKEYS = {"region": "Ctrl+Shift+F9", "fullscreen": "Ctrl+Shift+F10", "dismiss": "Ctrl+Shift+F11"}


def combo(items, current=None) -> QComboBox:
    c = QComboBox()
    for label, data in items:
        c.addItem(label, data)
    if current is not None:
        c.setCurrentIndex(max(0, c.findData(current)))
    return c


def hbox(*widgets) -> QWidget:
    w = QWidget(); l = QHBoxLayout(w); l.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        l.addWidget(x)
    return w


def toggle_row(text: str, checked: bool = False):
    t = ToggleSwitch(checked)
    lab = QLabel(text); lab.setWordWrap(True)
    w = hbox(t, lab)
    w.layout().setSpacing(10)
    return t, w


class Page(QWidget):
    changed = Signal()
    title = ""
    subtitle = ""

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(28, 24, 28, 24)
        self.body.setSpacing(14)
        t = QLabel(self.title); t.setObjectName("PageTitle")
        self.body.addWidget(t)
        if self.subtitle:
            s = QLabel(self.subtitle); s.setObjectName("Muted"); s.setWordWrap(True)
            self.body.addWidget(s)

    def finish(self) -> None:
        self.body.addStretch(1)

    def load(self, cfg) -> None: ...
    def apply(self, cfg) -> list[str]: return []
    def refresh(self) -> None: ...

    def _wire(self, *widgets) -> None:
        for w in widgets:
            for sig in ("currentIndexChanged", "textChanged", "toggled", "valueChanged", "changed"):
                s = getattr(w, sig, None)
                if s is not None:
                    s.connect(lambda *_: self.changed.emit())
                    break


# ------------------------------------------------------------------------------------------------ Overview
class OverviewPage(Page):
    title = "Overview"
    subtitle = "Screen Translator runs in the system tray. Use the shortcuts below from any application."

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        card = Card("Status")
        self.state = StatusPill("Running", "ok")
        self.engine = QLabel(); self.target = QLabel(); self.last = QLabel(); self.last.setWordWrap(True)
        card.row("Application", self.state)
        card.row("Translation engine", self.engine)
        card.row("Target language", self.target)
        card.row("Last translation", self.last)
        self.body.addWidget(card)

        quick = Card("Quick actions")
        self.btn_region = QPushButton("Select area and translate"); self.btn_region.setProperty("variant", "primary")
        self.btn_full = QPushButton("Translate whole screen")
        self.btn_region.clicked.connect(lambda: ctx.quick_translate(False))
        self.btn_full.clicked.connect(lambda: ctx.quick_translate(True))
        quick.full(hbox(self.btn_region, self.btn_full))
        hint = QLabel("The settings window hides itself before capturing, so it never appears in the screenshot.")
        hint.setObjectName("Muted"); hint.setWordWrap(True)
        quick.full(hint)
        self.body.addWidget(quick)

        keys = Card("Shortcuts")
        self.k_region, self.k_full, self.k_dismiss = QLabel(), QLabel(), QLabel()
        keys.row("Select area", self.k_region)
        keys.row("Whole screen", self.k_full)
        keys.row("Close overlay / cancel", self.k_dismiss)
        self.body.addWidget(keys)
        self.finish()

    def refresh(self) -> None:
        cfg = self.ctx.cfg
        self.engine.setText(self.ctx.engine_summary())
        self.target.setText(cfg.target_language)
        st = self.ctx.hotkey_status()
        for label, key, text in ((self.k_region, "region", cfg.hotkey_region), (self.k_full, "fullscreen", cfg.hotkey_fullscreen),
                                 (self.k_dismiss, "dismiss", cfg.hotkey_dismiss)):
            r = st.get(key)
            suffix = "" if r is None else ("  ✓ active" if r.ok else f"  ✗ {r.message}")
            label.setText(f"{text}{suffix}")
        m = METRICS.last
        if m is None:
            self.last.setText("No translation yet.")
        else:
            outcome = {"ok": f"{m.translated_blocks} block(s) translated", "no_text": "no text detected",
                       "nothing_to_translate": "nothing needed translation"}.get(m.outcome, m.outcome)
            self.last.setText(f"{outcome} in {m.total_ms / 1000:.1f} s" + (f" via {m.provider}" if m.provider else ""))


# ------------------------------------------------------------------------------------------------ Translation
class TranslationPage(Page):
    title = "Translation"
    subtitle = "Choose the engine, the target language and what may happen when a provider fails."

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._tasks = []
        main = Card("Engine")
        self.engine = combo(ENGINES, "auto")
        self.lang = combo([(n, n) for n in LANGUAGES], "Turkish")
        main.row("Engine", self.engine)
        main.row("Target language", self.lang)
        self.auto_checks = {}
        for key, label, hint in PROVIDERS:
            cb = QCheckBox(label); cb.setToolTip(hint)
            self.auto_checks[key] = cb
        box = QWidget(); bl = QVBoxLayout(box); bl.setContentsMargins(0, 0, 0, 0); bl.setSpacing(4)
        for (key, label, hint) in PROVIDERS:
            bl.addWidget(self.auto_checks[key]); h = QLabel(hint); h.setObjectName("Muted"); h.setWordWrap(True); bl.addWidget(h)
        self.auto_holder = main.row("Automatic may use", box, "Automatic only ever uses providers ticked here. Nothing is sent anywhere else.")
        self.fallback_checks = {}
        fbox = QWidget(); fl = QVBoxLayout(fbox); fl.setContentsMargins(0, 0, 0, 0); fl.setSpacing(4)
        for key, label, _ in PROVIDERS:
            cb = QCheckBox(label); self.fallback_checks[key] = cb; fl.addWidget(cb)
        main.row("If the chosen engine fails", fbox, "Tick the providers you ALLOW as fallback. None ticked = never send text to another provider.")
        self.retries = QSpinBox(); self.retries.setRange(0, 4)
        main.row("Extra retry attempts", self.retries, "For temporary errors only (busy / rate limit / timeout). Default 2.")
        self.body.addWidget(main)

        g = Card("Gemini")
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste your Gemini API key")
        self.show_key = QPushButton("Show"); self.show_key.setCheckable(True)
        self.show_key.toggled.connect(lambda on: (self.key.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password),
                                                  self.show_key.setText("Hide" if on else "Show")))
        g.row("API key", hbox(self.key, self.show_key), "Stored in Windows Credential Manager, not in the settings file.")
        self.model = QComboBox()
        self.model.addItem("Automatic (newest stable Flash-Lite / Flash)", "")
        self.refresh_btn = QPushButton("Refresh Models")
        g.row("Model", hbox(self.model, self.refresh_btn),
              "Loaded live from your key. Being listed does not guarantee free-tier use; availability and quota depend on your Google project.")
        self.manual = QLineEdit(); self.manual.setPlaceholderText("Advanced: type a model id to override the list")
        g.row("Manual model", self.manual)
        self.test_btn = QPushButton("Test API Connection"); self.test_btn.setProperty("variant", "primary")
        self.test_status = QLabel(""); self.test_status.setWordWrap(True)
        g.full(hbox(self.test_btn))
        g.full(self.test_status)
        self.body.addWidget(g)

        adv = Card("Other engines and cache")
        self.libre = QLineEdit(); self.libre.setPlaceholderText("https://your-libretranslate-server:5000")
        adv.row("LibreTranslate URL", self.libre, "Self-hosted server you control. Public instances are not preconfigured.")
        self.cache_size = QSpinBox(); self.cache_size.setRange(100, 20000); self.cache_size.setSingleStep(100)
        adv.row("Cache size (entries)", self.cache_size, "Kept in memory only; never written to disk.")
        self.clear_btn = QPushButton("Clear Translation Cache"); self.cache_label = QLabel("")
        adv.full(hbox(self.clear_btn, self.cache_label))
        self.body.addWidget(adv)
        self.finish()

        self.refresh_btn.clicked.connect(self._refresh_models)
        self.test_btn.clicked.connect(self._test)
        self.clear_btn.clicked.connect(lambda: self.cache_label.setText(self.ctx.clear_cache()))
        self.engine.currentIndexChanged.connect(self._sync)
        self._wire(self.engine, self.lang, self.key, self.model, self.manual, self.libre, self.retries, self.cache_size,
                   *self.auto_checks.values(), *self.fallback_checks.values())

    def _sync(self) -> None:
        self.auto_holder.setVisible(self.engine.currentData() == "auto")

    def load(self, cfg) -> None:
        self.engine.setCurrentIndex(max(0, self.engine.findData(cfg.engine)))
        self.lang.setCurrentIndex(max(0, self.lang.findData(cfg.target_language)))
        for k, cb in self.auto_checks.items(): cb.setChecked(k in cfg.auto_providers)
        for k, cb in self.fallback_checks.items(): cb.setChecked(k in cfg.fallback_providers)
        self.retries.setValue(cfg.retry_extra_attempts)
        self.key.setText(cfg.gemini_api_key)
        self.manual.setText(cfg.gemini_model if self.model.findData(cfg.gemini_model) < 0 else "")
        self.model.setCurrentIndex(max(0, self.model.findData(cfg.gemini_model)))
        self.libre.setText(cfg.libretranslate_url)
        self.cache_size.setValue(cfg.cache_max_entries)
        self._sync()

    def apply(self, cfg) -> list[str]:
        cfg.engine = self.engine.currentData()
        cfg.target_language = self.lang.currentData()
        cfg.auto_providers = [k for k, cb in self.auto_checks.items() if cb.isChecked()]
        cfg.fallback_providers = [k for k, cb in self.fallback_checks.items() if cb.isChecked()]
        cfg.retry_extra_attempts = self.retries.value()
        cfg.gemini_api_key = self.key.text().strip()
        cfg.gemini_model = self.manual.text().strip() or (self.model.currentData() or "")
        cfg.libretranslate_url = self.libre.text().strip()
        cfg.cache_max_entries = self.cache_size.value()
        if cfg.engine == "auto" and not cfg.auto_providers:
            return ["Automatic mode needs at least one provider ticked."]
        return []

    def _key(self) -> str:
        return self.key.text().strip() or os.environ.get("GEMINI_API_KEY", "")

    def _run(self, fn, ok, fail=None) -> None:
        task = BackgroundTask(fn, self)
        task.finished_ok.connect(ok)
        task.failed.connect(fail or (lambda e: self.test_status.setText("✗ " + (e.user_message if isinstance(e, TranslationError) else "Unexpected error"))))
        self._tasks.append(task)
        task.start()

    def _refresh_models(self) -> None:
        key = self._key()
        if not key:
            self.test_status.setText("Enter an API key first."); return
        self.refresh_btn.setEnabled(False)
        self.test_status.setText("Loading models…")
        from providers.gemini import GeminiClient

        def done(models):
            self.refresh_btn.setEnabled(True)
            current = self.manual.text().strip() or self.model.currentData() or ""
            self.model.clear()
            self.model.addItem("Automatic (newest stable Flash-Lite / Flash)", "")
            for m in models:
                self.model.addItem(m.id, m.id)
            self.model.setCurrentIndex(max(0, self.model.findData(current)))
            self.test_status.setText(f"✓ {len(models)} text models available for this key.")

        def fail(e):
            self.refresh_btn.setEnabled(True)
            self.test_status.setText("✗ " + (e.user_message if isinstance(e, TranslationError) else "Could not load models."))
        self._run(lambda: GeminiClient(key).list_models(force=True), done, fail)

    def _test(self) -> None:
        key = self._key()
        if not key:
            self.test_status.setText("Enter an API key first."); return
        self.test_btn.setEnabled(False)
        self.test_status.setText("Testing…")
        from providers.gemini import GeminiClient
        model = self.manual.text().strip() or self.model.currentData() or ""

        def done(steps):
            self.test_btn.setEnabled(True)
            self.test_status.setText("\n".join(f"{'✓' if ok else '✗'} {name}: {msg}" for name, ok, msg in steps))

        def fail(e):
            self.test_btn.setEnabled(True)
            self.test_status.setText("✗ Test failed.")
        self._run(lambda: GeminiClient(key).test_connection(model), done, fail)


# ------------------------------------------------------------------------------------------------ Text recognition
class RecognitionPage(Page):
    title = "Text Recognition"
    subtitle = "OCR runs locally. Screenshots never leave your computer; only recognised text is sent for translation."

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        c = Card("Engine and languages")
        self.engine = combo([("RapidOCR (fast, local)", "rapidocr"), ("Tesseract (needs separate install)", "tesseract")], "rapidocr")
        c.row("OCR engine", self.engine)
        v3 = importlib.util.find_spec("rapidocr") is not None
        self.profile = combo([(p.label, p.key) for p in available_profiles(v3)], "default")
        self.profile_note = QLabel(); self.profile_note.setObjectName("Muted"); self.profile_note.setWordWrap(True)
        c.row("Recognition languages", self.profile, "Only language sets that can actually work with what is installed are listed.")
        c.full(self.profile_note)
        self.tess = QLineEdit(); self.tess.setPlaceholderText("e.g. eng+jpn")
        c.row("Tesseract languages", self.tess, "Needs the Tesseract program and these language packs installed.")
        self.body.addWidget(c)

        g = Card("Grouping and quality")
        self.mode = combo([("Smart (headings, lists, menus, sentences)", "smart"), ("Paragraph (geometry only)", "paragraph"),
                           ("Line by line", "line")], "smart")
        g.row("Text grouping", self.mode)
        self.conf = SliderRow(30, 90, 50, " %")
        g.row("Minimum confidence", self.conf, "Lower finds more text but also more noise.")
        self.idle = QSpinBox(); self.idle.setRange(0, 120); self.idle.setSpecialValueText("Never")
        g.row("Free OCR model after (min)", self.idle, "Releases memory when idle; the model reloads on next use.")
        self.body.addWidget(g)
        self.finish()
        self.engine.currentIndexChanged.connect(self._sync)
        self.profile.currentIndexChanged.connect(self._sync)
        self._wire(self.engine, self.profile, self.tess, self.mode, self.conf, self.idle)

    def _sync(self) -> None:
        self.tess.setEnabled(self.engine.currentData() == "tesseract")
        self.profile.setEnabled(self.engine.currentData() == "rapidocr")
        self.profile_note.setText(profile_or_default(self.profile.currentData() or "default").note)

    def load(self, cfg) -> None:
        self.engine.setCurrentIndex(max(0, self.engine.findData(cfg.ocr_engine)))
        self.profile.setCurrentIndex(max(0, self.profile.findData(cfg.ocr_profile)))
        self.tess.setText(cfg.tesseract_langs)
        self.mode.setCurrentIndex(max(0, self.mode.findData(cfg.group_mode)))
        self.conf.setValue(int(cfg.min_ocr_confidence * 100))
        self.idle.setValue(cfg.idle_unload_minutes)
        self._sync()

    def apply(self, cfg) -> list[str]:
        cfg.ocr_engine = self.engine.currentData()
        cfg.ocr_profile = self.profile.currentData() or "default"
        cfg.tesseract_langs = self.tess.text().strip() or "eng"
        cfg.group_mode = self.mode.currentData()
        cfg.min_ocr_confidence = self.conf.value() / 100.0
        cfg.idle_unload_minutes = self.idle.value()
        return []


# ------------------------------------------------------------------------------------------------ Overlay
class OverlayPreview(QWidget):
    def __init__(self, cfg_provider) -> None:
        super().__init__()
        self._cfg = cfg_provider
        self.setMinimumHeight(190)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(36, 54, 92))
        p.fillRect(0, h // 2, w, h - h // 2, QColor(44, 66, 110))
        cfg = self._cfg()
        samples = [("Press START to begin your adventure", "Maceranıza başlamak için BAŞLAT düğmesine basın", 28, 30, 360, 24),
                   ("Settings", "Ayarlar", 28, 90, 90, 24),
                   ("Exit", "Çıkış", 28, 130, 50, 24)]
        items = []
        from PySide6.QtGui import QFont
        for i, (orig, tr, x, y, ww, hh) in enumerate(samples):
            f = QFont(); f.setPixelSize(20); p.setFont(f); p.setPen(QColor(255, 255, 255))
            p.drawText(x, y + hh - 5, orig)
            items.append(LayoutItem(f"S{i}", Rect(x, y, ww, hh), tr, orig_text=orig, line_h=hh,
                                    bg=(36, 54, 92), fg=(255, 255, 255), flat=True))
        res = layout(items, Rect(0, 0, w, h), LayoutSettings(mode=Mode(cfg.overlay_mode), font_scale=cfg.overlay_font_scale / 100.0), qt_measure)
        for pl in res.placed + res.panel:
            draw_placed(p, pl, cfg)


class OverlayPage(Page):
    title = "Overlay"
    subtitle = "How translations are drawn on top of the screen."

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._custom = "#181a20"
        c = Card("Style")
        self.mode = combo([("Smart Replace — hide the original text", "replace"), ("Floating Box", "floating"),
                           ("Below Original", "below"), ("Bilingual — original + translation", "bilingual")], "replace")
        c.row("Mode", self.mode)
        self.theme = combo([("Dark", "dark"), ("Light", "light"), ("Custom colour", "custom")], "dark")
        self.pick = QPushButton("Choose colour…")
        c.row("Box colours", hbox(self.theme, self.pick), "Used by Floating, Below and Bilingual, and when Smart Replace has to relocate a box.")
        self.opacity = SliderRow(30, 100, 92, " %")
        self.font = SliderRow(70, 160, 100, " %")
        self.radius = SliderRow(0, 20, 6, " px")
        c.row("Box opacity", self.opacity, "Boxes that cover original text are never less than 92 % opaque, so the text underneath stays hidden.")
        c.row("Font size", self.font, "Relative to the estimated size of the original text.")
        c.row("Corner radius", self.radius)
        self.body.addWidget(c)

        b = Card("Behaviour")
        self.adaptive, w1 = toggle_row("Adaptive colours — match background and text colour of the original", True)
        self.through, w2 = toggle_row("Click-through — the overlay never takes mouse or keyboard focus (close it with the dismiss shortcut)", False)
        b.full(w1); b.full(w2)
        self.autohide = QSpinBox(); self.autohide.setRange(0, 120); self.autohide.setSpecialValueText("Never")
        self.autohide.setSuffix(" s")
        b.row("Auto-hide after", self.autohide)
        self.body.addWidget(b)

        pv = Card("Live preview", "Sample only. The real overlay uses the same drawing code.")
        self.preview = OverlayPreview(self._preview_cfg)
        pv.full(self.preview)
        self.body.addWidget(pv)
        self.finish()
        self.pick.clicked.connect(self._choose)
        self.theme.currentIndexChanged.connect(self._sync)
        for w in (self.mode, self.theme, self.opacity, self.font, self.radius, self.adaptive, self.through, self.autohide):
            self._wire(w)
        for w in (self.mode, self.theme, self.opacity, self.font, self.radius):
            self._wire_preview(w)

    def _wire_preview(self, w) -> None:
        for sig in ("currentIndexChanged", "valueChanged"):
            s = getattr(w, sig, None)
            if s is not None:
                s.connect(lambda *_: self.preview.update())
                return

    def _sync(self) -> None:
        self.pick.setEnabled(self.theme.currentData() == "custom")

    def _choose(self) -> None:
        col = QColorDialog.getColor(QColor(self._custom), self, "Box colour")
        if col.isValid():
            self._custom = col.name()
            self.preview.update()
            self.changed.emit()

    def _preview_cfg(self):
        cfg = self.ctx.cfg.copy()
        self._write(cfg)
        return cfg

    def _write(self, cfg) -> None:
        cfg.overlay_mode = self.mode.currentData()
        cfg.overlay_theme = self.theme.currentData()
        cfg.overlay_bg_color = self._custom
        cfg.overlay_opacity = self.opacity.value()
        cfg.overlay_font_scale = self.font.value()
        cfg.overlay_radius = self.radius.value()
        cfg.adaptive_colors = self.adaptive.isChecked()
        cfg.click_through = self.through.isChecked()
        cfg.overlay_autohide_seconds = self.autohide.value()

    def load(self, cfg) -> None:
        self._custom = cfg.overlay_bg_color
        self.mode.setCurrentIndex(max(0, self.mode.findData(cfg.overlay_mode)))
        self.theme.setCurrentIndex(max(0, self.theme.findData(cfg.overlay_theme)))
        self.opacity.setValue(cfg.overlay_opacity); self.font.setValue(cfg.overlay_font_scale)
        self.radius.setValue(cfg.overlay_radius)
        self.adaptive.setChecked(cfg.adaptive_colors); self.through.setChecked(cfg.click_through)
        self.autohide.setValue(cfg.overlay_autohide_seconds)
        self._sync(); self.preview.update()

    def apply(self, cfg) -> list[str]:
        self._write(cfg)
        return []


# ------------------------------------------------------------------------------------------------ Shortcuts
class ShortcutsPage(Page):
    title = "Shortcuts"
    subtitle = "Click a field and press the combination you want. Shortcuts work in every application."

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        c = Card("Global shortcuts")
        self.edits = {"region": HotkeyEdit(), "fullscreen": HotkeyEdit(), "dismiss": HotkeyEdit()}
        c.row("Select area", self.edits["region"])
        c.row("Whole screen", self.edits["fullscreen"])
        c.row("Close overlay / cancel", self.edits["dismiss"],
              "Closes the overlay, cancels a running translation and always works in click-through mode.")
        self.reset = QPushButton("Reset to defaults")
        c.full(hbox(self.reset))
        note = QLabel("Windows cannot tell us when another program uses the same shortcut inside its own window; "
                      "if a combination is already registered system-wide you will see \"Not active\" above.")
        note.setObjectName("Muted"); note.setWordWrap(True)
        c.full(note)
        self.body.addWidget(c)
        self.finish()
        self.reset.clicked.connect(lambda: [self.edits[k].set_value(v) for k, v in DEFAULT_HOTKEYS.items()])
        for e in self.edits.values():
            e.changed.connect(self.changed)

    def load(self, cfg) -> None:
        self.edits["region"].set_value(cfg.hotkey_region)
        self.edits["fullscreen"].set_value(cfg.hotkey_fullscreen)
        self.edits["dismiss"].set_value(cfg.hotkey_dismiss)

    def apply(self, cfg) -> list[str]:
        vals = {k: e.value() for k, e in self.edits.items()}
        problems = validate_hotkeys(vals)
        names = {"region": "Select area", "fullscreen": "Whole screen", "dismiss": "Close overlay"}
        errors = [f"{names[k]} shortcut: {p}" for k, p in problems.items() if p]
        if not errors:
            cfg.hotkey_region, cfg.hotkey_fullscreen, cfg.hotkey_dismiss = vals["region"], vals["fullscreen"], vals["dismiss"]
        return errors

    def refresh(self) -> None:
        st = self.ctx.hotkey_status()
        for k, e in self.edits.items():
            r = st.get(k)
            e.set_status(None if r is None else r.ok, "" if r is None else r.message)


# ------------------------------------------------------------------------------------------------ General
class GeneralPage(Page):
    title = "General"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        c = Card("Startup and tray")
        self.autostart, w1 = toggle_row("Start with Windows" + ("" if sys.platform == "win32" else " (Windows only)"), False)
        self.autostart.setEnabled(sys.platform == "win32")
        self.minimized, w2 = toggle_row("Start minimized to the system tray", True)
        c.full(w1); c.full(w2)
        note = QLabel("Closing this window keeps the app running in the tray. Use the tray menu → Quit to exit.")
        note.setObjectName("Muted"); note.setWordWrap(True)
        c.full(note)
        self.body.addWidget(c)
        t = Card("Appearance and logging")
        self.theme = combo([("Dark", "dark"), ("Light", "light")], "dark")
        self.loglevel = combo([(x, x) for x in ("INFO", "WARNING", "ERROR", "DEBUG")], "INFO")
        t.row("Theme", self.theme)
        t.row("Log level", self.loglevel, "Logs never contain API keys, screenshots or translated text.")
        self.body.addWidget(t)
        self.finish()
        self._wire(self.autostart, self.minimized, self.theme, self.loglevel)

    def load(self, cfg) -> None:
        self.autostart.setChecked(cfg.start_with_windows); self.minimized.setChecked(cfg.start_minimized)
        self.theme.setCurrentIndex(max(0, self.theme.findData(cfg.ui_theme)))
        self.loglevel.setCurrentIndex(max(0, self.loglevel.findData(cfg.log_level)))

    def apply(self, cfg) -> list[str]:
        cfg.start_with_windows = self.autostart.isChecked(); cfg.start_minimized = self.minimized.isChecked()
        cfg.ui_theme = self.theme.currentData(); cfg.log_level = self.loglevel.currentData()
        return []


# ------------------------------------------------------------------------------------------------ Diagnostics
class DiagnosticsPage(Page):
    title = "Diagnostics"
    subtitle = "Numbers from the last run in this session. Nothing is sent anywhere."

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.vals: dict[str, QLabel] = {}
        for title, keys in (("Application", ["Version", "Startup time", "Memory (this process)", "OCR model", "Shortcuts"]),
                            ("Last translation", ["Result", "Engine / model", "Blocks", "Capture", "OCR initialisation", "OCR", "API", "Layout + overlay", "Total"]),
                            ("Cache", ["Entries", "Hits / misses", "Hit rate"])):
            card = Card(title)
            for k in keys:
                lab = QLabel("—"); self.vals[k] = lab
                card.row(k, lab)
            self.body.addWidget(card)
        row = Card("Tools")
        b1 = QPushButton("Open Logs Folder"); b2 = QPushButton("Clear Translation Cache"); b3 = QPushButton("Unload OCR model now")
        self.msg = QLabel("")
        b1.clicked.connect(ctx.open_logs)
        b2.clicked.connect(lambda: self.msg.setText(ctx.clear_cache()))
        b3.clicked.connect(lambda: self.msg.setText(ctx.unload_ocr()))
        row.full(hbox(b1, b2, b3)); row.full(self.msg)
        self.body.addWidget(row)
        self.finish()

    def refresh(self) -> None:
        v, ctx, m = self.vals, self.ctx, METRICS.last
        v["Version"].setText(__version__)
        v["Startup time"].setText(f"{METRICS.startup_ms:.0f} ms" if METRICS.startup_ms else "—")
        rss = process_rss_mb()
        v["Memory (this process)"].setText(f"{rss:.0f} MB" if rss is not None else f"n/a ({metrics.RSS_ERROR or 'unavailable'})")
        v["OCR model"].setText("loaded" if ctx.ocr.loaded else "not loaded")
        st = ctx.hotkey_status()
        v["Shortcuts"].setText(", ".join(f"{k}: {'ok' if r.ok else 'FAILED'}" for k, r in st.items()) or "not registered")
        rows = ("Result", "Engine / model", "Blocks", "Capture", "OCR initialisation", "OCR", "API", "Layout + overlay", "Total")
        if m is None:
            for k in rows:
                v[k].setText("—")
        else:
            res = m.outcome + (f" ({m.error_kind})" if m.error_kind and m.error_kind != m.outcome else "")
            v["Result"].setText(res or "—")
            v["Engine / model"].setText(f"{m.provider or '—'} / {m.model or '—'}" + (" (fallback)" if m.fallback_used else ""))
            v["Blocks"].setText(f"{m.lines_detected} lines → {m.blocks} blocks → skipped {m.skipped_target} target-language + "
                                f"{m.skipped_non_linguistic} non-text → sent {m.sent} → translated {m.translated_blocks} "
                                f"(kept as is {m.unchanged_kept}, missing {m.missing}, doubtful {m.suspect}) → shown {m.displayed}"
                                + (f" ({m.panel_items} in side panel)" if m.panel_items else ""))
            v["Capture"].setText(m.capture_info or "—")
            v["OCR initialisation"].setText(f"{m.ocr_init_ms:.0f} ms" if m.ocr_init_ms else "model already loaded")
            v["OCR"].setText(f"{m.ocr_ms:.0f} ms (capture {m.capture_ms:.0f} ms, grouping {m.group_ms:.0f} ms)")
            tok = f", {m.thought_tokens} thinking / {m.output_tokens} output tokens" if (m.thought_tokens or m.output_tokens) else ""
            v["API"].setText(f"{m.api_ms:.0f} ms in requests, {m.retries} retries ({m.retry_wait_ms:.0f} ms waiting), "
                             f"cache {m.cache_hits}/{m.cache_hits + m.cache_misses}{tok}")
            v["Layout + overlay"].setText(f"{m.layout_ms:.0f} + {m.overlay_ms:.0f} ms")
            v["Total"].setText(f"{m.total_ms:.0f} ms")
        s = ctx.cache.stats()
        v["Entries"].setText(f"{s['entries']} / {s['max_entries']}")
        v["Hits / misses"].setText(f"{s['hits']} / {s['misses']}")
        v["Hit rate"].setText(f"{s['hit_rate'] * 100:.0f} %")
