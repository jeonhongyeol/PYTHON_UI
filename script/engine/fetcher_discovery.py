"""Bounded public navigation. Only the isolated online worker runs this module."""

import json
import re
import shutil
import time
from urllib.parse import parse_qsl, urljoin, urlsplit

from . import fetcher_screen as fs

SUBJECT = re.compile(
    r"통계|지표|자료|가격|지수|물가|금리|공시|환율|조회|인구|세입|내부 화면|statistics|data|prices?|rates?|indicators?|cpi|yield|inflation|統計",
    re.IGNORECASE,
)
UNSAFE = re.compile(
    r"로그인|신청|삭제|가입|로그아웃|결제|등록하기|login|logout|delete|register|subscribe|payment|checkout|remove|upload|update|insert|submitorder",
    re.IGNORECASE,
)
QUERY = re.compile(
    r"^(?:조회(?:하기)?|검색(?:하기)?|결과보기|search|query|view data|show results|apply filters)$",
    re.IGNORECASE,
)


def _menu_text(text):
    return re.sub(r"\s+", "", text).casefold()


def _score(view):
    if view.get("api"):
        return 4
    if any(re.search(r"\.(csv|tsv|xlsx?|zip)$", urlsplit(x["url"]).path, re.IGNORECASE) for x in view["downloads"]):
        return 3
    if any(t["category"] == "수치" for t in view["tables"]):
        return 2
    if view["downloads"] or view["period"]["units"] or view["products"]["options"]:
        return 1
    return 0


def discover(body):
    start = fs._page_url(body.get("url"))
    stages = [x.strip().casefold() for x in str(body.get("topic") or "")[:100].split(">") if x.strip()]
    terms = stages[-1].split() if stages else []
    queue = [(0, start, [])]
    seen = set()
    best = None
    deadline = time.monotonic() + 70
    while queue and len(seen) < 7 and time.monotonic() < deadline:
        queue.sort(key=lambda entry: entry[0], reverse=True)
        _, url, path = queue.pop(0)
        key = url.split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        try:
            focus = stages[min(len(path), len(stages) - 1)].split() if stages else []
            view = fs._read_view(url, "GET", None, focus)
        except ValueError:
            if not path:
                raise
            continue
        seen.add(view["url"].split("#")[0])
        score = _score(view)
        matches = sum(any(term in _menu_text(label) for label in path) for term in terms)
        rank = (matches == len(terms), score, matches)
        if best is None or rank > best[0]:
            best = rank, view, path
        if score >= 2 and (not terms or matches == len(terms)):
            break
        if len(path) >= 3:
            continue
        for menu in view["menus"] or view["more_menus"]:
            label, target = menu["label"], menu["action"]
            if menu["method"] != "GET" or fs._origin(target) != fs._origin(view["url"]):
                continue
            if UNSAFE.search(label + " " + target) or fs.contains_secret(label):
                continue
            if re.search(r"\.(?:pdf|docx?|hwp|xlsx?|csv|zip)(?:$|[?#])", target, re.IGNORECASE):
                continue
            hits = sum(term in _menu_text(label) for term in focus)
            if hits or SUBJECT.search(label):
                queue.append((hits * 10 + len(path), target, path + [label]))
    if not best:
        raise ValueError("공개 화면을 열지 못했습니다.")
    _, view, path = best
    view["trail"] = path
    view["route"] = [{"kind": "open", "label": "시작 화면", "url": start}]
    view["route"].extend({"kind": "menu", "label": name} for name in path)
    if path:
        view["route"][-1]["url"] = view["url"]
    view["notes"].insert(
        0,
        "자료 후보를 찾았습니다. 미리보기를 확인하세요."
        if _score(view) >= 2
        else "자료를 확정하지 못했습니다. 하위 메뉴를 선택하거나 조회 분석을 사용하세요.",
    )
    return view


