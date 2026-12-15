import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from app.minimal_edit import lf, minimal_edit, restore_endings
from server import Workspace


class MinimalEditTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "source"
        root.mkdir()
        self.path = root / "demo.py"
        self.app = Workspace(root, base / "state", base / "out")

    def test_disk(self):
        for encoding in ("utf-8-sig", "utf-8", "cp949"):
            text = f"# coding: {encoding}\r\n# 한글  \n\r\ndef f( x ):\n\treturn  x+1   \r\n\nval = 3"
            raw = text.encode(encoding)
            self.path.write_bytes(raw)
            view = self.app.view("demo.py")
            source = lf(view["code"])
            self.assertEqual(
                self.app.diff("demo.py", source)["diff"], "변경점이 없습니다."
            )
            self.app.save("demo.py", source.replace("x+1", "x+2"), view["revision"])
            self.assertEqual(self.path.read_bytes(), raw.replace(b"x+1", b"x+2"))
            self.app.save("demo.py", source + "  \n")
            self.assertEqual(
                lf(self.path.read_bytes().decode(encoding)), source + "  \n"
            )

    def test_insert(self):
        self.assertEqual(
            restore_endings("a\r\nb\nc", "a\nnew\nb\nc"), "a\r\nnew\r\nb\nc"
        )
        self.assertEqual(restore_endings("a\rb\rc", "a\nc"), "a\rc")
        self.assertEqual(restore_endings("a\nb", "a  \nb\n"), "a  \nb\n")

    def test_tokens(self):
        source = "def f( x ):\r\n\t# 한글\r\n\t\r\n\treturn  x[ 'a' ]   # keep  "
        self.assertEqual(
            minimal_edit(source, 'def f(x): return x["b"]\n'),
            source.replace("'a'", "'b'"),
        )
        self.assertEqual(minimal_edit(source, 'def f(x): return x["a"]\n'), source)
        source = "def f( x ):\n\treturn  int( x )   # note\n\n"
        self.assertEqual(
            minimal_edit(source, "def f(x): return int(x, 10)"),
            source.replace("x )   #", "x, 10 )   #"),
        )

    def test_method(self):
        source = "class C:\n\tdef f( self ):\n\t\treturn  1   \n"
        phi = self.app.studio.phi
        with (
            patch.object(phi, "available", return_value=["phi4-mini"]),
            patch.object(phi, "run", return_value="def f(self): return 2"),
        ):
            result = self.app.handle(
                "engine-edit",
                {"symbol": "C.f", "code": source, "question": "반환값 2로 수정"},
            )
        self.assertEqual(result["code"], source.replace("1", "2"))

    def test_semantics(self):
        original = "def f():\n    return 'a b'\n"
        self.assertEqual(
            minimal_edit(original, "def f(): return 'ab'"),
            original.replace("a b", "ab"),
        )
        candidate = "def f():\n    return 1\n"
        self.assertEqual(
            minimal_edit("def f():\n    return 1 # 설명\n", candidate, "주석 삭제"),
            candidate,
        )
