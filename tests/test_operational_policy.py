import ast
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.adaptive import ThreadBudget
from engine.edit_policy import local_csv, local_date, review
from engine.instant import answer
from engine.journal import Journal


class OperationalPolicy(unittest.TestCase):
    def test_preserve(self):
        for old, new, label in [
            (
                "df.to_csv(path, encoding='cp949')",
                "df.to_csv(path, encoding='utf8')",
                "CSV",
            ),
            ("pd.read_csv(p, sep=';')", "pd.read_csv(p, sep=',')", "CSV"),
            ("df.columns=['key']", "df.columns=['id']", "컬럼"),
            ("date = day()", "date = time.time()", "day()"),
            ("n=1 # 일자", "n=1", "주석"),
            ("if ok:\n    run()", "if ok:\n\trun()", "들여쓰기"),
            ("res = get()", "reply = get()", "변수명"),
        ]:
            self.assertIn(
                label, str(list(review(ast.parse(old), ast.parse(new), old, new)))
            )
            self.assertFalse(list(review(ast.parse(old), ast.parse(old), old, old)))
        self.assertTrue(local_csv("CSV 저장", "df.to_csv(path)"))
        self.assertEqual(local_date("now = common.day()"), "common.day()")
        self.assertFalse(local_date("now = day(path)"))

    def test_monthly(self):
        for label, method, key in (
            ("GET", "get", "params"),
            ("POST", "post", "data"),
            ("POST", "post", "json"),
        ):
            out = answer(
                f"월별 {label} 입수 템플릿" + (" json" if key == "json" else "")
            )
            requests = MagicMock()
            session = requests.Session.return_value.__enter__.return_value
            ns = {}
            with patch.dict(sys.modules, {"requests": requests}):
                exec(out["example"], ns)  # noqa: S102 - fixed internal template with mocked HTTP
                opts = {"agency": "a"}
                months = list(
                    ns["fetch_months"]("url", "202512", "202602", "month", opts)
                )
                self.assertEqual([x for x, _ in months], ["202512", "202601", "202602"])
                self.assertEqual(opts, {"agency": "a"})
                self.assertEqual(
                    getattr(session, method).call_args.kwargs[key]["month"], "202602"
                )
                with self.assertRaises(ValueError):
                    list(ns["fetch_months"]("url", "202613", "202701"))
        self.assertIsNone(answer("월별 GET 입수 템플릿 수정해줘"))

    def test_adaptive(self):
        b = ThreadBudget()

        def choose(cpu=10, free=6, start=65):
            return b.choose(
                "test",
                4096,
                {"start": start},
                4,
                {"cpu": cpu, "available": free * 1024**3},
                3 * 1024**3,
            )

        self.assertEqual(choose(), 4)
        self.assertEqual(choose(cpu=55), 1)
        self.assertEqual(choose(cpu=40), 2)
        self.assertEqual(choose(free=3.5), 1)
        for _ in range(3):
            for threads, ms in [(4, 10000), (2, 10200), (1, 20000)]:
                b.observe(
                    "test", 4096, threads, {"predicted_n": 100, "predicted_ms": ms}
                )
        self.assertEqual(choose(), 2)
        self.assertEqual(choose(start=0), 4)

    def test_error_positions(self):
        j = Journal(Path(self.enterContext(tempfile.TemporaryDirectory())), "test")
        path = "A/data.py"
        rid = j.save(
            {"focus": path, "question": "ValueError: missing field at line 23"},
            {"text": "ok"},
        )
        j.update({"id": rid, "status": "성공", "note": "열 확인"})
        self.assertEqual(
            j.confirmed_note(path, "ValueError: missing field at line 57"), "열 확인"
        )
        self.assertFalse(j.confirmed_note(path, "ValueError: wrong field at line 57"))

    def test_formatting(self):
        from engine.edit_policy import formatting

        self.assertEqual(formatting("if x:\n  print('a', 'b')"), "공백 2칸·작은따옴표")
        self.assertEqual(formatting("if x:\n\tprint(a)"), "탭")
        self.assertEqual(formatting("print('x', \"y\")"), "")
