"""Collection style and period facts taken from source text. Nothing is executed."""
import ast
import calendar
import re
from datetime import date, timedelta

from app.safety import contains_secret
from app.chrome_policy import chrome_request

PERIOD_NAME = re.compile(
    r"start|end|begin|period|since|until|bgnde|endde|ymd|기간|시작|종료|입수|from(?=[_A-Z]|$)|to(?=[_A-Z]|$)",
    re.I)
DATE = re.compile(r"^(?:\d{8}|\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2})$")
STYLE_LABEL = {"api": "requests API", "html": "HTML 파싱", "selenium": "das_common 셀레늄"}


def file_style(source, mode):
    text = source.casefold()
    if "das_common" in text or "selenium" in text or "selenium" in mode.casefold():
        return "selenium"
    html = any(token in text for token in ("beautifulsoup", "bs4", "read_html"))
    api = "api" in mode.casefold() or "requests" in text or "httpx" in text
    if html and not re.search(r"\.json\s*\(", source):
        return "html"
    if api:
        return "api"
    if html:
        return "html"
    return ""


def looks_like_period(label, segment):
    if contains_secret(segment) or len(segment) > 160:
        return False
    if DATE.fullmatch(segment.strip("'\"")):
        return True
    if re.search(r"timedelta|relativedelta|date\.today|datetime\.(?:now|today)|strftime", segment):
        return True
    return bool(re.fullmatch(r"\d{1,4}", segment.strip()) and re.search(r"기간|period", label, re.I))


def period_entries(source, tree):
    found = []

    def add(label, node):
        segment = ast.get_source_segment(source, node)
        if not segment:
            return
        segment = " ".join(segment.split())
        if not looks_like_period(label, segment):
            return
        found.append(("기간", segment, node.lineno, node.lineno, label[:40]))

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            names = [item.id for item in node.targets if isinstance(item, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        elif isinstance(node, ast.keyword) and node.arg and node.value is not None:
            if PERIOD_NAME.search(node.arg):
                add(node.arg, node.value)
            continue
        else:
            continue
        label = next((name for name in names if PERIOD_NAME.search(name)), "")
        if label and getattr(node, "value", None) is not None:
            add(label, node.value)
    unique, seen = [], set()
    for item in found:
        key = (item[2], item[1])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) == 8:
            break
    return unique


def facts_from(entries):
    style, periods = "", []
    for kind, name, line, _end, context in entries:
        if kind == "방식":
            style = "" if name == "-" else name
        elif kind == "기간" and len(periods) < 8:
            periods.append({"line": line, "text": name, "label": context})
    return {"style": style, "periods": periods}


def _mentioned(projects, question, verification):
    found = []
    for project in projects:
        agency = project["name"].split("/")[-1]
        if len(agency) < 2:
            continue
        if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(agency)}(?![A-Za-z0-9_])", question, re.I):
            continue
        is_valid = project["name"].startswith("VALID/")
        if verification != is_valid:
            continue
        found.append(project)
    found.sort(key=lambda project: len(project["name"].split("/")[-1]), reverse=True)
    return found


def choose_style(question, projects):
    """API first, then HTML, then Selenium. A learned project or VALID overrides the default."""
    compact = re.sub(r"\s+", "", question.casefold())
    if "검증" in compact or re.search(r"(?<![a-z])valid(?![a-z])", question, re.I):
        return "selenium", "VALID 검증 입수는 das_common.py를 사용하는 같은 유형으로 작성합니다."
    if chrome_request(question):
        return "selenium", "화면 조작이 필요해 das_common.py 공통 함수로 작성합니다."
    if re.search(r"html|뷰티풀수프|beautifulsoup|페이지파싱|태그파싱", compact):
        return "html", "페이지를 읽는 요청이므로 HTML 파싱으로 작성합니다."
    if re.search(r"requests|json입수|\bapi\b", question, re.I):
        return "api", "requests API로 작성합니다."
    learned = _mentioned(projects or [], question, False)
    styles = [project.get("style") for project in learned if project.get("style")]
    if len(set(styles)) == 1:
        style = styles[0]
        return style, f"학습된 {learned[0]['name']} 입수 코드와 같이 {STYLE_LABEL[style]}로 작성합니다."
    return "api", "입수는 requests API를 우선합니다. 페이지를 읽어야 하면 HTML 파싱, 화면 조작이 필요하면 das_common 셀레늄으로 바꿉니다."


