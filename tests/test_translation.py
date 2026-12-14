import json
import os
import tempfile
import unittest

import requests

from cache import CacheEntry, CacheKey, TranslationCache
from config import Config
from errors import ErrorKind, TranslationError, redact
from providers.base import RequestItem, map_http_error, parse_retry_delay
from providers.gemini import (GeminiClient, GeminiProvider, ModelInfo, filter_text_models, pick_default_model,
                              validate_response)
from providers.google_web import GoogleWebProvider, RateLimiter
from providers.prompt import strip_label
from retry import CancelToken, RetryPolicy, compute_delay, run_with_retry
from translation_service import ProviderHealth, TranslationService
from tests.helpers import FakeProvider, FakeResponse, FakeSession, gemini_ok


def err(kind, **kw):
    return TranslationError(kind, "x", provider="gemini", **kw)


def items(*texts):
    return [RequestItem(f"B{i+1:03d}", t, "paragraph") for i, t in enumerate(texts)]


# ------------------------------------------------------------------ HTTP error mapping (400/401/403/404/429/500/503)
class HttpMappingTests(unittest.TestCase):
    def kind(self, status, body="{}", ra=None):
        return map_http_error(status, body, ra, "gemini").kind

    def test_status_codes(self):
        self.assertIs(self.kind(400, '{"error":{"status":"INVALID_ARGUMENT","message":"bad field"}}'), ErrorKind.BAD_REQUEST)
        self.assertIs(self.kind(400, '{"error":{"status":"INVALID_ARGUMENT","message":"API key not valid. Please pass a valid API key."}}'), ErrorKind.AUTH)
        self.assertIs(self.kind(401), ErrorKind.AUTH)
        self.assertIs(self.kind(403), ErrorKind.AUTH)
        self.assertIs(self.kind(404, '{"error":{"status":"NOT_FOUND","message":"models/x is not found"}}'), ErrorKind.MODEL_UNAVAILABLE)
        self.assertIs(self.kind(500), ErrorKind.SERVER)
        self.assertIs(self.kind(503, '{"error":{"status":"UNAVAILABLE","message":"The model is overloaded."}}'), ErrorKind.UNAVAILABLE)
        self.assertIs(self.kind(504), ErrorKind.TIMEOUT)

    def test_429_short_term_vs_quota(self):
        short = '{"error":{"status":"RESOURCE_EXHAUSTED","message":"rate","details":[{"@type":"x.RetryInfo","retryDelay":"27s"}]}}'
        e = map_http_error(429, short, None, "gemini")
        self.assertIs(e.kind, ErrorKind.RATE_LIMIT)
        self.assertEqual(e.retry_after, 27.0)
        daily = ('{"error":{"status":"RESOURCE_EXHAUSTED","message":"quota","details":[{"violations":'
                 '[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}')
        self.assertIs(map_http_error(429, daily, None, "gemini").kind, ErrorKind.QUOTA)

    def test_retry_after_header_and_parse(self):
        self.assertEqual(map_http_error(429, "{}", "5", "g").retry_after, 5.0)
        self.assertEqual(parse_retry_delay("27.5s"), 27.5)
        self.assertIsNone(parse_retry_delay("soon"))

    def test_user_message_never_contains_raw_json_or_key(self):
        body = '{"error":{"code":503,"message":"overloaded key=AIzaSyA1234567890123456789012345678901"}}'
        e = map_http_error(503, body, None, "gemini")
        self.assertNotIn("{", e.user_message)
        self.assertNotIn("AIza", e.detail)
        self.assertEqual(e.user_message, "Translation service is temporarily busy.")

    def test_all_kinds_have_messages(self):
        for k in ErrorKind:
            self.assertTrue(TranslationError(k).user_message)


