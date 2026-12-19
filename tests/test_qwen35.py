import json
import os
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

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
            settings = perf["values"]
            self.assertEqual(
                settings,
                {
                    **DEFAULTS,
                    "threads": 3,
                    "start": 0,
                    "stop": 0,
                    "limit": 0,
                    "reserve": 0.5,
                },
            )
            check_budget(
                {"total": 16 * GIB, "available": GIB // 2 + 1, "rss": 9 * GIB},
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
            saved = studio.dispatch("engine-performance", {"model": "phi4-mini"})
            self.assertEqual(saved["model"], "phi4-mini")
            self.assertEqual(saved["model_installed"], True)
            again = Studio(self.base, self.base)
            self.assertEqual(again.dispatch("engine-performance", {})["model"], "phi4-mini")
            with patch.object(again.phi, "run", return_value="답변입니다.") as run:
                again.chat("코드를 설명해 주세요.")
                self.assertEqual(run.call_args.kwargs["model"], "phi4-mini")
            with self.assertRaisesRegex(ValueError, "설치되지 않은 모델"):
                studio.dispatch("engine-performance", {"model": "lfm3-1.7b"})

    def test_emergency_profile_keeps_other_files_and_accepts_custom_values(self):
        old = self.base / "performance-qwen35-v2.json"
        old.write_text(json.dumps(DEFAULTS))
        with patch("engine.phi.Phi.available", return_value=[QWEN35_ID]):
            studio = Studio(self.base, self.base)
            self.assertEqual(studio.phi.settings["limit"], 0)
            studio.dispatch("engine-performance", {"values": {**DEFAULTS, "limit": 5}})
            self.assertEqual(Studio(self.base, self.base).phi.settings["limit"], 5)
            self.assertEqual(json.loads(old.read_text()), DEFAULTS)

    def test_kill_only_at_emergency_threshold(self):
        with patch("engine.phi.Phi.available", return_value=[QWEN35_ID]):
            phi = Studio(self.base, self.base).phi
        phi.active = True
        phi.current = QWEN35_ID
        for field in ("available", "commit_available"):
            healthy = {
                "available": GIB // 2 + 1,
                "commit_available": GIB // 2 + 1,
                "rss": 10 * GIB,
                "cpu": 94.9,
            }
            low = {**healthy, field: GIB // 2}
            with self.assertRaisesRegex(ValueError, "시작 보류"):
                check_budget(low, self.row["bytes"], 4096, phi.settings)
            phi.cancel.clear()
            child = phi.child = Mock()
            child.poll.return_value = None
            with (
                patch("engine.phi.time.sleep"),
                patch(
                    "engine.phi.snapshot", side_effect=[healthy] * 16 + [low]
                ) as snapshot,
            ):
                phi.watch(child)
            self.assertEqual(snapshot.call_count, 17)
            child.kill.assert_called_once_with()
            child.terminate.assert_not_called()
            self.assertTrue(phi.cancel.is_set())
            phi.child = None

    def test_cpu_emergency_first_sample_even_with_normal_stop_disabled(self):
        with patch("engine.phi.Phi.available", return_value=[QWEN35_ID]):
            phi = Studio(self.base, self.base).phi
        phi.active = True
        phi.current = QWEN35_ID
        for cpu in (95, 100):
            phi.cancel.clear()
            child = phi.child = Mock()
            child.poll.return_value = None
            sample = {"available": 4 * GIB, "rss": 7 * GIB}
            with (
                patch("engine.phi.time.sleep"),
                patch("engine.phi._cpu") as baseline,
                patch(
                    "engine.phi.snapshot",
                    side_effect=[{**sample, "cpu": n} for n in (None, 94.9, cpu)],
                ) as snapshot,
            ):
                phi.watch(child)
            baseline.assert_called_once()
            self.assertEqual(snapshot.call_count, 3)
            self.assertIn("CPU 긴급 보호", phi.stop_reason)
            self.assertTrue(phi.pressure_stop)
            self.assertTrue(phi.cancel.is_set())
            child.kill.assert_called_once_with()
            child.terminate.assert_not_called()
            phi.child = None

    def test_failed_install_keeps_old_mode(self):
        with (
            patch.object(autostart, "CACHE", self.base),
            patch.object(install_model, "prepare", return_value=["failed"]),
        ):
            mode = self.base / "mode"
            mode.write_text("single")
            self.assertTrue(autostart.assets("qwen35"))
            self.assertEqual(mode.read_text(), "single")
