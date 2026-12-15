import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import hashlib
import socket
import tempfile
import unittest
import zipfile
from pathlib import Path

from engine import p1
from engine.patch import Versions, describe, guard_replacement, propose, symbols
from engine.pipeline import product_rows
from engine.planner import plan_request, render
from engine.registry import catalog, priority, run
from server import Workspace


def source(lines, newline="\n"):
    body = newline.join([
        "# 한글 설명",
        "def retry(fn):",
        "    return fn",
        "class Other:",
        "    def fetch(self, url):",
        "        return '다른 fetch'",
        "class Client:",
        "    @retry",
        "    async def fetch(self, url):",
        "        \"\"\"상품 조회\"\"\"",
        "        return url",
    ])
    filler = newline.join(f"# 채움 {index}" for index in range(lines))
    text = body + newline + filler + newline
    return text


class CatalogTests(unittest.TestCase):
    def test_p1_matches_the_catalog_and_unknown_modules_stay_pending(self):
        rows = catalog()
        done = priority("P1")
        self.assertEqual(len(rows), 200)
        self.assertEqual(len(done), 20)
        self.assertEqual(set(done), set(p1.P1))
        with self.assertRaises(KeyError):
            run("HTM-99", "<p></p>")


class ModuleTests(unittest.TestCase):
    def test_request_modules(self):
        parsed = p1.curl("curl 'https://data.example/a?token=SECRET' -H 'Accept: application/json' -H 'Authorization: Bearer SECRET'")
        self.assertEqual(parsed["method"], "GET")
        self.assertIn("token=SECRET", parsed["url"])
        hidden = p1.redact(parsed)
        self.assertIn("token=%2A%2A%2A", hidden["url"])
        self.assertIn("Authorization: ***", "".join(hidden["headers"]))
        self.assertIn("Accept: application/json", "".join(hidden["headers"]))
        with self.assertRaises(ValueError):
            p1.curl("curl $(whoami)")
        self.assertEqual(p1.timeout(3, 120), (3, 120))
        with self.assertRaises(ValueError):
            p1.timeout(0, 10)
        made = p1.get("https://data.example/items", {"page": 1})
        self.assertIn("page=1", made["url"])
        self.assertFalse(made["headers"])
        with self.assertRaises(ValueError):
            p1.get("http://data.example/items")
        self.assertEqual(p1.status(204), 204)
        with self.assertRaises(RuntimeError):
            p1.status(404)
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise TimeoutError("slow")
            return "ok"

        self.assertEqual(p1.retry(flaky), "ok")
        self.assertEqual(calls["n"], 3)
        with self.assertRaises(TimeoutError):
            p1.retry(lambda: (_ for _ in ()).throw(TimeoutError("no")), method="POST")

    def test_table_modules_and_files(self):
        document = {"data": {"items": [{"id": "A", "price": "12,000원"}, {"id": "B"}]}}
        self.assertEqual(p1.schema(document["data"]["items"])["price"], "str")
        self.assertEqual(p1.arrays(document), ["data.items"])
        self.assertEqual(p1.extract(document, "data.items")[0]["id"], "A")
        with self.assertRaises(KeyError):
            p1.extract(document, "data.missing")
        rows = p1.normalize(p1.extract(document, "data.items"))
        self.assertIsNone(rows[1]["price"])
        priced = p1.price([{"id": "A", "price": "10,000원"}, {"id": "B", "price": 9000}], "price")
        self.assertEqual([item["price"] for item in priced], [10000, 9000])
        with self.assertRaises(ValueError):
            p1.price([{"price": "무료"}], "price")
        kept = p1.bounds(priced, "price", minimum=10000, inclusive=True)
        self.assertEqual(kept, [{"id": "A", "price": 10000}])
        with self.assertRaises(KeyError):
            p1.bounds([{"id": "A"}], "price", minimum=1)
        unique = p1.unique([{"id": "A", "n": 1}, {"id": "A", "n": 2}, {"id": "B", "n": 3}], ["id"], "last")
        self.assertEqual([item["n"] for item in unique], [2, 3])
        with self.assertRaises(ValueError):
            p1.unique([{"id": "A"}], [], "first")
        ordered = p1.sort_rows([{"price": 1, "id": "b"}, {"price": 1, "id": "a"}], ["price", "id"], [False, True])
        self.assertEqual([item["id"] for item in ordered], ["a", "b"])
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        book = p1.write_xlsx([{"id": "C", "price": 15000}, {"id": "=A", "price": 12000}], base / "result.xlsx")
        with zipfile.ZipFile(book) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("C", sheet)
        self.assertIn("'=A", sheet)
        self.assertNotIn(">Index<", sheet)
        with self.assertRaises(ValueError):
            p1.write_xlsx([], base / "empty.xlsx")
        csv_path = Path(p1.write_bom([{"id": "A", "이름": "한글"}], base / "out.csv"))
        self.assertTrue(csv_path.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertEqual(p1.page({"page": 99})["page"], 100)
        with self.assertRaises(ValueError):
            p1.page({"page": 100})
        self.assertTrue(p1.empty([]))
        with self.assertRaises(ValueError):
            p1.empty(None)
        state = p1.repeat({"seen": []}, [{"id": "A"}])
        self.assertTrue(p1.repeat(state, [{"id": "A"}])["stop"])
        self.assertTrue(p1.limit({"count": 100}, 100)["stop"])
        with self.assertRaises(ValueError):
            p1.limit({"count": 0}, 0)

    def test_sample_pages_stop_without_network(self):
        original = socket.create_connection

        def blocked(*_args, **_kwargs):
            raise AssertionError("network")

        socket.create_connection = blocked
        try:
            rows = product_rows()
        finally:
            socket.create_connection = original
        self.assertEqual(rows, [{"id": "C", "price": 15000}, {"id": "A", "price": 12000}])
        repeated = {"n": 0}

        def forever(_page):
            repeated["n"] += 1
            return [{"id": "A", "price": "1"}]

        from engine.pipeline import collect
        self.assertEqual(len(collect(forever)), 1)
        self.assertEqual(repeated["n"], 2)
        planned = plan_request("상품번호 기준 중복을 제거하고 가격 1만원 이상인 상품을 가격 내림차순으로 엑셀 저장")
        self.assertEqual([step["id"] for step in planned["steps"]], ["JSN-14", "DF-09", "DF-10", "DF-17", "DF-19", "XLS-08"])
        compile(render(planned), "<계획>", "exec")
        blocked_plan = plan_request("그냥 저장", {"data": {"items": [{"name": "만"}]}})
        self.assertTrue(blocked_plan["unresolved"])
        with self.assertRaises(ValueError):
            render(blocked_plan)


class PatchTests(unittest.TestCase):
    def test_only_the_selected_function_changes_and_restore_matches(self):
        for lines, newline in ((1000, "\n"), (5000, "\r\n")):
            original = source(lines, newline)
            self.assertGreaterEqual(original.count(newline), lines)
            info = describe(original.encode("utf-8"))
            found = [item["qualname"] for item in symbols(info)]
            self.assertIn("Client.fetch", found)
            self.assertIn("Other.fetch", found)
            result = propose(info, "Client.fetch")
            self.assertIn("@retry", result["text"])
            self.assertIn("async def fetch", result["text"])
            self.assertIn("_retry = 3", result["text"])
            self.assertEqual(result["text"].count("다른 fetch"), 1)
            self.assertIn("# 한글 설명", result["text"])
            if newline == "\r\n":
                self.assertIn("\r\n", result["text"])
            before = original.splitlines()
            after = result["text"].splitlines()
            start = result["symbol"]["start"]
            self.assertEqual(before[:start - 1], after[:start - 1])
            self.assertEqual(before[result["symbol"]["end"]:], after[result["symbol"]["end"] + 1:])
        with self.assertRaises(ValueError):
            guard_replacement("def fetch(self):\n    return 1\ndef other():\n    return 2\n", "fetch")
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        info = describe(source(20).encode())
        versions = Versions(base / "versions.db")
        original_copy = info["text"]
        try:
            propose(info, "Missing.fetch")
        except ValueError:
            self.assertEqual(info["text"], original_copy)
        proposed = propose(info, "Client.fetch")
        first = versions.save(None, info["sha256"], info["text"], "")
        with self.assertRaises(ValueError):
            if "0" * 64 != info["sha256"]:
                raise ValueError("원본 해시가 달라 저장하지 않았습니다.")
        self.assertEqual(info["text"], original_copy)
        second = versions.save(first["id"], info["sha256"], proposed["text"], proposed["diff"])
        restored = versions.save(second["id"], second["file_hash"], versions.get(first["id"])["content"], "복원")
        self.assertEqual(versions.get(restored["id"])["content"], original_copy)
        self.assertEqual(hashlib.sha256(versions.get(restored["id"])["content"].encode()).hexdigest(),
                         hashlib.sha256(original_copy.encode()).hexdigest())

    def test_workspace_demo_and_copy_roundtrip(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "das"
        root.mkdir()
        app = Workspace(root, base / "state", base / "out")
        demo = app.handle("engine-plan", {"question": "상품번호 기준 중복을 제거하고 가격 1만원 이상인 상품을 가격 내림차순으로 엑셀 저장", "demo": True})
        self.assertEqual(demo["rows"], [{"id": "C", "price": 15000}, {"id": "A", "price": 12000}])
        code = source(30)
        proposed = app.handle("engine-propose", {"code": code, "symbol": "Client.fetch"})
        saved = app.handle("engine-apply", {"code": code, "symbol": "Client.fetch",
                                            "base_hash": proposed["base_hash"], "modified": proposed["code"]})
        self.assertIn("_retry = 3", saved["code"])
        marker = root / "original.py"
        self.assertFalse(marker.exists())
        with self.assertRaises(ValueError):
            app.handle("engine-apply", {"code": code, "symbol": "Client.fetch", "base_hash": "0" * 64,
                                        "modified": proposed["code"]})
        restored = app.handle("engine-restore", {"version_id": 1, "current": saved["code"]})
        self.assertEqual(restored["file_hash"], hashlib.sha256(code.encode()).hexdigest())
