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
