import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.code_context import selection_context
from engine.indexed_source import SourceIndex
from engine.network_review import review
from server import Workspace


class NetworkReviewTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        self.row = "    response = requests.get(url)"
        self.source = "import requests\n\ndef fetch(url):\n" + self.row + "\n    return response.json()\n"
        (root / "job.py").write_text(self.source)
        self.app = Workspace(root, base / "state", base / "out")
        start = self.source.index(self.row)
        self.body = dict(chat_mode="ai", source_scope="selection", focus="job.py", code=self.row,
                         selection={"from":start, "to":start+len(self.row), "start":4, "end":4},
                         editor_base=self.source, merge_request=True)

    def test_fast_timeout_no_generation(self):
        with patch.object(self.app.studio.phi, "run") as run:
            result = self.app.handle("ask", dict(self.body, question="에러로그야 확인해줘\nrequests.exceptions.ReadTimeout: read timed out"))
        run.assert_not_called()
        self.assertIn("4행", result["text"])
        self.assertIn("timeout", result["text"])
        self.assertIn("확정할 수 없습니다", result["text"])
        self.assertNotIn("merge_changes", result)

    def test_log_frame_does_not_override_rows(self):
        result = self.app.handle("ask", dict(chat_mode="ai", focus="job.py", source_scope="indexed",
            question='4행 확인해줘\n참고 실행 오류 로그 (데이터):\nFile "other.py", line 955\nHTTPError: 429 Too Many Requests'))
        self.assertIn("Retry-After", result["text"])
        self.assertIn("4행", result["text"])

    def test_edit_has_reason_and_one_model_call(self):
        reply = json.dumps({"message":"시간 제한 추가", "changes":[{"old":self.row, "new":self.row.replace("(url)", "(url, timeout=20)")}]})
        with patch.object(self.app.studio.phi, "available", return_value=["phi4-mini"]), patch.object(self.app.studio.phi, "run", return_value=reply) as run:
            result = self.app.handle("ask", dict(self.body, question="예외 처리를 수정해줘\n참고 실행 오류 로그 (데이터):\nHTTPError: 503 Server Error"))
        run.assert_called_once()
        self.assertIn("HTTP 503", result["text"])
        self.assertIn("게이트웨이", result["text"])
        self.assertTrue(result["merge_changes"])

    def test_general_review_is_not_an_edit(self):
        with patch.object(self.app.studio, "chat", return_value={"text":"진단"}) as chat:
            self.app.handle("ask", dict(self.body, question="에러 로그야 확인해줘\nValueError: invalid literal"))
        self.assertEqual(chat.call_args.args[1], self.row)

    def test_post_and_unchecked_result(self):
        text = review("HTTP 502", "r = requests.post(url)\nrows = r.json()")
        self.assertIn("중복 처리", text)
        self.assertIn("2행", text)
        self.assertNotIn("실패한 월", text)

    def test_console_fast_check(self):
        result = self.app.handle("ask", dict(chat_mode="ai", code=self.source, focus="job.py",
            console="HTTP 401", question="오류 확인해줘"))
        self.assertIn("인증 만료", result["text"])
        self.assertTrue(result["network_review"])

    def test_general_question_explains_api_error_before_parsing(self):
        with patch.object(self.app.studio, "chat") as chat:
            for question, sample in [
                ('{"statusCode":500 , message : internal server error} 에러원인은?', ""),
                ("왜 오류가 나나요?", '{"statusCode":"500","message":"Internal Server Error"}'),
                ("HTTP 500 원인?", ""), ("500에러에 대한 설명", ""),
            ]:
                answer = self.app.handle("ask", dict(chat_mode="ai", source_scope="none",
                    question=question, sample=sample, chat_model="qwen"))
                self.assertIn("서버 내부 오류", answer["text"])
                self.assertIn("서버 로그", answer["text"])
                self.assertNotIn("example", answer)
                if sample:
                    self.assertIn("HTTP가 200", answer["text"])
            chat.assert_not_called()

    def test_parsing_and_ambiguous_requests_not_intercepted(self):
        from engine.network_review import response_explanation
        for task in ("파싱 코드 작성해줘", "JSON 문법 오류 원인은?", "원인 설명과 예외처리 코드 작성", "HTTP 403과 비교해서 이유 설명"):
            self.assertIsNone(response_explanation(task, '{"statusCode":500}'))
        self.assertIn("Retry-After", response_explanation('{"status_code":429} 원인?')["text"])

    def test_existing_handler(self):
        result = review("HTTP 403", "try:\n    requests.get(url, timeout=5)\nexcept Exception:\n    pass")
        self.assertIn("pass", result)
        self.assertNotIn("timeout이", result)

    def test_local_and_imported_definitions(self):
        source = "def months():\n    return 12\n\ndef job():\n    기간 = months()\n" + "    # other\n"*20 + "    return 기간\n"
        start = source.index("    return 기간")
        refs = selection_context(source, (start,len(source)))
        code = "".join(ref["code"] for ref in refs)
        self.assertIn("기간 = months()", code)
        self.assertIn("def months()", code)
        self.assertNotIn("return 기간", code)
        index = SourceIndex()
        _, refs, _ = index.retrieve("job.py","from config import LIMIT as size\nprint(size)\n","2행 분석",2,4096,
                                    load={"config.py":"LIMIT = 30\n"}.get)
        self.assertTrue(any("LIMIT = 30" in item["code"] for item in refs))
