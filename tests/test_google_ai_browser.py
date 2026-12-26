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
        d.get.assert_not_called()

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
            fixture = Fixture()
            fixture.get("about:blank")
            result = masker.restore(ask(fixture, code, 10))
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

        common = Mock()
        common.__enter__ = Mock(return_value=common)
        common.__exit__ = Mock(return_value=False)
        common.driver.window_handles = ["tab"]
        with (
            patch.dict(os.environ, {"DISPLAY": ":1"}),
            patch("das_common.das_common", return_value=common) as opened,
            patch.object(browser, "ask", side_effect=ValueError("AI 모드 미지원")),
            patch.object(browser, "progress") as stage,
            patch.object(browser.time, "sleep") as sleep,
        ):
            sleep.side_effect = lambda _: setattr(common.driver, "window_handles", [])
            with self.assertRaisesRegex(ValueError, "AI 모드 미지원"):
                browser.search("예시")
            self.assertFalse(opened.call_args.kwargs["headless"])
            self.assertTrue(opened.call_args.kwargs["site_compat_chrome"])
            stage.assert_called_with("inspect")
            sleep.assert_called_once()
            common.__exit__.assert_called()

    def test_windows_always_opens_visible_chrome(self):
        from unittest.mock import Mock, patch
        from engine import google_ai_browser as browser

        common = Mock()
        common.__enter__ = Mock(return_value=common)
        common.__exit__ = Mock(return_value=False)
        with (
            patch.object(browser.sys, "platform", "win32"),
            patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}),
            patch("das_common.das_common", return_value=common) as opened,
            patch.object(browser, "ask", return_value="답변"),
        ):
            self.assertEqual(browser.search("예시")["overview"], "답변")
            self.assertEqual(opened.call_args.args[0], "https://www.google.com/?hl=ko")
            self.assertFalse(opened.call_args.kwargs["headless"])
            self.assertTrue(opened.call_args.kwargs["site_compat_chrome"])
            self.assertEqual(os.environ.get("DAS_CHROME_SHARED_PROFILE"), "1")
            self.assertTrue(os.environ.get("DAS_CHROME_PROFILE_ROOT", "").endswith("google-search"))
            common.__exit__.assert_called()

    def test_user_can_clear_challenge_and_search_continues(self):
        from engine import google_ai_browser as browser

        driver = Mock(current_url="https://www.google.com/sorry/")
        driver.window_handles = ["tab"]
        driver.execute_script.return_value = "비정상적인 트래픽"

        def cleared(_):
            driver.current_url = "https://www.google.com/"
            driver.execute_script.return_value = "Google 검색"

        browser._wait_for_user = True
        try:
            with unittest.mock.patch.object(browser.time, "sleep", side_effect=cleared):
                browser.check_page(driver)
        finally:
            browser._wait_for_user = False
