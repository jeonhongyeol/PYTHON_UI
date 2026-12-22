import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.fetcher_plan import plan


CURL = """curl 'https://agency.example/api/prices?start=20240101&orgId=11' \\
  -H 'accept: application/json' \\
  -H 'authorization: Bearer super-secret' \\
  -H 'content-type: application/json'
"""

SELECT = """
<select id="orgId">
  <option value="">선택하세요</option>
  <option value="11">서울</option>
  <option value="26">부산</option>
</select>
"""

TABLE = """
<table id="prices">
  <tr><th>기관</th><th>값</th></tr>
  <tr><td>서울</td><td>10</td></tr>
  <tr><td>부산</td><td>12</td></tr>
</table>
"""


class FetcherPlanTests(unittest.TestCase):
    def test_wizard_steps_are_in_the_page(self):
        page = Path(__file__).resolve().parents[1].joinpath("web/index.html").read_text(encoding="utf-8")
        from bs4 import BeautifulSoup
        steps = BeautifulSoup(page, "html.parser").select("#fetcherSteps > button")
        self.assertEqual([btn.get_text(strip=True) for btn in steps], ["① 사이트 연결", "② 자료 선택", "③ 코드 확인"])
        for label in ("요청 방식", "반복 조건", "표본", "로컬 코드 생성", "파일 하나", "연도별 파일", "항목별 파일"):
            self.assertIn(label, page)
    def test_curl_and_select_become_one_merged_csv_loop(self):
        found = plan({"request": CURL, "sample": SELECT + '<script>ignored</script>'})
        self.assertEqual(found["kind"], "api")
        self.assertEqual(found["url"], "https://agency.example/api/prices")
        self.assertEqual(found["loops"][0]["name"], "orgId")
        self.assertEqual(found["loops"][0]["values"], ["11", "26"])
        self.assertEqual(found["response_kind"], "json")
        self.assertNotIn("super-secret", json.dumps(found))
        self.assertTrue(any(item["header"].lower() == "authorization" for item in found["secrets"]))
        made = plan({"phase": "generate", "kind": "api", "job": "prices", "method": "GET", "url": found["url"],
                     "params": found["params"], "loops": found["loops"], "headers": found["headers"],
                     "secrets": found["secrets"], "columns": ["name", "value"], "record_path": ["items"],
                     "response_kind": "json"})
        ast.parse(made["code"])
        self.assertIn("orgId = ['11', '26']", made["code"])
        self.assertIn("for orgId_value in orgId:", made["code"])
        self.assertIn("query['orgId'] = orgId_value", made["code"])
        self.assertIn("prices.csv", made["code"])
        self.assertIn("os.environ['API_AUTHORIZATION']", made["code"])
        self.assertNotIn("super-secret", made["code"])
        self.assertNotIn("***MASKED***", made["code"])
        self.assertEqual(made["calls"], 2)

    def test_html_table_generates_beautifulsoup_csv(self):
        found = plan({"request": TABLE, "selector": "table#prices"})
        self.assertEqual(found["kind"], "html")
        self.assertIn("기관", found["columns"])
        self.assertEqual(found["rows"][0][0], "서울")
        made = plan({"phase": "generate", "kind": "html", "job": "board", "selector": found["selector"],
                     "columns": found["columns"], "response_kind": "html"})
        ast.parse(made["code"])
        self.assertIn("BeautifulSoup", made["code"])
        self.assertIn("table#prices", made["code"])
        self.assertIn("board.csv", made["code"])
        self.assertNotIn("requests", made["code"])

    def test_manual_values_override_the_loop(self):
        made = plan({"phase": "generate", "kind": "api", "job": "rates", "method": "POST",
                     "url": "https://agency.example/api", "response_kind": "json",
                     "params": [{"name": "start", "value": "20240101", "where": "body"}],
                     "loops": [{"name": "orgId", "where": "query", "values": ["A", "B", "C"]}],
                     "record_path": ["rows"], "columns": ["price"]})
        ast.parse(made["code"])
        self.assertIn("orgId = ['A', 'B', 'C']", made["code"])
        self.assertIn("query['orgId'] = orgId", made["code"])
        self.assertIn("json=body or None", made["code"])
        self.assertEqual(made["calls"], 3)

    def test_json_and_xml_samples_preview_rows(self):
        found = plan({"request": '{"items":[{"name":"서울","value":1},{"name":"부산","value":2}]}'})
        self.assertEqual(found["kind"], "json")
        self.assertEqual(found["record_path"], ["items"])
        self.assertEqual(found["columns"], ["name", "value"])
        xml = plan({"request": "<root><row><name>서울</name><value>1</value></row><row><name>부산</name><value>2</value></row></root>"})
        self.assertEqual(xml["kind"], "xml")
        self.assertEqual(xml["rows"][1][0], "부산")

    def test_secret_loop_value_and_local_url_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "인증"):
            plan({"phase": "generate", "kind": "api", "job": "sample", "url": "https://agency.example/api",
                  "loops": [{"name": "orgId", "values": ["Bearer secret"]}]})
        with self.assertRaisesRegex(ValueError, "로컬"):
            plan({"request": "https://localhost/api"})

    def test_unmatched_select_is_not_a_loop_until_the_user_adds_it(self):
        found = plan({"request": "https://agency.example/api?start=20240101", "sample": '<select id="region"><option value="11">서울</option></select>'})
        self.assertEqual(found["loops"], [])
        self.assertEqual(found["selects"][0]["name"], "region")
        self.assertEqual(found["params"][0]["name"], "start")


if __name__ == "__main__":
    unittest.main()
