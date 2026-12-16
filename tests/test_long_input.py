import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.long_input import cost, patch_source, pieces, summarize
from engine.team import Team
from engine.phi import ResponseLimitError


class LongTests(unittest.TestCase):
    def test_unicode(self):
        text = ('한국🙂\t"\\\r\n```python\r\nx=1\r\n```\r\n' * 510) + "끝" * 20000
        parts = list(pieces(text, 511))
        self.assertEqual("".join(s for _, s in parts), text)
        for i, s in parts:
            self.assertEqual(text[i : i + len(s)], s)
            self.assertLessEqual(cost(s), 511)
            self.assertFalse(s.endswith("\r"))

    def test_order(self):
        def invoke(mode, p):
            return str(p["index"]) if mode == "part" else p["left"] + "," + p["right"]

        value, n = summarize("a" * 5300, "질문", 1024, invoke)
        self.assertEqual(value, ",".join(map(str, range(1, n + 1))))
        for invalid in [[(0, "a")], [(0, "a"), (0, "a")], [(0, "ba")]]:
            with (
                patch("engine.long_input.pieces", return_value=invalid),
                self.assertRaises(ValueError),
            ):
                summarize("ab", "질문", 1024, invoke)
        with self.assertRaises(ValueError):
            summarize("ab", "질문", 1024, lambda *_: "")

    def test_patch(self):
        source = "# 한글🙂\r\n" * 5000 + "def f(total):\r\n    return total+1\r\n"

        def change(i, s, q):
            return (
                json.dumps([{"old": "return total+1", "new": "return total+2"}])
                if "return total+1" in s
                else "[]"
            )

        self.assertEqual(
            patch_source(source, "", change, 1024), source.replace("+1", "+2")
        )

    def test_reject(self):
        for ops in [
            [("aa", "b")],
            [("aaa", "b"), ("aaa", "c")],
            [("xxx", "b")],
            [("aaa", "�")],
            [("aaa", "(")],
        ]:
            reply = json.dumps([{"old": a, "new": b} for a, b in ops])
            with self.assertRaises((ValueError, SyntaxError)):
                patch_source("aaa=1", "", Mock(return_value=reply), 1024)

    def test_answer(self):
        runtime = Mock(context=4096)
        runtime.available.return_value = ["phi4-mini"]
        runtime.cancel.is_set.return_value = False
        seen = []

        def run(system, prompt, **kw):
            payload = json.loads(prompt)
            if payload.get("mode") == "part":
                seen.append(payload["text"])
            if "mode" in payload:
                return "합계 함수 작성"
            return "def add(x, y):\n    return x+y"

        runtime.run.side_effect = run
        question = "합계 함수 작성\n" + ("한글 🙂 예시\r\n" * 3000) + "마지막 요구"
        result = Team(runtime, question).answer()
        self.assertEqual("".join(seen), question)
        self.assertEqual(result["example"], "def add(x, y):\n    return x+y")

    def test_fenced_code(self):
        runtime = Mock(context=4096)
        runtime.available.return_value = ["phi4-mini"]
        runtime.cancel.is_set.return_value = False
        source = "# 예시🙂\n" * 800 + "def f():\n    return 1\n"

        def run(system, prompt, **kw):
            payload = json.loads(prompt)
            if "mode" in payload:
                return "함수 f"
            if "return 1" in payload["source"]:
                return '[{"old":"return 1","new":"return 2"}]'
            return "[]"

        runtime.run.side_effect = run
        result = Team(runtime, "반환값 2로 수정\n```python\n" + source + "```").answer()
        self.assertEqual(result["example"], source.replace("return 1", "return 2"))

    def test_long_console(self):
        runtime = Mock(context=4096)
        runtime.available.return_value = ["phi4-mini"]
        runtime.cancel.is_set.return_value = False
        log = "시작\n" + "진행 중\n" * 2000 + "ValueError: 끝"
        seen = []

        def run(system, prompt, **kw):
            payload = json.loads(prompt)
            if payload.get("mode") == "part":
                seen.append(payload["text"])
            return "오류 분석" if "mode" in payload else "def f(): return 2"

        runtime.run.side_effect = run
        Team(runtime, "수정").complete(
            "편집",
            json.dumps({"source": "def f(): return 1", "pycharm": {"output": log}}),
        )
        self.assertEqual("".join(seen), log)

    def test_summary_retries_output_limit(self):
        runtime = Mock(context=4096)
        runtime.available.return_value = ["phi4-mini"]
        runtime.cancel.is_set.return_value = False
        runtime.run.side_effect = [
            ResponseLimitError("phi4-mini", "코드 1번째 구간", 4096, 1000, 256),
            "함수 f",
        ] + ["함수 f"] * 10
        team = Team(runtime, "코드 분석")
        self.assertEqual(team.reduce("x" * 3000, "코드"), "함수 f")
        first, second = runtime.run.call_args_list[:2]
        self.assertEqual(first.kwargs["limit"], 256)
        self.assertEqual(second.kwargs["limit"], 512)
        self.assertEqual(first.args[1], second.args[1])
        self.assertIn("재시도 1회", team.trace[-1])

    def test_summary_retry_failure_reports_stage(self):
        runtime = Mock(context=4096)
        runtime.available.return_value = ["phi4-mini"]
        runtime.cancel.is_set.return_value = False
        runtime.run.side_effect = ResponseLimitError(
            "phi4-mini", "코드", 4096, 1000, 256
        )
        with self.assertRaisesRegex(ValueError, "1번째 구간.*재시도 실패.*출력 한도"):
            Team(runtime, "분석").reduce("x" * 3000, "코드")
        self.assertEqual(runtime.run.call_count, 2)
