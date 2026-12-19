"""Generate standalone das_common jobs for public table views."""
from urllib.parse import parse_qsl, urlsplit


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


def table_source(job, folder, url, jobs, selector, save, comments, dimensions, *, compare=False):
    from .fetcher_screen import _hang, _pretty, _show_job

    fixed = parse_qsl(urlsplit(url).query, keep_blank_values=True)
    jobs = [_show_job(row) for row in jobs]
    for row in jobs:
        if save == "year" and not str(row.get("year", "")).isdigit():
            raise ValueError("연도 구분이 없어 한 파일 저장을 선택하세요.")
    return "\n".join(comments) + f'''
from io import StringIO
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
                for field in ("freq", "item"):
                    if job[field]:
                        frame.insert(len(frame.columns), "JOB_" + field.upper(), job[field])
                for key in OPTIONS:
                    frame.insert(len(frame.columns), "OPTION_" + key, job["params"][key])
                groups.setdefault(job.get(SAVE, "") if SAVE != "one" else "", []).append(frame)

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
        pd.concat(frames, ignore_index=True).drop_duplicates().to_csv(path, index=False, encoding="utf-8-sig")
        print(path)
{'''        # 01시 운영 입수 파일과 독립 조회 결과를 비교합니다.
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
