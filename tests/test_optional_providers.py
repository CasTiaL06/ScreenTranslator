import unittest

from errors import ErrorKind, TranslationError
from providers.argos import ArgosProvider
from providers.base import RequestItem
from providers.libretranslate import LibreTranslateProvider
from retry import CancelToken
from tests.helpers import FakeResponse, FakeSession


def items(*t):
    return [RequestItem(f"B{i+1:03d}", x) for i, x in enumerate(t)]


class LibreTests(unittest.TestCase):
    def test_single_request_for_whole_batch_and_target_code(self):
        sess = FakeSession([FakeResponse(200, {"translatedText": ["a", "b"]})])
        out = LibreTranslateProvider("http://srv:5000/", "", sess).translate_batch(items("x", "y"), "German", "zh-CN", CancelToken())
        self.assertEqual([o.translation for o in out], ["a", "b"])
        self.assertEqual(len(sess.requests), 1)
        self.assertEqual(sess.requests[0]["json"]["q"], ["x", "y"])
        self.assertEqual(sess.requests[0]["json"]["target"], "zh")

    def test_length_mismatch_and_http_errors(self):
        for resp, kind in ((FakeResponse(200, {"translatedText": ["only one"]}), ErrorKind.INVALID_RESPONSE),
                           (FakeResponse(429, text="{}"), ErrorKind.RATE_LIMIT),
                           (FakeResponse(503, text="{}"), ErrorKind.UNAVAILABLE)):
            with self.assertRaises(TranslationError) as cm:
                LibreTranslateProvider("http://srv", "", FakeSession([resp])).translate_batch(items("x", "y"), "German", "de", CancelToken())
            self.assertIs(cm.exception.kind, kind)

    def test_needs_http_url(self):
        self.assertFalse(LibreTranslateProvider("").is_configured())
        self.assertFalse(LibreTranslateProvider("ftp://x").is_configured())
        self.assertTrue(LibreTranslateProvider("https://x").is_configured())


class ArgosTests(unittest.TestCase):
    class Lang:
        def __init__(self, code): self.code = code

    class Mod:
        def get_installed_languages(self): return [ArgosTests.Lang("en"), ArgosTests.Lang("tr")]
        def translate(self, text, src, dst): return f"{src}>{dst}:{text}"

    def test_translates_with_installed_pair(self):
        out = ArgosProvider(self.Mod()).translate_batch(items("The game is ready and we can now start playing it."), "Turkish", "tr", CancelToken())
        self.assertTrue(out[0].translation.startswith("en>tr:"))

    def test_missing_language_pack_is_reported_not_downloaded(self):
        with self.assertRaises(TranslationError) as cm:
            ArgosProvider(self.Mod()).translate_batch(items("Die Dateien wurden erfolgreich überprüft und das Spiel ist bereit."), "Turkish", "tr", CancelToken())
        self.assertIs(cm.exception.kind, ErrorKind.UNSUPPORTED)

    def test_not_installed(self):
        p = ArgosProvider()
        import sys
        if "argostranslate" not in sys.modules:
            self.assertFalse(p.is_configured())


if __name__ == "__main__":
    unittest.main()
