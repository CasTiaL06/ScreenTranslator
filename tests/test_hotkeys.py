import threading
import unittest

import hotkey_core as H
from hotkey_core import FakeWin32Api, HotkeyError, WinHotkeyBackend, parse_hotkey, validate_hotkeys


class ParseTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("Ctrl+Shift+F9"), (H.MOD_CONTROL | H.MOD_SHIFT, 0x78))
        self.assertEqual(parse_hotkey("ctrl+alt+t"), (H.MOD_CONTROL | H.MOD_ALT, ord("T")))
        self.assertEqual(parse_hotkey("Ctrl+1"), (H.MOD_CONTROL, ord("1")))
        self.assertEqual(parse_hotkey("F12"), (0, 0x7B))                      # bare F-keys are allowed
        self.assertEqual(parse_hotkey("Alt+PgUp"), (H.MOD_ALT, 0x21))

    def test_invalid(self):
        for bad in ("", "Ctrl+Shift", "T", "Ctrl+Foo", "Ctrl+A+B", "Ctrl+F25"):
            with self.assertRaises(HotkeyError, msg=bad):
                parse_hotkey(bad)

    def test_duplicates_and_invalid_reported_per_action(self):
        res = validate_hotkeys({"region": "Ctrl+Shift+F9", "fullscreen": "Shift+Ctrl+F9", "dismiss": "Q"})
        self.assertIsNone(res["region"])
        self.assertIn("already used", res["fullscreen"])
        self.assertIsNotNone(res["dismiss"])


class LifecycleTests(unittest.TestCase):
    BIND = {"region": parse_hotkey("Ctrl+Shift+F9"), "fullscreen": parse_hotkey("Ctrl+Shift+F10")}

    def test_register_dispatch_unregister(self):
        api = FakeWin32Api()
        backend = WinHotkeyBackend(api)
        got, evt = [], threading.Event()
        res = backend.start(self.BIND, lambda a: (got.append(a), evt.set()))
        self.assertTrue(all(r.ok for r in res.values()))
        self.assertEqual(set(api.registered), {1, 2})
        api.fire(2)
        self.assertTrue(evt.wait(2))
        self.assertEqual(got, ["fullscreen"])
        backend.stop()
        self.assertEqual(sorted(api.unregistered), [1, 2])                    # cleaned up on shutdown
        self.assertFalse(backend._thread and backend._thread.is_alive())

    def test_conflict_is_reported_not_hidden(self):
        taken = {parse_hotkey("Ctrl+Shift+F9")}
        api = FakeWin32Api(taken)
        backend = WinHotkeyBackend(api)
        res = backend.start(self.BIND, lambda a: None)
        self.assertFalse(res["region"].ok)
        self.assertIn("another application", res["region"].message)
        self.assertTrue(res["fullscreen"].ok)
        backend.stop()
        self.assertEqual(api.unregistered, [2])                               # only successful ones are released

    def test_reconfigure_clears_old_registrations(self):
        api = FakeWin32Api()
        backend = WinHotkeyBackend(api)
        backend.start(self.BIND, lambda a: None)
        backend.start({"region": parse_hotkey("Ctrl+Alt+F5")}, lambda a: None)
        self.assertEqual(sorted(api.unregistered[:2]), [1, 2])                # first set released before the second
        self.assertEqual(api.registered[1], parse_hotkey("Ctrl+Alt+F5"))
        backend.stop()

    def test_callback_exception_does_not_kill_loop(self):
        api = FakeWin32Api()
        backend = WinHotkeyBackend(api)
        calls, evt = [], threading.Event()
        def cb(a):
            calls.append(a)
            if len(calls) == 1:
                raise RuntimeError("boom")
            evt.set()
        backend.start(self.BIND, cb)
        api.fire(1); api.fire(1)
        self.assertTrue(evt.wait(2))
        backend.stop()
        self.assertEqual(len(calls), 2)

    def test_stop_is_idempotent(self):
        backend = WinHotkeyBackend(FakeWin32Api())
        backend.stop(); backend.stop()
        backend.start(self.BIND, lambda a: None)
        backend.stop(); backend.stop()


class AutostartTests(unittest.TestCase):
    class FakeReg:
        HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_SZ = 1, 2, 3, 4
        store = {}
        class _K:
            def __enter__(s): return s
            def __exit__(s, *a): return False
        def OpenKey(self, *a): return self._K()
        def SetValueEx(self, k, name, _r, _t, val): self.store[name] = val
        def QueryValueEx(self, k, name):
            if name not in self.store: raise OSError
            return self.store[name], 1
        def DeleteValue(self, k, name):
            if name not in self.store: raise FileNotFoundError
            del self.store[name]

    def test_set_and_unset(self):
        import winutil
        reg = self.FakeReg(); reg.store = {}
        self.assertTrue(winutil.set_start_with_windows(True, r"C:\Apps\ScreenTranslator.exe", reg))
        self.assertEqual(reg.store["ScreenTranslator"], '"C:\\Apps\\ScreenTranslator.exe" --minimized')
        self.assertTrue(winutil.is_start_with_windows(reg))
        self.assertTrue(winutil.set_start_with_windows(False, "", reg))
        self.assertFalse(winutil.is_start_with_windows(reg))

    def test_noop_off_windows(self):
        import sys, winutil
        if sys.platform != "win32":
            self.assertFalse(winutil.set_start_with_windows(True, "x"))
            self.assertEqual(winutil.get_foreground_window(), 0)


if __name__ == "__main__":
    unittest.main()
