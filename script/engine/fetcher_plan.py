"""Offline fetcher plans. No network, no model, no secret values in the result."""
import ast
import base64
import csv
import io
import json
import re
import shlex
import zipfile
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from xml.etree import ElementTree

from app.safety import contains_secret

MAX_TEXT = 400_000
MAX_FILE = 2_000_000
MAX_LOOPS = 6
MAX_VALUES = 80
MAX_CALLS = 500
PREVIEW_ROWS = 20
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
KEEP_HEADERS = {"accept", "content-type", "origin", "referer", "user-agent", "x-requested-with"}
SECRET_HEADERS = {"authorization", "cookie", "x-api-key", "api-key", "x-auth-token", "proxy-authorization"}
PLACEHOLDER = {"", "선택", "선택하세요", "select", "all"}
JOB = re.compile(r"[A-Za-z가-힣_][A-Za-z0-9가-힣_]{0,40}\Z")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,40}\Z")
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
CELL_TAG = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def plan(body):
    if not isinstance(body, dict):
        raise ValueError("요청 형식을 확인하세요.")
    if body.get("phase") == "finlife":
        from engine.finlife import generate
        return generate(body)
    if body.get("phase") in {"open", "query", "screen", "valid"}:
        from engine.fetcher_screen import screen
        return screen(body)
    if body.get("phase") == "generate":
        return _generate(body)
    return _analyze(body)


def _text(value, label):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{label} 형식을 확인하세요.")
    if len(value) > MAX_TEXT:
        raise ValueError(f"{label}이 너무 깁니다.")
    return value


def _analyze(body):
    request = _text(body.get("request"), "요청")
    sample = _text(body.get("sample"), "표본")
    selector = body.get("selector") if isinstance(body.get("selector"), str) else ""
    if len(selector) > 500:
        raise ValueError("CSS 선택자를 확인하세요.")
    blob, blob_name = _file(body)
    if not request.strip() and not sample.strip() and blob is None:
        raise ValueError("cURL, HTML, JSON, XML, CSV 중 하나를 붙여넣으세요.")
    parsed = _request(request) if _looks_like_request(request) else None
    sample_kind, sample_text = _sample_kind(sample, blob, blob_name)
    selects = _selects(sample if _is_html(sample) else request if _is_html(request) and parsed is None else "")
    if parsed is None and _is_html(request):
        selects = _selects(request) or selects
    kind = _kind(parsed, sample_kind, request, sample)
    preview_text = sample_text if isinstance(sample_text, (str, bytes)) and sample_text else ""
    if not preview_text and parsed is None:
        preview_text = request
    if isinstance(preview_text, str):
        from engine.fetcher_screen import _firewall_block
        if _firewall_block(preview_text):
            raise ValueError("웹 방화벽 차단 안내는 입수할 수 없습니다. 정상 공시 파일을 선택하세요.")
    preview = _preview(kind, parsed, sample_kind or (kind if parsed is None else ""), preview_text, selector)
    if kind == "html" and not selects:
        selects = _selects(request if _is_html(request) else sample)
    loops = _match_loops(selects, parsed["params"] if parsed else [])
    notes = []
    if preview.get("columns"):
        notes.append(f"{len(preview['columns'])}열을 찾았습니다. 미리보기는 {min(preview.get('count') or 0, PREVIEW_ROWS)}행까지입니다.")
    if parsed and parsed["secrets"]:
        notes.append("인증 헤더는 환경변수로만 남기고 값은 저장하지 않습니다.")
    if loops:
        notes.append("select의 id 또는 name이 요청 파라미터와 같으면 그 값으로 반복 호출합니다.")
    if kind != "html" and not sample.strip() and blob is None and parsed:
        notes.append("응답 표본이 없으면 JSON 목록을 CSV로 저장하는 코드를 만듭니다.")
    notes.append("여러 번 호출한 결과는 마지막에 CSV 하나로 합칩니다.")
    safe_params = [_public_param(item) for item in (parsed["params"] if parsed else [])]
    return {
        "kind": kind,
        "method": parsed["method"] if parsed else "GET",
        "url": parsed["url"] if parsed else "",
        "params": safe_params,
        "headers": parsed["headers"] if parsed else [],
        "body_kind": parsed["body_kind"] if parsed else "",
        "secrets": parsed["secrets"] if parsed else [],
        "selects": selects,
        "loops": loops,
        "tables": preview.get("tables") or [],
        "selector": preview.get("selector") or "",
        "record_path": preview.get("record_path") or [],
        "columns": preview.get("columns") or [],
        "rows": (preview.get("rows") or [])[:PREVIEW_ROWS],
        "count": preview.get("count") or 0,
        "response_kind": preview.get("response_kind") or sample_kind or ("json" if parsed else kind),
        "output": "csv",
        "request_view": parsed["view"] if parsed else request.strip()[:2000],
        "notes": notes,
        "calls": _call_count(loops),
    }


