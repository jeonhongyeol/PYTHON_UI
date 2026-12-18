"""Click-built acquisition code. The page fetch happens only for the open and query phases."""
import ast
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from app.safety import contains_secret

MAX_HTML = 1_500_000
MAX_CALLS = 500
MAX_YEARS = 80
UNIT_ORDER = ("y", "q", "m", "w", "d")
UNIT_LABELS = {"y": "년", "q": "분기", "m": "월", "w": "주", "d": "일"}
LABEL_UNITS = {label: key for key, label in UNIT_LABELS.items()}
PERIOD_FIELDS = {
    "by": "from_year", "ay": "to_year",
    "bq": "from_quarter", "aq": "to_quarter",
    "bm": "from_month", "am": "to_month",
    "bw": "from_week", "aw": "to_week",
    "bd": "from_day", "ad": "to_day",
}
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,40}\Z")
JOB = re.compile(r"[A-Za-z가-힣_][A-Za-z0-9가-힣_]{0,40}\Z")
LOAD_MENU = re.compile(
    r"loadMenu\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*\)")
SPAN = re.compile(
    r"cont_nm\s*==\s*['\"]([ymwqd])['\"][\s\S]{0,500}?flag_(month|day)\s*>\s*(\d+)", re.I)


def screen(body):
    if not isinstance(body, dict):
        raise ValueError("요청 형식을 확인하세요.")
    phase = body.get("phase")
    if phase == "open":
        html = body.get("html")
        url = _page_url(body.get("url") or "https://example.com/page")
        if isinstance(html, str) and html.strip():
            if len(html) > MAX_HTML:
                raise ValueError("화면이 너무 깁니다.")
            return _view(html, url)
        return _view(*_fetch(url, "GET", None))
    if phase == "query":
        url = _page_url(body.get("url"))
        method = str(body.get("method") or "GET").upper()
        if method not in {"GET", "POST"}:
            raise ValueError("조회 방식을 확인하세요.")
        return _view(*_fetch(url, method, _fields(body.get("fields"))))
    if phase == "screen":
        return _generate(body)
    if phase == "valid":
        return _valid(body)
    raise ValueError("화면 단계를 확인하세요.")


def _page_url(url):
    if not isinstance(url, str):
        raise ValueError("화면 주소를 확인하세요.")
    text = url.strip()
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("http 또는 https 화면 주소만 불러옵니다.")
    host = parts.hostname.rstrip(".").lower()
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".localhost"):
        raise ValueError("로컬 주소는 불러오지 않습니다.")
    try:
        import ipaddress
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip and (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved):
        raise ValueError("로컬 주소는 불러오지 않습니다.")
    if len(text) > 500 or re.search(r"[\s\\]", text):
        raise ValueError("화면 주소를 확인하세요.")
    return text


def _fetch(url, method, fields):
    import urllib.request

    class Guard(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _page_url(urljoin(req.full_url, newurl))
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    target = url
    data = None
    if method == "GET" and fields:
        parts = urlsplit(url)
        query = urlencode(fields, doseq=True)
        target = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
    elif method == "POST":
        data = urlencode(fields or {}, doseq=True).encode()
    request = urllib.request.Request(target, data=data, method=method, headers={"User-Agent": "PyNote/1.0"})
    opener = urllib.request.build_opener(Guard)
    try:
        with opener.open(request, timeout=20) as response:
            final = _page_url(response.geturl())
            blob = response.read(MAX_HTML + 1)
            charset = response.headers.get_content_charset() or "utf-8"
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("화면을 불러오지 못했습니다.") from exc
    if len(blob) > MAX_HTML:
        raise ValueError("화면이 너무 깁니다.")
    return blob.decode(charset, "replace"), final


def _fields(value):
    if not value:
        return {}
    if not isinstance(value, dict) or len(value) > 40:
        raise ValueError("조회 항목을 확인하세요.")
    cleaned = {}
    for key, item in value.items():
        if not isinstance(key, str) or not NAME.fullmatch(key) or contains_secret(key):
            raise ValueError("조회 항목 이름을 확인하세요.")
        if isinstance(item, list):
            if len(item) > 40:
                raise ValueError("선택한 옵션이 너무 많습니다.")
            cleaned[key] = [_value(part) for part in item]
        else:
            cleaned[key] = _value(item)
    return cleaned


def _value(item):
    text = str(item)
    if len(text) > 300 or contains_secret(text):
        raise ValueError("조회 값을 확인하세요. 인증값은 넣을 수 없습니다.")
    return text


def _view(html, url):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["script", "style"]):
        tag.extract()
    form, fields = _form(soup, url, html)
    downloads = _downloads(soup, url)
    tables = _tables(soup)
    period = _period(fields, _limits_text(html, url))
    products = _products(fields, downloads)
    title = _title(soup, html)
    menus = _menus(html, url)
    notes = []
    if downloads:
        notes.append("파일 주소를 찾았습니다. 파라미터만 바꿔 받고 CSV로 저장합니다.")
    elif tables:
        notes.append("결과 표를 찾았습니다. 조회 요청의 표를 CSV로 저장합니다.")
    elif menus:
        notes.append("메뉴를 누르면 해당 화면을 불러옵니다.")
    if period.get("units"):
        notes.append("기간 단위는 선택한 것만, 기본은 화면에 있는 단위를 모두 년마다 호출합니다.")
    return {
        "title": title,
        "url": url,
        "menus": menus if not form else [],
        "more_menus": menus if form else [],
        "request": {"method": form[0], "action": form[1], "fields": fields} if form else None,
        "downloads": downloads,
        "tables": tables,
        "period": period,
        "products": products,
        "job": _job(title),
        "clicks": _page_clicks(soup),
        "notes": notes,
    }


