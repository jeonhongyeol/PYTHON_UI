import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

"""The Windows installer is pinned to D:\\Allama and loopback."""
import unittest
from pathlib import Path


class InstallScriptTests(unittest.TestCase):
    def test_allama_install_contract(self):
        script = Path("install_allama.ps1").read_text(encoding="utf-8")
        starter = Path("start_windows.bat").read_text(encoding="utf-8")
        self.assertIn(r"D:\Allama", script)
        self.assertIn(r"D:\Allama\models", script)
        self.assertIn("127.0.0.1:11434", script)
        self.assertIn("phi4-mini", script)
        self.assertIn("Ollama Inc", script)
        self.assertNotIn("0.0.0.0", script)
        self.assertNotIn("install_allama.ps1", starter)
        self.assertNotIn("--scan", starter)
        self.assertIn("PYNOTE_AUTO_DOWNLOAD=0", starter)
        self.assertIn("PYNOTE_LOCAL_URL=", starter)


class PhiDeliveryTests(unittest.TestCase):
    def test_gguf_matches_installer(self):
        from engine.model_profiles import defaults

        row = next(item for item in defaults() if item["id"] == "phi4-mini")
        import tempfile
        from contextlib import chdir
        from unittest.mock import patch

        import install_model

        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.object(
            install_model, "runtime"
        ), patch.object(install_model, "ensure_file") as ensure:
            self.assertFalse(install_model.prepare(single=True))
            ensure.assert_called_once()
            path, url, sha, size = ensure.call_args.args[:4]
            self.assertEqual(path.name, row["filename"])
            self.assertEqual(url, f"https://huggingface.co/{row['repo']}/resolve/{install_model.REVISIONS['phi4-mini']}/{row['filename']}")
            self.assertEqual((sha, size), (row["sha256"], row["bytes"]))
        self.assertEqual(row["license"], "MIT")
        self.assertEqual(row["bytes"], 2491874688)
        self.assertEqual(row["architecture"], "phi3")

    def test_ollama_chat_and_edit_use_same_backend(self):
        import io
        import json
        import tempfile
        from unittest.mock import patch
        from server import Workspace

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "src"
        root.mkdir()
        app = Workspace(
            root, base / "state", base / "out", "http://127.0.0.1:11434/api/chat"
        )
        model = app.studio.phi
        self.assertTrue(app.handle("engine-phi-status", {})["ollama"])
        responses = [
            io.BytesIO(
                json.dumps({"done": True, "message": {"content": text}}).encode()
            )
            for text in ("hello", "def f(x): return x+2")
        ]
        with (
            patch.object(model.client, "open", side_effect=responses) as post,
            patch("engine.phi.snapshot", return_value={"available": 12 * 1024**3}),
        ):
            self.assertIn(
                "hello",
                app.handle("ask", {"question": "안녕", "local_model": True})["text"],
            )
            edit = app.handle(
                "engine-edit",
                {"question": "2 더하기", "code": "def f(x): return x", "symbol": "f"},
            )
            self.assertIn("x+2", edit["code"])
            for call in post.call_args_list:
                payload = json.loads(call.args[0].data)
                self.assertEqual(payload["model"], "phi4-mini")
                self.assertEqual(payload["keep_alive"], 0)
                self.assertEqual(payload["options"]["num_thread"], 1)
