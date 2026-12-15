import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import runpy
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pandas as pd
from app import recipes as r
from app.main import QApplication, Window, STYLE
from app.search import search, TOPICS


def defaults(key):
    return [v for _, v in r.FIELDS[key]]


class SearchTests(unittest.TestCase):
    def test_phrases(self):
        cases = {
            "상품명과 가격을 크롤링해서 CSV로 저장하고 싶어": "products",
            "데이터프레임 결측치를 0으로 채워줘": "missing",
            "NaN 행 삭제": "dropna", "pd.read_csv 사용법": "csv",
            "CSV에서 가격이 5000 이상인 행만": "filter",
            "분류 별 가격 합계": "group", "판다스 KeyError": "columns",
            "여러 페이지 크롤링": "pages", "링크 추출": "links",
            "파이썬 예외 처리": "error",
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertEqual([t["id"] for t in search(query)], [expected])
        self.assertGreater(len(search("판다스")), 1)
        self.assertEqual(search("날씨 알려줘"), [])

    def test_topics(self):
        self.assertEqual({t["id"] for t in TOPICS}, set(r.FIELDS))
        for topic in TOPICS:
            self.assertEqual(search(topic["title"]), [topic])


class RecipeTests(unittest.TestCase):
    def test_scripts_match_samples(self):
        # Only run trusted, fixed defaults in tests. No live network requests.
        with tempfile.TemporaryDirectory() as d, chdir(d), patch("time.sleep"):
            Path("memo.txt").write_text(r.MEMO, encoding="utf-8")
            Path("data.csv").write_text(r.DATA, encoding="utf-8")
            Path("info.csv").write_text(r.INFO, encoding="utf-8")
            pd.read_csv("data.csv").to_excel("data.xlsx", index=False)
            for key in r.FIELDS:
                with self.subTest(key=key):
                    args = defaults(key)
                    Path("example.py").write_text(r.script(key, args), encoding="utf-8")
                    responses = [Mock(text=html, url=r.URL[1]) for html in r.PAGES]
                    with patch("requests.get", side_effect=responses), redirect_stdout(StringIO()):
                        actual = runpy.run_path("example.py")["result"]
                    pd.testing.assert_frame_equal(pd.DataFrame(actual), r.sample(key, args))
            self.assertEqual(pd.read_csv("products.csv")["상품명"].tolist(), ["연필", "노트"])
            self.assertEqual(len(pd.read_excel("result.xlsx")), 5)

    def test_custom_values(self):
        self.assertEqual(r.sample("group", defaults("group")).set_index("분류")["가격"].to_dict(),
                         {"문구": 7000, "생활": 9000})
        self.assertEqual(len(r.sample("filter", ["x", "가격", "6000"])), 1)
        self.assertTrue(r.sample("filter", ["x", "가격", "20000"]).empty)
        self.assertIn("없습니다", r.sample("error", ["abc"]).iloc[0, 0])
        compile(r.script("loop", ["a'\"\\\n한글"]), "example.py", "exec")

    def test_bad_input(self):
        with self.assertRaises(KeyError):
            r.sample("sort", ["x", "없는열"])
        with self.assertRaises(ValueError):
            r.sample("products", [r.URL[1], ".absent", ".name", ".price", "x"])
        with self.assertRaisesRegex(ValueError, "CSS 선택자"):
            r.sample("links", [r.URL[1], "["])
        with self.assertRaises(ValueError):
            r.script("pages", [r.URL[1], "2", "a", "b", "c"])


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def test_flow(self):
        w = Window()
        w.show()
        self.addCleanup(w.close)
        w.ask.setText("상품명과 가격을 크롤링해서 CSV로 저장하고 싶어")
        w.ask.returnPressed.emit()
        self.app.processEvents()
        w.inputs[0].setText("https://example.org/")
        w.run.click()
        self.assertEqual(w.table.rowCount(), 2)
        w.copy.click()
        self.assertIn("https://example.org/", self.app.clipboard().text())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "상품.py"
            with patch("app.main.QFileDialog.getSaveFileName", return_value=(str(target), "")):
                w.save.click()
            self.assertEqual(target.read_text("utf-8"), w.code.toPlainText())
        w.inputs[1].setText(".none")
        self.assertFalse(w.tabs.isTabEnabled(2))
        w.run.click()
        self.assertIn("오류", w.status.text())
        w.ask.setText("groupby")
        w.submit()
        w.run.click()
        self.assertEqual(w.table.rowCount(), 2)
        w.restore(1)
        self.assertEqual(w.inputs[1].text(), ".none")
        w.home()
        self.app.processEvents()