def _failed_response(row):
    return any(str(row.get(key, "")).strip().isdigit() and
               re.fullmatch(r"[45]\d{2}", str(row[key]).strip())
               for key in ("statusCode", "status_code", "httpStatus", "http_status"))


def _numeric_records(value):
    if isinstance(value, dict):
        if _failed_response(value):
            return 0, [], []
        return max((_numeric_records(x) for x in value.values() if isinstance(x, (dict, list))), default=(0, [], []), key=lambda item: item[0])
    if not isinstance(value, list):
        return 0, [], []
    columns = []
    preview = []
    score = 0
    for row in value[:100]:
        if not isinstance(row, dict) or _failed_response(row):
            continue
        if any(
            not re.fullmatch(r"id|code|date|year|month|day|status|status_?code|http_?status|error_?code|count|total_?count|seq|page|no", key, re.IGNORECASE)
            and re.fullmatch(r"[+-]?[0-9,]+(?:\.\d+)?%?", str(x).strip())
            for key, x in row.items()
        ):
            if not score:
                columns = [k for k in row if len(k) <= 40 and not fs.contains_secret(k)][:6]
            if len(preview) < 6:
                preview.append([str(row[k])[:80] if isinstance(row.get(k), (int, float, str))
                                and not fs.contains_secret(str(row[k])) else "" for k in columns])
            score += 1
    return score, columns, preview


def _form_params(data):
    # requests encodes lists as repeated fields, including blank choices.
    fields = {}
    for key, value in parse_qsl(data, keep_blank_values=True, max_num_fields=1000):
        fields.setdefault(key, []).append(value)
    return fs._fields({k: v if len(v) > 1 else v[0] for k, v in fields.items()})


def _candidate(url, method, payload, media, data):
    if re.search(
        r"analytics|telemetry|tracking|heartbeat|autocomplete|suggestions?", urlsplit(url).path, re.IGNORECASE
    ):
        return None
    if media in {"text/plain", "text/html", "application/octet-stream"} and data.removeprefix(b"\xef\xbb\xbf").lstrip()[:1] in (b"{", b"["):
        media = "application/json"
    if fs._json_media(media):
        score, columns, preview = _numeric_records(json.loads(data))
    elif media == "text/html" and b"<table" in data.lower():
        from bs4 import BeautifulSoup
        if fs._firewall_block(data.decode("utf-8", "replace")):
            return None
        tables = fs._tables(BeautifulSoup(data, "html.parser"))
        if not tables or not any(re.fullmatch(r"[+-]?\d[\d,.]*%?", str(cell).strip())
                                 for row in tables[0]["rows"] for cell in row):
            return None
        score = 1
    elif fs._csv_media(media):
        score = int(bool(fs._plain_table(data[:8192]) and re.search(rb"\d", data)))
    else:
        return None
    if not score:
        return None
    if method == "GET":
        api = fs._response_request(url, method, None)
    elif isinstance(payload, dict):
        api = fs._response_request(url, method, {})
        api["json"] = fs._json_document(payload)
    else:
        api = fs._response_request(url, method, _form_params(payload))
    api["media"] = media
    if media == "text/html":
        api.update(table_selector=tables[0]["selector"], columns=tables[0]["headers"], preview=tables[0]["rows"])
    if fs._json_media(media):
        api["columns"] = columns
        api["preview"] = preview
    return score, api


