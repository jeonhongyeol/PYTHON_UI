import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app.project import Catalogue


class FilterTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        self.root.mkdir()
        self.db = base / "catalogue.db"
        self.catalogue = Catalogue(self.db)

    def write(self, name, content, encoding="utf-8"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode(encoding))
        return path

    def test_options_schema_only_and_reuse(self):
        self.write("jobs/수집.py", "def run(): print(1)")
        self.write("설정.JSON", '{"고객":[{"요청번호":"PRIVATE_JSON"},{"요청번호":123}]}')
        self.write("주문 내역.csv", '"고객, 이름",호출 횟수\nPRIVATE_CSV,32', "utf-8-sig")
        self.write("매출.csv", "주소,금액\n서울,42", "cp949")
        cat = self.catalogue
        self.assertEqual(cat.scan(self.root), (1, 0, 0))
        self.assertEqual(cat.stats()["disabled"], 3)
        self.assertFalse(cat.search("설정.json"))
        self.assertEqual(cat.scan(self.root, include_json=True), (2, 1, 0))
        self.assertEqual(cat.stats()["disabled"], 2)
        options = dict(include_json=True, include_csv=True, max_bytes=500)
        self.assertEqual(cat.scan(self.root, **options), (4, 2, 0))
        self.assertEqual(cat.scan(self.root, **options), (4, 4, 0))
        stats = Catalogue(self.db).stats()
        self.assertEqual(datetime.fromisoformat(stats.pop("updated")).utcoffset(), timedelta(0))
        self.assertEqual(stats, dict(python=1, json=1, csv=2, large=0, disabled=0, errors=0,
                                     functions=1, calls=1, reused=4, projects=[{
                                         "name": "jobs", "role": "프로젝트", "files": 1, "c30": 0,
                                         "p30": 0, "common": False, "pair": "", "style": "",
                                         "periods": []}], **options))
        hit = cat.search("요청번호")[0]
        self.assertEqual((hit.mode, hit.kind, hit.name), ("JSON", "필드", "고객.요청번호"))
        self.assertEqual(cat.search("고객.요청번호"), [hit])
        self.assertEqual(cat.search("호출 횟수")[0].name, "호출 횟수")
        self.assertEqual(cat.search("주소")[0].mode, "CSV")
        self.assertEqual([h.path for h in cat.search("주문 내역.csv")], ["주문 내역.csv"])
        self.assertIn("고객, 이름", cat.describe(cat.search("주문 내역.csv")[0]))
        self.assertEqual(cat.search("수집.py")[0].kind, "파일")
        with self.assertRaises(ValueError):
            cat.source(hit)
        self.assertNotIn(b"PRIVATE_", self.db.read_bytes())
        self.assertEqual(cat.scan(self.root, include_csv=True), (3, 3, 0))
        self.assertFalse(cat.search("고객.요청번호"))

    def test_empty_rollback_and_exclusions_before_open(self):
        cat = self.catalogue
        self.write("code.py", "pass")
        self.write(".hidden.py", "pass")
        self.write(".internal/module.py", "pass")
        self.write("jobs/.nested/file.json", "{}")
        self.write("data.csv", "name\nPRIVATE")
        self.write("big.json", " " * 100)
        self.assertEqual(cat.scan(self.root, max_bytes=4), (1, 0, 0))
        previous = cat.stats()
        for bad in (0, -1, True, 1.5, "1", None, 2_000_001):
            with self.assertRaises(ValueError):
                cat.scan(self.root, max_bytes=bad)
        with patch.object(Path, "open", side_effect=AssertionError("제외 파일 읽기")):
            with self.assertRaises(ValueError):
                cat.scan(self.root, max_bytes=1)
            self.assertEqual(cat.stats(), previous)
            self.assertEqual(len(cat.search()), 1)
            self.assertEqual(cat.scan(self.root, max_bytes=1, include_json=True, allow_empty=True),
                             (0, 0, 0))
        self.assertFalse(cat.search())
        self.assertEqual(cat.stats()["large"], 2)
        self.assertEqual(cat.stats()["disabled"], 1)
        cat.forget()
        self.assertFalse(cat.stats()["updated"])

    def test_links_and_root(self):
        path = self.write("jobs/test.py", "pass")
        try:
            (self.root / "alias.py").symlink_to(path)
            alias = self.root / "alias"
            alias.symlink_to(path.parent, target_is_directory=True)
        except OSError:
            self.skipTest("링크 생성 권한 없음")
        self.assertEqual(self.catalogue.scan(self.root), (1, 0, 0))
        with self.assertRaises(ValueError):
            self.catalogue.scan(alias)

    def test_malformed_and_excessive_data(self):
        self.write("deep.json", "[" * 50 + "]" * 50)
        self.write("wide.json", json.dumps(dict.fromkeys(range(1100))))
        self.write("broken.json", '{"value":PRIVATE_BAD}')
        self.write("large.csv", "x" * 70000)
        self.write("broken.csv", '"name\nPRIVATE_BAD')
        self.assertEqual(self.catalogue.scan(self.root, include_json=True, include_csv=True),
                         (5, 0, 5))
        self.assertNotIn(b"PRIVATE_BAD", self.db.read_bytes())
        self.assertEqual(self.catalogue.stats()["errors"], 5)
