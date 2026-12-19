import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock
from threading import Event

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.answer_continuation import append_part, continue_reply
from engine.phi import InputContextError, ResponseLimitError

class AnswerContinuationTests(unittest.TestCase):
    def error(self, text):
        return ResponseLimitError("test", "AI 채팅", 2048, 1000, 900, partial=text)

    def runtime(self):
        runtime = Mock()
        runtime.cancel = Event()
        runtime.context = 2048
        runtime.stage = "AI 채팅"
        runtime.chat_metrics = {}
        return runtime

    def test_assistant_roles_resume_and_drop_only_optional_notes(self):
        from engine.team import Team
        runtime = self.runtime()
        runtime.available.return_value = ["test"]
        runtime.project_style = None
        team = Team(runtime, "코드 작성")
        for role in ("A 한국어 답변", "E 분석", "D 코드·주석"):
            runtime.run.side_effect = [self.error("print("), "print(1)"]
            self.assertEqual(team.call(role, ["test"], "system", {"request": "작성"}), "print(1)")
        runtime.run.side_effect = self.error("partial note")
        self.assertEqual(team.call("B Python 설계", ["test"], "system", {}), "")

    def test_studio_does_not_publish_unmatched_code_as_a_draft(self):
        from contextlib import nullcontext
        from engine.studio import Studio
        from engine.team import CODE
        studio = Studio.__new__(Studio)
        runtime = studio.phi = self.runtime()
        runtime.workflow.return_value = nullcontext()
        runtime.available.return_value = [CODE]
        runtime.project_style = None
        studio.catalogue = []
        studio.knowledge = Mock()
        studio.knowledge.lookup.return_value = []
        runtime.run.side_effect = [self.error("print("), "bad", "bad"]
        result = studio.answer("파이썬 코드 작성해줘")
        self.assertEqual(result["metrics"]["finish_reason"], "length")
        self.assertNotIn("example", result)
        self.assertNotIn("bad", result["text"])
        self.assertIn("print(", result["text"])

    def test_three_parts_preserve_code_and_whitespace(self):
        first = "\x60\x60\x60python\ndef collect():\n    rows = []\n"
        runtime = self.runtime()
        calls = []
        def run(system, prompt, **kwargs):
            payload = json.loads(prompt)
            calls.append(payload)
            anchor = payload["continuation"]["anchor"]
            if len(calls) == 1:
                raise self.error(anchor + "    rows.append(1)\n")
            return anchor + "    return rows\n\x60\x60\x60"
        runtime.run.side_effect = run
        reply = continue_reply(runtime, "test", "system", '{"request":"코드 작성"}', self.error(first), [])
        self.assertEqual(reply, first + "    rows.append(1)\n    return rows\n\x60\x60\x60")
        self.assertEqual(runtime.chat_metrics["continuation_parts"], 3)
        self.assertEqual(runtime.chat_metrics["finish_reason"], "stop")

    def test_no_anchor_never_guesses(self):
        runtime = self.runtime()
        runtime.run.return_value = "unrelated"
        with self.assertRaises(ResponseLimitError) as caught:
            continue_reply(runtime, "test", "system", '{"request":"test"}', self.error("original"), [])
        self.assertEqual(caught.exception.partial, "original")
        self.assertTrue(runtime.chat_metrics["continuation_incomplete"])

    def test_context_retry_retains_user_sample(self):
        runtime = self.runtime()
        sample = '{"items":[{"code":"01"}]}'
        calls = []
        def run(system, prompt, **kwargs):
            payload = json.loads(prompt)
            calls.append(payload)
            self.assertEqual(payload["sample"], sample)
            if len(calls) == 1:
                raise InputContextError("context limit")
            return payload["continuation"]["anchor"] + " end"
        runtime.run.side_effect = run
        prompt = json.dumps({"request": "test", "sample": sample, "references": ["optional"]})
        self.assertEqual(continue_reply(runtime, "test", "system", prompt, self.error("begin"), []), "begin end")
        self.assertEqual(len(calls), 2)
        self.assertNotIn("references", calls[1])

    def test_cancel_does_not_continue(self):
        runtime = self.runtime()
        runtime.cancel.set()
        with self.assertRaises(ValueError):
            continue_reply(runtime, "test", "system", '{"request":"test"}', self.error("original"), [])
        runtime.run.assert_not_called()

    def test_exact_join(self):
        self.assertEqual(append_part("a\n    b", "    b\n    c", "    b"), "a\n    b\n    c")
        with self.assertRaises(ValueError):
            append_part("abc", "xbc", "bc")

if __name__ == "__main__":
    unittest.main()