def _generate(body):
    kind = body.get("kind")
    if kind not in {"api", "html", "json", "xml", "csv", "xlsx"}:
        raise ValueError("입수 방식을 확인하세요.")
    job = str(body.get("job") or "sample")
    if not JOB.fullmatch(job):
        raise ValueError("작업명은 문자로 시작하고 40자 이내로 입력하세요.")
    filename = f"{job}.csv"
    loops = _clean_loops(body.get("loops"))
    params = _clean_params(body.get("params"))
    loop_names = {item["name"] for item in loops}
    params = [item for item in params if item["name"] not in loop_names]
    headers = _clean_headers(body.get("headers"))
    secrets = _clean_secrets(body.get("secrets"))
    columns = _clean_columns(body.get("columns"))
    url = _clean_url(body.get("url") or "")
    method = str(body.get("method") or "GET").upper()
    if method not in METHODS:
        raise ValueError("HTTP 메서드를 확인하세요.")
    if kind in {"api", "html"} and kind == "api" and not url:
        raise ValueError("API 주소가 없습니다.")
    if kind == "html" and not url and not str(body.get("selector") or "").strip():
        raise ValueError("표를 선택하세요.")
    selector = str(body.get("selector") or "").strip()
    if len(selector) > 500:
        raise ValueError("CSS 선택자를 확인하세요.")
    record_path = body.get("record_path") if isinstance(body.get("record_path"), list) else []
    if any(not isinstance(part, str) or not part or len(part) > 80 for part in record_path):
        raise ValueError("JSON 경로를 확인하세요.")
    response_kind = body.get("response_kind") if body.get("response_kind") in {"json", "html", "xml", "csv", "xlsx"} else "json"
    if _call_count(loops) > MAX_CALLS:
        raise ValueError("반복 조합이 500건을 넘습니다. 값을 줄이세요.")
    source = _source(kind, method, url, params, loops, headers, secrets, selector, columns, record_path, filename, response_kind, body.get("body_kind"))
    if "***MASKED***" in source:
        raise ValueError("생성 코드에 인증값이 남아 있어 저장하지 않습니다.")
    ast.parse(source)
    return {
        "code": source,
        "filename": "fetcher.py",
        "csv_name": filename,
        "calls": _call_count(loops),
        "lint": "통과",
        "secrets": len(secrets),
        "output": "csv",
    }


def _looks_like_request(text):
    head = text.lstrip()[:12].lower()
    return head.startswith(("curl ", "curl\n", "curl\r", "http://", "https://", "fetch(", "get ", "post ", "put ", "patch "))


def _request(text):
    stripped = text.lstrip()
    if stripped.lower().startswith("curl"):
        parsed = _parse_curl(stripped)
    elif stripped.lower().startswith("fetch("):
        parsed = _parse_fetch(stripped)
    elif re.match(r"(GET|POST|PUT|PATCH|DELETE)\s+\S+", stripped, re.I):
        parsed = _parse_raw(stripped)
    else:
        parsed = _parse_url(stripped.split()[0])
    parsed["view"] = _view(parsed)
    return parsed


def _parse_url(url, method="GET", headers=None, body=""):
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("http 또는 https 주소를 붙여넣으세요.")
    host = parts.hostname.rstrip(".").lower()
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".localhost") or parts.username or parts.password:
        raise ValueError("로컬 주소와 인증정보가 섞인 주소는 사용할 수 없습니다.")
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)]
    clean = urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))
    from engine.fetcher_screen import _page_url
    _page_url(clean)
    params = [{"name": key, "value": value, "where": "query"} for key, value in query if not _secret_param(key, value)]
    dropped = [key for key, value in query if _secret_param(key, value)]
    header_rows, secrets = _split_headers(headers or [])
    body_params, body_kind = _body_params(body, header_rows)
    return {
        "method": method,
        "url": clean,
        "params": params + body_params,
        "headers": header_rows,
        "secrets": secrets,
        "dropped": dropped,
        "body_kind": body_kind,
    }


def _parse_curl(text):
    normalized = text.replace("\\\r\n", " ").replace("\\\n", " ")
    normalized = re.sub(r"\^\s*\r?\n", " ", normalized)
    try:
        tokens = shlex.split(normalized, posix=True)
    except ValueError as exc:
        raise ValueError("cURL 따옴표를 확인하세요.") from exc
    if not tokens or tokens[0].lower() not in {"curl", "curl.exe"}:
        raise ValueError("cURL 형식을 확인하세요.")
    method, url, headers, body, force_get = "", "", [], [], False
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in {"-X", "--request"} and index + 1 < len(tokens):
            method = tokens[index + 1].upper()
            index += 2
            continue
        if token in {"-H", "--header"} and index + 1 < len(tokens):
            name, _, value = tokens[index + 1].partition(":")
            headers.append((name.strip(), value.strip()))
            index += 2
            continue
        if token in {"-d", "--data", "--data-raw", "--data-binary", "--data-urlencode"} and index + 1 < len(tokens):
            body = tokens[index + 1]
            index += 2
            continue
        if token in {"-G", "--get"}:
            force_get = True
            index += 1
            continue
        if token in {"--url"} and index + 1 < len(tokens):
            url = tokens[index + 1]
            index += 2
            continue
        if token.startswith("http://") or token.startswith("https://"):
            url = token
        index += 1
    if not url:
        raise ValueError("cURL에서 주소를 찾지 못했습니다.")
    if not method:
        method = "GET" if force_get or not body else "POST"
    if force_get and body and not any(item[0].lower() == "content-type" for item in headers):
        url = url + ("&" if urlsplit(url).query else "?") + body.lstrip("?")
        body = ""
    return _parse_url(url, method, headers, body)


