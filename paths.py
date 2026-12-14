"""Filesystem locations. Portable mode keeps everything next to the executable."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def is_portable() -> bool:
    if os.environ.get("SCREEN_TRANSLATOR_PORTABLE") == "1":
        return True
    return (app_dir() / "portable.flag").exists()


def data_dir() -> Path:
    override = os.environ.get("SCREEN_TRANSLATOR_HOME")
    if override:                       # used by tests and power users
        return Path(override)
    if is_portable():
        return app_dir() / "data"
    return Path.home() / ".screen_translator"   # unchanged -> existing settings keep working


def config_file() -> Path:
    return data_dir() / "config.json"


def log_dir() -> Path:
    return data_dir() / "logs"


def models_cache_file() -> Path:
    return data_dir() / "gemini_models_cache.json"
