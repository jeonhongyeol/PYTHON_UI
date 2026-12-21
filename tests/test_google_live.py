import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import engine.google_search as google
from engine.google_search import fetch_google


@unittest.skipUnless(os.environ.get("PYNOTE_GOOGLE_LIVE") == "1", "실제 검색은 PYNOTE_GOOGLE_LIVE=1일 때만 실행합니다.")
class GoogleLiveTests(unittest.TestCase):
    def test_public_question_records_overview_or_block(self):
        google._BLOCKED = ""
        started = time.monotonic()
        try:
            found = fetch_google("Python requests retry on HTTP 500")
        except ValueError as exc:
            elapsed = time.monotonic() - started
            message = str(exc)
            self.assertTrue(message)
            print(
                "live",
                google.last_fetch.get("status"),
                google.last_fetch.get("bytes"),
                round(elapsed, 3),
                message,
            )
            return
        elapsed = time.monotonic() - started
        print(
            "live",
            google.last_fetch.get("status"),
            google.last_fetch.get("bytes"),
            round(elapsed, 3),
            bool(found.get("overview")),
            found.get("overview", "").count("```") // 2,
        )
        self.assertTrue(found.get("overview") or found.get("results"))
