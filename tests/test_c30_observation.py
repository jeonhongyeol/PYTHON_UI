import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "금융위원회" / "script" / "C30_observation.py"
CONFIG = ROOT / "금융위원회" / "url" / "config.json"


def load_collector():
    spec = importlib.util.spec_from_file_location("C30_observation", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload(rows, total=None, code="00"):
    return {
        "response": {
            "header": {"resultCode": code, "resultMsg": "NORMAL SERVICE."},
            "body": {
                "items": {"item": rows if len(rows) != 1 else rows[0]},
                "pageNo": 1,
                "numOfRows": 1000,
                "totalCount": len(rows) if total is None else total,
            },
        }
    }


class ObservationCollectTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_collector()
        self.config = json.loads(CONFIG.read_text(encoding="utf-8"))

    def test_config_declares_three_fsc_apis_and_dummy_key(self):
        self.assertEqual(self.config["serviceKey"], "DUMMY_SERVICE_KEY_REPLACE_ME")
        names = [target["name"] for target in self.config["targets"]]
        self.assertEqual(names, ["corp_outline", "affiliate", "cons_subs_comp"])
        urls = [target["url"] for target in self.config["targets"]]
        self.assertTrue(all(url.startswith("https://apis.data.go.kr/1160100/") for url in urls))
        self.assertEqual(len(urls), 3)

    def test_single_item_object_becomes_one_row(self):
        rows, total = self.mod.items_of(payload([{"crno": "1301110006246", "corpNm": "삼성전자(주)"}]))
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["corpNm"], "삼성전자(주)")

    def test_collects_pages_and_writes_csv(self):
        first = payload(
            [{"basDt": "20241231", "crno": "1", "afilCmpyNm": "A"}],
            total=2,
        )
        second = payload(
            [{"basDt": "20241231", "crno": "1", "afilCmpyNm": "B"}],
            total=2,
        )
        responses = [Mock(status_code=200), Mock(status_code=200)]
        responses[0].json.return_value = first
        responses[1].json.return_value = second
        target = {
            "name": "affiliate",
            "url": self.config["targets"][1]["url"],
            "params": {"basDt": "20241231", "crno": "1", "afilCmpyNm": ""},
        }
        with patch.object(self.mod.requests, "get", side_effect=responses) as get:
            rows = self.mod.collect_target(
                target, {"numOfRows": 1, "resultType": "json"}, "DUMMY", 5, 1
            )
        self.assertEqual([row["afilCmpyNm"] for row in rows], ["A", "B"])
        self.assertEqual(get.call_count, 2)
        sent = get.call_args_list[0].kwargs["params"]
        self.assertEqual(sent["serviceKey"], "DUMMY")
        self.assertNotIn("afilCmpyNm", sent)

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / "affiliate.csv"
        self.mod.write_csv(path, rows, "utf-8-sig")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            saved = list(csv.DictReader(stream))
        self.assertEqual(saved[1]["afilCmpyNm"], "B")

    def test_main_writes_three_csv_files(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = dict(self.config)
        config["output_dir"] = str(folder)
        config["retry"] = 1
        samples = {
            "getCorpOutline_V2": [{"crno": "1", "corpNm": "예시기업"}],
            "getAffiliate_V2": [{"basDt": "20241231", "crno": "1", "afilCmpyNm": "계열"}],
            "getConsSubsComp_V2": [{"basDt": "20241231", "crno": "1", "sbrdEnpNm": "종속"}],
        }

        def fake_get(url, params, timeout, allow_redirects):
            name = url.rsplit("/", 1)[-1]
            response = Mock(status_code=200)
            response.json.return_value = payload(samples[name])
            response.raise_for_status.return_value = None
            return response

        with patch.object(self.mod, "load_config", return_value=config), patch.object(
            self.mod.requests, "get", side_effect=fake_get
        ):
            self.assertEqual(self.mod.main(), 0)
        self.assertEqual(
            sorted(path.name for path in folder.glob("*.csv")),
            ["affiliate.csv", "cons_subs_comp.csv", "corp_outline.csv"],
        )


if __name__ == "__main__":
    unittest.main()
