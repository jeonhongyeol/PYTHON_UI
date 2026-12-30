import ast
import csv
import os
import sys
import tempfile
import unittest
from contextlib import chdir
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.fetcher_screen import screen

URL = "https://bank.example/rates"
PAGE = """<form action="/rates" method="get">
<select name="product"><option value="A">Deposit</option><option value="B">Loan</option></select></form>
<table id="rates"><tr><th>Bank</th><th>Rate</th></tr>
<tr><td rowspan="2">K</td><td>3.250</td></tr><tr><td>4.50</td></tr></table>"""


MULTI = PAGE.replace("</form>", """
<select name="region"><option value="">선택</option><option value="01">서울</option>
<option value="02">부산</option><option value="03" disabled>미공시</option></select>
<select name="pageSize"><option>10</option><option>20</option></select></form>""")


def build(html=PAGE, **options):
    view = screen({"phase": "open", "url": URL, "html": html})
    return screen(dict(phase="screen", screen=view, source_mode="selenium", job="rates", **options))


class CustomsRegionTests(unittest.TestCase):
    def make(self, **options):
        return screen({"phase": "screen", "source_mode": "customs_region", "save_path": "out",
                       "screen": {"url": "https://www.tradedata.go.kr/cts/index.do"}, "customs": options})

    def run_generated(self, **options):
        exec(self.make(**options)["code"], {"__name__": "__main__"})  # noqa: S102

    def test_import_does_not_launch_browser(self):
        env = {"__name__": "fixture"}
        exec(self.make()["code"], env)  # noqa: S102
        self.assertTrue(callable(env["process"]))
        self.common.click_element.assert_not_called()

    def test_trade_specific_choices(self):
        def options(by, key):
            if key.endswith("sidoCd"):
                return ["서울특별시"] if self.kind == "수출" else ["부산광역시"]
            return ["2000.01"] if self.kind == "수출" else ["2001.02"]
        self.common.get_dropdown_options.side_effect = options
        self.run_generated()
        self.assertEqual(self.searches, [("수출", "서울특별시", "2000.01", "2000.01"),
                                         ("수입", "부산광역시", "2001.02", "2001.02")])

    def test_invalid_settings(self):
        for options in ({"start": 1999}, {"start": 2024, "end": 2023}, {"end": "2020"},
                        {"trade": "other"}, {"sample": "false"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.make(**options)
        with self.assertRaises(ValueError):
            screen({"phase": "screen", "source_mode": "customs_region", "screen": {"url": URL}, "customs": {}})

    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        module = MagicMock()
        self.enterContext(patch.dict(sys.modules, {"das_common": module}))
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch("selenium.webdriver.support.ui.WebDriverWait"))
        common = module.das_common.return_value.__enter__.return_value
        common.get_dropdown_options.side_effect = lambda by, key: (
            ["전체", "서울특별시", "부산광역시"] if key.endswith("sidoCd")
            else ["2001.02", "2001.01", "2000.12", "2000.01"])
        self.searches = []
        self.fields = {}
        common.select_dropdown_by_text.side_effect = lambda by, key, text: self.fields.update({key: text})
        common.find_element.return_value.text = "1"

        def click(by, key, **kwargs):
            if "Tmpr" in key:
                self.kind = "수출" if "expTmpr" in key else "수입"
            if key == "ETS0100027Q_btnCsv":
                self.searches.append((self.kind, self.fields["ETS0100027Q_sidoCd"],
                                      self.fields["ETS0100027Q_formYearMonthPc"],
                                      self.fields["ETS0100027Q_toYearMonthPc"]))

        def save(name, extension, **kwargs):
            kind, region, start, _ = self.searches[-1]
            path = Path(module.das_common.call_args.kwargs["down_path"]) / (name + extension)
            path.write_text("기간,수출입구분,지역,성질명,건수,금액\n총계,수출,,,1,2\n"
                            f"{start.replace('.', '-')},{kind},{region},식료,1,2\n", encoding="utf-8-sig")

        common.click_element.side_effect = click
        common.file_save.side_effect = save
        self.common = common

    def test_all_regions_and_partial_last_year(self):
        self.run_generated()
        self.assertEqual(self.searches, [(k, r, a, b) for k in ("수출", "수입")
                                        for r in ("서울특별시", "부산광역시")
                                        for a, b in [("2000.01", "2000.12"), ("2001.01", "2001.02")]])
        self.assertEqual(len(list(Path("out").glob("*.csv"))), 8)

    def test_sample_and_failed_replacement(self):
        self.run_generated(sample=True)
        self.assertEqual(self.searches, [("수출", "서울특별시", "2000.01", "2000.12")])
        path = Path("out/수출_서울특별시_2000.csv")
        path.write_bytes(b"previous")
        self.common.find_element.return_value.text = "2"
        with self.assertRaisesRegex(ValueError, "화면 2건"):
            self.run_generated(sample=True)
        self.assertEqual(path.read_bytes(), b"previous")

    def test_empty_year_skips_download(self):
        self.common.find_element.return_value.text = "0"
        self.run_generated(trade="import", start=2001, end=2001)
        self.assertEqual(self.kind, "수입")
        self.assertEqual(self.searches, [])
        self.common.file_save.assert_not_called()


class SeleniumGeneratorTests(unittest.TestCase):
    def test_blocked_or_failed_page_writes_das_common_code(self):
        from unittest.mock import patch

        blocked = """
        <h2>The request / response that are contrary to the Web firewall security policies have been blocked.</h2>
        <table><tr><td>Detect time</td><td>2026-12-19 14:42:29</td></tr></table>
        """
        with patch("engine.fetcher_screen._fetch", return_value=(blocked, URL, "text/html", False)), patch(
                "engine.fetcher_screen._das_html", return_value=(PAGE, URL)):
            view = screen({"phase": "open", "url": URL})
        self.assertEqual(view["via"], "selenium")
        self.assertTrue(view["tables"])
        made = screen({"phase": "screen", "screen": view, "job": "rates"})
        self.assertEqual(made["kind"], "selenium")
        self.assertIn("with das_common(", made["code"])
        self.assertIn("# 진입 경로", made["code"])
        self.assertEqual([n.name for n in ast.walk(ast.parse(made["code"])) if isinstance(n, ast.FunctionDef)], ["process"])

        with patch("engine.fetcher_screen._fetch", side_effect=ValueError("화면을 불러오지 못했습니다. 공개 주소와 네트워크 연결을 확인하세요.")), patch(
                "engine.fetcher_screen._das_html", return_value=(PAGE, URL)):
            failed = screen({"phase": "open", "url": URL})
        self.assertEqual(failed["via"], "selenium")
        self.assertIn("with das_common(", screen({"phase": "screen", "screen": failed, "job": "rates"})["code"])

    def test_browser_firewall_page_is_not_acquired(self):
        from unittest.mock import patch

        blocked = """
        <h2>The request / response that are contrary to the Web firewall security policies have been blocked.</h2>
        <table><tr><td>Detect time</td><td>2026-12-19 14:42:29</td></tr></table>
        """
        with patch("engine.fetcher_screen._fetch", return_value=(blocked, URL, "text/html", False)), patch(
                "engine.fetcher_screen._das_html", return_value=(blocked, URL)):
            with self.assertRaisesRegex(ValueError, "웹 방화벽"):
                screen({"phase": "open", "url": URL})

        waiting = "<html><head><title>잠시만 기다리십시오…</title></head><body><a href='/'>site-logo-pt</a></body></html>"
        with patch("engine.fetcher_screen._fetch", side_effect=ValueError("화면을 불러오지 못했습니다 (403).")), patch(
                "engine.fetcher_screen._das_html", return_value=(waiting, URL)):
            with self.assertRaisesRegex(ValueError, "403"):
                screen({"phase": "open", "url": URL})

    def test_all_items_and_selected_item(self):
        made = build()
        self.assertEqual(made["calls"], 2)
        code = made["code"]
        self.assertIn("with das_common(", code)
        self.assertIn("A: Deposit", code)
        self.assertIn("B: Loan", code)
        self.assertIn("../crawled", code)
        self.assertEqual([n.name for n in ast.walk(ast.parse(code)) if isinstance(n, ast.FunctionDef)], ["process"])
        self.assertEqual(build(products=["B"])["calls"], 1)
        with self.assertRaisesRegex(ValueError, "GET"):
            build(PAGE.replace('method="get"', 'method="post"'))

    def test_requests_and_valid_item_columns_match(self):
        import types
        import pandas as pd
        view = screen({"phase": "open", "url": URL, "html": PAGE})
        made = screen(dict(phase="screen", screen=view, job="rates", save_mode="item",
                           save_path="out", generate_mode="both"))
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        response = MagicMock(content=PAGE.encode(), status_code=200, url=URL)
        with patch("requests.request", return_value=response):
            exec(made["code"], {"__name__": "__main__"})  # noqa: S102
        common = MagicMock()
        driver = common.driver
        driver.current_url = URL
        driver.find_elements.side_effect = lambda by, selector: [] if "rel~" in selector else [True]
        driver.find_element.return_value.text = "rates"
        driver.find_element.return_value.get_attribute.return_value = PAGE[PAGE.index("<table"):]
        driver.execute_script.return_value = 2
        factory = MagicMock()
        factory.return_value.__enter__.return_value = common
        with patch.dict(sys.modules, {"das_common": types.SimpleNamespace(das_common=factory)}):
            exec(made["valid_code"], {"__name__": "__main__"})  # noqa: S102
        for item in ("A", "B"):
            name = f"rates_{item}.csv"
            original = pd.read_csv(Path("out", name), dtype=str)
            self.assertEqual(original["ITEM"].tolist(), [item, item])
            self.assertTrue(original.equals(pd.read_csv(Path("out/VALID", name), dtype=str)))
        self.assertIn("OPTIONS = ['region']", build(MULTI, generate_mode="both")["valid_code"])

    def test_multiple_filters(self):
        self.assertEqual(build(MULTI)["calls"], 4)
        self.assertEqual(build(MULTI, products=["B"])["calls"], 1)
        self.assertIn("OPTIONS = ['region']", build(MULTI)["code"])

    @unittest.skipUnless(os.getenv("TEST_DAS_CHROME") == "1", "실제 das_common 및 Chrome 필요")
    def test_das_common_reads_a_public_table_after_fetch_error(self):
        from unittest.mock import patch
        from engine.fetcher_screen import _das_page

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(PAGE.encode())

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        local = f"http://127.0.0.1:{server.server_port}/rates"
        html, final = _das_page(local)
        self.assertIn("3.250", html)
        self.assertTrue(final.startswith("http://127.0.0.1:"))
        with patch("engine.fetcher_screen._fetch", side_effect=ValueError("화면을 불러오지 못했습니다.")), patch(
                "engine.fetcher_screen._das_html", return_value=(html, URL)):
            view = screen({"phase": "open", "url": URL})
        self.assertEqual(view["via"], "selenium")
        made = screen({"phase": "screen", "screen": view, "job": "rates", "save_path": "out"})
        self.assertIn("with das_common(", made["code"])
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        env = {"__name__": "fixture"}
        exec(made["code"], env)  # noqa: S102
        env["URL"] = local
        env["process"]()
        with Path("out/rates.csv").open(encoding="utf-8-sig") as file:
            rows = list(csv.reader(file))
        self.assertEqual(rows[0][:2], ["Bank", "Rate"])
        self.assertIn(["K", "3.250"], [row[:2] for row in rows])
        self.assertIn(["K", "4.50"], [row[:2] for row in rows])

    @unittest.skipUnless(os.getenv("TEST_DAS_CHROME") == "1", "실제 das_common 및 Chrome 필요")
    def test_real_common_and_pages(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                query = parse_qs(urlsplit(self.path).query)
                if "product" not in query:
                    self.send_error(404)
                    return
                product = query["product"][0]
                calls.append((product, query["region"][0]))
                data = PAGE
                if "page" not in query:
                    data += f'<a rel="next" href="/rates?product={product}&region={query["region"][0]}&page=2">Next</a>'
                else:
                    data = data.replace("4.50", "5.00")
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(data.encode())

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        env = {"__name__": "fixture"}
        exec(build(MULTI, save_mode="item", save_path="out")["code"], env)  # noqa: S102
        env["URL"] = f"http://127.0.0.1:{server.server_port}/rates"
        env["process"]()
        self.assertEqual(calls, [(p, r) for p in "AB" for r in ("01", "02") for _ in range(2)])
        for item in "AB":
            with Path(f"out/rates_{item}.csv").open(encoding="utf-8-sig") as file:
                expected = [["Bank", "Rate", "JOB_ITEM", "OPTION_region"]]
                expected.extend(["K", rate, item, region] for region in ("01", "02")
                                for rate in ("3.250", "4.50", "5.00"))
                self.assertEqual(list(csv.reader(file)), expected)

    @unittest.skipUnless(os.getenv("PYNOTE_LIVE") == "1" and os.getenv("TEST_DAS_CHROME") == "1",
                         "FSB 공개 화면과 실제 das_common 필요")
    def test_fsb_public_rates(self):
        from das_common import das_common
        from engine.fetcher_screen import _firewall_block
        from selenium.webdriver.support.ui import WebDriverWait

        pages = ["ratcodi_0100", "ratloanconf_0100", "ratloanconf_0500", "mobratcodi_0100"]
        root = "https://www.fsb.or.kr/"
        first = root + pages[0] + ".act"
        with tempfile.TemporaryDirectory() as folder, das_common(first, folder, headless=True, removefile=False) as common:
            for index, name in enumerate(pages):
                url = root + name + ".act"
                if index:
                    common.driver.get(url)
                    common.wait_for_page_load()
                html = common.driver.page_source
                self.assertFalse(_firewall_block(html), f"{name} FSB 웹 방화벽 차단")
                with self.subTest(page=name):
                    self.assertFalse("upstream connect error" in html, f"{name} FSB 중계망 연결 실패")
                    WebDriverWait(common.driver, 15).until(
                        lambda driver: "금리" in driver.page_source and driver.find_elements("css selector", "table td"))
                    view = screen({"phase": "open", "url": url, "html": common.driver.page_source})
                    tables = [t for t in view["tables"] if "금리" in " ".join(t["headers"]) and t["rows"]]
                    self.assertTrue(tables, "금리표 확인 불가")
                    for number, table in enumerate(tables, 1):
                        job = f"{name}_{number}"
                        made = screen({"phase": "screen", "screen": view, "source_mode": "selenium",
                                       "period_mode": "all", "products": None, "save_mode": "one",
                                       "selector": table["selector"], "job": job})
                        self.assertIn("with das_common(", made["code"])
                        print(job, "기본 조회 조합", made["calls"], made["notes"])
                        if os.getenv("PYNOTE_FSB_EXPORT") == "1":
                            output = Path("fsb_generated")
                            output.mkdir(exist_ok=True)
                            with (output / f"{job}.py").open("x", encoding="utf-8") as file:
                                file.write(made["code"])
