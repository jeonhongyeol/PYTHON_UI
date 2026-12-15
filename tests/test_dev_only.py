import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.studio import Studio


class SourceOnlyTests(unittest.TestCase):
    def setUp(self):
        self.studio = Studio(self.enterContext(tempfile.TemporaryDirectory()))
        self.body = {
            "request": "https://example.org/data?ym=202401",
            "sample": '[{"id":"001","price":12000}]',
        }

    def test_no_dataset_processing(self):
        with patch.dict(
            sys.modules, {"pandas": None, "openpyxl": None, "requests": None}
        ):
            result = self.studio.dispatch(
                "engine-source",
                {**self.body, "question": "가격 1만원 이상 정렬 내림차순"},
            )
        self.assertEqual(result["rows"], [])
        self.assertNotIn("openpyxl", result["code"])
        self.assertNotIn("def export", result["code"])
        self.assertIn("collect(CONFIG)", result["code"])

    def test_monthly_without_output_files(self):
        code = self.studio.dispatch(
            "engine-source",
            {**self.body, "question": "2024-01 ~ 2024-02 월별 저장하지 말고 순회"},
        )["code"]
        self.assertIn("iter_months", code)
        self.assertNotIn("def export", code)
        self.assertNotIn("openpyxl", code)

    def test_csv_omits_excel(self):
        result = self.studio.dispatch(
            "engine-source", {**self.body, "question": "CSV 저장"}
        )
        self.assertIn("export_csv", result["code"])
        self.assertNotIn("openpyxl", result["code"])

    def test_missing_column(self):
        with self.assertRaisesRegex(ValueError, "없는 열"):
            self.studio.dispatch("engine-source", {**self.body, "columns": "missing"})
