import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import engine.google_search as google
from engine.google_search import GoogleResultParser, fetch_google, handle

OVERVIEW = """
<html><body>
<div class="m-x-content" aria-label="AI 개요"><p>서버 오류일 때만 다시 시도합니다.</p>
<pre>def retry():
    return 1</pre></div>
<div aria-hidden="true">숨긴 광고</div>
<h3>일반 제목</h3><div class="VwiC3b">일반 설명 &amp; 주의</div>
</body></html>
"""


class FakeResponse:
    def __init__(self, body, status=200, charset="utf-8"):
        self.body = body
        self.status = status
        self.headers = self
        self.charset = charset

    def get_content_charset(self):
        return self.charset

    def read(self, _limit):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class GoogleSearchTests(unittest.TestCase):
    def setUp(self):
        google._BLOCKED = ""
        google._answer_blocked = ""
        google._sessions.clear()
        google._queries.clear()
        google._bound.clear()

    def test_parser_separates_overview_code_and_snippets(self):
        parser = GoogleResultParser()
        parser.feed(OVERVIEW)
        parser.close()
        found = parser.result()
        self.assertIn("다시 시도", found["overview"])
        self.assertIn("def retry():", found["overview"])
        self.assertIn("```", found["overview"])
        self.assertIn("일반 설명 & 주의", found["results"])
        self.assertNotIn("숨긴 광고", found["overview"] + found["results"])

    def test_parser_keeps_korean_and_indent(self):
        html = '<div aria-label="AI 개요"><pre>def 한글():\n    return "값"</pre></div>'
        parser = GoogleResultParser()
        parser.feed(html)
        found = parser.result()
        self.assertIn("def 한글():", found["overview"])
        self.assertIn('    return "값"', found["overview"])

    def test_fetch_sends_only_search_url_without_cookies(self):
        seen = {}

        class Opener:
            def open(self, request, timeout=0):
                seen["url"] = request.full_url
                seen["headers"] = {key.lower(): value for key, value in request.header_items()}
                seen["timeout"] = timeout
                return FakeResponse(OVERVIEW.encode("utf-8"))

        with patch("urllib.request.build_opener", return_value=Opener()):
            found = fetch_google("공개 질문")
        parts = urlsplit(seen["url"])
        query = parse_qs(parts.query)
        self.assertEqual(parts.scheme, "https")
        self.assertEqual(parts.netloc, "www.google.com")
        self.assertEqual(parts.path, "/search")
        self.assertEqual(query.get("hl"), ["ko"])
        self.assertEqual(query.get("q"), ["공개 질문"])
        self.assertNotIn("cookie", seen["headers"])
        self.assertNotIn("authorization", seen["headers"])
        self.assertEqual(seen["timeout"], 12)
        self.assertIn("다시 시도", found["overview"])

    def test_javascript_shell_captcha_and_empty_body_are_distinct(self):
        cases = (
            (b'<a href="/httpservice/retry/enablejs">x</a>', "스크립트"),
            (b"<html>captcha unusual traffic</html>", "접근 제한"),
            (b"   ", "비어"),
            ("계속하기 전에 동의".encode("utf-8"), "동의"),
        )
        for body, word in cases:
            google._BLOCKED = ""

            class Opener:
                def open(self, request, timeout=0, payload=body):
                    return FakeResponse(payload)

            with patch("urllib.request.build_opener", return_value=Opener()):
                with self.assertRaises(ValueError) as raised:
                    fetch_google("공개 질문")
            self.assertIn(word, str(raised.exception))

    def test_forbidden_status_stops_the_next_request(self):
        class Opener:
            def open(self, request, timeout=0):
                raise HTTPError(request.full_url, 403, "no", hdrs=None, fp=None)

        with patch("urllib.request.build_opener", return_value=Opener()):
            with self.assertRaises(ValueError):
                fetch_google("공개 질문")
        with patch("urllib.request.build_opener") as opener:
            with self.assertRaises(ValueError):
                fetch_google("다시 질문")
            opener.assert_not_called()

    def test_answer_process_receives_only_the_approved_query(self):
        preview = handle("google-preview", {"question": "공개 질문", "code": ""})
        with patch("subprocess.run") as run:
            run.return_value.stdout = json.dumps({"overview": "", "results": "일반 설명"})
            run.return_value.returncode = 0
            result = handle("google-answer", {"session": preview["session"], "query": preview["query"]})
        sent = json.loads(run.call_args.kwargs.get("input") or run.call_args[1].get("input"))
        self.assertEqual(sent, preview["query"])
        self.assertTrue(result["text"].startswith("Google 일반 검색 결과"))
        self.assertEqual(result["answer_mode"], "search")

    def test_block_stops_parallel_and_future_searches(self):
        first = handle("google-preview", {"question": "first"})
        other = handle("google-preview", {"question": "second"})

        def challenge(*args, **kwargs):
            with self.assertRaisesRegex(ValueError, "중복 전송"):
                handle("google-answer", other)
            return type("Output", (), {"stdout": json.dumps({"error": "자동 요청 제한"})})

        with patch("subprocess.run", side_effect=challenge) as run:
            for request in (first, other):
                with self.assertRaisesRegex(ValueError, "로컬 경량 AI"):
                    handle("google-answer", request)
            run.assert_called_once()