def _parse_fetch(text):
    found = re.search(r"""fetch\(\s*(['"])(https?://.+?)\1""", text, re.S)
    if not found:
        raise ValueError("fetch 주소 형식을 확인하세요.")
    method = re.search(r"""['"]method['"]\s*:\s*['"]([A-Za-z]+)['"]""", text)
    header_block = re.search(r"""['"]headers['"]\s*:\s*\{(.*?)\}""", text, re.S)
    headers = []
    if header_block:
        headers = [(name, value) for name, value in re.findall(r"""['"]([A-Za-z0-9-]+)['"]\s*:\s*['"]([^'"]*)['"]""", header_block.group(1))]
    body = re.search(r"""['"]body['"]\s*:\s*(['"])(.*?)\1""", text, re.S)
    return _parse_url(found.group(2), method.group(1).upper() if method else "GET", headers, body.group(2) if body else "")


def _parse_raw(text):
    line, _, rest = text.partition("\n")
    found = re.match(r"(GET|POST|PUT|PATCH|DELETE)\s+(\S+)", line.strip(), re.I)
    if not found:
        raise ValueError("요청 첫 줄을 확인하세요.")
    header_text, _, body = rest.partition("\n\n")
    headers, host = [], ""
    for item in header_text.splitlines():
        name, sep, value = item.partition(":")
        if not sep:
            continue
        if name.strip().lower() == "host":
            host = value.strip()
        else:
            headers.append((name.strip(), value.strip()))
    target = found.group(2)
    if target.startswith("http://") or target.startswith("https://"):
        url = target
    else:
        if not host:
            raise ValueError("Host 헤더가 없습니다.")
        url = f"https://{host}{target if target.startswith('/') else '/' + target}"
    return _parse_url(url, found.group(1).upper(), headers, body.strip())


def _split_headers(headers):
    kept, secrets = [], []
    for name, value in headers:
        key = name.strip()
        folded = key.lower()
        if not key or len(key) > 60:
            continue
        if folded in SECRET_HEADERS or contains_secret(key):
            secrets.append({"header": key, "env": _env_name(key)})
            continue
        if folded not in KEEP_HEADERS or contains_secret(value):
            continue
        kept.append({"name": key, "value": value[:300]})
    return kept, secrets


def _body_params(body, headers):
    if not body:
        return [], ""
    content = next((item["value"] for item in headers if item["name"].lower() == "content-type"), "")
    if body[:1] in "{[" or "json" in content.lower():
        try:
            document = json.loads(body)
        except json.JSONDecodeError:
            return [], ""
        if not isinstance(document, dict):
            return [], "json"
        params = []
        for key, value in list(document.items())[:30]:
            if isinstance(key, str) and NAME.fullmatch(key) and isinstance(value, (str, int, float)) and not isinstance(value, bool):
                if _secret_param(key, str(value)):
                    continue
                params.append({"name": key, "value": str(value)[:200], "where": "body"})
        return params, "json"
    params = []
    for key, value in parse_qsl(body, keep_blank_values=True)[:30]:
        if NAME.fullmatch(key) and not _secret_param(key, value):
            params.append({"name": key, "value": value[:200], "where": "body"})
    return params, "form"


def _secret_param(key, value):
    return contains_secret(key) or contains_secret(value) or value == "***MASKED***"


def _public_param(item):
    return {"name": item["name"], "value": item["value"], "where": item["where"]}


def _env_name(header):
    slug = re.sub(r"[^A-Za-z0-9]", "_", header).upper().strip("_")
    return f"API_{slug}"[:60]


def _view(parsed):
    lines = [f"curl {parsed['url']!r}"]
    if parsed["method"] != "GET":
        lines.append(f"-X {parsed['method']}")
    for item in parsed["headers"]:
        lines.append(f"-H {item['name'] + ': ' + item['value']!r}")
    for item in parsed["secrets"]:
        lines.append(f"-H {item['header'] + ': ***MASKED***'!r}")
    return " \\\n  ".join(lines)


def _is_html(text):
    sample = text.lstrip().lower()
    return sample.startswith("<!doctype html") or sample.startswith("<html") or "<table" in sample or "<select" in sample


def _sample_kind(sample, blob, name):
    if blob is not None:
        kind = _blob_kind(blob, name)
        if kind == "xlsx":
            return "xlsx", blob
        text = blob.decode("utf-8-sig", errors="replace")
        return kind, text
    text = sample.strip()
    if not text:
        return "", ""
    if text[0] in "{[":
        return "json", text
    if text.startswith("<?xml") or (text.startswith("<") and "<html" not in text[:200].lower() and "<table" not in text[:500].lower() and "<select" not in text[:500].lower()):
        return "xml", text
    if _is_html(text):
        if "<table" not in text.lower():
            return "", text
        return "html", text
    return "csv", text


def _blob_kind(blob, name):
    lower = (name or "").lower()
    if lower.endswith((".xlsx", ".xlsm")) or blob[:2] == b"PK":
        return "xlsx"
    if lower.endswith((".html", ".htm")):
        return "html"
    if lower.endswith(".json"):
        return "json"
    if lower.endswith(".xml"):
        return "xml"
    return "csv"


def _file(body):
    raw = body.get("file_b64")
    if not raw:
        return None, ""
    if not isinstance(raw, str) or len(raw) > MAX_FILE * 2:
        raise ValueError("파일 크기는 2MB까지입니다.")
    try:
        blob = base64.b64decode(raw, validate=True)
    except ValueError as exc:
        raise ValueError("파일을 읽지 못했습니다.") from exc
    if len(blob) > MAX_FILE:
        raise ValueError("파일 크기는 2MB까지입니다.")
    name = body.get("file_name") if isinstance(body.get("file_name"), str) else ""
    return blob, name[:120]


