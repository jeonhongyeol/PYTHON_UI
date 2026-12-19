import os
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.fetcher_screen import screen

URL = "https://rates.example/public"
HTML = '<a href="/rates.csv" download>Export</a>'
CSV = b"Bank,Rate\r\nSample,3.250\r\n"


def generate():
    view = screen({"phase": "open", "url": URL, "html": HTML})
    return screen({"phase": "screen", "screen": view, "source_mode": "rpa", "job": "rates",
                   "rpa_output": "file", "rpa_button": "Export", "save_path": "out"})


class FileTests(unittest.TestCase):
    def test_file_code(self):
        made = generate()
        self.assertEqual(made["output"], "file")
        self.assertIn("common.download", made["code"])
        self.assertIn("--record", made["code"])
        self.assertNotIn("common.collect(", made["code"])


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        pages = {
            "/public": HTML,
            "/frame": '<iframe src="/inside"></iframe>',
            "/inside": """<button onclick="window.open('/result')">조회</button>""",
            "/result": '<table id="rates"><tr><th>Rate</th></tr><tr><td>3.250</td></tr></table>',
            "/visual": """<button style="position:absolute;left:100px;top:100px;width:400px;height:120px;
                        font:48px Arial" onclick="document.title='success'">EXPORT</button>""",
        }
        if self.path == "/rates.csv":
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", "attachment; filename=rates.csv")
            content = CSV
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            content = pages.get(self.path, "").encode()
        self.end_headers()
        self.wfile.write(content)


@unittest.skipUnless(os.getenv("TEST_RPA_CHROME") == "1", "로컬 Chrome 필요")
class VisualTests(unittest.TestCase):
    def setUp(self):
        import rpa_common

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Fixture))
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        self.host = f"http://127.0.0.1:{server.server_port}"
        original = rpa_common.rpa_common.open
        host = self.host

        def local(common):
            common.url = host + urlsplit(common.url).path
            common.origin = urlsplit(common.url)[:2]
            original(common)

        self.enterContext(patch.object(rpa_common.rpa_common, "open", local))
        self.common = rpa_common.rpa_common

    def test_download_generated(self):
        from contextlib import chdir

        self.enterContext(chdir(self.root))
        exec(generate()["code"], {"__name__": "__main__", "__file__": str(self.root / "fetcher.py")})  # noqa: S102
        self.assertEqual((self.root / "out/rates.csv").read_bytes(), CSV)

    def test_popup_from_frame(self):
        with self.common("https://rates.example/frame", self.root, timeout=5) as bot:
            bot.click_text("조회")
            self.assertEqual(bot.collect({}, "#rates", submit=False), (["Rate"], [("3.250",)]))
            bot.open()
            self.assertEqual(len(bot.driver.window_handles), 1)

    def test_error_file(self):
        from rpa_common import _validate_file
        path = self.root / "rates.csv"
        path.write_bytes(b"<html>Web firewall security policies</html>")
        with self.assertRaises(ValueError):
            _validate_file(path, ".csv")

    @unittest.skipUnless(os.getenv("TEST_DESKTOP_RPA") == "1", "전용 가상 화면 필요")
    def test_desktop_and_headless(self):
        from rpa_common import _patch
        for desktop in (False, True):
            with self.subTest(desktop=desktop), self.common("https://rates.example/visual", self.root, headless=not desktop) as bot:
                image, _ = bot._surface(desktop)
                bot.replay([{"delay": 0, "size": list(image.size), "point": [200, 150],
                             "patch": _patch(image, 200, 150)}], desktop)
                bot.wait.until(lambda d: d.title == "success")
                bot.open()
                bot.click_ocr("EXPORT", desktop)
                bot.wait.until(lambda d: d.title == "success")

    @unittest.skipUnless(os.getenv("TEST_DESKTOP_RPA") == "1", "녹화용 Chrome 화면 필요")
    def test_record_on_preview(self):
        import json

        from selenium.webdriver.chrome.webdriver import WebDriver

        path = self.root / "sample.steps.json"
        with self.common("https://rates.example/visual", self.root) as bot:
            original = WebDriver.execute_script
            clicks = []

            def simulate(driver, script, *args):
                if script == "return window.task":
                    if not clicks:
                        original(driver, """
                            const img=document.getElementById('screen');
                            if (!img.naturalWidth) return;
                            const r=img.getBoundingClientRect();
                            img.dispatchEvent(new MouseEvent('click', {clientX:r.x+200*r.width/img.naturalWidth,
                                clientY:r.y+150*r.height/img.naturalHeight}));
                        """)
                        if original(driver, script):
                            clicks.append(True)
                    else:
                        driver.find_element("id", "save").click()
                return original(driver, script, *args)

            with patch.object(WebDriver, "execute_script", simulate):
                bot.record(path)
            steps = json.loads(path.read_text())["steps"]
            self.assertEqual(len(steps), 1)
            bot.open()
            bot.replay(steps)
            self.assertEqual(bot.driver.title, "success")

    @unittest.skipUnless(os.getenv("TEST_KOR_RPA") == "1", "한국어 인식 모델 필요")
    def test_korean_ocr(self):
        with self.common("https://rates.example/visual", self.root) as bot:
            bot.driver.execute_script("document.querySelector('button').innerText='조회'")
            bot.click_ocr("조회", lang="kor")
            bot.wait.until(lambda d: d.title == "success")


