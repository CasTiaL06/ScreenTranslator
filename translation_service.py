"""Orchestrates providers: cache, chunking, bounded retries, repair of missing/untranslated answers,
health-aware ordering and user-approved fallback. Qt-free and fully mockable."""
from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from cache import CacheEntry, CacheKey, TranslationCache
from errors import ErrorKind, TranslationError
from langdetect_local import Verdict, classify, looks_technical, suspect_translation
from providers.base import Provider, RequestItem, TranslatedItem
from providers.gemini import OPTIONS_TAG
from retry import CancelToken, RetryPolicy, run_with_retry

log = logging.getLogger("screen_translator.service")

KNOWN = ("gemini", "google", "libretranslate", "argos")
MAX_SPLIT_DEPTH = 3
REPAIR_CHUNK = 8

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
    items: dict = field(default_factory=dict)         # id -> TranslatedItem (complete or best-effort)
    provider: str = ""
    model: str = ""
    retries: int = 0
    fallback_used: bool = False
    cache_hits: int = 0
    cache_misses: int = 0
    duration_ms: float = 0.0
    api_ms: float = 0.0                               # time spent inside provider calls
    retry_wait_ms: float = 0.0                        # time spent waiting between retries
    missing_ids: list = field(default_factory=list)   # asked for, never answered
    suspect: dict = field(default_factory=dict)       # id -> reason (unchanged / too_short / still_foreign / empty)
    repaired: int = 0
    error_kind: str = ""                              # set when the result is partial because a provider failed
    usage: dict = field(default_factory=dict)         # token counts (prompt/output/thoughts), no content


ProviderFactory = Callable[[str, object], "Provider | None"]


