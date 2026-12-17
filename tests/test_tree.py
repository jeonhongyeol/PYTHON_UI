import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import tempfile
import unittest

from app.project import list_tree
from server import Workspace


class TreeTests(unittest.TestCase):
    def test_lists_project_python_and_skips_hidden_links(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        base = home / "das"
        script = base / "ASIL" / "script"
        script.mkdir(parents=True)
        (script / "C30_a.py").write_text("def fetch():\n    return 1\n", encoding="utf-8")
        secret = base / ".secret"
        secret.mkdir()
        (secret / "x.py").write_text("x = 1\n", encoding="utf-8")
        (base / "note.txt").write_text("메모", encoding="utf-8")
        (base / "jump").symlink_to(script, target_is_directory=True)
        entries, truncated = list_tree(base)
        paths = [item["path"] for item in entries]
        self.assertIn("ASIL/script/C30_a.py", paths)
        self.assertNotIn(".secret/x.py", paths)
        self.assertFalse(any("jump" in path for path in paths))
        self.assertFalse(any(path.endswith(".txt") for path in paths))
        self.assertFalse(truncated)
        weights = base / "Model"
        weights.mkdir()
        (weights / "skip.py").write_text("x = 1\n", encoding="utf-8")
        app = Workspace(base, home / "state", home / "out")
        listed = app.handle("browse", {})
        self.assertEqual(Path(listed["root"]).resolve(), base.resolve())
        self.assertEqual([item["path"] for item in listed["entries"]], ["ASIL", "Model", "note.txt"])
        opened_dir = app.handle("browse", {"path": "ASIL/script"})
        self.assertEqual([item["path"] for item in opened_dir["entries"]], ["ASIL/script/C30_a.py"])
        opened = app.handle("view", {"path": "ASIL/script/C30_a.py"})
        self.assertIn("def fetch", opened["code"])
        self.assertFalse(opened["clipped"])
        huge = script / "C30_big.py"
        huge.write_text("x = 1\n" * 40000, encoding="utf-8")
        preview = app.handle("view", {"path": "ASIL/script/C30_big.py"})
        self.assertTrue(preview["clipped"])
        self.assertLess(len(preview["code"].encode()), 96_000)
        with self.assertRaises(ValueError):
            app.handle("view", {"path": "../out/outside.py"})
        self.assertEqual([item["path"] for item in app.handle("browse", {"path": "Model"})["entries"]], ["Model/skip.py"])
        self.assertFalse(app.handle("view", {"path": "Model/skip.py"})["editable"])
        target = script / "C30_a.py"
        saved = app.handle("save", {"path": "ASIL/script/C30_a.py", "code": "def fetch(url):\n    return requests.get(url, timeout=15)\n"})
        self.assertGreater(saved["bytes"], 0)
        self.assertIn("timeout=15", target.read_text(encoding="utf-8"))
        answer = app.handle("ask", {"question": "API 타임아웃 25초로 변경", "mentions": ["ASIL/script/C30_a.py"]})
        self.assertIn("ASIL/script/C30_a.py", answer["text"])
        self.assertIn("timeout=25", answer["proposal"])
        self.assertIn("-", answer["diff"])
        self.assertIn("+", answer["diff"])
        app.handle("save", {"path": "ASIL/script/C30_a.py", "code": answer["proposal"]})
        self.assertIn("timeout=25", app.handle("view", {"path": "ASIL/script/C30_a.py"})["code"])
        changed = app.handle("diff", {"path": "ASIL/script/C30_a.py", "code": "def fetch(url):\n    return 1\n"})
        self.assertIn("fetch", changed["diff"])
        self.assertIn("ASIL/script/C30_a.py", app.handle("files", {})["paths"])
        found = app.handle("grep", {"query": "timeout=25"})
        self.assertEqual(found["hits"][0]["path"], "ASIL/script/C30_a.py")
        self.assertFalse(any(hit["path"].startswith("Model/") for hit in found["hits"]))
        with self.assertRaises(ValueError):
            app.handle("grep", {"query": ""})
        with self.assertRaises(ValueError):
            app.handle("save", {"path": "../out/outside.py", "code": "x = 1\n"})
        with self.assertRaises(ValueError):
            app.handle("save", {"path": "Model/skip.py", "code": "x = 1\n"})

    def test_data_editor_and_paginated_listing(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        base = home / "project"
        base.mkdir()
        csv = base / "data.csv"
        csv.write_bytes("지역,수량\r\n서울,1\r\n".encode("cp949"))
        js = base / "data.json"
        js.write_bytes(b"\xef\xbb\xbf" + '{"id": "001"}\r\n'.encode("utf-8"))
        binary = base / "sample.xlsx"
        binary.write_bytes(b"PK\x00\x01")
        (base / "README.md").write_text("memo", encoding="utf-8")
        app = Workspace(base, home / "state", home / "out")
        paths = [item["path"] for item in app.handle("browse", {})["entries"]]
        self.assertEqual(paths, ["data.csv", "data.json", "README.md", "sample.xlsx"])
        viewed = app.handle("view", {"path": "data.csv"})
        self.assertTrue(viewed["editable"])
        self.assertEqual(viewed["encoding"], "cp949")
        app.handle("save", {"path": "data.csv", "code": "지역,수량\n서울,2\n", "revision": viewed["revision"]})
        self.assertEqual(csv.read_bytes(), "지역,수량\r\n서울,2\r\n".encode("cp949"))
        with self.assertRaises(ValueError):
            app.handle("save", {"path": "data.csv", "code": "stale", "revision": viewed["revision"]})
        opened = app.handle("view", {"path": "data.json"})
        self.assertTrue(opened["editable"])
        app.handle("save", {"path": "data.json", "code": '{"id": "002"}\n', "revision": opened["revision"]})
        self.assertEqual(js.read_bytes(), b"\xef\xbb\xbf" + b'{"id": "002"}\r\n')
        with self.assertRaises(ValueError):
            app.handle("save", {"path": "data.json", "code": "{"})
        self.assertFalse(app.handle("view", {"path": "sample.xlsx"})["editable"])
        with self.assertRaises(ValueError):
            app.handle("save", {"path": "sample.xlsx", "code": "corrupt"})
        for index in range(305):
            (base / f"row-{index:03}.txt").touch()
        page = app.handle("browse", {})
        self.assertTrue(page["truncated"])
        tail = app.handle("browse", {"offset": page["next_offset"]})
        self.assertFalse(tail["truncated"])
        all_paths = [item["path"] for item in page["entries"] + tail["entries"]]
        self.assertEqual(len(all_paths), 309)
        self.assertEqual(len(set(all_paths)), 309)
        with self.assertRaises(ValueError):
            app.handle("browse", {"path": "../project"})
