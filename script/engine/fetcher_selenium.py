"""Generate standalone das_common jobs for public tables and CSV downloads."""
from textwrap import indent
from urllib.parse import parse_qsl, urlsplit


def customs_region(job, folder, url, options):
    page = "https://www.tradedata.go.kr/cts/index.do"
    if url != page or not isinstance(options, dict):
        raise ValueError("관세청 지역별 실적 설정을 확인하세요.")
    sample = options.get("sample", False)
    trade = options.get("trade", "both")
    start, end = options.get("start", 2000), options.get("end")
    if type(sample) is not bool or trade not in ("both", "export", "import"):
        raise ValueError("수출입 구분과 시험 설정을 확인하세요.")
    if sample:
        trade, start, end = "export", 2000, 2000
    if (type(start) is not int or not 2000 <= start <= 9999
            or end is not None and (type(end) is not int or not start <= end <= 9999)):
        raise ValueError("2000년부터 시작 연도와 종료 연도를 순서대로 입력하세요.")
    kinds = [("수출", "expTmpr"), ("수입", "impTmpr")]
    if trade != "both":
        kinds = kinds[:1] if trade == "export" else kinds[1:]
    source = f'''# 관세청 수출입통계 > 지역별 실적 > 성질별 (월별)
import csv
import re
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from das_common import das_common

URL = {page!r}
OUT = Path({folder!r})
KINDS = {kinds!r}
START_YEAR = {start}
END_YEAR = {end}  # None: 화면에 나온 최신 월까지
SAMPLE = {sample}
'''
    body = r'''
OUT.mkdir(parents=True, exist_ok=True)
# 검증을 통과한 CSV만 최종 폴더로 옮깁니다.
with TemporaryDirectory(dir=OUT.resolve()) as tmp, das_common(
    URL, down_path=tmp, headless=True, removefile=False
) as common:
    common.wait_for_page_load()
    wait = WebDriverWait(common.driver, 60)
    # 지역별 실적 클릭
    common.click_link_by_text(By.CSS_SELECTOR, "#topMenuArea a[href*='openETS0100027Q.do']", timeout=30)
    # 성질별 클릭
    common.click_element(By.CSS_SELECTOR, "label[for='ETS_MNK_1040000B']", timeout=30)
    # 월별 클릭
    common.click_element(By.CSS_SELECTOR, "label[for='radioMonthPc']")

    sido_id = "ETS0100027Q_sidoCd"
    start_id = "ETS0100027Q_formYearMonthPc"
    end_id = "ETS0100027Q_toYearMonthPc"
    wait.until(EC.visibility_of_element_located((By.ID, start_id)))
    for kind, radio in KINDS:
        # 수출 또는 수입 클릭
        common.click_element(By.CSS_SELECTOR, f"label[for='{radio}']")
        sido_list = common.get_dropdown_options(By.ID, sido_id)
        regions = [s.strip() for s in sido_list if s.strip() not in ("", "전체", "선택")]
        if not regions or not all(re.fullmatch(r"[가-힣]+", s) for s in regions):
            raise ValueError("시도 목록을 확인하세요.")
        regions = list(dict.fromkeys(regions))
        if SAMPLE:
            if "서울특별시" not in regions:
                raise ValueError("시험 대상 서울특별시가 없습니다.")
            regions = ["서울특별시"]

        # 화면의 YYYY.MM 목록을 연도별로 묶습니다. 마지막 해는 12월이 없을 수 있습니다.
        periods = {}
        for month in sorted(set(common.get_dropdown_options(By.ID, start_id))):
            if re.fullmatch(r"\d{4}\.(0[1-9]|1[0-2])", month):
                year = int(month[:4])
                if year >= START_YEAR and (END_YEAR is None or year <= END_YEAR):
                    periods.setdefault(year, []).append(month)
        if not periods:
            raise ValueError("선택한 연도에 조회 가능한 월이 없습니다.")

        for region in regions:
            common.select_dropdown_by_text(By.ID, sido_id, region)
            for year, months in periods.items():
                name = f"{kind}_{region}_{year}.csv"
                print(name, months[0], "~", months[-1])
                common.select_dropdown_by_text(By.ID, start_id, months[0])
                if months[-1] not in common.get_dropdown_options(By.ID, end_id):
                    raise ValueError(f"{name}: 종료 월 {months[-1]}을 선택할 수 없습니다.")
                common.select_dropdown_by_text(By.ID, end_id, months[-1])
                old = common.find_element(By.CSS_SELECTOR, "#trade_table tbody")
                # 조회 클릭
                common.click_element(By.CSS_SELECTOR, "#filterCon button.btnSearch")
                wait.until(EC.staleness_of(old))
                common.wait_for_element_to_disappear(By.CSS_SELECTOR, ".loadingWrap", timeout=60)
                count = int(common.find_element(By.CSS_SELECTOR, "#tableTitle strong").text.replace(",", ""))
                if not count:
                    print("자료 없음:", name)
                    time.sleep(3)
                    continue

                # 다운로드 클릭
                common.click_element(By.CSS_SELECTOR, ".downBtnBox button.down_btn")
                # CSV 클릭
                common.click_element(By.ID, "ETS0100027Q_btnCsv")
                common.file_save("result", extension=".csv", start_wait=60, timeout=120)
                downloaded = Path(tmp) / "result.csv"
                with downloaded.open(encoding="utf-8-sig", newline="") as stream:
                    rows = csv.reader(stream)
                    if next(rows, None) != ["기간", "수출입구분", "지역", "성질명", "건수", "금액"]:
                        raise ValueError(f"{name}: CSV 열이 다릅니다.")
                    details = 0
                    for row in rows:
                        if row and row[0] == "총계":
                            continue
                        if len(row) != 6 or row[0].replace("-", ".") not in months or row[1:3] != [kind, region]:
                            raise ValueError(f"{name}: 조회 조건과 다른 데이터입니다.")
                        details += 1
                    if details != count:
                        raise ValueError(f"{name}: 화면 {count}건, CSV {details}건")
                downloaded.replace(OUT / name)
                print("저장 완료:", OUT / name)
                time.sleep(3)
'''
    source += "\n\ndef process():\n" + indent(body.strip(), "    ")
    source += "\n\n\nif __name__ == '__main__':\n    process()\n"
    compile(source, "입수.py", "exec")
    return {"code": source, "filename": "입수.py", "kind": "selenium", "job": job,
            "csv_name": "수출_서울특별시_2000.csv" if sample else "수출입구분_시도_연도.csv",
            "calls": 1 if sample else "실행 시 결정", "lint": "통과", "secrets": 0,
            "output": "csv", "url": page, "method": "Selenium",
            "notes": ["Chrome과 das_common.py가 필요합니다. 자료 없는 연도는 건너뛰고 검증된 동명 CSV는 교체합니다."]}


