import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.project_guide import ProjectGuide

class ProjectGuideTests(unittest.TestCase):
    def test_period_images_and_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            asil = root / "SITE_GUIDE" / "web" / "ASIL"
            asil.mkdir(parents=True)
            (root / "ASIL").mkdir()
            (asil / "info.html").write_text("<table><tr><td>입수기간</td><td>2020~2025</td></tr></table><script>hidden</script><img src='screen.png'>", encoding="utf-8")
            (asil / "screen.png").write_bytes(b"fixture")
            ops = asil.parent / "CHECKLIST"
            ops.mkdir()
            (ops / "run.txt").write_text("재실행 방법: 작업 스케줄러에서 재시작", encoding="utf-8")
            guide = ProjectGuide(root)
            answer = guide.answer("아실 입수기간은?")
            self.assertIn("2020~2025", answer["text"])
            self.assertIn("연결 코드 폴더: ASIL/", answer["text"])
            self.assertNotIn("hidden", answer["text"])
            self.assertEqual(len(guide.answer("아실 스크린샷 보여줘")["guide_images"]), 1)
            self.assertIn("운영 가이드", guide.answer("체크리스트 재실행 방법")["text"])
            self.assertIsNone(guide.answer("아실 코드 수정"))
            with self.assertRaises(ValueError):
                guide.image("../private.png")

if __name__ == "__main__":
    unittest.main()
