"""Main window: sidebar navigation + pages + save bar. Hides to the tray instead of quitting."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from config import save_config
from qt_utils import make_app_icon
from ui import theme
from ui.pages import (DiagnosticsPage, GeneralPage, OverlayPage, OverviewPage, RecognitionPage, ShortcutsPage,
                      TranslationPage)
from ui.widgets import nav_icon
from version import __version__

NAV = [("overview", "Overview", OverviewPage), ("translation", "Translation", TranslationPage),
       ("recognition", "Text Recognition", RecognitionPage), ("overlay", "Overlay", OverlayPage),
       ("shortcuts", "Shortcuts", ShortcutsPage), ("general", "General", GeneralPage),
       ("diagnostics", "Diagnostics", DiagnosticsPage)]


class SettingsWindow(QWidget):
    saved = Signal(object)          # the new Config

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("Root")
        self.setWindowTitle("Screen Translator")
        self.setWindowIcon(make_app_icon())
        self.resize(1000, 700)
        self.setMinimumSize(720, 480)
        self._dirty = False

        side = QWidget(); side.setObjectName("Sidebar"); side.setFixedWidth(210)
        sl = QVBoxLayout(side); sl.setContentsMargins(12, 16, 12, 12); sl.setSpacing(4)
        title = QLabel("Screen Translator"); title.setObjectName("AppTitle")
        ver = QLabel(f"v{__version__}"); ver.setObjectName("Muted")
        sl.addWidget(title); sl.addWidget(ver); sl.addSpacing(14)

        self.stack = QStackedWidget()
        self.pages = []
        self.buttons = QButtonGroup(self)
        self.buttons.setExclusive(True)
        self._nav_buttons = []
        for i, (key, label, cls) in enumerate(NAV):
            page = cls(ctx)
            page.changed.connect(self._mark_dirty)
            self.pages.append(page)
            scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
            b = QPushButton("  " + label); b.setObjectName("Nav"); b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.buttons.addButton(b, i)
            self._nav_buttons.append((b, key))
            sl.addWidget(b)
        sl.addStretch(1)
        self.buttons.idClicked.connect(self._go)

        self.state = QLabel(""); self.state.setObjectName("Muted")
        self.btn_save = QPushButton("Save"); self.btn_save.setProperty("variant", "primary")
        self.btn_discard = QPushButton("Discard changes"); self.btn_close = QPushButton("Close to tray")
        self.btn_save.clicked.connect(self._save)
        self.btn_discard.clicked.connect(self.reload)
        self.btn_close.clicked.connect(self.hide)
        bar = QWidget(); bl = QHBoxLayout(bar); bl.setContentsMargins(24, 10, 24, 12)
        bl.addWidget(self.state, 1); bl.addWidget(self.btn_discard); bl.addWidget(self.btn_close); bl.addWidget(self.btn_save)

        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(0)
        rl.addWidget(self.stack, 1); rl.addWidget(bar)
        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        root.addWidget(side); root.addWidget(right, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self.retheme()
        self.reload()
        self._nav_buttons[0][0].setChecked(True)
        self._go(0)

    # -- navigation / state -------------------------------------------------------------------
    def retheme(self) -> None:
        for b, key in self._nav_buttons:
            b.setIcon(nav_icon(key, theme.color("text")))

    def _go(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self.pages[idx].refresh()

    def _tick(self) -> None:
        if self.isVisible():
            self.pages[self.stack.currentIndex()].refresh()

    def showEvent(self, e) -> None:
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:
        if getattr(self.ctx, "quitting", False):
            e.accept()
        else:
            e.ignore()
            self.hide()

    def _mark_dirty(self) -> None:
        self._dirty = True
        self.state.setText("Unsaved changes")

    def reload(self) -> None:
        for p in self.pages:
            p.load(self.ctx.cfg)
        self._dirty = False
        self.state.setText("")

    def _save(self) -> None:
        cfg = self.ctx.cfg.copy()
        errors: list[str] = []
        for p in self.pages:
            errors += p.apply(cfg)
        if errors:
            QMessageBox.warning(self, "Settings", "\n".join(errors))
            return
        try:
            save_config(cfg)
        except OSError:
            QMessageBox.warning(self, "Settings", "The settings file could not be written.")
            return
        self._dirty = False
        self.state.setText("Saved")
        self.saved.emit(cfg)
