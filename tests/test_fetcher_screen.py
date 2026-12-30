import ast
import csv
import http.client
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.fetcher_plan import plan
from engine.fetcher_screen import _view, screen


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
    def test_valid_click_prefers_id_then_visible_text_and_comments(self):
        from engine.fetcher_screen import _locator

        class Button:
            name = "button"

            def __init__(self, attrs, text):
                self.attrs, self.text = attrs, text

            def get(self, key):
                return self.attrs.get(key)

            def get_text(self, separator, strip=False):
                return self.text

        self.assertEqual(_locator(Button({"id": "search", "name": "old"}, "조회")),
                         {"by": "id", "identifier": "search"})
        self.assertEqual(_locator(Button({"name": "old"}, "AAA버튼")),
                         {"by": "xpath", "identifier": '//button[normalize-space()="AAA버튼"]'})
        with patch.dict(sys.modules, {"engine.nocode_codegen": types.SimpleNamespace(audit=lambda *_: None)}):
            made = plan({"phase": "valid", "url": "https://agency.example/stat", "actions": [
                {"call": "click_element", "by": "id", "identifier": "search", "text": "AAA버튼"},
            ]})
        self.assertIn("# AAA버튼 클릭 코드\n        common.click_element(By.ID, 'search')", made["code"])

    def test_optional_valid_code_uses_separate_selenium_file(self):
        from engine.fetcher_screen import _generate
        view = {
            "url": "https://stats.example/data",
            "tables": [{"selector": "#results"}],
            "submitted": {"url": "https://stats.example/data", "method": "GET", "fields": {}},
            "request": {"action": "https://stats.example/data", "method": "GET", "fields": []},
            "period": {}, "products": {},
        }
        normal = _generate({"screen": view, "job": "rates"})
        self.assertNotIn("valid_code", normal)
        made = _generate({"screen": view, "job": "rates", "generate_mode": "both"})
        self.assertEqual(made["code"], normal["code"])
        self.assertIn("from das_common import das_common", made["valid_code"])
        self.assertIn("#results", made["valid_code"])
        self.assertIn("VALID", made["valid_code"])
        self.assertEqual(made["valid_filename"], "검수_입수.py")
        self.assertEqual(made["valid_code"].count("def process():"), 1)
        self.assertNotIn("01시", made["valid_code"])
        valid_only = _generate({"screen": view, "job": "rates", "generate_mode": "valid"})
        self.assertEqual(valid_only["filename"], "검수_입수.py")
        self.assertEqual(valid_only["code"], made["valid_code"])
        self.assertNotIn("valid_code", valid_only)
        bad = dict(view, api={"url": "https://stats.example/api", "method": "GET", "params": {}})
        with self.assertRaisesRegex(ValueError, "조회 주소가 다릅니다"):
            _generate({"screen": bad, "job": "rates", "generate_mode": "both"})

    def test_closed_fetcher_dialog_does_not_override_native_display(self):
        style = Path(__file__).resolve().parents[1].joinpath("web/style.css").read_text(encoding="utf-8")
        rules = [line for line in style.splitlines() if line.startswith("#fetcherDialog{")]
        self.assertTrue(rules)
        self.assertTrue(all("display:" not in rule for rule in rules))
        self.assertIn("#fetcherDialog[open]{display:flex}", style)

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

        def fake(method, url, params=None, data=None, headers=None, timeout=None, **kwargs):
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
        self.assertIn("#   001: Dubai", made["code"])
        self.assertIn("#   A: 년", made["code"])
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

        sequence = list(html) if isinstance(html, (list, tuple)) else None

        class Response:
            def __init__(self, body):
                self.content = body if isinstance(body, bytes) else body.encode()

            def raise_for_status(self):
                pass

        def fake(method, url, params=None, data=None, headers=None, timeout=None, **kwargs):
            calls.append(dict(params or {}))
            body = sequence.pop(0) if sequence is not None else html
            return Response(body)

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

        def fake(method, url, params=None, data=None, headers=None, timeout=None, **kwargs):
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

    def test_excel_click_reports_by_id_and_position(self):
        import io
        import sys
        import zipfile
        from contextlib import chdir
        from unittest.mock import MagicMock

        html = """
        <h3>12대 분야 연도별</h3><button id="annual">엑셀 다운로드</button>
        <h3>분야별 세출예산</h3><button>엑셀 다운로드</button>
        <button>엑셀 업로드</button>"""
        view = screen({"phase": "open", "url": "https://agency.example/reports", "html": html})
        self.assertEqual(len(view["excel_buttons"]), 2)
        body = {"phase": "screen", "screen": view, "source_mode": "excel_click",
                "excel_clicks": [0, 1], "job": "budget", "save_path": "out"}
        made = screen(body)
        self.assertEqual(made["calls"], 2)
        module = MagicMock()
        common = module.das_common.return_value.__enter__.return_value
        first, second = MagicMock(), MagicMock()
        for element in (first, second):
            element.get_attribute.return_value = "엑셀 다운로드"
        common.driver.find_elements.side_effect = [[first], [first, second]]
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as book:
            book.writestr("[Content_Types].xml", "<Types/>")
            book.writestr("xl/workbook.xml", "<workbook/>")

        def save(folder, **kwargs):
            (Path(folder) / "same.xlsx").write_bytes(data.getvalue())
            return True

        common.wait_for_download_completion.side_effect = save
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.dict(sys.modules, {"das_common": module}):
            exec(made["code"], {"__name__": "__main__"})
            files = sorted(Path("out").glob("*.xlsx"))
            self.assertEqual([f.read_bytes() for f in files], [data.getvalue()] * 2)
            first.click.assert_called_once()
            second.click.assert_called_once()
            self.assertEqual(common.driver.find_elements.call_args_list[0].args, ("id", "annual"))

    def test_report_buttons_keep_each_selected_excel_query(self):
        import io
        import zipfile
        from contextlib import chdir
        import requests

        html = """
        <h3>12대 분야 연도별</h3><button onclick="download('/get?file=a.xlsx')">엑셀 다운로드</button>
        <h3>분야별 세출예산</h3><button onclick="download('/get?file=b.xlsx')">엑셀 다운로드</button>
        <a href="/other.xlsx">다른 자료</a>"""
        view = screen({"phase": "open", "url": "https://agency.example/reports", "html": html})
        indices = [i for i, f in enumerate(view["downloads"]) if f["url"].endswith("/get")]
        self.assertEqual(len(indices), 2)
        body = {"phase": "screen", "screen": view, "source_mode": "workbook",
                "workbooks": indices + indices, "job": "budget", "save_path": "out"}
        made = screen(body)
        self.assertEqual(made["calls"], 2)
        responses = []
        for name in ("a", "b"):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as book:
                book.writestr("[Content_Types].xml", "<Types/>")
                book.writestr("xl/workbook.xml", f"<workbook>{name}</workbook>")
            response = requests.Response()
            response.status_code = 200
            response._content = data.getvalue()
            response._content_consumed = True
            responses.append(response)
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch("requests.request", side_effect=responses) as req:
            exec(made["code"], {"__name__": "__main__"})
            self.assertEqual([call.kwargs["params"]["file"] for call in req.call_args_list], ["a.xlsx", "b.xlsx"])
            files = sorted(Path("out").glob("*.xlsx"))
            self.assertEqual([f.read_bytes() for f in files], [r.content for r in responses])
            self.assertIn("12대_분야_연도별", files[0].name)
            self.assertIn("분야별_세출예산", files[1].name)
        with self.assertRaises(ValueError):
            screen({**body, "workbooks": []})

    def test_attachment_menu_lists_distinct_files_and_keeps_valid_workbook(self):
        import io
        import zipfile
        from contextlib import chdir
        import requests

        html = '<a href="/excellence">Centers of Excellence</a>' + "".join(
            f'<li>인구 {i} <a href="/data/{i}.xlsx">다운로드</a></li>' for i in range(11))
        html += '<a href="/data/0.xlsx#again">Excel</a><a href="https://else.example/x.xlsx">Excel</a>'
        view = screen({"phase": "open", "url": "https://agency.example/list", "html": html})
        self.assertEqual(len(view["downloads"]), 11)
        self.assertIn("인구 10", view["downloads"][10]["label"])
        made = screen({"phase": "screen", "screen": view, "source_mode": "workbook",
                       "download": 10, "job": "population", "save_path": "out"})
        self.assertEqual(made["csv_name"], "population.xlsx")
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as book:
            book.writestr("[Content_Types].xml", "<Types/>")
            book.writestr("xl/workbook.xml", "<workbook/>")
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            for content in [data.getvalue(), b"<html>error</html>"]:
                response = requests.Response()
                response.status_code = 200
                response._content = content
                response._content_consumed = True
                with patch("requests.request", return_value=response) as request:
                    if content.startswith(b"<"):
                        with self.assertRaises(zipfile.BadZipFile):
                            exec(made["code"], {"__name__": "__main__"})
                    else:
                        exec(made["code"], {"__name__": "__main__"})
                    self.assertEqual(request.call_args.args[1], "https://agency.example/data/10.xlsx")
                    self.assertFalse(request.call_args.kwargs["allow_redirects"])
                self.assertEqual(list(Path("out").iterdir()), [Path("out/population.xlsx")])
                self.assertEqual(Path("out/population.xlsx").read_bytes(), data.getvalue())

    def test_public_menu_download_with_csv_preamble_and_year_files(self):
        opened = screen({"phase": "open", "url": "https://agency.example/home",
                         "html": '<main><a href="/data">Data Downloads</a></main>'})
        menu = opened["menus"][0]
        self.assertEqual((menu["method"], menu["action"]), ("GET", "https://agency.example/data"))
        view = screen({"phase": "open", "url": menu["action"],
                       "html": '<a href="/a.csv">CSV A</a><a href="/b.csv">CSV B</a>'})
        made = screen({"phase": "screen", "screen": view, "download": 1, "job": "sample",
                       "save_mode": "year", "save_path": "crawled"})
        self.assertIn("/b.csv", made["code"])
        self.assertEqual([n.name for n in ast.walk(ast.parse(made["code"])) if isinstance(n, ast.FunctionDef)], ["process"])
        self._run(made["code"], 'Report title\nYear,Value\n2023,1.250\n2024,"2\n3"\n')
        for year, value in (("2023", "1.250"), ("2024", "2\n3")):
            path = Path(self.folder) / "crawled" / f"sample_{year}.csv"
            with path.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(list(csv.DictReader(handle)), [{"Year":year,"Value":value}])

    def test_explicit_file_mode_preserves_repeated_parameters_and_delimited_fields(self):
        html = """
        <a href="/export?item=A&amp;item=B" download="prices.tsv">Download</a>
        <table id="prices"><tr><th>Price</th></tr><tr><td>1</td></tr></table>
        """
        view = screen({"phase": "open", "url": "https://agency.example/prices", "html": html})
        view["api"] = {"url": "https://agency.example/api", "method": "GET", "params": {}}
        for separator in (";", "\t"):
            with self.subTest(separator=separator):
                made = screen({"phase": "screen", "screen": view, "source_mode": "file",
                               "selector": "#prices", "save_path": "crawled"})
                self.assertEqual(made["kind"], "file")
                data = f'Date{separator}Price{separator}Label\n2025-01-02{separator}1,25{separator}"A, B"\n'
                self.assertEqual(self._run(made["code"], data), [{"item": ["A", "B"]}])
                with Path(self.folder, "crawled", "sample.csv").open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual(list(csv.DictReader(handle)),
                                     [{"Date": "2025-01-02", "Price": "1,25", "Label": "A, B"}])

    def test_explicit_html_table_fails_if_a_different_table_replaces_it(self):
        template = '<table id="{name}"><tr><th>Price</th></tr><tr><td>1</td></tr></table>'
        view = screen({"phase": "open", "url": "https://agency.example/prices",
                       "html": template.format(name="wanted")})
        made = screen({"phase": "screen", "screen": view, "source_mode": "html",
                       "selector": "#wanted", "save_path": "crawled"})
        with self.assertRaisesRegex(ValueError, "선택한 표"):
            self._run(made["code"], template.format(name="unrelated"))
        self.assertFalse(Path(self.folder, "crawled", "sample.csv").exists())

    def test_csv_preserves_extra_measurements_and_quoted_spaces(self):
        for media in ("text/csv", ""):
            with self.subTest(media=media):
                view = {"url": "https://agency.example/", "api": {
                    "url": "https://agency.example/rates", "media": media}}
                made = screen({"phase": "screen", "screen": view, "save_path": "crawled"})
                self._run(made["code"], 'Date,Rate\n2025,4.250,0.15\n2026,3.500," 0.10 "')
                with Path(self.folder, "crawled", "sample.csv").open(encoding="utf-8-sig", newline="") as handle:
                    self.assertEqual(list(csv.reader(handle)), [
                        ["Date", "Rate", "col3"], ["2025", "4.250", "0.15"], ["2026", "3.500", " 0.10 "],
                    ])

    def test_paging_cannot_switch_to_unpaged_rows_midway(self):
        view = {"url": "https://agency.example/", "api": {"url": "https://agency.example/data"}}
        made = screen({"phase": "screen", "screen": view, "save_path": "crawled"})
        with self.assertRaisesRegex(ValueError, "페이지 정보"):
            self._run(made["code"], [
                '[{"page":1,"pages":2,"total":3},[{"rate":"4.25"}]]',
                '[{"error":"temporarily unavailable"}]',
            ])
        self.assertFalse(Path(self.folder, "crawled", "sample.csv").exists())

    def test_html_next_pages_merge_overlapping_rows(self):
        def table(values, link=""):
            rows = "".join(f"<tr><td>{value}</td></tr>" for value in values)
            return f'<table id="rates"><tr><th>Rate</th></tr>{rows}</table>{link}'

        first = table(["1.20", "2.30"], '<a rel="next" href="?page=2">다음</a>')
        second = table(["2.30", "3.40"], '<div class="paging"><a href="?page=3">3</a></div>')
        view = screen({"phase": "open", "html": first, "url": "https://agency.example/prices?item=A"})
        made = screen({"phase": "screen", "screen": view, "selector": "#rates", "save_path": "crawled"})
        calls = self._run(made["code"], [first, second, table(["3.40", "4.50"])])
        self.assertEqual(len(calls), 3)
        with Path(self.folder, "crawled", "sample.csv").open(encoding="utf-8-sig") as handle:
            self.assertEqual(list(csv.reader(handle)), [["Rate"], ["1.20"], ["2.30"], ["3.40"], ["4.50"]])
        with self.assertRaisesRegex(ValueError, "페이지 반복"):
            self._run(made["code"], [first, first])
        with self.assertRaisesRegex(ValueError, "출처"):
            self._run(made["code"], first.replace("?page=2", "http://127.0.0.1/private"))

    def test_raw_json_stream_keeps_bytes_and_protects_previous_file(self):
        from contextlib import chdir
        from unittest.mock import MagicMock

        view = {"url": "https://agency.example/", "api": {"url": "https://agency.example/data",
                "params": {"ym": "202503", "item": "loan", "option": "fixed"}}}
        made = screen({"phase": "screen", "screen": view, "output": "json", "save_path": "crawled"})
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 200
        blob = b'{"nested":{"rate":4.250},"pad":"' + b"x" * 1500000 + b'"}'
        response.iter_content.return_value = [blob[:10000], blob[10000:]]
        with tempfile.TemporaryDirectory() as folder, chdir(folder), patch("requests.request", return_value=response) as request:
            exec(made["code"], {"__name__": "__main__"})
            self.assertTrue(request.call_args.kwargs["stream"])
            path = Path("crawled/202503_loan_fixed.json")
            self.assertEqual(path.read_bytes(), blob)
            for error in (b'{"statusCode":500}', b'{"malformed":}', b'{"success":false}', b'{"error":"unavailable"}'):
                response.iter_content.return_value = [error]
                with self.assertRaises(ValueError):
                    exec(made["code"], {"__name__":"__main__"})  # noqa: S102 - local fixture
                self.assertEqual(path.read_bytes(),blob)
            response.iter_content.return_value = [b"<html>error</html>"]
            with self.assertRaisesRegex(ValueError, "JSON"):
                exec(made["code"], {"__name__": "__main__"})
            self.assertEqual(path.read_bytes(), blob)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_csv_title_rows_with_trailing_commas_keep_the_numeric_header(self):
        view = screen({"phase": "open", "url": "https://agency.example/food", "html": '<a href="/food.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "food", "save_path": "crawled", "period_mode": "current"})
        body = (
            "FAO Food Price Index,,,,,\n"
            "2014-2016=100,,,,,\n"
            "Date,Food Price Index,Meat,Dairy,,\n"
            ",,,,,\n"
            "1990-01,64.4,74.3,53.5,,\n"
            "2026-11,132.0,124.8,119.7,,\n"
        )
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "food.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0]), ["Date", "Food Price Index", "Meat", "Dairy"])
        self.assertEqual(rows[0]["Food Price Index"], "64.4")
        self.assertEqual((rows[1]["Date"], rows[1]["Dairy"]), ("2026-11", "119.7"))

    def test_dated_block_skips_a_key_value_preamble(self):
        view = screen({"phase": "open", "url": "https://agency.example/cpi", "html": '<a href="/cpi.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        body = (
            '"Title","CPI annual rate"\n'
            '"Unit","%"\n'
            '"Important notes",\n'
            '"1989","5.2"\n'
            '"1990","7.0"\n'
            '"1991","7.5"\n'
            '"1992","4.2"\n'
        )
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["period"], row["value"]) for row in rows],
                         [("1989", "5.2"), ("1990", "7.0"), ("1991", "7.5"), ("1992", "4.2")])

    def test_sdmx_month_code_stays_in_the_dated_block(self):
        view = screen({"phase": "open", "url": "https://agency.example/prices", "html": '<a href="/prices.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "prices", "save_path": "crawled", "period_mode": "current"})
        body = "Commodity prices\n1960M01,1.63\n1960M02,1.64\n1960M03,1.65\n"
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "prices.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["period"], row["value"]) for row in rows],
                         [("1960M01", "1.63"), ("1960M02", "1.64"), ("1960M03", "1.65")])

    def test_dated_block_keeps_the_series_header_above_it(self):
        view = screen({"phase": "open", "url": "https://agency.example/rates", "html": '<a href="/rates.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "rates", "save_path": "crawled", "period_mode": "current"})
        body = (
            "Money market rates\n"
            "Title,Cash Rate\n"
            "Frequency,Monthly\n"
            "Series ID,FIRMMCRT\n"
            "31/01/2024,4.35\n"
            "29/02/2024,4.35\n"
            "31/03/2024,4.35\n"
        )
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "rates.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0]), ["Series ID", "FIRMMCRT"])
        self.assertEqual(rows[0]["FIRMMCRT"], "4.35")
        self.assertEqual(rows[-1]["Series ID"], "31/03/2024")

    def test_blank_value_inside_a_dated_run_stays_in_the_series(self):
        view = screen({"phase": "open", "url": "https://agency.example/rates", "html": '<a href="/rates.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "snb", "save_path": "crawled", "period_mode": "current"})
        body = (
            '"CubeId";"snboffzisa"\n'
            '"Date";"D0";"Value"\n'
            '"2000-01";"LZ";\n'
            '"2000-01";"UG";"1.25"\n'
            '"2000-02";"LZ";\n'
            '"2000-02";"UG";"1.75"\n'
            '"2000-03";"UG";"2.00"\n'
        )
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "snb.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Date"], row["D0"], row["Value"]) for row in rows], [
            ("2000-01", "LZ", ""),
            ("2000-01", "UG", "1.25"),
            ("2000-02", "LZ", ""),
            ("2000-02", "UG", "1.75"),
            ("2000-03", "UG", "2.00"),
        ])

    def test_html_only_table_with_grouped_headers_and_footnotes(self):
        html = """
        <div><table><tr><td>other</td></tr></table></div>
        <article><table>
          <thead><tr><th rowspan="2">Item</th><th colspan="2">Prices</th></tr>
          <tr><th>Jan</th><th>Feb</th></tr></thead>
          <tbody><tr><th>Oil</th><td>1.25</td><td>9.30</td></tr></tbody>
          <tfoot><tr><td colspan="3">Footnotes</td></tr></tfoot>
        </table></article>
        """
        view = screen({"phase": "open", "url": "https://agency.example/board", "html": html})
        table = view["tables"][0]
        self.assertIn("article:nth-of-type(1)", table["selector"])
        self.assertEqual(table["headers"], ["Item", "Prices / Jan", "Prices / Feb"])
        made = screen({"phase":"screen", "screen":view, "selector":table["selector"],
                       "job":"table_data", "save_path":"crawled"})
        self._run(made["code"], html)
        with (Path(self.folder) / "crawled/table_data.csv").open(encoding="utf-8-sig") as handle:
            self.assertEqual(list(csv.DictReader(handle)),
                             [{"Item":"Oil", "Prices / Jan":"1.25", "Prices / Feb":"9.30"}])

    def test_standard_get_form_repeats_checkboxes_and_omits_disabled_fields(self):
        html = """
        <form action="/data">
          <label><input type="checkbox" name="series" value="a" id="sa" checked>Oil</label>
          <label><input type="checkbox" name="series" value="b" id="sb" checked>Gas</label>
          <input name="omit" disabled value="secret1">
        </form>
        """
        view = screen({"phase":"open","url":"https://agency.example/","html":html})
        self.assertEqual(view["request"]["method"], "GET")
        made = screen({"phase":"screen","screen":view,"products":["a","b"],"save_path":"crawled"})
        self.assertIn("#   b: Gas    id=sb value=b key=series", made["code"])
        self.assertNotIn("omit", made["code"])
        self.assertEqual(self._run(made["code"], "Date,Price\n2024-01-01,1.2"), [{"series":["a","b"]}])
        made = screen({"phase":"screen","screen":view,"products":["a","b"],"save_mode":"item","save_path":"crawled"})
        self.assertEqual(self._run(made["code"], "Date,Price\n2024-01-01,1.2"), [{"series":["a"]},{"series":["b"]}])
        self.assertEqual(sorted(x.name for x in (Path(self.folder) / "crawled").glob("*.csv")), ["sample_a.csv", "sample_b.csv"])

    def test_internal_networks_and_forged_secret_fields_rejected(self):
        for value in ("https://10.0.0.1", "http://192.168.10.1", "http://[fd00::1]", "https://service.internal"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    screen({"phase":"open", "url":value, "html":"<p>fixture</p>"})
                with self.assertRaises(ValueError):
                    plan({"request": value})
        with self.assertRaisesRegex(ValueError, "조회 항목"):
            screen({"phase":"screen","screen":{"downloads":[
                {"url":"https://agency.example/data.csv", "params":{"token":"hidden"}}
            ]}})

    def test_f12_form_request_keeps_repeated_parameters(self):
        found = plan({
            "request": "curl 'https://agency.example/api?kind=A&kind=B' "
                       "-H 'Content-Type: application/x-www-form-urlencoded' -d 'year=2024'",
            "sample": '[{"price":1}]',
        })
        self.assertEqual(found["body_kind"], "form")
        made = plan({"phase":"generate", "job":"sample", **found})
        self.assertIn("QUERY = {'kind': ['A', 'B']}", made["code"])
        self.assertIn("data=body or None", made["code"])
        self.assertIn("allow_redirects=False", made["code"])

    def test_online_worker_blocks_resolved_private_addresses(self):
        import socket
        from types import SimpleNamespace
        from engine.fetcher_online import public_connect

        for address in ("127.0.0.1", "192.168.1.10", "169.254.169.254"):
            with self.assertRaises(PermissionError):
                public_connect("socket.connect", (SimpleNamespace(family=socket.AF_INET), (address, 443)))
        public_connect("socket.connect", (SimpleNamespace(family=socket.AF_INET), ("8.8.8.8", 443)))

    def test_same_value_checks_become_named_items(self):
        html = """
        <form method="post" action="/price">
          <input type="radio" name="TERM" id="day" value="D" checked><label for="day">일간</label>
          <input type="radio" name="TERM" id="month" value="M"><label for="month">월간</label>
          <label for="m1">월</label><select name="STA_M" id="m1"><option value="01">1</option><option value="12">12</option></select>
          <input type="checkbox" name="OIL_A" id="a" value="Y" checked><label for="a">고급휘발유</label>
          <input type="checkbox" name="OIL_B" id="b" value="Y" checked><label for="b">보통휘발유</label>
          <input type="checkbox" name="OIL_C" id="c" value="Y"><label for="c">보일러등유</label>
        </form>
        <table><tr><th>구분</th><th>고급휘발유</th></tr><tr><td>오늘</td><td>10</td></tr></table>
        """
        found = screen({"phase": "open", "url": "https://agency.example/price", "html": html})
        self.assertEqual([item["code"] for item in found["codelist"]["ITEM"]], ["OIL_A", "OIL_B", "OIL_C"])
        self.assertNotIn("STA_M", found["codelist"])
        made = screen({"phase": "screen", "screen": found, "job": "prices", "save_path": "crawled_flag", "units": ["D"], "period_mode": "current", "products": ["OIL_A", "OIL_B"]})
        self.assertIn("#   OIL_A: 고급휘발유", made["code"])
        self.assertIn("'OIL_A': 'Y'", made["code"])
        self.assertIn("'OIL_B': 'Y'", made["code"])
        self.assertNotIn("OIL_C", made["code"].split("JOBS", 1)[-1])
        self.assertNotIn("# STA_M", made["code"])
        self._run(made["code"], html)

    def test_external_file_link_does_not_replace_the_page_table(self):
        html = """
        <a href="https://other.example/data.xlsx">excel</a>
        <form action="/search"><input name="q" value=""></form>
        <table id="main"><tr><th>나라</th><th>인구</th></tr><tr><td>한국</td><td>5</td></tr></table>
        """
        found = screen({"phase": "open", "url": "https://stats.example/pop", "html": html})
        self.assertEqual(found["downloads"], [])
        made = screen({"phase": "screen", "screen": found, "job": "pop", "save_path": "crawled_page", "period_mode": "current"})
        self.assertIn("https://stats.example/pop", made["code"])
        self.assertNotIn("other.example", made["code"])
        self._run(made["code"], html)
        with open(os.path.join(self.folder, "crawled_page", "pop.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["나라"], "한국")

    def test_wrapped_json_uses_the_inner_record_list(self):
        body = '[{"page": 1}, [{"country": {"id": "KR", "value": "Korea"}, "date": "2020", "value": "100"}]]'
        found = screen({"phase": "open", "url": "https://api.example/data?format=json", "html": body})
        made = screen({"phase": "screen", "screen": found, "job": "pop", "save_path": "crawled_json", "period_mode": "current"})
        self.assertIn("https://api.example/data?format=json", made["code"])
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled_json", "pop.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["date"], "2020")
        self.assertEqual(rows[0]["value"], "100")
        self.assertEqual(rows[0]["country"], "Korea")

    def test_period_keyed_json_becomes_one_row_per_year(self):
        body = '{"values":{"PCPIPCH":{"KOR":{"1980":28.7,"2025":2.1,"2031":2},"USA":{"1980":13.5,"2024":3,"2025":2.4}}}}'
        found = screen({"phase": "open", "url": "https://api.example/inflation?format=json", "html": body})
        made = screen({"phase": "screen", "screen": found, "job": "inflation", "save_path": "crawled_json", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled_json", "inflation.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        korea = [(row["period"], row["value"]) for row in rows if row["series3"] == "KOR"]
        self.assertEqual(korea, [("1980", "28.7"), ("2025", "2.1"), ("2031", "2")])
        self.assertEqual([row["value"] for row in rows if row["series3"] == "USA" and row["period"] == "1980"], ["13.5"])

    def test_server_error_is_not_a_csv_record(self):
        body = '{"rows":[{"year":2025,"value":1}]}'
        found = screen({"phase":"open", "url":"https://api.example/rates?format=json", "html":body})
        code = screen({"phase":"screen", "screen":found, "period_mode":"current"})["code"]
        for error in ('{"statusCode":500}', '{"success":false,"rows":[{"value":1}]}'):
            with self.assertRaisesRegex(ValueError, "JSON 서버 오류"):
                self._run(code, error)

    def test_json_rate_keeps_the_source_decimal_text(self):
        body = '{"currencyRatesList":[{"currency":{"isoCode":"USD","name":"US dollars"},"date":"2010-01-04T00:00:00","rate":517.170000}]}'
        found = screen({"phase": "open", "url": "https://api.example/rates?format=json", "html": body})
        made = screen({"phase": "screen", "screen": found, "job": "rates", "save_path": "crawled_json", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled_json", "rates.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["date"], "2010-01-04T00:00:00")
        self.assertEqual(rows[0]["rate"], "517.170000")

    def test_nested_json_without_periods_still_needs_a_path(self):
        body = '{"meta":{"note":{"text":"x"}},"other":{"a":1}}'
        found = screen({"phase": "open", "url": "https://api.example/nested?format=json", "html": body})
        made = screen({"phase": "screen", "screen": found, "job": "nested", "save_path": "crawled_json", "period_mode": "current"})
        with self.assertRaises(ValueError):
            self._run(made["code"], body)

    def test_vertical_merge_does_not_repeat_the_footnote(self):
        import openpyxl
        from io import BytesIO

        book = openpyxl.Workbook()
        sheet = book.active
        sheet["A1"] = "Division"
        sheet["B1"] = "Index"
        sheet["A2"] = "Total"
        sheet["B2"] = 102.4
        sheet["A3"] = "1) Recalculated from January 2026."
        sheet.merge_cells("A3:A4")
        blob = BytesIO()
        book.save(blob)
        found = screen({"phase": "open", "url": "https://stats.example/cpi", "html": '<a href="/cpi.xlsx">excel</a>'})
        made = screen({"phase": "screen", "screen": found, "job": "cpi_merge", "save_path": "crawled_merge", "period_mode": "current"})
        self.assertNotIn("read_only=True", made["code"])
        self._run(made["code"], blob.getvalue())
        with open(os.path.join(self.folder, "crawled_merge", "cpi_merge.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        notes = [row[0] for row in rows if row and row[0].startswith("1) Recalculated")]
        self.assertEqual(notes, ["1) Recalculated from January 2026."])
        self.assertIn("102.4", [cell for row in rows for cell in row])

    def test_workbook_uses_the_largest_sheet_below_its_title(self):
        import openpyxl
        from io import BytesIO

        book = openpyxl.Workbook()
        cover = book.active
        cover.title = "Contents"
        cover["A1"] = "Workbook Contents"
        data = book.create_sheet("Data")
        data["A1"] = "Back to Contents"
        data["B1"] = "Europe Brent"
        data["A2"] = "Date"
        data["B2"] = "Price"
        data["A3"] = "1987-05-15"
        data["B3"] = "18.58"
        blob = BytesIO()
        book.save(blob)
        found = screen({"phase": "open", "url": "https://stats.example/brent", "html": '<a href="/brent.xlsx">excel</a>'})
        made = screen({"phase": "screen", "screen": found, "job": "brent", "save_path": "crawled_xls", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self._run(made["code"], blob.getvalue())
        with open(os.path.join(self.folder, "crawled_xls", "brent.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        flat = [cell for row in rows for cell in row]
        self.assertIn("1987-05-15", flat)
        self.assertIn("18.58", flat)

    def test_workbook_without_a_date_header_uses_the_largest_price_sheet(self):
        import openpyxl
        from io import BytesIO

        book = openpyxl.Workbook()
        cover = book.active
        cover.title = "Cover"
        cover["A1"] = "World Bank Commodity Price Data"
        prices = book.create_sheet("Monthly Prices")
        prices["A1"] = "World Bank Commodity Price Data"
        prices["A5"] = ""
        prices["B5"] = "Crude oil, Brent"
        prices["B6"] = "($/bbl)"
        prices["A7"] = "1960M01"
        prices["B7"] = 1.63
        prices["A8"] = "1960M02"
        prices["B8"] = 1.64
        prices["A9"] = "1960M03"
        prices["B9"] = 1.65
        notes = book.create_sheet("Notes")
        notes["A1"] = "Updated on January 03, 2025"
        blob = BytesIO()
        book.save(blob)
        found = screen({"phase": "open", "url": "https://stats.example/pink", "html": '<a href="/pink.xlsx">excel</a>'})
        made = screen({"phase": "screen", "screen": found, "job": "pink", "save_path": "crawled_xls", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self._run(made["code"], blob.getvalue())
        with open(os.path.join(self.folder, "crawled_xls", "pink.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        flat = [cell for row in rows for cell in row]
        self.assertIn("1960M01", flat)
        self.assertIn("1.63", flat)
        self.assertIn("1960M03", flat)

    def test_long_query_url_is_opened_from_html(self):
        url = "https://stats.example/view?" + "&".join(f"k{i}={i}" for i in range(80))
        self.assertGreater(len(url), 500)
        found = screen({"phase": "open", "url": url, "html": "<table><tr><th>값</th></tr><tr><td>1</td></tr></table>"})
        self.assertEqual(found["url"], url)

    def test_screen_confirms_advertised_api_before_file_and_table(self):
        url = "https://agency.example/page"
        endpoint = "https://agency.example/data?series=A&series=B"
        html = """
        <link rel="alternate" type="application/json" href="/data?series=A&amp;series=B">
        <a href="/export.csv">CSV</a>
        <table><tr><th>Value</th></tr><tr><td>8</td></tr></table>
        """
        with patch("engine.fetcher_screen._fetch", side_effect=[
            (html, url, "text/html", False),
            ("", endpoint, "application/json", False),
        ]) as fetch:
            view = screen({"phase": "open", "url": url})
        fetch.assert_called_with(endpoint, "GET", None)
        made = screen({"phase": "screen", "screen": view, "save_path": "crawled"})
        self.assertEqual(made["kind"], "api")
        self.assertEqual(self._run(made["code"], '{"records":[{"price":{"v":"12.30"}}]}'),
                         [{"series": ["A", "B"]}])
        result = Path(self.folder, "crawled", "sample.csv")
        with result.open(encoding="utf-8-sig", newline="") as handle:
            self.assertEqual(list(csv.DictReader(handle)), [{"price": "12.30"}])

        with patch("engine.fetcher_screen._fetch", side_effect=[
            (html, url, "text/html", False),
            ("<html>not data</html>", endpoint, "text/html", False),
        ]):
            view = screen({"phase": "open", "url": url})
        self.assertEqual(screen({"phase": "screen", "screen": view})["kind"], "file")

    def test_verified_api_precedes_download_and_table(self):
        html = '<a href="/export.csv">CSV</a><table><tr><th>Value</th></tr><tr><td>8</td></tr></table>'
        view = screen({"phase": "open", "url": "https://agency.example/page", "html": html})
        view["api"] = {"url": "https://agency.example/api", "method": "GET", "params": {"format": "csv"}}
        made = screen({"phase":"screen","screen":view,"save_path":"crawled"})
        self.assertEqual(made["kind"], "api")
        self.assertIn("https://agency.example/api", made["code"])
        made = screen({"phase":"screen","screen":view,"source_mode":"html","save_path":"crawled"})
        self.assertEqual(made["kind"], "html")
        self.assertIn("https://agency.example/page", made["code"])
        del view["api"]
        self.assertEqual(screen({"phase":"screen","screen":view})["kind"], "file")

    def test_all_options_and_confirmed_date_bounds_are_default(self):
        html = """
        <form action="/api">
          <label>Start date <input type="date" name="start" min="1980-01-01" value="2023-01-01"></label>
          <label>End date <input type="date" name="end" max="2024-12-31" value="2023-12-31"></label>
          <select name="series"><option value="A">Prices</option><option value="B">Quantities</option></select>
        </form>
        """
        view = screen({"phase":"open","url":"https://agency.example/","html":html})
        made = screen({"phase":"screen","screen":view,"save_path":"crawled"})
        self.assertEqual(made["calls"], 2)
        self.assertEqual(self._run(made["code"], "Date,Value\n2024-01-01,11"), [
            {"series":"A","start":"1980-01-01","end":"2024-12-31"},
            {"series":"B","start":"1980-01-01","end":"2024-12-31"},
        ])
        chosen = screen({"phase":"screen","screen":view,"period_mode":"current","products":["B"],"save_path":"crawled"})
        self.assertEqual(self._run(chosen["code"], "Date,Value\n2023-01-01,11"),
                         [{"series":"B","start":"2023-01-01","end":"2023-12-31"}])

    def test_paged_json_is_not_silently_published_as_complete(self):
        view = {"url":"https://agency.example/", "api":{"url":"https://agency.example/api"}}
        made = screen({"phase":"screen","screen":view,"save_path":"crawled"})
        with self.assertRaisesRegex(ValueError, "응답 페이지"):
            self._run(made["code"], '[{"page":1,"pages":2},[{"price":1}]]')

    def test_paged_json_follows_every_page_into_one_file(self):
        view = {"url":"https://agency.example/", "api":{"url":"https://agency.example/api", "params":{"format":"json","per_page":"1"}}}
        made = screen({"phase":"screen","screen":view,"save_path":"crawled","job":"prices"})
        calls = self._run(made["code"], [
            '[{"page":1,"pages":2,"total":2},[{"date":"2024","value":"1.5"}]]',
            '[{"page":2,"pages":2,"total":2},[{"date":"2023","value":"1.2"}]]',
        ])
        self.assertEqual(calls[0]["page"] if "page" in calls[0] else None, None)
        self.assertEqual(calls[1]["page"], "2")
        self.assertEqual(calls[1]["per_page"], "1")
        with open(os.path.join(self.folder, "crawled", "prices.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["date"], row["value"]) for row in rows], [("2024", "1.5"), ("2023", "1.2")])

    def test_zipped_csv_keeps_the_dated_table(self):
        import io
        import zipfile

        url = "https://agency.example/series/csv?lang=en"
        with patch("engine.fetcher_screen._fetch", return_value=("", url, "application/zip", False)):
            view = screen({"phase": "open", "url": url})
        self.assertEqual(view["downloads"][0]["media"], "application/zip")
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self.assertEqual(made["kind"], "file")
        self.assertEqual([node.name for node in ast.walk(ast.parse(made["code"])) if isinstance(node, ast.FunctionDef)], ["process"])
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr("characteristics.csv", "idBank;Last update\n001763852;15/01/2026\n" + ("note;padding\n" * 40))
            archive.writestr(
                "monthly_values.csv",
                '"Label";"CPI"\n"Period";""\n"1990-01";"68.09"\n"1990-02";"68.23"\n"1990-03";"68.40"\n',
            )
        self._run(made["code"], blob.getvalue())
        with Path(self.folder, "crawled", "cpi.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["period"], row["value"]) for row in rows], [
            ("1990-01", "68.09"), ("1990-02", "68.23"), ("1990-03", "68.40"),
        ])

    def test_zip_candidates_sample_prefix_and_break_ties_by_size(self):
        import io
        import zipfile

        url = "https://agency.example/market.zip"
        with patch("engine.fetcher_screen._fetch", return_value=("",url,"application/zip",False)):
            view = screen({"phase":"open","url":url})
        made = screen({"phase":"screen","screen":view,"job":"market","save_path":"crawled"})
        blob = io.BytesIO()
        with zipfile.ZipFile(blob,"w") as archive:
            archive.writestr("summary.csv", "Year,Rate\n2023,2\n")
            archive.writestr("observations.csv", "Year,Rate,Volume\n2023,2.01,850\n")
        self.assertIn("member.read(8000)",made["code"])
        self._run(made["code"],blob.getvalue())
        saved = Path(self.folder,"crawled","market.csv").read_text(encoding="utf-8-sig")
        self.assertIn("2023,2.01,850",saved)

    def test_zipped_csv_prefers_the_dated_observation_file(self):
        import io
        import zipfile

        url = "https://agency.example/bulk/cpi.zip"
        with patch("engine.fetcher_screen._fetch", return_value=("", url, "application/zip", False)):
            view = screen({"phase": "open", "url": url})
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled"})
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr(
                "All_Data.csv",
                "Area Code,Area,Item,Year,Value\n"
                "2,Afghanistan,Food index,2000,24.356\n"
                "2,Afghanistan,Food index,2001,29.945\n"
                "2,Afghanistan,Food index,2002,33.422\n",
            )
            archive.writestr(
                "ItemCodes.csv",
                "Item Code,Item\n23013,Food index\n23012,General index\n",
            )
        self._run(made["code"], blob.getvalue())
        with Path(self.folder, "crawled", "cpi.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ["Area Code", "Area", "Item", "Year", "Value"])
        self.assertEqual(rows[1], ["2", "Afghanistan", "Food index", "2000", "24.356"])
        self.assertEqual(len(rows), 4)

    def test_area_codes_do_not_cut_a_normalized_csv(self):
        view = screen({"phase": "open", "url": "https://agency.example/cpi", "html": '<a href="/cpi.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled"})
        body = (
            "Area Code,Area,Year,Value\n"
            "2,Afghanistan,2000,24.356\n"
            "3,Albania,2001,29.945\n"
            "4,Algeria,2002,33.422\n"
            "5,Andorra,2003,39.968\n"
            "5200,Americas,2000,54.461\n"
            "5200,Americas,2001,56.757\n"
            "5200,Americas,2002,57.394\n"
        )
        self._run(made["code"], body)
        with Path(self.folder, "crawled", "cpi.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ["Area Code", "Area", "Year", "Value"])
        self.assertEqual(rows[1], ["2", "Afghanistan", "2000", "24.356"])
        self.assertEqual(rows[-1], ["5200", "Americas", "2002", "57.394"])
        self.assertEqual(len(rows), 8)

    def test_bulk_download_title_is_a_sheet_button(self):
        from engine.fetcher_screen import _sheet_button
        html = '<button title="Bulk dataset download"><div class="icon"></div></button>'
        self.assertTrue(_sheet_button(html))
        self.assertTrue(_sheet_button('<button title="Export to CSV"></button>'))

    def test_seven_zip_csv_is_saved_from_the_download(self):
        import io
        import py7zr

        url = "https://stats.example/bulkdownload/prices"
        view = {
            "url": "https://stats.example/dataviewer/prices",
            "downloads": [{
                "label": "prices.csv.7z",
                "url": url,
                "method": "GET",
                "params": {},
                "media": "application/x-7z-compressed",
            }],
        }
        made = screen({"phase": "screen", "screen": view, "job": "prices", "save_path": "crawled"})
        self.assertIn("py7zr", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])
        blob = io.BytesIO()
        with py7zr.SevenZipFile(blob, "w") as archive:
            archive.writestr(
                "Quarter,Product,Index\n2005Q01,001,100\n2005Q02,001,106.8\n",
                "prices.csv",
            )
        self._run(made["code"], blob.getvalue())
        with Path(self.folder, "crawled", "prices.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ["Quarter", "Product", "Index"])
        self.assertEqual(rows[1], ["2005Q01", "001", "100"])
        self.assertEqual(len(rows), 3)

    def test_odata_filter_keeps_the_value_rows(self):
        url = "https://agency.example/data?$filter=Category%20eq%20%27TOTAL%27"
        body = '{"odata.metadata":"https://agency.example/$metadata","value":[{"Period":"1996MM01","CPI":68.03},{"Period":"2025JJ00","CPI":134.56}]}'
        with patch("engine.fetcher_screen._fetch", return_value=("", url, "application/json", False)):
            view = screen({"phase": "open", "url": url})
        self.assertEqual(view["api"]["params"]["$filter"], "Category eq 'TOTAL'")
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self.assertEqual(made["kind"], "api")
        self.assertIn("'$filter'", made["code"])
        self._run(made["code"], body)
        with Path(self.folder, "crawled", "cpi.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Period"], row["CPI"]) for row in rows], [("1996MM01", "68.03"), ("2025JJ00", "134.56")])

    def test_sdmx_csv_media_keeps_the_time_and_value_columns(self):
        url = "https://agency.example/hicp"
        body = (
            "DATAFLOW,LAST UPDATE,freq,TIME_PERIOD,OBS_VALUE\n"
            "ESTAT:PRC_HICP_MIDX(1.0),06/02/26 23:00:00,M,1996-01,70.97\n"
            "ESTAT:PRC_HICP_MIDX(1.0),06/02/26 23:00:00,M,1996-02,71.10\n"
            "ESTAT:PRC_HICP_MIDX(1.0),06/02/26 23:00:00,M,2026-10,128.40\n"
        )
        with patch("engine.fetcher_screen._fetch", return_value=(body, url, "application/vnd.sdmx.data+csv", False)):
            view = screen({"phase": "open", "url": url})
        self.assertEqual(view["api"]["media"], "application/vnd.sdmx.data+csv")
        made = screen({"phase": "screen", "screen": view, "job": "hicp", "save_path": "crawled", "period_mode": "current"})
        self.assertEqual(made["kind"], "api")
        self.assertLess(len(made["code"].splitlines()), 155)
        self._run(made["code"], body)
        with Path(self.folder, "crawled", "hicp.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["TIME_PERIOD"], row["OBS_VALUE"]) for row in rows], [
            ("1996-01", "70.97"), ("1996-02", "71.10"), ("2026-10", "128.40"),
        ])

    def test_preamble_semicolon_csv_keeps_the_rate_block(self):
        body = (
            '"CubeId";"rendoblid"\n'
            '"PublishingDate";"2025-09-01 14:29"\n'
            '\n'
            '"Date";"D0";"Value"\n'
            '"1988-01-01";"1J";"1.050"\n'
            '"1988-01-01";"2J";\n'
            '"2025-07-31";"A";"1.052"\n'
        )
        view = {"url": "https://stats.example/yields.csv", "downloads": [{
            "label": "금리", "url": "https://stats.example/yields.csv", "method": "GET", "params": {}, "media": "text/csv"}]}
        made = screen({"phase": "screen", "screen": view, "job": "yields", "save_path": "crawled", "period_mode": "current"})
        self.assertLess(len(made["code"].splitlines()), 155)
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "yields.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Date"], row["D0"], row["Value"]) for row in rows], [
            ("1988-01-01", "1J", "1.050"),
            ("1988-01-01", "2J", ""),
            ("2025-07-31", "A", "1.052"),
        ])

    def test_confirmed_finance_csv_is_short_and_comments_name_the_fields(self):
        html = """
        <form action="/download"><label>대출 종류<select name="series">
          <option value="A">주택담보대출</option><option value="B">자동차대출</option>
        </select></label></form>
        """
        view = screen({"phase": "open", "url": "https://agency.example/rates", "html": html})
        view["api"] = {"url": "https://agency.example/download", "media": "text/csv",
                       "params": {"series": "A"}}
        made = screen({"phase": "screen", "screen": view, "products": ["B"], "save_path": "crawled"})
        self.assertIn("#   series: 대출 종류", made["code"])
        self.assertIn("#   B: 자동차대출", made["code"])
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 160)
        self.assertEqual(self._run(made["code"], "date,rate\n2025-01-01,4.250"), [{"series": "B"}])
        with Path(self.folder, "crawled", "sample.csv").open(encoding="utf-8-sig", newline="") as handle:
            self.assertEqual(list(csv.DictReader(handle)), [{"date": "2025-01-01", "rate": "4.250", "ITEM": "B"}])

    def test_text_page_parameter_is_preserved_for_non_paginated_files(self):
        view = {"url": "https://agency.example/", "downloads": [
            {"url": "https://agency.example/export", "params": {"page": "prices", "start": "2024-01-01"}}
        ]}
        made = screen({"phase": "screen", "screen": view, "save_path": "crawled",
                       "fields": {"start": "2025-01-01", "unrelated": "ignored"}})
        self.assertEqual(self._run(made["code"], "Year,Value\n2025,1.25"),
                         [{"page": "prices", "start": "2025-01-01"}])

    def test_paged_json_rejects_a_partial_reported_total(self):
        view = {"url": "https://agency.example/", "api": {"url": "https://agency.example/api"}}
        made = screen({"phase": "screen", "screen": view, "save_path": "crawled"})
        with self.assertRaisesRegex(ValueError, "전체 건수"):
            self._run(made["code"], [
                '[{"page":1,"pages":2,"total":3},[{"price":"1.50"}]]',
                '[{"page":2,"pages":2,"total":3},[{"price":"1.25"}]]',
            ])
        self.assertFalse(Path(self.folder, "crawled", "sample.csv").exists())

    def test_paged_json_retries_once_with_the_full_page_size(self):
        view = {"url":"https://agency.example/", "api":{"url":"https://agency.example/api", "params":{"format":"json","per_page":"1"}}}
        made = screen({"phase":"screen","screen":view,"save_path":"crawled","job":"prices"})
        calls = self._run(made["code"], [
            '[{"page":1,"pages":2,"per_page":1,"total":2},[{"date":"2024","value":"1.5"}]]',
            '[{"page":1,"pages":1,"per_page":2,"total":2},[{"date":"2024","value":"1.5"},{"date":"2023","value":"1.2"}]]',
        ])
        self.assertEqual(calls[0]["per_page"], "1")
        self.assertNotIn("page", calls[1])
        self.assertEqual(calls[1]["per_page"], "2")
        with open(os.path.join(self.folder, "crawled", "prices.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["date"], row["value"]) for row in rows], [("2024", "1.5"), ("2023", "1.2")])

    def test_json_link_beats_the_workbook_and_numbers_beat_a_longer_note(self):
        html = """
        <a href="/prices.json?format=json">json</a>
        <a href="/prices.xlsx">excel</a>
        <table id="notes"><tr><th>안내</th></tr><tr><td>설명</td></tr><tr><td>주석</td></tr><tr><td>각주</td></tr></table>
        <table id="cpi"><tr><th>품목</th><th>지수</th></tr><tr><td>쌀</td><td>112.4</td></tr></table>
        """
        found = screen({"phase": "open", "url": "https://stats.example/cpi", "html": html})
        self.assertEqual(found["api"]["url"], "https://stats.example/prices.json")
        self.assertEqual(found["tables"][0]["selector"], "#cpi")
        made = screen({"phase": "screen", "screen": found, "job": "cpi", "save_path": "crawled_api"})
        self.assertEqual(made["kind"], "api")
        self.assertIn("https://stats.example/prices.json", made["code"])
        bare = html.replace('<a href="/prices.json?format=json">json</a>', "")
        filed = screen({"phase": "screen", "screen": screen({"phase": "open", "url": "https://stats.example/cpi", "html": bare}), "job": "cpi", "save_path": "crawled_num"})
        self.assertEqual(filed["kind"], "file")
        self._run(filed["code"], bare)
        with open(os.path.join(self.folder, "crawled_num", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["지수"], "112.4")

    def test_blank_markup_is_not_a_download(self):
        found = _view("   ", "https://stats.example/empty")
        self.assertIsNone(found["api"])
        self.assertEqual(found["downloads"], [])

    def test_empty_app_with_footer_link_reads_public_file(self):
        url = "https://bank.example/rates"
        shell = '<div id="app"></div><script src="app.js"></script><footer><a href="/terms">약관</a></footer>'
        rendered = '<a href="/rates.csv">예금 금리 CSV</a>'
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["downloads"][0]["url"], "https://bank.example/rates.csv")

    def test_blazor_shell_reads_the_rendered_menu_and_csv(self):
        url = "https://bank.example/statistics/"
        shell = '<html><body><!--Blazor:{}--><script src="/_framework/blazor.web.js"></script></body></html>'
        rendered = (
            '<a href="/statistics/official-exchange-rate/">Official exchange rate</a>'
            '<a href="/api/rate/csv?date=2026-12-18">CSV</a>'
        )

        def fake(target, method, fields, referer=None):
            if "/api/rate/csv" in target:
                return "date,rate\n2026-12-18,1.07\n", target, "text/csv", True
            return shell, url, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["menus"][0]["label"], "Official exchange rate")
        self.assertEqual(view["downloads"][0]["url"], "https://bank.example/api/rate/csv")
        self.assertEqual(view["downloads"][0]["params"]["date"], "2026-12-18")
        self.assertIn("브라우저에서 그린 화면", view["notes"][0])

    def test_script_query_lists_the_verified_csv(self):
        url = "https://stats.example/temas/inpc/"
        html = """
        <html lang="es"><body>
        <a href="/temas">Temas</a>
        <img id="btn_exportaCSV" src="/ico_CSV.png">
        <div data-json='{"ind":"Inflación-910406|Subyacente-910407","ag":"0|0","tematica":"3","pi":"2008","lang":"es"}'></div>
        <script src="/componentes/export.js"></script>
        </body></html>
        """
        script = (
            'var u=C_dominioBuscador+"app/indicadores/exportacion.aspx?cveser="+s'
            '+"&ag="+d+"&aamin="+r+"&aamax="+l+"&FileFormat=csv&tematica="+p+"&lang="+i;'
            '"0|0"===e.ag?d="00":0; l="9999";'
        )
        csv_text = "Periodos,Area,Indice\n2008/01,00,3.7\n2008/02,00,3.72\n2026/11,00,3.88\n"

        def fake(target, method, fields, referer=None):
            if target.endswith("/componentes/export.js"):
                return script, target, "application/javascript", False
            if "exportacion.aspx" in target:
                if "/temas/inpc/app/" in target:
                    return "<html>missing</html>", target, "text/html", False
                self.assertTrue(target.startswith("https://stats.example/app/indicadores/exportacion.aspx"))
                self.assertIn("cveser=910406%2C910407", target)
                self.assertIn("FileFormat=csv", target)
                self.assertIn("ag=00", target)
                return csv_text, target, "text/csv", True
            return html, url, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake):
            view = screen({"phase": "open", "url": url})
        self.assertEqual(view["downloads"][0]["params"]["FileFormat"], "csv")
        self.assertEqual(view["downloads"][0]["params"]["cveser"], "910406,910407")
        self.assertEqual(view["downloads"][0]["media"], "text/csv")

    def test_utf16_csv_keeps_the_original_decimal(self):
        view = screen({"phase": "open", "url": "https://agency.example/inpc", "html": '<a href="/inpc.csv">csv</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "inpc", "save_path": "crawled", "period_mode": "current"})
        body = "Periodos,Area,Indice\n2008/01,00,3.7\n2008/02,00,3.72\n2026/11,00,3.88\n".encode("utf-16")
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "inpc.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[-1]["Indice"], "3.88")
        self.assertEqual(rows[0]["Periodos"], "2008/01")

    def test_custom_element_shell_reads_the_rendered_menu(self):
        url = "https://stats.example/temas/inpc/"
        shell = """
        <html><body>
        <div id="rootEncabezado"></div>
        <menu-gen idm="137"></menu-gen>
        <script src="/componentes/sitio.js"></script>
        </body></html>
        """
        rendered = '<a href="/app/indicadores/?tm=0">Banco de Información Económica</a><a href="/inpc.csv">CSV</a>'

        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["menus"][0]["label"], "Banco de Información Económica")
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/inpc.csv")

    def test_data_view_menu_reads_the_script_loaded_page(self):
        url = "https://stats.example/"
        page = """
        <html><body>
        <a href="https://api.stats.example/">API</a>
        <a onclick="navpage(this);" data-view="Nivel3/Tema/3/5">Precios</a>
        <script src="/Scripts/single-page.js"></script>
        </body></html>
        """
        script = """
        function navpage(e) {
            var View = $(e).attr('data-view');
            $('#content').load("/" + View, function () {});
        }
        """

        def fake_fetch(target, method, fields, referer=None):
            if target.endswith("/Scripts/single-page.js"):
                return script, target, "application/javascript", False
            return page, url, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake_fetch):
            view = screen({"phase": "open", "url": url})
        labels = [item["label"] for item in view["menus"]]
        self.assertIn("Precios", labels)
        precios = next(item for item in view["menus"] if item["label"] == "Precios")
        self.assertEqual(precios["action"], "https://stats.example/Nivel3/Tema/3/5")

    def test_empty_labelledby_cards_read_the_rendered_topic(self):
        url = "https://stats.example/"
        shell = """
        <html><body>
        <a href="/help">Help</a>
        <a href="/temas/inpc/" aria-labelledby="titulo_3"></a>
        <h2><strong id="titulo_3"></strong></h2>
        <a href="/temas/empleo/" aria-labelledby="titulo_4"></a>
        <h2><strong id="titulo_4"></strong></h2>
        </body></html>
        """
        rendered = """
        <a href="/temas/">Temas</a>
        <a href="/temas/inpc/" aria-labelledby="titulo_3"></a>
        <h2><strong id="titulo_3">Inflación</strong></h2>
        <a href="/inpc.csv">CSV</a>
        """

        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        labels = [item["label"] for item in view["menus"]]
        self.assertIn("Inflación", labels)
        self.assertIn("Temas", labels)
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/inpc.csv")

    def test_app_root_shell_ignores_asset_paths_and_renders(self):
        url = "https://bank.example/en/statistics"
        shell = """
        <html><body>
        <noscript>Essa pagina depende do javascript para abrir, favor habilitar o javascript.</noscript>
        <app-root></app-root>
        <script>new Widget({rootPath: '/assets/vlibras'});</script>
        </body></html>
        """
        rendered = '<a href="/en/statistics/exchange">Exchange rates</a><a href="/en/statistics/rates.csv">CSV</a>'

        def fake(target, method, fields, referer=None):
            if target.rstrip("/").endswith("/assets/vlibras"):
                raise ValueError("화면을 불러오지 못했습니다.")
            return shell, url, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["url"], url)
        self.assertEqual(view["menus"][0]["label"], "Exchange rates")
        self.assertEqual(view["downloads"][0]["url"], "https://bank.example/en/statistics/rates.csv")

    def test_javascript_shell_reads_the_rendered_theme_menu(self):
        url = "https://stats.example/tr"
        shell = """
        <html><body><div id="root"></div>
        <noscript><h1>JavaScript Required</h1></noscript>
        <script>var endpoint="/collect"; xhr.open("POST", endpoint, true);</script>
        </body></html>
        """
        rendered = '<a href="/tr/statistical-themes">İstatistiksel Temalar</a>'
        pages = {
            url: (shell, url, "text/html", False),
            "https://stats.example/collect": ("posted", "https://stats.example/collect", "text/html", False),
        }

        with patch("engine.fetcher_screen._fetch", side_effect=lambda url, method, fields: pages[url]), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["url"], url)
        self.assertEqual(view["menus"][0]["label"], "İstatistiksel Temalar")

    def test_view_button_script_lists_the_latest_dated_xml(self):
        page = "https://bank.example/rates"
        html = """
        <h1>Indicative Exchange Rates</h1>
        <script>
        $(".view").click(function () {
          let subfolder = 'kurlar';
          let yilAy = moment(selectedDate).format('YYYYMM');
          let gunAyYil = moment(selectedDate).format('DDMMYYYY');
          let xml = '/' + subfolder + '/' + yilAy + '/' + gunAyYil + '.xml';
        });
        </script>
        """
        xml = "<Tarih_Date><Currency CurrencyCode='USD'><ForexBuying>42.1</ForexBuying></Currency></Tarih_Date>"
        from datetime import date
        stamp = date.today()
        expected = f"https://bank.example/kurlar/{stamp:%Y%m}/{stamp:%d%m%Y}.xml"

        def fake(url, method, fields, referer=None):
            if url == expected:
                return xml, url, "application/xml", False
            if url.endswith(".xml"):
                raise ValueError("없음")
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["url"], expected)
        self.assertEqual(view["downloads"][0]["label"], f"{stamp:%d%m%Y}.xml")

    def test_template_table_reads_the_script_json_api(self):
        page = "https://stats.example/prices"
        frame = "https://stats.example/board/prices"
        parent = f'<html><body><iframe src="{frame}"></iframe></body></html>'
        board = """
        <table>
          <tr><th>{{nameCol}}</th><th>{{valueCol}}</th></tr>
          <tr><td>{{row.name}}</td><td>{{row.value}}</td></tr>
        </table>
        """
        api = "https://stats.example/index/data/priceselected?last=1&format=json"

        def fake(url, method, fields, referer=None):
            if url == frame:
                return board, frame, "text/html", False
            return parent, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._capture_json", return_value=api) as capture:
            view = screen({"phase": "open", "url": page})
        capture.assert_called_once_with(frame)
        self.assertEqual(view["api"]["url"], "https://stats.example/index/data/priceselected")
        self.assertEqual(view["api"]["params"]["format"], "json")
        self.assertIn("공개 API", view["notes"][0])

    def test_single_nested_observation_keeps_the_index_value(self):
        body = ('{"month":[{"code":"120010","name":"Consumer Price Index - General",'
                '"date":[{"year":"2026","month":"11","percent":"-0.2",'
                '"currBase":{"baseDesc":"Average 2024","value":"105.0"}}]}]}')
        view = {"url": "https://stats.example/prices", "api": {
            "url": "https://stats.example/prices", "method": "GET", "params": {}, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["name"], "Consumer Price Index - General")
        self.assertEqual(rows[0]["currBase"], "105.0")
        self.assertEqual(rows[0]["percent"], "-0.2")
        self.assertEqual(rows[0]["year"], "2026")

    def test_visible_table_ignores_a_form_that_posts_elsewhere(self):
        html = """
        <html><body>
          <form method="post" action="/calculate">
            <select name="sourceCoinKey">
              <option value="ILS">Israeli shekel</option>
              <option value="USD">US Dollar</option>
            </select>
          </form>
          <table>
            <tr><th>Currency</th><th>Rate</th></tr>
            <tr><td>USD</td><td>3.3210</td></tr>
            <tr><td>EUR</td><td>3.5607</td></tr>
          </table>
        </body></html>
        """
        view = screen({"phase": "open", "url": "https://bank.example/exchange-rates/", "html": html})
        view["submitted"] = {"url": "https://bank.example/exchange-rates/", "method": "GET", "fields": {}}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self.assertEqual(made["kind"], "html")
        self.assertEqual(made["calls"], 1)
        self.assertIn("https://bank.example/exchange-rates/", made["code"])
        self.assertNotIn("/calculate", made["code"])
        self._run(made["code"], html)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[1], ["USD", "3.3210"])
        self.assertEqual(rows[2], ["EUR", "3.5607"])
        self.assertEqual(len(rows), 3)

    def test_selected_zip_is_kept_when_a_guide_table_is_visible(self):
        html = """
        <html><body>
          <form method="get" action="/click">
            <input type="text" name="q">
          </form>
          <table>
            <tr><th>Topic</th><th>Contact</th></tr>
            <tr><td>CPI</td><td>desk</td></tr>
            <tr><td>GDP</td><td>desk</td></tr>
          </table>
          <a href="/cpi.zip">Excel CPI</a>
        </body></html>
        """
        view = screen({"phase": "open", "url": "https://stats.example/cpi", "html": html})
        view["submitted"] = {"url": "https://stats.example/cpi", "method": "GET", "fields": {}}
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "cpi", "save_path": "crawled"})
        self.assertEqual(made["kind"], "file")
        self.assertIn("https://stats.example/cpi.zip", made["code"])
        self.assertNotIn("/click", made["code"])

    def test_page_with_menus_does_not_start_the_browser(self):
        url = "https://bank.example/statistics/"
        html = '<a href="/rates">Exchange rates</a>'
        with patch("engine.fetcher_screen._fetch", return_value=(html, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html") as render:
            view = screen({"phase": "open", "url": url})
        render.assert_not_called()
        self.assertEqual(view["menus"][0]["label"], "Exchange rates")

    def test_firewall_block_page_is_not_a_data_table(self):
        html = """
        <h2>The request / response that are contrary to the Web firewall security policies have been blocked.</h2>
        <table>
          <tr><td>Detect time</td><td>2026-12-19 14:42:29</td></tr>
          <tr><td>Detect client IP</td><td>3.41.220.66</td></tr>
          <tr><td>Detect URL</td><td>https://www.example/</td></tr>
        </table>
        """
        with self.assertRaisesRegex(ValueError, "웹 방화벽"):
            screen({"phase": "open", "url": "https://www.example/", "html": html})

    def test_error_notice_with_http_success_is_not_a_disclosure(self):
        url = "https://agency.example/rates"
        notice = "<b>접속하신 페이지에서 오류가 발생했습니다.</b><br>잠시 후에 다시 시도해주십시오."
        with patch("engine.fetcher_screen._fetch", return_value=(notice, url, "text/html", False)), patch(
                "engine.fetcher_screen._das_html", return_value=None):
            with self.assertRaisesRegex(ValueError, "기관이 오류 안내"):
                screen({"phase": "open", "url": url})

    def test_two_column_date_csv_uses_short_checked_reader(self):
        url = "https://agency.example/rates.csv?id=R"
        data = "day,rate\r\n2025-01-01,4.250\r\n2025-02-01,\r\n"
        with patch("engine.fetcher_screen._fetch", return_value=(data, url, "text/csv", False)):
            view = screen({"phase": "open", "url": url})
        made = screen({"phase": "screen", "screen": view, "job": "sample", "save_path": "crawled"})
        self.assertLess(len(made["code"].splitlines()), 100)
        self._run(made["code"], data)
        path = Path(self.folder, "crawled", "sample.csv")
        self.assertEqual(path.read_text(encoding="utf-8-sig").splitlines(), data.splitlines())
        with self.assertRaisesRegex(ValueError, "열 수"):
            self._run(made["code"], data + "2025-03-01,3,4")

    def test_legacy_disclosure_with_mixed_script_and_reused_id(self):
        html = ('<meta charset="utf-8"><meta charset="euc-kr"><script>x</script>'
                '<div id="rate"></div><table id="rate"><tr><th>공시월</th></tr>'
                '<tr><td>12월</td></tr></table>')
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        selector = view["tables"][0]["selector"]
        self.assertNotEqual(selector, "#rate")
        made = screen({"phase": "screen", "screen": view, "selector": selector,
                       "job": "sample", "save_path": "crawled"})
        self._run(made["code"], html.encode("cp949").replace(b">x<", b">\xff<"))
        path = Path(self.folder, "crawled", "sample.csv")
        self.assertEqual(path.read_text(encoding="utf-8-sig").splitlines(), ["공시월", "12월"])

    def test_identical_deep_panels_use_distinct_ancestor_ids(self):
        panel = "<div>" * 15 + "<table><tr><th>금리</th></tr><tr><td>{}</td></tr></table>" + "</div>" * 15
        html = f'<section id="a">{panel.format(1)}</section><section id="b">{panel.format(2)}</section>'
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        self.assertEqual({table["selector"] for table in view["tables"]}, {"#a table", "#b table"})
        made = screen({"phase": "screen", "screen": view, "selector": "#b table",
                       "job": "sample", "save_path": "crawled"})
        self._run(made["code"], html)
        path = Path(self.folder, "crawled", "sample.csv")
        self.assertEqual(path.read_text(encoding="utf-8-sig").splitlines(), ["금리", "2"])

    def test_no_browser_retry_after_server_backoff(self):
        from urllib.error import HTTPError
        url = "https://agency.example/report"
        for code, headers, count in [(429, {}, 1), (503, {"Retry-After":"90"}, 1), (503, {}, 2)]:
            with patch("engine.fetcher_screen._fetch_once",side_effect=HTTPError(url,code,"busy",headers,None)) as fetch, patch(
                    "engine.fetcher_screen._das_html") as browser, patch("time.sleep"):
                with self.assertRaisesRegex(ValueError, "90초" if headers else str(code)):
                    screen({"phase":"open","url":url})
                self.assertEqual(fetch.call_count,count)
                browser.assert_not_called()

    def test_disclosure_change_history_is_not_data(self):
        html = """<table><caption>공시 기준 변경 내용</caption><tr><th>공시월</th><th>2024년</th></tr>
        <tr><td>대상</td><td>15</td></tr></table>
        <table id="real"><caption>가계대출금리</caption><tr><th>은행</th><th>금리</th></tr>
        <tr><td>A</td><td>3.8</td></tr></table>"""
        view = _view(html,"https://agency.example/loan")
        self.assertEqual([t["selector"] for t in view["tables"]], ["#real"])

    def test_get_retries_temporary_gateway_once(self):
        from urllib.error import HTTPError
        from engine.fetcher_screen import _fetch

        url = "https://agency.example/rates"
        answer = ("ok", url, "text/html", False)
        with patch("time.sleep"), patch("engine.fetcher_screen._fetch_once", side_effect=[
                HTTPError(url, 503, "unavailable", {}, None), answer]) as fetch:
            self.assertEqual(_fetch(url, "GET", {}), answer)
            self.assertEqual(fetch.call_count, 2)
        for method, code, headers in [("GET", 403, {}), ("POST", 503, {}),
                                      ("GET", 503, {"Retry-After": "120"}), ("GET", 429, {})]:
            with patch("engine.fetcher_screen._fetch_once",
                       side_effect=HTTPError(url, code, "failed", headers, None)) as fetch:
                with self.assertRaisesRegex(ValueError, str(code)):
                    _fetch(url, method, {})
                self.assertEqual(fetch.call_count, 2 if code == 403 else 1)

    def test_slow_timeout_and_proxy_refusal_do_not_repeat(self):
        from urllib.error import URLError
        from engine.fetcher_screen import _fetch

        for error, message in [(TimeoutError(), "연결 지연"),
                               (URLError("Tunnel connection failed: 403 Forbidden"), "프록시")]:
            with patch("time.monotonic", side_effect=[0, 20]), patch(
                    "engine.fetcher_screen._fetch_once", side_effect=error) as fetch:
                with self.assertRaisesRegex(ValueError, message):
                    _fetch("https://agency.example/", "GET", {})
                fetch.assert_called_once()

    def test_cookie_panels_and_datepickers_are_not_statistics(self):
        table = "<table><tr><th>값</th></tr><tr><td>12</td></tr></table>"
        html = ('<div class="cookie-table">' + table + '</div>'
                + table.replace("<table>", '<table class="ui-datepicker-calendar">')
                + table.replace("값", "Cookie Name</th><th>Expiration")
                + table.replace("<table>", '<table id="rates">'))
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        self.assertEqual([t["selector"] for t in view["tables"]], ["#rates"])

    def test_nested_disclosure_table_uses_unique_short_selector(self):
        table = "<table><tr><th>금리</th></tr><tr><td>3.125</td></tr></table>"
        html = "<div>" * 15 + "<article>" + table + "</article>" + "</div>" * 15 + table
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        selector = view["tables"][0]["selector"]
        self.assertLessEqual(len(selector), 200)
        made = screen({"phase": "screen", "screen": view, "selector": selector, "save_path": "crawled"})
        self._run(made["code"], html)

    def test_header_statistics_survives_news_and_duplicate_links(self):
        news = "".join(f'<a href="/news/{i}">News {i}</a>' for i in range(100))
        html = f'<main>{news}<a href="/rates">Learn more</a></main>' + """
            <nav><a href="/rates" aria-label="Interest Rates"></a>
            <a href="/prices"><img alt="물가 지표"></a>
            <a href="/series">統計</a><a href="/data">공공데이터목록</a></nav>"""
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        labels = [item["label"] for item in view["menus"]]
        self.assertEqual(set(labels[:4]), {"Interest Rates", "물가 지표", "統計", "공공데이터목록"})
        self.assertEqual(len(labels), 80)

    def test_main_rate_menu_survives_large_site_navigation(self):
        links = "".join(f'<a href="/archive/{i}">통계자료 {i}</a>' for i in range(100))
        html = f'<nav>{links}<a href="/rate">금리 추이</a></nav>' + """
        <main><a href="/rate">바로가기</a>
        <form action="/search"><input name="keyword"></form></main>"""
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        menu = (view["menus"] or view["more_menus"])[0]
        self.assertEqual(menu["label"], "금리 추이")
        self.assertEqual(menu["action"], "https://agency.example/rate")

    def test_direct_file_does_not_send_its_own_address_as_referer(self):
        direct = {
            "url": "https://stats.example/prices.zip",
            "downloads": [{"label": "응답 파일", "url": "https://stats.example/prices.zip", "method": "GET", "params": {}, "media": "application/zip"}],
        }
        made = screen({"phase": "screen", "screen": direct, "job": "prices", "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("Referer", made["code"])
        linked = {
            "url": "https://stats.example/cpi",
            "downloads": [{"label": "응답 파일", "url": "https://stats.example/cpi.csv", "method": "GET", "params": {}, "media": "text/csv"}],
        }
        made = screen({"phase": "screen", "screen": linked, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self.assertIn("'Referer': 'https://stats.example/cpi'", made["code"])

    def test_plain_text_table_is_read_as_a_delimited_file(self):
        body = "series_id\tyear\tperiod\tvalue\nCUSR0000SA0\t1947\tM01\t21.48\nCUSR0000SA0\t1947\tM02\t21.62\n"
        captured = {}

        class Response:
            def __init__(self):
                self.headers = http.client.HTTPMessage()
                self.headers["Content-Type"] = "text/plain; charset=utf-8"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://download.example/cpi"

            def read(self, n):
                return body.encode()

        def opener(*args, **kwargs):
            class Opener:
                def open(self, request, timeout=None):
                    captured["headers"] = {key.lower(): value for key, value in request.header_items()}
                    return Response()
            return Opener()

        with patch("urllib.request.build_opener", opener):
            view = screen({"phase": "open", "url": "https://download.example/cpi"})
        self.assertEqual(captured["headers"].get("accept"), "*/*")
        self.assertEqual(view["api"]["media"], "text/tab-separated-values")
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["year"], row["period"], row["value"]) for row in rows],
                         [("1947", "M01", "21.48"), ("1947", "M02", "21.62")])

    def test_plain_text_pipe_table_keeps_each_rate_column(self):
        body = "Date|1 AUD|1 USD\n02.01.2026|13.797|20.611\n05.01.2026|13.835|20.742\n06.01.2026|13.895|20.670\n"
        captured = {}

        class Response:
            def __init__(self):
                self.headers = http.client.HTTPMessage()
                self.headers["Content-Type"] = "text/plain; charset=utf-8"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://download.example/fx"

            def read(self, n):
                return body.encode()

        def opener(*args, **kwargs):
            class Opener:
                def open(self, request, timeout=None):
                    captured["headers"] = {key.lower(): value for key, value in request.header_items()}
                    return Response()
            return Opener()

        with patch("urllib.request.build_opener", opener):
            view = screen({"phase": "open", "url": "https://download.example/fx"})
        self.assertEqual(view["api"]["media"], "text/csv")
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Date"], row["1 AUD"], row["1 USD"]) for row in rows], [
            ("02.01.2026", "13.797", "20.611"),
            ("05.01.2026", "13.835", "20.742"),
            ("06.01.2026", "13.895", "20.670"),
        ])

    def test_tab_table_keeps_periods_when_the_first_field_has_commas(self):
        body = (
            "freq,geo\\TIME_PERIOD\t2024-01 \t2024-02 \t2024-03 \t2025-12 \n"
            "M,EA\t2.8 \t2.6 \t2.4 \t2.0 \n"
            "M,DE\t3.1 \t2.7 \t2.3 \t2.0 \n"
        )
        self.assertEqual(csv.Sniffer().sniff(body, delimiters=",;\t|").delimiter, ",")
        view = {"url": "https://stats.example/hicp.tsv", "api": {"url": "https://stats.example/hicp.tsv", "method": "GET", "params": {}, "media": "text/tab-separated-values"}}
        made = screen({"phase": "screen", "screen": view, "job": "hicp", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "hicp.csv"), encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual([cell.strip() for cell in rows[0]], ["freq,geo\\TIME_PERIOD", "2024-01", "2024-02", "2024-03", "2025-12"])
        self.assertEqual([[cell.strip() for cell in row] for row in rows[1:]], [
            ["M,EA", "2.8", "2.6", "2.4", "2.0"],
            ["M,DE", "3.1", "2.7", "2.3", "2.0"],
        ])

    def test_shift_jis_rate_file_keeps_the_japanese_header(self):
        body = "月,円\n2020/01,1.25\n2020/02,1.50\n2020/03,0.10\n".encode("cp932")
        with self.assertRaises(UnicodeDecodeError):
            body.decode("cp949")
        view = {"url": "https://stats.example/fx.csv", "api": {"url": "https://stats.example/fx.csv", "method": "GET", "params": {}, "media": "text/csv"}}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["月"], row["円"]) for row in rows], [
            ("2020/01", "1.25"), ("2020/02", "1.50"), ("2020/03", "0.10"),
        ])

    def test_windows_1252_rate_file_keeps_the_latin_header(self):
        body = "CÓDIGO,value\nENE 2002,58.717\nFEB 2002,58.768\nMAR 2002,58.800\n".encode("cp1252")
        self.assertEqual(body.decode("cp932").split(",")[0], "CﾓDIGO")
        with self.assertRaises(UnicodeDecodeError):
            body.decode("utf-8")
        view = {"url": "https://stats.example/cpi.csv", "api": {"url": "https://stats.example/cpi.csv", "method": "GET", "params": {}, "media": "text/csv"}}
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["CÓDIGO"], row["value"]) for row in rows], [
            ("ENE 2002", "58.717"), ("FEB 2002", "58.768"), ("MAR 2002", "58.800"),
        ])

    def test_json_stat_dataset_keeps_the_period_and_rate(self):
        body = ('{"class":"dataset","id":["geo","time"],"size":[1,3],'
                '"dimension":{"geo":{"category":{"index":{"EA":0}}},'
                '"time":{"category":{"index":{"2024-01":0,"2024-02":1,"2025-12":2}}}},'
                '"value":{"0":2.8,"2":2.0}}')
        view = {"url": "https://stats.example/hicp", "api": {
            "url": "https://stats.example/hicp", "method": "GET", "params": {}, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "hicp", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "hicp.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["geo"], row["time"], row["value"]) for row in rows], [
            ("EA", "2024-01", "2.8"), ("EA", "2025-12", "2.0"),
        ])

    def test_json_stat_index_list_keeps_each_period(self):
        body = ('{"class":"dataset","id":["geo","time"],"size":[2,3],'
                '"dimension":{"geo":{"category":{"index":["IE","EA"]}},'
                '"time":{"category":{"index":["2024-01","2024-02","2025-12"]}}},'
                '"value":[1.2,null,2.0,3.4,3.5,3.6]}')
        view = {"url": "https://stats.example/cpi", "api": {
            "url": "https://stats.example/cpi", "method": "GET", "params": {}, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["geo"], row["time"], row["value"]) for row in rows], [
            ("IE", "2024-01", "1.2"), ("IE", "2025-12", "2.0"),
            ("EA", "2024-01", "3.4"), ("EA", "2024-02", "3.5"), ("EA", "2025-12", "3.6"),
        ])

    def test_plain_json_matrix_uses_the_header_list(self):
        body = ('{"data":{"rows":[["202401","1.250","2.0"],["202402","1.500","2.5"]],'
                '"cols":[{"data":"USD"},{"data":" EUR"}]}}')

        class Response:
            def __init__(self):
                self.headers = http.client.HTTPMessage()
                self.headers["Content-Type"] = "text/plain; charset=utf-8"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://stats.example/fx.json"

            def read(self, n):
                return body.encode()

        def opener(*args, **kwargs):
            class Opener:
                def open(self, request, timeout=None):
                    return Response()
            return Opener()

        with patch("urllib.request.build_opener", opener):
            view = screen({"phase": "open", "url": "https://stats.example/fx.json"})
        self.assertEqual(view["api"]["media"], "application/json")
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["period"], row["USD"], row["EUR"]) for row in rows], [
            ("202401", "1.250", "2.0"),
            ("202402", "1.500", "2.5"),
        ])

    def test_html_json_unwraps_a_single_rate(self):
        body = ('{"periods":[{"name":"Dic.2021","values":["0.782835268325123"],"flags":["P","E"]},'
                '{"name":"Nov.2026","values":["1.0813735988131"]}]}')

        class Response:
            def __init__(self):
                self.headers = http.client.HTTPMessage()
                self.headers["Content-Type"] = "text/html; charset=UTF-8"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://stats.example/cpi.json"

            def read(self, n):
                return body.encode()

        def opener(*args, **kwargs):
            class Opener:
                def open(self, request, timeout=None):
                    return Response()
            return Opener()

        with patch("urllib.request.build_opener", opener):
            view = screen({"phase": "open", "url": "https://stats.example/cpi.json"})
        self.assertEqual(view["api"]["media"], "application/json")
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["name"], row["values"]) for row in rows], [
            ("Dic.2021", "0.782835268325123"),
            ("Nov.2026", "1.0813735988131"),
        ])
        self.assertEqual(rows[0]["flags"], '["P", "E"]')

    def test_column_data_json_keeps_the_period_and_rate(self):
        body = ('{"columns":[{"code":"Tid","text":"month","type":"t"},'
                '{"code":"CPI","text":"CPI","type":"c"},{"code":"YOY","text":"Annual changes","type":"c"}],'
                '"data":[{"key":["1980M01"],"values":["..",".."]},'
                '{"key":["2026M11"],"values":["126.70","1.9"]}]}')
        query = {"query": [{"code": "Tid", "selection": {"filter": "all", "values": ["*"]}}], "response": {"format": "json"}}
        view = {"url": "https://stats.example/cpi", "api": {
            "url": "https://stats.example/cpi", "method": "POST", "params": {}, "json": query, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self.assertIn("JSON_BODY = ", made["code"])
        self.assertIn("METHOD = 'POST'", made["code"])
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["month"], row["CPI"], row["Annual changes"]) for row in rows], [
            ("1980M01", "..", ".."),
            ("2026M11", "126.70", "1.9"),
        ])

    def test_sdmx_json_keeps_each_period_and_rate(self):
        body = ('{"dataSets":[{"series":{"0:0":{"observations":{"0":["1.0905136363636"],'
                '"1":["1.1063523809523812"]}}}}],"structure":{"dimensions":{"series":['
                '{"id":"CURRENCY","name":"Currency","values":[{"id":"USD","name":"US dollar"}]},'
                '{"id":"CURRENCY_DENOM","name":"Currency denominator","values":[{"id":"EUR","name":"Euro"}]}],'
                '"observation":[{"id":"TIME_PERIOD","name":"Time period","values":['
                '{"id":"2024-01","name":"2024-01"},{"id":"2026-11","name":"2026-11"}]}]}}}')
        view = {"url": "https://stats.example/exr", "api": {
            "url": "https://stats.example/exr", "method": "GET", "params": {}, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Currency"], row["Currency denominator"], row["Time period"], row["value"]) for row in rows], [
            ("US dollar", "Euro", "2024-01", "1.0905136363636"),
            ("US dollar", "Euro", "2026-11", "1.1063523809523812"),
        ])

    def test_nested_record_json_keeps_the_rate_and_blank(self):
        body = ('{"header":{"success":true},"result":{"datasize":2,"records":['
                '{"end_of_day":"2026-11-30","usd":7.8309999999999995,"dem":null},'
                '{"end_of_day":"2026-11-27","usd":7.831,"dem":null}]}}')
        view = {"url": "https://stats.example/fx", "api": {
            "url": "https://stats.example/fx", "method": "GET", "params": {}, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["end_of_day"], row["usd"], row["dem"]) for row in rows], [
            ("2026-11-30", "7.8309999999999995", ""),
            ("2026-11-27", "7.831", ""),
        ])

    def test_xml_rate_list_keeps_each_currency(self):
        body = """<?xml version="1.0" encoding="UTF-8"?>
<Rates Date="2026-12-18">
  <Currency Code="USD"><Buying>51.2318</Buying><Selling>51.3241</Selling></Currency>
  <Currency Code="EUR"><Buying>55.10</Buying><Selling>55.20</Selling></Currency>
</Rates>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Code"], row["Buying"], row["Selling"], row["Date"]) for row in rows], [
            ("USD", "51.2318", "51.3241", "2026-12-18"),
            ("EUR", "55.10", "55.20", "2026-12-18"),
        ])

    def test_nested_xml_rate_list_keeps_each_currency(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<exchangerates refcur="DKK" refamt="1">
  <dailyrates id="2026-12-18">
    <currency code="AUD" desc="Australian dollars" rate="451.75"/>
    <currency code="GBP" desc="Pounds sterling" rate="893.70"/>
  </dailyrates>
</exchangerates>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["code"], row["rate"], row["id"], row["refcur"]) for row in rows], [
            ("AUD", "451.75", "2026-12-18", "DKK"),
            ("GBP", "893.70", "2026-12-18", "DKK"),
        ])

    def test_same_tag_xml_keeps_the_leaf_rates(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<Envelope>
  <Cube>
    <Cube time="2026-12-17">
      <Cube currency="USD" rate="695.13"/>
      <Cube currency="AUD" rate="450.79"/>
    </Cube>
    <Cube time="2026-12-18">
      <Cube currency="USD" rate="698.39"/>
      <Cube currency="GBP" rate="893.70"/>
    </Cube>
  </Cube>
</Envelope>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["time"], row["currency"], row["rate"]) for row in rows], [
            ("2026-12-17", "USD", "695.13"),
            ("2026-12-17", "AUD", "450.79"),
            ("2026-12-18", "USD", "698.39"),
            ("2026-12-18", "GBP", "893.70"),
        ])

    def test_paired_xml_amounts_keep_the_currency_and_rate(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<FxRates xmlns="http://www.lb.lt/WebServices/FxRates">
  <FxRate>
    <Tp>EU</Tp>
    <Dt>2026-12-18</Dt>
    <CcyAmt><Ccy>EUR</Ccy><Amt>1</Amt></CcyAmt>
    <CcyAmt><Ccy>GBP</Ccy><Amt>0.836480</Amt></CcyAmt>
  </FxRate>
  <FxRate>
    <Tp>EU</Tp>
    <Dt>2026-12-18</Dt>
    <CcyAmt><Ccy>EUR</Ccy><Amt>1</Amt></CcyAmt>
    <CcyAmt><Ccy>USD</Ccy><Amt>1.1715</Amt></CcyAmt>
  </FxRate>
</FxRates>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Dt"], row["Ccy"], row["Amt"], row["Ccy_2"], row["Amt_2"]) for row in rows], [
            ("2026-12-18", "EUR", "1", "GBP", "0.836480"),
            ("2026-12-18", "EUR", "1", "USD", "1.1715"),
        ])

    def test_nested_currency_list_keeps_the_rate_and_parent_date(self):
        body = ('[{"date":"2026-12-18T00:00:00.000Z","currencies":['
                '{"code":"USD","quantity":1,"rate":2.5857,"diff":-0.0004,"date":"2026-12-17T17:01:09.828Z"},'
                '{"code":"AUD","quantity":1,"rate":1.6600,"diff":0.0049,"date":"2026-12-17T17:01:09.828Z"}]}]')
        view = {"url": "https://stats.example/fx", "api": {
            "url": "https://stats.example/fx", "method": "GET", "params": {}, "media": "application/json"}}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["code"], row["rate"], row["diff"], row["date"], row["date_"]) for row in rows], [
            ("USD", "2.5857", "-0.0004", "2026-12-17T17:01:09.828Z", "2026-12-18T00:00:00.000Z"),
            ("AUD", "1.6600", "0.0049", "2026-12-17T17:01:09.828Z", "2026-12-18T00:00:00.000Z"),
        ])

    def test_popup_sdmx_download_without_a_table_stays_short(self):
        html = """
        <html><head><title>통계 첫 화면</title></head><body>
          <h1>Our use of cookies</h1>
          <h2>환율 SDMX</h2>
          <div class="modal" id="files"><h3>다운로드</h3>
            <a href="/eurofxref-sdmx.xml">SDMX</a>
          </div>
        </body></html>
        """
        route = [
            {"kind": "open", "label": "통계 첫 화면", "url": "https://stats.example/stats"},
            {"kind": "menu", "label": "SDMX", "url": "https://stats.example/sdmx"},
        ]
        view = screen({"phase": "open", "url": "https://stats.example/sdmx", "html": html, "route": route})
        self.assertEqual(view["title"], "환율 SDMX")
        self.assertEqual(view["tables"], [])
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/eurofxref-sdmx.xml")
        self.assertEqual(view["downloads"][0]["popup_label"], "다운로드")
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self.assertLess(len(made["code"].splitlines()), 220)
        self.assertNotIn("import pandas", made["code"])
        self.assertIn("# 1. 시작 화면 통계 첫 화면. https://stats.example/stats", made["code"])
        self.assertIn("# 2. SDMX 메뉴를 누릅니다. https://stats.example/sdmx", made["code"])
        self.assertIn("# 다운로드는 '다운로드' 팝업 안에 있습니다.", made["code"])
        self.assertIn("# 이 화면에는 통계표가 없습니다. 'SDMX eurofxref-sdmx.xml' 파일을 받아 CSV로 저장합니다.", made["code"])
        body = """<?xml version="1.0" encoding="UTF-8"?>
