import os
import sys
import tempfile
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))
from server import Handler, Workspace


@unittest.skipUnless(os.getenv("TEST_CHROME") == "1", "Chrome 통합 검사")
class BrowserTests(unittest.TestCase):
    def test_nocode_fetcher_clicks_download_and_generate_runnable_python(self):
        import ast
        import csv
        import io
        import types
        from contextlib import chdir
        from unittest.mock import patch

        from selenium import webdriver
        from selenium.webdriver.support.ui import Select, WebDriverWait
        from engine.fetcher_screen import screen

        page = """
        <title>Prices</title>
        <main><a href="/spending?group=1">분야별 지출</a><a href="/rates">금리 추이</a><a href="/guide">기관 안내</a></main>
        <form action="/prices">
          <label>Bank<select name="bank"><option value="01">Bank 1</option>
          <option value="02">Bank 2</option></select></label>
          <label>Series<select name="series"><option value="A">Oil</option>
          <option value="B">Gas</option></select></label>
        </form>
        <a href="/monthly.csv?series=A">Monthly CSV</a>
        <a href="/daily.csv?series=A">Daily CSV</a>
        <table id="prices"><tr><th>Price</th></tr><tr><td>1</td></tr></table>
        """
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "source").mkdir()
        downloads = base / "downloads"
        downloads.mkdir()
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        server.workspace = Workspace(base / "source", base / "state", base / "out")
        original = Workspace._handle

        def fixture(workspace, action, body):
            if action == "nocode-fetcher" and body.get("phase") == "open":
                self.assertTrue(body.get("show_chrome"))
                if body["url"].endswith("/spending?group=1"):
                    self.assertTrue(body["quick_menu"])
                    return screen({**body, "html":'<h3>12대 분야 연도별</h3><a href="/annual.xlsx">엑셀 다운로드</a>'
                                   '<h3>분야별 세출예산</h3><a href="/budget.xlsx">엑셀 다운로드</a>'
                                   "<table><tr><th>분야</th><th>지출</th></tr><tr><td>교육</td><td>125</td></tr></table>"})
                if body["url"].endswith("/offline"):
                    with patch.dict(os.environ, {"PYNOTE_FETCHER_ONLINE":"0"}):
                        return original(workspace, action, body)
                if body["url"].endswith("/blocked"):
                    raise ValueError("웹 방화벽 차단")
                return screen({**body, "html": page})
            if action == "nocode-fetcher" and body.get("phase") == "inspect_query":
                if "/spending" not in body["url"]:
                    raise ValueError("조회 자료 없음")
                result = screen({"phase": "open", "url": body["url"], "html": "<h2>지출</h2>"})
                year = body.get("report_choices", {}).get("year:yr", "2026")
                if body.get("verify"):
                    return {"probes":2,"verified_rows":[{"params":{"year":y},"year":y}
                                                        for y in ["2026","2025"]]}
                result.update(probe_available=True, capture=True, query_clicked=True, downloads=[{"workbook":True, "label":"지출 엑셀", "url":"https://agency.example/budget.xlsx"}], report_controls=[
                    {"label":"회계연도", "key":"year:yr", "selected":year,
                     "options":[{"label":y,"token":y} for y in ["2026","2025"]]},
                    {"label":"구분", "key":"radio:scope", "selected":body.get("report_choices", {}).get("radio:scope","16"),
                     "options":[{"label":y+"대 분야","token":y} for y in ["16","12"]]}],
                    api={"url": "https://agency.example/amounts", "year_fields":{year:["params.year"]},
                              "method": "POST", "media":"application/json", "params": {"year": year}, "columns": ["분야", "금액"], "preview":[["교육", "125"],["산업", "80"]]})
                return result
            if action == "nocode-fetcher" and body.get("phase") == "query":
                updated = page.replace('value="02"', 'value="02" selected')
                updated = updated.replace('value="B">Gas', 'value="C">Fixed loan')
                updated = updated.replace("?series=A", "?bank=02&amp;series=A")
                return screen({"phase": "open", "url": body["url"], "html": updated})
            return original(workspace, action, body)

        self.enterContext(patch.object(Workspace, "_handle", fixture))
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,1050")
        browser = self.enterContext(webdriver.Chrome(options=opts))
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        wait = WebDriverWait(browser, 10)

        def find(selector):
            return browser.find_element("css selector", selector)

        main = browser.current_window_handle
        find("#fetcherOpen").click()
        wait.until(lambda _: len(browser.window_handles)==2)
        browser.switch_to.window(next(h for h in browser.window_handles if h != main))
        browser.set_window_size(620, 480)
        self.assertTrue(find("#fetcherGrip").is_displayed())
        width = find("#fetcherDialog").size["width"]
        find("#fetcherExpand").click()
        wait.until(lambda _: find("#fetcherDialog").size["width"] > width)
        self.assertEqual(find("#fetcherExpand").text, "원래 크기")
        find("#fetcherExpand").click()
        wait.until(lambda _: find("#fetcherDialog").size["width"] == width)
        self.assertEqual(find("#fetcherExpand").text, "전체 화면")
        from selenium.webdriver.common.action_chains import ActionChains
        ActionChains(browser).drag_and_drop_by_offset(find("#fetcherGrip"), -65, -35).perform()
        wait.until(lambda _: find("#fetcherDialog").size["width"] < width)
        browser.set_window_size(1280, 900)
        self.assertFalse(find("#fetcherExtractBtn").is_enabled())
        from selenium.webdriver.common.keys import Keys
        find("#fetcherCustoms summary").click()
        find("#fetcherOut").clear()
        find("#fetcherOut").send_keys("customs_csv")
        find("#fetcherCustomsMake").click()
        wait.until(lambda _: "실행 시 결정" in find("#fetcherLint").text)
        code = find("#fetcherCode").text
        ast.parse(code)
        for expected in ("customs_csv", "expTmpr", "impTmpr", "START_YEAR = 2000", "END_YEAR = None", "SAMPLE = False"):
            self.assertIn(expected, code)
        self.assertNotIn("결정건", find("#fetcherLint").text)
        find("#fetcherPrev").click()
        Select(find("#fetcherCustomsTrade")).select_by_value("import")
        Select(find("#fetcherCustomsStart")).select_by_value("2020")
        Select(find("#fetcherCustomsEnd")).select_by_value("2019")
        find("#fetcherCustomsMake").click()
        self.assertIn("끝 연도", find("#fetcherStatus").text)
        Select(find("#fetcherCustomsEnd")).select_by_value("2021")
        find("#fetcherCustomsMake").click()
        wait.until(lambda _: "END_YEAR = 2021" in find("#fetcherCode").text)
        self.assertIn("START_YEAR = 2020", find("#fetcherCode").text)
        self.assertNotIn("expTmpr", find("#fetcherCode").text)
        find("#fetcherPrev").click()
        find("#fetcherCustoms summary").click()
        find("#fetcherUrl").send_keys("tradedata.go.kr/cts/index.do")
        wait.until(lambda _: find("#fetcherCustomsSample").is_displayed())
        find("#fetcherCustomsSample").click()
        self.assertFalse(find("#fetcherCustomsRange").is_displayed())
        find("#fetcherCustomsMake").click()
        wait.until(lambda _: "SAMPLE = True" in find("#fetcherCode").text)
        self.assertEqual(find("#fetcherSideCalls").text, "1건")
        self.assertIn("서울특별시", find("#fetcherCode").text)
        self.assertNotIn("impTmpr", find("#fetcherCode").text)
        find("#fetcherNext").click()
        wait.until(lambda _: "저장 코드 완성" in find("#fetcherStatus").text)
        find("#fetcherPrev").click()
        find("#fetcherOut").clear()
        find("#fetcherOut").send_keys("../crawled")
        find("#fetcherUrl").send_keys(Keys.CONTROL, "a", Keys.NULL, Keys.BACKSPACE)
        self.assertFalse(find("#fetcherCustoms").get_property("open"))
        find("#fetcherGoBtn").click()
        self.assertIn("공개 웹 주소",find("#fetcherUrlStatus").text)
        find("#fetcherUrl").send_keys("agency.example/offline", Keys.ENTER)
        wait.until(lambda _: "공개 URL 조회 OFF" in find("#fetcherUrlStatus").text)
        self.assertEqual(find("#fetcherUrl").get_attribute("value"),"https://agency.example/offline")
        find("#fetcherUrl").clear()
        find("#fetcherUrl").send_keys("https://agency.example/blocked")
        find("#fetcherGoBtn").click()
        wait.until(lambda _: find("#fetcherFallback").get_property("open"))
        self.assertIn("방화벽", find("#fetcherFailure").text)
        find("#fetcherFallback details summary").click()
        for button, endpoint in (("Deposit", "depositProductsSearch"), ("Credit", "creditLoanProductsSearch")):
            find("#fetcher" + button).click()
            wait.until(lambda _: endpoint in find("#fetcherCode").text)
            self.assertIn("FINLIFE_API_KEY", find("#fetcherCode").text)
            find('#fetcherSteps button[data-step="1"]').click()
        sample = base / "rates.csv"
        sample.write_text("bank,rate\nSample,3.25\n", encoding="utf-8")
        find("#fetcherFile").send_keys(str(sample))
        wait.until(lambda _: find('#fetcherMain section[data-step="2"]').is_displayed())
        self.assertIn("csv", find("#fetcherMode").text.lower())
        find('#fetcherSteps button[data-step="1"]').click()
        find("#fetcherUrl").clear()
        find("#fetcherUrl").send_keys("https://agency.example/prices")
        find("#fetcherGoBtn").click()
        wait.until(lambda _: find("#fetcherExtractBtn").is_enabled())
        find("#fetcherScreen details summary").click()
        find('#fetcherScreen input[type="search"]').send_keys("금리")
        visible = [button.text for button in browser.find_elements("css selector", ".fetcherMenus button")
                   if button.is_displayed()]
        self.assertEqual(visible, ["금리 추이"])
        search = find('#fetcherScreen input[type="search"]')
        search.clear()
        search.send_keys("분야별지출")
        find(".fetcherMenus button:not([hidden])").click()
        wait.until(lambda _: "분야별 지출" in find("#fetcherMenuResult").text)
        self.assertIn("표 1개", find("#fetcherMenuResult").text)
        self.assertIn("125", find("#fetcherScreen").text)
        self.assertIn("상세 조회", find("#fetcherDeepMenu").text)
        wait.until(lambda _: "금액" in find("#fetcherQuickData").text)
        find('#fetcherQuickData input[type=radio][value="12"]').click()
        Select(find("#fetcherQuickData select")).select_by_value("2025")
        self.assertFalse(browser.find_elements("css selector", "#fetcherQuickMake"))
        find("#fetcherReportSearch").click()
        wait.until(lambda _: "params.year = 2025" in find("#fetcherQuickData").get_property("textContent"))
        self.assertEqual(find("#fetcherFiscalField").get_attribute("value"), "params.year")
        self.assertTrue(find('#fetcherQuickData input[value="12"]').is_selected())
        self.assertIn("지출 엑셀", find("#fetcherQuickExcel").text)
        self.assertIn("모두 받기",find("#fetcherQuickData").text)
        self.assertEqual(find('#fetcherFormats [data-format="json"]').get_attribute("aria-pressed"), "true")
        Select(find("#fetcherSourceMode")).select_by_value("html")
        self.assertFalse(find("#fetcherQuickMake").is_displayed())
        Select(find("#fetcherSourceMode")).select_by_value("auto")
        self.assertIn("산업", find(".reportPreview").text)
        self.assertIn("2건", find("#fetcherEstimate").text)
        find('#fetcherFormats [data-format="json"]').click()
        self.assertTrue(find("#fetcherSplit").get_property("disabled"))
        find('#fetcherFormats [data-format="csv"]').click()
        self.assertTrue(find("#fetcherQuickMake").is_enabled())
        find("#fetcherExtractBtn").click()
        wait.until(lambda _: "/amounts" in find("#fetcherCode").text)
        self.assertIn("실제 조회 2회",find("#fetcherLint").text)
        self.assertIn("2025", find("#fetcherCode").text)
        self.assertIn("2026", find("#fetcherCode").text)
        self.assertIn("POST", find("#fetcherCode").text)
        find('#fetcherSteps button[data-step="2"]').click()
        self.assertIn("POST https://agency.example/amounts", find("#fetcherMode").text)
        find('#fetcherSteps button[data-step="3"]').click()
        self.assertIn("2026, 2025", find("#fetcherLoopList").text)
        find('#fetcherSteps button[data-step="5"]').click()
        self.assertNotIn("annual.xlsx", find("#fetcherCode").text)
        find('#fetcherSteps button[data-step="1"]').click()
        quick = find('[data-quick-excel="workbook"]')
        self.assertFalse(quick.is_enabled())
        find("#fetcherQuickExcel button").click()
        self.assertIn("2개", quick.text)
        quick.click()
        wait.until(lambda _: "/annual.xlsx" in find("#fetcherCode").text)
        self.assertIn("/spending",find("#fetcherCode").text)
        self.assertIn("/annual.xlsx", find("#fetcherCode").text)
        self.assertIn("/budget.xlsx", find("#fetcherCode").text)
        self.assertNotIn("daily.csv",find("#fetcherCode").text)
        find('#fetcherSteps button[data-step="1"]').click()
        self.assertEqual(find("#fetcherUrl").get_attribute("value"),"https://agency.example/spending?group=1")
        find("#fetcherUrl").clear()
        find("#fetcherUrl").send_keys("https://agency.example/prices", Keys.ENTER)
        wait.until(lambda _: find('[data-name="bank"]').is_displayed())
        Select(find('[data-name="bank"]')).select_by_value("02")
        find("#fetcherQueryBtn").click()
        wait.until(lambda b: b.find_elements("css selector", '[data-name="series"] option[value="C"]'))
        self.assertFalse(browser.find_elements("css selector", '[data-name="series"] option[value="B"]'))
        Select(find('[data-name="series"]')).select_by_value("C")
        self.assertEqual(find("#fetcherAllItems").text, "선택 항목만")
        Select(find("#fetcherDownloadChoice")).select_by_index(1)
        find("#fetcherExtractBtn").click()
        wait.until(lambda _: find("#fetcherDownload").is_displayed())
        browser.execute_cdp_cmd("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(downloads)})
        find("#fetcherDownload").click()
        self.assertEqual(find("#fetcherCodeTitle").text, "입수.py")
        path = downloads / "입수.py"
        wait.until(lambda _: path.exists())
        code = path.read_text(encoding="utf-8")
        self.assertEqual([node.name for node in ast.parse(code).body if isinstance(node, ast.FunctionDef)],
                         ["process"])
        work = base / "work"
        work.mkdir()
        response = types.SimpleNamespace(content=b"Date,Price\n2025-01-02,1.250\n",
                                         status_code=200, raise_for_status=lambda: None)
        with chdir(work), patch("requests.request", return_value=response) as request:
            exec(code, {"__name__": "__main__"})
        request.assert_called_once()
        self.assertEqual(request.call_args.args, ("GET", "https://agency.example/daily.csv"))
        self.assertEqual(request.call_args.kwargs["params"], {"bank": "02", "series": "C"})
        output, = (base / "crawled").glob("*.csv")
        records = list(csv.DictReader(io.StringIO(output.read_text(encoding="utf-8-sig"))))
        self.assertEqual(records, [{"Date": "2025-01-02", "Price": "1.250", "ITEM": "02"}])

        find('#fetcherSteps button[data-step="1"]').click()
        Select(find("#fetcherSourceMode")).select_by_value("selenium")
        find("#fetcherExtractBtn").click()
        wait.until(lambda _: "with das_common(" in find("#fetcherCode").text)
        self.assertNotIn("daily.csv", find("#fetcherCode").text)
        code = find("#fetcherCode").text
        browser.set_window_size(820, 650)
        self.assertLessEqual(find("#fetcherDialog").size["width"], 820)
        find("#fetcherClose").click()
        wait.until(lambda _: len(browser.window_handles)==1)
        browser.switch_to.window(main)
        find("#fetcherOpen").click()
        wait.until(lambda _: len(browser.window_handles)==2)
        browser.switch_to.window(next(h for h in browser.window_handles if h != main))
        self.assertEqual(code, find("#fetcherCode").text)

    def test_shared_reply_code(self):
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "source").mkdir()
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        server.workspace = Workspace(base / "source", base / "state", base / "out")
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,1050")
        browser = self.enterContext(webdriver.Chrome(options=opts))
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        wait = WebDriverWait(browser, 10)
        def find(selector):
            return browser.find_element("css selector", selector)
        wait.until(lambda _: find("#prompt").is_enabled())
        find("#prompt").send_keys('{"statusCode":500 , message : internal server error} 에러원인은?')
        find("#chatSend").click()
        wait.until(lambda _: "서버 내부 오류" in find("#thread").text)
        self.assertFalse(browser.find_elements("css selector", "#thread .bot .chatCode"))
        find("#agentNew").click()
        self.assertEqual(browser.execute_script("return formatChatProse('Change mode: replace')"), "변경 방식: 교체")
        self.assertEqual(browser.execute_script("return formatChatProse('`change mode`')"), "`change mode`")
        browser.execute_script(r"""
            setEditor("log.py","import requests\nrequests.get(url)\n",false);
            $("codeview").setSelectionRange(16,33);
            captureDraggedRows();
        """)
        find('#questionModes [data-scope="none"]').click()
        self.assertIn("원인 분석만", find("#questionScopeStatus").text)
        find("#prompt").send_keys("에러로그야 확인해줘")
        browser.execute_script(r"""$("pyLog").value='File "other.py", line 955\nrequests.exceptions.ReadTimeout: error';""")
        find("#chatSend").click()
        wait.until(lambda _: "응답 읽기 시간 초과" in find("#thread").text)
        self.assertIn("2행", find("#thread").text)
        self.assertFalse(browser.find_elements("css selector","#thread .mergeActions"))
        find("#agentNew").click()
        question = '<option value="01">서울</option> JSON으로 만들어줘'
        find("#prompt").send_keys(question)
        find("#composer .solid").click()
        wait.until(lambda _: browser.find_elements("css selector","#thread .htmlExtractor .chatCode pre"))
        source = find("#thread .htmlExtractor pre").get_property("textContent")
        self.assertIn("def extract(html)", source)
        find("#openStudio").click()
        find('nav [data-view="chat"]').click()
        find("#question").send_keys(question)
        find("#ask .send").click()
        wait.until(lambda _: browser.find_elements("css selector","#messages .htmlExtractor .chatCode pre"))
        self.assertFalse(find("#assistantWelcome").is_displayed())
        self.assertEqual(find("#messages .user pre").get_property("textContent"), question.split(" JSON")[0])
        self.assertIn("JSON으로 만들어줘",find("#messages .user .chatProse").text)
        self.assertEqual(find("#messages .htmlExtractor pre").get_property("textContent"), source)
        self.assertTrue(find("#messages .htmlExtractor .syntax-keyword"))
        self.assertIn("편집기로 보내기", find("#messages .htmlExtractor").text)
        self.assertIn("서울", find("#messages .bot .chatCode:last-child pre").text)
        answer = "예시입니다.\n```python\ndef run():\n    return '<img src=x>'\n```\n끝"
        browser.execute_script("""
            session.messages.push({role:'bot', text:arguments[0]});
            redraw();
        """, answer)
        panel = "#messages .bubble:last-child .chatCode"
        self.assertEqual(find(panel+" pre").get_property("textContent"),"def run():\n    return '<img src=x>'\n")
        self.assertFalse(browser.find_elements("css selector",panel+" img"))
        self.assertEqual(len(browser.find_elements("css selector",panel+" button")),2)
        self.assertEqual(browser.execute_script("return chatAnswer('import os').querySelector('pre').textContent"),"import os")

        mixed = "예시입니다.\nfrom pathlib import Path\nprint(Path.cwd())\n결과를 확인해 주세요."
        self.assertEqual(browser.execute_script("return chatAnswer(arguments[0]).querySelector('pre').textContent", mixed),
                         "from pathlib import Path\nprint(Path.cwd())\n")
        self.assertTrue(browser.execute_script("return chatAnswer('```py\\nprint(').querySelector('button:last-child').disabled"))

        find("#messages .htmlExtractor > button").click()
        self.assertEqual(find("#code").get_property("value"),source)

    def test_common_module_download(self):
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "project"
        root.mkdir()
        for name in ("a", "b", "c"):
            (root / name).mkdir()
            (root / name / "x.py").write_text("import requests\nrequests.get(url)", encoding="utf8")
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        server.workspace = Workspace(root, base / "state", base / "out")
        server.workspace.catalogue.scan(root)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1366,768")
        browser = self.enterContext(webdriver.Chrome(options=opts))
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        wait = WebDriverWait(browser, 10)

        browser.find_element("id", "openLearn").click()
        wait.until(lambda b: b.find_element("css selector", "#recipeList summary")).click()
        self.assertIn("requests.get", browser.find_element("id", "recipeList").text)
        self.assertFalse(browser.find_element("id", "recipesDownload").is_displayed())
        browser.find_element("id", "newProjectRecipes").click()
        wait.until(lambda b: b.find_element("id", "recipesDownload").is_enabled())
        browser.execute_cdp_cmd("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(base)})
        browser.find_element("id", "recipesDownload").click()
        path = base / "pynote_common.py"
        wait.until(lambda _: path.exists())
        self.assertIn("def get_response", path.read_text(encoding="utf8"))
        compile(path.read_bytes(), str(path), "exec")

    def test_question_while_browsing(self):
        from threading import Event
        from unittest.mock import patch

        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = base / "project"
        root.mkdir()
        for name in ("a", "b", "c"):
            (root / f"{name}.py").write_text(f"{name} = 1\n", encoding="utf8")
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        server.workspace = Workspace(root, base / "state", base / "out")
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1366,768")
        browser = self.enterContext(webdriver.Chrome(options=opts))
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        wait = WebDriverWait(browser, 10)

        def el(name):
            return browser.find_element("id", name)

        def go(name):
            wait.until(lambda _: browser.find_elements("css selector", f'#tree [data-path="{name}.py"]'))[0].click()
            wait.until(lambda _: el("tabName").get_attribute("title") == name + ".py")

        started, release = Event(), Event()
        original = server.workspace.handle
        requests = []

        def hold(action, body):
            if action != "ask":
                return original(action, body)
            requests.append(body)
            started.set()
            release.wait(12)
            return {"answer_mode": "ai", "text": "변경안", "target": "a.py",
                    "merge_changes": [{"old": "a = 2", "new": "a = 3"}],
                    "merge_spans": [{"start": 0, "end": 5, "old": "a = 2", "new": "a = 3"}],
                    "merge_auto_allowed": True}

        el("toggleTree").click()
        self.assertFalse(el("filetree").is_displayed())
        el("toggleTree").click()
        go("a")
        browser.execute_script("""
            editor.value='a = 2';editor.dispatchEvent(new Event('input'));
            editor.setSelectionRange(0,5);document.getElementById('autoMerge').checked=true;
        """)
        el("pinSource").click()
        go("b")
        el("prompt").send_keys("값을 3으로 수정해줘")
        with patch.object(server.workspace, "handle", side_effect=hold):
            try:
                el("chatSend").click()
                self.assertTrue(started.wait(4))
                self.assertEqual(requests[0]["focus"], "a.py")
                self.assertEqual(requests[0]["code"], "a = 2")
                self.assertEqual(requests[0]["source_scope"], "selection")
                go("c")
                el("codeview").send_keys("# draft")
                self.assertIn("a.py", el("goSource").text)
                self.assertIn("답변 중", el("goSource").text)
            finally:
                release.set()
            merge = wait.until(lambda _: browser.find_elements("css selector", ".mergeActions button"))[0]
            self.assertIn("# draft", el("codeview").get_attribute("value"))
            self.assertEqual(el("tabName").get_attribute("title"), "c.py")
            el("goSource").click()
            wait.until(lambda _: el("tabName").get_attribute("title") == "a.py")
            self.assertEqual(browser.execute_script("return [editor.selectionStart,editor.selectionEnd]"), [0, 5])
            go("c")
            merge.click()
            wait.until(lambda _: el("codeview").get_attribute("value") == "a = 3")
            go("c")
            self.assertIn("# draft", el("codeview").get_attribute("value"))
            self.assertEqual((root / "a.py").read_text(), "a = 1\n")
            self.assertEqual((root / "c.py").read_text(), "c = 1\n")

    def test_project_navigation(self):
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "source").mkdir()
        folder = base / "source/jobs"
        folder.mkdir()
        target = folder / "example.sql"
        target.write_text("SELECT 1;\nSELECT UNIQUE_TOKEN;", encoding="utf8")
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        server.workspace = Workspace(base / "source", base / "state", base / "out")
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,1050")
        browser = self.enterContext(webdriver.Chrome(options=opts))
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        wait = WebDriverWait(browser, 10)

        def el(name):
            return browser.find_element("id", name)

        el("searchAll").click()
        el("findInput").send_keys("unique_token\n")
        wait.until(lambda _: browser.find_elements("css selector","#findHits button"))[0].click()
        wait.until(lambda _: browser.find_elements("css selector","#tree .folder.active"))
        self.assertEqual(browser.execute_script("return editor.value.substring(editor.selectionStart,editor.selectionEnd)"),"UNIQUE_TOKEN")
        self.assertEqual(el("folderPath").text, "jobs")
        wait.until(lambda _: browser.find_elements("css selector", "#tree .folder.active[aria-expanded=true] + div .file.active"))
        target.write_text("SELECT 2;", encoding="utf8")
        el("folderSync").click()
        wait.until(lambda _: "외부 변경 반영" in el("treeStatus").text)
        self.assertEqual(el("codeview").get_attribute("value"), "SELECT 2;")
        target.unlink()
        el("folderSync").click()
        wait.until(lambda _: "삭제 반영 1개" in el("treeStatus").text)
        self.assertEqual(el("codeview").get_attribute("value"), "")
        self.assertFalse(browser.find_elements("css selector", "#tree .file, #tabs button, #findHits button"))

        target.write_text("SELECT 3;", encoding="utf8")
        el("treeSync").click()
        wait.until(lambda _: browser.find_elements("css selector", "#tree .file"))[0].click()
        wait.until(lambda _: "SELECT 3" in el("codeview").get_attribute("value"))
        el("codeview").send_keys("draft")
        target.unlink()
        el("folderSync").click()
        wait.until(lambda _: "미저장" in el("treeStatus").text)
        self.assertIn("draft", el("codeview").get_attribute("value"))
        self.assertFalse(browser.find_elements("css selector", "#tree .file"))

        large = folder / "large.py"
        large.write_text("# " + "x" * 98000 + "\nlast = 1\n", encoding="utf8")
        el("treeSync").click()
        wait.until(lambda b: b.find_elements("css selector", '#tree [data-path="jobs/large.py"]'))[0].click()
        wait.until(lambda _: el("openFull").is_displayed())
        self.assertTrue(el("codeview").get_property("readOnly"))
        el("openFull").click()
        wait.until(lambda _: not el("codeview").get_property("readOnly"))
        self.assertIn("last = 1", el("codeview").get_property("value"))

    def test_offline_workflow(self):
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait

        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "source").mkdir()
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        server.workspace = Workspace(base / "source", base / "state", base / "out")
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        opts = webdriver.ChromeOptions()
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,1050")
        browser = self.enterContext(webdriver.Chrome(options=opts))
        browser.get(f"http://127.0.0.1:{server.server_port}/")
        wait = WebDriverWait(browser, 10)

        def el(name):
            return browser.find_element("id", name)

        # Startup must allow chatting without opening a source file.
        wait.until(lambda _: browser.execute_script("return document.activeElement.id") == "prompt")
        self.assertTrue(el("prompt").is_enabled())
        self.assertTrue(el("legacy").get_attribute("hidden"))
        el("prompt").send_keys("새 채팅 입력 확인")
        el("agentNew").click()
        self.assertEqual(el("prompt").get_attribute("value"), "")
        self.assertEqual(browser.execute_script("return document.activeElement.id"), "prompt")

        # Auxiliary fields are hidden until requested; resize changes only layout.
        self.assertTrue(el("chatExtras").get_attribute("hidden"))
        el("chatExtrasToggle").click()
        self.assertFalse(el("chatExtras").get_attribute("hidden"))
        self.assertTrue(el("agencyFolderBox").is_displayed())
        browser.find_element("css selector", "#agencyFolderBox summary").click()
        el("agencyTag").send_keys("분류 테스트")
        el("chatExtrasToggle").click()
        self.assertTrue(el("chatExtras").get_attribute("hidden"))
        self.assertEqual(el("agencyTag").get_attribute("value"), "분류 테스트")
        self.assertEqual(el("chatSettingsToggle").get_attribute("aria-expanded"), "false")
        self.assertTrue(el("chatInputSettings").get_attribute("hidden"))
        from selenium.webdriver.common.keys import Keys
        divider = el("chatResize")
        before = el("composer").size["height"]
        divider.send_keys(Keys.ARROW_UP)
        self.assertGreater(el("composer").size["height"], before)
        divider.send_keys(Keys.END)
        large = el("composer").size["height"]
        divider.send_keys(Keys.HOME)
        self.assertLess(el("composer").size["height"], large)
        self.assertTrue(browser.execute_script("""
            const prompt=document.getElementById("prompt").getBoundingClientRect();
            const send=document.getElementById("chatSend").getBoundingClientRect();
            return prompt.height>=38 && send.bottom<=innerHeight+1;
        """))
        browser.execute_script("resetChatHeight()")
        el("chatSettingsToggle").click()
        self.assertFalse(el("chatInputSettings").get_attribute("hidden"))
        el("agentNew").click()

        # A selected-code reply can be merged without searching or copying code.
        original = "# 😀 한글\n\ndef first(df):\n    return df\n\ndef second(df):\n    return df\n"
        replacement = "    return df.drop_duplicates()"
        expected = original[:original.rindex("    return df")] + replacement + "\n"
        browser.execute_script("""
            const base=arguments[0], old="    return df", replacement=arguments[1];
            const start=base.lastIndexOf(old), end=start+old.length;
            setEditor("merge.py",base,false);
            document.getElementById("autoMerge").checked=false;
            const payload={source_scope:"selection",focus:"merge.py",editor_base:base,
                           code:old,selection:{from:start,to:end}};
            const data={target:"merge.py",merge_spans:[{start,end,old,new:replacement}]};
            agentMessages.push({role:"bot",ai:true,text:"부분 수정안",applied:false,
                                merge:checkedMerge(data,payload)});
            drawThread();
        """, original, replacement)
        self.assertEqual(el("codeview").get_attribute("value"), original)
        browser.find_element("css selector", "#thread .mergeActions button").click()
        self.assertEqual(el("codeview").get_attribute("value"), expected)
        self.assertIn("병합 완료", el("thread").text)
        browser.find_element("css selector", "#thread .mergeActions button").click()
        self.assertEqual(el("codeview").get_attribute("value"), original)
        browser.execute_script('document.getElementById("autoMerge").checked=true')
        el("agentNew").click()

        # Tab indents all selected lines instead of replacing the selection.
        original = "a = 1\nb = 2\nc = 3\n"
        browser.execute_script("""
            setEditor("indent.py",arguments[0],false);
            const view=document.getElementById("codeview");
            view.focus();view.setSelectionRange(0,12);
        """, original)
        el("codeview").send_keys(Keys.TAB)
        self.assertEqual(el("codeview").get_attribute("value"), "    a = 1\n    b = 2\nc = 3\n")
        el("codeview").send_keys(Keys.SHIFT, Keys.TAB)
        self.assertEqual(el("codeview").get_attribute("value"), original)
        # A numbered diff jumps to the exact original change line.
        browser.execute_script(r"""
            const panel=document.getElementById("editdiff");
            panel.replaceChildren(diffNode("--- 원본\n+++ 수정\n@@ -1,3 +1,4 @@\n a = 1\n-b = 2\n+b = 20\n+x = 30\n c = 3\n",
                {target:"indent.py",after:false,expected:editorText()}));
            panel.hidden=false;
        """)
        hunk = browser.find_element("css selector", "#editdiff .diffHunk")
        self.assertIn("원본 2행부터", hunk.text)
        self.assertIn("수정 2행부터", hunk.text)
        hunk.click()
        self.assertEqual(browser.execute_script('return document.getElementById("codeview").selectionStart'), 6)
        self.assertEqual(el("codeview").get_attribute("value"), original)

        # Syntax colors are visual only: preserve the native editable text,
        # Unicode/IME and selections, and never interpret source as HTML.
        code = ('import pandas as pd\n'
                'def collect(df):\n'
                '    # 한글 주석\n'
                '    return df.to_csv("<script>text</script>", index=False)\n')
        browser.execute_script('setEditor("colors.py", arguments[0], false)', code)
        self.assertEqual(el("codeview").get_attribute("value"), code)
        self.assertEqual(el("codeHighlight").get_attribute("textContent"), code)
        self.assertIn("Python", el("editorLanguage").text)
        for kind, value in (("keyword", "def"), ("function", "collect"),
                            ("comment", "# 한글 주석"), ("string", '"<script>text</script>"'),
                            ("constant", "False")):
            elements = browser.find_elements("css selector", "#codeHighlight .syntax-" + kind)
            self.assertIn(value, [item.get_attribute("textContent") for item in elements])
        self.assertFalse(browser.find_elements("css selector", "#codeHighlight script"))
        browser.execute_script(r"""
            const view=document.getElementById("codeview");
            view.setRangeText("# 추가 주석\n",view.value.length,view.value.length,"end");
            view.dispatchEvent(new Event("input"));
        """)
        self.assertEqual(el("codeHighlight").get_attribute("textContent"),
                         el("codeview").get_attribute("value"))
        self.assertIn("추가 주석", el("codeHighlight").get_attribute("textContent"))
        browser.execute_script("""
            const view=document.getElementById("codeview");
            view.dispatchEvent(new CompositionEvent("compositionstart"));
        """)
        self.assertTrue(el("codePaint").get_attribute("hidden"))
        browser.execute_script("""
            document.getElementById("codeview").dispatchEvent(new CompositionEvent("compositionend"));
        """)
        self.assertFalse(el("codePaint").get_attribute("hidden"))
        browser.execute_script('setEditor("data.json", arguments[0], false)', '{"name": "서울", "count": 1}')
        self.assertEqual(browser.find_element("css selector", "#codeHighlight .syntax-attribute").get_attribute("textContent"), '"name"')
        browser.execute_script('setEditor("notes.txt", "plain text", false)')
        self.assertTrue(el("codePaint").get_attribute("hidden"))

        # Local parser errors must be annotated without changing the source.
        broken = "# 😀 한글\nresult = print(1\n"
        browser.execute_script('setEditor("broken.py", arguments[0], false)', broken)
        wait.until(lambda _: "닫는 괄호" in el("editorDiagnostic").text)
        self.assertEqual(el("codeview").get_attribute("value"), broken)
        self.assertEqual(el("codeHighlight").get_attribute("textContent"), broken)
        self.assertEqual(browser.find_element("css selector", "#codeHighlight .syntax-error").text, "(")
        self.assertEqual(browser.find_element("css selector", "#linenos .errorLine").text, "2")
        el("editorDiagnostic").click()
        self.assertEqual(browser.execute_script("return document.activeElement.id"), "codeview")
        browser.execute_script(r"""
            const view=document.getElementById("codeview");
            view.value=view.value.replace("print(1\n","print(1)\n");
            view.dispatchEvent(new Event("input"));
        """)
        wait.until(lambda _: el("editorDiagnostic").text == "검사 통과 · 실행 미검증")
        self.assertFalse(browser.find_elements("css selector", "#codeHighlight .syntax-error"))

        browser.execute_script("""
            agentMessages.push({role:"bot",ai:true,text:"\x60\x60\x60python\\nprint(1",applied:false});
            drawThread();
        """)
        wait.until(lambda _: browser.find_elements("css selector", "#thread .incompleteCode .syntax-error"))
        self.assertFalse(browser.find_element("css selector", "#thread .incompleteCode button").is_enabled())
        el("agentNew").click()

        # Both code axes must scroll while keeping the input and line numbers visible.
        browser.set_window_size(1100, 650)
        browser.execute_script("""
            setEditor("scroll.py", Array.from({length:200}, (_,i) =>
                "# "+i+" x".repeat(300)).join("\\n"), false);
            document.getElementById("pyLogBox").open=true;
            document.getElementById("samples").open=true;
            document.getElementById("codeview").scrollTop=800;
            document.getElementById("codeview").scrollLeft=200;
        """)
        wait.until(lambda _: browser.execute_script("""
            const code=document.getElementById("codeview"), lines=document.getElementById("linenos");
            const transform=new DOMMatrix(getComputedStyle(document.getElementById("codeHighlight")).transform);
            return code.scrollTop>0 && code.scrollLeft>0 && Math.abs(code.scrollTop-lines.scrollTop)<2
                && Math.abs(transform.m41+code.scrollLeft)<2 && Math.abs(transform.m42+code.scrollTop)<2;
        """))
        self.assertTrue(browser.execute_script("""
            const prompt=document.getElementById("prompt").getBoundingClientRect();
            const send=document.querySelector("#composer .solid").getBoundingClientRect();
            return prompt.top>=0 && send.bottom<=innerHeight+1;
        """))
        el("agentNew").click()
        browser.execute_script('setEditor("", "", false)')
        browser.set_window_size(1400, 1050)

        from unittest.mock import patch

        from selenium.webdriver.support.ui import Select

        runtime = server.workspace.studio.phi
        # Pending feedback must appear before the server responds and disappear
        # on both a successful response and an error.
        from threading import Event

        for failed in (False, True):
            started, release = Event(), Event()

            def held_chat(*args, **kwargs):
                started.set()
                if not release.wait(15):
                    raise ValueError("테스트 대기 시간 초과")
                if failed:
                    raise ValueError("테스트 AI 오류")
                return {"text": "대기 표시 검증 답변", "answer_mode": "ai", "local": True}

            with patch.object(server.workspace.studio, "chat", side_effect=held_chat):
                try:
                    el("prompt").send_keys("대기 상태 확인")
                    el("chatSend").click()
                    self.assertTrue(started.wait(5))
                    wait.until(lambda _: el("chatWaiting").is_displayed())
                    self.assertIn("AI 답변 생성 중", el("chatWaiting").text)
                    self.assertFalse(el("chatSend").is_enabled())
                    self.assertTrue(el("teamProgress").is_displayed())
                    wait.until(lambda _: "경과 0초" not in el("chatWaiting").text)
                finally:
                    release.set()
                wait.until(lambda _: el("chatSend").is_enabled())
                self.assertFalse(browser.find_elements("id", "chatWaiting"))
                self.assertFalse(el("teamProgress").is_displayed())
                expected = "테스트 AI 오류" if failed else "대기 표시 검증 답변"
                wait.until(lambda _: expected in el("thread").text)
            el("agentNew").click()

        # The primary chat should call the model for ordinary questions and follow-ups.
        self.assertEqual(el("chatMode").get_attribute("value"), "ai")
        with (
            patch.object(runtime, "available", return_value=["phi4-mini"]),
            patch.object(runtime, "run", side_effect=[
                "일반 질문에 대한 모델 답변입니다.",
                "앞의 질문을 이어서 설명합니다.\n```python\nprint(1)\n```",
            ]) as run,
        ):
            el("prompt").send_keys("쿼리 파라미터가 무엇인가요?")
            browser.find_element("css selector", "#composer .solid").click()
            wait.until(lambda _: "일반 질문에 대한 모델 답변" in el("thread").text)
            self.assertNotIn("내장 문답", el("thread").text)
            el("prompt").send_keys("예시도 알려줘")
            browser.find_element("css selector", "#composer .solid").click()
            wait.until(lambda _: "앞의 질문을 이어서 설명" in el("thread").text)
            self.assertIn("쿼리 파라미터가 무엇인가요?", run.call_args.args[1])
            self.assertIn("print(1)", browser.find_element("css selector", "#thread .chatCode pre").text)
        el("agentNew").click()
        # Existing deterministic workbench behavior remains selectable.
        Select(el("chatMode")).select_by_value("tools")
        el("perfOpen").click()
        wait.until(lambda _: el("perfDialog").is_displayed())
        panel = browser.find_element("css selector", "#kvPanel summary")
        panel.click()
        wait.until(lambda _: "GGUF" in el("kvStatus").text and el("kvSave").is_enabled())
        self.assertEqual(el("kvType").get_property("value"), "q8_0")
        Select(el("kvFlash")).select_by_value("off")
        self.assertFalse(el("kvType").is_enabled())
        self.assertEqual(el("kvType").get_property("value"), "f16")
        el("kvSave").click()
        wait.until(lambda _: "저장 완료" in el("kvStatus").text)
        panel.click()
        # Global light form styles must not make dark-dialog text unreadable.
        for selector in ("#perfFields select", "#perfFields select option"):
            colors = browser.execute_script("""
                const style=getComputedStyle(document.querySelector(arguments[0]));
                return [style.backgroundColor, style.color];
            """, selector)
            self.assertEqual(colors, ["rgb(48, 52, 59)", "rgb(241, 243, 245)"])
        self.assertIn("dark", el("perfDialog").value_of_css_property("color-scheme"))
        Select(browser.find_element("name", "threads")).select_by_value("2")
        el("perfSave").click()
        wait.until(lambda _: runtime.threads == 2 and not el("perfDialog").is_displayed())
        el("perfOpen").click()
        wait.until(lambda _: el("perfDialog").is_displayed())
        self.assertEqual(browser.find_element("name", "threads").get_attribute("value"), "2")
        el("perfReset").click()
        el("perfSave").click()
        wait.until(lambda _: runtime.threads == 1 and not el("perfDialog").is_displayed())
        self.assertIsNone(el("prompt").get_dom_attribute("maxlength"))
        with (
            patch.object(runtime, "available", return_value=["phi4-mini"]),
            patch.object(server.workspace.studio, "answer", return_value={"text": "received"}) as answer,
        ):
            response = browser.execute_async_script("""
                const done=arguments[arguments.length-1];
                api("ask",{question:"가".repeat(1600000)+" 끝",auto_roles:true})
                  .then(x=>done(x.text)).catch(e=>done(e.message))
            """)
            self.assertEqual(response, "received")
            self.assertEqual(answer.call_args.args[0], "가" * 1600000 + " 끝")
        with (
            patch.object(runtime, "available", return_value=list(runtime.profiles)),
            patch.object(
                runtime, "run", side_effect=["조건", "설계", "def add(x): return x+1"]
            ),
        ):
            self.assertTrue(el("autoRoles").is_selected())
            el("prompt").send_keys("파이썬 덧셈 함수 작성")
            browser.find_element("css selector", "#composer .solid").click()
            wait.until(lambda _: "def add" in el("thread").text)
            self.assertIn("granite-4.2-3b", el("thread").text)
            self.assertIn("qwen3.5-9b", el("thread").text)
        el("journalOpen").click()
        wait.until(lambda _: "파이썬 덧셈" in el("journalResults").text)
        browser.find_element("css selector", "#journalResults summary").click()
        wait.until(lambda _: browser.find_elements("css selector", "#journalResults textarea"))
        browser.find_element("css selector", "#journalResults textarea").send_keys("검증 메모")
        browser.find_element("css selector", "#journalResults details button").click()
        wait.until(lambda _: "검증 메모" in el("journalResults").text)
        browser.find_element("css selector", "#journalResults button").click()
        self.assertTrue(el("journalPicked").is_displayed())
        el("journalPicked").click()
        self.assertFalse(el("journalPicked").is_displayed())
        source = base / "source" / "check.py"
        source.write_text("def f()\n    pass\n", encoding="utf8")
        browser.execute_script("openFile('check.py')")
        wait.until(lambda _: "def f()" in el("codeview").get_attribute("value"))
        if el("chatExtras").get_attribute("hidden"):
            el("chatExtrasToggle").click()
        browser.find_element("css selector", "#pyLogBox summary").click()
        log = base / "실행 결과.log"
        log.write_bytes("SyntaxError: expected ':' 한글".encode("cp949"))
        el("pyLogFile").send_keys(str(log))
        wait.until(lambda _: "한글" in el("pyLog").get_attribute("value"))
        el("fixLog").click()
        wait.until(lambda _: "편집기에 적용" in el("thread").text)
        browser.find_element("css selector", "#thread button.solid").click()
        self.assertIn("def f():", el("codeview").get_attribute("value"))
        self.assertNotIn("def f():", source.read_text())
        el("saveFile").click()
        wait.until(lambda _: "def f():" in source.read_text())
        from selenium.webdriver.common.keys import Keys
        view = el("codeview")
        view.send_keys(Keys.CONTROL, "a")
        view.send_keys(Keys.CONTROL, "/")
        self.assertTrue(view.get_attribute("value").startswith("# def"))
        el("showComments").click()
        wait.until(lambda _: "def f()" in el("commentList").text)
        el("commentClose").click()
        view.send_keys(Keys.CONTROL, "a")
        view.send_keys(Keys.CONTROL, "/")
        self.assertTrue(view.get_attribute("value").startswith("def f():"))
        view.send_keys(Keys.CONTROL, Keys.END)
        view.send_keys("\nrequests.ge")
        view.send_keys(Keys.CONTROL, Keys.SPACE)
        wait.until(lambda _: "get(url" in el("editorHints").text)
        view.send_keys(Keys.TAB)
        self.assertIn("requests.get(url, timeout=30)", view.get_attribute("value"))
        sample=base / "screen.txt"
        sample.write_bytes('<option value="001">서울</option>'.encode("cp949"))
        if el("chatExtras").get_attribute("hidden"):
            el("chatExtrasToggle").click()
        browser.find_element("css selector","#samples summary").click()
        el("sampleFile").send_keys(str(sample))
        wait.until(lambda _: "screen.txt" in el("sampleState").text)
        el("prompt").send_keys("JSON으로 만들어줘")
        browser.find_element("css selector","#composer .solid").click()
        wait.until(lambda _: "서울" in el("thread").text)
        self.assertIn('"001"',el("thread").text)
        sample.write_text('<a href="/local">서울</a>', encoding="utf8")
        el("sampleFile").send_keys(str(sample))
        wait.until(lambda _: "screen.txt" in el("sampleState").text)
        browser.find_element("css selector","#htmlExamples button:nth-child(2)").click()
        browser.find_element("css selector","#composer .solid").click()
        wait.until(lambda _: "/local" in el("thread").text)
        panels = browser.find_elements("css selector", "#thread .htmlExtractor")
        self.assertIn("def extract(html)", panels[-1].text)
        self.assertIn("Python 코드 복사", panels[-1].text)
        self.assertIn("extract_html.py 저장", panels[-1].text)
        browser.execute_script("""
            document.getElementById("nocodeOpen").click();
            const input=document.getElementById("nocodeHtml");
            input.value='<select><option value="01">서울</option></select>';
            input.dispatchEvent(new Event("input"));
        """)
        wait.until(lambda _: el("nocodeCopy").is_enabled())
        self.assertIn("서울", el("nocodeResults").text)
        self.assertFalse(el("nocodeAdvanced").get_property("open"))
        browser.execute_script("""
            const input=document.getElementById("nocodeHtml");
            input.value=JSON.stringify({items:[{name:"연필",price:1000}]});
            input.dispatchEvent(new Event("input"));
        """)
        wait.until(lambda _: el("nocodeCopy").is_enabled() and "연필" in el("nocodeResults").text)
        el("nocodeClose").click()
        el("openStudio").click()
        el("sampleBody").send_keys('[{"name":"pen","price":1000}]')
        browser.find_element("css selector", "#studioPlan .solid").click()
        wait.until(lambda _: "응답 표본용 파싱 코드" in el("previewStats").text)
        self.assertTrue(el("collectSave").is_enabled())
        self.assertEqual(el("req").get_property("value"), "")
        el("studioDemo").click()
        browser.find_element("css selector", "#studioPlan .solid").click()
        wait.until(lambda _: el("collectSave").is_enabled())
        self.assertIn("실행하지 않음", el("previewStats").text)
        self.assertIn("10000", el("previewStats").text)
        self.assertNotIn("openpyxl", el("studioCodePreview").text)
        self.assertNotIn("def export", el("studioCodePreview").text)
        el("req").clear()
        el("req").send_keys("https://example.org/items?ym=202301")
        el("studioAsk").clear()
        el("studioAsk").send_keys("2023년 12월부터 2024년 2월까지 월별 CSV 저장")
        browser.find_element("css selector", "#studioPlan .solid").click()
        wait.until(lambda _: "run_months" in el("studioCodePreview").text)
        self.assertIn("2023-12", el("previewStats").text)
        el("studioEdit").click()
        el("studioCode").send_keys("def f():\n    total = 2\n    return total")
        el("studioScan").click()
        wait.until(lambda _: el("studioSymbol").get_attribute("value"))
        el("changeTask").send_keys("변수 total -> amount")
        browser.find_element("css selector", "#studioPatch .solid").click()
        wait.until(lambda _: el("studioSave").is_enabled())
        self.assertIn("amount", el("studioDiff").text)
