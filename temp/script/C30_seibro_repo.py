"""
SEIBRO REPO지수 일자별물(평균)을 매입증권별로 조회해 엑셀로 저장합니다.

대상 화면
- https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/repo/BIP_CNTS09003V.xml&menuNo=236
- 메뉴: REPO지수 > 일자별물별(평균)

받는 파일
- 매입증권 전체부터 기타까지 화면 순서대로 S00 ~ S10
- 20130101부터 실행일까지
- 저장 이름: YYYYMMDD_S00.xlsx ... YYYYMMDD_S10.xlsx

실행 방법
1. 이 파일이 있는 script 폴더에 das_common.py를 두거나, 저장소 script/das_common.py를 사용합니다.
2. python C30_seibro_repo.py
3. 결과는 ../crawled 에 저장됩니다.

국내 IP에서 실행해야 합니다. SEIBRO는 해외 IP 접속을 막습니다.
사이트가 한 번에 긴 기간을 주지 않으면 연 단위로 받은 뒤 한 파일로 합칩니다.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

import pandas as pd
from selenium.webdriver.common.by import By

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
REPO_ROOT = ROOT.parent


def _prepare_import_path():
    """das_common.py를 현재 script 폴더 또는 저장소 script 폴더에서 찾습니다."""
    candidates = [SCRIPT_DIR, REPO_ROOT / "script", ROOT / "script"]
    for folder in candidates:
        if (folder / "das_common.py").is_file():
            path = str(folder)
            if path not in sys.path:
                sys.path.insert(0, path)
            return folder
    raise FileNotFoundError("das_common.py를 찾을 수 없습니다.")


_prepare_import_path()
from das_common import das_common  # noqa: E402

CONFIG_PATH = ROOT / "url" / "config.json"
CRAWLED_DIR = ROOT / "crawled"
DATE_RE = re.compile(r"(20\d{2})[-/.]?(\d{2})[-/.]?(\d{2})")
SERIES_COUNT = 11


DISCOVER_JS = r"""
const visible = (el) => {
  if (!el) return false;
  const style = window.getComputedStyle(el);
  if (style.display === 'none' || style.visibility === 'hidden') return false;
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
};
const textOf = (el) => ((el && (el.innerText || el.textContent)) || '').replace(/\s+/g, ' ').trim();
const cssPath = (el) => {
  if (!el) return '';
  if (el.id) return '#' + CSS.escape(el.id);
  const parts = [];
  let node = el;
  while (node && node.nodeType === 1 && parts.length < 6) {
    let part = node.tagName.toLowerCase();
    if (node.id) {
      parts.unshift('#' + CSS.escape(node.id));
      break;
    }
    const parent = node.parentElement;
    if (parent) {
      const same = Array.from(parent.children).filter((child) => child.tagName === node.tagName);
      if (same.length > 1) part += `:nth-of-type(${same.indexOf(node) + 1})`;
    }
    parts.unshift(part);
    node = parent;
  }
  return parts.join(' > ');
};
const byText = (words) => {
  const nodes = Array.from(document.querySelectorAll('a, button, img, input, span, div, td, label, p'));
  return nodes.find((el) => {
    if (!visible(el)) return false;
    const blob = [textOf(el), el.getAttribute('title') || '', el.getAttribute('alt') || '', el.getAttribute('value') || ''].join(' ');
    return words.some((word) => blob.includes(word));
  }) || null;
};
const labelNode = (word) => {
  const nodes = Array.from(document.querySelectorAll('th, td, label, span, div, p, dt, strong'));
  return nodes.find((el) => visible(el) && textOf(el).includes(word) && textOf(el).length < 40) || null;
};
const nearControl = (label, selector) => {
  if (!label) return null;
  const scope = label.closest('tr, li, dl, div, table, form') || label.parentElement;
  if (!scope) return null;
  const found = Array.from(scope.querySelectorAll(selector)).find(visible);
  if (found) return found;
  let sibling = label.nextElementSibling;
  while (sibling) {
    if (sibling.matches && sibling.matches(selector) && visible(sibling)) return sibling;
    const inner = sibling.querySelector && sibling.querySelector(selector);
    if (inner && visible(inner)) return inner;
    sibling = sibling.nextElementSibling;
  }
  return null;
};