<Envelope><Cube><Cube time="2026-12-18">
  <Cube currency="USD" rate="1.0704"/>
  <Cube currency="KRW" rate="1439.74"/>
</Cube></Cube></Envelope>
"""
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["time"], row["currency"], row["rate"]) for row in rows], [
            ("2026-12-18", "USD", "1.0704"),
            ("2026-12-18", "KRW", "1439.74"),
        ])

    def test_file_links_keep_a_cache_key_that_starts_with_a_digit(self):
        html = """
        <a href="/eurofxref-daily.xml?0003262efd06adc2c4965c50038cd2cc">XML</a>
        <a href="/eurofxref-hist.xml?0003262efd06adc2c4965c50038cd2cc">XML</a>
        <a href="/eurofxref.zip?1e5209436323f4c6f02a6f63d9752b22">CSV (.zip)</a>
        <a href="/eurofxref-sdmx.xml?format=sdmx">XML (SDMX-ML)</a>
        """
        view = screen({"phase": "open", "url": "https://stats.example/rates", "html": html})
        urls = [item["url"] for item in view["downloads"]]
        self.assertEqual(urls, [
            "https://stats.example/eurofxref-daily.xml?0003262efd06adc2c4965c50038cd2cc",
            "https://stats.example/eurofxref-hist.xml?0003262efd06adc2c4965c50038cd2cc",
            "https://stats.example/eurofxref.zip?1e5209436323f4c6f02a6f63d9752b22",
            "https://stats.example/eurofxref-sdmx.xml",
        ])
        self.assertEqual(view["downloads"][3]["params"], {"format": "sdmx"})
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "fx",
                       "save_path": "crawled", "period_mode": "current"})
        self.assertIn("eurofxref-daily.xml?0003262efd06adc2c4965c50038cd2cc", made["code"])
        self.assertNotIn("import pandas", made["code"])
        self.assertEqual([item["label"] for item in view["downloads"]], [
            "XML eurofxref-daily.xml",
            "XML eurofxref-hist.xml",
            "CSV (.zip) eurofxref.zip",
            "XML (SDMX-ML) eurofxref-sdmx.xml",
        ])

    def test_csv_zip_download_stays_short_and_keeps_the_rate(self):
        import io
        import zipfile
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("eurofxref.csv", "Date,USD,KRW\n18 December 2026,1.0704,1439.74\n")
        route = [
            {"kind": "open", "label": "시작 화면", "url": "https://stats.example/stats"},
            {"kind": "menu", "label": "Euro exchange rates", "url": "https://stats.example/rates"},
        ]
        view = screen({"phase": "open", "url": "https://stats.example/rates", "route": route,
                       "html": '<a href="/eurofxref.zip?1e5209436323f4c6f02a6f63d9752b22">CSV (.zip)</a>'})
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self.assertLess(len(made["code"].splitlines()), 180)
        self.assertNotIn("import pandas", made["code"])
        self.assertIn("# 1. 시작 화면을 엽니다. https://stats.example/stats", made["code"])
        self.assertIn("# 2. Euro exchange rates 메뉴를 누릅니다. https://stats.example/rates", made["code"])
        self._run(made["code"], buffer.getvalue())
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows, [{"Date": "18 December 2026", "USD": "1.0704", "KRW": "1439.74"}])

    def test_off_canvas_page_is_not_described_as_a_popup(self):
        html = """
        <div class="dialog-off-canvas-main-canvas">
          <h1>Consumer Price Index</h1>
          <a href="/cpi-u-202611.xlsx">CPI-U, November 2026 (XLSX)</a>
        </div>
        """
        view = screen({"phase": "open", "url": "https://stats.example/tables", "html": html})
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/cpi-u-202611.xlsx")
        self.assertNotIn("popup_label", view["downloads"][0])
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("팝업", made["code"])
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 140)

    def test_excel_download_keeps_the_index_value(self):
        import io
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.title = "US"
        sheet.append(["Expenditure category", "Nov. 2025"])
        sheet.append(["All items", 324.122])
        raw = io.BytesIO()
        book.save(raw)
        view = {"url": "https://stats.example/tables", "downloads": [{
            "label": "CPI-U", "url": "https://stats.example/cpi-u-202611.xlsx",
            "method": "GET", "params": {}}]}
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self._run(made["code"], raw.getvalue())
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[2][:2], ["All items", "324.122"])

    def test_zip_label_on_an_extensionless_download_keeps_the_workbook(self):
        import io
        import zipfile
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.append(["은행", "자산"])
        sheet.append(["국민", "100"])
        raw = io.BytesIO()
        book.save(raw)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("은행별 자산.xlsx", raw.getvalue())
        view = {"url": "https://stats.example/list", "downloads": [{
            "label": "2025년도 은행통계연보.zip",
            "url": "https://stats.example/fileDown.do",
            "method": "GET",
            "params": {"atchFileId": "abc", "fileSn": "1"},
        }]}
        made = screen({"phase": "screen", "screen": view, "job": "bank", "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self.assertIn("zipfile", made["code"])
        self._run(made["code"], buffer.getvalue())
        with open(os.path.join(self.folder, "crawled", "bank.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0][:2], ["col1", "col2"])
        self.assertEqual(rows[2][:2], ["국민", "100"])

    def test_excel_zip_download_keeps_the_numeric_table(self):
        import io
        import zipfile
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.append(["Table", "Rate"])
        sheet.append(["USD", 1.0704])
        sheet.append(["KRW", 1439.74])
        raw = io.BytesIO()
        book.save(raw)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("Latest Tables/TabB3.1.xlsx", raw.getvalue())
        view = {"url": "https://stats.example/tables", "downloads": [{
            "label": "Bankstats tables", "url": "https://stats.example/bankstats.zip",
            "method": "GET", "params": {}}]}
        made = screen({"phase": "screen", "screen": view, "job": "bankstats",
                       "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self._run(made["code"], buffer.getvalue())
        with open(os.path.join(self.folder, "crawled", "bankstats.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[2][:2], ["USD", "1.0704"])
        self.assertEqual(rows[3][:2], ["KRW", "1439.74"])

    def test_xml_without_a_declaration_keeps_the_daily_yield(self):
        body = """<QR_BC_CM><LIST_G_NEW_DATE>
          <G_NEW_DATE><BID_CURVE_DATE>01-DEC-26</BID_CURVE_DATE><BC_10YEAR>4.15</BC_10YEAR></G_NEW_DATE>
          <G_NEW_DATE><BID_CURVE_DATE>02-DEC-26</BID_CURVE_DATE><BC_10YEAR>4.18</BC_10YEAR></G_NEW_DATE>
        </LIST_G_NEW_DATE></QR_BC_CM>
        """
        view = {"url": "https://stats.example/yield.xml", "downloads": [{
            "label": "Daily yield", "url": "https://stats.example/yield.xml", "method": "GET", "params": {}}]}
        made = screen({"phase": "screen", "screen": view, "job": "yield", "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "yield.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["BID_CURVE_DATE"], row["BC_10YEAR"]) for row in rows], [
            ("01-DEC-26", "4.15"),
            ("02-DEC-26", "4.18"),
        ])

    def test_nested_daily_yields_become_one_row_per_date(self):
        days = "".join(
            f"<G_NEW_DATE><BID_CURVE_DATE>{day}</BID_CURVE_DATE>"
            f"<LIST_G_BC_CAT><G_BC_CAT><BC_10YEAR>{rate}</BC_10YEAR><BC_1MONTH>4.30</BC_1MONTH></G_BC_CAT></LIST_G_BC_CAT>"
            f"</G_NEW_DATE>"
            for day, rate in (("01-DEC-26", "4.15"), ("02-DEC-26", "4.18"), ("03-DEC-26", "4.20"))
        )
        body = f"<QR_BC_CM><G_WEEK_OF_MONTH><WEEK_OF_MONTH>2649</WEEK_OF_MONTH><LIST_G_NEW_DATE>{days}</LIST_G_NEW_DATE><SUM_10YEAR>12.53</SUM_10YEAR></G_WEEK_OF_MONTH></QR_BC_CM>"
        view = {"url": "https://stats.example/yield.xml", "downloads": [{
            "label": "Daily yield", "url": "https://stats.example/yield.xml", "method": "GET", "params": {}}]}
        made = screen({"phase": "screen", "screen": view, "job": "yield", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "yield.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["BID_CURVE_DATE"], row["BC_10YEAR"], row["BC_1MONTH"]) for row in rows], [
            ("01-DEC-26", "4.15", "4.30"),
            ("02-DEC-26", "4.18", "4.30"),
            ("03-DEC-26", "4.20", "4.30"),
        ])

    def test_sdmx_observations_stay_rows_with_the_series_currency(self):
        body = """<?xml version="1.0" encoding="UTF-8"?>
