import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import runpy
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import workflows as wf
from app.main import QApplication, Window

HTML = """<!doctype html><meta charset="utf-8"><h1 id="title">목록</h1>
<input required id="email" type="email">
<table><tr><td>첫째</td></tr></table>
<table><tr><th>코드</th><th>이름</th></tr>
<tr><td>001</td><td>연필</td></tr>
<tr><td>002</td><td>=1+1</td></tr></table>"""


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_file_to_csv(self):
        with tempfile.TemporaryDirectory() as d, chdir(d):
            path = Path("샘플.html").resolve()
            path.write_text(HTML, encoding="utf-8")
            w = Window()
            self.addCleanup(w.close)
            w.show()
            w.ask.setText("html파일 넣고 두 번째 태이블 csv추출해줘")
            with patch("app.main.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                w.attach.click()
            self.assertEqual(w.tables.currentIndex(), 1)
            self.assertEqual(w.table.item(0, 0).text(), "001")
            with patch("app.main.QFileDialog.getSaveFileName", return_value=("직접.csv", "")):
                w.export.click()
            Path("generated.py").write_text(w.code.toPlainText(), encoding="utf-8")
            runpy.run_path("generated.py")
            self.assertEqual(Path("직접.csv").read_bytes(), Path("table_2.csv").read_bytes())
            self.assertIn("'=1+1", Path("직접.csv").read_text("utf-8-sig"))
            w.tables.setCurrentIndex(0)
            self.assertEqual(w.table.item(0, 0).text(), "첫째")
            w.ask.setText("셀리늄으로 #title '목록' valid 검증")
            w.submit()
            self.assertEqual(w.table.item(0, 0).text(), "PASS")
            w.expected.setText("다른 문구")
            self.assertEqual(w.table.item(0, 0).text(), "문구 불일치")
            w.restore(1)
            self.assertEqual(w.tables.currentIndex(), 0)
            w.ask.setText("표를 csv로 추출해줘")
            w.submit()
            self.assertEqual(w.tables.count(), 2)

    def test_bad_file(self):
        for html in ("<p>표 없음</p>", "<table><tr><td colspan='9999999'>x</td></tr></table>"):
            with self.assertRaises(ValueError):
                wf.extract(html)

    def test_get_conversion(self):
        url = wf.PUBLIC + "?page=2&limit=3"
        raw = f"curl '{url}' \\\n -H 'accept: application/json' --compressed"
        w = Window()
        self.addCleanup(w.close)
        w.workflow("api", raw=raw)
        self.assertEqual(w.paste.toPlainText(), url)
        self.assertEqual(w.history.count(), 0)
        with tempfile.TemporaryDirectory() as d, chdir(d), patch("requests.get") as get:
            Path("client.py").write_text(w.code.toPlainText(), encoding="utf-8")
            with patch("builtins.print"):
                runpy.run_path("client.py")
            get.assert_called_once_with(url, timeout=15)
        for raw in [f"curl {url} -H 'Cookie: demo'", f"curl {url} -X POST",
                    f"curl {url} -H 'Authorization: test'", url + "&key=test",
                    "https://user@example.com/", f"curl {url} --data x"]:
            w.paste.setPlainText(raw)
            w.convert_request()
            self.assertFalse(w.save.isEnabled())
            self.assertFalse(w.paste.toPlainText())
            self.assertFalse(w.code.toPlainText())

    @unittest.skipUnless(os.getenv("TEST_CHROME") == "1", "별도 Chrome 통합 검사")
    def test_selenium(self):
        from browser_fixture import fixture_url
        with tempfile.TemporaryDirectory() as d, chdir(d):
            Path("page.html").write_text(HTML, encoding="utf-8")
            self.enterContext(fixture_url(Path("page.html").resolve()))
            for selector in ("#title", "#email"):
                source = wf.generate("selenium", "page.html", selector=selector,
                                     expected="목록" if selector == "#title" else "")
                Path("check.py").write_text(source, encoding="utf-8")
                if selector == "#title":
                    runpy.run_path("check.py", run_name="__main__")
                else:
                    with self.assertRaisesRegex(AssertionError, "유효성"):
                        runpy.run_path("check.py", run_name="__main__")