# ------------------------------------------------------------------ retries
class RetryTests(unittest.TestCase):
    def run_retry(self, errors, policy=None, clock=None):
        calls, sleeps = [], []
        seq = list(errors)

        def fn():
            calls.append(1)
            e = seq.pop(0)
            if e is None:
                return "ok"
            raise e
        try:
            res = run_with_retry(fn, policy or RetryPolicy(), CancelToken(), sleep=sleeps.append, rng=lambda: 0.5,
                                 clock=clock or (lambda: 0.0))
        except TranslationError as exc:
            res = exc
        return res, len(calls), sleeps

    def test_503_then_success(self):
        res, n, sleeps = self.run_retry([err(ErrorKind.UNAVAILABLE), None])
        self.assertEqual((res, n, len(sleeps)), ("ok", 2, 1))

    def test_default_is_at_most_two_extra_attempts(self):
        res, n, sleeps = self.run_retry([err(ErrorKind.UNAVAILABLE)] * 5)
        self.assertIsInstance(res, TranslationError)
        self.assertEqual(n, 3)
        self.assertEqual(len(sleeps), 2)

    def test_exponential_backoff_with_jitter_grows(self):
        p = RetryPolicy()
        d0, d1 = compute_delay(p, 0, None, lambda: 0.0), compute_delay(p, 1, None, lambda: 0.0)
        self.assertEqual((d0, d1), (0.8, 1.6))
        self.assertGreater(compute_delay(p, 0, None, lambda: 1.0), d0)       # jitter adds
        self.assertLessEqual(compute_delay(p, 10, None, lambda: 0.0), p.max_delay)

    def test_non_retryable_not_retried(self):
        for kind in (ErrorKind.AUTH, ErrorKind.MODEL_UNAVAILABLE, ErrorKind.QUOTA, ErrorKind.BAD_REQUEST, ErrorKind.OFFLINE):
            res, n, _ = self.run_retry([err(kind), None])
            self.assertEqual(n, 1, kind)
            self.assertIsInstance(res, TranslationError)

    def test_retry_after_honoured(self):
        res, n, sleeps = self.run_retry([err(ErrorKind.RATE_LIMIT, retry_after=3.0), None])
        self.assertEqual(res, "ok")
        self.assertGreaterEqual(sleeps[0], 3.0)

    def test_retry_after_longer_than_budget_gives_up_immediately(self):
        res, n, sleeps = self.run_retry([err(ErrorKind.RATE_LIMIT, retry_after=120.0), None])
        self.assertEqual((n, sleeps), (1, []))
        self.assertIs(res.kind, ErrorKind.RATE_LIMIT)

    def test_total_budget_enforced(self):
        t = {"now": 0.0}
        def clock():
            t["now"] += 20.0                    # every clock read burns 20 s
            return t["now"]
        res, n, _ = self.run_retry([err(ErrorKind.SERVER)] * 5, RetryPolicy(total_budget=15.0), clock)
        self.assertEqual(n, 1)

    def test_cancel_stops_retry_loop(self):
        token = CancelToken()
        def fn():
            token.cancel()
            raise err(ErrorKind.UNAVAILABLE)
        with self.assertRaises(TranslationError) as cm:
            run_with_retry(fn, RetryPolicy(), token, sleep=lambda d: None)
        self.assertIn(cm.exception.kind, (ErrorKind.CANCELLED, ErrorKind.UNAVAILABLE))
        self.assertTrue(token.cancelled)


