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

    def fetch_html(self, html):
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = FakeResponse(html.encode())
            return fetch_google("공개 질문")

    def test_noscript_hint_does_not_hide_static_answer(self):
        hint = '<noscript><a href="/httpservice/retry/enablejs">JS</a></noscript>'
        self.assertIn("def retry", self.fetch_html(hint + OVERVIEW)["overview"])
        found = self.fetch_html(hint + '<div class="BNeawe s3v9rd">내용</div>' * 2)
        self.assertEqual(found, {"overview": "", "results": "내용"})

    def test_titles_echo_and_ads_are_not_answers(self):
        html = """
        <h3>제목</h3><div class="VwiC3b">공개   질문</div>
        <div aria-label="AI 개요"><span>AI 개요</span><p>공개 질문</p></div>
        <div id="tads"><div class="VwiC3b">광고</div></div>
        <div style="display: none"><div class="m-x-content">숨김</div></div>
        """
        with self.assertRaisesRegex(ValueError, "스크립트"):
            self.fetch_html(html + " " * 9000 + '<a href="/httpservice/retry/enablejs">JS</a>')
        with self.assertRaisesRegex(ValueError, "검색 결과"):
            self.fetch_html(html)

    def test_challenge_takes_priority_over_results(self):
        with self.assertRaisesRegex(ValueError, "접근 제한"):
            self.fetch_html(OVERVIEW + " " * 9000 + '<form id="captcha-form"></form>')
        self.assertTrue(google._BLOCKED)

    def test_long_overview_never_becomes_partial_proposal(self):
        with self.assertRaisesRegex(ValueError, "너무 길어"):
            self.fetch_html('<div aria-label="AI 개요">' + "가" * 24001 + "</div>")

    def test_preview_is_consumed_even_if_search_fails(self):
        preview = handle("google-preview", {"question": "공개 질문"})
        with patch("subprocess.run") as run:
            run.return_value.stdout = json.dumps({"error": "스크립트 안내", "blocked": False})
            with self.assertRaisesRegex(ValueError, "스크립트"):
                handle("google-answer", preview)
            with self.assertRaisesRegex(ValueError, "이미 전송"):
                handle("google-answer", preview)
            run.assert_called_once()
            self.assertFalse(google._answer_blocked)

    def test_child_block_stops_next_session_without_message_matching(self):
        with patch("subprocess.run") as run:
            run.return_value.stdout = json.dumps({"error": "HTTP 429", "blocked": True})
            for question in ("질문 하나", "질문 둘"):
                preview = handle("google-preview", {"question": question})
                with self.assertRaisesRegex(ValueError, "429"):
                    handle("google-answer", preview)
            run.assert_called_once()
