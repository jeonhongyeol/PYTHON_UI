import csv
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "temp" / "script" / "C30_observation.py"
CONFIG = ROOT / "temp" / "url" / "config.json"

API_CSV = """FREQ,EER_TYPE,EER_BASKET,REF_AREA,TIME_PERIOD,OBS_VALUE,TITLE_TS
M,R,B,JP,1994-01,164.24,Japan - Real - Broad (64 economies)
M,R,B,JP,2026-11,67.18,Japan - Real - Broad (64 economies)
"""

BULK_CSV = """STRUCTURE,STRUCTURE_ID,ACTION,FREQ:Frequency,EER_TYPE:Type,EER_BASKET:Basket,REF_AREA:Reference area,TIME_PERIOD:Time period or range,OBS_VALUE:Observation Value,TITLE_TS:Title (tseries level)
dataflow,BIS:WS_EER(1.0),I,M: Monthly,R: Real,B: Broad (64 economies),JP: Japan,1994-01,164.24,Japan - Real - Broad (64 economies)
dataflow,BIS:WS_EER(1.0),I,M: Monthly,R: Real,B: Broad (64 economies),KR: Korea,1994-01,127.17,Korea - Real - Broad (64 economies)
dataflow,BIS:WS_EER(1.0),I,D: Daily,N: Nominal,B: Broad (64 economies),JP: Japan,1996-04-11,84.49,Japan - Nominal - Broad (64 economies)
dataflow,BIS:WS_EER(1.0),I,D: Daily,N: Nominal,B: Broad (64 economies),JP: Japan,2026-12-21,68.87,Japan - Nominal - Broad (64 economies)
dataflow,BIS:WS_EER(1.0),I,M: Monthly,R: Real,B: Broad (64 economies),JP: Japan,2026-11,67.18,Japan - Real - Broad (64 economies)
"""


def load_collector():
    spec = importlib.util.spec_from_file_location("C30_observation", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def zip_bytes(text):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("WS_EER_csv_flat.csv", text)
    return buffer.getvalue()


class BisJapanEerTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_collector()
        self.config = json.loads(CONFIG.read_text(encoding="utf-8"))

    def test_config_declares_japan_reer_and_daily_neer(self):
        keys = [target["series_key"] for target in self.config["targets"]]
        self.assertEqual(keys, ["M.R.B.JP", "D.N.B.JP"])
        self.assertTrue(self.config["api_base"].startswith("https://stats.bis.org/"))
        self.assertTrue(self.config["bulk_url"].endswith("WS_EER_csv_flat.zip"))

    def test_series_key_and_bulk_code_match(self):
        dims = self.mod.parse_series_key("M.R.B.JP")
        row = self.mod.normalize_row(
            {
                "FREQ:Frequency": "M: Monthly",
                "EER_TYPE:Type": "R: Real",
                "EER_BASKET:Basket": "B: Broad (64 economies)",
                "REF_AREA:Reference area": "JP: Japan",
            }
        )
        self.assertTrue(self.mod.row_matches(row, dims))
        self.assertFalse(self.mod.row_matches({**row, "REF_AREA": "KR: Korea"}, dims))

    def test_html_error_page_is_rejected(self):
        self.assertTrue(self.mod.looks_like_html(b"<html><body>503</body></html>"))
        self.assertFalse(self.mod.looks_like_html(b"FREQ,EER_TYPE\n"))

    def test_api_rows_keep_original_values(self):
        response = Mock(status_code=200, content=API_CSV.encode("utf-8"))
        response.raise_for_status.return_value = None
        with patch.object(self.mod.requests, "get", return_value=response):
            rows = self.mod.fetch_api_rows(self.config["api_base"], "M.R.B.JP", 5)
        parsed = self.mod.parsed_rows(rows, self.config["unit"])
        self.assertEqual(parsed[0]["OBS_VALUE"], "164.24")
        self.assertEqual(parsed[-1]["TIME_PERIOD"], "2026-11")
        self.assertEqual(parsed[-1]["OBS_VALUE"], "67.18")

    def test_bulk_zip_keeps_only_requested_japan_series(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        zip_path = folder / "WS_EER_csv_flat.zip"
        zip_path.write_bytes(zip_bytes(BULK_CSV))
        collected = self.mod.collect_from_bulk(zip_path, self.config["targets"])
        self.assertEqual(
            [row["TIME_PERIOD"] for row in collected["jp_reer_m"]],
            ["1994-01", "2026-11"],
        )
        self.assertEqual(
            [row["OBS_VALUE"] for row in collected["jp_neer_d"]],
            ["84.49", "68.87"],
        )

    def test_main_falls_back_to_bulk_and_writes_parsed_csv(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        crawled = folder / "crawled"
        parsed = folder / "parsed"

        def fake_get(url, timeout, headers):
            response = Mock()
            response.raise_for_status.return_value = None
            if "stats.bis.org" in url:
                response.content = b"<html>503 Service Unavailable</html>"
                return response
            response.content = zip_bytes(BULK_CSV)
            return response

        with patch.object(self.mod, "load_config", return_value=self.config), patch.object(
            self.mod, "CRAWLED_DIR", crawled
        ), patch.object(self.mod, "PARSED_DIR", parsed), patch.object(
            self.mod.requests, "get", side_effect=fake_get
        ):
            self.assertEqual(self.mod.main(), 0)

        with (parsed / "jp_reer_m.csv").open(encoding="utf-8-sig", newline="") as stream:
            reer = list(csv.DictReader(stream))
        with (parsed / "jp_neer_d.csv").open(encoding="utf-8-sig", newline="") as stream:
            neer = list(csv.DictReader(stream))
        self.assertEqual(reer[0]["OBS_VALUE"], "164.24")
        self.assertEqual(reer[-1]["OBS_VALUE"], "67.18")
        self.assertEqual(neer[-1]["TIME_PERIOD"], "2026-12-21")
        self.assertEqual(neer[-1]["REF_AREA"], "JP")
        self.assertTrue((crawled / "jp_reer_m.csv").exists())


if __name__ == "__main__":
    unittest.main()
