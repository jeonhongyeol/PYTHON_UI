import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from app.project import Catalogue
from app.project_view import ProjectView
from app.main import Window, QApplication


class ProjectTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = base / "개발 프로젝트"
        self.db = base / "index.db"
        self.index = Catalogue(self.db)
        inner = self.folder / "jobs" / "강남"
        inner.mkdir(parents=True)
        self.file = inner / "download.py"
        self.marker = base / "executed"
        self.file.write_text(f"""import requests as rq
open({str(self.marker)!r}, 'w')
def collect(url):
    note = 'NOT_PART_OF_INDEX'
    response = rq.get(url)
    return response.json()
""", encoding="utf-8")
        (self.folder / "common.py").write_text(
            "from das_common import das_common\nclass Job:\n    def load(self, bot):\n"
            "        bot.click_element('id', 'send')\n", encoding="utf-8")
        (inner / "bad.py").write_text("if True\n    print(3)")
        (inner / ".venv").mkdir()
        (inner / ".venv" / "library.py").write_text("x=1")

    def test_existing_chat_index_upgrade(self):
        import sqlite3
        from contextlib import closing
        from engine.knowledge import Knowledge

        self.index.scan(self.folder)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP INDEX symbols_path_line")
        reopened = Catalogue(self.db)
        with closing(sqlite3.connect(self.db)) as db:
            columns = [row[2] for row in db.execute("PRAGMA index_info(symbols_path_line)")]
        self.assertEqual(columns, ["path", "line"])
        knowledge = Knowledge(self.db.with_name("examples.db"))
        hits = knowledge.lookup("requests.get", reopened)
        self.assertTrue(any("jobs/강남/download.py:3" in hit["origin"]
                            and "def collect" in hit["excerpt"] for hit in hits))
        self.assertFalse(self.marker.exists())

    def test_local_knowledge(self):
        self.assertEqual(self.index.scan(self.folder), (3, 0, 1))
        self.assertFalse(self.marker.exists())
        index = Catalogue(self.db)
        hit = index.search("click_element 어디서 호출해?")[0]
        self.assertEqual((hit.path, hit.line, hit.context), ("common.py", 4, "Job.load"))
        self.assertEqual(index.search("문법 오류")[0].line, 1)
        self.assertEqual(index.search("collect 정의")[0].line, 3)
        self.assertIn("requests.get(5행)", index.describe(index.search("collect 정의")[0]))
        self.assertIn("collect", index.describe(index.search("download.py")[0]))
        self.assertIn("대기 제한", index.search("코드 검토", "API")[0].name)
        self.assertIn("def collect", index.source(index.search("collect")[0]))
        self.assertNotIn(b"NOT_PART_OF_INDEX", self.db.read_bytes())
        self.assertEqual(index.scan(self.folder), (3, 2, 1))
        self.file.write_text("def 새함수(): pass", encoding="utf-8")
        (self.folder / "common.py").unlink()
        with self.assertRaises((OSError, ValueError)):
            index.source(hit)
        self.assertEqual(index.scan(self.folder), (2, 0, 1))
        self.assertFalse(index.search("collect"))
        self.assertFalse(index.search("click_element"))
        index.forget()
        self.assertFalse(index.search())
        self.assertTrue(self.file.exists())

    def test_cancel_and_changed_source(self):
        self.index.scan(self.folder)
        hit = self.index.search("collect")[0]
        self.file.write_text("pass")
        with self.assertRaises(ValueError):
            self.index.source(hit)
        with self.assertRaises(InterruptedError):
            self.index.scan(self.folder, cancelled=lambda: True)
        self.assertEqual(self.index.search("collect")[0], hit)

    def test_link_is_not_followed(self):
        external = self.folder.parent / "outside.py"
        external.write_text("def outside_function(): pass")
        try:
            (self.folder / "shortcut.py").symlink_to(external)
        except OSError:
            self.skipTest("심볼릭 링크 생성 권한 없음")
        self.index.scan(self.folder)
        self.assertFalse(self.index.search("outside_function"))

    def test_window(self):
        app = QApplication.instance() or QApplication([])
        w = Window()
        w.project = ProjectView(w, self.db)
        self.addCleanup(w.close)
        with patch("socket.socket.connect", side_effect=AssertionError):
            w.ask.setText(str(self.folder))
            w.submit()
            self.assertTrue(w.project.worker.wait(5000))
            app.processEvents()
            w.ask.setText("내 코드에서 click_element 어디서 호출해?")
            w.submit()
            self.assertIn("Job.load", w.project.answer.text())
            self.assertIn("bot.click_element", w.project.preview.toPlainText())
            self.assertFalse(self.marker.exists())

    def test_rescan_skips_unchanged_files_and_model_dir(self):
        hidden = self.folder / "Model"
        hidden.mkdir()
        (hidden / "weight.py").write_text("def hidden_weight():\n    return 1\n", encoding="utf-8")
        self.index.scan(self.folder, allow_empty=True)
        self.assertFalse(any(hit.path.startswith("Model/") for hit in self.index.symbols()))
        from app.project import read_file
        seen = []

        def spy(root, name, *args, **kwargs):
            seen.append(name)
            return read_file(root, name, *args, **kwargs)

        with patch("app.project.read_file", spy):
            count, reused, errors = self.index.scan(self.folder, allow_empty=True)
        self.assertEqual(seen, ["jobs/강남/bad.py"])
        self.assertEqual((count, reused, errors), (3, 2, 1))
        self.file.write_text(self.file.read_text(encoding="utf-8") + "\ndef extra_marker(url):\n    return url\n",
                             encoding="utf-8")
        self.index.scan(self.folder, allow_empty=True)
        self.assertIn("extra_marker", [hit.name for hit in self.index.symbols() if hit.kind == "함수"])
