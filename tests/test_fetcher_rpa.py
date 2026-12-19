import ast
import csv
import os
import subprocess
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Barrier, Thread
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "script"))
from engine.fetcher_screen import screen

URL = "https://stats.example/public"
PAGE = """<form method="post" action="/rates">
<input type="hidden" name="hiddenField" value="notForExport">
<select name="product"><option value="A">Deposit</option><option value="B">Loan</option></select>
<button type="button" onclick="show(1)">조회</button></form>
<table id="rates"><tr><th>Bank</th><th>Rate</th></tr><tr><td>Old</td><td>0</td></tr></table>
<button id="next" onclick="show(2)">다음</button>
<script>
function show(n){
 const item = document.querySelector('select').value;
 setTimeout(() => {
 document.querySelector('#rates').innerHTML =
 '<tr><th>Bank</th><th>Rate</th></tr><tr><td rowspan="2">'+item+'</td><td>3.250</td></tr><tr><td>'+n+'.00</td></tr>';
 document.querySelector('#next').disabled = n == 2;
 }, 120);
}
</script>"""


def build(name, html=PAGE):
    view = screen({"phase": "open", "url": URL, "html": html})
    return screen({"phase": "screen", "screen": view, "source_mode": "rpa", "job": name, "save_path": "out"})


class RpaTests(unittest.TestCase):
    def test_form_jobs(self):
        made = build("rates")
        self.assertEqual((made["calls"], made["kind"]), (2, "rpa"))
        code = made["code"]
        # Verify execution mode, even when the generated script accepts a CLI override.
        helper = MagicMock()
        for args, headless in [([], True), (["--desktop"], False)]:
            with patch.dict(sys.modules, rpa_common=helper), patch.object(sys, "argv", ["fetcher.py", *args]):
                helper.rpa_common.return_value.__enter__.return_value.collect.return_value = (["Rate"], [("3",)])
                exec(code, {"__name__": "__main__", "__file__": __file__})  # noqa: S102
                self.assertEqual(helper.rpa_common.call_args.kwargs["headless"], headless)
        self.assertNotIn("notForExport", code)
        self.assertIn("from rpa_common import rpa_common", code)
        self.assertEqual([n.name for n in ast.walk(ast.parse(code)) if isinstance(n, ast.FunctionDef)], ["process"])
        with self.assertRaises(ValueError):
            build("bad", PAGE.replace("/rates", "https://other.example/rates"))

    @unittest.skipUnless(os.getenv("TEST_RPA_CHROME") == "1", "RPA 공통 모듈 필요")
    def test_same_output_collision(self):
        from rpa_common import rpa_common

        base = self.enterContext(tempfile.TemporaryDirectory())
        first = rpa_common(URL, base)
        other = rpa_common(URL, base)
        with first.stack, other.stack:
            first.reserve("rates.csv")
            first.save_csv("rates.csv", ["rate"], [("3.250",)])
            with self.assertRaises(RuntimeError):
                other.save_csv("rates.csv", ["rate"], [("wrong",)])
        self.assertFalse((Path(base) / "rates.csv.lock").exists())
        self.assertEqual((Path(base) / "rates.csv").read_text(encoding="utf-8-sig"), "rate\n3.250\n")

    @unittest.skipUnless(os.getenv("TEST_RPA_CHROME") == "1", "실제 RPA Chrome 검사")
    def test_two_processes(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        barrier = Barrier(2, timeout=30)

        posted = []

        class Fixture(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = self.rfile.read(int(self.headers["Content-Length"]))
                product = "A" if b"product=A" in payload else "B"
                posted.append(product)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(f'<table id="rates"><tr><th>Rate</th></tr><tr><td>{product} 3.10</td></tr></table>'.encode())

            def do_GET(self):
                if self.path == "/post":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(PAGE.replace('type="button" onclick="show(1)"', 'type="submit"').encode())
                    return
                if self.path != "/public":
                    self.send_error(404)
                    return
                barrier.wait()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(PAGE.encode())

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Fixture))
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, daemon=True).start()
        env = dict(os.environ, PYTHONPATH=str(ROOT / "script"))
        env.pop("DISPLAY", None)
        # Keep the public URL validator intact and inject only the local fixture transport.
        setup = f"""
import rpa_common
from urllib.parse import urlsplit
original = rpa_common.rpa_common.open
def local(self):
    self.url = 'http://127.0.0.1:{server.server_port}/public'
    self.origin = urlsplit(self.url)[:2]
    original(self)
rpa_common.rpa_common.open = local
"""
        workers = {}
        for name in ("bank1", "bank2"):
            path = base / (name + ".py")
            path.write_text(setup + build(name)["code"], encoding="utf-8")
            proc = subprocess.Popen([sys.executable, str(path)], cwd=base, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.addCleanup(proc.kill)
            workers[name] = proc
        for name, proc in workers.items():
            output = proc.communicate(timeout=90)[0]
            self.assertEqual(proc.returncode, 0, output)
            with (base / "out" / (name + ".csv")).open(encoding="utf-8-sig") as stream:
                records = list(csv.reader(stream))
            self.assertEqual(records[0], ["Bank", "Rate", "JOB_FREQ", "JOB_ITEM"])
            self.assertEqual(records[1:], [[p, rate, "", p] for p in "AB" for rate in ("3.250", "1.00", "2.00")])
        self.assertEqual(len(list((base / "out").iterdir())), 2)
        path = base / "post.py"
        path.write_text(setup.replace("/public", "/post") + build("posted")["code"], encoding="utf-8")
        subprocess.run([sys.executable, str(path)], cwd=base, env=env, check=True, timeout=60)
        self.assertEqual(posted, ["A", "B"])
        with (base / "out/posted.csv").open(encoding="utf-8-sig") as stream:
            self.assertEqual(list(csv.reader(stream))[1:], [["A 3.10", "", "A"], ["B 3.10", "", "B"]])
