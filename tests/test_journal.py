import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.journal import Journal
from server import Workspace


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.base / "src"
        self.root.mkdir()
        self.state = self.base / "state"
        self.log = Journal(self.state, "one")

    def workspace(self):
        return Workspace(self.root, self.state, self.base / "out")

    def test_daily(self):
        code = 'def 값():\r\n    return "🙂```"\r\n'
        self.log.save(
            {"question": "월별 조회\n" * 30000}, {"text": "조회 완료", "example": code}
        )
        self.log.save({"question": "다른 질문"}, {"text": "답변"})
        hits = self.log.search("월별")
        self.assertEqual(len(hits), 1)
        self.assertIn("조회 완료", hits[0]["excerpt"])
        self.assertEqual(self.log.search(selected=hits[0]["id"])[0]["code"], code)
        self.assertEqual(len(self.log.search(hits[0]["date"][:10])), 2)
        self.assertEqual(len(list(self.log.folder.glob("*.md"))), 1)
        self.assertFalse(Journal(self.state, "two").search())
        path = next(self.log.folder.glob("*.md"))
        path.write_bytes(path.read_bytes().replace(b"def", b"del"))
        self.assertFalse(self.log.search(selected=hits[0]["id"]))

    def test_privacy(self):
        self.log.save({"question": "password=abc"}, {"text": "민감"})
        self.log.save(
            {"question": "수정", "console": "private console"}, {"text": "확인"}
        )
        text = next(self.log.folder.glob("*.md")).read_text()
        self.assertNotIn("abc", text)
        self.assertNotIn("private console", text)

    def test_restart(self):
        app = self.workspace()
        app.journal.save(
            {"question": "일별 수집 함수 작성"},
            {"text": "이전 수집 예시", "example": "def daily(): return 1"},
        )
        app = self.workspace()
        phi = app.studio.phi
        with (
            patch.object(phi, "available", return_value=["phi4-mini"]),
            patch.object(phi, "run", return_value="def daily(): return 2") as run,
        ):
            result = app.handle(
                "ask", {"question": "이어서 반환값 수정해줘", "auto_roles": True}
            )
            self.assertIn("이전 수집 예시", run.call_args.args[1])
            self.assertIn("def daily(): return 1", run.call_args.args[1])
            self.assertIn("MD 참조", result["text"])
            self.assertEqual(len(app.handle("journal", {})["items"]), 2)
            selected = app.handle("journal", {})["items"][-1]["id"]
            app.handle(
                "ask",
                {
                    "journal_id": selected,
                    "question": "반환값 수정",
                    "code": "def live(): return 3",
                },
            )
            self.assertIn("def live()", run.call_args.args[1])
            self.assertNotIn("def daily()", run.call_args.args[1])
            with self.assertRaises(ValueError):
                app.handle("ask", {"journal_id": "../../file", "question": "수정"})
