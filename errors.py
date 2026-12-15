"""Typed translation errors, user-facing messages and secret redaction."""
from __future__ import annotations

import re
from enum import Enum


class ErrorKind(str, Enum):
    BAD_REQUEST = "bad_request"            # 400
    AUTH = "auth"                          # 401 / 403 / invalid key
    MODEL_UNAVAILABLE = "model_unavailable"  # 404
    RATE_LIMIT = "rate_limit"              # 429 (short term)
    QUOTA = "quota"                        # 429 (quota exhausted)
    SERVER = "server"                      # 500
    UNAVAILABLE = "unavailable"            # 503
    TIMEOUT = "timeout"
    OFFLINE = "offline"
    INVALID_RESPONSE = "invalid_response"
    EMPTY_RESPONSE = "empty_response"
    CANCELLED = "cancelled"
    NOT_CONFIGURED = "not_configured"
    UNSUPPORTED = "unsupported"
    TRUNCATED = "truncated"                # model output hit its token limit (split the request)


RETRYABLE_KINDS = frozenset({
    ErrorKind.RATE_LIMIT, ErrorKind.SERVER, ErrorKind.UNAVAILABLE,
    ErrorKind.TIMEOUT, ErrorKind.INVALID_RESPONSE, ErrorKind.EMPTY_RESPONSE,
})

USER_MESSAGES = {
    ErrorKind.BAD_REQUEST: "The translation request was rejected. Try another model or a smaller selection.",
    ErrorKind.AUTH: "The API key is missing, invalid, or lacks permission. Check Settings > Translation.",
    ErrorKind.MODEL_UNAVAILABLE: "Selected model is unavailable. Choose another model in Settings > Translation.",
    ErrorKind.RATE_LIMIT: "Translation service is limiting requests. Please wait a moment and try again.",
    ErrorKind.QUOTA: "Translation limit reached. Please try again later.",
    ErrorKind.SERVER: "The translation service reported an internal error.",
    ErrorKind.UNAVAILABLE: "Translation service is temporarily busy.",
    ErrorKind.TIMEOUT: "The translation service did not respond in time.",
    ErrorKind.OFFLINE: "No internet connection.",
    ErrorKind.INVALID_RESPONSE: "The translation service returned an unusable response.",
    ErrorKind.EMPTY_RESPONSE: "The translation service returned an empty response.",
    ErrorKind.CANCELLED: "Translation cancelled.",
    ErrorKind.NOT_CONFIGURED: "No translation engine is configured. Open Settings > Translation.",
    ErrorKind.UNSUPPORTED: "This engine cannot translate the selected language pair.",
    ErrorKind.TRUNCATED: "The translation was cut off by the service.",
}

_REDACTIONS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED]"),
    (re.compile(r"(?i)((?:api[_-]?key|x-goog-api-key|authorization|token|secret|password)"
                r"[\"'\s:=]+)(?:bearer\s+)?([^\s&\"',}]{6,})"), r"\1[REDACTED]"),
]


def redact(text: str) -> str:
    """Remove anything that looks like an API key or credential."""
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text


class TranslationError(Exception):
    """Raised by providers/services. `detail` is for logs only (already redacted)."""

    def __init__(self, kind: ErrorKind, detail: str = "", *, status: int | None = None,
                 retry_after: float | None = None, provider: str = "") -> None:
        self.kind = kind
        self.detail = redact(detail)[:400]
        self.status = status
        self.retry_after = retry_after
        self.provider = provider
        super().__init__(self.user_message)

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE_KINDS

    @property
    def user_message(self) -> str:
        return USER_MESSAGES.get(self.kind, "Translation failed.")

    def log_line(self) -> str:
        parts = [f"kind={self.kind.value}", f"provider={self.provider or '-'}"]
        if self.status is not None:
            parts.append(f"status={self.status}")
        if self.retry_after is not None:
            parts.append(f"retry_after={self.retry_after:.1f}")
        if self.detail:
            parts.append(f"detail={self.detail}")
        return " ".join(parts)
