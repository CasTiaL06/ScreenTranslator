"""Regression tests for the v0.2.1 bug-fix round (each class names the reported symptom)."""
import inspect
import pathlib
import random
import re
import sys
import unittest

import metrics
import winutil
from cache import TranslationCache
from config import Config
from errors import ErrorKind, TranslationError
from geometry import Rect
from langdetect_local import (Verdict, classify, foreign_ratio, has_spaceless_token, looks_technical,
                              suspect_translation)
from metrics import RunTimings
from overlay_layout import (LayoutItem, LayoutSettings, Mode, box_alpha, check_layout, layout)
from pipeline import Pipeline
from providers.base import Provider, RequestItem, TranslatedItem
from providers.gemini import GeminiClient, GeminiProvider, extract_text, validate_partial, validate_response
from providers.prompt import system_instruction, user_payload
from retry import CancelToken
from textblocks import Line
from translation_service import TranslationService
from tests.helpers import FakeProvider, FakeResponse, FakeSession, gemini_ok, pseudo_tr

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCREEN = Rect(0, 0, 1280, 720)


class ScriptedProvider(Provider):
    supports_force = True

    def __init__(self, fn, name="gemini", model="m", max_items=40):
        self.name, self.label, self._model, self.max_items, self.fn = name, name, model, max_items, fn
        self.calls = []

    def is_configured(self): return True

    @property
    def model_id(self): return self._model

    def translate_batch(self, items, target_name, target_code, cancel):
        self.calls.append([(i.id, i.force, i.fix_spacing) for i in items])
        return self.fn(items)


def ok(i, text=None, needs=True, **kw):
    return TranslatedItem(i.id, text if text is not None else pseudo_tr(i.text), needs, "en", **kw)


def svc(provider, **kw):
    return TranslationService(TranslationCache(), lambda n, c: provider, sleep=lambda d: None, **kw)


def cfg(**kw):
    c = Config(engine="gemini", fallback_providers=[])
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def items(*texts):
    return [RequestItem(f"B{i+1:03d}", t) for i, t in enumerate(texts)]


# --- "Download Complete, Performance Settings ... stay untranslated" / "F10: many English texts stay as they are"
class ShortLabelsAreSentTests(unittest.TestCase):
    def test_reported_headings_are_never_skipped_locally(self):
        for t in ("Download Complete", "Performance Settings", "Connection Status", "Display Settings", "System Information"):
            self.assertIn(classify(t, "tr"), (Verdict.TRANSLATE, Verdict.UNKNOWN), t)

    def test_all_caps_game_labels_are_sent(self):
        """v0.2.0 treated every 2-5 letter ALL-CAPS token as an acronym and never sent it."""
        for t in ("PLAY", "EXIT", "SAVE", "MENU", "NEXT", "BUILD", "OK", "BACK", "LOAD"):
            self.assertFalse(looks_technical(t), t)
            self.assertIn(classify(t, "tr"), (Verdict.TRANSLATE, Verdict.UNKNOWN), t)

    def test_real_acronyms_and_numbers_still_skipped(self):
        for t in ("FPS", "GPU", "HDMI", "RTX4090", "1920x1080", "v1.2.3", "100%"):
            self.assertIs(classify(t, "tr"), Verdict.NON_LINGUISTIC, t)

    def test_turkish_text_still_skipped_but_short_foreign_headings_not_mistaken_for_turkish(self):
        self.assertIs(classify("Tüm oyun dosyaları başarıyla doğrulandı.", "tr"), Verdict.TARGET)
        self.assertIsNot(classify("Settings", "tr"), Verdict.TARGET)
        self.assertIsNot(classify("Start", "tr"), Verdict.TARGET)


# --- "only part of a paragraph / last few words translated", "same text, different results"
class QualityCheckTests(unittest.TestCase):
    EN = "By clicking Accept you agree to the terms of this license agreement and any applicable policies of the game."

    def test_unchanged_english_is_suspect_but_names_and_numbers_are_not(self):
        self.assertEqual(suspect_translation("Display Settings", "Display Settings", "tr"), "unchanged")
        self.assertEqual(suspect_translation("Display Settings", "Display Settings", "tr", needs_translation=False), "unchanged")
        self.assertIsNone(suspect_translation("1920x1080", "1920x1080", "tr", False))
        self.assertIsNone(suspect_translation("RTX4090", "RTX4090", "tr", False))
        self.assertIsNone(suspect_translation("Tüm dosyalar hazır ve oyun başlatılabilir.", "Tüm dosyalar hazır ve oyun başlatılabilir.", "tr", False))

    def test_half_translated_paragraph_is_detected(self):
        half = "By clicking Accept you agree to the terms of this license agreement ve geçerli tüm oyun politikalarını kabul edersiniz."
        self.assertEqual(suspect_translation(self.EN, half, "tr"), "still_foreign")
        self.assertGreater(foreign_ratio(half, "tr"), 0.2)

    def test_truncated_translation_is_detected(self):
        self.assertEqual(suspect_translation(self.EN, "kabul edersiniz.", "tr"), "too_short")
        self.assertEqual(suspect_translation(self.EN, "  ", "tr"), "empty")

    def test_good_translation_and_embedded_names_pass(self):
        good = "Kabul'a tıklayarak bu lisans sözleşmesinin şartlarını ve oyunun geçerli tüm politikalarını kabul etmiş olursunuz."
        self.assertIsNone(suspect_translation(self.EN, good, "tr"))
        named = "Steam Workshop üzerinden indirilen tüm dosyalar başarıyla doğrulandı ve oyun şimdi başlatılabilir durumda."
        self.assertIsNone(suspect_translation("All files downloaded from Steam Workshop were verified and the game can now start.", named, "tr"))

    def test_spaceless_ocr_text_detected(self):
        self.assertTrue(has_spaceless_token("Allrequiredfileshavebeendownloadedsuccessfully."))
        self.assertFalse(has_spaceless_token("All required files have been downloaded successfully."))


