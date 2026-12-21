import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from engine.google_ai_browser import ask, check_page
from engine.google_search import CodeMasker


class BrowserSearchTests(unittest.TestCase):
    def test_short_names(self):
        masker = CodeMasker()
        q = 'ASDF를 확인해줘 {"statusCode":500,"message":"Internal Server Error","bank":"내부기관"}'
        text = masker.question(q)
        self.assertRegex(text, r"^ZX[A-Z]{4}를")
        self.assertNotIn("내부기관", text)
        self.assertIn("Internal Server Error", text)
        self.assertIn("500", text)
        self.assertEqual(masker.restore(text), q)
        self.assertEqual(masker.question(q), text)
        self.assertNotEqual(CodeMasker().question(q), text)

    def test_challenge_stops_before_input(self):
        d = Mock(current_url="https://www.google.com/sorry/")
        d.execute_script.return_value = "비정상적인 트래픽"
        with self.assertRaisesRegex(ValueError, "자동 요청"):
            ask(d, "예시")
        d.find_elements.assert_not_called()
        d.get.assert_called_once()

    def test_unavailable(self):
        d = Mock(current_url="https://www.google.com/search?udm=50")
        d.execute_script.return_value = (
            "현재 기기 또는 계정에서 AI 모드를 사용할 수 없습니다."
        )
        with self.assertRaisesRegex(ValueError, "기기 또는 계정"):
            check_page(d)

    @unittest.skipUnless(os.getenv("TEST_CHROME") == "1", "Chrome integration")
    def test_ai_tab_multiline_and_code(self):
        from selenium import webdriver

        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        with webdriver.Chrome(options=options) as driver:

            class Fixture:
                def get(self, url):
                    driver.get("about:blank")
                    driver.execute_script(
                        "document.body.innerHTML=arguments[0]",
                        """<textarea name="q" onkeydown="if(event.key==='Enter'&&!event.shiftKey)this.value='unexpected'"></textarea>
                    <button onclick="document.querySelector('code').textContent=document.querySelector('textarea').value;this.disabled=true">AI 모드</button>
                    <div data-answer-container>답변<pre><code></code></pre></div>""",
                    )

                @property
                def current_url(self):
                    return "https://www.google.com/" + driver.execute_script(
                        "return document.body.dataset.mode || ''"
                    )

                def __getattr__(self, name):
                    return getattr(driver, name)

            masker = CodeMasker()
            code = masker.mask("ASDF = 123\nprint(ASDF)")
            result = masker.restore(ask(Fixture(), code, 10))
            self.assertIn("```python", result)
            self.assertIn("ASDF", result)
            self.assertIn("123", result)

    @unittest.skipUnless(os.getenv("TEST_CHROME") == "1", "Chrome integration")
    def test_browser_flow(self):
        from selenium import webdriver
        from engine.google_ai_browser import flow_answer

        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        with webdriver.Chrome(options=options) as driver:
            driver.get("about:blank")

            class Local:
                current_url = "https://www.google.com/"
                execute_script = driver.execute_script

                def execute_async_script(self, script, query):
                    return driver.execute_async_script(
                        """
                    const location = new URL('https://www.google.com/');
                    const fetch=async url=>{
                      if(url.searchParams.get('q')!=='테스트 & +?'||url.searchParams.get('srtst')!=='fixture') throw Error();
                      return {ok:true,text:async()=>JSON.stringify({answer:'검색 성공'})};
                    };
                    """
                        + script,
                        query,
                    )

            for origin, value, expected in [
                ("https://www.google.com", "", ""),
                ("https://example.org", "fixture", ""),
                ("https://www.google.com", "fixture", "검색 성공"),
            ]:
                driver.execute_script(
                    "document.body.innerHTML=arguments[0]",
                    f'<form action="{origin}/saync/flowr"><input name=srtst value="{value}"></form>',
                )
                self.assertEqual(flow_answer(Local(), "테스트 & +?"), expected or None)

    def test_visible_search_preserves_error_when_window_closed(self):
        from unittest.mock import patch
        from engine import google_ai_browser as browser

        with (
            patch.dict(os.environ, {"DISPLAY": ":1"}),
            patch("selenium.webdriver.Chrome") as chrome,
            patch.object(browser, "ask", side_effect=ValueError("AI 모드 미지원")),
            patch.object(browser, "progress") as stage,
            patch.object(browser.time, "sleep") as sleep,
        ):
            driver = chrome.return_value.__enter__.return_value
            driver.window_handles = ["tab"]
            sleep.side_effect = lambda _: setattr(driver, "window_handles", [])
            with self.assertRaisesRegex(ValueError, "AI 모드 미지원"):
                browser.search("예시")
            options = chrome.call_args.kwargs["options"]
            self.assertFalse(any("--headless" in arg for arg in options.arguments))
            self.assertIn("enable-automation", options.experimental_options["excludeSwitches"])
            stage.assert_called_with("inspect")
            sleep.assert_called_once()

    def test_windows_always_opens_visible_chrome(self):
        from unittest.mock import Mock, patch
        from engine import google_ai_browser as browser

        process = Mock()
        process.poll.return_value = None
        with (
            patch.object(browser.sys, "platform", "win32"),
            patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": "", "LOCALAPPDATA": "/tmp"}),
            patch.object(browser, "chrome_executable", return_value=r"C:\Chrome\chrome.exe"),
            patch.object(browser, "open_debug_port", return_value=9333),
            patch.object(browser, "wait_debug_port"),
            patch("subprocess.Popen", return_value=process) as launch,
            patch("selenium.webdriver.Chrome") as chrome,
            patch.object(browser, "ask", return_value="답변"),
        ):
            self.assertEqual(browser.search("예시")["overview"], "답변")
            command = launch.call_args.args[0]
            self.assertEqual(command[0], r"C:\Chrome\chrome.exe")
            self.assertFalse(any("--headless" in arg for arg in command))
            self.assertFalse(any("enable-automation" in arg for arg in command))
            self.assertIn("--remote-debugging-address=127.0.0.1", command)
            options = chrome.call_args.kwargs["options"]
            self.assertEqual(
                options.experimental_options["debuggerAddress"], "127.0.0.1:9333"
            )
            process.terminate.assert_called()