def plausibly_untranslatable(text: str, target_code: str) -> bool:
    """True when 'no translation needed' is believable on local evidence alone."""
    return looks_technical(text) or classify(text, target_code) in (Verdict.TARGET, Verdict.NON_LINGUISTIC)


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

        pending: list[RequestItem] = []
        for it in items:                                         # 1) cache, checked against every approved provider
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
                outcome.items[it.id] = TranslatedItem(it.id, hit.translation, hit.needs_translation, hit.source_language,
                                                      from_cache=True, provider=outcome.provider, source_text=hit.source_text)
                outcome.cache_hits += 1
            else:
                pending.append(it)
                outcome.cache_misses += 1

        last_error: TranslationError | None = None
        for idx, p in enumerate(providers):                      # 2) providers in order, approved fallback only
            if not pending:
                break
            cancel.raise_if_cancelled()
            try:
                self._run_provider(p, pending, cfg, cancel, on_status, outcome, t0)
            except TranslationError as exc:
                if exc.kind is ErrorKind.CANCELLED:
                    raise
                self.health.record_failure(p.name, exc.kind, exc.retry_after)
                log.warning("provider failed: %s", exc.log_line())
                last_error = exc
                pending = [it for it in pending if it.id not in outcome.items]
                if idx + 1 < len(providers) and exc.kind not in (ErrorKind.OFFLINE,):
                    outcome.fallback_used = True
                    if on_status:
                        on_status("Switching to an approved fallback engine...")
                    continue
                break
            else:
                self.health.record_success(p.name)
            outcome.provider, outcome.model = p.name, p.model_id
            pending = [it for it in pending if it.id not in outcome.items]
            if pending and idx + 1 < len(providers):
                outcome.fallback_used = True                     # unanswered items go to the next APPROVED provider

        outcome.missing_ids = [it.id for it in pending]
        if pending and last_error is not None:
            fresh = [i for i in outcome.items.values() if not i.from_cache]
            if not fresh or last_error.kind in (ErrorKind.AUTH, ErrorKind.NOT_CONFIGURED):
                raise last_error                                  # nothing usable came back: surface the real error
            outcome.error_kind = last_error.kind.value            # partial result: reported, never passed off as complete
        outcome.duration_ms = (self._clock() - t0) * 1000.0
        return outcome

    # -- helpers ---------------------------------------------------------------------------------
    def _chunks(self, p: Provider, items: list[RequestItem], size: int | None = None) -> list[list[RequestItem]]:
        max_items = min(p.max_items, size) if size else p.max_items
        chunks, cur, chars = [], [], 0
        for it in items:
            if cur and (len(cur) >= max_items or chars + len(it.text) > p.max_chars):
                chunks.append(cur); cur, chars = [], 0
            cur.append(it); chars += len(it.text)
        if cur:
            chunks.append(cur)
        return chunks

    def _check_deadline(self, t0: float, limit: float) -> None:
        if self._clock() - t0 > limit:
            raise TranslationError(ErrorKind.TIMEOUT, "operation deadline reached")

    def _call(self, p: Provider, chunk: list[RequestItem], cfg, cancel: CancelToken, on_status,
              outcome: TranslateOutcome, t0: float, limit: float) -> list[TranslatedItem]:
        remaining = max(5.0, limit - (self._clock() - t0))
        policy = RetryPolicy(max_extra_attempts=max(0, int(cfg.retry_extra_attempts)), total_budget=min(25.0, remaining))

        def notify(attempt: int, delay: float, exc: TranslationError) -> None:
            outcome.retries += 1
            log.info("retry %d in %.1fs (%s)", attempt, delay, exc.kind.value)
            if on_status:
                on_status("Translation service is temporarily busy. Retrying..." if exc.kind is not ErrorKind.TIMEOUT
                          else "Translation is slow. Retrying...")

        def sleeper(d: float) -> None:
            outcome.retry_wait_ms += d * 1000.0
            (self._sleep or cancel.wait)(d)

        def attempt() -> list[TranslatedItem]:
            started = time.perf_counter()
            try:
                return p.translate_batch(chunk, cfg.target_language, cfg.target_code, cancel)
            finally:
                outcome.api_ms += (time.perf_counter() - started) * 1000.0

        batch = run_with_retry(attempt, policy, cancel, on_retry=notify, sleep=sleeper)
        usage = getattr(p, "last_usage", None)
        if usage:
            for k, v in usage.items():
                outcome.usage[k] = outcome.usage.get(k, 0) + int(v)
        return batch

    def _run_provider(self, p: Provider, items: list[RequestItem], cfg, cancel: CancelToken, on_status,
                      outcome: TranslateOutcome, t0: float) -> None:
        limit = float(getattr(cfg, "operation_timeout_seconds", 60) or 60)
        results: dict[str, TranslatedItem] = {}
        queue: deque = deque((c, 0) for c in self._chunks(p, items))

        try:
            while queue:
                cancel.raise_if_cancelled()
                self._check_deadline(t0, limit)
                chunk, depth = queue.popleft()
                try:
                    batch = self._call(p, chunk, cfg, cancel, on_status, outcome, t0, limit)
                except TranslationError as exc:
                    splittable = exc.kind in (ErrorKind.TRUNCATED, ErrorKind.INVALID_RESPONSE, ErrorKind.EMPTY_RESPONSE)
                    if splittable and len(chunk) > 1 and depth < MAX_SPLIT_DEPTH:
                        mid = len(chunk) // 2          # a smaller request is more likely to come back complete
                        queue.appendleft((chunk[mid:], depth + 1))
                        queue.appendleft((chunk[:mid], depth + 1))
                        log.info("splitting request of %d after %s", len(chunk), exc.kind.value)
                        continue
                    raise
                got = {t.id: t for t in batch if t.id in {c.id for c in chunk}}
                results.update(got)
                missing = [c for c in chunk if c.id not in got]
                if missing and depth < MAX_SPLIT_DEPTH:
                    log.info("%d of %d blocks unanswered; re-requesting", len(missing), len(chunk))
                    if len(missing) > 1:
                        mid = len(missing) // 2
                        queue.append((missing[:mid], depth + 1)); queue.append((missing[mid:], depth + 1))
                    else:
                        queue.append((missing, depth + 1))

            confirmed = self._quality_pass(p, items, results, cfg, cancel, on_status, outcome, t0, limit)
        finally:
            self._publish(p, items, results, cfg, outcome, locals().get("confirmed", set()))

    def _quality_pass(self, p, items, results, cfg, cancel, on_status, outcome, t0, limit) -> set:
        """Detect unchanged / too short / still-foreign answers and ask the provider once more, strictly."""
        suspects: dict[str, str] = {}
        for it in items:
            t = results.get(it.id)
            if t is None:
                continue
            reason = suspect_translation(it.text, t.translation, cfg.target_code, t.needs_translation)
            if reason:
                suspects[it.id] = reason
        confirmed: set = set()
        if suspects and p.supports_force and (self._clock() - t0) < limit * 0.7:
            by_id = {it.id: it for it in items}
            forced = [RequestItem(i, by_id[i].text, by_id[i].kind, force=True, fix_spacing=by_id[i].fix_spacing) for i in suspects]
            for chunk in self._chunks(p, forced, REPAIR_CHUNK):
                try:
                    batch = self._call(p, chunk, cfg, cancel, on_status, outcome, t0, limit)
                except TranslationError as exc:
                    if exc.kind is ErrorKind.CANCELLED:
                        raise
                    log.warning("repair request failed: %s", exc.log_line())
                    continue                                       # best effort; the suspect result stays flagged
                for t in batch:
                    old_reason = suspects.get(t.id)
                    if old_reason is None:
                        continue
                    outcome.repaired += 1
                    src = by_id[t.id].text
                    new_reason = suspect_translation(src, t.translation, cfg.target_code, t.needs_translation)
                    if new_reason is None:
                        results[t.id] = t
                        suspects.pop(t.id)
                    elif old_reason == "unchanged" and new_reason == "unchanged" and len(src.split()) <= 3:
                        results[t.id] = t                          # asked twice, still unchanged, short: a name / term
                        # (a long sentence that stays unchanged twice is a FAILURE and keeps its warning)
                        confirmed.add(t.id)
                        suspects.pop(t.id)
                    elif new_reason != "unchanged" and t.translation.strip() and \
                            " ".join(t.translation.split()) != " ".join(src.split()):
                        results[t.id] = t                          # better than before, still flagged
                        suspects[t.id] = new_reason
        outcome.suspect.update(suspects)
        return confirmed

    def _publish(self, p, items, results, cfg, outcome, confirmed) -> None:
        """Hand results to the outcome (also after a mid-way failure) and cache only trustworthy ones."""
        for it in items:
            t = results.get(it.id)
            if t is None:
                continue
            t.provider = p.name
            outcome.items[it.id] = t
            if it.id in outcome.suspect:
                continue                                           # never cache doubtful results
            if not t.needs_translation and it.id not in confirmed and not plausibly_untranslatable(it.text, cfg.target_code):
                continue                                           # a model's "leave as is" is not trusted for caching
            self.cache.put(self._key(p, cfg, it.text), CacheEntry(t.translation, t.needs_translation,
                                                                   t.source_language, t.source_text))
