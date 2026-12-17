"""Assemble offline acquisition and validation scripts. No model and no network."""
import ast
import calendar
import csv
import difflib
import io
import json
import re
import sqlite3
import tokenize
from contextvars import ContextVar
from datetime import date, timedelta
from inspect import getsource
from pathlib import Path
from textwrap import dedent

from app.safety import contains_secret, public_https
from engine.nocode_html import safe_cell

ROOT = Path(__file__).resolve().parents[1]
DATE_FORMATS = ("%Y%m%d", "%Y-%m-%d", "%Y%m", "%Y/%m/%d")
FILE_TEMPLATES = ("{job}_{day}", "{day}_{job}", "{job}", "{day}")
JOB = re.compile(r"[A-Za-z가-힣_][A-Za-z0-9가-힣_]{0,40}\Z")
PARAM = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,40}\Z")
DATE_PARAM = re.compile(r"start|end|begin|period|bgnde|endde|ymd|date|day|dt", re.I)
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])$", re.I)
BY = {
    "id": "By.ID",
    "class": "By.CLASS_NAME",
    "css": "By.CSS_SELECTOR",
    "name": "By.NAME",
    "xpath": "By.XPATH",
}
CALLS = (
    "click_element",
    "find_element",
    "find_elements",
    "set_input_value",
    "select_dropdown_by_text",
    "wait_for_page_load",
    "wait_for_element_to_disappear",
    "file_save",
    "get_latest_downloaded_file",
)


CONTRACT_ROOT = ContextVar("nocode_contract_root", default=None)


def _decorator_names(fn):
    names = []
    for item in fn.decorator_list:
        target = item.func if isinstance(item, ast.Call) else item
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
    return names


def _function_spec(fn):
    decorators = _decorator_names(fn)
    static = "staticmethod" in decorators
    klass = "classmethod" in decorators
    positional = [arg.arg for arg in fn.args.posonlyargs] + [arg.arg for arg in fn.args.args]
    defaults = list(fn.args.defaults)
    required_count = len(positional) - len(defaults)
    required = positional[:required_count]
    optional = positional[required_count:]
    kw_required = [arg.arg for arg, default in zip(fn.args.kwonlyargs, fn.args.kw_defaults) if default is None]
    kw_optional = [arg.arg for arg, default in zip(fn.args.kwonlyargs, fn.args.kw_defaults) if default is not None]
    if not static:
        if not required or required[0] not in {"self", "cls"}:
            return None
        required = required[1:]
    return {
        "required": required,
        "optional": optional,
        "kw_required": kw_required,
        "kw_optional": kw_optional,
        "posonly": [arg.arg for arg in fn.args.posonlyargs if arg.arg not in {"self", "cls"}],
        "static": static,
        "classmethod": klass,
        "vararg": fn.args.vararg.arg if fn.args.vararg else "",
        "kwarg": fn.args.kwarg.arg if fn.args.kwarg else "",
        "line": fn.lineno,
    }


def methods():
    """Read das_common with AST only. Do not import or execute the module."""
    from engine.common_contract import contract_source

    path, _origin = contract_source(CONTRACT_ROOT.get())
    with tokenize.open(path) as stream:
        tree = ast.parse(stream.read(), filename=str(path))
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != "das_common":
            continue
        for fn in node.body:
            if not isinstance(fn, ast.FunctionDef) or fn.name in found:
                continue
            spec = _function_spec(fn)
            if spec is not None:
                found[fn.name] = spec
    return found


def assert_contract():
    rows = methods()
    expected = {
        "click_element": ["by", "identifier"],
        "find_element": ["by", "identifier"],
        "find_elements": ["by", "identifier"],
        "set_input_value": ["by", "identifier", "value"],
        "select_dropdown_by_text": ["by", "identifier", "text"],
        "wait_for_page_load": [],
        "wait_for_element_to_disappear": ["by", "identifier"],
        "file_save": ["file_nm"],
        "get_latest_downloaded_file": ["down_path"],
        "__init__": ["target_url", "down_path"],
    }
    for name, required in expected.items():
        if name not in rows or rows[name]["required"] != required:
            raise RuntimeError(f"das_common.{name} 정의가 코드 생성 계약과 다릅니다.")
    return rows


def file_stem(template, job):
    if template not in FILE_TEMPLATES or not JOB.fullmatch(job or ""):
        raise ValueError("작업명과 파일명 형식을 확인하세요.")
    if RESERVED.fullmatch(job):
        raise ValueError("예약된 Windows 파일명은 사용할 수 없습니다.")
    return template


def file_day(base_day, shift):
    origin = base_day or date.today()
    if shift == -1:
        return origin - timedelta(days=1)
    if shift == "prev-month":
        return date(origin.year, origin.month, 1) - timedelta(days=1)
    if shift == "this-month":
        return date(origin.year, origin.month, calendar.monthrange(origin.year, origin.month)[1])
    if shift == "prev-year":
        last = calendar.monthrange(origin.year - 1, origin.month)[1]
        return date(origin.year - 1, origin.month, min(origin.day, last))
    return origin


def file_note(base_day, shift):
    if base_day and shift == "prev-year":
        end = file_day(base_day, shift).strftime("%Y%m%d")
        return f"파일명의 날짜는 업무 기준일 {base_day.strftime('%Y%m%d')}의 전년 같은 날 {end}입니다. 실행 시점의 오늘은 run_day입니다."
    if base_day and shift == "this-month":
        end = file_day(base_day, shift).strftime("%Y%m%d")
        return f"파일명의 날짜는 업무 기준일 {base_day.strftime('%Y%m%d')}의 당월 말일 {end}입니다. 실행 시점의 오늘은 run_day입니다."
    if base_day and shift == "prev-month":
        end = file_day(base_day, shift).strftime("%Y%m%d")
        return f"파일명의 날짜는 업무 기준일 {base_day.strftime('%Y%m%d')}의 전월 말일 {end}입니다. 실행 시점의 오늘은 run_day입니다."
    if base_day and shift == -1:
        end = file_day(base_day, shift).strftime("%Y%m%d")
        return f"파일명의 날짜는 업무 기준일 {base_day.strftime('%Y%m%d')}의 어제 {end}입니다. 실행 시점의 오늘은 run_day입니다."
    if base_day:
        return f"파일명의 날짜는 업무 기준일 {base_day.strftime('%Y%m%d')}입니다. 실행 시점의 오늘은 run_day입니다."
    if shift == -1:
        return "파일명의 날짜는 실행일의 어제입니다. 실행 시점의 오늘은 run_day입니다."
    if shift == "prev-month":
        return "파일명의 날짜는 실행일의 전월 말일입니다. 실행 시점의 오늘은 run_day입니다."
    if shift == "this-month":
        return "파일명의 날짜는 실행일의 당월 말일입니다. 실행 시점의 오늘은 run_day입니다."
    if shift == "prev-year":
        return "파일명의 날짜는 실행일의 전년 같은 날입니다. 실행 시점의 오늘은 run_day입니다."
    return "날짜와 파일명은 실행 시점의 오늘 날짜로 만듭니다."


def day_line(shift, source):
    if shift == -1:
        return f"day = ({source} - timedelta(days=1)).strftime(DATE_FORMAT)\n"
    if shift == "prev-month":
        return f"day = (date({source}.year, {source}.month, 1) - timedelta(days=1)).strftime(DATE_FORMAT)\n"
    if shift == "this-month":
        return f"day = date({source}.year, {source}.month, calendar.monthrange({source}.year, {source}.month)[1]).strftime(DATE_FORMAT)\n"
    if shift == "prev-year":
        return (
            f"day = date({source}.year - 1, {source}.month, "
            f"min({source}.day, calendar.monthrange({source}.year - 1, {source}.month)[1])).strftime(DATE_FORMAT)\n"
        )
    return f"day = {source}.strftime(DATE_FORMAT)\n"


def range_lines(source):
    return (
        f"start_day = date({source}.year, {source}.month, 1).strftime(DATE_FORMAT)\n"
        f"end_day = date({source}.year, {source}.month, calendar.monthrange({source}.year, {source}.month)[1]).strftime(DATE_FORMAT)\n"
    )


def month_bounds(origin):
    start = date(origin.year, origin.month, 1)
    end = date(origin.year, origin.month, calendar.monthrange(origin.year, origin.month)[1])
    return start, end


def daily_lines(source):
    return (
        f"period_start = date({source}.year, {source}.month, 1)\n"
        f"period_end = date({source}.year, {source}.month, calendar.monthrange({source}.year, {source}.month)[1])\n"
        "start_day = period_start.strftime(DATE_FORMAT)\n"
        "end_day = period_end.strftime(DATE_FORMAT)\n"
        "days = [(period_start + timedelta(days=offset)).strftime(DATE_FORMAT) for offset in range((period_end - period_start).days + 1)]\n"
    )


MONTH_FORMATS = {"%Y%m%d": "%Y%m", "%Y-%m-%d": "%Y-%m", "%Y%m": "%Y%m", "%Y/%m/%d": "%Y/%m"}


def monthly_lines(source, date_format):
    month_format = MONTH_FORMATS[date_format]
    return (
        f"MONTH_FORMAT = {month_format!r}\n"
        f"period_start = date({source}.year, {source}.month, 1)\n"
        f"next_index = {source}.year * 12 + {source}.month\n"
        "period_end = date(next_index // 12, next_index % 12 + 1, calendar.monthrange(next_index // 12, next_index % 12 + 1)[1])\n"
        "start_day = period_start.strftime(DATE_FORMAT)\n"
        "end_day = period_end.strftime(DATE_FORMAT)\n"
        "months = [period_start.strftime(MONTH_FORMAT), date(next_index // 12, next_index % 12 + 1, 1).strftime(MONTH_FORMAT)]\n"
    )


def safe_name(text):
    return text.replace("/", "-").replace("\\", "-")


def names_line(template, items="days"):
    piece = "item.replace('/', '-').replace('\\\\', '-')"
    if template == "{job}_{day}":
        return f'file_names = [f"{{job}}_{{{piece}}}" for item in {items}]\n'
    if template == "{day}_{job}":
        return f'file_names = [f"{{{piece}}}_{{job}}" for item in {items}]\n'
    if template == "{job}":
        return f"file_names = [job for item in {items}]\n"
    return f"file_names = [{piece} for item in {items}]\n"


def monthly_span(origin):
    start = date(origin.year, origin.month, 1)
    next_index = origin.year * 12 + origin.month
    end_year, end_month0 = divmod(next_index, 12)
    end_month = end_month0 + 1
    end = date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])
    return start, end


def monthly_note(base_day, day_repeat):
    if day_repeat != "monthly":
        return ""
    origin = base_day or date.today()
    start, end = monthly_span(origin)
    start_label = start.strftime("%Y%m")
    end_label = date(end.year, end.month, 1).strftime("%Y%m")
    leap = " 윤년 2월 202402가 포함됩니다." if start_label <= "202402" <= end_label else ""
    if base_day:
        return (
            f"업무 기준월 {start_label}부터 다음 달 {end_label}까지 월별 파일명 2개를 만듭니다.{leap} "
            f"조회 종료일은 {end.strftime('%Y%m%d')}입니다. 실행 시점의 오늘은 run_day입니다."
        )
    return (
        f"실행월 {start_label}부터 다음 달 {end_label}까지 월별 파일명 2개를 만듭니다.{leap} "
        "실행 시점의 오늘은 run_day입니다."
    )


def daily_note(base_day, day_repeat):
    if day_repeat != "daily":
        return ""
    origin = base_day or date.today()
    start, end = month_bounds(origin)
    count = (end - start).days + 1
    if base_day:
        return (
            f"조회 시작일 {start.strftime('%Y%m%d')}부터 종료일 {end.strftime('%Y%m%d')}까지 "
            f"하루씩 {count}개 파일명을 만듭니다. 실행 시점의 오늘은 run_day입니다."
        )
    return f"조회 시작일부터 종료일까지 하루씩 {count}개 파일명을 만듭니다. 실행 시점의 오늘은 run_day입니다."


def query_note(base_day, query_range):
    if query_range != "month":
        return ""
    if base_day:
        start, end = month_bounds(base_day)
        return (
            f"조회 기간은 업무 기준일 {base_day.strftime('%Y%m%d')}이 속한 달의 "
            f"{start.strftime('%Y%m%d')}부터 {end.strftime('%Y%m%d')}까지입니다. 실행 시점의 오늘은 run_day입니다."
        )
    return "조회 기간은 실행일이 속한 달의 1일부터 말일까지입니다. 실행 시점의 오늘은 run_day입니다."


def example_name(template, job, base_day=None, shift=0, date_format="%Y%m%d"):
    if date_format not in DATE_FORMATS:
        raise ValueError("날짜 형식을 확인하세요.")
    stamp = safe_name(file_day(base_day, shift).strftime(date_format))
    return template.format(job=job, day=stamp)


def format_note(base_day, shift, date_format):
    if date_format == "%Y/%m/%d":
        shown = file_day(base_day, shift).strftime("%Y/%m/%d")
        stored = safe_name(shown)
        if base_day and base_day.month == 2 and base_day.day == 29:
            return (
                f"파일명의 슬래시는 빼서 {stored}로 저장합니다. 윤년 {shown}는 {stored}로 남습니다. "
                "실행 시점의 오늘은 run_day입니다."
            )
        return f"파일명의 슬래시는 빼서 {stored}로 저장합니다. 실행 시점의 오늘은 run_day입니다."
    if date_format != "%Y%m":
        return ""
    stamp = file_day(base_day, shift).strftime("%Y%m")
    if base_day and base_day.month == 2 and base_day.day == 29:
        return (
            f"파일명에는 연월만 씁니다. 윤년 {base_day.strftime('%Y%m%d')}는 {stamp}로 남습니다. "
            "실행 시점의 오늘은 run_day입니다."
        )
    if base_day:
        return f"파일명에는 연월 {stamp}만 씁니다. 실행 시점의 오늘은 run_day입니다."
    return f"파일명에는 실행일의 연월 {stamp}만 씁니다. 실행 시점의 오늘은 run_day입니다."


