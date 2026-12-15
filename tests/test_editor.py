import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app.editor import EXAMPLES, PythonEditor, diagnosis, suggest


class RuleTests(unittest.TestCase):
    def test_repair_preserves_comments_strings_and_newline(self):
        source = 'if value == "#":  # 확인\n    print([value, "#"]  # 표시\n'
        self.assertEqual(suggest(source.replace('":', '"'), EXAMPLES[0]),
                         source.replace('"]', '"])'))
        self.assertIn("1행", diagnosis("if True\n    pass"))
        self.assertIn("오류", diagnosis("return 42"))
        self.assertIn("들여쓰기", diagnosis("if True:\nprint(1)"))
        self.assertEqual(suggest("items = [{'key': 1", "괄호 보완"), "items = [{'key': 1}]")

    def test_rename_tokens_only(self):
        source = "data = obj.data + metadata  # data\nprint('data', data)"
        self.assertEqual(suggest(source, EXAMPLES[1]),
                         "sales = obj.data + metadata  # data\nprint('data', sales)")
        self.assertEqual(suggest("값 = 값 + 1", "변수 이름 값을 합계로 변경"), "합계 = 합계 + 1")
        for q in ("변수명 data를 if로 변경", "변수명 data를 metadata로 변경", "코드 실행"):
            with self.subTest(q=q), self.assertRaises(ValueError):
                suggest(source, q)

    def test_csv_read_write_and_trailing_comments(self):
        source = (
            "자료 = pd.read_csv('입력.csv', encoding='cp949')\n"
            "자료.to_csv(\n    '저장.csv',  # 경로\n)\n"
            "print('to_csv()')\n"
        )
        expected = source.replace("cp949", "utf-8-sig").replace(
            "'저장.csv',", "'저장.csv', encoding='utf-8-sig', index=False,")
        result = suggest(source, "CSV 인코딩 utf-8-sig로 변경하고 인덱스 제외")
        self.assertEqual(result, expected)
        self.assertEqual(suggest(result, EXAMPLES[4]), expected.replace("False", "True"))
        with self.assertRaises(ValueError):
            suggest("data.to_csv(path, **kwargs)", EXAMPLES[3])
        with self.assertRaises(ValueError):
            suggest("pd.read_csv(path)", EXAMPLES[3])


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = PythonEditor("print(1")
        self.addCleanup(self.editor.deleteLater)

    def test_preview_cancel_apply_undo_and_live_check(self):
        widget = self.editor
        self.assertIn("괄호", widget.status.text())
        widget.request.setText(EXAMPLES[0])
        widget.request.returnPressed.emit()
        self.assertEqual(widget.preview.toPlainText(), "print(1)")
        self.assertEqual(widget.source.toPlainText(), "print(1")
        widget.cancel_button.click()
        self.assertFalse(widget.apply_button.isEnabled())
        widget.propose()
        widget.apply_button.click()
        QTest.qWait(350)
        self.assertIn("통과", widget.status.text())
        widget.source.undo()
        self.assertEqual(widget.source.toPlainText(), "print(1")
        widget.propose()
        self.app.clipboard().setText("print('붙여넣기')")
        widget.source.selectAll()
        widget.source.paste()
        widget.apply()
        self.assertEqual(widget.source.toPlainText(), "print('붙여넣기')")
        self.assertFalse(widget.apply_button.isEnabled())

    def test_open_save_without_execution_or_overwriting_original(self):
        widget = self.editor
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.py"
            marker = Path(tmp) / "marker"
            code = f"# coding: cp949\n# 한글\nopen({str(marker)!r}, 'w')\n"
            path.write_bytes(code.encode("cp949"))
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                widget.open_file()
                self.assertEqual(widget.source.toPlainText(), code)
                widget.source.appendPlainText("# 변경")
                with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
                    widget.open_file()
            dest = Path(tmp) / "copy"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
                widget.save_as()
            self.assertIn("# 변경", dest.with_suffix(".py").read_text("cp949"))
            self.assertEqual(path.read_text("cp949"), code)
            self.assertFalse(marker.exists())