<Data>
  <Series CURRENCY="USD">
    <Obs TIME_PERIOD="2026-12-17" OBS_VALUE="1.0700"/>
    <Obs TIME_PERIOD="2026-12-18" OBS_VALUE="1.0704"/>
    <Obs TIME_PERIOD="2026-12-19" OBS_VALUE="1.0710"/>
  </Series>
  <Series CURRENCY="KRW">
    <Obs TIME_PERIOD="2026-12-18" OBS_VALUE="1439.74"/>
    <Obs TIME_PERIOD="2026-12-19" OBS_VALUE="1440.10"/>
    <Obs TIME_PERIOD="2026-12-20" OBS_VALUE="1441.00"/>
  </Series>
</Data>
"""
        view = {"url": "https://stats.example/fx.xml", "downloads": [{
            "label": "SDMX", "url": "https://stats.example/fx.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self.assertLess(len(made["code"].splitlines()), 220)
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["CURRENCY"], row["TIME_PERIOD"], row["OBS_VALUE"]) for row in rows], [
            ("USD", "2026-12-17", "1.0700"),
            ("USD", "2026-12-18", "1.0704"),
            ("USD", "2026-12-19", "1.0710"),
            ("KRW", "2026-12-18", "1439.74"),
            ("KRW", "2026-12-19", "1440.10"),
            ("KRW", "2026-12-20", "1441.00"),
        ])

    def test_short_sdmx_series_keep_observations_beside_empty_series(self):
        body = """<?xml version="1.0" encoding="UTF-8"?>
