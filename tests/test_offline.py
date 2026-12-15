import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from app.main import QApplication, Window, Reference, PythonEditor
from app import guide


class OfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.network = self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.window = Window()
        self.window.show()
        self.addCleanup(self.window.close)

    def ask(self, question):
        self.window.ask.setText(question)
        self.window.submit()
        self.app.processEvents()

    def test_read_and_filter_answers(self):
        self.ask("StaleElementReferenceException 원인 알려줘")
        guide_window = self.window.findChild(Reference)
        self.assertIsNotNone(guide_window)
        self.assertEqual(guide_window.results[0]["mode"], "selenium")
        self.assertTrue(guide_window.answer.text())
        guide_window.query.setText("셀리늄 대기 방법은?")
        self.assertIn("TimeoutException", guide_window.title.text())
        guide_window.query.clear()
        self.assertEqual(guide_window.items.count(), len(guide.TOPICS))
        guide_window.mode.setCurrentIndex(2)
        self.assertGreaterEqual(guide_window.items.count(), 30)
        self.assertTrue(all(topic["mode"] == "api" for topic in guide_window.results))
        guide_window.close()
        self.network.assert_not_called()

    def test_api_to_editor(self):
        w = self.window
        self.ask("API 응답을 CSV로 저장해줘")
        self.assertEqual(w.tabs.currentIndex(), 1)
        w.api_data.source.setPlainText('{"rows":[{"name":"A","id":3}]}')
        self.ask("'name' 열만 남겨줘")
        self.assertIn("columns = ['name']", w.code.toPlainText())
        self.ask("'없는열' 열만 남겨줘")
        self.assertEqual(w.api_data.selected, ["name"])
        self.ask("'id' 열 추가")
        self.assertEqual(w.api_data.selected, ["name", "id"])
        self.ask("API 타임아웃 25초로 변경")
        editor = w.findChild(PythonEditor)
        self.assertIn("API", editor.report.toPlainText())
        self.assertIn("timeout=25", editor.preview.toPlainText())
        self.assertIn("timeout=15", editor.source.toPlainText())
        editor.close()
        self.network.assert_not_called()
