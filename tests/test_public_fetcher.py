import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.fetcher_online import preview_chrome
from server import Workspace


class PublicFetcherTests(unittest.TestCase):
    def test_default_on_and_explicit_off(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            base = Path(folder)
            app = Workspace(base, base / "state")
            os.environ.pop("PYNOTE_FETCHER_ONLINE", None)
            body = {"phase": "open", "url": "https://example.org/", "show_chrome": True}
            with patch(
                "subprocess.run", return_value=Mock(stdout='{"menus":[]}')
            ) as run:
                self.assertEqual(app.handle("nocode-fetcher", body), {"menus": []})
                self.assertEqual(json.loads(run.call_args.kwargs["input"]), body)
                os.environ["PYNOTE_FETCHER_ONLINE"] = "0"
                with self.assertRaisesRegex(ValueError, "꺼져"):
                    app.handle("nocode-fetcher", body)
                run.assert_called_once()

    def test_quick_menu_is_bounded_and_does_not_start_browser_recovery(self):
        from engine.fetcher_screen import screen
        url = "https://example.org/spending"
        body = {"phase": "open", "url": url, "quick_menu": True}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, PYNOTE_FETCHER_ONLINE="1"):
            base = Path(folder)
            app = Workspace(base, base / "state")
            with patch("subprocess.run", return_value=Mock(stdout='{"menus":[]}')) as run:
                app.handle("nocode-fetcher", body)
                self.assertEqual(run.call_args.kwargs["timeout"], 8)
                app.handle("nocode-fetcher", {**body, "quick_menu":False})
                self.assertEqual(run.call_args.kwargs["timeout"], 100)
        with patch("engine.fetcher_screen._fetch_once", side_effect=TimeoutError) as fetch, \
                patch("engine.fetcher_screen._das_recover") as recover:
            with self.assertRaisesRegex(ValueError, "지연"):
                screen(body)
            fetch.assert_called_once_with(url, "GET", None, timeout=5)
            recover.assert_not_called()
        with patch("engine.fetcher_screen._fetch_once", return_value=(
                "<h1>지출</h1><a href='/report.xlsx'>엑셀</a>", url, "text/html", False)) as fetch:
            result = screen({**body, "phase":"query", "fields":{"year":"2025"}})
            fetch.assert_called_once_with(url+"?year=2025", "GET", None, timeout=5)
            self.assertTrue(result["downloads"][0]["workbook"])

    def test_guest_preview_public_only(self):
        with (
            patch.dict(os.environ, {"PROGRAMFILES": "C:/Apps"}),
            patch("pathlib.Path.is_file", return_value=True),
            patch("socket.getaddrinfo") as resolve,
            patch("subprocess.Popen") as chrome,
        ):
            resolve.return_value = [(None, None, None, None, ("127.0.0.1", 443))]
            with self.assertRaises(ValueError):
                preview_chrome("https://example.org/")
            chrome.assert_not_called()
            resolve.return_value = [(None, None, None, None, ("8.8.8.8", 443))]
            preview_chrome("https://example.org/")
            self.assertEqual(
                chrome.call_args.args[0][1:],
                ["--guest", "--new-window", "https://example.org/"],
            )