def filename_code(template):
    stamp = "day.replace('/', '-').replace('\\\\', '-')"
    if template == "{job}_{day}":
        return 'f"{job}_{' + stamp + '}"'
    if template == "{day}_{job}":
        return 'f"{' + stamp + '}_{job}"'
    if template == "{job}":
        return "job"
    return stamp


def header(date_format, job, template, base_day=None, shift=0, query_range="", day_repeat=""):
    ranged = query_range == "month" or day_repeat in ("daily", "monthly")
    needs_calendar = shift in ("this-month", "prev-year") or ranged
    needs_timedelta = shift in (-1, "prev-month") or day_repeat == "daily"
    if needs_calendar and needs_timedelta:
        imported = "import calendar\nfrom datetime import date, timedelta\n\n"
    elif needs_calendar:
        imported = "import calendar\nfrom datetime import date\n\n"
    elif needs_timedelta:
        imported = "from datetime import date, timedelta\n\n"
    else:
        imported = "from datetime import date\n\n"
    lines = [
        imported,
        f"DATE_FORMAT = {date_format!r}\n",
        f"job = {job!r}\n",
    ]
    if base_day is None and shift == 0 and not ranged:
        lines.append("day = date.today().strftime(DATE_FORMAT)\n")
    elif base_day is None:
        lines.append("run_day = date.today()\n")
        lines.append(day_line(shift, "run_day"))
        if day_repeat == "daily":
            lines.append(daily_lines("run_day"))
        elif day_repeat == "monthly":
            lines.append(monthly_lines("run_day", date_format))
        elif query_range == "month":
            lines.append(range_lines("run_day"))
    else:
        lines.append("run_day = date.today()\n")
        lines.append(f"base_day = date({base_day.year}, {base_day.month}, {base_day.day})\n")
        lines.append(day_line(shift, "base_day"))
        if day_repeat == "daily":
            lines.append(daily_lines("base_day"))
        elif day_repeat == "monthly":
            lines.append(monthly_lines("base_day", date_format))
        elif query_range == "month":
            lines.append(range_lines("base_day"))
    lines.append(f"file_nm = {filename_code(template)}\n")
    if day_repeat == "daily":
        lines.append(names_line(template, "days"))
    elif day_repeat == "monthly":
        lines.append(names_line(template, "months"))
    return "".join(lines)


def clean_base_day(raw):
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise ValueError("업무 기준일을 확인하세요.")
    text = raw.strip()
    if not text:
        return None
    if contains_secret(text):
        raise ValueError("업무 기준일에 인증값은 넣지 않습니다.")
    formatted = calendar_day(text)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", formatted):
        raise ValueError("업무 기준일은 달력에 있는 YYYYMMDD입니다.")
    year, month, day_number = (int(part) for part in formatted.split("-"))
    return date(year, month, day_number)


def clean_day_shift(raw):
    if raw in (None, "", 0, "0", "base"):
        return 0
    if raw in (-1, "-1", "yesterday"):
        return -1
    if raw in ("prev-month", "month-end"):
        return "prev-month"
    if raw in ("this-month", "current-month"):
        return "this-month"
    if raw in ("prev-year", "last-year"):
        return "prev-year"
    raise ValueError("파일명 날짜는 기준일, 어제, 전월 말일, 당월 말일, 전년 같은 날만 고릅니다.")


def clean_query_range(raw):
    if raw in (None, "", "none", "off"):
        return ""
    if raw in ("month", "기준월"):
        return "month"
    raise ValueError("조회 기간은 사용 안 함 또는 기준월만 고릅니다.")


def clean_day_repeat(raw):
    if raw in (None, "", "none", "off"):
        return ""
    if raw in ("daily", "하루씩"):
        return "daily"
    if raw in ("monthly", "월별"):
        return "monthly"
    raise ValueError("반복은 사용 안 함, 하루씩, 월별만 고릅니다.")


def param_value(name, query_range, day_repeat=""):
    if query_range != "month" and day_repeat not in ("daily", "monthly"):
        return "day"
    if re.search(r"end", name, re.I):
        return "end_day"
    if re.search(r"start|begin|bgnde", name, re.I):
        return "start_day"
    return "day"


PANDAS = {"numeric", "dedupe", "sort", "fill", "dates", "flatten", "keep", "count", "rename", "strip", "replace", "split"}
DATE_VALUE = re.compile(r"\d{8}|\d{4}[-/]\d{2}[-/]\d{2}")


def column_name(value):
    if not isinstance(value, str):
        raise ValueError("열 이름을 확인하세요.")
    text = value.strip()
    if not text or len(text) > 40 or any(char in text for char in "\n\r\"'\\") or contains_secret(text):
        raise ValueError("열 이름을 확인하세요.")
    return text


def numeric_columns(columns, rows):
    found = []
    for index, name in enumerate(columns):
        values = [row[index] for row in rows if str(row[index]).strip()]
        if values and sum(bool(re.fullmatch(r"-?\d+(?:\.\d+)?", str(value).strip())) for value in values) / len(values) >= 0.6:
            found.append(name)
    return found


def object_keys(value):
    import json
    import re

    secret = re.compile(r"api[_-]?key|password|token|secret|cookie|authorization|bearer", re.I)
    if isinstance(value, dict):
        obj = value
    elif isinstance(value, str) and value.strip().startswith("{") and value.strip().endswith("}"):
        try:
            obj = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if not isinstance(obj, dict):
            return {}
    else:
        return {}
    found = {}
    for key, item in obj.items():
        if (
            not isinstance(key, str)
            or not key
            or len(key) > 40
            or any(char in key for char in "\n\r.\"'\\")
            or secret.search(key)
            or isinstance(item, (dict, list))
        ):
            continue
        found[key] = "" if item is None else item
    return found


def flatten_names(column, values):
    names = []
    for value in values:
        for key in object_keys(value):
            name = f"{column}.{key}"
            if name not in names:
                if len(names) >= 20:
                    break
                names.append(name)
        if len(names) >= 20:
            break
    if not names:
        raise ValueError("펼칠 JSON 객체가 없습니다.")
    return names


def pandas_flatten(frame, column):
    import pandas as pd

    names = flatten_names(column, frame[column].tolist())
    overlap = [name for name in names if name in frame.columns]
    if overlap:
        raise ValueError("펼친 열 이름이 이미 있습니다.")
    parsed = []
    for value in frame[column].tolist():
        obj = object_keys(value)
        parsed.append({f"{column}.{key}": item for key, item in obj.items() if f"{column}.{key}" in names})
    extra = pd.DataFrame(parsed).reindex(columns=names).fillna("")
    kept = frame.drop(columns=[column]).reset_index(drop=True)
    return pd.concat([kept, extra.reset_index(drop=True)], axis=1)


def pandas_count(frame, column):
    import pandas as pd

    values = frame[column].map(lambda value: "" if pd.isna(value) else str(value))
    counted = values.to_frame(name=column)
    return counted.groupby(column, sort=False, dropna=False).size().reset_index(name="건수")


def pandas_split(frame, column, sep):
    import pandas as pd

    new_name = f"{column}_2"
    left, right = [], []
    for value in frame[column].tolist():
        text = "" if pd.isna(value) else str(value)
        if sep in text:
            head, tail = text.split(sep, 1)
        else:
            head, tail = text, ""
        left.append(head)
        right.append(tail)
    frame = frame.copy()
    frame[column] = left
    frame.insert(list(frame.columns).index(column) + 1, new_name, right)
    return frame


def pandas_replace(frame, column, old, new):
    import pandas as pd

    values = frame[column].map(lambda value: "" if pd.isna(value) else str(value).replace(old, new))
    frame = frame.copy()
    frame[column] = values
    return frame


def pandas_strip(frame, column):
    import pandas as pd

    values = frame[column].map(lambda value: "" if pd.isna(value) else str(value).strip())
    frame = frame.copy()
    frame[column] = values
    return frame


def pandas_keep(frame, column, text):
    import pandas as pd

    values = frame[column].map(lambda value: "" if pd.isna(value) else str(value))
    if text:
        return frame.loc[values.str.contains(text, regex=False)].copy()
    return frame.loc[values.str.strip() != ""].copy()


def calendar_day(value):
    """YYYYMMDD 또는 YYYY-MM-DD만 달력 날짜로 바꾼다. 없는 날은 빈 칸이 됩니다. 원본 파일은 덮어쓰지 않습니다."""
    import re
    from datetime import datetime

    text = "" if value is None else str(value).strip()
    if not re.fullmatch(r"\d{8}|\d{4}[-/]\d{2}[-/]\d{2}", text):
        return text
    digits = text.replace("-", "").replace("/", "")
    try:
        parsed = datetime.strptime(digits, "%Y%m%d")
    except ValueError:
        return ""
    return parsed.strftime("%Y-%m-%d")


def pandas_dates(series):
    import pandas as pd

    return series.map(lambda value: "" if pd.isna(value) else calendar_day(value))


def date_columns(columns, rows):
    found = []
    for index, name in enumerate(columns):
        values = [str(row[index]).strip() for row in rows if str(row[index]).strip()]
        parsed = [value for value in values if DATE_VALUE.fullmatch(value) and calendar_day(value)]
        if values and len(parsed) / len(values) >= 0.6:
            found.append(name)
    return found


def resolved_steps(columns, steps, numbers, dates, rows=None):
    """Walk the user's order and keep column names aligned after a rename."""
    current = list(columns)
    live = {name: name for name in columns}
    planned = []
    for step in steps:
        name = step if isinstance(step, str) else step[0]
        if name == "numeric":
            planned.append(("numeric", [live[column] for column in numbers if live.get(column) in current]))
        elif name == "dates":
            chosen = [live[column] for column in dates if live.get(column) in current]
            if not chosen:
                raise ValueError("날짜로 변환할 값이 보이는 컬럼이 없습니다.")
            planned.append(("dates", chosen))
        elif name == "sort":
            column, descending = step[1] if isinstance(step, tuple) else ("", False)
            actual = current[0] if not column else live.get(column, column)
            if not current or not actual:
                raise ValueError("정렬할 컬럼을 선택하세요.")
            if actual not in current:
                raise ValueError("없는 열 이름입니다.")
            planned.append(("sort", (actual, bool(descending))))
        elif name == "dedupe":
            planned.append(("dedupe", None))
        elif name == "fill":
            planned.append(("fill", None))
        elif name == "strip":
            actual = live.get(step[1], step[1])
            if actual not in current:
                raise ValueError("없는 열 이름입니다.")
            planned.append(("strip", actual))
        elif name == "replace":
            column, old, new = step[1]
            actual = live.get(column, column)
            if actual not in current:
                raise ValueError("없는 열 이름입니다.")
            planned.append(("replace", (actual, old, new)))
        elif name == "split":
            column, sep = step[1]
            actual = live.get(column, column)
            if actual not in current:
                raise ValueError("없는 열 이름입니다.")
            new_name = f"{actual}_2"
            if new_name in current:
                raise ValueError("나눈 열 이름이 이미 있습니다.")
            planned.append(("split", (actual, sep)))
            position = current.index(actual) + 1
            current = current[:position] + [new_name] + current[position:]
            live[new_name] = new_name
        elif name == "keep":
            column, text = step[1]
            actual = live.get(column, column)
            if actual not in current:
                raise ValueError("없는 열 이름입니다.")
            planned.append(("keep", (actual, text)))
        elif name == "flatten":
            actual = live.get(step[1], step[1])
            if actual not in current or actual not in columns:
                raise ValueError("없는 열 이름입니다.")
            names = flatten_names(actual, [row[columns.index(actual)] for row in (rows or [])])
            overlap = [item for item in names if item in current]
            if overlap:
                raise ValueError("펼친 열 이름이 이미 있습니다.")
            planned.append(("flatten", actual))
            current = [item for item in current if item != actual] + names
            for item in names:
                live[item] = item
        elif name == "count":
            actual = live.get(step[1], step[1])
            if actual not in current:
                raise ValueError("없는 열 이름입니다.")
            if "건수" in current:
                raise ValueError("건수 열이 이미 있습니다.")
            planned.append(("count", actual))
            current = [actual, "건수"]
            live[step[1]] = actual
            live["건수"] = "건수"
        elif name == "rename":
            mapping = {}
            for src, dst in step[1]:
                actual = live.get(src, src)
                if actual not in current:
                    raise ValueError("없는 열 이름입니다.")
                if dst in mapping.values() or (dst in current and dst != actual):
                    raise ValueError("바꿀 열 이름이 이미 있습니다.")
                mapping[actual] = dst
                for key, value in list(live.items()):
                    if value == actual:
                        live[key] = dst
            planned.append(("rename", mapping))
            current = [mapping.get(column, column) for column in current]
        else:
            raise ValueError("가공 단계는 숫자 변환, 중복 제거, 정렬, 빈 값, 날짜, JSON 펼치기, 행 조건, 건수, 열 이름, 앞뒤 공백, 글자 바꾸기, 글자 나누기입니다.")
    return planned


