import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import unittest

from app.crawl_review import Program
from app.editor import suggest
from app.workflows import generate


class CrawlReviewTests(unittest.TestCase):
    def test_get_analysis_and_changes(self):
        code = ("import requests as rq\n"
                "def read(url):\n"
                "    응답 = rq.get(url,  # 주소\n"
                "                verify=False,)  # 한글\n"
                "    return 응답.json()\n")
        report = Program(code)
        self.assertEqual(report.modes, {"API"})
        self.assertEqual(len(report.findings), 4)
        for issue in report.findings:
            if issue.request:
                code = suggest(code, issue.request)
        self.assertIn("verify=True, timeout=15,", code)
        self.assertIn("# 한글\n    응답.raise_for_status()", code)
        self.assertEqual(len(Program(code).findings), 1)

    def test_specific_line(self):
        code = "from requests import get\nfirst=get(url)\nsecond=get(url, timeout=3)"
        result = suggest(code, "3행 API 대기 10초로 변경")
        self.assertEqual(result, code.replace("=3", "=10"))
        with self.assertRaises(ValueError):
            suggest(code, "API 타임아웃 500초로 변경")
        with self.assertRaises(ValueError):
            suggest("import requests\nr=requests.get(url, **options)", "API 타임아웃 30초")

    def test_das_and_wait(self):
        code = generate("selenium", selector="#old", expected="#old")
        updated = suggest(code, "선택자 '#old'를 '#new'로 변경")
        updated = suggest(updated, "셀레늄 대기 30초")
        self.assertIn("'#new', '#old'", updated)
        self.assertIn("timeout=30", updated)
        self.assertIn("Selenium", Program(updated).summary())
        raw = "from selenium.webdriver.support.ui import WebDriverWait\nWebDriverWait(driver, 5)"
        self.assertEqual(suggest(raw, "대기 20초"), raw.replace("5", "20"))

    def test_only_calls_are_changed(self):
        code = "import requests\ns='requests.get(url)'\ncache.get('한글')"
        with self.assertRaises(ValueError):
            suggest(code, "API 타임아웃 5초")
        self.assertNotIn("대기 제한", Program(code).summary())
