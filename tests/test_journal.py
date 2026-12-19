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
        self.assertFalse(list(self.log.folder.glob("*.md")))
        self.assertTrue(self.log.path.exists())
        self.assertFalse(Journal(self.state, "two").search())

    def test_migration(self):
        path = self.log.folder / "2026-01-02.md"
        fixture = b'# 2026-12-15 \xeb\x8c\x80\xed\x99\x94 \xea\xb8\xb0\xeb\xa1\x9d\n\n<!-- pynote {"answer": 81, "end": 109, "time": "15:53:21", "size": 164, "sha": "65108ea7cb80adc8aba3168eab25ede10f6d81d4e60cba9738ea25b81cf2e5b0", "focus": "\xea\xb8\xb0\xea\xb4\x80A/\xec\x88\x98\xec\xa7\x91/demo.py", "code": 20, "offset": 138} -->\n## 15:53:21 \xc2\xb7 \xea\xb8\xb0\xea\xb4\x80A/\xec\x88\x98\xec\xa7\x91/demo.py\n\n### \xec\xa7\x88\xeb\xac\xb8\n\n```\n\xea\xb8\xb0\xec\xa1\xb4 \xec\x9b\x94\xeb\xb3\x84 \xec\xa1\xb0\xed\x9a\x8c\n```\n\n### \xeb\x8b\xb5\xeb\xb3\x80\n\n```\n\xeb\x8b\xb5\xeb\xb3\x80\n```\n\n### \xec\xbd\x94\xeb\x93\x9c \xec\xb4\x88\xec\x95\x88\n\n```python\ndef demo(): return 1\n```\n\n'
        path.write_bytes(fixture)
        (self.log.folder / "2026-01-03.md").write_bytes(fixture.replace(b"def", b"del"))
        for _ in range(2):
            log = Journal(self.state, "one")
            rows = log.search()
            self.assertEqual(len(rows), 1)
            record = log.detail(rows[0]["id"])
            self.assertEqual(record["question"], "기존 월별 조회")
            self.assertEqual(record["answer"], "답변")
            self.assertEqual(record["code"], "def demo(): return 1")
            self.assertEqual(record["folder"], "기관A/수집")
            self.assertEqual(path.read_bytes(), fixture)

    def test_learning(self):
        app = self.workspace()
        focus = "부처/통계/a.py"
        body = {
            "question": "월별 기상통계 조회",
            "focus": focus,
            "console": "KeyError: rainfall",
        }
        ident = app.journal.save(body, {"text": "수정", "proposal": "rainfall=0"})
        self.assertEqual(app.journal.search("rainfall")[0]["agency"], "부처")
        self.assertFalse(app.journal.search("기상통계", focus, auto=True))
        feedback = {
            "id": ident,
            "agency": "기상청",
            "folder": "부처/통계",
            "status": "성공",
            "note": "빈 값 처리",
        }
        app.handle("journal-update", feedback)
        self.assertFalse(app.journal.search("기상통계", focus, auto=True))
        self.assertTrue(
            app.journal.search("기상통계", focus, auto=True, agency="기상청")
        )
        self.assertTrue(
            app.handle(
                "journal", {"agency": "기상청", "query": "KeyError", "status": "성공"}
            )["items"]
        )
        self.assertFalse(app.handle("journal", {"folder": "다른폴더"})["items"])
        app.handle(
            "journal-update", {**feedback, "status": "실패", "note": "타입 오류"}
        )
        self.assertFalse(
            app.journal.search("기상통계", focus, auto=True, agency="기상청")
        )
        self.assertNotIn("code", app.journal.search(selected=ident)[0])
        self.assertEqual(
            len(app.handle("journal-detail", {"id": ident})["outcomes"]), 2
        )
        with self.assertRaises(ValueError):
            app.handle("journal-update", {**feedback, "note": "password=my_password"})

    def test_confirmed_and_failed_context(self):
        app = self.workspace()
        context = {"agency": "통계청", "folder": "물가"}
        for state, note, code in [
            ("성공", "결측치 대체", "ok_example = 1"),
            ("실패", "잘못된 인덱스", "failed_code = 1"),
        ]:
            ident = app.journal.save(
                {**context, "question": "물가지수 처리"}, {"example": code}
            )
            app.handle(
                "journal-update",
                {**context, "id": ident, "note": note, "status": state},
            )
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value="result = 1") as run,
        ):
            app.handle(
                "ask", {**context, "question": "물가지수 함수 작성", "auto_roles": True}
            )
            payload = run.call_args.args[1]
            self.assertIn("결측치 대체", payload)
            self.assertIn("ok_example", payload)
            self.assertIn("잘못된 인덱스", payload)
            self.assertNotIn("failed_code", payload)
        app.handle(
            "journal-update",
            {**context, "id": ident, "note": "수정 확인", "status": "성공"},
        )
        self.assertEqual(app.journal.search("인덱스")[0]["id"], ident)
        self.assertEqual(app.journal.search("잘못")[0]["id"], ident)

    def test_error_and_paging(self):
        app = self.workspace()
        with self.assertRaises(ValueError):
            app.handle("ask", {"question": "에러 수정", "console": "ValueError: 123"})
        self.assertEqual(app.journal.search("ValueError")[0]["status"], "실패")
        for i in range(13):
            app.journal.save({"question": f"자료검색 {i}"}, {"text": "결과"})
        self.assertEqual(len(app.journal.search("자료검색")), 12)
        self.assertEqual(len(app.journal.search("자료검색", offset=12)), 1)
        app.journal.fts = False
        self.assertEqual(len(app.journal.search("자료검색", offset=12)), 1)

    def test_local_journal_allows_auth_variable_names(self):
        from engine.journal import safe

        question = "sessionid, cookie, token 변수 사용 방법"
        source = 'token = os.getenv("API_TOKEN")\nheaders.get("Authorization")'
        self.assertTrue(safe(question))
        self.assertTrue(safe(source))
        self.assertTrue(self.log.save({"question": question}, {"text": source}))
        for text in ('password=abc', 'token = "fixture-value"',
                     'Authorization: Bearer EXAMPLE', 'user@example.org'):
            self.assertFalse(safe(text))
            self.assertFalse(self.log.save({"question": text}, {"text": "답변"}))

    def test_privacy(self):
        # A short hex string can occur in the random journal ID.
        marker = "journalPrivateTestValue"
        self.log.save({"question": f"password={marker}"}, {"text": "민감"})
        self.log.save(
            {"question": "수정", "console": "private console"}, {"text": "확인"}
        )
        text = str(self.log.detail(self.log.search()[0]["id"]))
        self.assertEqual(len(self.log.search()), 1)
        self.assertNotIn(marker, text)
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
            self.assertIn("DB 참조", result["text"])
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
