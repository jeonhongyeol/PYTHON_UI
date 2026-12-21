import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.error_codes import error_info
from engine.model_profiles import QWEN6_ID
from engine.phi import GIB, Phi


class PressureTests(unittest.TestCase):
    def test_distinguish_input_and_protection(self):
        for reason in (
            "시스템 CPU 긴급 보호 · 96%",
            "CPU 고부하 · 91%",
            "Windows 커밋 여유 부족",
        ):
            for stage in ("AI 추론 중단", "모델 로딩 중단"):
                info = error_info(ValueError(f"{stage} · {reason}"), "ask")
                self.assertEqual(info["code"], 605)
                self.assertNotIn("지정 범위", info["hint"])
        self.assertEqual(error_info(ValueError("요청 형식 오류"))["code"], 607)
        self.assertEqual(error_info(ValueError("작업이 중지되었습니다."))["code"], 608)

    def test_guard_during_stream_or_connection(self):
        for error in (ValueError("처리를 중지했습니다."), ConnectionResetError()):
            engine = Phi(".")
            engine.current = QWEN6_ID
            engine.effective_threads = 4
            engine.threads = 4
            child = Mock()
            child.poll.side_effect = [None, 1]
            engine.child = child

            def interrupt(*args, engine=engine, child=child, error=error):
                engine.watch(child)
                raise error

            with (
                patch.object(engine, "_generate", side_effect=interrupt),
                patch("engine.phi.wait_for_headroom"),
                patch("engine.phi._cpu"),
                patch("engine.phi.time.sleep"),
                patch(
                    "engine.phi.snapshot",
                    return_value={"cpu": 96, "available": 9 * GIB, "rss": GIB},
                ),
            ):
                with self.assertRaisesRegex(ValueError, "CPU 긴급 보호") as caught:
                    engine.run("system", "hello", QWEN6_ID)
                self.assertEqual(error_info(caught.exception)["code"], 605)
                child.kill.assert_called_once()
                self.assertEqual(engine.cpu_backoff[QWEN6_ID], 2)
                self.assertEqual(engine.threads, 4)
                with patch.object(engine, "_generate", return_value="답변"):
                    self.assertEqual(engine.run("system", "hello", QWEN6_ID), "답변")
                    self.assertFalse(engine.pressure_stop)
                    self.assertFalse(engine.cancel.is_set())
