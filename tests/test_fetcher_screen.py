import ast
import csv
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.fetcher_plan import plan
from engine.fetcher_screen import screen


PAGE = """
<html><head><script>
const csvNm = "일일국제원유가격(20261217)";
document.searchTerm.method = 'post';
document.searchTerm.action = '/v4/sub.jsp';
if(cont_nm == "w") { if(flag_month > 6){ return false; } }
</script></head><body>
<a onclick="javascript:loadMenu('KDFQSTAT', 'KDFQ01', 'KDFQ0100', '03', '03_01', '03_01_01');return false;">일일국제원유가격</a>
<form name="searchTerm">
  <input type="radio" name="term" id="term1" value="y"><label for="term1">년</label>
  <input type="radio" name="term" id="term2" value="q"><label for="term2">분기</label>
  <input type="radio" name="term" id="term3" value="m"><label for="term3">월</label>
  <input type="radio" name="term" id="term4" value="w"><label for="term4">주</label>
  <input type="radio" name="term" id="term5" value="d" checked><label for="term5">일</label>
  <select name="by"><option>2026</option><option>2025</option><option>2024</option></select>
  <select name="ay"><option>2026</option><option>2024</option></select>
  <select name="bm"><option>01</option><option>12</option></select>
  <select name="am"><option>01</option><option>12</option></select>
  <select name="bd"><option>01</option><option>31</option></select>
  <select name="ad"><option>01</option><option>31</option></select>
  <select name="bq"><option>1</option><option>4</option></select>
  <select name="aq"><option>1</option><option>4</option></select>
  <select name="bw"><option>1</option><option>5</option></select>
  <select name="aw"><option>1</option><option>5</option></select>
  <input type="checkbox" name="ProdCd" id="p1" value="001" checked><label for="p1">Dubai</label>
  <input type="checkbox" name="ProdCd" id="p2" value="002" checked><label for="p2">Brent</label>
</form>
<a href="/v4/excel/KDFQ0100_x2.jsp?term=d&by=2026&ay=2026&bm=12&am=12&bd=09&ad=17&bq=4&aq=4&bw=1&aw=1&ProdCDList=001,002">엑셀저장</a>
<table id="csvExportTable0"><tr><th>일</th><th>Dubai</th></tr><tr><td>09일</td><td>84.71</td></tr></table>
</body></html>
"""


