import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine import kv_policy as kv
from engine.phi import Phi


class CacheTests(unittest.TestCase):
    def test_automatic_pair_requires_comparable_verified_measurements(self):
        from engine.kv_policy import automatic_pair
        baseline = dict(flash="on", cache="f16", context=3072, threads=3,
                        verified=True, correct=True, fallback=False, speed=10)
        q8 = dict(baseline, cache="q8_0", speed=9)
        self.assertEqual(automatic_pair("qwen3.5-9b", []), ("on", "f16"))
        self.assertEqual(automatic_pair("qwen3.5-9b", [baseline, q8]), ("on", "q8_0"))
        for bad in ({"threads": 2}, {"correct": False}, {"fallback": True}, {"speed": 8}):
            self.assertEqual(automatic_pair("qwen3.5-9b", [baseline, {**q8, **bad}]), ("on", "f16"))


    def test_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profiles.db"
            db = kv.Profiles(path)
            db.save("a", ("auto", "q4_0"))
            self.assertEqual(kv.Profiles(path).get("a"), ("auto", "q4_0"))
            self.assertEqual(db.get("b"), ("on", "q8_0"))
            with self.assertRaises(ValueError):
                db.save("a", ("off", "q8_0"))
            db.results("b", [{"peak": 123}])
            self.assertEqual(kv.Profiles(path).results("b"), [{"peak": 123}])

    def test_log(self):
        info = kv.Startup(kv.DEFAULT)
        info.consume(
            io.BytesIO(
                b"flash_attn = enabled\nllama_kv_cache: size = 47.81 MiB K (q8_0), V (q8_0)\n"
            )
        )
        self.assertEqual(
            (info.flash, info.k, info.v, info.mib), ("on", "q8_0", "q8_0", 47.81)
        )

    def test_ollama(self):
        self.assertEqual(kv.ollama_env(kv.DEFAULT)["OLLAMA_NUM_PARALLEL"], "1")
        with self.assertRaises(ValueError):
            kv.ollama_env(("on", "q8_0&echo"))
        ps = Mock()
        ps.net_connections.return_value = [
            Mock(status="LISTEN", pid=3, laddr=Mock(port=11434, ip="127.0.0.1"))
        ]
        ps.Process.return_value.name.return_value = "ollama.exe"
        ps.Process.return_value.environ.return_value = {
            **kv.ollama_env(kv.DEFAULT),
            "SECRET": "example",
        }
        with patch.dict(sys.modules, psutil=ps):
            status = kv.ollama_status()
            self.assertIn("FA on · KV q8_0", status)
            self.assertNotIn("example", status)

    def test_example_and_speed(self):
        self.assertTrue(
            kv.correct(
                "def collect(url,form): return requests.post(url,data=form,timeout=30)"
            )
        )
        self.assertFalse(kv.correct("raise SystemExit()"))
        row = {
            "verified": True,
            "correct": True,
            "threads": 2,
            "context": 4096,
            "speed": 10,
            "fallback": False,
        }
        self.assertIn("15%", kv.advice([{}, row, dict(row, speed=8)]))
        self.assertIn("보류", kv.advice([{}, row, dict(row, correct=False)]))

    def test_retry_only_once(self):
        for error, attempts in [
            (b"invalid argument: --flash-attn", 2),
            (b"quantized V cache requires flash attention", 2),
            (b"invalid argument: --flash-attn\nout of memory", 1),
            (b"bad model", 1),
        ]:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as folder:
                p = Phi(folder)
                (Path(folder) / "test.gguf").write_bytes(b"x")
                p.profiles[p.current] = {"filename": "test.gguf", "bytes": 1}

                def failed(*args, error=error, **kwargs):
                    child = Mock(stderr=io.BytesIO(error))
                    child.poll.return_value = 1
                    return child

                with (
                    patch("engine.phi.shutil.which", return_value="llama-server"),
                    patch(
                        "engine.phi.snapshot",
                        return_value={
                            "total": 16 << 30,
                            "available": 10 << 30,
                            "rss": 0,
                        },
                    ),
                    patch("engine.phi.subprocess.Popen", side_effect=failed) as popen,
                    patch.object(p.cancel, "wait", return_value=False),
                ):
                    with self.assertRaises(ValueError):
                        p.start()
                    self.assertEqual(popen.call_count, attempts)
                    self.assertIn("q8_0", popen.call_args_list[0].args[0])
                    if attempts == 2:
                        self.assertNotIn("q8_0", popen.call_args.args[0])
