import json
import os
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.model_profiles import QWEN35_ID, QWEN35_REVISION, optional
from engine.phi import DEFAULTS, GIB, check_budget
from engine.studio import Studio

import autostart
import install_model


class Qwen35Tests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.row = next(x for x in optional() if x["id"] == QWEN35_ID)

    def test_install_only_qwen_then_offline(self):
        with (
            chdir(self.base),
            patch.dict(os.environ),
            patch.object(autostart, "CACHE", self.base),
            patch.object(install_model, "CACHE", self.base),
            patch.object(install_model, "runtime"),
            patch.object(install_model, "ensure_file") as fetch,
        ):
            self.assertEqual(autostart.assets("qwen35"), [])
            fetch.assert_called_once()
            args = fetch.call_args.args
            self.assertIn(QWEN35_REVISION, args[1])
            self.assertEqual(args[2:4], (self.row["sha256"], 5680522464))
            self.assertFalse(args[-1])
            self.assertEqual(autostart.assets("offline"), [])
            self.assertTrue(fetch.call_args.args[-1])
            self.assertEqual(fetch.call_args.args[0], args[0])

    def test_defaults_and_selection(self):
        with patch("engine.phi.Phi.available", return_value=["phi4-mini", QWEN35_ID]):
            studio = Studio(self.base, self.base)
            perf = studio.dispatch("engine-performance", {})
            self.assertEqual(perf["kv_model"], QWEN35_ID)
            self.assertIn("4.5 GiB", perf["warning"])
            settings = perf["values"]
            self.assertEqual(
                (settings["limit"], settings["context"], settings["threads"]),
                (4.5, 4096, 3),
            )
            with self.assertRaisesRegex(ValueError, "메모리 보호"):
                check_budget(
                    {"total": 16 * GIB, "available": 9 * GIB, "rss": GIB // 4},
                    self.row["bytes"],
                    4096,
                    settings,
                )
            kv = studio.dispatch("engine-kv", {})
            self.assertEqual((kv["flash"], kv["cache"]), ("on", "f16"))
            self.assertEqual(studio.kv.get("phi4-mini"), ("on", "q8_0"))
            with patch.object(studio.phi, "run", return_value="답변입니다.") as run:
                studio.chat("코드를 설명해 주세요.")
                self.assertEqual(run.call_args.kwargs["model"], QWEN35_ID)
                run.return_value = '{"message":"확인", "changes":[]}'
                studio.file_edit("코드를 수정해 주세요.", "x = 1\n", "test.py")
                self.assertEqual(run.call_args.kwargs["model"], QWEN35_ID)
                run.return_value = "답변입니다."
                studio.chat("코드를 설명해 주세요.", model="phi4-mini")
                self.assertEqual(run.call_args.kwargs["model"], "phi4-mini")

    def test_preserve_lower_cap(self):
        common = self.base / "performance.json"
        old = self.base / "performance-qwen35.json"
        common.write_text(json.dumps({**DEFAULTS, "limit": 4}))
        with patch("engine.phi.Phi.available", return_value=[QWEN35_ID]):
            for prior, expected in [(None, 4), (8, 4), (0, 4), (3.5, 3.5)]:
                if prior is not None:
                    old.write_text(
                        json.dumps({**DEFAULTS, "limit": prior, "threads": 2})
                    )
                studio = Studio(self.base, self.base)
                perf = studio.dispatch("engine-performance", {})
                self.assertEqual(perf["values"]["limit"], expected)
                self.assertEqual(perf["defaults"]["limit"], expected)
            self.assertEqual(studio.phi.threads, 2)
            studio.dispatch("engine-performance", {"values": {**DEFAULTS, "limit": 5}})
            self.assertEqual(Studio(self.base, self.base).phi.settings["limit"], 5)
            self.assertEqual(json.loads(common.read_text())["limit"], 4)
            self.assertEqual(json.loads(old.read_text())["limit"], 3.5)

    def test_failed_install_keeps_old_mode(self):
        with (
            patch.object(autostart, "CACHE", self.base),
            patch.object(install_model, "prepare", return_value=["failed"]),
        ):
            mode = self.base / "mode"
            mode.write_text("single")
            self.assertTrue(autostart.assets("qwen35"))
            self.assertEqual(mode.read_text(), "single")
