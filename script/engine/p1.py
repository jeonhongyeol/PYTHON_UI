"""P1 modules. Each function behaves differently. None of them open a network connection."""
import csv
import hashlib
import json
import re
import shlex
import zipfile
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, urlencode, urlunsplit

SECRET_HEADERS = {"authorization", "cookie", "proxy-authorization", "x-api-key"}
SECRET_QUERY = {"token", "password", "secret", "api_key", "apikey", "access_token"}


def curl(command):
    if not isinstance(command, str) or re.search(r"\$\(|`|<\(", command):
        raise ValueError("명령 치환이 있는 cURL은 실행하지 않고 거절합니다.")
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError as exc:
        raise ValueError("cURL 따옴표를 확인하세요.") from exc
    if not tokens or tokens[0] != "curl":
        raise ValueError("curl로 시작하는 명령만 분석합니다.")
    method, url, headers, data = "GET", "", [], None
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in {"-X", "--request"}:
            method = _take(tokens, index)
            index += 2
        elif token in {"-H", "--header"}:
            headers.append(_take(tokens, index))
            index += 2
        elif token in {"-d", "--data", "--data-raw"}:
            data = _take(tokens, index)
            index += 2
        elif token.startswith("-"):
            raise ValueError("지원하지 않는 cURL 옵션입니다.")
        elif url:
            raise ValueError("URL은 하나만 지정하세요.")
        else:
            url = token
            index += 1
    if not url.startswith("https://"):
        raise ValueError("HTTPS 주소만 분석합니다.")
    return {"method": method.upper(), "url": url, "headers": headers, "data": data}


def _take(tokens, index):
    if index + 1 >= len(tokens):
        raise ValueError("cURL 옵션 값이 없습니다.")
    return tokens[index + 1]


def redact(request):
    if not isinstance(request, dict) or "url" not in request:
        raise ValueError("요청 객체가 필요합니다.")
    parts = urlsplit(request["url"])
    query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        query.append((key, "***" if key.casefold() in SECRET_QUERY else value))
    headers = []
    for header in request.get("headers") or []:
        if not isinstance(header, str) or ":" not in header:
            raise ValueError("헤더 형식을 확인하세요.")
        name, value = header.split(":", 1)
        if name.strip().casefold() in SECRET_HEADERS:
            value = " ***"
        headers.append(name + ":" + value)
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
    return {**request, "url": url, "headers": headers}


def timeout(connect, read):
    values = []
    for item in (connect, read):
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not 0 < item <= 120:
            raise ValueError("연결과 읽기 시간은 각각 0 초과 120초 이하여야 합니다.")
        values.append(item)
    return values[0], values[1]


def get(url, params=None, timeout_pair=(3, 20)):
    if not isinstance(url, str) or not url.startswith("https://") or urlsplit(url).username:
        raise ValueError("인증정보가 없는 HTTPS 주소만 허용합니다.")
    connect, read = timeout(*timeout_pair)
    query = []
    for key, value in (params or {}).items():
        if not isinstance(key, str):
            raise ValueError("쿼리 이름은 문자열이어야 합니다.")
        query.append((key, value))
    parts = urlsplit(url)
    merged = parse_qsl(parts.query, keep_blank_values=True) + [(key, "" if value is None else str(value)) for key, value in query]
    target = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(merged), ""))
    return {"method": "GET", "url": target, "headers": [], "timeout": (connect, read)}


def status(code):
    if isinstance(code, bool) or not isinstance(code, int) or not 100 <= code <= 599:
        raise ValueError("HTTP 상태 코드가 아닙니다.")
    if code >= 500:
        raise RuntimeError("서버 오류")
    if code >= 400:
        raise RuntimeError("클라이언트 오류")
    return code


