import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.google_search import handle
from engine.request_date import calendar_hint
from engine.team import Team, compact_guidance, date_guidance

QUESTION = "오늘 수집하는 날짜는?"


class RequestDateTests(unittest.TestCase):
    def test_calendar_boundaries(self):
        kst = timezone(timedelta(hours=9))
        hint = calendar_hint(QUESTION, datetime(2024, 3, 1, tzinfo=kst))
        self.assertIn("2024-03-01(금요일, UTC+0900)", hint)
        self.assertIn("어제 2024-02-29", hint)
        self.assertIn(
            "내일 2025-01-01",
            calendar_hint(QUESTION, datetime(2024, 12, 31, tzinfo=kst)),
        )
        self.assertIn(
            "st_mtime", date_guidance("오늘 받은 파일이면 스킵하도록 수정해줘")
        )

    def test_whole_file_and_split_requests_share_date(self):
        runtime = Mock(context=8192)
        runtime.available.return_value = ["phi4-mini"]
        runtime.cancel.is_set.return_value = False
        runtime.run.return_value = "답변"
        with patch("engine.request_date.datetime") as clock:
            clock.now.return_value.astimezone.return_value = datetime(
                2026, 1, 1, tzinfo=timezone.utc
            )
            team = Team(runtime, QUESTION)
            for role in ("AI 채팅 · 원문 분석", "AI 채팅 · 분할"):
                team.call(
                    role,
                    ["phi4-mini"],
                    "원문 분석",
                    {"request": QUESTION, "source": "day()"},
                )
                system = runtime.run.call_args.args[0]
                for text in (system, compact_guidance(system, QUESTION)):
                    self.assertIn("어제 2025-12-31", text)
                    self.assertIn("최종 요청 파라미터", text)
                    self.assertNotIn("st_mtime", text)
            clock.now.assert_called_once()
            query = handle("google-preview", {"question": QUESTION})["query"]
            self.assertIn("오늘 2026-01-01", query)
