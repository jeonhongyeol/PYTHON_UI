import os
import sys
import tempfile
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))


@unittest.skipUnless(os.getenv("TEST_CHROME") == "1", "Chrome integration")
class GoogleChatTests(unittest.TestCase):
    def test_google_submit_without_dialog(self):
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait
        from server import Handler, Workspace
        from engine.google_search import handle

        calls = []

        def local(action, body):
            calls.append(action)
            if action == "google-preview":
                return handle(action, body)
            return {"text": "검색 응답 확인", "answer_mode": "search"}

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("engine.google_search.handle", local),
        ):
            root = Path(folder) / "proj"
            root.mkdir()
            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                server.workspace = Workspace(root, Path(folder) / "state")
                Thread(target=server.serve_forever, daemon=True).start()
                self.addCleanup(server.shutdown)
                options = webdriver.ChromeOptions()
                options.add_argument("--headless=new")
                with webdriver.Chrome(options=options) as browser:
                    browser.get(f"http://127.0.0.1:{server.server_port}/")
                    wait = WebDriverWait(browser, 7)
                    wait.until(
                        lambda d: d.find_elements(
                            "css selector", "#interpreterPick option"
                        )
                    )
                    browser.execute_script("""
                        const provider=document.getElementById('chatProvider');
                        provider.value='google';
                        provider.dispatchEvent(new Event('change'));
                        document.getElementById('prompt').value='HTTP 500 오류 원인은?';
                        document.getElementById('chatSend').click();
                    """)
                    wait.until(
                        lambda d: (
                            "검색 응답 확인"
                            in d.find_element("id", "thread").get_attribute(
                                "textContent"
                            )
                        )
                    )
                    self.assertFalse(
                        browser.find_elements("css selector", "dialog[open]")
                    )
                    self.assertEqual(calls, ["google-preview", "google-answer"])