def _title(soup, html):
    match = re.search(r"csvNm\s*=\s*['\"]([^'\"]+)", html)
    if match:
        return re.sub(r"\([^)]*\)\s*$", "", match.group(1)).strip() or match.group(1)
    heading = soup.find(["h1", "h2", "h3"])
    if heading:
        text = heading.get_text(" ", strip=True)
        if text:
            return text[:40]
    if soup.title and soup.title.get_text(strip=True):
        return soup.title.get_text(strip=True)[:40]
    return "sample"


def _job(title):
    slug = re.sub(r"[^\w가-힣]+", "_", title, flags=re.U).strip("_")
    if not JOB.fullmatch(slug):
        slug = "sample"
    return slug


def _menus(html, url):
    found = {}
    for match in LOAD_MENU.finditer(html):
        ids = match.groups()
        label = _menu_label(html, match.end())
        if not label:
            continue
        key = tuple(ids)
        parts = urlsplit(url)
        action = urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))
        current = found.get(key)
        if current and len(current["label"]) >= len(label):
            continue
        literal = label.replace('"', "")
        found[key] = {
            "label": label,
            "method": "POST",
            "action": action,
            "fields": dict(zip(("fmuId", "smuId", "tmuId", "fmuOrd", "smuOrd", "tmuOrd"), ids)),
            "locator": {"by": "xpath", "identifier": f"//a[normalize-space()=\"{literal}\"]"} if literal else None,
            "frames": [],
            "popup": None,
        }
        if len(found) >= 80:
            break
    return list(found.values())


def _menu_label(html, end):
    close = html.find("</a>", end)
    if close < 0:
        return ""
    chunk = re.sub(r"^[^>]*>", "", html[end:close])
    label = " ".join(re.sub(r"<[^>]+>", "", chunk).split())
    if not label or len(label) > 40 or "javascript" in label.lower():
        return ""
    return label


def _form(soup, url, html):
    best = None
    best_score = 0
    for form in soup.find_all("form"):
        fields = _controls(form)
        score = sum(1 for item in fields if item["kind"] != "hidden")
        if score > best_score:
            best, best_score = (form, fields), score
    if not best:
        return None, []
    form, fields = best
    method = (form.get("method") or "").upper()
    action = urljoin(url, form.get("action") or "")
    script = html
    if not method:
        found = re.search(r"\.method\s*=\s*['\"](get|post)['\"]", script, re.I)
        method = found.group(1).upper() if found else "POST"
    if form.get("action") in (None, "", "#"):
        found = re.search(r"\.action\s*=\s*['\"]([^'\"]+)['\"]", script)
        action = urljoin(url, found.group(1) if found else urlsplit(url).path)
    return (method if method in {"GET", "POST"} else "POST", action), fields


