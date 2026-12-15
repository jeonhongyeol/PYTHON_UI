import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
import tempfile
import unittest
from unittest.mock import patch
from app.generation import generate
from app.plan import Plan, Step, LABELS, render, revise
from app.guide import search
from app.layout import classify_projects
from app.chrome_policy import preference
from server import Workspace


class ChromeDefault(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = Workspace(self.root/'source',self.root/'state',self.root/'out')

    def ask(self, q, **kw):
        return self.app.handle("ask",dict(question=q,**kw))

    def test_valid(self):
        self.assertEqual(classify_projects([("VALID/X/script/a.py","", "",False)])[0]["style"],"selenium")
        for question in ("셀리늄으로 작성해줘","Chrome 입수 코드 작성", "VALID/X 수집 코드 작성"):
            draft=self.ask(question)
            code=draft["files"]["script/C30_sample.py"]
            self.assertIn("with das_common(",code)
            self.assertIn("removefile=False",code)
            self.assertIn("script/das_common.py",draft["files"])
        self.assertIn("script/das_common.py",self.ask("입수 코드 작성",focus="VALID/X/job.py")["files"])
        self.assertNotIn("script/das_common.py",self.ask("API 입수 코드 작성")["files"])

    def test_save(self):
        draft=self.ask("VALID 입수 코드 작성 기관=ABC")
        saved=self.ask("파일로 저장해줘",draft=draft["draft"])
        p=self.root/"out/ABC/script/das_common.py"
        self.assertEqual(p.read_text(),saved["files"]["script/das_common.py"])
        p.write_text("custom")
        with self.assertRaises(ValueError):
            self.ask("파일로 저장해줘 작업명=other",draft=draft["draft"])
        self.assertEqual(p.read_text(),"custom")

    def test_optout(self):
        for words in ("공통코드 사용하지 말고", "공통 함수 없이", "das_common 제외", "공통코드 쓰지마"):
            draft=self.ask(f"셀레늄 {words} 코드 작성")
            self.assertNotIn("script/das_common.py",draft["files"])
            self.assertIn("driver.quit()",draft["files"]["script/C30_sample.py"])
        self.assertNotIn("script/das_common.py", self.ask("파일로 저장해줘",draft=draft["draft"])["files"])
        self.assertIn("bot.",search("크롬 셀리늄 클릭 방법")[0]["code"])
        self.assertIn("driver.quit",search("공통코드 없이 셀리늄 클릭 방법")[0]["code"])

    def test_plan(self):
        for action in LABELS:
            p=Plan((Step(action, "#x","0"),))
            self.assertIn("bot."+action,render(p,"",None))
            p,_=revise(p,"공통 함수 없이")
            self.assertNotIn("das_common",render(p,"",None))
            p,_=revise(p,"공통코드 사용")
            self.assertIn("with das_common",render(p,"",None))

    def test_context_manager(self):
        from das_common import das_common
        with patch.object(das_common,'setup_driver') as setup, patch.object(das_common,'quit') as quit:
            with das_common("https://example.org",str(self.root),removefile=False) as bot:
                bot.find_element=lambda *a,**k: type("Element",(),{"tag_name":"p","get_attribute":lambda self,n:"OK"})()
                bot.validate_element("id","msg","OK")
            quit.assert_called_once()
            self.assertFalse(setup.call_args.args[-1])

    def test_valid_export(self):
        from unittest.mock import MagicMock
        import das_common
        draft=self.ask("VALID 입수 코드 작성 기관=ABC https://example.org/")
        folder=self.root/'ABC'/'script'
        folder.mkdir(parents=True)
        with patch.object(das_common,"das_common") as common:
            namespace={"__name__":"fixture","__file__":str(folder/"C30_sample.py")}
            exec(draft["files"]["script/C30_sample.py"],namespace)
            bot=common.return_value.__enter__.return_value
            bot.find_element.return_value.text="표본"
            self.assertEqual(namespace["collect"]({"url":"https://example.org/"}),"표본")
            common.return_value.__exit__.assert_called_once()
            self.assertFalse(common.call_args.kwargs["removefile"])

    def test_guide_and_followup(self):
        guide=self.ask("VALID 크롬 공통함수 가이드")
        self.assertIn("das_common",guide["text"])
        self.assertIn("file_save",self.ask("셀리늄 엑셀다운로드 방법")["example"])
        first=self.ask("크롬 셀리늄 입수 코드 작성")
        second=self.ask("공통함수 사용하지 말고 다시 작성해줘",draft=first["draft"])
        self.assertNotIn("script/das_common.py",second["files"])
        last=self.ask("공통함수 사용",draft=second["draft"])
        self.assertIn("script/das_common.py",last["files"])
