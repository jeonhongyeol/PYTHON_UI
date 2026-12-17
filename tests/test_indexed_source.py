import json
import sqlite3
from contextlib import closing
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.indexed_source import SourceIndex, question_lines
from server import Workspace


class IndexedSourceTests(unittest.TestCase):
    def test_index_reuse_and_changed_line_numbers(self):
        index = SourceIndex()
        source = "import pandas as pd\n\ndef first():\n    return 1\n\ndef clean(df):\n    return df\n"
        (lo, hi), refs, status = index.retrieve("test.py", source, "clean 함수 설명", 1, 4096)
        self.assertEqual(source[lo:hi], "def clean(df):\n    return df\n")
        self.assertIn("갱신", status)
        self.assertIn("색인 재사용", index.retrieve("test.py", source, "7행 설명", 1, 4096)[2])
        changed = "# 새 주석\n" + source.replace("return df", "return df.dropna()")
        (lo, hi), _, status = index.retrieve("test.py", changed, "8행 설명", 1, 4096)
        self.assertIn("dropna", changed[lo:hi])
        self.assertIn("8~8행", status)
        self.assertIn("갱신", status)

    def test_sqlite_reuse_after_restart_and_draft_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "source.db"
            saved = "def clean(df):\n    return df\n"
            draft = "# unsaved\n" + saved.replace("return df", "return df.copy()")
            first = SourceIndex(db)
            entry, reused = first.sync("test.py", saved, persist=True)
            self.assertFalse(reused)
            with closing(sqlite3.connect(db)) as con:
                original = con.execute("SELECT digest, metadata FROM source_symbols").fetchone()
            self.assertEqual(original[0], entry["digest"])
            self.assertNotIn("return df", original[1])
            restarted = SourceIndex(db)
            with patch.object(restarted, "analyze", side_effect=AssertionError("reparse")):
                entry, reused = restarted.sync("test.py", saved, persist=True)
            self.assertTrue(reused)
            restarted.sync("test.py", draft)
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(con.execute("SELECT digest, metadata FROM source_symbols").fetchone(), original)
            restarted.sync("test.py", draft, persist=True)
            with closing(sqlite3.connect(db)) as con:
                self.assertNotEqual(con.execute("SELECT digest FROM source_symbols").fetchone()[0], original[0])

    def test_dependencies_are_rechecked_and_ambiguous_imports_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "source.db"
            index = SourceIndex(db)
            source = "import das_common as bot\n\nLIMIT = 5\n\ndef collect():\n    return bot.read_data(LIMIT)\n"
            helper = "def read_data(limit):\n    return limit + 1\n"
            files = {"shared/das_common.py": helper}
            index.sync("shared/das_common.py", helper, persist=True)
            _, refs, _ = index.retrieve("main.py", source, "collect 함수 설명", 5, 4096,
                                       persist=True, load=files.get)
            self.assertTrue(any("LIMIT = 5" in item["code"] for item in refs))
            self.assertTrue(any(item.get("path") == "shared/das_common.py" and "limit + 1" in item["code"] for item in refs))
            files["shared/das_common.py"] = helper.replace("+ 1", "+ 2")
            _, refs, _ = index.retrieve("main.py", source, "collect 함수 설명", 5, 4096,
                                       persist=True, load=files.get)
            self.assertTrue(any("limit + 2" in item["code"] for item in refs))
            self.assertFalse(any("limit + 1" in item["code"] for item in refs))
            files["other/das_common.py"] = helper
            index.sync("other/das_common.py", helper, persist=True)
            _, refs, _ = index.retrieve("main.py", source, "collect 함수 설명", 5, 4096,
                                       persist=True, load=files.get)
            self.assertFalse(any(item.get("path") for item in refs))

    def test_workspace_sync_unchanged_changed_and_deleted(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        (root / "one.py").write_text("def one():\n    return 1\n", encoding="utf8")
        (root / "two.py").write_text("def two():\n    return 2\n", encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        first = app.handle("source-index-sync", {"project": True})
        self.assertEqual(first["updated"], 2)
        self.assertTrue(first["persistent"])
        again = Workspace(root, base / "state", base / "out")
        unchanged = again.handle("source-index-sync", {"project": True})
        self.assertEqual(unchanged["reused"], 2)
        old = again.view("one.py")["revision"]
        result = again.save("one.py", "def one():\n    return 10\n", old)
        self.assertTrue(result["index_synced"])
        (root / "two.py").unlink()
        final = again.handle("source-index-sync", {"project": True})
        self.assertEqual(final["reused"], 1)
        with closing(sqlite3.connect(again.source_index.db)) as con:
            self.assertEqual(con.execute("SELECT path FROM source_symbols").fetchall(), [("one.py",)])

    def test_saved_revision_retrieval_and_unsaved_merge(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        source = "import pandas as pd\n\n" + "".join(f"def other{i}():\n    return {i}\n\n" for i in range(80)) + "def clean(df):\n    return df\n"
        file = root / "test.py"
        file.write_text(source, encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        request = {"chat_mode": "ai", "source_scope": "indexed", "focus": "test.py",
                   "question": "clean 함수 설명", "cursor_line": 1,
                   "code_intent": "explain", "source_revision": app.view("test.py")["revision"]}
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value="설명입니다.") as run,
        ):
            result = app.handle("ask", request)
            payload = json.loads(run.call_args.args[1])
            self.assertEqual(payload["source"], "def clean(df):\n    return df\n")
            self.assertNotIn("other79", run.call_args.args[1])
            self.assertIn("빠른 코드 검색", result["source_status"])
            app.handle("ask", request)
            self.assertEqual(run.call_count, 2)
        modified = source.replace("return df\n", "return df.copy()\n")
        reply = json.dumps({"message": "수정안", "changes": [{"old": "    return df.copy()", "new": "    return df.dropna()"}]})
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value=reply) as run,
        ):
            result = app.handle("ask", {**request, "code": modified, "source_revision": None,
                                       "code_intent": "edit", "question": "clean 함수 수정"})
            run.assert_called_once()
            self.assertEqual(result["merge_spans"][0]["old"], "    return df.copy()")
            self.assertFalse(result["merge_auto_allowed"])
            self.assertIn("indexed_selection", result)
            self.assertEqual(file.read_text(encoding="utf8"), source)
        file.write_text("# changed\n" + source, encoding="utf8")
        with self.assertRaisesRegex(ValueError, "디스크 원본"):
            app.handle("ask", request)
        with self.assertRaisesRegex(ValueError, "디스크 원본"):
            app.handle("ask", {**request, "code": modified})


    def test_explicit_line_forms_and_exact_range(self):
        for question, expected in (
            ("150행 수정해줘", (150, 150)),
            ("라인 150 수정", (150, 150)),
            ("150~170행 수정", (150, 170)),
            ("150행부터 170행까지 개선해줘", (150, 170)),
            ("150~170 수정", (150, 170)),
            ("150 수정해줘", (150, 150)),
            ("line 150 설명", (150, 150)),
            ("150", (150, 150)),
            ("2025년 데이터 수집", None),
            ("timeout=30으로 변경", None),
        ):
            with self.subTest(question=question):
                self.assertEqual(question_lines(question), expected)
        source = "def clean(df):\n    x = df.copy()\n    return x\n"
        index = SourceIndex()
        (lo, hi), refs, _ = index.retrieve("test.py", source, "2행 수정", 1, 4096)
        self.assertEqual(source[lo:hi], "    x = df.copy()\n")
        self.assertTrue(any("def clean" in ref["code"] for ref in refs))
        with self.assertRaises(ValueError):
            index.retrieve("test.py", source, "99행 수정", 1, 4096)

    def test_question_only_row_auto_routes_to_patch(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        source = "# 한글 😀\ndef clean(df):\n    return df\n"
        file = root / "test.py"
        file.write_text(source, encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        reply = json.dumps({"message":"수정안", "changes":[{"old":"    return df","new":"    return df.dropna()"}]})
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value=reply),
        ):
            result = app.handle("ask", {"chat_mode":"ai","source_scope":"none",
                "focus":"test.py","question":"3행 수정해줘","code_intent":"edit"})
        self.assertEqual(result["merge_spans"][0]["old"], "    return df")
        self.assertEqual(result["indexed_selection"]["from"], len(source.split("    return")[0].encode("utf-16-le"))//2)
        self.assertEqual(file.read_text(encoding="utf8"), source)
