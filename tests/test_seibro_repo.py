import importlib.util
import os
import tempfile
import threading
import unittest
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "temp" / "script" / "C30_seibro_repo.py"
OPTIONS = [
    "전체",
    "국고채",
    "통안채",
    "특수채",
    "금융채",
    "회사채",
    "지방채",
    "주식",
    "집합투자증권",
    "외화증권",
    "기타",
]


def load_collector():
    spec = importlib.util.spec_from_file_location("C30_seibro_repo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_xlsx(path, start_dt, end_dt, label):
    frame = pd.DataFrame(
        [
            {"일자": start_dt, "매입증권": label, "평균이자율": "3.10"},
            {"일자": end_dt, "매입증권": label, "평균이자율": "3.20"},
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_excel(path, index=False)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        return


class SeibroRepoTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_collector()

    def test_year_windows_cover_2013_to_end(self):
        windows = self.mod.year_windows(date(2013, 1, 1), date(2014, 3, 2))
        self.assertEqual(
            windows,
            [("20130101", "20131231"), ("20140101", "20140302")],
        )

    def test_series_filename_uses_s00_to_s10(self):
        names = [self.mod.series_filename("20261229", index) for index in range(11)]
        self.assertEqual(names[0], "20261229_S00.xlsx")
        self.assertEqual(names[-1], "20261229_S10.xlsx")

    def test_overseas_notice_is_detected(self):
        text = "SERVICE NOTICE\nSEIBro Notice: Access Restrictions for Overseas IP Addresses"
        self.assertTrue(self.mod.overseas_blocked(text))
        self.assertFalse(self.mod.overseas_blocked("매입증권 조회"))

    def test_merge_tables_drops_repeated_header_and_keeps_period(self):
        first = pd.DataFrame(
            [["20130101", "3.1"], ["20131231", "3.2"]],
            columns=["일자", "평균이자율"],
        )
        second = pd.DataFrame(
            [["일자", "평균이자율"], ["20140102", "3.3"]],
            columns=["일자", "평균이자율"],
        )
        merged = self.mod.merge_tables([first, second])
        self.assertEqual(list(merged["일자"]), ["20130101", "20131231", "20140102"])
        self.assertTrue(self.mod.covers_start(merged, "20130101"))

    def test_validate_options_requires_all_to_other(self):
        chosen = self.mod.validate_options(OPTIONS, 11)
        self.assertEqual(chosen[0], "전체")
        self.assertEqual(chosen[-1], "기타")
        with self.assertRaises(RuntimeError):
            self.mod.validate_options(["국고채", "기타"], 11)

    def test_read_html_excel_download(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "repo.xls"
        path.write_text(
            "<html><head><meta charset='utf-8'></head><table><tr><th>일자</th><th>평균이자율</th></tr>"
            "<tr><td>20130102</td><td>2.70</td></tr></table></html>",
            encoding="utf-8",
        )
        frame = self.mod.read_table(path)
        self.assertEqual(frame.iloc[0]["일자"], "20130102")
        self.assertTrue(self.mod.covers_start(frame, "20130101"))

    def test_fixture_download_writes_s00_to_s10(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        site = folder / "site"
        files = site / "files"
        site.mkdir()
        options_html = "".join(f"<option>{name}</option>" for name in OPTIONS)
        (site / "index.html").write_text(
            f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"></head><body>
<h1>REPO지수 일자별물별(평균)</h1>
<label>매입증권
  <select id="purchase">{options_html}</select>
</label>
<label>조회기간
  <input id="start_dt" value="2013-01-01">
  <input id="end_dt" value="2026-12-29">
</label>
<button id="image1" type="button">조회</button>
<a id="excel" href="files/전체.xlsx" download="repo.xlsx">엑셀다운로드</a>
<table id="grid"><tr><th>일자</th><th>매입증권</th></tr></table>
<script>
const excel = document.getElementById('excel');
document.getElementById('image1').onclick = () => {{
  const name = document.getElementById('purchase').value;
  excel.href = 'files/' + name + '.xlsx';
  excel.setAttribute('download', name + '.xlsx');
}};
</script>
</body></html>
""",
            encoding="utf-8",
        )
        for name in OPTIONS:
            write_xlsx(files / f"{name}.xlsx", "20130101", "20261229", name)

        handler = lambda *args, **kwargs: QuietHandler(*args, directory=str(site), **kwargs)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        crawled = folder / "crawled"
        config = {
            "url": f"http://127.0.0.1:{server.server_port}/index.html",
            "start_dt": "20130101",
            "series_count": 11,
            "timeout": 20,
        }
        old_end = os.environ.get("SEIBRO_END_DT")
        os.environ["SEIBRO_END_DT"] = "20261229"

        def restore_end():
            if old_end is None:
                os.environ.pop("SEIBRO_END_DT", None)
            else:
                os.environ["SEIBRO_END_DT"] = old_end

        self.addCleanup(restore_end)

        saved = self.mod.collect(config=config, down_path=crawled, headless=True)
        stamp = self.mod.today_stamp()
        self.assertEqual([path.name for path in saved], [f"{stamp}_S{i:02d}.xlsx" for i in range(11)])
        first = pd.read_excel(crawled / f"{stamp}_S00.xlsx", dtype=str)
        last = pd.read_excel(crawled / f"{stamp}_S10.xlsx", dtype=str)
        self.assertEqual(first.iloc[0]["매입증권"], "전체")
        self.assertEqual(first.iloc[0]["일자"], "20130101")
        self.assertEqual(last.iloc[-1]["매입증권"], "기타")
        self.assertEqual(last.iloc[-1]["일자"], "20261229")


if __name__ == "__main__":
    unittest.main()
