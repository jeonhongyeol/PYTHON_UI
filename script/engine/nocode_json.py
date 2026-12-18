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
    stack, stable, closes = [], [], []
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
            index += 1
            stable.append((index, list(stack)))
            closes.append((index, list(stack)))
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
            if end >= len(data):
                break
            index = end
            stable.append((index, list(stack)))
            continue
        break
    if not closes:
        raise ValueError("완전히 끝난 레코드가 없습니다. 잘린 마지막 값은 미리보기에 넣지 않습니다.")
    pos, open_stack = closes[-1]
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
        notes.append("완전히 끝난 레코드만 미리보기에 남깁니다. 복구로 닫힌 마지막 값은 제외했습니다.")
        if re.search(r"\d\s*$", raw) and not raw.rstrip().endswith(("}", "]")):
            notes.append("숫자가 중간에서 잘려 그 값은 미리보기에서 뺐습니다.")
        return value, True, notes


def paths_of(document, prefix=None, depth=0):
    if depth > 8:
        return []
    prefix = list(prefix or [])
    found = []
    if isinstance(document, list) and any(isinstance(item, dict) for item in document):
        found.append(list(prefix))
    if isinstance(document, dict):
        for key, value in document.items():
            if not isinstance(key, str) or not key or len(key) > 80 or key.strip() != key:
                continue
            path = prefix + [key]
            if isinstance(value, list) and any(isinstance(item, dict) for item in value):
                found.append(list(path))
            if isinstance(value, (dict, list)):
                found.extend(paths_of(value, path, depth + 1))
    elif isinstance(document, list):
        for index, item in enumerate(document[:20]):
            if isinstance(item, dict):
                found.extend(paths_of(item, prefix, depth + 1))
            elif isinstance(item, list):
                found.extend(paths_of(item, prefix + [index], depth + 1))
    unique = []
    for path in found:
        if path not in unique:
            unique.append(path)
    if not unique and isinstance(document, dict) and flatten(document):
        unique.append([])
    return unique[:60]


def empty_arrays(document, prefix=None, depth=0):
    """Record lists that were seen and contain no values."""
    if depth > 8:
        return []
    prefix = list(prefix or [])
    found = []
    if isinstance(document, list):
        if not document:
            found.append(list(prefix))
        for item in document[:20]:
            found.extend(empty_arrays(item, prefix, depth + 1))
        return found
    if isinstance(document, dict):
        for key, value in document.items():
            if not isinstance(key, str) or not key or len(key) > 80 or key.strip() != key:
                continue
            found.extend(empty_arrays(value, prefix + [key], depth + 1))
    return found


def skipped_values(document, parts):
    """Count array values that are not objects. Those rows are not invented."""
    if not parts:
        if isinstance(document, list):
            return sum(not isinstance(item, dict) for item in document)
        return 0
    part = parts[0]
    if isinstance(part, int) and not isinstance(part, bool):
        if isinstance(document, list) and 0 <= part < len(document):
            return skipped_values(document[part], parts[1:])
        return 0
    if isinstance(document, list):
        return sum(
            skipped_values(item[part], parts[1:])
            for item in document
            if isinstance(item, dict) and part in item
        )
    if isinstance(document, dict) and parts[0] in document:
        return skipped_values(document[parts[0]], parts[1:])
    return 0


def encode_key(key):
    if re.fullmatch(r"[^\s.\"'\\\[\]{}]{1,80}", key):
        return key
    return json.dumps(key, ensure_ascii=False)


def encode_path(parts):
    if not parts:
        return "$"
    text = ""
    for part in parts:
        if isinstance(part, int) and not isinstance(part, bool):
            text += f"[{part}]"
        else:
            piece = encode_key(part)
            text = piece if not text else f"{text}.{piece}"
    return text


def valid_part(part):
    if isinstance(part, bool):
        return False
    if isinstance(part, int):
        return 0 <= part <= 20
    return isinstance(part, str) and bool(part) and len(part) <= 80 and part.strip() == part


def parts_of(path):
    if path in {"", "$", "."}:
        return []
    if isinstance(path, list):
        parts = path
    elif isinstance(path, str) and path.startswith("["):
        try:
            parsed = json.loads(path)
        except json.JSONDecodeError:
            parsed = None
        parts = parsed if isinstance(parsed, list) else parse_path_text(path)
    elif isinstance(path, str) and len(path) <= 500:
        parts = parse_path_text(path)
    else:
        raise ValueError("JSON 경로를 확인하세요.")
    if not isinstance(parts, list) or len(parts) > 12 or any(not valid_part(part) for part in parts):
        raise ValueError("JSON 경로를 확인하세요.")
    return list(parts)