def _document_kind(text):
    stripped = text.strip()
    if not stripped:
        return ""
    if stripped[0] in "{[":
        return "json"
    if stripped.startswith("<?xml") or (stripped.startswith("<") and not _is_html(stripped)):
        return "xml"
    if _is_html(stripped):
        return "html"
    return "csv"


def _kind(parsed, sample_kind, request, sample):
    if parsed:
        return "api"
    if sample_kind in {"json", "xml", "csv", "xlsx", "html"} and not _is_html(request):
        return sample_kind
    if _is_html(request) or sample_kind == "html":
        return "html"
    return _document_kind(request) or sample_kind or "html"


def _html_source(request, sample):
    if _is_html(sample):
        return sample
    if _is_html(request):
        return request
    return sample or request


def _selects(html):
    if not html or not _is_html(html):
        return []
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    found = []
    for select in soup.find_all("select"):
        key = select.get("id") or select.get("name") or ""
        if not isinstance(key, str) or not NAME.fullmatch(key) or contains_secret(key):
            continue
        options = []
        seen = set()
        for option in select.find_all("option"):
            value = option.get("value")
            label = option.get_text(" ", strip=True)
            if value is None:
                value = label
            value = str(value).strip()
            label = str(label).strip()
            if not value or value in seen or label.casefold() in PLACEHOLDER and not value:
                continue
            if label.casefold() in PLACEHOLDER and value.casefold() in PLACEHOLDER:
                continue
            if len(value) > 200 or contains_secret(value) or contains_secret(label):
                continue
            seen.add(value)
            options.append({"value": value, "label": label or value})
            if len(options) >= MAX_VALUES:
                break
        if options:
            found.append({"name": key, "id": select.get("id") or "", "label": select.get("name") or key, "options": options})
        if len(found) >= MAX_LOOPS:
            break
    return found


def _match_loops(selects, params):
    names = {item["name"]: item for item in params}
    folded = {item["name"].casefold(): item for item in params}
    loops = []
    for select in selects:
        param = names.get(select["name"]) or folded.get(select["name"].casefold())
        if param is None and select.get("id"):
            param = names.get(select["id"]) or folded.get(select["id"].casefold())
        if param is None:
            continue
        loops.append({
            "name": param["name"],
            "where": param["where"],
            "source": "select",
            "values": [item["value"] for item in select["options"]],
            "labels": [item["label"] for item in select["options"]],
        })
    return loops


def _preview(kind, parsed, sample_kind, sample, selector):
    response_kind = sample_kind or ("json" if parsed else kind)
    if response_kind == "html" or kind == "html":
        return _preview_html(sample if isinstance(sample, str) else "", selector, "html" if kind == "html" else "html")
    if response_kind == "json" and isinstance(sample, str) and sample.lstrip()[:1] in "{[":
        return _preview_json(sample)
    if response_kind == "xml" and isinstance(sample, str) and sample.lstrip().startswith("<"):
        return _preview_xml(sample)
    if response_kind == "csv" and isinstance(sample, str) and sample.strip() and not sample.lstrip().startswith("<"):
        return _preview_csv(sample)
    if response_kind == "xlsx" and isinstance(sample, bytes):
        return _preview_xlsx(sample)
    return {"columns": [], "rows": [], "count": 0, "tables": [], "selector": "", "record_path": [], "response_kind": response_kind or "json", "notes": []}


def _preview_html(html, selector, response_kind):
    if not html.strip():
        return {"columns": [], "rows": [], "count": 0, "tables": [], "selector": selector, "record_path": [], "response_kind": response_kind, "notes": []}
    from engine.nocode_html import build

    try:
        result = build(html, selector, "table" if selector else "auto")
    except ValueError as exc:
        return {"columns": [], "rows": [], "count": 0, "tables": [], "selector": "", "record_path": [], "response_kind": response_kind, "notes": [str(exc)]}
    tables = [item for item in result.get("candidate_info") or [] if item.get("kind") == "table"]
    return {
        "columns": result["columns"],
        "rows": result["rows"][:PREVIEW_ROWS],
        "count": result["count"],
        "tables": tables[:12],
        "selector": result["selector"],
        "record_path": [],
        "response_kind": "html",
        "notes": result["notes"],
    }


def _preview_json(text):
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("JSON 형식을 확인하세요.") from exc
    path, records = _json_records(document)
    columns, rows = _object_rows(records)
    return {"columns": columns, "rows": rows[:PREVIEW_ROWS], "count": len(rows), "tables": [], "selector": "", "record_path": path, "response_kind": "json", "notes": []}


def _json_records(document):
    best = ([], document if isinstance(document, list) else [])

    def walk(node, path):
        nonlocal best
        if isinstance(node, list) and node and all(isinstance(item, dict) for item in node[:30]):
            if len(node) >= len(best[1]):
                best = (path, node)
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and not contains_secret(key):
                    walk(value, path + [key])
        elif isinstance(node, list):
            for value in node[:8]:
                walk(value, path)

    walk(document, [])
    if not best[1] and isinstance(document, dict):
        return [], [document]
    return best


def _object_rows(records):
    columns = []
    rows = []
    for item in records:
        if not isinstance(item, dict):
            continue
        flat = _flatten(item)
        for key in flat:
            if key not in columns and not contains_secret(key):
                columns.append(key)
        rows.append([flat.get(key, "") for key in columns])
    rows = [[row[index] if index < len(row) else "" for index in range(len(columns))] for row in rows]
    return columns, rows


