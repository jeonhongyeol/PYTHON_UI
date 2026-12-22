import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import tempfile
import unittest

from app.error_lab import analyze_question, parse_traceback
from app.runtime import APP_BUDGET_MB, snapshot
from server import Workspace, HOME


class RuntimeTests(unittest.TestCase):
    def test_program_size_excludes_only_browser_profile(self):
        from app.runtime import program_bytes
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("script/profile", "script/engine", "web/profile"):
            (home / folder).mkdir(parents=True)
            (home / folder / "sample").write_bytes(b"123")
        self.assertEqual(program_bytes(home), 6)

    def test_snapshot_ok_on_repo(self):
        data = snapshot(HOME, HOME / "examples" / "das", HOME / "web", Path(tempfile.gettempdir()))
        self.assertTrue(data["offline"])
        self.assertLessEqual(data["program_mb"], APP_BUDGET_MB)
        self.assertTrue(data["ok"])

    def test_traceback_analysis(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "proj"
        folder = root / "pkg"
        folder.mkdir(parents=True)
        (folder / "bad.py").write_text("def run():\n    return missing\n", encoding="utf-8")
        text = (
            'Traceback (most recent call last):\n'
            f'  File "{folder / "bad.py"}", line 2, in run\n'
            '    return missing\n'
            'NameError: name \'missing\' is not defined\n'
        )
        parsed = parse_traceback(text)
        self.assertEqual(parsed["type"], "NameError")
        answer = analyze_question(text, "", root)
        self.assertIn("NameError", answer["text"])
        self.assertIn("pkg/bad.py:2", answer["text"])

    def test_diagnose_endpoint(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "das"
        root.mkdir()
        app = Workspace(root, base / "state")
        report = app.handle("diagnose", {})
        self.assertIn("checks", report)
        self.assertIn("text", report)
        self.assertIn("ok", report)
        self.assertEqual(app.handle("diagnose", {"log": ""}), {"matched": False})
        self.assertTrue(app.handle("diagnose", {"log": "ValueError: invalid data"})["matched"])