def _controls(form):
    fields = []
    for element in form.find_all(["input", "select", "textarea"]):
        name = element.get("name") or ""
        if not NAME.fullmatch(name) or contains_secret(name):
            continue
        kind = (element.get("type") or element.name).lower()
        if kind in {"submit", "button", "image", "file"}:
            continue
        if kind == "select":
            options = []
            current = ""
            for option in element.find_all("option"):
                value = (option.get("value") if option.get("value") is not None else option.get_text(strip=True)).strip()
                label = option.get_text(" ", strip=True) or value
                if not value or len(value) > 80 or contains_secret(value):
                    continue
                if option.has_attr("selected"):
                    current = value
                options.append({"value": value, "label": label[:40]})
                if len(options) >= 80:
                    break
            if options and not current:
                current = options[0]["value"]
            fields.append(_mark(element, {"name": name, "kind": "select", "label": _label(form, element), "value": current, "options": options}))
        elif kind in {"radio", "checkbox"}:
            value = (element.get("value") or "").strip()
            if not value or contains_secret(value) or len(value) > 80:
                continue
            same = next((item for item in fields if item["name"] == name and item["kind"] == ("check" if kind == "checkbox" else "radio")), None)
            option = {"value": value, "label": _label(form, element) or value, **_mark(element, {})}
            if same:
                if len(same["options"]) < 40:
                    same["options"].append(option)
                if element.has_attr("checked"):
                    same["value"] = value if kind == "radio" else sorted(set([*same["value"], value]))
            else:
                fields.append({
                    "name": name,
                    "kind": "check" if kind == "checkbox" else "radio",
                    "label": name,
                    "value": [value] if kind == "checkbox" and element.has_attr("checked") else ([] if kind == "checkbox" else value if element.has_attr("checked") else ""),
                    "options": [option],
                })
        else:
            value = (element.get("value") or "").strip()
            if len(value) > 300 or contains_secret(value):
                continue
            fields.append(_mark(element, {"name": name, "kind": "hidden" if kind == "hidden" else "text", "label": _label(form, element), "value": value, "options": []}))
        if len(fields) >= 40:
            break
    for item in fields:
        if item["kind"] == "radio" and not item["value"] and item["options"]:
            item["value"] = item["options"][0]["value"]
    return fields


def _mark(element, field):
    frames, popup = _focus_context(element)
    field["locator"] = _locator(element)
    field["frames"] = frames
    field["popup"] = popup
    return field


def _locator(element):
    ident = element.get("id") or ""
    if ident and not contains_secret(ident) and len(ident) <= 80 and re.fullmatch(r"[A-Za-z_][\w:-]{0,80}", ident):
        return {"by": "id", "identifier": ident}
    name = element.get("name") or ""
    value = element.get("value") or ""
    if name and value and re.fullmatch(r"[\w.-]{1,40}", name) and re.fullmatch(r"[\w.-]{1,40}", value) and element.name == "input":
        return {"by": "css", "identifier": f"input[name='{name}'][value='{value}']"}
    if name and not contains_secret(name) and re.fullmatch(r"[A-Za-z_][\w.-]{0,40}", name):
        return {"by": "name", "identifier": name}
    text = " ".join(element.get_text(" ", strip=True).split())[:40]
    if text and element.name in {"a", "button"} and not contains_secret(text):
        literal = text.replace('"', "")
        if literal:
            return {"by": "xpath", "identifier": f"//{element.name}[normalize-space()=\"{literal}\"]"}
    return None


def _focus_context(element):
    frames = []
    popup = None
    for parent in element.parents:
        name = getattr(parent, "name", None)
        if name == "iframe":
            locator = _locator(parent)
            if locator:
                frames.append(locator)
        elif _is_popup(parent):
            locator = _locator(parent)
            if locator:
                popup = locator
    frames.reverse()
    return frames[:4], popup


def _is_popup(element):
    if not getattr(element, "get", None):
        return False
    role = (element.get("role") or "").lower()
    if role in {"dialog", "alertdialog"}:
        return True
    blob = " ".join(element.get("class") or []) + " " + (element.get("id") or "")
    return bool(re.search(r"popup|modal|layer|dialog", blob, re.I))


def _page_clicks(soup):
    from bs4 import BeautifulSoup

    found = []
    seen = set()
    for frame in soup.find_all("iframe"):
        locator = _locator(frame)
        raw = frame.string or ""
        if locator and "<" in raw:
            _collect_clicks(BeautifulSoup(raw, "html.parser"), found, seen, [locator], None)
    for element in soup.find_all(["button", "a", "input", "select"]):
        frames, popup = _focus_context(element)
        if not frames and not popup:
            continue
        _collect_clicks_element(element, found, seen, frames, popup)
        if len(found) >= 40:
            break
    return found


