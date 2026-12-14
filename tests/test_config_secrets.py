import json
import logging
import os
import tempfile
import unittest
from pathlib import Path

import config as C
from config import Config, load_config, migrate, save_config
from log_setup import MAX_BYTES, BACKUPS, setup_logging
from secrets_store import MemoryStore, NullStore, WindowsCredentialStore, default_store


class FailingStore(MemoryStore):
    def set(self, key, value): return False


class LyingStore(MemoryStore):
    """set() claims success but read-back differs: the plaintext key must NOT be removed."""
    def set(self, key, value): self._d[key] = "something-else"; return True


class MigrationTests(unittest.TestCase):
    def test_old_defaults_replaced_custom_kept(self):
        data, notes = migrate({"hotkey_region": "Ctrl+Alt+T", "hotkey_fullscreen": "Ctrl+Alt+F"})
        self.assertEqual((data["hotkey_region"], data["hotkey_fullscreen"]), ("Ctrl+Shift+F9", "Ctrl+Shift+F10"))
        self.assertTrue(notes)
        data, _ = migrate({"hotkey_region": "Ctrl+Alt+Q", "hotkey_fullscreen": "Ctrl+Shift+G"})
        self.assertEqual((data["hotkey_region"], data["hotkey_fullscreen"]), ("Ctrl+Alt+Q", "Ctrl+Shift+G"))

    def test_v1_fields_converted(self):
        data, _ = migrate({"overlay_mode": "cover", "merge_lines": False, "gemini_model": "gemini-2.5-flash",
                           "target_language": "German", "engine": "google", "bogus": 1})
        self.assertEqual(data["overlay_mode"], "replace")
        self.assertEqual(data["group_mode"], "line")
        self.assertEqual(data["gemini_model"], "")                       # known-dead model is not pinned any more
        self.assertEqual((data["target_language"], data["engine"]), ("German", "google"))
        self.assertNotIn("bogus", data)
        self.assertEqual(data["config_version"], 2)
        self.assertEqual(migrate({"overlay_mode": "below", "merge_lines": True})[0]["group_mode"], "smart")

    def test_user_chosen_model_is_kept(self):
        self.assertEqual(migrate({"gemini_model": "gemini-3.5-flash-lite"})[0]["gemini_model"], "gemini-3.5-flash-lite")

    def test_migration_is_idempotent(self):
        once, _ = migrate({"hotkey_region": "Ctrl+Alt+T"})
        twice, notes = migrate(once)
        self.assertEqual(once, twice)
        self.assertEqual(notes, [])

    def test_new_defaults(self):
        c = Config()
        self.assertEqual((c.hotkey_region, c.hotkey_fullscreen), ("Ctrl+Shift+F9", "Ctrl+Shift+F10"))
        self.assertEqual(c.gemini_model, "")
        self.assertEqual((c.overlay_mode, c.group_mode, c.engine), ("replace", "smart", "auto"))


class SecretFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write_legacy(self, key="AIzaLEGACYKEY1234567890"):
        self.path.write_text(json.dumps({"target_language": "Turkish", "engine": "gemini", "gemini_api_key": key,
                                         "hotkey_region": "Ctrl+Alt+T"}))

    def test_plaintext_key_moves_to_secure_store_and_leaves_json(self):
        self.write_legacy()
        store = MemoryStore()
        res = load_config(self.path, store)
        self.assertEqual(res.config.gemini_api_key, "AIzaLEGACYKEY1234567890")
        self.assertEqual(store.get("gemini_api_key"), "AIzaLEGACYKEY1234567890")
        self.assertNotIn("AIzaLEGACYKEY", self.path.read_text())
        self.assertEqual(json.loads(self.path.read_text())["config_version"], 2)
        self.assertEqual(res.config.hotkey_region, "Ctrl+Shift+F9")            # migrated too
        self.assertTrue(any("secure storage" in n for n in res.notes))

    def test_key_is_not_deleted_when_move_fails(self):
        for store in (FailingStore(), LyingStore()):
            self.write_legacy()
            res = load_config(self.path, store)
            self.assertEqual(res.config.gemini_api_key, "AIzaLEGACYKEY1234567890", type(store).__name__)
            self.assertIn("AIzaLEGACYKEY", self.path.read_text(), type(store).__name__)
            self.assertTrue(any("WARNING" in n for n in res.notes))

    def test_no_secure_store_keeps_key_in_file(self):
        self.write_legacy()
        res = load_config(self.path, NullStore())
        self.assertEqual(res.config.gemini_api_key, "AIzaLEGACYKEY1234567890")
        self.assertIn("AIzaLEGACYKEY", self.path.read_text())

    def test_save_never_writes_key_when_store_available(self):
        store = MemoryStore()
        cfg = Config(gemini_api_key="SECRET-123456")
        save_config(cfg, self.path, store)
        self.assertNotIn("SECRET-123456", self.path.read_text())
        self.assertEqual(load_config(self.path, store).config.gemini_api_key, "SECRET-123456")

    def test_clearing_key_removes_it_from_store(self):
        store = MemoryStore()
        save_config(Config(gemini_api_key="SECRET-123456"), self.path, store)
        save_config(Config(gemini_api_key=""), self.path, store)
        self.assertIsNone(store.get("gemini_api_key"))

    def test_roundtrip_preserves_settings(self):
        store = MemoryStore()
        cfg = Config(target_language="German", overlay_mode="below", auto_providers=["gemini", "google"], overlay_opacity=70)
        save_config(cfg, self.path, store)
        back = load_config(self.path, store).config
        self.assertEqual((back.target_language, back.overlay_mode, back.auto_providers, back.overlay_opacity),
                         ("German", "below", ["gemini", "google"], 70))

    def test_first_run_flag_and_corrupt_file(self):
        self.assertTrue(load_config(self.path, MemoryStore()).first_run)
        self.path.write_text("{ not json")
        res = load_config(self.path, MemoryStore())
        self.assertFalse(res.first_run)
        self.assertEqual(res.config.target_language, "Turkish")

    def test_env_var_key_fallback(self):
        os.environ["GEMINI_API_KEY"] = "ENVKEY-0123456"
        try:
            self.assertEqual(Config().api_key, "ENVKEY-0123456")
        finally:
            os.environ.pop("GEMINI_API_KEY")

    def test_windows_store_degrades_gracefully_off_windows(self):
        s = WindowsCredentialStore()
        if os.name != "nt":
            self.assertFalse(s.available)
            self.assertIsNone(s.get("x"))
            self.assertFalse(s.set("x", "y"))
        self.assertTrue(hasattr(default_store(), "available"))


class LoggingTests(unittest.TestCase):
    def test_rotating_bounded_and_redacting(self):
        with tempfile.TemporaryDirectory() as d:
            lg = setup_logging("DEBUG", Path(d))
            h = lg.handlers[0]
            self.assertEqual((h.maxBytes, h.backupCount), (MAX_BYTES, BACKUPS))
            lg.info("calling url?key=AIzaSyA1234567890123456789012345678901 for %s", "x-goog-api-key: topsecret123")
            for hd in lg.handlers:
                hd.flush()
            text = (Path(d) / "screen_translator.log").read_text()
            self.assertNotIn("AIzaSyA12345", text)
            self.assertNotIn("topsecret123", text)
            self.assertIn("[REDACTED]", text)
            for hd in list(lg.handlers):
                hd.close(); lg.removeHandler(hd)

    def test_describe_hides_screen_text(self):
        from log_setup import describe
        self.assertEqual(describe("my private text"), "<15 chars>")


if __name__ == "__main__":
    unittest.main()
