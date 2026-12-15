import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.team import CODE, DESIGN, LIGHT
from server import Workspace


class TeamTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "source"
        root.mkdir()
        self.app = Workspace(root, base / "state", base / "out")
        self.runtime = self.app.studio.phi
        self.models = self.enterContext(
            patch.object(self.runtime, "available", return_value=[LIGHT, DESIGN, CODE])
        )

    def ask(self, q, source=""):
        return self.app.handle(
            "ask", {"question": q, "auto_roles": True, "code": source}
        )

    def test_complex(self):
        with patch.object(
            self.runtime,
            "run",
            side_effect=["조건", "설계", "경계", "def add(x): return x+1"],
        ) as run:
            answer = self.ask("고급 파이썬 덧셈 함수 작성")
            self.assertEqual(
                [c.kwargs["model"] for c in run.call_args_list],
                [LIGHT, DESIGN, CODE, CODE],
            )
            self.assertEqual(
                json.loads(run.call_args.args[1])["notes"], ["조건", "설계", "경계"]
            )
            self.assertIn("def add", answer["example"])
            self.assertIn("C · AST", answer["text"])

    def test_retry(self):
        with patch.object(
            self.runtime,
            "run",
            side_effect=["조건", "설계", "def f(:", "고침", "def f(): return 1"],
        ) as run:
            result = self.ask("함수 작성")
            self.assertIn("C 검증 실패", result["text"])
            self.assertEqual(run.call_args_list[-2].kwargs["model"], DESIGN)
            self.assertIn("고침", run.call_args.args[1])

    def test_edit(self):
        with patch.object(
            self.runtime, "run", side_effect=["조건", "설계", "def f(x): return x+2"]
        ):
            result = self.app.handle(
                "engine-edit",
                {"question": "2 더하기", "code": "def f(x): return x", "symbol": "f"},
            )
            self.assertIn("Granite".lower(), result["model"])
            self.assertIn("x+2", result["diff"])

    def test_no_generated_code_for_review(self):
        with patch.object(self.runtime, "run", return_value="함수명 확인") as run:
            answer = self.ask("오류 검토", "def f(:")
            self.assertNotIn("example", answer)
            self.assertIn("diagnostic", run.call_args.args[1])
            self.assertEqual(run.call_args.kwargs["model"], DESIGN)

    def test_single_fallback_and_no_execution(self):
        self.models.return_value = [DESIGN]
        with patch.object(
            self.runtime, "run", return_value="raise RuntimeError('never execute')"
        ) as run:
            answer = self.ask("함수 작성")
            run.assert_called_once()
            self.assertIn("never execute", answer["example"])
            self.assertIn(DESIGN, answer["text"])

    def test_rule_skips_models(self):
        with patch.object(self.runtime, "run") as run:
            self.app.handle(
                "engine-edit",
                {
                    "question": "변수 total을 amount로 변경",
                    "code": "def f():\n    total=1\n    return total",
                    "symbol": "f",
                },
            )
            run.assert_not_called()

    def test_switch_waits_for_exit(self):
        child = Mock()
        child.poll.return_value = None
        self.runtime.child = child

        def start():
            child.wait.assert_called_once()
            self.assertIsNone(self.runtime.child)

        with patch.object(self.runtime, "start", side_effect=start):
            self.runtime.run("", "", model=LIGHT)
        child.terminate.assert_called_once()

    def test_cancellation_stops_chain(self):
        def stop(*args, **kwargs):
            self.runtime.close()
            return "취소"

        with (
            patch.object(self.runtime, "run", side_effect=stop) as run,
            self.assertRaisesRegex(ValueError, "중지"),
        ):
            self.ask("함수 작성")
        run.assert_called_once()

    def test_comment_only_guards_logic(self):
        with (
            patch.object(
                self.runtime, "run", side_effect=["한글 주석", "def f(): return 2"]
            ),
            self.assertRaisesRegex(ValueError, "주석 외"),
        ):
            self.ask("주석만 추가", "def f(): return 1")
        with patch.object(
            self.runtime, "run", side_effect=["한글 주석", "# 설명\ndef f(): return 1"]
        ):
            self.assertIn(
                "# 설명", self.ask("주석만 추가", "def f(): return 1")["example"]
            )

    def test_translation_routes_to_light(self):
        with patch.object(self.runtime, "run", return_value="가격") as run:
            self.assertIn("가격", self.ask("price 한국어로 번역")["text"])
            self.assertEqual(run.call_args.kwargs["model"], LIGHT)
            run.assert_called_once()
