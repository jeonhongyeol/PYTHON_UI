import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.project_guide import ProjectGuide
from engine.project_knowledge import ProjectKnowledge, classify

class ProjectKnowledgeTests(unittest.TestCase):
    def test_roles_cache_and_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "das"
            guide_dir = root / "SITE_GUIDE" / "web" / "DEMO"
            guide_dir.mkdir(parents=True)
            (root / "DEMO").mkdir()
            (root / "VALID" / "DEMO").mkdir(parents=True)
            py = root / "DEMO" / "collect.py"
            py.write_text("import requests\nrequests.get('https://example.org')\n", encoding="utf-8")
            (root / "VALID" / "DEMO" / "check.py").write_text("from selenium import webdriver\n", encoding="utf-8")
            doc = guide_dir / "info.txt"
            doc.write_text("입수기간: 2020~2024", encoding="utf-8")
            knowledge = ProjectKnowledge(root, ProjectGuide(root), Path(tmp)/"state")
            self.assertEqual(classify("VALID/DEMO/check.py"), ("VALID", "DEMO"))
            self.assertEqual(classify("DL/paper.py"), ("DL", "DL"))
            report = knowledge.learn()
            self.assertGreater(report["faq"], 0)
            self.assertEqual(knowledge.learn()["faq"], report["faq"])
            self.assertIsNone(knowledge.cached_answer("DEMO 스크린샷 보여줘"))
            self.assertFalse(any("Selenium 화면 검증" in q for q in knowledge.questions()))
            self.assertIn("2020~2024", knowledge.cached_answer("DEMO 입수기간은?")["text"])
            self.assertTrue(any("API/HTTP" in q for q in knowledge.questions()))
            self.assertIn("DEMO/collect.py", knowledge.context("DEMO 코드 작성", "DEMO/collect.py"))
            self.assertEqual(knowledge.context("DEMO 코드 작성", "DL/paper.py"), "")
            doc.write_text("입수기간: 2020~2026 (수정)", encoding="utf-8")
            self.assertIsNone(knowledge.cached_answer("DEMO 입수기간은?"))
            knowledge.clear()
            self.assertEqual(knowledge.questions(), [])

if __name__ == "__main__":
    unittest.main()
