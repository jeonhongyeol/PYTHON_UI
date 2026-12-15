import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import ast
import inspect
import unittest
from collections import Counter

from app import guide
from das_common import das_common


class GuideTests(unittest.TestCase):
    def test_catalog(self):
        counts = Counter(topic["mode"] for topic in guide.TOPICS)
        self.assertEqual(set(counts), {"selenium", "api"})
        self.assertGreaterEqual(min(counts.values()), 30)
        for topic in guide.TOPICS:
            with self.subTest(title=topic["title"]):
                self.assertEqual(set(topic), {"mode", "title", "answer", "code"})
                self.assertTrue(all(value.strip() for value in topic.values()))
                self.assertEqual(guide.search(topic["title"]), [topic])
                compile(topic["code"], topic["title"], "exec")

    def test_selenium_calls_use_common_signature(self):
        # 브라우저를 열지 않고 메서드 이름과 전달 인자를 검증한다.
        for topic in guide.TOPICS:
            if topic["mode"] != "selenium":
                continue
            with self.subTest(title=topic["title"]):
                calls = [node for node in ast.walk(ast.parse(topic["code"]))
                         if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                         and isinstance(node.func.value, ast.Name) and node.func.value.id == "bot"]
                self.assertTrue(calls)
                for call in calls:
                    method = getattr(das_common, call.func.attr)
                    inspect.signature(method).bind(None, *call.args, **{
                        kw.arg: kw.value for kw in call.keywords
                    })

    def test_questions(self):
        cases = {
            "셀레니움 버튼을 클릭하려면?": "click_element",
            "드롭다운 옵션 목록은?": "get_dropdown_options",
            "드롭다운 값으로 선택": "select_dropdown_by_value",
            "StaleElementReferenceException": "StaleElementReferenceException",
            "화면 캡쳐": "take_screenshot",
            "셀레늄 timeout": "TimeoutException",
            "Requests TIMEOUT": "timeout=(3, 10)",
            "API 쿼리 파라미터": "params=",
            "JSONDecodeError 해결": "JSONDecodeError",
            "페이지네이션": "rows.extend",
            "중첩 객체 펼치기": "json_normalize",
            "판다스 결측치를 삭제": "dropna",
            "pandas 결측값 채우기": "fillna",
            "CSV 저장": "to_csv",
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                first = guide.search(query)[0]
                self.assertIn(expected, first["title"] + first["code"])

    def test_modes_and_limit(self):
        for mode in ("api", "selenium"):
            self.assertEqual([t["mode"] for t in guide.search("timeout", mode)], [mode])
        self.assertEqual(len(guide.search("timeout", limit=1)), 1)
        self.assertEqual(guide.search("timeout", limit=0), [])
        self.assertEqual(guide.search("timeout", limit=-1), [])
        self.assertEqual(guide.search("스크린샷", "api"), [])
        self.assertEqual(guide.search("dropna", "selenium"), [])

    def test_unknown(self):
        for query in ("", "   ", "???", "내일 날씨가 어떤가요", "video target", "김치찌개 만드는 법"):
            self.assertEqual(guide.search(query), [])
