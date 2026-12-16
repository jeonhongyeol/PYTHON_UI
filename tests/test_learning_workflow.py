import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.auto_learning import AutoLearning, fingerprint
from engine.phi import GEMMA12_SETTINGS, GIB, check_budget, pressure_reason
from server import Workspace


class LearningWorkflow(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        self.state = base / "state"
        for name in ("DEMO", "VALID/DEMO", "SITE_GUIDE/web/ASIL", "DL"):
            (self.root / name).mkdir(parents=True)
        self.source = self.root / "DEMO/job.py"
        self.source.write_text("import requests\nrequests.get(url)\n")
        (self.root / "VALID/DEMO/check.py").write_text("driver.find_element('id', 'x')")
        (self.root / "SITE_GUIDE/web/ASIL/info.txt").write_text(
            "입수기간 2024", encoding="utf8"
        )
        self.app = Workspace(self.root, self.state, base / "out")
        self.enterContext(
            patch(
                "psutil.virtual_memory", return_value=SimpleNamespace(available=6 * GIB)
            )
        )

    def test_auto_reuse_remove_and_forget(self):
        worker = AutoLearning(self.app)
        worker.tick()
        self.assertFalse(self.app.error)
        self.assertEqual(self.app.knowledge_stats["code"], 2)
        self.assertTrue(worker.previous())
        with patch.object(self.app, "start") as start:
            worker.tick()
            start.assert_not_called()
        result = self.app.handle(
            "ask", {"question": "DEMO 입수 방식은?", "chat_mode": "ai"}
        )
        self.assertEqual({r["role"] for r in result["code_evidence"]}, {"PY", "VALID"})
        self.source.unlink()
        worker.tick()
        with closing(sqlite3.connect(self.app.project_knowledge.db)) as db:
            self.assertEqual(
                db.execute("SELECT path FROM evidence").fetchall(),
                [("VALID/DEMO/check.py",)],
            )
        self.app.handle("forget", {})
        reopened = Workspace(self.root, self.state, self.state.parent / "out")
        AutoLearning(reopened).tick()
        self.assertFalse(reopened.stats.get("updated"))
        reopened.start({}, background=False)
        self.assertFalse(reopened.learning_paused.exists())
        self.assertEqual(reopened.stats["python"], 1)

    def test_guide_does_not_override_editor(self):
        body = {"chat_mode": "ai", "question": "아실 입수기간 설명"}
        self.assertIn("2024", self.app.handle("ask", body)["text"])
        with patch.object(
            self.app.studio, "chat", return_value={"text": "editor"}
        ) as chat:
            result = self.app.handle(
                "ask",
                {
                    **body,
                    "source_scope": "file",
                    "focus": "DEMO/job.py",
                    "code": self.source.read_text(),
                    "code_intent": "explain",
                },
            )
            self.assertEqual(result["text"], "editor")
            self.assertNotIn("2024", str(chat.call_args))

    def test_filter_and_low_memory(self):
        before = fingerprint(self.root)
        (self.root / "DL/x.py").write_text("x=1")
        (self.root / "SITE_GUIDE/ignored.py").write_text("x=1")
        self.assertEqual(before, fingerprint(self.root))
        with patch(
            "psutil.virtual_memory",
            return_value=SimpleNamespace(available=500 * 1024**2),
        ):
            AutoLearning(self.app).tick()
            self.assertIn("보류", self.app.knowledge_stats["auto"])
        self.assertFalse(self.app.stats.get("updated"))

    def test_partial_ocr_language_not_cached(self):
        from engine.checklist_ocr import ChecklistOCR

        ocr = ChecklistOCR(self.state)
        image = self.root / "screen.png"
        image.write_bytes(b"fixture")
        partial = SimpleNamespace(
            returncode=0, stderr=b"Failed loading language 'kor'", stdout=b"wrong"
        )
        with (
            patch.object(ocr, "executable", return_value="tesseract"),
            patch("PIL.Image.open") as opened,
            patch("subprocess.run", return_value=partial),
        ):
            sample = opened.return_value.__enter__.return_value
            sample.width = sample.height = 100
            self.assertIn("OCR 실패", ocr.text(image)[1])
            self.assertEqual(ocr.cached(image), "")

    def test_gemma_memory(self):
        mem = {"available": 9 * GIB, "commit_available": 9 * GIB, "rss": GIB}
        check_budget(mem, 7 * GIB, 2048, GEMMA12_SETTINGS)
        for field in ("available", "commit_available"):
            low = {**mem, field: GIB // 2}
            self.assertTrue(pressure_reason(low, GEMMA12_SETTINGS))
            with self.assertRaises(ValueError):
                check_budget(low, 7 * GIB, 2048, GEMMA12_SETTINGS)
