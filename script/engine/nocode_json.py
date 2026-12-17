"""Offline JSON-to-CSV builder. Partial samples are repaired only for preview."""
import csv
import io
import json
import re
from inspect import getsource
from textwrap import dedent

from engine.nocode_html import safe_cell

MAX_TEXT = 2_000_000
MAX_CELLS = 200_000
SECRET_KEY = re.compile(
    r"^(?:access_|refresh_)?(?:api[_-]?)?(?:token|password|passwd|secret|authorization|cookie|api[_-]?key)$",
    re.I,
)


def strip_sample(text):
    if not isinstance(text, str):
        raise ValueError("JSON 원문을 입력하세요.")
    if len(text.encode("utf-8")) > MAX_TEXT:
        raise ValueError("JSON 표본은 2MB 이하로 입력하세요.")
    text = text.lstrip("\ufeff \r\n\t")
    fence = re.match(r"(?i)^```(?:json)?\s*\n", text)
    if fence:
        text = re.sub(r"\n```\s*$", "", text[fence.end():])
    return text.strip()


def _next(data, index):
    while index < len(data) and data[index].isspace():
        index += 1
    return data[index] if index < len(data) else ""


def repair_json(text):
    """Drop an incomplete tail and close containers. Do not invent values."""
    start = next((i for i, char in enumerate(text) if char in "{["), None)
    if start is None:
        raise ValueError("JSON 객체나 배열을 찾지 못했습니다. 보이는 키만으로는 경로를 만들 수 없습니다.")
    data = text[start:]
    stack, stable = [], []
    in_string = False
    escaped = False
    index = 0
    while index < len(data):
        char = data[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
                if _next(data, index + 1) != ":":
                    stable.append((index + 1, list(stack)))
            index += 1
            continue
        if char.isspace():
            index += 1
            continue
        if char == '"':
            in_string = True
            index += 1
            continue
        if char in "{[":
            stack.append("}" if char == "{" else "]")
            index += 1
            continue
        if char in "}]":
            if not stack or stack[-1] != char:
                break
            stack.pop()
            stable.append((index + 1, list(stack)))
            index += 1
            continue
        if char in ",:":
            index += 1
            continue
        word = next((item for item in ("true", "false", "null") if data.startswith(item, index)), "")
        if word:
            index += len(word)
            stable.append((index, list(stack)))
            continue
        if char == "-" or char.isdigit():
            end = index + 1
            while end < len(data) and data[end] in "0123456789.eE+-":
                end += 1
            index = end
            stable.append((index, list(stack)))
            continue
        break
    if not stable:
        raise ValueError("JSON 구조를 복구하지 못했습니다. 키 이름이 보이면 배열 경로를 직접 입력하세요.")
    pos, open_stack = stable[-1]
    snippet = re.sub(r",\s*$", "", data[:pos].rstrip())
    return snippet + "".join(reversed(open_stack))


def parse_document(text):
    raw = strip_sample(text)
    if not raw:
        raise ValueError("JSON 원문을 입력하세요.")
    try:
        return json.loads(raw), False, []
    except json.JSONDecodeError:
        pass
    start = next((i for i, char in enumerate(raw) if char in "{["), None)
    notes = ["닫히지 않은 JSON 표본입니다. 미리보기만 복구하며, 생성 코드는 전체 데이터에 json.loads를 사용합니다."]
    if start is None:
        raise ValueError("JSON 객체나 배열을 찾지 못했습니다.")
    if start:
        notes.append("표본 앞의 잘린 문장은 제외하고 처음 나오는 객체 또는 배열을 분석했습니다.")
    try:
        value, end = json.JSONDecoder().raw_decode(raw, start)
        if raw[end:].strip():
            notes.append("배열 또는 객체 뒤의 잘린 문장은 미리보기에서 제외했습니다.")
            return value, True, notes
        return value, False, notes
    except json.JSONDecodeError:
        value = json.loads(repair_json(raw[start:]))
        return value, True, notes


def paths_of(document, prefix="", depth=0):
    if depth > 8:
        return []
    found = []
    if isinstance(document, list) and any(isinstance(item, dict) for item in document):
        found.append(prefix)
    if isinstance(document, dict):
        for key, value in document.items():
            if not isinstance(key, str):
                continue
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, list) and any(isinstance(item, dict) for item in value):
                found.append(path)
            if isinstance(value, (dict, list)):
                found.extend(paths_of(value, path, depth + 1))
    elif isinstance(document, list):
        for item in document[:20]:
            found.extend(paths_of(item, prefix, depth + 1))
    unique = []
    for path in found:
        if path not in unique:
            unique.append(path)
    if not unique and isinstance(document, dict) and flatten(document):
        unique.append("")
    return unique[:60]


def parts_of(path):
    if path in {"", "$", "."}:
        return []
    if not isinstance(path, str) or len(path) > 500:
        raise ValueError("JSON 경로를 확인하세요.")
    parts = path.split(".")
    if any(not part or len(part) > 80 or part.strip() != part or "." in part for part in parts):
        raise ValueError("JSON 경로를 확인하세요.")
    return parts


def walk(document, parts):
    current = document
    for part in parts:
        if not isinstance(current, dict) or part not in current:
            raise KeyError(part)
        current = current[part]
    if isinstance(current, dict):
        return [current]
    if not isinstance(current, list):
        raise ValueError("경로의 값이 목록이 아닙니다.")
    return current


