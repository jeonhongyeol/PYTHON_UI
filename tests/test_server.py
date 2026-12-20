import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from server import Handler, Workspace, options


class LinuxTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.base / "das"
        self.state = self.base / "data"
        jobs = self.root / "a" / "b"
        jobs.mkdir(parents=True)
        self.file = jobs / "collect.py"
        self.file.write_text("import requests\ndef fetch_data(url):\n    return requests.get(url, timeout=12)\n")
        (self.root / "result.json").write_text('{"rows":[{"price":12345}]}')
        (self.root / "saved.csv").write_text("name,price\nsample,12345")
        (self.root / "large.py").write_text(" " * 2001)
        self.app = Workspace(self.root, self.state)

    def test_cli_no_dependencies(self):
        cmd = [sys.executable, "-S", "script/server.py", "--scan-only", "--state", str(self.state),
               "--root", str(self.root), "--max-kb", "2"]
        result = json.loads(subprocess.check_output(cmd))
        self.assertEqual((result["python"], result["large"], result["disabled"]), (1, 1, 2))
        result = json.loads(subprocess.check_output(cmd + ["--include-json", "--include-csv"]))
        self.assertEqual((result["json"], result["csv"], result["reused"]), (1, 1, 1))
        app = Workspace(self.root, self.state)
        self.assertIn("rows.price", app.handle("ask", {"question": "rows.price"})["text"])
        for name in ["saved.csv", "result.json", "../outside.py", "large.py"]:
            with self.assertRaises(ValueError):
                app.handle("open", {"path": name})

    def test_editor(self):
        self.app.start(options({}), background=False)
        code = self.app.handle("open", {"path": "a/b/collect.py"})["code"]
        choices = self.app.handle("complete", {"prefix": "fetch_"})["choices"]
        self.assertEqual(choices[0]["text"], "fetch_data(url)")
        update = self.app.handle("edit", {"code": code, "question": "API 타임아웃 25초로 변경"})
        self.assertIn("timeout=25", update["code"])
        self.assertEqual(code, self.file.read_bytes().decode("utf-8"))
        self.app.handle("forget", {})
        self.assertEqual(self.app.handle("search", {})["hits"], [])
        self.assertTrue(self.file.is_file())

    def test_http(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.workspace = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        connection = HTTPConnection(*server.server_address, timeout=3)
        self.addCleanup(connection.close)
        published = self.base / "web"
        published.mkdir(parents=True)
        (published / "index.html").write_text("published-ai", encoding="utf-8")
        server.web_root = published
        connection.request("GET", "/")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b"published-ai")
        server.web_root = Path(__file__).parents[1] / "web"
        for path, expected in [("/", 200), ("/app.js", 200), ("/fetcher.js", 200), ("/server.py", 404)]:
            connection.request("GET", path)
            response = connection.getresponse()
            self.assertEqual(response.status, expected)
            if path == "/":
                self.assertEqual(response.getheader("Referrer-Policy"), "no-referrer")
                self.assertEqual(response.getheader("Cross-Origin-Resource-Policy"), "same-origin")
            response.read()
        headers = {"X-PyNote": "1", "Content-Type": "application/json", "Host": "127.0.0.1"}
        for site, expected in [(None, 200), ("same-origin", 200), ("cross-site", 403)]:
            if site:
                headers["Sec-Fetch-Site"] = site
            connection.request("POST", "/api/status", "{}", headers)
            response = connection.getresponse()
            self.assertEqual(response.status, expected)
            response.read()

    def test_oversized_limit_rejected(self):
        for value in [0, True, "2000", 2_000_001]:
            with self.assertRaises(ValueError):
                options({"max_bytes": value})

    def test_saved_plan_restoration(self):
        doc = {"history": ["#q '한글' 입력 → #go 클릭", "대기 15초", "1단계 값을 '서울'로 변경"]}
        expected = self.app.handle("plan", doc)
        restored = json.loads(json.dumps(doc, ensure_ascii=False))
        restored["code"] = "not part of a plan"
        self.assertEqual(self.app.handle("plan", restored), expected)
        for invalid in [None, {}, "", "  ", "x"*1001, "8단계 삭제", "\ud800"]:
            with self.assertRaisesRegex(ValueError, "4번째 요청"):
                self.app.handle("plan", {"history": doc["history"]+[invalid]})
        for invalid in [[], ["#go 클릭"]*51, "not a list"]:
            with self.assertRaises(ValueError):
                self.app.handle("plan", {"history": invalid})

    def test_plan_replay(self):
        history = ["대기 12초 → 선택자 'input[name=\"q\"]'에 'A 그리고 B → C' 입력 → #go 클릭",
                   "2단계 선택자 '#submit'로 변경", "1단계 값을 '한글'로 변경 → 2단계 클릭"]
        plan = self.app.handle("plan", {"history": history})
        self.assertEqual(len(plan["steps"]), 2)
        self.assertEqual(plan["timeout"], 12)
        self.assertIn("input[name=\"q\"]", plan["code"])
        self.assertIn("#submit", plan["code"])
        self.assertIn("page.html", plan["code"])
        self.assertIn("A 그리고 B → C", self.app.handle("plan", {"history": history[:1]})["code"])
        for bad in ["#x '실패", "#x 클릭 →", "#x #y 클릭", "#x 선택", "99단계 삭제"]:
            with self.assertRaises(ValueError):
                self.app.handle("plan", {"history": [bad]})

    def test_download_page_marks_installed_and_missing(self):
        from engine.model_profiles import annotate_download_html, download_catalog, installed_file
        folder = self.base / "models"
        folder.mkdir()
        (folder / "ready.gguf").write_bytes(b"abc")
        self.assertTrue(installed_file(folder, "ready.gguf", 3))
        self.assertFalse(installed_file(folder, "ready.gguf", 4))
        page = (
            '<article data-file="ready.gguf" data-bytes="3"><strong class="badge">미확인</strong>A</article>'
            '<article data-file="later.gguf" data-bytes="3"><strong class="badge">미확인</strong>B</article>'
        )
        marked = annotate_download_html(page, folder)
        self.assertIn('class="installed"', marked)
        self.assertIn("설치됨", marked)
        self.assertIn('class="missing"', marked)
        self.assertIn("미설치", marked)
        catalog = self.app.handle("engine-performance", {})["catalog"]
        self.assertEqual(len(catalog), len(download_catalog(self.app.studio.phi.folder)))
        self.assertTrue(any(row["in_settings"] for row in catalog))
        self.assertTrue(any(not row["in_settings"] for row in catalog))
        guide = (Path(__file__).parents[1] / "Model" / "download.html").read_text(encoding="utf-8")
        self.assertIn("성능 설정에 없는 추가 모델", guide)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.workspace = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        connection = HTTPConnection(*server.server_address, timeout=3)
        self.addCleanup(connection.close)
        connection.request("GET", "/model-download.html")
        response = connection.getresponse()
        body = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn("성능 설정에 없는 추가 모델", body)
        self.assertIn("미설치", body)
        self.assertNotIn(">미확인<", body)
