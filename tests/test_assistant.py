import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt

from app.project import Catalogue
from app.assistant import LocalAssistant
from app.editor import PythonEditor


class AssistantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        (base / "common.py").write_text("""
class das_common:
    def click_element(self, by, identifier, timeout=10):
        pass
    def fetch_rows(self, code, *, category):
        pass
""", encoding="utf-8")
        (base / "job.py").write_text("""
import requests
def scrape(bot):
    bot.click_element(By.CSS_SELECTOR, '#do-not-copy')
    response = requests.get(url, timeout=23)
""", encoding="utf-8")
        self.cat = Catalogue(base / "catalogue.db")
        self.cat.scan(base)
        self.assistant = LocalAssistant(self.cat)

    def test_dialogue(self):
        response = self.assistant.answer("클릭하는 함수 어디서 호출해?")
        self.assertIn("job.py:4", response)
        self.assertIn("common.py:3", response)
        self.assertNotIn("do-not-copy", response)
        followup = self.assistant.answer("그 함수 인자는?")
        self.assertIn("click_element(by, identifier)", followup)
        self.assertNotIn("timeout", followup)

    def test_completion(self):
        result = self.assistant.complete("bot.cl")
        self.assertEqual(result[0].text, "click_element(by, identifier)")
        self.assertFalse(self.assistant.complete("other.cl"))
        result = self.assistant.complete("helper.fe", "with das_common(url) as helper:")
        self.assertEqual(result[0].text, "fetch_rows(code, category=category)")

    def test_typing(self):
        editor = PythonEditor("bot", self.cat)
        self.addCleanup(editor.deleteLater)
        editor.show()
        editor.source.setFocus()
        editor.source.moveCursor(QTextCursor.End)
        QTest.keyClicks(editor.source, ".cl")
        self.app.processEvents()
        self.assertTrue(editor.source.menu.popup().isVisible())
        QTest.keyClick(editor.source.menu.popup(), Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(editor.source.toPlainText(), "bot.click_element(by, identifier)")

    def test_adapt(self):
        code = "bot.click_elemnt(By.ID, 'ok')"
        updated, reason = self.assistant.adapt(code, "메서드 오타 수정")
        self.assertEqual(updated, code.replace("elemnt", "element"))
        self.assertIn("job.py:4", reason)
        code = "import requests\nresponse = requests.get(url)"
        updated, reason = self.assistant.adapt(code, "기존 타임아웃")
        self.assertIn("timeout=23", updated)
        self.assertIn("job.py:5", reason)

    def test_insert_and_undo(self):
        original = "with das_common(url) as helper:\n    pass"
        editor = PythonEditor(original, self.cat)
        self.addCleanup(editor.deleteLater)
        editor.source.moveCursor(QTextCursor.End)
        editor.request.setText("기존 코드처럼 #show 클릭 추가")
        editor.propose()
        self.assertIn("helper.click_element(By.CSS_SELECTOR, '#show')", editor.preview.toPlainText())
        self.assertEqual(editor.source.toPlainText(), original)
        editor.apply()
        self.assertNotIn("pass", editor.source.toPlainText())
        editor.source.undo()
        self.assertEqual(original, editor.source.toPlainText())