def expand_options(jobs, fields, mapped, limit):
    """Expand additional static filter lists, leaving navigation controls alone."""
    from .fetcher_screen import NAME, _value

    dimensions = []
    for field in fields:
        key = field.get("name", "")
        if (field.get("kind") not in {"select", "radio"} or not NAME.fullmatch(key)
                or key in mapped or key in dimensions or field.get("multiple")
                or key.lower().replace("_", "") in {
                    "page", "pageno", "pageindex", "pagesize", "rowcount", "limit", "sort", "orderby",
                    "order", "perpage", "searchtype", "language", "lang", "format", "pages", "rows"}):
            continue
        values = list(dict.fromkeys(_value(opt["value"]) for opt in field.get("options", [])
                                    if opt.get("value") and not opt.get("disabled")))
        if len(values) < 2:
            continue
        if len(jobs) * len(values) > limit:
            raise ValueError("전체 항목 조합이 500건을 넘습니다. 기간이나 항목을 나누세요.")
        jobs = [dict(job, params={**job["params"], key: value}) for job in jobs for value in values]
        dimensions.append(key)
    return jobs, dimensions


def table_source(job, folder, url, jobs, selector, save, comments, dimensions, *, compare=False, requests_columns=False):
    from .fetcher_screen import _hang, _pretty, _show_job

    fixed = parse_qsl(urlsplit(url).query, keep_blank_values=True)
    jobs = [_show_job(row) for row in jobs]
    for row in jobs:
        if save == "year" and not str(row.get("year", "")).isdigit():
            raise ValueError("연도 구분이 없어 한 파일 저장을 선택하세요.")
    return "\n".join(comments) + f'''
from io import StringIO
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.parse import urlencode, urlsplit
import pandas as pd
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from das_common import das_common

URL = {url.split("?")[0]!r}
FIXED = {fixed!r}
TABLE = {selector!r}
OUT = Path({folder!r})
SAVE = {save!r}
OPTIONS = {dimensions!r}


def process():
    # 주기, 항목, 기간별 조회 조건
    JOBS = {_hang(_pretty(jobs), 4)}
    OUT.mkdir(parents=True, exist_ok=True)
    groups = {{}}
    targets = []
    for job in JOBS:
        params = job["params"]
        pairs = [(k, v) for k, v in FIXED if k not in params]
        query = urlencode(pairs + list(params.items()), doseq=True)
        targets.append(URL + ("?" + query if query else ""))

    with das_common(targets[0], str(OUT.resolve()), headless=True, removefile=False) as common:
        driver = common.driver
        wait = WebDriverWait(driver, 20)
        first = True
        columns = None
        for job, target in zip(JOBS, targets):
            seen = set()
            while target:
                if target in seen or len(seen) >= 500:
                    raise ValueError("페이지 반복 또는 상한 도달. 기존 파일을 유지합니다.")
                seen.add(target)
                if not first:
                    driver.get(target)
                    common.wait_for_page_load()
                first = False
                if urlsplit(driver.current_url)[:2] != urlsplit(URL)[:2]:
                    raise ValueError("조회 사이트가 변경됐습니다.")
                message = driver.find_element(By.TAG_NAME, "body").text.lower()
                if "web firewall security policies" in message or "웹 방화벽" in message:
                    raise ValueError("웹 방화벽 차단으로 입수를 중단합니다.")

                # 병합된 행과 열을 펼치고 원문 숫자 표기를 유지합니다.
                table = wait.until(lambda d: d.find_element(By.CSS_SELECTOR, TABLE)
                                   if d.find_elements(By.CSS_SELECTOR, TABLE + " tr td") else False)
                width = driver.execute_script(
                    "return Math.max(...Array.from(arguments[0].rows, r => "
                    "Array.from(r.cells).reduce((n,c) => n+c.colSpan,0)))", table)
                frame = pd.read_html(StringIO(table.get_attribute("outerHTML")), header=0,
                                     keep_default_na=False, thousands=None,
                                     converters=dict.fromkeys(range(width), str))[0]
                if frame.empty or not frame.astype(str).apply(lambda col: col.str.contains(r"\\d")).any().any():
                    raise ValueError("선택한 표에 수치 데이터가 없습니다.")
                if columns is not None and list(frame.columns) != columns:
                    raise ValueError("조회 도중 표의 열이 변경됐습니다.")
                columns = list(frame.columns)
{'''                # 운영 requests 파일의 조건 열과 순서를 맞춥니다.
                if job["freq"]:
                    frame["FREQ"] = job["freq"]
                if job["item"] and "ITEM" not in frame.columns:
                    frame["ITEM"] = job["item"]
                if job.get("year"):
                    frame["year"] = job["year"]
