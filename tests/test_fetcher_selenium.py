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
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.fetcher_screen import screen

URL = "https://bank.example/rates"
PAGE = """<form action="/rates" method="get">
<select name="product"><option value="A">Deposit</option><option value="B">Loan</option></select></form>
<table id="rates"><tr><th>Bank</th><th>Rate</th></tr>
<tr><td rowspan="2">K</td><td>3.250</td></tr><tr><td>4.50</td></tr></table>"""


def build(html=PAGE, **options):
    view = screen({"phase": "open", "url": URL, "html": html})
    return screen(dict(phase="screen", screen=view, source_mode="selenium", job="rates", **options))


class SeleniumGeneratorTests(unittest.TestCase):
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
                calls.append(product)
                data = PAGE
                if "page" not in query:
                    data += f'<a rel="next" href="/rates?product={product}&page=2">Next</a>'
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
        exec(build(save_mode="item", save_path="out")["code"], env)  # noqa: S102
        env["URL"] = f"http://127.0.0.1:{server.server_port}/rates"
        env["process"]()
        self.assertEqual(calls, ["A", "A", "B", "B"])
        for item in "AB":
            with Path(f"out/rates_{item}.csv").open(encoding="utf-8-sig") as file:
                self.assertEqual(list(csv.reader(file)), [["Bank", "Rate", "JOB_ITEM"],
                    ["K", "3.250", item], ["K", "4.50", item], ["K", "5.00", item]])

    @unittest.skipUnless(os.getenv("PYNOTE_LIVE") == "1" and os.getenv("TEST_DAS_CHROME") == "1",
                         "FSB 공개 화면과 실제 das_common 필요")
    def test_fsb_public_rates(self):
        from das_common import das_common
        from engine.fetcher_screen import _firewall_block

        url = "https://www.fsb.or.kr/ratcodi_0100.act"
        with tempfile.TemporaryDirectory() as folder, das_common(url, folder, headless=True, removefile=False) as common:
            html = common.driver.page_source
            self.assertFalse(_firewall_block(html), "FSB 웹 방화벽 차단")
            self.assertNotIn("upstream connect error", html, "FSB 중계망 연결 실패")
            view = screen({"phase": "open", "url": url, "html": html})
            tables = [t for t in view["tables"] if "금리" in " ".join(t["headers"]) and t["rows"]]
            self.assertTrue(tables, "금리표 확인 불가")
            made = screen({"phase": "screen", "screen": view, "source_mode": "selenium",
                           "selector": tables[0]["selector"], "job": "rates"})
            self.assertIn("with das_common(", made["code"])
