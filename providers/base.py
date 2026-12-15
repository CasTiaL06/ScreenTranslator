"""Provider interface and shared HTTP error mapping."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

from errors import ErrorKind, TranslationError
from retry import CancelToken


@dataclass
class RequestItem:
    id: str
    text: str
    kind: str = "paragraph"
    force: bool = False            # repair pass: the previous answer was unchanged / partial / too short
    fix_spacing: bool = False      # OCR text looks like it lost its spaces; ask the provider to restore them


@dataclass
class TranslatedItem:
    id: str
    translation: str
    needs_translation: bool = True
    source_language: str = "und"
    from_cache: bool = False
    provider: str = ""
    source_text: str = ""          # original text with spaces restored (only when requested)


class Provider(ABC):
    name = "base"
    label = "Base"
    paid_possible = False          # may a billing-enabled account be charged? (never switched to automatically)
    supports_force = False         # can an LLM-style repair request (force=True) improve a bad answer?
    local = False                  # text stays on this machine
    max_items = 40
    max_chars = 8000

    @abstractmethod
    def is_configured(self) -> bool: ...

    @property
    @abstractmethod
    def model_id(self) -> str: ...

    @abstractmethod
    def translate_batch(self, items: list[RequestItem], target_name: str, target_code: str,
                        cancel: CancelToken) -> list[TranslatedItem]: ...


_DELAY = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*s\s*$")


def parse_retry_delay(value: str | None) -> float | None:
    """'27s' / '27.5s' (Google RetryInfo) or plain seconds ('30') -> float."""
    if not value:
        return None
    m = _DELAY.match(str(value))
    if m:
        return float(m.group(1))
    try:
        return float(value)
    except ValueError:
        return None


def map_http_error(status: int, body: str, retry_after_header: str | None = None,
                   provider: str = "") -> TranslationError:
    """Translate an HTTP failure into a typed error. The raw body never reaches the UI."""
    err_status, message, retry_delay, quota_ids = "", "", None, ""
    try:
        data = json.loads(body)
        e = data.get("error", data) if isinstance(data, dict) else {}
        err_status = str(e.get("status", ""))
        message = str(e.get("message", ""))
        for d in e.get("details", []) or []:
            if isinstance(d, dict):
                if "retryDelay" in d:
                    retry_delay = parse_retry_delay(d.get("retryDelay"))
                for v in d.get("violations", []) or []:
                    if isinstance(v, dict):
                        quota_ids += " " + str(v.get("quotaId", ""))
    except (ValueError, AttributeError, TypeError):
        message = body[:200]

    retry_after = parse_retry_delay(retry_after_header) or retry_delay
    low = (message + " " + quota_ids).lower()
    detail = f"{err_status} {message}".strip()

    def mk(kind: ErrorKind) -> TranslationError:
        return TranslationError(kind, detail, status=status, retry_after=retry_after, provider=provider)

    if status in (401, 403):
        return mk(ErrorKind.AUTH)
    if status == 400:
        if "api key" in low or "api_key" in low or err_status in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
            return mk(ErrorKind.AUTH)
        return mk(ErrorKind.BAD_REQUEST)
    if status == 404:
        return mk(ErrorKind.MODEL_UNAVAILABLE)
    if status == 429:
        daily = "perday" in low.replace(" ", "").replace("_", "") or "daily" in low or "billing" in low
        return mk(ErrorKind.QUOTA if daily else ErrorKind.RATE_LIMIT)
    if status == 503:
        return mk(ErrorKind.UNAVAILABLE)
    if status == 504:
        return mk(ErrorKind.TIMEOUT)
    if 500 <= status < 600:
        return mk(ErrorKind.SERVER)
    return mk(ErrorKind.BAD_REQUEST)
