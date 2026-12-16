import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from server import Workspace


class SyncTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "src"
        (self.root / "jobs").mkdir(parents=True)
        self.app = Workspace(self.root, base / "state", base / "out")

    def test_folder_prune(self):
        names = ["jobs/a.py", "b.py"]
        for name in names:
            (self.root / name).write_text("def old_name(): pass\n")
        self.app.catalogue.scan(self.root)
        action = "source-index-sync"
        self.app.handle(action, {"project": True})
        for name in names:
            (self.root / name).unlink()
        result = self.app.handle(
            action, {"project": True, "folder": "jobs", "tracked": names}
        )
        self.assertEqual(result["deleted"], ["jobs/a.py"])
        for db, table in [
            (self.app.source_index.db, "source_symbols"),
            (self.app.catalogue.db, "files"),
        ]:
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(
                    con.execute(f"SELECT path FROM {table}").fetchall(), [("b.py",)]
                )
        result = self.app.handle(action, {"path": "b.py"})
        self.assertTrue(result["missing"])
        self.assertEqual(self.app.catalogue.stats()["python"], 0)
        with self.assertRaises(ValueError):
            self.app.handle(action, {"project": True, "folder": "../other"})

    def test_deleted_folder_and_excluded_environment(self):
        env = self.root / "conda_env"
        (env / "conda-meta").mkdir(parents=True)
        (env / "noise.py").write_text("needle = 1")
        target = self.root / "jobs/work.py"
        target.write_text("needle = 2")
        self.assertEqual(len(self.app.handle("grep", {"query": "needle"})["hits"]), 1)
        self.assertEqual(self.app.sync_source_index()["updated"], 1)
        target.unlink()
        target.parent.rmdir()
        self.assertEqual(self.app.sync_source_index(folder="jobs")["removed"], 1)

    def test_search_pages(self):
        (self.root / "a.sql").write_bytes(("SELECT '한글'\n" * 101).encode("cp949"))
        (self.root / "jobs/b.py").write_text("#" * 100000 + "\n# 한글", encoding="utf8")
        hit = self.app.handle("grep", {"query": "한글"})
        self.assertTrue(hit["more"])
        last = self.app.handle("grep", {"query": "한글", "offset": 100})
        self.assertEqual([x["line"] for x in last["hits"]], [101, 2])
        view = self.app.handle("view", {"path": "jobs/b.py", "search": True})
        self.assertFalse(view["editable"])
        self.assertIn("한글", view["code"])