<Data>
  <Series CURRENCY="USD"/>
  <Series CURRENCY="KRW">
    <Obs TIME_PERIOD="2026-Q1" OBS_VALUE="1439.74"/>
    <Obs TIME_PERIOD="2026-Q2" OBS_VALUE="1440.10"/>
  </Series>
  <Series CURRENCY="EUR">
    <Obs TIME_PERIOD="2026-Q1" OBS_VALUE="1.0704"/>
    <Obs TIME_PERIOD="2026-Q2" OBS_VALUE="1.0711"/>
  </Series>
</Data>
"""
        view = {"url": "https://stats.example/debt.xml", "downloads": [{
            "label": "SDMX", "url": "https://stats.example/debt.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "debt", "save_path": "crawled", "period_mode": "current"})
        self.assertLess(len(made["code"].splitlines()), 220)
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "debt.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["CURRENCY"], row["TIME_PERIOD"], row["OBS_VALUE"]) for row in rows], [
            ("KRW", "2026-Q1", "1439.74"),
            ("KRW", "2026-Q2", "1440.10"),
            ("EUR", "2026-Q1", "1.0704"),
            ("EUR", "2026-Q2", "1.0711"),
        ])

    def test_xml_sibling_date_stays_with_each_rate(self):
        body = """<?xml version="1.0" encoding="windows-1257"?>