const purchaseLabel = labelNode('매입증권');
const nativeSelect = nearControl(purchaseLabel, 'select')
  || Array.from(document.querySelectorAll('select')).find((el) => visible(el) && el.options.length >= 2);
const combo = nearControl(purchaseLabel, '.w2selectbox, [class*="selectbox"], [role="combobox"]');

const inputs = Array.from(document.querySelectorAll('input')).filter(visible);
const named = (words) => inputs.find((el) => {
  const id = ((el.id || '') + ' ' + (el.name || '') + ' ' + (el.title || '')).toLowerCase();
  return words.some((word) => id.includes(word));
});
const dateLike = inputs.filter((el) => {
  const id = (el.id || '') + ' ' + (el.name || '') + ' ' + (el.className || '');
  const value = el.value || '';
  return /cal|date|start|end|from|to|dt/i.test(id) || /^\d{4}[-/.]?\d{2}[-/.]?\d{2}$/.test(value);
});
const calendars = Array.from(document.querySelectorAll('.w2inputCalendar, [class*="inputCalendar"]')).filter(visible);
const startInput = named(['start', 'from', 'sd_start', 'strt'])
  || dateLike[0]
  || (calendars[0] && calendars[0].querySelector('input'));
const endInput = named(['end', 'to', 'sd_end'])
  || dateLike[1]
  || (calendars[1] && calendars[1].querySelector('input'));

const search = document.getElementById('image1')
  || Array.from(document.querySelectorAll('a, button, img, input[type="button"], input[type="image"], input[type="submit"]'))
      .find((el) => visible(el) && ['조회'].some((word) => [textOf(el), el.getAttribute('title') || '', el.getAttribute('alt') || '', el.getAttribute('value') || ''].join(' ').includes(word)))
  || byText(['조회']);
const excel = Array.from(document.querySelectorAll('a, button, img, input, span'))
  .find((el) => visible(el) && ['엑셀다운로드', '엑셀 다운로드', '엑셀'].some((word) => [textOf(el), el.getAttribute('title') || '', el.getAttribute('alt') || '', el.getAttribute('value') || ''].join(' ').includes(word)))
  || byText(['엑셀다운로드', '엑셀 다운로드', '엑셀']);

