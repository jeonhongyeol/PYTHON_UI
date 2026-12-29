import os
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.fetcher_discovery import _candidate
from engine.fetcher_screen import screen

ROOT = "https://finance.example/"
RATES = "<table id='rates'><tr><th>월</th><th>금리</th></tr><tr><td>3월</td><td>4.2%</td></tr></table>"


class DiscoveryTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_manual_choice_collects_last_visible_selection(self):
        from playwright.sync_api import Page, sync_playwright
        from engine.fetcher_discovery import _observe
        import shutil

        html = b"""<select name="bank"><option>A</option><option>B</option></select>
        <button onclick="fetch('/rates?bank='+document.querySelector('select').value)">Show</button>"""
        def read(url,method,data,headers):
            if url == ROOT:
                return "text/html",html
            return "application/json",b'[{"rate":4}]'
        wait = Page.wait_for_timeout
        def interact(page, ms):
            if ms == 350 and page.locator("#pyNoteAccept").count():
                page.locator("select").select_option("B")
                page.get_by_text("Show",exact=True).click()
                page.locator("#pyNoteAccept").click()
            wait(page,ms)
        with sync_playwright() as pw, patch.object(Page,"wait_for_timeout",interact), patch(
                "engine.fetcher_discovery._read_public",side_effect=read):
            chrome = shutil.which("chromium") or shutil.which("google-chrome")
            browser = pw.chromium.launch(executable_path=chrome) if chrome else pw.chromium.launch(channel="msedge")
            try:
                view = _observe(browser,ROOT,{"interactive":True})
            finally:
                browser.close()
        self.assertEqual(view["api"]["params"],{"bank":"B"})
        self.assertTrue(view["interactive"])

    def test_preference_reuses_current_tokens_without_persisting_urls(self):
        from engine.fetcher_assist import preference
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            group = {"key":"select:region", "selected":"0:A",
                     "options":[{"token":"0:A","value":"A","label":"private label"}]}
            body = {"phase":"remember","controls":[group],"url":ROOT,"all":["select:region"]}
            preference(ROOT,path,body)
            blob = (path/"fetcher_choices.db").read_bytes()
            self.assertNotIn(b"private label",blob)
            self.assertNotIn(ROOT.encode(),blob)
            group["options"][0]["token"]="2:A"
            body["phase"]="recall"
            self.assertEqual(preference(ROOT,path,body)["choices"],{"select:region":"2:A"})
            group["options"][0]["label"]="changed"
            self.assertEqual(preference(ROOT,path,body),{})

    def test_duplicate_or_changed_query_refuses_bulk_generation(self):
        from engine.fetcher_assist import verify
        api = {"params":{"x":"same"},"url":ROOT}
        def page(token):
            return {"candidates":[api],"capture":True,"report_controls":[
                {"key":"select:g","multiple":False,"selected":token,
                 "options":[{"token":k,"label":k} for k in "AB"]}]}
        with self.assertRaisesRegex(ValueError,"중복"):
            verify(page("A"),{"api":api,"all":["select:g"]},lambda values:page("B"))

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_combination_probe_compares_year_and_replays_real_children(self):
        import requests
        html = """<select name="yr"><option>2026</option><option>2024</option></select>
        <select name="area" onchange="refresh(this.value)"><option>A</option><option>B</option></select>
        <select name="series"><option>X</option><option>Y</option></select>
        <button onclick="searchPage()">조회</button>
        <script>function refresh(v){
            document.querySelector('[name=series]').innerHTML=v==='B'?'<option>Z</option>':'<option>X</option><option>Y</option>';
        }
        function searchPage(){
            const [yr,area,series]=document.querySelectorAll('select');
            fetch('/stats/search',{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({year:yr.value,area:area.value,series:series.value})});
        }</script>"""
        def read(url,method,data,headers):
            if url == ROOT:
                return "text/html;charset=utf-8",html.encode()
            return "application/json",b'[{"amount":12}]'
        with patch("engine.fetcher_discovery._read_public",side_effect=read):
            view = screen({"phase":"inspect_query","url":ROOT})
            result = screen({"phase":"inspect_query","url":ROOT,"verify":{
                "api":view["api"],"field":"json.year","all":["select:area","select:series"]}})
        rows = result["verified_rows"]
        self.assertEqual({(r["item"],r["year"]) for r in rows},
                         {(k,y) for k in ("A-X","A-Y","B-Z") for y in ("2026","2024")})
        self.assertEqual(len(rows),6)
        for output in ("json","csv"):
            made = screen({"phase":"screen","screen":view,"output":output,"verified_rows":rows,
                           "job":"rates","save_path":"out","fiscal_field":"json.year"})
            def response(*args,**kwargs):
                r=requests.Response()
                r.status_code=200
                r._content=b'[{"amount":12}]'
                r._content_consumed=True
                return r
            with tempfile.TemporaryDirectory() as tmp,chdir(tmp),patch("requests.request",side_effect=response) as req:
                exec(made["code"],{"__name__":"__main__"})  # noqa: S102 - local fixture
                self.assertEqual([c.kwargs["json"] for c in req.call_args_list],[r["json"] for r in rows])
                self.assertEqual(len(list(Path("out").glob("*."+output))),6 if output=="json" else 1)

    def test_error_responses_are_not_measurements(self):
        for data in (b'[{"statusCode":500,"errorCode":45}]',
                     b'{"httpStatus":403,"data":[{"amount":5}]}',
                     b'[{"status_code":200,"totalCount":9}]'):
            self.assertIsNone(_candidate(ROOT, "GET", None, "application/json", data))
        blocked = b"Web firewall security policies<table><tr><th>time</th></tr><tr><td>2026</td></tr></table>"
        self.assertIsNone(_candidate(ROOT, "GET", None, "text/html", blocked))
        _, api = _candidate(ROOT, "GET", None, "text/plain", b'\xef\xbb\xbf[{"rate":1.25}]')
        self.assertEqual(api["media"], "application/json")

    def test_menu_spaces_and_download_query(self):
        pages = {ROOT: '<a href="/loan">대출 금리</a>',
                 ROOT+"loan": '<a href="/prices.csv?edition=3">CSV 다운로드</a>'}
        with patch("engine.fetcher_screen._fetch", side_effect=lambda u,*_: (pages[u],u,"text/html",False)):
            view = screen({"phase":"discover","url":ROOT,"topic":"대출금리"})
        self.assertEqual(view["trail"],["대출 금리"])
        self.assertTrue(view["downloads"])

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_initial_redirect_uses_new_base_and_stops_loops(self):
        from unittest.mock import MagicMock
        def reply(status, location="", html=b""):
            r = MagicMock()
            r.__enter__.return_value = r
            r.status_code = status
            r.headers = {"Location":location,"Content-Type":"text/html;charset=utf-8"}
            r.iter_content.return_value = [html]
            return r
        html = b"""<button onclick="fetch('rates?year=2024')">Search</button>"""
        with patch("requests.Session.request",side_effect=[
            reply(302,"/data/"),reply(200,html=html),reply(200,html=b'[{"price":2}]')]) as call:
            view = screen({"phase":"inspect_query","url":ROOT})
            self.assertEqual(view["api"]["url"],ROOT+"data/rates")
            self.assertEqual(call.call_count,3)
        for location in (ROOT,"http://127.0.0.1/private","https://other.example/data"):
            with patch("requests.Session.request",return_value=reply(302,location)) as call:
                with self.assertRaisesRegex(ValueError,"이동"):
                    screen({"phase":"inspect_query","url":ROOT})
                call.assert_called_once()

    def test_follow_menu_and_select_numeric_before_large_notice(self):
        menu = "".join(f'<a href="/{i}">통계 {i}</a>' for i in range(110))
        notice = (
            "<table><tr><th>공시기준</th><th>번호</th></tr>"
            + "<tr><td>대상</td><td>1</td></tr>" * 9
            + "</table>"
        )
        pages = {
            ROOT: "<button onclick=\"location.href='/stats'\">금융통계</button>",
            ROOT + "stats": menu + '<a href="/">금융통계</a><a href="/rates">대출금리</a>',
            ROOT + "rates": notice + RATES,
        }

        def fetch(url, *args):
            return pages[url], url, "text/html", False

        with patch("engine.fetcher_screen._fetch", side_effect=fetch) as calls:
            result = screen({"phase": "discover", "url": ROOT, "topic": "금융통계 > 대출금리"})
        self.assertEqual(calls.call_count, 3)
        self.assertEqual(result["trail"], ["금융통계", "대출금리"])
        self.assertEqual(result["tables"][0]["selector"], "#rates")
        code = screen({"phase": "screen", "screen": result, "selector": "#rates", "job": "rates"})["code"]
        self.assertIn("금융통계 메뉴를 누릅니다", code)
        self.assertIn("대출금리 메뉴를 누릅니다", code)
        self.assertEqual([t["category"] for t in result["tables"]], ["수치", "안내"])

    def test_refuse_internal_mutation_and_loop(self):
        html = """<button data-url="http://127.0.0.1/stats">통계</button>
                  <button data-url="/delete">통계</button>
                  <a href="/#top">통계</a><iframe src="https://other.example/rates"></iframe>"""
        with patch("engine.fetcher_screen._fetch", return_value=(html, ROOT, "text/html", False)) as calls:
            screen({"phase": "discover", "url": ROOT})
        calls.assert_called_once()

    def test_api_discards_non_numeric_and_keeps_json_post(self):
        self.assertIsNone(_candidate(ROOT, "GET", None, "application/json", b'{"status":200}'))
        _, api = _candidate(
            ROOT + "search", "POST", {"month": "05"}, "application/json", b'{"rows":[{"value":"3.14"}]}'
        )
        self.assertEqual(api["columns"], ["value"])
        for output in ("csv", "json"):
            view = screen({"phase": "open", "url": ROOT, "html": RATES})
            view.update(api=api, capture=True)
            code = screen({"phase": "screen", "screen": view, "output": output, "job": "rates"})["code"]
            self.assertIn("'month': '05'", code)
            self.assertIn("json=", code)

    def test_sensitive_post_rejected_and_analytics_ignored(self):
        with self.assertRaises(ValueError):
            _candidate(ROOT + "search", "POST", {"accessToken": "x"}, "application/json", b'[{"price":10}]')
        self.assertIsNone(_candidate(ROOT + "analytics", "GET", None, "application/json", b'[{"metric":1}]'))

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_change_only_fetch_ignores_initial_response(self):
        html = """<select name="fy" onchange="fetch('/prices?year='+this.value)">
        <option>2025</option><option>2022</option></select>
        <script>fetch('/prices?year=2025')</script>"""
        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            return "application/json", b'[{"price":3}]'
        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            view = screen({"phase":"inspect_query","url":ROOT,"report_choices":{"year:fy":"0:2022"}})
        self.assertFalse(view["query_clicked"])
        self.assertTrue(view["query_on_change"])
        self.assertEqual([a["params"] for a in view["candidates"]], [{"year":"2022"}])

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_network_failures_do_not_expose_query_or_blame_chrome(self):
        import requests
        with patch("requests.Session.request") as call:
            call.return_value.__enter__.return_value.status_code = 503
            with self.assertRaisesRegex(ValueError, "화면 열기 실패 · HTTP 503"):
                screen({"phase":"inspect_query", "url":ROOT})
        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html", b'''<button onclick="fetch('/prices')">Search</button>'''
            raise requests.Timeout("private_parameters")
        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            view = screen({"phase":"inspect_query","url":ROOT})
        self.assertIn("대기 시간",view["post_notice"])
        self.assertNotIn("private_parameters",str(view))

    def test_get_fragment_replays_numeric_table(self):
        import requests
        html = b'<table id="prices"><tr><th>price</th></tr><tr><td><b>12.50</b></td></tr></table>'
        _, api = _candidate(ROOT+"stats?item=A", "GET", None, "text/html", html)
        self.assertEqual(api["preview"], [["12.50"]])
        view = screen({"phase":"open", "url":ROOT, "html":RATES})
        view.update(api=api, capture=True)
        made = screen({"phase":"screen","screen":view,"job":"prices","save_path":"out"})
        response = requests.Response()
        response.status_code = 200
        response._content = html
        response.headers["Content-Type"] = "text/html"
        with tempfile.TemporaryDirectory() as temp, chdir(temp), patch("requests.request", return_value=response) as req:
            exec(made["code"], {"__name__":"__main__"})  # noqa: S102 - generated from a fixed local fixture
            self.assertEqual(req.call_args.kwargs["params"]["item"],"A")
            self.assertIn("12.50", Path("out/prices.csv").read_text())

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_repeated_form_values_and_fiscal_labels(self):
        html = """<select name="yr"><option value="2025">FY 2025</option>
        <option value="2023">회계연도 2023</option></select>
        <button onclick="report()">검색</button>
        <script>function report(){
          const body=new URLSearchParams();
          body.append('yr',document.querySelector('select').value);
          body.append('item','A'); body.append('item','B');
          fetch('/stats/list',{method:'POST',body});
        }</script>"""
        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            return "application/json", b'[{"price":5}]'
        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen({"phase":"inspect_query","url":ROOT,"report_choices":{"year:yr":"0:2023"}})
        self.assertEqual(result["api"]["params"], {"yr":"2023","item":["A","B"]})
        made = screen({"phase":"screen","screen":result,"job":"rates","fiscal_field":"params.yr"})
        self.assertEqual(made["fiscal_years"], ["2025","2023"])
        self.assertIn("['A', 'B']", made["code"])

    def test_api_generated_code_replays_conditions(self):
        import requests

        data = b'[{"price":3.25,"date":"2026-02"}]'
        view = screen({"phase": "open", "url": ROOT, "html": RATES})
        for output in ("csv", "json"):
            _, api = _candidate(ROOT + "search", "POST", {"month": "02"}, "application/json", data)
            view.update(api=api, capture=True)
            made = screen(
                {
                    "phase": "screen",
                    "screen": view,
                    "output": output,
                    "job": "rates",
                    "save_path": "out",
                    "products": ["unrelated"],
                    "fields": {"month": "11"},
                }
            )
            response = requests.Response()
            response.status_code = 200
            response._content = data
            response._content_consumed = True
            with (
                tempfile.TemporaryDirectory() as temp,
                chdir(temp),
                patch("requests.request", return_value=response) as req,
            ):
                exec(made["code"], {"__name__": "__main__"})  # noqa: S102
                req.assert_called_once()
                self.assertEqual(req.call_args.kwargs["json"], {"month": "02"})
                (path,) = Path("out").iterdir()
                self.assertIn(b"3.25", path.read_bytes())

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_click_and_capture_only_numeric_response_after_query(self):
        html = """<button onclick="document.querySelector('div').hidden=false">금리</button>
        <div hidden><select name="month"><option>01</option><option>05</option></select>
        <button onclick="query()">조회</button></div>
        <script>
        fetch('/initial');
        function query(){
          fetch('/irrelevant');
          fetch('/other?month=05');
          fetch('/search', {method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({month:document.querySelector('select').value})});
        }
        </script>"""

        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            if url.endswith("irrelevant"):
                return "application/json", b'{"status":200}'
            if "/other" in url:
                return "application/json", b'[{"rate":1}]'
            return "application/json", b'[{"value":3.14},{"value":3.2}]'

        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen(
                {"phase": "inspect_query", "url": ROOT, "topic": "", "fields": {"month": "05"}}
            )
        self.assertEqual(result["api"]["url"], ROOT + "search")
        self.assertEqual(result["api"]["json"], {"month": "05"})
        self.assertEqual(result["trail"], ["금리"])
        self.assertEqual(len(result["candidates"]), 2)

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_radio_year_post_and_json_priority(self):
        html = """<form role="search"><fieldset><legend>회계연도</legend>
        <label><input type="radio" name="yr" value="2026" checked>2026년</label>
        <label><input type="radio" name="yr" value="2025">2025년</label></fieldset>
        <button type="button" onclick="report()">검색</button></form>
        <script>function report(){
          for(const path of ['/stats/table','/stats/data']){
            fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({year:document.querySelector('input:checked').value})});
          }
        }</script>"""

        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            if url.endswith("table"):
                return "text/html", b"<table><tr><th>amount</th></tr><tr><td>123</td></tr></table>"
            return "application/json", b'[{"amount":100}]'

        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen({"phase":"inspect_query", "url":ROOT, "report_choices":{
                "year:radio:yr":"1:2025"}})
        self.assertTrue(result["report_controls"][0]["radio"])
        self.assertEqual(result["api"]["media"], "application/json")
        self.assertEqual(result["api"]["year_fields"], {"2025":["json.year"]})
        self.assertEqual(len(result["candidates"]), 2)

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_fiscal_year_and_report_selection_reach_post(self):
        html = """<select id="year"><option>2026</option><option>2025</option></select>
        <label><input name="scope" type="radio" value="16" checked>16대 분야 연도별</label>
        <label><input name="scope" type="radio" value="12">12대 분야 연도별</label>
        <button onclick="searchReport()">검색</button>
        <script>function searchReport(){
          fetch('/stats/search',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({conditions:{fiscalYear:document.querySelector('select').value,
            scope:document.querySelector('input:checked').value}})});
        }</script>"""
        sent = []

        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            sent.append(data)
            return "application/json", b'[{"amount":100}]'

        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen({"phase":"inspect_query", "url":ROOT, "report_choices":{
                "year:year":"0:2025", "radio:scope":"2:12"}})
        self.assertTrue(result["query_clicked"])
        self.assertEqual(result["api"]["year_fields"], {"2025":["json.conditions.fiscalYear"]})
        self.assertEqual(result["api"]["json"]["conditions"], {"fiscalYear":"2025","scope":"12"})
        self.assertIn(b'"scope":"12"', sent[-1])
        self.assertIn("12대 분야", result["report_controls"][1]["options"][1]["label"])
        made = screen({"phase":"screen","screen":result,"job":"budget"})
        self.assertIn("'fiscalYear': '2025'", made["code"])
        self.assertIn("'scope': '12'", made["code"])

    def test_all_fiscal_options_replay_correct_post_bodies(self):
        import requests
        data = b'[{"amount":10}]'
        view = screen({"phase":"open","url":ROOT,"html":RATES})
        view.update(capture=True, report_controls=[{"key":"year:y","selected":"2026",
            "options":[{"token":y,"label":y} for y in ("2026","2024","2024")]}])
        for payload, field in [("yr=2026&scope=12","params.yr"),
                               ({"filter":{"yr":2026,"scope":"12"}},"json.filter.yr")]:
            _, api = _candidate(ROOT+"stats", "POST", payload, "text/plain", data)
            api["year_fields"] = {"2026":[field]}
            view["api"] = api
            for output in ("csv","json"):
                body = {"phase":"screen","screen":view,"job":"budget","output":output,
                        "fiscal_field":field,"save_path":"out","save_mode":"year"}
                made = screen(body)
                self.assertEqual(made["calls"],2)
                def response(*args, **kwargs):
                    res = requests.Response()
                    res.status_code = 200
                    res._content = data
                    res._content_consumed = True
                    return res
                with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch("requests.request",side_effect=response) as req:
                    exec(made["code"], {"__name__":"__main__"})
                    self.assertEqual(len(list(Path("out").glob("*."+output))),2)
                    for call,y in zip(req.call_args_list, ["2026","2024"], strict=True):
                        self.assertEqual(call.args[0],"POST")
                        if field.startswith("json"):
                            self.assertEqual(call.kwargs["json"],{"filter":{"yr":int(y),"scope":"12"}})
                        else:
                            self.assertEqual(call.kwargs["data"],{"yr":y,"scope":"12"})
                with self.assertRaises(ValueError):
                    screen({**body,"fiscal_field":"params.scope"})

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_fiscal_year_post_document(self):
        html = """<form method="post" action="/stats/search">
        <select name="fiscalYear"><option>2026</option><option>2024</option></select>
        <input type="hidden" name="sector" value="12"><button>검색</button></form>"""
        def read(url, method, data, headers):
            return "text/html;charset=utf-8", (html if method=="GET" else RATES).encode()
        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen({"phase":"inspect_query","url":ROOT,"fields":{}})
        self.assertEqual(result["api"]["params"], {"fiscalYear":"2026","sector":"12"})
        self.assertEqual(result["api"]["method"], "POST")
        made = screen({"phase":"screen", "screen":result, "fiscal_field":"params.fiscalYear"})
        self.assertEqual(made["fiscal_years"], ["2026","2024"])

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_item_dropdown_and_checkboxes_replayed_in_api(self):
        html = """<label>지역<select id="region"><option value="01">서울</option>
        <option value="02">부산</option></select></label>
        <fieldset><legend>상품</legend>
        <label><input type="checkbox" name="item" value="A" checked>예금</label>
        <label><input type="checkbox" name="item" value="B">대출</label></fieldset>
        <button onclick="loadRates()">검색</button>
        <script>function loadRates(){
          const items=Array.from(document.querySelectorAll('input:checked'), el=>el.value);
          fetch('/stats/list',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({region:document.querySelector('select').value, items})});
        }</script>"""
        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            return "application/json", b'{"rows":[{"rate":3.25,"name":"loan"}]}'
        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen({"phase":"inspect_query", "url":ROOT, "report_choices":{
                "select:region":"0:02", "check:item":["2:B"]}})
        self.assertEqual([g["label"] for g in result["report_controls"]], ["지역","상품"])
        self.assertEqual(result["api"]["json"], {"region":"02","items":["B"]})
        self.assertEqual(result["api"]["preview"], [["3.25","loan"]])
        made = screen({"phase":"screen", "screen":result, "job":"loan"})
        self.assertIn("'region': '02'", made["code"])
        self.assertIn("'items': ['B']", made["code"])

    @unittest.skipUnless(os.environ.get("PYNOTE_BROWSER_TEST") == "1", "optional Chromium fixture")
    def test_linked_option_refreshes_after_parent_selection(self):
        html = """<label>지역<select id="area" onchange="refresh()"><option value="a">서울</option>
        <option value="b">부산</option></select></label>
        <label>상품<select name="product"><option value="old">기존 상품</option></select></label>
        <button onclick="fetch('/stats/list?product='+document.querySelector('[name=product]').value)">검색</button>
        <script>function refresh(){
            const child=document.querySelector('[name=product]');
            child.replaceChildren(new Option('신규 상품','new'),new Option('우대 상품','plus'));
        }</script>"""
        def read(url, method, data, headers):
            if url == ROOT:
                return "text/html;charset=utf-8", html.encode()
            return "application/json", b'[{"price":200}]'
        with patch("engine.fetcher_discovery._read_public", side_effect=read):
            result = screen({"phase":"inspect_query", "url":ROOT,
                             "report_choices":{"select:area":"0:b","select:product":"1:plus"}})
        self.assertEqual(result["report_controls"][1]["options"][1]["label"], "우대 상품")
        self.assertEqual(result["api"]["params"]["product"], "plus")
