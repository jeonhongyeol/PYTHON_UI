import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import hashlib
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine.code_validator import validate
from engine.inference_engine import generate, regenerate
from engine.memory_manager import fits, lower_priority, snapshot
from engine.model_loader import Loader
from engine.model_manager import Hub
from engine.model_profiles import defaults
from engine.model_router import route
from engine.performance_tracker import Tracker
from server import Workspace

PLAN = "상품번호 기준 중복을 제거하고 가격 1만원 이상인 상품을 가격 내림차순으로 엑셀 저장"
ROOM = 12 * 1024 ** 3
INSTALLED = ["lfm3-1.7b", "granite-4.2-3b", "phi4-mini"]
SAMPLE = """# 한글 머리글
def fetch(url):
    return url
"""


def payload(text):
    raw = text.encode()
    row = {"id": "sample", "level": 1, "name": "샘플", "quant": "Q4_K_M", "repo": "acme/sample",
           "filename": "sample.gguf", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
           "license": "테스트", "license_note": "", "official": False, "architecture": "lfm3",
           "llama": "테스트", "url": "https://huggingface.co/acme/sample/resolve/main/sample.gguf"}
    return raw, row


class Pieces:
    def __init__(self, raw, stop_after=None):
        self.raw = raw
        self.stop_after = stop_after
        self.calls = 0

    def open(self, url, received):
        self.calls += 1
        body = self.raw[received:]
        chunks = [body[: self.stop_after], body[self.stop_after :]] if self.stop_after else [body]
        return (206 if received else 200), iter(chunk for chunk in chunks if chunk)