def retry(operation, method="GET", attempts=3):
    if not callable(operation) or isinstance(attempts, bool) or not isinstance(attempts, int) or not 1 <= attempts <= 3:
        raise ValueError("재시도는 멱등 요청에서 1~3회만 허용합니다.")
    if method.upper() != "GET":
        return operation()
    last = None
    for _ in range(attempts):
        try:
            return operation()
        except (TimeoutError, ConnectionError) as exc:
            last = exc
    raise last


def schema(document):
    sample = document[0] if isinstance(document, list) else document
    if isinstance(document, list) and not document:
        raise ValueError("빈 목록에는 표본이 없습니다.")
    if not isinstance(sample, dict) or not sample:
        raise ValueError("객체 표본이 필요합니다.")
    return {key: type(value).__name__ for key, value in sample.items()}


def arrays(document, prefix="", depth=0):
    if depth > 8:
        raise ValueError("JSON 깊이 제한을 넘었습니다.")
    found = []
    if isinstance(document, dict):
        for key, value in document.items():
            if not isinstance(key, str):
                raise ValueError("객체 키는 문자열이어야 합니다.")
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, list) and any(isinstance(item, dict) for item in value):
                found.append(path)
            found.extend(arrays(value, path, depth + 1) if isinstance(value, (dict, list)) else [])
    elif isinstance(document, list):
        for item in document:
            found.extend(arrays(item, prefix, depth + 1))
    elif document is not None and not isinstance(document, (str, int, float, bool)):
        raise ValueError("JSON 값만 분석합니다.")
    return found


def extract(document, dotted):
    if not isinstance(dotted, str) or not dotted or dotted.startswith(".") or ".." in dotted:
        raise ValueError("경로를 확인하세요.")
    current = document
    for part in dotted.split("."):
        if not isinstance(current, dict) or part not in current:
            raise KeyError(part)
        current = current[part]
    if not isinstance(current, list):
        raise ValueError("경로의 값이 목록이 아닙니다.")
    return current


def normalize(records):
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        raise ValueError("객체 목록만 표로 바꿉니다.")
    if not records:
        return []
    columns = list(dict.fromkeys(key for item in records for key in item))
    return [{key: item.get(key) for key in columns} for item in records]


def _rows(records):
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        raise ValueError("표 형식의 행이 필요합니다.")
    return records


def price(records, column):
    rows = _rows(records)
    if not isinstance(column, str) or not column:
        raise ValueError("가격 열 이름이 필요합니다.")
    output = []
    for item in rows:
        if column not in item:
            raise KeyError(column)
        output.append({**item, column: _amount(item[column])})
    return output


def _amount(value):
    if isinstance(value, bool):
        raise ValueError("가격이 아닙니다.")
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else float(value)
    text = str(value).strip().replace(",", "").replace("원", "").replace("₩", "").strip()
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        raise ValueError("가격 형식을 확인하세요.")
    number = float(text)
    return int(number) if number.is_integer() else number


def bounds(records, column, minimum=None, maximum=None, inclusive=True):
    rows = _rows(records)
    if isinstance(inclusive, bool) is False:
        raise ValueError("포함 여부는 참 또는 거짓이어야 합니다.")
    output = []
    for item in rows:
        if column not in item or isinstance(item[column], bool) or not isinstance(item[column], (int, float)):
            raise KeyError(column)
        value = item[column]
        if minimum is not None and (value < minimum or (value == minimum and not inclusive)):
            continue
        if maximum is not None and (value > maximum or (value == maximum and not inclusive)):
            continue
        output.append(item)
    return output


def unique(records, subset, keep="first"):
    rows = _rows(records)
    if not isinstance(subset, list) or not subset or keep not in {"first", "last"}:
        raise ValueError("중복 기준 열과 first 또는 last가 필요합니다.")
    chosen = {}
    for index, item in enumerate(rows):
        key = tuple(item[column] for column in subset)
        if keep == "first" and key in chosen:
            continue
        chosen[key] = (index, item)
    return [item for _, item in sorted(chosen.values(), key=lambda pair: pair[0])]