def pandas_code(planned):
    if not planned:
        return "def transform(frame):\n    return frame\n"
    lines = ["def transform(frame):"]
    for name, detail in planned:
        if name == "dedupe":
            lines.append("    frame = frame.drop_duplicates()")
        elif name == "sort":
            column, descending = detail if isinstance(detail, tuple) else (detail, False)
            lines.append(
                f"    frame = frame.sort_values(by=[{column!r}], ascending={not descending}, kind='mergesort')"
            )
        elif name == "numeric":
            for column in detail:
                lines.append(f"    frame[{column!r}] = pandas_numeric(frame[{column!r}])")
        elif name == "fill":
            lines.append("    frame = frame.fillna('')")
        elif name == "strip":
            lines.append(f"    frame = pandas_strip(frame, {detail!r})")
        elif name == "replace":
            column, old, new = detail
            lines.append(f"    frame = pandas_replace(frame, {column!r}, {old!r}, {new!r})")
        elif name == "split":
            column, sep = detail
            lines.append(f"    frame = pandas_split(frame, {column!r}, {sep!r})")
        elif name == "keep":
            column, text = detail
            lines.append(f"    frame = pandas_keep(frame, {column!r}, {text!r})")
        elif name == "count":
            lines.append(f"    frame = pandas_count(frame, {detail!r})")
        elif name == "flatten":
            lines.append(f"    frame = pandas_flatten(frame, {detail!r})")
        elif name == "dates":
            for column in detail:
                lines.append(f"    frame[{column!r}] = pandas_dates(frame[{column!r}])")
        elif name == "rename":
            lines.append(f"    frame = frame.rename(columns={detail!r})")
    lines.append("    return frame")
    helper = ""
    if any(name == "numeric" and detail for name, detail in planned):
        helper += (
            "def pandas_numeric(series):\n"
            "    import pandas as pd\n"
            "    return pd.to_numeric(series, errors='coerce')\n\n"
        )
    if any(name == "strip" for name, _detail in planned):
        helper += dedent(getsource(pandas_strip)) + "\n"
    if any(name == "replace" for name, _detail in planned):
        helper += dedent(getsource(pandas_replace)) + "\n"
    if any(name == "split" for name, _detail in planned):
        helper += dedent(getsource(pandas_split)) + "\n"
    if any(name == "keep" for name, _detail in planned):
        helper += dedent(getsource(pandas_keep)) + "\n"
    if any(name == "count" for name, _detail in planned):
        helper += dedent(getsource(pandas_count)) + "\n"
    if any(name == "flatten" for name, _detail in planned):
        helper += dedent(getsource(object_keys)) + "\n" + dedent(getsource(flatten_names)) + "\n" + dedent(getsource(pandas_flatten)) + "\n"
    if any(name == "dates" for name, _detail in planned):
        helper += dedent(getsource(calendar_day)) + "\n" + dedent(getsource(pandas_dates)) + "\n"
    return helper + "\n".join(lines) + "\n"


def apply_steps(columns, rows, steps):
    import pandas as pd

    numbers = numeric_columns(columns, rows)
    dates = date_columns(columns, rows)
    planned = resolved_steps(columns, steps, numbers, dates, rows)
    frame = pd.DataFrame(rows, columns=columns)
    for name, detail in planned:
        if name == "dedupe":
            frame = frame.drop_duplicates()
        elif name == "sort":
            column, descending = detail if isinstance(detail, tuple) else (detail, False)
            frame = frame.sort_values(by=[column], ascending=not descending, kind="mergesort")
        elif name == "numeric":
            for column in detail:
                frame[column] = pd.to_numeric(frame[column], errors="coerce")
        elif name == "fill":
            frame = frame.fillna("")
        elif name == "strip":
            frame = pandas_strip(frame, detail)
        elif name == "replace":
            column, old, new = detail
            frame = pandas_replace(frame, column, old, new)
        elif name == "split":
            column, sep = detail
            frame = pandas_split(frame, column, sep)
        elif name == "keep":
            column, text = detail
            frame = pandas_keep(frame, column, text)
        elif name == "count":
            frame = pandas_count(frame, detail)
        elif name == "flatten":
            frame = pandas_flatten(frame, detail)
        elif name == "dates":
            for column in detail:
                frame[column] = pandas_dates(frame[column])
        elif name == "rename":
            frame = frame.rename(columns=detail)
    return frame, planned


def plain(value):
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:
        return str(value)
    if hasattr(value, "is_integer"):
        try:
            if value.is_integer():
                return str(int(value))
        except (TypeError, ValueError):
            pass
    return str(value)


def write_csv(frame, path):
    """미리보기와 같은 문자 보존으로 CSV를 쓴다."""
    import csv
    import re
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    def cell(value):
        value = "" if value is None else str(value)
        if value.lstrip().startswith(("=", "+", "-", "@")) and not re.fullmatch(r"-?\d+(?:\.\d+)?", value):
            return "'" + value
        return value

    with target.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow([cell(name) for name in frame.columns])
        writer.writerows([cell(value) for value in row] for row in frame.itertuples(index=False, name=None))


def save_new_csv(frame, path, source):
    """결과 CSV만 새 경로에 쓴다. 원본 경로와 같으면 쓰지 않는다."""
    from pathlib import Path

    target = Path(path)
    if source:
        origin = Path(source)
        if target.resolve() == origin.resolve():
            raise RuntimeError("원본 파일은 덮어쓰지 않습니다.")
    write_csv(frame, target)


def blanked_date_count(columns, rows, planned):
    chosen = [name for step, detail in planned if step == "dates" for name in detail]
    indexes = [columns.index(name) for name in chosen if name in columns]
    count = 0
    for row in rows or []:
        for index in indexes:
            if index >= len(row):
                continue
            text = "" if row[index] is None else str(row[index]).strip()
            if DATE_VALUE.fullmatch(text) and calendar_day(text) == "":
                count += 1
    return count


def csv_text(frame):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow([safe_cell(value) for value in frame.columns])
    writer.writerows([safe_cell(plain(value)) for value in row] for row in frame.itertuples(index=False, name=None))
    return stream.getvalue()


FILLED_ARGS = {"file_nm"}


def hold_generation(call, names):
    listed = ", ".join(names)
    return ValueError(
        f"{call}의 필수 인자 {listed}가 없습니다. "
        "필요한 값만 입력하세요. 생성은 보류하며 webdriver.Chrome 호출은 만들지 않습니다."
    )


def clean_steps(raw):
    if not raw:
        raw = [
            {"call": "wait_for_page_load"},
            {"call": "click_element", "by": "id", "identifier": "search"},
            {"call": "file_save"},
        ]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 20:
        raise ValueError("검증 단계는 1~20개로 지정하세요.")
    rows = methods()
    steps = []
    for item in raw:
        if not isinstance(item, dict) or item.get("call") not in CALLS or item["call"] == "get_latest_downloaded_file":
            raise ValueError("das_common에 정의된 검증 함수만 사용할 수 있습니다.")
        call = item["call"]
        spec = rows.get(call)
        if spec is None:
            raise ValueError(f"das_common에 없는 호출입니다: {call}")
        step = {"call": call}
        missing = []
        for name in spec["required"]:
            if name in FILLED_ARGS:
                continue
            if name == "by":
                raw_by = item.get("by")
                if raw_by in (None, ""):
                    missing.append("by")
                elif raw_by not in BY:
                    raise ValueError("요소 위치는 ID, CLASS, CSS, NAME, XPATH 중 하나여야 합니다.")
                else:
                    step["by"] = raw_by
            elif name == "identifier":
                identifier = item.get("identifier", "")
                if not isinstance(identifier, str) or not identifier.strip():
                    missing.append("identifier")
                elif len(identifier) > 300 or "\n" in identifier:
                    raise ValueError("요소 식별자를 입력하세요.")
                else:
                    step["identifier"] = identifier.strip()
            elif name in {"value", "text"}:
                value = item.get("value", item.get("text", ""))
                if not isinstance(value, str) or not value.strip():
                    missing.append(name)
                elif len(value) > 200 or contains_secret(value):
                    raise ValueError("입력값은 인증정보 없이 200자 이내로 입력하세요.")
                else:
                    step["value"] = value
            else:
                raise ValueError(
                    f"{call}의 필수 인자 {name}는 입력으로 받을 수 없습니다. "
                    "생성은 보류하며 webdriver.Chrome 호출은 만들지 않습니다."
                )
        if missing:
            raise hold_generation(call, missing)
        steps.append(step)
    return steps


def call_owner(spec):
    return "das_common" if spec["static"] or spec["classmethod"] else "common"


def accepted_names(spec):
    return set(spec["required"] + spec["optional"] + spec["kw_required"] + spec["kw_optional"])


def step_line(step):
    call = step["call"]
    spec = methods()[call]
    owner = call_owner(spec)
    names = accepted_names(spec)
    allows_extra = bool(spec["kwarg"])

    def allow(name):
        return allows_extra or name in names

    if call == "wait_for_page_load":
        return f"{owner}.wait_for_page_load()"
    if call == "file_save":
        args = []
        if allow("file_nm"):
            args.append("file_nm=file_nm")
        if allow("down_path"):
            args.append("down_path=down_path")
        return f"{owner}.file_save({', '.join(args)})"
    by = BY[step["by"]]
    identifier = repr(step["identifier"])
    keyword_only = "by" in spec["kw_required"] or "by" in spec["kw_optional"]
    if call == "set_input_value":
        if keyword_only:
            return f"{owner}.set_input_value(by={by}, identifier={identifier}, value={step['value']!r})"
        return f"{owner}.set_input_value({by}, {identifier}, {step['value']!r})"
    if call == "select_dropdown_by_text":
        if keyword_only:
            return f"{owner}.select_dropdown_by_text(by={by}, identifier={identifier}, text={step['value']!r})"
        return f"{owner}.select_dropdown_by_text({by}, {identifier}, {step['value']!r})"
    if call in {"click_element", "find_element", "find_elements", "wait_for_element_to_disappear"}:
        if keyword_only:
            return f"{owner}.{call}(by={by}, identifier={identifier})"
        return f"{owner}.{call}({by}, {identifier})"
    raise ValueError("지원하지 않는 das_common 호출입니다.")


def constructor_call(spec):
    args = []
    for name in spec["required"]:
        if name in {"target_url", "url"}:
            args.append("target_url")
        elif name in {"down_path", "path"}:
            args.append("down_path")
        else:
            raise ValueError(f"das_common 생성자의 필수 인자 {name}는 예제 값으로 채우지 않습니다.")
    optional = accepted_names(spec)
    if spec["kwarg"] or "headless" in optional:
        args.append("headless=True")
    if spec["kwarg"] or "removefile" in optional:
        args.append("removefile=False")
    return "das_common(" + ", ".join(args) + ")"


def direct_chrome(node):
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr != "Chrome":
        return False
    owner = func.value
    if isinstance(owner, ast.Name) and owner.id == "webdriver":
        return True
    return isinstance(owner, ast.Attribute) and owner.attr == "webdriver"


def audit(source, role):
    """Reject generated calls that do not match das_common.py."""
    if role not in {"PY", "VALID"}:
        shown = role if isinstance(role, str) and role else "role"
        raise ValueError("없는 역할입니다: " + shown)
    tree = ast.parse(source)
    if role == "VALID" and any(isinstance(node, ast.Call) and direct_chrome(node) for node in ast.walk(tree)):
        raise ValueError("webdriver.Chrome 호출은 만들지 않습니다. 생성은 보류합니다.")
    if role == "VALID" and any(isinstance(node, ast.Import) and any(alias.name == "requests" for alias in node.names) for node in ast.walk(tree)):
        raise ValueError("VALID 코드에는 requests 입수를 섞지 않습니다.")
    if role == "PY" and any(
        isinstance(node, ast.ImportFrom) and node.module == "das_common" for node in ast.walk(tree)
    ):
        raise ValueError("PY 입수 코드에는 das_common 검증을 섞지 않습니다.")
    if role != "VALID":
        compile(source, "job.py", "exec")
        return
    rows = methods()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        name = node.func.attr
        if isinstance(owner, ast.Name) and owner.id == "common":
            spec = rows.get(name)
            if spec is None or spec["static"] or spec["classmethod"]:
                raise ValueError(f"das_common에 없는 호출입니다: {name}")
            allowed = accepted_names(spec)
            if any(word.arg is None or (word.arg not in allowed and not spec["kwarg"]) for word in node.keywords):
                raise ValueError(f"{name}에 정의되지 않은 인자가 있습니다.")
            covered = set(spec["required"][: len(node.args)]) | {word.arg for word in node.keywords}
            if any(arg not in covered for arg in spec["required"]):
                raise ValueError(f"{name}의 필수 인자가 빠졌습니다.")
        if isinstance(owner, ast.Name) and owner.id == "das_common":
            spec = rows.get(name)
            if spec is None or not (spec["static"] or spec["classmethod"]):
                raise ValueError(f"das_common 정적 함수가 아닙니다: {name}")
            if len(node.args) < len(spec["required"]):
                raise ValueError(f"{name}의 필수 인자가 빠졌습니다.")
    init = rows.get("__init__")
    if init is None:
        raise ValueError("das_common 생성자 정의가 없습니다.")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "das_common":
            keywords = {word.arg for word in node.keywords}
            allowed = accepted_names(init)
            if len(node.args) < len(init["required"]) or any(word not in allowed and not init["kwarg"] for word in keywords):
                raise ValueError("das_common 생성자 인자가 정의와 다릅니다.")
    compile(source, "valid_job.py", "exec")


