"""No-code workflows. Input is data, never shell commands or Python to execute."""
import inspect
import re
import shlex
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pandas as pd
from bs4 import BeautifulSoup
from app.plan import Plan, Step, render

EXAMPLE = """<table>
<tr><th>상품명</th><th>가격</th></tr>
<tr><td>연필</td><td>1000</td></tr>
<tr><td>노트</td><td>5000</td></tr>
</table>"""
PUBLIC = "https://api.github.com/repos/python/cpython"
TOOLS = {
    "table": "HTML 표 → CSV",
    "selenium": "Selenium 작업 설계",
    "api": "공개 API → Python",
}


def intent(text):
    q = re.sub(r"\s+", "", text.lower())
    if re.search("크롬|chrome|셀레니움|셀레늄|셀리늄|세리늄|셀리니움|selenium|valid|요소검증|das_common|클릭|드롭다운|스크린샷", q):
        return "selenium"
    if re.search("api|curl|copyasbash|copy\\(base\\)", q):
        return "api"
    if re.search("태이블|테이블|table|read_html|표추출|표를csv", q) or (
        "html" in q and re.search("csv|표|엑셀", q)
    ):
        return "table"


def options(tool, text):
    if tool == "table":
        match = re.search(r"(\d{1,3}|첫|두|세)\s*번\s*째", text)
        if match:
            number = match[1]
            return {"index": max(0, int(number) - 1) if number.isdigit()
                    else {"첫": 0, "두": 1, "세": 2}[number]}
    elif tool == "selenium":
        result = {}
        if match := re.search(r"(?:^|\s)([.#][a-zA-Z_][\w-]*)", text):
            result["selector"] = match[1]
        if match := re.search(r"""['"“]([^'"”]+)['"”]""", text):
            result["expected"] = match[1]
        return result
    return {}


def public_url(text):
    """Accept only a URL or the non-authenticated GET subset of cURL."""
    text = text.strip().replace("\\\r\n", "").replace("\\\n", "")
    message = "인증 정보가 없는 공개 HTTPS GET URL만 사용하세요. 쿠키·인증·본문·사용자 지정 헤더는 지원하지 않습니다."
    try:
        tokens = shlex.split(text)
        if tokens[:1] == ["curl"]:
            tokens.pop(0)
        url = None
        args = iter(tokens)
        for arg in args:
            if arg in ("-X", "--request"):
                if next(args) != "GET":
                    raise ValueError
            elif arg in ("-H", "--header"):
                name, _, _ = next(args).partition(":")
                if name.lower() not in {"accept", "accept-language", "user-agent", "priority",
                                        "sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform",
                                        "sec-fetch-dest", "sec-fetch-mode", "sec-fetch-site"}:
                    raise ValueError
            elif arg == "--compressed":
                continue
            elif arg.startswith("https://") and url is None:
                url = arg
            else:
                raise ValueError
        if not url or re.search(r"[\s\\`$]", url):
            raise ValueError
        parts = urlsplit(url)
        if not parts.hostname or parts.username is not None or parts.fragment or parts.port == 0:
            raise ValueError
        for key, _ in parse_qsl(parts.query, keep_blank_values=True):
            if key.lower() not in {"page", "limit", "offset", "per_page", "sort", "order",
                                    "q", "lang", "format", "size", "category", "id"}:
                raise ValueError
        return url
    except (ValueError, StopIteration):
        raise ValueError(message) from None


def load_html(path):
    if not path:
        return EXAMPLE
    with Path(path).open("rb") as stream:
        data = stream.read(5_000_001)
    if len(data) > 5_000_000:
        raise ValueError("5 MB 이하의 HTML을 선택하세요.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp949")


def extract(html):
    soup = BeautifulSoup(html, "html.parser")
    frames = []
    remaining = 500_000
    for table in soup.find_all("table"):
        if table.find_parent("table") or not table.find(["td", "th"]):
            continue
        rows = table.find_all("tr")
        width = 0
        for row in rows:
            count = 0
            for cell in row.find_all(["td", "th"], recursive=False):
                span = int(cell.get("colspan", 1))
                height = int(cell.get("rowspan", 1))
                remaining -= span * height
                if not 1 <= span <= 256 or not 1 <= height <= 1000 or remaining < 0:
                    raise ValueError("병합 범위가 너무 큽니다.")
                count += span
            width = max(width, count)
        if width > 256 or width * len(rows) > 500_000:
            raise ValueError("표가 너무 큽니다. 작은 표로 나눠 주세요.")
        frame = pd.read_html(StringIO(str(table)), flavor="lxml", displayed_only=False,
                             keep_default_na=False, thousands=None,
                             converters={i: str for i in range(width)})[0]
        if isinstance(frame.columns, pd.MultiIndex):
            frame.columns = [" / ".join(map(str, col)) for col in frame.columns]
        elif isinstance(frame.columns, pd.RangeIndex):
            frame.columns = [f"열 {i+1}" for i in range(len(frame.columns))]
        frames.append(frame)
    if not frames:
        raise ValueError("HTML에 정적 table 요소가 없습니다. 표가 포함된 파일을 선택하세요.")
    return frames


def export_csv(frame, path):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    output = frame.map(safe)
    output.columns = [safe(name) for name in frame.columns]
    output.to_csv(path, index=False, encoding="utf-8-sig", mode="x")


def generate(tool, path="", index=0, selector="table", expected="", url=PUBLIC):
    if tool == "api":
        return f"""import requests

url = {public_url(url)!r}
response = requests.get(url, timeout=15)
response.raise_for_status()
print(response.json())
"""
    if tool == "selenium":
        if not selector.strip():
            raise ValueError("CSS 선택자를 입력하세요.")
        return render(Plan((Step(selector=selector, value=expected),)), path, EXAMPLE)
    return f"""from pathlib import Path
from io import StringIO
import pandas as pd
from bs4 import BeautifulSoup

EXAMPLE = {EXAMPLE!r}
{inspect.getsource(load_html)}
{inspect.getsource(extract)}
{inspect.getsource(export_csv)}
frames = extract(load_html({path!r}))
export_csv(frames[{index}], 'table_{index+1}.csv')
"""
