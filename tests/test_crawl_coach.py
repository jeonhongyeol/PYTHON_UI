import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import unittest

from app.crawl_coach import coach


class CrawlCoachTests(unittest.TestCase):
    def test_stays_inside_crawling(self):
        text = coach("머신러닝 모델 학습 코드 짜줘")
        self.assertIn("조회·삭제 SQL", text)

    def test_api_collect_steps(self):
        text = coach("requests로 json 목록 수집해서 csv 저장하는 법")
        self.assertIn("requests.get", text)
        self.assertIn("raise_for_status", text)

    def test_explains_open_collector(self):
        code = "import requests\ndef fetch(url):\n    return requests.get(url, timeout=15)\n"
        text = coach("이 수집 코드 동작 알려줘", code)
        self.assertIn("requests.get", text)
        self.assertIn("함수 호출", text)