def _flatten(value, prefix=""):
    found = {}
    if not isinstance(value, dict):
        return {prefix or "value": "" if value is None else str(value)[:500]}
    for key, item in value.items():
        if not isinstance(key, str) or contains_secret(key):
            continue
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(item, dict):
            found.update(_flatten(item, name))
        elif isinstance(item, list):
            found[name] = json.dumps(item, ensure_ascii=False)[:500]
        else:
            found[name] = "" if item is None else str(item)[:500]
    return found


def _preview_xml(text):
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise ValueError("XML 형식을 확인하세요.") from exc
    groups = {}
    for element in root.iter():
        children = list(element)
        if children and all(len(list(child)) == 0 for child in children):
            groups.setdefault(element.tag, [])
            if len(groups[element.tag]) < 200:
                groups[element.tag].append(element)
    parent = max(groups, key=lambda tag: len(groups[tag]), default="")
    records = []
    for element in groups.get(parent, [])[:200]:
        row = { _local(child.tag): (child.text or "").strip() for child in list(element) }
        if element.attrib:
            row.update({_local(key): value for key, value in element.attrib.items()})
        records.append(row)
    columns, rows = _object_rows(records)
    return {"columns": columns, "rows": rows[:PREVIEW_ROWS], "count": len(rows), "tables": [], "selector": _local(parent), "record_path": [_local(parent)], "response_kind": "xml", "notes": []}


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _preview_csv(text):
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise ValueError("CSV 열을 찾지 못했습니다.")
    columns = [name or f"col{index + 1}" for index, name in enumerate(rows[0])]
    body = rows[1:]
    return {"columns": columns, "rows": body[:PREVIEW_ROWS], "count": len(body), "tables": [], "selector": "", "record_path": [], "response_kind": "csv", "notes": []}


def _preview_xlsx(blob):
    columns, rows = _xlsx_rows(blob)
    return {"columns": columns, "rows": rows[:PREVIEW_ROWS], "count": max(len(rows) - 1, 0), "tables": [], "selector": "", "record_path": [], "response_kind": "xlsx", "notes": ["첫 시트를 CSV로 저장합니다."]}


def _xlsx_rows(blob):
    if blob[:1] in {b"<", b"\r", b"\n", b" "} and b"<html" in blob[:300].lower():
        raise ValueError("HTML 오류 페이지입니다. Excel로 저장하지 않습니다.")
    try:
        book = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise ValueError("Excel 파일 형식을 확인하세요.") from exc
    strings = []
    if "xl/sharedStrings.xml" in book.namelist():
        root = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
        for item in root.findall("m:si", NS):
            strings.append("".join(node.text or "" for node in item.iter(CELL_TAG + "t")))
    sheet = next((name for name in book.namelist() if name.startswith("xl/worksheets/sheet")), "")
    if not sheet:
        raise ValueError("Excel 시트를 찾지 못했습니다.")
    root = ElementTree.fromstring(book.read(sheet))
    rows = []
    for row in root.findall("m:sheetData/m:row", NS):
        values = []
        for cell in row.findall("m:c", NS):
            text = ""
            inline = cell.find("m:is", NS)
            node = cell.find("m:v", NS)
            if inline is not None:
                text = "".join(item.text or "" for item in inline.iter(CELL_TAG + "t"))
            elif node is not None and node.text:
                text = strings[int(node.text)] if cell.get("t") == "s" and node.text.isdigit() and int(node.text) < len(strings) else node.text
            values.append(text)
        if any(values):
            rows.append(values)
    if not rows:
        raise ValueError("Excel 시트가 비어 있습니다.")
    width = max(len(row) for row in rows)
    columns = [name or f"col{index + 1}" for index, name in enumerate(rows[0])]
    columns += [f"col{index + 1}" for index in range(len(columns), width)]
    body = [row + [""] * (width - len(row)) for row in rows[1:]]
    return columns, body


def _call_count(loops):
    count = 1
    for item in loops or []:
        count *= max(len(item.get("values") or []), 1)
    return count


def _clean_loops(value):
    if not value:
        return []
    if not isinstance(value, list) or len(value) > MAX_LOOPS:
        raise ValueError("반복 파라미터 개수를 확인하세요.")
    cleaned = []
    seen = set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("반복 파라미터 형식을 확인하세요.")
        name = str(item.get("name") or "")
        if not NAME.fullmatch(name) or name in seen or contains_secret(name):
            raise ValueError("반복 파라미터 이름을 확인하세요.")
        where = item.get("where") if item.get("where") in {"query", "body"} else "query"
        values = item.get("values")
        if not isinstance(values, list) or not values or len(values) > MAX_VALUES:
            raise ValueError("반복 값 목록을 확인하세요.")
        safe = []
        for piece in values:
            text = str(piece).strip()
            if not text or len(text) > 200 or "\n" in text or contains_secret(text):
                raise ValueError("반복 값에 인증정보나 빈 값은 넣을 수 없습니다.")
            if text not in safe:
                safe.append(text)
        seen.add(name)
        cleaned.append({"name": name, "where": where, "values": safe})
    return cleaned


