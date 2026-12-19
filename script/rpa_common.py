"""Public browser RPA for PyNote. Requires selenium, beautifulsoup4 and Chrome."""
import base64
import csv
import io
import ipaddress
import json
import re
import shutil
import subprocess
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait


class AccessBlocked(ValueError):
    """The website explicitly refused this browser session."""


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
            self.downloads = root / "files"
            self.downloads.mkdir()
            options = webdriver.ChromeOptions()
            if self.headless:
                options.add_argument("--headless=new")
            options.add_argument("--window-size=1440,1000")
            options.add_argument("--force-device-scale-factor=1")
            options.add_argument(f"--user-data-dir={root / 'profile'}")
            options.add_experimental_option("prefs", {"download.default_directory": str(self.downloads), "download.prompt_for_download": False})
            self.driver = webdriver.Chrome(options=options)
            self.stack.callback(self.driver.quit)
            self.driver.execute_cdp_cmd("Browser.setDownloadBehavior", {
                "behavior": "allow", "downloadPath": str(self.downloads)})
            self.driver.set_page_load_timeout(self.timeout * 2)
            self.wait = WebDriverWait(self.driver, self.timeout, poll_frequency=0.25,
                                      ignored_exceptions=(StaleElementReferenceException,))
            self.main = self.driver.current_window_handle
            self.windows = {self.main}
            self.open()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *exc):
        self.stack.close()

    def open(self):
        for handle in self.driver.window_handles:
            if handle != self.main:
                self.driver.switch_to.window(handle)
                self.driver.close()
        self.driver.switch_to.window(self.main)
        self.windows = {self.main}
        self.driver.get(self.url)
        if not self.headless:
            self.driver.execute_cdp_cmd("Page.bringToFront", {})
            self.driver.switch_to.window(self.main)
        self._check()

    def _check(self):
        if urlsplit(self.driver.current_url)[:2] != self.origin:
            raise ValueError("조회 출처가 변경됐습니다.")
        text = self.driver.find_element(By.TAG_NAME, "body").text
        if re.search(r"web firewall security policies|웹\s*방화벽.{0,40}차단|access denied", text, re.IGNORECASE):
            raise AccessBlocked("사이트에서 접근을 거부했습니다. 입수를 중지합니다.")
        if "upstream connect error" in text.lower():
            raise ValueError("중계망 연결 오류로 원본 화면을 읽지 못했습니다.")

    def _surface(self, desktop=False):
        from PIL import Image

        self._popup()
        self.driver.switch_to.default_content()
        self._check()
        image = Image.open(io.BytesIO(self.driver.get_screenshot_as_png())).convert("RGB")
        if not desktop:
            return image, (0, 0)
        if self.headless:
            raise ValueError("데스크톱 조작은 --desktop으로 실행하세요.")
        from PIL import ImageChops, ImageGrab

        # Only operate within the unobscured Chrome viewport on a dedicated display.
        self.wait.until(lambda driver: driver.execute_script("return document.hasFocus()"))
        geometry = self.driver.execute_script("""
            return [screenX + (outerWidth-innerWidth)/2, screenY + outerHeight-innerHeight,
                    devicePixelRatio, document.hasFocus()];
        """)
        x, y, ratio, focused = geometry
        if not focused or ratio != 1:
            raise ValueError("Chrome 활성화 및 화면 배율 100%가 필요합니다.")
        x, y = round(x), round(y)
        actual = ImageGrab.grab((x, y, x + image.width, y + image.height)).convert("RGB")
        # Window managers add borders and a small shadow at the viewport edge.
        inset = (12, 12, image.width - 12, image.height - 12)
        if ImageChops.difference(image, actual).crop(inset).getbbox():
            y -= round(geometry[0] - self.driver.execute_script("return screenX"))
            actual = ImageGrab.grab((x, y, x + image.width, y + image.height)).convert("RGB")
        if ImageChops.difference(image, actual).crop(inset).getbbox():
            raise ValueError("Chrome 화면이 가려져 있거나 좌표가 달라졌습니다.")
        return actual, (x, y)

    def click_point(self, x, y, desktop=False):
        image, origin = self._surface(desktop)
        if not (0 <= x < image.width and 0 <= y < image.height):
            raise ValueError("클릭 위치가 화면 밖입니다.")
        if desktop:
            if not (12 <= x < image.width - 12 and 12 <= y < image.height - 12):
                raise ValueError("화면 테두리는 데스크톱 클릭 대상이 아닙니다.")
            import pyautogui

            pyautogui.click(origin[0] + x, origin[1] + y)
        else:
            for event, count in (("mousePressed", 1), ("mouseReleased", 1)):
                self.driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
                    "type": event, "x": x, "y": y, "button": "left", "clickCount": count})

    def click_ocr(self, word, desktop=False, lang="eng"):
        image, _ = self._surface(desktop)
        x, y = _word_center(image, word, lang)
        self.click_point(x, y, desktop)

    def replay(self, steps, desktop=False):
        if not isinstance(steps, list) or len(steps) > 60:
            raise ValueError("녹화는 최대 60단계입니다.")
        for step in steps:
            delay = float(step["delay"])
            if not 0 <= delay <= 30:
                raise ValueError("녹화 대기 시간을 확인하세요.")
            time.sleep(delay)
            image, _ = self._surface(desktop)
            if list(image.size) != step["size"]:
                raise ValueError("녹화 당시와 화면 크기가 다릅니다.")
            if step.get("word"):
                self.click_ocr(step["word"], desktop, step["lang"])
            else:
                x, y = step["point"]
                if _patch(image, x, y) != step["patch"]:
                    raise ValueError("녹화한 위치의 화면이 바뀌었습니다. 다시 녹화하세요.")
                self.click_point(x, y, desktop)
        if steps:
            self._popup()
            self._check()

    def record(self, path):
        """Capture only clicks in a private local preview, never global input."""
        options = webdriver.ChromeOptions()
        options.add_argument("--window-size=1300,950")
        with webdriver.Chrome(options=options) as preview:
            preview.get("about:blank")
            preview.execute_script("""
                document.title = "PyNote RPA 녹화";
                document.body.innerHTML = `
                <style>body{font:16px sans-serif}button,input,select{padding:9px}
                img{display:block;max-width:98vw;max-height:75vh;cursor:crosshair}</style>
                <h3>메뉴 이동만 기록하세요. 최종 조회·저장은 자동입니다.</h3>
                <button id="refresh">새로 고침</button>
                <input id="word" placeholder="OCR 단어 (비우면 좌표)">
                <select id="lang"><option>kor</option><option>eng</option><option>kor+eng</option></select>
                <button id="save">저장하고 종료</button><button id="cancel">취소</button>
                <p id="state"></p><img id="screen" alt="조회 화면">`;
                const el = id => document.getElementById(id);
                for (const name of ['save','refresh','cancel']) el(name).onclick=()=>{window.task={name}};
                el('screen').onclick=e=>{
                  const img=e.target;
                  window.task={name:'click',word:el('word').value.trim(),lang:el('lang').value,
                    x:Math.floor(e.offsetX*img.naturalWidth/img.width),
                    y:Math.floor(e.offsetY*img.naturalHeight/img.height)};
                };
            """)
            steps = []
            start = time.monotonic()
            message = "미리보기에서 클릭하세요. 인증정보는 입력하지 마세요."
            while True:
                image, _ = self._surface()
                data = io.BytesIO()
                image.save(data, format="PNG")
                preview.execute_script("""
                    document.getElementById('screen').src='data:image/png;base64,'+arguments[0];
                    document.getElementById('state').textContent=arguments[1];
                    document.getElementById('word').value='';
                    window.task=null;
                """, base64.b64encode(data.getvalue()).decode("ascii"), message)
                task = WebDriverWait(preview, 1800, poll_frequency=0.2).until(
                    lambda d: d.execute_script("return window.task"))
                if task["name"] == "cancel":
                    return
                if task["name"] == "save":
                    if path.exists() and task["name"] == "save" and message != "기존 녹화를 교체하려면 저장을 다시 누르세요.":
                        message = "기존 녹화를 교체하려면 저장을 다시 누르세요."
                        continue
                    path.write_text(json.dumps({"url": self.url, "steps": steps}, ensure_ascii=False), encoding="utf-8")
                    return
                if task["name"] == "refresh":
                    continue
                if len(steps) >= 60:
                    message = "60단계까지 저장할 수 있습니다."
                    continue
                step = {"size": list(image.size), "delay": round(min(30, time.monotonic() - start), 2)}
                if task["word"]:
                    step.update(word=task["word"], lang=task["lang"])
                else:
                    x, y = task["x"], task["y"]
                    step.update(point=[x, y], patch=_patch(image, x, y))
                try:
                    self.replay([{**step, "delay": 0}])
                except (ValueError, OSError, subprocess.SubprocessError, TimeoutException) as exc:
                    message = str(exc)
                    continue
                steps.append(step)
                start = time.monotonic()
                message = f"{len(steps)}개 기록 · 화면이 바뀌면 새로 고침"
                time.sleep(0.5)

    def _popup(self):
        handles = self.driver.window_handles
        new = set(handles) - self.windows
        if len(new) > 1:
            raise ValueError("팝업이 여러 개라 대상을 구분할 수 없습니다.")
        if new:
            self.driver.switch_to.window(new.pop())
            self.wait.until(lambda d: d.current_url != "about:blank")
            self.windows = set(handles)
            self._check()

    def _find(self, lookup):
        """Look in the current public window and same-origin frames only."""
        self._popup()
        self.driver.switch_to.default_content()
        self._check()

        def visit(depth):
            result = lookup()
            if result or depth >= 4:
                return result
            for frame in self.driver.find_elements(By.CSS_SELECTOR, "iframe,frame")[:20]:
                src = frame.get_attribute("src")
                if not frame.is_displayed() or (src and src not in ("about:blank", "about:srcdoc")
                                               and urlsplit(src)[:2] != self.origin):
                    continue
                self.driver.switch_to.frame(frame)
                current = self.driver.execute_script("return location.href")
                if current in ("about:blank", "about:srcdoc") or urlsplit(current)[:2] == self.origin:
                    self._check()
                    result = visit(depth + 1)
                    if result:
                        return result
                self.driver.switch_to.parent_frame()
            return None

        return visit(0)

    def _download_file(self):
        files = [f for f in self.downloads.iterdir() if f.is_file()]
        if any(p.name.startswith(".") or p.suffix in {".tmp", ".crdownload"} for p in files):
            return None
        if len(files) > 1:
            raise ValueError("여러 파일이 동시에 내려왔습니다. 한 개씩 처리하세요.")
        return files[0] if files and files[0].stat().st_size else None

    def download(self, params, label, stem):
        for key, value in params.items():
            self.select(key, value)
        if any(self.downloads.iterdir()):
            raise ValueError("이전 다운로드가 끝나지 않았습니다.")
        pattern = re.escape(label) if label else r"(?:CSV|엑셀|Excel|XLSX|파일)?\s*(?:다운로드|받기|download)|CSV|Excel|엑셀"
        button = self.wait.until(lambda _: self._find(lambda: self._button(pattern)))
        button.click()
        last = None

        def complete(_):
            nonlocal last
            self._popup()
            self._check()
            path = self._download_file()
            if not path:
                return False
            state = (path.name, path.stat().st_size, path.stat().st_mtime_ns)
            if state == last:
                return path
            last = state
            return False

        path = self.wait.until(complete)
        suffix = path.suffix.lower()
        _validate_file(path, suffix)
        name = stem + suffix
        self.reserve(name)
        with NamedTemporaryFile(dir=self.out, delete=False) as file:
            temp = Path(file.name)
        try:
            shutil.copyfile(path, temp)
            temp.replace(self.out / name)
            path.unlink()
        finally:
            temp.unlink(missing_ok=True)
        return self.out / name

    def _controls(self, name):
        return [e for e in self.driver.find_elements(By.NAME, name) if e.is_displayed() and e.is_enabled()]

    def get_options(self, name):
        element = self.wait.until(lambda _: self._find(lambda: self._controls(name)))[0]
        return [o.get_attribute("value") for o in Select(element).options if o.is_enabled() and o.get_attribute("value")]

    def select(self, name, value):
        values = [str(v) for v in value] if isinstance(value, list) else [str(value)]
        elements = self.wait.until(lambda _: self._find(lambda: self._controls(name)))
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
        self.wait.until(lambda _: self._find(lambda: self._button(re.escape(text)))).click()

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
            table = self._find(lambda: self._table(selector))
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
                button = self._find(lambda: self._button(labels))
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
        if not re.fullmatch(r"[\w.-]+\.(?:csv|xlsx|xls|json|zip|tsv)", filename):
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