<CRates xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://www.bank.lv/vk/LBCurrencyRates.xsd" xmlns:dc="http://purl.org/dc/elements/1.1/" dc:description="ECB rates" dc:source="http://www.ecb.europa.eu">
  <Date>20261218</Date>
  <Currencies>
    <Currency><ID>AUD</ID><Rate>1.65480</Rate></Currency>
    <Currency><ID>USD</ID><Rate>1.07040</Rate></Currency>
  </Currencies>
</CRates>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0]), ["ID", "Rate", "Date"])
        self.assertEqual([(row["ID"], row["Rate"], row["Date"]) for row in rows], [
            ("AUD", "1.65480", "20261218"),
            ("USD", "1.07040", "20261218"),
        ])

    def test_rss_rate_items_keep_the_currency_and_change(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<rss><channel>
  <title>Rates</title>
  <description>Official</description>
  <item><title>AUD</title><pubDate>19.12.2026</pubDate><description>299.25</description><quant>1</quant><change>+1.21</change></item>
  <item><title>USD</title><pubDate>19.12.2026</pubDate><description>510.10</description><quant>1</quant><change>-0.50</change></item>
</channel></rss>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["title"], row["description"], row["quant"], row["change"], row["pubDate"]) for row in rows], [
            ("AUD", "299.25", "1", "+1.21", "19.12.2026"),
            ("USD", "510.10", "1", "-0.50", "19.12.2026"),
        ])

    def test_plain_text_notice_stays_a_page(self):
        notice = "The series is unavailable, try again later.\nPlease return to the previous page.\n"

        class Response:
            def __init__(self):
                self.headers = http.client.HTTPMessage()
                self.headers["Content-Type"] = "text/plain; charset=utf-8"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://download.example/note"

            def read(self, n):
                chunk = notice.encode()
                if n < len(chunk):
                    return chunk[:n]
                return chunk

        def opener(*args, **kwargs):
            class Opener:
                def open(self, request, timeout=None):
                    return Response()
            return Opener()

        with patch("urllib.request.build_opener", opener):
            view = screen({"phase": "open", "url": "https://download.example/note"})
        self.assertIsNone(view.get("api"))
        self.assertEqual(view["downloads"], [])

    def test_local_page_is_rejected(self):
        with self.assertRaises(ValueError):
            screen({"phase": "open", "url": "http://localhost/admin"})

    def test_script_shell_opens_the_query_page(self):
        pages = {
            "https://agency.example/": (
                '<html><body><script>location.href="/index.do"</script></body></html>',
                "https://agency.example/", "text/html", False),
            "https://agency.example/index.do": (
                '<a href="/rates">금리 조회</a><table><tr><th>금리</th></tr><tr><td>3.5</td></tr></table>',
                "https://agency.example/index.do", "text/html", False),
        }

        def fake(url, method, fields):
            return pages[url]

        with patch("engine.fetcher_screen._fetch", side_effect=fake):
            view = screen({"phase": "open", "url": "https://agency.example/"})
        self.assertEqual(view["url"], "https://agency.example/index.do")
        self.assertEqual(view["tables"][0]["rows"][0][0], "3.5")
        self.assertEqual(view["menus"][0]["label"], "금리 조회")

    def test_same_agency_host_menu_is_kept(self):
        html = '<a href="https://stat.agency.go.kr/">통계누리</a><a href="https://other.example/">다른 기관</a>'
        view = screen({"phase": "open", "url": "https://www.agency.go.kr/", "html": html})
        labels = [item["label"] for item in view["menus"]]
        self.assertEqual(labels, ["통계누리"])
        self.assertEqual(view["menus"][0]["action"], "https://stat.agency.go.kr/")

    def test_literal_index_redirect_is_not_replaced_by_root_index(self):
        pages = {
            "https://agency.example/": (
                '<script>location.href = "/www/index.do";</script>',
                "https://agency.example/", "text/html", False),
            "https://agency.example/www/index.do": (
                '<a href="/stats">통계 조회</a>',
                "https://agency.example/www/index.do", "text/html", False),
        }

        with patch("engine.fetcher_screen._fetch", side_effect=lambda url, method, fields: pages[url]):
            view = screen({"phase": "open", "url": "https://agency.example/"})
        self.assertEqual(view["url"], "https://agency.example/www/index.do")
        self.assertEqual(view["menus"][0]["label"], "통계 조회")

    def test_computed_index_redirect_opens_the_home_page(self):
        pages = {
            "https://agency.example/": (
                '<html><body><script>location.href=origin + pathname + "index.do";</script>'
                '<script>var path = "//";</script></body></html>',
                "https://agency.example/", "text/html", False),
            "https://agency.example/index.do": (
                '<a href="/rates">금리 조회</a>',
                "https://agency.example/index.do", "text/html", False),
        }

        with patch("engine.fetcher_screen._fetch", side_effect=lambda url, method, fields: pages[url]):
            view = screen({"phase": "open", "url": "https://agency.example/"})
        self.assertEqual(view["url"], "https://agency.example/index.do")
        self.assertEqual(view["menus"][0]["label"], "금리 조회")

    def test_statistics_menu_ranks_ahead_of_main_news(self):
        html = ('<main><a href="/news">보도자료 더보기</a></main>'
                '<a href="https://stat.agency.go.kr/">통계누리</a>')
        view = screen({"phase": "open", "url": "https://www.agency.go.kr/", "html": html})
        self.assertEqual(view["menus"][0]["label"], "통계누리")

    def test_embedded_menu_json_lists_the_csv_download(self):
        html = """
        <div id="newMenu" data-value='[{"Title":"CSV files for download","Link":{"LinkURL":"/csv/"}}]'></div>
        <div id="pageViewData" data-value='{"PageBlocks":[{"BlockDocuments":[{"Name":"consumers-price-index.csv","DocumentLink":"/files/consumers-price-index.csv"}]}]}'></div>
        """
        home = screen({"phase": "open", "url": "https://stats.example/", "html": html})
        self.assertEqual(home["menus"][0]["label"], "CSV files for download")
        self.assertEqual(home["menus"][0]["action"], "https://stats.example/csv/")
        page = screen({"phase": "open", "url": "https://stats.example/csv/", "html": html})
        self.assertEqual(page["downloads"][0]["url"], "https://stats.example/files/consumers-price-index.csv")
        self.assertIn("consumers-price-index.csv", page["downloads"][0]["label"])
        long_html = """
        <div data-value='{"PageBlocks":[{"BlockDocuments":[{"Name":"Consumers price index: September 2026 quarter – index numbers – CSV","DocumentLink":"/files/consumers-price-index-september-2026-quarter-index-numbers.csv"}]}]}'></div>
        """
        long_page = screen({"phase": "open", "url": "https://stats.example/csv/", "html": long_html})
        self.assertIn("consumers-price-index-september-2026-quarter-index-numbers.csv", long_page["downloads"][0]["label"])
        self.assertLessEqual(len(long_page["downloads"][0]["label"]), 85)

    def test_excel_guide_link_and_newsletter_do_not_hide_the_series_menu(self):
        html = """
        <form action="/searchresults"><input name="st" value=""></form>
        <form class="newsletter-form"><input name="email" value=""></form>
        <a href="/fred-addin">FRED Add-in for Excel</a>
        <a href="/series/CPIAUCSL">Consumer Price Index for All Urban Consumers</a>
        <a href="/v4/excel/KDFQ0100_x2.jsp">엑셀저장</a>
        """
        view = screen({"phase": "open", "url": "https://stats.example/", "html": html})
        self.assertEqual(view["request"]["fields"][0]["name"], "st")
        labels = [item["label"] for item in view["menus"]]
        self.assertIn("FRED Add-in for Excel", labels)
        self.assertIn("Consumer Price Index for All Urban Consumers", labels)
        self.assertEqual([item["url"] for item in view["downloads"]], [
            "https://stats.example/v4/excel/KDFQ0100_x2.jsp"])
        self.assertIn("KDFQ0100_x2.jsp", view["downloads"][0]["label"])

    def test_search_box_does_not_replace_the_release_table(self):
        html = """
        <form action="https://search.example/search"><input name="text" value=""></form>
        <a href="/datadownload/Choose.aspx?rel=H15">Data Download</a>
        <table><tr><th>Instruments</th><th>2026 Dec 17</th></tr><tr><td>1-month</td><td>4.30</td></tr></table>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/releases/h15/", "html": html})
        self.assertEqual(view["request"]["fields"][0]["name"], "text")
        self.assertEqual(view["menus"][0]["label"], "Data Download")
        self.assertEqual(view["tables"][0]["count"], 1)

    def test_download_script_link_and_package_form_are_kept(self):
        package = "rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn&type=package"
        html = f"""
        <form action="https://search.example/search"><input name="text" value=""></form>
        <form method="post" action="/datadownload/Choose.aspx?rel=H15">
          <input type="hidden" name="__VIEWSTATE" value="{'A' * 400}">
          <input type="radio" name="FreqRequest" id="p0" value="{package}" checked>
          <label for="p0">Treasury Constant Maturities [csv, All Observations]</label>
          <input type="submit" name="btnToFormat" value="Format package">
          <input type="submit" name="btnToDownload" value="Go to download">
        </form>
        <a href="/datadownload/Output.aspx?rel=H15&amp;filetype=zip">Download all H15 data as a single XML file [SDMX/ZIP]</a>
        <a href="/datadownload/Output.aspx?{package}">Direct download for automated systems</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/datadownload/Choose.aspx?rel=H15", "html": html})
        self.assertEqual(view["request"]["action"], "https://www.stats.example/datadownload/Choose.aspx?rel=H15")
        self.assertEqual(view["request"]["fields"][0]["name"], "__VIEWSTATE")
        self.assertEqual(len(view["request"]["fields"][0]["value"]), 400)
        freq = next(item for item in view["request"]["fields"] if item["name"] == "FreqRequest")
        self.assertEqual(freq["value"], package)
        button = next(item for item in view["request"]["fields"] if item["name"] == "btnToDownload")
        self.assertEqual(button["value"], "Go to download")
        self.assertTrue(freq["options"][0]["label"].startswith("Treasury Constant Maturities"))
        kinds = sorted(str(item["params"].get("filetype")) for item in view["downloads"])
        self.assertEqual(kinds, ["csv", "zip"])
        self.assertEqual(len({item["label"] for item in view["downloads"]}), 2)
        csv_index = next(index for index, item in enumerate(view["downloads"]) if item["params"].get("filetype") == "csv")
        made = screen({"phase": "screen", "screen": {**view, "route": [
            {"kind": "open", "label": "시작 화면", "url": "https://www.stats.example/releases/h15/"},
            {"kind": "menu", "label": "Data Download", "url": "https://www.stats.example/datadownload/Choose.aspx?rel=H15"},
            {"kind": "query", "label": "Go to download", "url": "https://www.stats.example/datadownload/Choose.aspx?rel=H15"},
        ]}, "download": csv_index, "save_path": "crawled"})
        self.assertLess(len(made["code"].splitlines()), 180)
        self.assertNotIn("pandas", made["code"])
        self.assertIn("# 3. Go to download 조회합니다.", made["code"])
        self.assertIn("process()", made["code"])

    def test_script_built_excel_link_is_listed_from_the_query(self):
        pages = {
            "https://stats.example/prices/table.php?show_by=12_series&period=D&table_key=PET_PRI_SPT_S1_D": (
                '<html><body><table id="table_data"></table>'
                '<script src="js/nav.js"></script></body></html>',
                "https://stats.example/prices/table.php?show_by=12_series&period=D&table_key=PET_PRI_SPT_S1_D",
                "text/html", False),
            "https://stats.example/prices/js/nav.js": (
                "const show_by = getParam('show_by') || '';\n"
                "const period = getParam('period') || '';\n"
                "const table_key = getParam('table_key') || '';\n"
                "const excel_url = 'data/excel/' + show_by + '/' + period + '/' + table_key + '.xlsx';\n",
                "https://stats.example/prices/js/nav.js", "text/javascript", False),
            "https://stats.example/prices/data/excel/12_series/D/PET_PRI_SPT_S1_D.xlsx": (
                "", "https://stats.example/prices/data/excel/12_series/D/PET_PRI_SPT_S1_D.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", False),
        }

        with patch("engine.fetcher_screen._fetch", side_effect=lambda url, method, fields: pages[url]):
            view = screen({"phase": "open", "url": "https://stats.example/prices/table.php?show_by=12_series&period=D&table_key=PET_PRI_SPT_S1_D"})
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/prices/data/excel/12_series/D/PET_PRI_SPT_S1_D.xlsx")
        self.assertEqual(view["downloads"][0]["label"], "PET_PRI_SPT_S1_D.xlsx")
        self.assertTrue(view["downloads"][0]["workbook"])

    def test_long_menu_label_still_opens_the_report_list(self):
        html = ('<a href="/retail/marts/historic_releases.html">'
                'Advance Monthly Retail Trade Reports View all of the prior Advance Monthly '
                'Retail Trade Reports starting from October 1953. Data can be viewed in Excel forms.</a>')
        view = screen({"phase": "open", "url": "https://www.stats.example/retail/data.html", "html": html})
        self.assertEqual(view["downloads"], [])
        self.assertEqual(view["menus"][0]["action"], "https://www.stats.example/retail/marts/historic_releases.html")
        self.assertTrue(view["menus"][0]["label"].startswith("Advance Monthly Retail Trade Reports"))
        self.assertLessEqual(len(view["menus"][0]["label"]), 80)

    def test_same_site_excel_on_another_host_is_listed(self):
        html = """
        <a href="https://www2.stats.example/retail/rs2610.xlsx">October 2026</a>
        <a href="https://other.example/retail/rs2610.xlsx">October 2026</a>
        <a href="/retail/historic_releases.html">Advance reports in Excel</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/retail/data.html", "html": html})
        self.assertEqual([item["url"] for item in view["downloads"]], [
            "https://www2.stats.example/retail/rs2610.xlsx",
        ])
        self.assertTrue(any(item["action"].endswith("historic_releases.html") for item in view["menus"]))

    def test_long_filter_list_still_shows_the_csv_download(self):
        options = "".join(f'<option value="{index}">Theme {index}</option>' for index in range(300))
        html = f"""
        <form action="/statistics"><select name="theme">{options}</select></form>
        <a href="/statistics/rates-and-prices/exchange-rates-daily-parities-2026-12-18">Exchange rates</a>
        <a href="https://webstat.stats.example/export/csv-columns/en/selection/5385698">Download csv</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/statistics", "html": html})
        theme = next(item for item in view["request"]["fields"] if item["name"] == "theme")
        self.assertEqual(len(theme["options"]), 250)
        self.assertEqual(view["downloads"][0]["url"], "https://webstat.stats.example/export/csv-columns/en/selection/5385698")
        self.assertTrue(any(item["label"] == "Exchange rates" for item in view["more_menus"]))

    def test_click_here_download_uses_the_surrounding_sentence(self):
        html = """
        <p>You will find these backgrounds, in only one file, <a href="/export/csv-columns/en/selection/1">by clicking here</a></p>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/rates", "html": html})
        self.assertIn("only one file", view["downloads"][0]["label"])
        self.assertLessEqual(len(view["downloads"][0]["label"]), 85)
        made = screen({"phase": "screen", "screen": view, "download": 0, "save_path": "crawled"})
        self.assertLess(len(made["code"].splitlines()), 180)
        self.assertNotIn("pandas", made["code"])
        self.assertIn("process()", made["code"])
        self.assertIn("# 진입 경로", made["code"])

    def test_repeated_source_row_does_not_hide_the_currency_names(self):
        view = screen({"phase": "open", "url": "https://www.stats.example/rates",
                       "html": '<a href="/export/csv-columns/en/selection/1">Download csv</a>'})
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "fx", "save_path": "crawled"})
        text = (
            "Titre :;Dollar australien (AUD);Dollar des Etats-Unis (USD)\n"
            "Code série :;EXR.D.AUD.EUR.SP00.A;EXR.D.USD.EUR.SP00.A\n"
            "Unité :;Dollar Australien (AUD);Dollar US (USD)\n"
            "Magnitude :;Unités (0);Unités (0)\n"
            "Méthode d'observation :;Moyenne de la période (A);Moyenne de la période (A)\n"
            "Source :;BCE;BCE\n"
            "2026-12-18;1,6548;1,0704\n"
            "2026-12-17;1,6631;1,0711\n"
            "2026-12-16;1,6700;1,0720\n"
        )
        self._run(made["code"], text)
        path = Path(self.folder) / "crawled" / "fx.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["Dollar des Etats-Unis (USD)"], "1,0704")
        self.assertEqual(rows[-1]["Dollar australien (AUD)"], "1,6700")
        self.assertEqual(len(rows), 3)

    def test_wordpress_json_does_not_replace_the_zip_download(self):
        url = "https://stats.example/dataset/hotline"
        html = """
        <link rel="alternate" type="application/json" href="https://stats.example/wp-json/wp/v2/posts/1">
        <a href="/uploads/Statistical-tables.zip">Tables</a>
        """
        with patch("engine.fetcher_screen._fetch", return_value=(html, url, "text/html", False)) as fetch:
            view = screen({"phase": "open", "url": url})
        fetch.assert_called_once_with(url, "GET", None)
        self.assertIsNone(view.get("api"))
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/uploads/Statistical-tables.zip")
        made = screen({"phase": "screen", "screen": view, "download": 0, "save_path": "crawled"})
        self.assertNotIn("pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 180)
        self.assertIn("process()", made["code"])

    def test_zip_link_with_spaces_is_listed(self):
        html = """
        <a href="/en/statistiques/fichier/9189497/Donn%C3%A9es Compl%C3%A9mentaires IR IPC novembre 2026.zip">Données (zip, 42 Ko)</a>
        <a href="/en/statistiques">Statistics</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/en/statistiques/9189497", "html": html})
        self.assertEqual(view["downloads"][0]["url"],
                         "https://www.stats.example/en/statistiques/fichier/9189497/Donn%C3%A9es%20Compl%C3%A9mentaires%20IR%20IPC%20novembre%202026.zip")
        self.assertIn("zip", view["downloads"][0]["label"].lower())

    def test_web_manifest_is_not_followed_as_the_catalog(self):
        page = "https://catalogue.stats.example/en/catalogue/recherche"
        pages = {
            page: (
                '<html><head><link rel="manifest" href="/manifest.json"></head>'
                '<body><div id="root"></div><script src="/assets/index.js"></script></body></html>',
                page, "text/html", False),
            "https://catalogue.stats.example/manifest.json": (
                '{"name":"catalog"}',
                "https://catalogue.stats.example/manifest.json", "application/json", False),
            "https://catalogue.stats.example/assets/index.js": (
                "console.log('catalog')",
                "https://catalogue.stats.example/assets/index.js", "text/javascript", False),
        }

        with patch("engine.fetcher_screen._fetch", side_effect=lambda url, method, fields: pages[url]):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["url"], page)
        self.assertIsNone(view.get("api"))
        self.assertEqual(view["downloads"], [])

    def test_script_json_lists_the_series_menu(self):
        html = """
        <html lang="en"><body>
        <a href="/statistics">Statistics</a>
        <script type="application/json">{"result":[{"title":"Euro short-term rate - Monthly average","url":"/statistics/timeseries/FLOW/KEY.WT"}]}</script>
        </body></html>
        """
        view = screen({"phase": "open", "url": "https://stats.example/statistics/search/RATES", "html": html})
        self.assertEqual(view["menus"][0]["label"], "Euro short-term rate - Monthly average")
        self.assertEqual(view["menus"][0]["action"], "https://stats.example/statistics/timeseries/FLOW/KEY.WT")
        self.assertTrue(any(item["label"] == "Statistics" for item in view["menus"]))

    def test_base_script_lists_the_series_csv(self):
        page = "https://stats.example/statistics/timeseries/FLOW/KEY.WT"
        pages = {
            page: (
                '<html lang="en"><head><base href="/"></head><body>'
                '<script src="main.js"></script></body></html>',
                page, "text/html", False),
            "https://stats.example/main.js": (
                'import{a}from"./chunk-config.js";',
                "https://stats.example/main.js", "text/javascript", False),
            "https://stats.example/chunk-config.js": (
                'const root = "/rest/data"; const api = "https://api.stats.example";',
                "https://stats.example/chunk-config.js", "text/javascript", False),
            "https://api.stats.example/rest/data/FLOW/KEY.WT?format=csv&lang=en": (
                "date,value\n2026-11,1.9\n",
                "https://api.stats.example/rest/data/FLOW/KEY.WT?format=csv&lang=en",
                "text/csv", False),
        }

        with patch("engine.fetcher_screen._fetch", side_effect=lambda url, method, fields: pages[url]):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["url"], "https://api.stats.example/rest/data/FLOW/KEY.WT")
        self.assertEqual(view["downloads"][0]["params"].get("format"), "csv")
        self.assertEqual(view["downloads"][0]["params"].get("lang"), "en")
        made = screen({"phase": "screen", "screen": {**view, "route": [
            {"kind": "open", "label": "시작 화면", "url": "https://stats.example/statistics"},
            {"kind": "menu", "label": "Euro short-term rate", "url": page},
        ]}, "download": 0, "save_path": "crawled"})
        self.assertLess(len(made["code"].splitlines()), 180)
        self.assertNotIn("pandas", made["code"])
        self.assertIn("process()", made["code"])
        self.assertIn("# 진입 경로", made["code"])

    def test_csv_guide_page_stays_a_menu(self):
        html = """
        <a href="/en/service/xml-and-csv-files">XML and CSV files</a>
        <a href="/en/statistics/time-series">Time series and real-time data</a>
        <a href="/resource/blob/matchingtabelle-zeitreihenschluessel-data.xlsx">Important note</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/en/statistics", "html": html})
        self.assertEqual([item["url"] for item in view["downloads"]], [
            "https://www.stats.example/resource/blob/matchingtabelle-zeitreihenschluessel-data.xlsx"])
        labels = [item["label"] for item in view["menus"]]
        self.assertIn("XML and CSV files", labels)
        self.assertIn("Time series and real-time data", labels)

    def test_search_item_box_does_not_hide_the_topic_menu(self):
        html = """
        <form action="/SiteGlobals/Forms/Suche/EN/Servicesuche_Formular.html">
          <input type="hidden" name="pageLocale" value="en">
          <label for="search-item">Search item</label>
          <input id="search-item" name="templateQueryString">
        </form>
        <a href="/EN/Themes/Economy/Prices/_node.html">Prices</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/EN/Themes/_node.html", "html": html})
        self.assertEqual(view["menus"][0]["label"], "Prices")
        self.assertEqual(view["more_menus"], [])
        self.assertEqual(view["request"]["fields"][-1]["name"], "templateQueryString")

    def test_rss_link_stays_a_menu_beside_the_price_page(self):
        html = """
        <a href="/en/rss/statistics.xml">Statistics RSS</a>
        <a href="/en/statistics/pi/index.htm">Prices</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/en/statistics/index.htm", "html": html})
        self.assertEqual(view["downloads"], [])
        self.assertIn("Prices", [item["label"] for item in view["menus"]])
        self.assertIn("Statistics RSS", [item["label"] for item in view["menus"]])

    def test_excel_report_links_keep_the_table_name(self):
        html = """
        <article>
          <span>Subgroup Index for Japan</span><span>Monthly</span>
          <a href="/stat-search/file-download?statInfId=000040541438&amp;fileKind=4">EXCEL Report</a>
        </article>
        <article>
          <span>Subgroup Index for Japan</span><span>Annual Average</span>
          <a href="/stat-search/file-download?statInfId=000040541439&amp;fileKind=4">EXCEL Report</a>
        </article>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/files", "html": html})
        labels = [item["label"] for item in view["downloads"]]
        self.assertEqual(len(labels), 2)
        self.assertIn("Monthly", labels[0])
        self.assertIn("Annual Average", labels[1])
        self.assertNotEqual(labels[0], labels[1])
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "cpi", "save_path": "crawled"})
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 140)

    def test_query_file_name_lists_the_workbook_and_keeps_menus(self):
        html = """
        <form id="feedback-form-container">
          <input type="hidden" name="feedback-form-type" value="footer">
          <textarea name="description"></textarea>
          <input name="name"><input name="email">
        </form>
        <a href="/economy/inflation">Inflation and price indices</a>
        <a href="/file?uri=/economy/cpi/current/consumerpriceinflation.xlsx">xlsx (2.9 MB)</a>
        <a href="/file?uri=/economy/cpi/current/cpirereferenceddata.xls">Re-referencing of the CPI</a>
        """
        view = screen({"phase": "open", "url": "https://www.ons.example/economy/cpi", "html": html})
        self.assertIsNone(view["request"])
        self.assertEqual(view["menus"][0]["label"], "Inflation and price indices")
        names = [str((item.get("params") or {}).get("uri") or "").rsplit("/", 1)[-1] for item in view["downloads"]]
        self.assertEqual(names, ["consumerpriceinflation.xlsx", "cpirereferenceddata.xls"])
        self.assertIn("consumerpriceinflation.xlsx", view["downloads"][0]["label"])
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "cpi", "save_path": "crawled"})
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 140)

    def test_feedback_form_does_not_hide_the_sales_menu(self):
        html = """
        <form><textarea name="message"></textarea></form>
        <a href="/retail/sales.html">Monthly Retail Sales</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/retail/index.html", "html": html})
        self.assertIsNone(view["request"])
        self.assertEqual(view["menus"][0]["label"], "Monthly Retail Sales")
        self.assertEqual(view["more_menus"], [])

    def test_duplicate_download_labels_keep_the_file_name(self):
        title = "Estimates of Monthly Retail and Food Services Sales by Kind of Business: January 1992"
        html = (
            f'<a href="/benchmark/2026/excel/benchsales26.xlsx">{title}</a>'
            f'<a href="/benchmark/2025/excel/benchsales25.xlsx">{title}</a>'
        )
        view = screen({"phase": "open", "url": "https://www.stats.example/retail/mrts/historic_releases.html", "html": html})
        labels = [item["label"] for item in view["downloads"]]
        self.assertEqual(len(labels), 2)
        self.assertTrue(all(len(label) <= 85 for label in labels))
        self.assertIn("benchsales26.xlsx", labels[0])
        self.assertIn("benchsales25.xlsx", labels[1])

    def test_excel_workbook_keeps_the_first_year_sheet(self):
        import io
        from openpyxl import Workbook
        book = Workbook()
        latest = book.active
        latest.title = "2026"
        latest.append(["Kind of Business", "Jan. 2026", "Feb. 2026"])
        latest.append(["Retail and food services sales, total", 640890, 625789])
        latest.append(["Retail sales", 520424, 501406])
        older = book.create_sheet("2016")
        older.append(["Kind of Business", "Jan. 2016", "Feb. 2016", "Mar. 2016"])
        older.append(["Retail and food services sales, total", 1, 2, 3])
        older.append(["Retail sales", 4, 5, 6])
        raw = io.BytesIO()
        book.save(raw)
        view = {"url": "https://www.stats.example/retail/sales.html", "downloads": [{
            "label": "Retail sales", "url": "https://www.stats.example/retail/mrtssales92-present.xlsx",
            "method": "GET", "params": {}}]}
        made = screen({"phase": "screen", "screen": view, "job": "retail", "save_path": "crawled", "period_mode": "current"})
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 140)
        self._run(made["code"], raw.getvalue())
        with open(os.path.join(self.folder, "crawled", "retail.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[2][:2], ["Retail and food services sales, total", "640890"])

    def test_xml_parent_date_stays_when_the_rate_uses_the_same_attribute(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<Report>
  <period value="2026-12-18"><rate_Collection>
    <rate name="EUR-USD"><exr value="1.0704" /></rate>
    <rate name="EUR-AUD"><exr value="1.6548" /></rate>
    <rate name="EUR-GBP"><exr value="0.83648" /></rate>
    <rate name="EUR-LTL"><exr value="" /></rate>
  </rate_Collection></period>
  <period value="2026-12-17"><rate_Collection>
    <rate name="EUR-USD"><exr value="1.0711" /></rate>
    <rate name="EUR-AUD"><exr value="1.6500" /></rate>
    <rate name="EUR-GBP"><exr value="0.83500" /></rate>
    <rate name="EUR-LTL"><exr value="" /></rate>
  </rate_Collection></period>
</Report>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 8)
        self.assertTrue(any(row["name"] == "EUR-USD" and "1.0704" in row.values() and "2026-12-18" in row.values() for row in rows))
        self.assertTrue(any(row["name"] == "EUR-GBP" and "0.83500" in row.values() and "2026-12-17" in row.values() for row in rows))
        empty = next(row for row in rows if row["name"] == "EUR-LTL" and "2026-12-18" in row.values())
        self.assertEqual(empty.get("value"), "")
        self.assertEqual(empty.get("value_2"), "2026-12-18")

    def test_xml_empty_attribute_does_not_stop_the_rate_rows(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<Report>
  <Rate currency="USD" note="" value="1.0704" />
  <Rate currency="AUD" note="" value="1.6548" />
</Report>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["currency"], row["value"]) for row in rows], [
            ("USD", "1.0704"),
            ("AUD", "1.6548"),
        ])

    def test_xml_attribute_values_are_saved_when_leaf_text_is_empty(self):
        body = """<?xml version="1.0" encoding="utf-8"?>