def _collect_clicks(soup, found, seen, frames, popup):
    for element in soup.find_all(["button", "a", "input", "select"]):
        _collect_clicks_element(element, found, seen, frames, popup)
        if len(found) >= 40:
            break


def _collect_clicks_element(element, found, seen, frames, popup):
    if element.find_parent(["header", "nav", "footer"]):
        return
    if (element.get("type") or "").lower() in {"hidden", "file"}:
        return
    locator = _locator(element)
    if not locator:
        return
    key = (locator["by"], locator["identifier"])
    if key in seen:
        return
    seen.add(key)
    found.append({
        "label": (element.get_text(" ", strip=True) or locator["identifier"])[:40],
        "kind": "select" if element.name == "select" else "click",
        "locator": locator,
        "frames": frames,
        "popup": popup,
        "value": element.get("value") or "",
    })


def _label(form, element):
    if element.get("id"):
        label = form.find("label", attrs={"for": element.get("id")})
        if label:
            return label.get_text(" ", strip=True)[:40]
    parent = element.find_parent("label")
    if parent:
        return parent.get_text(" ", strip=True)[:40]
    return element.get("name") or ""


def _downloads(soup, url):
    found = []
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if href.lower().startswith("javascript") or href.startswith("#"):
            continue
        label = link.get_text(" ", strip=True)[:40]
        absolute = urljoin(url, href)
        lower = absolute.lower()
        if not any(token in lower or token in label for token in ("excel", "xls", "xlsx", "csv", "엑셀")):
            continue
        parts = urlsplit(absolute)
        params = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=False) if NAME.fullmatch(key) and not contains_secret(key) and not contains_secret(value) and len(value) <= 300]
        clean = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        try:
            _page_url(clean)
        except ValueError:
            continue
        found.append({"label": label or "파일", "url": clean, "method": "GET", "params": params})
        if len(found) >= 4:
            break
    return found


def _tables(soup):
    found = []
    for index, table in enumerate(soup.find_all("table")):
        rows = []
        for tr in table.find_all("tr"):
            if tr.find_parent("table") is not table:
                continue
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            if any(cells):
                rows.append(cells[:12])
            if len(rows) >= 8:
                break
        if len(rows) < 2:
            continue
        selector = f"#{table.get('id')}" if table.get("id") else f"table:nth-of-type({index + 1})"
        found.append({"selector": selector, "headers": rows[0], "rows": rows[1:6], "count": len(rows) - 1})
        if len(found) >= 4:
            break
    return found


def _limits_text(html, url):
    from bs4 import BeautifulSoup

    chunks = [html]
    host = urlsplit(url).hostname
    taken = 0
    for script in BeautifulSoup(html, "html.parser").find_all("script", src=True):
        src = script.get("src") or ""
        lower = src.lower()
        if not src or any(token in lower for token in ("jquery", "chart.js", "xeicon", "font")):
            continue
        absolute = urljoin(url, src)
        if urlsplit(absolute).hostname != host:
            continue
        try:
            text, _final = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        chunks.append(text[:200_000])
        taken += 1
        if taken >= 4:
            break
    return "\n".join(chunks)


