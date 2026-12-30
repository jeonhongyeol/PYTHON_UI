"""Build acquisition code from public page inspection and selected controls."""
import ast
import ipaddress
import json
from calendar import monthrange
import inspect
from textwrap import dedent, indent
import re
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

from app.safety import contains_secret

MAX_HTML = 3_000_000
_COOKIES = None
_KR_SITE = {"go.kr", "or.kr", "co.kr", "ac.kr", "ne.kr", "re.kr", "pe.kr", "hs.kr", "ms.kr", "es.kr", "sc.kr", "kg.kr"}
MAX_CALLS = 500
MAX_OPTIONS = 250
UNIT_ORDER = ("y", "q", "m", "w", "d")
UNIT_LABELS = {"y": "년", "q": "분기", "m": "월", "w": "주", "d": "일"}
LABEL_UNITS = {label: key for key, label in UNIT_LABELS.items()}
FREQ_CODE = {"y": "A", "q": "Q", "m": "M", "w": "W", "d": "D"}
FREQ_UNIT = {code: unit for unit, code in FREQ_CODE.items()}
FREQ_LABEL = {"A": "년", "Q": "분기", "M": "월", "W": "주", "D": "일"}
FREQ_SKIP = {"W"}
FREQ_DEFAULT = ("A", "M", "D")
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}\Z")
PERIOD_FIELDS = {
    "by": "from_year", "ay": "to_year",
    "bq": "from_quarter", "aq": "to_quarter",
    "bm": "from_month", "am": "to_month",
    "bw": "from_week", "aw": "to_week",
    "bd": "from_day", "ad": "to_day",
}
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.$-]{0,180}\Z")
QUERY = re.compile(r"\$?[A-Za-z_][A-Za-z0-9_.-]{0,40}\Z")
JOB = re.compile(r"[A-Za-z가-힣_][A-Za-z0-9가-힣_]{0,40}\Z")
LOAD_MENU = re.compile(
    r"loadMenu\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*\)")
SPAN = re.compile(
    r"cont_nm\s*==\s*['\"]([ymwqd])['\"][\s\S]{0,500}?flag_(month|day)\s*>\s*(\d+)", re.I)


def screen(body):
    if not isinstance(body, dict):
        raise ValueError("요청 형식을 확인하세요.")
    phase = body.get("phase")
    if phase in {"discover", "inspect_query"}:
        from .fetcher_discovery import discover, inspect_query
        return (discover if phase == "discover" else inspect_query)(body)
    if phase == "open":
        html = body.get("html")
        url = _page_url(body.get("url") or "https://example.com/page")
        if isinstance(html, str) and html.strip():
            if len(html) > MAX_HTML:
                raise ValueError("화면이 너무 깁니다.")
            return _attach_route(_view(html, url), body)
        if body.get("quick_menu") is True:
            return _attach_route(_quick_menu(url), body)
        return _attach_route(_read_view(url, "GET", None), body)
    if phase == "query":
        url = _page_url(body.get("url"))
        method = str(body.get("method") or "GET").upper()
        if method not in {"GET", "POST"}:
            raise ValueError("조회 방식을 확인하세요.")
        if method == "GET" and body.get("quick_menu") is True:
            return _attach_route(_quick_menu(_get_target(url, _fields(body.get("fields")))), body)
        return _attach_route(_read_view(url, method, _fields(body.get("fields"))), body)
    if phase == "screen":
        return _generate(body)
    if phase == "valid":
        return _valid(body)
    raise ValueError("화면 단계를 확인하세요.")


def _page_url(url):
    if not isinstance(url, str):
        raise ValueError("화면 주소를 확인하세요.")
    text = url.strip().replace(" ", "%20")
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("http 또는 https 화면 주소만 불러옵니다.")
    host = parts.hostname.rstrip(".").lower()
    if ("." not in host and ":" not in host) or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("로컬 주소는 불러오지 않습니다.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if (ip and (not ip.is_global or ip.is_multicast)) or (ip is None and re.fullmatch(r"[0-9.]+", host)):
        raise ValueError("로컬 주소는 불러오지 않습니다.")
    if contains_secret(parts.path) or any(contains_secret(key) or contains_secret(value)
                                            for key, value in parse_qsl(parts.query)):
        raise ValueError("주소에 인증값을 넣을 수 없습니다.")
    if len(text) > 2000 or re.search(r"[\s\\]", text):
        raise ValueError("화면 주소를 확인하세요.")
    return _plain_url(parts)


def _quick_menu(url):
    """Return the first response without speculative requests or a browser retry."""
    import urllib.error

    try:
        html, final, media, attachment = _fetch_once(url, "GET", None, timeout=5)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ValueError(f"메뉴 조회 실패 (HTTP {exc.code})") from exc
    except OSError as exc:
        raise ValueError("메뉴 서버 연결이 지연되거나 실패했습니다.") from exc
    if _firewall_block(html) or _challenge_shell(html):
        raise ValueError("공개 화면 대신 접근 제한 안내가 표시됐습니다.")
    if attachment or media in _FILE_MEDIA or _api_media(media) or _xml_media(media):
        view = _view("", final)
        request = {**_response_request(final, "GET", None), "media": media}
        if _json_media(media):
            _set_api(view, request)
        else:
            if _file_tail(final).lower().endswith(".xlsx"):
                request["workbook"] = True
            view["downloads"] = [{"label": "응답 파일", **request}]
        return view
    return _view(html, final)


class _StopRetry(ValueError):
    """A browser retry would repeat a server refusal or an exhausted gateway request."""


def _read_view(url, method, fields, focus=()):
    try:
        return _http_view(url, method, fields, focus)
    except _StopRetry:
        raise
    except ValueError:
        recovered = _das_recover(url, method, fields, focus)
        if recovered is not None:
            return recovered
        raise


def _http_view(url, method, fields, focus=()):
    html, final, content_type, attachment = _fetch(url, method, fields)
    if _firewall_block(html):
        raise ValueError("웹 방화벽이 화면을 차단했습니다. 원본 데이터가 없어 입수를 중단했습니다.")
    sheet_api = _houstat_sheet(html, final) if html and method == "GET" and not fields else None
    molit_page = bool(html and method == "GET" and not fields and _molit_sheet(html))
    if method == "GET" and not fields:
        html, final, content_type, attachment = _follow_client(html, final, content_type, attachment)
        molit_page = molit_page or bool(html and _molit_sheet(html))
    is_api = _api_media(content_type)
    is_file = attachment or content_type in _FILE_MEDIA or _xml_media(content_type)
    if (html and not is_api and not is_file and method == "GET" and not fields
            and _challenge_shell(html) and _file_tail(final)):
        blob, media = _browser_file(final)
        if blob and media:
            html, content_type, attachment, is_file = "", media, True, True
    view = _view("" if is_api or is_file else html, final, focus)
    if html and not is_api and not is_file:
        view = _attach_frame(view, html, final)
    if (html and not is_api and not is_file and method == "GET" and not fields
            and (
                _challenge_shell(html)
                or (_app_shell(html) and not any(
                    view.get(key) for key in ("request", "tables", "downloads", "api")))
            )):
        rendered = _render_html(final)
        if (rendered and rendered != html and not _challenge_shell(rendered)
                and (not _app_shell(rendered) or re.search(r"<(?:table|form)\b", rendered, re.I))):
            html = rendered
            view = _view(html, final, focus)
            view = _attach_frame(view, html, final)
            view["notes"].insert(0, "브라우저에서 그린 화면의 메뉴와 파일을 읽습니다.")
            view["downloads"] = _mark_browser_files(view.get("downloads") or [])
        elif _challenge_shell(html) or _challenge_shell(rendered or ""):
            raise ValueError("보안 확인 화면이 메뉴와 파일을 가렸습니다. 잠시 후 다시 조회하세요.")
    if html and not any(view.get(key) for key in ("request", "tables", "menus", "downloads", "api")):
        if re.search(r"오류가 발생했습니다|잠시 후에 다시 시도", html):
            raise ValueError("기관이 오류 안내 화면을 반환했습니다. 잠시 후 다시 조회하세요.")
    if view["period"]["units"] and not view["period"]["spans"]:
        # Some forms document their range limits in a same-origin script.
        limits = _limits_text(html, final)
        view["period"]["spans"] = _period(view["request"]["fields"], limits)["spans"]
    if is_file or is_api:
        result = {**_response_request(final, method, fields), "media": content_type}
        if _csv_media(content_type) and re.match(
                r"\A\ufeff?[\w .-]+,[\w .-]+\r?\n\d{4}-\d{2}-\d{2},[^,\r\n]*\r?\n", html):
            result["dated_pair"] = True
        if is_file and not (_json_media(content_type) or is_api and result["params"]):
            view["downloads"] = [{"label": "응답 파일", **result}]
            if attachment and not html:
                view["downloads"][0]["browser"] = True
        else:
            _set_api(view, result)
    elif html:
        hinted = view.pop("api", None)
        candidate = _advertised_api(html, final)
        if hinted and hinted.get("embed") == "json":
            view["api"] = hinted
            view["notes"] = [note for note in view["notes"] if "JSON 주소 후보" not in note]
            view["notes"].insert(0, "화면 JSON의 숫자 기록을 읽습니다.")
            candidate = None
        elif not candidate and hinted:
            query = urlencode(hinted["params"], doseq=True)
            candidate = hinted["url"] + ("?" + query if query else "")
        if candidate:
            try:
                _, endpoint, media, _ = _fetch(candidate, "GET", None)
                if _api_media(media) and _origin(endpoint) == _origin(final):
                    _set_api(view, {**_response_request(endpoint, "GET", None), "media": media})
                else:
                    view["notes"].append("화면에 표시된 주소에서 API 응답을 확인하지 못했습니다.")
            except ValueError:
                view["notes"].append("화면에 표시된 API를 확인하지 못했습니다.")
        drew_table = False
        if (method == "GET" and not fields and not view.get("api")
                and not _file_downloads(view.get("downloads") or [])
                and (_wants_rendered_files(html, view) or _blank_script_labels(html)
                     or _wants_rendered_table(html, view) or _wants_filled_downloads(html, view)
                     or _wants_sheet_table(html, view))):
            rendered = _render_html(final)
            if rendered and rendered != html and not _challenge_shell(rendered):
                had_tables = bool(view.get("tables"))
                html = rendered
                view = _view(html, final, focus)
                view = _attach_frame(view, html, final)
                view["notes"].insert(0, "브라우저에서 그린 화면의 메뉴와 파일을 읽습니다.")
                hinted = view.pop("api", None)
                view["downloads"] = _published_files(view.get("downloads") or [], final)
                drew_table = bool(view.get("tables")) and not had_tables
        if not view.get("downloads"):
            scripted = _script_downloads(html, final)
            if scripted:
                view["downloads"] = scripted
                view["notes"] = [note for note in view["notes"] if "메뉴를 누르면" not in note]
                view["notes"].insert(0, "화면 스크립트가 파일 주소를 만듭니다. 그 파일을 받아 CSV로 저장합니다.")
        if (method == "GET" and not fields and not view.get("downloads")
                and html and _sheet_button(html) and not molit_page and not _molit_sheet(html)):
            clicked = _button_downloads(final)
            if clicked:
                view["downloads"] = clicked
                view["notes"] = [note for note in view["notes"] if "메뉴를 누르면" not in note]
                view["notes"].insert(0, "화면의 받기 단추가 여는 파일을 찾았습니다. 그 파일을 받아 CSV로 저장합니다.")
        view["downloads"] = _published_files(view.get("downloads") or [], final)
        if (method == "GET" and not fields and html and "statEasySheet" in html and "downXLS" in html
                and not any("down2Excel" in str(item.get("url") or "") for item in view.get("downloads") or [])):
            found = _houstat_downloads(final or url)
            if found:
                view["downloads"] = found + list(view.get("downloads") or [])
                view["notes"] = [note for note in view["notes"] if "메뉴를 누르면" not in note]
                view["notes"].insert(0, "시트 XLS 단추가 여는 엑셀을 찾았습니다. 그 파일을 받아 CSV로 저장합니다.")
        if (method == "GET" and not fields and (molit_page or _molit_sheet(html))
                and not any("Down2Excel" in str(item.get("url") or "") for item in view.get("downloads") or [])):
            found = _molit_downloads(final or url)
            if found:
                view["downloads"] = found + list(view.get("downloads") or [])
                view["notes"] = [note for note in view["notes"] if "메뉴를 누르면" not in note]
                view["notes"].insert(0, "파일 다운로드의 엑셀 단추가 여는 엑셀을 찾았습니다. 그 파일을 받아 CSV로 저장합니다.")
        if (drew_table and view.get("tables") and not _file_downloads(view.get("downloads") or [])
                and view.get("via") != "selenium"):
            view["via"] = "selenium"
            view["notes"].insert(0, "브라우저가 그린 공개 표를 das_common으로 읽습니다.")
        if view["downloads"] and not any("파일 주소" in note for note in view.get("notes") or []):
            view["notes"] = [note for note in view["notes"] if "메뉴를 누르면" not in note and "결과 표" not in note]
            view["notes"].insert(0, "파일 주소를 찾았습니다. 파라미터만 바꿔 받고 CSV로 저장합니다.")
        elif not view["downloads"]:
            view["notes"] = [note for note in view["notes"] if "파일 주소를 찾았습니다" not in note]
            if view.get("menus") and not any("메뉴를 누르면" in note for note in view["notes"]):
                view["notes"].insert(0, "메뉴를 누르면 해당 화면을 불러옵니다.")
        if html and not is_api and not is_file and method == "GET" and not fields:
            loaded = _view_menus(html, final)
            if loaded:
                seen = {item.get("action") for item in view.get("menus") or []}
                menus = list(view.get("menus") or [])
                for item in loaded:
                    if item["action"] in seen:
                        continue
                    seen.add(item["action"])
                    menus.append(item)
                view["menus"] = menus[:80]
                if not view.get("downloads") and not any("메뉴를 누르면" in note for note in view.get("notes") or []):
                    view["notes"].insert(0, "메뉴를 누르면 해당 화면을 불러옵니다.")
        if (method == "GET" and not fields and not view.get("api") and not view.get("downloads")
                and _template_tables(view)):
            endpoint = _capture_json(view.get("table_url") or final)
            if endpoint and _same_site(endpoint, final):
                _set_api(view, {**_response_request(endpoint, "GET", None), "media": "application/json"})
                view["notes"].insert(0, "화면 스크립트가 부르는 공개 API를 읽습니다.")
        if (method == "GET" and not fields and html and not view.get("downloads")
                and (_eurostat_browser(html, final) or (
                    _script_shell(html)
                    and not any(view.get(key) for key in ("request", "tables", "menus", "downloads", "api"))))):
            rendered = _render_html(final)
            if rendered and rendered != html and not _challenge_shell(rendered):
                html = rendered
                view = _view(html, final, focus)
                view = _attach_frame(view, html, final)
                view["notes"].insert(0, "브라우저에서 그린 화면의 메뉴와 파일을 읽습니다.")
                view["downloads"] = _published_files(view.get("downloads") or [], final)
                if view.get("tables") and not _file_downloads(view.get("downloads") or []):
                    view["via"] = "selenium"
                    view["notes"].insert(0, "브라우저가 그린 공개 표를 das_common으로 읽습니다.")
                elif view.get("downloads"):
                    view["notes"].insert(0, "파일 주소를 찾았습니다. 파라미터만 바꿔 받고 CSV로 저장합니다.")
        if (method == "GET" and not fields and not view.get("downloads")
                and html and _sheet_button(html) and not molit_page and not _molit_sheet(html)):
            clicked = _button_downloads(final)
            if clicked:
                view["downloads"] = _published_files(clicked, final)
                view["notes"] = [note for note in view["notes"] if "메뉴를 누르면" not in note]
                view["notes"].insert(0, "화면의 받기 단추가 여는 파일을 찾았습니다. 그 파일을 받아 CSV로 저장합니다.")
        if method == "GET" and not fields:
            tree = _kosis_tree_menus(final or url) or _labor_tree_menus(final or url)
            if tree:
                seen = {item.get("action") for item in tree}
                menus = tree + [item for item in (view.get("menus") or []) if item.get("action") not in seen]
                view["menus"] = menus[:80]
                if not view.get("downloads") and not any("메뉴를 누르면" in note for note in view.get("notes") or []):
                    view["notes"].insert(0, "메뉴를 누르면 해당 화면을 불러옵니다.")
            if not view.get("downloads"):
                found = _kosis_table_downloads(url, final)
                if found:
                    view["downloads"] = found
                    view["notes"] = [note for note in view.get("notes") or [] if "메뉴를 누르면" not in note]
                    view["notes"].insert(0, "통계표 받기 화면에서 CSV를 만듭니다. 그 파일을 받아 저장합니다.")
            if not view.get("downloads") and html and _epsis_sheet(html, final or url):
                found = _epsis_downloads(html, final or url)
                if found:
                    view["downloads"] = found
                    view["notes"] = [note for note in view.get("notes") or [] if "메뉴를 누르면" not in note]
                    view["notes"].insert(0, "엑셀과 CSV 단추가 격자 값을 파일로 만듭니다. 같은 조회 값을 받아 CSV로 저장합니다.")
            if html and _oecd_explorer(final or url):
                topics = _oecd_topics(html, final or url)
                if topics:
                    seen = {item.get("action") for item in topics}
                    menus = topics + [item for item in (view.get("menus") or []) if item.get("action") not in seen]
                    view["menus"] = menus[:80]
                    if not view.get("downloads") and not any("메뉴를 누르면" in note for note in view.get("notes") or []):
                        view["notes"].insert(0, "메뉴를 누르면 해당 화면을 불러옵니다.")
                if not view.get("downloads") and urlsplit(final or url).path.startswith("/vis"):
                    found = _oecd_downloads(final or url)
                    if found:
                        view["downloads"] = found
                        view["notes"] = [note for note in view.get("notes") or [] if "메뉴를 누르면" not in note]
                        view["notes"].insert(0, "Download 단추가 여는 CSV를 찾았습니다. 그 파일을 받아 저장합니다.")
            if not view.get("downloads") and html and _data_go_file(html, final or url):
                found = _data_go_downloads(html, final or url)
                if found:
                    view["downloads"] = found
                    view["notes"] = [note for note in view.get("notes") or [] if "메뉴를 누르면" not in note]
                    view["notes"].insert(0, "다운로드 단추가 파일 주소를 만듭니다. 그 파일을 받아 CSV로 저장합니다.")
            if not view.get("downloads") and html and _kamis_sheet(html, final or url):
                rendered = _render_html(final or url)
                if (rendered and rendered != html and not _challenge_shell(rendered)
                        and _kamis_sheet(rendered, final or url)):
                    html = rendered
                    view = _view(html, final or url, focus)
                    view = _attach_frame(view, html, final or url)
                found = _kamis_downloads(html, final or url)
                if found:
                    view["downloads"] = found
                    view["notes"] = [note for note in view.get("notes") or [] if "메뉴를 누르면" not in note]
                    view["notes"].insert(0, "엑셀 단추가 화면 표를 파일로 만듭니다. 같은 표 값을 받아 CSV로 저장합니다.")
    if html and not is_api and not is_file:
        loaded = _trade_menus(html, final or url)
        if loaded:
            view["menus"] = loaded[:80]
            view["more_menus"] = []
            if not view.get("downloads") and not any("메뉴를 누르면" in note for note in view.get("notes") or []):
                view["notes"].insert(0, "메뉴를 누르면 해당 화면을 불러옵니다.")
        if not view.get("api") and not view.get("tables"):
            api = _trade_query(html, final or url)
            if api:
                _set_api(view, api)
        if sheet_api and not view.get("api"):
            _set_api(view, sheet_api)
            view["capture"] = True
        elif html and not view.get("api"):
            api = _houstat_sheet(html, final or url)
            if api:
                _set_api(view, api)
                view["capture"] = True
    # A result page may omit the form that produced it.
    if method == "POST" or fields is not None:
        view["submitted"] = {"url": url, "method": method, "fields": fields or {}}
    if view.get("downloads"):
        view["downloads"] = _mark_blocked_books(view.get("downloads") or [], final or url)
        if any(item.get("browser") for item in view["downloads"]):
            view.setdefault("notes", [])
            view["notes"].insert(0, "요청이 막힌 엑셀은 das_common 브라우저로 받습니다.")
    return view


_FILE_MEDIA = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
    "application/vnd.oasis.opendocument.spreadsheet",
    "application/zip",
    "application/x-zip-compressed",
}


def _file_tail(url, params=None):
    """경로나 조회 값 끝에 있는 파일 이름을 돌려줍니다."""
    parts = urlsplit(str(url or ""))
    name = unquote(parts.path.rsplit("/", 1)[-1])
    if re.search(r"\.(?:xlsx?|ods|csv|tsv|xml|zip|7z)$", name, re.I):
        return name
    values = []
    if isinstance(params, dict):
        for value in params.values():
            values.extend(value if isinstance(value, list) else [value])
    values.extend(value for _, value in parse_qsl(parts.query, keep_blank_values=True))
    for value in values:
        tail = unquote(str(value or "")).split("?", 1)[0].rsplit("/", 1)[-1]
        if re.search(r"\.(?:xlsx?|ods|csv|tsv|xml|zip)$", tail, re.I):
            return tail
    return name


def _hint_media(download):
    """확장자 없는 주소도 조회 값이나 파일 이름으로 CSV·ZIP·엑셀을 가립니다."""
    if not isinstance(download, dict):
        return ""
    hint = ""
    for key, value in (download.get("params") or {}).items():
        if str(key).lower() in {"filetype", "format", "fileformat", "type", "download", "output"} and re.fullmatch(
                r"csv|tsv|xml|zip|ods|xlsx?|sdmx|sdmx-csv", str(value or ""), re.I):
            hint = str(value).lower()
            break
    path = _file_tail(download.get("url"), download.get("params")).lower()
    label = str(download.get("label") or "")
    bare = "." not in path
    plain = not re.search(r"\.(?:xlsx?|ods|csv|tsv|xml|zip)$", path, re.I)
    address = urlsplit(str(download.get("url") or "")).path
    if hint == "zip" or path.endswith(".zip") or plain and re.search(
            r"(?<![a-z])zip(?![a-z])", label, re.I):
        return "application/zip"
    if hint in {"csv", "sdmx-csv"} or path.endswith(".csv") or bare and re.search(
            r"(?<![a-z])csv(?![a-z])", f"{label} {address}", re.I):
        return "text/csv"
    if hint == "tsv" or path.endswith(".tsv"):
        return "text/tab-separated-values"
    if hint in {"xml", "sdmx"} or path.endswith(".xml") or bare and re.search(
            r"(?<![a-z])xml(?![a-z])", label, re.I):
        return "application/xml"
    if hint == "xlsx" or path.endswith(".xlsx") or bare and re.search(
            r"xlsx|(?<![a-z])excel(?![a-z])|엑셀", label, re.I):
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if hint == "xls" or path.endswith(".xls") or bare and re.search(
            r"(?<![a-z])xls(?![a-z])", label, re.I):
        return "application/vnd.ms-excel"
    if hint == "ods" or path.endswith(".ods") or bare and re.search(
            r"(?<![a-z])ods(?![a-z])", label, re.I):
        return "application/vnd.oasis.opendocument.spreadsheet"
    return ""


def _csv_media(media):
    return media in {"text/csv", "application/csv", "text/tab-separated-values"} or (
        isinstance(media, str) and media.endswith("+csv"))


def _download_media(url, media):
    """파일 이름만 있고 형식이 비어 있으면 확장자로 CSV·엑셀·XML·ZIP을 가립니다."""
    if media not in {"", "application/octet-stream", "binary/octet-stream", "application/download"}:
        return media
    path = urlsplit(str(url or "")).path.lower()
    if path.endswith(".csv"):
        return "text/csv"
    if path.endswith(".tsv"):
        return "text/tab-separated-values"
    if path.endswith(".xml"):
        return "application/xml"
    if path.endswith(".zip"):
        return "application/zip"
    if path.endswith(".7z"):
        return "application/x-7z-compressed"
    if path.endswith(".xlsx"):
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if path.endswith(".xls"):
        return "application/vnd.ms-excel"
    if path.endswith(".ods"):
        return "application/vnd.oasis.opendocument.spreadsheet"
    return media


def _xml_media(media):
    return media in {"application/xml", "text/xml"} or (
        isinstance(media, str) and media.endswith("+xml"))


def _plain_table(sample):
    # Some agencies label a CSV or TSV download as plain text.
    if sample.lstrip()[:1] in {b"<", b"{", b"["}:
        return None
    text = sample.decode("utf-8-sig", "replace")
    if text and not text.endswith(("\n", "\r")):
        text = text.rsplit("\n", 1)[0]
    lines = [line for line in text.splitlines() if line.strip()][:4]
    if len(lines) < 2:
        return None
    for delimiter, media in (("\t", "text/tab-separated-values"), (";", "text/csv"), (",", "text/csv"), ("|", "text/csv")):
        counts = [line.count(delimiter) for line in lines]
        if min(counts) >= 1 and max(counts) == min(counts):
            return media
    return None


def _api_media(media):
    return _csv_media(media) or _json_media(media)


def _json_media(media):
    return media == "application/json" or media.endswith("+json")


def _plain_url(parts):
    """기본 포트와 빈 포트는 빼고 주소를 다시 만듭니다."""
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    default = 443 if parts.scheme == "https" else 80
    netloc = host if port in (None, default) else f"{host}:{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _document_query(query):
    """확장자 없이 문서를 내려 주는 조회인지 봅니다."""
    for key, value in parse_qsl(query or "", keep_blank_values=True):
        name = key.lower()
        text = (value or "").lower()
        if text == "downloadresources" and (name == "ln" or name.endswith("_ln")):
            return True
        if text == "document" and name.endswith("javax.faces.resource"):
            return True
        if name == "downloadfile" and text.startswith("filetype"):
            return True
    return False


def _origin(url):
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = None
    return parts.scheme, parts.hostname, port or (443 if parts.scheme == "https" else 80)


def _site(host):
    labels = (host or "").lower().rstrip(".").split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in _KR_SITE:
        return ".".join(labels[-3:])
    if len(labels) >= 2:
        return ".".join(labels[-2:])
    return host or ""


def _same_site(left, right):
    return _site(urlsplit(left).hostname) == _site(urlsplit(right).hostname)


def _linked_database(url):
    """통계 포털이 다른 호스트의 PX-Web 데이터베이스로 안내하면 그 메뉴를 엽니다."""
    return "/pxweb/" in urlsplit(url).path.lower()


def _menu_host(target, page, label=""):
    if _same_site(target, page) or _linked_database(target):
        return True
    # 기관 첫 화면이 다른 호스트의 통계 누리집으로 안내하면 그 메뉴를 엽니다.
    return bool(re.search(r"통계|statist", str(label or ""), re.I))


def _document_base(html, url):
    """화면이 기준 주소를 따로 두면 상대 주소를 그 기준으로 풉니다."""
    match = re.search(r"""<base\b[^>]*\bhref\s*=\s*['"]([^'"]+)['"]""", html or "", re.I)
    if not match:
        return url
    try:
        return _page_url(urljoin(url, match.group(1).strip()))
    except ValueError:
        return url


def _cookie_jar():
    global _COOKIES
    import http.cookiejar

    if _COOKIES is None:
        _COOKIES = http.cookiejar.CookieJar()
    return _COOKIES


def _browser_gate(html, start):
    """브라우저 확인 조건 안의 이동은 바로 따라가지 않습니다."""
    head = (html or "")[max(0, start - 240):start]
    found = list(re.finditer(r"\bif\s*\(", head, re.I))
    if not found:
        return False
    return bool(re.search(
        r"\bfalse\b|matchMedia|userAgent|Internet Explorer|not_supported|not_mobile",
        head[found[-1].start():], re.I))


def _eurostat_browser(html, url):
    """유로스타트 데이터 브라우저는 첫 HTML에 받기 목록이 없습니다."""
    parts = urlsplit(str(url or ""))
    host = (parts.hostname or "").lower()
    return (host == "ec.europa.eu" or host.endswith(".ec.europa.eu")) and parts.path.startswith(
        "/eurostat/databrowser/") and "ui-view" in (html or "")


def _client_target(html, base):
    if not html or len(html) > 12000:
        return None
    found = []
    gated = False
    for match in re.finditer(
            r"""<meta[^>]+http-equiv=["']?refresh["']?[^>]*content=["'][^"']*url=([^"'>\s]+)""", html, re.I):
        found.append(match.group(1))
    for match in re.finditer(
            r"""(?:(?:document|window|top)\.)?location(?:\.href)?\s*=\s*["']([^"']+)["']""", html, re.I):
        if _browser_gate(html, match.start()):
            gated = True
            continue
        found.append(match.group(1))
    for match in re.finditer(
            r"""(?:(?:document|window|top)\.)?location\.replace\(\s*["']([^"']+)["']""", html, re.I):
        if _browser_gate(html, match.start()):
            gated = True
            continue
        found.append(match.group(1))
    assigned = dict(re.findall(r"""(?:var|let|const)\s+(\w+)\s*=\s*["']([^"']+)["']""", html))
    for match in re.finditer(r"""(?:(?:document|window|top)\.)?location(?:\.href)?\s*=\s*(\w+)\b""", html):
        if match.group(1) in assigned and not _browser_gate(html, match.start()):
            found.append(assigned[match.group(1)])
        elif match.group(1) in assigned:
            gated = True
    posted = set()
    loose = dict(re.findall(r"""(\w+)\s*=\s*["']([^"']+)["']""", html))
    for match in re.finditer(r"""\.open\(\s*["']POST["']\s*,\s*([^,\)]+)""", html, re.I):
        arg = match.group(1).strip()
        if arg[:1] in "\"'":
            posted.add(arg.strip("\"'"))
        elif arg in loose:
            posted.add(loose[arg])
    if not found and gated:
        return None
    if not found:
        for match in re.finditer(r"""["'](/[A-Za-z0-9_./-]{2,})["']""", html):
            path = match.group(1)
            if path.lower().endswith((
                    ".js", ".css", ".png", ".gif", ".jpg", ".ico", ".svg", ".woff", ".woff2",
                    ".ttf", ".map", "manifest.json")):
                continue
            if "/assets/" in path.lower() or path.lower().startswith("/assets"):
                continue
            # 화면 스크립트가 POST로 보내는 주소는 메뉴 화면이 아닙니다.
            if path in posted:
                continue
            found.append(path)
    chosen = None
    for raw in found:
        if "error" in raw.lower() or "browser.html" in raw.lower():
            continue
        try:
            target = _page_url(urljoin(base, raw.strip()))
        except ValueError:
            continue
        host = urlsplit(target).hostname or ""
        if host.startswith(("m.", "dev", "mobile.")):
            continue
        if target.rstrip("/") != base.rstrip("/"):
            chosen = target
    if chosen is None and "index.do" in html and re.search(r"location\.href\s*=", html):
        try:
            target = _page_url(urljoin(base if base.endswith("/") else base + "/", "index.do"))
        except ValueError:
            target = None
        if target and target.rstrip("/") != base.rstrip("/"):
            chosen = target
    return chosen


def _follow_client(html, final, content_type, attachment):
    if attachment or _api_media(content_type) or content_type in _FILE_MEDIA or _xml_media(content_type):
        return html, final, content_type, attachment
    seen = {final}
    for _ in range(4):
        view = _view(html, final)
        if any(view.get(key) for key in ("request", "tables", "downloads", "api", "menus", "more_menus")):
            break
        target = _client_target(html, final)
        if not target or target in seen:
            break
        seen.add(target)
        try:
            html, final, content_type, attachment = _fetch(target, "GET", None)
        except ValueError:
            break
        if attachment or _api_media(content_type) or content_type in _FILE_MEDIA or _xml_media(content_type):
            break
    return html, final, content_type, attachment


def _advertised_api(html, base):
    from bs4 import BeautifulSoup

    endpoints = set()
    for link in BeautifulSoup(html, "html.parser").select("link[rel~=alternate][type][href], a[rel~=alternate][type][href]"):
        if not _api_media(link["type"].partition(";")[0].strip().lower()):
            continue
        try:
            candidate = _page_url(urljoin(base, link["href"]))
            if _origin(candidate) == _origin(base) and "/wp-json/" not in urlsplit(candidate).path.lower():
                endpoints.add(candidate)
        except ValueError:
            continue
    return next(iter(endpoints)) if len(endpoints) == 1 else None


def _response_request(url, method, fields):
    params = fields or {}
    if method == "GET":
        parts = urlsplit(url)
        params = {}
        kept = []
        for part in parts.query.split("&"):
            if not part:
                continue
            key, _, value = part.partition("=")
            key = unquote(key)
            # 숫자로 시작하는 캐시 값은 조회 항목 이름이 아니므로 주소에 그대로 남긴다.
            if not QUERY.fullmatch(key):
                kept.append(part)
                continue
            value = unquote(value.replace("+", " "))
            if key not in params:
                params[key] = value
            else:
                old = params[key]
                params[key] = [*old, value] if isinstance(old, list) else [old, value]
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), ""))
    return {"url": url, "method": method, "params": _fields(params)}


def _set_api(view, request):
    view["api"] = request
    view["notes"].insert(0, "공개 API 응답을 확인했습니다. 이 요청을 우선 사용합니다.")


def _fetch(url, method, fields, referer=None):
    import time
    import urllib.error

    import http.client

    started = time.monotonic()
    agent = "PyNote/1.0"
    for attempt in range(2):
        try:
            return _fetch_once(url, method, fields, agent, referer)
        except (urllib.error.URLError, TimeoutError, ConnectionResetError, http.client.IncompleteRead) as exc:
            code = getattr(exc, "code", None)
            reason = getattr(exc, "reason", exc)
            transient = (code in (502, 503, 504) or isinstance(exc, http.client.IncompleteRead)
                         or isinstance(reason, (TimeoutError, ConnectionResetError)))
            delay = (getattr(exc, "headers", None) or {}).get("Retry-After")
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            if code == 403 and method == "GET" and not attempt and delay is None:
                agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                continue
            if (method == "GET" and not attempt and transient and delay is None
                    and time.monotonic() - started < 10):
                time.sleep(1)
                continue
            if code in (401, 403):
                detail = "접근이 거부됐습니다. 공개 조회 주소와 이용 조건을 확인하세요."
            elif code == 429 or delay is not None:
                detail = "서버가 요청 대기를 안내했습니다. 잠시 후 다시 조회하세요."
            elif transient:
                detail = "서버 또는 중계망의 연결 지연·장애입니다. 잠시 후 다시 조회하세요."
            elif code in (301, 302, 303, 307, 308):
                detail = "주소 이동을 완료하지 못했습니다. 브라우저의 최종 공개 주소를 확인하세요."
            elif "Tunnel connection failed" in str(reason):
                detail = "프록시 연결이 거부됐습니다. 네트워크 접근 정책을 확인하세요."
            elif code and code >= 500:
                detail = "서버 처리 오류입니다. 조회 주소와 요청 조건을 확인하세요."
            else:
                detail = "공개 주소와 네트워크 연결을 확인하세요."
            status = f" ({code})" if code else ""
            retry = " 한 번 재시도했습니다." if attempt else ""
            error = _StopRetry if code in (429, 502, 503, 504) or delay is not None else ValueError
            if delay is not None and re.fullmatch(r"[0-9]{1,6}", str(delay)):
                detail += f" 서버 권장 대기 시간은 {int(delay)}초입니다."
            raise error(f"화면을 불러오지 못했습니다{status}. {detail}{retry}") from exc


