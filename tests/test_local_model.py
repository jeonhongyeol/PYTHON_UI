import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

"""Local Qwen stays on loopback and never falls through to a public model."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.local_model import LocalModel
from server import Workspace


class Recorder(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        incoming = json.loads(self.rfile.read(size))
        self.server.seen = incoming
        if self.path.endswith("/v1/chat/completions"):
            payload = {"choices": [{"message": {"content": "openai-local"}}]}
        else:
            payload = {"message": {"content": "ollama-local"}}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class LocalModelTests(unittest.TestCase):
    def test_public_and_proxy_targets_rejected(self):
        for url in ("https://api.openai.com/v1/chat/completions", "http://10.0.0.5:11434/api/chat",
                    "http://localhost:11434/api/chat", "http://127.0.0.1:11434@evil.example/api/chat",
                    "http://2130706433:11434/api/chat"):
            with self.assertRaises(ValueError):
                LocalModel(url)

    def test_loopback_ignores_proxy_and_does_not_save(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        port = server.server_address[1]
        os.environ["HTTP_PROXY"] = os.environ["http_proxy"] = "http://127.0.0.1:9"
        self.addCleanup(os.environ.pop, "HTTP_PROXY", None)
        self.addCleanup(os.environ.pop, "http_proxy", None)
        for path, expected in (("/api/chat", "ollama-local"), ("/v1/chat/completions", "openai-local")):
            model = LocalModel(f"http://127.0.0.1:{port}{path}", timeout=3)
            self.assertIn(expected, model.answer("기관 코드 초안")["text"])
            self.assertEqual(server.seen["messages"][0]["role"], "system")
            self.assertNotIn("http://", server.seen["messages"][1]["content"])
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "source").mkdir()
        app = Workspace(base / "source", base / "state", base / "craweld", f"http://127.0.0.1:{port}/api/chat")
        answer = app.handle("ask", {"question": "파일로 저장해줘", "local_model": True, "draft": {"job": "sales"}})
        self.assertTrue(answer["local"])
        self.assertNotIn("files", answer)
        self.assertFalse((base / "craweld").exists())
        self.assertTrue(app.status()["local_model"])
        offline = Workspace(base / "source", base / "state2", base / "out")
        self.assertIn("외부로 보내지 않았고", offline.handle("ask", {"question": "안녕", "local_model": True})["text"])
        missing = LocalModel("http://127.0.0.1:9/api/chat", timeout=2)
        self.assertIn("외부 모델로는 다시 시도하지", missing.answer("안녕")["text"])