def parse_path_text(path):
    if len(path) > 500:
        raise ValueError("JSON 경로를 확인하세요.")
    parts = []
    index = 0
    while index < len(path):
        if path[index] == "[":
            end = path.find("]", index + 1)
            number = path[index + 1:end] if end > index else ""
            if not number.isdigit() or int(number) > 20:
                raise ValueError("JSON 경로를 확인하세요.")
            parts.append(int(number))
            index = end + 1
        elif path[index] == '"':
            try:
                key, end = json.JSONDecoder().raw_decode(path, index)
            except json.JSONDecodeError as exc:
                raise ValueError("JSON 경로를 확인하세요.") from exc
            if not isinstance(key, str):
                raise ValueError("JSON 경로를 확인하세요.")
            parts.append(key)
            index = end
        else:
            stop = index
            while stop < len(path) and path[stop] not in ".[":
                stop += 1
            parts.append(path[index:stop])
            index = stop
        if index >= len(path):
            break
        if path[index] == ".":
            index += 1
            if index >= len(path):
                raise ValueError("JSON 경로를 확인하세요.")
        elif path[index] != "[":
            raise ValueError("JSON 경로를 확인하세요.")
    return parts


def leaf_key(name):
    if isinstance(name, list):
        return name[-1] if name else ""
    if not isinstance(name, str) or ("." not in name and not name.startswith(('"', "["))):
        return name if isinstance(name, str) else ""
    try:
        parts = parts_of(name)
    except ValueError:
        return name.split(".")[-1]
    return parts[-1] if parts else name


def scalars(row):
    found = {}
    if not isinstance(row, dict):
        return found
    for key, value in row.items():
        if isinstance(key, str) and not SECRET_KEY.fullmatch(key) and not isinstance(value, (dict, list)):
            found[key] = "" if value is None else value
    return found


def descend(document, parts, inherited=None):
    """Follow a path. A list inside each record is expanded with that record's values."""
    inherited = dict(inherited or {})
    if not parts:
        if isinstance(document, dict):
            row = dict(document)
            for key, value in inherited.items():
                row.setdefault(key, value)
            return [row]
        if isinstance(document, list):
            rows = []
            for item in document:
                if isinstance(item, dict):
                    row = dict(item)
                    for key, value in inherited.items():
                        row.setdefault(key, value)
                    rows.append(row)
            return rows
        raise ValueError("경로의 값이 목록이 아닙니다.")
    part = parts[0]
    if isinstance(part, int) and not isinstance(part, bool):
        if not isinstance(document, list) or part < 0 or part >= len(document):
            raise KeyError(part)
        return descend(document[part], parts[1:], inherited)
    if isinstance(document, list):
        rows = []
        part = parts[0]
        for item in document:
            if isinstance(item, dict) and part in item:
                parent = dict(inherited)
                parent.update(scalars(item))
                rows.extend(descend(item[part], parts[1:], parent))
        return rows
    if not isinstance(document, dict) or parts[0] not in document:
        raise KeyError(parts[0])
    return descend(document[parts[0]], parts[1:], inherited)


def walk(document, parts):
    return descend(document, parts)


def flatten(row, prefix=""):
    found = {}
    if not isinstance(row, dict):
        return found
    for key, value in row.items():
        if not isinstance(key, str) or SECRET_KEY.fullmatch(key):
            continue
        name = f"{prefix}.{encode_key(key)}" if prefix else encode_key(key)
        if isinstance(value, dict):
            found.update(flatten(value, name))
        elif isinstance(value, list):
            continue
        else:
            found[name] = "" if value is None else value
    return found


def dig(row, column):
    if isinstance(column, list):
        parts = column
    elif isinstance(column, str) and isinstance(row, dict) and column in row and not isinstance(row[column], (dict, list)):
        current = row[column]
        return "" if current is None else current
    else:
        try:
            parts = parts_of(column) if isinstance(column, str) else []
        except ValueError:
            return ""
    current = row
    for part in parts:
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


def dotted_records(records):
    def walk(value, depth=0):
        if depth > 8:
            return False
        if isinstance(value, dict):
            return any((isinstance(key, str) and "." in key) or walk(item, depth + 1) for key, item in value.items())
        if isinstance(value, list):
            return any(walk(item, depth + 1) for item in value[:20])
        return False

    return any(walk(row) for row in records)