class MixedLanguageGroupingTests(unittest.TestCase):
    def test_english_and_turkish_lines_are_not_merged_into_one_block(self):
        from textblocks import GroupMode, clean_lines, group
        lines = [Line("All required files have been downloaded and the game is now ready to start.", 100, 100, 600, 22, .96),
                 Line("Tüm gerekli dosyalar indirildi ve oyun artık başlatılmaya hazır durumda.", 100, 126, 600, 22, .96)]
        self.assertEqual(len(group(clean_lines(lines), GroupMode.SMART)), 2)
        same = [Line("All required files have been downloaded and the game is now ready to", 100, 100, 600, 22, .96),
                Line("start playing with all of the features that you have unlocked so far.", 100, 126, 600, 22, .96)]
        self.assertEqual(len(group(clean_lines(same), GroupMode.SMART)), 1)


# --- Gemini response handling
class GeminiResponseTests(unittest.TestCase):
    def entry(self, i, **kw):
        return dict({"id": i, "source_language": "en", "needs_translation": True, "translation": "T" + i}, **kw)

    def test_partial_answer_returns_valid_part_and_missing_ids(self):
        out, missing = validate_partial({"translations": [self.entry("B001"), self.entry("B003")]}, items("a", "b", "c"))
        self.assertEqual([o.id for o in out], ["B001", "B003"])
        self.assertEqual(missing, ["B002"])
        with self.assertRaises(TranslationError):                    # the strict variant still refuses it
            validate_response({"translations": [self.entry("B001")]}, items("a", "b"))

    def test_malformed_answers_are_still_rejected_even_in_partial_mode(self):
        for bad in ({"translations": [self.entry("B001"), self.entry("B001")]}, {"translations": [self.entry("B777")]},
                    {"translations": [self.entry("B001", translation="  ")]}, {"translations": [self.entry("B001", needs_translation="yes")]}):
            with self.assertRaises(TranslationError):
                validate_partial(bad, items("a", "b"))

    def test_source_text_only_accepted_as_pure_respacing(self):
        it = [RequestItem("B001", "Allrequiredfilesdownloaded", fix_spacing=True)]
        good = validate_partial({"translations": [self.entry("B001", source_text="All required files downloaded")]}, it)[0][0]
        self.assertEqual(good.source_text, "All required files downloaded")
        rewrite = validate_partial({"translations": [self.entry("B001", source_text="Something else entirely")]}, it)[0][0]
        self.assertEqual(rewrite.source_text, "")
        unrequested = validate_partial({"translations": [self.entry("B001", source_text="All required files downloaded")]},
                                       [RequestItem("B001", "Allrequiredfilesdownloaded")])[0][0]
        self.assertEqual(unrequested.source_text, "")

    def test_max_tokens_is_reported_as_truncated_not_as_success(self):
        data = {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": '{"translations": [{"id": "B0'}]}}]}
        with self.assertRaises(TranslationError) as cm:
            extract_text(data)
        self.assertIs(cm.exception.kind, ErrorKind.TRUNCATED)
        self.assertFalse(cm.exception.retryable)

    def test_request_is_deterministic_and_prompt_forbids_skipping_labels(self):
        sess = FakeSession([FakeResponse(200, gemini_ok([{"id": "B001", "source_language": "en", "needs_translation": True, "translation": "Merhaba"}]))])
        GeminiProvider(GeminiClient("K", sess, use_disk_cache=False), "gemini-3.5-flash-lite").translate_batch(items("Hello"), "Turkish", "tr", CancelToken())
        self.assertEqual(sess.requests[0]["json"]["generationConfig"]["temperature"], 0.0)
        self.assertEqual(sess.requests[0]["timeout"][0], 5)
        self.assertLessEqual(sess.requests[0]["timeout"][1], 45)
        rules = system_instruction("Turkish")
        self.assertIn("MUST be translated", rules)
        self.assertIn("Never leave any part", rules)
        self.assertIn('"force":true', user_payload([RequestItem("B1", "x", force=True)]).replace(" ", ""))

    def test_timeout_scales_with_input_size_and_is_bounded(self):
        sess = FakeSession([FakeResponse(200, gemini_ok([{"id": "B001", "source_language": "en", "needs_translation": True, "translation": "x"}]))] * 2)
        prov = GeminiProvider(GeminiClient("K", sess, use_disk_cache=False), "m")
        prov.translate_batch(items("short"), "Turkish", "tr", CancelToken())
        prov.translate_batch(items("long text " * 1500), "Turkish", "tr", CancelToken())
        small, big = sess.requests[0]["timeout"][1], sess.requests[1]["timeout"][1]
        self.assertLess(small, big)
        self.assertEqual(big, 45.0)

    def test_usage_counts_are_kept_without_content(self):
        payload = gemini_ok([{"id": "B001", "source_language": "en", "needs_translation": True, "translation": "x"}])
        payload["usageMetadata"] = {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 900}
        prov = GeminiProvider(GeminiClient("K", FakeSession([FakeResponse(200, payload)]), use_disk_cache=False), "m")
        prov.translate_batch(items("Hello"), "Turkish", "tr", CancelToken())
        self.assertEqual(prov.last_usage, {"prompt": 10, "output": 5, "thoughts": 900})


# --- service: missing answers, truncation, repair, partial results, deadline
class ServiceRepairTests(unittest.TestCase):
    def test_unanswered_blocks_are_requested_again_in_smaller_requests(self):
        state = {"n": 0}
        def fn(its):
            state["n"] += 1
            return [ok(i) for i in (its[: len(its) // 2] if state["n"] == 1 else its)]
        p = ScriptedProvider(fn)
        out = svc(p).translate(cfg(), items(*[f"English sentence number {k} here" for k in range(6)]))
        self.assertEqual(len(out.items), 6)
        self.assertEqual(out.missing_ids, [])
        self.assertGreater(len(p.calls), 1)

    def test_block_that_is_never_answered_is_reported_not_hidden(self):
        def fn(its): return [ok(i) for i in its if i.id != "B002"]
        out = svc(ScriptedProvider(fn)).translate(cfg(), items("one two three four", "five six seven eight", "nine ten eleven"))
        self.assertEqual(out.missing_ids, ["B002"])
        self.assertEqual(set(out.items), {"B001", "B003"})

    def test_truncated_answer_splits_the_request(self):
        def fn(its):
            if len(its) > 2:
                raise TranslationError(ErrorKind.TRUNCATED, "MAX_TOKENS")
            return [ok(i) for i in its]
        p = ScriptedProvider(fn)
        out = svc(p).translate(cfg(), items(*[f"Sentence {k} of the long licence text" for k in range(8)]))
        self.assertEqual((len(out.items), out.missing_ids), (8, []))
        self.assertGreater(len(p.calls), 3)                              # 8 -> 4+4 -> 2+2... each failure splits
        self.assertLessEqual(min(len(c) for c in p.calls), 2)

    def test_invalid_answer_is_retried_then_split_instead_of_failing(self):
        def fn(its):
            if len(its) > 3:
                raise TranslationError(ErrorKind.INVALID_RESPONSE, "bad json")
            return [ok(i) for i in its]
        out = svc(ScriptedProvider(fn)).translate(cfg(), items(*[f"Another long English sentence {k}" for k in range(8)]))
        self.assertEqual(len(out.items), 8)

    def test_unchanged_heading_is_repaired_with_force_and_then_cached(self):
        def fn(its):
            return [ok(i, i.text, needs=False) if not i.force else ok(i) for i in its]
        p = ScriptedProvider(fn)
        s = svc(p)
        out = s.translate(cfg(), items("Display Settings", "System Information"))
        self.assertEqual(out.repaired, 2)
        self.assertEqual(out.suspect, {})
        self.assertTrue(all(t.translation != t.translation.title() or "çeviri" in t.translation for t in out.items.values()))
        self.assertEqual([f for call in p.calls for (_, f, _) in call], [False, False, True, True])
        again = s.translate(cfg(), items("Display Settings", "System Information"))
        self.assertEqual(len(p.calls), 2)                                 # served from cache: no new request
        self.assertEqual(again.cache_hits, 2)

    def test_short_unchanged_name_confirmed_after_second_ask_and_cached(self):
        p = ScriptedProvider(lambda its: [ok(i, i.text, needs=False) for i in its])
        s = svc(p)
        out = s.translate(cfg(), items("Steam"))
        self.assertEqual(out.suspect, {})
        s.translate(cfg(), items("Steam"))
        self.assertEqual(len(p.calls), 2)                                  # first ask + one forced re-ask, then cached

    def test_long_sentence_left_in_english_stays_flagged_and_is_not_cached(self):
        en = "All required files have been downloaded successfully and the game is ready."
        p = ScriptedProvider(lambda its: [ok(i, i.text, needs=False) for i in its])
        s = svc(p)
        out = s.translate(cfg(), items(en))
        self.assertEqual(out.suspect, {"B001": "unchanged"})
        s.translate(cfg(), items(en))
        self.assertEqual(len(p.calls), 4)                                  # nothing was cached

    def test_bad_model_skip_is_not_cached_when_not_plausible(self):
        p = ScriptedProvider(lambda its: [ok(i, i.text, needs=False) if not i.force else ok(i, pseudo_tr(i.text)) for i in its])
        s = svc(p)
        s.translate(cfg(), items("Connection Status"))
        out = s.translate(cfg(), items("Connection Status"))
        self.assertEqual(out.cache_hits, 1)                                # the REPAIRED translation is what got cached
        self.assertTrue(out.items["B001"].needs_translation)

    def test_partial_result_when_a_later_chunk_fails(self):
        def fn(its):
            if its[0].id in ("B003", "B004"):
                raise TranslationError(ErrorKind.UNAVAILABLE)
            return [ok(i) for i in its]
        out = svc(ScriptedProvider(fn, max_items=2)).translate(cfg(), items("a b c d", "e f g h", "i j k l", "m n o p"))
        self.assertEqual(set(out.items), {"B001", "B002"})
        self.assertEqual(sorted(out.missing_ids), ["B003", "B004"])
        self.assertEqual(out.error_kind, "unavailable")

    def test_first_chunk_failure_still_raises(self):
        p = ScriptedProvider(lambda its: (_ for _ in ()).throw(TranslationError(ErrorKind.AUTH)))
        with self.assertRaises(TranslationError) as cm:
            svc(p).translate(cfg(), items("Hello there"))
        self.assertIs(cm.exception.kind, ErrorKind.AUTH)

    def test_operation_deadline_bounds_the_wait(self):
        t = {"now": 0.0}
        def clock():
            t["now"] += 100.0
            return t["now"]
        p = ScriptedProvider(lambda its: [ok(i) for i in its])
        with self.assertRaises(TranslationError) as cm:
            TranslationService(TranslationCache(), lambda n, c: p, sleep=lambda d: None, clock=clock).translate(cfg(operation_timeout_seconds=30), items("Hello world"))
        self.assertIs(cm.exception.kind, ErrorKind.TIMEOUT)
        self.assertEqual(p.calls, [])

    def test_api_time_and_retry_wait_are_measured(self):
        n = {"i": 0}
        def fn(its):
            n["i"] += 1
            if n["i"] == 1:
                raise TranslationError(ErrorKind.UNAVAILABLE)
            return [ok(i) for i in its]
        out = svc(ScriptedProvider(fn)).translate(cfg(), items("Hello there my friend"))
        self.assertEqual(out.retries, 1)
        self.assertGreater(out.retry_wait_ms, 0)
        self.assertGreaterEqual(out.api_ms, 0)

    def test_repair_never_goes_to_a_provider_without_permission(self):
        web = FakeProvider("google")
        p = ScriptedProvider(lambda its: [ok(i, i.text, needs=False) for i in its])
        by = {"gemini": p, "google": web}
        s = TranslationService(TranslationCache(), lambda n, c: by.get(n), sleep=lambda d: None)
        s.translate(cfg(fallback_providers=[]), items("Display Settings"))
        self.assertEqual(web.calls, [])


# --- pipeline accounting, partial reporting, spaces, obstacles
class PipelineV021Tests(unittest.TestCase):
    IMG = __import__("numpy").full((720, 1280, 3), (20, 40, 80), dtype="uint8")

    class Ocr:
        loaded, last_init_ms = True, 0.0
        def __init__(self, lines): self.lines = lines
        def recognize(self, rgb, cfg): return [Line(l.text, l.x, l.y, l.w, l.h, l.conf) for l in self.lines]

    def go(self, lines, provider, **kw):
        pipe = Pipeline(self.Ocr(lines), svc(provider))
        return pipe.run(self.IMG, cfg(**kw), (0, 0), 1.0, 1.0, CancelToken())

    def test_all_reported_headings_reach_the_provider_and_come_back(self):
        names = ["Download Complete", "Performance Settings", "Connection Status", "Display Settings", "System Information", "PLAY"]
        lines = [Line(n, 100, 80 + 90 * k, 260, 24, .96) for k, n in enumerate(names)]
        p = ScriptedProvider(lambda its: [ok(i) for i in its])
        res = self.go(lines, p)
        self.assertEqual(len(res.items), 6)
        self.assertEqual(res.timings.sent, 6)

    def test_block_accounting_adds_up_and_skipped_blocks_become_obstacles(self):
        lines = [Line("Tüm oyun dosyaları başarıyla doğrulandı. Artık oyunu başlatabilirsiniz.", 100, 60, 600, 22, .97),
                 Line("1920x1080", 100, 160, 100, 22, .97),
                 Line("Welcome to the game, we hope you enjoy it a lot.", 100, 260, 500, 22, .97),
                 Line("Downloading all of the required files for the game now.", 100, 360, 500, 22, .97)]
        res = self.go(lines, ScriptedProvider(lambda its: [ok(i) for i in its]))
        t = res.timings
        self.assertEqual((t.lines_detected, t.blocks, t.skipped_target, t.skipped_non_linguistic, t.sent), (4, 4, 1, 1, 2))
        self.assertEqual(t.translated_blocks, 2)
        self.assertEqual(t.skipped_target + t.skipped_non_linguistic + t.sent, t.blocks)
        self.assertEqual(len(res.obstacles), 2)                           # the Turkish line and the number stay visible
        ys = sorted(o.y for o in res.obstacles)
        self.assertEqual(ys, [60.0, 160.0])
        self.assertEqual(res.warning, "")

    def test_missing_blocks_are_announced(self):
        lines = [Line("First English sentence to translate here.", 100, 100, 400, 22, .97),
                 Line("Second English sentence to translate here.", 100, 220, 400, 22, .97)]
        res = self.go(lines, ScriptedProvider(lambda its: [ok(i) for i in its if i.text.startswith("First")]))
        self.assertIn("Partial result: 1 of 2", res.warning)
        self.assertIn("1 not translated", res.warning)
        self.assertEqual((res.timings.outcome, res.timings.missing), ("partial", 1))
        self.assertEqual(len(res.obstacles), 1)                           # the unanswered block is not covered by others

    def test_failed_run_keeps_its_counters(self):
        lines = [Line("Welcome to the game, we hope you enjoy it a lot.", 100, 100, 400, 22, .97)]
        t = RunTimings()
        pipe = Pipeline(self.Ocr(lines), svc(ScriptedProvider(lambda its: (_ for _ in ()).throw(TranslationError(ErrorKind.AUTH)))))
        with self.assertRaises(TranslationError):
            pipe.run(self.IMG, cfg(), (0, 0), 1.0, 1.0, CancelToken(), timings=t)
        self.assertEqual((t.lines_detected, t.blocks, t.sent), (1, 1, 1))

    def test_fix_spacing_flag_sent_and_restored_text_used_for_bilingual(self):
        spaceless = "Allrequiredfileshavebeendownloadedsuccessfully."
        lines = [Line(spaceless, 100, 100, 500, 22, .95)]
        fixed = "All required files have been downloaded successfully."
        p = ScriptedProvider(lambda its: [ok(i, source_text=fixed) for i in its])
        res = self.go(lines, p)
        self.assertEqual(p.calls[0], [("B001", False, True)])
        self.assertEqual(res.items[0].orig_text, fixed)

    def test_centered_single_line_heading_keeps_centre_alignment(self):
        lines = [Line("Installation Complete", 460, 80, 360, 34, .98)]
        res = self.go(lines, ScriptedProvider(lambda its: [ok(i) for i in its]))
        self.assertEqual(res.items[0].align, "center")


# --- overlay layout: other text, padding, transparency
class OverlayV021Tests(unittest.TestCase):
    def item(self, i, x, y, w, h, text="Çok uzun bir çeviri metni burada yer alıyor", **kw):
        return LayoutItem(f"B{i}", Rect(x, y, w, h), text, line_h=h, **kw)

    def test_below_mode_does_not_cover_text_that_was_not_translated(self):
        it = self.item(1, 100, 100, 300, 24)
        neighbour = Rect(100, 130, 300, 24)                               # e.g. an already-Turkish heading directly below
        without = layout([it], SCREEN, LayoutSettings(mode=Mode.BELOW))
        self.assertTrue(without.placed[0].rect.intersects(neighbour), "demonstrates the v0.2.0 defect")
        res = layout([it], SCREEN, LayoutSettings(mode=Mode.BELOW), extra_obstacles=[neighbour])
        self.assertEqual(check_layout(res, SCREEN, obstacles=[neighbour]), [])

    def test_replace_growth_stops_at_untranslated_text(self):
        it = self.item(1, 100, 100, 120, 24, "Bu oldukça uzun bir çeviri metnidir ve genişlemek ister")
        wall = Rect(300, 98, 200, 28)
        res = layout([it], SCREEN, LayoutSettings(mode=Mode.REPLACE), extra_obstacles=[wall])
        self.assertEqual(check_layout(res, SCREEN, obstacles=[wall]), [])

    def test_random_scenes_never_cover_untranslated_text(self):
        rnd = random.Random(11)
        for trial in range(15):
            items_, obstacles = [], []
            for i in range(rnd.randint(4, 14)):
                w, h = rnd.randint(60, 260), rnd.choice([18, 24, 30])
                r = Rect(rnd.randint(0, 1280 - w), rnd.randint(0, 720 - h), w, h)
                if any(r.intersects(o) for o in obstacles + [x.rect for x in items_]):
                    continue
                if rnd.random() < 0.4:
                    obstacles.append(r)
                else:
                    items_.append(LayoutItem(f"B{i}", r, "Çeviri metni " * rnd.randint(1, 8), line_h=h))
            for mode in Mode:
                res = layout(items_, SCREEN, LayoutSettings(mode=mode), extra_obstacles=obstacles)
                self.assertEqual(check_layout(res, SCREEN, obstacles=obstacles), [], f"trial {trial} {mode}")
                self.assertEqual({p.id for p in res.placed + res.panel}, {i.id for i in items_})

    def test_padding_grows_with_text_height(self):
        small = layout([self.item(1, 100, 100, 300, 20, "Merhaba")], SCREEN).placed[0]
        heading = layout([self.item(2, 100, 300, 400, 56, "Merhaba")], SCREEN).placed[0]
        self.assertGreater(heading.pad, small.pad)
        self.assertGreaterEqual(heading.pad, 8)

    def test_box_alpha_rule_keeps_original_hidden(self):
        self.assertEqual(box_alpha(50, True, "replace"), int(255 * 0.92))      # covering boxes: never below 92 %
        self.assertEqual(box_alpha(100, True, "replace"), 255)
        self.assertEqual(box_alpha(50, False, "below"), int(255 * 0.5))        # non-covering boxes honour the slider
        self.assertEqual(box_alpha(50, False, "panel"), 245)

    def test_bilingual_reserves_room_for_divider(self):
        it = LayoutItem("B1", Rect(100, 100, 300, 22), "Merhaba dünya", orig_text="Hello world", line_h=22)
        res = layout([it], SCREEN, LayoutSettings(mode=Mode.BILINGUAL))
        self.assertEqual(check_layout(res, SCREEN), [])


# --- window / monitor decisions (pure parts) and memory query
class WindowLogicTests(unittest.TestCase):
    def test_foreground_change_rules(self):
        self.assertFalse(winutil.foreground_changed(5, 5, False))      # same window
        self.assertTrue(winutil.foreground_changed(5, 9, False))       # Alt+Tab to the browser
        self.assertFalse(winutil.foreground_changed(5, 9, True))       # our own overlay / settings window
        self.assertFalse(winutil.foreground_changed(5, 0, False))      # transient "no foreground" during Alt+Tab
        self.assertFalse(winutil.foreground_changed(0, 9, False))      # source unknown: watcher stays passive

    def test_fullscreen_detection_geometry(self):
        mon = (-1920, 0, 0, 1080)                                       # monitor left of the primary (negative coords)
        self.assertTrue(winutil.rect_covers_monitor((-1920, 0, 0, 1080), mon))
        self.assertTrue(winutil.rect_covers_monitor((-1920, 0, 0, 1081), mon))
        self.assertFalse(winutil.rect_covers_monitor((-1900, 30, -100, 900), mon))
        self.assertTrue(winutil.rect_covers_monitor((0, 0, 1280, 960), (0, 0, 1280, 960)))   # 4:3 mode on its own monitor

    # 123 is odd: window handles are always even, so it can never be a valid HWND on any Windows version.
    INVALID_HWND = 123

    @unittest.skipIf(sys.platform == "win32", "Linux/macOS fallback: the Win32 API does not exist here")
    def test_windows_only_helpers_fall_back_safely_on_other_platforms(self):
        self.assertFalse(winutil.is_fullscreen_window(self.INVALID_HWND))
        self.assertEqual(winutil.window_state(self.INVALID_HWND), "ok")      # cannot be determined -> assume fine
        self.assertEqual(winutil.get_window_pid(self.INVALID_HWND), 0)
        self.assertFalse(winutil.is_own_window(self.INVALID_HWND))
        self.assertFalse(winutil.is_own_window(0))

    @unittest.skipUnless(sys.platform == "win32", "real Win32 behaviour: only meaningful on Windows")
    def test_windows_helpers_report_an_invalid_handle_as_gone(self):
        self.assertEqual(winutil.window_state(self.INVALID_HWND), "gone")    # IsWindow() is false for a bogus HWND
        self.assertEqual(winutil.window_state(0), "ok")                      # 0 = "no source window": watcher stays passive
        self.assertFalse(winutil.is_fullscreen_window(self.INVALID_HWND))
        self.assertEqual(winutil.get_window_pid(self.INVALID_HWND), 0)
        self.assertFalse(winutil.is_own_window(self.INVALID_HWND))
        self.assertFalse(winutil.is_own_window(0))

    def test_memory_query_uses_explicit_prototypes_and_works_on_this_os(self):
        src = inspect.getsource(metrics._win_rss_mb)
        for needle in ("argtypes", "restype", "GetCurrentProcess", "wintypes.HANDLE"):
            self.assertIn(needle, src)
        if not hasattr(metrics.sys, "getwindowsversion"):
            self.assertIsInstance(metrics.process_rss_mb(), float)       # Linux path; the Windows path needs Windows


# --- packaging pipeline (static checks only: the real build needs Windows)
class PackagingTests(unittest.TestCase):
    ps1 = (ROOT / "packaging" / "build_windows.ps1").read_text("utf-8")
    iss = (ROOT / "packaging" / "installer.iss").read_text("utf-8")
    wf = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text("utf-8")
    version = re.search(r'__version__ = "(.+)"', (ROOT / "version.py").read_text("utf-8")).group(1)

    def test_version(self):
        # No literal version here: releases take their version from the Git tag, so bumping version.py must never
        # break the tests. The installer's own default only matters when ISCC runs without /DAppVersion.
        self.assertRegex(self.version, r"^[0-9]+\.[0-9]+\.[0-9]+")
        self.assertIn("#ifndef AppVersion", self.iss)
        self.assertRegex(self.iss, r'#define AppVersion "[0-9][0-9A-Za-z._+-]*"')

    def test_powershell_x86_path_bug_is_gone(self):
        code = "\n".join(l for l in self.ps1.splitlines() if not l.strip().startswith("#"))
        self.assertNotRegex(code, r'(?<!\{)\$env:ProgramFiles\(x86\)')
        self.assertIn("${env:ProgramFiles(x86)}", code)

    def test_missing_installer_fails_the_build(self):
        self.assertIn("[switch]$RequireInstaller", self.ps1)
        self.assertRegex(self.ps1, r"RequireInstaller[\s\S]{0,200}throw")
        self.assertIn('throw "Setup exe was not produced', self.ps1)
        self.assertIn('$ErrorActionPreference = "Stop"', self.ps1)

    def test_asset_names_match_the_release_spec(self):
        self.assertIn("ScreenTranslator-v$Version-win-x64-Setup.exe", self.ps1)
        self.assertIn("ScreenTranslator-v$Version-win-x64-Portable.zip", self.ps1)
        self.assertIn("SHA256SUMS.txt", self.ps1)
        self.assertIn("OutputBaseFilename=ScreenTranslator-v{#AppVersion}-win-x64-Setup", self.iss)

    def test_workflow_cannot_report_success_without_packages(self):
        self.assertIn("-RequireInstaller", self.wf)
        self.assertIn("-TestInstaller", self.wf)
        self.assertIn("if-no-files-found: error", self.wf)
        self.assertIn("fail_on_unmatched_files: true", self.wf)
        self.assertIn("contents: write", self.wf)
        self.assertNotIn("continue-on-error", self.wf)
        self.assertNotIn("does not match version.py", self.wf)               # no forced tag == version.py comparison

    def test_workflow_attaches_all_three_assets_to_the_release(self):
        tail = self.wf[self.wf.index("softprops/action-gh-release"):]
        for pat in ("Setup.exe", "Portable.zip", "SHA256SUMS.txt"):
            self.assertIn(pat, tail)
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", self.wf)

    @staticmethod
    def _code(text):
        return "\n".join(l for l in text.splitlines() if not l.strip().startswith(("#", ";")))

    @staticmethod
    def _pascal_code(text):
        """The [Code] section of an Inno script without comments (// , { } , (* *)) and with string literals blanked,
        so that only real code is inspected. (A plain substring count also counted MsgBox( inside comments.)"""
        body = text[text.lower().index("[code]") + 6:]
        out, i, n = [], 0, len(body)
        while i < n:
            c = body[i]
            if c == "'":
                j = i + 1
                while j < n:
                    if body[j] == "'":
                        if j + 1 < n and body[j + 1] == "'":
                            j += 2
                            continue
                        break
                    j += 1
                out.append("''")
                i = j + 1
            elif body.startswith("//", i):
                while i < n and body[i] != "\n":
                    i += 1
            elif c == "{":
                j = body.find("}", i)
                i = n if j < 0 else j + 1
            elif body.startswith("(*", i):
                j = body.find("*)", i)
                i = n if j < 0 else j + 2
            else:
                out.append(c)
                i += 1
        return "".join(out)

    def test_silent_uninstall_never_prompts_and_keeps_user_data(self):
        code = self._pascal_code(self.iss)
        calls = [l.strip() for l in code.splitlines() if re.search(r"msgbox\s*\(", l, re.I)]
        self.assertEqual(len(calls), 1, f"installer.iss [Code] must contain exactly ONE message-box call; found {len(calls)}: {calls}")
        self.assertEqual(len(re.findall(r"procedure\s+CurUninstallStepChanged", code, re.I)), 1,
                         "CurUninstallStepChanged is defined more than once (duplicated merge?)")
        self.assertNotRegex(code, re.compile(r"function\s+InitializeUninstall", re.I))      # no second place that could prompt
        # the only MsgBox is the ELSE branch of the silent check; silent mode sets purge := False and asks nothing
        self.assertRegex(code, re.compile(r"if\s+UninstallSilent\s+then\s+purge\s*:=\s*False\s+else\s+purge\s*:=\s*MsgBox\s*\(", re.I))
        self.assertRegex(code, re.compile(r"MB_YESNO\s+or\s+MB_DEFBUTTON2", re.I))           # interactive prompt: default answer No
        self.assertNotIn("MB_DEFAULT2", code)
        low = code.lower()
        self.assertEqual(low.count("deltree"), 1)
        self.assertGreater(low.index("deltree"), low.index("if purge then"))                   # user data is only deleted when purge

    def test_every_packaging_stage_has_a_timeout_and_a_log(self):
        code = self._code(self.ps1)
        self.assertNotRegex(code, r"Start-Process[^\n]*-Wait")                       # -Wait has no time limit
        self.assertIn("WaitForExit($TimeoutSec * 1000)", code)
        self.assertIn("taskkill.exe /PID", code)                                      # whole process tree is killed
        for stage in ("install", "selftest", "uninstall", "uninstall_cleanup"):
            self.assertRegex(code, rf"{stage}\s*=\s*\d+")
        self.assertIn('/LOG=`"$InLog`"', code)                                        # Inno writes an install log ...
        self.assertIn('/LOG=`"$UnLog`"', code)                                        # ... and an uninstall log
        self.assertIn("Show-Log", code)
        self.assertIn("::error title=", code)                                         # readable annotation in the Actions UI

    def test_uninstall_waits_for_the_temporary_uninstaller_copy(self):
        code = self._code(self.ps1)
        self.assertIn("/VERYSILENT", code)
        self.assertIn("/SUPPRESSMSGBOXES", code)
        self.assertRegex(code, r"Test-Path \"\$Dir\\ScreenTranslator\.exe\"")
        self.assertIn("did not remove the application", code)

    def test_install_and_uninstall_smoke_test_is_still_enabled_in_ci(self):
        self.assertIn("-TestInstaller", self.wf)
        self.assertIn("silent install / self-test / uninstall", self.ps1)
        self.assertIn('Invoke-SelfTest "$Dir\\ScreenTranslator.exe"', self._code(self.ps1))

    def test_workflow_job_and_steps_have_timeouts(self):
        self.assertRegex(self.wf, r"(?m)^    timeout-minutes: 15\b")
        self.assertRegex(self.wf, r"(?m)^        timeout-minutes: 12\b")
        try:
            import yaml
        except ImportError:
            return
        job = yaml.safe_load(self.wf)["jobs"]["build"]
        self.assertEqual(job["timeout-minutes"], 15)
        explicit = sorted(s["timeout-minutes"] for s in job["steps"] if "timeout-minutes" in s)
        self.assertEqual(explicit, [5, 12])                                           # Inno install + the build step

    def test_workflow_runs_on_main_commits_manual_runs_and_version_tags(self):
        self.assertRegex(self.wf, r'(?m)^    branches: \["main"\]')
        self.assertRegex(self.wf, r'(?m)^    tags: \["v\*"\]')
        self.assertRegex(self.wf, r"(?m)^  workflow_dispatch:")
        self.assertIn("cancel-in-progress: ${{ !startsWith(github.ref, 'refs/tags/') }}", self.wf)   # releases never cancelled
        try:
            import yaml
        except ImportError:
            return
        doc = yaml.safe_load(self.wf)
        triggers = doc.get("on", doc.get(True))                         # PyYAML reads the key `on` as boolean True
        self.assertEqual(triggers["push"]["branches"], ["main"])
        self.assertEqual(triggers["push"]["tags"], ["v*"])
        self.assertIn("workflow_dispatch", triggers)
        release = [s for s in doc["jobs"]["build"]["steps"] if "action-gh-release" in str(s.get("uses", ""))]
        self.assertEqual(len(release), 1)
        self.assertEqual(release[0]["if"], "startsWith(github.ref, 'refs/tags/v')")                 # only tags publish a release

    def test_taskkill_failure_cannot_hide_a_timeout(self):
        code = self._code(self.ps1)
        self.assertRegex(code, r"function Stop-Tree[\s\S]{0,300}try \{[^}]*taskkill\.exe[^}]*\}\s*catch")

    def test_packaging_files_are_ascii_only(self):
        for rel in ("packaging/build_windows.ps1", "packaging/installer.iss", ".github/workflows/build-windows.yml"):
            data = (ROOT / rel).read_bytes()
            self.assertEqual([b for b in data if b > 127], [], f"{rel}: non-ASCII bytes break Windows PowerShell 5.1 / Inno without BOM")

    def test_workflow_is_valid_yaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        doc = yaml.safe_load(self.wf)
        self.assertIn("build", doc["jobs"])


class ReleaseVersionTests(unittest.TestCase):
    """The Git tag is the release version; version.py never has to be edited by hand."""
    wf = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text("utf-8")
    ps1 = (ROOT / "packaging" / "build_windows.ps1").read_text("utf-8")
    iss = (ROOT / "packaging" / "installer.iss").read_text("utf-8")

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))
        import stamp_version
        cls.sv = stamp_version

    @staticmethod
    def _code(text):
        return "\n".join(l for l in text.splitlines() if not l.strip().startswith(("#", ";")))

    def test_tags_are_normalised_to_versions(self):
        for tag, version in (("v0.2.2", "0.2.2"), ("V2.1", "2.1"), ("v1.0.0-beta.1", "1.0.0-beta.1"), ("0.3.0", "0.3.0"), ("v0.2.2+build5", "0.2.2+build5")):
            self.assertEqual(self.sv.normalize_version(tag), version)

    def test_unusable_tags_are_rejected_before_they_reach_file_names(self):
        for bad in ("", "v", "v1 0", "release/1", "v1$(calc)", "..\\x", "v1;2", "-1"):
            with self.assertRaises(ValueError, msg=bad):
                self.sv.normalize_version(bad)

    def test_stamping_changes_only_the_version_line(self):
        import importlib.util
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            copy = pathlib.Path(d) / "version.py"
            shutil.copy(ROOT / "version.py", copy)
            before = copy.read_text("utf-8")
            self.assertEqual(self.sv.stamp("v0.2.2", copy), "0.2.2")
            after = copy.read_text("utf-8")
            self.assertEqual(self.sv.current(copy), "0.2.2")
            self.assertEqual([l for l in before.splitlines() if "__version__" not in l], [l for l in after.splitlines() if "__version__" not in l])
            self.assertEqual(self.sv.stamp("0.2.2", copy), "0.2.2")           # idempotent
            self.assertEqual(copy.read_text("utf-8"), after)
            spec = importlib.util.spec_from_file_location("stamped_version", copy)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertEqual(mod.__version__, "0.2.2")                          # this is what the packaged app reports
            self.assertEqual(mod.APP_NAME, "Screen Translator")
            with self.assertRaises(ValueError):
                self.sv.stamp("bad version", copy)

    def test_repository_version_file_is_valid(self):
        self.assertEqual(self.sv.normalize_version(self.sv.current()), self.sv.current())

    def test_no_blocking_tag_comparison_anywhere(self):
        for name, text in (("workflow", self.wf), ("build script", self.ps1)):
            code = self._code(text)
            for needle in ("ExpectedTag", "does not match version.py", "does not match"):
                self.assertNotIn(needle, code, f"{name} still contains a tag/version comparison: {needle}")

    def test_workflow_takes_the_version_from_the_tag(self):
        self.assertIn("name: Resolve version", self.wf)
        self.assertIn("REF_TYPE: ${{ github.ref_type }}", self.wf)
        self.assertIn("REF_NAME: ${{ github.ref_name }}", self.wf)
        self.assertNotIn("run: |\n          if (\"${{ github.ref_name", self.wf)         # tag names go through env, never into the script text
        self.assertIn('$env:REF_NAME -replace \'^[vV]\', \'\'', self.wf)
        self.assertIn("-Version $env:RELEASE_VERSION", self.wf)
        self.assertIn("steps.ver.outputs.version", self.wf)
        self.assertEqual(self.wf.count("-Version $env:RELEASE_VERSION"), 1)
        m = re.search(r"-notmatch '(\^\[0-9A-Za-z\].*?\$)'", self.wf)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), self.sv.VERSION_PATTERN)                   # workflow and Python validate identically

    def test_build_script_stamps_the_version_after_the_tests_and_before_packaging(self):
        code = self._code(self.ps1)
        self.assertIn('[string]$Version = ""', code)
        i_tests = code.index("unittest discover")
        i_stamp = code.index("tools\\stamp_version.py $Version")
        i_build = code.index('Write-Host "== PyInstaller =="')
        self.assertLess(i_tests, i_stamp)                                        # the tests still see the repository's own version.py
        self.assertLess(i_stamp, i_build)
        self.assertIn('"/DAppVersion=$Version"', code)                           # installer version + Setup file name
        self.assertIn("ScreenTranslator-v$Version-win-x64-Portable.zip", code)
        self.assertIn("ScreenTranslator-v$Version-win-x64-Setup.exe", code)
        self.assertIn("Invoke-SelfTest \"$App\\ScreenTranslator.exe\" \"selftest\" $Version", code)   # the exe must report the tag version
        self.assertIn('Screen Translator $ExpectVersion self-test', code)
        self.assertIn("OutputBaseFilename=ScreenTranslator-v{#AppVersion}-win-x64-Setup", self.iss)

    def test_release_step_still_publishes_only_for_tags(self):
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", self.wf)
        self.assertIn("fail_on_unmatched_files: true", self.wf)
        self.assertIn("dist/ScreenTranslator-v*-win-x64-Setup.exe", self.wf)


if __name__ == "__main__":
    unittest.main()