''' if requests_columns else '''                for field in ("freq", "item"):
                    if job[field]:
                        frame.insert(len(frame.columns), "JOB_" + field.upper(), job[field])
                for key in OPTIONS:
                    frame.insert(len(frame.columns), "OPTION_" + key, job["params"][key])
'''}                groups.setdefault(job.get(SAVE, "") if SAVE != "one" else "", []).append(frame)

                # 같은 사이트의 다음 페이지 링크만 따라갑니다.
                links = driver.find_elements(By.CSS_SELECTOR, 'a[rel~="next"], a[aria-label="다음 페이지"], a[aria-label="Next page"]')
                target = next((a.get_attribute("href") for a in links if a.is_displayed()
                               and a.get_attribute("aria-disabled") != "true"), "")
                if target is None or (target and urlsplit(target)[:2] != urlsplit(URL)[:2]):
                    raise ValueError("다음 페이지 주소를 확인하세요.")

    # 모든 조회가 끝난 뒤에만 저장합니다.
    for key, frames in groups.items():
        suffix = "_" + key if key else ""
        path = OUT / ("{job}" + suffix + ".csv")
        with TemporaryDirectory(dir=OUT) as tmp:
            staged = Path(tmp) / path.name
            pd.concat(frames, ignore_index=True).drop_duplicates().to_csv(staged, index=False, encoding="utf-8-sig")
            staged.replace(path)
        print(path)
{'''        # 운영 입수 파일과 독립 조회 결과를 비교합니다.
        original = OUT.parent / path.name
        if not original.exists():
            raise FileNotFoundError(f"운영 입수 파일이 없습니다: {original}")
        expected = pd.read_csv(original, dtype=str, keep_default_na=False)
        actual = pd.read_csv(path, dtype=str, keep_default_na=False)
        if list(expected.columns) != list(actual.columns):
            raise ValueError(f"검수 열 구성이 다릅니다: {path.name}")
        columns = list(expected.columns)
        expected = expected.drop_duplicates().sort_values(columns).reset_index(drop=True)
        actual = actual.drop_duplicates().sort_values(columns).reset_index(drop=True)
        if not expected.equals(actual):
            raise ValueError(f"운영 입수와 검수 결과가 다릅니다: {path.name}")
        print(f"검수 일치: {path.name} ({len(actual)}행)")
''' if compare else ''}


if __name__ == "__main__":
    process()
'''
