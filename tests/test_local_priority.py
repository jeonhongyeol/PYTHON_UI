import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.file_merge import merge_reply
from engine.instant import answer
from server import Workspace


class Priority(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        self.root.mkdir()
        self.app = Workspace(self.root, base / "state", base / "out")
        self.style = self.app.studio.phi.project_style

    def train(self, body):
        for name in "ABCDE":
            path = self.root / name / "get.py"
            path.parent.mkdir(exist_ok=True)
            call = "get(url, params=q)" if name in "ABC" else body
            path.write_text(
                f"import requests\ndef read(url,q):\n    res = requests.{call}\n    return res.json()\n"
            )
        self.app.catalogue.scan(self.root)

    def test_priority(self):
        self.train("post(url, params=q)")
        src = "reply = requests.post(endpoint, data=form)"
        for q in ("API 입수 오류 처리", "POST API 입수", "GET으로 변경", "오류 수정"):
            self.assertFalse(self.style.suggest(q, src, "D/get.py"))
        self.train("post(url, data=q)")
        rows = self.style.suggest("API 입수 오류 처리", src, "D/get.py")
        self.assertIn(src, rows[0]["example"])
        self.assertFalse(
            self.style.suggest("API 입수", src + "\nrequests.get(url)", "D/get.py")
        )
        self.assertFalse(self.style.suggest("GET으로 변경", src, "D/get.py"))
        self.app.catalogue.forget()
        self.assertFalse(self.style.suggest("API 입수", src, "D/get.py"))

    def test_review(self):
        old = "r = requests.post(url, data=form)"
        for new, warning in (
            ("r = requests.get(url, params=form)", True),
            ("r = requests.post(url, json=form)", True),
            ("r = requests.post(url, data=form, timeout=15)", False),
        ):
            raw = json.dumps({"message": "ok", "changes": [{"old": old, "new": new}]})
            result = merge_reply(old, raw, "a.py", [old])
            self.assertEqual(bool(result["warnings"]), warning)

    def test_direct(self):
        with patch.object(self.app.studio.phi, "run", side_effect=AssertionError):
            out = self.app.handle(
                "ask",
                {
                    "chat_mode": "ai",
                    "question": "JSON 키 목록",
                    "sample": '{"city":"hidden","rows":[]}',
                },
            )
            self.assertEqual(json.loads(out["example"]), ["city", "rows"])
            out = self.app.handle(
                "ask",
                {
                    "question": "URL 파라미터 이름: https://example.org/?a=private&a=&b=1"
                },
            )
            self.assertEqual(json.loads(out["example"]), ["a", "a", "b"])
            self.assertNotIn("private", str(out))
        self.assertIsNone(answer("JSON 키 목록과 파싱 코드 작성해줘", '{"a":1}'))
        self.assertIsNone(answer("JSON 키 목록: [1]"))

    def test_confirmed(self):
        j = self.app.journal
        err = "KeyError: 'items'"
        path = "A/get.py"
        ident = j.save({"focus": path, "question": err}, {"text": "ok"})
        self.assertFalse(j.confirmed_note(path, err))
        j.update({"id": ident, "status": "성공", "note": "rows 확인"})
        self.assertEqual(j.confirmed_note(path, err), "rows 확인")
        self.assertFalse(j.confirmed_note("B/get.py", err))
        self.assertFalse(j.confirmed_note(path, "KeyError: 'data'"))
        j.update({"id": ident, "status": "실패", "note": "다시 점검"})
        self.assertFalse(j.confirmed_note(path, err))

    def test_success_context_and_review(self):
        path = "A/job.py"
        file = self.root / path
        file.parent.mkdir()
        source = "import requests\nr = requests.post(url, data=form)\n"
        file.write_text(source)
        err = "KeyError: 'items'"
        j = self.app.journal
        rid = j.save({"focus": path, "question": err}, {"text": "ok"})
        j.update({"id": rid, "status": "성공", "note": "rows 확인"})
        body = {
            "chat_mode": "ai",
            "source_scope": "file",
            "focus": path,
            "code": source,
            "question": err + "\n수정해줘",
            "code_intent": "edit",
        }
        old = source.splitlines()[1]
        reply = json.dumps(
            {
                "message": "ok",
                "changes": [{"old": old, "new": old.replace("post", "get")}],
            }
        )
        with (
            patch.object(self.app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(self.app.studio.phi, "run", return_value=reply) as model,
        ):
            result = self.app.handle("ask", body)
            self.assertIn("rows 확인", model.call_args.args[1])
            self.assertFalse(result["merge_auto_allowed"])
            self.assertIn("HTTP", result["merge_warnings"][0])
            self.assertIn("total_seconds", result["metrics"])
            self.app.handle("ask", {**body, "auto_related": False})
            self.assertNotIn("rows 확인", model.call_args.args[1])
        self.assertEqual(file.read_text(), source)
