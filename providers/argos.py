"""Argos Translate: fully local, optional. Needs `pip install argostranslate` AND language packages
installed by the user (we never download models automatically). Not exercised against the real
library in this repository's tests."""
from __future__ import annotations

from errors import ErrorKind, TranslationError
from langdetect_local import detect, normalize_code
from providers.base import Provider, TranslatedItem


class ArgosProvider(Provider):
    name = "argos"
    label = "Argos Translate (local)"
    paid_possible = False
    local = True
    max_items = 50
    max_chars = 12000

    def __init__(self, module=None) -> None:
        self._mod = module

    def _translate_mod(self):
        if self._mod is not None:
            return self._mod
        try:
            import argostranslate.translate as mod
            return mod
        except ImportError:
            return None

    def is_configured(self) -> bool:
        return self._translate_mod() is not None

    @property
    def model_id(self) -> str:
        return "local"

    def installed_codes(self) -> set[str]:
        mod = self._translate_mod()
        return {l.code for l in mod.get_installed_languages()} if mod else set()

    def translate_batch(self, items, target_name, target_code, cancel):
        mod = self._translate_mod()
        if mod is None:
            raise TranslationError(ErrorKind.NOT_CONFIGURED, "argostranslate missing", provider=self.name)
        target = normalize_code(target_code)
        installed = self.installed_codes()
        out = []
        for it in items:
            cancel.raise_if_cancelled()
            det = detect(it.text)
            src = det.lang
            if not src or src == target or src not in installed or target not in installed:
                raise TranslationError(ErrorKind.UNSUPPORTED, f"{src}->{target} not installed", provider=self.name)
            try:
                text = mod.translate(it.text, src, target)
            except Exception as exc:
                raise TranslationError(ErrorKind.SERVER, type(exc).__name__, provider=self.name) from exc
            out.append(TranslatedItem(it.id, text, True, src, provider=self.name))
        return out
