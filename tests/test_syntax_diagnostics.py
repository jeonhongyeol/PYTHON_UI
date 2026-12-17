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

    def test_missing_import_quick_fix_preserves_header(self):
        source = '#!/usr/bin/env python\n# -*- coding: utf-8 -*-\n"""한글 모듈"""\nfrom __future__ import annotations\n\nprint("😀", pd.DataFrame(), date.today(), unknown_value)\n'
        result = diagnostics(source, "test.py", names=True)
        self.assertEqual({e["name"] for e in result["errors"]}, {"pd", "date", "unknown_value"})
        fix = result["fix"]
        self.assertEqual(set(fix["imports"]), {"import pandas as pd", "from datetime import date"})
        raw = source.encode("utf-16-le")
        point = fix["offset"] * 2
        updated = (raw[:point] + fix["text"].encode("utf-16-le") + raw[point:]).decode("utf-16-le")
        self.assertTrue(updated.startswith('#!/usr/bin/env python\n# -*- coding: utf-8 -*-\n"""한글 모듈"""\nfrom __future__ import annotations\n'))
        remaining = diagnostics(updated, "test.py", names=True)
        self.assertEqual({e["name"] for e in remaining["errors"]}, {"unknown_value"})
        self.assertIsNone(remaining["fix"])
        for error in result["errors"]:
            self.assertEqual(raw[error["start"]*2:error["end"]*2].decode("utf-16-le"), error["name"])

    def test_name_checks_are_conservative(self):
        self.assertEqual(diagnostics("print(pd)", "test.py")["errors"], [])
        self.assertEqual(diagnostics("print(__name__)", "test.py", names=True)["errors"], [])
        self.assertEqual(diagnostics("from foo import *\nprint(pd)", "test.py", names=True)["errors"], [])
        self.assertEqual(diagnostics("def f(pd):\n    return pd.DataFrame()\n", "test.py", names=True)["errors"], [])
        self.assertEqual(diagnostics("print(datetime.now())", "test.py", names=True)["fix"]["imports"], ["from datetime import datetime"])
        self.assertEqual(diagnostics("print(datetime.date.today())", "test.py", names=True)["fix"]["imports"], ["import datetime"])

    def test_code_output_limit_continues_at_exact_boundary(self):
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
            self.assertIsNone(run.call_args_list[0].kwargs["limit"])
            self.assertIsNone(run.call_args_list[1].kwargs["limit"])
            import json
            continuation = json.loads(run.call_args_list[1].args[1])["continuation"]
            self.assertEqual(continuation["anchor"], partial)
            self.assertEqual(result["text"], partial + "1)\n\x60\x60\x60")
        error.available_output = 1024
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=error) as run,
        ):
            result = studio.chat("Python 코드를 작성해 주세요.")
            self.assertEqual(run.call_count, 3)  # initial call, continuation, exact-boundary retry
            self.assertIn("답변 일부", result["text"])
            self.assertTrue(result["text"].endswith(partial))
            self.assertTrue(result["metrics"]["continuation_incomplete"])