return {
  purchaseSelect: nativeSelect ? cssPath(nativeSelect) : '',
  purchaseCombo: combo ? cssPath(combo) : '',
  startInput: startInput ? cssPath(startInput) : '',
  endInput: endInput ? cssPath(endInput) : '',
  startId: startInput ? (startInput.id || '') : '',
  endId: endInput ? (endInput.id || '') : '',
  search: search ? cssPath(search) : '',
  excel: excel ? cssPath(excel) : '',
  body: textOf(document.body).slice(0, 400)
};
"""


SET_DATE_JS = r"""
const input = arguments[0];
const ymd = arguments[1];
const dashed = ymd.slice(0, 4) + '-' + ymd.slice(4, 6) + '-' + ymd.slice(6, 8);
const ids = [];
if (input) {
  if (input.id) ids.push(input.id.replace(/_input$/, ''));
  const host = input.closest('[id]');
  if (host && host.id) ids.push(host.id);
}
const seen = new Set();
for (const id of ids) {
  if (!id || seen.has(id)) continue;
  seen.add(id);
  const comp = window[id] || (window.WebSquare && WebSquare.util && WebSquare.util.getComponentById && WebSquare.util.getComponentById(id));
  if (comp && typeof comp.setValue === 'function') {
    try { comp.setValue(ymd); return 'component:' + id; } catch (e) {}
    try { comp.setValue(dashed); return 'component:' + id; } catch (e) {}
  }
}
if (!input) return '';
input.focus();
input.value = dashed;
input.dispatchEvent(new Event('input', {bubbles: true}));
input.dispatchEvent(new Event('change', {bubbles: true}));
input.blur();
return 'input';
"""


READ_SELECT_JS = r"""
const el = arguments[0];
if (!el) return [];
if (el.tagName === 'SELECT') {
  return Array.from(el.options).map((opt) => (opt.textContent || '').trim()).filter(Boolean);
}
return [];
"""


OPEN_COMBO_JS = r"""
const el = arguments[0];
if (!el) return false;
el.click();
return true;
"""


READ_COMBO_JS = r"""
const items = Array.from(document.querySelectorAll('.w2selectbox_item, .w2selectbox_over, [class*="selectbox"] td, [role="option"], li'));
const texts = [];
for (const item of items) {
  const text = (item.innerText || item.textContent || '').replace(/\s+/g, ' ').trim();
  if (text && text.length < 40 && !texts.includes(text)) texts.push(text);
}
return texts;
"""


CLICK_COMBO_OPTION_JS = r"""
const wanted = arguments[0];
const items = Array.from(document.querySelectorAll('.w2selectbox_item, .w2selectbox_over, [class*="selectbox"] td, [role="option"], li, td'));
const target = items.find((item) => ((item.innerText || item.textContent || '').replace(/\s+/g, ' ').trim() === wanted));
if (!target) return false;
target.click();
return true;
"""


def load_config():
    """설정 파일을 읽습니다."""
    if CONFIG_PATH.is_file():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
    return {
        "url": "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/repo/BIP_CNTS09003V.xml&menuNo=236",
        "start_dt": "20130101",
        "series_count": SERIES_COUNT,
        "timeout": 40,
    }


def today_stamp(today=None):
    """파일 이름에 쓸 실행일 YYYYMMDD를 만듭니다."""
    current = today or date.today()
    return current.strftime("%Y%m%d")


def parse_ymd(value):
    """YYYYMMDD 문자열을 date로 바꿉니다."""
    text = str(value).strip()
    return datetime.strptime(text, "%Y%m%d").date()


def year_windows(start, end):
    """시작일부터 종료일까지 연 단위 조회 구간을 만듭니다."""
    if start > end:
        raise ValueError("시작일이 종료일보다 늦습니다.")
    windows = []
    cursor = start
    while cursor <= end:
        year_end = date(cursor.year, 12, 31)
        if year_end > end:
            year_end = end
        windows.append((cursor.strftime("%Y%m%d"), year_end.strftime("%Y%m%d")))
        cursor = date(cursor.year + 1, 1, 1)
    return windows


def series_filename(stamp, index):
    """S00 형식의 저장 파일 이름을 만듭니다."""
    return f"{stamp}_S{index:02d}.xlsx"


def overseas_blocked(text):
    """해외 IP 차단 안내 화면인지 확인합니다."""
    blob = text or ""
    return "Access Restrictions for Overseas" in blob or (
        "SERVICE NOTICE" in blob and "overseas" in blob.lower()
    )


def extract_dates(frame):
    """표에서 날짜로 보이는 값을 YYYYMMDD 목록으로 모읍니다."""
    found = []
    if frame is None or frame.empty:
        return found
    values = list(frame.columns) + [item for row in frame.astype(str).values.tolist() for item in row]
    for value in values:
        match = DATE_RE.search(str(value))
        if not match:
            continue
        stamp = "".join(match.groups())
        try:
            datetime.strptime(stamp, "%Y%m%d")
        except ValueError:
            continue
        found.append(stamp)
    return found


def covers_start(frame, start_dt, slack_days=40):
    """받은 표가 요청 시작일 근처까지 포함하는지 봅니다."""
    stamps = extract_dates(frame)
    if not stamps:
        return False
    earliest = min(stamps)
    start = parse_ymd(start_dt)
    first = parse_ymd(earliest)
    return (first - start).days <= slack_days


def read_table(path):
    """엑셀 또는 HTML로 내려온 표를 문자열로 읽습니다."""
    raw = Path(path).read_bytes()
    head = raw.lstrip()[:300].lower()
    if head.startswith(b"<") or b"<html" in head or b"<table" in head:
        tables = None
        last_error = None
        for encoding in ("utf-8", "cp949", "euc-kr"):
            try:
                tables = pd.read_html(BytesIO(raw), header=0, encoding=encoding)
                break
            except (ValueError, UnicodeDecodeError) as error:
                last_error = error
        if not tables:
            raise ValueError(f"HTML 표를 찾지 못했습니다: {path}") from last_error
        frame = tables[0]
    else:
        try:
            frame = pd.read_excel(path, dtype=str)
        except Exception:
            frame = pd.read_excel(path, dtype=str, engine="xlrd")
    frame = frame.fillna("")
    frame.columns = [str(col).strip() for col in frame.columns]
    return frame.astype(str)


def looks_like_header(row, columns):
    """합칠 때 반복된 머리글 행인지 봅니다."""
    values = [str(item).strip() for item in row]
    return values == [str(col).strip() for col in columns]


def merge_tables(frames):
    """연 단위 표를 한 표로 합치고 반복 머리글은 제거합니다."""
    usable = [frame for frame in frames if frame is not None and not frame.empty]
    if not usable:
        return pd.DataFrame()
    columns = list(usable[0].columns)
    rows = []
    for frame in usable:
        current = frame.copy()
        current.columns = [str(col).strip() for col in current.columns]
        if list(current.columns) != columns and len(current.columns) == len(columns):
            current.columns = columns
        for record in current.itertuples(index=False, name=None):
            if looks_like_header(record, columns):
                continue
            rows.append(record)
    merged = pd.DataFrame(rows, columns=columns)
    return merged.drop_duplicates().reset_index(drop=True)


def write_xlsx(path, frame):
    """엑셀 파일을 새로 씁니다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_excel(path, index=False)


