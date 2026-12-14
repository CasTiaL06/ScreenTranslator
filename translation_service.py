"""Orchestrates providers: cache, chunking, bounded retries, health-aware ordering and
user-approved fallback. Qt-free and fully mockable."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from cache import CacheEntry, CacheKey, TranslationCache
from errors import ErrorKind, TranslationError
from providers.base import Provider, RequestItem, TranslatedItem
from providers.gemini import OPTIONS_TAG
from retry import CancelToken, RetryPolicy, run_with_retry

log = logging.getLogger("screen_translator.service")

KNOWN = ("gemini", "google", "libretranslate", "argos")

_COOLDOWN = {ErrorKind.RATE_LIMIT: 30.0, ErrorKind.QUOTA: 900.0, ErrorKind.UNAVAILABLE: 20.0,
             ErrorKind.SERVER: 20.0, ErrorKind.TIMEOUT: 10.0, ErrorKind.AUTH: 300.0,
             ErrorKind.MODEL_UNAVAILABLE: 300.0}


class ProviderHealth:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._until: dict[str, float] = {}

    def record_failure(self, name: str, kind: ErrorKind, retry_after: float | None = None) -> None:
        cool = _COOLDOWN.get(kind)
        if cool is None:
            return
        if retry_after:
            cool = max(cool if kind is not ErrorKind.RATE_LIMIT else 0.0, retry_after)
        self._until[name] = self._clock() + cool

    def record_success(self, name: str) -> None:
        self._until.pop(name, None)

    def cooldown_left(self, name: str) -> float:
        return max(0.0, self._until.get(name, 0.0) - self._clock())

    def is_available(self, name: str) -> bool:
        return self.cooldown_left(name) <= 0.0


@dataclass
class TranslateOutcome:
    items: dict = field(default_factory=dict)       # id -> TranslatedItem
    provider: str = ""
    model: str = ""
    retries: int = 0
    fallback_used: bool = False
    cache_hits: int = 0
    cache_misses: int = 0
    duration_ms: float = 0.0


ProviderFactory = Callable[[str, object], "Provider | None"]


class TranslationService:
    def __init__(self, cache: TranslationCache, provider_factory: ProviderFactory,
                 health: ProviderHealth | None = None, sleep: Callable[[float], object] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.cache = cache
        self.factory = provider_factory
        self.health = health or ProviderHealth()
        self._sleep = sleep
        self._clock = clock

    # -- provider selection --------------------------------------------------------------------
    @staticmethod
    def candidate_names(cfg) -> list[str]:
        """Only providers the user explicitly chose (engine) or approved (auto list / fallback list)."""
        if cfg.engine == "auto":
            names = [n for n in cfg.auto_providers if n in KNOWN]
        else:
            names = [cfg.engine] + [n for n in cfg.fallback_providers if n in KNOWN and n != cfg.engine]
        return list(dict.fromkeys(names))

    def _providers(self, cfg) -> list[Provider]:
        provs = []
        for name in self.candidate_names(cfg):
            p = self.factory(name, cfg)
            if p is not None and p.is_configured():
                provs.append(p)
        if cfg.engine == "auto":                    # healthy ones first, cooling-down ones last
            provs.sort(key=lambda p: 0 if self.health.is_available(p.name) else 1)
        return provs

    def _key(self, p: Provider, cfg, text: str) -> CacheKey:
        return CacheKey(p.name, p.model_id, "auto", cfg.target_code, OPTIONS_TAG, text)

    # -- main entry ----------------------------------------------------------------------------
    def translate(self, cfg, items: list[RequestItem], cancel: CancelToken | None = None,
                  on_status: Callable[[str], None] | None = None) -> TranslateOutcome:
        t0 = self._clock()
        cancel = cancel or CancelToken()
        outcome = TranslateOutcome()
        if not items:
            return outcome
        providers = self._providers(cfg)
        if not providers:
            raise TranslationError(ErrorKind.NOT_CONFIGURED, "no configured provider")

        # 1) cache (checked against every provider the user approved)
        pending: list[RequestItem] = []
        for it in items:
            hit = None
            for p in providers:
                try:
                    hit = self.cache.get(self._key(p, cfg, it.text))
                except TranslationError:
                    hit = None
                if hit:
                    outcome.provider, outcome.model = p.name, p.model_id
                    break
            if hit:
                outcome.items[it.id] = TranslatedItem(it.id, hit.translation, hit.needs_translation,
                                                      hit.source_language, from_cache=True, provider=outcome.provider)
                outcome.cache_hits += 1
            else:
                pending.append(it)
                outcome.cache_misses += 1

        # 2) providers, in order, with approved fallback
        last_error: TranslationError | None = None
        for idx, p in enumerate(providers):
            if not pending:
                break
            cancel.raise_if_cancelled()
            try:
                done = self._run_provider(p, pending, cfg, cancel, on_status, outcome)
            except TranslationError as exc:
                if exc.kind is ErrorKind.CANCELLED:
                    raise
                self.health.record_failure(p.name, exc.kind, exc.retry_after)
                log.warning("provider failed: %s", exc.log_line())
                last_error = exc
                if idx + 1 < len(providers) and exc.kind not in (ErrorKind.OFFLINE,):
                    outcome.fallback_used = True
                    if on_status:
                        on_status("Switching to an approved fallback engine...")
                    continue
                raise
            self.health.record_success(p.name)
            outcome.provider, outcome.model = p.name, p.model_id
            for t in done:
                outcome.items[t.id] = t
            pending = [it for it in pending if it.id not in outcome.items]
        if pending and last_error:
            raise last_error
        outcome.duration_ms = (self._clock() - t0) * 1000.0
        return outcome

    def _chunks(self, p: Provider, items: list[RequestItem]) -> list[list[RequestItem]]:
        chunks, cur, chars = [], [], 0
        for it in items:
            if cur and (len(cur) >= p.max_items or chars + len(it.text) > p.max_chars):
                chunks.append(cur); cur, chars = [], 0
            cur.append(it); chars += len(it.text)
        if cur:
            chunks.append(cur)
        return chunks

    def _run_provider(self, p: Provider, items: list[RequestItem], cfg, cancel: CancelToken,
                      on_status, outcome: TranslateOutcome) -> list[TranslatedItem]:
        policy = RetryPolicy(max_extra_attempts=max(0, int(cfg.retry_extra_attempts)))
        results: list[TranslatedItem] = []

        def notify(attempt: int, delay: float, exc: TranslationError) -> None:
            outcome.retries += 1
            log.info("retry %d in %.1fs (%s)", attempt, delay, exc.kind.value)
            if on_status:
                on_status("Translation service is temporarily busy. Retrying..."
                          if exc.kind is not ErrorKind.TIMEOUT else "Translation is slow. Retrying...")

        for chunk in self._chunks(p, items):
            batch = run_with_retry(
                lambda c=chunk: p.translate_batch(c, cfg.target_language, cfg.target_code, cancel),
                policy, cancel, on_retry=notify, sleep=self._sleep)
            for t in batch:
                t.provider = p.name
                src_text = next(i.text for i in chunk if i.id == t.id)
                self.cache.put(self._key(p, cfg, src_text), CacheEntry(t.translation, t.needs_translation, t.source_language))
            results += batch
        return results
