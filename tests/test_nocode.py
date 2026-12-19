import ast
import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from contextlib import closing, chdir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

from engine.nocode_codegen import assert_contract, audit, build as build_job, call_argument_faults, colliding_names, common_calls, early_function_calls, final_compile, foreign_role, merge_sources, preview_compare, preview_static, similar, unbound_names
from engine.nocode_html import build as build_html
from engine.nocode_json import build as build_json, repair_json

ROOT = Path(__file__).resolve().parents[1]
SHOP = (ROOT / "examples" / "shop.html").read_text(encoding="utf-8")


def execute(source):
    namespace = {}
    exec(source, namespace)
    return namespace


class HtmlTests(unittest.TestCase):
    def test_button_locators_are_proposed_without_chrome(self):
        page = '<button id="searchBtn" class="btn_search" name="query">조회</button>'
        result = build_html(page)
        locators = {(item["by"], item["value"]) for item in result["locators"]}
        self.assertIn(("id", "searchBtn"), locators)
        self.assertIn(("class", "btn_search"), locators)
        self.assertIn(("name", "query"), locators)
        self.assertIn(("css", "button#searchBtn"), locators)
        self.assertIn(("css", "button.btn_search"), locators)
        self.assertIn(("xpath", "//button[@id='searchBtn']"), locators)
        self.assertIn("button.btn_search", result["candidates"])
        self.assertIn("조회", result["rows"][0])
        self.assertNotIn("webdriver", result["code"])
        self.assertNotIn("Chrome", result["code"])
        self.assertTrue(any("id, class, name, CSS, XPath" in note and "Chrome은 열지 않습니다" in note for note in result["notes"]))
        hidden = build_html('<button id="searchBtn" name="api_key">조회</button>')
        self.assertFalse(any(item["by"] == "name" for item in hidden["locators"]))
        self.assertNotIn("api_key", str(hidden["locators"]))
        job = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "searchBtn"}],
            "job": "sample",
        })
        self.assertIn("common.click_element(By.ID, 'searchBtn')", job["code"])
        self.assertNotIn("webdriver.Chrome", job["code"])

    def test_two_tables_use_the_first_until_the_user_picks_another(self):
        result = build_html(SHOP)
        self.assertEqual(result["columns"], ["상품명", "가격"])
        self.assertEqual(result["rows"], [["연필", "1000"], ["노트", "5000"]])
        second = next(item for item in result["candidates"] if item != result["selector"] and "table" in item)
        other = build_html(SHOP, second)
        self.assertEqual(other["rows"], [["연필", "23"], ["노트", "12"]])

    def test_two_tables_merge_on_a_shared_column(self):
        first = build_html(SHOP)
        second = next(item for item in first["candidates"] if item != first["selector"] and "table" in item)
        merged = build_html(SHOP, first["selector"], "auto", None, None, second, "상품명")
        self.assertEqual(merged["columns"], ["상품명", "가격", "재고"])
        self.assertEqual(merged["rows"], [["연필", "1000", "23"], ["노트", "5000", "12"]])
        frame = execute(merged["code"])["collect"](SHOP)
        self.assertEqual(frame.values.tolist(), [["연필", "1000", "23"], ["노트", "5000", "12"]])
        stacked = build_html(SHOP, first["selector"], "auto", None, None, second)
        self.assertEqual(len(stacked["rows"]), 4)
        secret = "<table id=\"secret\"><tr><th>상품명</th><th>api_key</th></tr><tr><td>연필</td><td>hidden</td></tr></table>"
        hidden = build_html(SHOP + secret, first["selector"], "auto", None, None, "#secret")
        self.assertNotIn("hidden", hidden["csv"])
        self.assertNotIn("api_key", hidden["columns"])
        with self.assertRaises(ValueError):
            build_html(SHOP, first["selector"], "auto", None, None, first["selector"])

    def test_fragment_recommends_child_columns_and_runs_on_a_full_document(self):
        fragment = '<div class="item"><span class="name">연필</span><span class="price">1000</div><div class="item"><span class="name">노트</span><span class="price">5000'
        result = build_html(fragment)
        self.assertEqual(result["selector"], "div.item")
        self.assertEqual(result["columns"], ["name", "price"])
        self.assertEqual(result["rows"], [["연필", "1000"], ["노트", "5000"]])
        self.assertTrue(result["partial"] if "partial" in result else result["notes"])
        full = "<html><body>" + fragment + "</body></html>"
        frame = execute(result["code"])["collect"](full)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"], ["노트", "5000"]])

    def test_loose_rows_options_and_merged_cells(self):
        rows = build_html("<tr><th>상품명</th><th>가격<tr><td>연필</td><td>1000<tr><td>노트</td><td>5000")
        self.assertEqual(rows["mode"], "rows")
        self.assertEqual(rows["rows"], [["연필", "1000"], ["노트", "5000"]])
        options = build_html('<select id="category"><option value="all">전체<option value="pen">문구')
        self.assertEqual(options["rows"], [["all", "전체"], ["pen", "문구"]])
        self.assertIn("BeautifulSoup", options["code"])
        self.assertNotIn("def load_soup", options["code"])
        self.assertNotIn("MAX_HTML", options["code"])
        self.assertIn("#category option", options["code"])
        full = "<html><body><select id=\"category\"><option value=\"all\">전체</option><option value=\"pen\">문구</option><option value=\"03\">부산</option></select></body></html>"
        frame = execute(options["code"])["collect"](full)
        self.assertEqual(frame.values.tolist(), [["all", "전체"], ["pen", "문구"], ["03", "부산"]])
        info = {item["selector"]: item for item in options["candidate_info"]}
        self.assertEqual(info["#category"]["kind"], "select")
        self.assertGreaterEqual(info["#category"]["count"], 1)

    def test_plain_table_uses_learned_read_html(self):
        html = "<table><tr><th>코드</th><th>이름</th></tr><tr><td>01</td><td>서울</td></tr></table>"
        result = build_html(html)
        self.assertEqual(result["reader"], "read_html")
        self.assertEqual(result["rows"], [["01", "서울"]])
        self.assertIn("pandas.read_html", " ".join(result["notes"]))
        self.assertIn('flavor="lxml"', result["code"])
        self.assertIn("header=0", result["code"])
        self.assertIn("keep_default_na=False", result["code"])
        self.assertNotIn("def grid", result["code"])
        self.assertNotIn("attrs=", result["code"])
        self.assertNotIn("서울", result["code"])
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(frame.values.tolist(), [["01", "서울"]])
        chosen = build_html(html, columns=["코드"])
        self.assertEqual(execute(chosen["code"])["collect"](html).values.tolist(), [["01"]])
        spanned = build_html('<table><tr><td rowspan="2">A</td><td>1</td></tr><tr><td>2</td></tr></table>')
        self.assertEqual(spanned["reader"], "grid")
        self.assertNotIn("read_html", spanned["code"])

    def test_sample_limit_stays_out_of_generated_code(self):
        html = '<table><tr><td rowspan="2">A</td><td>1</td></tr><tr><td>2</td></tr></table>'
        result = build_html(html)
        self.assertEqual(result["rows"], [["A", "1"], ["A", "2"]])
        self.assertNotIn("MAX_HTML", result["code"])
        self.assertNotIn("2MB", result["code"])
        self.assertNotIn("def load_soup", result["code"])
        self.assertIn("def read_soup", result["code"])
        self.assertTrue(any("2MB" in note and "전체 문서" in note for note in result["notes"]))
        oversized = html + "<!--" + ("x" * 2_100_000) + "-->"
        with self.assertRaises(ValueError) as caught:
            build_html(oversized)
        self.assertIn("2MB", str(caught.exception))
        frame = execute(result["code"])["collect"](oversized)
        self.assertEqual(frame.values.tolist(), [["A", "1"], ["A", "2"]])
        first = build_html(SHOP)
        second = next(item for item in first["candidates"] if item != first["selector"] and "table" in item)
        joined = build_html(SHOP, first["selector"], "auto", None, None, second, "상품명")
        self.assertNotIn("MAX_HTML", joined["code"])
        loose = build_html("<tr><th>상품명</th><th>가격<tr><td>연필</td><td>1000")
        self.assertNotIn("MAX_HTML", loose["code"])

    def test_preview_keeps_two_hundred_rows_and_csv_keeps_all(self):
        body = "".join(f"<tr><td>항목{i}</td><td>{i}</td></tr>" for i in range(201))
        html = "<table><tr><th>이름</th><th>번호</th></tr>" + body + "</table>"
        result = build_html(html)
        self.assertEqual(result["count"], 201)
        self.assertEqual(len(result["rows"]), 200)
        self.assertEqual(result["rows"][0], ["항목0", "0"])
        self.assertEqual(result["rows"][-1], ["항목199", "199"])
        self.assertNotIn("항목200", "\n".join(",".join(row) for row in result["rows"]))
        lines = result["csv"].splitlines()
        self.assertEqual(len(lines), 202)
        self.assertTrue(lines[-1].startswith("항목200"))
        self.assertTrue(any("200행" in note and "전체 행" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(len(frame), 201)
        self.assertEqual(frame.values.tolist()[-1], ["항목200", "200"])

    def test_nested_table_stays_out_of_the_outer_rows(self):
        html = (
            '<table id="outer"><tr><th>상품명</th><th>가격</th></tr>'
            '<tr><td>연필<table id="inner"><tr><th>색</th><th>재고</th></tr>'
            '<tr><td>빨강</td><td>3</td></tr></table></td><td>1000</td></tr></table>'
        )
        result = build_html(html)
        self.assertEqual(result["columns"], ["상품명", "가격"])
        self.assertEqual(result["rows"], [["연필", "1000"]])
        self.assertNotIn("빨강", result["csv"])
        self.assertNotIn("재고", result["csv"])
        self.assertTrue(any("안쪽 표" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"]])
        inner = build_html(html, "#inner")
        self.assertEqual(inner["columns"], ["색", "재고"])
        self.assertEqual(inner["rows"], [["빨강", "3"]])
        self.assertNotIn("연필", inner["csv"])

    def test_thead_and_tbody_share_column_names(self):
        html = (
            "<table><thead><tr><th>상품명</th><th>가격</th></tr></thead>"
            "<tbody><tr><td>연필</td><td>1000</td></tr></tbody>"
            "<tbody><tr><td>노트</td><td>5000</td></tr></tbody></table>"
        )
        result = build_html(html)
        self.assertEqual(result["columns"], ["상품명", "가격"])
        self.assertEqual(result["rows"], [["연필", "1000"], ["노트", "5000"]])
        self.assertTrue(any("thead와 tbody" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"], ["노트", "5000"]])
        grouped = (
            "<table><thead><tr><th colspan=\"2\">그룹</th></tr><tr><th>상품명</th><th>가격</th></tr></thead>"
            "<tbody><tr><td>연필</td><td>1000</td></tr><tr><th>소계</th><th></th></tr></tbody></table>"
        )
        layered = build_html(grouped)
        self.assertEqual(layered["columns"], ["상품명", "가격"])
        self.assertEqual(layered["rows"], [["연필", "1000"]])
        self.assertTrue(any("thead와 tbody" in note for note in layered["notes"]))
        self.assertTrue(any("마지막 머리글" in note for note in layered["notes"]))
        frame = execute(layered["code"])["collect"](grouped)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"]])

    def test_empty_cells_stay_blank_and_are_noted(self):
        html = "<table><tr><th>상품명</th><th>가격</th></tr><tr><td>연필</td><td></td></tr><tr><td>노트</td><td>5000</td></tr></table>"
        result = build_html(html)
        self.assertEqual(result["columns"], ["상품명", "가격"])
        self.assertEqual(result["rows"], [["연필", ""], ["노트", "5000"]])
        self.assertTrue(any("빈 셀은 빈 칸" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(frame.values.tolist(), [["연필", ""], ["노트", "5000"]])
        spaced = build_html("<table><tr><th>상품명</th><th>가격</th></tr><tr><td>연필</td><td> </td></tr></table>")
        self.assertEqual(spaced["rows"], [["연필", ""]])
        nested = build_html("<table><tr><th>상품명</th><th>가격</th></tr><tr><td><span>연필</span></td><td></td></tr></table>")
        self.assertEqual(nested["rows"], [["연필", ""]])
        self.assertEqual(nested["reader"], "grid")
        self.assertTrue(any("빈 셀은 빈 칸" in note for note in nested["notes"]))

    def test_links_and_images_keep_href_and_src(self):
        html = (
            '<div class="item"><a href="/pencil">연필</a><img src="/pencil.png" alt="연필"></div>'
            '<div class="item"><a href="/note?token=hidden">노트</a><img src="https://user:pass@example.invalid/note.png"></div>'
        )
        result = build_html(html)
        self.assertEqual(result["columns"], ["link", "href", "image"])
        self.assertEqual(result["rows"], [["연필", "/pencil", "/pencil.png"], ["노트", "", ""]])
        self.assertNotIn("hidden", result["csv"])
        self.assertNotIn("pass@", result["code"])
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(frame.values.tolist(), [["연필", "/pencil", "/pencil.png"], ["노트", "", ""]])
        anchors = build_html('<a class="item" href="/pencil">연필</a><a class="item" href="javascript:alert(1)">노트</a>')
        self.assertEqual(anchors["columns"], ["link", "href"])
        self.assertEqual(anchors["rows"], [["연필", "/pencil"], ["노트", ""]])

    def test_headerless_table_uses_column_names_and_says_so(self):
        html = "<table><tr><td>연필</td><td>1000</td></tr><tr><td>노트</td><td>5000</td></tr></table>"
        result = build_html(html)
        self.assertEqual(result["columns"], ["column_1", "column_2"])
        self.assertEqual(result["rows"], [["연필", "1000"], ["노트", "5000"]])
        self.assertTrue(any("머리글이 없어" in note and "column_1" in note for note in result["notes"]))
        self.assertEqual(result["reader"], "grid")
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(list(frame.columns), ["column_1", "column_2"])
        self.assertEqual(frame.values.tolist(), [["연필", "1000"], ["노트", "5000"]])
        loose = build_html("<tr><td>연필</td><td>1000<tr><td>노트</td><td>5000")
        self.assertEqual(loose["columns"], ["column_1", "column_2"])
        self.assertEqual(loose["rows"], [["연필", "1000"], ["노트", "5000"]])
        self.assertTrue(any("머리글이 없어" in note for note in loose["notes"]))

    def test_multiple_selects_keep_one_id_or_name(self):
        html = (
            '<select class="box" name="region"><option value="01">서울</option><option value="02">경기</option></select>'
            '<select class="box" name="kind"><option value="pen">문구</option></select>'
            '<select id="extra" name="password"><option value="x">숨김</option></select>'
        )
        result = build_html(html)
        self.assertEqual(result["selector"], 'select[name="region"] option')
        self.assertEqual(result["rows"], [["01", "서울"], ["02", "경기"]])
        self.assertNotIn("문구", result["csv"])
        self.assertNotIn("password", result["code"])
        self.assertNotIn("password", str(result["candidate_info"]))
        frame = execute(result["code"])["collect"](html)
        self.assertEqual(frame.values.tolist(), [["01", "서울"], ["02", "경기"]])
        kind = build_html(html, 'select[name="kind"]')
        self.assertEqual(kind["rows"], [["pen", "문구"]])
        self.assertIn('select[name="kind"] option', kind["code"])
        numbered = build_html(
            '<select class="box"><option value="01">서울</option></select>'
            '<select class="box"><option value="02">부산</option></select>'
        )
        self.assertEqual(numbered["rows"], [["01", "서울"]])
        self.assertNotIn("부산", numbered["csv"])

    def test_candidate_describes_name_and_expected_rows(self):
        html = '<select name="region" id="region"><option value="01">서울</option><option value="02">경기</option></select>'
        result = build_html(html)
        info = {item["selector"]: item for item in result["candidate_info"]}
        self.assertEqual(info["#region"]["name"], "region")
        self.assertEqual(info["#region"]["rows"], 2)
        table = build_html("<table><tr><th>상품명</th><th>가격</th></tr><tr><td>연필</td><td>1000</td></tr><tr><td>노트</td><td>5000</td></tr></table>")
        table_info = next(item for item in table["candidate_info"] if item["kind"] == "table")
        self.assertEqual(table_info["rows"], 2)
        secret = build_html('<select name="password" id="secret"><option value="01">서울</option></select>')
        self.assertNotIn("password", str(secret["candidate_info"]))
        self.assertEqual(secret["rows"], [["01", "서울"]])

    def test_data_attribute_is_described_and_selectable(self):
        html = '<div data-code="01">연필</div><div data-code="02">노트</div><div data-token="hidden">숨김</div>'
        result = build_html(html)
        self.assertIn("div[data-code]", result["candidates"])
        info = {item["selector"]: item for item in result["candidate_info"]}
        self.assertEqual(info["div[data-code]"]["attr"], "data-code=01")
        self.assertEqual(info["div[data-code]"]["count"], 2)
        self.assertNotIn("data-token", str(result["candidate_info"]))
        self.assertNotIn("hidden", result["csv"])
        self.assertEqual(result["rows"], [["연필"], ["노트"]])

    def test_empty_table_falls_through_to_the_next_candidate(self):
        html = '<table id="empty"></table><select id="region"><option value="01">서울</option></select>'
        result = build_html(html)
        self.assertEqual(result["mode"], "option")
        self.assertEqual(result["rows"], [["01", "서울"]])
        self.assertIn("#empty", result["candidates"])
        plain = build_html("<div>연필</div><div>노트")
        self.assertEqual(plain["selector"], "div")
        self.assertEqual(plain["rows"], [["연필"], ["노트"]])
        merged = build_html('<table id="t"><tr><td rowspan="2">A</td><td>1</td></tr><tr><td>2</td></tr></table>')
        self.assertEqual(merged["rows"], [["A", "1"], ["A", "2"]])
        self.assertTrue(any("병합" in note for note in merged["notes"]))
        layered = build_html(
            '<table><tr><th colspan="2">그룹</th></tr><tr><th>상품명</th><th>가격</th></tr>'
            '<tr><td>연필</td><td>1000</td></tr><tr><th>합계</th><th></th></tr></table>'
        )
        self.assertEqual(layered["columns"], ["상품명", "가격"])
        self.assertEqual(layered["rows"], [["연필", "1000"]])
        self.assertTrue(any("마지막 머리글" in note for note in layered["notes"]))
        self.assertTrue(any("데이터 사이" in note for note in layered["notes"]))
        frame = execute(layered["code"])["collect"](
            '<html><body><table><tr><th colspan="2">그룹</th></tr><tr><th>상품명</th><th>가격</th></tr>'
            '<tr><td>연필</td><td>1000</td></tr></table></body></html>'
        )
        self.assertEqual(frame.values.tolist(), [["연필", "1000"]])
        values_only = build_html('<select id="category"><option value="01">서울</option>', columns=["value"])
        self.assertEqual(values_only["columns"], ["value"])
        self.assertEqual(values_only["rows"], [["01"]])
        self.assertIn("COLUMNS = ['value']", values_only["code"])

    def test_json_sample_asks_for_the_json_parser(self):
        with self.assertRaises(ValueError) as caught:
            build_html('{"items":[{"name":"연필","price":"1000"}]}')
        self.assertIn("JSON 파싱", str(caught.exception))

    def test_child_css_keeps_only_the_named_columns(self):
        html = (
            '<div class="item"><span class="name">연필</span><a class="go" href="/pencil">보기</a><span class="memo">비밀메모</span></div>'
            '<div class="item"><span class="name">노트</span><span class="memo">다른메모</span></div>'
        )
        fields = [
            {"name": "상품", "selector": "span.name", "attribute": "text"},
            {"name": "주소", "selector": "a.go", "attribute": "href"},
        ]
        result = build_html(html, "div.item", "elements", fields)
        self.assertEqual(result["columns"], ["상품", "주소"])
        self.assertEqual(result["rows"], [["연필", "/pencil"], ["노트", ""]])
        self.assertNotIn("비밀메모", result["csv"])
        self.assertNotIn("memo", result["code"])
        self.assertIn("span.name", result["code"])
        self.assertIn("a.go", result["code"])
        self.assertTrue(any("하위 CSS" in note for note in result["notes"]))
        self.assertTrue(any("없는 하위 요소는 빈 칸" in note for note in result["notes"]))
        namespace = execute(result["code"])
        full = "<html><body>" + html + "</body></html>"
        self.assertEqual(namespace["collect"](full).values.tolist(), [["연필", "/pencil"], ["노트", ""]])
        tag = namespace["BeautifulSoup"]('<span data-token="hidden">연필</span>', "lxml").span
        self.assertEqual(namespace["field_value"](tag, "data-token"), "")
        self.assertEqual(namespace["field_value"](tag, "text"), "연필")
        with self.assertRaises(ValueError) as duplicate:
            build_html(html, "div.item", "elements", [fields[0], {**fields[1], "name": "상품"}])
        self.assertIn("중복", str(duplicate.exception))
        with self.assertRaises(ValueError) as broken:
            build_html(html, "div.item", "elements", [{"name": "코드", "selector": "span[", "attribute": "text"}])
        self.assertIn("하위 CSS", str(broken.exception))
        with self.assertRaises(ValueError) as secret:
            build_html(html, "div.item", "elements", [{"name": "값", "selector": "span.name", "attribute": "data-token"}])
        self.assertIn("인증", str(secret.exception))
        script = '<div class="item"><a class="go" href="javascript:alert(1)">보기</a></div>'
        blank = build_html(script, "div.item", "elements", [{"name": "주소", "selector": "a.go", "attribute": "href"}])
        self.assertEqual(blank["rows"], [[""]])
        self.assertNotIn("alert", blank["csv"])

    def test_formula_text_stays_in_preview_and_is_quoted_only_in_csv(self):
        html = (
            "<table><tr><th>이름</th><th>값</th></tr>"
            "<tr><td>=cmd</td><td>+1</td></tr>"
            "<tr><td>@sum</td><td>-12</td></tr>"
            "<tr><td>-12a</td><td>1000</td></tr>"
            "</table>"
        )
        result = build_html(html)
        self.assertEqual(result["rows"], [["=cmd", "+1"], ["@sum", "-12"], ["-12a", "1000"]])
        self.assertEqual(result["csv"].splitlines()[1:], ["'=cmd,'+1", "'@sum,-12", "'-12a,1000"])
        self.assertTrue(any("CSV에만" in note and "바꾸지 않습니다" in note for note in result["notes"]))
        namespace = execute(result["code"])
        frame = namespace["collect"](html)
        self.assertEqual(frame.values.tolist(), [["=cmd", "+1"], ["@sum", "-12"], ["-12a", "1000"]])
        self.assertEqual(namespace["safe_cell"]("=cmd"), "'=cmd")
        self.assertEqual(namespace["safe_cell"](" -note"), "' -note")
        self.assertEqual(namespace["safe_cell"]("-12.5"), "-12.5")
        saved = io.StringIO(newline="")
        writer = csv.writer(saved, lineterminator="\n")
        writer.writerow([namespace["safe_cell"](value) for value in frame.columns])
        writer.writerows([namespace["safe_cell"](value) for value in row] for row in frame.itertuples(index=False, name=None))
        self.assertEqual(saved.getvalue(), result["csv"])
        plain = build_html("<table><tr><th>이름</th><th>값</th></tr><tr><td>연필</td><td>1000</td></tr></table>")
        self.assertFalse(any("CSV에만" in note for note in plain["notes"]))

    def test_column_choice_and_formula_csv(self):
        result = build_html("<table><tr><th>상품명</th><th>가격</th></tr><tr><td>=cmd</td><td>1000</td></tr></table>", columns=["가격"])
        self.assertEqual(result["columns"], ["가격"])
        self.assertEqual(result["rows"], [["1000"]])
        full = build_html("<table><tr><th>상품명</th><th>가격</th></tr><tr><td>=cmd</td><td>1000</td></tr></table>")
        self.assertTrue(full["csv"].splitlines()[1].startswith("'=cmd"))
        frame = execute(full["code"])["collect"]("<table><tr><th>상품명</th><th>가격</th></tr><tr><td>=cmd</td><td>1000</td></tr></table>")
        self.assertEqual(frame.values.tolist(), [["=cmd", "1000"]])


class JsonTests(unittest.TestCase):
    def test_json_formula_text_is_quoted_only_in_csv(self):
        text = json.dumps(
            {"items": [{"name": "=cmd", "code": "+1"}, {"name": "@sum", "code": "-12"}, {"name": "-12a", "code": "1000"}]},
            ensure_ascii=False,
        )
        result = build_json(text)
        self.assertEqual(result["rows"], [["=cmd", "+1"], ["@sum", "-12"], ["-12a", "1000"]])
        self.assertEqual(result["csv"].splitlines()[1:], ["'=cmd,'+1", "'@sum,-12", "'-12a,1000"])
        self.assertTrue(any("CSV에만" in note and "바꾸지 않습니다" in note for note in result["notes"]))
        self.assertNotIn("to_csv", result["code"])
        self.assertIn("def safe_cell", result["code"])
        namespace = execute(result["code"])
        frame = namespace["collect"](text)
        self.assertEqual(frame.values.tolist(), [["=cmd", "+1"], ["@sum", "-12"], ["-12a", "1000"]])
        saved = io.StringIO(newline="")
        writer = csv.writer(saved, lineterminator="\n")
        writer.writerow([namespace["safe_cell"](value) for value in frame.columns])
        writer.writerows([namespace["safe_cell"](value) for value in row] for row in frame.itertuples(index=False, name=None))
        self.assertEqual(saved.getvalue(), result["csv"])
        self.assertEqual(namespace["safe_cell"]("-12.5"), "-12.5")
        plain = build_json('{"items":[{"name":"연필","code":"01"}]}')
        self.assertFalse(any("CSV에만" in note for note in plain["notes"]))

    def test_json_sample_limit_stays_out_of_generated_code(self):
        text = '{"items":[{"name":"연필","code":"01"}]}'
        result = build_json(text)
        self.assertNotIn("MAX_TEXT", result["code"])
        self.assertNotIn("2MB", result["code"])
        self.assertTrue(any("2MB" in note and "전체 문서" in note for note in result["notes"]))
        big = json.dumps({"items": [{"name": "연필", "code": "01", "pad": "x" * 2_100_000}]}, ensure_ascii=False)
        with self.assertRaises(ValueError) as caught:
            build_json(big)
        self.assertIn("2MB", str(caught.exception))
        frame = execute(result["code"])["collect"](big)
        self.assertEqual(frame.values.tolist(), [["연필", "01"]])
        self.assertNotIn("x" * 20, result["code"])

    def test_json_preview_keeps_two_hundred_rows_and_csv_keeps_all(self):
        items = [{"name": f"항목{i}", "code": str(i)} for i in range(201)]
        text = json.dumps({"items": items}, ensure_ascii=False)
        result = build_json(text)
        self.assertEqual(result["columns"], ["name", "code"])
        self.assertEqual(result["count"], 201)
        self.assertEqual(len(result["rows"]), 200)
        self.assertEqual(result["rows"][0], ["항목0", "0"])
        self.assertEqual(result["rows"][-1], ["항목199", "199"])
        lines = result["csv"].splitlines()
        self.assertEqual(len(lines), 202)
        self.assertTrue(lines[-1].startswith("항목200"))
        self.assertTrue(any("200행" in note and "전체 행" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(len(frame), 201)
        self.assertEqual(frame.values.tolist()[-1], ["항목200", "200"])
        short = build_json('{"items":[{"name":"연필","code":"01"}]}')
        self.assertFalse(any("200행" in note for note in short["notes"]))

    def test_complete_records_do_not_claim_the_full_response(self):
        text = '{"response":{"body":{"items":[{"name":"연필","price":"1000"},{"name":"노트","price":"5000"}]}}}'
        result = build_json(text)
        self.assertFalse(result["partial"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["selector"], "response.body.items")
        joined = " ".join(result["notes"])
        self.assertIn("완전한 레코드", joined)
        self.assertIn("전체 응답 건수", joined)
        self.assertIn("표본 범위 밖", joined)
        self.assertNotIn("검증되었", joined)
        self.assertIn("표본 범위 밖", result["code"])
        self.assertNotIn("검증되었", result["code"])
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"], ["노트", "5000"]])
        fragment = '{"response":{"body":{"items":[{"name":"연필","price":1000},{"name":"노'
        partial = build_json(fragment)
        self.assertTrue(partial["partial"])
        partial_notes = " ".join(partial["notes"])
        self.assertIn("완전한 레코드", partial_notes)
        self.assertIn("표본 범위 밖", partial_notes)
        self.assertNotIn("검증되었", partial_notes)

    def test_partial_sample_generates_code_for_the_complete_payload(self):
        fragment = '{"response":{"body":{"items":[{"name":"연필","price":1000,"api_key":"secret-value"},{"name":"노'
        repaired = repair_json(fragment)
        self.assertNotIn("secret-value-invented", repaired)
        self.assertIn("연필", repaired)
        result = build_json(fragment)
        self.assertTrue(result["partial"])
        self.assertEqual(result["selector"], "response.body.items")
        self.assertEqual(result["columns"], ["name", "price"])
        self.assertNotIn("secret-value", result["code"])
        self.assertNotIn("api_key", result["code"])
        full = '{"response":{"body":{"items":[{"name":"연필","price":1000},{"name":"노트","price":5000}]}}}'
        frame = execute(result["code"])["collect"](full)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"], ["노트", "5000"]])

    def test_openapi_fragment_builds_a_request_without_secrets(self):
        fragment = (
            '{"openapi":"3.0.0","servers":[{"url":"https://user:pass@api.example.com/v1"}],'
            '"paths":{"/items":{"get":{"parameters":[{"name":"startDt","in":"query"},'
            '{"name":"serviceKey","in":"query"}]}},"/other":{"post":{"parameters":[{"name":"org","in":"query"}]}}'
        )
        result = build_json(fragment)
        self.assertEqual(result["kind"], "openapi")
        self.assertEqual(result["method"], "GET")
        self.assertEqual(result["url"], "https://example.invalid/items")
        self.assertEqual(result["params"], ["startDt"])
        self.assertNotIn("serviceKey", result["code"])
        self.assertNotIn("user:pass", result["code"])
        self.assertIn("'startDt': day", result["code"])
        post = build_json(fragment, "POST /other")
        self.assertEqual(post["method"], "POST")
        self.assertIn("json=PARAMS", post["code"])
        self.assertIn("'org': ''", post["code"])
        namespace = execute(result["code"])
        frame = namespace["collect"]('{"body":[{"name":"연필","price":1000},{"name":"노트","price":5000}]}')
        self.assertEqual(frame["name"].tolist(), ["연필", "노트"])
        listed = namespace["collect"]('[{"name":"연필"}]')
        self.assertEqual(listed["name"].tolist(), ["연필"])
        self.assertNotIn("to_csv", result["code"])
        self.assertIn("def safe_cell", result["code"])
        self.assertTrue(any("수식 문자" in note and "바꾸지 않습니다" in note for note in result["notes"]))
        payload = json.dumps(
            {"items": [{"name": "=cmd", "code": "+1"}, {"name": "@sum", "code": "-12"}, {"name": "-12a", "code": "1000"}]},
            ensure_ascii=False,
        )
        quoted = namespace["collect"](payload)
        self.assertEqual(quoted.values.tolist(), [["=cmd", "+1"], ["@sum", "-12"], ["-12a", "1000"]])
        saved = io.StringIO(newline="")
        writer = csv.writer(saved, lineterminator="\n")
        writer.writerow([namespace["safe_cell"](value) for value in quoted.columns])
        writer.writerows([namespace["safe_cell"](value) for value in row] for row in quoted.itertuples(index=False, name=None))
        self.assertEqual(saved.getvalue().splitlines()[1:], ["'=cmd,'+1", "'@sum,-12", "'-12a,1000"])
        self.assertEqual(namespace["safe_cell"]("-12.5"), "-12.5")

    def test_two_arrays_concat_without_secrets(self):
        text = '{"old":[{"name":"연필","price":1000}],"new":[{"name":"노트","qty":2,"api_key":"hidden"}]}'
        result = build_json(text, "old", None, "new")
        self.assertEqual(result["columns"], ["name", "price", "qty"])
        self.assertEqual(result["rows"], [["연필", "1000", ""], ["노트", "", "2"]])
        self.assertNotIn("hidden", result["csv"])
        self.assertNotIn("api_key", result["code"])
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame["name"].tolist(), ["연필", "노트"])
        self.assertEqual(frame["qty"].tolist(), ["", "2"])
        with self.assertRaises(ValueError):
            build_json(text, "old", None, "old")

    def test_merge_keeps_left_rows_and_rejects_duplicate_keys(self):
        text = '{"users":[{"id":"1","name":"연필"},{"id":"2","name":"노트"}],"prices":[{"id":"1","price":1000,"api_key":"hidden"},{"id":"9","price":5}]}'
        result = build_json(text, "users", None, "prices", "id")
        self.assertEqual(result["columns"], ["id", "name", "price"])
        self.assertEqual(result["rows"], [["1", "연필", "1000"], ["2", "노트", ""]])
        self.assertNotIn("hidden", result["csv"])
        self.assertNotIn("api_key", result["code"])
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["1", "연필", "1000"], ["2", "노트", ""]])
        duplicated = '{"users":[{"id":"1","name":"연필"},{"id":"1","name":"노트"}],"prices":[{"id":"1","price":1000}]}'
        with self.assertRaises(ValueError):
            build_json(duplicated, "users", None, "prices", "id")
        with self.assertRaises(ValueError):
            build_json(text, "users", None, "", "id")

    def test_nested_list_keeps_parent_values(self):
        text = '[{"name":"연필","api_key":"hidden","tags":[{"code":"A"},{"code":"B"}]},{"name":"노트","tags":[{"code":"C"}]}]'
        result = build_json(text, "tags")
        self.assertEqual(result["columns"], ["code", "name"])
        self.assertEqual(result["rows"], [["A", "연필"], ["B", "연필"], ["C", "노트"]])
        self.assertNotIn("hidden", result["code"])
        self.assertNotIn("api_key", result["csv"])
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["A", "연필"], ["B", "연필"], ["C", "노트"]])

    def test_dotted_json_key_stays_one_path_part(self):
        text = '{"response":{"item.name":[{"id":"A","값.1":"서울","meta":{"color":"red"},"api_key":"hidden"}]}}'
        result = build_json(text)
        self.assertEqual(result["selector"], 'response."item.name"')
        self.assertIn("PATH = ['response', 'item.name']", result["code"])
        self.assertEqual(result["columns"], ["id", '"값.1"', "meta.color"])
        self.assertEqual(result["rows"], [["A", "서울", "red"]])
        self.assertNotIn("hidden", result["csv"])
        self.assertTrue(any("키 목록" in note for note in result["notes"]))
        again = build_json(text, '["response", "item.name"]', ['"값.1"'])
        self.assertEqual(again["rows"], [["서울"]])
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["A", "서울", "red"]])

    def test_json_normalize_flattens_plain_nested_objects(self):
        text = '{"items":[{"name":"연필","meta":{"color":"red","size":null,"api_key":"hidden"},"ok":true}]}'
        result = build_json(text)
        self.assertEqual(result["columns"], ["name", "meta.color", "meta.size", "ok"])
        self.assertEqual(result["rows"], [["연필", "red", "", "true"]])
        self.assertNotIn("hidden", result["csv"])
        self.assertIn('pd.json_normalize(list(records), sep=".", errors="ignore", max_level=None)', result["code"])
        self.assertTrue(any("json_normalize" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["연필", "red", "", "true"]])

    def test_empty_array_does_not_invent_columns(self):
        with self.assertRaises(ValueError) as raised:
            build_json('{"items":[]}')
        self.assertIn("빈 배열", str(raised.exception))
        parent = build_json('{"items":[],"name":"연필"}')
        self.assertEqual(parent["selector"], "$")
        self.assertEqual(parent["columns"], ["name"])
        self.assertEqual(parent["rows"], [["연필"]])
        self.assertIn("items", parent["candidates"])
        self.assertTrue(any("추측하지" in note for note in parent["notes"]))
        frame = execute(parent["code"])["collect"]('{"items":[],"name":"연필"}')
        self.assertEqual(frame.values.tolist(), [["연필"]])
        with self.assertRaises(ValueError) as selected:
            build_json('{"items":[],"name":"연필"}', "items")
        self.assertIn("추측하지", str(selected.exception))

    def test_mixed_array_keeps_complete_objects_only(self):
        text = '[{"name":"연필","code":"01"},"문자",{"name":"노트","code":1},null]'
        result = build_json(text)
        self.assertEqual(result["columns"], ["name", "code"])
        self.assertEqual(result["rows"], [["연필", "01"], ["노트", "1"]])
        self.assertEqual(result["count"], 2)
        self.assertTrue(any("확인된 객체" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["연필", "01"], ["노트", "1"]])

    def test_index_path_reads_the_nested_list(self):
        text = '{"payload":[[{"name":"연필","price":"1000"}],[{"name":"노트","price":"5000"}]]}'
        result = build_json(text)
        self.assertEqual(result["selector"], "payload[0]")
        self.assertIn("payload[1]", result["candidates"])
        self.assertIn("PATH = ['payload', 0]", result["code"])
        self.assertEqual(result["rows"], [["연필", "1000"]])
        self.assertTrue(any("배열 위치" in note for note in result["notes"]))
        again = build_json(text, '["payload", 0]')
        self.assertEqual(again["rows"], [["연필", "1000"]])
        second = build_json(text, "payload[1]")
        self.assertEqual(second["rows"], [["노트", "5000"]])
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(frame.values.tolist(), [["연필", "1000"]])
        with self.assertRaises(ValueError) as raised:
            build_json(text, "payload[3]")
        self.assertIn("배열 위치", str(raised.exception))

    def test_json_column_order_follows_the_request(self):
        text = '{"items":[{"name":"연필","code":"01","price":"1000"},{"name":"노트","code":"02","price":"5000"}]}'
        result = build_json(text, columns=["price", "name"])
        self.assertEqual(result["columns"], ["price", "name"])
        self.assertEqual(result["rows"], [["1000", "연필"], ["5000", "노트"]])
        self.assertEqual(result["csv"].splitlines()[0], "price,name")
        self.assertNotIn("code", result["csv"])
        self.assertIn("COLUMNS = ['price', 'name']", result["code"])
        self.assertTrue(any("요청한 순서" in note for note in result["notes"]))
        frame = execute(result["code"])["collect"](text)
        self.assertEqual(list(frame.columns), ["price", "name"])
        self.assertEqual(frame.values.tolist(), [["1000", "연필"], ["5000", "노트"]])
        with self.assertRaises(ValueError) as missing:
            build_json(text, columns=["price", "없는열"])
        self.assertIn("컬럼", str(missing.exception))
        secret = '{"items":[{"name":"연필","api_key":"hidden","price":"1000"}]}'
        with self.assertRaises(ValueError) as hidden:
            build_json(secret, columns=["api_key", "name"])
        self.assertIn("인증", str(hidden.exception))
        self.assertNotIn("hidden", build_json(secret)["csv"])

    def test_root_array_and_selected_columns(self):
        result = build_json('[{"id":"A","value":1},{"id":"B","value":2}]', columns=["id"])
        self.assertEqual(result["selector"], "$")
        self.assertEqual(result["rows"], [["A"], ["B"]])
        text = io.StringIO(result["csv"])
        self.assertEqual(list(csv.reader(text)), [["id"], ["A"], ["B"]])

    def test_one_object_sample_also_reads_a_full_list(self):
        result = build_json('{"name":"연필","price":1000,"api_key":"secret-value"}')
        self.assertEqual(result["selector"], "$")
        self.assertEqual(result["columns"], ["name", "price"])
        self.assertEqual(result["rows"], [["연필", "1000"]])
        self.assertNotIn("secret-value", result["code"])
        collect = execute(result["code"])["collect"]
        self.assertEqual(collect('{"name":"연필","price":1000}').values.tolist(), [["연필", "1000"]])
        listed = collect('[{"name":"연필","price":1000},{"name":"노트","price":5000}]')
        self.assertEqual(listed.values.tolist(), [["연필", "1000"], ["노트", "5000"]])


class CodegenTests(unittest.TestCase):
    def test_contract_and_separated_scripts(self):
        rows = assert_contract()
        self.assertEqual(rows["file_save"]["required"], ["file_nm"])
        self.assertEqual(rows["click_element"]["required"], ["by", "identifier"])
        parsed = build_json('{"items":[{"name":"연필","price":"1000"},{"name":"연필","price":"1000"},{"name":"노트","price":"5000"}]}')
        job = build_job({
            "role": "PY",
            "method": "GET",
            "params": ["startDt", "org"],
            "columns": parsed["columns"],
            "sample_rows": parsed["rows"],
            "pandas": ["numeric", "dedupe", "sort"],
            "json_code": parsed["code"],
            "question": "get 입수",
            "job": "sample",
            "filename": "{job}_{day}",
        })
        self.assertIn("date.today().strftime", job["code"])
        self.assertIn("requests.request", job["code"])
        self.assertNotIn("api_key", job["code"])
        self.assertIn("'org': ''", job["code"])
        self.assertNotIn("das_common", job["code"])
        self.assertEqual(job["rows"], [["노트", "5000"], ["연필", "1000"]])
        namespace = execute(job["code"])
        frame = namespace["transform"](namespace["collect"]('{"items":[{"name":"연필","price":"1000"},{"name":"노트","price":"5000"}]}'))
        self.assertEqual(frame["name"].tolist(), ["노트", "연필"])
        valid = build_job({
            "role": "VALID",
            "steps": [
                {"call": "set_input_value", "by": "id", "identifier": "query", "value": "연필"},
                {"call": "click_element", "by": "css", "identifier": "#go"},
                {"call": "file_save"},
            ],
            "pandas": ["dedupe"],
            "columns": ["name"],
            "sample_rows": [["연필"], ["연필"]],
        })
        self.assertNotIn("import requests", valid["code"])
        self.assertIn("from das_common import das_common", valid["code"])
        tree = ast.parse(valid["code"])
        calls = [
            node.func.attr for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "common"
        ]
        self.assertEqual(calls, ["set_input_value", "click_element", "file_save"])
        with self.assertRaises(ValueError):
            build_job({"role": "VALID", "steps": [{"call": "click_magic", "by": "id", "identifier": "a"}]})
        self.drive_valid_script(valid["code"])
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "job": "con"})

    def drive_valid_script(self, source):
        """Run generated VALID code against stand-ins. No browser and no agency site."""
        by_mod = types.ModuleType("selenium.webdriver.common.by")

        class By:
            ID = "id"
            CLASS_NAME = "class"
            CSS_SELECTOR = "css"
            NAME = "name"
            XPATH = "xpath"

        by_mod.By = By
        das = types.ModuleType("das_common")
        calls = []

        class das_common:
            def __init__(self, target_url, down_path, headless=True, removefile=False):
                calls.append(("init", target_url, down_path, headless, removefile))

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                calls.append(("exit",))
                return False

            def set_input_value(self, by, identifier, value):
                calls.append(("set_input_value", by, identifier, value))

            def click_element(self, by, identifier):
                calls.append(("click_element", by, identifier))

            def file_save(self, file_nm, down_path=None):
                calls.append(("file_save", file_nm, down_path))
                return True

            @staticmethod
            def get_latest_downloaded_file(down_path):
                folder = Path(down_path)
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / "latest.csv"
                path.write_text("name\n연필\n연필\n", encoding="utf-8-sig")
                return str(path)

        das.das_common = das_common
        names = [
            "selenium",
            "selenium.webdriver",
            "selenium.webdriver.common",
            "selenium.webdriver.common.by",
            "das_common",
        ]
        previous = {name: sys.modules.get(name) for name in names}
        sys.modules["selenium"] = types.ModuleType("selenium")
        webdriver = types.ModuleType("selenium.webdriver")

        def Chrome(*_args, **_kwargs):
            raise AssertionError("chrome")

        webdriver.Chrome = Chrome
        sys.modules["selenium.webdriver"] = webdriver
        sys.modules["selenium.webdriver.common"] = types.ModuleType("selenium.webdriver.common")
        sys.modules["selenium.webdriver.common.by"] = by_mod
        sys.modules["das_common"] = das
        cwd = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as folder, chdir(folder):
                execute(source)["main"]()
                if "_parsed.csv" in source:
                    parsed = list(Path(folder, "download").glob("*_parsed.csv"))
                    self.assertEqual(len(parsed), 1)
                    self.assertEqual(parsed[0].read_text(encoding="utf-8-sig").count("연필"), 1)
        finally:
            os.chdir(cwd)
            for name, module in previous.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(calls[0][1:], ("https://example.invalid/api", "download", True, False))
        if "set_input_value" in source:
            self.assertIn(("set_input_value", "id", "query", "연필"), calls)
        if "click_element" in source:
            self.assertIn(("click_element", "css", "#go"), calls)
        self.assertTrue(any(item[0] == "file_save" and item[1].startswith("sample_") and item[2] == "download" for item in calls))
        self.assertIn(("exit",), calls)
        return calls

    def test_file_save_uses_the_download_path_without_chrome(self):
        job = build_job({"role": "VALID", "steps": [{"call": "file_save"}], "job": "sample"})
        code = job["code"]
        self.assertIn("common.file_save(file_nm=file_nm, down_path=down_path)", code)
        self.assertIn("down_path = 'download'", code)
        self.assertNotIn("webdriver.Chrome", code)
        self.assertNotIn("chromedriver", code)
        self.assertTrue(any("file_save" in note and "webdriver.Chrome" in note for note in job["notes"]))
        calls = self.drive_valid_script(code)
        saved = [item for item in calls if item[0] == "file_save"]
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0][1].startswith("sample_"))
        self.assertEqual(saved[0][2], "download")
        self.assertNotIn("chrome", [item[0] for item in calls])

    def test_valid_context_closes_when_a_step_fails(self):
        job = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "searchBtn"}],
            "job": "sample",
        })
        code = job["code"]
        self.assertIn("with das_common(target_url, down_path, headless=True, removefile=False) as common:", code)
        self.assertIn("단계 오류가 나도 with 블록이 공통 객체를 종료합니다.", code)
        self.assertNotIn("webdriver.Chrome", code)
        self.assertTrue(any("공통 객체를 종료" in note for note in job["notes"]))
        by_mod = types.ModuleType("selenium.webdriver.common.by")

        class By:
            ID = "id"

        by_mod.By = By
        das = types.ModuleType("das_common")
        calls = []

        class das_common:
            def __init__(self, target_url, down_path, headless=True, removefile=False):
                calls.append(("init", target_url, down_path, headless))

            def __enter__(self):
                calls.append(("enter",))
                return self

            def __exit__(self, *_exc):
                calls.append(("exit",))
                return False

            def click_element(self, by, identifier):
                calls.append(("click_element", by, identifier))
                raise RuntimeError("단계 오류")

        das.das_common = das_common
        webdriver = types.ModuleType("selenium.webdriver")

        def Chrome(*_args, **_kwargs):
            raise AssertionError("chrome")

        webdriver.Chrome = Chrome
        names = ["selenium", "selenium.webdriver", "selenium.webdriver.common", "selenium.webdriver.common.by", "das_common"]
        previous = {name: sys.modules.get(name) for name in names}
        sys.modules["selenium"] = types.ModuleType("selenium")
        sys.modules["selenium.webdriver"] = webdriver
        sys.modules["selenium.webdriver.common"] = types.ModuleType("selenium.webdriver.common")
        sys.modules["selenium.webdriver.common.by"] = by_mod
        sys.modules["das_common"] = das
        try:
            with self.assertRaises(RuntimeError) as raised:
                execute(code)["main"]()
            self.assertIn("단계 오류", str(raised.exception))
        finally:
            for name, module in previous.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual([item[0] for item in calls], ["init", "enter", "click_element", "exit"])
        self.assertEqual(calls[2][1:], ("id", "searchBtn"))

    def test_missing_required_argument_holds_without_chrome(self):
        with self.assertRaises(ValueError) as missing_by:
            build_job({
                "role": "VALID",
                "steps": [{"call": "click_element", "identifier": "searchBtn"}],
                "job": "sample",
            })
        self.assertIn("click_element의 필수 인자 by가 없습니다", str(missing_by.exception))
        self.assertIn("webdriver.Chrome 호출은 만들지 않습니다", str(missing_by.exception))
        self.assertNotIn("webdriver.Chrome(", str(missing_by.exception))
        with self.assertRaises(ValueError) as missing_id:
            build_job({"role": "VALID", "steps": [{"call": "click_element", "by": "id"}], "job": "sample"})
        self.assertIn("identifier", str(missing_id.exception))
        self.assertNotIn("필수 인자 by", str(missing_id.exception))
        with self.assertRaises(ValueError) as missing_value:
            build_job({
                "role": "VALID",
                "steps": [{"call": "set_input_value", "by": "id", "identifier": "query"}],
                "job": "sample",
            })
        self.assertIn("value", str(missing_value.exception))
        with self.assertRaises(ValueError) as missing_text:
            build_job({
                "role": "VALID",
                "steps": [{"call": "select_dropdown_by_text", "by": "name", "identifier": "kind"}],
                "job": "sample",
            })
        self.assertIn("text", str(missing_text.exception))
        with self.assertRaises(ValueError) as bad_by:
            build_job({
                "role": "VALID",
                "steps": [{"call": "click_element", "by": "tag", "identifier": "button"}],
                "job": "sample",
            })
        self.assertIn("요소 위치", str(bad_by.exception))
        self.assertNotIn("webdriver.Chrome(", str(bad_by.exception))
        with self.assertRaises(ValueError) as chrome:
            audit("from selenium import webdriver\nwebdriver.Chrome()\n", "VALID")
        self.assertIn("webdriver.Chrome 호출은 만들지 않습니다", str(chrome.exception))
        job = build_job({"role": "VALID", "steps": [{"call": "file_save"}], "job": "sample"})
        self.assertIn("common.file_save(file_nm=file_nm, down_path=down_path)", job["code"])
        self.assertNotIn("webdriver.Chrome(", job["code"])
        self.assertTrue(any("webdriver.Chrome 호출은 만들지 않습니다" in note for note in job["notes"]))

    def test_missing_valid_module_uses_the_script_copy(self):
        from engine.common_contract import CommonContract, contract_source

        path, origin = contract_source(Path("/das"))
        self.assertEqual(origin, "script")
        self.assertTrue(path.as_posix().endswith("script/das_common.py"))
        job = build_job({"role": "VALID", "steps": [{"call": "file_save"}], "job": "sample"})
        joined = " ".join(job["notes"])
        self.assertIn("VALID/das_common.py는 없습니다", joined)
        self.assertIn("script/das_common.py", joined)
        self.assertNotIn("VALID/das_common.py 정의를 사용", joined)
        absent = CommonContract(Path("/das"))
        example = absent.suggest("VALID 클릭", "", "VALID")["example"]
        self.assertIn("script/das_common.py", example)
        self.assertIn("VALID/das_common.py는 없습니다", example)
        self.assertNotIn("VALID/das_common.py 실제 정의", example)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            chosen = root / "VALID" / "das_common.py"
            chosen.parent.mkdir()
            chosen.write_bytes((ROOT / "script" / "das_common.py").read_bytes())
            found, kind = contract_source(root)
            self.assertEqual(kind, "valid")
            self.assertEqual(found, chosen)
            text = CommonContract(root).suggest("VALID 파일 저장", "", "VALID")["example"]
            self.assertIn("VALID/das_common.py 실제 정의", text)
            self.assertNotIn("script/das_common.py", text)

    def test_sort_by_a_chosen_column_and_direction(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "columns": ["name", "price"],
            "sample_rows": [["연필", "1000"], ["노트", "5000"], ["지우개", "300"]],
            "pandas": ["numeric", "sort"],
            "sort": {"column": "price", "descending": True},
            "json_code": source,
        })
        self.assertEqual([row[0] for row in job["rows"]], ["노트", "연필", "지우개"])
        self.assertIn("by=['price'], ascending=False", job["code"])
        import pandas as pd
        frame = execute(job["code"])["transform"](pd.DataFrame({"name": ["연필", "노트"], "price": ["1000", "5000"]}))
        self.assertEqual(frame["name"].tolist(), ["노트", "연필"])
        upward = build_job({
            "role": "PY",
            "columns": ["name", "price"],
            "sample_rows": [["연필", "1000"], ["지우개", "300"]],
            "pandas": ["numeric", "sort"],
            "sort": {"column": "price", "descending": False},
            "json_code": source,
        })
        self.assertEqual([row[0] for row in upward["rows"]], ["지우개", "연필"])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "pandas": ["sort"],
                "sort": {"column": "missing", "descending": False},
                "json_code": source,
            })

    def test_flatten_json_object_column_and_drop_secrets(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "columns": ["name", "meta"],
            "sample_rows": [
                ["연필", '{"color":"빨강","size":"s","api_key":"hidden","tags":["a"]}'],
                ["노트", '{"color":"파랑"}'],
            ],
            "flatten": {"column": "meta"},
            "json_code": source,
        })
        self.assertEqual(job["columns"], ["name", "meta.color", "meta.size"])
        self.assertEqual(job["rows"], [["연필", "빨강", "s"], ["노트", "파랑", ""]])
        self.assertNotIn("hidden", job["csv"])
        self.assertNotIn("api_key", job["code"])
        import pandas as pd
        frame = execute(job["code"])["transform"](pd.DataFrame({
            "name": ["연필"],
            "meta": ['{"color":"빨강","size":"s"}'],
        }))
        self.assertEqual(list(frame.columns), ["name", "meta.color", "meta.size"])
        self.assertEqual(frame.values.tolist(), [["연필", "빨강", "s"]])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name", "meta"],
                "sample_rows": [["연필", "빨강"]],
                "flatten": {"column": "meta"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["meta", "meta.color"],
                "sample_rows": [['{"color":"빨강"}', "old"]],
                "flatten": "meta",
                "json_code": source,
            })

    def test_count_rows_by_column_and_reject_a_count_column(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        counted = build_job({
            "role": "PY",
            "columns": ["name", "price"],
            "sample_rows": [["연필", "1000"], ["노트", "5000"], ["연필", "1200"], ["", "300"]],
            "count": {"column": "name"},
            "json_code": source,
        })
        self.assertEqual(counted["columns"], ["name", "건수"])
        self.assertEqual(counted["rows"], [["연필", "2"], ["노트", "1"], ["", "1"]])
        self.assertIn("pandas_count", counted["code"])
        self.assertNotIn("api_key", counted["code"])
        import pandas as pd
        frame = execute(counted["code"])["transform"](pd.DataFrame({
            "name": ["연필", None, "노트", "연필"],
            "price": ["1", "2", "3", "4"],
        }))
        self.assertEqual(list(frame.columns), ["name", "건수"])
        self.assertEqual(frame.values.tolist(), [["연필", 2], ["", 1], ["노트", 1]])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name", "건수"],
                "sample_rows": [["연필", "1"]],
                "count": {"column": "name"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "count": "api_key",
                "json_code": source,
            })

    def test_split_divides_one_column_without_a_sum(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "columns": ["name", "code"],
            "sample_rows": [["연필-문구", "01"], ["01", "02"], ["a-b-c", "03"]],
            "split": {"column": "name", "sep": "-"},
            "json_code": source,
        })
        self.assertEqual(job["columns"], ["name", "name_2", "code"])
        self.assertEqual(job["rows"], [["연필", "문구", "01"], ["01", "", "02"], ["a", "b-c", "03"]])
        self.assertIn("pandas_split(frame, 'name', '-')", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        import pandas as pd
        frame = execute(job["code"])["transform"](pd.DataFrame({
            "name": ["연필-문구", "01", "a.b", None],
            "code": ["01", "02", "03", "04"],
        }))
        self.assertEqual(list(frame.columns), ["name", "name_2", "code"])
        self.assertEqual(frame["name"].tolist(), ["연필", "01", "a.b", ""])
        self.assertEqual(frame["name_2"].tolist(), ["문구", "", "", ""])
        self.assertEqual(frame["code"].tolist(), ["01", "02", "03", "04"])
        dotted = build_job({
            "role": "PY",
            "columns": ["name"],
            "sample_rows": [["a.b"]],
            "split": {"column": "name", "sep": "."},
            "json_code": source,
        })
        self.assertEqual(dotted["rows"], [["a", "b"]])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name", "name_2"],
                "sample_rows": [["연필", "있음"]],
                "split": {"column": "name", "sep": "-"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "split": {"column": "missing", "sep": "-"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "split": {"column": "name", "sep": "--"},
                "json_code": source,
            })
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        extra = html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0]
        self.assertIn('id="nocodeSplitColumn"', extra)
        main = html.split('class="nocodeChecks"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("nocodeSplitColumn", main)

    def test_replace_changes_one_column_without_a_sum(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "columns": ["name", "code"],
            "sample_rows": [["연필", "01"], ["서울시", "02"]],
            "replace": {"column": "name", "old": "시", "new": ""},
            "json_code": source,
        })
        self.assertEqual(job["rows"], [["연필", "01"], ["서울", "02"]])
        self.assertIn("pandas_replace(frame, 'name', '시', '')", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        import pandas as pd
        frame = execute(job["code"])["transform"](pd.DataFrame({
            "name": ["연필", "서울시", "a.b", None],
            "code": ["01", "02", "03", "04"],
        }))
        self.assertEqual(frame["name"].tolist(), ["연필", "서울", "a.b", ""])
        self.assertEqual(frame["code"].tolist(), ["01", "02", "03", "04"])
        dotted = build_job({
            "role": "PY",
            "columns": ["name"],
            "sample_rows": [["a.b"]],
            "replace": {"column": "name", "old": ".", "new": "-"},
            "json_code": source,
        })
        self.assertEqual(dotted["rows"], [["a-b"]])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "replace": {"column": "missing", "old": "연", "new": "샤"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "replace": {"column": "name", "old": "password", "new": "x"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "replace": {"column": "name", "old": "", "new": "x"},
                "json_code": source,
            })
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        extra = html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0]
        self.assertIn('id="nocodeReplaceColumn"', extra)
        main = html.split('class="nocodeChecks"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("nocodeReplaceColumn", main)

    def test_strip_trims_one_column_without_a_sum(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "columns": ["name", "code"],
            "sample_rows": [[" 연필 ", " 01 "], ["연 필", "02"]],
            "strip": {"column": "name"},
            "json_code": source,
        })
        self.assertEqual(job["rows"], [["연필", " 01 "], ["연 필", "02"]])
        self.assertIn("pandas_strip(frame, 'name')", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        import pandas as pd
        frame = execute(job["code"])["transform"](pd.DataFrame({
            "name": [" 연필 ", "연 필", None],
            "code": [" 01 ", "02", " 03 "],
        }))
        self.assertEqual(frame["name"].tolist(), ["연필", "연 필", ""])
        self.assertEqual(frame["code"].tolist(), [" 01 ", "02", " 03 "])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "strip": "missing",
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "strip": "api_key",
                "json_code": source,
            })
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        extra = html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0]
        self.assertIn('id="nocodeStripColumn"', extra)
        main = html.split('class="nocodeChecks"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("nocodeStripColumn", main)
        self.assertNotIn("pandas_sum", html)

    def test_keep_rows_by_column_text_and_drop_blanks(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        kept = build_job({
            "role": "PY",
            "columns": ["name", "price"],
            "sample_rows": [["연필", "1000"], ["노트", "5000"], ["", "3000"]],
            "keep": {"column": "name", "text": "연"},
            "json_code": source,
        })
        self.assertEqual(kept["rows"], [["연필", "1000"]])
        self.assertIn("pandas_keep", kept["code"])
        self.assertNotIn("api_key", kept["code"])
        import pandas as pd
        frame = execute(kept["code"])["transform"](pd.DataFrame({
            "name": ["연필", "노트", None],
            "price": ["1000", "5000", "3000"],
        }))
        self.assertEqual(frame["name"].tolist(), ["연필"])
        blank = build_job({
            "role": "PY",
            "columns": ["name", "price"],
            "sample_rows": [["연필", "1000"], ["", "3000"]],
            "keep": {"column": "name", "text": ""},
            "json_code": source,
        })
        self.assertEqual(blank["rows"], [["연필", "1000"]])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "keep": {"column": "missing", "text": "연"},
                "json_code": source,
            })
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name"],
                "sample_rows": [["연필"]],
                "keep": {"column": "name", "text": "password"},
                "json_code": source,
            })

    def test_invalid_calendar_dates_stay_blank_without_a_sum(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "columns": ["day", "code"],
            "sample_rows": [
                ["20240229", "01"],
                ["20240131", "02"],
                ["2024-03-01", "03"],
                ["2024/12/31", "04"],
                ["20230229", "05"],
                ["20240231", "06"],
            ],
            "pandas": ["dates"],
            "json_code": source,
        })
        self.assertEqual(job["rows"], [
            ["2024-02-29", "01"],
            ["2024-01-31", "02"],
            ["2024-03-01", "03"],
            ["2024-12-31", "04"],
            ["", "05"],
            ["", "06"],
        ])
        self.assertIn("strptime", job["code"])
        self.assertNotIn("to_datetime", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        import pandas as pd
        frame = execute(job["code"])["transform"](pd.DataFrame({
            "day": ["20240229", "20230229", "2024-02-31", "20241301", "01", None, "2024/02/03"],
            "code": ["01", "02", "03", "04", "05", "06", "07"],
        }))
        self.assertEqual(frame["day"].tolist(), ["2024-02-29", "", "", "", "01", "", "2024-02-03"])
        self.assertEqual(frame["code"].tolist(), ["01", "02", "03", "04", "05", "06", "07"])

    def test_slash_date_filename_keeps_leap_day_without_a_folder(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y/%m/%d",
            "base_day": "2024-02-29",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_2024-02-29")
        self.assertNotIn("/", job["filename"])
        self.assertIn("DATE_FORMAT = '%Y/%m/%d'", job["code"])
        self.assertIn("day.replace('/', '-')", job["code"])
        self.assertIn("base_day = date(2024, 2, 29)", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("2024/02/29는 2024-02-29" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["day"], "2024/02/29")
        self.assertEqual(namespace["file_nm"], "sample_2024-02-29")
        self.assertNotIn("/", namespace["file_nm"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-02-29")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        yesterday = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y/%m/%d",
            "base_day": "2024-03-01",
            "day_shift": "-1",
            "json_code": source,
        })
        yesterday_ns = execute(yesterday["code"])
        self.assertEqual(yesterday["filename"], "sample_2024-02-29")
        self.assertEqual(yesterday_ns["day"], "2024/02/29")
        self.assertEqual(yesterday_ns["file_nm"], "sample_2024-02-29")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y/%m/%d",
            "base_day": "2023-02-28",
            "json_code": source,
        })
        self.assertEqual(execute(common["code"])["file_nm"], "sample_2023-02-28")
        january = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{day}_{job}",
            "date_format": "%Y/%m/%d",
            "base_day": "2024-01-01",
            "json_code": source,
        })
        self.assertEqual(execute(january["code"])["file_nm"], "2024-01-01_sample")
        december = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y/%m/%d",
            "base_day": "2024-12-31",
            "json_code": source,
        })
        self.assertEqual(execute(december["code"])["file_nm"], "sample_2024-12-31")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDate"', 1)[1].split("</select>", 1)[0]
        self.assertIn("YYYY/MM/DD", select)
        self.assertNotIn("nocodeDate", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_year_month_filename_keeps_leap_day_as_february(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m",
            "base_day": "2024-02-29",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_202402")
        self.assertIn("DATE_FORMAT = '%Y%m'", job["code"])
        self.assertIn("day = base_day.strftime(DATE_FORMAT)", job["code"])
        self.assertIn("base_day = date(2024, 2, 29)", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("20240229는 202402" in note and "run_day" in note for note in job["notes"]))
        self.assertTrue(any("예시 파일명 · sample_202402" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-02-29")
        self.assertEqual(namespace["day"], "202402")
        self.assertEqual(namespace["file_nm"], "sample_202402")
        self.assertNotEqual(namespace["day"], "20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        yesterday = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y%m",
            "base_day": "2024-03-01",
            "day_shift": "-1",
            "json_code": source,
        })
        yesterday_ns = execute(yesterday["code"])
        self.assertEqual(yesterday["filename"], "sample_202402")
        self.assertEqual(yesterday_ns["day"], "202402")
        self.assertEqual(yesterday_ns["file_nm"], "sample_202402")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y%m",
            "base_day": "2023-02-28",
            "json_code": source,
        })
        self.assertEqual(execute(common["code"])["file_nm"], "sample_202302")
        january = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{day}_{job}",
            "date_format": "%Y%m",
            "base_day": "2024-01-01",
            "json_code": source,
        })
        self.assertEqual(execute(january["code"])["file_nm"], "202401_sample")
        december = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y%m",
            "base_day": "2024-12-31",
            "json_code": source,
        })
        self.assertEqual(execute(december["code"])["file_nm"], "sample_202412")
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "date_format": "YYYYMM", "json_code": source})
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDate"', 1)[1].split("</select>", 1)[0]
        self.assertIn("YYYYMM", select)
        self.assertNotIn("nocodeDate", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_monthly_names_include_leap_february(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-01-15",
            "day_repeat": "monthly",
            "params": ["startDt", "endDt"],
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240115")
        self.assertIn("next_index = base_day.year * 12 + base_day.month", job["code"])
        self.assertIn("'startDt': start_day", job["code"])
        self.assertIn("'endDt': end_day", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("202402" in note and "20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["months"], ["202401", "202402"])
        self.assertEqual(namespace["file_names"], ["sample_202401", "sample_202402"])
        self.assertEqual(namespace["start_day"], "20240101")
        self.assertEqual(namespace["end_day"], "20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240115")
        self.assertIn("202402", namespace["months"])
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        february = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-02-10",
            "day_repeat": "월별",
            "json_code": source,
        })
        february_ns = execute(february["code"])
        self.assertEqual(february_ns["months"], ["202402", "202403"])
        self.assertEqual(february_ns["end_day"], "20240331")
        self.assertEqual(february_ns["file_names"][0], "sample_202402")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-01-15",
            "day_repeat": "monthly",
            "json_code": source,
        })
        common_ns = execute(common["code"])
        self.assertEqual(common_ns["months"], ["202301", "202302"])
        self.assertEqual(common_ns["end_day"], "20230228")
        self.assertNotIn("202402", common_ns["months"])
        december = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-12-01",
            "day_repeat": "monthly",
            "json_code": source,
        })
        december_ns = execute(december["code"])
        self.assertEqual(december_ns["months"], ["202412", "202501"])
        self.assertEqual(december_ns["end_day"], "20250131")
        year_end = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-12-31",
            "day_repeat": "monthly",
            "json_code": source,
        })
        self.assertEqual(execute(year_end["code"])["months"], ["202312", "202401"])
        dashed = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{day}_{job}",
            "date_format": "%Y-%m-%d",
            "base_day": "2024-01-15",
            "day_repeat": "monthly",
            "json_code": source,
        })
        dashed_ns = execute(dashed["code"])
        self.assertEqual(dashed_ns["months"], ["2024-01", "2024-02"])
        self.assertEqual(dashed_ns["file_names"], ["2024-01_sample", "2024-02_sample"])
        self.assertEqual(dashed_ns["end_day"], "2024-02-29")
        plain = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-15",
            "json_code": source,
        })
        self.assertNotIn("months", plain["code"])
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDayRepeat"', 1)[1].split("</select>", 1)[0]
        self.assertIn("달마다", select)
        self.assertNotIn("nocodeDayRepeat", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_daily_names_cover_every_day_of_a_leap_february(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-02-10",
            "day_repeat": "daily",
            "params": ["startDt", "endDt"],
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240210")
        self.assertIn("(period_end - period_start).days + 1", job["code"])
        self.assertIn("'startDt': start_day", job["code"])
        self.assertIn("'endDt': end_day", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("하루씩 29개" in note and "20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["days"][0], "20240201")
        self.assertEqual(namespace["days"][-1], "20240229")
        self.assertEqual(len(namespace["days"]), 29)
        self.assertEqual(len(set(namespace["days"])), 29)
        self.assertIn("20240229", namespace["days"])
        self.assertEqual(namespace["file_names"][0], "sample_20240201")
        self.assertEqual(namespace["file_names"][-1], "sample_20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240210")
        self.assertEqual(namespace["start_day"], "20240201")
        self.assertEqual(namespace["end_day"], "20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        leap_day = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-02-29",
            "day_repeat": "하루씩",
            "json_code": source,
        })
        self.assertEqual(len(execute(leap_day["code"])["days"]), 29)
        common = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-02-10",
            "day_repeat": "daily",
            "json_code": source,
        })
        common_days = execute(common["code"])["days"]
        self.assertEqual(common_days[0], "20230201")
        self.assertEqual(common_days[-1], "20230228")
        self.assertEqual(len(common_days), 28)
        self.assertNotIn("20230229", common_days)
        january = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-15",
            "day_repeat": "daily",
            "json_code": source,
        })
        january_days = execute(january["code"])["days"]
        self.assertEqual(january_days[0], "20240101")
        self.assertEqual(january_days[-1], "20240131")
        self.assertEqual(len(january_days), 31)
        april = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-04-01",
            "day_repeat": "daily",
            "json_code": source,
        })
        self.assertEqual(len(execute(april["code"])["days"]), 30)
        self.assertEqual(execute(april["code"])["file_names"][-1], "sample_20240430")
        december = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-12-31",
            "day_repeat": "daily",
            "json_code": source,
        })
        december_ns = execute(december["code"])
        self.assertEqual(december_ns["days"][0], "20241201")
        self.assertEqual(december_ns["days"][-1], "20241231")
        self.assertEqual(len(december_ns["days"]), 31)
        earlier = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2020-02-01",
            "day_repeat": "daily",
            "json_code": source,
        })
        self.assertEqual(execute(earlier["code"])["days"][-1], "20200229")
        dashed = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{day}_{job}",
            "date_format": "%Y-%m-%d",
            "base_day": "2024-02-10",
            "day_repeat": "daily",
            "json_code": source,
        })
        dashed_ns = execute(dashed["code"])
        self.assertEqual(dashed_ns["days"][0], "2024-02-01")
        self.assertEqual(dashed_ns["days"][-1], "2024-02-29")
        self.assertEqual(dashed_ns["file_names"][0], "2024-02-01_sample")
        self.assertEqual(len(dashed_ns["file_names"]), 29)
        plain = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-02-10",
            "json_code": source,
        })
        self.assertNotIn("file_names", plain["code"])
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "day_repeat": "weekly", "json_code": source})
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDayRepeat"', 1)[1].split("</select>", 1)[0]
        self.assertIn("하루씩", select)
        self.assertNotIn("nocodeDayRepeat", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_query_month_of_a_leap_february_ends_on_february_29(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-02-10",
            "query_range": "month",
            "params": ["startDt", "endDt", "org"],
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240210")
        self.assertIn("start_day = date(base_day.year, base_day.month, 1).strftime(DATE_FORMAT)", job["code"])
        self.assertIn("calendar.monthrange(base_day.year, base_day.month)[1]", job["code"])
        self.assertIn("'startDt': start_day", job["code"])
        self.assertIn("'endDt': end_day", job["code"])
        self.assertIn("'org': ''", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("20240201" in note and "20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-02-10")
        self.assertEqual(namespace["day"], "20240210")
        self.assertEqual(namespace["start_day"], "20240201")
        self.assertEqual(namespace["end_day"], "20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240210")
        self.assertEqual(namespace["PARAMS"]["startDt"], "20240201")
        self.assertEqual(namespace["PARAMS"]["endDt"], "20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        leap_day = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-02-29",
            "query_range": "기준월",
            "json_code": source,
        })
        self.assertEqual(execute(leap_day["code"])["end_day"], "20240229")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-02-10",
            "query_range": "month",
            "json_code": source,
        })
        self.assertEqual(execute(common["code"])["start_day"], "20230201")
        self.assertEqual(execute(common["code"])["end_day"], "20230228")
        january = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-15",
            "query_range": "month",
            "json_code": source,
        })
        self.assertEqual(execute(january["code"])["start_day"], "20240101")
        self.assertEqual(execute(january["code"])["end_day"], "20240131")
        april = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-04-01",
            "query_range": "month",
            "json_code": source,
        })
        self.assertEqual(execute(april["code"])["end_day"], "20240430")
        december = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-12-31",
            "query_range": "month",
            "json_code": source,
        })
        self.assertEqual(execute(december["code"])["start_day"], "20241201")
        self.assertEqual(execute(december["code"])["end_day"], "20241231")
        dashed = build_job({
            "role": "PY",
            "job": "sample",
            "date_format": "%Y-%m-%d",
            "base_day": "2024-02-10",
            "query_range": "month",
            "json_code": source,
        })
        dashed_ns = execute(dashed["code"])
        self.assertEqual(dashed_ns["start_day"], "2024-02-01")
        self.assertEqual(dashed_ns["end_day"], "2024-02-29")
        shifted = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-03-01",
            "day_shift": "-1",
            "query_range": "month",
            "json_code": source,
        })
        shifted_ns = execute(shifted["code"])
        self.assertEqual(shifted_ns["day"], "20240229")
        self.assertEqual(shifted_ns["start_day"], "20240301")
        self.assertEqual(shifted_ns["end_day"], "20240331")
        plain = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-02-10",
            "params": ["startDt"],
            "json_code": source,
        })
        self.assertIn("'startDt': day", plain["code"])
        self.assertNotIn("start_day", plain["code"])
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "query_range": "year", "json_code": source})
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeQueryRange"', 1)[1].split("</select>", 1)[0]
        self.assertIn("기준월", select)
        self.assertNotIn("nocodeQueryRange", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_previous_year_of_leap_day_is_february_28(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-02-29",
            "day_shift": "prev-year",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20230228")
        self.assertIn("calendar.monthrange(base_day.year - 1, base_day.month)[1]", job["code"])
        self.assertIn("run_day = date.today()", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("전년 같은 날 20230228" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-02-29")
        self.assertEqual(namespace["day"], "20230228")
        self.assertEqual(namespace["file_nm"], "sample_20230228")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        same = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-03-15",
            "day_shift": "last-year",
            "json_code": source,
        })
        self.assertEqual(execute(same["code"])["file_nm"], "sample_20230315")
        new_year = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-01",
            "day_shift": "prev-year",
            "json_code": source,
        })
        self.assertEqual(execute(new_year["code"])["file_nm"], "sample_20230101")
        earlier = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2020-02-29",
            "day_shift": "prev-year",
            "json_code": source,
        })
        self.assertEqual(execute(earlier["code"])["file_nm"], "sample_20190228")
        plain = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-02-28",
            "day_shift": "prev-year",
            "json_code": source,
        })
        self.assertEqual(execute(plain["code"])["file_nm"], "sample_20220228")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDayShift"', 1)[1].split("</select>", 1)[0]
        self.assertIn("전년 같은 날", select)
        self.assertNotIn("nocodeDayShift", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_this_month_end_of_a_leap_february_is_february_29(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-02-10",
            "day_shift": "this-month",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240229")
        self.assertIn("calendar.monthrange(base_day.year, base_day.month)[1]", job["code"])
        self.assertIn("run_day = date.today()", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("당월 말일 20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-02-10")
        self.assertEqual(namespace["day"], "20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        leap_end = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-02-29",
            "day_shift": "current-month",
            "json_code": source,
        })
        self.assertEqual(execute(leap_end["code"])["file_nm"], "sample_20240229")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-02-10",
            "day_shift": "this-month",
            "json_code": source,
        })
        self.assertEqual(execute(common["code"])["file_nm"], "sample_20230228")
        january = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-15",
            "day_shift": "this-month",
            "json_code": source,
        })
        self.assertEqual(execute(january["code"])["file_nm"], "sample_20240131")
        april = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-04-01",
            "day_shift": "this-month",
            "json_code": source,
        })
        self.assertEqual(execute(april["code"])["file_nm"], "sample_20240430")
        december = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-12-01",
            "day_shift": "this-month",
            "json_code": source,
        })
        self.assertEqual(execute(december["code"])["file_nm"], "sample_20241231")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDayShift"', 1)[1].split("</select>", 1)[0]
        self.assertIn("당월 말일", select)
        self.assertNotIn("nocodeDayShift", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_previous_month_end_of_a_leap_march_is_february_29(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-03-15",
            "day_shift": "prev-month",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240229")
        self.assertIn("base_day = date(2024, 3, 15)", job["code"])
        self.assertIn("day = (date(base_day.year, base_day.month, 1) - timedelta(days=1)).strftime(DATE_FORMAT)", job["code"])
        self.assertIn("run_day = date.today()", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("전월 말일 20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-03-15")
        self.assertEqual(namespace["day"], "20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        march_end = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-03-31",
            "day_shift": "month-end",
            "json_code": source,
        })
        self.assertEqual(execute(march_end["code"])["file_nm"], "sample_20240229")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-03-01",
            "day_shift": "prev-month",
            "json_code": source,
        })
        self.assertEqual(execute(common["code"])["file_nm"], "sample_20230228")
        year_end = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-10",
            "day_shift": "prev-month",
            "json_code": source,
        })
        self.assertEqual(execute(year_end["code"])["file_nm"], "sample_20231231")
        april = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-05-31",
            "day_shift": "prev-month",
            "json_code": source,
        })
        self.assertEqual(execute(april["code"])["file_nm"], "sample_20240430")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        select = html.split('id="nocodeDayShift"', 1)[1].split("</select>", 1)[0]
        self.assertIn("전월 말일", select)
        self.assertNotIn("nocodeDayShift", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])

    def test_yesterday_of_a_leap_base_day_is_february_29(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-03-01",
            "day_shift": "-1",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240229")
        self.assertIn("base_day = date(2024, 3, 1)", job["code"])
        self.assertIn("day = (base_day - timedelta(days=1)).strftime(DATE_FORMAT)", job["code"])
        self.assertIn("run_day = date.today()", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("어제 20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-03-01")
        self.assertEqual(namespace["day"], "20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        year_end = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-01-01",
            "day_shift": "yesterday",
            "json_code": source,
        })
        self.assertEqual(execute(year_end["code"])["day"], "20231231")
        self.assertEqual(execute(year_end["code"])["file_nm"], "sample_20231231")
        common = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2023-03-01",
            "day_shift": -1,
            "json_code": source,
        })
        self.assertEqual(execute(common["code"])["file_nm"], "sample_20230228")
        same = build_job({
            "role": "PY",
            "job": "sample",
            "base_day": "2024-03-01",
            "json_code": source,
        })
        self.assertIn("day = base_day.strftime(DATE_FORMAT)", same["code"])
        self.assertNotIn("timedelta", same["code"])
        self.assertEqual(execute(same["code"])["file_nm"], "sample_20240301")
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "day_shift": "2", "json_code": source})
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="nocodeDayShift"', html)
        self.assertNotIn("nocodeDayShift", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])
        main = html.split('class="nocodeChecks"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("nocodeDayShift", main)

    def test_base_day_stays_apart_from_today_and_keeps_leap_day(self):
        source = "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
        job = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{job}_{day}",
            "date_format": "%Y%m%d",
            "base_day": "2024-02-29",
            "json_code": source,
        })
        self.assertEqual(job["filename"], "sample_20240229")
        self.assertIn("run_day = date.today()", job["code"])
        self.assertIn("base_day = date(2024, 2, 29)", job["code"])
        self.assertIn("day = base_day.strftime(DATE_FORMAT)", job["code"])
        self.assertNotIn("\nday = date.today()", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        self.assertTrue(any("업무 기준일 20240229" in note and "run_day" in note for note in job["notes"]))
        namespace = execute(job["code"])
        self.assertEqual(namespace["base_day"].isoformat(), "2024-02-29")
        self.assertEqual(namespace["day"], "20240229")
        self.assertEqual(namespace["file_nm"], "sample_20240229")
        self.assertNotEqual(namespace["run_day"], namespace["base_day"])
        dashed = build_job({
            "role": "PY",
            "job": "sample",
            "filename": "{day}_{job}",
            "date_format": "%Y-%m-%d",
            "base_day": "20240229",
            "json_code": source,
        })
        dashed_ns = execute(dashed["code"])
        self.assertEqual(dashed_ns["day"], "2024-02-29")
        self.assertEqual(dashed_ns["file_nm"], "2024-02-29_sample")
        plain = build_job({"role": "PY", "job": "sample", "json_code": source})
        self.assertIn("date.today().strftime", plain["code"])
        self.assertNotIn("base_day", plain["code"])
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "base_day": "2023-02-29", "json_code": source})
        with self.assertRaises(ValueError):
            build_job({"role": "PY", "base_day": "20240231", "json_code": source})
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="nocodeBaseDay"', html)
        self.assertNotIn("nocodeBaseDay", html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0])
        main = html.split('class="nocodeChecks"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("nocodeBaseDay", main)

    def test_blank_dates_warn_and_keep_the_source_file(self):
        page = (
            "<table><tr><th>day</th><th>code</th></tr>"
            "<tr><td>20240102</td><td>01</td></tr>"
            "<tr><td>20240229</td><td>02</td></tr>"
            "<tr><td>20240301</td><td>03</td></tr>"
            "<tr><td>20240401</td><td>04</td></tr>"
            "<tr><td>20240231</td><td>05</td></tr>"
            "</table>"
        )
        parsed = build_html(page)
        job = build_job({
            "role": "PY",
            "source": "html",
            "html_code": parsed["code"],
            "columns": parsed["columns"],
            "sample_rows": parsed["rows"],
            "pandas": ["dates"],
            "job": "sample",
        })
        self.assertTrue(any(
            "1건" in note and "빈 칸이 됩니다" in note and "원본 파일은 덮어쓰지 않습니다" in note
            for note in job["notes"]
        ))
        self.assertIn("save_new_csv", job["code"])
        self.assertIn("원본 파일은 덮어쓰지 않습니다", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn(".sum(", job["code"])
        kept = build_job({
            "role": "PY",
            "columns": ["day", "code"],
            "sample_rows": [["20240102", "01"], ["20240229", "02"], ["20240301", "03"], ["20240401", "04"]],
            "pandas": ["dates"],
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        self.assertFalse(any("빈 칸이 됩니다" in note for note in kept["notes"]))
        import pandas as pd
        origin = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as folder, chdir(folder):
                source = Path("input.html")
                source.write_text(page, encoding="utf-8")
                before = source.read_bytes()
                execute(job["code"])["main"]()
                self.assertEqual(source.read_bytes(), before)
                saved = list(Path("crawled").glob("*.csv"))
                self.assertEqual(len(saved), 1)
                stored = saved[0].read_text(encoding="utf-8-sig")
                self.assertIn("2024-01-02", stored)
                self.assertIn("01", stored)
                with self.assertRaises(RuntimeError) as raised:
                    execute(job["code"])["save_new_csv"](pd.DataFrame({"day": ["20240231"]}), source, source)
                self.assertIn("원본 파일은 덮어쓰지 않습니다", str(raised.exception))
                self.assertEqual(source.read_bytes(), before)
        finally:
            os.chdir(origin)

    def test_extra_pandas_steps_and_editor_merge_keep_user_code(self):
        parsed = build_json(
            '{"items":[{"name":"노트","day":"20240203","price":"5000"},{"name":"연필","day":"20240102","price":"1000"}]}'
        )
        job = build_job({
            "role": "PY",
            "columns": parsed["columns"],
            "sample_rows": parsed["rows"],
            "pandas": ["dates", "fill", "rename"],
            "rename": [{"from": "price", "to": "amount"}],
            "json_code": parsed["code"],
            "params": ["startDt"],
        })
        self.assertIn("pandas_dates", job["code"])
        self.assertIn("fillna('')", job["code"])
        self.assertIn("'price': 'amount'", job["code"])
        import pandas as pd
        namespace = execute(job["code"])
        frame = namespace["transform"](pd.DataFrame({
            "name": ["연필", None],
            "day": ["20240102", "20240203"],
            "price": ["1000", None],
        }))
        self.assertIn("amount", list(frame.columns))
        self.assertEqual(frame["name"].tolist()[1], "")
        self.assertEqual(frame["day"].tolist(), ["2024-01-02", "2024-02-03"])
        with self.assertRaises(ValueError):
            build_job({
                "role": "PY",
                "columns": ["name", "price"],
                "sample_rows": [["연필", "1000"]],
                "pandas": ["rename"],
                "rename": [{"from": "name", "to": "price"}],
                "json_code": "def collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
            })
        base = '"""업무"""\n# 유지\nimport os\n\ndef collect(text):\n    return "old"\n\ndef helper():\n    return 1\n\ndef main():\n    return helper()\n'
        merged = merge_sources(base, job["code"])
        self.assertIn('"""업무"""', merged["code"])
        self.assertIn("# 유지", merged["code"])
        self.assertIn("def helper()", merged["code"])
        self.assertIn("return helper()", merged["code"])
        self.assertIn('return "old"', merged["code"])
        self.assertIn("def helper()", merged["code"])
        self.assertIn("return helper()", merged["code"])
        self.assertEqual(merged["code"].count("def main("), 1)
        self.assertEqual(merged["replaced"], [])
        self.assertIn("유지", " ".join(merged["notes"]))
        self.assertIn("diff", merged)
        compile(merged["code"], "merged.py", "exec")
        fresh = merge_sources("def helper():\n    return 1\n", job["code"])
        self.assertIn("def helper()", fresh["code"])
        self.assertIn("def main(", fresh["code"])
        self.assertIn("requests.request", fresh["code"])
        compile(fresh["code"], "merged.py", "exec")
        again = merge_sources(fresh["code"], job["code"])
        self.assertEqual(again["code"].count("def collect("), 1)
        self.assertEqual(again["code"].count("def main("), 1)
        self.assertIn("def helper()", again["code"])
        compile(again["code"], "merged.py", "exec")
        loose = merge_sources("def broken(:\n", job["code"])
        self.assertTrue(loose["preserved"])
        self.assertIn("def broken(", loose["code"])
        self.assertNotIn("# def broken", loose["code"])
        self.assertNotIn("def collect(", loose["code"])
        self.assertIn("그대로", " ".join(loose["notes"]))

    def test_merge_preserves_parser_constants_and_blocks_collisions(self):
        html = '<select id="region"><option value="01">서울</option></select>'
        parsed = build_html(html)
        base = "keep = 1\n"
        merged = merge_sources(base, parsed["code"])
        self.assertFalse(merged["held"])
        self.assertIn("keep = 1", merged["code"])
        self.assertIn("SELECTOR =", merged["code"])
        self.assertIn("COLUMNS =", merged["code"])
        namespace = execute(merged["code"])
        self.assertEqual(namespace["collect"](html).values.tolist(), parsed["rows"])
        conflicting = "SELECTOR = '#other'\n"
        held = merge_sources(conflicting, parsed["code"])
        self.assertTrue(held["held"])
        self.assertEqual(held["code"], conflicting)

    def test_learned_recipes_drop_secrets_and_keep_domains_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "requests.get", 3, 4, "[]", json.dumps(["agency/a.py:10"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:hidden", 2, 2, json.dumps("password = secret"), json.dumps(["agency/b.py:4"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("VALID", "body:sample:click", 2, 2, json.dumps("common.click_element(by, identifier)"), json.dumps(["VALID/agency/c.py:8"])),
                )
            py_items = similar(path, "PY", "get 입수")
            self.assertTrue(py_items[0]["learned"])
            self.assertNotIn("password", "\n".join(item["code"] for item in py_items))
            valid_items = similar(path, "VALID", "클릭")
            self.assertTrue(any(item["learned"] for item in valid_items))
            self.assertNotIn("requests.get", "\n".join(item["code"] for item in valid_items if item["learned"]))

    def test_learned_valid_arguments_must_match_das_common(self):
        def recipes(path, rows):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                for agencies, name, code in rows:
                    db.execute(
                        "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                        ("VALID", f"body:sample:{name}", agencies, 2, json.dumps(code), json.dumps([f"VALID/agency/{name}.py:1"])),
                    )

        with tempfile.TemporaryDirectory() as folder:
            matched = Path(folder) / "matched.db"
            recipes(matched, [
                (8, "click", "common.click_element(by, identifier)"),
                (7, "typed", "common.click_element(By.ID, 'searchBtn')"),
                (6, "save", "common.file_save(file_nm=file_nm, down_path=down_path)"),
                (5, "wait", "common.click_element(by, identifier, timeout=10)"),
                (4, "locator", "common.click_element(locator)"),
            ])
            rejected = Path(folder) / "rejected.db"
            recipes(rejected, [
                (8, "click", "common.click_element(by, identifier)"),
                (7, "swapped", "common.click_element(identifier, by)"),
                (6, "renamed", "common.file_save(name=file_nm)"),
                (5, "chrome", "webdriver.Chrome()\ncommon.click_element(by, identifier)"),
            ])
            kept = similar(matched, "VALID", "")
            dropped = similar(rejected, "VALID", "")
        learned = "\n".join(item["code"] for item in kept if item["learned"])
        self.assertIn("common.click_element(by, identifier)", learned)
        self.assertIn("common.click_element(By.ID, 'searchBtn')", learned)
        self.assertIn("common.file_save(file_nm=file_nm, down_path=down_path)", learned)
        self.assertIn("timeout=10", learned)
        self.assertNotIn("locator", learned)
        rejected_learned = "\n".join(item["code"] for item in dropped if item["learned"])
        self.assertEqual(rejected_learned, "common.click_element(by, identifier)")
        self.assertNotIn("webdriver.Chrome", "\n".join(item["code"] for item in kept + dropped))
        self.assertTrue(any(item["code"].startswith("common.click_element") and not item["learned"] for item in kept))

    def test_learned_valid_import_stays_on_das_common(self):
        def recipes(path, rows):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                for agencies, name, code in rows:
                    db.execute(
                        "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                        ("VALID", f"body:sample:{name}", agencies, 2, json.dumps(code), json.dumps([f"VALID/agency/{name}.py:1"])),
                    )

        click = "from das_common import das_common\ncommon.click_element(by, identifier)"
        with tempfile.TemporaryDirectory() as folder:
            matched = Path(folder) / "matched.db"
            recipes(matched, [
                (8, "common", click),
                (7, "plain", "common.click_element(by, identifier)"),
                (6, "save", "from das_common import das_common\ncommon.file_save(file_nm=file_nm)"),
            ])
            rejected = Path(folder) / "rejected.db"
            recipes(rejected, [
                (8, "common", click),
                (7, "webdriver", "from selenium import webdriver\ncommon.click_element(by, identifier)"),
                (6, "module", "import selenium\ncommon.click_element(by, identifier)"),
                (5, "by", "from selenium.webdriver.common.by import By\ncommon.click_element(by, identifier)"),
                (4, "mixed", "from selenium import webdriver\nfrom das_common import das_common\ncommon.click_element(by, identifier)"),
            ])
            kept = similar(matched, "VALID", "")
            dropped = similar(rejected, "VALID", "")
        learned = "\n".join(item["code"] for item in kept if item["learned"])
        self.assertIn(click, learned)
        self.assertIn("common.file_save(file_nm=file_nm)", learned)
        self.assertEqual("\n".join(item["code"] for item in dropped if item["learned"]), click)
        self.assertNotIn("selenium", "\n".join(item["code"] for item in kept + dropped))
        self.assertNotIn("webdriver.Chrome", "\n".join(item["code"] for item in kept + dropped))

    def test_learned_valid_constructor_must_match_das_common(self):
        def recipes(path, rows):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                for agencies, name, code in rows:
                    db.execute(
                        "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                        ("VALID", f"body:sample:{name}", agencies, 2, json.dumps(code), json.dumps([f"VALID/agency/{name}.py:1"])),
                    )

        plain = "das_common(target_url, down_path)"
        headed = "das_common(target_url, down_path, headless=True, removefile=False)"
        block = "with das_common(target_url, down_path) as common:\n    common.click_element(by, identifier)"
        with tempfile.TemporaryDirectory() as folder:
            matched = Path(folder) / "matched.db"
            recipes(matched, [
                (8, "plain", plain),
                (7, "headed", headed),
                (6, "block", block),
                (5, "keywords", "das_common(target_url=target_url, down_path=down_path)"),
            ])
            rejected = Path(folder) / "rejected.db"
            recipes(rejected, [
                (8, "plain", plain),
                (7, "names", "das_common(url, path)"),
                (6, "short", "das_common(target_url)"),
                (5, "extra", "das_common(target_url, down_path, browser='chrome')"),
                (4, "chrome", "das_common(target_url, down_path)\nwebdriver.Chrome()"),
            ])
            kept = similar(matched, "VALID", "")
            dropped = similar(rejected, "VALID", "")
        learned = "\n".join(item["code"] for item in kept if item["learned"])
        self.assertIn(plain, learned)
        self.assertIn(headed, learned)
        self.assertIn(block, learned)
        self.assertIn("das_common(target_url=target_url, down_path=down_path)", learned)
        self.assertEqual("\n".join(item["code"] for item in dropped if item["learned"]), plain)
        self.assertNotIn("webdriver.Chrome", "\n".join(item["code"] for item in kept + dropped))
        self.assertNotIn("browser=", "\n".join(item["code"] for item in kept + dropped))

    def test_learned_valid_call_order_stays_in_source_order(self):
        def recipes(path, rows):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                for agencies, name, code in rows:
                    db.execute(
                        "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                        ("VALID", f"body:sample:{name}", agencies, 2, json.dumps(code), json.dumps([f"VALID/agency/{name}.py:1"])),
                    )

        forward = "common.click_element(by, identifier)\ncommon.file_save(file_nm=file_nm)"
        backward = "common.file_save(file_nm=file_nm)\ncommon.click_element(by, identifier)"
        opened = "das_common(target_url, down_path)\ncommon.click_element(by, identifier)\ncommon.file_save(file_nm=file_nm)"
        between = "common.click_element(by, identifier)\nwebdriver.Chrome()\ncommon.file_save(file_nm=file_nm)"
        with tempfile.TemporaryDirectory() as folder:
            matched = Path(folder) / "matched.db"
            recipes(matched, [
                (8, "forward", forward),
                (7, "backward", backward),
                (6, "opened", opened),
            ])
            rejected = Path(folder) / "rejected.db"
            recipes(rejected, [
                (8, "forward", forward),
                (7, "between", between),
            ])
            kept = similar(matched, "VALID", "")
            dropped = similar(rejected, "VALID", "")
        learned = [item for item in kept if item["learned"]]
        self.assertEqual(
            [item["calls"] for item in learned],
            [
                ["click_element", "file_save"],
                ["file_save", "click_element"],
                ["das_common", "click_element", "file_save"],
            ],
        )
        self.assertEqual([item["code"] for item in learned], [forward, backward, opened])
        for item in learned:
            places = [item["code"].index(name if name != "das_common" else "das_common(") for name in item["calls"]]
            self.assertEqual(places, sorted(places))
            self.assertNotIn("webdriver.Chrome", item["code"])
        self.assertEqual([item["code"] for item in dropped if item["learned"]], [forward])
        self.assertNotIn("webdriver.Chrome", "\n".join(item["code"] for item in dropped))

    def test_learned_get_uses_project_call_shape_without_headers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "requests.get", 2, 3, json.dumps(["params", "timeout", "headers"]), json.dumps(["A/a.py:2"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "requests.post", 2, 2, json.dumps(["data", "timeout"]), json.dumps(["https://secret.invalid"])),
                )
            job = build_job({
                "role": "PY",
                "method": "GET",
                "params": ["startDt"],
                "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
            }, path)
            posted = build_job({
                "role": "PY",
                "method": "POST",
                "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
            }, path)
        self.assertIn("requests.get(URL, params=PARAMS, timeout=(3, 20))", job["code"])
        self.assertNotIn("requests.request", job["code"])
        self.assertNotIn("headers", job["code"])
        self.assertNotIn("A/a.py", job["code"])
        self.assertIn("requests.post(URL, data=PARAMS, timeout=(3, 20))", posted["code"])
        self.assertNotIn("secret.invalid", posted["code"])
        compile(job["code"], "job.py", "exec")

    def test_learned_request_exception_keeps_handler_text_out(self):
        clean = (
            "def fetch():\n"
            "    try:\n"
            "        response = requests.get(url, params=params)\n"
            "        response.raise_for_status()\n"
            "    except requests.RequestException:\n"
            "        print('agency-only-marker')\n"
            "        raise\n"
        )
        secret = (
            "def fetch():\n"
            "    try:\n"
            "        requests.get('https://secret.invalid')\n"
            "    except requests.RequestException:\n"
            "        print(password)\n"
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:fetch", 2, 2, json.dumps(clean), json.dumps(["A/a.py:2"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:hidden", 2, 2, json.dumps(secret), json.dumps(["B/b.py:3"])),
                )
            job = build_job({
                "role": "PY",
                "method": "GET",
                "params": ["startDt"],
                "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
            }, path)
            only_secret = Path(folder) / "secret.db"
            with closing(sqlite3.connect(only_secret)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:hidden", 2, 2, json.dumps(secret), json.dumps(["B/b.py:3"])),
                )
            blocked = build_job({
                "role": "PY",
                "method": "GET",
                "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
            }, only_secret)
        code = job["code"]
        self.assertIn("try:", code)
        self.assertIn("except requests.RequestException:", code)
        self.assertIn("raise", code)
        self.assertNotIn("agency-only-marker", code)
        self.assertNotIn("secret.invalid", code)
        self.assertNotIn("password", code)
        self.assertTrue(any("처리 본문은 복사하지 않고" in note for note in job["notes"]))
        self.assertNotIn("except requests.RequestException:", blocked["code"])
        compile(code, "guard.py", "exec")
        self.assertNotIn("pandas_sum", code)

    def test_py_code_reads_mock_status_and_json_only(self):
        collect = (
            "\ndef collect(text):\n"
            "    import json\n"
            "    import pandas as pd\n"
            "    data = json.loads(text)\n"
            "    rows = data['items']\n"
            "    return pd.DataFrame([[row['name'], str(row['price'])] for row in rows], columns=['name', 'price'])\n"
        )
        job = build_job({
            "role": "PY",
            "method": "GET",
            "url": "https://example.invalid/api",
            "params": ["startDt"],
            "json_code": collect,
            "job": "sample",
        })
        code = job["code"]
        self.assertIn("response.raise_for_status()", code)
        self.assertIn("response.json()", code)
        self.assertNotIn("response.text", code)
        self.assertNotIn("for month", code)
        self.assertTrue(any("JSON만" in note and "월별 수집" in note for note in job["notes"]))
        html_job = build_job({
            "role": "PY",
            "source": "html",
            "html_code": "\ndef collect(html):\n    import pandas as pd\n    return pd.DataFrame([['연필']], columns=['name'])\n",
        })
        self.assertNotIn("response.json", html_job["code"])
        self.assertNotIn("for month", html_job["code"])

        class Response:
            def __init__(self, status, payload):
                self.status = status
                self.payload = payload

            def raise_for_status(self):
                if self.status >= 400:
                    raise RuntimeError("상태 오류")

            def json(self):
                seen["json"] = seen.get("json", 0) + 1
                return self.payload

            @property
            def text(self):
                raise AssertionError("response.text")

        class Requests:
            def request(self, method, url, **kwargs):
                seen["method"] = method
                seen["url"] = url
                seen["kwargs"] = kwargs
                return Response(200, {"items": [{"name": "연필", "price": 1000}]})

        seen = {}
        previous = sys.modules.get("requests")
        sys.modules["requests"] = Requests()
        origin = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as folder, chdir(folder):
                execute(code)["main"]()
                saved = list(Path(folder, "crawled").glob("*.csv"))
                self.assertEqual(len(saved), 1)
                stored = saved[0].read_text(encoding="utf-8-sig")
                self.assertIn("연필", stored)
                self.assertIn("1000", stored)
                self.assertEqual(seen["url"], "https://example.invalid/api")
                self.assertEqual(seen["json"], 1)
                self.assertNotIn("headers", seen["kwargs"])
                seen.clear()

                class Failing(Requests):
                    def request(self, method, url, **kwargs):
                        return Response(500, {"items": []})

                sys.modules["requests"] = Failing()
                with self.assertRaises(RuntimeError) as raised:
                    execute(code)["main"]()
                self.assertIn("상태", str(raised.exception))
                self.assertNotIn("json", seen)
        finally:
            os.chdir(origin)
            if previous is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = previous

    def test_html_acquisition_reads_a_saved_file_without_network(self):
        page = "<table><tr><th>상품명</th><th>가격</th></tr><tr><td>연필</td><td>1000</td></tr><tr><td>노트</td><td>5000</td></tr></table>"
        parsed = build_html(page)
        job = build_job({
            "role": "PY",
            "source": "html",
            "html_code": parsed["code"],
            "columns": parsed["columns"],
            "sample_rows": [["연필", "1000"]],
            "job": "sample",
        })
        code = job["code"]
        self.assertIn("Path('input.html')", code)
        self.assertIn("네트워크 요청은 만들지 않습니다", code)
        self.assertNotIn("import requests", code)
        self.assertNotIn("requests.", code)
        self.assertNotIn("http://", code)
        self.assertNotIn("https://", code)
        self.assertTrue(any("input.html" in note and "네트워크 요청은 만들지 않습니다" in note for note in job["notes"]))

        class Requests:
            def request(self, *args, **kwargs):
                raise AssertionError("network")

            def get(self, *args, **kwargs):
                raise AssertionError("network")

        previous = sys.modules.get("requests")
        sys.modules["requests"] = Requests()
        origin = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as folder, chdir(folder):
                Path("input.html").write_text(page, encoding="utf-8")
                execute(code)["main"]()
                saved = list(Path(folder, "crawled").glob("*.csv"))
                self.assertEqual(len(saved), 1)
                stored = saved[0].read_text(encoding="utf-8-sig")
                self.assertIn("연필", stored)
                self.assertIn("1000", stored)
                self.assertIn("노트", stored)
                self.assertIn("5000", stored)
                Path("input.html").unlink()
                with self.assertRaises(FileNotFoundError):
                    execute(code)["main"]()
        finally:
            os.chdir(origin)
            if previous is None:
                sys.modules.pop("requests", None)
            else:
                sys.modules["requests"] = previous

    def test_project_root_selects_the_valid_contract(self):
        stub = (
            "class das_common:\n"
            "    def __init__(self, target_url, down_path, headless=True, removefile=False):\n"
            "        pass\n"
            "    def click_element(self, by, identifier):\n"
            "        pass\n"
            "    def find_element(self, by, identifier):\n"
            "        pass\n"
            "    def find_elements(self, by, identifier):\n"
            "        pass\n"
            "    def set_input_value(self, by, identifier, value):\n"
            "        pass\n"
            "    def select_dropdown_by_text(self, by, identifier, text):\n"
            "        pass\n"
            "    def wait_for_page_load(self):\n"
            "        pass\n"
            "    def wait_for_element_to_disappear(self, by, identifier):\n"
            "        pass\n"
            "    def file_save(self, file_nm, down_path=None):\n"
            "        pass\n"
            "    @staticmethod\n"
            "    def get_latest_downloaded_file(down_path):\n"
            "        return down_path\n"
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "VALID"
            target.mkdir()
            (target / "das_common.py").write_text(stub, encoding="utf-8")
            job = build_job({"role": "VALID", "steps": [{"call": "click_element", "by": "id", "identifier": "go"}]}, root=root)
        self.assertTrue(any("VALID/das_common.py 정의를 사용했습니다." in note for note in job["notes"]))
        self.assertIn("click_element", job["code"])

    def test_assembled_csv_keeps_codes_as_text(self):
        job = build_job({
            "role": "VALID",
            "columns": ["code"],
            "sample_rows": [["01"]],
            "data_rows": [["01"], ["NA"], ["00123"]],
            "pandas": ["dedupe"],
        })
        self.assertIn("dtype=str", job["code"])
        self.assertIn("keep_default_na=False", job["code"])
        self.assertIn("def write_csv(", job["code"])
        self.assertNotIn(".to_csv(", job["code"])

    def test_assembly_counts_rows_past_the_preview(self):
        rows = [["가"]] * 200 + [["나"]]
        job = build_job({
            "role": "PY",
            "columns": ["name"],
            "sample_rows": rows[:200],
            "data_rows": rows,
            "pandas": ["count"],
            "count": {"column": "name"},
        })
        found = {row[0]: row[1] for row in job["rows"]}
        self.assertEqual(found["가"], "200")
        self.assertEqual(found["나"], "1")
        self.assertEqual(job["count"], 2)

    def test_cut_json_number_is_not_a_preview_row(self):
        result = build_json('{"items":[{"code":"01"},{"code":12')
        self.assertEqual(result["rows"], [["01"]])
        self.assertTrue(any("숫자" in note for note in result["notes"]))
        self.assertIn("data_rows", result)
        self.assertEqual(result["data_rows"], [["01"]])

    def test_requests_html_mode_reads_the_response(self):
        job = build_job({
            "role": "PY",
            "source": "html",
            "html_fetch": "requests",
            "method": "GET",
            "url": "https://example.invalid/list",
            "html_code": "\ndef collect(html):\n    import pandas as pd\n    return pd.DataFrame([{'name': '연필'}])\n",
        })
        self.assertIn("requests.get(", job["code"])
        self.assertIn("response.text", job["code"])
        self.assertIn("raise_for_status()", job["code"])
        self.assertNotIn("input.html", job["code"])
        self.assertTrue(any("실제 사이트는 열지 않고" in note for note in job["notes"]))
        with self.assertRaisesRegex(ValueError, "저장된 파일 또는 requests"):
            build_job({"html_fetch": "browser"})

    def test_mock_transform_matches_the_preview(self):
        job = build_job({
            "role": "PY",
            "columns": ["code"],
            "sample_rows": [["01"], ["01"], ["NA"]],
            "pandas": ["dedupe"],
        })
        self.assertIsNone(job["checked"]["match"])
        self.assertTrue(job["checked"]["syntax_valid"])
        self.assertEqual(job["checked"]["status"], "static_checked")
        self.assertFalse(job["checked"]["executed"])
        self.assertEqual(job["checked"]["rows"], [["01"], ["NA"]])
        self.assertEqual(job["rows"], [["01"], ["NA"]])
        self.assertTrue(any("서버에서 실행하지 않았습니다" in note for note in job["notes"]))
        self.assertNotIn("pandas_sum", job["code"])
        empty = build_job({"role": "PY"})
        self.assertNotIn("checked", empty)
        self.assertFalse(any("서버에서 실행하지 않았습니다" in note for note in empty["notes"]))
        valid = build_job({"role": "VALID", "steps": [{"call": "click_element", "by": "id", "identifier": "go"}]})
        self.assertNotIn("checked", valid)
        self.assertFalse(any("서버에서 실행하지 않았습니다" in note for note in valid["notes"]))
        self.assertIsNone(preview_compare("def transform(frame):\n    raise RuntimeError('x')\n", ["code"], [["01"]]))
        self.assertIsNone(preview_compare("def transform(frame):\n    return pandas_sum(frame)\n", ["code"], [["01"]]))
        self.assertIsNone(preview_compare("def transform(frame):\n    frame = frame.copy()\n    frame['code'] = '다름'\n    return frame\n", ["code"], [["01"]]))
        self.assertFalse(preview_static("def transform(frame):\n    open('x', 'w')\n    return frame\n"))
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("비교 결과 없음", script)
        self.assertNotIn("생성 transform 결과", script)

    def test_generation_does_not_execute_or_leave_the_project(self):
        import inspect
        from app.ide_runtime import interpreter_path
        from engine.common_contract import contract_candidates, contract_source
        from engine import nocode_codegen

        self.assertNotIn("exec(", inspect.getsource(nocode_codegen.preview_compare))
        self.assertNotIn("exec(", inspect.getsource(nocode_codegen._assemble))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / "ran.txt"
            leaked = (
                f"open({str(marker)!r}, 'w', encoding='utf-8').write('x')\n"
                "def collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n"
            )
            job = build_job({
                "role": "PY",
                "columns": ["code"],
                "sample_rows": [["01"]],
                "json_code": leaked,
            }, root=root)
            self.assertFalse(marker.exists())
            self.assertIn("requests.request", job["code"])
            self.assertFalse(job["checked"]["executed"])
            plain = build_job({"role": "PY", "columns": ["code"], "sample_rows": [["01"]]}, root=root)
            self.assertNotIn("das_common", plain["code"])
            broken = root / "VALID"
            broken.mkdir()
            (broken / "das_common.py").write_text("class das_common:\n    pass\n", encoding="utf-8")
            still = build_job({"role": "PY", "columns": ["code"], "sample_rows": [["01"]]}, root=root)
            self.assertIn("requests.request", still["code"])
            parent = root / "parent"
            module = parent / "das" / "VALID" / "das_common.py"
            module.parent.mkdir(parents=True)
            module.write_text(
                "class das_common:\n"
                "    def __init__(self, target_url, down_path):\n        pass\n"
                "    def file_save(self, file_nm):\n        pass\n",
                encoding="utf-8",
            )
            found, kind = contract_source(parent)
            self.assertEqual((kind, found), ("valid", module))
            self.assertNotIn(Path("/das/VALID/das_common.py"), contract_candidates(parent))
            valid = build_job({"role": "VALID", "steps": [{"call": "file_save"}], "job": "sample"}, root=parent)
            self.assertIn("common.file_save(file_nm=file_nm)", valid["code"])
            self.assertNotIn("down_path=down_path", valid["code"])
            self.assertNotIn("headless", valid["code"])
            self.assertNotIn("click_element", valid["code"])
            self.assertTrue(any("file_save" in note and "행" in note for note in valid["notes"]))
            das_root = parent / "das"
            direct, direct_kind = contract_source(das_root)
            self.assertEqual(direct_kind, "valid")
            self.assertEqual(direct, module)
            outside = root / "external"
            outside.mkdir()
            (outside / "das_common.py").write_text("class das_common: pass\n", encoding="utf-8")
            linked = root / "linked_project"
            linked.mkdir()
            try:
                (linked / "VALID").symlink_to(outside, target_is_directory=True)
            except OSError:
                pass
            else:
                self.assertEqual(contract_source(linked)[1], "script")
            link = root / "python"
            link.symlink_to(sys.executable)
            shown = interpreter_path(link)
            self.assertEqual(shown, str(link.parent.resolve() / "python"))
            self.assertNotEqual(shown, str(Path(sys.executable).resolve()))
        repeated = build_job({
            "role": "PY",
            "day_repeat": "daily",
            "base_day": "2024-02-10",
            "params": ["startDt", "page"],
            "columns": ["code"],
            "sample_rows": [["01"]],
        })
        self.assertIn("for day_value, file_nm in zip(days, file_names)", repeated["code"])
        self.assertIn("for page in range(1, 21)", repeated["code"])
        self.assertIn("payload['page'] = page", repeated["code"])
        self.assertIn("except requests.RequestException", repeated["code"])
        self.assertTrue(any("실제 기관에는 접속하지 않습니다" in note for note in repeated["notes"]))
        compile(repeated["code"], "repeat.py", "exec")
        base = "def collect():\n    return 'old'\n"
        generated = "def collect():\n    return 'new'\n\ndef main():\n    return collect()\n"
        held = merge_sources(base, generated)
        self.assertTrue(held["held"])
        self.assertEqual(held["code"], base)
        self.assertNotIn("def main", held["code"])
        original = "keep = 1\nvalue = 2\n"
        start = original.index("value")
        picked = merge_sources(original, "value = 3\n", {"start": start, "end": len(original)})
        self.assertFalse(picked["held"])
        self.assertIn("keep = 1\n", picked["code"])
        self.assertIn("value = 3\n", picked["code"])
        self.assertIn("-value = 2", picked["diff"])
        unicode_base = "# 😀\nvalue = 2\n"
        offset = len("# 😀\n".encode("utf-16-le")) // 2
        utf16 = merge_sources(unicode_base, "value = 3\n", {"start": offset, "end": len(unicode_base.encode("utf-16-le")) // 2, "encoding": "utf16"})
        self.assertEqual(utf16["code"], "# 😀\nvalue = 3\n")
        with self.assertRaisesRegex(ValueError, "Python 파일"):
            merge_sources("a = 1\n", "b = 2\n", None, "data.csv")
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        place = script[script.find("async function placeInEditor"):script.find("async function placeInEditor") + 1600]
        assemble = script[script.find('$"nocodeAssemble"') if False else script.find("$(\"nocodeAssemble\")"):script.find("$(\"nocodeAssemble\")") + 1800]
        self.assertIn("Python 파일에만", place)
        self.assertIn("merged.held", place)
        self.assertIn("selection:start===end?null", place)
        self.assertIn("fields:fields.length?fields:null", assemble)
        self.assertNotIn("pandas_sum", place)

    def test_static_check_keeps_warnings_apart_from_errors(self):
        from app.ide_runtime import import_diagnostics
        from app.syntax_diagnostics import diagnostics

        broken = diagnostics("print(1", "sample.py")
        self.assertEqual(broken["errors"][0]["severity"], "error")
        self.assertEqual(broken["errors"][0]["kind"], "syntax")
        self.assertIn("괄호", broken["errors"][0]["message"])
        names = diagnostics("print(unknown_value)\n", "sample.py", names=True)
        self.assertEqual(names["errors"][0]["severity"], "warning")
        self.assertEqual(names["errors"][0]["kind"], "unresolved")
        self.assertEqual(diagnostics("print(1)\n", "sample.py")["errors"], [])
        with tempfile.TemporaryDirectory() as folder:
            optional = "try:\n    import missing_mod\nexcept ImportError:\n    missing_mod = None\n"
            self.assertEqual(import_diagnostics(optional, folder, "sample.py"), [])
            plain = import_diagnostics("import missing_mod\n", folder, "sample.py")
            self.assertEqual(plain[0]["severity"], "warning")
            self.assertEqual(plain[0]["kind"], "missing_import")
            windows = import_diagnostics("import winreg\n", folder, "sample.py")
            if os.name == "nt":
                self.assertEqual(windows, [])  # winreg exists on Windows
            else:
                self.assertEqual(windows[0]["kind"], "platform")
                self.assertEqual(windows[0]["severity"], "warning")
                self.assertIn("Windows", windows[0]["message"])
            self.assertNotIn("pandas_sum", json.dumps(plain + windows, ensure_ascii=False))
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("확정 오류", script)
        self.assertIn('severity==="warning"', script)
        self.assertIn("scheduleSyntaxCheck", script)
        self.assertNotIn("경고 없음", script)

    def test_package_versions_come_from_metadata_only(self):
        import inspect
        from app import ide_runtime
        from app.ide_runtime import environment_report

        self.assertNotIn("pip install", inspect.getsource(environment_report))
        self.assertNotIn("importlib.import_module", inspect.getsource(ide_runtime.packages_in))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            metadata = root / "pandas-2.2.2.dist-info" / "METADATA"
            metadata.parent.mkdir()
            metadata.write_text("Name: pandas\nVersion: 2.2.2\n", encoding="utf-8")
            (root / "secret.py").write_text("raise RuntimeError('imported')\n", encoding="utf-8")
            report = environment_report(directories=[root])
            pandas = next(item for item in report["packages"] if item["name"] == "pandas")
            requests_row = next(item for item in report["packages"] if item["name"] == "requests")
            self.assertEqual(pandas["version"], "2.2.2")
            self.assertTrue(pandas["present"])
            self.assertFalse(requests_row["present"])
            self.assertEqual(requests_row["version"], "")
            self.assertFalse(report["auto_install"])
            self.assertRegex(report["version"], r"^\d+\.\d+\.\d+$")
            bind = root / "bin"
            bind.mkdir()
            link = bind / "python"
            link.symlink_to(sys.executable)
            (root / "pyvenv.cfg").write_text("version = 3.12.0\n", encoding="utf-8")
            selected = environment_report(executable=link, directories=[root])
            self.assertEqual(selected["path"], str(link.parent.resolve() / "python"))
            self.assertNotEqual(selected["path"], str(Path(sys.executable).resolve()))
            self.assertRegex(selected["version"], r"^\d+\.\d+\.\d+$")
            self.assertFalse(selected["auto_install"])
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function interpreterLabel", script)
        self.assertIn("environment:result.environment||null", script)
        server = (ROOT / "script" / "server.py").read_text(encoding="utf-8")
        self.assertIn("environment_report(chosen)", server)
        self.assertIn("executable=chosen", server)
        self.assertNotIn("pandas_sum", json.dumps(report, ensure_ascii=False))

    def test_explain_only_question_does_not_prepare_a_patch(self):
        from engine.file_merge import should_prepare_patch, wants_merge

        self.assertFalse(should_prepare_patch("코드 설명만 해주세요", "auto", True))
        self.assertFalse(should_prepare_patch("어떻게 수정하는지 알려줘", "auto", True))
        self.assertFalse(should_prepare_patch("수정 방법을 알려 주세요", "auto", True))
        self.assertFalse(wants_merge("이 함수의 동작을 설명해 주세요"))
        self.assertTrue(should_prepare_patch("중복 제거 기능을 추가해 주세요", "auto", False))
        self.assertTrue(should_prepare_patch("코드 더 간단하게", "auto", False))
        self.assertTrue(should_prepare_patch("코드 설명만 해주세요", "edit", True))
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertTrue(should_prepare_patch("오류 원인을 알려주고 수정해줘", "auto", True))
        self.assertTrue(should_prepare_patch("이 코드를 어떻게 수정해야 하는지 수정해서 알려줘", "auto", True))
        self.assertFalse(should_prepare_patch("수정하지 말고 원인을 알려줘", "auto", True))
        self.assertIn("should_prepare_patch", (ROOT / "script" / "server.py").read_text(encoding="utf-8"))

    def test_failed_merge_keeps_original_and_received_code(self):
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('data.manual_base=payload.editor_base||payload.code||""', script)
        self.assertIn('data.proposal=""', script)
        self.assertIn('data.checkedMerge=undefined', script)
        self.assertIn("당시 원문 복사", script)
        self.assertIn("받은 수정 코드", script)
        self.assertIn("자동 적용 안 함", script)
        self.assertIn('msg.manualBase=p.base||""', script)
        self.assertIn('msg.proposal=""', script)
        self.assertNotIn("pandas_sum", "failed merge copy")

    def test_project_syntax_reports_only_real_errors(self):
        from app.syntax_diagnostics import project_syntax

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "ok.py").write_text("print(unknown_value)\n", encoding="utf-8")
            (root / "bad.py").write_text("print(1\n", encoding="utf-8")
            (root / "note.txt").write_text("print(1\n", encoding="utf-8")
            (root / "data.json").write_text('{"ok": 1}\n', encoding="utf-8")
            result = project_syntax(root)
            self.assertEqual([item["path"] for item in result["files"]], ["bad.py"])
            self.assertEqual(result["files"][0]["errors"][0]["severity"], "error")
            self.assertEqual(result["count"], 1)
            self.assertGreaterEqual(result["checked"], 3)
            clean = root / "only"
            clean.mkdir()
            (clean / "ok.py").write_text("print(1)\n", encoding="utf-8")
            empty = project_syntax(clean)
            self.assertEqual(empty["files"], [])
            self.assertEqual(empty["count"], 0)
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        server = (ROOT / "script" / "server.py").read_text(encoding="utf-8")
        self.assertIn("checkProject", script)
        self.assertIn('id="checkProject"', html)
        self.assertIn('action == "project-syntax"', server)
        self.assertNotIn("pandas_sum", script[script.find("checkProject"):script.find("checkProject") + 900])

    def test_same_file_run_does_not_start_twice(self):
        from app.ide_runtime import ScriptRunner, run_guard

        running = ScriptRunner(ROOT)
        running.done = False
        running.path = "job.py"
        with self.assertRaisesRegex(ValueError, "이미 실행"):
            run_guard(running, "job.py", True, False)
        with self.assertRaisesRegex(ValueError, "다른 실행"):
            run_guard(running, "other.py", True, False)
        with self.assertRaisesRegex(ValueError, "AI 작업"):
            run_guard(running, "fresh.py", True, True)
        idle = ScriptRunner(ROOT)
        self.assertTrue(run_guard(idle, "job.py", True, False))
        with self.assertRaisesRegex(ValueError, "실행 확인"):
            run_guard(idle, "job.py", False, False)
        with self.assertRaisesRegex(ValueError, "실행할 파일"):
            run_guard(idle, "", True, False)
        self.assertTrue(idle.done)
        self.assertIsNone(idle.process)
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        server = (ROOT / "script" / "server.py").read_text(encoding="utf-8")
        self.assertIn("이 파일은 이미 실행 중입니다.", script)
        self.assertIn("run_guard(self.runner, path, body.get(\"confirmed\"), False)", server)
        self.assertNotIn("pandas_sum", script[script.find("runPython"):script.find("runPython") + 700])

    def test_pipe_errors_stay_apart_from_truncated_output(self):
        from app.ide_runtime import OUTPUT_LIMIT, ScriptRunner, append_output

        kept, cut = append_output("abc", "")
        self.assertEqual((kept, cut), ("abc", False))
        kept, cut = append_output("a" * OUTPUT_LIMIT, "b")
        self.assertEqual(len(kept), OUTPUT_LIMIT)
        self.assertTrue(cut)
        self.assertTrue(kept.endswith("b"))
        runner = ScriptRunner(ROOT)
        quiet = runner.status()
        self.assertFalse(quiet["active"])
        self.assertNotIn("read_error", quiet)
        self.assertNotIn("output", quiet)
        runner.token = "kept"
        runner.output = "남음"
        runner.read_error = "파이프 읽기에 실패했습니다."
        runner.truncated = False
        runner.done = True
        failed = runner.status()
        self.assertEqual(failed["output"], "남음")
        self.assertEqual(failed["read_error"], "파이프 읽기에 실패했습니다.")
        self.assertFalse(failed["truncated"])
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("data.read_error", script)
        self.assertIn("출력이 잘렸습니다", script)
        self.assertNotIn("pandas_sum", script[script.find("function renderRun"):script.find("function renderRun") + 700])

    def test_refresh_restores_only_a_real_run(self):
        from app.ide_runtime import ScriptRunner

        runner = ScriptRunner(ROOT)
        idle = runner.status()
        self.assertEqual(idle, {"active": False, "running": False, "interpreter": idle["interpreter"]})
        self.assertNotIn("output", idle)
        self.assertNotIn("exit_code", idle)
        self.assertNotIn("path", idle)
        runner.token = "live"
        runner.path = "job.py"
        runner.output = "남음"
        runner.done = False
        live = runner.status()
        self.assertTrue(live["active"])
        self.assertTrue(live["running"])
        self.assertEqual(live["path"], "job.py")
        self.assertEqual(live["output"], "남음")
        runner.done = True
        runner.exit_code = 0
        runner.elapsed = 1.2
        finished = runner.status()
        self.assertTrue(finished["active"])
        self.assertFalse(finished["running"])
        self.assertEqual(finished["exit_code"], 0)
        self.assertEqual(finished["output"], "남음")
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("async function restoreRun()", script)
        self.assertIn("if(!data.active)return;", script)
        self.assertNotIn("pandas_sum", script[script.find("async function restoreRun"):script.find("async function restoreRun") + 500])

    def test_code_613_follows_only_a_failed_exit(self):
        from app.ide_runtime import ScriptRunner
        from engine.error_codes import ERRORS

        runner = ScriptRunner(ROOT)
        self.assertNotIn("error_code", runner.status())
        runner.token = "run"
        runner.path = "job.py"
        runner.done = True
        runner.exit_code = 0
        clean = runner.status()
        self.assertEqual(clean["exit_code"], 0)
        self.assertNotIn("error_code", clean)
        runner.exit_code = 1
        failed = runner.status()
        self.assertEqual(failed["exit_code"], 1)
        self.assertEqual(failed["error_code"], 613)
        self.assertEqual(failed["error_title"], ERRORS[613][0])
        self.assertEqual(failed["error_hint"], ERRORS[613][1])
        runner.reason = "사용자 중지"
        runner.exit_code = -9
        stopped = runner.status()
        self.assertEqual(stopped["exit_code"], -9)
        self.assertNotIn("error_code", stopped)
        runner.reason = ""
        runner.done = False
        runner.exit_code = 1
        self.assertNotIn("error_code", runner.status())
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        view = script[script.find("function renderRun"):script.find("function renderRun") + 900]
        self.assertIn("data.error_code===613", view)
        self.assertIn("종료 코드 ", view)
        self.assertNotIn("pandas_sum", view)

    def test_traceback_click_uses_only_a_project_frame(self):
        from app.ide_runtime import ScriptRunner, traceback_locations

        self.assertEqual(traceback_locations("끝난 출력", ROOT), [])
        self.assertEqual(traceback_locations("ValueError: 없음", ROOT), [])
        outside = 'Traceback (most recent call last):\n  File "/usr/lib/python3/site.py", line 5, in <module>\nValueError: 없음\n'
        self.assertEqual(traceback_locations(outside, ROOT), [])
        bare = 'File "script/app/ide_runtime.py", line 12\n'
        self.assertEqual(traceback_locations(bare, ROOT), [])
        target = ROOT / "script" / "app" / "ide_runtime.py"
        trace = f'Traceback (most recent call last):\n  File "{target}", line 12, in stop\nValueError: 없음\n'
        found = traceback_locations(trace, ROOT)
        self.assertEqual(found, [{"path": "script/app/ide_runtime.py", "line": 12}])
        zero = trace.replace("line 12", "line 0")
        self.assertEqual(traceback_locations(zero, ROOT), [])
        runner = ScriptRunner(ROOT)
        self.assertNotIn("locations", runner.status())
        runner.token = "run"
        runner.path = "job.py"
        runner.done = True
        runner.output = "끝난 출력"
        self.assertNotIn("locations", runner.status())
        runner.output = trace
        self.assertEqual(runner.status()["locations"], found)
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        view = script[script.find("function renderRun"):script.find("async function openTrace") + 700]
        self.assertIn("data.locations", view)
        self.assertIn("async function openTrace", view)
        self.assertIn('id="runLocations"', html)
        self.assertNotIn("pandas_sum", view)

    def test_run_question_uses_only_real_output(self):
        from app.ide_runtime import run_log_question

        self.assertEqual(run_log_question(""), {})
        self.assertEqual(run_log_question("  \n"), {})
        self.assertEqual(run_log_question(None, 613), {})
        plain = run_log_question("완료")
        self.assertEqual(plain, {"log": "완료", "question": "실행 결과를 확인해줘."})
        trace = "앞\nTraceback (most recent call last):\nValueError: 없음\n"
        asked = run_log_question(trace, 613)
        self.assertEqual(asked["log"], trace)
        self.assertIn("오류 원인", asked["question"])
        long = run_log_question("가" * 24001)
        self.assertEqual(len(long["log"]), 24000)
        self.assertTrue(long["log"].endswith("가"))
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        view = script[script.find("function runLogQuestion"):script.find("function runLogQuestion") + 900]
        self.assertIn("if(!text.trim())return null;", view)
        self.assertIn("ask.log", view)
        self.assertIn("ask.question", view)
        self.assertNotIn("pandas_sum", view)

    def test_shutdown_stops_only_the_started_run(self):
        import os
        import psutil
        import time
        from app.ide_runtime import ScriptRunner, owned_process, shutdown_runner

        runner = ScriptRunner(ROOT)
        self.assertIsNone(owned_process(None))
        idle = shutdown_runner(runner)
        self.assertFalse(idle["active"])
        self.assertEqual(runner.reason, "")
        self.assertIsNone(runner.process)
        finished = types.SimpleNamespace(poll=lambda: 0, pid=1)
        self.assertIsNone(owned_process(finished))
        runner.process = finished
        runner.token = "done"
        runner.done = True
        done = runner.stop("PyNote 종료")
        self.assertEqual(runner.reason, "")
        self.assertEqual(done["exit_code"], None)
        other = object()
        alive = types.SimpleNamespace(poll=lambda: None, pid=1)
        self.assertIsNone(owned_process(alive, expected=other))
        parent_code = (
            "import subprocess,sys,time\n"
            "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
            "open(sys.argv[1],'w',encoding='utf-8').write(str(child.pid))\n"
            "time.sleep(60)\n"
        )
        with tempfile.TemporaryDirectory() as folder:
            pid_path = Path(folder) / "child.pid"
            own = subprocess.Popen([sys.executable, "-c", parent_code, str(pid_path)])
            bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            child_pid = None
            child_proc = None
            try:
                deadline = time.time() + 5
                while not pid_path.exists() and time.time() < deadline:
                    time.sleep(0.05)
                child_pid = int(pid_path.read_text(encoding="utf-8"))
                child_proc = psutil.Process(child_pid)
                started = ScriptRunner(ROOT)
                started.process = own
                started.token = "live"
                started.path = "job.py"
                started.done = False
                shutdown_runner(started)
                own.wait(timeout=5)
                self.assertIsNone(bystander.poll())
                self.assertEqual(started.reason, "PyNote 종료")
                gone = False
                for _ in range(50):
                    try:
                        gone = not child_proc.is_running() or child_proc.status() == psutil.STATUS_ZOMBIE
                    except psutil.NoSuchProcess:
                        gone = True
                    if gone:
                        break
                    time.sleep(0.05)
                self.assertTrue(gone)
            finally:
                for proc in (own, bystander):
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)
                if child_proc is not None and child_proc.is_running():
                    try:
                        child_proc.kill()
                    except psutil.Error:
                        pass
        server = (ROOT / "script" / "server.py").read_text(encoding="utf-8")
        self.assertIn("shutdown_runner(workspace.runner)", server)
        self.assertNotIn("pandas_sum", server[server.find("shutdown_runner"):server.find("shutdown_runner") + 200])

    def test_builders_do_not_load_a_model(self):
        import engine.nocode_codegen
        import engine.nocode_html
        import engine.nocode_json
        for module in (engine.nocode_html, engine.nocode_json, engine.nocode_codegen):
            source = Path(module.__file__).read_text(encoding="utf-8")
            self.assertNotIn("model_loader", source)
            self.assertNotIn("llama", source)
            self.assertNotIn("import engine.model", source)


class ApiTests(unittest.TestCase):
    def test_workspace_routes_do_not_execute_generated_code(self):
        import tempfile
        from server import Workspace

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "proj"
            root.mkdir()
            (root / "sample.py").write_text("value = 1\n", encoding="utf-8")
            app = Workspace(root, Path(folder) / "state")
            html = app.handle("nocode-html", {"html": "<p class='name'>연필</p><p class='name'>노트"})
            self.assertEqual(html["rows"], [["연필"], ["노트"]])
            payload = app.handle("nocode-json", {"text": '{"rows":[{"name":"연필","price":1000}'})
            self.assertEqual(payload["columns"], ["name", "price"])
            job = app.handle("nocode-build", {
                "role": "PY",
                "json_code": payload["code"],
                "columns": payload["columns"],
                "sample_rows": payload["rows"],
                "params": ["startDt"],
            })
            self.assertIn("requests.request", job["code"])
            self.assertNotIn("1000", job["code"])
            valid = app.handle("nocode-build", {"role": "VALID", "steps": [{"call": "click_element", "by": "id", "identifier": "go"}]})
            self.assertIn("common.click_element(By.ID, 'go')", valid["code"])
            self.assertNotIn("import requests", valid["code"])
            merged = app.handle("nocode-merge", {"base": "def helper():\n    return 1\n", "generated": job["code"]})
            self.assertIn("def helper()", merged["code"])
            self.assertIn("def collect(", merged["code"])
            compile(merged["code"], "merged.py", "exec")


class PageTests(unittest.TestCase):
    def test_main_menu_wires_parser_actions(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        for element_id in (
            "nocodeOpen", "nocodeKind", "nocodeHtml", "nocodeCandidates", "nocodeJoin", "nocodeMergeOn", "nocodeColumns",
            "nocodeAnalyze", "nocodePreview", "nocodeCsv", "nocodeUse", "nocodeAssemble",
            "nocodeRecommend", "nocodeRole", "nocodeHtmlFetch", "nocodeSteps",
            "nocodeFill", "nocodeDates", "nocodeSortColumn", "nocodeSortOrder", "nocodeFlattenColumn",
            "nocodeCountColumn", "nocodeKeepColumn", "nocodeKeepText", "nocodeStripColumn",
            "nocodeReplaceColumn", "nocodeReplaceOld", "nocodeReplaceNew",
            "nocodeSplitColumn", "nocodeSplitSep", "nocodeBaseDay", "nocodeDayShift", "nocodeQueryRange", "nocodeDayRepeat",
            "nocodeRenameFrom", "nocodeRenameTo",
        ):
            self.assertIn(f'id="{element_id}"', html)
            self.assertIn(element_id, script)
        for action in ("nocode-html", "nocode-json", "nocode-build", "nocode-similar", "nocode-merge"):
            self.assertIn(action, script)
            self.assertIn(f'action == "{action}"', (ROOT / "script" / "server.py").read_text(encoding="utf-8"))
        self.assertIn('result.kind==="html"||result.kind==="json"||result.kind==="openapi"', script)
        advanced = html.split('id="nocodeAdvanced"', 1)[1].split("</details>", 1)[0]
        self.assertIn('id="nocodeJoin"', advanced)
        self.assertIn('id="nocodeMergeOn"', advanced)
        extra = html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0]
        for extra_id in ("nocodeSortColumn", "nocodeFlattenColumn", "nocodeCountColumn", "nocodeKeepColumn", "nocodeRenameFrom", "nocodeStripColumn", "nocodeReplaceColumn", "nocodeSplitColumn"):
            self.assertIn(f'id="{extra_id}"', extra)
        self.assertNotIn("nocodeBaseDay", extra)
        self.assertNotIn("nocodeDayShift", extra)
        self.assertNotIn("nocodeQueryRange", extra)
        self.assertNotIn("nocodeDayRepeat", extra)
        self.assertIn("nocodeMergeOn", script)
        self.assertIn("function nocodeCsvName()", script)
        self.assertIn("candidate_info", script)
        self.assertIn("info.attr", script)
        self.assertIn("info.name", script)
        self.assertIn("info.rows", script)
        self.assertIn("HTML 표 → CSV", html)
        self.assertIn("입수·검증 코드", html)
        monthly = html.split('id="monthlyOptions"', 1)[1].split("</details>", 1)[0]
        self.assertIn("월별 수집", monthly)
        self.assertIn('id="monthFrom"', monthly)
        self.assertIn('id="monthTo"', monthly)
        dialog = html.split('id="nocodeDialog"', 1)[1].split("</dialog>", 1)[0]
        self.assertNotIn("monthFrom", dialog)
        self.assertNotIn("월별", dialog)
        subprocess.run(["node", "--check", str(ROOT / "web" / "app.js")], check=True)

    def test_similar_evidence_keeps_file_and_line_only_when_stored(self):
        from engine.nocode_codegen import builtin_similar, source_evidence

        plain = builtin_similar("PY", "get")
        self.assertTrue(plain)
        self.assertTrue(all(item["evidence"] == [] for item in plain))
        self.assertTrue(all("file" not in item for item in plain))
        self.assertNotIn("pandas_sum", "\n".join(item["code"] for item in plain))
        self.assertEqual(source_evidence(["agency/a.py", "notes/only.py:", ":12", "token/a.py:3"]), [])
        self.assertEqual(source_evidence(["../secret/a.py:4", "/tmp/a.py:4", "C:/agency/a.py:4"]), [])
        self.assertEqual(
            source_evidence(["VALID/agency/c.py:8", "VALID/agency/c.py:8", "branch/sample.py:21"]),
            [
                {"file": "VALID/agency/c.py", "line": 8, "agency": "agency"},
                {"file": "branch/sample.py", "line": 21, "agency": "branch"},
            ],
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "requests.get", 3, 4, "[]", json.dumps(["VALID/agency/c.py:8", "notes/only.py"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:hidden", 2, 2, json.dumps("password = secret"), json.dumps(["token/a.py:3"])),
                )
            items = similar(path, "PY", "get 입수")
        learned = [item for item in items if item["learned"]]
        self.assertEqual(learned[0]["evidence"], [{"file": "VALID/agency/c.py", "line": 8, "agency": "agency"}])
        self.assertNotIn("only.py", json.dumps(learned[0]["evidence"]))
        self.assertNotIn("password", "\n".join(item["code"] for item in items))
        self.assertNotIn("token/a.py", json.dumps([item["evidence"] for item in items]))
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        show = script.split("function showSimilar", 1)[1].split("function openNocodeExtra", 1)[0]
        self.assertIn("similarEvidence(item)", show)
        self.assertIn("참고 · ", show)
        self.assertNotIn("참고 파일 없음", show)
        self.assertNotIn("unknown.py", show)

    def test_similar_ways_list_only_calls_present_in_the_code(self):
        from engine.nocode_codegen import builtin_similar, processing_calls

        fetched = builtin_similar("PY", "get")
        get_item = next(item for item in fetched if item["label"] == "GET 요청")
        listed = next(item for item in fetched if item["label"] == "JSON 목록")
        saved = next(item for item in fetched if item["label"] == "CSV 저장")
        self.assertEqual(get_item["ways"], ["requests.request"])
        self.assertNotIn("POST", get_item["ways"])
        self.assertEqual(listed["ways"], [])
        self.assertEqual(saved["ways"], ["frame.to_csv"])
        clicked = builtin_similar("VALID", "클릭")
        self.assertEqual(clicked[0]["ways"], ["common.click_element"])
        self.assertNotIn("webdriver.Chrome", clicked[0]["ways"])
        self.assertEqual(processing_calls("rows = data['items']"), [])
        self.assertEqual(processing_calls("frame['price'].sum()"), [])
        self.assertEqual(processing_calls("total = pandas_sum(frame)"), [])
        self.assertNotIn("pandas_sum", "\n".join(item["code"] for item in fetched + clicked))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "requests.get", 3, 4, "[]", json.dumps(["VALID/agency/c.py:8"])),
                )
            learned = [item for item in similar(path, "PY", "get 입수") if item["learned"]]
        self.assertEqual(learned[0]["ways"], ["requests.get"])
        self.assertNotIn("requests.request", learned[0]["ways"])
        self.assertNotIn("requests.post", learned[0]["ways"])
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        show = script.split("function showSimilar", 1)[1].split("function openNocodeExtra", 1)[0]
        self.assertIn("similarWays(item)", show)
        self.assertIn("처리 · ", show)
        self.assertNotIn("처리 방식 없음", show)

    def test_selected_similar_block_excludes_other_recipes(self):
        from engine.nocode_codegen import builtin_similar, reusable_block

        fetched = builtin_similar("PY", "get")
        get_item = next(item for item in fetched if item["label"] == "GET 요청")
        listed = next(item for item in fetched if item["label"] == "JSON 목록")
        posted = next(item for item in fetched if item["label"] == "POST JSON")
        self.assertEqual(get_item["block"], "response = requests.request('GET', url, params=params, timeout=(3, 20))\n")
        self.assertNotIn("POST", get_item["block"])
        self.assertNotIn(posted["code"], get_item["block"])
        self.assertEqual(listed["block"], "")
        clicked = builtin_similar("VALID", "클릭")[0]
        self.assertEqual(clicked["block"], "common.click_element(By.ID, identifier)\n")
        self.assertNotIn("file_save", clicked["block"])
        mixed = "import requests\nresponse = requests.get(url)\npassword = 'hidden'\nimport selenium\nframe['price'].sum()\n"
        block = reusable_block(mixed)
        self.assertIn("import requests", block)
        self.assertIn("requests.get(url)", block)
        self.assertNotIn("password", block)
        self.assertNotIn("selenium", block)
        self.assertNotIn(".sum(", block)
        self.assertNotIn("pandas_sum", block)
        self.assertEqual(reusable_block("rows = data['items']"), "")
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        show = script.split("function showSimilar", 1)[1].split("function openNocodeExtra", 1)[0]
        self.assertIn("placeInEditor(item.block,true)", show)
        self.assertNotIn("placeInEditor(item.code,false)", show)
        self.assertIn("검토 후 병합", script)
        self.assertIn("nocodeJobSerial", script)
        self.assertIn("data_rows", script)
        self.assertIn("root=self.root", (ROOT / "script" / "server.py").read_text(encoding="utf-8"))
        self.assertIn("재사용 · ", show)
        self.assertNotIn("재사용 없음", show)

    def test_same_role_learned_recipes_stay_ahead_of_builtins(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "project.db"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)")
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:fetch.get", 9, 2, json.dumps("response = requests.get(url)\n"), json.dumps(["VALID/bok/a.py:4"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("PY", "body:sample:load.get", 2, 2, json.dumps("response = requests.get(url)\n"), json.dumps(["VALID/kosis/c.py:8"])),
                )
                db.execute(
                    "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
                    ("VALID", "body:sample:click", 20, 2, json.dumps("common.click_element(by, identifier)\n"), json.dumps(["VALID/kosis/d.py:2"])),
                )
            plain = similar(path, "PY", "")
            asked = similar(path, "PY", "get")
            preferred = similar(path, "PY", "get", "kosis")
            missing = similar(path, "PY", "get", "missing")
            secret = similar(path, "PY", "get", "password")
        learned = [item for item in plain if item["learned"]]
        self.assertEqual([item["evidence"][0]["agency"] for item in learned], ["bok", "kosis"])
        self.assertLess(plain.index(learned[0]), next(index for index, item in enumerate(plain) if not item["learned"]))
        self.assertNotIn("click_element", "\n".join(item["code"] for item in plain))
        self.assertEqual(asked[0]["evidence"][0]["agency"], "bok")
        self.assertTrue(asked[0]["learned"])
        self.assertFalse(asked[1]["learned"])
        self.assertEqual(preferred[0]["evidence"][0]["agency"], "kosis")
        self.assertEqual(missing[0]["evidence"][0]["agency"], "bok")
        self.assertEqual(secret[0]["evidence"][0]["agency"], "bok")
        self.assertNotIn("pandas_sum", "\n".join(item["code"] for item in plain + preferred))
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="nocodeAgency"', html)
        extra = html.split('id="nocodePandasAdvanced"', 1)[1].split("</details>", 1)[0]
        self.assertNotIn("nocodeAgency", extra)
        self.assertIn("if(agency)payload.agency=agency", script)
        self.assertNotIn('agency:"kosis"', script)
        self.assertNotIn("agency:'kosis'", script)

    def test_assembled_job_keeps_each_import_once(self):
        job = build_job({
            "role": "PY",
            "method": "GET",
            "params": ["startDt"],
            "pandas": ["numeric", "dates"],
            "columns": ["name", "price", "day"],
            "sample_rows": [["연필", "1000", "20240229"]],
            "json_code": "\ndef collect(text):\n    import json\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        code = job["code"]
        self.assertEqual(code.count("import pandas as pd"), 1)
        self.assertEqual(code.count("import json"), 1)
        self.assertEqual(code.count("import requests"), 1)
        self.assertEqual(sum(line.strip() == "import re" for line in code.splitlines()), 1)
        self.assertEqual(code.count("from pathlib import Path"), 1)
        self.assertEqual(code.count("from datetime import"), 1)
        imported = code.split("from datetime import", 1)[1].splitlines()[0]
        self.assertIn("date", imported)
        self.assertIn("datetime", imported)
        self.assertNotIn("timedelta", code)
        self.assertNotIn("import os", code)
        self.assertNotIn("import selenium", code)
        self.assertNotIn("pandas_sum", code)
        self.assertNotIn(".sum(", code)
        compile(code, "job.py", "exec")
        html_job = build_job({
            "role": "PY",
            "source": "html",
            "html_code": "\ndef collect(html):\n    import pandas as pd\n    return pd.DataFrame([['연필']], columns=['name'])\n",
        })
        self.assertNotIn("import requests", html_job["code"])
        self.assertEqual(html_job["code"].count("import pandas as pd"), 1)
        self.assertNotIn("import os", html_job["code"])

    def test_assembled_job_rejects_an_undefined_name_without_creating_it(self):
        job = build_job({
            "role": "PY",
            "method": "GET",
            "params": ["startDt"],
            "pandas": ["dates"],
            "columns": ["name", "day"],
            "sample_rows": [["연필", "20240229"]],
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        self.assertEqual(unbound_names(job["code"]), [])
        self.assertNotIn("missing_frame", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        with self.assertRaises(ValueError) as raised:
            build_job({
                "role": "PY",
                "method": "GET",
                "json_code": "\ndef collect(text):\n    return missing_frame\n",
            })
        self.assertIn("missing_frame", str(raised.exception))
        self.assertNotIn("=", str(raised.exception))
        self.assertNotIn("pandas_sum", str(raised.exception))
        valid = build_job({
            "role": "VALID",
            "steps": [{"call": "file_save"}],
            "columns": ["name"],
            "sample_rows": [["연필"]],
        })
        self.assertEqual(unbound_names(valid["code"]), [])
        self.assertNotIn("missing_frame", valid["code"])
        self.assertNotIn("pandas_sum", valid["code"])

    def test_assembled_job_rejects_a_colliding_name_without_inventing_one(self):
        job = build_job({
            "role": "PY",
            "method": "GET",
            "pandas": ["dedupe"],
            "columns": ["name"],
            "sample_rows": [["연필"], ["연필"]],
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        self.assertEqual(colliding_names(job["code"]), [])
        self.assertEqual(job["code"].count("def transform"), 1)
        self.assertNotIn("transform_2", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        with self.assertRaises(ValueError) as raised:
            build_job({
                "role": "PY",
                "method": "GET",
                "json_code": (
                    "\ndef collect(text):\n"
                    "    import pandas as pd\n"
                    "    return pd.DataFrame()\n"
                    "\ndef transform(frame):\n"
                    "    return frame\n"
                ),
            })
        self.assertEqual(str(raised.exception), "이름이 겹칩니다: transform")
        self.assertNotIn("transform_2", str(raised.exception))
        self.assertNotIn("=", str(raised.exception))
        self.assertNotIn("pandas_sum", str(raised.exception))
        valid = build_job({
            "role": "VALID",
            "steps": [{"call": "file_save"}],
        })
        self.assertEqual(colliding_names(valid["code"]), [])
        self.assertNotIn("transform_2", valid["code"])
        self.assertNotIn("pandas_sum", valid["code"])

    def test_assembled_job_drops_unused_packages_without_adding_one(self):
        saved = build_job({"role": "VALID", "steps": [{"call": "file_save"}]})
        code = saved["code"]
        self.assertNotIn("selenium", code)
        self.assertNotIn("pathlib", code)
        self.assertNotIn("import os", code)
        self.assertNotIn("import pandas", code)
        self.assertNotIn("pandas_sum", code)
        self.assertIn("from das_common import das_common", code)
        self.assertIn("from datetime import date", code)
        compile(code, "valid.py", "exec")
        click = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "go"}],
        })
        self.assertIn("from selenium.webdriver.common.by import By", click["code"])
        self.assertNotIn("pathlib", click["code"])
        self.assertNotIn("import selenium", click["code"])
        self.assertNotIn("import os", click["code"])
        self.assertNotIn("pandas_sum", click["code"])
        dated = build_job({
            "role": "VALID",
            "steps": [{"call": "file_save"}],
            "pandas": ["dates"],
            "columns": ["day"],
            "sample_rows": [["20240229"]],
        })
        self.assertIn("from pathlib import Path", dated["code"])
        self.assertIn("import pandas as pd", dated["code"])
        self.assertNotIn("selenium", dated["code"])
        self.assertNotIn("import os", dated["code"])
        self.assertNotIn("pandas_sum", dated["code"])
        compile(dated["code"], "dated.py", "exec")

    def test_assembled_job_keeps_calls_after_definitions_without_inventing_order(self):
        saved = build_job({
            "role": "VALID",
            "steps": [
                {"call": "file_save"},
                {"call": "click_element", "by": "id", "identifier": "go"},
            ],
        })
        code = saved["code"]
        self.assertEqual(common_calls(code), ["file_save", "click_element"])
        self.assertEqual(early_function_calls(code), [])
        run = code.split("def run", 1)[1].split("def main", 1)[0]
        self.assertLess(run.index("file_save"), run.index("click_element"))
        self.assertLess(code.index("def run"), code.index("run(common)"))
        self.assertLess(code.index("def main"), code.rindex("main()"))
        self.assertNotIn("webdriver.Chrome", code)
        self.assertNotIn("pandas_sum", code)
        only = build_job({"role": "VALID", "steps": [{"call": "file_save"}]})
        self.assertEqual(common_calls(only["code"]), ["file_save"])
        self.assertNotIn("click_element", only["code"])
        job = build_job({
            "role": "PY",
            "method": "GET",
            "pandas": ["sort", "dedupe"],
            "columns": ["name", "price"],
            "sample_rows": [["연필", "1000"], ["노트", "500"]],
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        py = job["code"]
        self.assertEqual(early_function_calls(py), [])
        self.assertLess(py.index("def collect"), py.index("def transform"))
        self.assertLess(py.index("def transform"), py.index("def main"))
        self.assertLess(py.index("def main"), py.rindex("main()"))
        transform = py.split("def transform", 1)[1].split("def main", 1)[0]
        self.assertLess(transform.index("sort_values"), transform.index("drop_duplicates"))
        self.assertNotIn("click_element", py)
        self.assertNotIn("pandas_sum", py)

    def test_assembled_job_aligns_function_indent_without_a_new_block(self):
        job = build_job({
            "role": "PY",
            "method": "GET",
            "json_code": "\ndef collect(text):\n  import pandas as pd\n  return pd.DataFrame()\n",
        })
        code = job["code"]
        collect = code.split("def collect", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("\n    import pandas as pd\n", collect)
        self.assertIn("\n    return pd.DataFrame()\n", collect)
        self.assertNotIn("\n  import", code)
        self.assertNotIn("if True", code)
        self.assertNotIn("pandas_sum", code)
        self.assertIn("\n    frame = transform(collect(", code)
        click = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "go"}],
        })
        self.assertIn("\n    with das_common(", click["code"])
        self.assertIn("\n        run(common)\n", click["code"])
        self.assertNotIn("if True", click["code"])
        self.assertNotIn("pandas_sum", click["code"])
        compile(code, "indent.py", "exec")
        compile(click["code"], "valid.py", "exec")

    def test_assembled_job_keeps_required_arguments_without_inventing_one(self):
        click = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "go"}],
        })
        code = click["code"]
        self.assertEqual(call_argument_faults(code), [])
        self.assertIn("common.click_element(By.ID, 'go')", code)
        self.assertIn("das_common(target_url, down_path, headless=True, removefile=False)", code)
        self.assertNotIn("api_key", code)
        self.assertNotIn("headers", code)
        self.assertNotIn("pandas_sum", code)
        saved = build_job({"role": "VALID", "steps": [{"call": "file_save"}]})
        self.assertEqual(call_argument_faults(saved["code"]), [])
        self.assertIn("common.file_save(file_nm=file_nm, down_path=down_path)", saved["code"])
        self.assertNotIn("extension=", saved["code"])
        job = build_job({
            "role": "PY",
            "method": "GET",
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        self.assertEqual(call_argument_faults(job["code"]), [])
        self.assertIn("requests.request(METHOD, URL, timeout=(3, 20)", job["code"])
        self.assertNotIn("headers", job["code"])
        self.assertNotIn("pandas_sum", job["code"])
        with self.assertRaises(ValueError) as raised:
            build_job({
                "role": "VALID",
                "steps": [{"call": "click_element", "identifier": "go"}],
            })
        self.assertIn("필수 인자", str(raised.exception))
        self.assertIn("by", str(raised.exception))
        self.assertNotIn("by=", str(raised.exception))
        self.assertNotIn("pandas_sum", str(raised.exception))

    def test_assembled_job_keeps_roles_apart_without_inventing_one(self):
        job = build_job({
            "role": "PY",
            "method": "GET",
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        self.assertEqual(job["mode"], "PY")
        self.assertEqual(foreign_role(job["code"], "PY"), [])
        self.assertIn("requests.request(METHOD, URL, timeout=(3, 20)", job["code"])
        self.assertNotIn("das_common", job["code"])
        self.assertNotIn("selenium", job["code"])
        self.assertNotIn("webdriver.Chrome", job["code"])
        click = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "go"}],
        })
        self.assertEqual(click["mode"], "VALID")
        self.assertEqual(foreign_role(click["code"], "VALID"), [])
        self.assertIn("from das_common import das_common", click["code"])
        self.assertNotIn("requests", click["code"])
        self.assertNotIn("pandas_sum", click["code"])
        mixed = "import requests\nfrom das_common import das_common\n"
        self.assertEqual(foreign_role(mixed, "PY"), ["das_common"])
        self.assertEqual(foreign_role(mixed, "VALID"), ["requests"])
        self.assertEqual(foreign_role(mixed, "ETL"), ["ETL"])
        with self.assertRaises(ValueError) as raised:
            build_job({"role": "ETL"})
        self.assertEqual(str(raised.exception), "PY 또는 VALID를 선택하세요.")
        self.assertNotIn("pandas_sum", str(raised.exception))
        with self.assertRaises(ValueError) as unknown:
            audit("x = 1\n", "ETL")
        self.assertEqual(str(unknown.exception), "없는 역할입니다: ETL")

    def test_assembled_job_compiles_at_the_end_without_inventing_code(self):
        job = build_job({
            "role": "PY",
            "method": "GET",
            "json_code": "\ndef collect(text):\n    import pandas as pd\n    return pd.DataFrame()\n",
        })
        self.assertIs(final_compile(job["code"]), job["code"])
        compile(job["code"], "py.py", "exec")
        click = build_job({
            "role": "VALID",
            "steps": [{"call": "click_element", "by": "id", "identifier": "go"}],
        })
        self.assertIs(final_compile(click["code"]), click["code"])
        compile(click["code"], "valid.py", "exec")
        self.assertNotIn("pandas_sum", job["code"])
        self.assertNotIn("pandas_sum", click["code"])
        with self.assertRaises(ValueError) as raised:
            final_compile("def collect(\n")
        self.assertEqual(str(raised.exception), "최종 compile에 실패했습니다.")
        self.assertNotIn("def ", str(raised.exception))
        self.assertNotIn("pandas_sum", str(raised.exception))

    def test_merge_pattern_sets_a_key_name_without_secrets(self):
        from engine.nocode_codegen import builtin_similar

        items = builtin_similar("PY", "표 병합")
        self.assertEqual(items[0]["label"], "표 병합")
        self.assertIn("on='id'", items[0]["code"])
        self.assertNotIn("http", items[0]["code"])
        self.assertNotIn("api_key", items[0]["code"])
        stacked = builtin_similar("PY", "이어붙이기")
        self.assertIn("concat", stacked[0]["code"])
        filtered = builtin_similar("PY", "행 조건")
        self.assertEqual(filtered[0]["label"], "행 조건")
        self.assertIn("str.contains('연필'", filtered[0]["code"])
        self.assertNotIn("api_key", filtered[0]["code"])
        flat = builtin_similar("PY", "JSON 객체 펼치기")
        self.assertTrue(any(item["label"] == "JSON 객체 펼치기" and "frame['meta']" in item["code"] for item in flat))
        self.assertNotIn("api_key", flat[0]["code"])
        ordered = builtin_similar("PY", "정렬")
        self.assertTrue(any("ascending=False" in item["code"] and "price" in item["code"] for item in ordered))
        counted = builtin_similar("PY", "건수")
        self.assertEqual(counted[0]["label"], "건수 세기")
        self.assertIn("name='건수'", counted[0]["code"])
        self.assertNotIn("api_key", counted[0]["code"])


class OfflineVerificationTests(unittest.TestCase):
    def test_ai_errors_and_nocode_stay_offline(self):
        import contextlib
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest.mock import patch
        from engine.answer_continuation import append_part, continue_reply
        from engine.benchmark import run_real
        from engine.chunked_source import ranges
        from engine.error_codes import error_info
        from engine.file_merge import merge_reply
        from engine.inference_engine import generate
        from engine.long_input import pieces
        from engine.memory_manager import fits
        from engine.nocode_codegen import recommend
        from engine.phi import DEFAULTS, InputContextError, ResponseLimitError, check_budget
        from app.edit_rules import syntax_error
        import local_gguf_check

        limit = ResponseLimitError("mock", "답변", 2048, 10, 8, partial="일부")
        self.assertEqual(error_info(limit, "ask")["code"], 600)
        self.assertFalse(getattr(limit, "continuation_failed", False))
        self.assertEqual(error_info(InputContextError("AI 입력 컨텍스트 부족"), "ask")["code"], 601)
        runtime = types.SimpleNamespace(cancel=threading.Event(), context=2048, stage="AI 채팅", chat_metrics={})
        runtime.run = lambda *args, **kwargs: "다른 글"
        with self.assertRaises(ResponseLimitError) as merged_error:
            continue_reply(runtime, "mock", "system", '{"request":"코드"}', ResponseLimitError("mock", "답변", 2048, 10, 8, partial="원문 끝"), [])
        self.assertTrue(merged_error.exception.continuation_failed)
        self.assertEqual(error_info(merged_error.exception, "ask")["code"], 602)
        self.assertEqual(append_part("원문 끝", "원문 끝\n다음", "원문 끝"), "원문 끝\n다음")
        source = "def collect():\n    return 1\n"
        pieces_text = "가나다\n\n라마바\n"
        chunks = list(pieces(pieces_text, 30))
        self.assertEqual("".join(part for _, part in chunks), pieces_text)
        spans = list(ranges(source, 0, len(source), 40, editing=True))
        self.assertEqual("".join(source[start:end] for start, end in spans), source)
        edited = merge_reply(source, json.dumps({"message": "수정", "changes": [{"old": "    return 1\n", "new": "    return 2\n"}]}), "job.py", [source])
        merged = source.replace(edited["spans"][0]["old"], edited["spans"][0]["new"])
        compile(merged, "job.py", "exec")
        wider = "def collect():\n    value = 1\n    return value\n"
        overlap = json.dumps({"message": "", "changes": [
            {"old": "    value = 1\n", "new": "    value = 2\n"},
            {"old": "    value = 1\n    return value\n", "new": "    value = 3\n    return value\n"},
        ]})
        with self.assertRaises(ValueError) as mismatch:
            merge_reply(wider, overlap, "job.py", [wider])
        self.assertEqual(error_info(mismatch.exception, "file_edit")["code"], 604)
        self.assertFalse(fits(1024, 1024 ** 3))
        self.assertFalse(fits(None, 1))
        with self.assertRaises(ValueError) as memory_guard:
            check_budget({"available": 1024, "rss": 0, "total": 8 * 1024 ** 3}, 1024, 512, DEFAULTS)
        self.assertIn("메모리 보호", str(memory_guard.exception))
        self.assertEqual(error_info(memory_guard.exception, "engine")["code"], 605)
        self.assertEqual(error_info(RuntimeError("llama-server 연결에 실패했습니다."), "engine")["code"], 606)
        self.assertEqual(error_info(ValueError("AI 통신 실패 · llama-server 콘솔을 확인하세요."), "engine")["code"], 606)
        with self.assertRaises(RuntimeError):
            generate("질문", "def collect():\n    return 1\n", model="local", source="llama")
        with self.assertRaises(RuntimeError):
            run_real(None, True)
        self.assertIsNone(syntax_error("def collect():\n    return 1\n"))
        self.assertIsNotNone(syntax_error("def collect(\n"))
        parsed = build_json('{"items":[{"name":"연필","price":"1000"}]}')
        self.assertEqual(parsed["columns"], ["name", "price"])
        html = build_html("<p class='name'>연필</p>")
        self.assertEqual(html["rows"], [["연필"]])
        job = build_job({
            "role": "PY", "method": "GET", "params": ["startDt"],
            "columns": parsed["columns"], "sample_rows": parsed["rows"],
            "pandas": ["dedupe"], "json_code": parsed["code"], "question": "중복 제거",
        })
        compile(job["code"], "job.py", "exec")
        self.assertTrue(preview_static(job["code"]))
        self.assertNotIn("pandas_sum", job["code"])
        deduped = execute(job["code"])
        frame = deduped["transform"](deduped["collect"]('{"items":[{"name":"연필","price":"1000"},{"name":"연필","price":"1000"}]}'))
        self.assertEqual(frame.values.tolist(), [["연필", "1000"]])
        valid = build_job({"role": "VALID", "steps": [{"call": "click_element", "by": "id", "identifier": "go"}]})
        compile(valid["code"], "valid.py", "exec")
        self.assertIn("from das_common import das_common", valid["code"])
        found = recommend({"role": "PY", "question": "중복 제거"})
        self.assertEqual(found["kind"], "similar")
        self.assertEqual(found["similar"][0]["label"], "중복 제거")
        self.assertIn("drop_duplicates", found["similar"][0]["code"])
        self.assertNotIn("pandas_sum", found["similar"][0]["code"])
        page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        self.assertIn('id="localGgufNote"', page)
        self.assertIn("local_gguf_check.py", page)
        self.assertNotIn("local_gguf_check.py --run", workflow)
        self.assertFalse(local_gguf_check.report()["gguf_started"])
        with io.StringIO() as buffer, contextlib.redirect_stdout(buffer):
            self.assertEqual(local_gguf_check.main([]), 0)
            self.assertIn("GGUF를 시작하지 않았습니다.", buffer.getvalue())
            self.assertIn('"gguf_started": false', buffer.getvalue())
        with patch.dict(os.environ, {"CI": "true"}, clear=False), contextlib.redirect_stdout(io.StringIO()) as blocked_out:
            self.assertTrue(local_gguf_check.blocked())
            self.assertEqual(local_gguf_check.main(["--run", "--model", "missing.gguf"]), 2)
            self.assertIn("GGUF를 실행하지 않습니다", blocked_out.getvalue())
        calls = []
        def refuse_model(*args, **kwargs):
            calls.append(args)
            raise AssertionError("model process")
        with tempfile.TemporaryDirectory() as folder, patch("subprocess.Popen", refuse_model), patch("engine.phi.Phi.start", refuse_model), patch("engine.phi.Phi.run", refuse_model), patch("engine.phi.Phi._start_worker", refuse_model):
            root = Path(folder) / "proj"
            root.mkdir()
            from server import Workspace
            app = Workspace(root, Path(folder) / "state")
            built = app.handle("nocode-build", {"role": "PY", "method": "GET", "json_code": parsed["code"], "columns": parsed["columns"], "sample_rows": parsed["rows"]})
            self.assertIn("requests.request", built["code"])
            app.handle("nocode-html", {"html": "<p class='name'>연필</p>"})
            app.handle("nocode-json", {"text": '{"items":[{"name":"연필","price":"1000"}]}'})
            app.handle("nocode-build", {"role": "VALID", "steps": [{"call": "click_element", "by": "id", "identifier": "go"}]})
            app.handle("nocode-similar", {"role": "PY", "question": "중복 제거"})
            self.assertEqual(calls, [])
        with patch.dict(os.environ, {"HF_TOKEN": "secret", "HTTP_PROXY": "http://proxy"}, clear=False):
            env = local_gguf_check.offline_env()
        self.assertNotIn("HF_TOKEN", env)
        self.assertNotIn("HTTP_PROXY", env)
        self.assertEqual(env["LLAMA_OFFLINE"], "1")
        self.assertEqual(local_gguf_check.quality_score("한 줄로 준비 완료라고만 답하세요.", "준비 완료"), 1)
        self.assertEqual(local_gguf_check.quality_score("한 줄로 준비 완료라고만 답하세요.", "다른 말"), 0)
        self.assertIsNone(local_gguf_check.quality_score("확인", "준비 완료"))
        self.assertIsNone(local_gguf_check.process_rss(None))
        from engine.memory_manager import PeakRss
        from engine.phi import pressure_reason
        low_ram = {"available": 100 * 1024 ** 2, "rss": 0, "total": 16 * 1024 ** 3, "commit_available": None}
        low_commit = {"available": 8 * 1024 ** 3, "rss": 0, "total": 16 * 1024 ** 3, "commit_available": 100 * 1024 ** 2}
        self.assertIn("RAM", pressure_reason(low_ram))
        self.assertIn("커밋", pressure_reason(low_commit))
        with self.assertRaises(ValueError):
            local_gguf_check.guard_memory(1024, low_ram)
        with self.assertRaises(ValueError):
            local_gguf_check.guard_memory(1024, low_commit)
        peak = PeakRss(os.getpid(), interval=0.01)
        time.sleep(0.03)
        measured_rss = peak.close()
        self.assertTrue(measured_rss is None or measured_rss > 0)
        self.assertEqual(local_gguf_check.tail_text([b"llama failed"]), "llama failed")

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                body = json.dumps({"choices": [{"message": {"content": "준비 완료"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            measured = local_gguf_check.read_completion(f"http://127.0.0.1:{server.server_address[1]}", "test", "확인")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(measured["text"], "준비 완료")
        self.assertEqual(measured["prompt_tokens"], 7)
        self.assertEqual(measured["completion_tokens"], 2)
        self.assertIsNone(measured["quality"])
        self.assertIsNone(measured["max_rss_bytes"])
        self.assertNotIn("pandas_sum", json.dumps(measured))

    def test_learned_request_enters_generated_code_with_its_source(self):
        database = None
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "learn.db"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    "CREATE TABLE common_recipes(role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT)"
                )
                connection.execute(
                    "INSERT INTO common_recipes VALUES (?,?,?,?,?,?)",
                    ("PY", "requests.get", 2, 2, json.dumps(["timeout"]), json.dumps(["PY/sample.py:12"])),
                )
            parsed = build_json('{"items":[{"name":"연필"}]}')
            body = {
                "role": "PY", "method": "GET", "params": ["startDt"],
                "columns": parsed["columns"], "sample_rows": parsed["rows"],
                "json_code": parsed["code"], "question": "get 입수",
            }
            job = build_job(body, db_path=str(database))
        self.assertEqual(job["learning"]["applied"], "learned")
        self.assertIn("requests", job["learning"]["parts"])
        evidence = job["learning"]["evidence"][0]
        self.assertEqual(evidence["file"], "PY/sample.py")
        self.assertEqual(evidence["line"], 12)
        self.assertIn("timeout=(3, 20)", job["code"])
        self.assertIn("학습 근거 PY/sample.py:12", "\n".join(job["notes"]))
        self.assertNotIn("pandas_sum", job["code"])
        plain = build_job(body)
        self.assertEqual(plain["learning"]["applied"], "template")
        self.assertEqual(plain["learning"]["evidence"], [])

    def test_interpreter_choice_stays_inside_the_project(self):
        from app.ide_runtime import ScriptRunner, interpreter_choices

        choices = interpreter_choices(ROOT)
        self.assertTrue(choices)
        self.assertTrue(choices[0]["version"])
        runner = ScriptRunner(ROOT)
        with self.assertRaises(ValueError):
            runner.use("/bin/false")
        runner.use(choices[0]["path"])
        self.assertEqual(runner.status()["interpreter"], choices[0]["path"])
        script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="interpreterPick"', html)
        self.assertIn("interpreter-select", script)
        self.assertIn("loadInterpreters", script)

    def test_interpreter_discovery_never_executes_candidates(self):
        from unittest.mock import patch
        from app import ide_runtime as runtime
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = root / ".venv"
            executable = env / "bin" / "python"
            executable.parent.mkdir(parents=True)
            executable.write_text("not an executable", encoding="utf-8")
            (env / "pyvenv.cfg").write_text("version = 3.12.1\n", encoding="utf-8")
            with patch.object(runtime.subprocess, "run", side_effect=AssertionError("unexpected execution")):
                options = runtime.interpreter_choices(root)
                selected_path = runtime.interpreter_path(executable)
                selected = next(item for item in options if item["path"] == selected_path)
                self.assertEqual(selected["version"], "3.12.1")
                self.assertEqual(runtime.environment_report(executable)["version"], "3.12.1")
                self.assertEqual(runtime.import_diagnostics("import missing_package_for_test\n", root, "a.py", executable), [])
                runner = runtime.ScriptRunner(root)
                runner.use(selected_path)
                runner.done = False
                with self.assertRaises(ValueError):
                    runner.use(runtime.interpreter())

    def test_live_gguf_memory_guard_owns_only_its_child(self):
        from threading import Event
        from unittest.mock import Mock
        from collections import deque
        import io
        from engine.memory_manager import emergency_reason
        from local_gguf_check import watch_memory, drain_log
        for reading in (
            {"available": 100 * 1024**2, "commit_available": None},
            {"available": 8 * 1024**3, "commit_available": 100 * 1024**2},
        ):
            child = Mock()
            child.poll.return_value = None
            reasons = []
            watch_memory(child, Event(), reasons, reader=lambda: reading)
            child.kill.assert_called_once_with()
            self.assertEqual(reasons, [emergency_reason(reading)])
        self.assertFalse(emergency_reason({"available": 2 * 1024**3}))
        notes = deque(maxlen=16)
        drain_log(io.BytesIO(b"x" * 100000), notes)
        self.assertLessEqual(sum(map(len, notes)), 65536)

    def test_chrome_loads_the_main_controls(self):
        import shutil
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from server import Handler, Workspace

        chrome = "/usr/bin/google-chrome-stable"
        if not Path(chrome).is_file():
            chrome = shutil.which("google-chrome") or shutil.which("chromium") or ""
        if not chrome:
            self.skipTest("브라우저 없음")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "proj"
            root.mkdir()
            profile = Path(folder) / "chrome"
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.workspace = Workspace(root, Path(folder) / "state")
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/"
                if os.environ.get("TEST_CHROME") == "1":
                    from selenium import webdriver
                    from selenium.webdriver.support.ui import WebDriverWait
                    options = webdriver.ChromeOptions()
                    options.add_argument("--headless=new")
                    with webdriver.Chrome(options=options) as browser:
                        browser.get(url)
                        WebDriverWait(browser, 10).until(
                            lambda driver: driver.find_elements("css selector", "#interpreterPick option")
                        )
                        for name in ("localGgufNote", "nocodePreview"):
                            self.assertTrue(browser.find_element("id", name))
                    return
                result = subprocess.run(
                    [chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
                     "--disable-background-networking", "--disable-extensions", "--no-first-run",
                     f"--user-data-dir={profile}", "--virtual-time-budget=2500", "--timeout=12000", "--dump-dom", url],
                    capture_output=True, text=True, timeout=75,
                )
            finally:
                server.shutdown()
                server.server_close()
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn('id="interpreterPick"', result.stdout)
        self.assertIn('id="localGgufNote"', result.stdout)
        self.assertIn('id="nocodePreview"', result.stdout)
        self.assertIn("<option", result.stdout[result.stdout.find('id="interpreterPick"'):result.stdout.find('id="interpreterPick"') + 800])


if __name__ == "__main__":
    unittest.main()
