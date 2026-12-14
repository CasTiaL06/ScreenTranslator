import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import check_names


class CheckNamesTests(unittest.TestCase):
    def test_detects_undefined_name_and_accepts_valid_code(self):
        with tempfile.TemporaryDirectory() as d:
            bad = pathlib.Path(d) / "bad.py"
            bad.write_text("import os\n\ndef f():\n    return os.getcwd() + undefined_thing\n")
            good = pathlib.Path(d) / "good.py"
            good.write_text("import os\n\ndef f(x):\n    y = x\n    return os.getcwd() + str(y) + len('a')\n")
            self.assertTrue(any("undefined_thing" in p for p in check_names.check(bad)))
            self.assertEqual(check_names.check(good), [])

    def test_project_has_no_undefined_names(self):
        problems = []
        for p in check_names.ROOT.rglob("*.py"):
            if not any(part in check_names.SKIP for part in p.parts):
                problems += check_names.check(p)
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
