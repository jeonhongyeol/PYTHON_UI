import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.input_compaction import compact_sample

class InputCompactionTests(unittest.TestCase):
    def test_json_values_and_order(self):
        raw = '{\n  "region": "서울 강남구",\n  "items": [1, 2],\n  "escaped": "a\\" b"\n}'
        result = compact_sample(raw)
        self.assertEqual(json.loads(raw), json.loads(result))
        self.assertLess(len(result), len(raw))
        self.assertIn("서울 강남구", result)

    def test_partial_json(self):
        self.assertEqual(compact_sample('{\n "items": [ 1, 2,'), '{"items":[1,2,')
        self.assertEqual(compact_sample('{"x":"a  b'), '{"x":"a  b')
        self.assertIn("1 2", compact_sample("[1 2]"))

    def test_html_preserves_values_and_text(self):
        raw = '<select\n id="region"\n class="a  b"><option>서울 강남구</option></select>'
        self.assertEqual(compact_sample(raw), '<select id="region" class="a  b"><option>서울 강남구</option></select>')

    def test_sensitive_html_unchanged(self):
        raw = '<pre>  x\n y</pre><div\n id="x">'
        self.assertEqual(compact_sample(raw), raw)

    def test_python_unchanged(self):
        raw = 'def collect():\n    return "a b"\n'
        self.assertEqual(compact_sample(raw), raw)

if __name__ == "__main__":
    unittest.main()