def _clean_params(value):
    if not value:
        return []
    if not isinstance(value, list) or len(value) > 40:
        raise ValueError("고정 파라미터 개수를 확인하세요.")
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("파라미터 형식을 확인하세요.")
        name = str(item.get("name") or "")
        text = str(item.get("value") or "")
        where = item.get("where") if item.get("where") in {"query", "body"} else "query"
        if not NAME.fullmatch(name) or contains_secret(name) or len(text) > 200 or contains_secret(text):
            raise ValueError("고정 파라미터를 확인하세요. 인증값은 넣을 수 없습니다.")
        cleaned.append({"name": name, "value": text, "where": where})
    return cleaned


def _clean_headers(value):
    if not value:
        return []
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError("헤더 개수를 확인하세요.")
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        text = str(item.get("value") or "")
        if name.lower() not in KEEP_HEADERS or contains_secret(text) or len(text) > 300:
            continue
        cleaned.append({"name": name, "value": text})
    return cleaned


def _clean_secrets(value):
    if not value:
        return []
    if not isinstance(value, list) or len(value) > 10:
        raise ValueError("인증 헤더 개수를 확인하세요.")
    cleaned = []
    for item in value:
        if not isinstance(item, dict):
            continue
        header = str(item.get("header") or "")
        env = str(item.get("env") or "")
        if header.lower() not in SECRET_HEADERS and not contains_secret(header):
            continue
        if not re.fullmatch(r"API_[A-Z0-9_]{1,50}", env):
            env = _env_name(header)
        cleaned.append({"header": header, "env": env})
    return cleaned


def _clean_columns(value):
    if not value:
        return []
    if not isinstance(value, list) or len(value) > 40:
        raise ValueError("열 개수를 확인하세요.")
    columns = []
    for item in value:
        text = str(item).strip()
        if not text or len(text) > 80 or text in columns:
            raise ValueError("열 이름을 확인하세요.")
        columns.append(text)
    return columns


def _clean_url(url):
    if not url:
        return ""
    parsed = _parse_url(str(url).split()[0])
    if parsed["params"]:
        raise ValueError("주소의 쿼리는 파라미터 목록으로 나눠 주세요.")
    return parsed["url"]


def _source(kind, method, url, params, loops, headers, secrets, selector, columns, record_path, filename, response_kind, body_kind=None):
    common = _header(filename, loops)
    if kind == "html" or response_kind == "html":
        body = _html_body(url, method, params, loops, headers, secrets, selector, columns, filename)
    elif response_kind == "xml" or kind == "xml":
        body = _xml_body(url, method, params, loops, headers, secrets, record_path, columns, filename)
    elif response_kind == "csv" or kind == "csv":
        body = _csv_body(url, method, params, loops, headers, secrets, columns, filename)
    elif response_kind == "xlsx" or kind == "xlsx":
        body = _xlsx_body(url, method, params, loops, headers, secrets, filename)
    else:
        body = _json_body(url, method, params, loops, headers, secrets, record_path, columns, filename)
    if body_kind == "form":
        body = body.replace("json=body or None", "data=body or None")
    elif body_kind == "json":
        body = body.replace("data=body or None", "json=body or None")
    return common + body


def _header(filename, loops):
    note = "반복 호출 결과는 마지막에 CSV 하나로 합칩니다." if loops else "응답을 CSV로 저장합니다."
    return f'"""PyNote 입수 코드. {note} 실행은 이 PC에서 직접 합니다."""\n'


def _request_block(url, method, params, loops, headers, secrets):
    lines = ["import os\n", "import requests\n", f"URL = {url!r}\n", f"METHOD = {method!r}\n"]
    lines.append("HEADERS = " + _literal({item["name"]: item["value"] for item in headers}) + "\n")
    for item in secrets:
        lines.append(f"if os.getenv({item['env']!r}):\n    HEADERS[{item['header']!r}] = os.environ[{item['env']!r}]\n")
    query, body = {}, {}
    for item in params:
        target = query if item["where"] == "query" else body
        key, value = item["name"], item["value"]
        if key not in target:
            target[key] = value
        else:
            previous = target[key]
            target[key] = [*previous, value] if isinstance(previous, list) else [previous, value]
    lines.append("QUERY = " + _literal(query) + "\n")
    lines.append("BODY = " + _literal(body) + "\n")
    for item in loops:
        lines.append(f"{_py_name(item['name'])} = {_literal(item['values'])}\n")
    return "".join(lines)


def _loop_value(item):
    return _py_name(item["name"]) + "_value"


def _call_loop(loops, response_lines, online=True):
    pairs = [(_py_name(item["name"]), _loop_value(item)) for item in loops]
    if not loops:
        prep = ["query = dict(QUERY)", "body = dict(BODY)"] if online else []
        return "def main():\n    rows = []\n" + "".join("    " + line + "\n" for line in prep + response_lines)
    opener = "".join(f"{'    ' * (index + 1)}for {var} in {name}:\n" for index, (name, var) in enumerate(pairs))
    pad = "    " * (len(loops) + 1)
    prep = [f"{pad}query = dict(QUERY)", f"{pad}body = dict(BODY)"] if online else []
    for item, (name, var) in zip(loops, pairs):
        target = "query" if item["where"] == "query" else "body"
        prep.append(f"{pad}{target}[{item['name']!r}] = {var}")
    body = "".join(line + "\n" for line in prep + [pad + line for line in response_lines])
    return "def main():\n    rows = []\n" + opener + body


