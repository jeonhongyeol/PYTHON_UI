import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from app.facts import answer_period
from server import Workspace


class StyleTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        script = self.root / "ASIL" / "script"
        script.mkdir(parents=True)
        (script / "C30_asil.py").write_text(
            "import requests\nfrom datetime import date, timedelta\n"
            "def collect(url):\n"
            "    start = date.today() - timedelta(days=7)\n"
            "    end = date.today()\n"
            "    return requests.get(url, timeout=10)\n", encoding="utf-8")
        (script / "P30_asil.py").write_text("def parse(rows):\n    return rows\n", encoding="utf-8")
        check = self.root / "VALID" / "ASIL" / "script"
        check.mkdir(parents=True)
        (check / "C30_asil.py").write_text(
            "from datetime import datetime, timedelta\nfrom das_common import das_common\n"
            "def collect(url):\n"
            "    start = datetime.now() - timedelta(days=1)\n"
            "    end = datetime.now()\n"
            "    with das_common(url, headless=True, removefile=False) as bot:\n"
            "        return bot\n", encoding="utf-8")
        self.output = base / "out"
        self.workspace = Workspace(self.root, base / "state", self.output)
        self.workspace.catalogue.scan(self.root)

    def ask(self, question):
        return self.workspace.handle("ask", {"question": question, "draft": None})

    def test_period_answers_follow_the_named_project(self):
        projects = {item["name"]: item for item in self.workspace.catalogue.stats()["projects"]}
        self.assertEqual(projects["ASIL"]["style"], "api")
        self.assertEqual(projects["VALID/ASIL"]["style"], "selenium")
        today = date.today()
        primary = self.ask("ASIL 오늘 입수 수집기간은?")
        self.assertIn("start = date.today() - timedelta(days=7)", primary["text"])
        self.assertIn("end = date.today()", primary["text"])
        self.assertIn(f"실제 기간: {today - timedelta(days=7)} ~ {today}", primary["text"])
        self.assertNotIn(f"{today - timedelta(days=1)} ~ {today}", primary["text"])
        check = self.ask("검증 ASIL 입수 기간은?")
        self.assertIn("VALID/ASIL/script/C30_asil.py", check["text"])
        self.assertIn("start = datetime.now() - timedelta(days=1)", check["text"])
        self.assertIn(f"실제 기간: {today - timedelta(days=1)} ~ {today}", check["text"])
        self.assertNotIn(str(today - timedelta(days=7)), check["text"])

    def test_fixed_dates_keep_the_written_range(self):
        text = answer_period({"projects": [{"name": "KOSIS", "periods": [
            {"file": "KOSIS/script/C30_kosis.py", "line": 4, "label": "start", "text": '"2026-01-01"'},
            {"file": "KOSIS/script/C30_kosis.py", "line": 5, "label": "end", "text": '"2026-03-31"'},
        ]}]}, "KOSIS 수집기간은?")
        self.assertIn('start = "2026-01-01"', text)
        self.assertIn('end = "2026-03-31"', text)
        self.assertIn("실제 기간: 2026-01-01 ~ 2026-03-31", text)

    def test_new_code_follows_learned_style_then_the_ladder(self):
        learned = self.ask("ASIL 입수 코드 작성해줘")
        self.assertIn("학습된 ASIL", learned["text"])
        self.assertIn("requests.request", learned["files"]["script/C30_sample.py"])
        self.assertIn("timedelta(days=7)", learned["text"])
        valid = self.ask("검증 ASIL 입수 코드 작성해줘")
        self.assertIn("from das_common import das_common", valid["files"]["script/C30_sample.py"])
        self.assertNotIn("import requests", valid["files"]["script/C30_sample.py"])
        self.assertIn("timedelta(days=1)", valid["text"])
        html = self.ask("HTML 페이지 입수 코드 작성해줘")
        self.assertIn("BeautifulSoup", html["files"]["script/C30_sample.py"])
        default = self.ask("새기관 입수 코드 작성해줘")
        self.assertIn("requests API를 우선", default["text"])
        self.assertIn("allow_redirects=False", default["files"]["script/C30_sample.py"])
        self.assertNotIn("files", self.ask("ASIL 수집기간을 코드에 어떻게 적어?"))
