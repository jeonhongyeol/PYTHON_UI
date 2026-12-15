import sqlite3

"""Offline contract checks. Run only synthetic data in temporary directories."""

import datetime as dt
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.registry import IMPLEMENTED, catalog, run


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_catalog(self):
        self.assertEqual(set(IMPLEMENTED), {r["id"] for r in catalog()})
        self.assertEqual(len(set(IMPLEMENTED.values())), 200)

    def test_json(self):
        def j(n, x, **kw):
            return run(f"JSN-{n:02}", x, kw)

        with self.assertRaises(ValueError):
            j(1, "[")
        self.assertEqual(j(1, "[7]"), [7])
        self.assertEqual(j(5, [7], index=0), 7)
        row = {"a.b": 2, "n": None}
        self.assertEqual(j(6, row, key="a.b"), 2)
        self.assertEqual(j(7, row, key="x", default=0), 0)
        self.assertEqual(j(8, row, key="n"), "null")
        self.assertEqual(j(9, row, keys=["n"]), {"n": None})
        self.assertEqual(j(10, row, mapping={"n": "b"})["b"], None)
        self.assertEqual(j(11, {"a": {"b": 2}}), {"a.b": 2})
        self.assertEqual(len(j(12, {"x": [1, 2]}, key="x")), 2)
        self.assertEqual(j(13, {"x": [{}], "id": 2}, key="x", parent="id"), [{"id": 2}])
        self.assertEqual(j(15, {"k": 1}), [{"key": "k", "value": 1}])
        self.assertIn("n", j(16, [row, {"n": 3}]))
        self.assertEqual(j(17, row, keys=["x"]), ["x"])
        self.assertEqual(j(18, row, baseline={"n": 1})["changed"], ["n"])
        self.assertEqual(list(j(19, ["1", "2"])), [1, 2])
        self.assertEqual(list(j(20, [1, 2, 3], size=2)), [[1, 2], [3]])

    def test_frames(self):
        def d(number, x, **kw):
            return run(f"DF-{number:02}", x, kw)

        f = d(1, [{"i": 1, "g": "k", "v": 3}, {"i": 2, "g": "k", "v": 0}])
        self.assertEqual(d(2, f, columns=["i"]).shape, (2, 1))
        self.assertIn("x", d(3, f, mapping={"g": "x"}))
        self.assertEqual(d(4, f, columns=["v", "i", "g"]).columns[0], "v")
        self.assertNotIn("i", d(5, f, columns=["i"]))
        self.assertEqual(d(6, pd.Series(["1"])).sum(), 1)
        self.assertEqual(str(d(7, f.v).dtype), "Int64")
        self.assertEqual(str(d(8, f.g).dtype), "category")
        self.assertEqual(len(d(11, f, key="i", values=[2])), 1)
        self.assertEqual(len(d(12, f, key="g", text="k")), 2)
        na = f.assign(v=[3, None])
        self.assertEqual(len(d(13, na, keys=["v"])), 1)
        self.assertEqual(d(14, na, value=1).v.sum(), 4)
        self.assertEqual(d(15, na, group="g", key="v").sum(), 6)
        self.assertEqual(len(d(16, f, keys=["g"])), 2)
        self.assertEqual(
            d(18, f.assign(t=["2025-01-01", "2026-01-01"]), key="g", date="t").i.item(),
            2,
        )
        self.assertEqual(list(d(20, f, group="g", key="v")), [1, 2])
        self.assertEqual(d(21, f, group="g", key="v", n=1).i.item(), 1)
        right = pd.DataFrame({"i": [2, 3]})
        for n, size in [(22, 2), (23, 1), (24, 3), (25, 1)]:
            self.assertEqual(len(d(n, f, key="i", right=right)), size)
        self.assertTrue(d(26, f, key="i"))
        self.assertEqual(len(d(27, [f, f])), 4)
        self.assertEqual(len(d(28, f, right=f.assign(v=[2, 0]), key="i")), 1)
        self.assertEqual(d(29, f, group="g", key="v").iloc[0]["mean"], 1.5)
        self.assertEqual(d(30, f, group="g", key="v").item(), 2)
        self.assertEqual(d(31, f, index="i", columns="g", values="v").shape, (2, 1))
        self.assertEqual(len(d(32, f, keys=["i"])), 4)
        self.assertEqual(len(d(33, f.assign(xs=[[1, 2], [3]]), key="xs")), 3)
        self.assertEqual(d(34, f.v, window=2).iloc[-1], 1.5)
        self.assertEqual(list(d(35, f, group="g", key="v")), [3, 3])
        self.assertTrue(pd.isna(d(36, f, num="i", den="v").iloc[1]))
        self.assertTrue(d(37, f, n=1).equals(d(37, f, n=1)))
        self.assertGreater(d(38, f).sum(), 0)
        self.assertLess(d(39, f.i).dtype.itemsize, 8)
        self.assertEqual(d(40, [f, f], group="g", key="v").item(), 6)

    def test_excel(self):
        def x(n, data, **kw):
            return run(f"XLS-{n:02}", data, kw)

        f = pd.DataFrame({"code": ["001", "002"], "n": [1, 2]})
        path = self.tmp / "test.xlsx"
        x(9, {"items": f}, path=path)
        self.assertEqual(len(x(1, path)), 2)
        self.assertEqual(x(2, path), ["items"])
        self.assertIn("_sheet", x(3, path))
        self.assertEqual(x(4, path, columns="A").shape, (2, 1))
        self.assertEqual(x(5, path, key="code").code.iloc[0], "001")
        self.assertEqual(len(x(6, path, row=1)), 1)
        self.assertEqual(len(list(x(7, path))), 3)
        x(10, f, folder=self.tmp, size=1)
        self.assertTrue((self.tmp / "part_2.xlsx").exists())
        target = self.tmp / "groups.xlsx"
        x(11, f, key="code", path=target)
        self.assertEqual(len(x(2, target)), 2)
        self.assertEqual(x(12, "a/b", used=["a_b"]), "a_b_1")
        book = openpyxl.Workbook()
        ws = book.active
        ws.append(["name"])
        ws.append([1])
        x(13, ws)
        x(14, ws)
        x(15, ws, maximum=4)
        x(16, ws, column="A", fmt="0.00")
        self.assertEqual(
            (
                ws.freeze_panes,
                ws.auto_filter.ref,
                ws.column_dimensions["A"].width,
                ws["A2"].number_format,
            ),
            ("A2", "A1:A2", 4, "0.00"),
        )
        self.assertEqual(x(17, "=1"), "'=1")
        copy = self.tmp / "copy.xlsx"
        x(18, path, rows=[["003", 3]], target=copy)
        self.assertEqual(x(20, copy), {"items": 4})
        x(19, [[1]], path=self.tmp / "stream.xlsx")
        self.assertEqual(x(20, path), {"items": 3})

    def test_database(self):
        def d(n, x, **kw):
            return run(f"DB-{n:02}", x, kw)

        with d(1, ":memory:") as db:
            d(2, db)
            d(4, db, rows=[("a", "b")])
            d(5, db, rows=[("a", "c")])
            self.assertEqual(d(3, db, key="a"), ("c",))
            d(7, db)
            db.commit()
            with self.assertRaises(sqlite3.OperationalError):
                d(
                    6,
                    db,
                    operations=[
                        ("DELETE FROM records", ()),
                        ("INSERT INTO missing VALUES (?)", (1,)),
                    ],
                )
            d(8, db, steps=["CREATE TABLE versioned(id INT)"])
            d(9, db, path=self.tmp / "backup.db")
            self.assertEqual(list(d(10, db, size=1)), [[("a", "c")]])

    def test_files(self):
        def f(n, x, **kw):
            return run(f"FS-{n:02}", x, kw)

        path = self.tmp / "demo.csv"
        path.write_text("n\n1\n")
        self.assertEqual(list(f(1, self.tmp, extension=".csv")), [path])
        self.assertFalse(f(2, self.tmp / ".venv"))
        self.assertEqual(f(3, path).n.item(), 1)
        self.assertEqual(len(list(f(4, path, size=1))), 1)
        self.assertEqual(f(6, "a;b\n1;2"), ";")
        f(7, {}, path=self.tmp / "a.json")
        f(8, [1, 2], path=self.tmp / "a.jsonl")
        f(9, self.tmp / "a.json", content=b"{}")
        self.assertNotEqual(f(10, path), path)
        self.assertEqual(len(f(11, path)), 64)
        self.assertEqual(next(iter(f(12, [path])))["rows"], 1)
        f(13, path, path=self.tmp / "data.gz")
        self.assertEqual(
            gzip.decompress((self.tmp / "data.gz").read_bytes()), path.read_bytes()
        )
        self.assertTrue(f(14, self.tmp, date=dt.date.today()).is_dir())
        f(15, [path, path], path=self.tmp / "all.csv")
        self.assertEqual(len(f(3, self.tmp / "all.csv")), 2)

    def test_requests(self):
        def r(n, x, **kw):
            return run(f"REQ-{n:02}", x, kw)

        url = "https://example.org/items"
        self.assertEqual(r(2, url)["path"], "/items")
        self.assertEqual(len(r(3, "a=1&a=2")), 2)
        self.assertFalse(r(4, [("Cookie", "x")]))
        self.assertEqual(r(6, "[true]"), [True])
        self.assertEqual(r(7, {"a": "b c"}), "a=b+c")
        self.assertIn("MY_ENV", r(8, "MY_ENV"))
        with r(9, {}) as session:
            self.assertTrue(session.headers)
        self.assertEqual(r(12, url, payload=[1])["json"], [1])
        self.assertEqual(r(13, url, fields={"a": 1})["data"], "a=1")
        self.assertEqual(r(16, 9), 60)
        self.assertEqual(r(17, "30"), 30)
        self.assertEqual(r(18, 1, interval=4), 3)
        self.assertFalse(r(19, 5))
        self.assertEqual(r(20, "text/html;charset=utf8"), "utf-8")
        self.assertTrue(r(21, "text/html; charset=utf8", expected="text/html"))
        with self.assertRaises(ValueError):
            list(r(22, [b"123"], limit=2))
        self.assertIn("If-None-Match", r(23, "abc"))
        self.assertIsNone(r(24, {"public": False}, now=1))
        self.assertEqual(
            r(25, SimpleNamespace(status_code=200, elapsed=dt.timedelta(seconds=1)))[
                "ms"
            ],
            1000,
        )

    def test_text(self):
        def t(n, x, **kw):
            return run(f"TXT-{n:02}", x, kw)

        self.assertEqual(t(1, " x "), "x")
        self.assertEqual(t(2, "a   b"), "a b")
        self.assertEqual(t(3, "１"), "1")
        self.assertEqual(t(4, "&lt;"), "<")
        self.assertEqual(t(5, "a2", pattern=r"(\d)"), [("2",)])
        self.assertEqual(t(6, "ab", mapping={"ab": "b"}), "b")
        self.assertEqual(t(7, "a,b", sep=","), ["a", "b"])
        self.assertEqual(t(8, [1, 2]), "1 2")
        self.assertEqual(t(9, "3", width=2), "03")
        self.assertEqual(len(t(10, ["2025-01-01", "2025/02/01"])), 2)
        date = t(11, 0)
        self.assertEqual(t(12, date).hour, 9)
        self.assertEqual(t(13, date), "1970-01")
        self.assertEqual(len(list(t(14, "2024-02-28", end="2024-03-01"))), 3)
        self.assertEqual(t(15, date, end=t(11, 1)), 1)

    def test_pagination(self):
        def p(n, x, **kw):
            return run(f"PAG-{n:02}", x, kw)

        self.assertEqual(p(2, 3, limit=5)["offset"], 10)
        self.assertEqual(p(3, {}, cursor="x")["cursor"], "x")
        self.assertEqual(
            p(4, "https://example.org", next_url="a"), "https://example.org/a"
        )
        self.assertEqual(p(5, {}, page=1)["page"], 1)
        body = {"p": {"page": 1}}
        self.assertEqual(p(6, body, path=["p", "page"], value=2)["p"]["page"], 2)
        self.assertEqual(body["p"]["page"], 1)
        self.assertTrue(p(7, 10, total=10))
        self.assertTrue(p(8, 3, last=3))
        self.assertTrue(p(9, {"hasMore": False}))
        self.assertTrue(p(12, 1, seen={1}))
        self.assertEqual(p(14, {"completed": 3}), 4)
        self.assertFalse(p(15, [{"id": 1}], key="id", previous={1}))

    def test_diagnostics(self):
        def e(n, x, **kw):
            return run(f"ERR-{n:02}", x, kw)

        self.assertEqual(e(1, 'File "a.py", line 3'), [("a.py", 3)])
        self.assertEqual(e(2, "prce", columns=["price"]), ["price"])
        self.assertIn("str", e(3, 1, expected=str))
        self.assertIn("HTML", e(4, "<html>"))
        self.assertIn("연결", e(5, requests.ConnectTimeout()))
        self.assertIn("제한", e(6, 429))
        self.assertIn("utf8", e(7, UnicodeDecodeError("utf8", b"x", 0, 1, "bad")))
        self.assertIn("demo", e(8, ModuleNotFoundError(name="demo")))
        self.assertIn("Excel", e(9, "a.xlsx"))
        self.assertIn("50", e(10, 100))
        self.assertEqual(e(11, {}, expected=["x"])["missing"], ["x"])
        self.assertNotIn("fixture", e(12, "token=fixture"))
        self.assertEqual(len(e(13, [{}], required=["x"])[1]), 1)
        path = self.tmp / "progress.json"
        e(14, path, completed=4)
        self.assertEqual(json.loads(path.read_text())["completed"], 4)
        self.assertEqual(e(15, [True, False]), {"success": 1, "failed": 1})

    def test_original_pipeline_via_registry(self):
        url = "https://example.org/items"
        request = run("REQ-01", f"curl {url}")
        self.assertEqual(run("REQ-05", request)["url"], url)
        self.assertEqual(run("REQ-10", 3, {"read": 5}), (3, 5))
        self.assertEqual(run("REQ-11", url)["method"], "GET")
        self.assertEqual(run("REQ-14", 200), 200)
        self.assertEqual(run("REQ-15", lambda: 42), 42)
        obj = {"items": [{"price": "100원", "id": 1}]}
        path = run("JSN-03", obj)[0]
        rows = run("JSN-14", run("JSN-04", obj, {"dotted": path}))
        self.assertIn("price", run("JSN-02", rows))
        rows = run("DF-09", rows, {"column": "price"})
        rows = run("DF-10", rows, {"column": "price", "minimum": 1})
        rows = run("DF-17", rows, {"subset": ["id"]})
        rows = run("DF-19", rows, {"by": ["price"]})
        self.assertEqual(rows[0]["price"], 100)
        for key, ext in [("XLS-08", "xlsx"), ("FS-05", "csv")]:
            self.assertTrue(
                Path(run(key, rows, {"file": self.tmp / f"out.{ext}"})).is_file()
            )
        state = run("PAG-01", {"page": 1})
        self.assertEqual(state["page"], 2)
        self.assertFalse(run("PAG-10", rows))
        self.assertFalse(run("PAG-11", state, {"payload": rows})["stop"])
        self.assertFalse(run("PAG-13", state)["stop"])
