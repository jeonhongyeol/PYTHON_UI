import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.indexed_source import SourceIndex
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
        self.assertIn("7~8행", status)
        self.assertIn("갱신", status)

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