def normalize_rows(records, columns):
    """Flatten plain keys with the learned pandas.json_normalize options."""
    if dotted_records(records):
        raw = project_rows(records, columns)
    else:
        import pandas as pd

        frame = pd.json_normalize(list(records), sep=".", errors="ignore", max_level=None)
        for name in columns:
            if name not in frame.columns:
                frame[name] = ""
        chosen = frame.loc[:, list(columns)].astype(object)
        raw = chosen.where(chosen.notna(), "").values.tolist()
    return [[cell(value) for value in row] for row in raw]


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


METHODS = ("get", "post", "put", "delete")
AUTH_NAME = re.compile(r"service[_-]?key|auth|apikey|api[_-]?key|token|secret|password|passwd|cookie|authorization", re.I)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,40}\Z")
DATE_NAME = re.compile(r"start|end|begin|period|bgnde|endde|ymd|date|day|dt", re.I)


def is_openapi(document):
    paths = document.get("paths") if isinstance(document, dict) else None
    if not isinstance(paths, dict):
        return False
    return any(isinstance(item, dict) and any(method in item for method in METHODS) for item in paths.values())


def operation_url(document, path):
    from app.safety import public_https

    servers = document.get("servers")
    if isinstance(servers, list):
        for server in servers:
            raw = server.get("url") if isinstance(server, dict) else ""
            if not isinstance(raw, str):
                continue
            try:
                base = public_https(raw.rstrip("/"))
            except ValueError:
                continue
            return base + (path if path.startswith("/") else "/" + path)
    return "https://example.invalid" + path


def operations(document):
    found = []
    paths = document.get("paths") if isinstance(document, dict) else {}
    for path, item in paths.items():
        if not isinstance(path, str) or not path.startswith("/") or len(path) > 300 or not isinstance(item, dict):
            continue
        for method in METHODS:
            spec = item.get(method)
            if not isinstance(spec, dict):
                continue
            params, skipped = [], []
            for row in spec.get("parameters") or []:
                if not isinstance(row, dict):
                    continue
                name = row.get("name")
                where = row.get("in")
                if not isinstance(name, str) or not NAME.fullmatch(name):
                    continue
                if where in {"header", "cookie"} or SECRET_KEY.fullmatch(name) or AUTH_NAME.search(name):
                    skipped.append(name)
                    continue
                if where in {"query", "path", None} and name not in params:
                    params.append(name)
            found.append({
                "id": f"{method.upper()} {path}",
                "method": method.upper(),
                "path": path,
                "params": params[:30],
                "skipped": skipped[:10],
            })
            if len(found) >= 40:
                return found
    return found


def render_openapi(method, url, params):
    dates = [name for name in params if DATE_NAME.search(name)]
    plain = [name for name in params if name not in dates]
    body = "".join(f"    {name!r}: day,\n" for name in dates) + "".join(f"    {name!r}: '',\n" for name in plain)
    keyword = "params" if method == "GET" else "json"
    source = (
        '"""PyNote OpenAPI 입수. 인증 파라미터와 서버 비밀값은 넣지 않습니다. 실행 전에 주소와 빈 변수를 확인하세요."""\n'
        "import csv\nimport re\nfrom datetime import date\nfrom pathlib import Path\n\n"
        f"METHOD = {method!r}\nURL = {url!r}\n"
        "day = date.today().strftime('%Y%m%d')\n"
        "PARAMS = {\n" + body + "}\n\n"
        + dedent(getsource(safe_cell))
        + "\ndef collect(text):\n"
        "    import json\n"
        "    import pandas as pd\n"
        "    data = json.loads(text)\n"
        "    if isinstance(data, dict):\n"
        "        for value in data.values():\n"
        "            if isinstance(value, list) and value and isinstance(value[0], dict):\n"
        "                return pd.DataFrame(value)\n"
        "        return pd.DataFrame([data])\n"
        "    if isinstance(data, list):\n"
        "        return pd.DataFrame([row for row in data if isinstance(row, dict)])\n"
        "    return pd.DataFrame()\n\n"
        "def main():\n"
        "    import requests\n"
        f"    response = requests.request(METHOD, URL, timeout=(3, 20), {keyword}=PARAMS)\n"
        "    response.raise_for_status()\n"
        "    frame = collect(response.text)\n"
        "    Path('crawled').mkdir(exist_ok=True)\n"
        "    target = Path('crawled') / ('openapi_' + day + '.csv')\n"
        "    with target.open('w', encoding='utf-8-sig', newline='') as out:\n"
        "        writer = csv.writer(out, lineterminator='\\n')\n"
        "        writer.writerow([safe_cell(value) for value in frame.columns])\n"
        "        writer.writerows([safe_cell(value) for value in row] for row in frame.itertuples(index=False, name=None))\n"
        "    print(len(frame))\n\n"
        "if __name__ == '__main__':\n    main()\n"
    )
    compile(source, "openapi_job.py", "exec")
    return source