def inspect_query(body):
    try:
        import requests  # noqa: F401
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise ValueError(
            "동적 조회 분석에는 현재 파이썬 환경에 playwright, requests 설치와 Chrome 또는 Edge가 필요합니다."
        ) from exc
    url = fs._page_url(body.get("url"))
    try:
        with sync_playwright() as pw:
            binary = next(
                (shutil.which(b) for b in ("chromium", "google-chrome", "msedge") if shutil.which(b)), None
            )
            options = {"executable_path": binary} if binary else {"channel": "msedge"}
            manual = body.get("interactive") is True
            if manual:
                options["headless"] = False
            try:
                browser = pw.chromium.launch(**options)
            except Error:
                try:
                    browser = pw.chromium.launch(channel="chrome", headless=not manual)
                except Error as exc:
                    raise ValueError("브라우저를 실행하지 못했습니다. Chrome 또는 Edge 설치를 확인하세요.") from exc
            try:
                initial = _observe(browser, url, body)
                if not body.get("verify") or manual:
                    return initial
                from .fetcher_assist import verify

                def observe(selection):
                    for context in browser.contexts:
                        context.close()
                    return _observe(browser, url, {**body, "report_choices":selection})

                return verify(initial, {**body["verify"],"selection":body.get("report_choices",{})}, observe)
            finally:
                browser.close()
    except Error as exc:
        raise ValueError(
            "브라우저에서 화면을 열거나 조회 조건을 적용하지 못했습니다. 공개 주소와 조회 조건을 확인하세요."
        ) from exc


class _DocumentMove(ValueError):
    """A redirect is followed only for the initial same-origin GET document."""


class _PublicReadError(ValueError):
    """Only safe, URL-free diagnostics may be shown in the wizard."""


def _read_public(url, method, data, headers):
    import requests

    with requests.Session() as session:
        session.trust_env = False
        with session.request(
            method, url, headers=headers, data=data, stream=True, allow_redirects=False, timeout=5
        ) as response:
            if response.status_code != 200:
                status = response.status_code
                if method == "GET" and status in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                    try:
                        next_url = fs._page_url(urljoin(url, response.headers["Location"]))
                    except ValueError:
                        next_url = ""
                    if next_url and fs._origin(next_url) == fs._origin(url) and not UNSAFE.search(next_url):
                        raise _DocumentMove(next_url)
                if 300 <= status < 400:
                    reason = "사이트가 다른 주소로 이동합니다. 이동 후의 공개 주소를 입력하세요."
                elif status in (401, 403):
                    reason = "접근이 제한됐습니다. 공개 자료 여부를 확인하세요."
                elif status == 429:
                    reason = "요청이 많습니다. 잠시 후 다시 시도하세요."
                elif status >= 500:
                    reason = "서버 또는 중계망 오류입니다. 잠시 후 다시 조회하세요."
                else:
                    reason = "공개 주소와 조회 조건을 확인하세요."
                raise _PublicReadError(f"HTTP {status} · {reason}")
            blob = bytearray()
            for chunk in response.iter_content(65536):
                blob.extend(chunk)
                if len(blob) > 4_000_000:
                    raise _PublicReadError("동적 응답이 4MB를 넘었습니다. 조회 기간을 줄여 주세요.")
            return response.headers.get("Content-Type", "application/octet-stream"), bytes(blob)


