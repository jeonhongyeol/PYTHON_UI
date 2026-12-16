import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.phi import InputContextError
from server import Workspace


class ProjectStyleTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "project"
        for directory in ["A", "B", "C"]:
            (self.root / directory).mkdir(parents=True)
        self.app = Workspace(self.root, base / "state", base / "out")
        self.runtime = self.app.studio.phi
        self.style = self.runtime.project_style
        self.enterContext(
            patch.object(self.runtime, "available", return_value=["phi4-mini"])
        )
        self.question = "오늘 날짜 파일인지 확인하는 코드를 작성해줘"
        for d in ["A", "B"]:
            (self.root / d / "job.py").write_text(
                "from common import day\ntoday = day()\nif day(path) == day():\n    pass\n"
            )
        for i in range(4):
            (self.root / f"C/file{i}.py").write_text(
                "from datetime import date\n" + "d = date.today()\n" * 20
            )

    def test_training_frequency_by_folder(self):
        self.app.catalogue.scan(self.root)
        with patch.object(self.runtime, "run", return_value="ok") as run:
            result = self.app.handle(
                "ask", {"question": self.question, "chat_mode": "ai"}
            )
        system, raw = run.call_args.args[:2]
        style = json.loads(raw)["project_style"][0]
        self.assertEqual(style["call"], "common.day")
        self.assertEqual((style["folders"], style["files"]), (2, 2))
        self.assertIn("from common import day", style["example"])
        self.assertIn("today = day()", style["example"])
        self.assertIn("2개 폴더", result["source_status"])
        self.assertNotIn("date.today()를 우선", system)

    def test_sync_update_and_deletion(self):
        self.app.catalogue.scan(self.root)
        self.app.sync_source_index()
        self.assertEqual(self.style.lookup(self.question)[0]["call"], "common.day")
        self.app.save("B/job.py", "x = 1\n")
        self.assertEqual(
            self.style.lookup(self.question)[0]["call"], "datetime.date.today"
        )
        for file in (self.root / "C").glob("*.py"):
            file.unlink()
        self.app.sync_source_index()
        self.assertFalse(self.style.lookup(self.question))

    def test_selection_and_retry(self):
        self.app.sync_source_index()
        code = "today = day()"
        source = (self.root / "A/job.py").read_text()
        start = source.index(code)
        body = {
            "question": self.question,
            "chat_mode": "ai",
            "source_scope": "selection",
            "focus": "A/job.py",
            "code_intent": "edit",
            "editor_base": source,
            "selection": {"from": start, "to": start + len(code), "start": 2, "end": 2},
            "code": code,
        }
        with patch.object(
            self.runtime,
            "run",
            side_effect=[InputContextError("large"), '{"message":"ok","changes":[]}'],
        ) as run:
            result = self.app.handle("ask", body)
        first, last = [json.loads(c.args[1]) for c in run.call_args_list]
        self.assertIn("project_style", first)
        self.assertNotIn("project_style", last)
        self.assertEqual(last["source_parts"], [code])
        self.assertNotIn("학습 관례", result["source_status"])

    def test_common_shape_and_privacy(self):
        for d in ["A", "B", "C"]:
            arg = "'%d'" if d == "A" else "'%Y%m%d'"
            (self.root / d / "job.py").write_text(
                f"from common import day\nnow = day({arg})\n"
            )
        self.app.sync_source_index()
        self.assertIn("%Y%m%d", self.style.lookup(self.question)[0]["example"])
        for d in ["A", "B", "C"]:
            (self.root / d / "job.py").write_text(
                "from common import day\npassword = day('secret')\n"
            )
        self.app.sync_source_index()
        self.assertNotIn("secret", str(self.style.lookup(self.question)))

    def test_csv_and_opt_out(self):
        for d in ["A", "B"]:
            (self.root / d / "data.py").write_text(
                "import pandas as pd\ndf = pd.read_csv(filename, encoding='cp949')\n"
            )
        self.app.sync_source_index()
        result = self.style.lookup("CSV 파일 읽기")
        self.assertIn("pd.read_csv", result[0]["example"])
        self.assertFalse(self.style.lookup("기존 방식 무시하고 오늘 날짜 구해줘"))
        self.assertFalse(self.style.lookup("오늘부터 경과 시간 계산"))