def snapshot_files(folder):
    """다운로드 직전 파일 목록을 저장합니다."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    return {path.name for path in folder.iterdir() if path.is_file()}


def accept_alert(bot):
    """조회 후 뜨는 확인 창이 있으면 닫고 문구를 돌려줍니다."""
    try:
        alert = bot.driver.switch_to.alert
        text = alert.text
        alert.accept()
        return text or ""
    except Exception:
        return ""


def wait_ready(bot, timeout):
    """WebSquare 화면 또는 해외 차단 안내가 나타날 때까지 기다립니다."""
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        last = bot.driver.execute_script("return document.body ? document.body.innerText : ''") or ""
        if overseas_blocked(last):
            raise RuntimeError(
                "SEIBRO가 해외 IP 접속을 차단했습니다. 국내 PC에서 다시 실행하세요."
            )
        ready = bot.driver.execute_script(
            """
            const text = document.body ? document.body.innerText : '';
            const hasControl = !!document.querySelector('select, .w2selectbox, #image1, input');
            return hasControl && (text.includes('매입증권') || text.includes('조회') || !!document.getElementById('image1'));
            """
        )
        if ready or "매입증권" in last or "일자별" in last or "조회" in last:
            return last
        time.sleep(0.5)
    raise TimeoutError(f"조회 화면을 찾지 못했습니다: {last[:200]}")


def discover(bot):
    """화면에서 매입증권, 기간, 조회, 엑셀 위치를 찾습니다."""
    info = bot.driver.execute_script(DISCOVER_JS) or {}
    missing = [name for name in ("startInput", "endInput", "search", "excel") if not info.get(name)]
    if not info.get("purchaseSelect") and not info.get("purchaseCombo"):
        missing.append("purchase")
    if missing:
        raise RuntimeError("화면 요소를 찾지 못했습니다: " + ", ".join(missing) + f" / {info}")
    return info


def css(bot, selector, timeout=20):
    """CSS 선택자로 요소를 찾습니다."""
    return bot.find_element(By.CSS_SELECTOR, selector, timeout=timeout, retry=2, retry_sleep=1)


def click_css(bot, selector, timeout=20):
    """CSS 선택자로 요소를 클릭합니다."""
    bot.click_element(By.CSS_SELECTOR, selector, timeout=timeout, retry=2, retry_sleep=1)


def purchase_options(bot, info):
    """매입증권 목록을 화면에서 읽습니다."""
    if info.get("purchaseSelect"):
        element = css(bot, info["purchaseSelect"])
        options = bot.driver.execute_script(READ_SELECT_JS, element) or []
        if options:
            return options
        return bot.get_dropdown_options(By.CSS_SELECTOR, info["purchaseSelect"], option_type="text")
    combo = css(bot, info["purchaseCombo"])
    bot.driver.execute_script(OPEN_COMBO_JS, combo)
    time.sleep(0.6)
    options = bot.driver.execute_script(READ_COMBO_JS) or []
    bot.driver.execute_script("document.body.click();")
    cleaned = []
    for text in options:
        if text not in cleaned:
            cleaned.append(text)
    return cleaned


def choose_purchase(bot, info, label):
    """매입증권 하나를 선택합니다."""
    if info.get("purchaseSelect"):
        bot.select_dropdown_by_text(By.CSS_SELECTOR, info["purchaseSelect"], label)
        return
    combo = css(bot, info["purchaseCombo"])
    bot.driver.execute_script(OPEN_COMBO_JS, combo)
    time.sleep(0.5)
    ok = bot.driver.execute_script(CLICK_COMBO_OPTION_JS, label)
    if not ok:
        raise RuntimeError(f"매입증권 옵션을 선택하지 못했습니다: {label}")
    time.sleep(0.3)


def set_period(bot, info, start_dt, end_dt):
    """조회 시작일과 종료일을 넣습니다."""
    start_el = css(bot, info["startInput"])
    end_el = css(bot, info["endInput"])
    bot.driver.execute_script(SET_DATE_JS, start_el, start_dt)
    bot.driver.execute_script(SET_DATE_JS, end_el, end_dt)
    # 달력 값이 비어 있으면 공통 입력 함수로 한 번 더 넣습니다.
    start_value = (start_el.get_attribute("value") or "").replace("-", "").replace(".", "").replace("/", "")
    end_value = (end_el.get_attribute("value") or "").replace("-", "").replace(".", "").replace("/", "")
    if start_dt not in start_value:
        bot.set_input_value(By.CSS_SELECTOR, info["startInput"], start_dt)
    if end_dt not in end_value:
        bot.set_input_value(By.CSS_SELECTOR, info["endInput"], end_dt)


def wait_after_search(bot, timeout=40):
    """조회 클릭 뒤 결과 또는 안내 창을 기다립니다."""
    time.sleep(1.0)
    alert_text = accept_alert(bot)
    deadline = time.time() + timeout
    while time.time() < deadline:
        alert_text = alert_text or accept_alert(bot)
        busy = bot.driver.execute_script(
            """
            const ids = ['___processbar2', '___progress', '___modal'];
            return ids.some((id) => {
              const el = document.getElementById(id);
              if (!el) return false;
              const style = window.getComputedStyle(el);
              return style.display !== 'none' && style.visibility !== 'hidden';
            });
            """
        )
        if not busy:
            return alert_text
        time.sleep(0.4)
    return alert_text


def download_excel(bot, info, down_path, save_stem):
    """엑셀 버튼을 누르고 받은 파일을 저장합니다."""
    before = snapshot_files(down_path)
    since_ts = time.time()
    click_css(bot, info["excel"])
    alert_text = accept_alert(bot)
    if alert_text:
        raise RuntimeError(f"엑셀 다운로드 안내: {alert_text}")
    bot.file_save(
        file_nm=save_stem,
        down_path=str(down_path),
        before_files=before,
        since_ts=since_ts,
        pre_sleep=1,
        timeout=180,
        start_wait=60,
    )
    matches = sorted(Path(down_path).glob(save_stem + ".*"), key=lambda path: path.stat().st_mtime, reverse=True)
    if not matches:
        raise FileNotFoundError(f"저장 파일이 없습니다: {save_stem}")
    return matches[0]


def query_once(bot, info, purchase, start_dt, end_dt, down_path, stem):
    """매입증권과 기간을 넣고 조회한 뒤 엑셀을 받습니다."""
    choose_purchase(bot, info, purchase)
    set_period(bot, info, start_dt, end_dt)
    click_css(bot, info["search"])
    alert_text = wait_after_search(bot)
    saved = download_excel(bot, info, down_path, stem)
    frame = read_table(saved)
    return saved, frame, alert_text


def collect_series(bot, info, purchase, start_dt, end_dt, down_path, work_dir, stamp, index, force_yearly=False):
    """한 매입증권의 전기간 엑셀을 만듭니다."""
    final_path = Path(down_path) / series_filename(stamp, index)
    if not force_yearly:
        stem = f"_tmp_{stamp}_S{index:02d}_full"
        try:
            saved, frame, alert_text = query_once(
                bot, info, purchase, start_dt, end_dt, work_dir, stem
            )
            limited = bool(alert_text) and any(word in alert_text for word in ("기간", "1년", "초과", "이내"))
            if not limited and covers_start(frame, start_dt):
                write_xlsx(final_path, frame)
                Path(saved).unlink(missing_ok=True)
                return final_path, False
            Path(saved).unlink(missing_ok=True)
            print(f"  {purchase}: 전기간 한 번에 받지 못해 연 단위로 다시 받습니다.")
        except Exception as error:
            print(f"  {purchase}: 전기간 조회 실패, 연 단위로 다시 받습니다. ({error})")

    frames = []
    for year_start, year_end in year_windows(parse_ymd(start_dt), parse_ymd(end_dt)):
        stem = f"_tmp_{stamp}_S{index:02d}_{year_start}_{year_end}"
        saved, frame, _alert = query_once(bot, info, purchase, year_start, year_end, work_dir, stem)
        frames.append(frame)
        Path(saved).unlink(missing_ok=True)
        print(f"  {purchase}: {year_start}~{year_end} {len(frame)}행")
    merged = merge_tables(frames)
    if merged.empty:
        raise RuntimeError(f"{purchase} 조회 결과가 비어 있습니다.")
    write_xlsx(final_path, merged)
    return final_path, True


def validate_options(options, expected):
    """전체부터 기타까지 요청한 개수인지 확인합니다."""
    cleaned = [text.strip() for text in options if str(text).strip()]
    if len(cleaned) < expected:
        raise RuntimeError(f"매입증권 옵션이 {expected}개가 아닙니다: {cleaned}")
    chosen = cleaned[:expected]
    if "전체" not in chosen[0]:
        raise RuntimeError(f"첫 매입증권이 전체가 아닙니다: {chosen}")
    if "기타" not in chosen[-1]:
        raise RuntimeError(f"마지막 매입증권이 기타가 아닙니다: {chosen}")
    return chosen


def collect(config=None, down_path=None, headless=None):
    """매입증권 S00~S10 전기간 엑셀을 받습니다."""
    config = config or load_config()
    url = os.environ.get("SEIBRO_REPO_URL", config["url"])
    start_dt = os.environ.get("SEIBRO_START_DT", config.get("start_dt", "20130101"))
    end_dt = os.environ.get("SEIBRO_END_DT", today_stamp())
    expected = int(config.get("series_count", SERIES_COUNT))
    timeout = int(config.get("timeout", 40))
    if headless is None:
        headless = os.environ.get("SEIBRO_HEADLESS", "1") != "0"
    crawled = Path(down_path or CRAWLED_DIR)
    crawled.mkdir(parents=True, exist_ok=True)
    work_dir = crawled / "_tmp"
    work_dir.mkdir(parents=True, exist_ok=True)
    stamp = today_stamp()

    print("SEIBRO REPO지수 일자별물(평균) 엑셀 입수를 시작합니다.")
    print(f"기간 {start_dt} ~ {end_dt}")

    saved = []
    with das_common(
        url,
        down_path=str(work_dir),
        headless=headless,
        removefile=False,
        is_user_agent_normal_chrome=True,
    ) as bot:
        bot.wait_for_page_load(timeout=timeout)
        wait_ready(bot, timeout)
        info = discover(bot)
        options = validate_options(purchase_options(bot, info), expected)
        print("매입증권: " + ", ".join(f"S{i:02d}={name}" for i, name in enumerate(options)))

        yearly = False
        for index, name in enumerate(options):
            path, used_yearly = collect_series(
                bot,
                info,
                name,
                start_dt,
                end_dt,
                crawled,
                work_dir,
                stamp,
                index,
                force_yearly=yearly,
            )
            yearly = yearly or used_yearly
            saved.append(path)
            print(f"저장 {path.name} ({name})")

    for leftover in work_dir.glob("*"):
        if leftover.is_file():
            leftover.unlink()
    print("SEIBRO REPO 엑셀 입수가 끝났습니다.")
    return saved


def main():
    try:
        collect()
    except Exception as error:
        print(f"입수 실패: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
