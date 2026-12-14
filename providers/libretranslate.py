"""Self-hosted LibreTranslate (optional). One request carries the whole batch (`q` accepts a list).
Only a server URL the USER configures is ever contacted. Verified with mocks only."""
from __future__ import annotations

import requests

from errors import ErrorKind, TranslationError
from providers.base import Provider, TranslatedItem, map_http_error


class LibreTranslateProvider(Provider):
    name = "libretranslate"
    label = "LibreTranslate (self-hosted)"
    paid_possible = False
    local = False                     # local only if the user hosts it locally
    max_items = 50
    max_chars = 8000

    def __init__(self, url: str, api_key: str = "", session: requests.Session | None = None) -> None:
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.session = session or requests.Session()

    def is_configured(self) -> bool:
        return self.url.startswith(("http://", "https://"))

    @property
    def model_id(self) -> str:
        return self.url

    def translate_batch(self, items, target_name, target_code, cancel):
        payload = {"q": [i.text for i in items], "source": "auto", "target": target_code.split("-")[0], "format": "text"}
        if self.api_key:
            payload["api_key"] = self.api_key
        try:
            r = self.session.post(f"{self.url}/translate", json=payload, timeout=(5, 40))
        except requests.exceptions.Timeout as exc:
            raise TranslationError(ErrorKind.TIMEOUT, "timeout", provider=self.name) from exc
        except requests.exceptions.RequestException as exc:
            raise TranslationError(ErrorKind.OFFLINE, exc.__class__.__name__, provider=self.name) from exc
        if r.status_code != 200:
            raise map_http_error(r.status_code, r.text, r.headers.get("Retry-After"), self.name)
        try:
            texts = r.json()["translatedText"]
        except (ValueError, KeyError, TypeError) as exc:
            raise TranslationError(ErrorKind.INVALID_RESPONSE, "bad body", provider=self.name) from exc
        if not isinstance(texts, list) or len(texts) != len(items) or not all(isinstance(t, str) for t in texts):
            raise TranslationError(ErrorKind.INVALID_RESPONSE, "length mismatch", provider=self.name)
        out = []
        for it, t in zip(items, texts):
            if not t.strip():
                raise TranslationError(ErrorKind.EMPTY_RESPONSE, "empty", provider=self.name)
            out.append(TranslatedItem(it.id, t, True, "und", provider=self.name))
        return out