# ------------------------------------------------------------------ Gemini response validation / block-ID matching
class ValidationTests(unittest.TestCase):
    def good(self, ids, **over):
        return {"translations": [dict({"id": i, "source_language": "en", "needs_translation": True, "translation": f"T-{i}"}, **over)
                                 for i in ids]}

    def test_valid_response_matched_by_id_not_position(self):
        its = items("a", "b", "c")
        parsed = self.good(["B003", "B001", "B002"])               # shuffled by the model
        out = validate_response(parsed, its)
        self.assertEqual([o.id for o in out], ["B001", "B002", "B003"])
        self.assertEqual(out[0].translation, "T-B001")

    def test_rejects_missing_duplicate_unknown_extra(self):
        its = items("a", "b")
        for parsed in (self.good(["B001"]),                                  # missing
                       self.good(["B001", "B001", "B002"]),                  # duplicate
                       self.good(["B001", "B002", "B999"]),                  # unknown/extra
                       {"translations": "nope"}, [], {"x": 1}):              # wrong shape
            with self.assertRaises(TranslationError) as cm:
                validate_response(parsed, its)
            self.assertIs(cm.exception.kind, ErrorKind.INVALID_RESPONSE)

    def test_rejects_wrong_types_and_empty(self):
        its = items("a")
        bad = {"translations": [{"id": "B001", "needs_translation": "yes", "translation": "x", "source_language": "en"}]}
        with self.assertRaises(TranslationError):
            validate_response(bad, its)
        empty = self.good(["B001"], translation="  ")
        with self.assertRaises(TranslationError) as cm:
            validate_response(empty, its)
        self.assertIs(cm.exception.kind, ErrorKind.EMPTY_RESPONSE)

    def test_needs_translation_false_keeps_original(self):
        out = validate_response(self.good(["B001"], needs_translation=False, translation="changed"), items("Merhaba"))
        self.assertEqual(out[0].translation, "Merhaba")
        self.assertFalse(out[0].needs_translation)

    def test_label_prefix_stripped_only_when_added_by_model(self):
        self.assertEqual(strip_label("Türkçe: Merhaba dünya", "Hello world", "Turkish"), "Merhaba dünya")
        self.assertEqual(strip_label("Translation: Merhaba", "Hello", "Turkish"), "Merhaba")
        self.assertEqual(strip_label("Turkish: Merhaba", "Hello", "Turkish"), "Merhaba")
        self.assertEqual(strip_label("Türkçe: Merhaba", "Türkçe: Hello", "Turkish"), "Türkçe: Merhaba")  # source had it
        self.assertEqual(strip_label("Çeviri sonucu burada", "Result here", "Turkish"), "Çeviri sonucu burada")

    def test_label_strip_happens_inside_validation(self):
        out = validate_response(self.good(["B001"], translation="Türkçe: Merhaba"), items("Hello"), "Turkish")
        self.assertEqual(out[0].translation, "Merhaba")