class FetcherScreenTests(unittest.TestCase):
    def test_page_finds_excel_units_and_menu(self):
        found = screen({"phase": "open", "url": "https://www.petronet.co.kr/v4/sub.jsp", "html": PAGE})
        self.assertEqual(found["job"], "일일국제원유가격")
        self.assertEqual(found["downloads"][0]["url"], "https://www.petronet.co.kr/v4/excel/KDFQ0100_x2.jsp")
        self.assertEqual([item["value"] for item in found["period"]["units"]], ["y", "q", "m", "d"])
        self.assertEqual([item["freq"] for item in found["period"]["units"]], ["A", "Q", "M", "D"])
        self.assertTrue(found["period"]["skipped_week"])
        freq = {item["code"]: item["label"] for item in found["codelist"]["FREQ"]}
        self.assertEqual(freq["A"], "년")
        self.assertNotIn("W", freq)
        items = {item["code"]: item for item in found["codelist"]["ITEM"]}
        self.assertEqual(items["001"]["label"], "Dubai")
        self.assertEqual(items["001"]["id"], "p1")
        self.assertEqual(items["001"]["value"], "001")
        self.assertEqual(items["001"]["key"], "ProdCd")
        self.assertEqual(items["002"]["label"], "Brent")
        self.assertEqual(found["products"]["options"][0]["id"], "p1")
        self.assertEqual(found["period"]["years"], [2024, 2025, 2026])
        self.assertEqual(found["period"]["spans"].get("w"), 6)
        self.assertEqual(found["products"]["list_param"], "ProdCDList")
        self.assertEqual(found["tables"][0]["selector"], "#csvExportTable0")
        self.assertIn("일일국제원유가격", found["more_menus"][0]["label"])
        made = screen({"phase": "screen", "screen": found, "units": ["y"], "period_mode": "current", "products": ["001"]})
        self.assertIn("def process():", made["code"])
        self.assertIn("../crawled", made["code"])
        self.assertIn("JOBS = [", made["code"])
        self.assertIn("# 조회 조건", made["code"])
        self.assertIn("#   001: Dubai    id=p1 value=001 key=ProdCd", made["code"])
        self.assertIn("#   002: Brent    id=p2 value=002 key=ProdCd", made["code"])
        self.assertIn("#   A: 년", made["code"])
        self.assertIn("#   W: 주", made["code"])
        self.assertIn("if __name__ == '__main__':\n    process()", made["code"])
        self.assertNotIn("FIXED =", made["code"])
        self.assertNotIn("ITEM_CODES", made["code"])

    def test_generated_process_merges_one_csv_per_year(self):
        found = screen({"phase": "open", "url": "https://www.petronet.co.kr/v4/sub.jsp", "html": PAGE})
        made = screen({
            "phase": "screen",
            "screen": found,
            "job": found["job"],
            "save_path": "crawled_screen",
            "units": ["A", "M", "D", "W"],
            "products": ["001", "002"],
            "product_mode": "join",
            "period_mode": "all",
            "output": "csv",
            "selector": "#missing",
        })
        self.assertIn("def process():", made["code"])
        self.assertIn('OUTPUT = Path(\'crawled_screen/일일국제원유가격.csv\')', made["code"])
        self.assertIn("range(2024, 2027)", made["code"])
        self.assertNotIn("FIXED =", made["code"])
        self.assertNotIn("EDGES =", made["code"])
        self.assertNotIn("ROLES =", made["code"])
        self.assertIn("ProdCDList", made["code"])
        self.assertNotIn("84.71", made["code"])
        ast.parse(made["code"])
        calls = []

        class Response:
            content = "<table><tr><th>일</th><th>Dubai</th></tr><tr><td>09일</td><td>84.71</td></tr></table>".encode()
            def raise_for_status(self):
                pass

        def fake(method, url, params=None, data=None, headers=None, timeout=None):
            calls.append(dict(params or {}))
            return Response()

        module = types.ModuleType("requests")
        module.request = fake
        previous = sys.modules.get("requests")
        origin = os.getcwd()
        folder = tempfile.TemporaryDirectory()
        try:
            sys.modules["requests"] = module
            os.chdir(folder.name)
            exec(made["code"], {"__name__": "__main__"})
            with open(os.path.join(folder.name, "crawled_screen", "일일국제원유가격.csv"), encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        finally:
            os.chdir(origin)
            folder.cleanup()
            if previous is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = previous
        self.assertEqual({row["year"] for row in rows}, {"2024", "2025", "2026"})
        self.assertEqual({row["FREQ"] for row in rows}, {"A", "M", "D"})
        self.assertTrue(all(row["ITEM"] == "001,002" for row in rows))
        self.assertEqual({call["term"] for call in calls}, {"y", "m", "d"})
        self.assertNotIn("w", {call["term"] for call in calls})
        self.assertIn("'001': 'Dubai'", made["code"])
        self.assertIn("'A': '년'", made["code"])
        self.assertNotIn("'W'", made["code"])
        self.assertTrue(all(call["ProdCDList"] == "001,002" for call in calls))
        self.assertEqual(len(rows), 9)
        self.assertIn("if __name__ == '__main__':\n    process()", made["code"])

    def test_save_mode_splits_files_by_year_or_item(self):
        found = screen({"phase": "open", "url": "https://www.petronet.co.kr/v4/sub.jsp", "html": PAGE})
        by_year = screen({
            "phase": "screen", "screen": found, "job": found["job"], "save_path": "crawled_year",
            "units": ["A", "M", "D"], "products": ["001", "002"], "product_mode": "join",
            "period_mode": "all", "save_mode": "year", "output": "csv",
        })
        self.assertIn("SAVE = 'year'", by_year["code"])
        self._run(by_year["code"], "<table><tr><th>일</th><th>Dubai</th></tr><tr><td>09일</td><td>84.71</td></tr></table>")
        folder = self.folder
        years = {}
        for name in ("일일국제원유가격_2024.csv", "일일국제원유가격_2025.csv", "일일국제원유가격_2026.csv"):
            with open(os.path.join(folder, "crawled_year", name), encoding="utf-8-sig") as handle:
                years[name] = list(csv.DictReader(handle))
        self.assertEqual({row["year"] for row in years["일일국제원유가격_2024.csv"]}, {"2024"})
        self.assertEqual(len(years["일일국제원유가격_2024.csv"]), 3)
        self.assertTrue(all(row["ITEM"] == "001,002" for row in years["일일국제원유가격_2026.csv"]))
        by_item = screen({
            "phase": "screen", "screen": found, "job": found["job"], "save_path": "crawled_item",
            "units": ["D"], "products": ["001", "002"], "product_mode": "join",
            "period_mode": "current", "save_mode": "item", "output": "csv",
        })
        self.assertIn("SAVE = 'item'", by_item["code"])
        self.assertEqual(by_item["calls"], 2)
        self._run(by_item["code"], "<table><tr><th>일</th><th>Dubai</th></tr><tr><td>09일</td><td>84.71</td></tr></table>")
        for code in ("001", "002"):
            with open(os.path.join(self.folder, "crawled_item", f"일일국제원유가격_{code}.csv"), encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["ITEM"], code)
            self.assertEqual(rows[0]["Dubai"], "84.71")

    def _run(self, code, html):
        calls = []

        class Response:
            content = html.encode()
            def raise_for_status(self):
                pass

        def fake(method, url, params=None, data=None, headers=None, timeout=None):
            calls.append(dict(params or {}))
            return Response()

        module = types.ModuleType("requests")
        module.request = fake
        previous = sys.modules.get("requests")
        origin = os.getcwd()
        folder = tempfile.TemporaryDirectory()
        self.folder = folder.name
        self.addCleanup(folder.cleanup)
        try:
            sys.modules["requests"] = module
            os.chdir(folder.name)
            exec(code, {"__name__": "__main__"})
        finally:
            os.chdir(origin)
            if previous is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = previous
        return calls

    def test_period_comes_from_labels_on_any_page(self):
        html = """
        <form>
          <input type="radio" name="unit" id="u1" value="Y"><label for="u1">년</label>
          <input type="radio" name="unit" id="u2" value="M"><label for="u2">월</label>
          <label for="sy">년</label><select name="startYear" id="sy"><option>2020</option><option>2021</option></select>
          <label for="ey">년</label><select name="endYear" id="ey"><option>2020</option><option>2021</option></select>
        </form>
        """
        found = screen({"phase": "open", "url": "https://agency.example/stat", "html": html})
        self.assertEqual(found["period"]["field"], "unit")
        self.assertEqual([item["value"] for item in found["period"]["units"]], ["Y", "M"])
        self.assertEqual([item["freq"] for item in found["period"]["units"]], ["A", "M"])
        self.assertEqual(found["period"]["roles"]["from_year"], "startYear")
        self.assertEqual(found["period"]["roles"]["to_year"], "endYear")
        self.assertEqual(found["period"]["years"], [2020, 2021])

    def test_valid_recording_focuses_iframe_and_popup_around_the_click(self):
        made = plan({
            "phase": "valid",
            "url": "https://agency.example/stat",
            "actions": [
                {"call": "click_element", "by": "id", "identifier": "search", "frames": [{"by": "id", "identifier": "body"}], "popup": None},
                {"call": "click_element", "by": "id", "identifier": "ok", "frames": [], "popup": {"by": "id", "identifier": "notice"}},
                {"call": "click_element", "by": "id", "identifier": "close", "frames": [], "popup": None},
            ],
        })
        code = made["code"]
        self.assertIn("def process():", code)
        self.assertIn("if __name__ == '__main__':\n    process()", code)
        self.assertLess(code.index("focus_frame"), code.index("click_element(By.ID, 'search')"))
        self.assertLess(code.index("click_element(By.ID, 'search')"), code.index("release_frame"))
        self.assertLess(code.index("release_frame"), code.index("focus_popup"))
        self.assertLess(code.index("focus_popup"), code.index("click_element(By.ID, 'ok')"))
        self.assertLess(code.index("release_popup"), code.index("click_element(By.ID, 'close')"))

    def test_merged_header_cells_keep_prices_under_their_names(self):
        html = """
        <a href="/file.xls">엑셀저장</a>
        <table id="prices">
          <tr><td>일</td><td>유종</td><td>Dubai</td><td>Brent</td></tr>
          <tr><td colspan="2">09일</td><td>84.71</td><td>89.70</td></tr>
        </table>
        """
        found = screen({"phase": "open", "url": "https://agency.example/stat", "html": html})
        self.assertEqual(found["tables"][0]["headers"], ["일", "유종", "Dubai", "Brent"])
        self.assertEqual(found["tables"][0]["rows"][0], ["09일", "", "84.71", "89.70"])
        made = screen({"phase": "screen", "screen": found, "job": "prices", "save_path": "crawled_span", "period_mode": "current", "output": "csv"})
        calls = []

        class Response:
            content = html.encode()
            def raise_for_status(self):
                pass

        def fake(method, url, params=None, data=None, headers=None, timeout=None):
            calls.append(url)
            return Response()

        module = types.ModuleType("requests")
        module.request = fake
        previous = sys.modules.get("requests")
        origin = os.getcwd()
        folder = tempfile.TemporaryDirectory()
        try:
            sys.modules["requests"] = module
            os.chdir(folder.name)
            exec(made["code"], {"__name__": "__main__"})
            with open(os.path.join(folder.name, "crawled_span", "prices.csv"), encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        finally:
            os.chdir(origin)
            folder.cleanup()
            if previous is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = previous
        self.assertEqual(rows[0]["Dubai"], "84.71")
        self.assertEqual(rows[0]["Brent"], "89.70")
        self.assertEqual(rows[0]["일"], "09일")
        self.assertEqual(rows[0]["유종"], "")

    def test_option_id_value_and_key_become_a_codelist(self):
        html = """
        <form>
          <select name="item">
            <option id="dubai" value="A" data-key="oil">Dubai</option>
          </select>
        </form>
        """
        found = screen({"phase": "open", "url": "https://agency.example/stat", "html": html})
        row = found["codelist"]["item"][0]
        self.assertEqual(row["code"], "A")
        self.assertEqual(row["label"], "Dubai")
        self.assertEqual(row["id"], "dubai")
        self.assertEqual(row["value"], "A")
        self.assertEqual(row["key"], "oil")

    def test_local_page_is_rejected(self):
        with self.assertRaises(ValueError):
            screen({"phase": "open", "url": "http://localhost/admin"})


if __name__ == "__main__":
    unittest.main()
