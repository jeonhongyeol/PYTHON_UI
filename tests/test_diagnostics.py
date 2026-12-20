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

    def test_operational_default(self):
        d = self.app.handle(
            "diagnose", {"log": self.log, "focus": "job.py", "source": self.src}
        )
        self.assertNotIn("diff", d)
        self.assertNotIn("merge_changes", d)
        self.assertEqual(d["line"], 4)
        self.assertIn("직전 정상본", d["text"])

    def test_incident_checks(self):
        for log, tip in [
            ("파일이 안받아졌어요", "선행 입수"),
            ("FileNotFoundError: file.csv", "실제 저장 폴더"),
            ("data.csv.crdownload", "임시 확장자"),
            ("원본 0바이트입니다", "공표 일정"),
            ("통신에러", "다른 기관"),
            ("ReadTimeout: read timed out", "다른 기관"),
            ("SSLError: CERTIFICATE_VERIFY_FAILED", "인증서 검증"),
            ("파싱 실패", "헤더 위치"),
            ("버튼 클릭이 안돼요", "iframe"),
            ("StaleElementReferenceException: stale element reference", "DOM"),
            ("HTTP 500\nJSONDecodeError: invalid", "오류 본문"),
        ]:
            with self.subTest(log=log):
                d = self.ask(log, review=False)
                self.assertIn(tip, d["text"])
                self.assertNotIn("diff", d)
                self.assertNotIn("merge_spans", d)

    def test_nonempty_size(self):
        self.assertFalse(self.ask("정상 파일 120 bytes", review=False)["matched"])

    def test_explains_data_coordinates(self):
        d = self.ask(self.log, review=False)
        self.assertIn("JSON 본문 1행 1열", d["text"])
        self.assertNotIn("char 0", d["text"])
        self.assertIn("char 0", self.ask(self.log + " (char 0)", review=False)["text"])
        self.assertIn("복구 확인", d["text"])
        self.assertEqual(d["line"], 4)
        d = self.ask("ParserError: Expected 5 fields in line 26, saw 7", review=False)
        self.assertIn("26행에서 예상 5열, 실제 7열", d["text"])
        self.assertNotIn("line", d)

    def test_evidence_without_secrets(self):
        for log, phrase in [
            (
                "ReadTimeout: https://example.invalid?token=secret (read timeout=12.5)",
                "12.5초",
            ),
            ("PermissionError: [WinError 32] secret", "다른 프로세스"),
            (
                "UnicodeDecodeError: can't decode byte 0xec in position 48: secret",
                "위치 48",
            ),
            ("JSONDecodeError: bad\nContent-Type: text/html; secret", "text/html"),
            ('{"statusCode":500, "message":"secret"}', "본문 상태값 500"),
        ]:
            d = self.ask(log, review=False)
            self.assertIn(phrase, d["text"])
            self.assertNotIn("secret", d["text"])

    def test_chain_and_recovery(self):
        d = self.ask(
            "Traceback (most recent call last):\nReadTimeout: waiting\n" + self.log,
            review=False,
        )
        self.assertIn("앞선 예외 · ReadTimeout", d["text"])
        self.assertEqual(d["signature"], "JSONDecodeError")
        self.assertNotIn("diff", d)
