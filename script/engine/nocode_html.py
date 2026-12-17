"""Offline HTML-to-CSV builder. Never fetch URLs or execute submitted markup."""
import csv
import io
import re

from bs4 import BeautifulSoup
from soupsieve import escape

MAX_HTML = 2_000_000
MAX_CELLS = 200_000

def parse(html, selector="", mode="auto", fields=None):
    if not isinstance(html, str) or len(html.encode("utf8")) > MAX_HTML:
        raise ValueError("HTML 표본은 2MB 이하로 입력하세요.")
    if not isinstance(selector, str) or len(selector) > 500:
        raise ValueError("CSS 선택자를 확인하세요.")
    if mode not in ("auto", "table", "option", "elements"):
        raise ValueError("추출 유형을 확인하세요.")
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["script", "style", "noscript", "template"]):
        tag.decompose()
    candidates = []
    for tag in soup.find_all(["table", "select", "ul", "ol", "div", "span"], limit=3000):
        if tag.get("id"):
            css = "#" + escape(tag["id"])
        elif tag.get("class"):
            css = tag.name + "".join("." + escape(c) for c in tag["class"])
        elif tag.name in ("table", "select", "ul", "ol"):
            css = tag.name
        else:
            continue
        if css not in candidates:
            candidates.append(css)
        if len(candidates) >= 60:
            break
    selector = selector.strip()
    if not selector:
        selector = candidates[0] if candidates else "option" if soup.find("option") else ""
        # Prefer structured tables/selects over wrapping divs.
        target = soup.find(["table", "select"])
        if target:
            selector = "#" + escape(target["id"]) if target.get("id") else target.name
    if not selector:
        raise ValueError("추출할 CSS 선택자 또는 요소를 입력하세요.")
    # Resolve a bare ID or class if the literal selector matched nothing.
    nodes = soup.select(selector)
    if not nodes and re.fullmatch(r"[\w-]+", selector):
        for prefix in ("#", "."):
            trial = prefix + escape(selector)
            nodes = soup.select(trial)
            if nodes:
                selector = trial
                break
    if not nodes:
        raise ValueError("선택자와 일치하는 요소가 없습니다.")
    if mode == "auto":
        mode = "table" if all(n.name == "table" for n in nodes) else "option" if all(n.name in ("select", "option") for n in nodes) else "elements"
    if mode == "table":
        if not all(n.name == "table" for n in nodes):
            raise ValueError("표 모드에서는 table 요소를 선택하세요.")
        rows, columns = [], None
        for table in nodes:
            current = []
            for tr in table.find_all("tr"):
                if tr.find_parent("table") is not table:
                    continue
                cells = tr.find_all(["th", "td"], recursive=False)
                if not cells:
                    continue
                if any(c.get("rowspan", "1") != "1" or c.get("colspan", "1") != "1" for c in cells):
                    raise ValueError("병합 셀(rowspan/colspan)은 현재 지원하지 않습니다.")
                values = [c.get_text(" ", strip=True) for c in cells]
                if not current and all(c.name == "th" for c in cells):
                    if columns is None:
                        columns = values
                    elif columns != values:
                        raise ValueError("선택한 표의 헤더가 서로 다릅니다.")
                    continue
                current.append(values)
            rows.extend(current)
        width = len(columns) if columns is not None else max(map(len, rows), default=0)
        if not width or any(len(row) != width for row in rows):
            raise ValueError("표의 열 개수가 일정하지 않습니다.")
        columns = columns if columns is not None else [f"column_{i+1}" for i in range(width)]
    elif mode == "option":
        options = []
        seen = set()
        for n in nodes:
            for opt in ([n] if n.name == "option" else n.find_all("option")):
                if id(opt) not in seen:
                    seen.add(id(opt))
                    options.append(opt)
        columns = ["value", "text"]
        rows = [[n.get("value", n.get_text(" ", strip=True)), n.get_text(" ", strip=True)] for n in options]
    else:
        fields = fields or [{"name":"text", "selector":"", "attribute":"text"}]
        if not isinstance(fields, list) or not 1 <= len(fields) <= 30:
            raise ValueError("추출 컬럼은 1~30개로 지정하세요.")
        for f in fields:
            if not isinstance(f, dict) or not all(isinstance(f.get(k), str) and len(f[k]) <= 500 for k in ("name","selector","attribute")) or not f["name"].strip():
                raise ValueError("컬럼 설정을 확인하세요.")
        columns = [f["name"] for f in fields]
        if len(set(columns)) != len(columns):
            raise ValueError("컬럼명이 중복됩니다.")
        rows = []
        for n in nodes:
            row = []
            for f in fields:
                child = n.select_one(f["selector"]) if f["selector"] else n
                value = "" if child is None else child.get_text(" ", strip=True) if f["attribute"] == "text" else child.get(f["attribute"], "")
                row.append(" ".join(value) if isinstance(value,list) else str(value))
            rows.append(row)
    if len(rows)*len(columns) > MAX_CELLS:
        raise ValueError("표본 추출 결과가 너무 큽니다. 선택 범위를 좁혀 주세요.")
    return {"selector":selector,"mode":mode,"columns":columns,"rows":rows,"candidates":candidates}

def build(html, selector="", mode="auto", fields=None):
    from inspect import getsource
    from textwrap import dedent
    result = parse(html, selector, mode, fields)
    # CSV cells are literal data. Protect spreadsheet formula interpretation
    # in the preview download while retaining raw rows for programmatic use.
    def safe_cell(value):
        value = str(value)
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) and not re.fullmatch(r"-?\d+(?:\.\d+)?", value) else value
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow([safe_cell(v) for v in result["columns"]])
    writer.writerows([safe_cell(v) for v in row] for row in result["rows"])
    source = ("import re\nimport csv\nfrom pathlib import Path\nfrom bs4 import BeautifulSoup\nfrom soupsieve import escape\n\n"
              + f"MAX_HTML = {MAX_HTML}\nMAX_CELLS = {MAX_CELLS}\n\n"
              + getsource(parse) + "\n\n" + dedent(getsource(safe_cell))
              + "\n\ndef collect(html):\n"
              + f"    result = parse(html, {result['selector']!r}, {result['mode']!r}, {fields!r})\n"
              + "    import pandas as pd\n    return pd.DataFrame(result['rows'], columns=result['columns'])\n\n"
              + "if __name__ == '__main__':\n"
              + "    import sys\n    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('input.html')\n"
              + "    try:\n        html = path.read_text(encoding='utf-8-sig')\n    except UnicodeDecodeError:\n        html = path.read_text(encoding='cp949')\n"
              + "    df = collect(html)\n    with open('result.csv', 'w', encoding='utf-8-sig', newline='') as out:\n"
              + "        writer = csv.writer(out, lineterminator='\\n')\n        writer.writerow([safe_cell(v) for v in df.columns])\n        writer.writerows([safe_cell(v) for v in row] for row in df.itertuples(index=False, name=None))\n    print(df)\n")
    compile(source, "parse_html.py", "exec")
    if len(stream.getvalue().encode("utf8")) > 4_000_000:
        raise ValueError("CSV 결과가 4MB를 초과합니다. 추출 범위를 좁혀 주세요.")
    result.update(code=source, csv=stream.getvalue(), count=len(result["rows"]))
    result["rows"] = result["rows"][:200]
    return result