def _fetch_once(url, method, fields, agent="PyNote/1.0", referer=None, *, timeout=20):
    import urllib.error
    import urllib.request

    class Guard(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _page_url(urljoin(req.full_url, newurl))
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    target = url
    data = None
    if method == "GET" and fields:
        parts = urlsplit(url)
        query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in fields]
                          + list(fields.items()), doseq=True)
        target = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
    elif method == "POST":
        data = urlencode(fields or {}, doseq=True).encode()
    headers = {"User-Agent": agent, "Accept": "*/*"}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(
        target, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(Guard, urllib.request.HTTPCookieProcessor(_cookie_jar()))
    try:
        with opener.open(request, timeout=timeout) as response:
            final = _page_url(response.geturl())
            charset = response.headers.get_content_charset() or "utf-8"
            content_type = _download_media(final, response.headers.get_content_type())
            attachment = response.headers.get_content_disposition() == "attachment"
            structured = _api_media(content_type) or content_type in _FILE_MEDIA or _xml_media(content_type)
            if _csv_media(content_type):
                blob = response.read(8192)
                if blob[:2] == b"\x1f\x8b":
                    import gzip
                    blob += response.read(MAX_HTML + 1 - len(blob))
                    if len(blob) > MAX_HTML:
                        raise ValueError("화면이 너무 깁니다.")
                    try:
                        blob = gzip.decompress(blob)
                    except OSError:
                        pass
                    if len(blob) > MAX_HTML:
                        blob = blob[:MAX_HTML]
            elif attachment or structured:
                blob = b""
            elif content_type == "text/plain":
                sample = response.read(8192)
                if sample.lstrip()[:1] in {b"{", b"["}:
                    content_type = "application/json"
                    blob = b""
                else:
                    media = _plain_table(sample)
                    if media:
                        content_type = media
                        blob = sample
                    else:
                        blob = sample + response.read(MAX_HTML + 1 - len(sample))
            else:
                sample = response.read(8192)
                if sample.lstrip()[:1] in {b"{", b"["}:
                    content_type = "application/json"
                    blob = b""
                else:
                    blob = sample if len(sample) < 8192 else sample + response.read(MAX_HTML + 1 - len(sample))
    except ValueError:
        raise
    except PermissionError as exc:
        raise ValueError(str(exc)) from exc
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read(MAX_HTML + 1)
        except Exception:
            body = b""
        if method == "GET" and exc.code >= 500 and b"<html" in body[:2000].lower() and len(body) > 500:
            final = _page_url(exc.geturl() or url)
            charset = exc.headers.get_content_charset() if exc.headers else None
            try:
                text = body.decode(charset or "utf-8")
            except (LookupError, UnicodeDecodeError):
                text = body.decode("cp949", "replace")
            return text, final, "text/html", False
        raise
    except (urllib.error.URLError, TimeoutError, ConnectionResetError):
        raise
    except Exception as exc:
        import http.client
        if isinstance(exc, http.client.IncompleteRead):
            raise
        raise ValueError("화면을 불러오지 못했습니다.") from exc
    if len(blob) > MAX_HTML:
        raise ValueError("화면이 너무 깁니다.")
    if blob[:2] in {b"\xff\xfe", b"\xfe\xff"} or (
            len(blob) >= 4 and blob[:200].count(0) * 2 >= len(blob[:200])):
        text = blob.decode("utf-16")
    else:
        try:
            text = blob.decode(charset)
        except (LookupError, UnicodeDecodeError):
            text = blob.decode("cp949", "replace")
    return text, final, content_type, attachment


def _fields(value):
    if not value:
        return {}
    if not isinstance(value, dict) or len(value) > 40:
        raise ValueError("조회 항목을 확인하세요.")
    cleaned = {}
    for key, item in value.items():
        if not isinstance(key, str) or not (QUERY.fullmatch(key) or NAME.fullmatch(key)) or contains_secret(key):
            raise ValueError("조회 항목 이름을 확인하세요.")
        if isinstance(item, list):
            if len(item) > MAX_OPTIONS:
                raise ValueError("선택한 옵션이 너무 많습니다.")
            cleaned[key] = [_value(part) for part in item]
        else:
            cleaned[key] = _value(item)
    return cleaned


def _value(item):
    text = str(item)
    if len(text) > 200_000 or contains_secret(text):
        raise ValueError("조회 값을 확인하세요. 인증값은 넣을 수 없습니다.")
    return text


def _attach_frame(view, html, page):
    """본문에 표와 파일이 없고 같은 사이트 iframe이 있으면 그 화면의 표를 읽습니다."""
    if not isinstance(view, dict) or view.get("tables") or view.get("downloads") or not html:
        return view
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for frame in soup.find_all("iframe", src=True)[:3]:
        src = (frame.get("src") or "").strip()
        if not src or src.startswith("#"):
            continue
        try:
            target = _page_url(urljoin(page, src))
        except ValueError:
            continue
        if not _same_site(target, page):
            continue
        try:
            frame_html, final, content_type, attachment = _fetch(target, "GET", None, referer=page)
        except ValueError:
            continue
        if attachment or not frame_html or _api_media(content_type) or content_type in _FILE_MEDIA:
            continue
        framed = _view(frame_html, final)
        if not framed.get("tables"):
            continue
        view["tables"] = framed["tables"]
        view["table_url"] = final
        view["table_referer"] = page
        view["notes"] = [note for note in view.get("notes") or [] if "메뉴를 누르면" not in note]
        view["notes"].insert(0, "화면 안 표는 iframe에 있습니다. 그 표를 CSV로 저장합니다.")
        break
    return view


def _script_shell(html):
    """링크 없이 스크립트만 있고, 브라우저가 나중에 메뉴를 그리는 화면인지 봅니다."""
    text = html or ""
    main = re.sub(r"<(footer|noscript)\b[^>]*>.*?</\1>", "", text, flags=re.I | re.S)
    return not re.search(r"<a\s", main, re.I) and bool(re.search(r"<script\b", text, re.I))


def _app_shell(html):
    """첫 HTML에 링크가 없고 브라우저가 나중에 그리는 화면인지 봅니다."""
    text = html or ""
    if len(text) > 20000:
        return False
    # 앱 바깥의 푸터와 스크립트 미지원 안내 링크는 실제 조회 메뉴가 아니다.
    main = re.sub(r"<(footer|noscript)\b[^>]*>.*?</\1>", "", text, flags=re.I | re.S)
    if re.search(r"<a\s", main, re.I):
        return False
    if re.search(r"/_framework/blazor|blazor\.(?:web|server)\.js", text, re.I):
        return True
    empty_root = bool(re.search(
        r"""<div\b[^>]*\bid=["'](?:root|app)["'][^>]*>\s*</div>|<app-root\b[^>]*>\s*</app-root>""",
        text, re.I))
    needs_script = bool(re.search(
        r"JavaScript (?:Required|Gerekli)|enable JavaScript|habilitar o javascript|"
        r"<noscript\b[^>]*>[\s\S]{0,240}javascript",
        text, re.I))
    if empty_root and (needs_script or bool(re.search(r"<script\b[^>]*\bsrc\s*=", text, re.I))):
        return True
    empty_mount = bool(re.search(
        r"""<[a-z]+-[a-z0-9-]+\b[^>]*>\s*</[a-z]+-[a-z0-9-]+>|<div\b[^>]*\bid=["'][^"']+["'][^>]*>\s*</div>""",
        text, re.I))
    return empty_mount and bool(re.search(r"<script\b", text, re.I))


def _mark_blocked_books(downloads, page):
    """HTTP로 받지 못하는 공개 엑셀은 브라우저 받기로 표시합니다."""
    marked = []
    for item in downloads or []:
        path = urlsplit(str(item.get("url") or "")).path.lower()
        if item.get("browser") or not path.endswith((".xlsx", ".xls")):
            marked.append(item)
            continue
        try:
            _fetch(
                str(item.get("url")),
                str(item.get("method") or "GET"),
                item.get("params") or {},
            )
        except ValueError:
            media = item.get("media") or (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                if path.endswith(".xlsx") else "application/vnd.ms-excel"
            )
            item = {**item, "browser": True, "media": media}
        marked.append(item)
    return marked


def _mark_browser_files(downloads):
    """보안 확인 뒤의 파일은 브라우저로 받도록 표시합니다."""
    marked = []
    checked = False
    needed = False
    for item in downloads:
        url = str(item.get("url") or "")
        if not checked and urlsplit(url).path.lower().endswith(".zip"):
            checked = True
            try:
                body, _, media, _ = _fetch(url, "GET", None)
            except ValueError:
                body, media = "", ""
            needed = _challenge_shell(body) or (
                isinstance(body, str) and "_Incapsula_Resource" in body and media == "text/html")
        if needed and urlsplit(url).path.lower().endswith((".zip", ".xlsx", ".xls", ".csv")):
            item = {**item, "browser": True}
        marked.append(item)
    return marked


def _wait_shell(html):
    """보안 확인·대기 화면은 공개 자료 화면으로 보지 않습니다."""
    return bool(re.search(
        r"Just a moment|Checking your browser|잠시만 기다리|A verificar se a liga|"
        r"cf-browser-verification|challenge-platform|Attention Required!\s*\|\s*Cloudflare",
        html or "",
        re.I,
    ))


def _logo_only(view):
    menus = list(view.get("menus") or []) + list(view.get("more_menus") or [])
    labels = [" ".join(str(item.get("label") or "").split()).lower() for item in menus]
    return bool(labels) and all(label.startswith("site-logo") or label in {"logo", "home"} for label in labels)


def _challenge_shell(html):
    """링크 없는 보안 확인 화면인지 봅니다."""
    text = html or ""
    if len(text) > 20000 or re.search(r"<a\s", text, re.I):
        return False
    return bool(re.search(
        r"/_Incapsula_Resource|Incapsula incident ID|Request unsuccessful\.\s*Incapsula",
        text, re.I))


def _chrome_binary():
    import os
    import shutil

    for name in ("/opt/google/chrome/chrome", "google-chrome", "google-chrome-stable",
                 "chromium", "chromium-browser", "msedge"):
        path = name if name.startswith("/") and os.path.isfile(name) else shutil.which(name)
        if path:
            return path
    return None


def _template_tables(view):
    """표 칸이 스크립트 자리표시이면 아직 숫자가 아닙니다."""
    for table in (view or {}).get("tables") or []:
        cells = [str(cell) for cell in table.get("headers") or []]
        for row in table.get("rows") or []:
            cells.extend(str(cell) for cell in row)
        if any("{{" in cell for cell in cells):
            return True
    return False


def _capture_json(url):
    """자리표시 표가 있는 화면이 부르는 공개 JSON 주소를 별도 프로세스에서 찾습니다."""
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary:
        return None
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import sys; from engine.fetcher_screen import _capture_page; "
             "sys.stdout.write(_capture_page(sys.argv[1], sys.argv[2]) or '')",
             binary, url],
            cwd=root, env=env, capture_output=True, timeout=36, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = done.stdout.decode("utf-8", "replace").strip()
    if done.returncode or not found.startswith(("http://", "https://")):
        return None
    try:
        return _page_url(found)
    except ValueError:
        return None


def _json_score(document):
    """목록 코드가 아닌 측정값의 수를 셉니다."""
    score = 0
    stack = [document]
    steps = 0
    while stack and steps < 4000:
        steps += 1
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, (dict, list)):
                    stack.append(value)
                elif str(key).casefold() not in {"id", "code", "codeid", "codelevel", "codeline", "codetype", "codeprefix"}:
                    token = str(value).strip().replace(",", "")
                    if re.fullmatch(r"[+-]?\d+\.\d+", token):
                        score += 1
        elif isinstance(node, list):
            stack.extend(node)
    return score


def _capture_page(binary, url):
    """브라우저가 받은 같은 사이트 JSON 가운데 측정값이 많은 주소를 돌려줍니다."""
    import base64
    import json
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request

    target = _page_url(url)
    profile = tempfile.mkdtemp(prefix="pynote-capture-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return None
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}
        pending = {}
        bodies = []

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 20
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                if data.get("method") == "Network.responseReceived":
                    response = (data.get("params") or {}).get("response") or {}
                    pending[data["params"].get("requestId")] = response
                    continue
                if data.get("method") == "Network.loadingFinished":
                    request_id = (data.get("params") or {}).get("requestId")
                    response = pending.pop(request_id, None)
                    if response:
                        bodies.append((request_id, response))
                    continue
                if data.get("method"):
                    continue
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Network.enable", session=session)
        call("Page.enable", session=session)
        call("Page.navigate", {"url": target}, session=session)
        deadline = time.time() + 16
        seen = 0
        stable = 0
        while time.time() < deadline:
            time.sleep(0.5)
            # Drain events that arrived between calls.
            call("Runtime.evaluate", {"expression": "1", "returnByValue": True}, session=session)
            if len(bodies) == seen and bodies:
                stable += 1
            else:
                seen = len(bodies)
                stable = 0
            if stable >= 4:
                break
        best = None
        best_score = 0
        for request_id, response in bodies:
            address = response.get("url") or ""
            mime = str(response.get("mimeType") or "").lower()
            if "json" not in mime and not address.lower().endswith(".json"):
                if "json" not in mime:
                    # Some APIs omit the JSON type. Check the body below.
                    pass
            try:
                if not _same_site(address, target):
                    continue
                _page_url(address)
            except ValueError:
                continue
            try:
                payload = call("Network.getResponseBody", {"requestId": request_id}, session=session)
            except Exception:
                continue
            result = payload.get("result") or {}
            raw = result.get("body") or ""
            if result.get("base64Encoded"):
                try:
                    raw = base64.b64decode(raw).decode("utf-8", "replace")
                except Exception:
                    continue
            text = str(raw).strip()
            if text[:1] not in "{[":
                continue
            try:
                document = json.loads(text)
            except json.JSONDecodeError:
                continue
            score = _json_score(document)
            if score > best_score and _numeric_rows(document) >= 2:
                best = address
                best_score = score
        return best
    except Exception:
        return None
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _browser_file(url, page=None):
    """보안 확인 뒤의 공개 파일을 별도 브라우저 프로세스에서 받습니다."""
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary:
        return b"", ""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import sys; from engine.fetcher_screen import _fetch_file_page; "
             "sys.stdout.write(_fetch_file_page(sys.argv[1], sys.argv[2], sys.argv[3]) or '')",
             binary, url, page or ""],
            cwd=root, env=env, capture_output=True, timeout=48, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return b"", ""
    text = done.stdout.decode("ascii", "replace").strip()
    if done.returncode or not text or "\n" not in text:
        return b"", ""
    media, payload = text.split("\n", 1)
    try:
        import base64
        blob = base64.b64decode(payload, validate=True)
    except Exception:
        return b"", ""
    if not blob or len(blob) > 8_000_000:
        return b"", ""
    return blob, media


def _fetch_file_page(binary, url, page=""):
    """브라우저에서 확인 화면을 지난 뒤 같은 사이트 파일을 받습니다."""
    import base64
    import json
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request

    target = _page_url(url)
    parts = urlsplit(target)
    origin = urlunsplit((parts.scheme, parts.netloc, "/", "", ""))
    start = origin
    if page:
        try:
            opened = _page_url(page)
        except ValueError:
            opened = ""
        if opened and _same_site(opened, target):
            start = opened
    profile = tempfile.mkdtemp(prefix="pynote-file-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return ""
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 25
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Page.enable", session=session)
        call("Runtime.enable", session=session)
        call("Page.navigate", {"url": start}, session=session)
        for _ in range(40):
            time.sleep(0.5)
            result = call("Runtime.evaluate", {
                "expression": "document.documentElement.outerHTML", "returnByValue": True}, session=session)
            html = ((result.get("result") or {}).get("result") or {}).get("value") or ""
            if re.search(r"<a\s", html, re.I) and not _challenge_shell(html):
                break
        expression = (
            "fetch(%s).then(r => r.arrayBuffer().then(b => {"
            "const u = new Uint8Array(b); let s = '';"
            "for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));"
            "return JSON.stringify({type: r.headers.get('content-type') || '', data: btoa(s)});"
            "}))" % json.dumps(target)
        )
        result = call("Runtime.evaluate", {
            "expression": expression, "awaitPromise": True, "returnByValue": True}, session=session)
        raw = ((result.get("result") or {}).get("result") or {}).get("value") or ""
        found = json.loads(raw) if raw else {}
        blob = base64.b64decode(found.get("data") or "")
        media = _file_media(blob, found.get("type") or "")
        if not blob or not media:
            return ""
        return media + "\n" + base64.b64encode(blob).decode("ascii")
    except Exception:
        return ""
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _file_media(blob, content_type):
    """받은 바이트의 앞부분으로 표 파일 형식을 가립니다."""
    media = (content_type or "").partition(";")[0].strip().lower()
    if blob.startswith(b"PK"):
        return "application/zip" if media not in _FILE_MEDIA else media
    if blob.startswith(b"7z\xbc\xaf'\x1c"):
        return "application/x-7z-compressed"
    if blob.startswith(b"%PDF"):
        return ""
    if media in _FILE_MEDIA or _csv_media(media) or _xml_media(media):
        return media
    head = blob[:200].lstrip()
    if head.startswith(b"<") and b"<html" in blob[:400].lower():
        return ""
    return ""


def _get_target(url, fields):
    if not fields:
        return url
    parts = urlsplit(url)
    query = urlencode(
        [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key not in fields]
        + list(fields.items()),
        doseq=True,
    )
    return _page_url(urlunsplit((parts.scheme, parts.netloc, parts.path, query, "")))


def _das_recover(url, method, fields, focus=()):
    """요청이 막히거나 오류가 나면 das_common으로 같은 공개 화면을 다시 읽습니다."""
    if method != "GET":
        return None
    target = _get_target(url, fields)
    opened = _das_html(target)
    if not opened:
        return None
    html, final = opened
    if _firewall_block(html):
        raise ValueError("웹 방화벽이 화면을 차단했습니다. 원본 데이터가 없어 입수를 중단했습니다.")
    if _challenge_shell(html) or _wait_shell(html):
        return None
    view = _view(html, final, focus)
    view = _attach_frame(view, html, final)
    if not any(view.get(key) for key in ("request", "tables", "menus", "downloads", "api", "more_menus")):
        return None
    if not any(view.get(key) for key in ("tables", "downloads", "api")) and _logo_only(view):
        return None
    if fields:
        view["submitted"] = {"url": target, "method": "GET", "fields": fields}
    view["via"] = "selenium"
    view.setdefault("notes", [])
    view["notes"].insert(0, "요청이 막히거나 오류가 나서 das_common 브라우저로 같은 공개 화면을 다시 열었습니다.")
    if view.get("downloads"):
        view["downloads"] = _mark_blocked_books(view.get("downloads") or [], final or target)
        if any(item.get("browser") for item in view["downloads"]):
            view["notes"].insert(0, "요청이 막힌 엑셀은 das_common 브라우저로 받습니다.")
    return view


def _das_html(url):
    """공개 조회 작업은 내부 주소를 막으므로, das_common 화면 읽기는 별도 프로세스에서 합니다."""
    import json
    import os
    import subprocess
    import sys

    target = _page_url(url)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import contextlib, io, json, sys\n"
             "from engine.fetcher_screen import _das_page\n"
             "buf = io.StringIO()\n"
             "with contextlib.redirect_stdout(buf):\n"
             "    html, final = _das_page(sys.argv[1])\n"
             "sys.stdout.write(json.dumps({'html': html or '', 'url': final or ''}))\n",
             target],
            cwd=root, env=env, capture_output=True, timeout=50, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    try:
        payload = json.loads(done.stdout.decode("utf-8", "replace"))
    except ValueError:
        return None
    html = payload.get("html") or ""
    final = payload.get("url") or target
    if not isinstance(html, str) or not html.strip() or len(html) > MAX_HTML:
        return None
    try:
        final = _page_url(final)
    except ValueError:
        final = target
    return html, final


def _das_page(url):
    """das_common으로 공개 화면을 연 뒤의 HTML과 최종 주소를 돌려줍니다."""
    import shutil
    import tempfile

    folder = tempfile.mkdtemp(prefix="pynote-das-")
    try:
        from das_common import das_common

        with das_common(url, folder, headless=True, removefile=False) as common:
            try:
                common.wait_for_page_load()
            except Exception:
                pass
            html = common.driver.page_source or ""
            final = common.driver.current_url or url
        return html, final
    except Exception:
        return "", ""
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _sheet_button(html):
    """파일 주소 없이 표 파일 받기를 누르는 단추가 있는지 봅니다."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    for button in soup.find_all("button"):
        label = " ".join(part for part in (
            button.get("aria-label"), button.get("title"), button.get_text(" ", strip=True)) if part)
        if re.search(r"bulk dataset download|export to csv|export to excel", label, re.I):
            return True
        if not re.search(r"download|डाउनलोड|다운로드|받기", label, re.I):
            continue
        if re.search(r"chart|차트|चार्ट|pdf|image|그림", label, re.I):
            continue
        nearby = label
        if button.parent:
            nearby += " " + button.parent.get_text(" ", strip=True)
        if (re.search(r"xlsx|excel|csv|zip|7z", nearby, re.I)
                and re.search(r"data|데이터|डेटा|excel|xlsx|csv|file|파일|자료", nearby, re.I)):
            return True
    return False


def _button_downloads(url):
    """받기 단추를 눌러 나온 공개 파일 주소를 별도 프로세스에서 읽습니다."""
    import json
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary:
        return []
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import json, sys; from engine.fetcher_screen import _click_files; "
             "sys.stdout.write(json.dumps(_click_files(sys.argv[1], sys.argv[2]) or []))",
             binary, url],
            cwd=root, env=env, capture_output=True, timeout=70, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if done.returncode:
        return []
    try:
        found = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _click_files(binary, url):
    """표 파일 받기 단추를 누르고, 응답으로 온 공개 파일만 모읍니다."""
    import json
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request

    target = _page_url(url)
    profile = tempfile.mkdtemp(prefix="pynote-click-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    found = []
    seen = set()
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return []
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}

        def take(data):
            if data.get("method") != "Network.responseReceived":
                return
            response = (data.get("params") or {}).get("response") or {}
            if response.get("status") != 200:
                return
            file_url = response.get("url") or ""
            mime = (response.get("mimeType") or "").split(";", 1)[0].strip().lower()
            headers = {str(key).lower(): str(value) for key, value in (response.get("headers") or {}).items()}
            disposition = headers.get("content-disposition") or ""
            name = _disposition_name(disposition)
            sheet = mime in _FILE_MEDIA or _csv_media(mime) or mime in {
                "application/x-7z-compressed", "application/x-7z"} or bool(
                re.search(r"\.(?:xlsx?|csv|zip|7z)$", name or file_url, re.I))
            if not sheet or file_url in seen:
                return
            try:
                absolute = _page_url(file_url)
            except ValueError:
                return
            if not _same_site(absolute, target):
                return
            seen.add(file_url)
            item = {"label": name or urlsplit(absolute).path.rsplit("/", 1)[-1] or "파일",
                    **_response_request(absolute, "GET", None), "media": mime}
            if (name or "").lower().endswith(".xlsx") or mime.endswith("spreadsheetml.sheet"):
                item["workbook"] = True
            found.append(item)

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 20
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                take(data)
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Page.enable", session=session)
        call("Runtime.enable", session=session)
        call("Network.enable", session=session)
        call("Page.navigate", {"url": target}, session=session)
        ready = False
        for _ in range(30):
            time.sleep(0.4)
            result = call("Runtime.evaluate", {
                "expression": "document.documentElement.outerHTML", "returnByValue": True}, session=session)
            html = ((result.get("result") or {}).get("result") or {}).get("value") or ""
            if _sheet_button(html):
                ready = True
                break
        if not ready:
            return []
        clicked = call("Runtime.evaluate", {"expression": """
        (() => {
          const buttons = [...document.querySelectorAll('button')];
          const labelOf = (button) => ((button.getAttribute('aria-label') || '') + ' ' + (button.getAttribute('title') || '') + ' ' + (button.textContent || '')).trim();
          const bulk = buttons.find((button) => /bulk dataset download/i.test(labelOf(button)));
          if (bulk) {
            bulk.click();
            return 'bulk';
          }
          const hit = buttons.find((button) => {
            const label = labelOf(button);
            if (/chart|차트|चार्ट|pdf|image|그림/i.test(label)) return false;
            if (/export to csv|export to excel/i.test(label)) return true;
            if (!/download|डाउनलोड|다운로드|받기/i.test(label)) return false;
            const nearby = label + ' ' + ((button.parentElement && button.parentElement.textContent) || '');
            return /xlsx|excel|csv|zip|7z/i.test(nearby) && /data|데이터|डेटा|excel|xlsx|csv|file|파일|자료/i.test(nearby);
          });
          if (!hit) return 'missing';
          hit.click();
          return 'clicked';
        })()
        """, "returnByValue": True}, session=session)
        click_kind = ((clicked.get("result") or {}).get("result") or {}).get("value")
        if click_kind == "bulk":
            time.sleep(3)
            clicked = call("Runtime.evaluate", {"expression": """
            (() => {
              const box = document.querySelector('app-bulk-download input[type=checkbox], .modal input[type=checkbox]');
              if (box && !box.checked) box.click();
              const down = [...document.querySelectorAll('app-bulk-download button, .modal button')]
                .find((button) => /^(download|다운로드|받기)$/i.test((button.textContent || '').trim()));
              if (!down) return 'missing';
              down.click();
              return 'clicked';
            })()
            """, "returnByValue": True}, session=session)
            click_kind = ((clicked.get("result") or {}).get("result") or {}).get("value")
        if click_kind != "clicked":
            return []
        deadline = time.time() + 16
        last = time.time()
        sock.settimeout(1)
        while time.time() < deadline:
            try:
                raw = _cdp_recv(sock)
            except Exception:
                if found and time.time() - last >= 3:
                    break
                continue
            if not raw:
                continue
            before = len(found)
            take(json.loads(raw))
            if len(found) > before:
                last = time.time()
        return found
    except Exception:
        return found
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _disposition_name(header):
    match = re.search(r"""filename\*?=(?:UTF-8'')?"?([^";]+)"?""", header or "", re.I)
    if not match:
        return ""
    return unquote(match.group(1).strip().strip('"'))[:180]


def _render_html(url):
    """공개 조회 작업은 내부 주소를 막으므로, 화면 그리기는 별도 프로세스에서 합니다."""
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary:
        return None
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import sys; from engine.fetcher_screen import _render_page; "
             "sys.stdout.write(_render_page(sys.argv[1], sys.argv[2]) or '')",
             binary, url],
            cwd=root, env=env, capture_output=True, timeout=28, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    html = done.stdout.decode("utf-8", "replace")
    if done.returncode or not html.strip() or len(html) > MAX_HTML:
        return None
    return html


