"""Size-bounded rotating logs. Logs never contain API keys, screenshots or screen text."""
from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

from errors import redact

LOGGER_NAME = "screen_translator"
MAX_BYTES = 512 * 1024
BACKUPS = 3


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:
            pass
        return True


def setup_logging(level: str = "INFO", directory: Path | None = None, console: bool = False) -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    flt = RedactFilter()

    if directory is not None:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            fh = logging.handlers.RotatingFileHandler(directory / "screen_translator.log",
                                                      maxBytes=MAX_BYTES, backupCount=BACKUPS,
                                                      encoding="utf-8", delay=True)
            fh.setFormatter(fmt); fh.addFilter(flt)
            logger.addHandler(fh)
        except OSError:
            pass
    if console:
        ch = logging.StreamHandler()
        ch.setFormatter(fmt); ch.addFilter(flt)
        logger.addHandler(ch)
    logger.propagate = False
    return logger


def get_logger(name: str = "") -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)


def describe(text: str) -> str:
    """Log-safe description of user text (length only, unless SCREEN_TRANSLATOR_LOG_TEXT=1 for dev)."""
    if os.environ.get("SCREEN_TRANSLATOR_LOG_TEXT") == "1":
        return repr(text[:80])
    return f"<{len(text)} chars>"
