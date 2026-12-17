"""Data-only extraction from submitted markup. No page loads or JavaScript."""

import json
import re

REQUEST = re.compile(
    r"파싱|추출|뽑아|가져와|보여줘|정리해|json|리스트|목록|배열|딕셔너리|\blist\b|"
    r"(?:링크|이미지|텍스트|속성|href|src|값)만|(?:css|선택자|selector)\s*[:：]",
    re.IGNORECASE,
)
CODE = re.compile(
    r"크롤|수집|코드\s*(?:를\s*)?(?:작성|생성|만들|짜|수정|제시)|파싱\s*코드|추출\s*코드|"
    r"파이썬\s*(?:코드|으로)|python\s*(?:code|으로)|스크립트|셀리늄|셀레늄|셀레니움|"
    r"selenium|beautifulsoup|requests|수정|변경|교체|설명|방법|함수\s*(?:작성|만들)",
    re.IGNORECASE,
)
CSS = re.compile(
    r"(?:css(?:\s*선택자)?|선택자|selector)\s*[:：]\s*(?:`([^`]+)`|([^\n;]+))",
    re.IGNORECASE,
)
ATTR = re.compile(r"(?:속성|attr)\s*[:：]\s*([\w:-]+)", re.IGNORECASE)


def _table(table):
    rows = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not (
            None if table.name == "[document]" else table
        ):
            continue
        cells = tr.find_all(["th", "td"], recursive=False)
        if cells:
            rows.append([cell.get_text(" ", strip=True) for cell in cells])
    return rows


def _result(label, values, task):
    as_list = re.search(r"리스트|\blist\b", task, re.IGNORECASE) and not re.search(
        "json", task, re.IGNORECASE
    )
    return {
        "text": f"로컬 HTML 파싱 · {label} {len(values)}개 · 원본 순서 유지",
        "example": repr(values)
        if as_list
        else json.dumps(values, ensure_ascii=False, indent=2),
        "language": "python" if as_list else "json",
    }


def extract(task, markup, option_result):
    """Return None when a request belongs to the code editor."""
    task = task.replace("```html", "").replace("```", "").strip()
    if CODE.search(task) or (task and not REQUEST.search(task)):
        return None
    from bs4 import BeautifulSoup
    from soupsieve import SelectorSyntaxError

    css = CSS.search(task)
    attr = ATTR.search(task)
    # Selectors are data. Don't infer an output field from e.g. a[href].
    intent = CSS.sub("", task)
    field = attr[1].lower() if attr else None
    if not field:
        match = re.search(
            r"\b(data-[\w-]+|href|src|alt|title|value|id|class|name)(?![a-z0-9_-])",
            intent,
            re.IGNORECASE,
        )
        field = match[1].lower() if match else None
    text_only = re.search(r"텍스트|문구|글자|본문|\btext\b", intent, re.IGNORECASE)
    table = re.search(r"테이블|표(?!시)|\btable\b", intent, re.IGNORECASE)
    links = re.search(r"링크|주소|\burl\b", intent, re.IGNORECASE)
    images = re.search(r"이미지|사진|\bimg\b", intent, re.IGNORECASE)
    options = re.search(r"<option\b", markup, re.IGNORECASE)
    if (
        options
        and not css
        and not table
        and not links
        and not images
        and field in (None, "value")
        and "속성" not in intent
        and (
            re.search("옵션|option|select|value|값만|표시명", task, re.IGNORECASE)
            or not re.search(r"<(?:tr|li|a|img|input)\b", markup, re.IGNORECASE)
        )
    ):
        if not re.search("리스트|목록|배열|json|딕셔너리|list", task, re.IGNORECASE):
            task += " JSON"
        return option_result(markup, task)

    if len(markup) > 2_000_000:
        raise ValueError("HTML이 너무 큽니다. 필요한 영역만 선택해 주세요.")
    soup = BeautifulSoup(markup, "html.parser")
    for node in soup.find_all(["script", "style", "noscript", "template"]):
        node.decompose()
    for node in soup.find_all("input"):
        if str(node.get("type", "")).lower() in {"password", "hidden"}:
            node.decompose()
    if css:
        selector = (css[1] or css[2]).strip()
        try:
            nodes = soup.select(selector)
        except (SelectorSyntaxError, NotImplementedError, RecursionError) as exc:
            raise ValueError(
                "CSS 선택자를 확인하세요. 예시 CSS: .item a (다음 줄에 출력 형식 입력)"
            ) from exc
    elif field:
        nodes = soup.find_all(attrs={field: True})
    elif "속성" in intent:
        nodes = soup.find_all(True)
    elif images:
        nodes = soup.find_all("img")
    elif links:
        nodes = soup.find_all("a", href=True)
        if re.search(r"(?:링크|주소|url)만", intent, re.IGNORECASE):
            field = "href"
    elif table or (not text_only and soup.find("tr")):
        tables = soup.find_all("table")
        if not tables and soup.find("tr"):
            tables = [soup]
        rows = [_table(t) for t in tables]
        return _result(
            "표" if len(rows) != 1 else "행", rows[0] if len(rows) == 1 else rows, task
        )
    elif text_only:
        return _result("텍스트", list(soup.stripped_strings), task)
    elif soup.find("li"):
        nodes = soup.find_all("li")
    else:
        nodes = soup.find_all(["a", "img", "input"])
        if not nodes:
            return _result("텍스트", list(soup.stripped_strings), task)

    values = []
    for node in nodes:
        if field:
            value = node.get(field)
            if value is not None:
                values.append(" ".join(value) if isinstance(value, list) else value)
        elif text_only:
            values.append(node.get_text(" ", strip=True))
        elif "속성" in intent:
            values.append(dict(node.attrs))
        elif node.name == "a":
            values.append(
                {"href": node.get("href", ""), "text": node.get_text(" ", strip=True)}
            )
        elif node.name == "img":
            values.append({"src": node.get("src", ""), "alt": node.get("alt", "")})
        elif node.name == "input":
            values.append(
                {"name": node.get("name", ""), "value": node.get("value", "")}
            )
        else:
            values.append(node.get_text(" ", strip=True))
    return _result(field or "요소", values, task)