def build_openapi(document, selector, partial, notes, columns=None):
    found = operations(document)
    if not found:
        raise ValueError("OpenAPI paths에서 GET, POST, PUT, DELETE 작업을 찾지 못했습니다.")
    chosen = next((item for item in found if item["id"] == selector), found[0])
    params = chosen["params"]
    if columns is not None:
        if not isinstance(columns, list) or not columns or any(name not in params for name in columns):
            raise ValueError("요청 변수를 확인하세요. 인증 파라미터는 선택할 수 없습니다.")
        params = columns
    url = operation_url(document, chosen["path"])
    notes = list(notes)
    notes.append("OpenAPI 명세에서 호출 형식만 읽었습니다. 인증 파라미터는 넣지 않습니다.")
    notes.append("응답 CSV의 수식 문자는 저장할 때만 따옴표를 붙입니다. collect의 값은 바꾸지 않습니다.")
    if url.startswith("https://example.invalid"):
        notes.append("서버 주소가 없거나 공개 HTTPS가 아니어서 예시 주소를 넣었습니다.")
    if chosen["skipped"]:
        notes.append("제외한 인증 파라미터 · " + ", ".join(chosen["skipped"]))
    if partial:
        notes.append("잘린 명세도 보이는 작업만 사용합니다. 생성 코드는 전체 응답에 json.loads를 사용합니다.")
    code = render_openapi(chosen["method"], url, params)
    return {
        "selector": chosen["id"],
        "mode": "openapi",
        "kind": "openapi",
        "method": chosen["method"],
        "url": url,
        "params": params,
        "columns": params,
        "rows": [],
        "count": 0,
        "candidates": [item["id"] for item in found],
        "suggestions": [{"name": name, "selector": "", "attribute": "text"} for name in chosen["params"]],
        "fields": [{"name": name, "selector": "", "attribute": "text"} for name in params],
        "notes": notes,
        "partial": partial,
        "code": code,
        "csv": "",
    }


def choose_path(document, selector, found):
    if selector:
        return encode_path(parts_of("" if selector == "$" else selector))
    if not found:
        raise ValueError("객체 배열 경로를 찾지 못했습니다. 경로를 직접 입력하세요.")
    return encode_path(found[0])


def merge_rows(left, right, key):
    key = key.strip()
    if not key or len(key) > 80 or any(char in key for char in "\n\r\"'\\") or SECRET_KEY.fullmatch(leaf_key(key)):
        raise ValueError("맞출 열 이름을 확인하세요.")
    index = {}
    for row in right:
        if not isinstance(row, dict):
            continue
        value = cell(dig(row, key))
        if not value:
            continue
        if value in index:
            raise ValueError("맞출 열에 같은 값이 두 번 있습니다.")
        index[value] = row
    if not index or not any(cell(dig(row, key)) for row in left if isinstance(row, dict)):
        raise ValueError("맞출 열이 양쪽 배열에 없습니다.")
    seen = set()
    rows = []
    for row in left:
        if not isinstance(row, dict):
            continue
        value = cell(dig(row, key))
        if value:
            if value in seen:
                raise ValueError("맞출 열에 같은 값이 두 번 있습니다.")
            seen.add(value)
        match = index.get(value, {})
        merged = dict(row)
        for name, item in match.items():
            if name not in merged and not SECRET_KEY.fullmatch(leaf_key(str(name))):
                merged[name] = item
        rows.append(merged)
    return rows


