import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import csv
import json
import os
import runpy
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from app import workflows
from app.api_data import ApiData


class ApiDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.changed = Mock()
        self.widget = ApiData(self.changed)
        self.addCleanup(self.widget.close)
        self.get = self.enterContext(patch("requests.get"))
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))

    def test_empty_example_path_and_reset(self):
        w = self.widget
        self.changed.assert_not_called()
        original = workflows.generate("api", url=workflows.PUBLIC)
        self.assertEqual(w.generate(workflows.PUBLIC), original)
        self.assertFalse(w.save.isEnabled())
        w.resize(300, 300)
        w.show()
        w.example.click()
        self.changed.assert_called_once_with()
        self.assertLessEqual(w.height(), 300)
        self.assertLessEqual(w.width(), 300)
        self.assertEqual(w.table.item(0, 0).text(), "연필")
        Path("example.py").write_text(w.generate(workflows.PUBLIC), "utf-8")
        runpy.run_path("example.py")
        self.assertIn("연필", Path("api.csv").read_text("utf-8-sig"))
        self.changed.reset_mock()
        w.paths.setCurrentIndex(1)
        self.changed.assert_called_once_with()
        self.assertEqual(w.table.item(0, 0).text(), "문구")
        w.columns.item(0).setCheckState(Qt.Unchecked)
        self.assertFalse(w.save.isEnabled())
        with self.assertRaises(ValueError):
            w.generate(workflows.PUBLIC)
        w.source.clear()
        self.assertEqual(w.generate(workflows.PUBLIC), original)
        self.get.assert_not_called()

    def test_file_and_standalone_script_match(self):
        w = self.widget
        values = [{"=이름": "  +1", "제외": "비공개", "정보": {"가격": -3}},
                  {"후속": True}] + [{"=이름": "001"}] * 60
        doc = {"empty": [], "a.b": {"it's": values}}
        Path("자료.json").write_text(json.dumps(doc, ensure_ascii=False), "utf-8-sig")
        with patch.object(QFileDialog, "getOpenFileName", return_value=("자료.json", "")):
            w.open_file.click()
        self.assertEqual(w.paths.currentIndex(), 1)
        self.assertEqual(w.table.rowCount(), 50)
        self.changed.reset_mock()
        w.columns.item(1).setCheckState(Qt.Unchecked)
        self.changed.assert_called_once_with()
        self.assertEqual(w.table.columnCount(), 3)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("직접.csv", "")):
            w.save.click()
            w.save.click()
            self.assertIn("이미", w.status.text())
        with open("직접.csv", encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(len(rows), len(values) + 1)
        self.assertEqual(rows[:3], [["'=이름", "정보", "후속"],
                                    ["'  +1", '{"가격": -3}', ""], ["", "", "true"]])
        code = w.generate(workflows.PUBLIC)
        self.assertNotIn("비공개", code)
        self.assertNotIn("제외", code)
        self.get.assert_not_called()
        Path("client.py").write_text(code, "utf-8")
        self.get.return_value.json.return_value = doc
        runpy.run_path("client.py")
        self.get.assert_called_once_with(workflows.PUBLIC, timeout=15)
        self.get.return_value.raise_for_status.assert_called_once_with()
        self.assertEqual(Path("직접.csv").read_bytes(), Path("api.csv").read_bytes())

    def test_errors_and_recovery(self):
        w = self.widget
        w.source.setPlainText('[{"id":1}]')
        with self.assertRaises(ValueError):
            w.generate("http://example.com")
        for text in ("{", "null", "[]", "[{}]", "[NaN]", r'["\ud800"]'):
            w.source.setPlainText(text)
            self.assertFalse(w.save.isEnabled())
            self.assertEqual(w.table.rowCount(), 0)
            with self.assertRaises(ValueError):
                w.generate(workflows.PUBLIC)
        w.source.setPlainText('{"id": "001"}')
        self.assertEqual(w.table.item(0, 0).text(), "001")
        self.assertIn("rows = [data]", w.generate(workflows.PUBLIC))
        self.get.assert_not_called()