def valid_script(spec, steps):
    rows = methods()
    init = rows.get("__init__")
    if init is None:
        raise ValueError("das_common 생성자 정의가 없습니다.")
    lines = [step_line(step) for step in steps]
    pandas = pandas_code(spec["planned"])
    source = (
        '"""PyNote VALID 검증 코드. das_common.py에 있는 함수만 호출합니다."""\n'
        "from pathlib import Path\n"
        "from selenium.webdriver.common.by import By\n"
        "from das_common import das_common\n\n"
        + header(spec["date_format"], spec["job"], spec["filename"], spec["base_day"], spec["day_shift"], spec["query_range"], spec["day_repeat"])
        + "\ntarget_url = "
        + repr(spec["url"])
        + "\ndown_path = 'download'\n\n"
        + pandas
        + ("\n" + dedent(getsource(write_csv)) + "\n" + (dedent(getsource(save_new_csv)) + "\n" if any(name == "dates" for name, _detail in spec["planned"]) else "") if spec["steps_pandas"] else "")
        + "\ndef run(common):\n"
        + "".join(f"    {line}\n" for line in lines)
        + "\ndef main():\n"
        + "    # 단계 오류가 나도 with 블록이 공통 객체를 종료합니다.\n"
        + f"    with {constructor_call(init)} as common:\n"
        + "        run(common)\n"
        + (
            "        saved = das_common.get_latest_downloaded_file(down_path)\n"
            "        if saved and str(saved).lower().endswith('.csv'):\n"
            "            import pandas as pd\n"
            "            frame = transform(pd.read_csv(saved, dtype=str, keep_default_na=False, encoding='utf-8-sig'))\n"
            + (
                "            save_new_csv(frame, Path(down_path) / (file_nm + '_parsed.csv'), saved)\n"
                if any(name == "dates" for name, _detail in spec["planned"])
                else "            write_csv(frame, Path(down_path) / (file_nm + '_parsed.csv'))\n"
            )
            if spec["steps_pandas"] else ""
        )
        + "\nif __name__ == '__main__':\n    main()\n"
    )
    audit(source, "VALID")
    source = dedupe_imports(source)
    source = drop_unused_imports(source)
    source = align_function_indent(source)
    missing = unbound_names(source)
    if missing:
        raise ValueError("정의되지 않은 이름입니다: " + ", ".join(missing))
    overlap = colliding_names(source)
    if overlap:
        raise ValueError("이름이 겹칩니다: " + ", ".join(overlap))
    early = early_function_calls(source)
    if early:
        raise ValueError("정의보다 앞선 호출입니다: " + ", ".join(early))
    actual = common_calls(source)
    expected = [step["call"] for step in steps]
    if actual != expected:
        raise ValueError("호출 순서가 다릅니다: " + ", ".join(actual))
    faults = call_argument_faults(source)
    if faults:
        raise ValueError("필수 인자가 빠졌거나 없는 인자입니다: " + ", ".join(faults))
    mixed = foreign_role(source, "VALID")
    if mixed:
        raise ValueError("역할이 섞입니다: " + ", ".join(mixed))
    return final_compile(source)


def parameter_map(names):
    if not isinstance(names, list) or len(names) > 30:
        raise ValueError("요청 변수는 30개 이하로 지정하세요.")
    dates, plain = [], []
    for name in names:
        if not isinstance(name, str) or not PARAM.fullmatch(name) or contains_secret(name):
            raise ValueError("요청 변수명을 확인하세요. 인증 변수는 넣지 않습니다.")
        (dates if DATE_PARAM.search(name) else plain).append(name)
    return dates, plain


def learned_request(db_path, method):
    """Use a learned requests call shape. Never copy headers, cookies, or URL values."""
    if method not in {"GET", "POST"} or not db_path or not Path(db_path).is_file():
        return "", []
    try:
        from app.common_patterns import catalogue
        items = catalogue(db_path, "PY")
    except (sqlite3.Error, OSError, ValueError, json.JSONDecodeError):
        return "", []
    key = "requests.get" if method == "GET" else "requests.post"
    row = next((item for item in items if item.get("key") == key and item.get("direct")), None)
    if not row or contains_secret(row["direct"]) or re.search(r"https?://", row["direct"]):
        return "", []
    try:
        tree = ast.parse(row["direct"])
    except SyntaxError:
        return "", []
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == key.rsplit(".", 1)[1]:
            names = [word.arg for word in node.keywords if word.arg in {"params", "json", "data", "timeout", "stream"}]
            break
    arguments = []
    if method == "GET":
        arguments.append("params=PARAMS")
    elif "json" in names or "data" not in names:
        arguments.append("json=PARAMS")
    else:
        arguments.append("data=PARAMS")
    if "timeout" in names:
        arguments.append("timeout=(3, 20)")
    if "stream" in names:
        arguments.append("stream=False")
    call = "get" if method == "GET" else "post"
    kept = [name for name in ("params", "json", "data", "timeout", "stream") if name in names or name == ("params" if method == "GET" else "json")]
    return f"    response = requests.{call}(URL, {', '.join(arguments)})\n    response.raise_for_status()\n", kept


def _handler_names(node):
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, ast.Attribute):
        parts = []
        current = node
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
        return {".".join(reversed(parts)), parts[0] if parts else ""}
    if isinstance(node, ast.Tuple):
        names = set()
        for item in node.elts:
            names.update(_handler_names(item))
        return names
    return set()


def _calls_requests(statements):
    for statement in statements:
        for node in ast.walk(statement):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            owner = node.func.value
            if isinstance(owner, ast.Name) and owner.id == "requests" and node.func.attr in {"get", "post", "request"}:
                return True
    return False


def learned_request_guard(db_path):
    """True when a clean learned body catches requests errors. Handler text is not copied."""
    if not db_path or not Path(db_path).is_file():
        return False
    try:
        from app.common_patterns import catalogue
        items = catalogue(db_path, "PY")
    except (sqlite3.Error, OSError, ValueError, json.JSONDecodeError):
        return False
    errors = {"RequestException", "requests.RequestException", "requests.exceptions.RequestException"}
    for item in items:
        if not item.get("body"):
            continue
        code = item.get("direct") or ""
        if not isinstance(code, str) or contains_secret(code) or re.search(r"https?://", code):
            continue
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Try) and _calls_requests(node.body) and any(errors & _handler_names(handler.type) for handler in node.handlers):
                return True
    return False


def wrap_request_guard(call):
    body = [("    " + line) if line.strip() else line for line in call.splitlines()]
    return "    try:\n" + "\n".join(body) + "\n    except requests.RequestException:\n        raise\n"


BUILTIN_NAMES = (set(__builtins__) if isinstance(__builtins__, dict) else set(dir(__builtins__))) | {"__name__"}


def bind_target(target, bound):
    if isinstance(target, ast.Name):
        bound.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            bind_target(item, bound)
    elif isinstance(target, ast.Starred):
        bind_target(target.value, bound)


def load_name(name, outer, inner, missing):
    if name not in inner and name not in outer and name not in BUILTIN_NAMES:
        missing.append(name)


def walk_expr(node, outer, inner, missing):
    if node is None or isinstance(node, ast.Constant):
        return
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load):
            load_name(node.id, outer, inner, missing)
        return
    if isinstance(node, ast.NamedExpr):
        walk_expr(node.value, outer, inner, missing)
        bind_target(node.target, inner)
        return
    if isinstance(node, ast.Lambda):
        for default in list(node.args.defaults) + list(node.args.kw_defaults):
            walk_expr(default, outer, inner, missing)
        args = {arg.arg for arg in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)}
        if node.args.vararg:
            args.add(node.args.vararg.arg)
        if node.args.kwarg:
            args.add(node.args.kwarg.arg)
        walk_expr(node.body, outer, inner | args, missing)
        return
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        local = set()
        generators = node.generators
        for index, gen in enumerate(generators):
            walk_expr(gen.iter, outer, inner | (local if index else set()), missing)
            bind_target(gen.target, local)
            for test in gen.ifs:
                walk_expr(test, outer, inner | local, missing)
        if isinstance(node, ast.DictComp):
            walk_expr(node.key, outer, inner | local, missing)
            walk_expr(node.value, outer, inner | local, missing)
        else:
            walk_expr(node.elt, outer, inner | local, missing)
        return
    for child in ast.iter_child_nodes(node):
        walk_expr(child, outer, inner, missing)


def import_names(node):
    if isinstance(node, ast.Import):
        return {alias.asname or alias.name.split(".")[0] for alias in node.names}
    if isinstance(node, ast.ImportFrom) and not node.level:
        return {alias.asname or alias.name for alias in node.names if alias.name != "*"}
    return set()


def function_args(node):
    args = {arg.arg for arg in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)}
    if node.args.vararg:
        args.add(node.args.vararg.arg)
    if node.args.kwarg:
        args.add(node.args.kwarg.arg)
    return args


def walk_block(stmts, outer, inner, missing):
    for stmt in stmts:
        if walk_stmt(stmt, outer, inner, missing):
            return True
    return False


def finish_paths(inner, paths):
    if not paths:
        return True
    inner.clear()
    inner.update(set.intersection(*paths))
    return False


def walk_stmt(stmt, outer, inner, missing):
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        inner.update(import_names(stmt))
        return False
    if isinstance(stmt, ast.FunctionDef):
        for node in list(stmt.decorator_list) + list(stmt.args.defaults) + list(stmt.args.kw_defaults):
            walk_expr(node, outer, inner, missing)
        inner.add(stmt.name)
        walk_block(stmt.body, outer | inner, function_args(stmt), missing)
        return False
    if isinstance(stmt, ast.Assign):
        walk_expr(stmt.value, outer, inner, missing)
        for target in stmt.targets:
            bind_target(target, inner)
        return False
    if isinstance(stmt, ast.AnnAssign):
        walk_expr(stmt.value, outer, inner, missing)
        bind_target(stmt.target, inner)
        return False
    if isinstance(stmt, ast.AugAssign):
        walk_expr(stmt.target, outer, inner, missing)
        walk_expr(stmt.value, outer, inner, missing)
        bind_target(stmt.target, inner)
        return False
    if isinstance(stmt, ast.If):
        walk_expr(stmt.test, outer, inner, missing)
        left, right = set(inner), set(inner)
        left_exits = walk_block(stmt.body, outer, left, missing)
        if not stmt.orelse:
            return False
        right_exits = walk_block(stmt.orelse, outer, right, missing)
        paths = []
        if not left_exits:
            paths.append(left)
        if not right_exits:
            paths.append(right)
        return finish_paths(inner, paths)
    if isinstance(stmt, (ast.For, ast.AsyncFor)):
        walk_expr(stmt.iter, outer, inner, missing)
        bind_target(stmt.target, inner)
        walk_block(stmt.body, outer, inner, missing)
        walk_block(stmt.orelse, outer, inner, missing)
        return False
    if isinstance(stmt, ast.While):
        walk_expr(stmt.test, outer, inner, missing)
        walk_block(stmt.body, outer, set(inner), missing)
        walk_block(stmt.orelse, outer, inner, missing)
        return False
    if isinstance(stmt, ast.Try):
        body = set(inner)
        body_exits = walk_block(stmt.body, outer, body, missing)
        paths = []
        if stmt.orelse:
            orelse = set(body)
            orelse_exits = walk_block(stmt.orelse, outer, orelse, missing)
            if not orelse_exits:
                paths.append(orelse)
        elif not body_exits:
            paths.append(body)
        for handler in stmt.handlers:
            bound = set(inner)
            walk_expr(handler.type, outer, bound, missing)
            if handler.name:
                bound.add(handler.name)
            if not walk_block(handler.body, outer, bound, missing):
                paths.append(bound)
        exits = finish_paths(inner, paths)
        if stmt.finalbody:
            final = set(inner)
            final_exits = walk_block(stmt.finalbody, outer, final, missing)
            inner.clear()
            inner.update(final)
            return final_exits or exits
        return exits
    if isinstance(stmt, ast.With):
        for item in stmt.items:
            walk_expr(item.context_expr, outer, inner, missing)
            if item.optional_vars:
                bind_target(item.optional_vars, inner)
        return walk_block(stmt.body, outer, inner, missing)
    if isinstance(stmt, (ast.Return, ast.Expr, ast.Assert)):
        walk_expr(getattr(stmt, "value", None) or getattr(stmt, "test", None), outer, inner, missing)
        if isinstance(stmt, ast.Assert):
            walk_expr(stmt.msg, outer, inner, missing)
        return isinstance(stmt, ast.Return)
    if isinstance(stmt, ast.Raise):
        walk_expr(stmt.exc, outer, inner, missing)
        walk_expr(stmt.cause, outer, inner, missing)
        return True
    if isinstance(stmt, (ast.Global, ast.Nonlocal)):
        inner.update(stmt.names)
        return False
    if isinstance(stmt, (ast.Pass, ast.Break, ast.Continue, ast.Delete)):
        return isinstance(stmt, (ast.Break, ast.Continue))
    return False


def unbound_names(source):
    """Names used before any binding. This does not create a variable."""
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    missing = []
    walk_block(tree.body, set(BUILTIN_NAMES), set(), missing)
    found = []
    for name in missing:
        if name not in found and name != "pandas_sum":
            found.append(name)
    return found


def module_bindings(stmt):
    found = []
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        found.append(stmt.name)
    elif isinstance(stmt, ast.Assign):
        for target in stmt.targets:
            bound = set()
            bind_target(target, bound)
            found.extend(bound)
    elif isinstance(stmt, ast.AnnAssign):
        bound = set()
        bind_target(stmt.target, bound)
        found.extend(bound)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        bound = set()
        bind_target(stmt.target, bound)
        found.extend(bound)
    elif isinstance(stmt, ast.Import):
        found.extend(alias.asname or alias.name.split(".")[0] for alias in stmt.names)
    elif isinstance(stmt, ast.ImportFrom) and not stmt.level:
        found.extend(alias.asname or alias.name for alias in stmt.names if alias.name != "*")
    return found