def render_code(path, columns, join="", on=""):
    joined = ""
    if join and on:
        joined = (
            f"JOIN = {parts_of(join)!r}\nON = {on!r}\n\n"
            + dedent(getsource(leaf_key))
            + "\n"
            + dedent(getsource(merge_rows))
            + "\ndef records_from(data):\n"
            + "    return normalize_rows(merge_rows(descend(data, PATH), descend(data, JOIN), ON), COLUMNS)\n\n"
        )
    elif join:
        joined = (
            f"JOIN = {parts_of(join)!r}\n\n"
            "def joined_rows(data):\n"
            "    rows = normalize_rows(descend(data, PATH), COLUMNS)\n"
            "    rows.extend(normalize_rows(descend(data, JOIN), COLUMNS))\n"
            "    return rows\n\n"
        )
    source = (
        '"""PyNote JSON 파싱. 잘린 표본 복구는 하지 않고 전체 JSON에 json.loads를 사용합니다. 경로는 표본에서 고른 값이며 전체 응답 경로는 이 표본 범위 밖입니다."""\n'
        "import csv\nimport json\nimport re\nfrom pathlib import Path\n\n"
        f"PATH = {parts_of(path)!r}\nCOLUMNS = {columns!r}\n"
        + dedent(getsource(valid_part))
        + "\n"
        + dedent(getsource(parse_path_text))
        + "\n"
        + dedent(getsource(parts_of))
        + "\n"
        + dedent(getsource(dig))
        + "\n"
        + dedent(getsource(cell))
        + "\n"
        + dedent(getsource(project_rows))
        + "\n"
        + f"SECRET_KEY = {SECRET_KEY.pattern!r}\n"
        + "SECRET_KEY = re.compile(SECRET_KEY, re.I)\n"
        + dedent(getsource(scalars))
        + "\n"
        + dedent(getsource(descend))
        + "\n"
        + dedent(getsource(dotted_records))
        + "\n"
        + dedent(getsource(normalize_rows))
        + "\n"
        + dedent(getsource(safe_cell))
        + "\n"
        + (joined or "\ndef records_from(data):\n    return normalize_rows(descend(data, PATH), COLUMNS)\n\n")
        + ("def records_from(data):\n    return joined_rows(data)\n\n" if join and not on else "")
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
        + "    with open('result.csv', 'w', encoding='utf-8-sig', newline='') as out:\n"
        + "        writer = csv.writer(out, lineterminator='\\n')\n"
        + "        writer.writerow([safe_cell(value) for value in df.columns])\n"
        + "        writer.writerows([safe_cell(value) for value in row] for row in df.itertuples(index=False, name=None))\n"
        + "    print(df)\n"
    )
    compile(source, "parse_json.py", "exec")
    return source


def extra_records(document, path, join):
    if not isinstance(join, str) or not join.strip():
        return "", []
    other = "$" if join.strip() in {"", "$"} else encode_path(parts_of(join.strip()))
    if other == path:
        raise ValueError("같은 경로는 이어 붙일 수 없습니다.")
    try:
        rows = descend(document, parts_of("" if other == "$" else other))
    except KeyError as exc:
        raise ValueError("이어 붙일 경로를 찾지 못했습니다.") from exc
    if not columns_of(rows):
        raise ValueError("이어 붙일 배열에서 객체 필드를 찾지 못했습니다.")
    return other, rows