class RouterTests(unittest.TestCase):
    def test_modes_and_memory_choose_without_loading_weights(self):
        clear = route(PLAN, installed=INSTALLED, available=ROOM)
        self.assertEqual(clear["choice"], "rule")
        self.assertFalse(clear["ambiguous"])
        long_code = "x = 1\n" * 500
        accurate = route("이 함수를 수정해 줘", long_code, mode="accuracy", installed=INSTALLED, available=ROOM)
        self.assertEqual(accurate["choice"], "phi4-mini")
        fast = route("이 함수를 수정해 줘", long_code, mode="speed", installed=INSTALLED, available=ROOM)
        self.assertEqual(fast["choice"], "lfm3-1.7b")
        saving = route("이 함수를 수정해 줘", long_code, mode="memory", installed=INSTALLED, available=ROOM)
        self.assertEqual(saving["choice"], "lfm3-1.7b")
        manual = route(PLAN, mode="manual", manual="granite-4.2-3b", installed=INSTALLED, available=ROOM)
        self.assertEqual(manual["choice"], "granite-4.2-3b")
        tight = route("이 함수를 수정해 줘", "x = 1\n" * 100, installed=INSTALLED, available=4 * 1024 ** 3)
        self.assertEqual(tight["choice"], "rule")
        unknown = route("이 함수를 수정해 줘", "x = 1\n", installed=INSTALLED, available=None)
        self.assertEqual(unknown["choice"], "rule")
        missing = route("이 함수를 수정해 줘", "x = 1\n" * 100, installed=["lfm3-1.7b"], available=ROOM)
        self.assertEqual(missing["choice"], "lfm3-1.7b")
        ambiguous = route("모호하게 수정하고 설명도 해 줘", installed=INSTALLED, available=ROOM, tie_break=lambda _text: 2)
        self.assertTrue(ambiguous["ambiguous"])
        self.assertEqual(ambiguous["choice"], "granite-4.2-3b")
        kept = route("이 함수를 수정해 줘", "x = 1\n" * 100, installed=INSTALLED, available=ROOM,
                     loaded="phi4-mini", keep=True)
        self.assertEqual(kept["choice"], "phi4-mini")
        self.assertTrue(any("유지" in reason for reason in kept["reasons"]))

    def test_history_changes_priority_only_after_enough_rows(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        tracker = Tracker(base / "metrics.db")
        with self.assertRaises(ValueError):
            tracker.record({"model": "lfm3-1.7b", "quant": "Q4_K_M", "task": "edit", "source": "mock",
                            "input_tokens": 1, "output_tokens": 1, "password": "secret=abc"})
        for _ in range(5):
            tracker.record({"model": "lfm3-1.7b", "quant": "Q4_K_M", "task": "edit", "source": "mock",
                            "input_tokens": 8, "output_tokens": 8, "total_ms": 100, "max_rss": 1000,
                            "syntax_ok": 1, "task_ok": 1, "retries": 0})
        self.assertEqual(tracker.prefer("edit"), "lfm3-1.7b")
        chosen = route("이 함수를 수정해 줘", "x = 1\n" * 100, installed=INSTALLED, available=ROOM, history=tracker.prefer)
        self.assertEqual(chosen["choice"], "lfm3-1.7b")
        self.assertEqual(tracker.rows("llama"), [])
        text = (base / "metrics.db").read_bytes()
        self.assertNotIn(b"secret", text)
        self.assertNotIn(b"def ", text)

    def test_validation_retry_does_not_run_the_candidate(self):
        marker = Path(self.enterContext(tempfile.TemporaryDirectory())) / "ran.txt"
        bad = SAMPLE.replace("return url", f"open({str(marker)!r}, 'w').write('x')\n    return missing_name")
        report = validate(SAMPLE, bad, 2, 3, "fetch")
        self.assertFalse(report["ok"])
        self.assertFalse(marker.exists())
        calls = []

        def produce(model):
            calls.append(model)
            if len(calls) < 3:
                return "def fetch(:\n"
            return SAMPLE.replace("return url", "return url\n    _retry = 3")

        # The third result changes the body but the header stays, so preservation needs the real span.
        result = regenerate(SAMPLE, "phi4-mini", "granite-4.2-3b", produce, 2, 3, "fetch")
        self.assertTrue(result["ok"])
        self.assertEqual(result["retries"], 2)
        self.assertEqual(result["model"], "granite-4.2-3b")
        self.assertFalse(marker.exists())

        def always_bad(_model):
            return "def fetch(url, extra):\n    return url\n"

        failed = regenerate(SAMPLE, "phi4-mini", "lfm3-1.7b", always_bad, 2, 3, "fetch")
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["code"], SAMPLE)
        self.assertEqual(failed["retries"], 2)
        self.assertEqual(len(calls), 3)

    def test_download_resumes_and_checks_hash_on_a_fixture(self):
        raw, row = payload("GGUF-fixture-not-a-weight")
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        partial = base / "sample.gguf.partial"
        partial.write_bytes(raw[:4])
        loader = Loader(base, Pieces(raw))
        saved = loader.download(row)
        self.assertEqual(saved["state"], "설치됨")
        self.assertEqual((base / "sample.gguf").read_bytes(), raw)
        loader.remove(row)
        stopper = Pieces(raw, stop_after=4)

        def open_and_cancel(url, received):
            status, chunks = stopper.open(url, received)

            def wrapped():
                first = True
                for chunk in chunks:
                    if not first:
                        loader.stop(row["id"])
                    first = False
                    yield chunk

            return status, wrapped()

        loader.transport.open = open_and_cancel
        stopped = loader.download(row)
        self.assertEqual(stopped["state"], "중단")
        self.assertEqual((base / "sample.gguf.partial").read_bytes(), raw[:4])
        with self.assertRaises(ValueError):
            bad = dict(row, sha256="0" * 64)
            Loader(base / "bad", Pieces(raw)).download(bad)
        self.assertFalse((base / "bad" / "sample.gguf").exists())

    def test_local_http_resume_is_not_a_model_run(self):
        raw = b"abcdefghijklmnopqrstuvwxyz012345"
        digest = hashlib.sha256(raw).hexdigest()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                start = 0
                header = self.headers.get("Range")
                if header:
                    start = int(header.split("=")[1].split("-")[0])
                body = raw[start:]
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        port = server.server_address[1]
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "sample.gguf.partial").write_bytes(raw[:6])
        row = dict(payload(raw.decode())[1])
        row["url"] = f"http://127.0.0.1:{port}/sample.gguf"
        row["sha256"] = digest
        row["bytes"] = len(raw)
        saved = Loader(base, allow_loopback=True).download(row)
        self.assertEqual(saved["state"], "설치됨")
        catalog = {item["id"]: item for item in defaults()}
        self.assertEqual(catalog["lfm3-1.7b"]["sha256"], "3793e1e6e2266919d6e015287221b41100175a98eddaba92e111aed3b05c93c4")
        self.assertEqual(catalog["granite-4.2-3b"]["bytes"], 2244011552)
        self.assertFalse(catalog["phi4-mini"]["official"])
        self.assertIn("bartowski", catalog["phi4-mini"]["repo"])

    def test_hub_keeps_mock_and_llama_results_apart(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        hub = Hub(base)
        board = hub.resources()
        self.assertFalse(board["shared"]["fts5"])
        self.assertEqual(len(board["shared"]["modules_done"]), 200)
        compared = hub.compare()
        self.assertTrue(compared["mock"])
        self.assertEqual(compared["llama"], [])
        self.assertTrue(all(row["source"] == "mock" for row in compared["mock"]))
        draft = hub.draft(PLAN)
        self.assertEqual(draft["source"], "rule")
        self.assertIn("product_rows", draft["code"])
        code = generate("함수를 수정해 줘", SAMPLE, "phi4-mini")
        self.assertEqual(code["source"], "mock")
        self.assertIn("_retry = 3", code["code"])
        self.assertIn("# 한글 머리글", code["code"])
        root = base / "das"
        root.mkdir()
        app = Workspace(root, base / "state", base / "out")
        routed = app.handle("engine-route", {"question": PLAN, "mode": "auto"})
        self.assertEqual(routed["choice"], "rule")
        listed = app.handle("engine-catalog", {})
        self.assertEqual(len(listed["models"]), 3)
        self.assertIn("Apache-2.0", listed["models"][1]["preflight"]["license"])
        memory = snapshot()
        self.assertTrue(memory["measured"] is False or isinstance(memory["available"], int))
        weights = {item["id"]: item for item in defaults()}
        self.assertFalse(fits(1024, weights["lfm3-1.7b"]["bytes"]))
        self.assertFalse(lower_priority(type("Proc", (), {"nice": lambda _self, _value: (_ for _ in ()).throw(OSError("no"))})()).get("applied"))