<Report title="Exchange rates 18 Dec 2026">
  <Title Title="Australian dollar">
    <Currency CURRENCY="AUD"><Day day="18 Dec 2026"><Cell value="1.6548" /></Day></Currency>
  </Title>
  <Title Title="US dollar">
    <Currency CURRENCY="USD"><Day day="18 Dec 2026"><Cell value="1.0704" /></Day></Currency>
  </Title>
</Report>
"""
        view = {"url": "https://stats.example/rates.xml", "downloads": [{
            "label": "응답 파일", "url": "https://stats.example/rates.xml", "method": "GET", "params": {}, "media": "application/xml"}]}
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "period_mode": "current"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["Title"], row["CURRENCY"], row["day"], row["value"]) for row in rows], [
            ("Australian dollar", "AUD", "18 Dec 2026", "1.6548"),
            ("US dollar", "USD", "18 Dec 2026", "1.0704"),
        ])

    def test_language_switch_does_not_block_the_workbook_download(self):
        html = """
        <form class="language-switcher">
          <label for="lang-switcher">Sprache wählen</label>
          <select id="lang-switcher" name="language">
            <option value="/de/prices">DE</option>
            <option value="/fr/prices">FR</option>
          </select>
        </form>
        <a href="/hub/api/dam/assets/37071049/master">xlsx</a>
        """
        view = screen({"phase": "open", "url": "https://stats.example/de/prices", "html": html})
        self.assertIsNone(view["request"])
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/hub/api/dam/assets/37071049/master")
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "cpi", "save_path": "crawled"})
        self.assertIn("process()", made["code"])
        self.assertNotIn("language", made["code"])

    def test_xlsx_label_lists_extensionless_dam_file(self):
        html = """
        <main>
          <a href="/hub/api/dam/assets/37071049/master">Total index on every base year</a>
          <ul>
            <li>LIK, Total index on every base since 1914. This dataset presents the total index of consumer prices on every available base year and is recommended for indexing money values.
              <a href="/hub/api/dam/assets/37071049/master">xlsx</a>
            </li>
          </ul>
          <a href="/topics/prices">Prices</a>
        </main>
        """
        view = screen({"phase": "open", "url": "https://stats.example/consumer-prices", "html": html})
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/hub/api/dam/assets/37071049/master")
        self.assertEqual(view["downloads"][0].get("media"),
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "cpi", "save_path": "crawled"})
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 140)

    def test_read_more_download_heading_survives_long_survey_menu(self):
        links = "".join(f'<a href="/surveys/{i}">Statistics survey {i}</a>' for i in range(90))
        html = links + """
        <main>
          <h2>Downloads / Links</h2>
          <a href="/surveys/lik/downloads">Read more</a>
        </main>
        """
        view = screen({"phase": "open", "url": "https://stats.example/surveys/lik", "html": html})
        labels = [item["label"] for item in (view["menus"] or view["more_menus"])]
        self.assertIn("Downloads / Links", labels)
        self.assertTrue(any(item["action"].endswith("/surveys/lik/downloads")
                            for item in (view["menus"] or view["more_menus"])))

    def test_excel_query_page_stays_a_menu(self):
        html = """
        <a href="/tables/today/?output=Excel">Latest exchange rates (Excel)</a>
        <a href="/tables/today.xlsx">Latest exchange rates workbook</a>
        """
        view = screen({"phase": "open", "url": "https://stats.example/exchange-rates", "html": html})
        self.assertEqual([item["url"] for item in view["downloads"]], ["https://stats.example/tables/today.xlsx"])
        self.assertIn("Latest exchange rates (Excel)", [item["label"] for item in view["menus"]])

    def test_xml_query_link_is_listed_without_a_file_extension(self):
        html = """
        <a href="/reports/rates.aspx?report=today&amp;output=xml">Latest exchange rates (xml)</a>
        <a href="/reports/rates.aspx?report=today&amp;output=pdf">Latest exchange rates (pdf)</a>
        """
        view = screen({"phase": "open", "url": "https://stats.example/exchange-rates", "html": html})
        self.assertEqual(len(view["downloads"]), 1)
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/reports/rates.aspx")
        self.assertEqual(view["downloads"][0]["params"], {"report": "today", "output": "xml"})
        self.assertIn("xml", view["downloads"][0]["label"].lower())

    def test_octet_stream_csv_name_is_read_as_csv(self):
        from engine.fetcher_screen import _download_media
        self.assertEqual(_download_media("https://stats.example/database/report.csv", "application/octet-stream"), "text/csv")
        self.assertEqual(_download_media("https://stats.example/table.xlsx", "application/octet-stream"),
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertEqual(_download_media("https://stats.example/page", "application/octet-stream"), "application/octet-stream")

    def test_semicolon_csv_keeps_commas_inside_cells(self):
        body = (
            "pathname;filesize;variables\n"
            "adopt.px;12;Year [time], Country of birth [code], Age [code]\n"
            "adopt.px;12;År [time], Födelseland [code], Ålder [code]\n"
            "income.px;8;Year [time], Income [code]\n"
        )
        view = {"url": "https://stats.example/report.csv", "downloads": [{
            "label": "report.csv", "url": "https://stats.example/report.csv", "method": "GET", "params": {}, "media": "text/csv"}]}
        made = screen({"phase": "screen", "screen": view, "job": "report", "save_path": "crawled"})
        self._run(made["code"], body)
        with open(os.path.join(self.folder, "crawled", "report.csv"), encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ["pathname", "filesize", "variables"])
        self.assertEqual(rows[1], ["adopt.px", "12", "Year [time], Country of birth [code], Age [code]"])
        self.assertEqual(len(rows), 4)

    def test_custom_element_json_keeps_the_short_statistics_menu(self):
        tiles = "".join(
            f'<news-tile link=\'{{"text":"Rates stay stable after release {index}","url":"/news/{index}"}}\'></news-tile>'
            for index in range(90)
        )
        html = f"""
        <site-header navigation='{{"primary":[{{"header":{{"text":"Data and statistics","url":"/data-and-statistics"}}}}]}}'></site-header>
        <info-box message='{{"header":"Exchange rates","link":{{"text":"Read more","url":"/statistics/exchange-rates"}}}}'></info-box>
        <page-link href="/statistics/official-rates" label="Official interest rates"></page-link>
        <nav-jump links='[{{"text":"Market data","url":"market-data"}}]'></nav-jump>
        {tiles}
        """
        view = screen({"phase": "open", "url": "https://bank.example/statistics", "html": html})
        labels = [item["label"] for item in view["menus"]]
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertIn("Exchange rates", labels)
        self.assertIn("Official interest rates", labels)
        self.assertIn("Data and statistics", labels)
        self.assertEqual(actions["Exchange rates"], "https://bank.example/statistics/exchange-rates")
        self.assertEqual(actions["Data and statistics"], "https://bank.example/data-and-statistics")
        self.assertNotIn("https://bank.example/statistics/market-data", actions.values())
        self.assertLessEqual(len(view["menus"]), 80)
        self.assertLess(labels.index("Exchange rates"), labels.index("Rates stay stable after release 0"))

    def test_pxweb_tree_menu_opens_the_folder(self):
        html = """
        <html><body>
          <a href="javascript:__doPostBack('ctl00$ContentPlaceHolderMain$TableOfContent1$MenuNavigationTree','pSTART__PR')">Prices and Consumption</a>
          <a href="javascript:__doPostBack('ctl00$ContentPlaceHolderMain$TableOfContent1$MenuNavigationTree','pSTART__PR\\START__PR__PR0101')">Consumer Price Index (CPI)</a>
        </body></html>
        """
        view = screen({"phase": "open", "url": "https://stats.example/pxweb/en/ssd/", "html": html})
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(actions["Prices and Consumption"], "https://stats.example/pxweb/en/ssd/START__PR/")
        self.assertEqual(actions["Consumer Price Index (CPI)"], "https://stats.example/pxweb/en/ssd/START__PR__PR0101/")

    def test_linked_pxweb_database_on_another_host_is_a_menu(self):
        html = """
        <a href="//px.stats.example/pxweb/en/Economy/">Economy</a>
        <a href="https://other.example/about">About</a>
        <a href="https://files.example/data.csv">CSV</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/stat-bank", "html": html})
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(actions["Economy"], "https://px.stats.example/pxweb/en/Economy/")
        self.assertNotIn("About", actions)
        self.assertEqual(view["downloads"], [])

    def test_linked_statistics_portal_on_another_host_is_a_menu(self):
        html = """
        <a href="https://trade.stats.example/">수출입무역통계</a>
        <a href="https://other.example/about">About</a>
        """
        view = screen({"phase": "open", "url": "https://www.stats.example/", "html": html})
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(actions["수출입무역통계"], "https://trade.stats.example/")
        self.assertNotIn("About", actions)

    def test_script_menu_load_keeps_the_quoted_page(self):
        html = """
        <a href="javascript:ets_f_prccMenuLoad('/cts/hmpg/openETS0100018Q.do');">수출입 총괄</a>
        <a href="javascript:void(0)">수출입 통계</a>
        """
        view = screen({"phase": "open", "url": "https://trade.stats.example/cts/index.do", "html": html})
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(actions["수출입 총괄"], "https://trade.stats.example/cts/hmpg/openETS0100018Q.do")
        self.assertNotIn("수출입 통계", actions)

    def test_ods_download_keeps_the_displayed_cell_text(self):
        import io
        import zipfile
        content = """<?xml version="1.0" encoding="UTF-8"?>
        <office:document-content
          xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
          xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
          xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
          <office:body><office:spreadsheet>
            <table:table table:name="CPI">
              <table:table-row>
                <table:table-cell><text:p>Year / Month</text:p></table:table-cell>
                <table:table-cell office:value-type="float" office:value="104"><text:p>104,0</text:p></table:table-cell>
                <table:table-cell table:number-columns-repeated="40"/>
              </table:table-row>
              <table:table-row>
                <table:table-cell><text:p>Nov.26</text:p></table:table-cell>
                <table:table-cell office:value-type="float" office:value="3.1"><text:p>3,1</text:p></table:table-cell>
              </table:table-row>
              <table:table-row table:number-rows-repeated="1000"/>
            </table:table>
          </office:spreadsheet></office:body>
        </office:document-content>
        """
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
            archive.writestr("content.xml", content)
        html = '<a href="/fileadmin/pages/214/CPI.ods">Consumer price indices from 1990 up to now (.ods)</a>'
        view = screen({"phase": "open", "url": "https://stats.example/cpi", "html": html})
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/fileadmin/pages/214/CPI.ods")
        made = screen({"phase": "screen", "screen": view, "download": 0, "job": "cpi", "save_path": "crawled"})
        self.assertNotIn("import pandas", made["code"])
        self.assertIn("content.xml", made["code"])
        self.assertLess(len(made["code"].splitlines()), 120)
        self._run(made["code"], raw.getvalue())
        with open(os.path.join(self.folder, "crawled", "cpi.csv"), encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[1], ["Year / Month", "104,0"])
        self.assertEqual(rows[2], ["Nov.26", "3,1"])
        self.assertEqual(len(rows), 3)

    def test_same_site_iframe_table_is_read_with_the_parent_referer(self):
        parent = """
        <html><body>
          <h1>Consumer price index</h1>
          <iframe src="/bddXplorer/htdocs/table.jsp?id=1"></iframe>
        </body></html>
        """
        frame = """
        <html><body>
          <table>
            <tr><th>Area</th><th>November 2026</th></tr>
            <tr><td>PT: Portugal</td><td>104,019</td></tr>
            <tr><td>1: Continent</td><td>104,000</td></tr>
          </table>
        </body></html>
        """

        def fake(url, method, fields, referer=None):
            if "table.jsp" in url:
                if referer != "https://stats.example/indicator":
                    return "<html><body>home</body></html>", "https://stats.example/", "text/html", False
                return frame, url, "text/html", False
            return parent, "https://stats.example/indicator", "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake):
            view = screen({"phase": "open", "url": "https://stats.example/indicator"})
        self.assertEqual(view["tables"][0]["rows"][0][1], "104,019")
        self.assertEqual(view.get("table_url"), "https://stats.example/bddXplorer/htdocs/table.jsp?id=1")
        made = screen({"phase": "screen", "screen": view, "job": "cpi", "save_path": "crawled", "source_mode": "html"})
        self.assertIn("https://stats.example/bddXplorer/htdocs/table.jsp?id=1", made["code"])
        self.assertIn("https://stats.example/indicator", made["code"])
        self.assertIn("Referer", made["code"])

    def test_default_port_and_document_download_stay_files(self):
        html = """
        <a href="https://stats.example:/files/report">Quarterly accounts</a>
        <a href="https://stats.example:443/statistics?p_p_id=documents_WAR_publicationsportlet_INSTANCE_abc&amp;_documents_WAR_publicationsportlet_INSTANCE_abc_javax.faces.resource=document&amp;_documents_WAR_publicationsportlet_INSTANCE_abc_ln=downloadResources&amp;_documents_WAR_publicationsportlet_INSTANCE_abc_documentID=12">Consumer Price Index</a>
        <a href="https://stats.example:443/statistics?p_p_id=documents_WAR_publicationsportlet_INSTANCE_abc&amp;_documents_WAR_publicationsportlet_INSTANCE_abc_javax.faces.resource=document&amp;_documents_WAR_publicationsportlet_INSTANCE_abc_ln=downloadResources&amp;_documents_WAR_publicationsportlet_INSTANCE_abc_documentID=13">Monthly table</a>
        """
        view = screen({"phase": "open", "url": "https://stats.example/publication", "html": html})
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(actions["Quarterly accounts"], "https://stats.example/files/report")
        self.assertEqual(len(view["downloads"]), 2)
        self.assertTrue(view["downloads"][0]["url"].startswith("https://stats.example/statistics?"))
        self.assertNotIn(":443", view["downloads"][0]["url"])

        page = "https://stats.example/publication"

        def fake(url, method, fields, referer=None):
            if "documentID=12" in url:
                return "%PDF-1.7", url, "application/pdf", False
            if "documentID=13" in url:
                self.assertEqual(referer, page)
                return "PK", url, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", False
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake):
            live = screen({"phase": "open", "url": page})
        self.assertEqual([item["label"] for item in live["downloads"]], ["Monthly table"])
        self.assertEqual(
            live["downloads"][0]["media"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        made = screen({"phase": "screen", "screen": live, "job": "cpi", "save_path": "crawled"})
        self.assertIn("openpyxl", made["code"])
        self.assertNotIn("pandas", made["code"])
        self.assertIn("process()", made["code"])

    def test_download_button_zip_keeps_xml_rates(self):
        import io
        import zipfile
        xml = """<REFERENTNI_TECAJEVI_ESB>
          <item><datum>18.12.2026</datum><oznaka_valute>USD</oznaka_valute><tecaj>1.0704</tecaj></item>
          <item><datum>18.12.2026</datum><oznaka_valute>KRW</oznaka_valute><tecaj>1439.74</tecaj></item>
        </REFERENTNI_TECAJEVI_ESB>"""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("DailyECBReferenceRates_18122026.xml", xml)
        page = "https://stats.example/rates"
        html = """
        <button onclick="downloadFile('https://stats.example/rates?p_p_resource_id=downloadDataURL');">Download latest data</button>
        <table><tr><th>Label</th><th>Rate</th></tr><tr><td>USD</td><td>1.0704</td></tr></table>
        """

        def fake(url, method, fields, referer=None):
            if (fields or {}).get("p_p_resource_id") == "downloadDataURL":
                self.assertEqual(referer, page)
                return buffer.getvalue(), url, "application/zip", True
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._zip_xml_only", return_value=True):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["media"], "application/zip")
        self.assertTrue(view["downloads"][0]["zip_xml"])
        self.assertIn("downloadDataURL", view["downloads"][0]["params"].get("p_p_resource_id", ""))
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled"})
        self.assertIn("zipfile", made["code"])
        self.assertNotIn("import pandas", made["code"])
        self.assertLess(len(made["code"].splitlines()), 240)
        self._run(made["code"], buffer.getvalue())
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([(row["oznaka_valute"], row["tecaj"], row["datum"]) for row in rows], [
            ("USD", "1.0704", "18.12.2026"),
            ("KRW", "1439.74", "18.12.2026"),
        ])

    def test_icon_only_release_link_uses_the_nearby_title(self):
        releases = "".join(
            f'<li><div class="notice-title">Consumer Price Indices, release {index}</div>'
            f'<a href="/release/{index}"><svg></svg></a></li>'
            for index in range(90)
        )
        html = f'<nav><a href="/prices">Prices</a></nav><ul>{releases}</ul>'
        view = screen({"phase": "open", "url": "https://stats.example/cpi", "html": html})
        labels = [item["label"] for item in view["menus"]]
        actions = {item["label"]: item["action"] for item in view["menus"]}
        self.assertIn("Prices", labels)
        self.assertEqual(actions["Consumer Price Indices, release 0"], "https://stats.example/release/0")
        self.assertLess(labels.index("Prices"), labels.index("Consumer Price Indices, release 0"))
        self.assertLessEqual(len(labels), 80)
        self.assertNotIn("https://stats.example/release/89", actions.values())

    def test_pxweb_query_keeps_long_state_and_excel_choice(self):
        state = "A" * 9000
        name = "ctl00$ContentPlaceHolderMain$VariableSelector1$VariableSelectorValueSelect$ValuesListBox"
        html = f"""
        <form method="post" action="/pxweb/en/table.px">
          <input type="hidden" name="__VIEWSTATE" value="{state}">
          <select name="{name}" multiple>
            <option value="2026M11" selected>2026M11</option>
          </select>
          <input type="submit" name="ctl00$ContentPlaceHolderMain$ButtonViewTable" value="Show table">
        </form>
        """
        view = screen({"phase": "open", "url": "https://data.example/pxweb/en/table.px", "html": html})
        fields = {item["name"]: item for item in view["request"]["fields"]}
        self.assertEqual(fields["__VIEWSTATE"]["value"], state)
        self.assertEqual(fields[name]["value"], ["2026M11"])
        result = """
        <table><tr><th>month</th><th>index</th></tr><tr><td>2026M11</td><td>169.2</td></tr></table>
        <input id="xlsx" type="radio" name="save" value="/pxweb/en/table.px/table/tableViewLayout1/?downloadfile=FileTypeExcelX">
        <label for="xlsx">Excel (xlsx)</label>
        """
        shown = screen({"phase": "open", "url": "https://data.example/pxweb/en/table.px/table/tableViewLayout1/", "html": result})
        self.assertEqual(shown["downloads"][0]["label"], "Excel (xlsx)")
        self.assertIn("downloadfile", shown["downloads"][0]["params"])
        self.assertEqual(shown["downloads"][0]["params"]["downloadfile"], "FileTypeExcelX")

    def test_page_json_records_become_the_data_request(self):
        html = """
        <html><body>
        <script id="__NEXT_DATA__" type="application/json">
        {"props":{"pageProps":{"serverData":{"rates":{
          "USD":[{"code":"USD","rate":"1.0704","imported":"2026-12-18"},{"code":"USD","rate":"1.0711","imported":"2026-12-17"}],
          "GBP":[{"code":"GBP","rate":"0.83648","imported":"2026-12-18"},{"code":"GBP","rate":"0.83710","imported":"2026-12-17"}]
        }}}}}
        </script>
        <p>환율</p>
        </body></html>
        """
        view = screen({"phase": "open", "url": "https://bank.example/en/currency-exchange", "html": html})
        self.assertEqual(view["api"]["embed"], "json")
        self.assertEqual(view["api"]["url"], "https://bank.example/en/currency-exchange")
        made = screen({"phase": "screen", "screen": view, "job": "rates"})
        self.assertIn("EMBED = 'json'", made["code"])
        self.assertIn("__NEXT_DATA__", made["code"])
        self.assertIn("def process():", made["code"])

    def test_challenge_shell_reads_the_rendered_menu(self):
        url = "https://stats.example/"
        shell = (
            '<html><head><script src="/_Incapsula_Resource?SWJIYLWA=1"></script></head>'
            "<body></body></html>"
        )
        rendered = '<a href="/cpi">Consumer Price Index</a>'
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["menus"][0]["label"], "Consumer Price Index")
        self.assertIn("브라우저에서 그린 화면", view["notes"][0])

    def test_challenge_iframe_is_not_left_as_a_menu(self):
        url = "https://stats.example/cpi"
        shell = (
            '<html><body><iframe src="/_Incapsula_Resource?SWUDNSAI=31">'
            "Request unsuccessful. Incapsula incident ID: 1</iframe></body></html>"
        )
        rendered = '<a href="/cpi.zip">Excel</a>'
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render, patch(
                "engine.fetcher_screen._mark_browser_files", side_effect=lambda downloads: downloads):
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/cpi.zip")
        self.assertNotIn("Incapsula", view["menus"][0]["label"] if view["menus"] else "")

    def test_challenge_zip_uses_the_browser_file(self):
        url = "https://stats.example/cpi.zip"
        shell = '<html><body>Request unsuccessful. Incapsula incident ID: 1</body></html>'
        blob = b"PK\x03\x04zip"
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._browser_file", return_value=(blob, "application/zip")) as fetch:
            view = screen({"phase": "query", "url": url, "method": "GET", "fields": {}})
        fetch.assert_called_once_with(url)
        self.assertEqual(view["downloads"][0]["url"], url)
        self.assertEqual(view["downloads"][0]["media"], "application/zip")

    def test_html_page_named_xlsx_is_not_a_workbook(self):
        page = "https://bank.example/downloads"
        listing = (
            '<a href="/downloads">Download Information from XLSX Data Files</a>'
            '<a href="/rates">Current rates</a>'
        )
        rendered = listing + '<a href="/2026/december">Download information from xlsx data files</a>'
        pages = {
            page: (listing, page, "text/html", False),
            "https://bank.example/downloads": (listing, page, "text/html", False),
        }

        def fake(url, method, fields, referer=None):
            return pages.get(url, (listing, url, "text/html", False))

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": page})
        render.assert_called_once_with(page)
        self.assertEqual(view["downloads"], [])
        self.assertIn(
            "https://bank.example/2026/december",
            [item["action"] for item in view["menus"]],
        )
        self.assertFalse(any("파일 주소를 찾았습니다" in note for note in view["notes"]))

    def test_sheet_button_lists_the_clicked_workbook(self):
        page = "https://stats.example/cpi"
        html = (
            "<html><body><a href='/cpi'>소비자물가</a>"
            "<button aria-label='데이터 다운로드'>데이터 다운로드</button>"
            "<span>XLSX • 396 KB</span></body></html>"
        )
        book = "https://stats.example/api/export/16"
        item = {
            "label": "CPI.xlsx", "url": book, "method": "GET", "params": {},
            "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "workbook": True,
        }

        def fake(url, method, fields, referer=None):
            if url == book:
                return ("PK", book, item["media"], True)
            return (html, page, "text/html", False)

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=html), patch(
                "engine.fetcher_screen._button_downloads", return_value=[item]) as clicked:
            view = screen({"phase": "open", "url": page})
        clicked.assert_called_once_with(page)
        self.assertEqual(view["downloads"][0]["url"], book)
        self.assertEqual(view["downloads"][0]["label"], "CPI.xlsx")
        self.assertTrue(any("받기 단추" in note for note in view["notes"]))

    def test_long_script_shell_reads_the_rendered_excel(self):
        url = "https://stats.example/cpi"
        shell = "<html><body><main></main>" + ("<script src='/app.js'></script>" * 3) + ("<!-- pad -->" * 2000) + "</body></html>"
        rendered = '<a href="/cpi.xlsx">Download all in Excel</a>'
        self.assertGreater(len(shell), 20000)
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/cpi.xlsx")
        self.assertTrue(any("브라우저에서 그린 화면" in note for note in view["notes"]))

    def test_file_download_column_reads_the_rendered_workbook(self):
        url = "https://stats.example/cpi"
        shell = (
            "<html><body><a href='/home'>Home</a>"
            "<p>File Download</p><div id='dataset1'></div>"
            "<script src='/list.js'></script></body></html>"
        )
        rendered = '<a href="/cpi.xlsx">Click here to download file</a>'
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["downloads"][0]["url"], "https://stats.example/cpi.xlsx")
        self.assertTrue(any("브라우저에서 그린 화면" in note for note in view["notes"]))

    def test_script_rate_table_is_read_with_das_common(self):
        url = "https://bank.example/statistics/exchange-rate.html"
        shell = (
            "<html><body><a href='/statistics'>Statistics</a>"
            "<p>Daily Foreign Exchange Rate Excel Download</p>"
            "<script src='/rates.js'></script></body></html>"
        )
        rendered = (
            "<html><body><a href='/statistics'>Statistics</a>"
            "<table id='fx'><tr><th>Period</th><th>Selling</th></tr>"
            "<tr><td>18 Dec 2026</td><td>34.2455</td></tr></table>"
            "</body></html>"
        )
        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["via"], "selenium")
        self.assertEqual(view["tables"][0]["rows"][0][1], "34.2455")
        made = screen({"phase": "screen", "screen": view, "job": "fx", "save_path": "crawled"})
        self.assertEqual(made["kind"], "selenium")
        self.assertIn("from das_common import das_common", made["code"])
        self.assertIn("def process():", made["code"])

    def test_kosis_script_menu_opens_the_topic_and_table(self):
        url = "https://kosis.kr/index/index.do"
        html = """
        <html><body>
        <a href="javascript:void(0)" onclick="javascript:fnStatisticsList('/statisticsList/statisticsListIndex.do?parentId=P2.1', 'MT_ZTITLE', 'M_01_01', this); return false;">물가</a>
        <li><strong>소비자물가지수 <span class="link_tool"><a href="javascript:tblLinkUrl('101','DT_1M25003','8397')" title="새창열림"><span>통계표</span></a></span></strong></li>
        </body></html>
        """
        view = screen({"phase": "open", "url": url, "html": html})
        labels = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(
            labels["물가"],
            "https://kosis.kr/statisticsList/statisticsListIndex.do?parentId=P2.1&vwcd=MT_ZTITLE&menuId=M_01_01")
        self.assertEqual(
            labels["소비자물가지수 통계표"],
            "https://kosis.kr/statHtml/statHtml.do?orgId=101&tblId=DT_1M25003&docId=8397&markType=M")

    def test_kosis_tree_and_csv_download_make_acquisition_code(self):
        listing = "https://kosis.kr/statisticsList/statisticsListIndex.do?vwcd=MT_ZTITLE&menuId=M_01_01&parentId=P2.1"
        table = "https://kosis.kr/statHtml/statHtml.do?orgId=101&tblId=DT_1M25003&vw_cd=MT_ZTITLE&list_id=P2_6"
        tree = json.dumps({"resultTreeList": [
            {"name": "소비자물가조사", "id": "P2_6", "tblId": None, "orgId": None},
        ]})
        tables = json.dumps({"resultTreeList": [
            {"name": "소비자물가지수(2025=100)", "id": None, "tblId": "DT_1M25003", "orgId": "101"},
        ]})
        form = """
        <html><body><form>
        <input type="hidden" name="orgId" value="101"/>
        <input type="hidden" name="tblId" value="DT_1M25003"/>
        <input type="hidden" name="dbUser" value="NSI."/>
        <select id="downLargeFileType" name="downLargeFileType"><option value="csv">CSV</option></select>
        <select id="prdSe" name="prdSe"><option value="M">월</option></select>
        </form></body></html>
        """
        periods = '<option value="202611">2026.11</option>'

        def fake_fetch(target, method, fields, referer=None):
            if target.endswith("statisticsListIndex.do") or "statisticsListIndex.do?" in target:
                parent = "P2_6" if "parentId=P2_6" in target else "P2.1"
                return "<html><body><h1>주제별 통계</h1><a href='/index/index.do'>홈</a></body></html>", target, "text/html", False
            if target.endswith("selectTreeData.do"):
                body = tables if (fields or {}).get("rootId") == "P2_6" else tree
                return body, target, "application/json", False
            if target.endswith("statHtml.do") or "statHtml.do?" in target:
                return "<html><body><a href='#skip'>메뉴 바로가기</a></body></html>", target, "text/html", False
            if target.endswith("directDownDiv.do"):
                return form, target, "text/html", False
            if target.endswith("directDownPrdDe.do"):
                return periods, target, "text/html", False
            raise AssertionError(target)

        with patch("engine.fetcher_screen._fetch", side_effect=fake_fetch):
            folder = screen({"phase": "open", "url": listing})
            child = screen({"phase": "open", "url": folder["menus"][0]["action"]})
            view = screen({"phase": "open", "url": child["menus"][0]["action"]})
        self.assertEqual(folder["menus"][0]["label"], "소비자물가조사")
        self.assertIn("parentId=P2_6", folder["menus"][0]["action"])
        self.assertEqual(child["menus"][0]["label"], "소비자물가지수(2025=100)")
        self.assertEqual(child["menus"][0]["action"], table)
        self.assertEqual(view["downloads"][0]["params"]["prdDe"], "202611,")
        self.assertEqual(view["downloads"][0]["kosis_file"], "https://kosis.kr/statHtml/downLarge.do")
        made = screen({"phase": "screen", "screen": view, "job": "kosis", "save_path": "crawled", "download": 0})
        self.assertIn("makeLarge.do", made["code"])
        self.assertIn("downLarge.do", made["code"])
        self.assertIn("def process():", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])

    def test_labor_tree_and_csv_download_make_acquisition_code(self):
        listing = "https://laborstat.moel.go.kr/hmp/tblInfo/TblInfoList.do?menuId=0010001100101104&leftMenuId=0010001100101&bbsId="
        folder = listing + "&vwCd=MT_LTITLE&treeId=118_159"
        table = "https://stathtml.moel.go.kr/statHtml/statHtml.do?orgId=118&tblId=DT_118N_MON066&vwCd=MT_LTITLE&listId=DT_118N_MON066"
        root = '<li class="tp_grp" id="118_159" iemgbn="1"><a href="#"><span>사업체노동력조사</span></a></li>'
        child = '<li class="tp_arti" id="DT_118N_MON066" iemgbn="2"><a href="#" id="showTblInfo">산업/규모별 고용</a></li>'
        form = """
        <html><body><form>
        <input type="hidden" name="orgId" value="118"/>
        <input type="hidden" name="tblId" value="DT_118N_MON066"/>
        <input type="hidden" name="dbUser" value="NSI_IN_118."/>
        <select id="downLargeFileType" name="downLargeFileType"><option value="csv">CSV</option></select>
        <select id="prdSe" name="prdSe"><option value="M">월</option></select>
        </form></body></html>
        """
        periods = '<option value="202610">2026.10</option>'

        def fake_fetch(target, method, fields, referer=None):
            if "TblInfoList.do" in target:
                return "<html><body><h1>통계별</h1><a href='/hmp/index.do'>고용노동통계</a></body></html>", target, "text/html", False
            if target.endswith("TblInfoListManage.do"):
                body = child if (fields or {}).get("treeId") == "118_159" else root
                return body, target, "text/html", False
            if "statHtml.do" in target:
                return "<html><body><a href='#skip'>메뉴 바로가기</a></body></html>", target, "text/html", False
            if target.endswith("directDownDiv.do"):
                return form, target, "text/html", False
            if target.endswith("directDownPrdDe.do"):
                self.assertEqual((fields or {}).get("dbUser"), "NSI_IN_118.")
                return periods, target, "text/html", False
            raise AssertionError(target)

        with patch("engine.fetcher_screen._fetch", side_effect=fake_fetch), patch(
                "engine.fetcher_screen._render_html", return_value=None):
            opened = screen({"phase": "open", "url": listing})
            nested = screen({"phase": "open", "url": opened["menus"][0]["action"]})
            view = screen({"phase": "open", "url": nested["menus"][0]["action"]})
        self.assertEqual(opened["menus"][0]["label"], "사업체노동력조사")
        self.assertIn("treeId=118_159", opened["menus"][0]["action"])
        self.assertEqual(nested["menus"][0]["label"], "산업/규모별 고용")
        self.assertEqual(nested["menus"][0]["action"], table)
        self.assertEqual(view["downloads"][0]["params"]["prdDe"], "202610,")
        self.assertEqual(view["downloads"][0]["kosis_file"], "https://stathtml.moel.go.kr/statHtml/downLarge.do")
        made = screen({"phase": "screen", "screen": view, "job": "moel", "save_path": "crawled", "download": 0})
        self.assertIn("makeLarge.do", made["code"])
        self.assertIn("downLarge.do", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])
        self.assertIn("# 진입 경로", made["code"])

    def test_date_form_download_buttons_post_the_query_day(self):
        page = "https://bank.example/wg/rates"
        html = """
        <form id="commSearch"><input name="hiliteKeywords" value=""></form>
        <form id="searchForm" method="POST" action="wg/rates">
          <label for="searchdate">기준일</label>
          <input type="text" id="searchdate" name="searchdate" value="2026-12-18">
          <button type="button" id="search_a">조회</button>
          <button type="button" onclick="fncDownload('Excel');return false;">엑셀다운로드</button>
          <button type="button" onclick="fncDownload('Csv');return false;">CSV다운로드</button>
        </form>
        <script>
        $("#search_a").click(function() {
          $("#searchForm").attr('action','/wg/rates').submit();
        });
        function fncDownload(arg) {
          if ( arg == 'Excel' ) {
            //$("#searchForm").attr('action','exchangeExceldown').submit();
            $("#searchForm").attr('action','/site/program/financial/exchangeExceldown').submit();
          } else if ( arg == 'Csv' ) {
            //$("#searchForm").attr('action','exchangeCsvdown').submit();
            $("#searchForm").attr('action','/site/program/financial/exchangeCsvdown').submit();
          }
        }
        </script>
        <table><tr><th>통화코드</th><th>매매 기준율</th></tr><tr><td>USD</td><td>1349.9</td></tr></table>
        """
        view = screen({"phase": "open", "url": page, "html": html})
        names = [item["name"] for item in view["request"]["fields"]]
        self.assertIn("searchdate", names)
        self.assertEqual(view["request"]["method"], "POST")
        self.assertEqual(view["request"]["action"], page)
        self.assertEqual([item["label"] for item in view["downloads"]], ["엑셀다운로드", "CSV다운로드"])
        self.assertEqual(view["downloads"][0]["url"], "https://bank.example/site/program/financial/exchangeExceldown")
        self.assertEqual(view["downloads"][0]["method"], "POST")
        self.assertEqual(view["downloads"][0]["params"]["searchdate"], "2026-12-18")
        self.assertEqual(view["downloads"][1]["url"], "https://bank.example/site/program/financial/exchangeCsvdown")
        self.assertNotIn("https://bank.example/wg/Csv", [item["url"] for item in view["downloads"]])
        made = screen({
            "phase": "screen", "screen": view, "job": "fx", "save_path": "crawled", "download": 0,
            "route": [
                {"kind": "open", "label": "시작 화면", "url": "https://bank.example/"},
                {"kind": "menu", "label": "환율정보", "url": page},
                {"kind": "query", "label": "조회", "url": page},
            ],
        })
        self.assertIn("METHOD = 'POST'", made["code"])
        self.assertIn("'searchdate': '2026-12-18'", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn("def process():", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])
        table = "<table><tr><th>통화코드</th><th>매매 기준율</th></tr><tr><td>USD</td><td>1349.9</td></tr></table>"
        self._run(made["code"], table)
        with open(os.path.join(self.folder, "crawled", "fx.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[1][:2], ["USD", "1349.9"])

    def test_notice_table_does_not_hide_a_script_sheet(self):
        url = "https://stats.example/sheet"
        shell = """
        <div class="grid statEasySheet"></div>
        <table><tr><th>제목</th><th>조회수</th></tr><tr><td>안내</td><td>2</td></tr></table>
        """
        rendered = """
        <table>
          <tr><th>자료시점</th><th>판매금액</th></tr>
          <tr><td>2026년 10월</td><td>14,887</td></tr>
          <tr><td>2026년 9월</td><td>15,360</td></tr>
        </table>
        """

        with patch("engine.fetcher_screen._fetch", return_value=(shell, url, "text/html", False)), patch(
                "engine.fetcher_screen._render_html", return_value=rendered) as render:
            view = screen({"phase": "open", "url": url})
        render.assert_called_once_with(url)
        self.assertEqual(view["tables"][0]["rows"][0][:2], ["2026년 10월", "14,887"])
        made = screen({"phase": "screen", "screen": view, "job": "houstat", "save_path": "crawled", "source_mode": "html"})
        self.assertIn("# 진입 경로", made["code"])
        self._run(made["code"], rendered)
        with open(os.path.join(self.folder, "crawled", "houstat.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[1][:2], ["2026년 10월", "14,887"])

    def test_sheet_page_reads_the_preview_json(self):
        page = "https://stats.example/research/portal/stat/easyStatPage/T1.do"
        endpoint = "https://stats.example/research/portal/stat/ststPreviewList.do"
        html = """
        <input type="hidden" id="firParam" name="firParam" value="statblId=T1&amp;wrttimeLastestVal=2">
        <div class="grid statEasySheet"></div>
        <table><tr><th>제목</th><th>조회수</th></tr><tr><td>안내</td><td>2</td></tr></table>
        """
        payload = '{"DATA":[{"wrttimeId":"2026년 10월","COL_10001OD":"14,887"},{"wrttimeId":"2026년 9월","COL_10001OD":"15,360"}]}'

        def fake(url, method, fields, referer=None):
            if url == endpoint:
                self.assertEqual(method, "POST")
                self.assertEqual(fields.get("statblId"), "T1")
                return payload, url, "application/json", False
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=None):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["api"]["url"], endpoint)
        self.assertEqual(view["api"]["params"]["statblId"], "T1")
        self.assertTrue(view.get("capture"))
        made = screen({
            "phase": "screen", "screen": view, "job": "houstat", "save_path": "crawled",
            "period_mode": "current",
        })
        self.assertEqual(made["kind"], "api")
        self.assertIn("# 진입 경로", made["code"])
        self._run(made["code"], payload)
        with open(os.path.join(self.folder, "crawled", "houstat.csv"), encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["COL_10001OD"], "14,887")
        self.assertEqual(rows[0]["wrttimeId"], "2026년 10월")

    def test_sheet_xls_button_keeps_the_workbook_request(self):
        page = "https://stats.example/research/portal/stat/easyStatPage/T1.do"
        endpoint = "https://stats.example/research/portal/stat/down2Excel.do?SheetWork=Down2Excel"
        html = """
        <input type="hidden" id="firParam" name="firParam" value="statblId=T1&amp;dtacycleCd=MM">
        <button type="button" name="downXLS" title="XLS">XLS</button>
        <div class="grid statEasySheet"></div>
        <table><tr><th>제목</th><th>조회수</th></tr><tr><td>안내</td><td>2</td></tr></table>
        """
        rendered = html + "<table><tr><td>2026년 10월</td><td>14,887</td></tr></table>"
        download = {
            "label": "XLS", "url": endpoint, "method": "POST",
            "params": {"Data": "sheet-data"},
            "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "body": "Data=sheet-data&statblId=T1",
        }

        def fake(url, method, fields, referer=None):
            if "down2Excel" in url:
                self.assertEqual(method, "POST")
                self.assertEqual(fields.get("Data"), "sheet-data")
                return "", url, "application/octet-stream", True
            if "ststPreviewList" in url:
                return '{"DATA":[{"wrttimeId":"2026년 10월","COL_10001OD":"14,887"}]}', url, "application/json", False
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=rendered), patch(
                "engine.fetcher_screen._houstat_downloads", return_value=[download]):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["label"], "XLS")
        self.assertEqual(view["downloads"][0]["url"], endpoint)
        self.assertEqual(view["downloads"][0]["params"]["Data"], "sheet-data")
        made = screen({
            "phase": "screen", "screen": view, "job": "houstat", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertEqual(made["kind"], "file")
        self.assertIn("METHOD = 'POST'", made["code"])
        self.assertIn("sheet-data", made["code"])
        self.assertIn("Data=sheet-data&statblId=T1", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])

    def test_molit_excel_button_keeps_the_multipart_workbook(self):
        page = "https://stat.example/portal/cate/statView.do?hRsId=58&hFormId=5498"
        endpoint = "https://stat.example/portal/resources/ibsheet/ib/IBSheet7/sheet/jsp/Down2Excel.jsp?SheetWork=Down2Excel"
        html = """
        <button type="button" id="fileDownBtn">파일 다운로드</button>
        <input type="radio" name="settingRadio" value="xlsx" checked>
        <script>
        function download() { sheet01.Down2Excel(params); }
        function doSearch() { var url = '/portal/stat/data.do'; }
        </script>
        <div id="dv_sheet01"></div>
        """
        body = (
            "------WebKitFormBoundaryABC\n"
            "Content-Disposition: form-data; name=\"Data\"\n\n"
            "sheet-data\n"
            "------WebKitFormBoundaryABC--\n"
        )
        download = {
            "label": "EXCEL", "url": endpoint, "method": "POST", "params": {},
            "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "body": body, "popup_label": "파일 다운로드",
        }

        def fake(url, method, fields, referer=None):
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=None), patch(
                "engine.fetcher_screen._molit_downloads", return_value=[download]):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["label"], "EXCEL")
        self.assertEqual(view["downloads"][0]["url"], endpoint)
        self.assertIn("sheet-data", view["downloads"][0]["body"])
        made = screen({
            "phase": "screen", "screen": view, "job": "molit", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertEqual(made["kind"], "file")
        self.assertIn("METHOD = 'POST'", made["code"])
        self.assertIn("sheet-data", made["code"])
        self.assertIn("multipart/form-data; boundary=----WebKitFormBoundaryABC", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn("파일 다운로드", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])

    def test_epsis_excel_button_reads_the_grid_query(self):
        page = "https://epsis.kpx.or.kr/epsisnew/selectEkmaSmpSmpChart.do?menuId=040201"
        endpoint = "https://epsis.kpx.or.kr/epsisnew/selectEkmaSmpSmp.ajax"
        html = """
        <select id="selDateGrid"><option value="year">년</option><option value="month" selected="selected">월</option></select>
        <select id="selBeginDateGrid"><option>2026</option><option selected="selected">2001</option></select>
        <select id="selBeginDateGridMonth"><option value="01">01</option></select>
        <select id="selEndDateGrid"><option selected="selected">2026</option></select>
        <select id="selEndDateGridMonth"><option value="01">01</option><option value="10">10</option></select>
        <button onclick="excelExport()">EXCEL</button>
        <button onclick="csvExport()">CSV</button>
        <script>
        function excelExport() { dataGrid.exportType = "xlsx"; }
        function csvExport() { dataGrid.exportType = "csv"; }
        function dataSerchAjax(){
            $.ajax({
                url     : '/epsisnew/selectEkmaSmpSmp.ajax;jsessionid=ABC',
                type    : 'POST'
            });
        }
        gridlayoutStr += '<DataGridColumn dataField="c4" headerText="BLMP" width="200"/>';
        $("#selEndDateGridMonth").val("10").attr("selected",true);
        </script>
        """
        script = """
            c1 = textFormmat("110.02",count);
            c2 = textFormmat("110.05",count);
            c3 = textFormmat("107.28",count);
            c4 = textFormmat("0.0",count);
            year = "2026/10";
            gridData.push({"Period":year,
                            "year":"2026",
                            "month":"10",
                            "c1":c2,
                            "c2":c3,
                            "c3":c1,
                            "c4":c4
                            });
        """

        def fake(url, method, fields, referer=None):
            if url.endswith("selectEkmaSmpSmp.ajax"):
                self.assertEqual(method, "POST")
                self.assertEqual(fields.get("beginDate"), "200101")
                self.assertEqual(fields.get("endDate"), "202610")
                self.assertEqual(fields.get("selYear"), "N")
                return script, endpoint, "text/html", False
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=None):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["label"], "EXCEL")
        self.assertEqual(view["downloads"][0]["url"], endpoint)
        self.assertTrue(view["downloads"][0]["epsis_file"])
        self.assertEqual(view["downloads"][1]["label"], "CSV")
        made = screen({
            "phase": "screen", "screen": view, "job": "kpx", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertEqual(made["kind"], "file")
        self.assertIn("selectEkmaSmpSmp.ajax", made["code"])
        self.assertIn("gridData", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn("if __name__ == '__main__':", made["code"])

    def test_kamis_excel_button_posts_the_drawn_table(self):
        page = "https://www.kamis.or.kr/customer/info/retail/period.do"
        raw = """
        <form method="post" id="frm_excel" action="/jsp/common/excel_util.jsp">
          <input type="hidden" class="excel_data" name="excel_data" />
        </form>
        <button type="button" onclick="goExcel('1')">엑셀다운로드</button>
        <table id="itemTable_1">
          <tr><th>날짜</th><th>가격</th><th>등락률</th></tr>
          <tr><td>전월 순</td><td>63344</td><td>0.0015786814852258857</td></tr>
        </table>
        <script src="/js/customer/excel_util.js"></script>
        """
        drawn = raw.replace("63344", "63,344").replace("0.0015786814852258857", "0")

        def fake(url, method, fields, referer=None):
            return raw, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake), patch(
                "engine.fetcher_screen._render_html", return_value=drawn):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["label"], "엑셀다운로드")
        self.assertEqual(view["downloads"][0]["url"], "https://www.kamis.or.kr/jsp/common/excel_util.jsp")
        self.assertTrue(view["downloads"][0]["kamis_excel"])
        self.assertEqual(view["tables"][0]["rows"][0][1], "63,344")
        made = screen({
            "phase": "screen", "screen": view, "job": "kamis", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertEqual(made["kind"], "file")
        self.assertIn("excel_util.jsp", made["code"])
        self.assertIn("excel_data", made["code"])
        self.assertIn("das_common", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn("if __name__ == '__main__':", made["code"])

    def test_data_go_download_button_lists_the_csv_file(self):
        page = "https://www.data.go.kr/data/15152165/fileData.do"
        html = """
        <button type="button" onclick="fileDetailObj.fn_fileDataDown('15152165', 'uddi:889bb345-f6e9-433c-82c7-a9f6db328b47', '','1', '3')">다운로드</button>
        """
        meta = {
            "status": True,
            "atchFileId": "FILE_000000007698844",
            "fileDetailSn": "1",
            "dataSetFileDetailInfo": {"dataNm": "한국벤처투자_자펀드 데이터 기준정보_20251231"},
        }

        def fake_fetch(url, method, fields, referer=None):
            return html, page, "text/html", False

        def fake_post(url, fields, referer):
            if url.endswith("selectFileDataDownload.do"):
                return json.dumps(meta).encode()
            return b'{"needCaptcha":false}'

        class FakeResponse:
            headers = {"Content-Disposition": 'attachment; filename="fund.csv"'}
            def read(self, _n):
                return "고유번호,자펀드 구분\n1,개인투자조합\n".encode("cp949")
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        with patch("engine.fetcher_screen._fetch", side_effect=fake_fetch), patch(
                "engine.fetcher_screen._render_html", return_value=None), patch(
                "engine.fetcher_screen._data_go_post", side_effect=fake_post), patch(
                "urllib.request.urlopen", return_value=FakeResponse()):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["label"], "다운로드")
        self.assertEqual(view["downloads"][0]["url"], "https://www.data.go.kr/cmm/cmm/fileDownload.do")
        self.assertEqual(view["downloads"][0]["params"]["atchFileId"], "FILE_000000007698844")
        self.assertEqual(view["downloads"][0]["media"], "text/csv")
        made = screen({
            "phase": "screen", "screen": view, "job": "datago", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertEqual(made["kind"], "file")
        self.assertIn("fileDownload.do", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])

    def test_eurostat_bulk_browser_lists_sdmx_csv(self):
        page = "https://ec.europa.eu/eurostat/databrowser/bulk?lang=en"
        shell = """
        <html><body>
        <a href="#main-title">Skip to Content</a>
        <div ui-view=""></div>
        <script>
        if ("Internet Explorer" === woothee.parse(navigator.userAgent).name) {
          window.location.href = '/eurostat/databrowser/not_supported.html';
        }
        if (false && window.matchMedia("(max-width: 909px)").matches) {
          window.location.href = '/eurostat/databrowser/not_mobile_supported.html';
        }
        </script>
        </body></html>
        """
        rendered = """
        <html><body><table>
        <tr><th>Code</th><th>Download</th></tr>
        <tr><td>aact_ali01</td><td>
          <a href="https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/aact_ali01/?format=TSV&amp;compressed=true">tsv</a>
          <a href="https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/aact_ali01/?format=SDMX-CSV&amp;compressed=true">sdmx-csv</a>
        </td></tr>
        </table></body></html>
        """

        def fake_fetch(url, method, fields, referer=None):
            if "format=SDMX-CSV" in url or (isinstance(fields, dict) and fields.get("format") == "SDMX-CSV"):
                return "DATAFLOW,OBS_VALUE\nESTAT:AACT_ALI01(1.0),188.62\n", url, "application/vnd.sdmx.data+csv", True
            if "format=TSV" in url or (isinstance(fields, dict) and fields.get("format") == "TSV"):
                return "DATAFLOW\tOBS_VALUE\nESTAT:AACT_ALI01(1.0)\t188.62\n", url, "text/tab-separated-values", True
            if "not_mobile" in url or "not_supported" in url:
                raise AssertionError(url)
            return shell, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake_fetch), patch(
                "engine.fetcher_screen._render_html", return_value=rendered):
            view = screen({"phase": "open", "url": page})
        labels = [item["label"] for item in view["downloads"]]
        self.assertIn("sdmx-csv", labels)
        chosen = next(item for item in view["downloads"] if item["label"] == "sdmx-csv")
        self.assertEqual(chosen["params"]["format"], "SDMX-CSV")
        self.assertTrue(str(chosen.get("media") or "").endswith("csv") or chosen.get("media") == "text/csv")
        made = screen({
            "phase": "screen", "screen": view, "job": "eurostat", "save_path": "crawled",
            "source_mode": "file", "download": labels.index("sdmx-csv"),
        })
        self.assertIn("gzip.decompress", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])

    def test_oecd_topic_and_download_list_the_csv(self):
        home = "https://data-explorer.oecd.org/"
        html = '<html><body><a role="link" tabindex="0">Prices</a></body></html>'
        search = {"facets": {"Topic": {"buckets": [
            {"val": "1|Economy#ECO#|Prices#ECO_PRI#", "count": 31},
        ]}}}

        class FakeResponse:
            def read(self, _n):
                return json.dumps(search).encode()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        def fake_fetch(url, method, fields, referer=None):
            return html, home, "text/html", False

        csv_url = ("https://sdmx.oecd.org/public/rest/data/OECD.ECO.MPD,DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES,1.0/"
                   ".Q.RHP.?startPeriod=2021-Q4&dimensionAtObservation=AllDimensions&format=csvfilewithlabels")
        with patch("engine.fetcher_screen._fetch", side_effect=fake_fetch), patch(
                "engine.fetcher_screen._render_html", return_value=html), patch(
                "urllib.request.urlopen", return_value=FakeResponse()):
            view = screen({"phase": "open", "url": home})
        self.assertEqual(view["menus"][0]["label"], "Prices")
        self.assertIn("ECO_PRI", view["menus"][0]["action"])

        vis = home + "vis?df[id]=DSD_AN_HOUSE_PRICES"
        vis_html = "<html><body><button>Download</button></body></html>"

        def fake_vis(url, method, fields, referer=None):
            return vis_html, vis, "text/html", False

        downloads = [{
            "label": "Filtered data in tabular text (CSV)",
            "url": csv_url, "method": "GET", "params": {}, "media": "text/csv",
        }]
        with patch("engine.fetcher_screen._fetch", side_effect=fake_vis), patch(
                "engine.fetcher_screen._render_html", return_value=vis_html), patch(
                "engine.fetcher_screen._oecd_downloads", return_value=downloads), patch(
                "engine.fetcher_screen._published_files", side_effect=lambda items, page: items):
            view = screen({"phase": "open", "url": vis})
        self.assertEqual(view["downloads"][0]["label"], "Filtered data in tabular text (CSV)")
        made = screen({
            "phase": "screen", "screen": view, "job": "oecd", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertIn("csvfilewithlabels", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])

    def test_blocked_workbook_uses_das_common(self):
        page = "https://stats.example/weo"
        book = "https://stats.example/data/weojul2026.xlsx"
        html = f'<html><body><a href="{book}">dataset overview (XLSX)</a></body></html>'

        def fake(url, method, fields, referer=None):
            if url == book:
                raise ValueError("화면을 불러오지 못했습니다 (403). 접근이 거부됐습니다.")
            return html, page, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fake):
            view = screen({"phase": "open", "url": page})
        self.assertEqual(view["downloads"][0]["url"], book)
        self.assertTrue(view["downloads"][0]["browser"])
        self.assertIn("das_common", view["notes"][0])
        made = screen({
            "phase": "screen", "screen": view, "job": "imf", "save_path": "crawled",
            "source_mode": "file", "download": 0,
        })
        self.assertIn("das_common", made["code"])
        self.assertIn("browser-download", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertIn('if __name__ == "__main__":', made["code"])
        self.assertNotIn("requests.request", made["code"])

    def test_hash_route_menus_skip_in_page_anchors(self):
        html = """
        <html><head><title>FAOSTAT</title></head><body>
        <div class="modal"><h2>Please sign in</h2></div>
        <h2>Food and agriculture data</h2>
        <a href="#data">Data</a>
        <a href="#data/CP">Consumer Price Indices</a>
        <a href="#home-card">Home card</a>
        <div id="home-card">Updates</div>
        </body></html>
        """
        view = screen({"phase": "open", "url": "https://www.fao.org/faostat/en/#home", "html": html})
        labels = {item["label"]: item["action"] for item in view["menus"]}
        self.assertEqual(view["title"], "Food and agriculture data")
        self.assertEqual(labels["Data"], "https://www.fao.org/faostat/en/#data")
        self.assertEqual(labels["Consumer Price Indices"], "https://www.fao.org/faostat/en/#data/CP")
        self.assertNotIn("Home card", labels)

    def test_screen_opens_html_longer_than_the_old_limit(self):
        html = "<html><body><a href='/rates'>금리 조회</a>" + ("x" * 1_600_000) + "</body></html>"
        view = screen({"phase": "open", "url": "https://agency.example/", "html": html})
        self.assertEqual(view["menus"][0]["label"], "금리 조회")


if __name__ == "__main__":
    unittest.main()
