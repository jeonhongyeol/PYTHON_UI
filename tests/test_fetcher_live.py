import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.fetcher_screen import _table_rows, screen


PAGE = "https://www.petronet.co.kr/v4/sub.jsp"


def _source_rows(response):
    soup = BeautifulSoup(response.content, "html.parser")
    grids = [_table_rows(table) for table in soup.find_all("table")]
    best = max(grids, key=len)
    headers, body = best[0], best[1:]
    rows = []
    for cells in body:
        rows.append({
            headers[index] if index < len(headers) else f"col{index + 1}": cells[index] if index < len(cells) else ""
            for index in range(max(len(headers), len(cells)))
        })
    return rows


@unittest.skipUnless(os.environ.get("PYNOTE_LIVE") == "1", "실제 화면 입수는 PYNOTE_LIVE=1 일 때 실행합니다.")
class LiveAcquireTests(unittest.TestCase):
    def test_selected_screen_writes_code_whose_file_matches_the_source(self):
        opened = screen({"phase": "open", "url": PAGE})
        menu = next(item for item in opened["menus"] if item["label"] == "일일국제원유가격")
        view = screen({"phase": "query", "url": menu["action"], "method": menu["method"], "fields": menu["fields"]})
        products = [item["value"] for item in view["products"]["options"]]
        made = screen({
            "phase": "screen",
            "screen": view,
            "job": view["job"],
            "save_path": "crawled_live",
            "units": ["D"],
            "products": products,
            "product_mode": "join",
            "period_mode": "current",
            "output": "csv",
        })
        self.assertIn("/v4/excel/KDFQ0100_x2.jsp", made["code"])
        self.assertIn("'freq': 'D'", made["code"])
        self.assertNotIn("'freq': 'W'", made["code"])
        self.assertEqual(made["calls"], 1)
        seen = []
        real = requests.request

        def wrapped(method, url, params=None, data=None, headers=None, timeout=None):
            seen.append({"method": method, "url": url, "params": dict(params or {})})
            return real(method, url, params=params, data=data, headers=headers, timeout=timeout)

        requests.request = wrapped
        folder = tempfile.TemporaryDirectory()
        origin = os.getcwd()
        try:
            os.chdir(folder.name)
            exec(made["code"], {"__name__": "__main__"})
            with open(os.path.join(folder.name, "crawled_live", "일일국제원유가격.csv"), encoding="utf-8-sig") as handle:
                got = list(csv.DictReader(handle))
        finally:
            os.chdir(origin)
            requests.request = real
            folder.cleanup()
        self.assertEqual(len(seen), 1)
        call = seen[0]
        self.assertEqual(call["params"]["term"], "d")
        self.assertNotEqual(call["params"]["term"], "w")
        self.assertEqual(call["params"]["ProdCDList"], ",".join(products))
        direct = real(call["method"], call["url"], params=call["params"], headers={"User-Agent": "PyNote/1.0", "Referer": PAGE}, timeout=60)
        direct.raise_for_status()
        expect = _source_rows(direct)
        self.assertEqual(len(got), len(expect))
        self.assertGreater(len(got), 1)
        for left, right in zip(got, expect):
            for key, value in right.items():
                self.assertEqual(left.get(key), value, key)
            self.assertEqual(left["FREQ"], "D")
            self.assertEqual(left["ITEM"], ",".join(products))
        self.assertEqual(got[0]["Dubai"], expect[0]["Dubai"])
        self.assertNotEqual(got[0]["Dubai"], got[0]["유종"])


if __name__ == "__main__":
    unittest.main()
