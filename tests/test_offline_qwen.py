import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.request import Request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from app.offline import NoRedirect, loopback, network_guard, require_local_url
from engine.model_profiles import defaults, optional, QWEN_ID, QWEN4B_ID, GRANITE_8B_ID
from engine.phi import Phi
from engine.studio import Studio


class OfflineQwenTests(unittest.TestCase):
    def test_local_only_network_boundary(self):
        for host in ("127.0.0.1", "::1"):
            self.assertTrue(loopback(host))
            network_guard("socket.connect", (None, (host, 8080)))
            network_guard("socket.getaddrinfo", (host, 8080, 0, 0, 0))
        for host in ("example.org", "192.0.2.1", "8.8.8.8", "0.0.0.0"):
            self.assertFalse(loopback(host))
            with self.assertRaises(PermissionError):
                network_guard("socket.connect", (None, (host, 443)))
            with self.assertRaises(PermissionError):
                network_guard("socket.getaddrinfo", (host, 443, 0, 0, 0))
        self.assertEqual(require_local_url("http://127.0.0.1:8080/v1/chat/completions"),
                         "http://127.0.0.1:8080/v1/chat/completions")
        for url in ("https://example.org:443", "http://127.0.0.1@example.org:8080",
                    "http://localhost:8080", "http://192.0.2.1:8080"):
            with self.assertRaises(PermissionError):
                require_local_url(url)
        with self.assertRaises(PermissionError):
            NoRedirect().redirect_request(Request("http://127.0.0.1:8080"), None, 302,
                                          "redirect", {}, "https://example.org")

    def test_qwen_is_optional_pinned_and_selectable(self):
        self.assertNotIn(QWEN_ID, [row["id"] for row in defaults()])
        row = next(row for row in optional() if row["id"] == QWEN_ID)
        self.assertEqual(row["id"], QWEN_ID)
        self.assertEqual(row["bytes"], 4683074336)
        self.assertEqual(row["sha256"], "1664fccab734674a50763490a8c6931b70e3f2f8ec10031b54806d30e5f956b6")
        self.assertIn("3b5304b3e9b8db006098e4c7e52a739eb0e58ac9", row["url"])
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base, model_dir=base)
        self.assertIn(QWEN_ID, studio.phi.profiles)
        self.assertNotIn(QWEN_ID, studio.phi.available())
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini", QWEN_ID]),
            patch.object(studio.phi, "run", return_value="로컬 답변입니다.") as run,
        ):
            result = studio.chat("코드를 설명해 주세요.", model=QWEN_ID)
            self.assertEqual(result["model"], QWEN_ID)
            self.assertEqual(run.call_args.kwargs["model"], QWEN_ID)
            result = studio.chat("코드를 설명해 주세요.")
            self.assertEqual(result["model"], QWEN_ID)
            self.assertTrue(studio.dispatch("engine-kv", {})["automatic"])
            studio.remember_model("phi4-mini")
            self.assertEqual(studio.active_model(), "phi4-mini")
        with self.assertRaisesRegex(ValueError, "수동"):
            studio.dispatch("engine-download", {"id": QWEN_ID})

    def test_qwen4b_download_and_chat(self):
        root = Path(__file__).resolve().parents[1]
        row = next(r for r in optional() if r["id"] == QWEN4B_ID)
        guide = (root / "Model/download.html").read_text(encoding="utf-8")
        from engine.model_profiles import download_catalog, annotate_download_html
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for installed in (False, True):
            with patch("engine.model_profiles.installed_file", return_value=installed):
                entry = next(r for r in download_catalog(folder) if r["id"] == QWEN4B_ID)
                self.assertEqual(entry["installed"], installed)
                self.assertTrue(entry["in_settings"])
                self.assertEqual(entry["download_url"], row["url"])
                status = "installed" if installed else "missing"
                self.assertIn(f'<article class="{status}" data-file="{row["filename"]}"',
                              annotate_download_html(guide, folder))
        self.assertIn(row["url"], guide)
        self.assertIn(f'data-file="{row["filename"]}" data-bytes="{row["bytes"]}"', guide)
        self.assertIn("--qwen4b", guide)
        self.assertIn(QWEN4B_ID, (root / "web/index.html").read_text(encoding="utf-8"))
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base, model_dir=base)
        with (
            patch.object(studio.phi, "available", return_value=[QWEN_ID, QWEN4B_ID]),
            patch.object(studio.phi, "run", return_value="로컬 답변입니다.") as run,
        ):
            self.assertEqual(studio.active_model(), QWEN4B_ID)
            studio.remember_model(QWEN_ID)
            self.assertEqual(studio.active_model(), QWEN_ID)
            studio.remember_model(QWEN4B_ID)
            self.assertEqual(studio.phi.context, 8192)
            studio.chat("코드를 설명해 주세요.")
            self.assertEqual(run.call_args.kwargs["model"], QWEN4B_ID)

    def test_qwen6_download_selection_and_context(self):
        from engine.model_profiles import download_catalog, QWEN6_ID
        root = Path(__file__).resolve().parents[1]
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        row = next(r for r in download_catalog(base) if r["id"] == QWEN6_ID)
        self.assertEqual(row["bytes"], 3306261600)
        self.assertTrue(row["download_url"].endswith("-Q6_K.gguf"))
        self.assertIn(row["download_url"], (root / "Model/download.html").read_text(encoding="utf8"))
        self.assertIn(QWEN6_ID, (root / "web/index.html").read_text(encoding="utf8"))
        with patch.object(Phi, "available", return_value=[QWEN4B_ID, QWEN6_ID]):
            studio = Studio(base, model_dir=base)
            self.assertEqual(studio.active_model(), QWEN6_ID)
            self.assertEqual(studio.phi.context, 8192)
            with patch.object(studio.phi, "run", return_value="답변") as run:
                studio.chat("코드를 설명해 주세요.", model=QWEN6_ID)
                self.assertEqual(run.call_args.kwargs["model"], QWEN6_ID)
            studio.remember_model(QWEN4B_ID)
            self.assertEqual(studio.active_model(), QWEN4B_ID)

    def test_granite8b_optional_and_selectable(self):
        from engine.studio import Studio
        row = next(row for row in optional() if row["id"] == GRANITE_8B_ID)
        self.assertNotIn(GRANITE_8B_ID, [row["id"] for row in defaults()])
        self.assertEqual(row["bytes"], 5347917952)
        self.assertEqual(row["sha256"], "16a9369d0805f80b7377d25d87f937a90c05dc04ad79173a52001e42c9aab311")
        self.assertTrue(row["official"])
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        studio = Studio(base)
        with (
            patch.object(studio.phi, "available", return_value=["phi4-mini", GRANITE_8B_ID]),
            patch.object(studio.phi, "run", return_value="로컬 답변입니다.") as run,
        ):
            result = studio.chat("코드를 설명해 주세요.", model=GRANITE_8B_ID)
            self.assertEqual(result["model"], GRANITE_8B_ID)
            self.assertEqual(run.call_args.kwargs["model"], GRANITE_8B_ID)

    def test_qwen_no_ollama_fallback(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        phi = Phi(base)
        phi.ollama = True
        with patch("engine.phi.wait_for_headroom"), patch.object(phi, "ollama_run") as run:
            with self.assertRaisesRegex(ValueError, "llama.cpp"):
                phi.run("system", "question", model=QWEN_ID)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