def _report_controls(page, selections):
    """Use browser-visible labels, including controls outside a named form."""
    if not isinstance(selections, dict):
        raise ValueError("조회 조건을 다시 선택하세요.")
    groups = {}
    controls = page.locator("select, input[type=radio], input[type=checkbox]")
    records = controls.evaluate_all("""els => els.slice(0,200).map((e,i) => {
        const label = e.labels?.[0]?.cloneNode(true);
        label?.querySelectorAll("select,input").forEach(c=>c.remove());
        const title = label?.textContent.trim() || e.getAttribute('aria-label') || e.title;
        const group = e.closest("fieldset")?.querySelector("legend")?.textContent.trim()
              || e.closest("tr")?.querySelector("th")?.textContent.trim();
        return {i, key:e.name || e.id, label:title || (e.nextSibling?.textContent || '').trim().slice(0,60),
            group, radio:e.type==='radio', check:e.type==='checkbox', multiple:e.multiple, name:e.name,
            checked:e.checked, value:e.value, disabled:e.disabled || !!e.closest('header,nav,footer,[hidden]'),
            options:Array.from(e.options || []).slice(0,250).filter(o=>!o.disabled)
                .map(o=>[o.value,o.text.trim(),o.selected])};
    })""")
    for rec in records:
        if rec["disabled"]:
            continue
        multi = rec["check"] or rec["multiple"]
        if rec["radio"] or rec["check"]:
            key = ("check:" if rec["check"] else "radio:") + (rec["name"] or "options")
            choices = [(rec["value"], rec["label"], rec["checked"])]
            title = rec.get("group") or ("항목" if multi else "조회 구분")
        else:
            choices = rec["options"]
            years = [o for o in choices if fs._option_year(o[1])]
            annual = bool(years) and not multi and len(years) >= len(choices) - 1
            key = ("year:" if annual else "select:") + (rec["key"] or str(rec["i"]))
            title = rec["label"] or rec.get("group") or ("회계연도" if annual else rec["key"] or "선택 항목")
            if annual:
                choices = years
        if fs.contains_secret(title) or re.search(r"로그인|약관|동의|개인정보|consent|agree|language|사이트 이동", title, re.I):
            continue
        for value, label, selected in choices:
            if (not label or not value or len(value) > 100 or len(label) > 100
                    or any(fs.contains_secret(x) or UNSAFE.search(x) for x in (key, label, value))):
                continue
            item = groups.setdefault(key, {"key": key, "label": title[:60], "multiple": multi,
                                           "options": [], "selected": [] if multi else ""})
            token = f'{rec["i"]}:{value}'
            item["options"].append({"token": token, "label": label, "value": value})
            if selected:
                if multi:
                    item["selected"].append(token)
                else:
                    item["selected"] = token
    for key, group in list(groups.items()):
        if not key.startswith("radio:"):
            continue
        group["radio"] = True
        if all(fs._option_year(opt["label"]) for opt in group["options"]):
            group["key"] = "year:" + key
            if group["label"] == "조회 구분":
                group["label"] = "연도"
    for group in groups.values():
        if group["key"].startswith("year:"):
            for option in group["options"]:
                option["year"] = fs._option_year(option["label"])
    groups = {g["key"]: g for g in groups.values()}
    if len(selections) > 40:
        raise ValueError("조회 조건을 40개 이하로 선택하세요.")
    for position, (key, selection) in enumerate(selections.items()):
        if position:
            groups = {g["key"]:g for g in _report_controls(page, {})}
        item = groups.get(key)
        if not item or item["multiple"] != isinstance(selection, list):
            raise ValueError("사이트의 조회 조건이 바뀌었습니다. 다시 이동하세요.")
        tokens = selection if item["multiple"] else [selection]
        options = {o["token"]: o for o in item["options"]}
        if any(not isinstance(t, str) or t not in options for t in tokens):
            raise ValueError("조회 조건을 다시 선택하세요.")
        if item.get("radio") or key.startswith("check:"):
            for token in (options if key.startswith("check:") else tokens):
                control = controls.nth(int(token.split(":")[0]))
                wanted = token in tokens
                if control.is_checked() != wanted:
                    if control.is_visible():
                        control.set_checked(wanted)
                    else:
                        control.evaluate("e => e.labels[0].click()")
                if control.is_checked() != wanted:
                    raise ValueError("조회 구분 선택에 실패했습니다.")
        else:
            control = controls.nth(int(next(iter(options)).split(":")[0]))
            control.select_option([options[t]["value"] for t in tokens])
        item["selected"] = selection
        if position == len(selections)-1:
            page.wait_for_timeout(300)
        elif not key.startswith("check:"):
            # Dependent option lists can be replaced asynchronously.
            page.wait_for_timeout(200)
    if selections:
        return _report_controls(page, {})
    return list(groups.values())