def _period(fields, html):
    units = []
    unit_field = ""
    for item in fields:
        if item["kind"] != "radio":
            continue
        matched = []
        for option in item["options"]:
            key = option["value"] if option["value"] in UNIT_ORDER else LABEL_UNITS.get(option["label"])
            if key:
                matched.append({"value": option["value"], "label": option["label"] or UNIT_LABELS.get(key, option["value"])})
        if len(matched) >= 2:
            units = matched
            unit_field = item["name"]
            break
    roles = {}
    edges = {}
    years = []
    labeled = []
    for item in fields:
        if item["kind"] != "select":
            continue
        options = [option["value"] for option in item["options"]]
        role = PERIOD_FIELDS.get(item["name"])
        if not role:
            kind = LABEL_UNITS.get(item.get("label") or "")
            if kind:
                labeled.append((kind, item["name"], options))
        if role:
            roles[role] = item["name"]
        if options and (role or LABEL_UNITS.get(item.get("label") or "")):
            edges[item["name"]] = _edge(options)
        if role == "from_year" or _year_options(options):
            picked = sorted({int(option) for option in options if str(option).isdigit() and len(str(option)) == 4})
            if picked and not years:
                years = picked
    seen_kinds = {}
    for kind, name, options in labeled:
        side = "to" if kind in seen_kinds else "from"
        seen_kinds[kind] = name
        role = f"{side}_{ {'y': 'year', 'q': 'quarter', 'm': 'month', 'w': 'week', 'd': 'day'}[kind] }"
        roles.setdefault(role, name)
        if options:
            edges[name] = _edge(options)
    spans = {}
    for match in SPAN.finditer(html):
        unit, kind, raw = match.group(1).lower(), match.group(2).lower(), int(match.group(3))
        months = raw if kind == "month" else max(1, raw // 30)
        spans[unit] = max(1, min(12, months))
    return {"field": unit_field, "units": units, "roles": roles, "edges": edges, "years": years[:MAX_YEARS], "spans": spans}


def _year_options(options):
    years = [option for option in options if str(option).isdigit() and len(str(option)) == 4]
    return len(years) >= 2 and len(years) >= len(options) / 2


def _edge(options):
    numeric = []
    for value in options:
        try:
            numeric.append((float(value), value))
        except ValueError:
            return [options[0], options[-1]]
    numeric.sort()
    return [numeric[0][1], numeric[-1][1]]


def _products(fields, downloads):
    groups = [item for item in fields if item["kind"] == "check" and item["options"]]
    if not downloads or not groups:
        group = groups[0] if groups else None
        return {"field": group["name"], "list_param": "", "options": group["options"]} if group else {"field": "", "list_param": "", "options": []}
    params = dict(downloads[0]["params"])
    for group in groups:
        joined = ",".join(option["value"] for option in group["options"])
        for key, value in params.items():
            if value.replace(" ", "") == joined.replace(" ", ""):
                return {"field": group["name"], "list_param": key, "options": group["options"]}
    group = groups[0]
    return {"field": group["name"], "list_param": "", "options": group["options"]}


def _generate(body):
    found = body.get("screen")
    if not isinstance(found, dict):
        raise ValueError("추출할 화면이 없습니다.")
    save_path = _save_path(body.get("save_path") or "../crawled")
    job = str(body.get("job") or found.get("job") or "sample")
    if not JOB.fullmatch(job):
        raise ValueError("작업명은 문자로 시작하고 40자 이내로 입력하세요.")
    output = "json" if body.get("output") == "json" else "csv"
    download = (found.get("downloads") or [None])[0]
    request = found.get("request") or {}
    if download:
        url = _page_url(download.get("url"))
        method = "GET"
        params = dict(download.get("params") or [])
        kind = "file"
    elif request.get("action"):
        url = _page_url(request.get("action"))
        method = request.get("method") if request.get("method") in {"GET", "POST"} else "POST"
        params = {}
        for item in request.get("fields") or []:
            if not isinstance(item, dict) or not NAME.fullmatch(str(item.get("name") or "")):
                continue
            value = item.get("value")
            if isinstance(value, list):
                continue
            if value in (None, ""):
                continue
            params[item["name"]] = _value(value)
        kind = "html"
    else:
        raise ValueError("조회 화면으로 이동한 뒤 추출하세요.")
    period = found.get("period") if isinstance(found.get("period"), dict) else {}
    units = [item for item in body.get("units") or [] if item in UNIT_ORDER]
    if period.get("field") and not units:
        units = [item["value"] for item in period.get("units") or [] if item.get("value") in UNIT_ORDER]
    years = period.get("years") if body.get("period_mode", "all") == "all" else []
    years = [int(item) for item in years if isinstance(item, int) or (isinstance(item, str) and item.isdigit())]
    years = sorted(set(years))[:MAX_YEARS]
    products = [_value(item) for item in body.get("products") or []]
    if len(products) > 40:
        raise ValueError("선택한 옵션이 너무 많습니다.")
    product_mode = "each" if body.get("product_mode") == "each" else "join"
    product = found.get("products") if isinstance(found.get("products"), dict) else {}
    list_param = product.get("list_param") if NAME.fullmatch(str(product.get("list_param") or "")) else ""
    product_field = product.get("field") if NAME.fullmatch(str(product.get("field") or "")) else ""
    spans = {key: int(value) for key, value in (period.get("spans") or {}).items() if key in UNIT_ORDER and str(value).isdigit()}
    spans = {key: max(1, min(12, value)) for key, value in spans.items()}
    edges = {}
    for key, pair in (period.get("edges") or {}).items():
        if NAME.fullmatch(str(key)) and isinstance(pair, list) and len(pair) == 2:
            edges[str(key)] = [_value(pair[0]), _value(pair[1])]
    roles = {key: value for key, value in (period.get("roles") or {}).items() if isinstance(value, str) and NAME.fullmatch(value)}
    selector = str(body.get("selector") or "")
    if len(selector) > 200:
        raise ValueError("표 선택자를 확인하세요.")
    calls = _call_count(units, years, spans, products, product_mode == "each")
    if calls > MAX_CALLS:
        raise ValueError("반복 조합이 500건을 넘습니다. 단위나 옵션을 줄이세요.")
    source = _source(job, save_path, output, url, method, params, kind, period.get("field") or "", units, years, spans, edges, roles, products, product_mode, list_param or product_field, selector, found.get("url") or url)
    if "***MASKED***" in source or contains_secret(save_path):
        raise ValueError("생성 코드에 인증값이 남아 있어 저장하지 않습니다.")
    ast.parse(source)
    filename = f"{job}.{output}"
    return {"code": source, "filename": "fetcher.py", "csv_name": filename, "calls": calls, "lint": "통과", "secrets": 0, "output": output, "kind": kind, "notes": found.get("notes") or [], "job": job}


def _call_count(units, years, spans, products, each):
    total = 0
    for unit in units or [""]:
        span = spans.get(unit, 12)
        chunks = 1 if span >= 12 or unit in {"y", "q", ""} else (12 + span - 1) // span
        total += max(1, len(years)) * chunks
    if each:
        total *= max(1, len(products))
    return max(1, total)


def _save_path(value):
    text = str(value or "").strip() or "../crawled"
    if text.startswith("../"):
        rest = text[3:]
    else:
        rest = text
    if (not rest or ".." in rest or text.startswith(("/", "\\")) or "\\" in text
            or not re.fullmatch(r"[A-Za-z0-9가-힣_][A-Za-z0-9가-힣_./-]{0,80}", rest)):
        raise ValueError("저장 경로는 상대 경로로 입력하세요.")
    return text


def _source(job, save_path, output, url, method, params, kind, unit_field, units, years, spans, edges, roles, products, product_mode, product_param, selector, page):
    loop_keys = {unit_field, product_param, *(roles.values() if years else ())}
    fixed = {key: value for key, value in params.items() if key not in loop_keys}
    year_text = f"list(range({years[0]}, {years[-1] + 1}))" if years and years == list(range(years[0], years[-1] + 1)) else repr(years)
    lines = [
        '"""PyNote 입수 코드. 화면에서 고른 기간과 옵션으로 조회하고 CSV로 저장합니다."""',
        "from pathlib import Path",
        "import json",
        "import csv",
        "import requests",
        "from bs4 import BeautifulSoup",
        f"OUT = Path({save_path!r})",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        f"PAGE = {page!r}",
        f"HEADERS = {{'User-Agent': 'PyNote/1.0', 'Referer': PAGE}}",
        f"FIXED = {fixed!r}",
        f"UNITS = {units!r}",
        f"YEARS = {year_text}",
        f"SPANS = {spans!r}",
        f"EDGES = {edges!r}",
        f"ROLES = {roles!r}",
        f"PRODUCTS = {products!r}",
        f"UNIT_FIELD = {unit_field!r}",
        f"PRODUCT_PARAM = {product_param!r}",
        f"SELECTOR = {selector!r}",
        "",
        "def _windows(term, year):",
        "    year = str(year)",
        "    base = {}",
        "    if UNIT_FIELD:",
        "        base[UNIT_FIELD] = term",
        "    if ROLES.get('from_year'):",
        "        base[ROLES['from_year']] = year",
        "    if ROLES.get('to_year'):",
        "        base[ROLES['to_year']] = year",
        "    for role, name in ROLES.items():",
        "        if role.endswith('year') or name not in EDGES:",
        "            continue",
        "        start, end = EDGES[name]",
        "        base[name] = start if role.startswith('from_') else end",
        "    span = SPANS.get(term, 12)",
        "    month_from = ROLES.get('from_month')",
        "    month_to = ROLES.get('to_month')",
        "    if not month_from or not month_to or span >= 12 or term in {'y', 'q'}:",
        "        return [base]",
        "    sample = EDGES.get(month_from, ['01', '12'])[0]",
        "    found = []",
        "    start_month = 1",
        "    while start_month <= 12:",
        "        end_month = min(12, start_month + span - 1)",
        "        item = dict(base)",
        "        item[month_from] = str(start_month).zfill(len(sample))",
        "        item[month_to] = str(end_month).zfill(len(sample))",
        "        found.append(item)",
        "        start_month = end_month + 1",
        "    return found",
        "",
        "def _rows(blob):",
        "    text = blob.lstrip()",
        "    if text[:1] in (b'{', b'['):",
        "        payload = json.loads(blob.decode('utf-8-sig'))",
        "        rows = payload if isinstance(payload, list) else [payload]",
        "        return [{key: '' if value is None else str(value) for key, value in row.items()} for row in rows if isinstance(row, dict)]",
        "    if blob[:2] == b'PK':",
        "        return _xlsx(blob)",
        "    if text[:1] == b'<':",
        "        return _html(blob.decode('utf-8-sig', 'replace'))",
        "    return list(csv.DictReader(blob.decode('utf-8-sig', 'replace').splitlines()))",
        "",
        "def _html(text):",
        "    soup = BeautifulSoup(text, 'html.parser')",
        "    tables = soup.select(SELECTOR) if SELECTOR else []",
        "    if not tables:",
        "        tables = soup.find_all('table')",
        "    best = []",
        "    for table in tables:",
        "        body = []",
        "        for tr in table.find_all('tr'):",
        "            if tr.find_parent('table') is not table:",
        "                continue",
        "            cells = [cell.get_text(' ', strip=True) for cell in tr.find_all(['th', 'td'])]",
        "            if any(cells):",
        "                body.append(cells)",
        "        if len(body) > len(best):",
        "            best = body",
        "    if len(best) < 2:",
        "        raise ValueError('저장할 표가 없습니다.')",
        "    headers = best[0]",
        "    return [{headers[index] if index < len(headers) else f'col{index + 1}': cells[index] if index < len(cells) else '' for index in range(max(len(headers), len(cells)))} for cells in best[1:]]",
        "",
        _xlsx_helper(),
        "",
        "def process():",
        "    OUT.mkdir(parents=True, exist_ok=True)",
        "    rows = []",
        "    terms = UNITS or ['']",
        "    years = YEARS or [None]",
        "    groups = PRODUCTS if PRODUCT_PARAM and PRODUCTS and " + ("True" if product_mode == "each" else "False") + " else [None]",
        "    for term in terms:",
        "        for year in years:",
        "            for window in (_windows(term, year) if year is not None else [({UNIT_FIELD: term} if UNIT_FIELD else {})]):",
        "                for product in groups:",
        "                    params = dict(FIXED)",
        "                    params.update(window)",
        "                    if PRODUCT_PARAM and PRODUCTS:",
        "                        params[PRODUCT_PARAM] = product if product is not None else ','.join(PRODUCTS)",
        "                    res = requests.request(METHOD, URL, params=params if METHOD == 'GET' else None, data=params if METHOD == 'POST' else None, headers=HEADERS, timeout=60)",
        "                    res.raise_for_status()",
        "                    for item in _rows(res.content):",
        "                        if term:",
        "                            item['term'] = term",
        "                        if year is not None:",
        "                            item['year'] = str(year)",
                        "                        if product is not None:",
        "                            item[PRODUCT_PARAM] = product",
        "                        rows.append(item)",
        f"    path = OUT / {job + '.' + output!r}",
    ]
    if output == "json":
        lines.append("    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')")
    else:
        lines += [
            "    columns = list(dict.fromkeys(key for row in rows for key in row))",
            "    with path.open('w', encoding='utf-8-sig', newline='') as handle:",
            "        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction='ignore', lineterminator='\\n')",
            "        writer.writeheader()",
            "        writer.writerows(rows)",
        ]
    lines += ["    print(path, len(rows))", "    return path", "", "if __name__ == '__main__':", "    process()", ""]
    return "\n".join(lines) + "\n"


def _xlsx_helper():
    return '''def _xlsx(blob):
    import io, zipfile
    from xml.etree import ElementTree as ET
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    book = zipfile.ZipFile(io.BytesIO(blob))
    strings = []
    if 'xl/sharedStrings.xml' in book.namelist():
        root = ET.fromstring(book.read('xl/sharedStrings.xml'))
        for item in root.findall('m:si', ns):
            strings.append(''.join(node.text or '' for node in item.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t')))
    sheet = next(name for name in book.namelist() if name.startswith('xl/worksheets/sheet'))
    root = ET.fromstring(book.read(sheet))
    grid = []
    for row in root.findall('m:sheetData/m:row', ns):
        values = []
        for cell in row.findall('m:c', ns):
            node = cell.find('m:v', ns)
            text = ''
            if node is not None and node.text:
                text = strings[int(node.text)] if cell.get('t') == 's' and node.text.isdigit() else node.text
            values.append(text)
        if any(values):
            grid.append(values)
    headers = grid[0]
    return [dict(zip(headers, item + [''] * (len(headers) - len(item)))) for item in grid[1:]]'''


BY = {"id": "By.ID", "name": "By.NAME", "css": "By.CSS_SELECTOR", "xpath": "By.XPATH", "class": "By.CLASS_NAME"}


def _valid(body):
    url = _page_url(body.get("url"))
    save_path = _save_path(body.get("save_path") or "../crawled")
    actions = body.get("actions")
    if not isinstance(actions, list) or len(actions) > 40:
        raise ValueError("검증 클릭은 40개까지 기록합니다.")
    lines = ["common.wait_for_page_load()"]
    frames = []
    popup = None
    for action in actions:
        call = action.get("call") if isinstance(action, dict) else ""
        if call not in {"click_element", "select_dropdown_by_text", "select_dropdown_by_value"}:
            raise ValueError("검증은 클릭과 옵션 변경만 기록합니다.")
        locator = _clean_locator(action)
        target_frames = [_clean_locator(item) for item in action.get("frames") or []]
        if len(target_frames) > 4:
            raise ValueError("iframe 중첩은 4단계까지입니다.")
        target_popup = _clean_locator(action.get("popup")) if action.get("popup") else None
        if popup and popup != target_popup:
            lines.append("common.release_popup()")
            popup = None
        shared = 0
        while shared < len(frames) and shared < len(target_frames) and frames[shared] == target_frames[shared]:
            shared += 1
        while len(frames) > shared:
            lines.append("common.release_frame()")
            frames.pop()
        while len(frames) < len(target_frames):
            frame = target_frames[len(frames)]
            lines.append(f"common.focus_frame({BY[frame['by']]}, {frame['identifier']!r})")
            frames.append(frame)
        if target_popup and target_popup != popup:
            lines.append(f"common.focus_popup({BY[target_popup['by']]}, {target_popup['identifier']!r})")
            popup = target_popup
        if call == "click_element":
            lines.append(f"common.click_element({BY[locator['by']]}, {locator['identifier']!r})")
        elif call == "select_dropdown_by_text":
            lines.append(f"common.select_dropdown_by_text({BY[locator['by']]}, {locator['identifier']!r}, {_value(action.get('value'))!r})")
        else:
            lines.append(f"common.select_dropdown_by_value({BY[locator['by']]}, {locator['identifier']!r}, {_value(action.get('value'))!r})")
    while frames:
        lines.append("common.release_frame()")
        frames.pop()
    if popup:
        lines.append("common.release_popup()")
    source = (
        '"""PyNote VALID 검증 코드. 재생 중 클릭과 옵션 변경만 das_common 호출로 적습니다."""\n'
        "from selenium.webdriver.common.by import By\n"
        "from das_common import das_common\n\n"
        f"target_url = {url!r}\n"
        f"down_path = {save_path!r}\n\n"
        "def process():\n"
        "    with das_common(target_url, down_path, headless=True, removefile=False) as common:\n"
        + "".join(f"        {line}\n" for line in lines)
        + "\nif __name__ == '__main__':\n"
        "    process()\n"
    )
    ast.parse(source)
    from engine.nocode_codegen import audit
    audit(source, "VALID")
    return {"code": source, "filename": "valid.py", "calls": len(actions), "lint": "통과", "kind": "valid", "notes": ["재생 중 클릭만 process()에 들어갑니다."]}


def _clean_locator(item):
    if not isinstance(item, dict):
        raise ValueError("요소 위치를 확인하세요.")
    by = item.get("by")
    identifier = item.get("identifier")
    if by not in BY or not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 300 or contains_secret(identifier):
        raise ValueError("요소 위치를 확인하세요.")
    return {"by": by, "identifier": identifier.strip()}