def sort_rows(records, by, ascending=True):
    rows = _rows(records)
    if isinstance(by, str):
        by = [by]
    if isinstance(ascending, bool):
        ascending = [ascending] * len(by)
    if not isinstance(by, list) or not by or len(ascending) != len(by):
        raise ValueError("정렬 열과 방향을 확인하세요.")
    result = list(rows)
    for column, forward in zip(reversed(by), reversed(ascending)):
        result.sort(key=lambda item: item[column], reverse=not forward)
    return result


def write_xlsx(records, file):
    rows = normalize(records)
    if not rows:
        raise ValueError("저장할 행이 없습니다.")
    columns = list(rows[0])
    path = Path(file)
    if path.suffix.casefold() != ".xlsx" or path.name != path.name.strip() or ".." in path.parts:
        raise ValueError("xlsx 파일명만 허용합니다.")
    sheet = _sheet(columns, rows)
    payload = BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", CONTENT_TYPES)
        book.writestr("_rels/.rels", ROOT_RELS)
        book.writestr("xl/workbook.xml", WORKBOOK)
        book.writestr("xl/_rels/workbook.xml.rels", WORKBOOK_RELS)
        book.writestr("xl/worksheets/sheet1.xml", sheet)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload.getvalue())
    return str(path)


def _cell(value):
    text = "" if value is None else str(value)
    if text[:1] in "=+-@":
        text = "'" + text
    escaped = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    return f"<c t=\"inlineStr\"><is><t>{escaped}</t></is></c>"


def _sheet(columns, rows):
    body = ["<row>" + "".join(_cell(column) for column in columns) + "</row>"]
    for item in rows:
        body.append("<row>" + "".join(_cell(item[column]) for column in columns) + "</row>")
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
            "<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">"
            f"<sheetData>{''.join(body)}</sheetData></worksheet>")


CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""
ROOT_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
WORKBOOK = """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>"""
WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""


def page(state):
    if not isinstance(state, dict) or isinstance(state.get("page"), bool) or not isinstance(state.get("page"), int) or state["page"] < 1:
        raise ValueError("페이지 번호는 1 이상의 정수여야 합니다.")
    if state["page"] >= 100:
        raise ValueError("페이지 상한 100을 넘었습니다.")
    return {**state, "page": state["page"] + 1}


def empty(records):
    if records is None or not isinstance(records, list):
        raise ValueError("빈 목록과 잘못된 응답을 구분할 수 없습니다.")
    return len(records) == 0


def repeat(state, payload):
    if not isinstance(state, dict):
        raise ValueError("페이지 상태가 필요합니다.")
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    seen = list(state.get("seen") or [])
    stopped = digest in seen
    if not stopped:
        seen.append(digest)
    return {**state, "seen": seen, "stop": stopped}


def limit(state, maximum=100):
    if not isinstance(state, dict) or isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 100:
        raise ValueError("요청 상한은 1~100이어야 합니다.")
    count = state.get("count", 0)
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("요청 횟수가 잘못되었습니다.")
    return {**state, "stop": count >= maximum}


def write_bom(records, file):
    rows = normalize(records)
    if not rows:
        raise ValueError("저장할 행이 없습니다.")
    path = Path(file)
    if path.suffix.casefold() != ".csv" or ".." in path.parts:
        raise ValueError("csv 파일명만 허용합니다.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return str(path)


P1 = {
    "REQ-01": curl, "REQ-05": redact, "REQ-10": timeout, "REQ-11": get,
    "REQ-14": status, "REQ-15": retry, "JSN-02": schema, "JSN-03": arrays,
    "JSN-04": extract, "JSN-14": normalize, "DF-09": price, "DF-10": bounds,
    "DF-17": unique, "DF-19": sort_rows, "XLS-08": write_xlsx, "PAG-01": page,
    "PAG-10": empty, "PAG-11": repeat, "PAG-13": limit, "FS-05": write_bom,
}