def _validate_file(path, suffix):
    with path.open("rb") as file:
        sample = file.read(65536)
    head = sample.removeprefix(b"\xef\xbb\xbf").lstrip().lower()
    if (not head or head.startswith((b"<", b"access denied")) or b"web firewall security policies" in head
            or b"upstream connect error" in head):
        raise ValueError("안내 또는 오류 응답은 저장하지 않습니다.")
    if suffix in {".xlsx", ".zip"}:
        with zipfile.ZipFile(path) as archive:
            if not archive.namelist() or (suffix == ".xlsx" and "xl/workbook.xml" not in archive.namelist()):
                raise ValueError("통합 문서 또는 압축 파일 형식 오류")
    elif suffix == ".xls" and sample.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        return
    elif suffix in {".csv", ".tsv"}:
        if len(head.splitlines()) < 2 or not any(sep in head.splitlines()[0] for sep in (b",", b";", b"\t")):
            raise ValueError("CSV 열 또는 자료 행을 확인하세요.")
    elif suffix == ".json" and head.startswith((b"[", b"{")):
        if path.stat().st_size < 8_000_000:
            with path.open(encoding="utf-8-sig") as stream:
                obj = json.load(stream)
            if not obj or isinstance(obj, dict) and ("error" in obj or str(obj.get("statusCode", "200"))[:1] in "45"):
                raise ValueError("빈 응답 또는 JSON 오류입니다.")
    else:
        raise ValueError("지원하지 않는 다운로드 형식입니다.")


def _patch(image, x, y):
    import hashlib

    crop = image.crop((x - 12, y - 8, x + 12, y + 8))
    return hashlib.sha256(crop.tobytes()).hexdigest()


def _word_center(image, word, lang, retry=True):
    if lang not in {"eng", "kor", "kor+eng"} or not word.strip():
        raise ValueError("OCR 언어와 단어를 확인하세요.")
    data = io.BytesIO()
    image.save(data, format="PNG")
    result = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", "11", "-c", "tessedit_create_tsv=1"],
                            input=data.getvalue(), stdout=subprocess.PIPE, check=True, timeout=30)
    rows = csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE)
    matches = [row for row in rows if (row.get("text") or "").strip().casefold() == word.strip().casefold()
               and float(row["conf"]) >= 70]
    if not matches and retry:
        smaller = image.resize((image.width // 2, image.height // 2))
        x, y = _word_center(smaller, word, lang, False)
        return x * 2, y * 2
    if len(matches) != 1:
        raise ValueError("OCR 단어가 모호하거나 인식률이 낮습니다.")
    row = matches[0]
    return int(row["left"]) + int(row["width"]) // 2, int(row["top"]) + int(row["height"]) // 2