def _render_page(binary, url):
    """헤드리스 브라우저로 그린 뒤의 HTML을 돌려줍니다."""
    import base64
    import json
    import os
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request

    target = _page_url(url)
    profile = tempfile.mkdtemp(prefix="pynote-render-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return None
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 20
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Page.enable", session=session)
        call("Runtime.enable", session=session)
        call("Page.navigate", {"url": target}, session=session)
        html = ""
        previous = ""
        stable = 0
        for _ in range(40):
            time.sleep(0.5)
            result = call("Runtime.evaluate", {
                "expression": "document.documentElement.outerHTML", "returnByValue": True}, session=session)
            html = ((result.get("result") or {}).get("result") or {}).get("value") or ""
            if not re.search(r"<a\s", html, re.I) or _app_shell(html):
                previous = ""
                stable = 0
                continue
            # 메뉴만 먼저 그려지고 표와 파일은 늦게 붙는 화면이 있습니다.
            if html == previous:
                stable += 1
            else:
                previous = html
                stable = 0
            if stable >= 8:
                return html
        return html or None
    except Exception:
        return None
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _cdp_connect(url):
    import base64
    import os
    import socket
    from urllib.parse import urlparse

    parts = urlparse(url)
    key = base64.b64encode(os.urandom(16)).decode()
    request = (
        f"GET {parts.path} HTTP/1.1\r\nHost: {parts.hostname}:{parts.port}\r\n"
        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    )
    sock = socket.create_connection((parts.hostname, parts.port), timeout=20)
    sock.sendall(request.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise RuntimeError("브라우저 연결이 끊겼습니다.")
        buf += chunk
    return sock


def _cdp_send(sock, payload):
    import os

    data = payload.encode()
    mask = os.urandom(4)
    header = bytearray([0x81])
    size = len(data)
    if size < 126:
        header.append(0x80 | size)
    elif size < 65536:
        header.append(0x80 | 126)
        header.extend(size.to_bytes(2, "big"))
    else:
        header.append(0x80 | 127)
        header.extend(size.to_bytes(8, "big"))
    header.extend(mask)
    sock.sendall(header + bytes(byte ^ mask[index % 4] for index, byte in enumerate(data)))


def _cdp_recv(sock):
    def readn(size):
        buf = b""
        while len(buf) < size:
            chunk = sock.recv(size - len(buf))
            if not chunk:
                raise RuntimeError("브라우저 연결이 끊겼습니다.")
            buf += chunk
        return buf

    chunks = []
    while True:
        first, second = readn(2)
        opcode = first & 0x0F
        size = second & 0x7F
        if size == 126:
            size = int.from_bytes(readn(2), "big")
        elif size == 127:
            size = int.from_bytes(readn(8), "big")
        data = readn(size)
        if second & 0x80:
            mask = readn(4)
            data = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        if opcode == 8:
            return ""
        if opcode in (1, 0):
            chunks.append(data)
            if first & 0x80:
                return b"".join(chunks).decode()
        elif opcode == 9:
            continue


def _firewall_block(html):
    """웹 방화벽 차단 화면의 탐지 표를 자료로 읽지 않습니다."""
    return bool(re.search(
        r"Web firewall security policies|contrary to the Web firewall|웹\s*방화벽.{0,40}차단",
        html or "",
        re.I | re.S,
    ))


def _view(html, url, focus=()):
    from bs4 import BeautifulSoup

    if _firewall_block(html):
        raise ValueError("웹 방화벽이 화면을 차단했습니다. 공개 조회 주소와 이용 조건을 확인하세요.")
    soup = BeautifulSoup(html, "html.parser")
    scripted_forms = _form_script_downloads(html, url)
    for tag in soup.find_all(["script", "style"]):
        tag.extract()
    form, fields = _form(soup, url, html)
    if form and _aside_form(fields):
        form, fields = None, []
    downloads = _downloads(soup, url)
    seen_downloads = {item["url"] for item in downloads}
    downloads.extend(item for item in scripted_forms if item["url"] not in seen_downloads)
    seen_downloads = {item["url"] for item in downloads}
    downloads.extend(item for item in _choice_downloads(soup, url) if item["url"] not in seen_downloads)
    downloads = downloads[:MAX_OPTIONS]
    embedded_menus, embedded_downloads = _embedded(soup, url)
    if embedded_downloads:
        seen = {item["url"] for item in downloads}
        downloads.extend(item for item in embedded_downloads if item["url"] not in seen)
        downloads = downloads[:MAX_OPTIONS]
    if not downloads and html.lstrip()[:1] in {"{", "["}:
        downloads = [{"label": "응답 파일", "url": url, "method": "GET", "params": {}}]
    api = _json_link(soup, url)
    tables = _tables(soup)
    if not api and not downloads and not tables and _page_json_records(html) >= 2:
        api = {"url": url, "method": "GET", "params": {}, "embed": "json"}
    period = _period(fields, html)
    products = _products(fields, downloads, period)
    title = _title(soup, html)
    menus = _menus(html, url)
    if not menus or focus:
        menus.extend(_navigation(soup, url, focus))
    scripted = _kosis_script_menus(soup, url)
    if scripted:
        seen = {item.get("action") for item in scripted}
        menus = scripted + [item for item in menus if item.get("action") not in seen]
    for element in soup.select("[data-url], [data-href], button[onclick], a[onclick], a[href^='javascript:'], iframe[src], frame[src]"):
        label = element.get_text(" ", strip=True) or element.get("title") or element.get("aria-label") or ""
        path = element.get("data-url") or element.get("data-href")
        if element.name in ("iframe", "frame"):
            path = element.get("src")
            label = label or "내부 화면"
        if not path:
            code = element.get("onclick") or element.get("href") or ""
            match = re.search(r"""(?:location(?:\.href)?\s*=|location\.(?:assign|replace)\s*\(|window\.open\s*\()\s*['"]([^'"]+)['"]\s*(?:[,);]|$)""", code)
            path = match[1] if match else None
            if not path and not re.search(r"fnStatisticsList|tblLinkUrl", code):
                # 메뉴 스크립트가 같은 사이트 화면 주소를 따옴표로 넘기면 그 주소를 엽니다.
                quoted = re.search(r"""['"](/[^'"]+\.(?:do|jsp|html?)(?:\?[^'"]*)?)['"]""", code, re.I)
                path = quoted[1] if quoted else None
        if not path or not label or contains_secret(label):
            continue
        try:
            target = _page_url(urljoin(url, path))
            if _origin(target) != _origin(url) or target == url:
                continue
        except ValueError:
            continue
        if not any(m["action"] == target for m in menus):
            menus.append({"label": label[:80], "action": target, "method": "GET", "fields": {}})
        if len(menus) >= 100:
            break
    if not menus:
        menus = embedded_menus
    script_menus = _script_menus(html, url)
    if script_menus:
        series = [item for item in script_menus if re.search(r"/(?:time)?series/", item["action"], re.I)]
        seen = set()
        merged = []
        for item in series + menus + script_menus:
            if item["action"] in seen:
                continue
            seen.add(item["action"])
            merged.append(item)
        menus = merged[:80]
    visible = [item for item in fields if item.get("kind") != "hidden"]
    search_only = bool(form) and len(visible) == 1 and visible[0].get("kind") == "text" and _search_box(visible[0], form[1])
    notes = []
    if api:
        notes.append("HTML에서 JSON 주소 후보를 찾았습니다. 실제 응답과 조회 범위를 확인하세요.")
    elif downloads:
        notes.append("파일 주소를 찾았습니다. 파라미터만 바꿔 받고 CSV로 저장합니다.")
    elif tables:
        notes.append("결과 표를 찾았습니다. 조회 요청의 표를 CSV로 저장합니다.")
    elif menus:
        notes.append("메뉴를 누르면 해당 화면을 불러옵니다.")
    if period.get("units"):
        notes.append("주기는 년(A), 월(M), 일(D)을 반복합니다. 주(W)는 일(D)로 받아 선택에서 뺍니다.")
    if period.get("skipped_week"):
        notes.append("화면의 주는 주기 선택에 넣지 않습니다.")
    codelist = _codelist(fields, period, products)
    return {
        "title": title,
        "url": url,
        "menus": menus if not form or search_only else [],
        "more_menus": menus if form and not search_only else [],
        "request": {"method": form[0], "action": form[1], "fields": fields} if form else None,
        "downloads": downloads,
        "api": api,
        "tables": tables,
        "period": period,
        "products": products,
        "codelist": codelist,
        "job": _job(title),
        "clicks": _page_clicks(soup),
        "excel_buttons": _excel_buttons(soup),
        "notes": notes,
    }


def _closed_dialog(element):
    """닫힌 대화 상자의 제목은 화면 이름으로 쓰지 않습니다."""
    for parent in element.parents:
        classes = parent.get("class") or []
        if "modal" in classes and "in" not in classes and "show" not in classes:
            return True
    return False


def _title(soup, html):
    match = re.search(r"csvNm\s*=\s*['\"]([^'\"]+)", html)
    if match:
        return re.sub(r"\([^)]*\)\s*$", "", match.group(1)).strip() or match.group(1)
    for heading in soup.find_all(["h1", "h2", "h3"]):
        text = heading.get_text(" ", strip=True)
        if not text or re.search(r"cookie|consent|쿠키|개인정보", text, re.I):
            continue
        if _closed_dialog(heading):
            continue
        return text[:40]
    if soup.title and soup.title.get_text(strip=True):
        return soup.title.get_text(strip=True)[:40]
    return "sample"


def _job(title):
    slug = re.sub(r"[^\w가-힣]+", "_", title, flags=re.U).strip("_")
    if not JOB.fullmatch(slug):
        slug = "sample"
    return slug


def _kosis_host(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host == "kosis.kr" or host.endswith(".kosis.kr")


def _stat_html_host(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return _kosis_host(url) or host == "stathtml.moel.go.kr"


def _labor_host(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host == "laborstat.moel.go.kr"


def _kosis_origin(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme or "https", parts.netloc or "kosis.kr", "", "", ""))


def _kosis_label(anchor):
    label = " ".join(anchor.get_text(" ", strip=True).split())
    if label and label != "통계표":
        return label[:80]
    parent = anchor.find_parent(["strong", "li", "p", "div"])
    text = " ".join(parent.get_text(" ", strip=True).split()) if parent else ""
    head = text.split("통계표", 1)[0].strip()
    if head:
        return (head + " 통계표")[:80]
    return label[:80]


def _kosis_script_menus(soup, url):
    """주소 없이 스크립트로 여는 국가통계포털 메뉴를 같은 사이트 주소로 바꿉니다."""
    if not _kosis_host(url):
        return []
    menus = []
    seen = set()
    origin = _kosis_origin(url)
    for anchor in soup.find_all("a"):
        code = " ".join(part for part in (anchor.get("onclick"), anchor.get("href")) if part)
        label = _kosis_label(anchor)
        target = ""
        listed = re.search(
            r"""fnStatisticsList\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]""",
            code)
        table = re.search(
            r"""tblLinkUrl\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]""",
            code)
        if listed:
            path, view, menu = listed.groups()
            joined = urljoin(origin + "/", path.lstrip("/"))
            glue = "&" if "?" in joined else "?"
            target = f"{joined}{glue}vwcd={view}&menuId={menu}"
        elif table:
            org, tbl, stat = table.groups()
            target = f"{origin}/statHtml/statHtml.do?orgId={org}&tblId={tbl}&docId={stat}&markType=M"
        if not label or not target or target in seen or contains_secret(label):
            continue
        try:
            target = _page_url(target)
        except ValueError:
            continue
        seen.add(target)
        menus.append({"label": label, "action": target, "method": "GET", "fields": {}})
        if len(menus) >= 80:
            break
    return menus


def _trade_post(url, fields):
    """무역통계 메뉴와 조회는 JSON이라 화면 조회가 본문을 비우므로 본문까지 읽습니다."""
    import urllib.request

    target = _page_url(url)
    data = urlencode(fields or {}).encode()
    headers = {
        "User-Agent": "PyNote/1.0",
        "Accept": "*/*",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": target,
    }
    request = urllib.request.Request(target, data=data, method="POST", headers=headers)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cookie_jar()))
    with opener.open(request, timeout=20) as response:
        raw = response.read()
    return raw.decode("utf-8", "replace")


def _trade_menus(html, url):
    """스크립트가 여는 무역통계 메뉴는 목록의 메뉴 번호로 화면을 엽니다."""
    if "ets_f_prccMenuLoad" not in (html or ""):
        return []
    parts = urlsplit(url)
    endpoint = urlunsplit((parts.scheme, parts.netloc, "/cts/hmpg/retrieveMenuList.do", "", ""))
    try:
        payload = json.loads(_trade_post(endpoint, {}))
    except (ValueError, OSError, json.JSONDecodeError):
        return []
    menus = []
    seen = set()
    for item in payload.get("menuListResult") or []:
        if not isinstance(item, dict):
            continue
        label = " ".join(str(item.get("menuNm") or "").split())[:80]
        path = str(item.get("menuUrl") or "").strip()
        menu_id = str(item.get("menuId") or "").strip()
        if not label or not path or not menu_id or contains_secret(label):
            continue
        try:
            target = _page_url(urljoin(url, path))
        except ValueError:
            continue
        key = (target, menu_id)
        if key in seen or not _same_site(target, url):
            continue
        seen.add(key)
        menus.append({
            "label": label, "action": target, "method": "POST", "fields": {"menuId": menu_id},
        })
        if len(menus) >= 80:
            break
    return menus


def _houstat_sheet(html, url):
    """통계 시트 화면은 첫 조회 값으로 공개 JSON을 부릅니다."""
    text = html or ""
    if "statEasySheet" not in text or "firParam" not in text:
        return None
    match = re.search(
        r"""(?:id|name)=["']firParam["'][^>]*value=["']([^"']+)["']""", text)
    if not match:
        match = re.search(
            r"""value=["']([^"']+)["'][^>]*(?:id|name)=["']firParam["']""", text)
    if not match:
        return None
    fields = dict(parse_qsl(match.group(1).replace("&amp;", "&"), keep_blank_values=True))
    if not fields.get("statblId") or any(contains_secret(key) or contains_secret(value) for key, value in fields.items()):
        return None
    try:
        endpoint = _page_url(urljoin(url, "/research/portal/stat/ststPreviewList.do"))
    except ValueError:
        return None
    if not _same_site(endpoint, url):
        return None
    try:
        body = _json_post(endpoint, fields, url)
    except ValueError:
        return None
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    rows = payload.get("DATA") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    if not any(isinstance(row, dict) and any(re.search(r"\d", str(value)) for value in row.values()) for row in rows):
        return None
    return {**_response_request(endpoint, "POST", fields), "media": "application/json"}


def _houstat_downloads(url):
    """통계 시트 XLS 단추를 눌러 나온 엑셀 요청을 목록에 넣습니다."""
    import json
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary:
        return []
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import json, sys; from engine.fetcher_screen import _houstat_click; "
             "sys.stdout.write(json.dumps(_houstat_click(sys.argv[1], sys.argv[2]) or []))",
             binary, url],
            cwd=root, env=env, capture_output=True, timeout=70, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if done.returncode:
        return []
    try:
        found = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _houstat_click(binary, url):
    """보이는 XLS 단추를 누르고, 시트가 보낸 공개 엑셀 요청만 남깁니다."""
    import json
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request
    from urllib.parse import parse_qs

    target = _page_url(url)
    profile = tempfile.mkdtemp(prefix="pynote-houstat-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    found = []
    post = ""
    file_url = ""
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return []
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}

        def take(data):
            nonlocal post, file_url
            if data.get("method") != "Network.requestWillBeSent":
                return
            request = (data.get("params") or {}).get("request") or {}
            address = request.get("url") or ""
            if "down2Excel.do" not in address or request.get("method") != "POST":
                return
            body = request.get("postData") or ""
            if body:
                post = body
                file_url = address

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 20
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                take(data)
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Page.enable", session=session)
        call("Runtime.enable", session=session)
        call("Network.enable", session=session)
        call("Page.navigate", {"url": target}, session=session)
        ready = False
        for _ in range(40):
            time.sleep(0.5)
            result = call("Runtime.evaluate", {"expression": """
            (() => {
              const sheets = [...document.querySelectorAll('.statEasySheet')];
              const ready = sheets.some((sheet) => (sheet.offsetWidth || sheet.offsetHeight)
                && /\\d{1,3}(?:,\\d{3})+/.test(sheet.innerText || ''));
              return ready ? 'ready' : '';
            })()
            """, "returnByValue": True}, session=session)
            if ((result.get("result") or {}).get("result") or {}).get("value") == "ready":
                ready = True
                break
        if not ready:
            return []
        time.sleep(1)
        clicked = call("Runtime.evaluate", {"expression": """
        (() => {
          const buttons = [...document.querySelectorAll('button[name=downXLS]')];
          const hit = buttons.find((button) => button.offsetWidth || button.offsetHeight) || buttons[0];
          if (!hit) return 'missing';
          hit.click();
          return 'clicked';
        })()
        """, "returnByValue": True}, session=session)
        if ((clicked.get("result") or {}).get("result") or {}).get("value") != "clicked":
            return []
        deadline = time.time() + 16
        sock.settimeout(1)
        while time.time() < deadline and not post:
            try:
                raw = _cdp_recv(sock)
            except Exception:
                continue
            if raw:
                take(json.loads(raw))
        fields = parse_qs(post, keep_blank_values=True)
        data = (fields.get("Data") or [""])[0]
        data = re.sub(r"<downloadTokenValue>.*?</downloadTokenValue>", "", data, flags=re.I)
        data = re.sub(r"<WorkbookPassword>.*?</WorkbookPassword>", "", data, flags=re.I)
        raw = re.sub(r"%3CdownloadTokenValue%3E.*?%3C%2FdownloadTokenValue%3E", "", post, flags=re.I)
        raw = re.sub(r"%3CWorkbookPassword%3E.*?%3C%2FWorkbookPassword%3E", "", raw, flags=re.I)
        if not data or contains_secret(data) or len(data) > 200_000:
            return []
        if not raw or contains_secret(raw) or len(raw) > 200_000:
            return []
        endpoint = _page_url(file_url)
        if not _same_site(endpoint, target):
            return []
        body, final, media, attachment = _fetch(endpoint, "POST", {"Data": data}, referer=target)
        name = urlsplit(final).path.rsplit("/", 1)[-1]
        if not attachment and "excel" not in str(media) and "sheet" not in str(media) and not str(body).startswith("PK"):
            return []
        item = {
            "label": "XLS",
            **_response_request(final, "POST", {"Data": data}),
            "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "body": raw,
        }
        found.append(item)
        return found
    except Exception:
        return found
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _data_go_host(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host in {"www.data.go.kr", "data.go.kr"}


def _data_go_file(html, url):
    """공공데이터 파일 화면의 다운로드 단추는 파일 주소를 나중에 만듭니다."""
    path = urlsplit(str(url or "")).path.lower()
    return _data_go_host(url) and path.endswith("/filedata.do") and "fn_fileDataDown" in (html or "")


def _oecd_explorer(url):
    """OECD Data Explorer 화면인지 봅니다."""
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host == "data-explorer.oecd.org"


def _oecd_topics(html, page):
    """주소 없이 열리는 주제 링크를 검색 결과 주소로 바꿉니다."""
    if not _oecd_explorer(page) or "role=\"link\"" not in (html or "") and "role='link'" not in (html or ""):
        return []
    from bs4 import BeautifulSoup
    from urllib.parse import quote
    import json
    import urllib.request

    labels = []
    for link in BeautifulSoup(html or "", "html.parser").find_all("a"):
        if link.get("href") or link.get("role") != "link":
            continue
        label = " ".join(link.get_text(" ", strip=True).split())
        if label and label not in labels:
            labels.append(label)
    if not labels:
        return []
    body = json.dumps({
        "lang": "en", "rows": 0, "fl": ["Topic"],
        "facets": {"datasourceId": ["dsDisseminateFinalDMZ", "dsDisseminateFinalCloud"]},
    }).encode()
    request = urllib.request.Request(
        "https://dotstat-search.oecd.org/api/search?tenant=oecd", data=body, method="POST",
        headers={"User-Agent": "Mozilla/5.0", "Referer": page, "Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read(500_000).decode("utf-8", "replace"))
    except Exception:
        return []
    buckets = (((payload.get("facets") or {}).get("Topic") or {}).get("buckets") or [])
    by_label = {}
    for bucket in buckets:
        value = str(bucket.get("val") or "")
        leaf = value.rsplit("|", 1)[-1].split("#", 1)[0].strip()
        if leaf and leaf not in by_label:
            by_label[leaf] = (value, bucket.get("count") or 0)
    found = []
    for label in labels:
        item = by_label.get(label)
        if not item:
            continue
        value, count = item
        query = "fs[0]=" + quote("Topic," + value, safe=",") + "&pg=0&fc=Topic&bp=true&snb=" + str(count)
        try:
            action = _page_url("https://data-explorer.oecd.org/?" + query)
        except ValueError:
            continue
        found.append({"label": label[:80], "action": action, "method": "GET", "fields": {}})
        if len(found) >= 80:
            break
    return found


def _oecd_downloads(url):
    """자료 화면의 Download 단추가 여는 CSV 주소를 읽습니다."""
    import json
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary or not _oecd_explorer(url):
        return []
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import json, sys; from engine.fetcher_screen import _oecd_csv_links; "
             "sys.stdout.write(json.dumps(_oecd_csv_links(sys.argv[1], sys.argv[2]) or []))",
             binary, url],
            cwd=root, env=env, capture_output=True, timeout=55, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if done.returncode:
        return []
    try:
        found = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _oecd_csv_links(binary, url):
    """Download 메뉴의 CSV 링크를 모읍니다."""
    import json
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request

    target = _page_url(url)
    profile = tempfile.mkdtemp(prefix="pynote-oecd-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", "--window-size=1400,1000", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return []
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 20
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Page.enable", session=session)
        call("Runtime.enable", session=session)
        call("Page.navigate", {"url": target}, session=session)
        ready = False
        for _ in range(30):
            time.sleep(0.5)
            result = call("Runtime.evaluate", {
                "expression": "document.body && [...document.querySelectorAll('button')].some(b => (b.innerText||'').trim()==='Download')",
                "returnByValue": True}, session=session)
            if ((result.get("result") or {}).get("result") or {}).get("value"):
                ready = True
                break
        if not ready:
            return []
        call("Runtime.evaluate", {"expression": """
        (() => {
          const hit = [...document.querySelectorAll('button')].find(b => (b.innerText||'').trim()==='Download');
          if (hit) hit.click();
          return Boolean(hit);
        })()
        """, "returnByValue": True}, session=session)
        links = []
        for _ in range(10):
            time.sleep(0.4)
            result = call("Runtime.evaluate", {"expression": """
            [...document.querySelectorAll('a[href]')].map(a => [(a.innerText||'').trim(), a.href])
              .filter(item => /csv/i.test(item[0]) && /format=csv/i.test(item[1]))
            """, "returnByValue": True}, session=session)
            links = ((result.get("result") or {}).get("result") or {}).get("value") or []
            if links:
                break
        found = []
        seen = set()
        for label, href in links:
            try:
                absolute = _page_url(href)
            except ValueError:
                continue
            if absolute in seen or not _same_site(absolute, target):
                continue
            seen.add(absolute)
            found.append({
                "label": " ".join(str(label).split())[:85] or "CSV",
                **_response_request(absolute, "GET", None),
                "media": "text/csv",
            })
        return found
    except Exception:
        return []
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _data_go_post(url, fields, page):
    import urllib.request

    request = urllib.request.Request(
        url, data=urlencode(fields).encode(), method="POST",
        headers={"User-Agent": "Mozilla/5.0", "Referer": page,
                 "Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read(200_000)


def _data_go_downloads(html, page):
    """파일 화면의 다운로드 단추가 여는 CSV 주소를 목록에 넣습니다."""
    if not _data_go_file(html, page):
        return []
    found = re.search(
        r"fn_fileDataDown\(\s*'([^']+)'\s*,\s*'([^']+)'\s*,\s*'([^']*)'\s*,\s*'([^']+)'\s*,\s*'([^']+)'\s*\)",
        html or "")
    if not found:
        return []
    public_pk, detail_pk, atch, detail_sn, hist_sn = found.groups()
    try:
        raw = _data_go_post(urljoin(page, "/tcs/dss/selectFileDataDownload.do"), {
            "publicDataDetailPk": detail_pk,
            "publicDataPk": public_pk,
            "atchFileId": atch,
            "fileDetailSn": detail_sn,
            "publicDataTyCode": "PR0051",
        }, page)
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    if payload.get("status") is not True:
        return []
    file_id = str(payload.get("atchFileId") or "")
    file_sn = str(payload.get("fileDetailSn") or detail_sn)
    info = payload.get("dataSetFileDetailInfo") if isinstance(payload.get("dataSetFileDetailInfo"), dict) else {}
    name = str(info.get("dataNm") or info.get("publicDataSj") or "")
    if not file_id or not file_sn or not name or contains_secret(file_id) or contains_secret(name):
        return []
    try:
        limit = json.loads(_data_go_post(urljoin(page, "/cmm/cmm/check-limit.json"), {
            "atchFileId": file_id, "fileDetailSn": file_sn,
        }, page).decode("utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    if limit.get("needCaptcha"):
        return []
    endpoint = urljoin(page, "/cmm/cmm/fileDownload.do")
    params = {"atchFileId": file_id, "fileDetailSn": file_sn, "dataNm": name}
    try:
        import urllib.request
        query = urlencode(params)
        request = urllib.request.Request(
            endpoint + "?" + query, headers={"User-Agent": "Mozilla/5.0", "Referer": page})
        with urllib.request.urlopen(request, timeout=20) as response:
            sample = response.read(4096)
            disposition = response.headers.get("Content-Disposition") or ""
    except OSError:
        return []
    if sample.lstrip()[:1] in {b"<", b"{", b"["} or b"," not in sample:
        return []
    if "csv" not in disposition.lower() and b"," not in sample.splitlines()[0]:
        return []
    return [{
        "label": "다운로드",
        "url": endpoint,
        "method": "GET",
        "params": params,
        "media": "text/csv",
    }]


def _kamis_host(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host in {"www.kamis.or.kr", "kamis.or.kr"}


def _kamis_sheet(html, url):
    """농산물 가격 화면의 엑셀 단추는 파일 주소 없이 화면 표를 보냅니다."""
    text = html or ""
    return (_kamis_host(url) and "excel_util.jsp" in text and "goExcel" in text
            and "itemTable_" in text and 'id="frm_excel"' in text)


def _kamis_downloads(html, page):
    """가격 화면의 엑셀 단추를 받기 목록에 넣습니다."""
    if not _kamis_sheet(html, page):
        return []
    endpoint = urljoin(page, "/jsp/common/excel_util.jsp")
    return [{
        "label": "엑셀다운로드",
        "url": endpoint,
        "method": "POST",
        "params": {},
        "media": "application/vnd.ms-excel",
        "kamis_excel": True,
    }]


def _epsis_host(url):
    host = (urlsplit(str(url or "")).hostname or "").lower()
    return host == "epsis.kpx.or.kr"


def _epsis_sheet(html, url):
    """전력통계 계통한계가격 화면은 엑셀·CSV 단추가 격자 값을 파일로 만듭니다."""
    text = html or ""
    return (_epsis_host(url) and "function excelExport" in text and "function csvExport" in text
            and "selectEkmaSmpSmp.ajax" in text and 'headerText="BLMP"' in text)


def _epsis_option(soup, select_id):
    node = soup.find(id=select_id)
    if node is None:
        return ""
    option = node.find("option", selected=True) or node.find("option")
    if option is None:
        return ""
    if option.has_attr("value"):
        return str(option.get("value") or "")
    return option.get_text(strip=True)


def _epsis_period(html):
    """화면의 기본 기간을 조회 값으로 읽습니다."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    mode = _epsis_option(soup, "selDateGrid") or "month"
    begin_year = _epsis_option(soup, "selBeginDateGrid")
    end_year = _epsis_option(soup, "selEndDateGrid")
    begin_month = _epsis_option(soup, "selBeginDateGridMonth") or "01"
    end_month = _epsis_option(soup, "selEndDateGridMonth") or "01"
    marked = re.search(r'\$\("#selEndDateGridMonth"\)\.val\("(\d{2})"\)', html or "")
    if marked:
        end_month = marked.group(1)
    if not re.fullmatch(r"\d{4}", begin_year or "") or not re.fullmatch(r"\d{4}", end_year or ""):
        return {}
    if mode == "year":
        return {"beginDate": begin_year, "endDate": end_year, "selYear": "Y"}
    if not re.fullmatch(r"\d{2}", begin_month or "") or not re.fullmatch(r"\d{2}", end_month or ""):
        return {}
    return {"beginDate": begin_year + begin_month, "endDate": end_year + end_month, "selYear": "N"}


def _epsis_ajax(html, page):
    match = re.search(
        r"function dataSerchAjax\(\)[\s\S]{0,1200}?url\s*:\s*['\"]([^'\"]+)", html or "")
    if not match:
        return ""
    path = match.group(1).split(";", 1)[0]
    absolute = urljoin(page, path)
    if "selectEkmaSmpSmp.ajax" not in absolute or not _same_site(absolute, page):
        return ""
    return absolute


def _epsis_number(value):
    text = str(value or "")
    if re.fullmatch(r"-?\d+\.\d+", text):
        return text.rstrip("0").rstrip(".")
    return text


def _epsis_rows(script):
    """격자 조회 응답에서 기간과 SMP 값을 읽습니다."""
    chunks = re.split(r"gridData\.push\(", script or "")
    rows = []
    for index in range(1, len(chunks)):
        previous, body = chunks[index - 1], chunks[index]
        found = re.findall(r'(c[1-4])\s*=\s*textFormmat\("([^"]*)"', previous)
        values = {key: value for key, value in found[-4:]}
        mapping = dict(re.findall(r'"(c[1-4])"\s*:\s*(c[1-4])', body[:500]))
        years = re.findall(r'year\s*=\s*"([^"]+)"', previous)
        if len(values) < 4 or len(mapping) < 4 or not years:
            continue
        period = years[-1]
        if not re.fullmatch(r"\d{4}(?:/\d{2})?", period):
            continue
        line = [period]
        for key in ("c1", "c2", "c3", "c4"):
            line.append(_epsis_number(values.get(mapping.get(key), "")))
        rows.append(line)
    return rows


def _epsis_downloads(html, page):
    """계통한계가격 화면의 기본 기간으로 격자 조회를 확인한 뒤 받기 목록에 넣습니다."""
    if not _epsis_sheet(html, page):
        return []
    fields = _epsis_period(html)
    endpoint = _epsis_ajax(html, page)
    if not fields or not endpoint:
        return []
    try:
        fields = _fields(fields)
        script, _final, _kind, _attachment = _fetch(endpoint, "POST", fields, referer=page)
    except ValueError:
        return []
    if not _epsis_rows(script):
        return []
    common = {
        "url": endpoint, "method": "POST", "params": fields, "epsis_file": True,
    }
    return [
        {**common, "label": "EXCEL",
         "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
        {**common, "label": "CSV", "media": "text/csv"},
    ]


def _molit_sheet(html):
    """통계누리 시트는 파일 다운로드 단추가 엑셀 요청을 보냅니다."""
    text = html or ""
    return "fileDownBtn" in text and "Down2Excel" in text and "/portal/stat/data.do" in text


def _molit_downloads(url):
    """통계누리 엑셀 단추를 눌러 나온 엑셀 요청을 목록에 넣습니다."""
    import json
    import os
    import subprocess
    import sys

    binary = _chrome_binary()
    if not binary:
        return []
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        done = subprocess.run(
            [sys.executable, "-c",
             "import json, sys; from engine.fetcher_screen import _molit_click; "
             "sys.stdout.write(json.dumps(_molit_click(sys.argv[1], sys.argv[2]) or []))",
             binary, url],
            cwd=root, env=env, capture_output=True, timeout=70, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if done.returncode:
        return []
    try:
        found = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _molit_boundary(body):
    first = str(body or "").splitlines()[0] if body else ""
    if first.startswith("--") and len(first) > 4:
        return first[2:].strip()
    return ""


def _molit_probe(endpoint, body, content_type, referer):
    """같은 사이트 엑셀 요청이 통합문서를 돌려주는지 확인합니다."""
    import urllib.request

    request = urllib.request.Request(
        endpoint, data=body.encode("utf-8"), method="POST",
        headers={
            "User-Agent": "PyNote/1.0",
            "Accept": "*/*",
            "Content-Type": content_type,
            "Referer": referer,
        },
    )
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cookie_jar()))
    with opener.open(request, timeout=30) as response:
        return response.read(8).startswith(b"PK")


def _molit_click(binary, url):
    """보이는 파일 다운로드에서 엑셀을 누르고, 시트가 보낸 공개 요청만 남깁니다."""
    import json
    import socket
    import subprocess
    import tempfile
    import time
    import urllib.request

    target = _page_url(url)
    profile = tempfile.mkdtemp(prefix="pynote-molit-")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    proc = subprocess.Popen(
        [binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--disable-dev-shm-usage", f"--user-data-dir={profile}",
         f"--remote-debugging-port={port}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    found = []
    post = ""
    file_url = ""
    content_type = ""
    try:
        version = None
        for _ in range(40):
            try:
                version = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1))
                break
            except Exception:
                time.sleep(0.25)
        if not version:
            return []
        sock = _cdp_connect(version["webSocketDebuggerUrl"])
        state = {"id": 0}

        def take(data):
            nonlocal post, file_url, content_type
            if data.get("method") != "Network.requestWillBeSent":
                return
            request = (data.get("params") or {}).get("request") or {}
            address = request.get("url") or ""
            if "Down2Excel.jsp" not in address or request.get("method") != "POST":
                return
            body = request.get("postData") or ""
            if body:
                post = body
                file_url = address
                headers = request.get("headers") or {}
                content_type = headers.get("Content-Type") or headers.get("content-type") or ""

        def call(method, params=None, session=None):
            state["id"] += 1
            payload = {"id": state["id"], "method": method, "params": params or {}}
            if session:
                payload["sessionId"] = session
            _cdp_send(sock, json.dumps(payload))
            deadline = time.time() + 20
            while time.time() < deadline:
                raw = _cdp_recv(sock)
                if not raw:
                    continue
                data = json.loads(raw)
                take(data)
                if data.get("id") == state["id"]:
                    return data
            raise TimeoutError(method)

        created = call("Target.createTarget", {"url": "about:blank"})
        session = call("Target.attachToTarget", {
            "targetId": created["result"]["targetId"], "flatten": True})["result"]["sessionId"]
        call("Page.enable", session=session)
        call("Runtime.enable", session=session)
        call("Network.enable", session=session)
        call("Page.navigate", {"url": target}, session=session)
        ready = False
        for _ in range(40):
            time.sleep(0.5)
            result = call("Runtime.evaluate", {"expression": """
            (() => /\\d{1,3}(?:,\\d{3})+/.test(document.body ? document.body.innerText : '') ? 'ready' : '')()
            """, "returnByValue": True}, session=session)
            if ((result.get("result") or {}).get("result") or {}).get("value") == "ready":
                ready = True
                break
        if not ready:
            return []
        time.sleep(1)
        clicked = call("Runtime.evaluate", {"expression": """
        (() => {
          const open = document.getElementById('fileDownBtn');
          if (!open) return 'missing';
          open.click();
          const excel = document.getElementById('check01');
          if (excel) excel.checked = true;
          const down = [...document.querySelectorAll('#file-download-modal button')]
            .find((button) => (button.innerText || '').includes('다운로드'));
          if (!down) return 'missing';
          down.click();
          return 'clicked';
        })()
        """, "returnByValue": True}, session=session)
        if ((clicked.get("result") or {}).get("result") or {}).get("value") != "clicked":
            return []
        deadline = time.time() + 16
        sock.settimeout(1)
        while time.time() < deadline and not post:
            try:
                raw = _cdp_recv(sock)
            except Exception:
                continue
            if raw:
                take(json.loads(raw))
        cleaned = re.sub(r"<downloadTokenValue>.*?</downloadTokenValue>", "", post, flags=re.I | re.S)
        cleaned = re.sub(r"<WorkbookPassword>.*?</WorkbookPassword>", "", cleaned, flags=re.I | re.S)
        boundary = _molit_boundary(cleaned)
        if not content_type and boundary:
            content_type = "multipart/form-data; boundary=" + boundary
        if (not cleaned or not boundary or contains_secret(cleaned) or len(cleaned) > 200_000
                or "multipart/form-data" not in content_type):
            return []
        endpoint = _page_url(file_url)
        if not _same_site(endpoint, target):
            return []
        if not _molit_probe(endpoint, cleaned, content_type, target):
            return []
        found.append({
            "label": "EXCEL",
            **_response_request(endpoint, "POST", {}),
            "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "body": cleaned,
            "popup_label": "파일 다운로드",
        })
        return found
    except Exception:
        return found
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            import shutil
            shutil.rmtree(profile, ignore_errors=True)
        except Exception:
            pass


def _trade_query(html, url):
    """수출입 총괄 화면은 조회 스크립트가 공개 JSON을 부릅니다."""
    text = html or ""
    if "ETS0100018Q" not in text and "retrieveTradeAll.do" not in text:
        return None
    from datetime import date
    today = date.today()
    year = str(today.year - 1 if today.month == 1 else today.year)
    parts = urlsplit(url)
    endpoint = urlunsplit((parts.scheme, parts.netloc, "/cts/hmpg/retrieveTradeAll.do", "", ""))
    return {
        **_response_request(endpoint, "POST", {
            "priodKind": "YEAR",
            "priodFr": year,
            "priodTo": year,
            "statsBase": "acptDd",
            "ttwgTpcd": "1000",
            "selectPaging": "1",
            "showPagingLine": "15",
            "sortColumn": "",
            "sortOrder": "",
        }),
        "media": "application/json",
    }


def _json_post(url, fields, referer=None):
    """화면 조회가 JSON 본문을 비우면 같은 공개 요청의 본문을 다시 읽습니다."""
    text, _final, kind, _attachment = _fetch(url, "POST", fields, referer=referer)
    if text:
        return text
    if kind not in {"application/json", "text/json"} and not str(kind).endswith("+json"):
        return text
    import urllib.request

    target = _page_url(url)
    data = urlencode(fields or {}).encode()
    headers = {"User-Agent": "PyNote/1.0", "Accept": "*/*"}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(target, data=data, method="POST", headers=headers)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cookie_jar()))
    with opener.open(request, timeout=20) as response:
        blob = response.read(MAX_HTML + 1)
    if len(blob) > MAX_HTML:
        raise ValueError("화면이 너무 깁니다.")
    return blob.decode("utf-8", "replace")


def _kosis_post(url, fields, referer=None):
    """JSON 응답은 화면 조회가 본문을 비우므로, 같은 누리집 목록만 본문까지 읽습니다."""
    text, _final, kind, _attachment = _fetch(url, "POST", fields, referer=referer)
    if text or not _kosis_host(url):
        return text
    if kind not in {"application/json", "text/json"} and not str(kind).endswith("+json"):
        return text
    import urllib.request

    target = _page_url(url)
    data = urlencode(fields or {}).encode()
    headers = {"User-Agent": "PyNote/1.0", "Accept": "*/*"}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(target, data=data, method="POST", headers=headers)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cookie_jar()))
    with opener.open(request, timeout=20) as response:
        blob = response.read(MAX_HTML + 1)
    if len(blob) > MAX_HTML:
        raise ValueError("화면이 너무 깁니다.")
    return blob.decode("utf-8", "replace")


def _kosis_tree_root(parent):
    text = str(parent or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_]+\.\d+", text):
        return text.split(".", 1)[0], 2
    if re.fullmatch(r"[A-Za-z0-9_]+", text):
        return text, text.count("_") + 2
    return "", 1


def _kosis_tree_menus(url):
    """통계표 목록의 나무 메뉴가 나중에 채워지면 그 폴더와 통계표를 메뉴에 넣습니다."""
    if not _kosis_host(url) or "statisticsListIndex.do" not in urlsplit(url).path:
        return []
    query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    view = query.get("vwcd") or query.get("vwCd") or "MT_ZTITLE"
    menu = query.get("menuId") or "M_01_01"
    root, level = _kosis_tree_root(query.get("parentId"))
    endpoint = _kosis_origin(url) + "/statisticsList/selectTreeData.do"
    try:
        payload = _kosis_post(
            endpoint,
            {"vwcd": view, "rootId": root, "lev": str(level), "themaAll": "false", "orderChk": "0", "depth": "0"},
            referer=url)
        rows = json.loads(payload).get("resultTreeList") or []
    except (ValueError, json.JSONDecodeError, AttributeError, TypeError):
        return []
    menus = []
    origin = _kosis_origin(url)
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = " ".join(str(row.get("name") or "").split())[:80]
        table = str(row.get("tblId") or "").strip()
        org = str(row.get("orgId") or "").strip()
        folder = str(row.get("id") or "").strip()
        if not label:
            continue
        if table and org:
            action = (f"{origin}/statHtml/statHtml.do?orgId={org}&tblId={table}"
                      f"&vw_cd={view}&list_id={folder or root}")
        elif folder:
            action = (f"{origin}/statisticsList/statisticsListIndex.do"
                      f"?vwcd={view}&menuId={menu}&parentId={folder}")
        else:
            continue
        try:
            action = _page_url(action)
        except ValueError:
            continue
        menus.append({"label": label, "action": action, "method": "GET", "fields": {}})
        if len(menus) >= 40:
            break
    return menus


def _kosis_table_ids(url):
    parts = urlsplit(str(url or ""))
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    returned = query.get("returnurl") or ""
    if returned:
        query = {**dict(parse_qsl(urlsplit(returned).query, keep_blank_values=True)), **query}
    org = str(query.get("orgId") or "").strip()
    table = str(query.get("tblId") or "").strip()
    if not org or not table or not re.fullmatch(r"[A-Za-z0-9_]+", org) or not re.fullmatch(r"[A-Za-z0-9_]+", table):
        return None
    return {
        "orgId": org,
        "tblId": table,
        "vwCd": str(query.get("vw_cd") or query.get("vwCd") or "MT_ZTITLE"),
        "listId": str(query.get("list_id") or query.get("listId") or ""),
    }


def _labor_tree_menus(url):
    """고용노동통계 목록의 나무 메뉴가 나중에 채워지면 그 폴더와 통계표를 메뉴에 넣습니다."""
    if not _labor_host(url) or "TblInfoList.do" not in urlsplit(str(url or "")).path:
        return []
    query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    tree_id = str(query.get("treeId") or "0").strip() or "0"
    menu_id = str(query.get("menuId") or "")
    view = str(query.get("vwCd") or ("MT_PTITLE" if menu_id.endswith("1102") else "MT_LTITLE"))
    if not re.fullmatch(r"[A-Za-z0-9_]+", tree_id) or view not in {"MT_LTITLE", "MT_PTITLE"}:
        return []
    try:
        html, _final, _kind, _attachment = _fetch(
            "https://laborstat.moel.go.kr/hmp/tblInfo/TblInfoListManage.do",
            "POST", {"treeId": tree_id, "vwCd": view}, referer=url)
    except ValueError:
        return []
    from bs4 import BeautifulSoup

    menus = []
    base = urlsplit(url)
    listing = urlunsplit((base.scheme, base.netloc, base.path, "", ""))
    for item in BeautifulSoup(html or "", "html.parser").find_all("li"):
        label = " ".join(item.get_text(" ", strip=True).split())[:80]
        node = str(item.get("id") or "").strip()
        kind = str(item.get("iemgbn") or "").strip()
        if not label or not re.fullmatch(r"[A-Za-z0-9_]+", node):
            continue
        if kind == "1":
            action = listing + "?" + urlencode({
                "menuId": menu_id or "0010001100101104",
                "leftMenuId": query.get("leftMenuId") or "0010001100101",
                "bbsId": query.get("bbsId") or "",
                "vwCd": view,
                "treeId": node,
            })
        elif kind == "2":
            action = ("https://stathtml.moel.go.kr/statHtml/statHtml.do?"
                      + urlencode({"orgId": "118", "tblId": node, "vwCd": view, "listId": node}))
        else:
            continue
        try:
            action = _page_url(action)
        except ValueError:
            continue
        menus.append({"label": label, "action": action, "method": "GET", "fields": {}})
        if len(menus) >= 40:
            break
    return menus


def _kosis_table_downloads(page, final):
    """통계표 화면의 직접 받기가 CSV를 만들면 그 조회 값을 받기 목록에 넣습니다."""
    if not (_stat_html_host(page) or _stat_html_host(final)):
        return []
    ids = _kosis_table_ids(page) or _kosis_table_ids(final)
    if not ids or "statHtml" not in str(page) + str(final):
        return []
    origin = _kosis_origin(page if _stat_html_host(page) else final)
    form_url = origin + "/statHtml/directDownDiv.do"
    try:
        html, _final, _kind, _attachment = _fetch(
            form_url, "POST",
            {"orgId": ids["orgId"], "tblId": ids["tblId"], "vwCd": ids["vwCd"], "listId": ids["listId"]},
            referer=page or final)
    except ValueError:
        return []
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    form = soup.find("form")
    file_type = soup.find("select", id="downLargeFileType") or soup.find("select", attrs={"name": "downLargeFileType"})
    if form is None or file_type is None:
        return []
    fields = {}
    for element in form.find_all(["input", "select"]):
        name = element.get("name")
        if not name or not (QUERY.fullmatch(name) or NAME.fullmatch(name)):
            continue
        if element.name == "select":
            option = element.find("option", selected=True) or element.find("option")
            fields[name] = option.get("value") if option and option.get("value") is not None else ""
        elif element.get("type") in {"checkbox", "radio"} and not element.has_attr("checked"):
            continue
        else:
            fields[name] = element.get("value") or ""
    kinds = {str(option.get("value") or "") for option in file_type.find_all("option")}
    if "csv" not in kinds:
        return []
    period = ""
    try:
        periods, _final, _kind, _attachment = _fetch(
            origin + "/statHtml/directDownPrdDe.do", "POST",
            {"orgId": ids["orgId"], "tblId": ids["tblId"], "prdSe": "M", "pub": "", "dbUser": fields.get("dbUser") or "NSI.", "st": ""},
            referer=form_url)
        found = re.search(r"""<(?:option|input)[^>]*value=["'](\d{6})["']""", periods or "")
        period = found.group(1) if found else ""
    except ValueError:
        period = ""
    if not period:
        return []
    fields.update({
        "downLargeFileType": "csv",
        "prdSe": "M",
        "prdDe": period + ",",
        "PRD_DE": period,
    })
    try:
        fields = _fields(fields)
    except ValueError:
        return []
    label = "통계표 CSV"
    title = soup.find("title")
    heading = " ".join((title.get_text(" ", strip=True) if title else "").split())
    if heading and heading != "KOSIS":
        label = heading[:60] + " CSV"
    return [{
        "label": label,
        "url": origin + "/statHtml/makeLarge.do",
        "method": "POST",
        "params": fields,
        "media": "text/csv",
        "kosis_file": origin + "/statHtml/downLarge.do",
        "kosis_home": origin + "/",
    }]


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


def _embedded(soup, url):
    """화면에 링크가 없고 메뉴와 파일 주소가 JSON에 있으면 그 목록을 읽습니다."""
    menus, downloads = [], []
    seen_menu, seen_file = set(), set()

    def add_menu(label, href):
        label = " ".join(str(label or "").split())[:80]
        href = str(href or "").strip()
        if not label or not href or href.startswith("#"):
            return
        # 화면 안 이동 이름은 주소가 아니므로 메뉴에 넣지 않습니다.
        if not re.match(r"https?://|/|\./|\?", href) and "/" not in href:
            return
        try:
            target = _page_url(urljoin(url, href))
        except ValueError:
            return
        if target in seen_menu or target == url or not _menu_host(target, url, label):
            return
        seen_menu.add(target)
        menus.append({"action": target, "label": label, "method": "GET", "fields": {}})

    def add_file(label, href):
        try:
            absolute = _page_url(urljoin(url, str(href)).split("#", 1)[0])
        except ValueError:
            return
        if absolute in seen_file or not _same_site(absolute, url):
            return
        if not re.search(r"\.(?:xlsx?|ods|csv|tsv|xml|zip)$", _file_tail(absolute), re.I):
            add_menu(label, href)
            return
        seen_file.add(absolute)
        name = _file_tail(absolute)
        text = " ".join(str(label or name).split())[:85] or name
        if name and name not in text:
            room = max(0, 85 - len(name) - 1)
            text = f"{text[:room].rstrip()} {name}".strip()
        downloads.append({"label": text or name, **_response_request(absolute, "GET", None)})

    def walk(value):
        if len(menus) >= 400 and len(downloads) >= MAX_OPTIONS:
            return
        if isinstance(value, dict):
            link = value.get("Link") if isinstance(value.get("Link"), dict) else {}
            title = value.get("Title") or value.get("Name") or value.get("FileName") or ""
            if value.get("DocumentLink"):
                add_file(title, value.get("DocumentLink"))
            elif link.get("LinkURL"):
                add_file(title, link.get("LinkURL"))
            nested = value.get("link") if isinstance(value.get("link"), dict) else {}
            nested_href = nested.get("url") or nested.get("href") or nested.get("LinkURL")
            if value.get("header") and nested_href:
                add_file(value.get("header"), nested_href)
            href = value.get("url") or value.get("href")
            label = value.get("text") or value.get("title") or value.get("label") or title
            if href and label:
                add_file(label, href)
            content = value.get("Content")
            if isinstance(content, str) and "<a " in content:
                from bs4 import BeautifulSoup
                fragment = BeautifulSoup(content, "html.parser")
                for item in _downloads(fragment, url):
                    add_file(item.get("label"), item.get("url"))
                for anchor in fragment.find_all("a", href=True):
                    add_menu(anchor.get_text(" ", strip=True), anchor.get("href"))
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    def read_json(raw):
        raw = str(raw or "").strip()
        if raw[:1] not in "{[":
            return
        try:
            walk(json.loads(raw))
        except json.JSONDecodeError:
            return

    for node in soup.find_all(True):
        if node.name != "a" and node.get("href") and not str(node.get("href")).lstrip().startswith(("{", "[")):
            label = node.get("label") or node.get("aria-label") or node.get_text(" ", strip=True)
            add_file(label, node.get("href"))
        for key, raw in node.attrs.items():
            if key in {"class", "style", "id"}:
                continue
            if isinstance(raw, list):
                raw = " ".join(str(part) for part in raw)
            read_json(raw)
    subject = re.compile(
        r"통계|데이터|금리|공시|물가|지표|환율|가격|統計|金利|物価|數據|статист|"
        r"statist|statíst|estadíst|statyst|datensätze|\b(?:data|datasets?|indicators?|prices?|rates?|datos|inflation)\b",
        re.I,
    )

    def rank(item):
        label = item["label"]
        data_link = re.search(r"\b(?:data|download|statistics|table)\b|자료|통계|조회|금리|공시|추이", label, re.I)
        return not subject.search(label), len(label) > 32, not data_link

    menus.sort(key=rank)
    return menus[:80], downloads[:MAX_OPTIONS]


def _view_menus(html, url):
    """주소 없는 메뉴가 스크립트로 같은 사이트 화면을 열면 그 주소를 메뉴에 넣습니다."""
    from bs4 import BeautifulSoup

    if not html or "data-view" not in html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    if not soup.select("[data-view]"):
        return []
    loader = _view_loader(html, url)
    if not loader and "<html" not in html[:200].lower():
        root = urlunsplit((*urlsplit(url)[:2], "/", "", ""))
        if root != url:
            try:
                shell, _final, _kind, _attachment = _fetch(root, "GET", None)
            except ValueError:
                shell = ""
            loader = _view_loader(shell, url)
    if not loader:
        return []
    menus = []
    seen = set()
    for element in soup.select("[data-view]"):
        view = str(element.get("data-view") or "").strip()
        label = " ".join(element.get_text(" ", strip=True).split())
        if not label or not view or ".." in view or not re.fullmatch(r"[A-Za-z0-9_./-]+", view):
            continue
        path = "/" if view == "Portada" else "/" + view.lstrip("/")
        try:
            target = _page_url(urljoin(url, path))
        except ValueError:
            continue
        if target in seen or target == url or not _same_site(target, url):
            continue
        seen.add(target)
        menus.append({"label": label[:80], "action": target, "method": "GET", "fields": {}})
        if len(menus) >= 80:
            break
    return menus


def _view_loader(html, url):
    """같은 사이트 스크립트가 data-view 값을 화면 경로로 여는지 봅니다."""
    from bs4 import BeautifulSoup

    if not html:
        return False
    skip = ("jquery", "highcharts", "gtag", "googletagmanager", "font", "vendor", "bootstrap", "popper", "modernizr")
    texts = []
    taken = 0
    base = url
    for script in BeautifulSoup(html, "html.parser").find_all("script"):
        raw = script.string or ""
        if raw.strip():
            texts.append(raw)
        src = script.get("src") or ""
        lower = src.lower()
        if not src or any(token in lower for token in skip):
            continue
        absolute = urljoin(base, src)
        if not _same_site(absolute, url):
            continue
        try:
            text, _final, _kind, _attachment = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        texts.append(text[:200_000])
        taken += 1
        if taken >= 12:
            break
    blob = "\n".join(texts)
    return "data-view" in blob and bool(re.search(r"""\.load\(\s*['"]/['"]\s*\+""", blob))


def _script_menus(html, url):
    """링크가 스크립트 JSON에만 있으면 제목과 주소를 메뉴로 읽습니다."""
    from bs4 import BeautifulSoup

    menus = []
    seen = set()

    def add(label, href):
        label = " ".join(str(label or "").split())[:80]
        if not label or not href or str(href).startswith("#"):
            return
        try:
            target = _page_url(urljoin(url, str(href)))
        except ValueError:
            return
        if target in seen or target == url or not _menu_host(target, url, label):
            return
        seen.add(target)
        menus.append({"action": target, "label": label, "method": "GET", "fields": {}})

    def walk(value):
        if len(menus) >= 80:
            return
        if isinstance(value, dict):
            if value.get("title") and value.get("url"):
                add(value.get("title"), value.get("url"))
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for script in BeautifulSoup(html or "", "html.parser").find_all("script"):
        raw = (script.string or "").strip()
        if raw[:1] not in "{[":
            continue
        try:
            walk(json.loads(raw))
        except json.JSONDecodeError:
            continue
        if len(menus) >= 80:
            break
    return menus


def _pxweb_folder(url, href):
    """통계표 목록의 나무 메뉴가 스크립트 호출이면 그 폴더 주소로 바꿉니다."""
    match = re.search(
        r"__doPostBack\(\s*['\"]([^'\"]*MenuNavigationTree)['\"]\s*,\s*['\"]([^'\"]+)['\"]",
        href or "")
    if not match:
        return ""
    token = match.group(2).replace("\\\\", "\\").split("\\")[-1]
    if token[:1] in {"p", "P"}:
        token = token[1:]
    if not re.fullmatch(r"[A-Za-z0-9_]+", token):
        return ""
    parts = urlsplit(url)
    root = re.match(r"(.*/pxweb/[^/]+/[^/]+/)", parts.path)
    if not root:
        return ""
    return urlunsplit((parts.scheme, parts.netloc, root.group(1) + token + "/", "", ""))


def _blank_link_label(anchor):
    """글 없는 받기 아이콘은 옆 제목으로 메뉴 이름을 만듭니다."""
    for parent in anchor.parents:
        if parent.name not in {"li", "article", "tr", "div"}:
            continue
        for child in parent.find_all(True):
            classes = " ".join(child.get("class") or [])
            if not re.search(r"title|heading", classes, re.I):
                continue
            text = " ".join(child.get_text(" ", strip=True).split())
            if text:
                return text[:80]
        if parent.name in {"li", "article", "tr"}:
            text = " ".join(parent.get_text(" ", strip=True).split())
            if 8 <= len(text) <= 180:
                return text[:80]
    return ""


def _labelledby_text(soup, anchor):
    """빈 링크의 이름은 aria-labelledby가 가리키는 글에서 읽습니다."""
    names = []
    for token in str(anchor.get("aria-labelledby") or "").split():
        target = soup.find(id=token)
        text = target.get_text(" ", strip=True) if target else ""
        if text:
            names.append(text)
    return " ".join(names).strip()


def _blank_script_labels(html):
    """카드 링크의 이름이 스크립트로 채워지기 전에는 비어 있는지 봅니다."""
    if not html or "aria-labelledby" not in html:
        return False
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    blank = 0
    for anchor in soup.select("a[href][aria-labelledby]"):
        if anchor.get_text(" ", strip=True) or anchor.get("aria-label") or anchor.get("title"):
            continue
        if not _labelledby_text(soup, anchor):
            blank += 1
        if blank >= 2:
            return True
    return False


def _navigation(soup, url, focus=()):
    parts = urlsplit(url)
    found = {}
    icons = []
    main_links = set()
    subject = re.compile(
        r"통계|데이터|금리|공시|물가|지표|환율|가격|統計|金利|物価|數據|статист|"
        r"statist|statíst|estadíst|statyst|datensätze|\b(?:data|datasets?|indicators?|prices?|rates?|datos|inflation)\b",
        re.I,
    )
    for anchor in soup.select("a[href]"):
        label = anchor.get_text(" ", strip=True)
        icon = False
        if not label:
            image = anchor.find("img", alt=True)
            label = (anchor.get("aria-label") or anchor.get("title") or (image["alt"] if image else "")).strip()
        if not label:
            label = _labelledby_text(soup, anchor)
        if not label:
            label = _blank_link_label(anchor)
            icon = bool(label)
        if re.fullmatch(r"read more|weiter lesen|learn more|더 보기", label, re.I):
            heading = anchor.find_previous(["h1", "h2", "h3", "h4"])
            heading_text = heading.get_text(" ", strip=True) if heading else ""
            if heading_text:
                label = heading_text
        href = anchor["href"].strip()
        if not label or not href:
            continue
        if href.startswith("#"):
            fragment = href[1:]
            # 화면 안 이동 이름은 주소가 아니므로 메뉴에 넣지 않습니다.
            if (not fragment or soup.find(id=fragment)
                    or soup.find(attrs={"name": fragment})):
                continue
        label = label[:80]
        target = _pxweb_folder(url, href) or urljoin(url, href)
        try:
            target = _page_url(target)
        except ValueError:
            continue
        host = urlsplit(target).hostname
        if not host or not _menu_host(target, url, label) or target == url:
            continue
        if icon and re.search(r"\.(?:xlsx?|ods|csv|tsv|zip|xml|pdf)$", urlsplit(target).path, re.I):
            continue
        if anchor.find_parent(["main", "article"]) or anchor.find_parent(attrs={"role": "main"}):
            main_links.add(target)
        if icon:
            if target not in found and all(item["action"] != target for item in icons):
                icons.append({"action": target, "label": label, "method": "GET", "fields": {}})
            continue
        if target not in found or (subject.search(label) and not subject.search(found[target]["label"])):
            found[target] = {"action": target, "label": label, "method": "GET", "fields": {}}

    def priority(item):
        data_link = re.search(r"data|download|statistics|table|자료|통계|조회|금리|공시|추이", item["label"], re.I)
        hits = sum(term in item["label"].casefold() for term in focus)
        linked = _linked_database(item["action"])
        return not linked, -hits, not subject.search(item["label"]), item["action"] not in main_links, not data_link

    ranked = sorted(found.values(), key=priority)
    chosen = ranked[:80]
    missing = [item for item in ranked[80:] if item["action"] in main_links and re.search(
        r"data|download|statistics|table|자료|통계|조회|금리|공시|추이|price|index|xlsx|csv|detail|result", item["label"], re.I)]
    if missing:
        chosen = list(chosen)
        for item in missing:
            drop = next((index for index in range(len(chosen) - 1, -1, -1)
                         if chosen[index]["action"] not in main_links), None)
            if drop is None:
                break
            chosen[drop] = item
        chosen = sorted(chosen, key=priority)
    chosen = chosen[:80]
    if len(chosen) < 80:
        seen = {item["action"] for item in chosen}
        for item in icons:
            if item["action"] in seen:
                continue
            chosen.append(item)
            seen.add(item["action"])
            if len(chosen) >= 80:
                break
    return chosen


def _menu_label(html, end):
    close = html.find("</a>", end)
    if close < 0:
        return ""
    chunk = re.sub(r"^[^>]*>", "", html[end:close])
    label = " ".join(re.sub(r"<[^>]+>", "", chunk).split())
    if not label or len(label) > 40 or "javascript" in label.lower():
        return ""
    return label


def _search_box(field, action):
    """검색칸 하나뿐인 양식은 메뉴를 가리지 않습니다."""
    name = str(field.get("name") or "")
    label = str(field.get("label") or "")
    # searchdate처럼 날짜를 받는 칸은 사이트 검색칸이 아닙니다.
    if re.search(r"date|일자|날짜|기준일", f"{name} {label}", re.I):
        return False
    return bool(
        re.fullmatch(r"q|query|search|text|keyword|s|st", name, re.I)
        or re.search(r"search|query|keyword|suche", f"{name} {label}", re.I)
        or "search" in urlsplit(str(action or "")).path.lower()
    )


def _aside_form(fields):
    """의견·평가만 받는 양식은 통계 조회로 보지 않습니다."""
    visible = [item for item in fields if item.get("kind") != "hidden"]
    if not visible:
        return True
    words = re.compile(r"message|comment|feedback|rating|review|email|newsletter|subscribe|의견|평가", re.I)
    if any("feedback" in str(item.get("name") or "").lower() for item in fields):
        return True
    names = {str(item.get("name") or "").lower() for item in visible}
    if names and names <= {"name", "email", "description", "message", "comment", "feedback"} and names & {
            "email", "description", "message", "comment", "feedback"}:
        return True
    if len(visible) == 1 and visible[0].get("kind") == "select" and re.search(
            r"language|lang|sprache|langue|idioma|언어",
            f"{visible[0].get('name') or ''} {visible[0].get('label') or ''}", re.I):
        return True
    return all(
        item.get("kind") in {"text", "textarea"}
        and words.search(f"{item.get('name') or ''} {item.get('label') or ''}")
        for item in visible
    )


def _form(soup, url, html):
    best = None
    best_score = 0
    for form in soup.find_all("form"):
        fields = _controls(form)
        if _aside_form(fields):
            continue
        visible = [item for item in fields if item["kind"] != "hidden"]
        search_only = len(visible) == 1 and visible[0].get("kind") == "text" and _search_box(
            visible[0], form.get("action") or "")
        score = (0 if search_only else 100) + len(visible) + sum(len(item.get("options") or []) for item in visible)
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
        method = found.group(1).upper() if found else "GET"
    if form.get("action") in (None, "", "#"):
        found = re.search(r"\.action\s*=\s*['\"]([^'\"]+)['\"]", script)
        action = urljoin(url, found.group(1) if found else urlsplit(url).path)
    scripted = _script_form_action(html, form, url)
    if scripted:
        action = scripted
    return (method if method in {"GET", "POST"} else "POST", action), fields


def _script_form_action(html, form, url):
    """조회 단추가 양식 주소를 바로잡으면 그 주소를 조회에 씁니다."""
    form_id = str(form.get("id") or form.get("name") or "")
    if not form_id or not re.fullmatch(r"[A-Za-z_][\w:-]{0,80}", form_id):
        return ""
    script = re.sub(r"//.*?$", "", _script_text(html), flags=re.M)
    pattern = (
        rf"""(?:\$\(\s*['"]#{re.escape(form_id)}['"]\s*\)|"""
        rf"""getElementById\(\s*['"]{re.escape(form_id)}['"]\s*\))"""
        rf"""\s*\.attr\(\s*['"]action['"]\s*,\s*['"]([^'"]+)['"]"""
    )
    for action in re.findall(pattern, script):
        path = action.split("#", 1)[0]
        if not path.startswith("/") or re.search(r"down|excel|csv|zip", path, re.I):
            continue
        try:
            return _page_url(urljoin(url, path))
        except ValueError:
            continue
    return ""


def _controls(form):
    fields = []
    submits = []
    for element in form.find_all(["input", "select", "textarea"]):
        name = element.get("name") or ""
        if (element.has_attr("disabled") or element.find_parent("fieldset", disabled=True)
                or not NAME.fullmatch(name) or contains_secret(name)):
            continue
        kind = (element.get("type") or element.name).lower()
        if kind in {"button", "image", "file", "password"}:
            continue
        if kind == "submit":
            value = (element.get("value") or "").strip()
            if value and len(value) <= 80 and not contains_secret(value):
                submits.append((name, value))
            continue
        if kind == "select":
            options = []
            multiple = element.has_attr("multiple")
            current = None
            selected = []
            for option in element.find_all("option"):
                value = (option.get("value") if option.get("value") is not None else option.get_text(strip=True)).strip()
                label = option.get_text(" ", strip=True) or value
                if option.has_attr("disabled") or option.find_parent("optgroup", disabled=True) or len(value) > 80 or contains_secret(value):
                    continue
                if option.has_attr("selected"):
                    current = value
                    selected.append(value)
                if len(options) >= MAX_OPTIONS:
                    continue
                options.append({"value": value, "label": label[:40], "id": _code(option.get("id")), "key": _code(option.get("data-key") or option.get("key"))})
            if options and current is None:
                current = options[0]["value"]
            fields.append(_mark(element, {"name": name, "kind": "select", "label": _label(form, element), "multiple": multiple, "value": selected if multiple else current or "", "options": options}))
        elif kind in {"radio", "checkbox"}:
            value = (element.get("value") or "").strip()
            if not value or contains_secret(value) or len(value) > 300:
                continue
            same = next((item for item in fields if item["name"] == name and item["kind"] == ("check" if kind == "checkbox" else "radio")), None)
            option = {"value": value, "label": _label(form, element) or value, "id": _code(element.get("id")), "key": _code(element.get("data-key") or element.get("key") or name), **_mark(element, {})}
            if same:
                if len(same["options"]) >= MAX_OPTIONS:
                    continue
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
            value = (element.get_text() if kind == "textarea" else element.get("value") or "").strip()
            limit = 200_000 if kind == "hidden" else 300
            if len(value) > limit or contains_secret(value):
                continue
            field = _mark(element, {"name": name, "kind": "hidden" if kind == "hidden" else "text", "label": _label(form, element), "value": value, "options": []})
            if kind == "date":
                field["date_bounds"] = [element.get("min", ""), element.get("max", "")]
            fields.append(field)
        if len(fields) >= 40:
            break
    for item in fields:
        if item["kind"] == "radio" and not item["value"] and item["options"]:
            item["value"] = item["options"][0]["value"]
    if submits:
        chosen = next((item for item in submits if re.search(
            r"download|csv|excel|조회|받기|show\s*table|viewtable", f"{item[0]} {item[1]}", re.I)), None)
        if chosen is None:
            chosen = next((item for item in submits if not re.search(
                r"select all|deselect|list view|switchlayout", f"{item[0]} {item[1]}", re.I)), submits[0])
        fields.append({"name": chosen[0], "kind": "hidden", "label": chosen[0], "value": chosen[1], "options": []})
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
    text = " ".join(element.get_text(" ", strip=True).split())[:40]
    if text and element.name in {"a", "button"} and not contains_secret(text):
        if '"' not in text:
            return {"by": "xpath", "identifier": f'//{element.name}[normalize-space()="{text}"]'}
        if "'" not in text:
            return {"by": "xpath", "identifier": f"//{element.name}[normalize-space()='{text}']"}
    name = element.get("name") or ""
    value = element.get("value") or ""
    if name and value and re.fullmatch(r"[\w.-]{1,40}", name) and re.fullmatch(r"[\w.-]{1,40}", value) and element.name == "input":
        return {"by": "css", "identifier": f"input[name='{name}'][value='{value}']"}
    if name and not contains_secret(name) and re.fullmatch(r"[A-Za-z_][\w.-]{0,40}", name):
        return {"by": "name", "identifier": name}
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
    # Drupal의 dialog-off-canvas는 본문 영역이라 팝업으로 보지 않는다.
    if re.search(r"off-canvas", blob, re.I):
        return False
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
        "label": (element.get_text(" ", strip=True) or element.get("value") or locator["identifier"])[:40],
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


def _numeric_text(value):
    text = str(value).strip().replace(",", "")
    return bool(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text))


def _record_list(value):
    return isinstance(value, list) and len(value) >= 2 and all(isinstance(row, dict) for row in value)


def _merged_records(node):
    """같은 모양의 기록 목록이 나란히 있으면 한 표로 모읍니다."""
    if not isinstance(node, dict) or len(node) < 2:
        return []
    lists = [item for item in node.values() if _record_list(item)]
    if len(lists) != len(node):
        return []
    rows = []
    for key, items in node.items():
        for item in items:
            row = dict(item)
            if not any(str(name).casefold() in {"code", "id", "currency", "name", "series"} for name in row):
                row["series"] = str(key)
            rows.append(row)
    return rows


def _numeric_rows(document):
    """JSON 안에서 숫자가 있는 기록 행 수를 셉니다."""
    best = 0
    stack = [document]
    steps = 0
    while stack and steps < 4000:
        steps += 1
        node = stack.pop()
        merged = _merged_records(node)
        candidates = [merged] if merged else []
        if _record_list(node):
            candidates.append(node)
        for rows in candidates:
            numeric = sum(_numeric_text(cell) for row in rows for cell in row.values())
            if numeric >= 4:
                best = max(best, len(rows))
        if isinstance(node, dict):
            stack.extend(item for item in node.values() if isinstance(item, (dict, list)))
        elif isinstance(node, list):
            stack.extend(item for item in node if isinstance(item, (dict, list)))
    return best


def _page_json_records(html):
    """표와 파일 주소가 없을 때 화면 JSON의 숫자 기록을 찾습니다."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    scripts = []
    node = soup.find("script", id="__NEXT_DATA__")
    if node is not None:
        scripts.append(node.string or node.get_text() or "")
    for script in soup.find_all("script", attrs={"type": "application/json"}):
        scripts.append(script.string or script.get_text() or "")
    best = 0
    for raw in scripts:
        raw = str(raw).strip()
        if raw[:1] not in "{[":
            continue
        try:
            best = max(best, _numeric_rows(json.loads(raw)))
        except json.JSONDecodeError:
            continue
    return best


def _json_link(soup, url):
    endpoints = {}
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.startswith("#"):
            continue
        try:
            absolute = _page_url(urljoin(url, href))
            parts = urlsplit(absolute)
            if _origin(absolute) != _origin(url):
                continue
            query = parse_qsl(parts.query, keep_blank_values=True)
            if not (parts.path.lower().endswith(".json") or
                    any(key.lower() == "format" and value.lower() == "json" for key, value in query)):
                continue
            endpoints[absolute] = _response_request(absolute, "GET", None)
        except ValueError:
            continue
    return next(iter(endpoints.values())) if len(endpoints) == 1 else None


def _choice_downloads(soup, url):
    """저장 형식 선택값에 들어 있는 같은 사이트 파일 주소를 받습니다."""
    found = []
    seen = set()
    for element in soup.find_all(["input", "option"]):
        raw = (element.get("value") or "").strip()
        if "downloadfile=" not in raw.lower():
            continue
        label = ""
        ident = element.get("id") or ""
        if ident:
            tag = soup.find("label", attrs={"for": ident})
            label = tag.get_text(" ", strip=True) if tag else ""
        label = label or element.get_text(" ", strip=True) or raw
        if not re.search(r"excel|xlsx?|csv|xml|zip|ods|엑셀", label, re.I):
            continue
        try:
            absolute = _page_url(urljoin(url, raw).split("#", 1)[0])
        except ValueError:
            continue
        if absolute in seen or not _same_site(absolute, url):
            continue
        seen.add(absolute)
        item = {"label": " ".join(label.split())[:85] or "파일", **_response_request(absolute, "GET", None)}
        if re.search(r"xlsx", label, re.I):
            item["media"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif re.search(r"(?<![a-z])csv(?![a-z])", label, re.I):
            item["media"] = "text/csv"
        found.append(item)
        if len(found) >= MAX_OPTIONS:
            break
    return found


def _report_label(element, label):
    heading = element.find_previous(["h1", "h2", "h3", "h4", "h5", "h6", "caption"])
    if heading and re.fullmatch(r"(?:엑셀|excel|xlsx)?\s*(?:다운로드|내려받기|받기|download)?", label, re.I):
        return " ".join((heading.get_text(" ", strip=True) + " " + label).split())
    return label


def _downloads(soup, url):
    found = []
    seen = set()
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.lower().startswith("javascript") or href.startswith("#"):
            continue
        label = (link.get_text(" ", strip=True) or link.get("aria-label") or link.get("title") or "").strip()
        media = link.get("type", "").partition(";")[0].strip().lower()
        try:
            absolute = _page_url(urljoin(url, href).split("#", 1)[0])
            parts = urlsplit(absolute)
            if absolute in seen:
                kind = label.strip().lower()
                media_hint = {
                    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "xls": "application/vnd.ms-excel",
                    "csv": "text/csv",
                    "zip": "application/zip",
                    "xml": "application/xml",
                    "ods": "application/vnd.oasis.opendocument.spreadsheet",
                }.get(kind)
                if media_hint:
                    for item in found:
                        if item.get("url") == _page_url(absolute) and not item.get("media"):
                            item["media"] = media_hint
                continue
            if not _same_site(absolute, url):
                continue
            hints = f"{parts.path} {link.get('download') or ''}"
            tail = _file_tail(absolute)
            workbook = bool(re.search(r"\.xlsx$", tail, re.I))
            feed = bool(re.search(r"rss|atom|sitemap|feed", f"{parts.path} {tail}", re.I))
            xml_data = tail.lower().endswith(".xml") and not feed
            data_file = bool(re.search(r"\.(?:xlsx?|ods|csv|tsv|zip)$", tail, re.I)) or xml_data
            page_link = bool(re.search(r"\.(?:html?|shtml)$", parts.path, re.I))
            query_file = any(
                key.lower() in {"filetype", "format", "type", "download", "output"}
                and re.fullmatch(r"csv|tsv|xml|zip|ods|xlsx?|sdmx|sdmx-csv", value or "", re.I)
                for key, value in parse_qsl(parts.query, keep_blank_values=True))
            document_file = _document_query(parts.query)
            file_hint = bool(link.get("download")) or _api_media(media) or media in _FILE_MEDIA or xml_data or data_file or query_file or document_file
            # 안내 화면 글에 Excel이 있어도 파일 주소가 아니면 메뉴로 둡니다.
            if page_link and not file_hint:
                continue
            excel_page = any(
                key.lower() == "output" and str(value or "").lower() == "excel"
                for key, value in parse_qsl(parts.query, keep_blank_values=True))
            if excel_page and not file_hint and not re.search(
                    r"download|export|excel|xlsx?", parts.path, re.I):
                continue
            slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
            if (not file_hint and not parts.query and "." not in slug and "-" in slug
                    and not re.search(r"download|export", parts.path, re.I)):
                continue
            path_file = bool(re.search(
                r"(?<![a-z])(?:excel|xlsx?|ods|csv|tsv|zip|sdmx)(?![a-z])|엑셀", hints, re.I))
            label_file = bool(re.search(
                r"(?<![a-z])(?:excel|xlsx?|ods|csv|tsv|zip|sdmx)(?![a-z])|엑셀", label, re.I))
            pageish = (not parts.query and not data_file and not re.search(
                r"download|export|file|excel|csv|zip|sdmx", parts.path, re.I))
            short_file = bool(re.fullmatch(r"xlsx?|ods|csv|tsv|zip|excel|엑셀", label, re.I))
            if not (file_hint or data_file and re.search(r"sdmx", f"{hints} {label}", re.I) or path_file
                    or label_file and (short_file or not pageish)):
                continue
            request = _response_request(_page_url(absolute), "GET", None)
        except ValueError:
            continue
        if workbook:
            label = _report_label(link, label)
        short_kind = label.strip().lower()
        if re.fullmatch(
                r"다운로드|파일받기|download|excel|xlsx?|csv|엑셀|(?:excel|xlsx?|csv)\s+report|"
                r"here|click here|by clicking here|ici|cliquez ici",
                label, re.I):
            row = link.find_parent(["li", "tr", "article", "p"])
            if row:
                label = row.get_text(" ", strip=True)
        seen.add(absolute)
        item = {"label": " ".join(label.split())[:85] or "파일", **request}
        # 짧은 파일 이름이나 잘리기 전 안내 글로 확장자 없는 받기의 형식을 남깁니다.
        media_hint = {
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xls": "application/vnd.ms-excel",
            "csv": "text/csv",
            "zip": "application/zip",
            "xml": "application/xml",
            "ods": "application/vnd.oasis.opendocument.spreadsheet",
        }.get(short_kind) or _hint_media({**item, "label": " ".join(label.split())})
        if media_hint and "." not in _file_tail(item["url"], item.get("params")):
            item["media"] = media_hint
        popup_label = ""
        for parent in link.parents:
            if not _is_popup(parent):
                continue
            heading = parent.find(["h1", "h2", "h3", "h4", "legend"])
            popup_label = " ".join((heading.get_text(" ", strip=True) if heading else parent.get("aria-label") or "팝업").split())[:40]
            break
        if popup_label:
            item["popup_label"] = popup_label
        if workbook:
            item["workbook"] = True
        found.append(item)
        if len(found) >= MAX_OPTIONS:
            break
    # 같은 이름의 파일이 여러 개면 초보자가 구분하도록 파일 이름을 붙인다.
    for item in found:
        name = _file_tail(item["url"], item.get("params"))
        if "." not in name:
            name = ""
        kind = str((item.get("params") or {}).get("filetype") or (item.get("params") or {}).get("format") or "")
        if kind and kind.lower() not in item["label"].lower():
            name = f"{name} {kind}".strip()
        if name and name not in item["label"]:
            room = max(0, 85 - len(name) - 1)
            item["label"] = f"{item['label'][:room].rstrip()} {name}".strip()
    def identity(item):
        return item["url"], item.get("params")

    for item in _onclick_downloads(soup, url):
        if any(identity(item) == identity(other) for other in found):
            continue
        found.append(item)
    # 확장자가 명확한 첨부를 다운로드 안내 페이지보다 먼저 제시한다.
    return sorted(found, key=lambda x: not re.search(r"\.(?:xlsx?|ods|csv|tsv|xml|zip)$", _file_tail(x["url"], x.get("params")), re.I))


def _script_text(html):
    return "\n".join(re.findall(r"<script\b[^>]*>(.*?)</script>", html or "", flags=re.I | re.S))


def _function_body(script, name):
    match = re.search(rf"function\s+{re.escape(name)}\s*\([^)]*\)\s*\{{", script or "")
    if not match:
        return ""
    depth = 1
    for index in range(match.end(), len(script)):
        if script[index] == "{":
            depth += 1
        elif script[index] == "}":
            depth -= 1
            if depth == 0:
                return script[match.end():index]
    return ""


def _form_script_downloads(html, url):
    """받기 단추가 조회 양식을 파일 주소로 보내면 그 요청을 목록에 넣습니다."""
    from bs4 import BeautifulSoup

    script = _script_text(html)
    if ".submit" not in script or "action" not in script:
        return []
    soup = BeautifulSoup(html or "", "html.parser")
    found = []
    seen = set()
    for element in soup.find_all(["button", "a", "input"]):
        handler = element.get("onclick") or ""
        call = re.search(r"""([A-Za-z_]\w*)\(\s*['"]([^'"]{1,40})['"]""", handler)
        if not call:
            continue
        label = " ".join((element.get_text(" ", strip=True) or element.get("value") or "").split())
        if not re.search(r"download|받기|내려받|excel|csv|zip|xml|엑셀", label, re.I):
            continue
        token = call.group(2).strip()
        if "/" in token or token.lower().startswith("http") or "." in token:
            continue
        body = re.sub(r"//.*?$", "", _function_body(script, call.group(1)), flags=re.M)
        if not body or ".submit" not in body:
            continue
        form = None
        picked = re.search(r"""\$\(\s*['"]#([^'"]+)['"]\s*\)""", body) or re.search(
            r"""getElementById\(\s*['"]([^'"]+)['"]""", body)
        if picked:
            form = soup.find("form", id=picked.group(1)) or soup.find("form", attrs={"name": picked.group(1)})
        if form is None:
            continue
        branch = re.search(
            rf"""==\s*['"]{re.escape(token)}['"][\s\S]{{0,500}}?action['"]\s*,\s*['"]([^'"]+)['"]""",
            body)
        action = branch.group(1) if branch else ""
        if not action:
            only = re.findall(r"""action['"]\s*,\s*['"]([^'"]+)['"]""", body)
            action = only[0] if len(only) == 1 else ""
        if not action:
            continue
        try:
            absolute = _page_url(urljoin(url, action.replace("&amp;", "&")))
        except ValueError:
            continue
        if absolute in seen or not _same_site(absolute, url):
            continue
        fields = {item["name"]: item.get("value") or "" for item in _controls(form) if item.get("name")}
        method = (form.get("method") or "POST").upper()
        if method not in {"GET", "POST"}:
            method = "POST"
        item = {"label": label[:85] or "파일", **_response_request(absolute, method, fields)}
        media = _hint_media(item)
        if media:
            item["media"] = media
        seen.add(absolute)
        found.append(item)
    return found


def _onclick_downloads(soup, url):
    """받기 단추가 스크립트로 여는 같은 사이트 주소를 파일 목록에 넣습니다."""
    found = []
    seen = set()
    for element in soup.find_all(["button", "a", "input"]):
        handler = element.get("onclick") or ""
        if not handler and str(element.get("href", "")).lower().startswith("javascript:"):
            handler = element["href"]
        match = re.search(r"""download\w*\(\s*['"]([^'"]+)['"]""", handler, re.I)
        if not match:
            continue
        label = " ".join((element.get_text(" ", strip=True) or element.get("value") or "").split())
        if not re.search(r"download|다운로드|받기|내려받|엑셀|excel|csv|zip|xml", label, re.I):
            continue
        target = match.group(1).replace("&amp;", "&").strip()
        # fncDownload('Csv')처럼 형식 이름만 넘기면 파일 주소가 아닙니다.
        if not re.search(r"^(?:https?:)?/|[/?]|\.[A-Za-z]{2,4}(?:$|\?)", target):
            continue
        try:
            absolute = _page_url(urljoin(url, target))
        except ValueError:
            continue
        if absolute in seen or not _same_site(absolute, url):
            continue
        seen.add(absolute)
        item = _response_request(absolute, "GET", None)
        if _file_tail(absolute).lower().endswith(".xlsx"):
            item["workbook"] = True
            label = _report_label(element, label)
        found.append({"label": label[:85] or "파일", **item})
    return found


def _file_downloads(downloads):
    """주소 끝에 파일 확장자가 있는 받기만 실제 파일로 봅니다."""
    found = []
    for item in downloads or []:
        if re.search(r"\.(?:xlsx?|ods|csv|tsv|xml|zip)$", _file_tail(item.get("url"), item.get("params")), re.I):
            found.append(item)
    return found


def _wants_rendered_table(html, view):
    """받기 안내는 있는데 첫 HTML에 숫자 표가 없으면 브라우저로 다시 읽습니다."""
    if view.get("tables") or _file_downloads(view.get("downloads") or []):
        return False
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", html or "", flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return bool(re.search(r"download|받기|다운로드", text, re.I)
                and re.search(r"xlsx|\bxls\b|excel|엑셀|csv|zip", text, re.I))


def _wants_sheet_table(html, view):
    """안내 표만 있고 통계 시트는 브라우저가 그리는지 봅니다."""
    if not re.search(r"statEasySheet|IBSheet|ibsheet", html or "", re.I):
        return False
    for table in view.get("tables") or []:
        for row in table.get("rows") or []:
            if any(re.search(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+", str(cell)) for cell in row):
                return False
    return True


def _wants_filled_downloads(html, view):
    """파일 받기 칸은 보이지만 첫 HTML에는 파일 주소가 없는지 봅니다."""
    if view.get("tables") or _file_downloads(view.get("downloads") or []):
        return False
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", html or "", flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return bool(re.search(r"file download|파일 다운로드|click here to download", text, re.I))


def _wants_rendered_files(html, view):
    """목록 글은 파일 받기를 말하지만 첫 HTML에는 파일 주소가 없는지 봅니다."""
    labels = " ".join(
        str(item.get("label") or "")
        for item in [*(view.get("menus") or []), *(view.get("more_menus") or []), *(view.get("downloads") or [])]
    )
    return bool(re.search(r"download|받기", labels, re.I) and re.search(r"xlsx|excel|엑셀|csv|zip", labels, re.I))


def _published_files(downloads, page):
    """확장자 없는 문서 받기는 실제 파일 형식을 보고 표 파일만 남깁니다."""
    kept = []
    for item in downloads:
        query = urlsplit(str(item.get("url") or "")).query
        path = urlsplit(str(item.get("url") or "")).path
        hint = f"{item.get('label') or ''} {query}"
        unnamed = "." not in path.rsplit("/", 1)[-1] and re.search(r"download|받기|xlsx|excel|엑셀", hint, re.I)
        extensionless = "." not in path.rsplit("/", 1)[-1]
        if not extensionless and (item.get("media") or not (_document_query(query) or unnamed)):
            kept.append(item)
            continue
        if extensionless and not (item.get("media") or _document_query(query) or unnamed):
            kept.append(item)
            continue
        try:
            body, final, content_type, attachment = _fetch(
                item["url"], item.get("method") or "GET", item.get("params") or {}, referer=page)
        except ValueError:
            kept.append(item)
            continue
        media = _download_media(final, (content_type or "").partition(";")[0].strip().lower())
        if media == "application/pdf" or str(body or "").lstrip().startswith("%PDF"):
            continue
        if media in {"text/html", "application/xhtml+xml"} and not attachment:
            continue
        if media in _FILE_MEDIA or _csv_media(media) or _xml_media(media) or attachment:
            if media in {"", "application/octet-stream", "binary/octet-stream", "application/download"} and item.get("media"):
                media = item["media"]
            item = {**item, "media": media}
            if media in {"application/zip", "application/x-zip-compressed"} and _zip_xml_only(
                    item["url"], item.get("method") or "GET", item.get("params") or {}, page):
                item["zip_xml"] = True
        kept.append(item)
    return kept


def _zip_xml_only(url, method, fields, page):
    """ZIP 안에 CSV나 엑셀이 없고 XML만 있으면 그 XML을 표로 읽습니다."""
    import urllib.request
    import zipfile
    from io import BytesIO

    target = url
    if method == "GET" and fields:
        parts = urlsplit(url)
        query = urlencode([(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key not in fields]
                          + list(fields.items()), doseq=True)
        target = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
    headers = {"User-Agent": "PyNote/1.0", "Accept": "*/*"}
    if page:
        headers["Referer"] = page
    try:
        request = urllib.request.Request(target, method="GET", headers=headers)
        with urllib.request.urlopen(request, timeout=20) as response:
            blob = response.read(8_000_000)
        names = zipfile.ZipFile(BytesIO(blob)).namelist()
    except Exception:
        return False
    tables = [name for name in names if name.lower().endswith((".csv", ".tsv", ".xls", ".xlsx"))]
    xmls = [name for name in names if name.lower().endswith(".xml") and name != "[Content_Types].xml" and not name.startswith("xl/")]
    return bool(xmls) and not tables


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


def _measure_cells(rows):
    score = 0
    for row in rows[1:]:
        for cell in row:
            token = str(cell).strip().replace(" ", "").replace(",", "")
            if token.endswith("%"):
                token = token[:-1]
            if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", token or ""):
                score += 1
    return score


def _table_kind(rows):
    header = " ".join(rows[0]).casefold()
    if re.search(r"공시대상|공시기준|유의사항|안내사항|사이트 주소|문의처|연락처|update frequency|last updated.*link", header):
        return "안내"
    data = rows[1:]
    measured = sum(_measure_cells([[], row[1:]]) > 0 for row in data)
    if not measured:
        return "안내" if not _measure_cells(rows) else "확인 필요"
    metric = re.search(r"금리|환율|가격|수량|지수|단가|인구|세입|규모|통계|물가|시점|날짜|연도|일자|rate|price|index|date|value|yield|quantity|amount|cpi|20\d{2}", header)
    if metric or (measured >= 2 and measured * 2 >= len(data)):
        return "수치"
    return "확인 필요"


def _tables(soup):
    found = []
    for table in soup.find_all("table"):
        rows = _table_rows(table)
        if len(rows) < 2:
            continue
        caption = table.find("caption", recursive=False)
        if caption and re.search(r"공시기준변경(?:내용|내역|이력)|공시기준개정이력|공시유의사항",
                                 re.sub(r"\s+", "", caption.get_text())):
            continue
        # 달력 날짜나 쿠키 보존 기간이 통계 수치로 선택되는 것을 막는다.
        labels = " ".join(rows[0]).casefold()
        if ("cookie name" in labels and ("expiration" in labels or "purpose" in labels)
                or "쿠키명" in labels and "보유기간" in labels):
            continue
        containers = [table, *list(table.parents)[:3]]
        if any(re.search(r"(?:^|[-_])(?:datepicker|cookie[-_](?:table|consent|details|banner))(?:[-_]|$)",
                         token, re.I)
               for node in containers
               for token in [node.get("id") or "", *node.get("class", [])]):
            continue
        tag_id = table.get("id") or ""
        if (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,198}", tag_id)
                and len(soup.find_all(id=tag_id, limit=2)) == 1):
            selector = f"#{tag_id}"
        else:
            chain = []
            for tag in [table, *table.parents]:
                if tag.name == "[document]":
                    break
                chain.append(f"{tag.name}:nth-of-type({len(tag.find_previous_siblings(tag.name)) + 1})")
            selector = " > ".join(reversed(chain))
            if len(selector) > 200:
                for depth in range(1, len(chain)):
                    candidate = " > ".join(reversed(chain[:depth]))
                    if len(candidate) > 200:
                        break
                    matches = soup.select(candidate, limit=2)
                    if len(matches) == 1 and matches[0] is table:
                        selector = candidate
                        break
            if len(selector) > 200:
                for depth, parent in enumerate(table.parents, 1):
                    anchor = parent.get("id") or ""
                    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,180}", anchor):
                        continue
                    path = " > ".join(reversed(chain[:depth]))
                    for candidate in (f"#{anchor} table", f"#{anchor} > {path}"):
                        if len(candidate) <= 200:
                            matches = soup.select(candidate, limit=2)
                            if len(matches) == 1 and matches[0] is table:
                                selector = candidate
                                break
                    if len(selector) <= 200:
                        break
        preview = [row[:12] for row in rows[:8]]
        found.append({
            "selector": selector,
            "headers": preview[0],
            "rows": preview[1:6],
            "count": len(rows) - 1,
            "score": _measure_cells(rows),
            "category": _table_kind(rows),
        })
    found.sort(key=lambda item: ({"수치": 2, "확인 필요": 1, "안내": 0}[item["category"]],
                                 item["score"], item["count"]), reverse=True)
    return [{key: value for key, value in item.items() if key != "score"} for item in found[:4]]


def _script_file_urls(text, page, query):
    aliases = dict(re.findall(
        r"""(?:const|let|var)?\s*([A-Za-z_]\w*)\s*=\s*getParam\(\s*['"]([^'"]+)['"]\s*\)""", text))
    found = []
    token = r"""(?:'[^']*'|"[^"]*"|[A-Za-z_]\w*)"""
    for match in re.finditer(token + r"(?:\s*\+\s*" + token + r")+", text):
        parts = []
        ready = True
        for piece in re.split(r"\s*\+\s*", match.group(0)):
            if piece[:1] in {"'", '"'}:
                parts.append(piece[1:-1])
                continue
            value = query.get(aliases.get(piece, piece))
            if not value or contains_secret(value):
                ready = False
                break
            parts.append(value)
        built = "".join(parts)
        if not ready or not re.search(r"\.(?:xlsx|xls|csv|zip|xml)$", built, re.I) or ".." in built:
            continue
        try:
            absolute = _page_url(urljoin(page, built))
        except ValueError:
            continue
        if _same_site(absolute, page):
            found.append(absolute)
    return found


def _script_downloads(html, url):
    """화면에 파일 링크가 없고 스크립트가 주소를 만들면 그 파일을 목록에 넣습니다."""
    from bs4 import BeautifulSoup

    query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    found = []
    seen = set()
    taken = 0
    skip = ("jquery", "highcharts", "gtag", "googletagmanager", "font", "vendor")
    base = _document_base(html, url)
    for script in BeautifulSoup(html, "html.parser").find_all("script", src=True):
        src = script.get("src") or ""
        lower = src.lower()
        if not src or any(token in lower for token in skip):
            continue
        absolute = urljoin(base, src)
        if not _same_site(absolute, url):
            continue
        try:
            text, _final, _kind, _attachment = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        taken += 1
        for file_url in _script_file_urls(text[:200_000], url, query):
            if file_url in seen:
                continue
            seen.add(file_url)
            try:
                _body, final, media, attachment = _fetch(file_url, "GET", None)
            except ValueError:
                continue
            if not (attachment or media in _FILE_MEDIA or _xml_media(media) or _csv_media(media)):
                continue
            name = urlsplit(final).path.rsplit("/", 1)[-1] or "파일"
            item = {"label": name, **_response_request(final, "GET", None)}
            if name.lower().endswith(".xlsx"):
                item["workbook"] = True
            found.append(item)
        if found or taken >= 8:
            break
    return (found or _dated_xml_downloads(html, url) or _script_series_csv(html, url)
            or _script_query_downloads(html, url))


def _dated_xml_downloads(html, url):
    """조회 단추가 날짜로 XML 주소를 만들면 최근 파일을 목록에 넣습니다."""
    from datetime import date, timedelta

    text = html or ""
    if "DDMMYYYY" not in text or "YYYYMM" not in text or ".xml" not in text:
        return []
    match = re.search(r"""(?:subfolder|folder)\s*=\s*['"]([A-Za-z0-9_-]{1,40})['"]""", text)
    if not match:
        return []
    folder = match.group(1)
    today = date.today()
    for delta in range(8):
        day = today - timedelta(days=delta)
        path = f"/{folder}/{day:%Y%m}/{day:%d%m%Y}.xml"
        try:
            absolute = _page_url(urljoin(url, path))
        except ValueError:
            continue
        if not _same_site(absolute, url):
            continue
        try:
            body, final, media, attachment = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        sample = body or ""
        if not (_xml_media(media) or sample.lstrip().startswith("<")):
            continue
        name = urlsplit(final).path.rsplit("/", 1)[-1] or "파일"
        return [{"label": name, "media": media or "application/xml", **_response_request(final, "GET", None)}]
    return []


def _linked_scripts(html, url):
    """기준 주소의 스크립트와 그 스크립트가 바로 불러오는 파일을 읽습니다."""
    from bs4 import BeautifulSoup

    base = _document_base(html, url)
    queue = []
    for script in BeautifulSoup(html or "", "html.parser").find_all("script", src=True):
        src = script.get("src") or ""
        if src:
            queue.append(urljoin(base, src))
    texts = []
    seen = set()
    taken = 0
    while queue and taken < 16:
        absolute = queue.pop(0)
        if absolute in seen or not _same_site(absolute, url):
            continue
        seen.add(absolute)
        try:
            text, final, _kind, _attachment = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        if (text or "").lstrip()[:1] == "<":
            continue
        taken += 1
        texts.append(text[:200_000])
        blob = "\n".join(texts)
        if "/rest/data" in blob and "https://api." in blob:
            break
        for match in re.finditer(r"""(?:from|import)\s*\(?\s*['"](\./[^'"]+\.js)['"]""", text):
            queue.append(urljoin(final, match.group(1)))
    return texts


def _component_series(value):
    """화면 구성값의 계열 이름에서 숫자 코드만 남깁니다."""
    found = []
    for part in str(value or "").split("|"):
        token = part.strip()
        if "-" in token:
            token = token.rsplit("-", 1)[-1].strip()
        if re.fullmatch(r"\d{3,12}", token) and token not in found:
            found.append(token)
    return found


def _script_query_downloads(html, url):
    """스크립트가 조회 값으로 CSV 주소를 만들면 확인된 파일을 목록에 넣습니다."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    components = []
    for tag in soup.select("[data-json]"):
        try:
            data = json.loads(tag.get("data-json") or "")
        except ValueError:
            continue
        if isinstance(data, dict) and _component_series(data.get("ind")):
            components.append(data)
    if not components:
        return []
    script = ""
    taken = 0
    base = _document_base(html, url)
    skip = ("jquery", "highcharts", "gtag", "googletagmanager", "font", "vendor")
    for tag in soup.find_all("script", src=True):
        src = tag.get("src") or ""
        lower = src.lower()
        if not src or any(token in lower for token in skip):
            continue
        absolute = urljoin(base, src)
        if not _same_site(absolute, url):
            continue
        try:
            text, _final, _kind, _attachment = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        taken += 1
        if "FileFormat=csv" in (text or "") and ".aspx?" in (text or ""):
            script = text
            break
        if taken >= 24:
            break
    if not script:
        return []
    path = re.search(r"""([A-Za-z0-9_./-]+\.aspx)\?""", script)
    if not path or "FileFormat=csv" not in script:
        return []
    found = []
    seen = set()
    ranked = sorted(components, key=lambda item: len(_component_series(item.get("ind"))), reverse=True)
    for data in ranked:
        series = _component_series(data.get("ind"))
        area = str(data.get("ag") or "")
        if area == "0|0" and '"0|0"' in script and 'd="00"' in script:
            area = "00"
        elif re.fullmatch(r"[0-9|,]+", area or ""):
            area = area.replace("|", "_")
        else:
            area = "00"
        start = str(data.get("pi") or "")
        topic = str(data.get("tematica") or "")
        lang = str(data.get("lang") or "es")
        if not series or not re.fullmatch(r"\d{4}", start) or not topic.isdigit():
            continue
        query = {
            "cveser": ",".join(series),
            "ag": area,
            "bie": "false" if topic not in {"", "0"} else "true",
            "aamin": start,
            "aamax": "9999" if "9999" in script else "",
            "ordena": "a",
            "ordenaPeriodo": "ap",
            "orientacion": "v",
            "frecuencia": "Todo",
            "estadistico": "false",
            "esquema": "",
            "bdesplaza": "False",
            "FileFormat": "csv",
            "tc": "indicadorVertical",
            "subapp": "",
            "tematica": topic,
            "tyExp": "1",
            "lang": lang if lang in {"es", "en"} else "es",
        }
        if not query["aamax"] or "cveser=" not in script or "aamin=" not in script:
            continue
        bases = [url]
        origin = urlsplit(url)
        root = urlunsplit((origin.scheme, origin.netloc, "/", "", ""))
        if root not in bases:
            bases.append(root)
        body = final = media = attachment = None
        for base in bases:
            try:
                candidate = _page_url(urljoin(base, path.group(1) + "?" + urlencode(query)))
                body, final, media, attachment = _fetch(candidate, "GET", None)
            except ValueError:
                continue
            sample = body or ""
            periods = [line for line in sample.splitlines() if re.match(r"\d{4}[/-]", line.lstrip('"'))]
            if sample.lstrip()[:1] != "<" and (_csv_media(media) or attachment) and len(periods) >= 3:
                break
        else:
            continue
        sample = body or ""
        periods = [line for line in sample.splitlines() if re.match(r"\d{4}[/-]", line.lstrip('"'))]
        if len(periods) < 3 or final in seen or not _same_site(final, url):
            continue
        seen.add(final)
        label = "CSV " + ",".join(series[:3])
        found.append({"label": label, "media": media or "text/csv", **_response_request(final, "GET", None)})
        if len(found) >= 3:
            break
    return found


def _script_series_csv(html, url):
    """스크립트가 통계 조회 주소를 만들고 화면 주소가 계열을 가리키면 CSV를 목록에 넣습니다."""
    bits = [bit for bit in urlsplit(url).path.split("/") if bit]
    if len(bits) < 2:
        return []
    flow, key = bits[-2], bits[-1]
    token = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\Z")
    if (not token.fullmatch(flow) or not token.fullmatch(key) or not re.search(r"[0-9.]", key)
            or re.search(r"\.(?:html?|shtml|php|jsp|aspx)$", key, re.I)):
        return []
    blob = "\n".join(_linked_scripts(html, url))
    if "/rest/data" not in blob:
        return []
    hosts = []
    for match in re.finditer(r"https://api\.[A-Za-z0-9.-]+", blob):
        host = match.group(0).rstrip(".")
        if re.search(r"preview|dev\.|\.internal", host, re.I):
            continue
        if _same_site(host, url) and host not in hosts:
            hosts.append(host)
    if not hosts:
        return []
    lang = re.search(r"""<html\b[^>]*\blang\s*=\s*['"]([A-Za-z]{2})""", html or "", re.I)
    query = "format=csv" + (f"&lang={lang.group(1).lower()}" if lang else "")
    for host in hosts[:2]:
        try:
            candidate = _page_url(f"{host}/rest/data/{flow}/{key}?{query}")
            _body, final, media, attachment = _fetch(candidate, "GET", None)
        except ValueError:
            continue
        if not (attachment or _csv_media(media)):
            continue
        return [{"label": f"{key} CSV", **_response_request(final, "GET", None)}]
    return []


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
        absolute = urljoin(_document_base(html, url), src)
        if urlsplit(absolute).hostname != host:
            continue
        try:
            text, _final, _kind, _attachment = _fetch(absolute, "GET", None)
        except ValueError:
            continue
        chunks.append(text[:200_000])
        taken += 1
        if taken >= 4:
            break
    return "\n".join(chunks)


def _code(value):
    text = str(value or "").strip()
    if not text or contains_secret(text) or not CODE.fullmatch(text):
        return ""
    return text


def _freq_option(option):
    raw = str(option.get("value") or "").strip()
    lower = raw.lower()
    upper = raw.upper()
    key = ""
    if lower in UNIT_ORDER:
        key = lower
    elif upper in FREQ_UNIT:
        key = FREQ_UNIT[upper]
    else:
        key = LABEL_UNITS.get(option.get("label") or "") or ""
    if not key:
        return None
    freq = FREQ_CODE[key]
    return {
        "value": raw or freq,
        "label": option.get("label") or FREQ_LABEL[freq],
        "freq": freq,
        "id": _code(option.get("id")),
        "key": _code(option.get("key")),
    }


def _meta_option(option, field_name):
    value = _code(option.get("value"))
    ident = _code(option.get("id"))
    key = _code(option.get("key")) or _code(field_name)
    code = _code(option.get("code")) or value or ident or key
    if not code:
        return None
    label = str(option.get("label") or code)[:40]
    return {"code": code, "label": label, "id": ident, "value": value, "key": key}


def _period(fields, html):
    units = []
    catalog = []
    unit_field = ""
    skipped_week = False
    for item in fields:
        if item["kind"] not in {"radio", "select"}:
            continue
        matched = [one for one in (_freq_option(option) for option in item["options"]) if one]
        if not matched or (len(matched) < 2 and not (
                len(item["options"]) == 1 and
                re.search(r"주기|frequency|^freq$|^term$", item["label"] + " " + item["name"], re.I))):
            continue
        skipped_week = any(one["freq"] == "W" for one in matched)
        catalog = list(matched)
        units = [one for one in matched if one["freq"] not in FREQ_SKIP]
        for one in units:
            one["key"] = one["key"] or item["name"]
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
    return {"field": unit_field, "units": units, "catalog": catalog, "roles": roles, "edges": edges, "years": years, "spans": spans, "skipped_week": skipped_week}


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


def _codelist(fields, period, products):
    book = {}
    freq = []
    for item in period.get("units") or []:
        if not item.get("freq"):
            continue
        freq.append({
            "code": item["freq"],
            "label": item.get("label") or FREQ_LABEL.get(item["freq"], item["freq"]),
            "id": item.get("id") or "",
            "value": item.get("value") or "",
            "key": item.get("key") or period.get("field") or "",
        })
    if freq:
        book["FREQ"] = freq
    item_rows = [meta for meta in (_meta_option(option, (products or {}).get("field")) for option in (products or {}).get("options") or []) if meta ]
    if item_rows and _named_group(item_rows):
        book["ITEM"] = item_rows
    used = {period.get("field"), (products or {}).get("field")}
    if (products or {}).get("flags"):
        used.update(option.get("code") or option.get("key") for option in (products or {}).get("options") or [])
    for field in fields or []:
        if field.get("name") in used or field.get("kind") not in {"radio", "check", "select"}:
            continue
        group = [meta for meta in (_meta_option(option, field.get("name")) for option in field.get("options") or []) if meta ]
        if _named_group(group):
            book[field["name"]] = group
    return book


def _named_group(rows):
    labels = [str(row.get("label") or "") for row in rows if isinstance(row, dict)]
    return bool(labels) and not all(label.isdigit() for label in labels)


def _flag_items(fields):
    """값이 Y처럼 같고 이름이 다른 체크박스를 항목 하나로 모읍니다."""
    checks = [item for item in fields if item["kind"] == "check" and len(item.get("options") or []) == 1]
    if len(checks) < 2:
        return []
    flags = {"y", "yes", "on", "true", "1"}
    values = [str(item["options"][0].get("value") or "").lower() for item in checks]
    if len(set(values)) == len(values) and not all(value in flags for value in values):
        return []
    found = []
    for field in checks:
        option = field["options"][0]
        label = str(option.get("label") or "")
        if not label or label == field["name"] or label.lower() in flags:
            continue
        checked = option.get("value") in (field.get("value") or [])
        option["code"] = field["name"]
        found.append({**option, "code": field["name"], "checked": checked})
    return found


def _products(fields, downloads, period):
    dates = {*period["roles"].values(), period["field"]}
    groups = [item for item in fields if item["kind"] in {"check", "select"}
              and item["name"] not in dates and sum(bool(o["value"]) for o in item["options"]) > 1]
    groups.sort(key=lambda item: item["kind"] != "check")
    flags = _flag_items(fields)
    if not groups and flags:
        return {"field": "", "list_param": "", "options": flags, "flags": True}
    if not downloads or not groups:
        group = groups[0] if groups else None
        return {"field": group["name"], "list_param": "", "options": group["options"], "flags": False} if group else {"field": "", "list_param": "", "options": [], "flags": False}
    params = dict(downloads[0]["params"])
    for group in groups:
        joined = ",".join(option["value"] for option in group["options"])
        for key, value in params.items():
            if isinstance(value, str) and value.replace(" ", "") == joined.replace(" ", ""):
                return {"field": group["name"], "list_param": key, "options": group["options"], "flags": False}
    group = groups[0]
    return {"field": group["name"], "list_param": "", "options": group["options"], "flags": False}


def _form_call(request):
    url = _page_url(request.get("action"))
    method = request.get("method") if request.get("method") in {"GET", "POST"} else "POST"
    params = {}
    for item in request.get("fields") or []:
        if not isinstance(item, dict) or not NAME.fullmatch(str(item.get("name") or "")):
            continue
        value = item.get("value")
        if value is None or value == []:
            continue
        params.update(_fields({item["name"]: value}))
    return url, method, params, "html"


def _apply_flags(jobs, options, chosen, product_mode):
    submits = {str(option.get("code")): str(option.get("value") or "") for option in options if option.get("code")}
    picked = [code for code in chosen if code in submits]
    if product_mode == "each" and picked:
        found = []
        for row in jobs:
            for code in picked:
                query = {key: value for key, value in row["params"].items() if key not in submits}
                query[code] = submits[code]
                found.append({**row, "item": code, "params": query})
        return found
    for row in jobs:
        query = {key: value for key, value in row["params"].items() if key not in submits}
        for code in picked:
            query[code] = submits[code]
        row["params"] = query
        row["item"] = ",".join(picked)
    return jobs


def _excel_buttons(soup):
    buttons = []
    for tag in soup.select("button, a, input[type=button], input[type=submit], [role=button]"):
        if tag.name == "a" and str(tag.get("href", "")).lower().split("?")[0].endswith(".xlsx"):
            continue
        label = tag.get_text(" ", strip=True) or tag.get("value") or tag.get("aria-label") or tag.get("title") or ""
        label = " ".join(label.split())
        if not re.search(r"엑셀|excel|xlsx?", label, re.I) or re.search(r"upload|업로드|등록", label, re.I):
            continue
        title = _report_label(tag, label)
        key = tag.get("id") or ""
        if len(label) > 100 or contains_secret(title) or contains_secret(key):
            continue
        buttons.append({"id": key, "text": label, "label": title[:85]})
    for i, button in enumerate(buttons):
        matches = [j for j, other in enumerate(buttons) if other["text"] == button["text"]]
        button.update(index=matches.index(i), count=len(matches))
    return buttons[:MAX_OPTIONS]


def _browser_excel_code(job, folder, found, selected):
    page = _page_url(found.get("url"))
    buttons = found.get("excel_buttons") or []
    if (not isinstance(selected, list) or not 1 <= len(selected) <= MAX_OPTIONS
            or any(type(i) is not int or not 0 <= i < len(buttons) for i in selected)):
        raise ValueError("클릭할 엑셀 버튼을 선택하세요.")
    jobs = []
    for i in dict.fromkeys(selected):
        button = buttons[i]
        label, key, text = (str(button.get(k, "")) for k in ("label", "id", "text"))
        index, count = button.get("index"), button.get("count")
        if (not re.search(r"엑셀|excel|xlsx?", text, re.I)
                or any(contains_secret(v) for v in (label, key, text))
                or type(index) is not int or type(count) is not int or not 0 <= index < count):
            raise ValueError("엑셀 버튼을 다시 확인하세요.")
        name = re.sub(r"[^가-힣a-zA-Z0-9_-]+", "_", label).strip("_")[:40]
        jobs.append({"freq": "", "item": label, "params": {"id": key, "text": text, "index": index, "count": count},
                     "name": f"{job}_{i + 1:02}_{name}"})
    entries = ",\n        ".join(map(repr, jobs))
    source = f'''# 화면을 처음 열었을 때의 조건으로 선택한 엑셀 버튼을 누릅니다.
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from zipfile import ZipFile

from das_common import das_common

URL = {page!r}
OUT = Path({folder!r})


def process():
    JOBS = [
        {entries}
    ]
    OUT.mkdir(parents=True, exist_ok=True)
    saved = []
    with TemporaryDirectory(dir=OUT.resolve()) as folder:
        with das_common(URL, folder, headless=True) as common:
            common.wait_for_page_load()
            for job in JOBS:
                params = job["params"]
                # 같은 이름의 버튼이 여러 개면 화면 순서와 개수를 확인합니다.
                if params["id"]:
                    elements = common.driver.find_elements("id", params["id"])
                else:
                    elements = common.driver.find_elements("css selector", "button, a, input[type=button], input[type=submit], [role=button]")
                matches = []
                for element in elements:
                    label = (element.get_attribute("textContent") or "").strip() or element.get_attribute("value") or element.get_attribute("aria-label") or element.get_attribute("title") or ""
                    if " ".join(label.split()) == params["text"]:
                        matches.append(element)
                if len(matches) != (1 if params["id"] else params["count"]):
                    raise ValueError(job["item"] + " 버튼 구성이 변경되었습니다.")
                button = matches[0 if params["id"] else params["index"]]
                print(job["item"], "클릭")
                started = time()
                button.click()
                if not common.wait_for_download_completion(folder, timeout=90, since_ts=started - 2, start_wait=30):
                    raise TimeoutError(job["item"])
                files = list(Path(folder).iterdir())
                if len(files) != 1 or files[0].suffix.lower() not in (".xls", ".xlsx"):
                    raise ValueError("엑셀 파일 한 개가 필요합니다.")
                path = files[0]
                if path.suffix.lower() == ".xlsx":
                    with ZipFile(path) as book:
                        if "xl/workbook.xml" not in book.namelist() or "[Content_Types].xml" not in book.namelist():
                            raise ValueError("통합문서가 아닙니다.")
                        if sum(entry.file_size for entry in book.infolist()) > 1024 ** 3 or book.testzip():
                            raise ValueError("엑셀 파일 크기 또는 손상 여부를 확인하세요.")
                else:
                    with path.open("rb") as handle:
                        if handle.read(8) != bytes.fromhex("D0CF11E0A1B11AE1"):
                            raise ValueError("XLS 형식을 확인하세요.")
                output = OUT / (job["name"] + path.suffix.lower())
                path.replace(output)
                saved.append(output)
                print(output)
    return saved


if __name__ == "__main__":
    process()
'''
    ast.parse(source)
    return {"code": source, "filename": "fetcher.py", "csv_name": ", ".join(j["name"] for j in jobs),
            "calls": len(jobs), "lint": "통과", "secrets": 0, "output": "xlsx", "kind": "selenium",
            "job": job, "notes": ["처음 열린 화면의 조건으로 저장합니다. das_common.py가 필요합니다."]}


def _workbook_code(job, folder, files, found):
    page = _page_url(found.get("url") or files[0].get("url"))
    jobs = []
    for index, file in enumerate(files, 1):
        url = _page_url(file.get("url"))
        params = _fields(file.get("params"))
        if (not _same_site(url, page) or file.get("method") != "GET"
                or not _file_tail(url, params).lower().endswith(".xlsx")):
            raise ValueError("같은 사이트의 XLSX 첨부파일을 선택하세요.")
        title = " ".join(str(file.get("label") or "통계 자료").split())[:80]
        if contains_secret(title):
            title = "통계 자료"
        suffix = re.sub(r"[^가-힣a-zA-Z0-9_-]+", "_", title).strip("_")[:40]
        filename = f"{job}.xlsx" if len(files) == 1 else f"{job}_{index:02}_{suffix}.xlsx"
        jobs.append({"freq": "", "item": title, "params": params, "url": url, "filename": filename})
    route = "\n".join(_route_comments(found, files[0]))
    entries = ",\n        ".join(map(repr, jobs))
    title = f"{len(jobs)}개" if len(jobs) > 1 else jobs[0]["item"]
    source = f"""# 첨부파일 원본 저장 · {title}
{route}
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

import requests

{_header_lines(page, jobs[0]["url"])[0]}
OUT = Path({folder!r})


def process():
    JOBS = [
        {entries}
    ]
    OUT.mkdir(parents=True, exist_ok=True)
    saved = []
    for job in JOBS:
        output = OUT / job["filename"]
        with requests.request("GET", job["url"], params=job["params"], headers=HEADERS,
                              timeout=60, stream=True, allow_redirects=False) as response:
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError("원본 파일 주소와 응답 상태를 확인하세요.")
            # 다운로드와 통합문서 검증이 끝날 때까지 기존 파일을 유지합니다.
            with NamedTemporaryFile(dir=output.parent, delete=False) as handle:
                temp = Path(handle.name)
            try:
                with temp.open("wb") as handle:
                    for chunk in response.iter_content(1024 * 1024):
                        handle.write(chunk)
                with ZipFile(temp) as book:
                    if not {{"[Content_Types].xml", "xl/workbook.xml"}}.issubset(book.namelist()):
                        raise ValueError("엑셀 통합문서가 아닙니다.")
                    if sum(entry.file_size for entry in book.infolist()) > 1024 ** 3:
                        raise ValueError("통합문서의 압축 해제 크기가 1GB를 넘습니다.")
                    if book.testzip() is not None:
                        raise ValueError("손상된 엑셀 파일입니다.")
                temp.replace(output)
            finally:
                temp.unlink(missing_ok=True)
        print(output)
        saved.append(output)
    return saved


if __name__ == "__main__":
    process()
"""
    ast.parse(source)
    if "***MASKED***" in source:
        raise ValueError("인증값을 확인하세요.")
    return {"code": source, "filename": "fetcher.py", "csv_name": ", ".join(row["filename"] for row in jobs),
            "calls": len(jobs), "lint": "통과", "secrets": 0, "output": "xlsx", "kind": "file", "job": job,
            "notes": ["선택한 엑셀 파일을 각각 모든 시트와 함께 원본으로 저장합니다."]}


def _option_year(label):
    """Extract only standalone fiscal years, never a range or date."""
    match = re.fullmatch(
        r"(?:(?:FY|Fiscal\s+Year|Year|회계연도|회계년도|연도)\s*[:.-]?\s*)?"
        r"((?:19|20)\d{2})\s*(?:년(?:도)?|회계연도|회계년도|FY)?",
        str(label).strip(), re.IGNORECASE,
    )
    return match[1] if match else ""


def _fiscal_jobs(found, api, params, payload, field):
    """Expand only a selected, observed scalar. Never fill gaps in the year list."""
    import copy

    groups = [g for g in found.get("report_controls", []) if g["key"].startswith("year:")]
    if len(groups) != 1 or not found.get("capture") or not api:
        raise ValueError("회계연도 조건 하나를 선택하고 다시 검색하세요.")
    group = groups[0]
    options = group["options"]
    current = next((o for o in options if o["token"] == group["selected"]), None)
    if not current or not isinstance(field, str):
        raise ValueError("조회한 회계연도를 확인하세요.")
    year = _option_year(current["label"])
    if field not in api.get("year_fields", {}).get(year, []):
        raise ValueError("검색 요청에서 해당 연도를 확인하지 못했습니다.")
    paths = []

    def walk(value, name, keys):
        if isinstance(value, dict):
            for key, child in value.items():
                walk(child, name + "." + key, keys + [key])
        elif isinstance(value, list):
            for i, child in enumerate(value):
                walk(child, f"{name}[{i}]", keys + [i])
        elif name == field and str(value) == year:
            paths.append(keys)

    walk(payload if payload is not None else params, "json" if payload is not None else "params", [])
    if len(paths) != 1 or not paths[0]:
        raise ValueError("반복할 연도 값이 하나로 확인되지 않습니다.")
    values = list(dict.fromkeys(_option_year(o["label"]) for o in options))
    if not 1 <= len(values) <= MAX_CALLS or any(not re.fullmatch(r"(19|20)\d{2}", v) for v in values):
        raise ValueError("회계연도 목록을 확인하세요.")
    jobs = []
    for value in values:
        row = {"freq": "", "item": "", "year": value, "params": copy.deepcopy(params)}
        if payload is not None:
            row["json"] = copy.deepcopy(payload)
        target = row["json"] if payload is not None else row["params"]
        *parents, last = paths[0]
        for key in parents:
            target = target[key]
        target[last] = int(value) if isinstance(target[last], int) else value
        jobs.append(row)
    return jobs


def _generate(body):
    found = body.get("screen")
    if not isinstance(found, dict):
        raise ValueError("추출할 화면이 없습니다.")
    save_path = _save_path(body.get("save_path") or "../crawled")
    generate_mode = body.get("generate_mode") or ("both" if body.get("make_valid") is True else "acquire")
    if generate_mode not in {"acquire", "both", "valid"}:
        raise ValueError("코드 생성 방식을 확인하세요.")
    make_valid = generate_mode != "acquire"
    job = str(body.get("job") or found.get("job") or "sample")
    if not JOB.fullmatch(job):
        raise ValueError("작업명은 문자로 시작하고 40자 이내로 입력하세요.")
    output = "json" if body.get("output") == "json" else "csv"
    downloads = found.get("downloads") or [None]
    download_index = body.get("download", 0)
    if type(download_index) is not int or not 0 <= download_index < len(downloads):
        raise ValueError("받을 파일을 다시 선택하세요.")
    source_mode = body.get("source_mode", "auto")
    if source_mode == "customs_region":
        from .fetcher_selenium import customs_region
        if make_valid or output != "csv":
            raise ValueError("관세청 지역별 실적은 CSV 입수 코드를 선택하세요.")
        return customs_region(job, save_path, found.get("url"), body.get("customs"))
    if (source_mode == "auto" and not found.get("api") and found.get("via") == "selenium" and found.get("tables")
            and (found.get("submitted") or {}).get("method", "GET") == "GET"):
        source_mode = "selenium"
    if source_mode == "excel_click":
        if make_valid:
            raise ValueError("엑셀 버튼은 입수 코드만 지원합니다.")
        return _browser_excel_code(job, save_path, found, body.get("excel_clicks"))
    if source_mode == "workbook":
        if make_valid:
            raise ValueError("검수 코드에는 화면의 수치 결과 표가 필요합니다. 조회 화면을 먼저 여세요.")
        indices = body.get("workbooks", [download_index])
        if (not isinstance(indices, list) or not 1 <= len(indices) <= MAX_OPTIONS
                or any(type(i) is not int or not 0 <= i < len(downloads)
                       or not isinstance(downloads[i], dict) for i in indices)):
            raise ValueError("저장할 엑셀 파일을 선택하세요.")
        return _workbook_code(job, save_path, [downloads[i] for i in dict.fromkeys(indices)], found)
    prefer_table = source_mode == "html"
    request = found.get("request") or {}
    page_url = str(found.get("url") or "")
    form_action = str(request.get("action") or "")
    # 결과 표가 이미 있고 양식은 다른 주소로 보내면, 그 양식은 표 조회가 아닙니다.
    submitted = found.get("submitted") if isinstance(found.get("submitted"), dict) else None
    opened = not submitted or (submitted.get("method") == "GET" and not submitted.get("fields"))
    if (not downloads[download_index] and found.get("tables") and opened and page_url and form_action
            and urlsplit(_page_url(form_action)).path != urlsplit(_page_url(page_url)).path):
        prefer_table = True
        found = dict(found, products={"field": "", "list_param": "", "options": [], "flags": False},
                     request={**request, "action": ""})
    if source_mode == "file" and not downloads[download_index]:
        raise ValueError("화면에서 받을 파일을 확인하세요.")
    if prefer_table and not found.get("tables"):
        raise ValueError("화면에서 파싱할 표를 확인하세요.")
    selenium = source_mode == "selenium"
    if selenium:
        output = "csv"
    api = found.get("api") if source_mode == "auto" else None
    download = None if prefer_table or selenium or api else downloads[download_index]
    json_body = None
    request = found.get("request") or {}
    period = found.get("period") if isinstance(found.get("period"), dict) else {}
    product = found.get("products") if isinstance(found.get("products"), dict) else {}
    if api:
        url = _page_url(api.get("url"))
        method = "POST" if api.get("method") == "POST" else "GET"
        params = _fields(api.get("params"))
        json_body = _json_document(api.get("json"))
        kind = "api"
    elif download:
        url = _page_url(download.get("url"))
        method = "POST" if download.get("method") == "POST" else "GET"
        params = _fields(dict(download.get("params") or []))
        kind = "file"
        raw_body = download.get("body")
        if isinstance(raw_body, str) and raw_body and not contains_secret(raw_body) and len(raw_body) <= 200_000:
            body = dict(body, products=[], units=[], period_mode="current", save_mode="one", fields={})
    elif not prefer_table and (period.get("units") or product.get("options")) and request.get("action"):
        url, method, params, kind = _form_call(request)
    elif found.get("tables") and isinstance(found.get("submitted"), dict):
        submitted = found["submitted"]
        url = _page_url(submitted.get("url"))
        method = "POST" if submitted.get("method") == "POST" else "GET"
        params = _fields(submitted.get("fields"))
        kind = "html"
    elif found.get("tables") and found.get("url"):
        submitted = found.get("submitted") or {}
        url = _page_url(submitted.get("url") or found.get("table_url") or found["url"])
        method = "POST" if submitted.get("method") == "POST" else "GET"
        params = _fields(submitted.get("fields"))
        kind = "html"
    elif request.get("action"):
        url, method, params, kind = _form_call(request)
    else:
        raise ValueError("조회 화면으로 이동한 뒤 추출하세요.")
    if api and found.get("capture"):
        # Replay exactly the observed query. Unrelated page forms must not add options.
        body = dict(body, products=[], units=[], period_mode="current", save_mode="year" if body.get("fiscal_field") and body.get("save_mode") == "year" else "one", fields={})
        period, product = {}, {}
    if "fields" in body:
        params.update({key: value for key, value in _fields(body["fields"]).items()
                       if kind == "html" or key in params})
    date_sides = set()
    if body.get("period_mode", "all") == "all":
        for field in request.get("fields", []):
            bounds = field.get("date_bounds")
            label = field.get("label", "").casefold()
            if not isinstance(bounds, list) or len(bounds) != 2:
                continue
            start = bool(re.search(r"시작|부터|start|from", label))
            end = bool(re.search(r"종료|까지|end|to", label))
            if start == end:
                continue
            value = bounds[0 if start else 1]
            name = field.get("name")
            if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) and (name in params or not (download or api)):
                params.update(_fields({name: value}))
                date_sides.add(start)
    freq = _chosen_freq(body.get("units") or [], period)
    years = (period.get("years") or []) if body.get("period_mode", "all") == "all" else []
    years = [int(item) for item in years if isinstance(item, int) or (isinstance(item, str) and item.isdigit())]
    years = sorted(set(years))
    raw_products = body.get("products")
    if raw_products is None:
        option_key = "code" if product.get("flags") else "value"
        raw_products = [option[option_key] for option in product.get("options", []) if option.get(option_key)]
    if not isinstance(raw_products, list):
        raise ValueError("선택한 항목 목록을 확인하세요.")
    products = list(dict.fromkeys(_value(item) for item in raw_products))
    if len(products) > MAX_OPTIONS:
        raise ValueError("선택한 옵션이 너무 많습니다.")
    product_mode = "each" if body.get("product_mode") == "each" else "join"
    save_mode = body.get("save_mode") if body.get("save_mode") in {"one", "year", "item"} else "one"
    if product.get("flags") and not products:
        products = [str(option.get("code")) for option in product.get("options") or [] if option.get("checked")]
    if output == "json":
        save_mode = "one"
        product_mode = "each"
    if save_mode == "item" and not products:
        raise ValueError("항목별 저장에는 적어도 한 항목을 선택하세요.")
    if save_mode == "item" or selenium:
        product_mode = "each"
    list_param = product.get("list_param") if NAME.fullmatch(str(product.get("list_param") or "")) else ""
    product_field = product.get("field") if NAME.fullmatch(str(product.get("field") or "")) else ""
    spans = {key: int(value) for key, value in (period.get("spans") or {}).items() if key in UNIT_ORDER and key != "w" and str(value).isdigit()}
    spans = {key: max(1, min(12, value)) for key, value in spans.items()}
    edges = {}
    for key, pair in (period.get("edges") or {}).items():
        if NAME.fullmatch(str(key)) and isinstance(pair, list) and len(pair) == 2:
            edges[str(key)] = [_value(pair[0]), _value(pair[1])]
    roles = {key: value for key, value in (period.get("roles") or {}).items() if isinstance(value, str) and NAME.fullmatch(value)}
    selector = str(body.get("selector") or "") if kind == "html" else ""
    if api and api.get("media") == "text/html" and found.get("capture"):
        selector = str(api.get("table_selector") or "")
    if len(selector) > 200:
        raise ValueError("표 선택자를 확인하세요.")
    product_param = list_param or product_field
    if product.get("flags"):
        allowed = {str(option.get("code")) for option in product.get("options") or []}
        if products and not set(products).issubset(allowed):
            raise ValueError("화면에 있는 항목만 선택하세요.")
    elif products and (download or api) and product_param not in params:
        products = []
    elif products and not product_param:
        raise ValueError("선택한 항목에 연결되는 요청 변수를 확인할 수 없습니다.")
    elif products and product.get("options"):
        allowed = {str(option.get("value")) for option in product["options"]}
        if not set(products).issubset(allowed):
            raise ValueError("화면에 있는 항목만 선택하세요.")
    field = next((item for item in request.get("fields", []) if item.get("name") == product_field), {})
    if products and not list_param and field.get("kind") == "select" and not field.get("multiple"):
        product_mode = "each"
    repeated = not list_param and (field.get("kind") == "check" or field.get("multiple") is True)
    unit_field = period.get("field") or ""
    jobs = _build_jobs(params, unit_field, freq, years, spans, edges, roles, [] if product.get("flags") else products, product_mode, product_param, save_mode, repeated=repeated)
    if product.get("flags"):
        jobs = _apply_flags(jobs, product.get("options") or [], products, product_mode)
    if kind == "file" and isinstance((download or {}).get("body"), str) and (download or {}).get("body"):
        jobs = [{"freq": "", "item": "", "params": dict(params)}]
    if body.get("verified_rows") is not None:
        rows = body["verified_rows"]
        if not api or not found.get("capture") or not isinstance(rows,list) or not 1 <= len(rows) <= MAX_CALLS:
            raise ValueError("검증한 조회 조건을 다시 확인하세요.")
        jobs = []
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get("params"),dict):
                raise ValueError("조회 조건이 누락됐습니다.")
            entry = {"freq":"", "item":_value(row.get("item","")), "params":_fields(row["params"])}
            if row.get("year"):
                if not re.fullmatch(r"(19|20)\d{2}", str(row["year"])):
                    raise ValueError("회계연도를 확인하세요.")
                entry["year"] = str(row["year"])
            if (row.get("json") is None) != (json_body is None):
                raise ValueError("조회 본문 형식이 달라졌습니다.")
            if json_body is not None:
                entry["json"] = _json_document(row["json"])
            jobs.append(entry)
        save_mode = "year" if body.get("save_mode")=="year" and all(j.get("year") for j in jobs) else "one"
    elif body.get("fiscal_field"):
        jobs = _fiscal_jobs(found, api, params, json_body, body["fiscal_field"])
        save_mode = "year" if body.get("save_mode") == "year" else "one"
    dimensions = []
    if selenium and body.get("products") is None:
        from .fetcher_selenium import expand_options
        jobs, dimensions = expand_options(jobs, request.get("fields", []),
                                          {*roles.values(), unit_field, product_field, product_param}, MAX_CALLS)
    if save_mode == "item" and any(not CODE.fullmatch(row["item"]) for row in jobs):
        raise ValueError("항목별 파일에 사용할 항목 코드를 확인하세요.")
    for row in jobs:
        _fields(row["params"])
    calls = len(jobs)
    if calls > MAX_CALLS:
        raise ValueError("반복 조합이 500건을 넘습니다. 단위나 옵션을 줄이세요.")
    page = _page_url(found.get("table_referer") or found.get("url") or url)
    comments = _route_comments(found, download) + _request_comments(found, jobs, selector) + _meta_comments(found)
    media = (api or download or {}).get("media") or _hint_media(download)
    if output == "json" and ((kind == "html" and found.get("tables")) or (media and not _json_media(media))):
        output = "csv"
    path = urlsplit(url).path.lower()
    xml_file = _xml_media(media) or path.endswith(".xml")
    if selenium:
        from .fetcher_selenium import table_source
        tables = found.get("tables") or []
        selector = selector or (tables[0]["selector"] if tables else "")
        if not selector or not any(table.get("selector") == selector for table in tables):
            raise ValueError("셀리늄으로 입수할 공개 결과 표를 선택하세요.")
        if method != "GET" or urlsplit(url)[:2] != urlsplit(page)[:2]:
            raise ValueError("셀리늄 표 입수는 같은 사이트의 GET 조회 화면을 지원합니다.")
        source = table_source(job, save_path, url, jobs, selector, save_mode, comments, dimensions)
        kind = "selenium"
    elif output == "json":
        source = _raw_json_source(job, save_path, url, method, jobs, page, comments, roles, json_body)
    elif download and download.get("epsis_file") and output == "csv":
        source = _compact_epsis(job, save_path, download, page, comments)
        kind = "file"
    elif download and download.get("kamis_excel") and output == "csv":
        source = _compact_kamis(job, save_path, download, page, comments)
        kind = "file"
    elif download and download.get("kosis_file") and output == "csv" and save_mode == "one" and len(jobs) == 1:
        source = _compact_kosis(job, save_path, download, page, comments)
        kind = "file"
    elif (media in {"application/x-7z-compressed", "application/x-7z"} or path.endswith(".7z")
          or str((download or {}).get("label") or "").lower().endswith(".7z")) and output == "csv" and save_mode == "one" and len(jobs) == 1:
        source = _compact_7z(job, save_path, url, method, jobs[0], page, comments)
    elif (_csv_media(media) or path.endswith((".csv", ".tsv"))) and output == "csv" and save_mode == "one" and len(jobs) == 1:
        source = _compact_csv(job, save_path, url, method, jobs[0], page, comments,
                              dated_pair=(api or download or {}).get("dated_pair") is True)
    elif xml_file and output == "csv" and save_mode == "one" and len(jobs) == 1:
        source = _compact_xml(job, save_path, url, method, jobs[0], page, comments)
    elif (media in {"application/zip", "application/x-zip-compressed"} or path.endswith(".zip")) and output == "csv" and save_mode == "one" and len(jobs) == 1:
        if (download or {}).get("zip_xml"):
            source = _compact_zip_xml(job, save_path, url, method, jobs[0], page, comments)
        else:
            source = _compact_zip(
                job, save_path, url, method,
                {**jobs[0], "browser": bool((download or {}).get("browser"))},
                page, comments)
    elif (media == "application/vnd.oasis.opendocument.spreadsheet" or path.endswith(".ods")) and output == "csv" and save_mode == "one" and len(jobs) == 1:
        source = _compact_ods(job, save_path, url, method, jobs[0], page, comments)
    elif (media in _FILE_MEDIA - {"application/zip", "application/x-zip-compressed", "application/vnd.oasis.opendocument.spreadsheet"} or path.endswith((".xlsx", ".xls"))) and output == "csv" and save_mode == "one" and len(jobs) == 1:
        replay = None
        submitted = found.get("submitted") if isinstance(found.get("submitted"), dict) else {}
        download_query = " ".join(
            [urlsplit(url).query, *[f"{key}={value}" for key, value in (jobs[0].get("params") or {}).items()]]
        ).lower()
        if "downloadfile=" in download_query and submitted.get("method") == "POST":
            replay = {
                "url": _page_url(submitted.get("url")),
                "fields": _fields(submitted.get("fields") or {}),
            }
        source = _compact_book(
            job, save_path, url, method,
            {**jobs[0], "browser": bool((download or {}).get("browser"))},
            page, comments, replay,
            (download or {}).get("body") if isinstance((download or {}).get("body"), str) else None)
    else:
        embed = api.get("embed") if isinstance(api, dict) else ""
        source = _source(job, save_path, output, url, method, jobs, unit_field, product_param, selector, page, roles, save_mode, comments, json_body, embed)
    if "***MASKED***" in source or contains_secret(save_path):
        raise ValueError("생성 코드에 인증값이 남아 있어 저장하지 않습니다.")
    ast.parse(source)
    valid_code = None
    if make_valid:
        tables = found.get("tables") or []
        table_selector = str(body.get("selector") or (tables[0].get("selector") if tables else "") or "")
        if output != "csv" or not table_selector or not any(
                table.get("selector") == table_selector for table in tables):
            raise ValueError("검수 코드는 CSV와 화면에서 확인된 수치 결과 표가 있어야 생성할 수 있습니다.")
        if method != "GET" or urlsplit(url)[:2] != urlsplit(page)[:2]:
            raise ValueError("검수 Selenium 코드는 같은 사이트의 GET 조회 화면이 필요합니다.")
        observed = found.get("submitted") or {}
        observed_url = observed.get("url") or found.get("table_url") or found.get("url")
        if not observed_url or urlsplit(_page_url(observed_url)).path != urlsplit(url).path:
            raise ValueError("API/파일 주소와 화면 표의 조회 주소가 다릅니다. 같은 조건으로 조회되는 화면을 확인하세요.")
        from .fetcher_selenium import table_source
        valid_path = _save_path(save_path.rstrip("/\\") + "/VALID")
        valid_code = table_source(job, valid_path, url, jobs, table_selector,
                                  save_mode, comments, dimensions, compare=True, requests_columns=not selenium)
        ast.parse(valid_code)
    filename = "YYYYMM_항목_옵션.json" if output == "json" else f"{job}.csv"
    notes = list(found.get("notes") or [])
    if body.get("period_mode", "all") == "all" and not years and len(date_sides) < 2:
        notes.append("화면에서 전 시계열 범위를 확인하지 못했습니다. 서버가 반환하는 범위를 검토하세요.")
    if dimensions:
        notes.append("화면의 옵션 조합을 반복합니다. 연동 목록은 별도 확인하세요. " + ", ".join(dimensions))
    mapped = {*roles.values(), unit_field, product_field, *dimensions}
    remaining = [item["name"] for item in request.get("fields", [])
                 if item.get("kind") in {"radio", "check", "select"}
                 and item.get("name") not in mapped
                 and sum(bool(option.get("value")) for option in item.get("options", [])) > 1]
    if remaining:
        notes.append("현재 선택값으로 유지되는 추가 옵션: " + ", ".join(remaining))
    result = {"code": source, "filename": "fetcher.py", "csv_name": filename, "calls": calls, "lint": "통과", "secrets": 0, "output": output, "kind": kind, "notes": notes, "job": job}
    result.update(method=method, url=url)
    if body.get("fiscal_field"):
        result["fiscal_years"] = list(dict.fromkeys(row["year"] for row in jobs if row.get("year")))
        result["fiscal_field"] = body["fiscal_field"]
    if valid_code is not None:
        if generate_mode == "valid":
            result.update(code=valid_code, filename="검수_입수.py", kind="selenium")
            return result
        result["valid_code"] = valid_code
        result["valid_filename"] = "검수_입수.py"
        result["notes"].append("검수 코드는 VALID 폴더에 별도 저장하고 운영 CSV의 열·행·값을 비교합니다.")
    return result


def _chosen_freq(requested, period):
    catalog = [item for item in (period.get("units") or []) if isinstance(item, dict) and item.get("freq") in FREQ_UNIT]
    by_freq = {item["freq"]: item for item in catalog}
    by_value = {str(item.get("value")): item for item in catalog}
    raw = list(requested) if requested else [item["freq"] for item in catalog if item["freq"] in FREQ_DEFAULT]
    picked = []
    seen = set()
    for item in raw:
        text = str(item).strip()
        upper, lower = text.upper(), text.lower()
        if upper in FREQ_SKIP or lower == "w":
            continue
        found = None
        freq = ""
        if upper in FREQ_UNIT:
            freq = upper
            found = by_freq.get(freq)
        elif lower in FREQ_CODE:
            freq = FREQ_CODE[lower]
            found = by_freq.get(freq) or by_value.get(text)
        else:
            found = by_value.get(text)
            freq = (found or {}).get("freq") or ""
        if not freq or freq in FREQ_SKIP or freq in seen:
            continue
        seen.add(freq)
        picked.append({
            "code": freq,
            "label": (found or {}).get("label") or FREQ_LABEL[freq],
            "param": str((found or {}).get("value") or FREQ_UNIT[freq]),
            "id": (found or {}).get("id") or "",
            "key": (found or {}).get("key") or period.get("field") or "",
        })
    order = {code: index for index, code in enumerate(("A", "Q", "M", "D"))}
    picked.sort(key=lambda one: order.get(one["code"], 9))
    return picked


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


def _pretty(value, level=0):
    pad = " " * (level * 4)
    inner = " " * ((level + 1) * 4)
    if isinstance(value, dict):
        if not value:
            return "{}"
        rows = [f"{inner}{key!r}: {_pretty(item, level + 1)}" for key, item in value.items()]
        return "{\n" + ",\n".join(rows) + f",\n{pad}}}"
    if isinstance(value, list):
        if not value:
            return "[]"
        if all(not isinstance(item, (dict, list)) for item in value):
            return "[" + ", ".join(repr(item) for item in value) + "]"
        rows = [f"{inner}{_pretty(item, level + 1)}" for item in value]
        return "[\n" + ",\n".join(rows) + f",\n{pad}]"
    return repr(value)


def _hang(text, spaces):
    pad = " " * spaces
    lines = text.split("\n")
    return "\n".join([lines[0]] + [pad + line for line in lines[1:]])


def _period_windows(term, year, spans, edges, roles, unit_field):
    base = {}
    if unit_field and term:
        base[unit_field] = term
    if roles.get("from_year"):
        base[roles["from_year"]] = str(year)
    if roles.get("to_year"):
        base[roles["to_year"]] = str(year)
    for role, name in roles.items():
        if role.endswith("year") or name not in edges:
            continue
        start, end = edges[name]
        base[name] = start if role.startswith("from_") else end
    span = spans.get(term, spans.get(str(term).lower(), 12))
    month_from = roles.get("from_month")
    month_to = roles.get("to_month")
    if not month_from or not month_to or span >= 12 or str(term).lower() in {"y", "q"}:
        return [base]
    sample = str(edges.get(month_from, ["01", "12"])[0])
    found = []
    start_month = 1
    while start_month <= 12:
        end_month = min(12, start_month + span - 1)
        item = dict(base)
        item[month_from] = str(start_month).zfill(len(sample))
        item[month_to] = str(end_month).zfill(len(sample))
        last_day = roles.get("to_day")
        if last_day and str(item.get(last_day, "")).isdigit():
            value = item[last_day]
            item[last_day] = str(min(int(value), monthrange(year, end_month)[1])).zfill(len(value))
        found.append(item)
        start_month = end_month + 1
    return found


def _with_save_year(job, query, roles, save_mode):
    if save_mode != "year" or job.get("year"):
        return job
    for role in ("from_year", "to_year"):
        name = roles.get(role)
        if name and query.get(name):
            job["year"] = str(query[name])
            break
    return job


def _build_jobs(params, unit_field, freq, years, spans, edges, roles, products, product_mode, product_param, save_mode="one", *, repeated=False):
    loop_keys = {*(roles.values() if years else ()), *(key for key, active in ((unit_field, freq), (product_param, products)) if active)}
    fixed = {key: value for key, value in params.items() if key not in loop_keys}
    groups = [[code] for code in products] if product_mode == "each" and products else [list(products)]
    rows = freq or [{"code": "", "param": ""}]
    found = []
    for one in rows:
        term = str(one.get("param") or "")
        code = str(one.get("code") or "")
        for group in groups:
            item = ",".join(group)
            if not years:
                query = dict(fixed)
                if unit_field and term:
                    query[unit_field] = term
                if product_param and group:
                    query[product_param] = group if repeated else item
                found.append(_with_save_year({"freq": code, "item": item, "params": query}, query, roles, save_mode))
                continue
            for year in years:
                for window in _period_windows(term, year, spans, edges, roles, unit_field):
                    query = dict(fixed)
                    query.update(window)
                    if product_param and group:
                        query[product_param] = group if repeated else item
                    found.append({"freq": code, "item": item, "year": str(year), "params": query})
                    if len(found) > MAX_CALLS:
                        raise ValueError("전 기간 조회 조합이 500건을 넘습니다. 기간 또는 옵션을 나눠 요청하세요.")
    if found:
        return found
    query = {key: value for key, value in params.items() if key}
    return [_with_save_year({"freq": "", "item": "", "params": query}, query, roles, save_mode)]


def _year_plan(jobs, roles, unit_field, product_param):
    """연도만 다른 조회는 목록 대신 짧은 반복으로 줄입니다."""
    if len(jobs) < 2 or any("year" not in job for job in jobs):
        return None
    year_keys = {roles.get("from_year"), roles.get("to_year")} - {None, ""}
    skip = set(year_keys)
    if unit_field:
        skip.add(unit_field)
    if product_param:
        skip.add(product_param)
    bases = []
    freqs = []
    items = []
    years = []
    seen = set()
    for job in jobs:
        base = tuple(sorted((key, value) for key, value in job["params"].items() if key not in skip))
        if base not in bases:
            bases.append(base)
        pair = (job["freq"], job["params"].get(unit_field, "") if unit_field else "")
        if pair not in freqs:
            freqs.append(pair)
        if job["item"] not in items:
            items.append(job["item"])
        year = int(job["year"])
        if year not in years:
            years.append(year)
        seen.add((pair[0], pair[1], job["item"], year))
    if len(bases) != 1:
        return None
    expected = {(freq, term, item, year) for freq, term in freqs for item in items for year in years}
    if seen != expected:
        return None
    years = sorted(years)
    if years == list(range(years[0], years[-1] + 1)):
        year_text = f"range({years[0]}, {years[-1] + 1})"
    else:
        year_text = repr(years)
    return {
        "year_text": year_text,
        "base": _ordered(dict(bases[0])),
        "freqs": freqs,
        "items": items,
        "year_from": roles.get("from_year") or "",
        "year_to": roles.get("to_year") or "",
    }


def _ordered(params):
    preferred = ("term", "by", "bq", "bm", "bw", "bd", "ay", "aq", "am", "aw", "ad")
    ordered = {key: params[key] for key in preferred if key in params}
    ordered.update({key: value for key, value in params.items() if key not in ordered})
    return ordered


def _show_job(job):
    shown = {"freq": job.get("freq", ""), "item": job.get("item", "")}
    if job.get("year"):
        shown["year"] = job["year"]
    if "json" in job:
        shown["json"] = job["json"]
    shown["params"] = _ordered(job.get("params") or {})
    return shown


def _plan_lines(plan, unit_field, product_param):
    lines = [
        "    # 연도만 바꿔 같은 조건으로 조회합니다.",
        "    JOBS = []",
        f"    for year in {plan['year_text']}:",
        f"        for freq, term in {plan['freqs']!r}:",
    ]
    indent = "            "
    if len(plan["items"]) > 1:
        lines.append(f"            for item in {plan['items']!r}:")
        indent = "                "
    base = _hang(_pretty(plan["base"]), len(indent))
    lines.append(f"{indent}params = {base}")
    if plan["year_from"]:
        lines.append(f"{indent}params[{plan['year_from']!r}] = str(year)")
    if plan["year_to"] and plan["year_to"] != plan["year_from"]:
        lines.append(f"{indent}params[{plan['year_to']!r}] = str(year)")
    if unit_field:
        lines.append(f"{indent}params[{unit_field!r}] = term")
    if product_param and plan["items"] != [""]:
        if len(plan["items"]) > 1:
            lines.append(f"{indent}params[{product_param!r}] = item")
        else:
            lines.append(f"{indent}params[{product_param!r}] = {plan['items'][0]!r}")
    item_text = "item" if len(plan["items"]) > 1 else repr(plan["items"][0])
    lines.append(f'{indent}JOBS.append({{"freq": freq, "item": {item_text}, "year": str(year), "params": params}})')
    return lines


def _attach_route(view, body):
    route = _clean_route(body.get("route"))
    if route:
        view["route"] = route
    return view


def _clean_route(value):
    if not isinstance(value, list):
        return []
    steps = []
    for item in value[:8]:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind not in {"open", "menu", "query", "popup", "file"}:
            continue
        label = " ".join(str(item.get("label") or "").split())[:80]
        url = str(item.get("url") or "").strip()
        if url and not url.startswith(("http://", "https://")):
            url = ""
        if contains_secret(label) or contains_secret(url) or not (label or url):
            continue
        steps.append({"kind": kind, "label": label, "url": url})
    return steps


def _route_comments(found, download):
    """클릭으로 도착한 화면의 순서를 초보자가 읽을 한글 주석으로 만듭니다."""
    found = found if isinstance(found, dict) else {}
    steps = _clean_route(found.get("route"))
    lines = ["# 진입 경로. 처음 연 화면에서 아래 순서대로 이동합니다."]
    if not steps:
        url = str(found.get("url") or "")
        lines.append(f"# 1. 화면을 엽니다. {url}".rstrip())
    else:
        verbs = {"open": "엽니다", "menu": "메뉴를 누릅니다", "query": "조회합니다", "popup": "팝업에서 고릅니다", "file": "파일을 받습니다"}
        for index, step in enumerate(steps, 1):
            verb = verbs[step["kind"]]
            label, url = step["label"], step["url"]
            if step["kind"] == "open" and url:
                if label in {"", "시작 화면"}:
                    lines.append(f"# {index}. 시작 화면을 엽니다. {url}")
                else:
                    lines.append(f"# {index}. 시작 화면 {label}. {url}")
            elif label and url:
                if step["kind"] == "query" and label == "조회":
                    lines.append(f"# {index}. 조회합니다. {url}")
                else:
                    lines.append(f"# {index}. {label} {verb}. {url}")
            else:
                lines.append(f"# {index}. {label or url} {verb}.")
    if isinstance(download, dict):
        popup = " ".join(str(download.get("popup_label") or "").split())[:40]
        if popup and not any(step["kind"] == "popup" for step in steps):
            lines.append(f"# 다운로드는 '{popup}' 팝업 안에 있습니다.")
        if not found.get("tables"):
            label = " ".join(str(download.get("label") or "파일").split())[:80]
            lines.append(f"# 이 화면에는 통계표가 없습니다. '{label}' 파일을 받아 CSV로 저장합니다.")
    return lines


def _request_comments(found, jobs, selector):
    fields = (found.get("request") or {}).get("fields") or []
    labels = {field["name"]: field.get("label") for field in fields if isinstance(field, dict) and "name" in field}
    product = found.get("products") or {}
    if product.get("list_param") and product.get("field"):
        labels[product["list_param"]] = labels.get(product["field"])
    keys = dict.fromkeys(key for job in jobs for key in job["params"])
    notes = []
    for key in keys:
        label = " ".join(str(labels.get(key) or "").split())[:120]
        value = jobs[0]["params"].get(key) if len(jobs) == 1 else None
        hint = f" (현재 값: {value})" if isinstance(value, str) and CODE.fullmatch(value) else ""
        description = f": {label}" if label and label != key and not contains_secret(label) else ""
        notes.append(f"#   {key}{description}{hint}")
    table = next((item for item in found.get("tables") or [] if selector and item.get("selector") == selector), {})
    columns = [" ".join(str(value).split())[:120] for value in table.get("headers") or []]
    columns = [value for value in columns if value and not contains_secret(value)]
    return (["# 요청 변수. 실제 값은 process()의 params에서 변경합니다.", *notes] if notes else []) + (
        ["# 선택 표의 미리보기 열", *(f"#   {value}" for value in columns)] if columns else []
    )


def _meta_comments(found):
    """화면 옵션의 코드와 보이는 이름을 생성 코드 위 주석으로 만듭니다."""
    period = found.get("period") if isinstance(found.get("period"), dict) else {}
    codelist = found.get("codelist") if isinstance(found.get("codelist"), dict) else {}
    freq_rows = []
    for item in period.get("catalog") or []:
        if not isinstance(item, dict) or not item.get("freq"):
            continue
        freq_rows.append({
            "code": item["freq"],
            "label": item.get("label") or FREQ_LABEL.get(item["freq"], item["freq"]),
            "id": item.get("id") or "",
            "value": item.get("value") or "",
            "key": item.get("key") or period.get("field") or "",
        })
    groups = [("FREQ", "주기", freq_rows or codelist.get("FREQ") or [])]
    for name, rows in codelist.items():
        if name == "FREQ" or not isinstance(name, str):
            continue
        if not NAME.fullmatch(name):
            continue
        groups.append((name, "항목" if name == "ITEM" else "", rows if isinstance(rows, list) else []))
    lines = ["# 화면 메타. 코드와 화면에 보이는 이름입니다."]
    wrote = False
    def comment(value):
        return " ".join(str(value or "").splitlines()).strip()

    for name, title, rows in groups:
        clean = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            code = comment(row.get("code"))
            label = comment(row.get("label"))
            if not code or not label or contains_secret(code) or contains_secret(label):
                continue
            clean.append(row)
        if not clean:
            continue
        wrote = True
        lines.append(f"# {name}" + (f" {title}" if title else ""))
        for row in clean:
            bits = []
            for key in ("id", "value", "key"):
                text = comment(row.get(key))
                if text and not contains_secret(text):
                    bits.append(f"{key}={text}")
            extra = ("    " + " ".join(bits)) if bits else ""
            lines.append(f"#   {comment(row['code'])}: {comment(row.get('label'))}{extra}")
    return lines if wrote else []


def _header_lines(page, url):
    # A referer equal to the file address makes some agencies return an HTML page.
    headers = {"User-Agent": "PyNote/1.0"}
    if page and page != url:
        headers["Referer"] = page
    return [f"HEADERS = {headers!r}"]


def _raw_json_source(job, folder, url, method, jobs, page, comments, roles, json_body=None):
    reader = _RAW_JSON.replace("                # CHECK_JSON_STATUS", indent(_JSON_STATUS.replace("document", "payload"), "                "))
    if json_body is not None:
        reader = reader.replace('data=params if METHOD == "POST" else None,', f"json=job.get('json', {json_body!r}),")
    lines = [f'"""{job} · 조회별 원본 JSON 저장"""', *comments, "",
             "from datetime import date", "from pathlib import Path",
             "from tempfile import NamedTemporaryFile", "import json", "import re", "import requests", "",
             f"URL = {url!r}", f"METHOD = {method!r}", f"OUTPUT = Path({folder!r})",
             *_header_lines(page, url),
             f"DATASET = {job!r}", f"ROLES = {roles!r}", "", "def process():",
             "    JOBS = " + _hang(_pretty([_show_job(item) for item in jobs]), 4),
             indent(reader.strip(), "    "), "", "if __name__ == '__main__':", "    process()", ""]
    return "\n".join(lines)


_JSON_STATUS = """if isinstance(document, dict) and (
    document.get("success") is False or document.get("ok") is False
    or any(re.fullmatch(r"[45][0-9]{2}", str(document.get(k, "")).strip())
           for k in ("statusCode", "status_code", "httpStatus", "http_status", "status"))
    or str(document.get("status", "")).lower() in ("error", "failed", "failure")
    or (document.get("error") and not any(k in document for k in ("data", "rows", "items", "results")))
):
    raise ValueError("JSON 서버 오류입니다. 기존 파일을 유지합니다.")"""


_RAW_JSON = r'''
OUTPUT.mkdir(parents=True, exist_ok=True)
saved = []
used = set()
for job in JOBS:
    params = job["params"]
    # 조회 시작 연월을 우선 사용하고, 기간 표시가 없으면 실행 연월을 사용합니다.
    year = params.get(ROLES.get("from_year")) or job.get("year")
    month = params.get(ROLES.get("from_month"))
    period = date.today().strftime("%Y%m")
    if job.get("year") and not month:
        period = str(job["year"])
    elif year and month and str(year).isdigit() and str(month).isdigit():
        period = date(int(year), int(month), 1).strftime("%Y%m")
    else:
        for key, value in params.items():
            if key.lower() in {"date", "month", "ym", "start", "startdate", "from", "yyyymm", "start_date"}:
                match = re.fullmatch(r"(\d{4})[-/.]?(0[1-9]|1[0-2])(?:[-/.]?\d{2})?", str(value))
                if match:
                    period = "".join(match.groups())
                    break

    # 파일명은 연월_항목_옵션 순서로 만들고 같은 이름에는 순번을 붙입니다.
    item = job.get("item") or params.get("item") or params.get("id") or DATASET
    option = params.get("option") or job.get("freq") or ("all" if item == DATASET else DATASET)
    parts = [re.sub(r"[^가-힣A-Za-z0-9_-]+", "-", str(v))[:60] for v in (item, option)]
    stem = f"{period}_{parts[0]}_{parts[1]}"
    path = OUTPUT / f"{stem}.json"
    index = 1
    while path.name.casefold() in used:
        index += 1
        path = OUTPUT / f"{stem}_{index}.json"
    used.add(path.name.casefold())

    # 큰 응답은 메모리에 모으지 않고 임시 파일에 쓴 뒤 교체합니다.
    with requests.request(METHOD, URL, params=params if METHOD == "GET" else None,
                          data=params if METHOD == "POST" else None, headers=HEADERS,
                          timeout=60, stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("전체 JSON 응답을 받지 못했습니다.")
        temp = None
        try:
            with NamedTemporaryFile(dir=OUTPUT, delete=False) as handle:
                temp = Path(handle.name)
                for chunk in response.iter_content(1024 * 1024):
                    handle.write(chunk)
            with temp.open("rb") as handle:
                prefix = handle.read(4096).removeprefix(b"\xef\xbb\xbf").lstrip()
                handle.seek(max(0, temp.stat().st_size - 4096))
                suffix = handle.read().rstrip()
            if (prefix[:1], suffix[-1:]) not in {(b"{", b"}"), (b"[", b"]")}:
                raise ValueError("JSON 응답의 시작과 끝을 확인하세요.")
            # 작은 응답은 문법과 오류 상태까지 확인하고, 대용량 원본은 스트림으로 유지합니다.
            if temp.stat().st_size <= 2_000_000:
                payload = json.loads(temp.read_bytes())
                # CHECK_JSON_STATUS
                if not payload:
                    raise ValueError("빈 JSON입니다. 기존 파일을 유지합니다.")
            temp.replace(path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    saved.append(path)
    print(path)
return saved
'''


_HTML_PAGING = r'''
# 다음 링크 또는 페이지 번호로 같은 출처의 표를 끝까지 읽습니다.
if html_headers is None:
    html_headers = headers
elif headers != html_headers:
    raise ValueError("페이지마다 표 열이 달라 수집을 중단했습니다.")
next_link = soup.select_one('a[rel~="next"][href], link[rel~="next"][href]')
if not next_link:
    for link in soup.select("a[href]"):
        label = (link.get("aria-label") or link.get("title") or link.get_text(strip=True)).casefold()
        if label in {"다음", "다음 페이지", "next", "next page", "›", "»", ">"}:
            if "disabled" not in link.get("class", []) and link.get("aria-disabled") != "true":
                next_link = link
                break
if not next_link:
    for link in soup.select(".pagination a[href], .paging a[href], .pager a[href], nav a[href]"):
        if link.get_text(strip=True) == str(html_number + 1):
            next_link = link
            break
if next_link:
    target = urlsplit(urljoin(current_url, next_link["href"]))
    origin = urlsplit(URL)
    if (target.scheme, target.netloc) != (origin.scheme, origin.netloc) or target.username or chr(92) in target.geturl():
        raise ValueError("다음 페이지 주소의 출처를 확인하세요.")
    pairs = parse_qsl(target.query, keep_blank_values=True)
    keys = {key for key, value in pairs}
    if not pairs and target.path == urlsplit(current_url).path:
        raise ValueError("다음 페이지에 직접 조회할 주소가 없습니다.")
    if target.path == urlsplit(current_url).path:
        pairs += [(k, v) for k, v in parse_qsl(urlsplit(current_url).query, keep_blank_values=True) if k not in keys]
    current_url = urlunsplit((target.scheme, target.netloc, target.path, urlencode(pairs), ""))
    if current_url in visited or html_number >= 1000:
        raise ValueError("페이지 반복 또는 1,000페이지 초과로 저장을 중단했습니다.")
    visited.add(current_url)
    html_number += 1
    next_page = html_number
'''


def _json_document(value):
    if value is None:
        return None
    if not isinstance(value, (dict, list)):
        raise ValueError("JSON 본문을 확인하세요.")
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except TypeError as exc:
        raise ValueError("JSON 본문을 확인하세요.") from exc
    if len(text) > 20000 or contains_secret(text):
        raise ValueError("JSON 본문을 확인하세요.")
    return json.loads(text)


def _source(job, save_path, output, url, method, jobs, unit_field, product_param, selector, page, roles, save_mode="one", meta_lines=None, json_body=None, embed=""):
    title = str(job).replace('"', "").replace("\n", " ")
    folder = str(save_path).rstrip("/\\")
    out = f"{folder}/{job}.{output}"
    plan = None if "json" in jobs[0] or any(isinstance(value, list) for row in jobs for value in row["params"].values()) else _year_plan(jobs, roles, unit_field, product_param)
    lines = [
        f'"""{title} 자료를 조회해서 저장합니다."""',
    ]
    if meta_lines:
        lines += list(meta_lines) + [""]
    lines += [
        "import csv",
        "import json",
        "import re",
        "from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit",
        "from io import BytesIO, StringIO",
        "from pathlib import Path",
        "from tempfile import TemporaryDirectory",
        "",
        "import pandas as pd",
        "import requests",
        "from bs4 import BeautifulSoup",
        "",
        "# 파일 주소, 요청 헤더, 저장 위치",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "# 저장 방식. one은 한 파일, year는 연도별, item은 항목별로 모읍니다.",
        f"SAVE = {save_mode!r}",
        f"JSON_BODY = {json_body!r}",
        f"EMBED = {embed!r}",
        "",
    ]
    lines += [
        "# 비어 있으면 숫자 셀이 많은 표를 사용합니다.",
        f"SELECTOR = {selector!r}",
        "",
    ]
    lines.append("def process():")
    if plan is None:
        lines += [
            "    # 조회 조건. freq는 주기, item은 제품, params는 실제 요청값입니다.",
            "    JOBS = " + _hang(_pretty([_show_job(item) for item in jobs]), 4),
        ]
        jobs_name = "JOBS"
    else:
        lines += _plan_lines(plan, unit_field, product_param)
        jobs_name = "JOBS"
    lines += [
        "    # 연도별, 항목별이면 같은 묶음끼리 모읍니다.",
        "    buckets = {}",

        f"    for job in {jobs_name}:",
        "        # 조건 하나로 요청합니다. 전체 건수를 알려 주면 한 번에 받고, 아니면 다음 페이지를 잇습니다.",
        "        collected = []",
        "        current_url = URL",
        "        html_headers = None",
        "        html_number = 1",
        "        visited = set()",
        '        page = job["params"].get("page") or 1',
        "        widened = False",
        "        retry_size = None",
        "        last_page = None",
        "        expected_rows = None",
        "        while True:",
        '            query = dict(job["params"])',
        "            if retry_size:",
        '                query["per_page"] = str(retry_size)',
        '                query.pop("page", None)',
        "                widened = True",
        "                retry_size = None",
        "            elif html_headers is not None:",
        "                query = {}",
        "            elif collected:",
        '                query["page"] = str(page)',
        "            response = requests.request(",
        '                "GET" if html_headers is not None else METHOD,',
        "                current_url,",
        '                params=None if JSON_BODY or METHOD != "GET" else query,',
        '                data=None if html_headers is not None or JSON_BODY is not None or METHOD == "GET" else query,',
        '                json=None if html_headers is not None else job.get("json", JSON_BODY),',
        "                headers=HEADERS,",
        "                timeout=60,",
        "                allow_redirects=False,",
        "            )",
        "            response.raise_for_status()",
        "            if 300 <= getattr(response, 'status_code', 200) < 400:",
        "                raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        "            if getattr(response, 'status_code', 200) != 200:",
        "                raise ValueError('전체 응답을 받지 못했습니다. 기존 파일을 유지합니다.')",
        "            # 표를 읽고, 주기와 제품이 있으면 열로 붙입니다.",
        indent(_reader_source(), "            "),
        "            if is_html and (collected or widened) and html_headers is None:",
        "                raise ValueError('API 응답이 HTML로 변경됐습니다.')",
        "            if is_html:",
        "                current_url = getattr(response, 'url', None) or current_url",
        "                visited.add(current_url)",
        indent(_HTML_PAGING.strip(), "                "),
        "            elif html_headers is not None:",
        "                raise ValueError('다음 페이지에서 표를 받지 못했습니다.')",
        "            elif (collected or widened) and not paged:",
        "                raise ValueError('수집 중 페이지 정보가 사라졌습니다.')",
        "            if retry_size:",
        "                continue",
        "            collected.extend(records)",
        "            if next_page is None:",
        "                break",
        "            page = next_page",
        "        records = collected",
        "        if html_number > 1:",
        "            records = list(dict.fromkeys(map(tuple, records)))",
        '        frame = pd.DataFrame(records, columns=headers).fillna("")',
        '        if frame.empty:',
        "            raise ValueError('저장할 데이터가 없거나 응답 형식이 바뀌었습니다.')",
        '        if job.get("freq"):',
        '            frame["FREQ"] = job["freq"]',
        '        if job.get("item") and "ITEM" not in frame.columns:',
        '            frame["ITEM"] = job["item"]',
        '        if job.get("year"):',
        '            frame["year"] = job["year"]',
        "        if SAVE == 'year' and not job.get('year'):",
        "            candidates = [col for col in frame.columns if str(col).strip().casefold() in",
        "                          {'year', 'date', 'time', 'year-month', 'observation_date', 'time_period', '날짜', '연도', '년도', '기준일', '기준연월'}]",
        "            if len(candidates) != 1:",
        "                raise ValueError('연도별 저장에 쓸 날짜 열을 하나로 확인할 수 없습니다.')",
        "            groups = frame[candidates[0]].astype(str).str.extract(r'^([0-9]{4})(?:$|[-/.T]|[0-9]{2,4}$)', expand=False)",
        "            if groups.isna().any():",
        "                raise ValueError('날짜 열에서 연도를 확인할 수 없습니다.')",
        "            for year, part in frame.groupby(groups, sort=True):",
        "                buckets.setdefault(year, []).append(part)",
        "            continue",
        "        if SAVE == 'year':",
        "            key = str(job.get('year') or '')",
        "        elif SAVE == 'item':",
        "            key = str(job.get('item') or '')",
        "        else:",
        "            key = ''",
        "        buckets.setdefault(key, []).append(frame)",
        "    # 고른 방식으로 crawled 폴더에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        "    saved = []",
        "    for key, frames in buckets.items():",
        "        result = pd.concat(frames, ignore_index=True)",
        "        if SAVE == 'one' or not key:",
        "            path = OUTPUT",
        "        else:",
        "            path = OUTPUT.with_name(f'{OUTPUT.stem}_{key}{OUTPUT.suffix}')",
    ]
    lines += [
        "        with TemporaryDirectory(dir=path.parent) as tmp:",
        "            staged = Path(tmp) / path.name",
        '            result.to_csv(staged, index=False, encoding="utf-8-sig")',
        "            staged.replace(path)",
    ]
    lines += [
        "        saved.append(path)",
        '        print(f"저장 완료 · {path} · {len(result):,}행")',
        "    return saved",
        "",
        "if __name__ == '__main__':",
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _xml_rows_source():
    start = _READER.index('elif text.lstrip().startswith("<?xml"):')
    end = _READER.index('elif not text.startswith("<"):', start)
    body = []
    for line in _READER[start:end].splitlines()[1:]:
        body.append(line[8:] if line.startswith("        ") else line.strip())
    return "\n".join(body).rstrip()


def _compact_xml(job, save_path, url, method, request_job, page, comments):
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 XML 파일에서 읽어 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "from pathlib import Path",
        "",
        "import requests",
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        "    # 화면에서 고른 XML 파일을 한 번 요청합니다.",
        "    response = requests.request(",
        "        METHOD, URL,",
        f"        params={request_job['params']!r} if METHOD == 'GET' else None,",
        f"        data={request_job['params']!r} if METHOD != 'GET' else None,",
        "        headers=HEADERS, timeout=60, allow_redirects=False,",
        "    )",
        "    response.raise_for_status()",
        "    if 300 <= getattr(response, 'status_code', 200) < 400:",
        "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        *["    " + line for line in _decode_lines("response.content")],
        "    head = text.lstrip()",
        '    if not (head.startswith("<?xml") or (head.startswith("<") and not head.lower().startswith(("<!doctype html", "<html")))):',
        "        raise ValueError('확인된 XML 형식과 응답이 다릅니다.')",
        "",
        indent(_xml_rows_source(), "    "),
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 통화, 환율, 기준일처럼 읽은 열만 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        "        writer = csv.DictWriter(handle, fieldnames=list(records[0]), lineterminator='\\n')",
        "        writer.writeheader()",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_zip_xml(job, save_path, url, method, request_job, page, comments):
    """ZIP 안의 XML을 짧은 코드로 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 ZIP 안의 XML에서 읽어 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "import zipfile",
        "from io import BytesIO",
        "from pathlib import Path",
        "",
        "import requests",
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        "    # 화면에서 고른 ZIP 파일을 한 번 요청합니다.",
        "    response = requests.request(",
        "        METHOD, URL,",
        f"        params={request_job['params']!r} if METHOD == 'GET' else None,",
        f"        data={request_job['params']!r} if METHOD != 'GET' else None,",
        "        headers=HEADERS, timeout=60, allow_redirects=False,",
        "    )",
        "    response.raise_for_status()",
        "    if 300 <= getattr(response, 'status_code', 200) < 400:",
        "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        "    if not response.content.startswith(b'PK'):",
        "        raise ValueError('확인된 ZIP 형식과 응답이 다릅니다.')",
        "    archive = zipfile.ZipFile(BytesIO(response.content))",
        "    xmls = [name for name in archive.namelist() if name.lower().endswith('.xml') and not name.endswith('/')]",
        "    if not xmls:",
        "        raise ValueError('ZIP 안에 XML이 없습니다.')",
        "    chosen = max(xmls, key=lambda name: len(archive.read(name)))",
        "    raw = archive.read(chosen)",
        *["    " + line for line in _decode_lines("raw")],
        "    print(f'고른 표 · {chosen}')",
        indent(_xml_rows_source(), "    "),
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 읽은 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        "        writer = csv.DictWriter(handle, fieldnames=list(records[0]), lineterminator='\\n')",
        "        writer.writeheader()",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_book(job, save_path, url, method, request_job, page, comments, replay=None, raw_body=None):
    """엑셀 파일에서 숫자가 많은 시트를 짧은 코드로 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 엑셀 파일에서 읽어 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "from io import BytesIO",
        "from pathlib import Path",
        "",
        *(
            ["import time", "", "from das_common import das_common"]
            if request_job.get("browser")
            else ["import requests"]
        ),
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
    ]
    if request_job.get("browser"):
        lines.extend(_browser_book_lines(page))
    elif replay:
        lines.extend([
            "    # 조회 화면을 다시 연 뒤 결과 파일을 받습니다.",
            "    from bs4 import BeautifulSoup",
            "    session = requests.Session()",
            f"    form = session.get({replay['url']!r}, headers=HEADERS, timeout=60)",
            "    form.raise_for_status()",
            "    soup = BeautifulSoup(form.content, 'html.parser')",
            f"    query = {replay['fields']!r}",
            "    for hidden in soup.find_all('input', attrs={'type': 'hidden'}):",
            "        name = hidden.get('name') or ''",
            "        if name.startswith('__') and name in query:",
            "            query[name] = hidden.get('value') or ''",
            f"    posted = session.post({replay['url']!r}, data=query, headers=HEADERS, timeout=60)",
            "    posted.raise_for_status()",
            f"    response = session.get(URL, params={request_job['params']!r}, headers=HEADERS, timeout=60, allow_redirects=False)",
        ])
    elif raw_body and not contains_secret(raw_body) and len(raw_body) <= 200_000:
        boundary = _molit_boundary(raw_body)
        content_type = (
            "multipart/form-data; boundary=" + boundary
            if boundary else "application/x-www-form-urlencoded"
        )
        lines.extend([
            "    # 화면에서 고른 엑셀 파일을 한 번 요청합니다.",
            f"    BODY = {raw_body!r}",
            "    response = requests.request(",
            "        METHOD, URL,",
            "        data=BODY if METHOD != 'GET' else None,",
            f"        headers={{**HEADERS, 'Content-Type': {content_type!r}}}, timeout=60, allow_redirects=False,",
            "    )",
        ])
    else:
        lines.extend([
            "    # 화면에서 고른 엑셀 파일을 한 번 요청합니다.",
            "    response = requests.request(",
            "        METHOD, URL,",
            f"        params={request_job['params']!r} if METHOD == 'GET' else None,",
            f"        data={request_job['params']!r} if METHOD != 'GET' else None,",
            "        headers=HEADERS, timeout=60, allow_redirects=False,",
            "    )",
        ])
    lines.extend([
        "    response.raise_for_status()",
        "    if 300 <= getattr(response, 'status_code', 200) < 400:",
        "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        "",
        "    # 파일 대신 표가 있는 화면이 오면 숫자가 많은 표를 읽습니다.",
        "    chosen = ''",
        "    best = -1",
        "    grid = []",
        "    headers = None",
        "    records = None",
        "    if response.content.lstrip()[:1] == b'<':",
        "        from bs4 import BeautifulSoup",
        "        soup = BeautifulSoup(response.content, 'html.parser')",
        "        for table in soup.find_all('table'):",
        "            rows = []",
        "            for tr in table.find_all('tr'):",
        "                line = []",
        "                for cell in tr.find_all(['td', 'th']):",
        "                    line.append(cell.get_text(' ', strip=True))",
        "                    line.extend([''] * (max(1, int(cell.get('colspan') or 1)) - 1))",
        "                rows.append(line)",
        "            numbers = sum(cell.replace('.', '', 1).isdigit() for row in rows for cell in row)",
        "            if numbers > best:",
        "                chosen, best, grid = 'HTML', numbers, rows",
        "        if grid:",
        "            headers, records = grid[0], grid[1:]",
        "    # 숫자가 많은 시트를 고릅니다. 앞 시트에 숫자가 충분하면 그 시트를 남깁니다.",
        "    elif URL.lower().split('?', 1)[0].endswith('.xlsx') or response.content.startswith(b'PK'):",
        "        from openpyxl import load_workbook",
        "        book = load_workbook(BytesIO(response.content), data_only=True)",
        "        first = None",
        "        for name in book.sheetnames:",
        "            rows = [['' if cell is None else str(cell) for cell in row] for row in book[name].iter_rows(values_only=True)]",
        "            numbers = sum(cell.replace('.', '', 1).isdigit() for row in rows for cell in row)",
        "            if first is None and numbers:",
        "                first = (name, numbers, rows)",
        "            if numbers > best:",
        "                chosen, best, grid = name, numbers, rows",
        "        if first and first[1] * 2 >= best:",
        "            chosen, best, grid = first",
        "    else:",
        "        import xlrd",
        "        book = xlrd.open_workbook(file_contents=response.content)",
        "        first = None",
        "        for index in range(book.nsheets):",
        "            sheet = book.sheet_by_index(index)",
        "            rows = []",
        "            for row_index in range(sheet.nrows):",
        "                line = []",
        "                for col_index in range(sheet.ncols):",
        "                    cell = sheet.cell(row_index, col_index)",
        "                    if cell.ctype == xlrd.XL_CELL_NUMBER:",
        "                        value = cell.value",
        "                        line.append(str(int(value)) if value == int(value) else format(value, 'f').rstrip('0').rstrip('.'))",
        "                    else:",
        "                        line.append(str(cell.value).strip())",
        "                rows.append(line)",
        "            numbers = sum(cell.replace('.', '', 1).isdigit() for row in rows for cell in row)",
        "            if first is None and numbers:",
        "                first = (sheet.name, numbers, rows)",
        "            if numbers > best:",
        "                chosen, best, grid = sheet.name, numbers, rows",
        "        if first and first[1] * 2 >= best:",
        "            chosen, best, grid = first",
        "    print(f'고른 표 · {chosen}')",
        "    if headers is None:",
        "        width = max((len(row) for row in grid), default=0)",
        "        headers = [f'col{index + 1}' for index in range(width)]",
        "        records = [row + [''] * (width - len(row)) for row in grid if any(str(cell).strip() for cell in row)]",
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 읽은 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        '        writer = csv.writer(handle, lineterminator="\\n")',
        "        writer.writerow(headers)",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ])
    return "\n".join(lines)


def _compact_ods(job, save_path, url, method, request_job, page, comments):
    """ODS 파일에서 숫자가 많은 시트를 짧은 코드로 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 ODS 파일에서 읽어 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "import zipfile",
        "from io import BytesIO",
        "from pathlib import Path",
        "from xml.etree import ElementTree",
        "",
        "import requests",
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        "    # 화면에서 고른 ODS 파일을 한 번 요청합니다.",
        "    response = requests.request(",
        "        METHOD, URL,",
        f"        params={request_job['params']!r} if METHOD == 'GET' else None,",
        f"        data={request_job['params']!r} if METHOD != 'GET' else None,",
        "        headers=HEADERS, timeout=60, allow_redirects=False,",
        "    )",
        "    response.raise_for_status()",
        "    if 300 <= getattr(response, 'status_code', 200) < 400:",
        "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        "",
        "    # 숫자가 많은 시트를 고릅니다. 화면에 보이는 칸 글을 저장합니다.",
        "    table = '{urn:oasis:names:tc:opendocument:xmlns:table:1.0}'",
        "    office = '{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'",
        "    text = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'",
        "    root = ElementTree.fromstring(zipfile.ZipFile(BytesIO(response.content)).read('content.xml'))",
        "    chosen, best, grid = '', -1, []",
        "    for sheet in root.iter(table + 'table'):",
        "        rows = []",
        "        for row in sheet.findall(table + 'table-row'):",
        "            line = []",
        "            for cell in list(row):",
        "                if cell.tag not in {table + 'table-cell', table + 'covered-table-cell'}:",
        "                    continue",
        "                repeat = int(cell.get(table + 'number-columns-repeated') or 1)",
        "                value = ''",
        "                if cell.tag == table + 'table-cell':",
        "                    parts = [' '.join(''.join(item.itertext()).split()) for item in cell.findall(text + 'p')]",
        "                    value = ' '.join(part for part in parts if part)",
        "                    if not value:",
        "                        value = cell.get(office + 'date-value') or cell.get(office + 'value') or ''",
        "                if repeat > 512:",
        "                    repeat = 512",
        "                line.extend([value] * repeat)",
        "            while line and not str(line[-1]).strip():",
        "                line.pop()",
        "            if not any(str(cell).strip() for cell in line):",
        "                continue",
        "            rows.extend([list(line) for _ in range(min(int(row.get(table + 'number-rows-repeated') or 1), 10000))])",
        "        numbers = sum(str(cell).replace('.', '', 1).replace(',', '', 1).isdigit() for row in rows for cell in row)",
        "        if numbers > best:",
        "            chosen, best, grid = sheet.get(table + 'name') or 'ODS', numbers, rows",
        "    print(f'고른 표 · {chosen}')",
        "    width = max((len(row) for row in grid), default=0)",
        "    headers = [f'col{index + 1}' for index in range(width)]",
        "    records = [row + [''] * (width - len(row)) for row in grid if any(str(cell).strip() for cell in row)]",
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 읽은 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        '        writer = csv.writer(handle, lineterminator="\\n")',
        "        writer.writerow(headers)",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _browser_book_lines(page):
    """요청이 막힌 공개 엑셀을 process() 안에서 das_common으로 받습니다."""
    opener = repr(page) if page else "URL"
    return [
        "    # 요청이 막히면 das_common 브라우저로 같은 공개 엑셀을 받습니다.",
        "    folder = OUTPUT.parent / 'browser-download'",
        "    folder.mkdir(parents=True, exist_ok=True)",
        "    before = {path.name for path in folder.iterdir() if path.is_file()}",
        f"    with das_common({opener}, str(folder.resolve()), headless=True, removefile=True) as common:",
        "        saved = None",
        "        for _attempt in range(2):",
        "            common.driver.get(URL)",
        "            common.wait_for_page_load()",
        "            deadline = time.time() + 40",
        "            while time.time() < deadline:",
        "                found = [path for path in folder.iterdir() if path.is_file() and path.name not in before and not path.name.endswith(('.crdownload', '.part', '.tmp', '.download'))]",
        "                if found:",
        "                    saved = max(found, key=lambda path: path.stat().st_mtime)",
        "                    size = saved.stat().st_size",
        "                    time.sleep(1)",
        "                    if saved.exists() and saved.stat().st_size == size and size:",
        "                        break",
        "                time.sleep(0.4)",
        "            if saved is not None and saved.exists() and saved.stat().st_size:",
        "                break",
        "        if saved is None or not saved.exists() or not saved.stat().st_size:",
        "            raise ValueError('브라우저로 엑셀 파일을 받지 못했습니다.')",
        "        content = saved.read_bytes()",
        "    if URL.lower().split('?', 1)[0].endswith('.xlsx') and not content.startswith(b'PK'):",
        "        raise ValueError('확인된 엑셀 형식과 응답이 다릅니다.')",
        "    response = type('FileResponse', (), {'content': content, 'status_code': 200, 'raise_for_status': lambda self: None})()",
    ]


def _browser_zip_lines():
    """보안 확인 화면 뒤의 ZIP을 process() 안에서 브라우저로 받습니다."""
    return [
        "    # 보안 확인 화면이 있으면 브라우저로 같은 공개 ZIP을 받습니다.",
        "    import base64, json, os, shutil, socket, subprocess, tempfile, time, urllib.request",
        "    from urllib.parse import urlparse, urlsplit, urlunsplit",
        "    binary = next((path for path in (",
        "        '/opt/google/chrome/chrome', shutil.which('google-chrome'), shutil.which('chromium'),",
        "        r'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',",
        "    ) if path and os.path.isfile(path)), '')",
        "    if not binary:",
        "        raise ValueError('브라우저로 파일을 받지 못했습니다.')",
        "    parts = urlsplit(URL)",
        "    origin = urlunsplit((parts.scheme, parts.netloc, '/', '', ''))",
        "    start = HEADERS.get('Referer') or origin",
        "    profile = tempfile.mkdtemp(prefix='pynote-file-')",
        "    probe = socket.socket(); probe.bind(('127.0.0.1', 0)); port = probe.getsockname()[1]; probe.close()",
        "    proc = subprocess.Popen([binary, '--headless=new', '--disable-gpu', '--no-sandbox', '--no-first-run', '--disable-dev-shm-usage', f'--user-data-dir={profile}', f'--remote-debugging-port={port}', 'about:blank'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)",
        "    sock = None",
        "    content = b''",
        "    try:",
        "        version = None",
        "        for _ in range(40):",
        "            try:",
        "                version = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=1)); break",
        "            except Exception:",
        "                time.sleep(0.25)",
        "        if not version:",
        "            raise ValueError('브라우저로 파일을 받지 못했습니다.')",
        "        target = urlparse(version['webSocketDebuggerUrl'])",
        "        key = base64.b64encode(os.urandom(16)).decode()",
        "        sock = socket.create_connection((target.hostname, target.port), timeout=20)",
        "        sock.sendall((f'GET {target.path} HTTP/1.1\\r\\nHost: {target.hostname}:{target.port}\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Key: {key}\\r\\nSec-WebSocket-Version: 13\\r\\n\\r\\n').encode())",
        "        buf = b''",
        "        while b'\\r\\n\\r\\n' not in buf:",
        "            chunk = sock.recv(4096)",
        "            if not chunk:",
        "                raise ValueError('브라우저로 파일을 받지 못했습니다.')",
        "            buf += chunk",
        "        msg_id = 0",
        "        pending = []",
        "        def call(method, params=None, session=None):",
        "            nonlocal msg_id",
        "            msg_id += 1",
        "            payload = {'id': msg_id, 'method': method, 'params': params or {}}",
        "            if session:",
        "                payload['sessionId'] = session",
        "            data = json.dumps(payload).encode(); mask = os.urandom(4); header = bytearray([0x81]); size = len(data)",
        "            if size < 126: header.append(0x80 | size)",
        "            elif size < 65536: header.append(0x80 | 126); header.extend(size.to_bytes(2, 'big'))",
        "            else: header.append(0x80 | 127); header.extend(size.to_bytes(8, 'big'))",
        "            header.extend(mask)",
        "            sock.sendall(header + bytes(byte ^ mask[index % 4] for index, byte in enumerate(data)))",
        "            deadline = time.time() + 25",
        "            while time.time() < deadline:",
        "                raw = recv()",
        "                if not raw:",
        "                    continue",
        "                found = json.loads(raw)",
        "                if found.get('id') == msg_id:",
        "                    return found",
        "            raise ValueError('브라우저로 파일을 받지 못했습니다.')",
        "        def recv():",
        "            def readn(size):",
        "                buf = b''",
        "                while len(buf) < size:",
        "                    chunk = sock.recv(size - len(buf))",
        "                    if not chunk:",
        "                        raise ValueError('브라우저로 파일을 받지 못했습니다.')",
        "                    buf += chunk",
        "                return buf",
        "            chunks = []",
        "            while True:",
        "                first, second = readn(2)",
        "                opcode = first & 0x0F; size = second & 0x7F",
        "                if size == 126: size = int.from_bytes(readn(2), 'big')",
        "                elif size == 127: size = int.from_bytes(readn(8), 'big')",
        "                data = readn(size)",
        "                if second & 0x80:",
        "                    mask = readn(4); data = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))",
        "                if opcode == 8:",
        "                    return ''",
        "                if opcode in (1, 0):",
        "                    chunks.append(data)",
        "                    if first & 0x80:",
        "                        return b''.join(chunks).decode()",
        "        created = call('Target.createTarget', {'url': 'about:blank'})",
        "        session = call('Target.attachToTarget', {'targetId': created['result']['targetId'], 'flatten': True})['result']['sessionId']",
        "        call('Page.enable', session=session); call('Runtime.enable', session=session)",
        "        call('Page.navigate', {'url': start}, session=session)",
        "        for _ in range(40):",
        "            time.sleep(0.5)",
        "            page = call('Runtime.evaluate', {'expression': 'document.documentElement.outerHTML', 'returnByValue': True}, session=session)",
        "            html = ((page.get('result') or {}).get('result') or {}).get('value') or ''",
        "            if '<a ' in html.lower() and 'Incapsula incident' not in html:",
        "                break",
        "        script = ('fetch(' + json.dumps(URL) + ').then(r => r.arrayBuffer().then(b => { const u=new Uint8Array(b); let s=\"\"; for (let i=0;i<u.length;i+=0x8000) s+=String.fromCharCode.apply(null, u.subarray(i, i+0x8000)); return btoa(s); }))')",
        "        result = call('Runtime.evaluate', {'expression': script, 'awaitPromise': True, 'returnByValue': True}, session=session)",
        "        content = base64.b64decode(((result.get('result') or {}).get('result') or {}).get('value') or '')",
        "    finally:",
        "        if sock:",
        "            sock.close()",
        "        proc.terminate()",
        "        try:",
        "            proc.wait(timeout=5)",
        "        except Exception:",
        "            proc.kill()",
        "        shutil.rmtree(profile, ignore_errors=True)",
        "    if not content.startswith(b'PK'):",
        "        raise ValueError('확인된 ZIP 형식과 응답이 다릅니다.')",
    ]
def _compact_zip(job, save_path, url, method, request_job, page, comments):
    """ZIP 안의 CSV나 엑셀을 짧은 코드로 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 ZIP 안의 표에서 읽어 저장합니다."""',
        *comments,
        "",
        "import csv",
        "import zipfile",
        "from io import BytesIO, StringIO",
        "from pathlib import Path",
        "",
        "import requests",
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        *(
            _browser_zip_lines()
            if request_job.get("browser")
            else [
                "    # 화면에서 고른 ZIP 파일을 한 번 요청합니다.",
                "    response = requests.request(",
                "        METHOD, URL,",
                f"        params={request_job['params']!r} if METHOD == 'GET' else None,",
                f"        data={request_job['params']!r} if METHOD != 'GET' else None,",
                "        headers=HEADERS, timeout=60, allow_redirects=False,",
                "    )",
                "    response.raise_for_status()",
                "    if 300 <= getattr(response, 'status_code', 200) < 400:",
                "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
                "    if not response.content.startswith(b'PK'):",
                "        raise ValueError('확인된 ZIP 형식과 응답이 다릅니다.')",
            ]
        ),
        "    # ZIP 안에서 표 파일을 고릅니다. CSV가 있으면 CSV를, 없으면 숫자가 많은 엑셀을 씁니다.",
        "    archive = zipfile.ZipFile(BytesIO(content if "
        + ("True" if request_job.get("browser") else "False")
        + " else response.content))",
        "    names = [name for name in archive.namelist() if name.lower().endswith(('.csv', '.tsv')) and not name.endswith('/')]",
        "    books = [name for name in archive.namelist() if name.lower().endswith(('.xls', '.xlsx')) and not name.endswith('/')]",
        "    if names and not any(name == '[Content_Types].xml' or name.startswith('xl/') for name in archive.namelist()):",
        "        chosen = names[0]",
        "        best = (-1, -1)",
        "        for name in names:",
        "            with archive.open(name) as member:",
        "                sample = member.read(8000).decode('utf-8', 'replace')",
        "            dated = sum(4 <= len(cell) <= 20 and cell[:4].isdigit() for line in sample.splitlines() for cell in (part.strip().strip('\"') for part in line.split(',')))",
        "            rank = (dated, archive.getinfo(name).file_size)",
        "            if rank > best:",
        "                chosen, best = name, rank",
        "        raw = archive.read(chosen)",
        *["        " + line for line in _decode_lines("raw")],
        "        if not text or text.startswith(('<', '{', '[')):",
        "            raise ValueError('ZIP 안의 표 형식을 확인하세요.')",
        "        # 구분자와 헤더를 읽고 가격과 금리의 소수 자릿수를 보존합니다.",
        indent(_CSV_GRID.rstrip() + "\n" + _GRID_HEADERS, "        "),
        "    elif books:",
        "        chosen = books[0]",
        "        best = -1",
        "        grid = []",
        "        for name in books:",
        "            raw = archive.read(name)",
        "            if name.lower().endswith('.xlsx'):",
        "                from openpyxl import load_workbook",
        "                sheet = load_workbook(BytesIO(raw), data_only=True).active",
        "                rows = [['' if cell is None else str(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]",
        "            else:",
        "                import xlrd",
        "                sheet = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)",
        "                rows = []",
        "                for row_index in range(sheet.nrows):",
        "                    line = []",
        "                    for col_index in range(sheet.ncols):",
        "                        cell = sheet.cell(row_index, col_index)",
        "                        if cell.ctype == xlrd.XL_CELL_NUMBER:",
        "                            value = cell.value",
        "                            line.append(str(int(value)) if value == int(value) else format(value, 'f').rstrip('0').rstrip('.'))",
        "                        else:",
        "                            line.append(str(cell.value).strip())",
        "                    rows.append(line)",
        "            numbers = sum(cell.replace('.', '', 1).isdigit() for row in rows for cell in row)",
        "            if numbers > best:",
        "                chosen, best, grid = name, numbers, rows",
        "        print(f'고른 표 · {chosen}')",
        "        width = max((len(row) for row in grid), default=0)",
        "        headers = [f'col{index + 1}' for index in range(width)]",
        "        records = [row + [''] * (width - len(row)) for row in grid if any(str(cell).strip() for cell in row)]",
        "    else:",
        "        raise ValueError('ZIP 안에 CSV나 엑셀이 없습니다.')",
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 조회와 검증을 통과한 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        '        writer = csv.writer(handle, lineterminator="\\n")',
        "        writer.writerow(headers)",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_7z(job, save_path, url, method, request_job, page, comments):
    """7z 안의 CSV를 짧은 코드로 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 7z 안의 표에서 읽어 저장합니다."""',
        *comments,
        "",
        "import csv",
        "from io import BytesIO, StringIO",
        "from pathlib import Path",
        "",
        "import py7zr",
        "import requests",
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        "    # 화면에서 고른 7z 파일을 한 번 요청합니다.",
        "    response = requests.request(",
        "        METHOD, URL,",
        f"        params={request_job['params']!r} if METHOD == 'GET' else None,",
        f"        data={request_job['params']!r} if METHOD != 'GET' else None,",
        "        headers=HEADERS, timeout=60, allow_redirects=False,",
        "    )",
        "    response.raise_for_status()",
        "    if 300 <= getattr(response, 'status_code', 200) < 400:",
        "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        "    if not response.content.startswith(b\"7z\\xbc\\xaf'\\x1c\"):",
        "        raise ValueError('확인된 7z 형식과 응답이 다릅니다.')",
        "    # 7z 안에서 기간이 많은 CSV를 고릅니다.",
        "    archive = py7zr.SevenZipFile(BytesIO(response.content), 'r')",
        "    names = [name for name in archive.getnames() if name.lower().endswith(('.csv', '.tsv')) and not name.endswith('/')]",
        "    if not names:",
        "        raise ValueError('7z 안에 CSV가 없습니다.')",
        "    extracted = archive.read(names)",
        "    chosen = names[0]",
        "    best = (-1, -1)",
        "    raw = b''",
        "    for name in names:",
        "        raw = extracted[name].read()",
        "        sample = raw[:8000].decode('utf-8', 'replace')",
        "        dated = sum(4 <= len(cell) <= 20 and cell[:4].isdigit() for line in sample.splitlines() for cell in (part.strip().strip('\"') for part in line.split(',')))",
        "        rank = (dated, len(raw))",
        "        if rank > best:",
        "            chosen, best, raw = name, rank, raw",
        *["    " + line for line in _decode_lines("raw")],
        "    if not text or text.startswith(('<', '{', '[')):",
        "        raise ValueError('7z 안의 표 형식을 확인하세요.')",
        "    # 구분자와 헤더를 읽고 가격과 금리의 소수 자릿수를 보존합니다.",
        indent(_CSV_GRID.rstrip() + "\n" + _GRID_HEADERS, "    "),
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 조회와 검증을 통과한 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        '        writer = csv.writer(handle, lineterminator="\\n")',
        "        writer.writerow(headers)",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_kamis(job, save_path, download, page, comments):
    """가격 화면을 연 뒤 엑셀 단추가 보내는 표를 CSV로 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 조회해 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "from pathlib import Path",
        "",
        "import requests",
        "from bs4 import BeautifulSoup",
        "from selenium.webdriver.common.by import By",
        "from selenium.webdriver.support.ui import WebDriverWait",
        "from das_common import das_common",
        "",
        f"PAGE = {page!r}",
        f"URL = {str(download.get('url') or '')!r}",
        "HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': PAGE}",
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        "    # 가격 화면을 열고 숫자가 맞춰진 표를 기다립니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        "    with das_common(PAGE, str(OUTPUT.parent.resolve()), headless=True, removefile=False) as common:",
        "        driver = common.driver",
        "        wait = WebDriverWait(driver, 20)",
        "        wait.until(lambda browser: browser.find_elements(By.CSS_SELECTOR, '#itemTable_1 td'))",
        "        wait.until(lambda browser: ',' in (browser.find_element(By.CSS_SELECTOR, '#itemTable_1 tbody tr td:nth-of-type(2)').text or ''))",
        "        table_html = driver.execute_script(",
        "            \"const table = document.querySelector('#itemTable_1');\"",
        "            \"if (!table) return '';\"",
        "            \"const clone = table.cloneNode(true);\"",
        "            \"clone.querySelectorAll('th').forEach((th) => {\"",
        "            \"  if (th.style.display === 'none' && !th.classList.contains('hidden_tr')) th.remove();\"",
        "            \"});\"",
        "            \"clone.querySelectorAll('td a').forEach((anchor) => { anchor.parentElement.textContent = anchor.textContent; });\"",
        "            \"return clone.innerHTML;\"",
        "        )",
        "    if not table_html:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 엑셀 단추가 보내는 표로 가격 파일을 받습니다.",
        "    response = requests.post(URL, data={'excel_data': table_html.replace('&nbsp;', '')}, headers=HEADERS, timeout=60)",
        "    response.raise_for_status()",
        "    soup = BeautifulSoup(response.content, 'html.parser')",
        "    table = soup.select_one('#data') or (soup.find_all('table') or [None])[-1]",
        "    if table is None:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "    rows = []",
        "    for tr in table.find_all('tr'):",
        "        cells = [' '.join(cell.get_text('', strip=True).split()) for cell in tr.find_all(['th', 'td'])]",
        "        if any(cells):",
        "            rows.append(cells)",
        "    if len(rows) < 2:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 엑셀과 같은 머리글과 값을 CSV 하나에 저장합니다.",
        "    with OUTPUT.open('w', encoding='utf-8-sig', newline='') as handle:",
        "        writer = csv.writer(handle, lineterminator='\\n')",
        "        writer.writerows(rows)",
        "    print(f'저장 완료 · {OUTPUT} · {len(rows):,}행')",
        "    return [OUTPUT]",
        "",
        "if __name__ == '__main__':",
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_epsis(job, save_path, download, page, comments):
    """계통한계가격 격자의 조회 값을 엑셀 단추와 같은 칸으로 CSV에 저장합니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 조회해 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "import re",
        "from pathlib import Path",
        "",
        "import requests",
        "from bs4 import BeautifulSoup",
        "",
        f"PAGE = {page!r}",
        f"URL = {str(download.get('url') or '')!r}",
        "HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': PAGE}",
        f"OUTPUT = Path({out!r})",
        "",
        "def selected(soup, select_id):",
        "    node = soup.find(id=select_id)",
        "    if node is None:",
        "        return ''",
        "    option = node.find('option', selected=True) or node.find('option')",
        "    if option is None:",
        "        return ''",
        "    if option.has_attr('value'):",
        "        return option.get('value') or ''",
        "    return option.get_text(strip=True)",
        "",
        "def clean(value):",
        "    text = str(value or '')",
        "    if re.fullmatch(r'-?\\d+\\.\\d+', text):",
        "        return text.rstrip('0').rstrip('.')",
        "    return text",
        "",
        "def process():",
        "    # 통계 화면을 열고 기본 기간을 읽습니다.",
        "    session = requests.Session()",
        "    opened = session.get(PAGE, headers=HEADERS, timeout=60)",
        "    opened.raise_for_status()",
        "    html = opened.content.decode('utf-8', 'replace')",
        "    soup = BeautifulSoup(opened.content, 'html.parser')",
        "    mode = selected(soup, 'selDateGrid') or 'month'",
        "    begin_year = selected(soup, 'selBeginDateGrid')",
        "    end_year = selected(soup, 'selEndDateGrid')",
        "    begin_month = selected(soup, 'selBeginDateGridMonth') or '01'",
        "    end_month = selected(soup, 'selEndDateGridMonth') or '01'",
        "    marked = re.search(r'\\$\\(\"#selEndDateGridMonth\"\\)\\.val\\(\"(\\d{2})\"\\)', html)",
        "    if marked:",
        "        end_month = marked.group(1)",
        "    if mode == 'year':",
        "        query = {'beginDate': begin_year, 'endDate': end_year, 'selYear': 'Y'}",
        "    else:",
        "        query = {'beginDate': begin_year + begin_month, 'endDate': end_year + end_month, 'selYear': 'N'}",
        "",
        "    # 화면 격자가 읽는 조회 값을 받습니다.",
        "    response = session.post(URL, data=query, headers=HEADERS, timeout=60)",
        "    response.raise_for_status()",
        "    script = response.content.decode('utf-8', 'replace')",
        "    records = []",
        "    chunks = re.split(r'gridData\\.push\\(', script)",
        "    for index in range(1, len(chunks)):",
        "        previous, body = chunks[index - 1], chunks[index]",
        "        found = re.findall(r'(c[1-4])\\s*=\\s*textFormmat\\(\"([^\"]*)\"', previous)",
        "        values = {key: value for key, value in found[-4:]}",
        "        mapping = dict(re.findall(r'\"(c[1-4])\"\\s*:\\s*(c[1-4])', body[:500]))",
        "        years = re.findall(r'year\\s*=\\s*\"([^\"]+)\"', previous)",
        "        if len(values) < 4 or len(mapping) < 4 or not years:",
        "            continue",
        "        period = years[-1]",
        "        if not re.fullmatch(r'\\d{4}(?:/\\d{2})?', period):",
        "            continue",
        "        records.append([period] + [clean(values.get(mapping.get(key), '')) for key in ('c1', 'c2', 'c3', 'c4')])",
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 엑셀 시트와 같은 머리글과 값을 CSV 하나에 저장합니다.",
        "    rows = [['기간', 'SMP', '', '', 'BLMP'], ['', '육지', '제주', '통합', '']]",
        "    rows.extend(records)",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        "    with OUTPUT.open('w', encoding='utf-8-sig', newline='') as handle:",
        "        writer = csv.writer(handle, lineterminator='\\n')",
        "        writer.writerows(rows)",
        "    print(f'저장 완료 · {OUTPUT} · {len(rows):,}행')",
        "    return [OUTPUT]",
        "",
        "if __name__ == '__main__':",
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_kosis(job, save_path, download, page, comments):
    """통계표 받기는 파일 이름을 만든 뒤 그 이름으로 CSV를 받습니다."""
    out = f"{save_path.rstrip('/')}/{job}.csv"
    params = download.get("params") or {}
    lines = [
        f'"""{job} 자료를 조회해 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "import json",
        "from io import StringIO",
        "from pathlib import Path",
        "",
        "import requests",
        "",
        f"HOME = {str(download.get('kosis_home') or '')!r}",
        f"MAKE = {str(download.get('url') or '')!r}",
        f"DOWN = {str(download.get('kosis_file') or '')!r}",
        f"PAGE = {str(page or '')!r}",
        "HEADERS = {",
        '    "User-Agent": "Mozilla/5.0",',
        '    "Referer": PAGE,',
        "}",
        f"OUTPUT = Path({out!r})",
        f"PARAMS = {params!r}",
        "",
        "def process():",
        "    # 통계표 받기 화면이 파일을 만들기 전에 같은 누리집을 먼저 엽니다.",
        "    session = requests.Session()",
        "    session.get(HOME, headers=HEADERS, timeout=60)",
        "    made = session.post(MAKE, data=PARAMS, headers=HEADERS, timeout=60)",
        "    made.raise_for_status()",
        "    payload = made.json()",
        '    name = str(payload.get("file") or "")',
        "    if not name:",
        "        raise ValueError('통계표 파일 이름을 받지 못했습니다.')",
        "    response = session.post(DOWN, params={\"file\": name}, data=PARAMS, headers=HEADERS, timeout=60)",
        "    response.raise_for_status()",
        *["    " + line for line in _decode_lines("response.content")],
        '    if not text or text.startswith(("<", "{", "[")):',
        "        raise ValueError('확인된 CSV 형식과 응답이 다릅니다.')",
        "",
        "    # 구분자와 헤더를 읽고 가격과 금리의 소수 자릿수를 보존합니다.",
        indent(_CSV_GRID.rstrip() + "\n" + _GRID_HEADERS, "    "),
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
        "    # 조회와 검증을 통과한 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        '        writer = csv.writer(handle, lineterminator="\\n")',
        "        writer.writerow(headers)",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _compact_csv(job, save_path, url, method, request_job, page, comments, dated_pair=False):
    out = f"{save_path.rstrip('/')}/{job}.csv"
    lines = [
        f'"""{job} 자료를 조회해 CSV로 저장합니다."""',
        *comments,
        "",
        "import csv",
        "import gzip",
        *(["import re"] if dated_pair else []),
        "from io import StringIO",
        "from pathlib import Path",
        "",
        "import requests",
        "",
        f"URL = {url!r}",
        f"METHOD = {method!r}",
        *_header_lines(page, url),
        f"OUTPUT = Path({out!r})",
        "",
        "def process():",
        "    JOBS = " + _hang(_pretty([_show_job(request_job)]), 4),
        '    job = JOBS[0]',
        '    params = job["params"]',
        "",
        "    # 조회 조건을 한 번 요청합니다.",
        "    response = requests.request(",
        '        METHOD, URL, params=params if METHOD == "GET" else None,',
        '        data=params if METHOD == "POST" else None, headers=HEADERS,',
        "        timeout=60, allow_redirects=False,",
        "    )",
        "    response.raise_for_status()",
        "    if 300 <= getattr(response, 'status_code', 200) < 400:",
        "        raise ValueError('응답의 새 주소를 확인한 뒤 화면에서 다시 생성하세요.')",
        "    payload = gzip.decompress(response.content) if response.content[:2] == b'\\x1f\\x8b' else response.content",
        *["    " + line for line in _decode_lines("payload")],
        '    if not text or text.startswith(("<", "{", "[")):',
        "        raise ValueError('확인된 CSV 형식과 응답이 다릅니다.')",
        "",
        "    # 구분자와 헤더를 읽고 가격과 금리의 소수 자릿수를 보존합니다.",
        indent(_DATED_PAIR if dated_pair else _CSV_GRID.rstrip() + "\n" + _GRID_HEADERS, "    "),
        "    if not records:",
        "        raise ValueError('저장할 데이터가 없습니다.')",
        "",
    ]
    columns = [(column, key) for column, key in (("FREQ", "freq"), ("ITEM", "item"), ("year", "year"))
               if request_job.get(key)]
    if columns:
        lines += [
            f'    for column, key in {columns!r}:',
            "        value = job.get(key)",
            "        if not value:",
            "            continue",
            "        if column not in headers:",
            "            headers.append(column)",
            "            for row in records:",
            "                row.append(value)",
            '        elif column != "ITEM":',
            "            index = headers.index(column)",
            "            for row in records:",
            "                row[index] = value",
            "",
        ]
    lines += [
        "    # 조회와 검증을 통과한 행을 CSV 하나에 저장합니다.",
        "    OUTPUT.parent.mkdir(parents=True, exist_ok=True)",
        '    with OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:',
        '        writer = csv.writer(handle, lineterminator="\\n")',
        "        writer.writerow(headers)",
        "        writer.writerows(records)",
        '    print(f"저장 완료 · {OUTPUT} · {len(records):,}행")',
        "    return [OUTPUT]",
        "",
        'if __name__ == "__main__":',
        "    process()",
        "",
    ]
    return "\n".join(lines)


def _decode_lines(source, name="text", strip=True):
    # UTF-8 and CP949 win when they fit. CP932 accepts some Latin-1 bytes as
    # halfwidth kana, so it is compared with CP1252 and the more natural text wins.
    lines = [
        f'{name} = {source}.decode("utf-16") if {source}[:2] in (b"\\xff\\xfe", b"\\xfe\\xff") or {source}[:64].count(0) > 4 else ""',
        'for encoding in ("utf-8-sig", "cp949"):',
        f'    try: {name} = {name} or {source}.decode(encoding); break',
        '    except UnicodeDecodeError: continue',
        *([
            f'if not {name}:',
            f'    head = {source}[:4096].lower()',
            '    if b"<meta" in head and any(label in head for label in (b"euc-kr", b"cp949", b"ks_c_5601")):',
            '        # 오래된 한글 화면에 다른 인코딩의 스크립트가 섞인 경우',
            f'        {name} = {source}.decode("cp949", "replace")',
        ] if source == "content" else []),
        f'if not {name}:',
        '    best_score = None',
        '    for encoding in ("cp932", "cp1252"):',
        f'        try: candidate = {source}.decode(encoding)',
        '        except UnicodeDecodeError: continue',
        '        score = sum(7 if "\\u3040" <= char <= "\\u30ff" or "\\u4e00" <= char <= "\\u9fff" or "\\uac00" <= char <= "\\ud7a3" else -3 if "\\uff61" <= char <= "\\uff9f" else 3 if "\\u00c0" <= char <= "\\u024f" else 1 if char.isascii() else 0 for char in candidate[:4000])',
        '        if best_score is None or score > best_score:',
        f'            {name}, best_score = candidate, score',
        f'    if not {name}:',
        f'        {name} = {source}.decode("cp1252", "replace")',
    ]
    if strip:
        lines.append(f'{name} = {name}.strip()')
    return lines


def _reader_source():
    # Keep preview and generated HTML parsing on the same grid algorithm.
    grid = dedent(inspect.getsource(_table_rows).split("\n", 1)[1])
    grid = grid.replace("return [row for row in rows if any(row)]", "rows = [row for row in rows if any(row)]")
    return (_READER.replace("        # CHECK_JSON_STATUS", indent(_JSON_STATUS, "        "))
            .replace("    # TABLE_GRID", indent(grid.rstrip(), "            "))
            .replace("    # CSV_GRID", indent(_CSV_GRID.rstrip(), "        "))
            .replace("    # GRID_HEADERS", indent(_GRID_HEADERS, "    "))
            .replace("            # ZIP_DECODE", indent("\n".join(_decode_lines("raw", name="sample", strip=False)), "            "))
            .replace("        # TEXT_DECODE", indent("\n".join(_decode_lines("content")), "        ")))


_DATED_PAIR = """reader = csv.reader(StringIO(text), strict=True)
headers = next(reader)
if len(headers) != 2 or len(set(headers)) != 2 or not all(headers):
    raise ValueError('날짜와 값 두 열을 확인하세요.')
records = []
for row in reader:
    if not row:
        continue
    if len(row) != 2 or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', row[0]):
        raise ValueError(f'{reader.line_num}행의 날짜 또는 열 수를 확인하세요.')
    records.append(row)"""


_CSV_GRID = '''best_delimiter, best_width, best_score = ",", 0, 0
try: best_delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\\t|").delimiter
except csv.Error: pass
for delimiter in dict.fromkeys((best_delimiter, ",", ";", "\\t", "|")):
    rows = [row for row in csv.reader(StringIO(text[:8192]), delimiter=delimiter) if any(str(cell).strip() for cell in row) and len(row) >= 2]
    width = max({len(row) for row in rows}, key=lambda size: (sum(len(row) == size for row in rows), size), default=0)
    if (score := sum(len(row) == width for row in rows)) >= 2 and (score > best_score or (score == best_score and width > best_width)): best_delimiter, best_width, best_score = delimiter, width, score
grid = [row for row in csv.reader(StringIO(text), delimiter=best_delimiter) if any(str(cell).strip() for cell in row)]
is_period = lambda text: 4 <= len(text) <= 20 and all(ch.isalnum() or ch in " -/" for ch in text) and (
    (text[:4].isdigit() and sum(ch.isalpha() for ch in text) <= 9
     and (sum(ch.isdigit() for ch in text[4:]) == 0 or any(ch in " -/QqMm" for ch in text[4:])))
    or (sum(ch.isdigit() for ch in text) >= 6 and sum(ch.isalpha() for ch in text) <= 9
        and any(ch in "/- " for ch in text)))
while (len(grid) > 2 and sum(bool(str(cell).strip()) for cell in grid[0]) == 1
       and max(sum(bool(str(cell).strip()) for cell in row) for row in grid[1:3]) > 1
       and not is_period(str(grid[1][0]).strip())):
    grid.pop(0)
start = None
best = None
saw = False
for index, row in enumerate(grid):
    numeric = any(
        (token := str(cell).strip().replace(" ", "").replace(",", "").rstrip("%"))
        and any(ch.isdigit() for ch in token) and all(ch.isdigit() or ch in "+-." for ch in token)
        for cell in row[1:])
    if is_period(str(row[0]).strip()):
        if start is None:
            start = index
            saw = False
        saw = saw or numeric
    elif start is not None:
        if saw and (best is None or index - start > best[1] - best[0]):
            best = (start, index)
        start = None
if start is not None and saw and (best is None or len(grid) - start > best[1] - best[0]): best = (start, len(grid))
if best and grid and not is_period(str(grid[0][0]).strip()) and (plain := [row for row in grid[1:] if not is_period(str(row[0]).strip())]) and len(plain) > len(grid) - 1 - len(plain) and sum(any((token := str(cell).strip().replace(" ", "").replace(",", "").rstrip("%")) and any(ch.isdigit() for ch in token) and all(ch.isdigit() or ch in "+-." for ch in token) for cell in row[1:]) for row in plain) * 2 >= len(plain): best = None
if best and best[1] - best[0] >= 3 and best[0] > 0:
    header_row = grid[best[0] - 1]
    body = grid[best[0]:best[1]]
    width = max(len(row) for row in body)
    names = {str(cell).strip() for cell in header_row[1:] if str(cell).strip()}
    header_row = next((row for row in grid[:best[0] - 1] if len(names) <= 2 and sum(bool(str(cell).strip()) for cell in header_row[1:]) >= 2 and not is_period(str(row[0]).strip()) and len({str(cell).strip() for cell in row[1:] if str(cell).strip()}) > len(names)), header_row)
    if sum(bool(str(cell).strip()) for cell in header_row) < 2 or is_period(str(header_row[0]).strip()):
        headers = ["period"] + ["value" if i == 1 else f"value{i}" for i in range(1, width)]
    else:
        headers = list(header_row) + [""] * (width - len(header_row))
    records = [row[:width] + [""] * (width - len(row)) for row in body]
elif not grid:
    raise ValueError("CSV 응답이 비어 있습니다.")
else:
    headers, *records = grid
    width = max(map(len, grid))
    headers.extend([""] * (width - len(headers)))
while (len(headers) > 1 and not str(headers[-1]).strip()
       and all(len(row) < len(headers) or not str(row[len(headers) - 1]).strip() for row in records)):
    headers.pop()
records = [row[:len(headers)] for row in records]
'''

_GRID_HEADERS = '''if headers is not None:
    width = max([len(headers), *(len(row) for row in records)])
    headers = headers + [f"col{i + 1}" for i in range(len(headers), width)]
    seen = set()
    for index, header in enumerate(headers):
        name = header or f"col{index + 1}"
        while name in seen:
            name += "_"
        headers[index] = name
        seen.add(name)
    records = [row + [""] * (width - len(row)) for row in records]'''

_READER = '''is_html = False
paged = False
next_page = None
retry_size = None
content = response.content
headers = None
text = None
if content.startswith(b"PK\\x03\\x04"):
    import zipfile
    archive = zipfile.ZipFile(BytesIO(content))
    names = archive.namelist()
    tables = [name for name in names if name.lower().endswith((".csv", ".tsv")) and not name.endswith("/")]
    if tables and not any(name == "[Content_Types].xml" or name.startswith("xl/") for name in names):
        best_rows = -1
        best_size = -1
        for name in tables:
            raw = archive.read(name)
            # ZIP_DECODE
            rows = sum(
                4 <= len(cell) <= 20 and cell[:4].isdigit()
                for cell in (line.split(";")[0].split(",")[0].strip().strip('"') for line in sample.splitlines()))
            if rows > best_rows or rows == best_rows and len(raw) > best_size:
                best_rows = rows
                best_size = len(raw)
                text = sample.strip()
if text is None and (content.startswith(b"PK\\x03\\x04") or content.startswith(b"\\xd0\\xcf\\x11\\xe0")):
    matches = []
    with pd.ExcelFile(BytesIO(content)) as workbook:
        for sheet in workbook.sheet_names:
            first_rows = pd.read_excel(workbook, sheet_name=sheet, header=None, nrows=30,
                                       dtype=str, keep_default_na=False)
            for number, row in enumerate(first_rows.itertuples(index=False, name=None)):
                names = {str(value).strip().casefold() for value in row if value}
                if len(names) > 1 and names & {"date", "year", "time", "날짜", "연도", "기준일", "기준월"}:
                    matches.append((sheet, number))
                    break
        if len(matches) > 1:
            raise ValueError("날짜 기준이 있는 Excel 시트가 여러 개입니다. 시트를 확인하세요.")
        if matches:
            sheet, header = matches[0]
            records = pd.read_excel(workbook, sheet_name=sheet, header=header,
                                    dtype=str, keep_default_na=False).to_dict("records")
        else:
            scored = []
            for sheet in workbook.sheet_names:
                frame = pd.read_excel(workbook, sheet_name=sheet, header=None,
                                      dtype=str, keep_default_na=False)
                if frame.empty or frame.shape[1] == 0:
                    continue
                period_rows = []
                numeric = 0
                for index, value in enumerate(frame.iloc[:, 0].tolist()):
                    token = str(value).strip()
                    period = (
                        4 <= len(token) <= 20 and all(ch.isalnum() or ch in " -/" for ch in token)
                        and token[:4].isdigit() and sum(ch.isalpha() for ch in token) <= 9
                        and (sum(ch.isdigit() for ch in token[4:]) == 0
                             or any(ch in " -/QqMm" for ch in token[4:]))
                    )
                    if not period:
                        continue
                    period_rows.append(index)
                    for cell in frame.iloc[index, 1:].tolist():
                        piece = str(cell).strip().replace(" ", "").replace(",", "").rstrip("%")
                        if piece and any(ch.isdigit() for ch in piece) and all(ch.isdigit() or ch in "+-." for ch in piece):
                            numeric += 1
                if len(period_rows) >= 3:
                    scored.append((len(period_rows), numeric, period_rows[0], frame))
            if not scored:
                records = pd.read_excel(workbook, sheet_name=workbook.sheet_names[0], header=0,
                                        dtype=str, keep_default_na=False).to_dict("records")
            else:
                scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
                _, _, start, frame = scored[0]
                labels = [str(cell).strip() for cell in frame.iloc[start - 1].tolist()] if start else []
                names = [str(cell).strip() for cell in frame.iloc[start - 2].tolist()] if start >= 2 else []
                headers = []
                seen = set()
                for index in range(frame.shape[1]):
                    label = labels[index] if index < len(labels) else ""
                    name = names[index] if index < len(names) else ""
                    unit = (not label) or (
                        len(label) <= 16 and any(ch in "$/()" for ch in label)
                        and sum(ch.isalpha() for ch in label) <= 6
                    )
                    if index == 0 and not label and not name:
                        header = "period"
                    elif name and unit and label:
                        header = name + " " + label
                    else:
                        header = label or name or f"value{index}"
                    while header in seen:
                        header += "_"
                    seen.add(header)
                    headers.append(header)
                records = []
                for row in frame.iloc[start:].itertuples(index=False, name=None):
                    record = {}
                    for index, header in enumerate(headers):
                        record[header] = "" if index >= len(row) else str(row[index]).strip()
                    records.append(record)
else:
    if text is None:
        # TEXT_DECODE
    if not text:
        raise ValueError("응답이 비어 있습니다.")
    if text.startswith("<") and re.search(r"web firewall security policies|contrary to the web firewall|웹\\s*방화벽.{0,40}차단", text, re.I | re.S):
        raise ValueError("웹 방화벽 차단 안내입니다. 기존 파일을 유지합니다.")
    if EMBED == "json":
        soup = BeautifulSoup(text, "html.parser")
        node = soup.find("script", id="__NEXT_DATA__")
        if node is None:
            node = soup.find("script", attrs={"type": "application/json"})
        raw = "" if node is None else (node.string or node.get_text() or "")
        text = raw.strip()
        if not text:
            raise ValueError("화면의 JSON을 확인하세요.")
    if text.startswith(("{", "[")):
        document = json.loads(text, parse_int=str, parse_float=str)
        # CHECK_JSON_STATUS
        if (isinstance(document, list) and len(document) == 2
                and isinstance(document[0], dict) and isinstance(document[1], list)
                and {"page", "pages"}.issubset(document[0])):
            paged = True
            number = int(document[0]["page"])
            total = int(document[0]["pages"])
            size = document[0].get("per_page")
            count = document[0].get("total")
            if str(count).isdigit():
                if expected_rows is not None and int(count) != expected_rows:
                    raise ValueError("수집 중 전체 건수가 변경됐습니다.")
                expected_rows = int(count)
            if not str(page).isdigit() or number != int(page) or not 1 <= number <= total:
                raise ValueError("요청한 페이지와 응답 페이지가 일치하지 않습니다.")
            if (number == 1 and not widened and str(size).isdigit() and str(count).isdigit()
                    and int(size) < int(count) <= 10000):
                retry_size = int(count)
            elif total > 50:
                raise ValueError("API가 여러 페이지로 응답했습니다. 전 기간으로 저장하기 전에 페이지 조건을 확인하세요.")
            else:
                if not document[1]:
                    raise ValueError("API 페이지에 데이터가 없습니다.")
                if last_page is not None and total != last_page:
                    raise ValueError("API의 전체 페이지 수가 수집 중 변경됐습니다.")
                last_page = total
                if number < total:
                    next_page = number + 1
                elif expected_rows is not None and len(collected) + len(document[1]) != expected_rows and (collected or number == 1):
                    raise ValueError("API가 보고한 전체 건수와 수집한 행 수가 다릅니다.")
            document = document[1]
        if (isinstance(document, dict) and document.get("class") == "dataset"
                and isinstance(document.get("id"), list) and isinstance(document.get("size"), list)
                and isinstance(document.get("dimension"), dict)
                and isinstance(document.get("value"), (dict, list))):
            names = [str(name) for name in document["id"]]
            size = [int(number) for number in document["size"]]
            choices = []
            for name in names:
                index = ((document["dimension"].get(name) or {}).get("category") or {}).get("index") or []
                if isinstance(index, list):
                    ordered = [str(code) for code in index]
                else:
                    ordered = [""] * len(index)
                    for code, pos in index.items():
                        ordered[int(pos)] = str(code)
                choices.append(ordered)
            cells = document["value"]
            pairs = cells.items() if isinstance(cells, dict) else enumerate(cells)
            rows = []
            for key, item in pairs:
                if item is None or not str(key).isdigit():
                    continue
                cursor = int(key)
                coords = []
                for number in reversed(size):
                    coords.append(cursor % number if number else 0)
                    cursor = cursor // number if number else 0
                coords.reverse()
                row = {}
                for name, codes, pos in zip(names, choices, coords):
                    row[name] = codes[pos] if pos < len(codes) else ""
                row["value"] = item
                rows.append(row)
            document = rows
        columns = document.get("columns") if isinstance(document, dict) else None
        rows = document.get("data") if isinstance(document, dict) else None
        if (isinstance(columns, list) and columns and all(isinstance(col, dict) for col in columns)
                and isinstance(rows, list) and rows
                and all(isinstance(row, dict) and isinstance(row.get("values"), list) for row in rows)):
            names = []
            seen = set()
            for index, col in enumerate(columns):
                name = str(col.get("text") or col.get("code") or "").strip() or f"col{index + 1}"
                while name in seen:
                    name += "_"
                seen.add(name)
                names.append(name)
            table = []
            for row in rows:
                key = row.get("key") if isinstance(row.get("key"), list) else []
                cells = key + row["values"]
                if len(cells) != len(names):
                    table = []
                    break
                table.append({name: cell for name, cell in zip(names, cells)})
            if table:
                document = table
        datasets = document.get("dataSets") if isinstance(document, dict) else None
        dimensions = (document.get("structure") or {}).get("dimensions") if isinstance(document, dict) else None
        if (isinstance(datasets, list) and isinstance(dimensions, dict)
                and any(isinstance(item, dict) and isinstance(item.get("series"), dict) for item in datasets)):
            series_dims = [dim for dim in (dimensions.get("series") or []) if isinstance(dim, dict)]
            obs_dims = [dim for dim in (dimensions.get("observation") or []) if isinstance(dim, dict)]
            names = []
            seen = set()
            for index, dim in enumerate(series_dims + obs_dims):
                name = str(dim.get("name") or dim.get("id") or f"dim{index + 1}").strip() or f"dim{index + 1}"
                while name in seen:
                    name += "_"
                seen.add(name)
                names.append(name)
            value_name = "value"
            while value_name in seen:
                value_name += "_"
            table = []
            for dataset in datasets:
                series = dataset.get("series") if isinstance(dataset, dict) else None
                if not isinstance(series, dict):
                    continue
                for key, node in series.items():
                    observations = node.get("observations") if isinstance(node, dict) else None
                    if not isinstance(observations, dict):
                        continue
                    prefix = []
                    for dim, part in zip(series_dims, str(key).split(":")):
                        values = dim.get("values") if isinstance(dim.get("values"), list) else []
                        value = values[int(part)] if str(part).isdigit() and int(part) < len(values) and isinstance(values[int(part)], dict) else {}
                        prefix.append(str(value.get("name") or value.get("id") or ""))
                    for index, item in observations.items():
                        if not str(index).isdigit():
                            continue
                        labels = list(prefix)
                        for dim, part in zip(obs_dims, str(index).split(":")):
                            values = dim.get("values") if isinstance(dim.get("values"), list) else []
                            value = values[int(part)] if str(part).isdigit() and int(part) < len(values) and isinstance(values[int(part)], dict) else {}
                            labels.append(str(value.get("name") or value.get("id") or ""))
                        if len(labels) != len(names):
                            continue
                        cell = item[0] if isinstance(item, list) and item else item
                        row = {name: label for name, label in zip(names, labels)}
                        row[value_name] = "" if cell is None else cell
                        table.append(row)
            if table:
                document = table
        if isinstance(document, dict):
            arrays = [value for value in document.values() if isinstance(value, list)
                      and value and all(isinstance(row, dict) for row in value)]
            if len(arrays) == 1:
                document = arrays[0]
            elif any(isinstance(value, (list, dict)) for value in document.values()):
                pending = [([], document)]
                found = []
                while pending:
                    path, node = pending.pop(0)
                    if isinstance(node, dict):
                        period_map = (
                            len(node) >= 3
                            and all(not isinstance(item, (dict, list)) for item in node.values())
                            and all(
                                (key := str(name)) and 4 <= len(key) <= 20 and all(ch.isalnum() or ch in " -/" for ch in key) and key[:4].isdigit()
                                and sum(ch.isalpha() for ch in key) <= 9
                                and (sum(ch.isdigit() for ch in key[4:]) == 0 or any(ch in " -/QqMm" for ch in key[4:]))
                                for name in node
                            )
                        )
                        if period_map:
                            found.append((path, node))
                        else:
                            for name, item in node.items():
                                if isinstance(item, (dict, list)):
                                    pending.append((path + [str(name)], item))
                    elif isinstance(node, list):
                        for item in node:
                            if isinstance(item, (dict, list)):
                                pending.append((path, item))
                if found:
                    width = max(len([part for part in path if part]) for path, node in found)
                    document = []
                    for path, node in found:
                        labels = [part for part in path if part]
                        for period, item in node.items():
                            row = {}
                            for index in range(width):
                                row[f"series{index + 1}"] = labels[index] if index < len(labels) else ""
                            row["period"] = str(period)
                            row["value"] = item
                            document.append(row)
            else:
                document = [document]
        if isinstance(document, list) and document and not all(isinstance(row, dict) for row in document):
            lists = [item for item in document if isinstance(item, list) and item and all(isinstance(row, dict) for row in item)]
            if lists:
                document = max(lists, key=lambda rows: (len(rows), sum(len(row) for row in rows)))
        if not isinstance(document, list) or not all(isinstance(row, dict) for row in document):
            matrices = []
            stack = [document]
            steps = 0
            while stack and steps < 4000:
                steps += 1
                node = stack.pop()
                if isinstance(node, dict):
                    stack.extend(item for item in node.values() if isinstance(item, (dict, list)))
                elif (isinstance(node, list) and len(node) >= 2 and isinstance(node[0], list) and len(node[0]) >= 2
                      and all(isinstance(row, list) and len(row) == len(node[0]) and all(not isinstance(cell, (dict, list)) for cell in row) for row in node)):
                    matrices.append(node)
                elif isinstance(node, list):
                    stack.extend(item for item in node if isinstance(item, (dict, list)))
            if not matrices:
                tables = []
                stack = [document]
                steps = 0
                while stack and steps < 4000:
                    steps += 1
                    node = stack.pop()
                    if isinstance(node, dict):
                        lists = [item for item in node.values() if isinstance(item, list) and len(item) >= 2 and all(isinstance(row, dict) for row in item)]
                        if len(node) >= 2 and len(lists) == len(node):
                            merged = []
                            for key, items in node.items():
                                for item in items:
                                    row = dict(item)
                                    if not any(str(name).casefold() in {"code", "id", "currency", "name", "series"} for name in row):
                                        row["series"] = str(key)
                                    merged.append(row)
                            tables.append(merged)
                        else:
                            stack.extend(item for item in node.values() if isinstance(item, (dict, list)))
                    elif isinstance(node, list) and node and all(isinstance(row, dict) for row in node):
                        tables.append(node)
                    elif isinstance(node, list):
                        stack.extend(item for item in node if isinstance(item, (dict, list)))
                if not tables:
                    raise ValueError("JSON의 데이터 배열을 확인하세요.")
                document = max(tables, key=lambda rows: (len(rows), sum(len(row) for row in rows)))
            else:
                matrix = matrices[0]
                for item in matrices[1:]:
                    if len(item) * len(item[0]) > len(matrix) * len(matrix[0]):
                        matrix = item
                width = len(matrix[0])
                labels = None
                stack = [document]
                steps = 0
                while stack and steps < 4000 and labels is None:
                    steps += 1
                    node = stack.pop()
                    if isinstance(node, dict):
                        stack.extend(item for item in node.values() if isinstance(item, (dict, list)))
                    elif (isinstance(node, list) and len(node) in {width, width - 1}
                          and all(isinstance(item, dict) and len(item) == 1 and isinstance(next(iter(item.values())), str) for item in node)):
                        labels = [str(next(iter(item.values()))).strip() for item in node]
                    elif isinstance(node, list) and not (node and isinstance(node[0], list)):
                        stack.extend(item for item in node if isinstance(item, (dict, list)))
                if not labels:
                    labels = ["period"] + [f"value{index}" for index in range(1, width)]
                elif len(labels) == width - 1:
                    labels = ["period", *labels]
                seen = set()
                names = []
                for index, label in enumerate(labels[:width]):
                    name = label or f"col{index + 1}"
                    while name in seen:
                        name += "_"
                    seen.add(name)
                    names.append(name)
                document = [{name: "" if cell is None else str(cell) for name, cell in zip(names, row)} for row in matrix]
        nested = {}
        for row in document:
            for key, value in row.items():
                if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
                    nested[key] = nested.get(key, 0) + len(value)
        if nested:
            key = max(nested, key=nested.get)
            measured = False
            for row in document:
                for child in row.get(key) or []:
                    if not isinstance(child, dict):
                        continue
                    for cell in child.values():
                        if isinstance(cell, (dict, list)):
                            continue
                        if re.fullmatch(r"[+-]?[0-9]+(?:[.][0-9]+)?", str(cell).strip()):
                            measured = True
                            break
            if nested[key] > len(document) or (nested[key] >= len(document) and measured):
                rows = []
                for row in document:
                    children = row.get(key)
                    if not isinstance(children, list) or not children or not all(isinstance(item, dict) for item in children):
                        rows.append(row)
                        continue
                    parent = {name: value for name, value in row.items() if name != key and not isinstance(value, (dict, list))}
                    for child in children:
                        item = dict(child)
                        for name, value in parent.items():
                            label = name
                            while label in item:
                                label += "_"
                            item[label] = value
                        rows.append(item)
                document = rows

        records = []
        for row in document:
            record = {}
            for key, value in row.items():
                while isinstance(value, dict):
                    if "value" in value:
                        value = value["value"]
                    elif set(value) == {"v"}:
                        value = value["v"]
                    else:
                        break
                while isinstance(value, list) and len(value) == 1 and not isinstance(value[0], (dict, list)):
                    value = value[0]
                if value is None:
                    text = ""
                elif isinstance(value, (dict, list)):
                    text = json.dumps(value, ensure_ascii=False)
                else:
                    text = str(value)
                record[key] = text
            records.append(record)
    elif text.lstrip().startswith("<?xml"):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(text)
        grouped = {}
        parents = {}
        pending = [root]
        index = 0
        ordered = []
        while index < len(pending):
            parent = pending[index]
            index += 1
            children = list(parent)
            for child in children:
                grouped.setdefault(child.tag, []).append(child)
                parents[id(child)] = parent
                ordered.append(child)
            pending.extend(children)
        grouped = {tag: nodes for tag, nodes in grouped.items() if len(nodes) >= 2}
        if not grouped:
            raise ValueError("XML에서 반복되는 항목을 찾지 못했습니다.")
        number = lambda token: (body := str(token or "").strip().replace(" ", "").replace(",", "")) != "" and (body := body[1:] if body[:1] in "+-" else body) != "" and any(ch.isdigit() for ch in body) and all(ch.isdigit() or ch == "." for ch in body)
        score = {}
        for node in reversed(ordered):
            children = list(node)
            total = sum(number(value) for value in node.attrib.values())
            if children:
                total += sum(score[id(child)] for child in children)
            elif number(node.text):
                total += 1
            score[id(node)] = total
        best = None
        best_rank = None
        for nodes in grouped.values():
            fields = set()
            for node in nodes:
                fields.update(child.tag for child in list(node))
            rank = (sum(score[id(node)] for node in nodes), len(fields), len(nodes))
            if best_rank is None or rank > best_rank:
                best, best_rank = nodes, rank
        nodes = best
        leaves = [node for node in nodes if not list(node)]
        nested_other = any(
            child.tag != node.tag for node in nodes for child in list(node))
        if len(leaves) >= 2 and (len(leaves) == len(nodes) or not nested_other):
            nodes = leaves
        else:
            while len(nodes) >= 2 and all(list(node) for node in nodes):
                found = [parents.get(id(node)) for node in nodes]
                if any(parent is None for parent in found) or len({id(parent) for parent in found}) < 2:
                    break
                owners = {id(parent): parent for parent in found}
                if any(sum(child.tag == nodes[0].tag for child in parent) < 2 for parent in owners.values()):
                    break
                nodes = list(owners.values())
        counts = {}
        for node in nodes:
            seen_tags = {}
            for child in list(node):
                seen_tags[child.tag] = seen_tags.get(child.tag, 0) + 1
            for tag, count in seen_tags.items():
                counts[tag] = max(counts.get(tag, 0), count)
        if counts and max(counts.values()) >= 2:
            tag = max(counts, key=counts.get)
            sample = next(child for node in nodes for child in list(node) if child.tag == tag)
            local = tag.rsplit("}", 1)[-1]
            paired = local in {"Obs", "Observation"} or "OBS_VALUE" in sample.attrib or "TIME_PERIOD" in sample.attrib
            if max(counts.values()) >= 3 or paired:
                exploded = [child for node in nodes for child in list(node) if child.tag == tag]
                if len(exploded) >= 2:
                    nodes = exploded
        # 날짜 목록 안에 금리 묶음이 반복되면 그 묶음을 한 행으로 펼친다.
        nested = {}
        for node in nodes:
            local = {}
            for child in node.iter():
                if child is node or not list(child):
                    continue
                local[child.tag] = local.get(child.tag, 0) + 1
            for tag, count in local.items():
                nested[tag] = max(nested.get(tag, 0), count)
        choices = []
        for tag, count in nested.items():
            if count < 3:
                continue
            sample = next(child for node in nodes for child in node.iter() if child is not node and child.tag == tag and list(child))
            leaves = sum(1 for item in list(sample) if not list(item) and number(item.text))
            choices.append((leaves, count, tag))
        if choices:
            tag = max(choices)[2]
            exploded = [child for node in nodes for child in node.iter() if child is not node and child.tag == tag]
            if len(exploded) >= 2 and max(choices)[0] > 0:
                nodes = exploded
        fields = []
        seen = set()
        rows = []
        for node in nodes:
            pairs = [(key, value) for key, value in node.attrib.items()]
            for item in node.iter():
                if item is node:
                    continue
                if not list(item):
                    pairs.append((item.tag, (item.text or "").strip()))
                for key, value in item.attrib.items():
                    pairs.append((key, value))
            record = {}
            used = set()
            for tag, value in pairs:
                name = tag.rsplit("}", 1)[-1]
                if name in used:
                    index = 2
                    while f"{name}_{index}" in used:
                        index += 1
                    name = f"{name}_{index}"
                used.add(name)
                record[name] = value
            child = node
            cursor = parents.get(id(node))
            while cursor is not None:
                for key, value in cursor.attrib.items():
                    if not value or key.startswith("{http://www.w3.org/2001/XMLSchema-instance}") or key.startswith("{http://purl.org/dc/"):
                        continue
                    name = key.rsplit("}", 1)[-1]
                    if name in {"schemaLocation", "xsi"}:
                        continue
                    if name in record:
                        if record[name] == value:
                            continue
                        index = 2
                        while f"{name}_{index}" in record:
                            index += 1
                        name = f"{name}_{index}"
                    record[name] = value
                limited = []
                if len(cursor) <= 40:
                    for item in cursor:
                        if item is child or list(item):
                            continue
                        limited.append(item)
                for item in limited:
                    text = (item.text or "").strip()
                    name = item.tag.rsplit("}", 1)[-1]
                    if text and not record.get(name):
                        record[name] = text
                child = cursor
                cursor = parents.get(id(cursor))
            for name in record:
                if name not in seen:
                    seen.add(name)
                    fields.append(name)
            rows.append(record)
        records = []
        for record in rows:
            records.append({name: record.get(name, "") for name in fields})
    elif not text.startswith("<"):
    # CSV_GRID
    else:
        is_html = True
        soup = BeautifulSoup(text, "html.parser")
        picked = [tag for tag in soup.select(SELECTOR) if tag.name == "table"] if SELECTOR else []
        best = []
        best_score = (-1, -1)
        tables = soup.find_all("table")
        if SELECTOR and len(picked) != 1:
            raise ValueError("선택한 표를 정확히 하나 찾지 못했습니다. 화면에서 표를 다시 선택하세요.")
        for table in picked or tables:
    # TABLE_GRID
            score = 0
            for row in rows[1:]:
                for cell in row:
                    token = str(cell).strip().replace(" ", "").replace(",", "")
                    if token.endswith("%"):
                        token = token[:-1]
                    if re.fullmatch(r"[+-]?\\d+(?:\\.\\d+)?", token or ""):
                        score += 1
            rank = (score, len(rows))
            if rank > best_score:
                best = rows
                best_score = rank
        if len(best) < 2:
            raise ValueError("저장할 표가 없습니다.")
        headers, *records = best
    # GRID_HEADERS'''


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
        label = " ".join(str(action.get("text") or "").split())[:60]
        if label and not contains_secret(label):
            label = label.replace("#", "＃")
            lines.append(f"# {label} {'클릭 코드' if call == 'click_element' else '옵션 선택 코드'}")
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