def colliding_names(source):
    """Function names that overlap another module binding. This does not invent a name."""
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    bindings = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bindings.append((stmt.name, "def"))
        else:
            bindings.extend((name, "value") for name in module_bindings(stmt))
    seen = {}
    dupes = []
    for name, kind in bindings:
        if name == "pandas_sum":
            continue
        previous = seen.get(name)
        if previous is None:
            seen[name] = kind
            continue
        if "def" in {previous, kind} and name not in dupes:
            dupes.append(name)
    return dupes


def drop_unused_imports(source):
    """Drop imported names the script never uses. Do not add a package."""
    if not isinstance(source, str) or not source.strip():
        return source
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
    nodes = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    if not nodes:
        return source
    lines = source.splitlines()
    for node in sorted(nodes, key=lambda item: item.lineno, reverse=True):
        if isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names):
            continue
        secret_module = isinstance(node, ast.ImportFrom) and bool(node.module) and contains_secret(node.module)
        parts = []
        if not secret_module:
            for alias in node.names:
                bound = alias.asname or (alias.name.split(".")[0] if isinstance(node, ast.Import) else alias.name)
                if bound in used and bound != "pandas_sum" and not contains_secret(alias.name):
                    parts.append(alias.name + (f" as {alias.asname}" if alias.asname else ""))
        if isinstance(node, ast.Import):
            replacement = ["import " + ", ".join(parts)] if parts else []
        elif parts and (node.module or node.level):
            module = "." * node.level + (node.module or "")
            replacement = [f"from {module} import {', '.join(parts)}"]
        else:
            replacement = []
        start = node.lineno - 1
        end = node.end_lineno or node.lineno
        indent = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
        lines[start:end] = [indent + line for line in replacement]
    code = "\n".join(lines)
    if source.endswith("\n"):
        code += "\n"
    compile(code, "imports.py", "exec")
    return code


def ordered_calls(node):
    found = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Call):
            found.append(child)
        found.extend(ordered_calls(child))
    return found


def early_function_calls(source):
    """Module function calls that appear before the function. This does not add a call."""
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    defined = {
        node.name: node.lineno
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    found = []
    for call in ordered_calls(tree):
        func = call.func
        if not isinstance(func, ast.Name):
            continue
        line = defined.get(func.id)
        if line is not None and call.lineno < line and func.id not in found and func.id != "pandas_sum":
            found.append(func.id)
    return found


def common_calls(source):
    """das_common calls inside run, in source order. This does not add a call."""
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    run = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "run"), None)
    if run is None:
        return []
    names = []
    for call in ordered_calls(run):
        func = call.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "common":
            if func.attr != "pandas_sum":
                names.append(func.attr)
    return names


