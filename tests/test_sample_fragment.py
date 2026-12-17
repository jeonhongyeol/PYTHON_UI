import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.sample_fragment import sample_kind, split_sample, observed_keys

class FragmentTests(unittest.TestCase):
    def test_unclosed_json_keeps_source(self):
        raw = '{"data":{"items":[{"date":"20261217","price":15000'
        task, data, kind, partial = split_sample("파싱 코드 작성\n" + raw)
        self.assertEqual((task, data, kind, partial), ("파싱 코드 작성", raw, "JSON", True))
        self.assertEqual(observed_keys(data), ["data", "items", "date", "price"])

    def test_inline_and_mid_object(self):
        self.assertEqual(split_sample('JSON 파싱 {"a":')[1:], ('{"a":', "JSON", True))
        self.assertEqual(sample_kind('"price": 123,'), ("JSON", True))
        self.assertEqual(sample_kind('{"a":1}'), ("JSON", False))

    def test_html_fragment(self):
        raw = '<table><tr><td>서울'
        self.assertEqual(split_sample("표 추출", raw), ("표 추출", raw, "HTML/XML", True))
        self.assertEqual(sample_kind('<div id="search'), ("HTML/XML", True))

    def test_partial_value_is_not_a_key(self):
        self.assertEqual(observed_keys('{"name":"not a key", "next":"unterminated'), ["name", "next"])

    def test_preview_returns_unverified_draft(self):
        from engine.preview import preview
        result = preview({"request":"https://example.org/api", "sample":'{"data":{"items":[{"price":10',
                          "path":"data.items", "question":"CSV 저장"}, source_only=True)
        self.assertTrue(result["partial_sample"])
        self.assertEqual(result["rows"], [])
        self.assertIn("json.loads(response_text)", result["code"])
        compile(result["code"], "draft.py", "exec")

if __name__ == "__main__":
    unittest.main()
