import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import engine.google_search as google
from engine.google_search import handle

SOURCE = "print('앞')\ndef collect():\n    value = 1\n    return value\n\nprint('keep')\n"
SELECTED = "def collect():\n    value = 1\n    return value\n"
PREFIX = "print('앞')\n"


class GoogleMergeTests(unittest.TestCase):
    def setUp(self):
        google._sessions.clear()
        google._queries.clear()
        google._bound.clear()
        google._answer_blocked = ""
        google._BLOCKED = ""

    def answer(self, overview, merge=True, base=SOURCE, old=SELECTED, prefix=PREFIX):
        preview = handle("google-preview", {"question": "collect 값을 바꿔줘", "code": old})
        found = {"overview": overview, "results": "일반 결과"}
        with patch("subprocess.run") as run:
            run.return_value.stdout = json.dumps(found)
            run.return_value.returncode = 0
            return handle("google-answer", {
                "session": preview["session"],
                "query": preview["query"],
                "merge": merge,
                "path": "collect.py",
                "base": base,
                "old": old,
                "prefix": prefix,
            })

    def test_one_block_builds_a_diff_and_keeps_the_rest(self):
        overview = "수정안\n```python\ndef collect():\n    value = 30\n    return value\n```\n"
        result = self.answer(overview)
        self.assertIn("value = 30", result["diff"])
        self.assertNotIn("-print", result["diff"])
        self.assertNotIn("+print", result["diff"])
        self.assertTrue(result["text"].startswith("Google AI 개요"))
        self.assertEqual(result["target"], "collect.py")

    def test_two_blocks_hold_the_merge(self):
        overview = "```python\ndef collect():\n    return 1\n```\n```python\ndef other():\n    return 2\n```\n"
        result = self.answer(overview)
        self.assertNotIn("merge_changes", result)
        self.assertIn("자동 병합 보류 · collect.py", result["text"])
        self.assertIn("두 개", result["text"])

    def test_organic_results_are_not_merged(self):
        preview = handle("google-preview", {"question": "원인", "code": SELECTED})
        found = {"overview": "", "results": "일반 설명"}
        with patch("subprocess.run") as run:
            run.return_value.stdout = json.dumps(found)
            result = handle("google-answer", {
                "session": preview["session"], "query": preview["query"], "merge": True,
                "path": "collect.py", "base": SOURCE, "old": SELECTED, "prefix": PREFIX,
            })
        self.assertTrue(result["text"].startswith("Google 일반 검색 결과"))
        self.assertNotIn("merge_changes", result)
        self.assertIn("자동 병합 보류", result["text"])

    def test_unchanged_ellipsis_and_new_command_are_held(self):
        same = "```python\n" + SELECTED + "```\n"
        self.assertIn("변경 없음", self.answer(same)["text"])
        skipped = "```python\ndef collect():\n    ...\n```\n"
        self.assertIn("생략", self.answer(skipped)["text"])
        danger = "```python\ndef collect():\n    import subprocess\n    return 1\n```\n"
        self.assertIn("명령 실행", self.answer(danger)["text"])

    def test_second_identical_range_uses_the_prefix(self):
        block = "def collect():\n    value = 1\n    return value\n"
        base = block + "\n" + block
        overview = "```python\ndef collect():\n    value = 2\n    return value\n```\n"
        result = self.answer(overview, base=base, old=block, prefix=block + "\n")
        self.assertIn("merge_spans", result)
        start = result["merge_spans"][0]["start"]
        self.assertGreater(start, 0)

    def test_syntax_error_holds_merge(self):
        overview = "```python\ndef collect(:\n    return 1\n```\n"
        result = self.answer(overview)
        self.assertNotIn("merge_changes", result)
        self.assertIn("자동 병합 보류", result["text"])

    def test_question_mode_does_not_return_merge(self):
        overview = "설명만 있습니다."
        result = self.answer(overview, merge=False)
        self.assertNotIn("merge_changes", result)
        self.assertNotIn("diff", result)
