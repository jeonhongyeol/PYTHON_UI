import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from bs4 import BeautifulSoup
from app.designer import save_pair
from app.main import QApplication, Window
from app.plan import LABELS, Step, Plan, render, review, revise
from das_common import das_common


SAMPLE = Path(__file__).resolve().parents[1] / "examples/shop.html"
QUESTION = ("셀레늄 #email 'info@example.com' 입력 → #email 검증 → "
            "#category '문구' 선택 → #show 클릭 → #title '조회 완료' 확인 → #title 캡처")


class PlanTests(unittest.TestCase):
    def test_edit_and_reorder(self):
        app = QApplication.instance() or QApplication([])
        window = Window()
        self.addCleanup(window.close)
        window.show()
        window.set_path(str(SAMPLE))
        window.ask.setText(QUESTION)
        window.submit()
        d = window.designer
        self.assertEqual(len(d.plan.steps), 6)
        for text in ["대기 15초, 시도 2회", "1단계 값을 'new@example.com'으로 변경", "#title 캡처 추가"]:
            window.ask.setText(text)
            window.submit()
        self.assertIn("timeout=15, retry=2", window.code.toPlainText())
        self.assertIn("new@example.com", window.code.toPlainText())
        self.assertEqual(len(d.plan.steps), 7)
        d.change("undo")
        self.assertEqual(d.row, 0)
        d.rows.setCurrentRow(5)
        d.change("up")
        self.assertEqual(d.plan.steps[4].action, "take_screenshot")
        d.change("delete")
        self.assertEqual(len(d.plan.steps), 5)
        d.selector.setText("[")
        self.assertFalse(window.save.isEnabled())
        d.change("undo")
        self.assertTrue(window.save.isEnabled())
        app.processEvents()

    def test_all_methods(self):
        for action in LABELS:
            with self.subTest(action=action):
                self.assertTrue(callable(getattr(das_common, action)))
                source = render(Plan((Step(action, "select", "0"),)), "", "<select></select>")
                self.assertIn(f"bot.{action}(", source)
                self.assertNotIn("webdriver.Chrome", source)

    def test_validation(self):
        for request in ["99단계 삭제", "시도 9회", "대기 0초", "모르는 작업"]:
            with self.assertRaises(ValueError):
                revise(Plan(), request)
        soup = BeautifulSoup('<input type="password">', "html.parser")
        with self.assertRaises(ValueError):
            review(Step("set_input_value", "input", "abc"), soup)

    def test_existing_common_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "das_common.py"
            path.write_text("original")
            with self.assertRaises(ValueError):
                save_pair(path.with_name("check.py"), "pass")
            self.assertEqual(path.read_text(), "original")

    @unittest.skipUnless(os.getenv("TEST_CHROME") == "1", "별도 Chrome 통합 검사")
    def test_exported_plan(self):
        from browser_fixture import fixture_url
        self.enterContext(fixture_url(SAMPLE))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "check_page.py"
            plan, _ = revise(Plan(), QUESTION)
            save_pair(path, render(plan, str(SAMPLE), ""))
            subprocess.run([sys.executable, path.name], cwd=folder, check=True, timeout=60)
            self.assertTrue((path.parent / "screenshots/screenshot_1.png").is_file())