def build(text, selector="", columns=None, join="", on=""):
    document, partial, notes = parse_document(text)
    notes.append("표본은 2MB까지입니다. 생성 코드는 그 제한 없이 전체 문서를 읽습니다.")
    key = on.strip() if isinstance(on, str) else ""
    if is_openapi(document):
        if (isinstance(join, str) and join.strip()) or key:
            raise ValueError("OpenAPI 명세는 배열을 이어 붙이지 않습니다.")
        return build_openapi(document, selector.strip() if isinstance(selector, str) else "", partial, notes, columns)
    found = paths_of(document)
    selector = selector.strip() if isinstance(selector, str) else ""
    empties = []
    for item in empty_arrays(document):
        if item not in found and item not in empties:
            empties.append(item)
    if selector:
        chosen = parts_of("" if selector == "$" else selector)
        target = document
        for part in chosen:
            if isinstance(part, int) and not isinstance(part, bool):
                if not isinstance(target, list) or part < 0 or part >= len(target):
                    raise ValueError("배열 위치가 범위를 벗어났습니다.")
                target = target[part]
                continue
            if not isinstance(target, dict) or part not in target:
                target = None
                break
            target = target[part]
        if isinstance(target, list) and not target:
            raise ValueError("빈 배열이라 열을 확인할 수 없습니다. 열 이름을 추측하지 않습니다.")
        path = choose_path(document, selector, found)
    elif not found and empties and isinstance(document, dict) and flatten(document):
        path = "$"
    elif not found and empties:
        raise ValueError("빈 배열이라 열을 확인할 수 없습니다. 열 이름을 추측하지 않습니다.")
    else:
        path = choose_path(document, "", found)
    if empties:
        names = ", ".join(encode_path(item) for item in empties)
        notes.append(f"빈 배열 {names}의 열은 추측하지 않습니다.")
    parts = parts_of(path)
    if skipped_values(document, parts):
        notes.append("객체가 아닌 값은 빼 두었습니다. 행 수는 확인된 객체만입니다.")
    if any(isinstance(part, int) for part in parts):
        notes.append("배열 위치를 경로에 넣었습니다. 다른 위치는 후보에서 고르세요.")
    if any(isinstance(part, str) and "." in part for part in parts):
        notes.append("키 이름에 점이 있어 경로는 키 목록으로 저장합니다.")
    records = descend(document, parts)
    other, extra = extra_records(document, path, join)
    if key and not other:
        raise ValueError("맞출 열을 쓰려면 이어 붙일 경로를 고르세요.")
    if key:
        records = merge_rows(records, extra, key)
        extra = []
        notes.append(f"{key} 값이 같은 행을 맞춥니다. 오른쪽에 없는 왼쪽 행은 빈 칸으로 남고, 중복 값은 거절합니다.")
    if isinstance(document, list) and parts:
        notes.append("중첩 목록은 같은 행의 상위 값과 함께 펼칩니다. 상위 인증 필드는 넣지 않습니다.")
    if not dotted_records(records) and not dotted_records(extra):
        notes.append("중첩 객체는 pandas.json_normalize(sep='.', errors='ignore', max_level=None)로 펼칩니다.")
    available = columns_of(records)
    for name in columns_of(extra):
        if name not in available:
            available.append(name)
    if not available:
        raise ValueError("배열 안에서 객체 필드를 찾지 못했습니다.")
    supplied = isinstance(columns, list)
    if columns is None:
        columns = [name for name in available if not SECRET_KEY.fullmatch(leaf_key(name))]
    elif not columns or any(name not in available or SECRET_KEY.fullmatch(leaf_key(name)) for name in columns):
        raise ValueError("결과 컬럼을 확인하세요. 인증 필드는 자동으로 넣지 않습니다.")
    if extra:
        notes.append(f"{path or '$'} {len(records)}행과 {other} {len(extra)}행을 이어 붙입니다. 한쪽에만 있는 값은 빈 칸입니다.")
    if len(set(columns)) != len(columns):
        raise ValueError("컬럼명이 중복됩니다.")
    if supplied:
        notes.append("고른 열만, 요청한 순서로 남겼습니다.")
    raw_rows = normalize_rows(records, columns) + normalize_rows(extra, columns)
    if len(raw_rows) * len(columns) > MAX_CELLS:
        raise ValueError("표본 추출 결과가 너무 큽니다. 배열 경로를 좁혀 주세요.")
    rows = raw_rows
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow([safe_cell(value) for value in columns])
    writer.writerows([safe_cell(value) for value in row] for row in rows)
    if len(stream.getvalue().encode("utf-8")) > 4_000_000:
        raise ValueError("CSV 결과가 4MB를 초과합니다.")
    if any(safe_cell(value) != str(value) for value in columns) or any(
        safe_cell(value) != str(value) for row in rows for value in row
    ):
        notes.append("수식으로 읽힐 수 있는 글자는 CSV에만 따옴표를 붙입니다. 미리보기와 생성 데이터의 값은 바꾸지 않습니다.")
    if len(rows) > 200:
        notes.append("미리보기는 200행까지입니다. CSV와 생성 코드는 전체 행을 유지합니다.")
    notes.append("행 수는 이 표본의 완전한 레코드 수입니다. 전체 응답 건수와 전체 경로는 이 표본 범위 밖입니다.")
    suggestions = [{"name": name, "selector": "", "attribute": "text", "secret": bool(SECRET_KEY.fullmatch(leaf_key(name)))} for name in available]
    return {
        "selector": path,
        "mode": "json",
        "kind": "json",
        "columns": list(columns),
        "rows": rows[:200],
        "data_rows": rows,
        "count": len(rows),
        "candidates": [encode_path(item) for item in found] + [encode_path(item) for item in empties],
        "suggestions": suggestions,
        "fields": [{"name": name, "selector": "", "attribute": "text"} for name in columns],
        "notes": notes,
        "partial": partial,
        "join": other,
        "on": key,
        "code": render_code(path, list(columns), other, key),
        "csv": stream.getvalue(),
    }
