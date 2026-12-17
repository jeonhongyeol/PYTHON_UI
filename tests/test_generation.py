import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

"""Chat generation of agency collect/parse jobs, without calling a real API."""
import importlib.util
import os
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

from server import Workspace


CONFIG = {
    "common_params": {"pageSize": 100},
    "targets": [
        {"name": name, "url": "https://data.example/api", "method": "GET",
         "params": {"region": region, "startDate": "2026-01-01", "pageNo": 1, "pageSize": 100},
         "rows": "data.items", "columns": ["id", "name"]}
        for name, region in (("seoul", "서울"), ("busan", "부산"), ("daegu", "대구"), ("incheon", "인천"))
    ] + [{
        "name": "gwangju", "url": "https://data.example/api", "method": "POST",
        "params": {"region": "광주", "startDate": "2026-01-01", "pageNo": 1, "pageSize": "100"},
        "rows": "missing.items", "columns": ["id", "name"],
    }],
}


class GenerationTests(unittest.TestCase):
    def test_preview_then_save_and_run(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root, output = base / "source", base / "craweld"
        root.mkdir()
        app = Workspace(root, base / "state", output)
        question = "기관=예시기관 작업명=sales 입수 파싱 코드 작성해줘 재시도 1회"
        preview = app.handle("ask", {"question": question, "draft": None, "config": json.dumps(CONFIG)})
        self.assertFalse(output.exists())
        self.assertIn("allow_redirects=False", preview["files"]["script/C30_sales.py"])
        self.assertIn("startDate", preview["text"])
        config = json.loads(preview["files"]["url/config.json"])
        self.assertEqual(config["common_params"], {"pageSize": 100, "startDate": "2026-01-01", "pageNo": 1})
        self.assertEqual(config["targets"][0]["params"], {"region": "서울", "pageSize": 100})
        self.assertEqual(config["targets"][4]["params"], {"region": "광주", "pageSize": "100"})
        self.assertNotIn("files", app.handle("ask", {"question": "API 요청 코드를 설명해줘", "draft": None}))

        saved = app.handle("ask", {"question": "파일로 저장해줘", "draft": preview["draft"],
                                   "config": json.dumps(CONFIG)})
        dest = output / "예시기관"
        self.assertTrue((dest / "script/C30_sales.py").is_file())
        self.assertTrue((dest / "script/P30_sales.py").is_file())
        self.assertFalse((dest / "parsed/meta/cordless.csv").exists())
        with self.assertRaisesRegex(ValueError, "덮어쓰지"):
            app.handle("ask", {"question": "파일로 저장해줘", "draft": saved["draft"],
                               "config": json.dumps(CONFIG)})

        calls = []

        def request(method, url, timeout=None, **kwargs):
            calls.append((method, kwargs))
            if method == "GET" and sum(item[0] == "GET" for item in calls) == 1:
                raise fake.ConnectionError("temporary")
            response = types.SimpleNamespace(
                status_code=200, content=b"{}", raise_for_status=lambda: None,
                json=lambda: {"data": {"items": [{"id": 1, "name": "=서울"}]}})
            return response

        fake = types.ModuleType("requests")
        fake.RequestException = type("RequestException", (Exception,), {})
        fake.Timeout = type("Timeout", (fake.RequestException,), {})
        fake.ConnectionError = type("ConnectionError", (fake.RequestException,), {})
        fake.request = request
        previous = sys.modules.get("requests")
        sys.modules["requests"] = fake
        try:
            collector = self.load(dest / "script/C30_sales.py")
            self.assertEqual(collector.main(), 0)
            self.assertEqual(collector.ATTEMPTS, 2)
            parser = self.load(dest / "script/P30_sales.py")
            self.assertEqual(parser.main(), 1)
        finally:
            if previous is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = previous
        self.assertEqual(sum(method == "GET" for method, _ in calls), 5)
        self.assertEqual(sum(method == "POST" for method, _ in calls), 1)
        self.assertEqual(calls[2][1]["params"]["region"], "부산")
        self.assertIn("'=서울", (dest / "parsed/seoul.csv").read_text(encoding="utf-8-sig"))
        self.assertFalse((dest / "parsed/gwangju.csv").exists())
        if os.name != "nt":  # POSIX mode bits are not Windows ACLs.
            self.assertEqual((dest / "script/C30_sales.py").stat().st_mode & 0o777, 0o600)
            self.assertEqual((dest / "url").stat().st_mode & 0o777, 0o700)

    def test_draft_does_not_capture_unrelated_questions(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root, output = base / "source", base / "craweld"
        root.mkdir()
        app = Workspace(root, base / "state", output)
        preview = app.handle("ask", {"question": "기관=예시기관 작업명=sales 입수 코드 작성해줘",
                                     "config": json.dumps(CONFIG)})
        for question in ("API 요청 코드를 설명해줘", "get 함수를 찾아줘", "처음으로 돌아가", "파일을 만들어 설명해줘"):
            answer = app.handle("ask", {"question": question, "draft": preview["draft"], "config": json.dumps(CONFIG)})
            self.assertNotIn("files", answer)
        self.assertFalse(output.exists())

    def test_secret_and_bad_json_rejected(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = Workspace(base / "source", base / "state", base / "craweld")
        (base / "source").mkdir()
        private = json.dumps({"targets": [{"name": "sales", "url": "https://10.1.2.3/api"}]})
        self.assertIn("10.1.2.3", app.handle("ask", {"question": "입수 코드 작성해줘", "config": private})["files"]["url/config.json"])
        for config in ('{"targets":[{"name":"sales","url":"https://data.example/api","params":{"api_key":"x"}}]}',
                       '{"targets":[{"name":"sales","url":"https://169.254.169.254/latest"}]}',
                       '{"targets":[{"name":"sales","url":"https://localhost/api"}]}',
                       "{", "https://user:pw@data.example/api"):
            with self.assertRaises(ValueError):
                app.handle("ask", {"question": "입수 코드 작성해줘", "config": config})

    def load(self, path):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
