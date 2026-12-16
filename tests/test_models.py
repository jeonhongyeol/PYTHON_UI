import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from engine.runtime.bench import RuleBackend, measure
from engine.runtime.manager import ModelManager, RESERVE_BYTES
from engine.runtime.profiles import PROFILES, render_chat
from server import Workspace


def gguf(path, architecture, name=None):
    def text(value):
        raw = value.encode()
        return struct.pack("<Q", len(raw)) + raw

    def pair(key, value):
        return text(key) + struct.pack("<I", 8) + text(value)

    blob = struct.pack("<IIQQ", 0x46554747, 3, 0, 2)
    blob += pair("general.architecture", architecture) + pair("general.name", name or architecture)
    Path(path).write_bytes(blob)


class Ready:
    def __init__(self):
        self.started = []
        self.stopped = 0

    def start(self, command):
        self.started.append(command)
        return {"id": len(self.started)}

    def stop(self, handle):
        self.stopped += 1


def binary():
    return {"found": True, "path": "/usr/bin/llama-server", "version": "test", "jinja": True,
            "context": True, "threads": True, "reasoning": True}


class ModelTests(unittest.TestCase):
    def test_templates_and_registration_keep_the_engine_independent(self):
        self.assertEqual(len(PROFILES), 8)
        for profile_id in ("gemma3-1b", "phi4-mini", "gemma3-4b"):
            self.assertIn("<|user|>" if profile_id=="phi4-mini" else "<start_of_turn>user", render_chat(profile_id, [{"role": "user", "content": "안녕"}], False))
            self.assertNotIn("<think>", render_chat(profile_id, [{"role": "user", "content": "안녕"}], False))
        self.assertIn("<think>", render_chat("granite-4.2-3b", [{"role": "user", "content": "안녕"}], True))
        self.assertIn("<|startoftext|>", render_chat("lfm3-1.7b", [{"role": "user", "content": "안녕"}], False))
        self.assertIn("<|think|>", render_chat("gemma4-e2b", [{"role": "user", "content": "안녕"}], True))
        self.assertNotIn("<|think|>", render_chat("gemma4-e2b", [{"role": "user", "content": "안녕"}], False))
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        gguf(base / "lfm.gguf", "lfm3")
        gguf(base / "other.gguf", "other")
        (base / "note.txt").write_text("x", encoding="utf-8")
        manager = ModelManager(base / "models.db", memory=lambda: RESERVE_BYTES, probe=binary, spawner=Ready())
        saved = manager.register("lfm3-1.7b", base / "lfm.gguf", threads=2, context=2048, thinking=False)
        self.assertTrue(saved["architecture_match"])
        self.assertIn("전환 가능", saved["compatibility"]["thinking"])
        self.assertIn("-t", saved and manager.load("lfm3-1.7b")["command"])
        mismatched = manager.register("phi4-mini", base / "other.gguf")
        self.assertFalse(mismatched["architecture_match"])
        with self.assertRaises(ValueError):
            manager.register("lfm3-1.7b", base / "note.txt")
        with self.assertRaises(ValueError):
            manager.register("gemma4-e2b", base / "lfm.gguf", threads=9)

    def test_one_model_idle_release_and_memory_fallback(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        gguf(base / "a.gguf", "phi3")
        gguf(base / "b.gguf", "gemma4")
        clock = {"now": 0}
        spawner = Ready()
        manager = ModelManager(base / "models.db", clock=lambda: clock["now"], memory=lambda: RESERVE_BYTES,
                               probe=binary, spawner=spawner)
        manager.register("phi4-mini", base / "a.gguf", thinking=False)
        manager.register("gemma4-e2b", base / "b.gguf", thinking=False)
        first = manager.load("phi4-mini")
        self.assertEqual(first["command"][first["command"].index("--reasoning") + 1], "off")
        self.assertIn("127.0.0.1", first["command"])
        with self.assertRaises(ValueError):
            manager.load("gemma4-e2b")
        self.assertEqual(len(spawner.started), 1)
        manager.mark(True)
        clock["now"] = 500
        manager.poll()
        self.assertEqual(spawner.stopped, 0)
        manager.mark(False)
        clock["now"] = 700
        manager.poll()
        self.assertEqual(spawner.stopped, 1)
        low = ModelManager(base / "low.db", memory=lambda: 100, probe=binary, spawner=spawner)
        low.register("phi4-mini", base / "a.gguf")
        self.assertEqual(low.load("phi4-mini")["backend"], "rule")
        unknown = ModelManager(base / "unknown.db", memory=lambda: None, probe=binary, spawner=spawner)
        unknown.register("phi4-mini", base / "a.gguf")
        self.assertIn("측정할 수 없어", unknown.load("phi4-mini")["reason"])

    def test_compare_keeps_unrun_model_numbers_empty(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        gguf(base / "a.gguf", "phi3")
        manager = ModelManager(base / "models.db", memory=lambda: RESERVE_BYTES, probe=binary, spawner=Ready())
        manager.register("phi4-mini", base / "a.gguf")
        runs = manager.compare()
        self.assertEqual(runs[0]["backend"], "rule")
        self.assertEqual(runs[0]["korean_rate"], 1)
        self.assertEqual(runs[0]["preserve_rate"], 1)
        self.assertEqual(runs[1]["status"], "미측정")
        self.assertIsNone(runs[1].get("korean_rate"))
        stored = manager.runs()
        self.assertIsNone(stored[1]["tokens_per_sec"])
        self.assertIsNone(stored[1]["load_ms"])

        class Scripted:
            def __init__(self, ids):
                self.ids = ids
                self.timings = {"load_ms": 12, "first_token_ms": 4, "tokens_per_sec": 8}

            def complete(self, kind):
                if kind == "korean":
                    return {"text": json.dumps(self.ids)}
                if kind == "syntax":
                    return {"text": "def add(a):\n    return a\n"}
                if kind == "task":
                    return {"rows": []}
                return {"text": "def fetch():\n    return 1\n"}

        weak = measure(Scripted(["DF-09"]), rss=1234)
        weak.update(model_id="scripted-weak", backend="scripted")
        strong = measure(RuleBackend(), rss=2345)
        strong.update(model_id="scripted-strong", backend="scripted")
        manager.save_run(weak)
        manager.save_run(strong)
        rows = manager.runs()
        self.assertLess(rows[-2]["korean_rate"], rows[-1]["korean_rate"])
        self.assertEqual(rows[-2]["max_rss_bytes"], 1234)
        self.assertEqual(rows[-1]["task_rate"], 1)

    def test_workspace_lists_eight_profiles(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "das"
        root.mkdir()
        app = Workspace(root, base / "state", base / "out")
        board = app.handle("engine-models", {})
        self.assertEqual(len(board["profiles"]), 8)
        self.assertEqual(board["backend"], "rule")

    def test_second_load_waits_for_the_lock(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        gguf(base / "a.gguf", "phi3")
        gguf(base / "b.gguf", "granite")
        state = {"inside": 0, "max": 0}
        gate = threading.Lock()

        class Blocking:
            def start(self, command):
                with gate:
                    state["inside"] += 1
                    state["max"] = max(state["max"], state["inside"])
                threading.Event().wait(0.05)
                with gate:
                    state["inside"] -= 1
                return {}

            def stop(self, handle):
                return None

        manager = ModelManager(base / "models.db", memory=lambda: RESERVE_BYTES, probe=binary, spawner=Blocking())
        manager.register("phi4-mini", base / "a.gguf")
        manager.register("granite-4.2-3b", base / "b.gguf", thinking=True)
        errors = []

        def attempt(model_id):
            try:
                manager.load(model_id)
            except ValueError as exc:
                errors.append(str(exc))

        left = threading.Thread(target=attempt, args=("phi4-mini",))
        right = threading.Thread(target=attempt, args=("granite-4.2-3b",))
        left.start()
        right.start()
        left.join(3)
        right.join(3)
        self.assertEqual(state["max"], 1)
        self.assertEqual(len(errors), 1)
