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

    def test_windows_worker_share_and_affinity(self):
        engine = Phi(".")
        engine.current = QWEN6_ID
        engine.effective_threads = 2
        with (
            patch("psutil.Process") as process,
            patch("psutil.cpu_count", return_value=12),
            patch("engine.phi.os.name", "nt"),
        ):
            worker = process.return_value
            worker.cpu_affinity.return_value = [2, 3, 6, 7]
            worker.cpu_percent.side_effect = [0, 180]
            sample = engine._worker_monitor(Mock(pid=123))
            worker.cpu_affinity.assert_called_with([2, 6])
            self.assertEqual(sample(), 15)

    def test_emergency_at_95_and_cooldown(self):
        engine = Phi(".")
        engine.current = QWEN6_ID
        engine.threads = engine.effective_threads = 2
        child = engine.child = Mock()
        child.poll.side_effect = [None, 1]
        with (
            patch.object(engine, "_worker_monitor", return_value=lambda: 12.5),
            patch("engine.phi._cpu"),
            patch("engine.phi.time.sleep"),
            patch("engine.phi.time.monotonic", return_value=10) as clock,
            patch(
                "engine.phi.snapshot",
                return_value={"cpu": 95, "available": 9 * GIB, "rss": GIB},
            ),
        ):
            engine.watch(child)
            child.kill.assert_called_once()
            self.assertIn("AI 실행기 약 12.5%", engine.stop_reason)
            clock.return_value = 309
            self.assertEqual(engine._thread_cap(), 1)
            clock.return_value = 310
            self.assertEqual(engine._thread_cap(), 2)

    def test_prompt_batch_headroom(self):
        engine = Phi(".")
        engine.current = QWEN6_ID
        engine.context = 8192
        engine.settings.update(limit=6, reserve=2)
        engine.linux_low_ram = False
        mem = dict(total=16 * GIB, available=10 * GIB, rss=GIB // 8)
        size = 3306261600
        self.assertEqual(engine._input_batches(mem, size), (256, 128))
        for low in [dict(available=5 * GIB), dict(commit_available=GIB), dict(rss=GIB)]:
            self.assertEqual(engine._input_batches(mem | low, size), (64, 32))
        engine.cpu_backoff[QWEN6_ID] = 1
        self.assertEqual(engine._input_batches(mem, size), (64, 32))

    def test_fast_history(self):
        from engine.studio import chat_history

        turns = ["이전 자료" * 900, "짧은 답변"]
        self.assertEqual(
            chat_history(QWEN6_ID, "fast", "함수 설명", turns, "def process():"),
            turns[-1:],
        )
        self.assertEqual(
            chat_history(QWEN6_ID, "fast", "이어서 설명", turns, "def process():"),
            turns,
        )
        self.assertEqual(
            chat_history(QWEN6_ID, "detail", "함수 설명", turns, "def process():"),
            turns,
        )
