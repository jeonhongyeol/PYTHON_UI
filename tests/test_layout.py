import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import tempfile
import unittest
from pathlib import Path

from app.assistant import LocalAssistant
from app.layout import explain_projects
from app.project import Catalogue
from server import Workspace


class LayoutTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "das"
        script = self.root / "ASIL" / "script"
        script.mkdir(parents=True)
        (script / "C30_asil.py").write_text("import requests\ndef collect(url):\n    return requests.get(url, timeout=10)\n", encoding="utf-8")
        (script / "P30_asil.py").write_text("def parse(rows):\n    return rows\n", encoding="utf-8")
        (self.root / "KOSIS" / "script").mkdir(parents=True)
        (self.root / "KOSIS" / "script" / "C30_kosis.py").write_text("def collect():\n    return []\n", encoding="utf-8")
        check = self.root / "VALID" / "ASIL" / "script"
        check.mkdir(parents=True)
        (check / "C30_asil.py").write_text("from das_common import das_common\n", encoding="utf-8")
        (self.root / "VALID" / "KOSIS" / "script").mkdir(parents=True)
        (self.root / "VALID" / "KOSIS" / "script" / "C30_kosis.py").write_text("def collect():\n    return []\n", encoding="utf-8")
        (self.root / "VALID" / "note.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "PYTHON_AI" / "server.py").parent.mkdir()
        (self.root / "PYTHON_AI" / "server.py").write_text("def main():\n    return 0\n", encoding="utf-8")
        self.catalogue = Catalogue(base / "catalogue.db")

    def test_asil_is_paired_with_selenium_verification(self):
        self.catalogue.scan(self.root)
        projects = {item["name"]: item for item in self.catalogue.stats()["projects"]}
        self.assertEqual(set(projects), {"ASIL", "KOSIS", "VALID/ASIL", "VALID/KOSIS"})
        self.assertEqual(projects["ASIL"]["role"], "입수·파싱 통합")
        self.assertEqual(projects["ASIL"]["c30"], 1)
        self.assertEqual(projects["ASIL"]["p30"], 1)
        self.assertEqual(projects["VALID/ASIL"]["role"], "셀레늄 검증 재입수")
        self.assertTrue(projects["VALID/ASIL"]["common"])
        self.assertEqual(projects["VALID/ASIL"]["pair"], "ASIL")
        self.assertEqual(projects["VALID/KOSIS"]["role"], "검증 재입수")
        self.assertEqual(projects["VALID/KOSIS"]["pair"], "KOSIS")
        text = explain_projects(self.catalogue.stats(), "ASIL과 VALID 검증을 비교해줘")
        self.assertIn("das_common.py", text)
        self.assertIn("수치로 대조하지 않습니다", text)
        self.assertIsNone(explain_projects(self.catalogue.stats(), "셀레늄 대기 방법은?"))

    def test_learn_question_uses_the_saved_structure(self):
        output = self.root.parent / "out"
        workspace = Workspace(self.root, self.root.parent / "state", output)
        self.catalogue.scan(self.root)
        workspace.catalogue = self.catalogue
        workspace.assistant = LocalAssistant(self.catalogue)
        answer = workspace.handle("ask", {"question": "ASIL 프로젝트 구조를 알려줘"})
        self.assertIn("VALID/ASIL", answer["text"])
        self.assertIn("입수·파싱 통합", answer["text"])
        symbol = workspace.handle("ask", {"question": "collect 함수는 어디서 정의돼?"})
        self.assertNotIn("검증 프로젝트", symbol["text"])
