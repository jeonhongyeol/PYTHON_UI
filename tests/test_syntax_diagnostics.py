import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from app.syntax_diagnostics import diagnostics
from engine.phi import ResponseLimitError
from engine.studio import Studio


class SyntaxDiagnosticTests(unittest.TestCase):
    def test_syntax_error_ranges_and_unicode(self):
        for code, word in (
            ("# 😀 한글\nprint(1", "괄호"),
            ("x = '문자열", "따옴표"),
            ("if True\n    pass", "콜론"),
            ("def f():\npass", "들여쓰기"),
            ("x = [1, 2}", "괄호"),
        ):
            with self.subTest(code=code):
                result = diagnostics(code, "test.py")
                self.assertTrue(result["supported"])
                error = result["errors"][0]
                self.assertIn(word, error["message"])
                self.assertGreater(error["end"], error["start"])
                self.assertLessEqual(error["end"], len(code.encode("utf-16-le")) // 2)
        code = "# 😀 한글\nprint(1"
        error = diagnostics(code, "test.py")["errors"][0]
        raw = code.encode("utf-16-le")
        self.assertEqual(raw[2*error["start"]:2*error["end"]].decode("utf-16-le"), "(")
        self.assertEqual(diagnostics("print(1)", "test.py")["errors"], [])
        self.assertTrue(diagnostics('{"x":}', "test.json")["errors"])
        self.assertFalse(diagnostics("anything", "test.txt")["supported"])

    def test_code_output_limit_retry_once(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base)
        partial = "\x60\x60\x60python\nprint("
        error = ResponseLimitError("phi4-mini", "AI 채팅", 4096, 800, 1024,
                                   partial=partial, available_output=3072)
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=[error, "\x60\x60\x60python\nprint(1)\n\x60\x60\x60"]) as run,
        ):
            result = studio.chat("Python 코드를 작성해 주세요.")
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[0].kwargs["limit"], 1024)
            self.assertGreater(run.call_args_list[1].kwargs["limit"], 1024)
            self.assertIn("print(1)", result["text"])
        error.available_output = 1024
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=error) as run,
        ):
            result = studio.chat("Python 코드를 작성해 주세요.")
            run.assert_called_once()
            self.assertIn("답변 일부", result["text"])