def flatten(row, prefix=""):
    found = {}
    if not isinstance(row, dict):
        return found
    for key, value in row.items():
        if not isinstance(key, str) or SECRET_KEY.fullmatch(key):
            continue
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            found.update(flatten(value, name))
        elif isinstance(value, list):
            continue
        else:
            found[name] = "" if value is None else value
    return found


def dig(row, column):
    current = row
    for part in column.split("."):
        if not isinstance(current, dict) or part not in current:
            return ""
        current = current[part]
    if current is None or isinstance(current, (dict, list)):
        return ""
    return current


def project_rows(records, columns):
    rows = []
    for item in records:
        if not isinstance(item, dict):
            continue
        rows.append([dig(item, column) for column in columns])
    return rows


def columns_of(records):
    columns = []
    for item in records:
        for key in flatten(item):
            if key not in columns:
                columns.append(key)
            if len(columns) >= 40:
                return columns
    return columns


def cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value)
    if re.search(r"(?i)bearer\s+\S+|eyJ[A-Za-z0-9_-]{12,}", text):
        return ""
    return text


def choose_path(document, selector, found):
    if selector:
        parts_of(selector if selector != "$" else "")
        return "$" if selector == "" else selector
    if not found:
        raise ValueError("객체 배열 경로를 찾지 못했습니다. 경로를 직접 입력하세요.")
    return found[0] or "$"


def render_code(path, columns):
    source = (
        '"""PyNote JSON 파싱. 잘린 표본 복구는 하지 않고 전체 JSON에 json.loads를 사용합니다."""\n'
        "import csv\nimport json\nimport re\nfrom pathlib import Path\n\n"
        f"PATH = {parts_of(path)!r}\nCOLUMNS = {columns!r}\n\n"
        + dedent(getsource(dig))
        + "\n"
        + dedent(getsource(cell))
        + "\n"
        + dedent(getsource(project_rows))
        + "\n\ndef records_from(data):\n"
        + "    current = data\n"
        + "    for part in PATH:\n"
        + "        if not isinstance(current, dict) or part not in current:\n"
        + "            raise KeyError(part)\n"
        + "        current = current[part]\n"
        + "    if isinstance(current, dict):\n"
        + "        current = [current]\n"
        + "    if not isinstance(current, list):\n"
        + "        raise ValueError('경로의 값이 목록이 아닙니다.')\n"
        + "    return project_rows(current, COLUMNS)\n\n"
        + "def collect(text):\n"
        + "    import pandas as pd\n"
        + "    rows = [[cell(value) for value in row] for row in records_from(json.loads(text))]\n"
        + "    return pd.DataFrame(rows, columns=COLUMNS)\n\n"
        + "if __name__ == '__main__':\n"
        + "    import sys\n"
        + "    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('input.json')\n"
        + "    try:\n        text = path.read_text(encoding='utf-8-sig')\n"
        + "    except UnicodeDecodeError:\n        text = path.read_text(encoding='cp949')\n"
        + "    df = collect(text)\n"
        + "    df.to_csv('result.csv', index=False, encoding='utf-8-sig')\n"
        + "    print(df)\n"
    )
    compile(source, "parse_json.py", "exec")
    return source


def build(text, selector="", columns=None):
    document, partial, notes = parse_document(text)
    found = paths_of(document)
    path = choose_path(document, selector.strip() if isinstance(selector, str) else "", found)
    records = walk(document, parts_of(path))
    available = columns_of(records)
    if not available:
        raise ValueError("배열 안에서 객체 필드를 찾지 못했습니다.")
    if columns is None:
        columns = available
    elif not isinstance(columns, list) or not columns or any(name not in available or SECRET_KEY.fullmatch(name.split(".")[-1]) for name in columns):
        raise ValueError("결과 컬럼을 확인하세요. 인증 필드는 자동으로 넣지 않습니다.")
    if len(set(columns)) != len(columns):
        raise ValueError("컬럼명이 중복됩니다.")
    raw_rows = project_rows(records, columns)
    if len(raw_rows) * len(columns) > MAX_CELLS:
        raise ValueError("표본 추출 결과가 너무 큽니다. 배열 경로를 좁혀 주세요.")
    rows = [[cell(value) for value in row] for row in raw_rows]
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow([safe_cell(value) for value in columns])
    writer.writerows([safe_cell(value) for value in row] for row in rows)
    if len(stream.getvalue().encode("utf-8")) > 4_000_000:
        raise ValueError("CSV 결과가 4MB를 초과합니다.")
    suggestions = [{"name": name, "selector": "", "attribute": "text", "secret": bool(SECRET_KEY.fullmatch(name.split(".")[-1]))} for name in available]
    return {
        "selector": path,
        "mode": "json",
        "kind": "json",
        "columns": list(columns),
        "rows": rows[:200],
        "count": len(rows),
        "candidates": [item or "$" for item in found],
        "suggestions": suggestions,
        "fields": [{"name": name, "selector": "", "attribute": "text"} for name in columns],
        "notes": notes,
        "partial": partial,
        "code": render_code(path, list(columns)),
        "csv": stream.getvalue(),
    }
