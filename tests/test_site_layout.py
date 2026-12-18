import platform
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import tempfile
import unittest
from pathlib import Path

from app.site_layout import LIGHT_MODEL, place, prepare
from engine.model_manager import Hub
from server import Workspace


class SiteLayoutTests(unittest.TestCase):
    def test_python_ai_folders(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "PYTHON_AI"
        layout = place(base)
        self.assertEqual(layout.program, base / "script")
        self.assertEqual(layout.model, base / "Model")
        self.assertEqual(layout.web, base / "web")
        self.assertEqual(layout.system, platform.system().lower())
        self.assertEqual(place(base / "script").model, layout.model)

    def test_publish_writes_the_loopback_target_itself(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())) / "PYTHON_AI"
        source = base / "pages"
        source.mkdir(parents=True)
        (source / "index.html").write_text('<script src="config.js"></script><button id="weightLight">', encoding="utf-8")
        (source / "app.js").write_text("function apiBase(){return window.PYNOTE_LOOPBACK;}\n", encoding="utf-8")
        layout = prepare(base, source)
        config = layout.web / "config.js"
        config.write_text('window.PYNOTE_API = "/ai-api";\n', encoding="utf-8")
        prepare(base, source, port=8731)
        text = config.read_text(encoding="utf-8")
        self.assertIn('window.PYNOTE_LOOPBACK = "http://127.0.0.1:8731";', text)
        self.assertNotIn("ai-api", text)
        self.assertNotIn("site-guide", text)
        self.assertNotIn("8002", text)
        page = (Path(__file__).parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("PYNOTE_LOOPBACK", page)
        self.assertNotIn("site-guide", page)
        self.assertNotIn("8002", page)
        hub = Hub(base / "state", layout.model)
        hub.loader.status = lambda row: {"id": row["id"], "state": "설치됨", "received": 1, "total": 1, "error": ""}
        self.assertEqual(hub.start_light(), {"started": False, "id": "lfm3-1.7b", "state": "설치됨"})
        seen = {}

        class NoNet:
            def open(self, url, received):
                seen["url"] = url
                raise ValueError("테스트에서는 받지 않습니다.")

        hub.loader.status = lambda row: {"id": row["id"], "state": "없음", "received": 0, "total": row["bytes"], "error": ""}
        hub.loader.transport = NoNet()
        self.assertEqual(hub.start_light()["started"], True)
        self.assertEqual(hub.resources()["light"], LIGHT_MODEL)
        app = Workspace(base / "learn", base / "state", base / "out", model_dir=layout.model, web_dir=layout.web)
        listed = app.handle("engine-catalog", {})
        self.assertEqual(listed["model_dir"], str(layout.model))
        self.assertEqual(listed["web_dir"], str(layout.web))
        self.assertEqual(app.handle("status", {})["app"], "pynote")
        self.assertEqual(len(listed["models"]), 3)
