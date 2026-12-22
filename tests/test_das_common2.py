import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
import das_common2 as common

MISMATCH = (
    "session not created: This version of ChromeDriver only supports Chrome version 159\n"
    "Current browser version is 141.0.7390.107"
)


class ChromeVersionTests(unittest.TestCase):
    def found(self, path):
        return (
            patch.object(common, "UC_AVAILABLE", True),
            patch.object(common, "uc", SimpleNamespace(find_chrome_executable=lambda: path)),
        )

    def test_version_from_error(self):
        self.assertEqual(common.reported_chrome_major(MISMATCH), 141)
        self.assertIsNone(common.reported_chrome_major("chrome not reachable"))

    def test_windows_registry_then_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            available, module = self.found(str(Path(folder) / "chrome.exe"))
            registry = MagicMock()
            registry.QueryValueEx.return_value = ("141.0.7390.107", 1)
            with available, module, patch.object(common, "os", SimpleNamespace(name="nt")):
                with patch.dict(sys.modules, winreg=registry):
                    self.assertEqual(common.installed_chrome_major(), 141)
                registry.OpenKey.side_effect = OSError
                with patch.dict(sys.modules, winreg=registry):
                    self.assertIsNone(common.installed_chrome_major())
                    (Path(folder) / "141.0.7390.107").mkdir()
                    self.assertEqual(common.installed_chrome_major(), 141)
                    (Path(folder) / "142.0.1.2").mkdir()
                    self.assertIsNone(common.installed_chrome_major())

    def test_mismatch_retries_with_installed_version(self):
        versions = []

        def start(**options):
            versions.append(options.get("version_main"))
            raise common.SessionNotCreatedException(MISMATCH)

        module = SimpleNamespace(ChromeOptions=common.ChromeOptions, Chrome=start)
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(common, "UC_AVAILABLE", True),
            patch.object(common, "uc", module),
            patch.object(common, "installed_chrome_major", return_value=None),
            patch.object(common.time, "sleep"),
            self.assertRaises(common.SessionNotCreatedException),
        ):
            common.das_common("http://127.0.0.1/", folder, uc_mode=True)
        self.assertEqual(versions, [None, 141])

    def test_failed_start_closes_its_browser(self):
        opened = []

        def start(options, **_):
            profile = next(item for item in options.arguments if item.startswith("--user-data-dir="))
            opened.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", profile]))
            raise common.SessionNotCreatedException(MISMATCH)

        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "--user-data-dir=other"])
        module = SimpleNamespace(ChromeOptions=common.ChromeOptions, Chrome=start)
        try:
            with (
                tempfile.TemporaryDirectory() as folder,
                patch.object(common, "UC_AVAILABLE", True),
                patch.object(common, "uc", module),
                patch.object(common, "installed_chrome_major", return_value=159),
                patch.object(common.time, "sleep"),
                self.assertRaises(common.SessionNotCreatedException),
            ):
                common.das_common("http://127.0.0.1/", folder, uc_mode=True)
            self.assertEqual(len(opened), 2)
            for process in opened:
                process.wait(timeout=5)
            self.assertIsNone(other.poll())
        finally:
            for process in [*opened, other]:
                process.kill()
                process.wait()

    def test_every_argument_is_a_switch(self):
        """UC Mode는 Chrome을 직접 실행하므로 --가 빠진 옵션은 주소로 열려 탭이 하나 더 생긴다."""
        for mode in ("new", "legacy"):
            for headless in (True, False):
                started = []

                def start(options, **_):
                    started.extend(options.arguments)
                    raise RuntimeError("stop")

                module = SimpleNamespace(ChromeOptions=common.ChromeOptions, Chrome=start)
                with (
                    self.subTest(mode=mode, headless=headless),
                    tempfile.TemporaryDirectory() as folder,
                    patch.dict("os.environ", DAS_CHROME_OPTIONS_MODE=mode),
                    patch.object(common, "UC_AVAILABLE", True),
                    patch.object(common, "uc", module),
                    patch.object(common, "installed_chrome_major", return_value=141),
                ):
                    with self.assertRaisesRegex(RuntimeError, "stop"):
                        common.das_common("http://127.0.0.1/", folder, headless=headless, uc_mode=True)
                    self.assertIn("--start-maximized", started)
                    self.assertEqual([item for item in started if not item.startswith("--")], [])


if __name__ == "__main__":
    unittest.main()
