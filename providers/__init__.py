"""Provider registry."""
from __future__ import annotations

from providers.base import Provider, RequestItem, TranslatedItem   # noqa: F401

PROVIDER_LABELS = {
    "gemini": "Gemini API",
    "google": "Google Translate (unofficial)",
    "libretranslate": "LibreTranslate (self-hosted)",
    "argos": "Argos Translate (local)",
}
_gemini_clients: dict[str, object] = {}


def build_provider(name: str, cfg) -> Provider | None:
    """Create a provider for the current settings (cheap; HTTP sessions/model lists are shared)."""
    if name == "gemini":
        from providers.gemini import GeminiClient, GeminiProvider
        key = cfg.api_key
        client = _gemini_clients.get(key)
        if client is None:
            _gemini_clients.clear()
            client = _gemini_clients[key] = GeminiClient(key)
        return GeminiProvider(client, cfg.gemini_model)
    if name == "google":
        from providers.google_web import GoogleWebProvider
        return _shared("google", GoogleWebProvider)
    if name == "libretranslate":
        from providers.libretranslate import LibreTranslateProvider
        return LibreTranslateProvider(cfg.libretranslate_url, cfg.libretranslate_api_key)
    if name == "argos":
        from providers.argos import ArgosProvider
        return ArgosProvider()
    return None


_shared_instances: dict[str, Provider] = {}


def _shared(key: str, factory) -> Provider:
    if key not in _shared_instances:
        _shared_instances[key] = factory()      # keeps the rate limiter state across calls
    return _shared_instances[key]