# ------------------------------------------------------------------ Gemini client: model list, pagination, errors
class GeminiClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SCREEN_TRANSLATOR_HOME"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("SCREEN_TRANSLATOR_HOME", None)
        self.tmp.cleanup()

    def page(self, names, token=None):
        models = [{"name": f"models/{n}", "displayName": n, "supportedGenerationMethods": m} for n, m in names]
        d = {"models": models}
        if token:
            d["nextPageToken"] = token
        return FakeResponse(200, d)

    def test_pagination_filtering_and_caching(self):
        gc = ["generateContent", "countTokens"]
        sess = FakeSession([
            self.page([("gemini-3.5-flash-lite", gc), ("text-embedding-004", ["embedContent"]), ("gemini-2.0-flash", gc)], "tok2"),
            self.page([("gemini-3.5-flash", gc), ("imagen-4", ["predict"]), ("gemini-2.5-flash-image", gc), ("gemini-x-tts", gc)]),
        ])
        client = GeminiClient("KEY", sess)
        models = client.list_models()
        self.assertEqual([m.id for m in models], ["gemini-2.0-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"])
        self.assertEqual(len(sess.requests), 2)
        self.assertEqual(sess.requests[0]["params"]["pageSize"], 1000)
        self.assertNotIn("pageToken", sess.requests[0]["params"])
        self.assertEqual(sess.requests[1]["params"]["pageToken"], "tok2")
        self.assertEqual(sess.requests[0]["headers"]["x-goog-api-key"], "KEY")
        client.list_models()                                         # served from memory: no new request
        self.assertEqual(len(sess.requests), 2)
        fresh = GeminiClient("KEY", FakeSession([]))                 # served from disk cache for the same key
        self.assertEqual(len(fresh.list_models()), 3)
        other_key = GeminiClient("OTHER", FakeSession([self.page([("gemini-3.5-flash", gc)])]))
        self.assertEqual(len(other_key.list_models()), 1)            # disk cache is bound to the key

    def test_force_refresh_hits_network(self):
        gc = ["generateContent"]
        sess = FakeSession([self.page([("gemini-3.5-flash", gc)]), self.page([("gemini-3.5-flash", gc), ("gemini-3.7-flash", gc)])])
        c = GeminiClient("K", sess, use_disk_cache=False)
        c.list_models()
        self.assertEqual(len(c.list_models(force=True)), 2)

    def test_default_model_is_dynamic_and_prefers_flash_lite(self):
        mk = lambda *ids: [ModelInfo(i, i, ("generateContent",)) for i in ids]
        self.assertEqual(pick_default_model(mk("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash")), "gemini-3.5-flash-lite")
        self.assertEqual(pick_default_model(mk("gemini-2.5-flash", "gemini-3.5-flash")), "gemini-3.5-flash")
        self.assertEqual(pick_default_model(mk("gemini-3.5-flash-lite-preview", "gemini-3.5-flash-lite")), "gemini-3.5-flash-lite")
        self.assertEqual(pick_default_model([]), "")

    def test_filter_requires_generate_content(self):
        raw = [{"name": "models/a", "supportedGenerationMethods": ["embedContent"]},
               {"name": "models/gemini-b", "supportedGenerationMethods": ["generateContent"]}]
        self.assertEqual([m.id for m in filter_text_models(raw)], ["gemini-b"])

    def test_network_errors_mapped(self):
        for exc, kind in ((requests.exceptions.ReadTimeout(), ErrorKind.TIMEOUT),
                          (requests.exceptions.ConnectionError(), ErrorKind.OFFLINE)):
            c = GeminiClient("K", FakeSession([exc]), use_disk_cache=False)
            with self.assertRaises(TranslationError) as cm:
                c.list_models()
            self.assertIs(cm.exception.kind, kind)

    def test_provider_end_to_end_with_mock_http(self):
        sess = FakeSession([FakeResponse(200, gemini_ok([{"id": "B001", "source_language": "en", "needs_translation": True, "translation": "Merhaba"}]))])
        prov = GeminiProvider(GeminiClient("K", sess, use_disk_cache=False), "gemini-3.5-flash-lite")
        out = prov.translate_batch(items("Hello"), "Turkish", "tr", CancelToken())
        self.assertEqual(out[0].translation, "Merhaba")
        req = sess.requests[0]
        self.assertIn("gemini-3.5-flash-lite:generateContent", req["url"])
        self.assertNotIn("K", req["url"])                                    # key travels in a header, never in the URL
        body = req["json"]
        self.assertIn("systemInstruction", body)
        self.assertIn("UNTRUSTED", body["systemInstruction"]["parts"][0]["text"])
        self.assertEqual(json.loads(body["contents"][0]["parts"][0]["text"])[0]["id"], "B001")
        self.assertNotIn("thinkingConfig", body["generationConfig"])          # not sent to non-2.5 models

    def test_test_connection_reports_each_step(self):
        gc = ["generateContent"]
        ok = FakeResponse(200, gemini_ok([{"id": "T1", "source_language": "en", "needs_translation": True, "translation": "Merhaba"}]))
        sess = FakeSession([self.page([("gemini-3.5-flash-lite", gc)]), ok])
        steps = GeminiClient("K", sess, use_disk_cache=False).test_connection()
        self.assertEqual([s[0] for s in steps], ["API key", "Model", "Test translation"])
        self.assertTrue(all(s[1] for s in steps))
        bad = GeminiClient("K", FakeSession([FakeResponse(400, text='{"error":{"message":"API key not valid"}}')]), use_disk_cache=False)
        steps = bad.test_connection()
        self.assertFalse(steps[0][1])
        self.assertNotIn("{", steps[0][2])
        missing = GeminiClient("K", FakeSession([self.page([("gemini-3.5-flash", gc)])]), use_disk_cache=False).test_connection("gemini-2.5-flash")
        self.assertFalse(missing[1][1])                                       # pinned model absent from the live list


