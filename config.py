"""Settings: versioned JSON in the data dir, migrations from v0.1, secrets kept out of the file."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import paths
from secrets_store import SecretStore, default_store

log = logging.getLogger("screen_translator.config")

CONFIG_VERSION = 2
SECRET_GEMINI = "gemini_api_key"
SECRET_LIBRE = "libretranslate_api_key"

# Display name -> Google language code
LANGUAGES = {
    "Arabic": "ar", "Chinese (Simplified)": "zh-CN", "Chinese (Traditional)": "zh-TW",
    "Czech": "cs", "Dutch": "nl", "English": "en", "French": "fr", "German": "de",
    "Greek": "el", "Hebrew": "iw", "Hindi": "hi", "Hungarian": "hu", "Indonesian": "id",
    "Italian": "it", "Japanese": "ja", "Korean": "ko", "Persian": "fa", "Polish": "pl",
    "Portuguese": "pt", "Romanian": "ro", "Russian": "ru", "Spanish": "es",
    "Swedish": "sv", "Thai": "th", "Turkish": "tr", "Ukrainian": "uk", "Vietnamese": "vi",
}

ENGINES = ("auto", "gemini", "google", "libretranslate", "argos")
OLD_DEFAULT_HOTKEYS = {"Ctrl+Alt+T", "Ctrl+Alt+F"}
LEGACY_DEFAULT_MODEL = "gemini-2.5-flash"


@dataclass
class Config:
    config_version: int = CONFIG_VERSION
    # translation
    target_language: str = "Turkish"
    engine: str = "auto"                       # auto | gemini | google | libretranslate | argos
    auto_providers: list = field(default_factory=lambda: ["gemini"])   # providers Automatic may use (user-approved)
    fallback_providers: list = field(default_factory=list)             # extra providers if the chosen one fails
    gemini_model: str = ""                     # "" = pick automatically from the live model list
    gemini_api_key: str = ""                   # in memory only (see save_config)
    libretranslate_url: str = ""
    libretranslate_api_key: str = ""
    retry_extra_attempts: int = 2
    operation_timeout_seconds: int = 60        # hard upper bound for one translation request incl. retries
    cache_max_entries: int = 2000
    # recognition
    ocr_engine: str = "rapidocr"               # rapidocr | tesseract
    ocr_profile: str = "default"               # see ocr_languages.py
    tesseract_langs: str = "eng"
    group_mode: str = "smart"                  # smart | paragraph | line
    min_ocr_confidence: float = 0.5
    idle_unload_minutes: int = 10              # 0 = keep the OCR model loaded
    # overlay
    overlay_mode: str = "replace"              # replace | floating | below | bilingual
    overlay_theme: str = "dark"                # dark | light | custom (floating/below/bilingual)
    overlay_bg_color: str = "#181a20"
    overlay_opacity: int = 92
    overlay_font_scale: int = 100              # percent of the estimated original size
    overlay_radius: int = 6
    adaptive_colors: bool = True
    click_through: bool = False
    overlay_autohide_seconds: int = 0
    # shortcuts
    hotkey_region: str = "Ctrl+Shift+F9"
    hotkey_fullscreen: str = "Ctrl+Shift+F10"
    hotkey_dismiss: str = "Ctrl+Shift+F11"
    # general
    start_with_windows: bool = False
    start_minimized: bool = True
    ui_theme: str = "dark"
    log_level: str = "INFO"

    @property
    def target_code(self) -> str:
        return LANGUAGES.get(self.target_language, "en")

    @property
    def api_key(self) -> str:
        return self.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")

    def copy(self) -> "Config":
        d = asdict(self)
        return Config(**d)


@dataclass
class LoadResult:
    config: Config
    notes: list = field(default_factory=list)      # human-readable migration notes (also logged)
    first_run: bool = False


_PERSIST_EXCLUDE = {"gemini_api_key", "libretranslate_api_key"}


def migrate(data: dict) -> tuple[dict, list[str]]:
    """Upgrade a raw config dict to CONFIG_VERSION. Pure function (unit-tested)."""
    notes: list[str] = []
    data = dict(data)
    version = int(data.get("config_version", 1))

    if version < 2:
        # overlay modes renamed
        old_mode = data.get("overlay_mode")
        if old_mode == "cover":
            data["overlay_mode"] = "replace"
            notes.append("Overlay mode 'cover' is now 'replace'.")
        # merge_lines flag -> group_mode
        if "merge_lines" in data:
            data["group_mode"] = "smart" if data.pop("merge_lines") else "line"
        # the old default Ctrl+Alt+T clashed with other apps (e.g. Brave Split View):
        # only values that equal the OLD DEFAULTS are replaced, customised ones are kept.
        if data.get("hotkey_region") in OLD_DEFAULT_HOTKEYS or "hotkey_region" not in data:
            if data.get("hotkey_region") in OLD_DEFAULT_HOTKEYS:
                notes.append("Default shortcut Ctrl+Alt+T was replaced by Ctrl+Shift+F9 (conflicts with other apps).")
            data["hotkey_region"] = "Ctrl+Shift+F9"
        if data.get("hotkey_fullscreen") in OLD_DEFAULT_HOTKEYS or "hotkey_fullscreen" not in data:
            if data.get("hotkey_fullscreen") in OLD_DEFAULT_HOTKEYS:
                notes.append("Default shortcut Ctrl+Alt+F was replaced by Ctrl+Shift+F10.")
            data["hotkey_fullscreen"] = "Ctrl+Shift+F10"
        # a pinned model that is known to be gone should not stay pinned
        if data.get("gemini_model") == LEGACY_DEFAULT_MODEL:
            data["gemini_model"] = ""
            notes.append("Old default model gemini-2.5-flash was cleared; a model is now chosen from your live model list.")
        # engines: keep the user's explicit choice
        if data.get("engine") not in ENGINES:
            data["engine"] = "auto"
        data["config_version"] = 2

    allowed = {f.name for f in fields(Config)}
    data = {k: v for k, v in data.items() if k in allowed}
    return data, notes


def load_config(path: Path | None = None, store: SecretStore | None = None) -> LoadResult:
    path = path or paths.config_file()
    store = store if store is not None else default_store()
    notes: list[str] = []
    raw: dict = {}
    first_run = not path.exists()
    if not first_run:
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            notes.append(f"Settings file unreadable ({exc.__class__.__name__}); defaults used.")
            raw = {}
    legacy_plain_key = str(raw.get("gemini_api_key", "") or "")
    data, mig_notes = migrate(raw)
    notes += mig_notes
    cfg = Config(**data)

    # ---- secrets -------------------------------------------------------------------------
    if store.available:
        if legacy_plain_key:
            # move the plaintext key into secure storage; delete it from JSON only after read-back succeeds
            if store.set(SECRET_GEMINI, legacy_plain_key) and store.get(SECRET_GEMINI) == legacy_plain_key:
                cfg.gemini_api_key = legacy_plain_key
                save_config(cfg, path, store)
                notes.append("API key moved from config.json to secure storage.")
            else:
                cfg.gemini_api_key = legacy_plain_key
                notes.append("WARNING: could not move the API key to secure storage; it remains in config.json.")
        else:
            cfg.gemini_api_key = store.get(SECRET_GEMINI) or ""
        cfg.libretranslate_api_key = store.get(SECRET_LIBRE) or ""
    else:
        cfg.gemini_api_key = legacy_plain_key
        if legacy_plain_key:
            notes.append("No secure storage available on this system; the API key stays in config.json.")

    if raw and raw.get("config_version", 1) < CONFIG_VERSION and "WARNING" not in " ".join(notes):
        save_config(cfg, path, store)       # persist the migrated layout
    for n in notes:
        log.info("config: %s", n)
    return LoadResult(cfg, notes, first_run)


def save_config(cfg: Config, path: Path | None = None, store: SecretStore | None = None) -> None:
    path = path or paths.config_file()
    store = store if store is not None else default_store()
    data = asdict(cfg)
    data["config_version"] = CONFIG_VERSION

    for secret_name, attr in ((SECRET_GEMINI, "gemini_api_key"), (SECRET_LIBRE, "libretranslate_api_key")):
        value = getattr(cfg, attr)
        if store.available:
            stored_ok = store.set(secret_name, value) if value else (store.delete(secret_name) or True)
            if value and not stored_ok:
                log.warning("config: secure storage write failed for %s; keeping it in the file", secret_name)
                continue                      # keep value in JSON rather than lose it
            data.pop(attr, None)
        elif not value:
            data.pop(attr, None)              # nothing to store

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)                     # atomic on the same volume