def _parse_date(value):
    value = value.strip("'\"")
    try:
        if re.fullmatch(r"\d{8}", value):
            return date(int(value[:4]), int(value[4:6]), int(value[6:8]))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
        if re.fullmatch(r"\d{4}/\d{2}/\d{2}", value):
            year, month, day = (int(part) for part in value.split("/"))
            return date(year, month, day)
    except ValueError:
        return None
    return None


def _shift_months(value, months):
    index = value.month - 1 + months
    year = value.year + index // 12
    month = index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def resolve_date(expression, today=None):
    """Turn one known date expression into a date. Other code is left untouched."""
    today = today or date.today()
    text = " ".join(expression.split())
    if parsed := _parse_date(text):
        return parsed
    if re.search(r"date\.today\s*\(\s*\)|datetime\.(?:now|today)\s*\(\s*\)", text):
        base = today
    else:
        found = re.search(r"\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2}|\d{8}", text)
        base = _parse_date(found.group()) if found else None
    if base is None:
        return None
    days = months = 0
    if match := re.search(r"timedelta\s*\(\s*days\s*=\s*(-?\d+)\s*\)", text):
        days += int(match[1])
    if match := re.search(r"timedelta\s*\(\s*weeks\s*=\s*(-?\d+)\s*\)", text):
        days += int(match[1]) * 7
    if match := re.search(r"(?:relativedelta|timedelta)\s*\(\s*months\s*=\s*(-?\d+)\s*\)", text):
        months += int(match[1])
    if re.search(r"-\s*(?:timedelta|relativedelta)", text):
        days, months = -days, -months
    if months:
        base = _shift_months(base, months)
    if days:
        base += timedelta(days=days)
    return base


def _bound(label):
    if re.search(r"start|begin|from|since|bgnde|시작", label, re.I):
        return "start"
    if re.search(r"end|until|endde|종료|^to(?:[A-Z_]|$)", label, re.I):
        return "end"
    return ""


def actual_range(periods, today=None):
    """Return the code lines and the calendar range those lines produce."""
    today = today or date.today()
    code = [f"{item['label']} = {item['text']}" for item in periods]
    resolved = []
    for item in periods:
        value = resolve_date(item["text"], today)
        if value:
            resolved.append((_bound(item["label"]), value))
    starts = [value for kind, value in resolved if kind == "start"]
    ends = [value for kind, value in resolved if kind == "end"]
    if starts and ends:
        opening, closing = min(starts), max(ends)
    elif len(resolved) >= 2:
        values = sorted(value for _, value in resolved)
        opening, closing = values[0], values[-1]
    elif len(resolved) == 1:
        return code, f"실제 날짜: {resolved[0][1].isoformat()}"
    else:
        return code, ""
    return code, f"실제 기간: {opening.isoformat()} ~ {closing.isoformat()}"


def learned_period_note(question, projects):
    compact = re.sub(r"\s+", "", question.casefold())
    verification = bool(re.search(r"검증|valid", compact))
    notes = []
    for project in _mentioned(projects or [], question, verification)[:2]:
        code, span = actual_range(project.get("periods") or [], date.today())
        if code:
            notes.append(project["name"] + " " + " · ".join(code[:4]))
        if span:
            notes.append(span)
    if not notes:
        return ""
    return "학습된 입수 기간: " + " · ".join(notes)


def answer_period(stats, question):
    compact = re.sub(r"\s+", "", question.casefold())
    if not re.search(r"수집기간|입수기간|기간은|시작일|종료일", compact):
        return None
    projects = stats.get("projects") or []
    if not projects:
        return "학습된 프로젝트가 없습니다. 학습하기를 먼저 눌러 주세요."
    verification = bool(re.search(r"검증|valid", compact))
    matches = _mentioned(projects, question, verification)
    if not matches:
        available = [project for project in projects if project.get("periods")]
        if len(available) == 1 and verification == available[0]["name"].startswith("VALID/"):
            matches = available
        else:
            return "어느 프로젝트의 입수 기간인지 이름을 함께 적어 주세요. 예: ASIL 수집기간은?"
    lines = []
    for project in matches[:3]:
        periods = project.get("periods") or []
        if not periods:
            lines.append(f"{project['name']} C30 파일에서 날짜나 timedelta 식을 찾지 못했습니다.")
            continue
        lines.append(f"{project['name']} 입수 코드 · {periods[0]['file']}")
        code, span = actual_range(periods)
        lines.extend(code)
        if span:
            lines.append(span)
        else:
            lines.append("이 식은 날짜로 계산하지 못했습니다.")
    lines.append("입수 프로그램은 실행하지 않았습니다. 위 식을 오늘 날짜에 적용한 결과입니다.")
    return "\n".join(lines)
