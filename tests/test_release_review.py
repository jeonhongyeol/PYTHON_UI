import ast
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.request_style import changed
from server import Workspace


class ReleaseReview(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "project"
        self.root.mkdir()
        self.app = Workspace(self.root, base / "state", base / "out")

    def test_changed_expressions(self):
        baseline = ast.parse("requests.post(url, data=form)")
        for source in [
            "requests.post(other, data=form)",
            "requests.post(url, data=empty)",
            "requests.post(url, data=form, headers=h)",
        ]:
            self.assertTrue(changed(baseline, ast.parse(source)))
        self.assertFalse(
            changed(baseline, ast.parse("requests.post(url,data=form,timeout=5)"))
        )

    def test_encoding(self):
        f = self.root / "test.py"
        orig = "# coding: cp949\r\nname='서울'\r\n".encode("cp949")
        f.write_bytes(orig)
        view = self.app.view(f.name)
        for code in [view["code"].replace("cp949", "utf-8"), view["code"] + "# 🐍"]:
            with self.assertRaises(ValueError):
                self.app.save(f.name, code, view["revision"])
            self.assertEqual(f.read_bytes(), orig)

    def test_refresh(self):
        code = "import requests\nrequests.get(url)\n"
        for a in ("A", "B"):
            (self.root / a).mkdir()
            (self.root / a / "a.py").write_text(code)
        self.app.catalogue.scan(self.root)
        style = self.app.studio.phi.project_style
        self.assertTrue(style.recipe("API 입수", "", ""))
        path = "A/a.py"
        self.assertTrue(self.app.save(path, "x=1\n")["learning_synced"])
        self.assertFalse(style.recipe("API 입수", "", ""))
        (self.root / path).write_text(code)
        self.app.sync_source_index(folder="B")
        self.assertFalse(style.recipe("API 입수", "", ""))
        self.app.sync_source_index(folder="A")
        self.assertTrue(style.recipe("API 입수", "", ""))
        (self.root / path).write_text("if :\n")
        self.app.sync_source_index(path)
        self.assertFalse(style.recipe("API 입수", "", ""))
        self.assertEqual(self.app.catalogue.stats()["errors"], 1)

    def test_full_source(self):
        f = self.root / "big.py"
        text = ("# 한글 업무 소스입니다. " * 5 + "\r\n") * 1100 + "v=1\r\n"
        f.write_bytes(text.encode())
        preview = self.app.view(f.name)
        self.assertTrue(preview["clipped"])
        with self.assertRaises(ValueError):
            self.app.save(f.name, preview["code"], preview["revision"])
        data = self.app.handle("view", {"path": f.name, "full": True})
        self.assertEqual(data["code"], text)
        updated = text.replace("v=1", "v=2")
        self.app.save(f.name, updated.replace("\r\n", "\n"), data["revision"])
        self.assertEqual(f.read_bytes(), updated.encode())
        with self.assertRaisesRegex(ValueError, "원본"):
            self.app.handle(
                "ask",
                {
                    "focus": f.name,
                    "editor_revision": data["revision"],
                    "question": "수정해줘",
                },
            )
        with self.assertRaisesRegex(ValueError, "변경"):
            self.app.save(f.name, text, data["revision"])

    def test_post_save_index_failure(self):
        f = self.root / "code.py"
        f.write_text("v=1")
        with (
            patch.object(
                self.app.catalogue,
                "refresh_learned",
                side_effect=sqlite3.OperationalError,
            ),
            patch.object(self.app.source_index, "sync", side_effect=OSError),
        ):
            result = self.app.save(f.name, "v=2", self.app.view(f.name)["revision"])
        self.assertFalse(result["index_synced"])
        self.assertFalse(result["learning_synced"])
        self.assertEqual(result["revision"], self.app.view(f.name)["revision"])
        self.assertEqual(f.read_text(), "v=2")

    def test_cache_limit_and_disk_reuse(self):
        index = self.app.source_index
        source = "# sample\n" * 15000
        for i in range(12):
            index.sync(f"A/{i}.py", source, persist=True)
        self.assertLess(len(index.cache), 12)
        self.assertLessEqual(
            sum(v["cache_weight"] for v in index.cache.values()), 16 * 1024**2
        )
        self.assertTrue(index.sync("A/0.py", source, persist=True)[1])

    def test_bad_baseline_needs_review(self):
        from engine.file_merge import finalize_changes

        source = "if True\n    run()\n"
        patch_result = finalize_changes(
            source, "job.py", "", [(0, 7, "if True", "if True:")]
        )
        self.assertIn("원본 문법 오류", patch_result["warnings"][0])
