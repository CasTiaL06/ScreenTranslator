import unittest

from langdetect_local import Verdict, classify, detect


class TargetFilterTests(unittest.TestCase):
    def v(self, text, target="tr"):
        return classify(text, target)

    def test_english_german_french_spanish_are_translated_for_turkish(self):
        self.assertIs(self.v("All game files have been verified successfully. You can now launch the game."), Verdict.TRANSLATE)
        self.assertIs(self.v("Die Dateien wurden erfolgreich überprüft und das Spiel ist bereit."), Verdict.TRANSLATE)
        self.assertIs(self.v("Les fichiers du jeu ont été vérifiés avec succès."), Verdict.TRANSLATE)
        self.assertIs(self.v("Los archivos del juego se han verificado correctamente."), Verdict.TRANSLATE)

    def test_turkish_text_is_left_alone(self):
        self.assertIs(self.v("Tüm oyun dosyaları başarıyla doğrulandı. Artık oyunu başlatabilirsiniz."), Verdict.TARGET)
        self.assertIs(self.v("Başlat"), Verdict.TARGET)            # ş is a unique Turkish letter

    def test_numbers_units_versions_brands_skipped(self):
        for t in ("1920x1080", "v1.2.3", "100%", "RTX4090", "YouTube", "FPS", "12:45", "C:\\Games\\a.exe", "support@example.com"):
            self.assertIs(self.v(t), Verdict.NON_LINGUISTIC, t)

    def test_short_ambiguous_words_are_not_filtered(self):
        for t in ("Save", "Options", "Start Game", "Ayarlar"):
            self.assertIn(self.v(t), (Verdict.UNKNOWN, Verdict.TRANSLATE), t)   # sent to the provider, never dropped

    def test_mixed_block(self):
        text = "Hello and welcome to the game\nMerhaba, bu bir deneme metnidir ve çok kısadır."
        self.assertIs(self.v(text), Verdict.MIXED)

    def test_non_latin_scripts(self):
        self.assertIs(self.v("こんにちは世界"), Verdict.TRANSLATE)
        self.assertIs(self.v("Привет мир как дела"), Verdict.TRANSLATE)
        self.assertEqual(detect("안녕하세요").lang, "ko")

    def test_other_targets(self):
        self.assertIs(classify("Hello world", "ja"), Verdict.TRANSLATE)          # Latin text, Japanese target
        self.assertIs(classify("This is an English sentence about the game.", "en"), Verdict.TARGET)
        self.assertIs(classify("これは日本語の文章です", "ja"), Verdict.TARGET)
        self.assertIs(classify("Die Datei wurde nicht gefunden und das ist ein Problem.", "iw"), Verdict.TRANSLATE)

    def test_target_code_variants(self):
        self.assertIs(classify("The quick brown fox jumps over the lazy dog and the cat.", "en-US"), Verdict.TARGET)


if __name__ == "__main__":
    unittest.main()
