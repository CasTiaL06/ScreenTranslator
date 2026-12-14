"""Google Translate through the `deep-translator` package (unofficial web endpoint).

Honest limits: deep-translator's translate_batch() is just a loop that sends ONE HTTP request PER
TEXT, and the endpoint is not an official API (no SLA, may rate-limit or change). This provider
therefore sends requests strictly one at a time with a minimum interval, never in parallel.
"""
from __future__ import annotations

import time

import requests

from errors import ErrorKind, TranslationError
from providers.base import Provider, TranslatedItem
from retry import CancelToken


class RateLimiter:
    def __init__(self, min_interval: float = 0.4, clock=time.monotonic) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._last = -1e9

    def wait(self, cancel: CancelToken) -> None:
        delay = self.min_interval - (self._clock() - self._last)
        if delay > 0 and cancel.wait(delay):
            cancel.raise_if_cancelled()
        self._last = self._clock()


class GoogleWebProvider(Provider):
    name = "google"
    label = "Google Translate (unofficial)"
    paid_possible = False
    local = False
    max_items = 25
    max_chars = 4500

    def __init__(self, translator_factory=None, limiter: RateLimiter | None = None) -> None:
        self._factory = translator_factory
        self.limiter = limiter or RateLimiter()

    def is_configured(self) -> bool:
        return True

    @property
    def model_id(self) -> str:
        return "web"

    def _translator(self, target_code: str):
        if self._factory:
            return self._factory(target_code)
        try:
            from deep_translator import GoogleTranslator
        except ImportError as exc:
            raise TranslationError(ErrorKind.NOT_CONFIGURED, "deep-translator missing", provider="google") from exc
        return GoogleTranslator(source="auto", target=target_code)

    def translate_batch(self, items, target_name, target_code, cancel):
        tr = self._translator(target_code)
        out: list[TranslatedItem] = []
        for it in items:
            cancel.raise_if_cancelled()
            self.limiter.wait(cancel)
            try:
                text = tr.translate(it.text)
            except Exception as exc:                       # library raises its own hierarchy
                raise self._map(exc) from exc
            if not text or not str(text).strip():
                raise TranslationError(ErrorKind.EMPTY_RESPONSE, "empty", provider="google")
            text = str(text)
            same = " ".join(text.lower().split()) == " ".join(it.text.lower().split())
            out.append(TranslatedItem(it.id, it.text if same else text, not same, "und", provider="google"))
        return out

    @staticmethod
    def _map(exc: Exception) -> TranslationError:
        name = type(exc).__name__
        if name == "TooManyRequests":
            return TranslationError(ErrorKind.RATE_LIMIT, name, retry_after=8.0, provider="google")
        if name in ("LanguageNotSupportedException",):
            return TranslationError(ErrorKind.UNSUPPORTED, name, provider="google")
        if name in ("TranslationNotFound", "ElementNotFoundInGetRequest", "NotValidPayload"):
            return TranslationError(ErrorKind.EMPTY_RESPONSE, name, provider="google")
        if isinstance(exc, requests.exceptions.Timeout):
            return TranslationError(ErrorKind.TIMEOUT, name, provider="google")
        if isinstance(exc, requests.exceptions.ConnectionError) or name == "RequestError":
            return TranslationError(ErrorKind.OFFLINE, name, provider="google")
        return TranslationError(ErrorKind.UNAVAILABLE, name, provider="google")
