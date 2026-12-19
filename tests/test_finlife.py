import ast
import csv
import os
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.fetcher_plan import plan
from engine.fetcher_screen import screen

BLOCK = """<h2>The request / response that are contrary to the Web firewall security policies have been blocked.</h2>
<table><tr><th>Detect time</th><th>Detect client IP</th></tr><tr><td>12:00</td><td>192.0.2.1</td></tr></table>"""


def result(page, product):
    code = {"fin_co_no": f"000{page}", "dcls_month": "202605", "fin_prdt_cd": "001"}
    base = {**code, "kor_co_nm": f"은행{page}", "fin_prdt_nm": "예금" if product == "deposit" else "신용대출"}
    rate = "intr_rate" if product == "deposit" else "crdt_grad_avg"
    options = [{**code, "save_trm": str(period), rate: "3.250"} for period in (6, 12)]
    return {"result": {"err_cd": "000", "max_page_no": 2, "now_page_no": page,
                       "baseList": [base], "optionList": [*options, options[0]]}}


class AlternativeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ, FINLIFE_API_KEY="test-private-value"))

    def build(self, product):
        made = plan({"phase": "finlife", "product": product, "save_path": "out"})
        self.assertNotIn("test-private-value", made["code"])
        self.assertEqual([f.name for f in ast.walk(ast.parse(made["code"])) if isinstance(f, ast.FunctionDef)],
                         ["process"])
        env = {"__name__": "generated"}
        exec(made["code"], env)  # noqa: S102
        return env["process"], env["OUTPUT"]

    def test_both_sources_keep_product_and_rate_options(self):
        for product, rate in [("deposit", "intr_rate"), ("credit", "crdt_grad_avg")]:
            run, path = self.build(product)
            replies = [Mock(status_code=200, json=Mock(return_value=result(i, product))) for i in (1, 2)]
            with patch("requests.get", side_effect=replies) as get:
                run()
            self.assertEqual([c.kwargs["params"]["pageNo"] for c in get.call_args_list], [1, 2])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            with path.open(encoding="utf-8-sig", newline="") as handle:
                records = list(csv.DictReader(handle))
            self.assertEqual([(r["kor_co_nm"], r["save_trm"], r[rate]) for r in records],
                             [(f"은행{i}", str(t), "3.250") for i in (1, 2) for t in (6, 12)])

    def test_incomplete_or_rate_type_only_is_not_a_rate(self):
        run, path = self.build("deposit")
        for missing in (True, False):
            data = result(1, "deposit")
            data["result"]["max_page_no"] = 1
            if missing:
                data["result"]["baseList"].append(result(2, "deposit")["result"]["baseList"][0])
            else:
                for row in data["result"]["optionList"]:
                    row.update(intr_rate=None, intr_rate_type="S")
            reply = Mock(status_code=200, json=Mock(return_value=data))
            with patch("requests.get", return_value=reply), self.assertRaisesRegex(ValueError, "금리"):
                run()
            self.assertFalse(path.exists())

    def test_partial_error_preserves_csv_and_redacts_url(self):
        run, path = self.build("credit")
        path.parent.mkdir()
        path.write_bytes(b"existing")
        with patch("requests.get", side_effect=[
            Mock(status_code=200, json=Mock(return_value=result(1, "credit"))),
            requests.ConnectionError("auth=test-private-value"),
        ]), self.assertRaises(ValueError) as err:
            run()
        self.assertNotIn("test-private-value", str(err.exception))
        self.assertEqual(path.read_bytes(), b"existing")

    def test_missing_key_or_error_response_never_writes(self):
        run, path = self.build("deposit")
        with patch.dict(os.environ, FINLIFE_API_KEY=""), patch("requests.get") as get, self.assertRaises(ValueError):
            run()
        get.assert_not_called()
        with patch("requests.get", return_value=Mock(status_code=200, json=Mock(return_value={
            "result": {"err_cd": "010"}}))), self.assertRaises(ValueError):
            run()
        self.assertFalse(path.exists())

    def test_firewall_not_accepted_as_html_sample_or_runtime_table(self):
        with self.assertRaisesRegex(ValueError, "방화벽"):
            plan({"sample": BLOCK})
        view = screen({"phase": "open", "url": "https://bank.example/rates",
                       "html": "<table><tr><th>금리</th></tr><tr><td>3.50</td></tr></table>"})
        made = screen({"phase": "screen", "screen": view, "job": "rates", "save_path": "out"})
        with patch("requests.request", return_value=Mock(status_code=200, content=BLOCK.encode())), self.assertRaisesRegex(ValueError, "방화벽"):
            exec(made["code"], {"__name__": "__main__"})  # noqa: S102
        self.assertFalse(Path("out/rates.csv").exists())