def _year_matches(candidate, year):
    def walk(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                yield from walk(child, f"{path}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from walk(child, f"{path}[{index}]")
        elif str(value) == year:
            yield path

    return [path for key in ("params", "json") for path in walk(candidate.get(key), key)] + [
        "url." + k for k, v in parse_qsl(urlsplit(candidate["url"]).query) if v == year]


def _observe(browser, url, body):
    import requests
    from playwright.sync_api import Error

    # The browser has no network. Python re-fetches only permitted resources
    # through the online worker's socket audit hook, never copying credentials.
    ctx = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    page = ctx.new_page()
    page.set_default_timeout(4000)
    captured = []
    post_notes = []
    failures = {}
    state = {"count": 0, "query": False, "bytes": 0}
    manual = body.get("interactive") is True
    deadline = time.monotonic() + (95 if manual else 38)

    def relay(route):
        req = route.request
        try:
            target = fs._page_url(req.url)
            if (
                fs._origin(target) != fs._origin(url)
                or UNSAFE.search(target)
                or req.resource_type not in {"document", "script", "stylesheet", "xhr", "fetch"}
                or req.method not in {"GET", "POST"}
                or state["count"] >= 60
                or state["bytes"] > 16_000_000
                or time.monotonic() > deadline
            ):
                return route.abort()
            payload = None
            data = None
            headers = {"User-Agent": "PyNote/1.0"}
            if re.search(
                r"(?:[?&])(?:sid|sessionid|session|access_key|signature|auth)=", target, re.IGNORECASE
            ):
                return route.abort()
            if req.method == "POST":
                path = urlsplit(target).path
                if state["query"]:
                    post_notes.append("POST 요청을 확인했지만 공개 수치 응답을 읽지 못했습니다.")
                if not (
                    state["query"]
                    and re.search(
                        "search|query|list|select|stats|lookup|inquiry|retrieve|statistics|readData|getData|getChart|getTable|listData", path, re.IGNORECASE
                    )
                ):
                    if state["query"]:
                        post_notes[-1] = "조회 전용 주소인지 확인되지 않아 POST 전송을 중단했습니다."
                    return route.abort()
                content_type = req.headers.get("content-type", "").split(";")[0].strip().lower()
                data = req.post_data or ""
                if len(data) > 20000 or fs.contains_secret(data):
                    return route.abort()
                if content_type == "application/json":
                    payload = fs._json_document(json.loads(data))
                    if not isinstance(payload, dict) or not payload:
                        return route.abort()
                elif content_type == "application/x-www-form-urlencoded":
                    _form_params(data)
                    payload = data
                else:
                    post_notes[-1] = "지원하지 않는 POST 본문입니다. JSON과 일반 폼을 지원합니다."
                    return route.abort()
                headers["Content-Type"] = content_type
                data = data.encode()
            state["count"] += 1
            mime, blob = _read_public(target, req.method, data, headers)
            state["bytes"] += len(blob)
            if req.resource_type in {"fetch", "xhr"} or (req.resource_type == "document" and req.method == "POST"):
                try:
                    item = _candidate(target, req.method, payload, mime.split(";")[0].lower(), blob)
                    if item:
                        captured.append((state["query"], *item))
                except (ValueError, RecursionError):
                    pass
        except _DocumentMove as move:
            if req.resource_type == "document" and req.frame == page.main_frame:
                failures["page"] = "다른 주소로 이동합니다. 최종 공개 주소를 확인하세요."
                failures["move"] = move.args[0]
            return route.abort()
        except (_PublicReadError, requests.RequestException) as exc:
            if isinstance(exc, _PublicReadError):
                reason = str(exc)
            elif isinstance(exc, requests.exceptions.SSLError):
                reason = "사이트의 HTTPS 인증서를 확인할 수 없습니다."
            elif isinstance(exc, requests.Timeout):
                reason = "서버 응답 대기 시간이 초과됐습니다."
            else:
                reason = "서버 연결에 실패했습니다. 공개 주소와 네트워크를 확인하세요."
            if req.resource_type == "document" and req.frame == page.main_frame:
                failures["page"] = "화면 열기 실패 · " + reason
            elif req.resource_type in {"xhr", "fetch"} and state["query"]:
                failures["api"] = "조회 요청 실패 · " + reason
            return route.abort()
        except (ValueError, OSError, RecursionError):
            return route.abort()
        return route.fulfill(status=200, content_type=mime, body=blob)

    ctx.route("**/*", relay)
    visited = set()
    while True:
        visited.add(url.split("#")[0])
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            break
        except Error as exc:
            target = failures.pop("move", None)
            if target and target.split("#")[0] not in visited and len(visited) < 4:
                failures.pop("page", None)
                # A cancelled Chromium navigation can still commit its internal error page.
                page.close()
                page = ctx.new_page()
                page.set_default_timeout(4000)
                url = target
                continue
            if "page" in failures:
                raise ValueError(failures["page"]) from exc
            raise
    page.wait_for_timeout(600)
    trail = []
    requested = [x.strip() for x in str(body.get("topic") or "")[:100].split(">") if x.strip()]
    for depth in range(0 if manual else 3):
        if requested and depth >= len(requested):
            break
        if not requested and (
            (depth > 0 and captured) or page.get_by_role("button", name=QUERY).count() or page.locator("table tr td").count()
        ):
            break
        label = requested[depth] if requested else ""
        if UNSAFE.search(label) or fs.contains_secret(label) or QUERY.fullmatch(label):
            break
        controls = page.locator("a, button, [role=menuitem], [role=tab], [onclick]")
        controls = controls.filter(has_text=re.compile(re.escape(label), re.IGNORECASE) if label else SUBJECT)
        choices = []
        for element in controls.all()[:20]:
            if not element.is_visible() or not element.is_enabled():
                continue
            name = " ".join(element.inner_text().split())
            if not name or len(name) > 70 or name in trail or UNSAFE.search(name) or fs.contains_secret(name):
                continue
            if QUERY.fullmatch(name):
                continue
            if element.evaluate("el => !!el.closest('form') && el.type === 'submit'"):
                continue
            choices.append((name, element))
        if not choices:
            break
        name, button = min(choices, key=lambda item: (item[0].casefold() != label.casefold(), len(item[0])))
        captured.clear()
        button.click()
        trail.append(name)
        page.wait_for_timeout(550)
    if manual:
        # Temporary, offline browser. Only the existing public relay may load resources.
        captured.clear()
        state["query"] = True
        finished = False
        while time.monotonic() < deadline - 5:
            if page.is_closed():
                raise ValueError("브라우저가 닫혔습니다. 다시 열어 조회한 뒤 선택 완료를 누르세요.")
            if page.evaluate("""() => {
                if (window.__pyNoteFinished) return true;
                if (!document.getElementById('pyNoteAccept')){
                    const btn=document.createElement('button');
                    btn.id='pyNoteAccept';
                    btn.type='button';
                    btn.textContent='조회 결과가 보이면 선택 완료';
                    btn.style.cssText='position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#005c50;color:white;padding:14px;border-radius:10px;font-size:16px;';
                    btn.onclick=e=>{if(e.isTrusted){window.__pyNoteFinished=true;btn.remove();}};
                    document.body.append(btn);
                }
                return false;
            }"""):
                finished = True
                break
            page.wait_for_timeout(350)
        if not finished:
            raise ValueError("선택 시간이 지났습니다. 다시 열어 조회 결과가 보이면 선택 완료를 누르세요.")
    fields = fs._fields(body.get("fields"))
    for control in page.locator("select[name], input[name]").all()[:80]:
        name = control.get_attribute("name")
        if name not in fields or not control.is_visible() or not control.is_enabled():
            continue
        kind = control.evaluate("e => e.type")
        value = fields[name]
        if kind in ("select-one", "select-multiple"):
            control.select_option(value)
        elif kind in ("text", "date", "month", "number", "search") and isinstance(value, str):
            control.fill(value)
        elif kind in ("radio", "checkbox"):
            picked = control.input_value() in (value if isinstance(value, list) else [value])
            if picked or kind == "checkbox":
                control.set_checked(picked)
    selections = body.get("report_choices", {})
    if selections:
        # Do not reuse an initial series when a control triggers its own request.
        captured.clear()
        state["query"] = True
    controls = _report_controls(page, selections)
    years = [o["year"] for group in controls if group["key"].startswith("year:")
             for o in group["options"] if o["token"] == group["selected"]]
    # Prefer the statistics form over the site-wide search button.
    buttons = page.get_by_role("button", name=QUERY).or_(page.get_by_role("link", name=QUERY))
    clicked = False
    targets = [] if manual else buttons.all()[:8]
    targets.sort(
        key=lambda button: button.evaluate("""el => {
        const form = el.closest('form');
        if (form?.querySelector('select, input[type=date], input[type=month], input[type=radio], input[type=checkbox]')) return 0;
        if (el.closest('header, nav, [role=search]')) return 2;
        return 1;
    }""")
    )
    for button in targets:
        if button.is_visible() and button.is_enabled():
            captured.clear()
            post_notes.clear()
            failures.pop("api", None)
            state["query"] = True
            button.click()
            clicked = True
            break
    queried = clicked or bool(selections) or manual
    # Allow a delayed XHR to arrive, then wait briefly for parallel series.
    for _ in range(16):
        page.wait_for_timeout(250)
        if any(item[0] == queried for item in captured):
            page.wait_for_timeout(550)
            break
    if "page" in failures:
        raise ValueError(failures["page"])
    html = page.content()
    if len(html) > fs.MAX_HTML:
        raise ValueError("분석할 화면이 너무 큽니다.")
    view = fs._view(html, fs._page_url(page.url))
    view["report_controls"] = controls
    view["interactive"] = manual
    view["probe_available"] = not manual
    view["query_clicked"] = clicked
    if queried and post_notes:
        view["post_notice"] = " ".join(dict.fromkeys(post_notes))
    view["trail"] = trail
    view["route"] = fs._clean_route(body.get("prior")) or [{"kind": "open", "label": "시작 화면", "url": url}]
    view["route"].extend({"kind": "menu", "label": name} for name in trail)
    if clicked:
        view["route"].append({"kind": "query", "label": "조회", "url": view["url"]})
    for field in (view["request"] or {}).get("fields", []):
        if field["name"] in fields and field["kind"] != "hidden":
            field["value"] = fields[field["name"]]
    view["api"] = None
    view["notes"] = []
    matching = [entry for entry in captured if entry[0] == queried]
    if not matching and "api" in failures:
        view["post_notice"] = failures["api"]
    if matching:
        view["query_on_change"] = bool(selections) and not clicked
        view.pop("post_notice", None)
        options = []
        for _, _, candidate in sorted(matching, key=lambda entry: entry[1], reverse=True):
            if candidate not in options:
                options.append(candidate)
        if manual:
            # Keep the last request per response schema, not a stale initial selection.
            latest = {}
            for _, _, candidate in matching:
                key = (candidate["method"],candidate["url"],tuple(candidate.get("columns",[])))
                latest[key] = candidate
            options = list(reversed(list(latest.values())))
        if years:
            for candidate in options:
                candidate["year_fields"] = {year: paths for year in years
                                             if (paths := _year_matches(candidate, year))}
        options.sort(key=lambda candidate: (
            bool(years) and not candidate.get("year_fields"),
            not fs._json_media(candidate.get("media", "")),
        ))
        view["candidates"] = options[:10]
        api = options[0]
        fs._set_api(view, api)
        view["capture"] = True
        view["notes"].insert(
            0,
            ("조회 후" if queried else "화면 로드 중")
            + f" 수치 API 후보 {len(options)}건을 확인했습니다. 요청 조건을 검토하세요.",
        )
    else:
        view["notes"].append(
            "조회 후 수치 API를 확인하지 못했습니다."
            if clicked
            else "조회 버튼과 수치 API를 찾지 못했습니다."
        )
        if view["tables"]:
            view["notes"].append("동적 표는 브라우저 없이 다시 조회할 수 있는지 확인하세요.")
    return view
