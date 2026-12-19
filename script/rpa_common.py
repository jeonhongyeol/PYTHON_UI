"""Public browser RPA for PyNote. Requires selenium, beautifulsoup4 and Chrome."""
import csv
import ipaddress
import re
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait


class rpa_common:
    """One context per job. No shared browser, clipboard or desktop."""

    def __init__(self, url, down_path="../crawled", headless=True, timeout=20):
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if (parts.scheme not in ("http", "https") or parts.username is not None
                or (address and (not address.is_global or address.is_multicast))
                or (not address and ("." not in host or re.fullmatch(r"[0-9.]+", host)))
                or host.endswith((".local", ".localhost", ".internal"))):
            raise ValueError("공개 화면 주소를 확인하세요.")
        self.url = url
        self.origin = parts[:2]
        self.out = Path(down_path).resolve()
        self.headless = headless
        self.timeout = timeout
        self.stack = ExitStack()
        self.locked = set()

    def __enter__(self):
        self.out.mkdir(parents=True, exist_ok=True)
        try:
            root = Path(self.stack.enter_context(TemporaryDirectory(prefix="pynote-rpa-")))
            options = webdriver.ChromeOptions()
            if self.headless:
                options.add_argument("--headless=new")
            options.add_argument("--window-size=1440,1000")
            options.add_argument(f"--user-data-dir={root / 'profile'}")
            options.add_experimental_option("prefs", {"download.default_directory": str(root)})
            self.driver = webdriver.Chrome(options=options)
            self.stack.callback(self.driver.quit)
            self.driver.set_page_load_timeout(self.timeout * 2)
            self.wait = WebDriverWait(self.driver, self.timeout, poll_frequency=0.25,
                                      ignored_exceptions=(StaleElementReferenceException,))
            self.open()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *exc):
        self.stack.close()

    def open(self):
        self.driver.get(self.url)
        self._check()

    def _check(self):
        if urlsplit(self.driver.current_url)[:2] != self.origin:
            raise ValueError("조회 출처가 변경됐습니다.")
        text = self.driver.find_element(By.TAG_NAME, "body").text
        if re.search(r"web firewall security policies|웹\s*방화벽.{0,40}차단|access denied|upstream connect error", text, re.IGNORECASE):
            raise ValueError("차단 또는 연결 오류로 입수를 중지합니다.")

    def _controls(self, name):
        return [e for e in self.driver.find_elements(By.NAME, name) if e.is_displayed() and e.is_enabled()]

    def get_options(self, name):
        element = self.wait.until(lambda _: self._controls(name))[0]
        return [o.get_attribute("value") for o in Select(element).options if o.is_enabled() and o.get_attribute("value")]

    def select(self, name, value):
        values = [str(v) for v in value] if isinstance(value, list) else [str(value)]
        elements = self.wait.until(lambda _: self._controls(name))
        control = elements[0]
        if control.tag_name == "select":
            menu = Select(control)
            if menu.is_multiple:
                menu.deselect_all()
            for v in values:
                self.wait.until(lambda _, v=v: v in [o.get_attribute("value") for o in menu.options if o.is_enabled()])
                menu.select_by_value(v)
        elif control.get_attribute("type") in ("checkbox", "radio"):
            if not set(values).issubset({e.get_attribute("value") for e in elements}):
                raise ValueError(f"{name} 옵션을 찾을 수 없습니다.")
            for element in elements:
                wanted = element.get_attribute("value") in values
                if element.is_selected() != wanted and (wanted or element.get_attribute("type") == "checkbox"):
                    element.click()
        elif control.get_attribute("type") in ("text", "number", "search", "date", "month", "textarea"):
            if control.get_attribute("value") != values[0]:
                self.driver.execute_script("""
                    arguments[0].value = arguments[1];
                    for (const ev of ['input','change']) arguments[0].dispatchEvent(new Event(ev,{bubbles:true}));
                """, control, values[0])
                if control.get_attribute("value") != values[0]:
                    raise ValueError(f"{name} 입력값을 확인하세요.")
        else:
            raise ValueError(f"{name} 입력 형식을 지원하지 않습니다.")

    def _button(self, labels, scope=None):
        candidates = []
        # 한 번의 브라우저 호출로 후보 이름을 읽어 긴 메뉴에서도 왕복을 줄입니다.
        buttons = self.driver.execute_script("""
            const root = arguments[0] || document;
            return Array.from(root.querySelectorAll(
                'button,input[type="submit"],input[type="button"],a,[role="button"]'
            ), e => [e, [e.innerText, e.getAttribute("aria-label"), e.value, e.title,
                        e.rel === "next" ? "next" : ""]]);
        """, scope)
        for element, labels_on_screen in buttons:
            if not any(re.fullmatch(labels, (text or "").strip(), re.IGNORECASE) for text in labels_on_screen):
                continue
            if (element.is_displayed() and element.is_enabled() and element.get_attribute("aria-disabled") != "true"
                    and "disabled" not in (element.get_attribute("class") or "").split()):
                href = element.get_attribute("href")
                if href and not href.startswith("javascript:") and urlsplit(href)[:2] != self.origin:
                    raise ValueError("다른 출처의 버튼입니다.")
                candidates.append(element)
        if len(candidates) > 1:
            raise ValueError("같은 이름의 버튼이 여러 개입니다. 조회 범위를 확인하세요.")
        return candidates[0] if candidates else None

    def click_text(self, text):
        self.wait.until(lambda _: self._button(re.escape(text))).click()

    def _table(self, selector):
        tables = [e for e in self.driver.find_elements(By.CSS_SELECTOR, selector)
                  if e.is_displayed() and e.find_elements(By.CSS_SELECTOR, "tr td")]
        if len(tables) > 1:
            raise ValueError("결과 표가 여러 개입니다. 표를 선택하세요.")
        return tables[0] if tables else None

    def _read(self, selector, before=None):
        candidate = None

        def ready(_):
            nonlocal candidate
            self._check()
            table = self._table(selector)
            if not table or table.get_attribute("aria-busy") == "true":
                return False
            html = table.get_attribute("outerHTML")
            if before and (table.id, html) == before:
                return False
            # 로딩 중간의 표를 저장하지 않도록 한 번 더 확인합니다.
            if candidate != (table.id, html):
                candidate = (table.id, html)
                return False
            return table, html

        try:
            table, html = self.wait.until(ready)
        except TimeoutException as exc:
            raise ValueError("조회 결과가 갱신되지 않아 기존 파일을 유지합니다.") from exc
        grid = _table_rows(BeautifulSoup(html, "html.parser").find("table"))
        if len(grid) < 2 or not any(re.search(r"\d", cell) for row in grid[1:] for cell in row):
            raise ValueError("수치가 포함된 결과 표가 없습니다.")
        return (table.id, html), grid

    def collect(self, params, selector="table", submit=True, limit=500):
        for name, value in params.items():
            self.select(name, value)
        before = None
        if submit:
            controls = self._controls(next(iter(params))) if params else []
            form = self.driver.execute_script("return arguments[0].form", controls[0]) if controls else None
            if form and urlsplit(form.get_attribute("action"))[:2] != self.origin:
                raise ValueError("다른 출처의 조회 양식입니다.")
            labels = r"조회|조회하기|검색|검색하기|search|query|apply|view results"
            button = self._button(labels, form)
            if not button and form:
                button = self._button(labels)
            if not button:
                raise ValueError("조회 버튼을 찾지 못했습니다.")
            action = button.get_dom_attribute("formaction")
            if action and urlsplit(button.get_attribute("formAction"))[:2] != self.origin:
                raise ValueError("다른 출처의 조회 버튼입니다.")
            table = self._table(selector)
            before = (table.id, table.get_attribute("outerHTML")) if table else None
            button.click()
        rows = {}
        pages = set()
        headers = None
        for _ in range(limit):
            before, grid = self._read(selector, before)
            signature = hash(tuple(map(tuple, grid)))
            if signature in pages or (headers and grid[0] != headers):
                raise ValueError("페이지 반복 또는 열 변경을 확인하세요.")
            pages.add(signature)
            headers = grid[0]
            for row in grid[1:]:
                if len(row) != len(headers):
                    raise ValueError("표의 열 개수가 일치하지 않습니다.")
                rows[tuple(row)] = None
            button = self._button(r"다음|다음\s*페이지|next(?: page)?|›")
            if not button:
                return headers, list(rows)
            button.click()
        raise ValueError("페이지 한도를 초과했습니다.")

    def reserve(self, filename):
        if not re.fullmatch(r"[\w.-]+\.csv", filename):
            raise ValueError("CSV 파일명을 확인하세요.")
        if filename not in self.locked:
            lock = self.out / (filename + ".lock")
            try:
                lock.touch(exist_ok=False)
            except FileExistsError as exc:
                raise RuntimeError(f"같은 파일을 사용하는 작업이 있습니다. {filename}") from exc
            self.stack.callback(lock.unlink, missing_ok=True)
            self.locked.add(filename)

    def save_csv(self, filename, header, rows):
        self.reserve(filename)
        if not rows:
            raise ValueError("저장할 행이 없습니다.")
        with NamedTemporaryFile(dir=self.out, delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            with temp.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(header)
                writer.writerows(dict.fromkeys(map(tuple, rows)))
            temp.replace(self.out / filename)
        finally:
            temp.unlink(missing_ok=True)

def _table_rows(table):
    rows, headers = [], []
    occupied = {}
    data_seen = False
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table or tr.find_parent("tfoot") is not None:
            continue
        cells = tr.find_all(["th", "td"], recursive=False)
        header = bool(cells) and (tr.find_parent("thead") is not None or (
            not data_seen and all(cell.name == "th" for cell in cells)))
        if not header:
            data_seen = True
        row_index = len(rows)
        column = 0
        for cell in cells:
            try:
                width = max(1, min(100, int(cell.get("colspan") or 1)))
                height = max(1, min(100, int(cell.get("rowspan") or 1)))
            except ValueError:
                width, height = 1, 1
            while any((row_index, column + offset) in occupied for offset in range(width)):
                column += 1
            text = cell.get_text(" ", strip=True)
            for offset in range(width):
                for down in range(height):
                    occupied[row_index + down, column + offset] = text if header or offset == 0 else ""
            column += width
        row_values = {col: value for (row, col), value in occupied.items() if row == row_index}
        # Expired cells are never used again.
        for col in row_values:
            del occupied[row_index, col]
        rows.append([row_values.get(col, "") for col in range(max(row_values, default=-1) + 1)])
        headers.append(header)
    depth = next((i for i, is_header in enumerate(headers) if not is_header), len(headers))
    if depth > 1:
        levels = rows[:depth]
        names = []
        for col in range(max(map(len, levels))):
            parts = [level[col] for level in levels if col < len(level) and level[col]]
            names.append(" / ".join(dict.fromkeys(parts)))
        rows = [names, *rows[depth:]]
    return [row for row in rows if any(row)]