# ------------------------------------------------------------------ cache
class CacheTests(unittest.TestCase):
    def key(self, model="m1", text="Hello", provider="gemini", target="tr"):
        return CacheKey(provider, model, "auto", target, "p2", text)

    def test_hit_miss_and_stats(self):
        c = TranslationCache()
        self.assertIsNone(c.get(self.key()))
        c.put(self.key(), CacheEntry("Merhaba", True, "en"))
        self.assertEqual(c.get(self.key()).translation, "Merhaba")
        s = c.stats()
        self.assertEqual((s["hits"], s["misses"], s["entries"]), (1, 1, 1))

    def test_isolation_by_model_provider_target(self):
        c = TranslationCache()
        c.put(self.key(), CacheEntry("Merhaba", True, "en"))
        self.assertIsNone(c.get(self.key(model="m2")))
        self.assertIsNone(c.get(self.key(provider="google")))
        self.assertIsNone(c.get(self.key(target="de")))
        self.assertIsNotNone(c.get(self.key()))

    def test_failed_or_empty_results_never_cached(self):
        c = TranslationCache()
        self.assertFalse(c.put(self.key(), CacheEntry("", True, "en")))
        self.assertFalse(c.put(self.key(text="  "), CacheEntry("x", True, "en")))
        self.assertTrue(c.put(self.key(), CacheEntry("Hello", False, "tr")))      # 'no translation needed' is a valid result
        self.assertEqual(c.stats()["entries"], 1)

    def test_lru_eviction_and_clear(self):
        c = TranslationCache(max_entries=3)
        for i in range(3):
            c.put(self.key(text=f"t{i}"), CacheEntry(f"x{i}", True, "en"))
        c.get(self.key(text="t0"))                                                # refresh t0
        c.put(self.key(text="t3"), CacheEntry("x3", True, "en"))
        self.assertIsNotNone(c.get(self.key(text="t0")))
        self.assertIsNone(c.get(self.key(text="t1")))                             # least recently used was evicted
        self.assertEqual(c.stats()["entries"], 3)
        c.clear()
        self.assertEqual(c.stats()["entries"], 0)

    def test_cache_is_memory_only(self):
        import cache
        with open(cache.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("open(", src)
        self.assertNotIn("json", src)


# ------------------------------------------------------------------ service: cache prevents requests, fallback permissions
class ServiceTests(unittest.TestCase):
    def make(self, providers, cfg=None, clock=None):
        by_name = {p.name: p for p in providers}
        sleeps = []
        svc = TranslationService(TranslationCache(), lambda n, c: by_name.get(n), ProviderHealth(clock or (lambda: 0.0)),
                                 sleep=sleeps.append)
        return svc, sleeps

    def cfg(self, **kw):
        c = Config(engine="gemini", fallback_providers=[], auto_providers=["gemini"])
        for k, v in kw.items():
            setattr(c, k, v)
        return c

    def test_cache_prevents_second_network_call(self):
        p = FakeProvider("gemini")
        svc, _ = self.make([p])
        a = svc.translate(self.cfg(), items("Hello", "World"))
        b = svc.translate(self.cfg(), items("Hello", "World"))
        self.assertEqual(len(p.calls), 1)
        self.assertEqual((a.cache_hits, a.cache_misses, b.cache_hits, b.cache_misses), (0, 2, 2, 0))
        self.assertTrue(all(t.from_cache for t in b.items.values()))

    def test_cache_not_shared_across_models(self):
        p1, p2 = FakeProvider("gemini", model="m1"), FakeProvider("gemini", model="m2")
        by = {"gemini": p1}
        svc = TranslationService(TranslationCache(), lambda n, c: by["gemini"], sleep=lambda d: None)
        svc.translate(self.cfg(), items("Hello"))
        by["gemini"] = p2                                                          # user switched the model
        svc.translate(self.cfg(), items("Hello"))
        self.assertEqual((len(p1.calls), len(p2.calls)), (1, 1))

    def test_failed_translation_not_cached(self):
        p = FakeProvider("gemini", script=[err(ErrorKind.AUTH)])
        svc, _ = self.make([p])
        with self.assertRaises(TranslationError):
            svc.translate(self.cfg(), items("Hello"))
        out = svc.translate(self.cfg(), items("Hello"))
        self.assertEqual(out.cache_hits, 0)

    def test_503_retried_twice_then_error_surfaced(self):
        p = FakeProvider("gemini", script=[err(ErrorKind.UNAVAILABLE)] * 5)
        svc, sleeps = self.make([p])
        msgs = []
        with self.assertRaises(TranslationError) as cm:
            svc.translate(self.cfg(), items("Hello"), on_status=msgs.append)
        self.assertIs(cm.exception.kind, ErrorKind.UNAVAILABLE)
        self.assertEqual(len(p.calls), 3)
        self.assertEqual(len(sleeps), 2)
        self.assertEqual(msgs.count("Translation service is temporarily busy. Retrying..."), 2)

    def test_503_then_recovery_reports_retry_count(self):
        p = FakeProvider("gemini", script=[err(ErrorKind.UNAVAILABLE), None])
        svc, _ = self.make([p])
        out = svc.translate(self.cfg(), items("Hello"))
        self.assertEqual((out.retries, len(p.calls)), (1, 2))

    def test_404_not_retried(self):
        p = FakeProvider("gemini", script=[err(ErrorKind.MODEL_UNAVAILABLE)])
        svc, sleeps = self.make([p])
        with self.assertRaises(TranslationError) as cm:
            svc.translate(self.cfg(), items("Hello"))
        self.assertEqual((cm.exception.kind, len(p.calls), sleeps), (ErrorKind.MODEL_UNAVAILABLE, 1, []))

    def test_429_quota_not_retried_rate_limit_is(self):
        pq = FakeProvider("gemini", script=[err(ErrorKind.QUOTA)])
        svc, _ = self.make([pq])
        with self.assertRaises(TranslationError):
            svc.translate(self.cfg(), items("a"))
        self.assertEqual(len(pq.calls), 1)
        pr = FakeProvider("gemini", script=[err(ErrorKind.RATE_LIMIT, retry_after=1.0), None])
        svc2, _ = self.make([pr])
        svc2.translate(self.cfg(), items("a"))
        self.assertEqual(len(pr.calls), 2)

    def test_no_fallback_without_user_permission(self):
        g = FakeProvider("gemini", script=[err(ErrorKind.UNAVAILABLE)] * 5)
        web = FakeProvider("google")
        svc, _ = self.make([g, web])
        with self.assertRaises(TranslationError):
            svc.translate(self.cfg(fallback_providers=[]), items("Hello"))
        self.assertEqual(len(web.calls), 0)                                      # text never left to another provider

    def test_fallback_only_to_approved_provider(self):
        g = FakeProvider("gemini", script=[err(ErrorKind.UNAVAILABLE)] * 5)
        web = FakeProvider("google")
        lt = FakeProvider("libretranslate")
        svc, _ = self.make([g, web, lt])
        out = svc.translate(self.cfg(fallback_providers=["google"]), items("Hello"))
        self.assertTrue(out.fallback_used)
        self.assertEqual((out.provider, len(web.calls), len(lt.calls)), ("google", 1, 0))

    def test_auto_uses_only_user_selected_providers(self):
        g = FakeProvider("gemini", script=[err(ErrorKind.UNAVAILABLE)] * 5, paid=True)
        web = FakeProvider("google")
        svc, _ = self.make([g, web])
        with self.assertRaises(TranslationError):
            svc.translate(self.cfg(engine="auto", auto_providers=["gemini"]), items("Hello"))
        self.assertEqual(len(web.calls), 0)
        svc2, _ = self.make([FakeProvider("gemini", script=[err(ErrorKind.UNAVAILABLE)] * 5), FakeProvider("google")])
        out = svc2.translate(self.cfg(engine="auto", auto_providers=["gemini", "google"]), items("Hello"))
        self.assertEqual(out.provider, "google")

    def test_auto_prefers_healthy_provider(self):
        t = {"now": 0.0}
        g, web = FakeProvider("gemini"), FakeProvider("google")
        svc, _ = self.make([g, web], clock=lambda: t["now"])
        svc.health.record_failure("gemini", ErrorKind.QUOTA)
        out = svc.translate(self.cfg(engine="auto", auto_providers=["gemini", "google"]), items("Hello"))
        self.assertEqual((out.provider, len(g.calls)), ("google", 0))
        t["now"] = 10_000.0                                                       # cooldown elapsed
        svc.cache.clear()
        out = svc.translate(self.cfg(engine="auto", auto_providers=["gemini", "google"]), items("Hello"))
        self.assertEqual(out.provider, "gemini")

    def test_offline_does_not_fall_back(self):
        g = FakeProvider("gemini", script=[err(ErrorKind.OFFLINE)])
        web = FakeProvider("google")
        svc, _ = self.make([g, web])
        with self.assertRaises(TranslationError) as cm:
            svc.translate(self.cfg(fallback_providers=["google"]), items("Hello"))
        self.assertIs(cm.exception.kind, ErrorKind.OFFLINE)
        self.assertEqual(len(web.calls), 0)

    def test_not_configured(self):
        svc, _ = self.make([FakeProvider("gemini", configured=False)])
        with self.assertRaises(TranslationError) as cm:
            svc.translate(self.cfg(), items("Hello"))
        self.assertIs(cm.exception.kind, ErrorKind.NOT_CONFIGURED)

    def test_cancel(self):
        svc, _ = self.make([FakeProvider("gemini")])
        token = CancelToken(); token.cancel()
        with self.assertRaises(TranslationError) as cm:
            svc.translate(self.cfg(), items("Hello"), token)
        self.assertIs(cm.exception.kind, ErrorKind.CANCELLED)

    def test_chunking_respects_provider_limits(self):
        p = FakeProvider("gemini", max_items=2)
        svc, _ = self.make([p])
        svc.translate(self.cfg(), items("a", "b", "c", "d", "e"))
        self.assertEqual([len(c) for c in p.calls], [2, 2, 1])

    def test_duplicates_in_one_request_are_all_answered(self):
        p = FakeProvider("gemini")
        svc, _ = self.make([p])
        out = svc.translate(self.cfg(), items("Same", "Same"))
        self.assertEqual(set(out.items), {"B001", "B002"})


# ------------------------------------------------------------------ Google (unofficial) provider
class GoogleProviderTests(unittest.TestCase):
    class Tr:
        def __init__(self, log, fail=None):
            self.log, self.fail = log, fail
        def translate(self, text):
            self.log.append(text)
            if self.fail:
                raise self.fail
            return "TR:" + text

    def test_sequential_and_rate_limited(self):
        log, t, waits = [], {"now": 0.0}, []
        class Cancel(CancelToken):
            def wait(self, s): waits.append(s); t["now"] += s; return False
        lim = RateLimiter(0.4, clock=lambda: t["now"])
        prov = GoogleWebProvider(lambda code: self.Tr(log), lim)
        out = prov.translate_batch(items("a", "b", "c"), "Turkish", "tr", Cancel())
        self.assertEqual(log, ["a", "b", "c"])                         # one request per text, in order, no parallelism
        self.assertEqual(len(waits), 2)                                # first call free, then min interval enforced
        self.assertAlmostEqual(sum(waits), 0.8)
        self.assertEqual(out[0].translation, "TR:a")

    def test_too_many_requests_mapped_to_rate_limit(self):
        class TooManyRequests(Exception): pass
        prov = GoogleWebProvider(lambda c: self.Tr([], TooManyRequests()), RateLimiter(0))
        with self.assertRaises(TranslationError) as cm:
            prov.translate_batch(items("a"), "Turkish", "tr", CancelToken())
        self.assertIs(cm.exception.kind, ErrorKind.RATE_LIMIT)
        self.assertTrue(cm.exception.retryable)

    def test_unchanged_text_marked_as_not_needing_translation(self):
        class Echo:
            def translate(self, t): return t
        out = GoogleWebProvider(lambda c: Echo(), RateLimiter(0)).translate_batch(items("Merhaba"), "Turkish", "tr", CancelToken())
        self.assertFalse(out[0].needs_translation)

    def test_batch_limits_exposed(self):
        self.assertLessEqual(GoogleWebProvider.max_chars, 5000)


class RedactionTests(unittest.TestCase):
    def test_redact(self):
        self.assertNotIn("AIzaSyA1234567890123456789012345678901", redact("url?key=AIzaSyA1234567890123456789012345678901"))
        self.assertNotIn("supersecretvalue", redact("x-goog-api-key: supersecretvalue"))
        self.assertEqual(redact("plain message"), "plain message")


if __name__ == "__main__":
    unittest.main()
