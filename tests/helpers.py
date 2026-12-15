"""Shared test doubles."""
from __future__ import annotations

import json

from errors import TranslationError
from providers.base import Provider, RequestItem, TranslatedItem


def pseudo_tr(text: str) -> str:
    """Deterministic stand-in for a real translation that is not English-looking (so quality checks stay quiet)."""
    return " ".join(f"çeviri{len(w)}" for w in text.split()) or "çeviri"


class FakeProvider(Provider):
    """Scripted provider. `script` items: a TranslationError (raised) or None (success: echo 'TR:'+text)."""

    def __init__(self, name="gemini", script=None, model="m1", configured=True, max_items=40, paid=False):
        self.name, self.label, self._model, self._cfg = name, name, model, configured
        self.script = list(script or [])
        self.calls: list[list[RequestItem]] = []
        self.max_items = max_items
        self.paid_possible = paid

    def is_configured(self): return self._cfg

    @property
    def model_id(self): return self._model

    def translate_batch(self, items, target_name, target_code, cancel):
        self.calls.append(list(items))
        step = self.script.pop(0) if self.script else None
        if isinstance(step, Exception):
            raise step
        return [TranslatedItem(i.id, pseudo_tr(i.text), True, "en", provider=self.name) for i in items]


class FakeResponse:
    def __init__(self, status=200, payload=None, text=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload if payload is not None else {})
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            return json.loads(self.text)
        return self._payload


class FakeSession:
    """Records requests, returns queued responses (or raises queued exceptions)."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests: list[dict] = []

    def request(self, method, url, headers=None, timeout=None, **kw):
        self.requests.append({"method": method, "url": url, "headers": headers or {}, "timeout": timeout, **kw})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


FakeSession.post = lambda self, url, **kw: self.request("POST", url, **kw)


def gemini_ok(translations):
    """Build a successful generateContent payload from a translations list."""
    return {"candidates": [{"content": {"parts": [{"text": json.dumps({"translations": translations})}]},
                            "finishReason": "STOP"}]}
