import hashlib
import os
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.model_loader import Loader
from engine.phi import GIB, Phi, check_budget, pressure, wait_for_headroom
from engine.preview import preview
from server import Workspace


class QuietTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(self.base))
        self.body = {
            "question": "2023년 12월부터 2024년 2월까지 월별 CSV 저장",
            "request": "https://example.org/data?ym=202301&area=01",
            "sample": '[{"id":1}]',
        }

    def script(self, **kw):
        scope = {"__name__": "fixture"}
        exec(preview({**self.body, **kw})["code"], scope)  # noqa: S102 - test template only
        return scope

    def test_months_csv(self):
        s = self.script()
        Path("result_202401.csv").write_text("keep")
        with patch("requests.Session.request") as req, patch("time.sleep"):
            req.return_value.is_redirect = False
            req.return_value.json.return_value = [{"id": "=SUM(1)"}]
            s["run_months"](s["CONFIG"], s["collect"], s["export"])
            self.assertEqual(
                [dict(c.kwargs["params"])["ym"] for c in req.call_args_list],
                ["202312", "202402"],
            )
        self.assertEqual(Path("result_202401.csv").read_text(), "keep")
        self.assertIn(
            "'=SUM", Path("result_202402.csv").read_text(encoding="utf-8-sig")
        )

    def test_post_excel(self):
        from openpyxl import load_workbook

        s = self.script(
            request="""curl https://example.org/items --data-raw '{"ym":202312}'""",
            question="2024-01 ~ 2024-02 매달 엑셀",
        )
        conf = s["month_request"](s["CONFIG"], "202402")
        self.assertEqual(conf["payload"], {"ym": 202402})
        self.assertEqual(s["CONFIG"]["payload"], {"ym": 202312})
        df, _ = s["transform"]([{"id": 1}], conf)
        s["export"](df, "xlsx")
        book = load_workbook("result.xlsx")
        self.assertEqual(book.active["A2"].value, 1)
        book.close()

    def test_ambiguous_period_fails(self):
        for kw in (
            {"request": "https://example.org/data?m=202401&b=202402"},
            {"question": "월별 저장"},
            {"question": "2024-11~2024-01 월별 저장"},
            {"question": "2024-13~2025-01 월별 저장"},
        ):
            with self.assertRaises(ValueError):
                self.script(**kw)

    def test_repeated_page_fails_closed(self):
        s = self.script(
            request="https://example.org/data?ym=202301&page=1",
            question=self.body["question"] + " 전체 페이지",
        )
        with patch("requests.Session.request") as req, patch("time.sleep"):
            req.return_value.is_redirect = False
            req.return_value.json.return_value = [{"id": 1}]
            with self.assertRaisesRegex(ValueError, "반복"):
                s["run_months"](s["CONFIG"], s["collect"], s["export"])
        self.assertFalse(list(self.base.glob("*.csv")))

    def test_chat_no_model(self):
        root = self.base / "source"
        root.mkdir()
        w = Workspace(root, self.base / "db", self.base / "out")
        with patch.object(w.studio.phi, "run") as run:
            text = "\n".join(self.body.values())
            answer = w.handle("ask", {"question": text, "auto_roles": True})
            self.assertIn("run_months", answer["example"])
            run.assert_not_called()

    def test_saved_performance(self):
        from engine.studio import Studio

        studio = Studio(self.base)
        key = "engine-performance"
        initial = studio.dispatch(key, {})["values"]
        prefs = dict(initial, start=50, threads=2, reserve=4, context=8192)
        studio.dispatch(key, {"values": prefs})
        restored = Studio(self.base).phi
        self.assertEqual(restored.settings, prefs)
        self.assertEqual((restored.context, restored.threads), (8192, 2))
        self.assertTrue(pressure({"total": 16 * GIB, "available": 3 * GIB}, prefs))
        with self.assertRaises(ValueError):
            studio.dispatch(key, {"values": dict(prefs, threads=True)})
        with studio.phi.workflow(), self.assertRaises(ValueError):
            studio.dispatch(key, {"values": initial})
        self.assertEqual(studio.phi.settings, prefs)
        studio.settings_path.write_text("{", encoding="utf8")
        self.assertEqual(Studio(self.base).phi.settings, initial)

    def test_focus_mode_uncaps_app_ram_and_cpu(self):
        from engine.phi import DEFAULTS, validated
        prefs = validated(dict(DEFAULTS, start=0, stop=0, limit=0, threads=4))
        mem = {"total": 16 * GIB, "available": 5 * GIB, "rss": 7 * GIB}
        self.assertFalse(pressure(mem, prefs))
        check_budget(mem, 2491874688, 4096, prefs)
        self.assertTrue(pressure(dict(mem, available=GIB // 2), prefs))
        cancel = Mock()
        cancel.is_set.return_value = False
        with patch("engine.phi.cpu_busy") as busy:
            wait_for_headroom(cancel, prefs["start"])
            busy.assert_not_called()

    def test_direct_ai_chat_uses_phi_once(self):
        from engine.studio import Studio
        studio = Studio(self.base)
        with (
            patch.object(studio.phi, "available", return_value=["lfm3-1.7b", "granite-4.2-3b", "phi4-mini"]),
            patch.object(studio.phi, "run", return_value="설명입니다.") as run,
        ):
            result = studio.chat("간단히 설명해 주세요.", "x = 1")
            self.assertEqual(result["model"], "phi4-mini")
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["model"], "phi4-mini")

    def test_local_chat_auth_keywords_do_not_block_inference(self):
        root = self.base / "source"
        root.mkdir()
        w = Workspace(root, self.base / "db", self.base / "out")
        question = "sessionid, cookie, token 변수의 사용 방법을 설명해 주세요."
        source = 'headers = {"Authorization": "Bearer EXAMPLE"}'
        with (
            patch.object(w.studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(w.studio.phi, "run", return_value="헤더의 사용 방법입니다.") as run,
        ):
            result = w.handle("ask", {
                "chat_mode": "ai", "question": question,
                "source_scope": "file", "focus": "sample.py", "code": source,
                "conversation": [{"role": "user", "content": "password 변수 질문"}],
            })
            run.assert_called_once()
            self.assertIn("sessionid", run.call_args.args[1])
            self.assertIn("Authorization", run.call_args.args[1])
            self.assertIn("password", run.call_args.args[1])
            self.assertEqual(result["answer_mode"], "ai")
            self.assertEqual(result["record_id"], "")
            self.assertIn("기록 제외", result["journal_status"])
            normal = w.handle("ask", {"chat_mode": "ai", "question": "안녕하세요"})
            self.assertTrue(normal["record_id"])

    def test_fast_chat_one_call_korean_comments_and_lossless_input(self):
        import json
        from engine.studio import Studio
        studio = Studio(self.base)
        source = "# unrelated line\n" * 1200 + "def collect_price():\n    return 42\n"
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini", "lfm3-1.7b"]),
            patch.object(studio.phi, "run", return_value="설명입니다.") as run,
        ):
            result = studio.chat("collect_price 함수를 설명해 주세요.", source,
                                 style="fast", model="lfm3-1.7b")
            run.assert_called_once()
            self.assertEqual(run.call_args.kwargs["model"], "lfm3-1.7b")
            self.assertIsNone(run.call_args.kwargs["limit"])  # runtime uses actual context budget
            self.assertIn("주석과 docstring은 기본적으로 한국어", run.call_args.args[0])
            self.assertEqual(json.loads(run.call_args.args[1])["source"], source)
            self.assertEqual(result["text"], "설명입니다.")

    def test_chat_workflow_retains_warm_model(self):
        engine = Phi(self.base)
        child = Mock()
        child.poll.return_value = None
        with engine.workflow(keep_warm=True, chat_id="test-chat"):
            engine.child = child
            self.assertEqual(engine.chat_id, "test-chat")
        child.terminate.assert_not_called()
        self.assertIs(engine.child, child)
        self.assertEqual(engine.chat_id, "")
        self.assertEqual(engine.idle, 120)
        engine.close(switching=True)

    def test_low_memory_chat_releases_worker_after_reply(self):
        from engine.studio import Studio
        from engine.phi import DEFAULTS

        studio = Studio(self.base)
        studio.phi.configure(dict(DEFAULTS, start=0, stop=0, limit=0, reserve=0.25, context=3072))
        child = Mock()
        child.poll.return_value = None

        def generate(*args, **kwargs):
            studio.phi.child = child
            return "답변입니다."

        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini"]),
            patch.object(studio.phi, "run", side_effect=generate) as run,
        ):
            result = studio.chat("안녕하세요")
            run.assert_called_once()
            self.assertEqual(result["text"], "답변입니다.")
            child.terminate.assert_called_once()
            child.wait.assert_called_once()
            self.assertIsNone(studio.phi.child)

    def test_local_stream_collects_visible_tokens(self):
        import io
        engine = Phi(self.base)
        engine.url = "http://127.0.0.1:9999"
        engine.key = "fixture"
        reply = io.BytesIO(
            b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\n'
            b'data: {"choices":[{"delta":{"content":" world"},"finish_reason":"stop"}]}\n\n'
            b'data: [DONE]\n\n'
        )
        with patch.object(engine.client, "open", return_value=reply), patch("builtins.print") as log:
            result = engine.stream_completion({"messages": []})
        self.assertEqual(log.call_count, 1)
        self.assertIn("생성 중", log.call_args.args[0])
        self.assertNotIn("hello", log.call_args.args[0])
        self.assertTrue(log.call_args.kwargs["flush"])
        self.assertEqual(engine.chat_partial, "hello world")
        self.assertEqual(result["choices"][0]["message"]["content"], "hello world")
        self.assertEqual(result["choices"][0]["finish_reason"], "stop")

    def test_stream_batches_keep_all_unicode_text(self):
        import io
        import json
        engine = Phi(self.base)
        engine.url = "http://127.0.0.1:9999"
        engine.key = "fixture"
        expected = "한글 답변입니다. " * 30
        raw = b"".join(
            ("data: " + json.dumps({"choices": [{"delta": {"content": char}}]}, ensure_ascii=False)
             + "\n\n").encode("utf8") for char in expected
        )
        raw += b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        with patch.object(engine.client, "open", return_value=io.BytesIO(raw)):
            result = engine.stream_completion({"messages": []})
        self.assertEqual(result["choices"][0]["message"]["content"], expected)
        self.assertEqual(engine.chat_partial, expected)
        self.assertEqual(engine.chat_metrics["generated_chars"], len(expected))

    def test_chat_brief_status_does_not_scan_memory_or_show_patch_json(self):
        from engine.studio import Studio
        studio = Studio(self.base)
        studio.phi.chat_id = "fixture"
        studio.phi.chat_partial = "한글 답변"
        studio.phi.chat_phase = "답변 생성 중"
        studio.phi.chat_metrics = {"generated_chars": 5}
        with patch("engine.studio.snapshot", side_effect=AssertionError("unexpected RAM scan")), patch.object(
            studio.phi, "available", side_effect=AssertionError("unexpected model scan")
        ):
            def status(**kwargs):
                return studio.dispatch("engine-phi-status", {"brief": True, "request_id": "fixture", **kwargs})
            self.assertEqual(status()["partial"], "한글 답변")
            self.assertEqual(status(preview=False)["partial"], "")
            studio.phi.chat_metrics["structured"] = True
            self.assertEqual(status()["partial"], "")
            self.assertEqual(studio.dispatch("engine-phi-status", {"brief": True, "request_id": "other"})["metrics"], {})

    def test_large_model_low_memory_mode(self):
        from engine.phi import DEFAULTS, low_memory_mode, pressure_reason, validated

        prefs = validated(dict(DEFAULTS, start=0, stop=0, limit=0, reserve=0.25, context=3072))
        self.assertTrue(low_memory_mode(prefs))
        mem = {"total": 16 * GIB, "available": int(0.91 * GIB),
               "rss": 7 * GIB, "commit_available": 10 * GIB}
        self.assertFalse(pressure(mem, prefs))
        self.assertTrue(pressure(mem, dict(prefs, reserve=2.5)))
        self.assertTrue(pressure(dict(mem, available=GIB // 8), prefs))
        self.assertIn("커밋", pressure_reason(dict(mem, commit_available=GIB // 4), prefs))
        self.assertTrue(pressure(dict(mem, commit_available=None), prefs))
        check_budget(mem, 5198911904, 3072, prefs)
        with self.assertRaisesRegex(ValueError, "커밋"):
            check_budget(dict(mem, commit_available=2 * GIB), 5198911904, 3072, prefs)
        with self.assertRaisesRegex(ValueError, "RAM"):
            check_budget(dict(mem, available=GIB // 2), 5198911904, 3072, prefs)

    def test_memory_margin(self):
        self.assertTrue(pressure({"available": 3 * GIB}))
        self.assertTrue(pressure({"rss": 6 * GIB}))
        self.assertFalse(pressure({"available": 5 * GIB, "rss": 3 * GIB}))

    def test_conda_pc_budget(self):
        mem = {
            "total": 16 * GIB,
            "available": 16 * GIB * 37 // 100,
            "rss": 160 * 1024**2,
        }
        check_budget(mem, 2491874688, 4096)
        with self.assertRaisesRegex(ValueError, "메모리"):
            check_budget(mem, 2491874688, 8192)
        with self.assertRaisesRegex(ValueError, "메모리"):
            check_budget(dict(mem, available=4 * GIB), 2491874688, 4096)
        self.assertTrue(pressure(dict(mem, available=2 * GIB)))
        self.assertFalse(pressure(dict(mem, available=3 * GIB)))
        self.assertTrue(pressure(dict(mem, rss=5 * GIB)))

    def test_sustained_cpu_guard(self):
        engine = Phi(self.base)
        engine.active = True
        engine.child = child = Mock()
        child.poll.return_value = None
        readings = [92, 92, 40] + [90] * (4 * engine.settings["seconds"])
        with (
            patch("engine.phi.time.sleep"),
            patch(
                "engine.phi.snapshot",
                side_effect=[
                    {"available": 8 * GIB, "rss": GIB, "cpu": c} for c in readings
                ],
            ) as read,
        ):
            engine.watch(child)
        self.assertEqual(read.call_count, len(readings))
        child.kill.assert_called_once()
        self.assertIn("CPU", engine.stop_reason)
        self.assertTrue(engine.cancel.is_set())

    def test_cpu_backoff(self):
        cancel = Mock()
        cancel.is_set.return_value = cancel.wait.return_value = False
        with patch("engine.phi.cpu_busy", side_effect=[True, False]):
            wait_for_headroom(cancel)
            cancel.wait.assert_called_once_with(1)
        with (
            patch("engine.phi.cpu_busy", return_value=True),
            self.assertRaisesRegex(ValueError, "CPU"),
        ):
            wait_for_headroom(cancel)

    def test_release_workflow(self):
        engine = Phi(self.base)
        child = Mock()
        child.poll.return_value = None
        with engine.workflow():
            engine.child = child
        child.terminate.assert_called_once()
        child.wait.assert_called_once()
        self.assertIsNone(engine.child)

    def test_hash_cache(self):
        loader = Loader(self.base)
        path = self.base / "data"
        path.write_bytes(b"abc")
        row = {"sha256": hashlib.sha256(b"abc").hexdigest(), "bytes": 3}
        with patch("engine.model_loader._hash", return_value=row["sha256"]) as read:
            for _ in range(3):
                self.assertTrue(loader.verified_file(path, row))
            read.assert_called_once()
        path.write_bytes(b"bad")
        # Windows timestamps ignore a 1 ns bump, so the cached hash would stay valid.
        stamp = path.stat().st_mtime_ns + 1_000_000_000
        os.utime(path, ns=(stamp, stamp))
        self.assertFalse(loader.verified_file(path, row))