def _json_body(url, method, params, loops, headers, secrets, record_path, columns, filename):
    path = _literal(record_path)
    cols = _literal(columns)
    if url:
        lines = [
            "res = requests.request(METHOD, URL, params=query, json=body or None, headers=HEADERS, timeout=30, allow_redirects=False)",
            "res.raise_for_status()",
            "if 300 <= res.status_code < 400: raise ValueError('리다이렉트 주소를 확인한 뒤 다시 생성하세요.')",
            "payload = res.json()",
        ]
    else:
        lines = ["payload = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else 'input.json').read_text(encoding='utf-8-sig'))"]
    lines += [
        f"for item in _records(payload, {path}):",
        "    flat = _flatten(item)",
    ]
    for item in loops:
        lines.append(f"    flat[{item['name']!r}] = {_loop_value(item)}")
    lines.append("    rows.append(flat)")
    extra = "".join(
        "import json\nfrom pathlib import Path\nimport sys\n\ndef _records(payload, path):\n"
        f"    node = payload\n"
        f"    for key in path:\n"
        f"        if not isinstance(node, dict) or key not in node:\n"
        f"            return []\n"
        f"        node = node[key]\n"
        f"    if isinstance(node, list):\n"
        f"        return [item for item in node if isinstance(item, dict)]\n"
        f"    if isinstance(node, dict):\n"
        f"        return [node]\n"
        f"    return []\n\n"
        f"def _flatten(value, prefix=''):\n"
        f"    if not isinstance(value, dict):\n"
        f"        return {{prefix or 'value': '' if value is None else str(value)}}\n"
        f"    found = {{}}\n"
        f"    for key, item in value.items():\n"
        f"        name = f'{{prefix}}.{{key}}' if prefix else key\n"
        f"        if isinstance(item, dict):\n"
        f"            found.update(_flatten(item, name))\n"
        f"        elif isinstance(item, list):\n"
        f"            found[name] = json.dumps(item, ensure_ascii=False)\n"
        f"        else:\n"
        f"            found[name] = '' if item is None else str(item)\n"
        f"    return found\n"
    )
    request = _request_block(url, method, params, loops, headers, secrets) if url else ""
    return "import csv\n" + extra + request + _call_loop(loops, lines, online=bool(url)) + _write_dicts(columns, filename, cols)


def _html_body(url, method, params, loops, headers, secrets, selector, columns, filename):
    cols = _literal(columns)
    fetch = []
    if url:
        fetch += [
            "res = requests.request(METHOD, URL, params=query, data=body or None, headers=HEADERS, timeout=30, allow_redirects=False)",
            "res.raise_for_status()",
            "if 300 <= res.status_code < 400: raise ValueError('리다이렉트 주소를 확인한 뒤 다시 생성하세요.')",
            "html = res.text",
        ]
    else:
        fetch.append("html = HTML")
    fetch += [
        "for item in _table(html, SELECTOR):",
    ]
    for item in loops:
        fetch.append(f"    item[{item['name']!r}] = {_loop_value(item)}")
    fetch.append("    rows.append(item)")
    head = "from bs4 import BeautifulSoup\nimport csv\n"
    if not url:
        head += "from pathlib import Path\nimport sys\nHTML = Path(sys.argv[1] if len(sys.argv) > 1 else 'input.html').read_text(encoding='utf-8-sig')\n"
    reader = (
        "def _table(html, selector):\n"
        "    soup = BeautifulSoup(html, 'html.parser')\n"
        "    if 'web firewall security policies' in ' '.join(soup.stripped_strings).lower() or '웹 방화벽' in soup.get_text():\n"
        "        raise ValueError('웹 방화벽 안내 화면입니다. 정상 공시 자료를 확인하세요.')\n"
        "    tables = soup.select(selector) if selector else soup.find_all('table')\n"
        "    found = []\n"
        "    for table in tables:\n"
        "        body = []\n"
        "        for tr in table.find_all('tr'):\n"
        "            if tr.find_parent('table') is not table:\n"
        "                continue\n"
        "            cells = [cell.get_text(' ', strip=True) for cell in tr.find_all(['th', 'td'])]\n"
        "            if any(cells):\n"
        "                body.append(cells)\n"
        "        if not body:\n"
        "            continue\n"
        "        headers = body[0]\n"
        "        for cells in body[1:]:\n"
        "            found.append({headers[index] if index < len(headers) else f'col{index + 1}': cells[index] if index < len(cells) else '' for index in range(max(len(headers), len(cells)))})\n"
        "    if not found:\n"
        "        raise ValueError('선택한 표가 없습니다.')\n"
        "    return found\n"
    )
    request = _request_block(url, method, params, loops, headers, secrets) if url else ""
    selector_line = f"SELECTOR = {selector!r}\n"
    return head + request + selector_line + reader + _call_loop(loops, fetch, online=bool(url)) + _write_dicts(columns, filename, cols)


