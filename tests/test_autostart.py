import errno
import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.phi import Phi
from server import bind_server

import autostart
import install_model


class Reply(io.BytesIO):
    def __init__(self, data, start=None):
        super().__init__(data)
        self.status = 200 if start is None else 206
        self.headers = {"Content-Range": f"bytes {start}-5/6"}


class Recovery(unittest.TestCase):
    def test_project_location(self):
        folder = Path.cwd() / "수집 소스"
        folder.mkdir()
        source = folder / "기관.py"
        source.touch()
        with patch("builtins.input", side_effect=["no-such-dir", f'"{source}"']):
            self.assertEqual(autostart.project_path(True), folder.resolve())
        self.assertEqual(autostart.project_path(), folder.resolve())
        source.unlink()
        folder.rmdir()
        with self.assertRaises(RuntimeError):
            autostart.project_path()

    def test_healthy_packages_skip_pip(self):
        with patch("autostart.smoke", return_value=True), patch("autostart.pip") as pip:
            autostart.dependencies()
            pip.assert_not_called()

    def test_install_only_missing(self):
        cache = autostart.CACHE
        wheels = cache / "wheels"
        wheels.mkdir()
        (wheels / "package.whl").touch()
        with (
            patch.multiple(autostart, WHEELS=wheels, DEPS=cache / "deps"),
            patch("autostart.smoke", side_effect=[False, True]),
            patch("autostart.required_packages", return_value=["ruff==0.15.0"]),
            patch("autostart.pip", return_value=True) as pip,
        ):
            autostart.dependencies(True)
            pip.assert_called_once()
            self.assertIn("--target", pip.call_args.args)
            self.assertIn("--no-deps", pip.call_args.args)
            self.assertIn("ruff==0.15.0", pip.call_args.args)
            self.assertNotIn("requirements-dev.txt", pip.call_args.args)

    def test_missing_package_has_short_diagnostic(self):
        from importlib.metadata import PackageNotFoundError
        from windows_check import check_packages

        with patch("importlib.metadata.version", side_effect=PackageNotFoundError("beautifulsoup4")):
            with self.assertRaisesRegex(SystemExit, "설치 정보 없음 · beautifulsoup4"):
                check_packages()

    def test_pip_matches_startup_user_site(self):
        with patch.dict(os.environ, {"PYTHONNOUSERSITE": "0"}), patch(
            "autostart.subprocess.run", return_value=Mock(returncode=0)
        ) as run:
            self.assertTrue(autostart.pip("install", "--dry-run"))
            for call in run.call_args_list:
                self.assertEqual(call.kwargs["env"]["PYTHONNOUSERSITE"], "1")

    def test_package_version(self):
        from windows_check import check_packages

        with patch("importlib.metadata.version", side_effect=["4.12.1", "0.10.0"]):
            with self.assertRaises(SystemExit):
                check_packages()

    def test_catalog_cache(self):
        original = (autostart.ROOT / "CursorKit/modules.csv").read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "CursorKit/modules.csv"
            source.parent.mkdir()
            source.write_bytes(original)
            with patch.multiple(autostart, ROOT=root, CACHE=root):
                autostart.recover_catalog()
                source.unlink()
                autostart.recover_catalog()
                self.assertEqual(source.read_bytes(), original)
                source.write_bytes(b"custom")
                autostart.recover_catalog()
                self.assertEqual(source.read_bytes(), b"custom")

    def test_missing_catalog(self):
        from engine.studio import Studio

        with patch("engine.studio.catalog", side_effect=FileNotFoundError):
            studio = Mock()
            studio.models.summary.return_value = {"memory_measured": False}
            status = Studio.status(studio)
            self.assertTrue(status["catalog_warning"])
            self.assertTrue(status["implemented"])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(root))
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.object(autostart, "CACHE", root / ".pynote"))
        Path(".pynote").mkdir()
        self.path = Path("weight.gguf")
        self.sha = hashlib.sha256(b"abcdef").hexdigest()
        self.enterContext(patch("install_model.time.sleep"))

    def ensure(self, verified, **kw):
        install_model.ensure_file(
            self.path, "https://example.org/m", self.sha, 6, verified, **kw
        )

    def test_windows_aki_download(self):
        import ssl
        from urllib.error import URLError

        curl = Path.cwd() / "System32" / "curl.exe"
        curl.parent.mkdir()
        curl.touch()
        os.environ["SystemRoot"] = str(Path.cwd())
        error = URLError(
            ssl.SSLCertVerificationError("Missing Authority Key Identifier")
        )

        def deliver(args, **kw):
            self.assertEqual(args[0], str(curl))
            self.assertNotIn("--insecure", args)
            self.assertNotIn("-k", args)
            self.assertEqual(args[args.index("--proto-redir") + 1], "=https")
            Path(args[args.index("--output") + 1]).write_bytes(b"abcdef")
            return Mock(returncode=0)

        with (
            patch("install_model.sys.platform", "win32"),
            patch("install_model.urlopen", side_effect=error),
            patch("install_model.subprocess.run", side_effect=deliver),
        ):
            self.ensure({})
        self.assertEqual(self.path.read_bytes(), b"abcdef")

    def test_unrelated_certificate_failure(self):
        import ssl
        from urllib.error import URLError

        with (
            patch("install_model.sys.platform", "win32"),
            patch(
                "install_model.urlopen",
                side_effect=URLError(ssl.SSLCertVerificationError("hostname mismatch")),
            ),
            patch("install_model.subprocess.run") as run,
            self.assertRaises(URLError),
        ):
            self.ensure({})
        run.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_resume_and_cache(self):
        verified = {}
        with patch(
            "install_model.urlopen", side_effect=[Reply(b"abc"), Reply(b"def", 3)]
        ) as get:
            self.ensure(verified)
            self.assertEqual(get.call_args.args[0].get_header("Range"), "bytes=3-")
        self.assertEqual(self.path.read_bytes(), b"abcdef")
        with (
            patch("install_model.digest", side_effect=AssertionError),
            patch("install_model.urlopen", side_effect=AssertionError),
        ):
            self.ensure(verified, offline=True)

    def test_mismatch_and_clean_retry(self):
        self.path.write_bytes(b"broken")
        with patch(
            "install_model.urlopen", side_effect=[Reply(b"xxxxxx"), Reply(b"abcdef")]
        ):
            self.ensure({})
        self.assertEqual(self.path.read_bytes(), b"abcdef")
        self.assertEqual(next(Path(".pynote").glob("*.bak")).read_bytes(), b"broken")

    def test_no_bad_publication(self):
        with (
            patch("install_model.urlopen", side_effect=OSError("network")) as get,
            self.assertRaises(OSError),
        ):
            self.ensure({})
        self.assertEqual(get.call_count, 3)
        self.assertFalse(self.path.exists())
        with (
            patch("install_model.urlopen", side_effect=AssertionError),
            self.assertRaises(OSError),
        ):
            self.ensure({}, offline=True)

    def test_runtime_rollback(self):
        Path("runtime").mkdir()
        old = Path("runtime/llama-server.exe")
        old.write_bytes(b"previous")
        archive = Path(".pynote/llama-b13358.zip")
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("llama-server.exe", b"new")
        with (
            patch("install_model.RUNTIME_BYTES", archive.stat().st_size),
            patch("install_model.RUNTIME_SHA", install_model.digest(archive)),
            patch("install_model.probe", return_value=False),
            self.assertRaises(OSError),
        ):
            install_model.runtime({}, offline=True)
        self.assertEqual(old.read_bytes(), b"previous")

    def test_server_retry_once(self):
        with patch("autostart.subprocess.call", side_effect=[1, 0]) as run:
            autostart.launch()
            self.assertEqual(run.call_count, 2)

    def test_port(self):
        with patch(
            "server.ThreadingHTTPServer",
            side_effect=[OSError(errno.EADDRINUSE, "busy"), Mock()],
        ) as bind:
            bind_server(8731, True)
            self.assertEqual(bind.call_args.args[0], ("127.0.0.1", 0))
        with (
            patch(
                "server.ThreadingHTTPServer",
                side_effect=OSError(errno.EACCES, "denied"),
            ),
            self.assertRaises(OSError),
        ):
            bind_server(8731, True)

    def test_real_port_conflict(self):
        with bind_server(0) as first, bind_server(first.server_port, True) as second:
            self.assertEqual(second.server_address[0], "127.0.0.1")
            self.assertNotEqual(first.server_port, second.server_port)

    def test_inference_recovery(self):
        runtime = Phi(Path("Model"))
        with (
            patch("engine.phi.wait_for_headroom"),
            patch("engine.phi.pressure", return_value=False),
            patch.object(
                runtime, "_generate", side_effect=[ConnectionResetError(), "ok"]
            ) as generate,
        ):
            self.assertEqual(runtime.run("test", "hello"), "ok")
            self.assertEqual(generate.call_count, 2)
        with (
            patch("engine.phi.wait_for_headroom"),
            patch("engine.phi.pressure", return_value=True),
            patch.object(
                runtime, "_generate", side_effect=ConnectionResetError()
            ) as generate,
            self.assertRaises(ValueError),
        ):
            runtime.run("test", "hello")
        self.assertEqual(generate.call_count, 1)

    def test_fetcher_mode(self):
        with (
            patch("autostart.ROOT", Path.cwd()),
            patch.dict(os.environ, {"PYNOTE_FETCHER_ONLINE": "0"}),
            patch("autostart.dependencies") as deps,
            patch("autostart.assets") as assets,
            patch("autostart.launch", side_effect=lambda: self.assertEqual(os.environ["PYNOTE_FETCHER_ONLINE"], "1")) as start,
        ):
            self.assertEqual(autostart.main("fetcher"), 0)
            deps.assert_called_once_with(False)
            assets.assert_not_called()
            start.assert_called_once()
            self.assertEqual(os.environ["PYNOTE_FETCHER_ONLINE"], "0")

    def test_offline_or_failed_assets(self):
        with (
            patch("autostart.ROOT", Path.cwd()),
            patch("autostart.dependencies") as deps,
            patch("install_model.prepare", return_value=["missing"]) as assets,
            patch("autostart.launch") as start,
        ):
            self.assertEqual(autostart.main("offline"), 0)
            deps.assert_called_once_with(True)
            self.assertTrue(assets.call_args.kwargs["offline"])
            start.assert_called_once()

    def test_conda_priority(self):
        root = Path(__file__).resolve().parents[1]
        selector = (root / "windows_python.bat").read_text()
        preferred = selector.index(r'call :candidate "D:\conda_env\python.exe"')
        ready = selector.index("if defined PY goto ready", preferred)
        for alternative in ("goto saved", "goto choose", "goto detect"):
            self.assertLess(ready, selector.index(alternative))

    def test_installer_hash_and_auto_entry(self):
        root = Path(__file__).resolve().parents[1]
        selector = (root / "windows_python.bat").read_text()
        self.assertLess(selector.index("Get-FileHash"), selector.index("/quiet"))
        for name in ("install", "start"):
            self.assertIn("autostart.py", (root / (name + "_windows.bat")).read_text())
