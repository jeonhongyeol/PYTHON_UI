import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.file_merge import merge_reply, reference_parts, wants_edit
from server import Workspace


class FileMergeTests(unittest.TestCase):
    def setUp(self):
        self.source = "import pandas as pd\n\ndef clean(df):\n    return df\n\nprint('keep')\n"

    def reply(self, old, new):
        return json.dumps({"message": "수정했습니다.", "changes": [{"old": old, "new": new}]}, ensure_ascii=False)

    def test_exact_changes_and_unchanged_original(self):
        result = merge_reply(self.source, self.reply("    return df", "    return df.drop_duplicates()"),
                             "test.py", [self.source])
        self.assertEqual(result["changes"], [{"old": "    return df", "new": "    return df.drop_duplicates()"}])
        self.assertIn("+    return df.drop_duplicates()", result["diff"])
        self.assertNotIn("-print('keep')", result["diff"])
        self.assertNotIn("code", result)

    def test_invalid_or_ambiguous_patch_never_merges(self):
        for old, new in (
            ("    return wrong", "    return df"),
            ("return df", "return df.drop_duplicates()"),
            ("    return df", "    return ("),
            (self.source, "print(1)\n"),
            ("    return df\n", "    return df.drop_duplicates()"),
        ):
            with self.subTest(old=old), self.assertRaises(ValueError):
                merge_reply(self.source, self.reply(old, new), "test.py", [self.source])
        repeated = self.source + "\ndef other(df):\n    return df\n"
        with self.assertRaises(ValueError):
            merge_reply(repeated, self.reply("    return df", "    return None"), "test.py", [repeated])
        with self.assertRaises(ValueError):
            merge_reply(self.source, self.reply("    return df", "    return None"), "test.py", ["print('keep')"])
        overlap = json.dumps({"message": "", "changes": [
            {"old": "def clean(df):\n    return df", "new": "def clean(df):\n    return None"},
            {"old": "    return df", "new": "    return 1"},
        ]})
        with self.assertRaises(ValueError):
            merge_reply(self.source, overlap, "test.py", [self.source])

    def test_large_context_and_read_only(self):
        self.assertTrue(wants_edit("clean 함수의 중복 제거 기능을 추가해 주세요"))
        self.assertFalse(wants_edit("수정 방법을 설명해 주세요"))
        self.assertFalse(wants_edit("수정하지 말고 설명만 해주세요"))
        source = "# filler\n" * 500 + self.source
        parts, omitted = reference_parts(source, "clean 함수 수정", 1000)
        self.assertTrue(omitted)
        self.assertTrue(any("def clean(df):" in item for item in parts))
        self.assertTrue(all(item in source for item in parts))

    def test_full_file_route_returns_patch_without_writing(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        file = root / "test.py"
        file.write_text(self.source, encoding="utf8")
        app = Workspace(root, base / "state", base / "out")
        request = {"chat_mode": "ai", "source_scope": "file", "focus": "test.py", "code": self.source,
                   "question": "clean 함수에서 중복을 제거하도록 수정해 주세요"}
        with (
            patch.object(app.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(app.studio.phi, "run", return_value=self.reply("    return df", "    return df.drop_duplicates()")) as run,
        ):
            result = app.handle("ask", request)
            run.assert_called_once()
            self.assertEqual(result["target"], "test.py")
            self.assertEqual(len(result["merge_changes"]), 1)
            self.assertNotIn("proposal", result)
            self.assertEqual(file.read_text(encoding="utf8"), self.source)
        with patch.object(app.studio, "chat", return_value={"text": "설명"}) as chat:
            result = app.handle("ask", {**request, "question": "코드 설명만 해주세요"})
            chat.assert_called_once()
            self.assertNotIn("merge_changes", result)
