import csv
import os
import io
from contextlib import redirect_stdout
from unittest.mock import patch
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

        def wrapped(method, url, params=None, data=None, headers=None, timeout=None, **kwargs):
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


@unittest.skipUnless(os.environ.get("PYNOTE_LIVE") == "1", "공개 라이브 검사는 명시적으로 실행합니다.")
class PublicStatisticsTests(unittest.TestCase):
    def execute(self, view, reference, *, job, selector="", mode="one", download=0, source_mode="auto"):
        made = screen({
            "phase": "screen", "screen": view, "job": job, "selector": selector,
            "period_mode": "current", "save_mode": mode, "download": download, "source_mode": source_mode,
        })
        seen = []
        original = requests.request

        def request(method, url, **kwargs):
            seen.append((method, url, kwargs))
            return original(method, url, **kwargs)

        with tempfile.TemporaryDirectory() as folder:
            origin = os.getcwd()
            try:
                os.mkdir(Path(folder) / "work")
                os.chdir(Path(folder) / "work")
                env = {"__name__": "fetcher_test"}
                exec(made["code"], env)
                with patch.object(requests, "request", side_effect=request), redirect_stdout(io.StringIO()):
                    files = env["process"]()
                outputs = {}
                for file in files:
                    with file.open(encoding="utf-8-sig", newline="") as handle:
                        reader = csv.DictReader(handle)
                        outputs[file.name] = (reader.fieldnames, list(reader))
            finally:
                os.chdir(origin)
        self.assertEqual(made["calls"], len(seen))
        method, url, kwargs = seen[0]
        response = original(method, url, **kwargs)
        response.raise_for_status()
        expected_columns, expected = reference(response)
        if mode == "year":
            offset = expected_columns.index("Year") if "Year" in expected_columns else expected_columns.index("time")
            key = expected_columns[offset]
            groups = {}
            for row in expected:
                groups.setdefault(row[key][:4], []).append(row)
            self.assertEqual(set(outputs), {f"{job}_{year}.csv" for year in groups})
            for year, rows in groups.items():
                self.assertEqual(outputs[f"{job}_{year}.csv"], (expected_columns, rows))
        else:
            self.assertEqual(outputs, {f"{job}.csv": (expected_columns, expected)})
        print(f"LIVE {job}/{mode}: {len(seen)} request(s), {len(outputs)} file(s), "
              f"{len(expected)} rows, {len(expected_columns)} columns, first={list(expected[0].values())[:4]}")
        return made

    def test_petronet_selected_items_are_separate_downloads(self):
        opened = screen({"phase":"open", "url":PAGE})
        menu = next(item for item in opened["menus"] if item["label"] == "일일국제원유가격")
        view = screen({"phase":"query", "url":menu["action"], "method":menu["method"], "fields":menu["fields"]})
        products = [row["value"] for row in view["products"]["options"]][:2]
        self.assertEqual(len(products), 2)
        made = screen({"phase":"screen", "screen":view, "job":"petronet", "units":["D"],
                       "products":products, "save_mode":"item", "period_mode":"current"})
        self.assertEqual(made["calls"], 2)
        method = requests.request
        seen = []

        def capture(*args, **kwargs):
            seen.append((args, kwargs))
            return method(*args, **kwargs)

        with tempfile.TemporaryDirectory() as folder:
            origin = os.getcwd()
            try:
                work = Path(folder) / "work"
                work.mkdir()
                os.chdir(work)
                env = {"__name__": "fetcher_test"}
                exec(made["code"], env)
                with patch.object(requests, "request", side_effect=capture):
                    saved = env["process"]()
                self.assertEqual([path.name for path in saved], [f"petronet_{item}.csv" for item in products])
                for path, item, (args, kwargs) in zip(saved, products, seen, strict=True):
                    self.assertEqual(kwargs["params"]["ProdCDList"], item)
                    original = method(*args, **kwargs)
                    original.raise_for_status()
                    expected = _source_rows(original)
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        obtained = list(csv.DictReader(handle))
                    self.assertEqual([{k: row[k] for k in expected[0]} for row in obtained], expected)
                    self.assertTrue(all(row["ITEM"] == item for row in obtained))
            finally:
                os.chdir(origin)

    @staticmethod
    def csv_origin(response, *, preamble=0):
        handle = io.StringIO(response.content.decode("utf-8-sig"))
        for _ in range(preamble):
            next(handle)
        reader = csv.DictReader(handle)
        return reader.fieldnames, list(reader)

    def test_fred_cpi_full_csv(self):
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=CPIAUCSL"
        screen({"phase":"open","url":url})
        view = screen({"phase":"query","url":url,"method":"GET"})
        self.assertEqual(view["api"]["params"], {"id":"CPIAUCSL"})
        self.execute(view, self.csv_origin, job="fred_cpi")

    def test_fred_loan_rates_and_insurance_price_indices(self):
        cases = {
            "MORTGAGE30US": "mortgage_30_year",
            "TERMCBAUTO48NS": "auto_loan_48_month",
            "PCU524126524126": "property_casualty_insurance_ppi",
            "PCU524113524113": "life_insurance_ppi",
        }
        for series, job in cases.items():
            with self.subTest(series=series):
                url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
                view = screen({"phase": "open", "url": url})
                made = self.execute(view, self.csv_origin, job=job)
                self.assertEqual(made["calls"], 1)
                self.assertIn(f"#   id (현재 값: {series})", made["code"])
                self.assertNotIn("import pandas", made["code"])
                self.assertLess(len(made["code"].splitlines()), 100)

    def test_ecb_full_daily_usd_exchange_rate(self):
        url = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?format=csvdata"
        screen({"phase":"open","url":url})
        view = screen({"phase":"query","url":url,"method":"GET"})
        self.assertTrue(view["api"])
        self.execute(view, self.csv_origin, job="ecb_usd")

    def test_raw_exchange_json_matches_original_bytes(self):
        from contextlib import chdir
        url = "https://www.bankofcanada.ca/valet/observations/FXUSDCAD,FXEURCAD/json"
        view = screen({"phase": "open", "url": url})
        made = screen({"phase": "screen", "screen": view, "job": "fx", "output": "json",
                       "save_path": "crawled"})
        with tempfile.TemporaryDirectory() as folder, chdir(folder):
            exec(made["code"], {"__name__": "__main__"})
            path, = Path("crawled").glob("*.json")
            original = requests.get(url, timeout=60)
            original.raise_for_status()
            self.assertEqual(path.read_bytes(), original.content)

    def test_bank_of_canada_full_daily_exchange_rates(self):
        url = "https://www.bankofcanada.ca/valet/observations/FXUSDCAD,FXEURCAD/json"
        view = screen({"phase": "open", "url": url})
        self.assertTrue(view["api"])

        def original(response):
            rows = response.json()["observations"]
            columns = list(dict.fromkeys(name for row in rows for name in row))
            records = [
                {key: row.get(key, {}).get("v", "") if key != "d" else row["d"] for key in columns}
                for row in rows
            ]
            return columns, records

        self.execute(view, original, job="boc_fx")

    def test_trace_from_public_homepage(self):
        for host, topic, label, source in [
            ("www.clevelandfed.org", "All indicators > Median CPI", "Median CPI", "tables"),
            ("www.jeju.go.kr", "재정공시 > 세입", "세입", "tables"),
            ("www.gwangju.go.kr", "통계조사 > 인구통계", "인구통계", "downloads"),
        ]:
            with self.subTest(host=host):
                result = screen({"phase": "discover", "url": f"https://{host}/", "topic": topic})
                self.assertIn(label, " ".join(result["trail"]))
                self.assertTrue(result[source])
                if source == "tables":
                    self.assertEqual(result[source][0]["category"], "수치")

    def test_attachment_only_pages_preserve_xlsx_bytes(self):
        import zipfile
        from contextlib import chdir
        from urllib.parse import urljoin

        for url in [
            "https://www.gwangju.go.kr/boardList.do?boardId=BD_0801080100&pageId=www192",
            "https://www.maritime.dot.gov/data-reports/data-statistics/data-statistics",
        ]:
            with self.subTest(url=url), tempfile.TemporaryDirectory() as tmp, chdir(tmp):
                page = requests.get(url, headers={"User-Agent": "PyNote/1.0"}, timeout=30)
                page.raise_for_status()
                html = page.content.decode("utf-8-sig")
                view = screen({"phase": "open", "url": page.url, "html": html})
                links = BeautifulSoup(html, "html.parser").select('a[href$=".xlsx" i]')
                target = urljoin(page.url, links[-1]["href"])
                idx = next(i for i, file in enumerate(view["downloads"]) if file["url"] == target)
                made = screen({"phase": "screen", "screen": view, "source_mode": "workbook",
                               "download": idx, "job": "sample", "save_path": "out"})
                original = requests.get(target, headers={"User-Agent": "PyNote/1.0"}, timeout=60)
                original.raise_for_status()
                exec(made["code"], {"__name__": "__main__"})
                path = Path("out/sample.xlsx")
                self.assertTrue(zipfile.is_zipfile(path))
                self.assertTrue(path.read_bytes() == original.content)

    def test_eia_crude_oil_workbook_download(self):
        from io import BytesIO
        import pandas as pd

        url = "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=RWTC&f=D"
        opened = screen({"phase":"open","url":url})
        self.assertTrue(opened["downloads"])
        view = screen({"phase":"query","url":url,"method":"GET"})

        def original(response):
            data = pd.read_excel(BytesIO(response.content), sheet_name="Data 1", header=2,
                                 dtype=str, keep_default_na=False)
            return list(data.columns), data.to_dict("records")

        self.execute(view, original, job="eia_wti")

    def test_nasa_navigation_download(self):
        url = "https://data.giss.nasa.gov/gistemp/"
        opened = screen({"phase": "open", "url": url})
        menu = next(item for item in opened["menus"] if item["action"].endswith("/data_v4.html"))
        view = screen({"phase": "query", "url": menu["action"], "method": menu["method"], "fields": menu["fields"]})
        index = next(i for i, file in enumerate(view["downloads"]) if file["url"].endswith("/GLB.Ts+dSST.csv"))
        print(f"LIVE NASA menu: {menu['label']}")
        for mode in ("one", "year"):
            self.execute(view, lambda response: self.csv_origin(response, preamble=1),
                         job="gistemp", mode=mode, download=index)
        with self.assertRaisesRegex(ValueError, "항목"):
            screen({"phase": "screen", "screen": view, "save_mode": "item"})

    def test_bank_of_korea_rate_history(self):
        url = "https://www.bok.or.kr/portal/singl/baseRate/list.do?dataSeCd=01&menuNo=200643"
        overview = "https://www.bok.or.kr/portal/singl/baseRate/progress.do?dataSeCd=01&menuNo=200643"
        opened = screen({"phase": "open", "url": overview})
        menu = next(m for m in opened["menus"] + opened["more_menus"] if m["action"] == url)
        view = screen({"phase": "query", "url": menu["action"], "method": menu["method"]})
        table = next(t for t in view["tables"] if "기준금리" in t["headers"])

        def original(response):
            soup = BeautifulSoup(response.content, "html.parser")
            rate_table = next(t for t in soup.select("table") if "기준금리" in t.get_text())
            columns = ["변경일자", "변경일자_", "기준금리"]
            rows = []
            for row in rate_table.select("tbody tr"):
                cells = [cell.get_text(strip=True) for cell in row.select("td")]
                if any(cells):
                    rows.append(dict(zip(columns, cells, strict=True)))
            self.assertGreater(len(rows), 10)
            return columns, rows

        self.execute(view, original, job="bok_rate", selector=table["selector"], source_mode="html")

    def test_bls_html_only(self):
        url = "https://www.bls.gov/news.release/cpi.t01.htm"
        screen({"phase": "open", "url": url})
        view = screen({"phase": "query", "url": url, "method": "GET"})
        selector = "#cpipress1"
        self.assertIn(selector, [table["selector"] for table in view["tables"]])

        def original(response):
            table = BeautifulSoup(response.content, "html.parser").select_one(selector)
            header_rows = table.thead.find_all("tr")
            upper = []
            for cell in header_rows[0].find_all("th"):
                upper.extend([cell.get_text(" ", strip=True)] * int(cell.get("colspan", 1)))
            lower = [cell.get_text(" ", strip=True) for cell in header_rows[1].find_all("th")]
            names = upper[:2] + [f"{name} / {label}" for name, label in zip(upper[2:], lower)]
            rows = []
            for tr in table.tbody.find_all("tr"):
                cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"], recursive=False)]
                if any(cells):
                    rows.append(dict(zip(names, cells)))
            return names, rows

        self.execute(view, original, job="bls_cpi", selector=selector)
        with self.assertRaisesRegex(ValueError, "날짜 열"):
            self.execute(view, original, job="bls_cpi", selector=selector, mode="year")
        with self.assertRaisesRegex(ValueError, "항목"):
            screen({"phase": "screen", "screen": view, "save_mode": "item"})

    def test_bls_producer_prices_html_grouped_table(self):
        url = "https://www.bls.gov/news.release/ppi.t01.htm"
        view = screen({"phase": "open", "url": url})
        selector = "#ppi_nrtable1"
        self.assertEqual(view["tables"][0]["selector"], selector)

        def original(response):
            table = BeautifulSoup(response.content, "html.parser").select_one(selector)
            title, detail = table.select("thead tr")
            top = [cell.get_text(" ", strip=True) for cell in title.find_all("th")]
            sub = [cell.get_text(" ", strip=True) for cell in detail.find_all("th")]
            columns = ([top[0], f"{top[1]} / {sub[0]}", f"{top[1]} / {sub[1]}", top[2],
                        f"{top[3]} / {sub[2]}"] + [f"{top[4]} / {name}" for name in sub[3:]])
            records = []
            for row in table.select("tbody tr"):
                cells = row.find_all(["td", "th"], recursive=False)
                values = []
                for cell in cells:
                    values.append(cell.get_text(" ", strip=True))
                    values.extend([""] * (int(cell.get("colspan", 1)) - 1))
                if any(values):
                    records.append(dict(zip(columns, values, strict=True)))
            return columns, records

        self.execute(view, original, job="bls_ppi", selector=selector)

    def test_usgs_csv_query(self):
        url = "https://earthquake.usgs.gov/fdsnws/event/1/query"
        fields = {"format": "csv", "starttime": "2024-01-01", "endtime": "2024-01-02", "minmagnitude": "5"}
        # The service's public query address is sufficient; it has no form.
        screen({"phase": "open", "url": url + "?format=csv&starttime=2024-01-01&endtime=2024-01-02&minmagnitude=5"})
        view = screen({"phase": "query", "url": url, "method": "GET", "fields": fields})
        for mode in ("one", "year"):
            self.execute(view, self.csv_origin, job="usgs_events", mode=mode)
        with self.assertRaisesRegex(ValueError, "항목"):
            screen({"phase": "screen", "screen": view, "save_mode": "item"})


    def test_bis_korea_nominal_broad_index(self):
        url = "https://stats.bis.org/api/v1/data/WS_EER/M.N.B.KR?format=csv"
        view = screen({"phase": "open", "url": url})
        self.assertTrue(view["api"])
        self.execute(view, self.csv_origin, job="bis_kr_eer")

    def test_world_bank_korea_inflation_full_page(self):
        url = "https://api.worldbank.org/v2/country/KR/indicator/FP.CPI.TOTL.ZG?format=json&per_page=200"
        view = screen({"phase": "open", "url": url})
        self.assertEqual(view["api"]["params"].get("per_page"), "200")
        made = screen({"phase": "screen", "screen": view, "job": "wb_kr_cpi", "period_mode": "current"})
        seen = []
        real = requests.request

        def request(method, endpoint, **kwargs):
            seen.append(kwargs.get("params") or {})
            return real(method, endpoint, **kwargs)

        with tempfile.TemporaryDirectory() as folder, patch.object(requests, "request", side_effect=request):
            origin = os.getcwd()
            try:
                os.chdir(folder)
                env = {"__name__": "fetcher_test"}
                exec(made["code"], env)
                with redirect_stdout(io.StringIO()):
                    files = env["process"]()
                with files[0].open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
            finally:
                os.chdir(origin)
        self.assertEqual([item.get("per_page") for item in seen], ["200"])
        full = real("GET", view["api"]["url"], params={"format": "json", "per_page": "200"}, timeout=90)
        full.raise_for_status()
        meta, data = full.json()
        self.assertEqual(str(meta["pages"]), "1")
        expect = [(str(row["date"]), "" if row["value"] is None else str(row["value"])) for row in data]
        self.assertEqual([(row["date"], row["value"]) for row in rows], expect)
        self.assertEqual(len(rows), int(meta["total"]))
        print(f"LIVE wb_kr_cpi: {len(rows)} rows, {rows[0]['date']}={rows[0]['value']}")

    def test_fao_food_price_index_csv(self):
        page = "https://www.fao.org/worldfoodsituation/foodpricesindex/en/"
        view = screen({"phase": "open", "url": page})
        index = next(i for i, item in enumerate(view["downloads"]) if item["url"].endswith("food_price_indices_data.csv"))

        made = screen({"phase": "screen", "screen": view, "job": "fao_ffpi", "period_mode": "current", "download": index})
        real = requests.request
        with tempfile.TemporaryDirectory() as folder, patch.object(requests, "request", wraps=real):
            origin = os.getcwd()
            try:
                os.chdir(folder)
                env = {"__name__": "fetcher_test"}
                exec(made["code"], env)
                with redirect_stdout(io.StringIO()):
                    files = env["process"]()
                with files[0].open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
            finally:
                os.chdir(origin)
        direct = real("GET", view["downloads"][index]["url"], headers={"User-Agent": "PyNote/1.0"}, timeout=60)
        direct.raise_for_status()
        grid = [row for row in csv.reader(io.StringIO(direct.content.decode("utf-8-sig"))) if any(cell.strip() for cell in row)]
        while (len(grid) > 2 and sum(bool(cell.strip()) for cell in grid[0]) == 1
               and max(sum(bool(cell.strip()) for cell in row) for row in grid[1:3]) > 1):
            grid.pop(0)
        headers, *records = grid
        names = [name for name in headers if name.strip()]
        expect = [{name: row[headers.index(name)] for name in names} for row in records]
        self.assertEqual([{name: row[name] for name in names} for row in rows], expect)
        self.assertEqual(rows[0]["Food Price Index"], "64.4")
        self.assertEqual((rows[-1]["Date"], rows[-1]["Food Price Index"]), ("2026-11", "132.0"))
        self.assertIn("65.45251348", {value for row in rows for value in row.values()})
        print(f"LIVE fao_ffpi: {len(rows)} rows, {rows[-1]['Date']} index={rows[-1]['Food Price Index']}")


if __name__ == "__main__":
    unittest.main()
