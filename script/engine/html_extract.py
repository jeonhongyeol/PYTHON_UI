"""Data-only extraction from submitted markup. No page loads or JavaScript."""

import inspect
import json
import re
from textwrap import indent

REQUEST = re.compile(
    r"파싱|추출|파이썬\s*코드|python\s*code|뽑아|가져와|보여줘|정리해|json|리스트|목록|배열|딕셔너리|\blist\b|"
    r"(?:링크|이미지|텍스트|속성|href|src|값)만|(?:css|선택자|selector)\s*[:：]",
    re.IGNORECASE,
)
OTHER_TASK = re.compile(
    r"크롤|수집|셀리늄|셀레늄|셀레니움|selenium|requests|수정|변경|교체|설명|방법|저장|엑셀|pandas|csv|\bAPI\b",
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


def python_file(body, *, helpers=(), options=False, as_list=False):
    """Build standalone source from trusted functions and literal selector values."""
    imports = "import json\nimport sys\nfrom pathlib import Path\n"
    if options:
        imports += "from html.parser import HTMLParser\n"

    extra = "".join("\n\n" + inspect.getsource(fn) for fn in helpers)
    display = (
        "print(result)"
        if as_list
        else "print(json.dumps(result, ensure_ascii=False, indent=2))"
    )
    code = imports + extra + "\n\ndef extract(html):\n" + indent(body.strip(), "    ")
    code += f"""


if __name__ == "__main__":
    # 실행 예시  python extract_html.py page.html
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("input.html")
    raw = path.read_bytes()
    try:
        html = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        html = raw.decode("cp949")
    result = extract(html)
    {display}
"""
    return {"extract_html.py": code}


def _clean(html):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(["script", "style", "noscript", "template"]):
        node.decompose()
    for node in soup.find_all("input"):
        if str(node.get("type", "")).lower() in {"password", "hidden"}:
            node.decompose()
    return soup


def _tables(soup):
    tables = soup.find_all("table")
    if not tables and soup.find("tr"):
        tables = [soup]
    rows = [_table(t) for t in tables]
    return rows[0] if len(rows) == 1 else rows


def _attribute(nodes, field):
    values = []
    for node in nodes:
        value = node.get(field)
        if value is not None:
            values.append(" ".join(value) if isinstance(value, list) else value)
    return values


def _elements(nodes):
    values = []
    for node in nodes:
        if node.name == "a":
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
    return values


def _result(label, values, task, body, *helpers):
    as_list = re.search(r"리스트|\blist\b", task, re.IGNORECASE) and not re.search(
        "json", task, re.IGNORECASE
    )
    return {
        "files": python_file(
            "soup = _clean(html)\n" + body, helpers=(_clean, *helpers), as_list=as_list
        ),
        "text": f"로컬 HTML 파싱 · {label} {len(values)}개 · 원본 순서 유지",
        "example": repr(values)
        if as_list
        else json.dumps(values, ensure_ascii=False, indent=2),
        "language": "python" if as_list else "json",
    }


def extract(task, markup, option_result):
    """Return None when a request belongs to the code editor."""
    task = task.replace("```html", "").replace("```", "").strip()
    if OTHER_TASK.search(task) or (task and not REQUEST.search(task)):
        return None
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
    soup = _clean(markup)
    if css:
        selector = (css[1] or css[2]).strip()
        try:
            nodes = soup.select(selector)
            selection = f"soup.select({selector!r})"
        except (SelectorSyntaxError, NotImplementedError, RecursionError) as exc:
            raise ValueError(
                "CSS 선택자를 확인하세요. 예시 CSS: .item a (다음 줄에 출력 형식 입력)"
            ) from exc
    elif field:
        nodes = soup.find_all(attrs={field: True})
        selection = f"soup.find_all(attrs={{{field!r}: True}})"
    elif "속성" in intent:
        nodes = soup.find_all(True)
        selection = "soup.find_all(True)"
    elif images:
        nodes = soup.find_all("img")
        selection = 'soup.find_all("img")'
    elif links:
        nodes = soup.find_all("a", href=True)
        selection = 'soup.find_all("a", href=True)'
        if re.search(r"(?:링크|주소|url)만", intent, re.IGNORECASE):
            field = "href"
    elif table or (not text_only and soup.find("tr")):
        rows = _tables(soup)
        return _result(
            "표" if len(soup.find_all("table", limit=2)) > 1 else "행",
            rows,
            task,
            "return _tables(soup)",
            _table,
            _tables,
        )
    elif text_only:
        return _result(
            "텍스트",
            list(soup.stripped_strings),
            task,
            "return list(soup.stripped_strings)",
        )
    elif soup.find("li"):
        nodes = soup.find_all("li")
        selection = 'soup.find_all("li")'
    else:
        nodes = soup.find_all(["a", "img", "input"])
        selection = 'soup.find_all(["a", "img", "input"])'
        if not nodes:
            return _result(
                "텍스트",
                list(soup.stripped_strings),
                task,
                "return list(soup.stripped_strings)",
            )

    body = "nodes = " + selection + "\n"
    if field:
        return _result(
            field,
            _attribute(nodes, field),
            task,
            body + f"return _attribute(nodes, {field!r})",
            _attribute,
        )
    if text_only:
        return _result(
            "텍스트",
            [node.get_text(" ", strip=True) for node in nodes],
            task,
            body + 'return [node.get_text(" ", strip=True) for node in nodes]',
        )
    if "속성" in intent:
        return _result(
            "속성",
            [dict(node.attrs) for node in nodes],
            task,
            body + "return [dict(node.attrs) for node in nodes]",
        )
    return _result(
        "요소", _elements(nodes), task, body + "return _elements(nodes)", _elements
    )