@unittest.skipUnless(os.getenv("PYNOTE_LIVE") == "1" and os.getenv("TEST_RPA_CHROME") == "1",
                     "실제 FSB 공시 화면 확인")
class FsbLiveTests(unittest.TestCase):
    def test_public_download(self):
        """Only a real, readable FSB file qualifies. Keep it outside the source tree."""
        from contextlib import ExitStack
        from datetime import datetime

        import pandas as pd
        from rpa_common import AccessBlocked, rpa_common

        output = Path("../crawled") / datetime.now().strftime("fsb_%Y%m%d_%H%M%S")
        for page in ("ratedepo_0100", "ratcodi_0100", "ratloanconf_0100",
                     "ratloanconf_0500", "mobratcodi_0100"):
            url = f"https://www.fsb.or.kr/{page}.act"
            with ExitStack() as cleanup:
                try:
                    bot = cleanup.enter_context(rpa_common(url, output))
                except AccessBlocked as exc:
                    self.fail(str(exc))
                except ValueError as exc:
                    with self.subTest(page=page):
                        self.fail(str(exc))
                    continue
                cleanup.enter_context(self.subTest(page=page))
                bot.wait.until(lambda d: "금리" in d.find_element("tag name", "body").text)
                view = screen({"phase": "open", "url": url, "html": bot.driver.page_source})
                table = next((t for t in view["tables"] if "금리" in " ".join(t["headers"]) and t["rows"]), None)
                self.assertIsNotNone(table, "비교할 금리표 없음")
                made = screen({"phase": "screen", "screen": view, "job": page, "source_mode": "rpa",
                               "rpa_output": "file", "products": None, "period_mode": "all"})
                (output / (page + ".py")).write_text(made["code"], encoding="utf-8")
                # Compare the original, unmodified on-screen selection to its export.
                path = bot.download({}, "", page)
                if path.suffix in {".xls", ".xlsx"}:
                    data = pd.read_excel(path, header=None, dtype=str, keep_default_na=False)
                else:
                    self.assertIn(path.suffix, {".csv", ".tsv"})
                    try:
                        data = pd.read_csv(path, sep=None, engine="python", header=None, dtype=str,
                                           encoding="utf-8-sig", keep_default_na=False)
                    except UnicodeDecodeError:
                        data = pd.read_csv(path, sep=None, engine="python", header=None, dtype=str,
                                           encoding="cp949", keep_default_na=False)
                headers, rows = bot.collect({}, table["selector"], submit=False)
                exported = data.values.tolist()
                self.assertEqual(exported[0], headers)
                self.assertEqual(len(exported) - 1, len(rows))
                self.assertEqual(exported[1], list(rows[0]))
                print(page, path, len(rows), "화면 기본 조건 일치 · 전체 조합 수", made["calls"])
