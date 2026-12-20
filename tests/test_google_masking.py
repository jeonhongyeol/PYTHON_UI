import io
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import engine.google_search as google
from engine.google_search import CodeMasker, handle

SAMPLE = """def get_oil_price():
    company_code = "TEST_COMPANY"
    api_url = "https://example.invalid/data?token=TEST_SECRET_123"
    file_path = r"D:\\das\\TEST_COMPANY\\data.csv"
    headers = {"Authorization": "Bearer TEST_TOKEN_789", "Cookie": "TEST_SESSION"}
    response = requests.get(api_url, headers=headers)
    return response.json()["oil_price"]
"""
QUESTION = "get_oil_price에서 서버 오류가 발생하면 3회 재시도하도록 수정해줘"
SECRETS = (
    "get_oil_price", "TEST_COMPANY", "TEST_SECRET_123", "TEST_TOKEN_789",
    "TEST_SESSION", "example.invalid", "oil_price", "company_code",
)


class GoogleMaskingTests(unittest.TestCase):
    def setUp(self):
        google._sessions.clear()
        google._queries.clear()
        google._bound.clear()
        google._answer_blocked = ""
        google._BLOCKED = ""

    def test_private_names_and_secrets_leave_the_query(self):
        query = handle("google-preview", {"question": QUESTION, "code": SAMPLE})["query"]
        for secret in SECRETS:
            self.assertNotIn(secret, query)
        self.assertIn("requests", query)
        self.assertIn("3회", query)

    def test_question_only_secrets_are_masked(self):
        query = handle("google-preview", {
            "question": "https://intra.example/x?token=abc 와 Bearer TEST_TOKEN_789 그리고 SELECT * FROM das_secret",
            "code": "",
        })["query"]
        self.assertNotIn("intra.example", query)
        self.assertNotIn("TEST_TOKEN_789", query)
        self.assertNotIn("das_secret", query)

    def test_keyword_timeout_stays_in_the_question(self):
        code = "def fetch_products(url):\n    response = requests.get(url, timeout=15)\n    return response.json()\n"
        query = handle("google-preview", {"question": "timeout만 추가해줘", "code": code})["query"]
        self.assertIn("timeout", query)
        self.assertIn("requests", query)
        self.assertNotIn("fetch_products", query)

    def test_user_defined_public_name_is_masked(self):
        query = handle("google-preview", {
            "question": "requests를 고쳐줘",
            "code": "def requests():\n    return 1\n",
        })["query"]
        self.assertNotIn("requests", query)

    def test_incomplete_code_stops_before_send(self):
        with patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                handle("google-preview", {"question": "고쳐줘", "code": "def broken(:\n"})
            run.assert_not_called()

    def test_restore_returns_original_names(self):
        masker = CodeMasker()
        restored = masker.restore(masker.mask(SAMPLE))
        self.assertIn("get_oil_price", restored)
        self.assertIn("TEST_COMPANY", restored)
        self.assertIn("requests", restored)
        self.assertIn("json", restored)

    def test_fstring_and_json_literals_round_trip(self):
        masker = CodeMasker()
        source = 'label = f"회사 {company_name!r}"\n'
        masked = masker.mask(source)
        self.assertNotIn("company_name", masked)
        self.assertNotIn("회사", masked)
        restored = masker.restore(masked)
        self.assertIn("company_name", restored)
        self.assertIn("회사", restored)
        payload = '{"ok": true, "count": 2, "note": null, "name": "내부"}'
        masked_json = masker.mask(payload)
        self.assertNotIn("내부", masked_json)
        self.assertIn("true", masked_json)
        self.assertIn("null", masked_json)

    def test_limit_rejects_without_truncating(self):
        with self.assertRaises(ValueError):
            handle("google-preview", {"question": "z" * 16001, "code": ""})
        with self.assertRaises(ValueError):
            handle("google-preview", {"question": "z" * 16000, "code": ""})
        kept = handle("google-preview", {"question": "짧은 질문", "code": ""})
        self.assertEqual(kept["query"], "짧은 질문")
        before = "z" * 7961
        equal = "z" * 7962
        over = "z" * 7963
        self.assertEqual(len("https://www.google.com/search?" + urlencode({"q": before, "hl": "ko"})), 7999)
        self.assertEqual(len("https://www.google.com/search?" + urlencode({"q": equal, "hl": "ko"})), 8000)
        self.assertEqual(handle("google-preview", {"question": before, "code": ""})["query"], before)
        self.assertEqual(handle("google-preview", {"question": equal, "code": ""})["query"], equal)
        self.assertGreater(len("https://www.google.com/search?" + urlencode({"q": over, "hl": "ko"})), 8000)
        with self.assertRaises(ValueError):
            handle("google-preview", {"question": over, "code": ""})
        encoded = "https://www.google.com/search?" + urlencode({"q": "가" * 2000, "hl": "ko"})
        self.assertGreater(len(encoded), 8000)
        with self.assertRaises(ValueError):
            handle("google-preview", {"question": "가" * 2000, "code": ""})

    def test_follow_session_reuses_tokens_only_for_same_code(self):
        first = handle("google-preview", {"question": QUESTION, "code": SAMPLE})
        second = handle("google-preview", {"question": QUESTION, "code": SAMPLE, "session": first["session"]})
        self.assertEqual(first["query"], second["query"])
        changed = handle("google-preview", {
            "question": QUESTION, "code": SAMPLE + "\n", "session": first["session"],
        })
        self.assertNotEqual(first["session"], changed["session"])
        third = handle("google-preview", {"question": QUESTION, "code": SAMPLE})
        self.assertNotEqual(first["query"], third["query"])

    def test_hundred_questions_do_not_reuse_tokens(self):
        sessions = set()
        for index in range(100):
            preview = handle("google-preview", {"question": f"질문 {index}회", "code": SAMPLE})
            self.assertNotIn(preview["session"], sessions)
            sessions.add(preview["session"])
            for secret in SECRETS:
                self.assertNotIn(secret, preview["query"])
        self.assertEqual(len(google._sessions), 12)

    def test_thirteenth_session_expires_the_oldest(self):
        first = handle("google-preview", {"question": "첫 질문", "code": ""})
        for index in range(12):
            handle("google-preview", {"question": f"다음 {index}", "code": ""})
        with self.assertRaises(ValueError):
            handle("google-answer", {"session": first["session"], "query": first["query"]})

    def test_preview_tamper_and_foreign_token_stop(self):
        preview = handle("google-preview", {"question": QUESTION, "code": SAMPLE})
        with self.assertRaises(ValueError):
            handle("google-answer", {"session": preview["session"], "query": preview["query"] + "x"})
        other = CodeMasker()
        foreign = other.token("name", "other_name")
        with patch("subprocess.run") as run:
            run.return_value.stdout = __import__("json").dumps({"overview": foreign, "results": ""})
            run.return_value.returncode = 0
            with self.assertRaises(ValueError):
                handle("google-answer", {"session": preview["session"], "query": preview["query"]})

    def test_preview_does_not_start_search(self):
        with patch("subprocess.run") as run:
            handle("google-preview", {"question": "공개 질문", "code": ""})
            run.assert_not_called()

    def test_concurrent_previews_keep_separate_sessions(self):
        found = []

        def worker(index):
            found.append(handle("google-preview", {"question": f"동시 {index}", "code": SAMPLE})["session"])

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(set(found)), 4)

    def test_logs_do_not_gain_original_secrets(self):
        captured = io.StringIO()
        with patch("sys.stdout", captured):
            query = handle("google-preview", {"question": QUESTION, "code": SAMPLE})["query"]
        self.assertNotIn("TEST_SECRET_123", captured.getvalue())
        self.assertNotIn("TEST_SECRET_123", query)