def _xml_body(url, method, params, loops, headers, secrets, record_path, columns, filename):
    tag = record_path[-1] if record_path else ""
    cols = _literal(columns)
    lines = [
        "res = requests.request(METHOD, URL, params=query, data=body or None, headers=HEADERS, timeout=30, allow_redirects=False)",
        "res.raise_for_status()",
        "if 300 <= res.status_code < 400: raise ValueError('리다이렉트 주소를 확인한 뒤 다시 생성하세요.')",
        f"for item in _xml(res.text, {tag!r}):",
    ]
    for item in loops:
        lines.append(f"    item[{item['name']!r}] = {_loop_value(item)}")
    lines.append("    rows.append(item)")
    reader = (
        "import xml.etree.ElementTree as ET\n"
        "def _xml(text, tag):\n"
        "    root = ET.fromstring(text)\n"
        "    found = []\n"
        "    for element in root.iter():\n"
        "        name = element.tag.rsplit('}', 1)[-1]\n"
        "        if tag and name != tag:\n"
        "            continue\n"
        "        children = list(element)\n"
        "        if not children:\n"
        "            continue\n"
        "        row = {child.tag.rsplit('}', 1)[-1]: (child.text or '').strip() for child in children}\n"
        "        if row:\n"
        "            found.append(row)\n"
        "    return found\n"
    )
    head = "import csv\n" + (_request_block(url, method, params, loops, headers, secrets) if url else "TEXT = open('input.xml', encoding='utf-8-sig').read()\n")
    if not url:
        lines = [line.replace("res.text", "TEXT") for line in lines if "requests.request" not in line and "raise_for_status" not in line]
    return head + reader + _call_loop(loops, lines, online=bool(url)) + _write_dicts(columns, filename, cols)


def _csv_body(url, method, params, loops, headers, secrets, columns, filename):
    cols = _literal(columns)
    lines = [
        "res = requests.request(METHOD, URL, params=query, data=body or None, headers=HEADERS, timeout=30, allow_redirects=False)",
        "res.raise_for_status()",
        "if 300 <= res.status_code < 400: raise ValueError('리다이렉트 주소를 확인한 뒤 다시 생성하세요.')",
        "if res.content.lstrip()[:1] == b'<' or b'<html' in res.content[:400].lower():",
        "    raise ValueError('HTML 오류 페이지라 CSV로 저장하지 않습니다.')",
        "for item in _csv(res.text):",
    ]
    for item in loops:
        lines.append(f"    item[{item['name']!r}] = {_loop_value(item)}")
    lines.append("    rows.append(item)")
    reader = (
        "import csv\nimport io\n"
        "def _csv(text):\n"
        "    parsed = list(csv.DictReader(io.StringIO(text)))\n"
        "    return [dict(row) for row in parsed]\n"
    )
    local = ["for item in _csv(open('input.csv', encoding='utf-8-sig').read()):", "    rows.append(item)"]
    return reader + (_request_block(url, method, params, loops, headers, secrets) if url else "") + _call_loop(loops, lines if url else local, online=bool(url)) + _write_dicts(columns, filename, cols)


def _xlsx_body(url, method, params, loops, headers, secrets, filename):
    lines = [
        "res = requests.request(METHOD, URL, params=query, headers=HEADERS, timeout=60, allow_redirects=False)",
        "res.raise_for_status()",
        "if 300 <= res.status_code < 400: raise ValueError('리다이렉트 주소를 확인한 뒤 다시 생성하세요.')",
        "if res.content.lstrip()[:1] == b'<':",
        "    raise ValueError('HTML 오류 페이지라 CSV로 저장하지 않습니다.')",
        "for item in _xlsx(res.content):",
    ]
    for item in loops:
        lines.append(f"    item[{item['name']!r}] = {_loop_value(item)}")
    lines.append("    rows.append(item)")
    reader = '''import io
import zipfile
from xml.etree import ElementTree as ET
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
def _xlsx(blob):
    book = zipfile.ZipFile(io.BytesIO(blob))
    strings = []
    if "xl/sharedStrings.xml" in book.namelist():
        root = ET.fromstring(book.read("xl/sharedStrings.xml"))
        for item in root.findall("m:si", NS):
            strings.append("".join(node.text or "" for node in item.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
    sheet = next(name for name in book.namelist() if name.startswith("xl/worksheets/sheet"))
    root = ET.fromstring(book.read(sheet))
    grid = []
    for row in root.findall("m:sheetData/m:row", NS):
        values = []
        for cell in row.findall("m:c", NS):
            node = cell.find("m:v", NS)
            text = ""
            if node is not None and node.text:
                text = strings[int(node.text)] if cell.get("t") == "s" and node.text.isdigit() else node.text
            values.append(text)
        if any(values):
            grid.append(values)
    headers = grid[0]
    return [dict(zip(headers, item + [""] * (len(headers) - len(item)))) for item in grid[1:]]
'''
    local = ["for item in _xlsx(open('input.xlsx', 'rb').read()):"]
    for item in loops:
        local.append(f"    item[{item['name']!r}] = {_loop_value(item)}")
    local.append("    rows.append(item)")
    return "import csv\n" + reader + (_request_block(url, method, params, loops, headers, secrets) if url else "") + _call_loop(loops, lines if url else local, online=bool(url)) + _write_dicts([], filename, "[]")


def _write_dicts(columns, filename, cols):
    return (
        "\n    columns = list(dict.fromkeys(" + (cols if columns else "[]") + " + [key for row in rows for key in row]))\n"
        f"    with open({filename!r}, 'w', encoding='utf-8-sig', newline='') as handle:\n"
        "        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction='ignore', lineterminator='\\n')\n"
        "        writer.writeheader()\n"
        "        writer.writerows(rows)\n"
        f"    print({filename!r}, len(rows))\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )


def _literal(value):
    return repr(value)


def _py_name(name):
    slug = re.sub(r"\W", "_", name)
    if not slug or slug[0].isdigit():
        slug = "field_" + slug
    return slug
