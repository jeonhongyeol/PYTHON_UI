import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from server import Workspace

TRACE = """Traceback (most recent call last):
  File "D:\\das\\prices.py", line 2, in price
    return row["price"]
  File "D:\\env\\lib.py", line 42, in __getitem__
KeyError: 'price'
Process finished with exit code 1"""
SOURCE = 'def price(row):\n    return row["price"]\n\ndef other():\n    return 1\n'


class PyCharmTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "das"
        root.mkdir()
        self.file = root / "prices.py"
        self.file.write_text(SOURCE)
        self.app = Workspace(root, base / "state", base / "out")
        self.body = {
            "focus": "prices.py",
            "code": SOURCE,
            "console": TRACE,
            "question": "수정해줘",
        }
        self.runtime = self.app.studio.phi
        self.enterContext(
            patch.object(self.runtime, "available", return_value=["phi4-mini"])
        )

    def test_trace(self):
        with patch.object(
            self.runtime,
            "run",
            return_value='def price(row):\n    return row["amount"]',
        ) as ai:
            result = self.app.handle("ask", self.body)
            self.assertIn("KeyError", ai.call_args.args[1])
            self.assertNotIn("lib.py", ai.call_args.args[1])
            self.assertIn("2행", result["text"])
            self.assertEqual(
                result["proposal"], SOURCE.replace('["price"]', '["amount"]')
            )
            self.assertEqual(self.file.read_text(), SOURCE)

    def test_inline(self):
        body = dict(
            self.body, question=TRACE + "\n수정해줘", console="", auto_roles=True
        )
        with patch.object(self.runtime, "run", return_value="def price(row): return 2"):
            self.assertIn("diff", self.app.handle("ask", body))

    def test_results(self):
        with patch.object(
            self.runtime, "run", return_value="def other(): return 2"
        ) as ai:
            result = self.app.handle(
                "ask",
                dict(
                    self.body,
                    console="실제값 1",
                    question="기대값 2로 수정",
                    selection={"start": 5, "end": 5},
                ),
            )
            self.assertIn("실제값", ai.call_args.args[1])
            self.assertIn("기대값", ai.call_args.args[1])
            self.assertEqual(result["proposal"], SOURCE.replace("return 1", "return 2"))

    def test_ambiguous_and_mismatched(self):
        for log in ["실제값 1", TRACE.replace("prices.py", "wrong.py")]:
            with self.assertRaises(ValueError):
                self.app.handle("ask", dict(self.body, console=log))

    def test_stale(self):
        opened = self.app.view("prices.py")
        self.file.write_text("external = True")
        with self.assertRaisesRegex(ValueError, "변경"):
            self.app.handle(
                "save",
                {
                    "path": "prices.py",
                    "code": "old=True",
                    "revision": opened["revision"],
                },
            )
        self.assertEqual(self.file.read_text(), "external = True")

    def test_syntax(self):
        result = self.app.handle(
            "ask",
            dict(
                self.body,
                code="def f()\n    pass\n",
                console="SyntaxError: expected ':'",
            ),
        )
        self.assertIn("def f():", result["proposal"])

    def test_windows_revision(self):
        self.file.write_bytes(b"\xef\xbb\xbfprint(1)\r\n")
        revision = self.app.view("prices.py")["revision"]
        for n in [2, 3]:
            saved = self.app.save("prices.py", f"print({n})\n", revision)
            revision = saved["revision"]
            self.assertEqual(
                self.file.read_bytes(), b"\xef\xbb\xbf" + f"print({n})\r\n".encode()
            )