def align_function_indent(source):
    """Use four spaces in function bodies. Do not add a block."""
    if not isinstance(source, str) or not source.strip():
        return source
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    lines = source.splitlines()
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    for node in sorted(functions, key=lambda item: item.lineno, reverse=True):
        segment = lines[node.lineno:node.end_lineno]
        widths = []
        tabs = False
        for line in segment:
            if not line.strip():
                continue
            width = 0
            for char in line:
                if char == " ":
                    width += 1
                elif char == "\t":
                    width += 4
                    tabs = True
                else:
                    break
            widths.append(width)
        if not widths or (not tabs and all(width % 4 == 0 for width in widths)):
            continue
        unit = min(widths) or 4
        rewritten = []
        for line in segment:
            if not line.strip():
                rewritten.append("")
                continue
            width = 0
            index = 0
            for char in line:
                if char == " ":
                    width += 1
                elif char == "\t":
                    width += 4
                else:
                    break
                index += 1
            if unit and width % unit == 0:
                level = width // unit
            else:
                level = max(1, (width + 3) // 4)
            rewritten.append("    " * max(level, 1) + line[index:])
        lines[node.lineno:node.end_lineno] = rewritten
    code = "\n".join(lines)
    if source.endswith("\n"):
        code += "\n"
    compile(code, "indent.py", "exec")
    return code


REQUEST_CALLS = {
    "request": (["method", "url"], ["params", "data", "json", "timeout", "stream"]),
    "get": (["url"], ["params", "data", "json", "timeout", "stream"]),
    "post": (["url"], ["params", "data", "json", "timeout", "stream"]),
}


def call_argument_faults(source):
    """Calls missing a required argument, or passing an argument the function does not have."""
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    rows = None
    faults = []

    def spec_for(owner, name):
        nonlocal rows
        if isinstance(owner, ast.Name) and owner.id == "requests" and name in REQUEST_CALLS:
            required, optional = REQUEST_CALLS[name]
            return required, optional
        if isinstance(owner, ast.Name) and owner.id in {"common", "das_common"}:
            if rows is None:
                rows = methods()
            spec = rows.get(name)
            if spec is None:
                return None
            if owner.id == "common" and spec["static"]:
                return None
            if owner.id == "das_common" and not spec["static"]:
                return None
            return spec["required"], spec["optional"]
        return None

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "das_common":
            if rows is None:
                rows = methods()
            init = rows.get("__init__")
            if init is None:
                continue
            required, optional = init["required"], init["optional"]
            name = "das_common"
        elif isinstance(node.func, ast.Attribute):
            found = spec_for(node.func.value, node.func.attr)
            if found is None:
                if isinstance(node.func.value, ast.Name) and node.func.value.id in {"common", "das_common", "requests"}:
                    if node.func.attr != "pandas_sum" and node.func.attr not in faults:
                        faults.append(node.func.attr)
                continue
            required, optional = found
            name = node.func.attr
        else:
            continue
        if name == "pandas_sum":
            continue
        known = set(required) | set(optional)
        keywords = [word.arg for word in node.keywords if word.arg is not None]
        covered = set(required[: len(node.args)]) | set(keywords)
        if any(arg not in known for arg in keywords) or any(arg not in covered for arg in required):
            if name not in faults:
                faults.append(name)
    return faults


def foreign_role(source, role):
    """Markers from the other role. An unknown role is reported and left unchanged."""
    if role not in {"PY", "VALID"}:
        shown = role if isinstance(role, str) and role and role != "pandas_sum" else "role"
        return [shown]
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found = []

    def add(name):
        if name and name not in found and name != "pandas_sum":
            found.append(name)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = [alias.name.split(".", 1)[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots = [node.module.split(".", 1)[0]]
        else:
            roots = []
        for root in roots:
            if role == "VALID" and root == "requests":
                add("requests")
            if role == "PY" and root in {"das_common", "selenium"}:
                add(root)
        if not isinstance(node, ast.Call):
            continue
        if role == "PY" and direct_chrome(node):
            add("webdriver")
        func = node.func
        if isinstance(func, ast.Name) and role == "PY" and func.id == "das_common":
            add("das_common")
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            if role == "PY" and func.value.id in {"common", "das_common"}:
                add(func.value.id)
            if role == "VALID" and func.value.id == "requests":
                add("requests")
    return found


def final_compile(source):
    """Compile assembled code. A failure raises and leaves the source unchanged."""
    if not isinstance(source, str):
        raise ValueError("최종 compile에 실패했습니다.")
    try:
        compile(source, "assembled.py", "exec")
    except (SyntaxError, ValueError, TypeError):
        raise ValueError("최종 compile에 실패했습니다.")
    return source


def dedupe_imports(source):
    """Keep a repeated import once. Leave a single nested import where it is."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    nodes = []

    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                nodes.append(child)
            else:
                walk(child)

    walk(tree)
    if not nodes:
        return source
    counts = {}
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.level:
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                counts[alias.name] = counts.get(alias.name, 0) + 1
        else:
            counts[node.module or ""] = counts.get(node.module or "", 0) + 1

    def can_hoist(module):
        root = (module or "").split(".", 1)[0]
        if not root or root == "pandas_sum" or contains_secret(root):
            return False
        if counts.get(module, 0) < 2:
            return False
        try:
            __import__(root)
        except Exception:
            return False
        return True

    order = []
    plain_seen = set()
    from_names = {}
    drop = set()
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.level:
            continue
        if isinstance(node, ast.Import):
            hoisted = [alias for alias in node.names if can_hoist(alias.name)]
            if not hoisted:
                continue
            if len(hoisted) == len(node.names):
                drop.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
            for alias in hoisted:
                if alias.name == "pandas_sum" or contains_secret(alias.name):
                    continue
                key = (alias.name, alias.asname)
                if key in plain_seen:
                    continue
                plain_seen.add(key)
                order.append(("import", alias.name, alias.asname))
            continue
        module = node.module or ""
        if not can_hoist(module) or contains_secret(module):
            continue
        drop.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
        if module not in from_names:
            from_names[module] = []
            order.append(("from", module))
        have = {name for name, _alias in from_names[module]}
        for alias in node.names:
            if not alias.name or alias.name in have or contains_secret(alias.name):
                continue
            from_names[module].append((alias.name, alias.asname))
            have.add(alias.name)
    if not drop:
        return source
    rendered = []
    for kind, first, *rest in [(item[0], item[1], *item[2:]) for item in order]:
        if kind == "import":
            rendered.append("import " + first + (f" as {rest[0]}" if rest and rest[0] else ""))
        else:
            names = ", ".join(name + (f" as {alias}" if alias else "") for name, alias in from_names[first])
            if names:
                rendered.append(f"from {first} import {names}")
    if not rendered:
        return source
    lines = source.splitlines()
    kept = [line for number, line in enumerate(lines, 1) if number not in drop]
    insert_at = header_end(tree, lines)
    insert_at -= sum(1 for number in range(1, insert_at + 1) if number in drop)
    if insert_at < len(kept) and kept[insert_at].strip():
        rendered.append("")
    kept[insert_at:insert_at] = rendered
    code = "\n".join(kept)
    if source.endswith("\n"):
        code += "\n"
    compile(code, "imports.py", "exec")
    return code


PAGE_PARAM = re.compile(r"^(page|pageNo|page_no|pIndex|pageIndex)$")


def page_name(params):
    for name in params or []:
        if isinstance(name, str) and PAGE_PARAM.fullmatch(name):
            return name
    return ""


def json_main(spec):
    """Repeat a request by date or page. This text is not executed here."""
    repeat = spec.get("day_repeat") or ""
    page = page_name(spec.get("params"))
    fresh = any(name == "dates" for name, _detail in spec["planned"])
    save = "save_new_csv(frame, Path('crawled') / (file_nm + '.csv'), '')" if fresh else "write_csv(frame, Path('crawled') / (file_nm + '.csv'))"
    lines = ["def main():", "    import json", "    import requests"]
    if repeat in {"daily", "monthly"}:
        items = "days" if repeat == "daily" else "months"
        lines.extend([
            "    saved = []",
            f"    for day_value, file_nm in zip({items}, file_names):",
            "        payload = dict(PARAMS)",
            "        for key, value in list(payload.items()):",
            "            if value in {start_day, end_day, day}:",
            "                payload[key] = day_value",
        ])
        body = "        "
    else:
        lines.append("    payload = dict(PARAMS)")
        body = "    "
    page_body = body
    if page:
        lines.append(f"{body}for page in range(1, 21):")
        lines.append(f"{body}    payload[{page!r}] = page")
        body += "    "
    lines.extend([
        f"{body}try:",
        f"{body}    response = requests.request(METHOD, URL, timeout=(3, 20), **{{'params' if METHOD == 'GET' else 'json': payload}})",
        f"{body}    response.raise_for_status()",
        f"{body}except requests.RequestException as exc:",
        f"{body}    print(file_nm, exc)",
        f"{body}    continue",
        f"{body}frame = transform(collect(json.dumps(response.json(), ensure_ascii=False)))",
        f"{body}{save}",
    ])
    if page:
        lines.append(f"{page_body}    if len(frame) == 0:")
        lines.append(f"{page_body}        break")
    if repeat in {"daily", "monthly"}:
        lines.append("        saved.append(file_nm)")
        lines.append("    print(len(saved))")
    else:
        lines.append("    print(file_nm, len(frame))")
    return "\n".join(lines) + "\n"


def py_script(spec, source_kind):
    dates, plain = parameter_map(spec["params"])
    pandas = pandas_code(spec["planned"])
    fresh = any(name == "dates" for name, _detail in spec["planned"])
    saver = dedent(getsource(write_csv)) + "\n" + (dedent(getsource(save_new_csv)) + "\n" if fresh else "")
    params = "{\n" + "".join(
        f"    {name!r}: {param_value(name, spec.get('query_range', ''), spec.get('day_repeat', ''))},\n" for name in dates
    ) + "".join(f"    {name!r}: '',\n" for name in plain) + "}\n"
    fetch = spec.get("html_fetch") or "file"
    request = "" if source_kind == "html" and fetch != "requests" else f"METHOD = {spec['method']!r}\nURL = {spec['url']!r}\nPARAMS = {params}\n"
    store = (
        "    save_new_csv(frame, Path('crawled') / (file_nm + '.csv'), path)\n"
        if fresh else
        "    write_csv(frame, Path('crawled') / (file_nm + '.csv'))\n"
    )
    if source_kind == "html" and fetch != "requests":
        body = (
            "def main():\n"
            "    # 저장된 표본 파일만 읽습니다. 네트워크 요청은 만들지 않습니다.\n"
            "    path = Path('input.html')\n"
            "    try:\n        html = path.read_text(encoding='utf-8-sig')\n"
            "    except UnicodeDecodeError:\n        html = path.read_text(encoding='cp949')\n"
            "    frame = transform(collect(html))\n"
            + store
            + "    print(file_nm, len(frame))\n"
        )
        extra = spec.get("html_code", "")
    elif source_kind == "html":
        call = (
            "    response = requests.get(URL, params=PARAMS, timeout=(3, 20))\n"
            if spec.get("method") == "GET" else
            "    response = requests.post(URL, json=PARAMS, timeout=(3, 20))\n"
        )
        body = (
            "def main():\n"
            "    import requests\n"
            + call
            + "    response.raise_for_status()\n"
            "    html = response.text\n"
            "    path = ''\n"
            "    frame = transform(collect(html))\n"
            + store
            + "    print(file_nm, len(frame))\n"
        )
        extra = spec.get("html_code", "")
    else:
        learned, _names = spec.get("learned_request") or ("", [])
        repeated = spec.get("day_repeat") in {"daily", "monthly"} or bool(page_name(spec.get("params")))
        if repeated:
            body = json_main(spec)
        else:
            call = learned or (
                "    payload = dict(PARAMS)\n"
                "    keyword = 'params' if METHOD == 'GET' else 'json'\n"
                "    response = requests.request(METHOD, URL, timeout=(3, 20), **{keyword: payload})\n"
                "    response.raise_for_status()\n"
            )
            if spec.get("request_guard"):
                call = wrap_request_guard(call)
            json_store = (
                "    save_new_csv(frame, Path('crawled') / (file_nm + '.csv'), '')\n"
                if fresh else
                "    write_csv(frame, Path('crawled') / (file_nm + '.csv'))\n"
            )
            body = (
                "def main():\n"
                "    import json\n"
                "    import requests\n"
                + call
                + "    frame = transform(collect(json.dumps(response.json(), ensure_ascii=False)))\n"
                + json_store
                + "    print(file_nm, len(frame))\n"
            )
        extra = spec.get("json_code", "")
    source = (
        '"""PyNote PY 입수 코드. 인증값과 기관 고유값은 복사하지 않습니다. 실행 전에 주소와 빈 변수를 확인하세요."""\n'
        "from pathlib import Path\n\n"
        + header(spec["date_format"], spec["job"], spec["filename"], spec["base_day"], spec["day_shift"], spec["query_range"], spec["day_repeat"])
        + "\n"
        + request
        + extra
        + "\n"
        + pandas
        + "\n"
        + saver
        + body
        + "\nif __name__ == '__main__':\n    main()\n"
    )
    audit(source, "PY")
    source = dedupe_imports(source)
    source = drop_unused_imports(source)
    source = align_function_indent(source)
    missing = unbound_names(source)
    if missing:
        raise ValueError("정의되지 않은 이름입니다: " + ", ".join(missing))
    overlap = colliding_names(source)
    if overlap:
        raise ValueError("이름이 겹칩니다: " + ", ".join(overlap))
    early = early_function_calls(source)
    if early:
        raise ValueError("정의보다 앞선 호출입니다: " + ", ".join(early))
    faults = call_argument_faults(source)
    if faults:
        raise ValueError("필수 인자가 빠졌거나 없는 인자입니다: " + ", ".join(faults))
    mixed = foreign_role(source, "PY")
    if mixed:
        raise ValueError("역할이 섞입니다: " + ", ".join(mixed))
    return final_compile(source)


def source_evidence(sources):
    """File and line only when a stored source already has both. Do not invent either."""
    rows = []
    seen = set()
    try:
        from app.common_patterns import scope
    except (ImportError, OSError):
        scope = None
    for raw in list(sources or [])[:3]:
        if not isinstance(raw, str):
            continue
        text = raw.strip().replace("\\", "/")
        if not text or contains_secret(text) or re.search(r"https?://", text):
            continue
        path, sep, line_text = text.rpartition(":")
        if (
            not sep
            or not path
            or not line_text.isdigit()
            or (len(line_text) > 1 and line_text.startswith("0"))
        ):
            continue
        line = int(line_text)
        if line < 1 or path.startswith("/") or re.match(r"^[A-Za-z]:/", path) or ".." in Path(path).parts:
            continue
        agency = ""
        if scope is not None:
            _, agency = scope(path)
        if agency and contains_secret(agency):
            continue
        key = (path, line, agency)
        if key in seen:
            continue
        seen.add(key)
        row = {"file": path, "line": line}
        if agency:
            row["agency"] = agency
        rows.append(row)
    return rows


def call_text(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        owner = call_text(node.value)
        return f"{owner}.{node.attr}" if owner else ""
    return ""


def processing_calls(code):
    """Names of calls that are already in the recipe, in source order."""
    if not isinstance(code, str) or not code.strip() or contains_secret(code):
        return []
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    found = []

    def visit(node):
        for child in ast.iter_child_nodes(node):
            visit(child)
        if not isinstance(node, ast.Call):
            return
        name = call_text(node.func)
        if not name or name in {"sum", "pandas_sum"} or name.endswith(".sum") or contains_secret(name):
            return
        found.append(name)

    visit(tree)
    return found


def reusable_block(code):
    """Statements from one recipe that contain a real call. Other recipes are not added."""
    if not isinstance(code, str) or not code.strip():
        return ""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ""
    lines = code.splitlines()
    allowed_imports = {"requests", "pandas", "das_common"}
    kept = []
    for node in tree.body:
        if not hasattr(node, "lineno") or not getattr(node, "end_lineno", None):
            continue
        segment = "\n".join(lines[node.lineno - 1:node.end_lineno]).strip()
        if not segment or contains_secret(segment) or re.search(r"https?://", segment):
            continue
        if "pandas_sum" in segment or ".sum(" in segment:
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name.split(".", 1)[0] for alias in node.names]
            elif not node.level and node.module:
                names = [node.module.split(".", 1)[0]]
            if names and all(name in allowed_imports for name in names):
                kept.append(("import", segment, names))
            continue
        if processing_calls(segment):
            kept.append(("call", segment, []))
    if not any(kind == "call" for kind, _, _ in kept):
        return ""
    call_text = "\n".join(text for kind, text, _ in kept if kind == "call")
    parts = []
    for kind, text, names in kept:
        if kind == "import" and not any(name in call_text for name in names):
            continue
        parts.append(text)
    return "\n".join(parts) + "\n"


def builtin_similar(role, question):
    text = question or ""
    if role == "VALID":
        rows = [
            ("요소 클릭", "common.click_element(By.ID, identifier)"),
            ("값 입력", "common.set_input_value(By.ID, identifier, value)"),
            ("파일 저장", "common.file_save(file_nm=file_nm, down_path=down_path)"),
            ("화면 대기", "common.wait_for_page_load()"),
        ]
    else:
        rows = [
            ("GET 요청", "response = requests.request('GET', url, params=params, timeout=(3, 20))"),
            ("POST JSON", "response = requests.request('POST', url, json=payload, timeout=(3, 20))"),
            ("JSON 목록", "rows = data['items']"),
            ("CSV 저장", "frame.to_csv(path, index=False, encoding='utf-8-sig')"),
        ]
        if re.search(r"post", text, re.I):
            rows = [rows[1], rows[0], rows[2], rows[3]]
        hints = []
        if re.search(r"중복|dedupe|drop_duplicates", text, re.I):
            hints.append(("중복 제거", "frame = frame.drop_duplicates()"))
        if re.search(r"concat|이어", text, re.I):
            hints.append(("표 이어붙이기", "pd.concat([left, right], ignore_index=True)"))
        if re.search(r"merge|병합|조인", text, re.I):
            hints.append(("표 병합", "left.merge(right, on='id', how='left')"))
        if re.search(r"json_normalize|정규화|펼치", text, re.I):
            hints.append(("JSON 펼치기", "pd.json_normalize(records, record_path='items')"))
            hints.append(("JSON 객체 펼치기", "pd.json_normalize(frame['meta'])"))
        if re.search(r"contains|필터|포함|조건|거르", text, re.I):
            hints.append(("행 조건", "frame = frame[frame['name'].astype('string').str.contains('연필', regex=False)]"))
        if re.search(r"sort|정렬", text, re.I):
            hints.append(("열 정렬", "frame.sort_values(by=['price'], ascending=False, kind='mergesort')"))
        if re.search(r"groupby|value_counts|건수|개수|집계", text, re.I):
            hints.append(("건수 세기", "frame.groupby('name', sort=False).size().reset_index(name='건수')"))
        rows = hints + rows
    return [
        {
            "label": label,
            "code": code,
            "learned": False,
            "agencies": 0,
            "sources": [],
            "evidence": [],
            "ways": processing_calls(code),
            "block": reusable_block(code),
        }
        for label, code in rows
    ]


def call_matches_contract(node, spec):
    if any(word.arg is None for word in node.keywords):
        return False
    allowed = spec["required"] + spec["optional"]
    names = []
    for arg in node.args:
        if isinstance(arg, ast.Starred):
            return False
        names.append(arg.id if isinstance(arg, ast.Name) else None)
    keywords = [word.arg for word in node.keywords]
    if any(name not in allowed for name in keywords):
        return False
    for index, name in enumerate(names):
        if name is not None and (index >= len(allowed) or name != allowed[index]):
            return False
    if set(keywords) & set(allowed[: len(names)]):
        return False
    covered = set(allowed[: len(names)]) | set(keywords)
    return all(arg in covered for arg in spec["required"]) and len(names) + len(keywords) <= len(allowed)


def allowed_valid_import(node):
    if isinstance(node, ast.Import):
        return all(alias.name.split(".", 1)[0] == "das_common" for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return False
        return (node.module or "").split(".", 1)[0] == "das_common"
    return True


def source_calls(tree):
    """Call names in source order. The list is not sorted."""
    found = []

    def visit(node):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "das_common":
                found.append("das_common")
            elif (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in {"common", "das_common"}
            ):
                found.append(func.attr)
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def accepted_valid_recipe(code):
    """Keep a learned VALID call only when its argument names match das_common."""
    if not code or contains_secret(code) or re.search(r"https?://", code) or "chromedriver" in code:
        return ""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ""
    if any(isinstance(node, (ast.Import, ast.ImportFrom)) and not allowed_valid_import(node) for node in ast.walk(tree)):
        return ""
    if any(isinstance(node, ast.Call) and direct_chrome(node) for node in ast.walk(tree)):
        return ""
    rows = methods()
    saw = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "das_common":
            if not call_matches_contract(node, rows["__init__"]):
                return ""
            saw = True
            continue
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        owner = node.func.value
        if not isinstance(owner, ast.Name) or owner.id not in {"common", "das_common"}:
            continue
        spec = rows.get(node.func.attr)
        if spec is None:
            return ""
        if owner.id == "common" and spec["static"]:
            return ""
        if owner.id == "das_common" and not spec["static"]:
            return ""
        if not call_matches_contract(node, spec):
            return ""
        saw = True
    return code if saw else ""


def stored_agencies(items):
    names = []
    seen = set()
    for item in items:
        for row in source_evidence(item.get("sources") or []):
            name = row.get("agency") or ""
            folded = name.casefold()
            if name and folded not in seen:
                seen.add(folded)
                names.append(name)
    return names


def matched_agency(raw, known):
    """Use an agency only when that name is already stored on a source."""
    if not isinstance(raw, str):
        return ""
    name = raw.strip()
    if (
        not name
        or len(name) > 40
        or contains_secret(name)
        or re.search(r"[\s/\\]", name)
        or not re.fullmatch(r"[A-Za-z0-9가-힣_-]{1,40}", name)
    ):
        return ""
    folded = name.casefold()
    for item in known:
        if item.casefold() == folded:
            return item
    return ""


def learned_similar(db_path, role, question, agency=""):
    if not db_path or not Path(db_path).is_file():
        return []
    try:
        from app.common_patterns import catalogue, choose
    except (ImportError, OSError):
        return []
    try:
        items = catalogue(db_path, role)
    except (sqlite3.Error, OSError, ValueError):
        return []
    known = stored_agencies(items)
    preferred = matched_agency(agency, known)
    ordered = list(items)
    if preferred:
        folded = preferred.casefold()
        ordered.sort(
            key=lambda row: not any(
                evidence.get("agency", "").casefold() == folded
                for evidence in source_evidence(row.get("sources") or [])
            )
        )
    if question:
        chosen = choose(items, question, preferred.casefold() if preferred else "")
        visible = [chosen] if chosen else ordered[:5]
    else:
        visible = ordered[:5]
    result = []
    for item in visible:
        if not item:
            continue
        code = item.get("direct") or ""
        if not code or contains_secret(code) or re.search(r"https?://", code):
            continue
        calls = []
        if role == "VALID":
            code = accepted_valid_recipe(code)
            if not code:
                continue
            calls = source_calls(ast.parse(code))
        sources = item.get("sources", [])[:3]
        result.append({
            "label": item.get("label", item.get("key", "")),
            "code": code,
            "learned": True,
            "agencies": item.get("agencies", 0),
            "sources": sources,
            "evidence": source_evidence(sources),
            "calls": calls,
            "ways": processing_calls(code),
            "block": reusable_block(code),
        })
    return result


def similar(db_path, role, question, agency=""):
    learned = learned_similar(db_path, role, question, agency)
    return (learned + builtin_similar(role, question))[:8]


def clean_keep(raw):
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ValueError("남길 조건을 확인하세요.")
    column = raw.get("column") or ""
    text = raw.get("text") if isinstance(raw.get("text"), str) else ""
    if not str(column).strip() and not text.strip():
        return None
    column = column_name(column)
    text = text.strip()
    if len(text) > 80 or any(char in text for char in "\n\r"):
        raise ValueError("포함할 글자를 확인하세요.")
    if contains_secret(text):
        raise ValueError("조건에 인증값은 넣지 않습니다.")
    return column, text


def clean_count(raw):
    if not raw:
        return None
    if isinstance(raw, str):
        column = raw
    elif isinstance(raw, dict):
        column = raw.get("column") or ""
    else:
        raise ValueError("건수를 셀 열 이름을 확인하세요.")
    if not str(column).strip():
        return None
    return column_name(column)


def clean_flatten(raw):
    if not raw:
        return None
    if isinstance(raw, str):
        column = raw
    elif isinstance(raw, dict):
        column = raw.get("column") or ""
    else:
        raise ValueError("펼칠 JSON 열 이름을 확인하세요.")
    if not str(column).strip():
        return None
    return column_name(column)


def clean_sort(raw):
    if not raw:
        return None
    if isinstance(raw, str):
        column, descending = raw, False
    elif isinstance(raw, dict):
        column = raw.get("column") or ""
        descending = raw.get("descending", False)
        if descending not in {True, False}:
            raise ValueError("정렬 방향을 확인하세요.")
    else:
        raise ValueError("정렬 열을 확인하세요.")
    if str(column).strip():
        column = column_name(column)
    else:
        column = ""
    return column, descending


def clean_split(raw):
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ValueError("나눌 글자를 확인하세요.")
    column = raw.get("column") or ""
    sep = raw.get("sep") if isinstance(raw.get("sep"), str) else ""
    if not str(column).strip() and not sep:
        return None
    column = column_name(column)
    if len(sep) != 1 or sep in "\n\r":
        raise ValueError("나누는 기준은 한 글자여야 합니다.")
    if contains_secret(sep):
        raise ValueError("나누는 글자에 인증값은 넣지 않습니다.")
    return column, sep


def clean_replace(raw):
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ValueError("바꿀 글자를 확인하세요.")
    column = raw.get("column") or ""
    old = raw.get("old") if isinstance(raw.get("old"), str) else ""
    new = raw.get("new") if isinstance(raw.get("new"), str) else ""
    if not str(column).strip() and not old and not new:
        return None
    column = column_name(column)
    if not old or len(old) > 80 or any(char in old for char in "\n\r"):
        raise ValueError("바꿀 글자를 확인하세요.")
    if len(new) > 80 or any(char in new for char in "\n\r"):
        raise ValueError("새 글자를 확인하세요.")
    if contains_secret(old) or contains_secret(new):
        raise ValueError("바꿀 글자에 인증값은 넣지 않습니다.")
    return column, old, new


def clean_strip(raw):
    if not raw:
        return None
    if isinstance(raw, str):
        column = raw
    elif isinstance(raw, dict):
        column = raw.get("column") or ""
    else:
        raise ValueError("앞뒤 공백을 지울 열 이름을 확인하세요.")
    if not str(column).strip():
        return None
    return column_name(column)


def clean_pandas(raw, rename, keep=None, count=None, flatten=None, sort=None, strip=None, replace=None, split=None):
    if not isinstance(raw, list) or any(step not in PANDAS for step in raw):
        raise ValueError("가공 단계는 숫자 변환, 중복 제거, 정렬, 빈 값, 날짜, JSON 펼치기, 행 조건, 건수, 열 이름, 앞뒤 공백, 글자 바꾸기, 글자 나누기입니다.")
    if any(step == "strip" for step in raw) and not strip:
        raise ValueError("앞뒤 공백을 지울 열 이름을 입력하세요.")
    if any(step == "replace" for step in raw) and not replace:
        raise ValueError("바꿀 글자를 입력하세요.")
    if any(step == "split" for step in raw) and not split:
        raise ValueError("나누는 기준 글자를 입력하세요.")
    if any(step == "keep" for step in raw) and not keep:
        raise ValueError("남길 열 이름을 입력하세요.")
    if any(step == "count" for step in raw) and not count:
        raise ValueError("건수를 셀 열 이름을 입력하세요.")
    if any(step == "flatten" for step in raw) and not flatten:
        raise ValueError("펼칠 JSON 열 이름을 입력하세요.")
    if not isinstance(rename, list) or len(rename) > 20:
        raise ValueError("열 이름은 20개 이하로 바꾸세요.")
    pairs = []
    for item in rename:
        if not isinstance(item, dict):
            raise ValueError("열 이름을 확인하세요.")
        pairs.append((column_name(item.get("from", "")), column_name(item.get("to", ""))))
    steps = []
    for step in raw:
        if step == "rename":
            if not pairs:
                raise ValueError("바꿀 열 이름을 입력하세요.")
            steps.append(("rename", pairs))
        elif step == "sort":
            steps.append(("sort", sort if sort else ("", False)))
        elif step in {"keep", "count", "flatten", "strip", "replace", "split"}:
            continue
        else:
            steps.append(step)
    if sort and "sort" not in raw:
        steps.append(("sort", sort))
    if pairs and "rename" not in raw:
        steps.append(("rename", pairs))
    index = next((i for i, step in enumerate(steps) if isinstance(step, tuple) and step[0] == "rename"), len(steps))
    extra = []
    if strip:
        extra.append(("strip", strip))
    if replace:
        extra.append(("replace", replace))
    if split:
        extra.append(("split", split))
    if flatten:
        extra.append(("flatten", flatten))
    if keep:
        extra.append(("keep", keep))
    if count:
        extra.append(("count", count))
    for offset, step in enumerate(extra):
        steps.insert(index + offset, step)
    return steps


def normalize(body):
    if not isinstance(body, dict):
        raise ValueError("요청 형식을 확인하세요.")
    role = body.get("role", "PY")
    if role not in {"PY", "VALID"}:
        raise ValueError("PY 또는 VALID를 선택하세요.")
    html_fetch = body.get("html_fetch") or "file"
    if html_fetch not in {"file", "requests"}:
        raise ValueError("HTML 입수는 저장된 파일 또는 requests 응답 중 하나를 고르세요.")
    method = body.get("method", "GET")
    if method not in {"GET", "POST"}:
        raise ValueError("GET 또는 POST만 지원합니다.")
    url = body.get("url") or "https://example.invalid/api"
    url = public_https(url)
    # public_https rejects queries and embedded credentials.
    date_format = body.get("date_format", "%Y%m%d")
    if date_format not in DATE_FORMATS:
        raise ValueError("날짜 형식을 확인하세요.")
    job = body.get("job") or "sample"
    template = file_stem(body.get("filename") or "{job}_{day}", job)
    base_day = clean_base_day(body.get("base_day"))
    day_shift = clean_day_shift(body.get("day_shift"))
    query_range = clean_query_range(body.get("query_range"))
    day_repeat = clean_day_repeat(body.get("day_repeat"))
    steps = clean_pandas(
        body.get("pandas") or [],
        body.get("rename") or [],
        clean_keep(body.get("keep")),
        clean_count(body.get("count")),
        clean_flatten(body.get("flatten")),
        clean_sort(body.get("sort")),
        clean_strip(body.get("strip")),
        clean_replace(body.get("replace")),
        clean_split(body.get("split")),
    )
    columns = body.get("columns") or []
    preview = body.get("sample_rows") or []
    if columns and (not isinstance(columns, list) or any(not isinstance(name, str) or not name.strip() for name in columns)):
        raise ValueError("컬럼명을 확인하세요.")
    if preview and (not isinstance(preview, list) or len(preview) > 200 or any(not isinstance(row, list) or len(row) != len(columns) for row in preview)):
        raise ValueError("미리보기 행과 컬럼 수가 일치하지 않습니다.")
    data = body.get("data_rows") if isinstance(body.get("data_rows"), list) else preview
    if data and (not isinstance(data, list) or len(data) > 20000 or any(not isinstance(row, list) or len(row) != len(columns) for row in data)):
        raise ValueError("조립 행과 컬럼 수가 일치하지 않습니다.")
    rows = data
    return {
        "role": role,
        "html_fetch": html_fetch,
        "method": method,
        "url": url,
        "date_format": date_format,
        "job": job,
        "filename": template,
        "base_day": base_day,
        "day_shift": day_shift,
        "query_range": query_range,
        "day_repeat": day_repeat,
        "steps_pandas": steps,
        "columns": columns,
        "rows": rows,
        "params": body.get("params") or [],
        "question": body.get("question") if isinstance(body.get("question"), str) else "",
        "source": "html" if body.get("source") == "html" else "json",
        "html_code": body.get("html_code") if isinstance(body.get("html_code"), str) else "",
        "json_code": body.get("json_code") if isinstance(body.get("json_code"), str) else "",
        "valid_steps": body.get("steps") or [],
    }


def excerpt(code):
    """Keep imports, constants and helpers. Drop the sample runner."""
    if not code:
        raise ValueError("먼저 HTML 또는 JSON을 분석한 뒤 업무 코드에 연결하세요.")
    if len(code.encode("utf-8")) > 200_000:
        raise ValueError("연결할 파싱 코드가 너무 깁니다.")
    if "\ndef collect(" not in code:
        raise ValueError("파싱 코드에 collect 함수가 없습니다.")
    compile(code, "excerpt.py", "exec")
    lines = code.splitlines()
    start = 1 if lines and lines[0].startswith('"""') and lines[0].endswith('"""') else 0
    kept = []
    for line in lines[start:]:
        if line.startswith("if __name__"):
            break
        kept.append(line)
    return "\n".join(kept).strip() + "\n"


def preview_static(code):
    """Compile a generated transform. Do not execute it."""
    if not isinstance(code, str) or "def transform(" not in code or "pandas_sum" in code:
        return False
    forbidden = {"exec", "eval", "open", "__import__", "compile"}
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    transform = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "transform"), None)
    if transform is None:
        return False
    for node in ast.walk(transform):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in forbidden:
            return False
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            if func.value.id in {"requests", "subprocess", "socket", "webbrowser", "os"}:
                return False
    try:
        compile(code, "preview.py", "exec")
    except SyntaxError:
        return False
    return True


def preview_compare(code, columns, source_rows):
    """No execution. An unsafe transform has no comparison rows."""
    if not columns or not source_rows or not preview_static(code):
        return None
    return None


def contract_note(name, spec):
    required = ", ".join(spec["required"]) or "없음"
    optional = ", ".join(spec["optional"] + spec["kw_optional"]) or "없음"
    return f"{name} {spec['line']}행 필수 {required} 선택 {optional}"


def learning_basis(db_path, method, used_call, used_guard):
    """Name the learned request shape that entered the generated file."""
    evidence = []
    parts = []
    if used_call and db_path and Path(db_path).is_file() and method in {"GET", "POST"}:
        try:
            from app.common_patterns import catalogue
            items = catalogue(db_path, "PY")
        except (sqlite3.Error, OSError, ValueError, json.JSONDecodeError):
            items = []
        key = "requests.get" if method == "GET" else "requests.post"
        row = next((item for item in items if item.get("key") == key), None)
        if row and not contains_secret(row.get("direct") or "") and not re.search(r"https?://", row.get("direct") or ""):
            evidence = source_evidence(row.get("sources") or [])
            parts.append("requests")
    if used_guard:
        parts.append("exception")
    return {"applied": "learned" if parts else "template", "parts": parts, "evidence": evidence}


def build(body, db_path="", root=None):
    token = CONTRACT_ROOT.set(Path(root) if root else None)
    try:
        return _assemble(body, db_path)
    finally:
        CONTRACT_ROOT.reset(token)


def _assemble(body, db_path=""):
    spec = normalize(body)
    columns = spec["columns"]
    frame = None
    if columns and spec["rows"]:
        frame, planned = apply_steps(columns, spec["rows"], spec["steps_pandas"])
    else:
        numbers = numeric_columns(columns, spec["rows"]) if columns else []
        dates = date_columns(columns, spec["rows"]) if columns else []
        planned = resolved_steps(columns, spec["steps_pandas"], numbers, dates, spec["rows"])
    spec["planned"] = planned
    notes = [
        file_note(spec["base_day"], spec["day_shift"]),
        *([query_note(spec["base_day"], spec["query_range"])] if spec["query_range"] else []),
        *([daily_note(spec["base_day"], spec["day_repeat"])] if spec["day_repeat"] == "daily" else []),
        *([monthly_note(spec["base_day"], spec["day_repeat"])] if spec["day_repeat"] == "monthly" else []),
        *([format_note(spec["base_day"], spec["day_shift"], spec["date_format"])] if spec["date_format"] in ("%Y%m", "%Y/%m/%d") else []),
        "인증정보와 기관별 고유 요청 값은 복사하지 않았습니다.",
        f"예시 파일명 · {example_name(spec['filename'], spec['job'], spec['base_day'], spec['day_shift'], spec['date_format'])}",
    ]
    lost = blanked_date_count(columns, spec["rows"], planned)
    if lost:
        notes.append(f"달력에 없는 날짜 {lost}건은 빈 칸이 됩니다. 원본 파일은 덮어쓰지 않습니다.")
    if spec["role"] == "VALID":
        code = valid_script(spec, clean_steps(spec["valid_steps"]))
        notes.append("VALID 코드는 das_common 정의만 사용하며 PY 입수 코드와 분리되어 있습니다.")
        notes.append("단계 오류가 나도 with 블록이 공통 객체를 종료합니다.")
        notes.append("필수 인자가 있는 das_common 호출만 코드로 만듭니다. webdriver.Chrome 호출은 만들지 않습니다.")
        from engine.common_contract import contract_source

        path, origin = contract_source(CONTRACT_ROOT.get())
        if origin == "valid":
            notes.append("VALID/das_common.py 정의를 사용했습니다.")
            notes.append(f"사용 모듈 {path.as_posix()}")
        else:
            notes.append("VALID/das_common.py는 없습니다. 정의는 script/das_common.py입니다.")
            notes.append(f"예제 모드 {path.as_posix()}")
        used = methods()
        init = used.get("__init__")
        if init:
            notes.append(contract_note("__init__", init))
        for item in spec["valid_steps"]:
            info = used.get(item.get("call"))
            if info:
                notes.append(contract_note(item["call"], info))
        if "common.file_save(" in code:
            notes.append("파일 저장은 common.file_save(file_nm=file_nm, down_path=down_path)와 down_path만 사용합니다. 생성 코드는 webdriver.Chrome을 호출하지 않습니다.")
    else:
        if spec["source"] == "html":
            spec["html_code"] = excerpt(spec["html_code"])
            notes.append("HTML 파싱 코드를 입수 흐름에 연결했습니다.")
            if spec.get("html_fetch") == "requests":
                notes.append("HTML 입수는 requests 응답 본문을 읽습니다. 실제 사이트는 열지 않고 예시 주소만 사용합니다.")
            else:
                notes.append("HTML 입수는 저장된 input.html만 읽습니다. 네트워크 요청은 만들지 않습니다.")
        else:
            spec["json_code"] = excerpt(spec["json_code"]) if spec["json_code"] else default_json(columns)
            notes.append("요청 값이 비어 있는 변수는 실행 전에 입력하세요.")
            notes.append("응답은 상태 확인 뒤 JSON만 읽습니다. 조회 기간 반복은 월별 수집 설정에 있습니다.")
            notes.append("학습 원본의 함수 구조, 변수명, 날짜 처리, 저장 방식, 예외 처리, 전체 흐름은 복사하지 않습니다. 학습 호출은 params, json, data, timeout, stream만 사용합니다.")
            call, _used = learned_request(db_path, spec["method"])
            if call:
                spec["learned_request"] = (call, _used)
                notes.append("학습된 requests 호출 형식을 사용했습니다. 헤더, 쿠키, 주소 값은 복사하지 않았습니다.")
            if learned_request_guard(db_path):
                spec["request_guard"] = True
                notes.append("학습된 요청 예외 처리를 반영했습니다. 처리 본문은 복사하지 않고 예외를 다시 발생시킵니다.")
            if spec.get("day_repeat") in {"daily", "monthly"}:
                notes.append("날짜별 요청 반복을 생성 코드에 넣었습니다. 실제 기관에는 접속하지 않습니다.")
        code = py_script(spec, spec["source"])
        basis = learning_basis(
            db_path,
            spec.get("method", ""),
            bool(spec.get("learned_request")),
            bool(spec.get("request_guard")),
        )
    if spec["role"] == "VALID":
        basis = {"applied": "template", "parts": ["das_common"], "evidence": []}
    if basis["evidence"]:
        item = basis["evidence"][0]
        notes.append(f"학습 근거 {item['file']}:{item['line']}")
    rows = []
    csv_value = ""
    if frame is not None:
        rows = [[plain(value) for value in row] for row in frame.itertuples(index=False, name=None)]
        csv_value = csv_text(frame)
    if len(rows) > 200:
        notes.append("미리보기는 200행입니다. 가공과 CSV는 전달된 전체 표본을 사용합니다.")
    checked = None
    if frame is not None and preview_static(code):
        checked = {"match": None, "executed": False, "syntax_valid": True, "status": "static_checked", "count": len(rows), "rows": rows[:200]}
        notes.append("미리보기는 내부 가공 결과입니다. 생성 코드는 서버에서 실행하지 않았습니다.")
    payload = {
        "kind": "job",
        "mode": spec["role"],
        "selector": "",
        "candidates": [],
        "columns": list(frame.columns) if frame is not None else columns,
        "rows": rows[:200],
        "count": len(rows),
        "suggestions": [{"name": name, "selector": "", "attribute": "text"} for name in columns],
        "notes": notes,
        "learning": basis,
        "similar": similar(db_path, spec["role"], spec["question"]),
        "code": code,
        "csv": csv_value,
        "filename": example_name(spec["filename"], spec["job"], spec["base_day"], spec["day_shift"], spec["date_format"]),
    }
    if checked is not None:
        payload["checked"] = checked
    return payload


def default_json(columns):
    names = columns or ["column_1"]
    source = (
        "def collect(text):\n"
        "    import json\n"
        "    import pandas as pd\n"
        "    data = json.loads(text)\n"
        "    rows = data if isinstance(data, list) else []\n"
        f"    return pd.DataFrame(rows, columns={names!r}) if rows and isinstance(rows[0], dict) else pd.DataFrame(columns={names!r})\n"
    )
    compile(source, "default_json.py", "exec")
    return source


OWNED_ASSIGN = {"DATE_FORMAT", "file_nm", "METHOD", "URL", "PARAMS", "target_url", "down_path"}
HEADER_ASSIGN = OWNED_ASSIGN | {
    "job", "day", "run_day", "base_day", "start_day", "end_day",
    "period_start", "period_end", "days", "months", "file_names", "next_index", "MONTH_FORMAT",
}
JOB_FUNCS = {"main", "run"}


def node_start(node):
    return min([node.lineno, *[item.lineno for item in getattr(node, "decorator_list", ())]])


def segment(source, node):
    text = ast.get_source_segment(source, node) or ""
    return text if text.endswith("\n") else text + "\n"


def import_label(node):
    if isinstance(node, ast.Import):
        return "import " + ", ".join(
            alias.name + (f" as {alias.asname}" if alias.asname else "") for alias in node.names
        )
    if isinstance(node, ast.ImportFrom):
        names = ", ".join(alias.name + (f" as {alias.asname}" if alias.asname else "") for alias in node.names)
        return f"from {node.module or ''} import {names}"
    return ""


def header_end(tree, lines):
    index = 0
    while index < len(lines) and index < 2 and (lines[index].startswith("#!") or "coding" in lines[index]):
        index += 1
    if tree.body and isinstance(tree.body[0], ast.Expr):
        value = getattr(tree.body[0], "value", None)
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            index = max(index, tree.body[0].end_lineno)
    return index


def _held(base, names):
    label = ", ".join(names)
    return {
        "code": base,
        "diff": "",
        "notes": [f"이름이 겹쳐 병합을 보류했습니다: {label}. 새 파일로 저장하거나 복사하세요."],
        "replaced": [],
        "added": [],
        "preserved": False,
        "held": True,
    }


def _merge_selection(base, generated, selection):
    start, end = selection.get("start"), selection.get("end")
    if selection.get("encoding") == "utf16":
        raw = base.encode("utf-16-le")
        if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(raw) // 2:
            raise ValueError("선택 범위를 확인하세요.")
        try:
            start = len(raw[:start * 2].decode("utf-16-le"))
            end = len(raw[:end * 2].decode("utf-16-le"))
        except UnicodeDecodeError as exc:
            raise ValueError("문자 중간의 선택 범위입니다.") from exc
    if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start or end > len(base):
        raise ValueError("선택 범위를 확인하세요.")
    try:
        base_tree = ast.parse(base)
    except SyntaxError:
        kept = base if base.endswith("\n") or not base else base + "\n"
        return {
            "code": kept,
            "diff": "",
            "notes": ["문법 오류가 있는 원본은 그대로 둡니다. 생성 코드로 바꾸지 않았습니다."],
            "replaced": [],
            "added": [],
            "preserved": True,
            "held": False,
        }
    piece = generated if generated.endswith("\n") else generated + "\n"
    proposed = base[:start] + piece + base[end:]
    try:
        ast.parse(proposed)
        compile(proposed, "merged.py", "exec")
    except SyntaxError:
        return {
            "code": base,
            "diff": "",
            "notes": ["선택 영역을 바꾸면 문법이 깨집니다. 원문을 유지합니다."],
            "replaced": [],
            "added": [],
            "preserved": True,
            "held": False,
        }
    start_line = base.count("\n", 0, start) + 1
    end_line = base.count("\n", 0, end) + 1
    outside = set()
    for node in base_tree.body:
        if isinstance(node, ast.FunctionDef) and (node.lineno < start_line or (node.end_lineno or node.lineno) > end_line):
            outside.add(node.name)
    incoming = {node.name for node in ast.parse(generated).body if isinstance(node, ast.FunctionDef)}
    clash = sorted(incoming & outside)
    if clash:
        return _held(base, clash)
    diff = "".join(difflib.unified_diff(
        base.splitlines(keepends=True),
        proposed.splitlines(keepends=True),
        fromfile="현재",
        tofile="선택 교체",
    ))
    return {
        "code": proposed,
        "diff": diff,
        "notes": ["선택 영역을 바꾸는 안입니다. 검토 뒤에만 반영합니다."],
        "replaced": [],
        "added": [],
        "preserved": False,
        "held": False,
    }


def looks_generated(source):
    return "file_nm" in source and ("crawled" in source or "das_common" in source)


def merge_sources(base, generated, selection=None, path=""):
    """Replace generated helpers in place and keep the user's other code."""
    if isinstance(path, str) and path and not path.lower().endswith(".py"):
        raise ValueError("Python 코드는 Python 파일에만 넣을 수 있습니다.")
    if not isinstance(base, str) or not isinstance(generated, str):
        raise ValueError("병합할 코드 형식을 확인하세요.")
    if len(base.encode("utf-8")) > 1_000_000 or len(generated.encode("utf-8")) > 200_000:
        raise ValueError("병합할 코드가 너무 깁니다.")
    if not generated.strip():
        raise ValueError("넣을 생성 코드가 없습니다.")
    compile(generated, "generated.py", "exec")
    if isinstance(selection, dict):
        return _merge_selection(base, generated, selection)
    if not base.strip():
        code = generated if generated.endswith("\n") else generated + "\n"
        return {"code": code, "notes": ["빈 편집기에 생성 코드를 넣었습니다."], "replaced": [], "added": [], "held": False}
    try:
        base_tree = ast.parse(base)
    except SyntaxError:
        kept = base if base.endswith("\n") or not base else base + "\n"
        return {
            "code": kept,
            "diff": "",
            "notes": ["문법 오류가 있는 원본은 그대로 둡니다. 생성 코드로 바꾸지 않았습니다."],
            "replaced": [],
            "added": [],
            "preserved": True,
        }
    gen_tree = ast.parse(generated)
    base_funcs = {node.name: node for node in base_tree.body if isinstance(node, ast.FunctionDef)}
    base_names = {name for node in base_tree.body for name in module_bindings(node)}

    def job_action(name):
        if base_funcs.get(name) is None:
            return "add"
        return "skip"

    include_header = any(job_action(name) in {"add", "replace"} for name in JOB_FUNCS if any(
        isinstance(node, ast.FunctionDef) and node.name == name for node in gen_tree.body
    ))
    replacements = []
    extras = []
    replaced, added, skipped = [], [], []
    added_nodes = []
    for node in gen_tree.body:
        if isinstance(node, ast.FunctionDef):
            current = base_funcs.get(node.name)
            if current is None and node.name in base_names:
                skipped.append(node.name)
                continue
            if node.name in JOB_FUNCS:
                action = job_action(node.name)
                if action == "add":
                    extras.append(segment(generated, node).rstrip("\n"))
                    added.append(node.name)
                    added_nodes.append(node)
                elif action == "replace":
                    replacements.append((node_start(current), current.end_lineno, segment(generated, node)))
                    replaced.append(node.name)
                else:
                    skipped.append(node.name)
                continue
            if current is None:
                extras.append(segment(generated, node).rstrip("\n"))
                added.append(node.name)
                added_nodes.append(node)
            else:
                skipped.append(node.name)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in HEADER_ASSIGN and not include_header:
                skipped.append(name)
                continue
            if name in base_names:
                skipped.append(name)
            else:
                extras.append(segment(generated, node).rstrip("\n"))
                added.append(name)
                added_nodes.append(node)
    blocked = set(skipped)
    clash = []
    for node in added_nodes:
        used = {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)}
        clash.extend(sorted(used & blocked))
    if clash:
        return _held(base, clash)
    lines = base.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    for start, end, text in sorted(replacements, key=lambda item: item[0], reverse=True):
        lines[start - 1:end] = [text if text.endswith("\n") else text + "\n"]
    code = "".join(lines).rstrip() + "\n"
    if extras:
        code = code.rstrip() + "\n\n" + "\n\n".join(extras) + "\n"
    tree = ast.parse(code)
    existing = {import_label(node) for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))}
    missing = []
    for node in gen_tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            label = import_label(node)
            text = ast.get_source_segment(generated, node)
            if label and text and label not in existing:
                collision = sorted(set(module_bindings(node)) & base_names)
                if collision:
                    return _held(base, collision)
                missing.append(text if text.endswith("\n") else text + "\n")
                added.append(label)
    if missing:
        lines = code.splitlines(keepends=True)
        lines.insert(header_end(tree, lines), "".join(missing))
        code = "".join(lines)
    compile(code, "merged.py", "exec")
    notes = []
    if replaced:
        notes.append("기존 생성 코드를 바꿨습니다: " + ", ".join(replaced) + ".")
    if added:
        notes.append("없는 항목만 추가했습니다: " + ", ".join(added) + ".")
    if skipped:
        notes.append("이미 있는 업무 코드는 유지했습니다: " + ", ".join(skipped) + ".")
    notes.append("실행은 직접 하세요. 편집기 반영은 Diff 확인 뒤입니다. 독립 실행 진입점은 기존 파일에 자동 추가하지 않습니다.")
    diff = "".join(difflib.unified_diff(
        base.splitlines(keepends=True),
        code.splitlines(keepends=True),
        fromfile="현재",
        tofile="병합안",
    ))
    return {"code": code, "diff": diff, "notes": notes, "replaced": replaced, "added": added, "preserved": False, "held": False}


def recommend(body, db_path="", root=None):
    token = CONTRACT_ROOT.set(Path(root) if root else None)
    try:
        spec = normalize(body) if isinstance(body, dict) else {"role": "PY", "question": ""}
        agency = body.get("agency") if isinstance(body, dict) else ""
        return {"similar": similar(db_path, spec.get("role", "PY"), spec.get("question", ""), agency), "kind": "similar"}
    finally:
        CONTRACT_ROOT.reset(token)
