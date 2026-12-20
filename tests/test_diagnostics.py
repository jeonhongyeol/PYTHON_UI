import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.diagnostics import DATABASE, HTTP_HELP, RULES
from server import Workspace


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        self.root.mkdir()
        self.app = Workspace(self.root, base / "state")
        self.src = "import requests\ndef process():\n    res = requests.get(url)\n    data = res.json()\n"
        (self.root / "job.py").write_text(self.src, encoding="utf8")
        self.log = (
            'Traceback (most recent call last):\n  File "D:\\das\\job.py", line 4, in process\n'
            '    data = res.json()\n  File "/usr/lib/python3/site-packages/requests/models.py", line 96, in json\n'
            "    raise err\nrequests.exceptions.JSONDecodeError: Expecting value: line 1 column 1"
        )

    def ask(self, log, **kwargs):
        with patch.object(self.app.studio.phi, "run", side_effect=AssertionError):
            return self.app.handle(
                "diagnose",
                {"log": log, "focus": "job.py", "source": self.src, "review": True}
                | kwargs,
            )

    def test_json_proposal(self):
        d = self.ask(self.log)
        self.assertEqual(d["line"], 4)
        self.assertIn("process", d["text"])
        self.assertIn("raise_for_status", d["merge_spans"][0]["new"])
        self.assertEqual((self.root / "job.py").read_text(), self.src)
        self.assertNotIn("diff", self.ask(self.log, review=False))

    def test_moved_or_ambiguous(self):
        moved = self.ask(self.log, source="# moved\n" + self.src)
        self.assertEqual(moved["line"], 5)
        self.assertNotIn("diff", moved)
        self.assertNotIn("line", self.ask(self.log, source="# moved\n" + self.src * 2))

    def test_paths(self):
        for name in ["a", "b"]:
            (self.root / name).mkdir()
            (self.root / name / "copy.py").write_text("x=0")
        self.assertNotIn("path", self.ask("copy.py:1 ValueError"))
        self.assertEqual(self.ask("b/copy.py:1 ValueError")["path"], "b/copy.py")
        self.assertNotIn("path", self.ask("../job.py:4 KeyError"))
        self.assertNotIn("path", self.ask("job.py:999 KeyError"))

    def test_current_buffer(self):
        for expr, expected in [
            ("df['price']", "DataFrame"),
            ("data['rows']", "API 응답"),
            ("codelist[k]", "코드표"),
        ]:
            self.assertIn(expected, self.ask("1라인 KeyError", source=expr)["text"])
        self.assertIn("분모", self.ask("job.py:1", source="a/b")["text"])

    def test_http(self):
        r = self.ask('{"statusCode":500,"message":"Internal Server Error"} 에러원인은?')
        self.assertIn("서버 내부", r["text"])
        self.assertNotIn("diff", r)
        self.assertIn("timeout", self.ask("job.py:3 ReadTimeout")["text"])

    def test_final_exception(self):
        d = self.ask("Traceback (most recent call last):\nKeyError: x\n" + self.log)
        self.assertEqual(d["signature"], "JSONDecodeError")

    def test_confirmation(self):
        key = self.ask("KeyError: secret")["signature"]
        self.app.handle("diagnosis-confirm", {"signature": key})
        self.assertIn("1회", self.ask("KeyError: other")["text"])
        with self.assertRaises(ValueError):
            self.app.handle("diagnosis-confirm", {"signature": "secret"})

    def test_syntax(self):
        d = self.ask(
            'File "job.py", line 1\n    if ok\nSyntaxError: expected colon',
            source="if ok\n    pass",
        )
        self.assertEqual(d["merge_spans"][0]["new"], "if ok:")

    def test_catalog(self):
        for name in list(RULES) + list(DATABASE) + [f"HTTP {n}" for n in HTTP_HELP]:
            with self.subTest(name=name):
                self.assertEqual(self.ask(name + ": test").get("signature"), name)
        self.assertFalse(self.ask("오늘 날짜 알려줘")["matched"])

    def test_json_payload_line_not_source(self):
        d = self.ask("JSONDecodeError: Expecting value: line 1 column 1 (char 0)")
        self.assertNotIn("line", d)
        self.assertNotIn("merge_spans", d)

    def test_history_remembers_only_choice(self):
        self.app.handle("diagnosis-confirm", {"signature": "KeyError", "action": 1})
        self.assertIn("헤더·키·컬럼 수정 1회", self.ask("KeyError: value")["text"])
        with self.assertRaises(ValueError):
            self.app.handle(
                "diagnosis-confirm", {"signature": "KeyError", "action": -1}
            )

    def test_external_path_does_not_match_basename(self):
        self.assertNotIn(
            "path", self.ask('File "/other/job.py", line 4\nJSONDecodeError: x')
        )
        self.assertNotIn(
            "path", self.ask('File "D:\\outside\\job.py", line 4\nJSONDecodeError: x')
        )

    def test_no_executable_proposal_for_literal(self):
        d = self.ask(
            self.log,
            source='"""\n\n    res = requests.get(url)\n    data = res.json()\n"""',
        )
        self.assertNotIn("diff", d)

    def test_error_aliases(self):
        self.assertEqual(self.ask("re.error: missing )")["signature"], "PatternError")
        self.assertEqual(self.ask("_csv.Error: field larger")["signature"], "CSVError")
