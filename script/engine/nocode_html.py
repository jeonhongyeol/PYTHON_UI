"""Offline HTML-to-CSV builder. Never fetch URLs or execute submitted markup."""
import csv
import io
import re
from collections import Counter
from inspect import getsource
from textwrap import dedent

from bs4 import BeautifulSoup
from soupsieve import SelectorSyntaxError, escape

MAX_HTML = 2_000_000
MAX_CELLS = 200_000
ATTR = re.compile(r"^(?:text|[A-Za-z_:][\w:.-]{0,40})$")
NAME = re.compile(r"[^\W\d]\w{0,40}\Z")
DATA_NAME = re.compile(r"data-[a-z0-9_-]{1,40}\Z", re.I)
DATA_SECRET = re.compile(r"token|key|password|secret|cookie|auth", re.I)


def read_soup(html):
    """Parse the document the caller passes, without a size cap."""
    if not isinstance(html, str):
        raise ValueError("HTML 원문을 입력하세요.")
    # Keep lxml's normal body/selectors even when the user appends a fragment
    # after a copied complete page. Some libxml2 versions otherwise drop it.
    boundary = re.search(r"(?:</body\s*>\s*)?</html\s*>\s*(?=<)", html, re.I)
    if boundary:
        html = html[:boundary.start()] + "\n" + html[boundary.end():] + "\n" + boundary.group().strip()
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


def load_soup(html):
    if not isinstance(html, str):
        raise ValueError("HTML 원문을 입력하세요.")
    if len(html.encode("utf-8")) > MAX_HTML:
        raise ValueError("HTML 표본은 2MB 이하로 입력하세요.")
    return read_soup(html)


def split_headers(parsed):
    """Use the last leading header row. Do not keep later header rows as data."""
    notes = []
    header_rows, body_rows = [], []
    seen_data = False
    skipped_header = False
    for is_header, values in parsed:
        if is_header and not seen_data:
            header_rows.append(values)
        elif is_header:
            skipped_header = True
        else:
            seen_data = True
            body_rows.append(values)
    if len(header_rows) > 1:
        notes.append("머리글이 여러 줄이라 마지막 머리글을 열 이름으로 사용했습니다.")
    if skipped_header:
        notes.append("데이터 사이의 머리글 행은 빼 두었습니다.")
    return (header_rows[-1] if header_rows else None), body_rows, notes


def cell_text(node, skipped=None):
    """Visible text in this node. A nested table is not part of the cell."""
    parts = []
    for child in getattr(node, "children", []):
        name = getattr(child, "name", None)
        if name == "table":
            if skipped is not None:
                skipped.append(True)
            continue
        if name:
            parts.append(cell_text(child, skipped))
        else:
            text = str(child).strip()
            if text:
                parts.append(text)
    return " ".join(parts).strip()


def grid(table):
    """Expand rowspan and colspan. Only direct rows of this table are read."""
    pending = {}
    parsed = []
    expanded = False
    blank = False
    nested = False
    row_index = 0
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:
            continue
        cells = tr.find_all(["th", "td"], recursive=False)
        values = []
        col = 0
        header = bool(cells) and all(cell.name == "th" for cell in cells)
        index = 0
        while index < len(cells) or (row_index, col) in pending:
            while (row_index, col) in pending:
                values.append(pending.pop((row_index, col)))
                col += 1
            if index >= len(cells):
                break
            cell = cells[index]
            index += 1
            try:
                rowspan = int(cell.get("rowspan") or 1)
                colspan = int(cell.get("colspan") or 1)
            except (TypeError, ValueError):
                rowspan, colspan = 1, 1
            rowspan = min(max(rowspan, 1), 30)
            colspan = min(max(colspan, 1), 30)
            if rowspan > 1 or colspan > 1:
                expanded = True
            skipped = []
            text = cell_text(cell, skipped)
            if skipped:
                nested = True
            if not text:
                blank = True
            for offset in range(colspan):
                values.append(text)
                for extra in range(1, rowspan):
                    pending[(row_index + extra, col + offset)] = text
            col += colspan
        if values:
            parsed.append((header, values))
        row_index += 1
    if not parsed:
        raise ValueError("표에서 행을 찾지 못했습니다.")
    width = max(len(values) for _, values in parsed)
    notes = []
    if expanded:
        notes.append("병합 셀은 같은 값으로 펼쳤습니다.")
    if any(len(values) != width for _, values in parsed):
        notes.append("열 개수가 다른 행은 빈 칸으로 맞췄습니다.")
    if blank:
        notes.append("빈 셀은 빈 칸으로 두었습니다.")
    if nested:
        notes.append("안쪽 표는 바깥 행에 섞지 않았습니다.")
    header_row, body_rows, header_notes = split_headers(parsed)
    notes.extend(header_notes)
    body = [values + [""] * (width - len(values)) for values in body_rows]
    raw = (header_row or []) + [""] * (width - len(header_row or []))
    if header_row is None:
        raw = [f"column_{i + 1}" for i in range(width)]
        notes.append("머리글이 없어 column_1 형식으로 열 이름을 붙였습니다.")
    columns, seen = [], set()
    for i, name in enumerate(raw):
        name = (name or f"column_{i + 1}").strip() or f"column_{i + 1}"
        if name in seen:
            name = f"{name}_{i + 1}"
        seen.add(name)
        columns.append(name)
    return columns, body, notes


def row_table(nodes):
    """Read a copied fragment that has tr rows but no table wrapper."""
    parsed = []
    blank = False
    nested = False
    for tr in nodes:
        cells = tr.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        header = all(cell.name == "th" for cell in cells)
        values = []
        for cell in cells:
            skipped = []
            text = cell_text(cell, skipped)
            if skipped:
                nested = True
            if not text:
                blank = True
            values.append(text)
        parsed.append((header, values))
    if not parsed:
        raise ValueError("행에서 셀을 찾지 못했습니다.")
    width = max(len(values) for _, values in parsed)
    notes = []
    if any(len(values) != width for _, values in parsed):
        notes.append("열 개수가 다른 행은 빈 칸으로 맞췄습니다.")
    if blank:
        notes.append("빈 셀은 빈 칸으로 두었습니다.")
    if nested:
        notes.append("안쪽 표는 바깥 행에 섞지 않았습니다.")
    header_row, body_rows, header_notes = split_headers(parsed)
    notes.extend(header_notes)
    body = [values + [""] * (width - len(values)) for values in body_rows]
    if header_row is None:
        notes.append("머리글이 없어 column_1 형식으로 열 이름을 붙였습니다.")
    columns = header_row if header_row is not None else [f"column_{i + 1}" for i in range(width)]
    columns = [(name or f"column_{i + 1}").strip() for i, name in enumerate(columns)]
    return columns, body, notes


def plain_table(table):
    """A learned read_html call matches tables with one header and no spans."""
    if table.find("table"):
        return False
    rows = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]
    if len(rows) < 2:
        return False
    widths = []
    for index, tr in enumerate(rows):
        cells = tr.find_all(["th", "td"], recursive=False)
        if not cells or any(cell.find(True) or cell.has_attr("rowspan") or cell.has_attr("colspan") for cell in cells):
            return False
        if index == 0:
            names = [cell.get_text(" ", strip=True) for cell in cells]
            if not all(cell.name == "th" for cell in cells) or any(not name for name in names) or len(set(names)) != len(names):
                return False
        elif any(cell.name != "td" for cell in cells):
            return False
        widths.append(len(cells))
    return len(set(widths)) == 1


def read_html_tables(nodes):
    """Read plain tables with the learned pandas.read_html options."""
    import pandas as pd
    from io import StringIO

    columns = None
    rows = []
    stopped = False
    for table in nodes:
        header = table.find("tr")
        width = len(header.find_all(["th", "td"], recursive=False)) if header else 0
        frame = pd.read_html(
            StringIO(str(table)),
            flavor="lxml",
            header=0,
            displayed_only=False,
            keep_default_na=False,
            thousands=None,
            converters={index: str for index in range(width)},
        )[0]
        current = [str(name) for name in frame.columns]
        if columns is None:
            columns = current
        elif current != columns:
            stopped = True
            break
        rows.extend([["" if value is None or str(value).strip() == "" else str(value) for value in line] for line in frame.astype(object).values.tolist()])
    return columns, rows, stopped


def uses_sections(table):
    if getattr(table, "name", None) != "table":
        return False
    head = any(tag.find_parent("table") is table for tag in table.find_all("thead"))
    body = any(tag.find_parent("table") is table for tag in table.find_all("tbody"))
    return head and body


def safe_cell(value):
    value = str(value)
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) and not re.fullmatch(r"-?\d+(?:\.\d+)?", value) else value


def css_path(tag):
    parts = []
    node = tag
    while getattr(node, "name", None) and node.name != "[document]":
        ident = node.get("id")
        if ident:
            parts.append("#" + escape(str(ident)))
            break
        if node.name == "select" and safe_name(node):
            parts.append(f'{node.name}[name="{escape(safe_name(node))}"]')
            break
        parent = getattr(node, "parent", None)
        siblings = []
        if parent is not None:
            siblings = [child for child in parent.children if getattr(child, "name", None) == node.name]
        if len(siblings) > 1 and node in siblings:
            parts.append(f"{node.name}:nth-of-type({siblings.index(node) + 1})")
        else:
            piece = node.name
            if node.get("class"):
                piece += "".join("." + escape(str(item)) for item in node.get("class")[:3])
            parts.append(piece)
        if parent is None or not getattr(parent, "name", None) or len(parts) >= 8:
            break
        node = parent
    return " > ".join(reversed(parts))


def safe_data(tag):
    found = []
    for key, value in tag.attrs.items():
        if not isinstance(key, str) or not DATA_NAME.fullmatch(key) or DATA_SECRET.search(key):
            continue
        text = value if isinstance(value, str) else " ".join(str(item) for item in value) if isinstance(value, list) else ""
        if not isinstance(text, str) or len(text) > 40 or re.search(r"[\"'<>\n]", text):
            text = ""
        found.append((key, text))
    return found


def add_candidate(soup, found, css):
    if not css or css in found or len(css) > 500:
        return
    try:
        if soup.select(css):
            found.append(css)
    except SelectorSyntaxError:
        return


def candidates_for(soup):
    found = []
    for table in soup.find_all("table"):
        add_candidate(soup, found, css_path(table))
    for select in soup.find_all("select"):
        add_candidate(soup, found, css_path(select))
    counts = Counter()
    for tag in soup.find_all(True):
        if tag.name in {"html", "body", "head", "script", "style"} or not tag.get("class"):
            continue
        css = tag.name + "".join("." + escape(str(item)) for item in tag.get("class")[:3])
        counts[css] += 1
    for css, count in counts.most_common(40):
        if count >= 2:
            add_candidate(soup, found, css)
    data_counts = Counter()
    for tag in soup.find_all(True):
        if tag.name in {"html", "body", "head", "script", "style"}:
            continue
        for key, _text in safe_data(tag):
            data_counts[(tag.name, key)] += 1
    for (name, key), count in data_counts.most_common(20):
        if count >= 2:
            add_candidate(soup, found, f"{name}[{key}]")
    for tag in soup.find_all(True):
        if tag.get("id"):
            add_candidate(soup, found, "#" + escape(str(tag["id"])))
        if len(found) >= 60:
            break
    if not found and soup.find("tr"):
        add_candidate(soup, found, "tr")
    if not found and soup.find("option"):
        add_candidate(soup, found, "option")
    if not found:
        counts = Counter(
            tag.name for tag in soup.find_all(True)
            if tag.name not in {"html", "body", "head", "script", "style"} and tag.get_text(strip=True)
        )
        for name, _count in counts.most_common(1):
            add_candidate(soup, found, name)
    return found[:60]


def score_nodes(nodes):
    if len(nodes) == 1 and nodes[0].name == "table":
        return 1000 + len(nodes[0].find_all("tr"))
    if all(node.name == "select" for node in nodes):
        options = sum(len(node.find_all("option")) for node in nodes)
        return (900 if len(nodes) == 1 else 600) + options
    if all(node.name == "option" for node in nodes):
        return 800 + len(nodes)
    if all(node.name == "tr" for node in nodes) and len(nodes) >= 2:
        return 700 + len(nodes)
    if len(nodes) >= 2:
        return 500 + min(len(nodes), 100)
    return 10


def select_nodes(soup, selector):
    try:
        nodes = soup.select(selector)
    except SelectorSyntaxError:
        raise
    if nodes or not re.fullmatch(r"[\w-]+", selector):
        return selector, nodes
    for prefix in ("#", "."):
        trial = prefix + escape(selector)
        nodes = soup.select(trial)
        if nodes:
            return trial, nodes
    return selector, []


def field_value(child, attribute):
    if child is None:
        return ""
    if attribute == "text":
        return child.get_text(" ", strip=True)
    if re.search(r"token|key|password|secret|cookie|auth", attribute, re.I):
        return ""
    value = child.get(attribute, "")
    if isinstance(value, list):
        value = " ".join(str(item) for item in value)
    value = str(value).strip()
    if attribute in {"href", "src"} and (
        re.search(r"(?i)javascript:|data:|password|token|secret|api[_-]?key|cookie|bearer", value)
        or re.search(r"://[^/\s]*:[^/\s]*@", value)
    ):
        return ""
    return value


def suggest_fields(nodes):
    counts, labels = Counter(), {}
    for node in nodes[:40]:
        seen = set()
        targets = [(node, True), *[(child, False) for child in node.find_all(True) if child is not node]]
        for child, own in targets:
            if own and child.name not in {"a", "img"}:
                continue
            if child.get("class") and not own:
                css = child.name + "".join("." + escape(str(item)) for item in child.get("class")[:2])
                label = re.sub(r"\W+", "_", str(child.get("class")[0]), flags=re.UNICODE).strip("_") or child.name
            elif own:
                css = ""
                label = "link" if child.name == "a" else "image"
            elif child.name in {"a", "img", "time"}:
                css = child.name
                label = {"a": "link", "img": "image", "time": "time"}[child.name]
            else:
                continue
            if child.name == "a" and child.has_attr("href"):
                specs = [(css, "text", "link" if label == "link" else label), (css, "href", "href" if label == "link" else f"{label}_href")]
            elif child.name == "img":
                specs = [(css, "src", "image" if label == "image" else f"{label}_src")]
            else:
                specs = [(css, "text", label)]
            for css_key, attribute, field_label in specs:
                key = (css_key, attribute)
                if key in seen:
                    continue
                seen.add(key)
                counts[key] += 1
                labels.setdefault(key, field_label)
    fields, used = [], set()
    for (css, attribute), count in counts.most_common(12):
        if count < max(1, (len(nodes) + 1) // 2):
            continue
        name = labels[(css, attribute)]
        if not NAME.fullmatch(name):
            name = "column"
        base, number = name, 2
        while name in used:
            name = f"{base}_{number}"
            number += 1
        used.add(name)
        fields.append({"name": name, "selector": css, "attribute": attribute})
    if not fields:
        fields = [{"name": "text", "selector": "", "attribute": "text"}]
    return fields


def column_fields(columns):
    return [{"name": name, "selector": "", "attribute": "text"} for name in columns]


def check_fields(fields):
    if not isinstance(fields, list) or not 1 <= len(fields) <= 30:
        raise ValueError("추출 컬럼은 1~30개로 지정하세요.")
    for field in fields:
        if not isinstance(field, dict) or not all(isinstance(field.get(key), str) and len(field[key]) <= 500 for key in ("name", "selector", "attribute")):
            raise ValueError("컬럼 설정을 확인하세요.")
        if not field["name"].strip() or not ATTR.fullmatch(field["attribute"]):
            raise ValueError("컬럼명과 속성을 확인하세요.")
        if DATA_SECRET.search(field["attribute"]):
            raise ValueError("인증 속성은 추출하지 않습니다.")
    names = [field["name"].strip() for field in fields]
    if len(set(names)) != len(names):
        raise ValueError("컬럼명이 중복됩니다.")
    return [{**field, "name": field["name"].strip()} for field in fields]


def read_nodes(nodes, mode, fields):
    notes = []
    if mode == "table":
        if not all(node.name == "table" for node in nodes):
            raise ValueError("표 모드에서는 table 요소를 선택하세요.")
        columns = None
        rows = []
        if all(plain_table(table) for table in nodes):
            columns, rows, stopped = read_html_tables(nodes)
            notes.append("학습된 pandas.read_html(flavor='lxml', header=0)로 읽었습니다.")
            if stopped:
                notes.append("헤더가 다른 표는 제외하고 첫 표만 사용했습니다.")
            if any(not cell for row in rows for cell in row):
                notes.append("빈 셀은 빈 칸으로 두었습니다.")
            seen = None
            for table in nodes:
                header = table.find("tr")
                names = tuple(cell.get_text(" ", strip=True) for cell in header.find_all(["th", "td"], recursive=False)) if header else ()
                if seen is None:
                    seen = names
                elif names != seen:
                    break
                if uses_sections(table):
                    notes.append("thead와 tbody를 한 표로 읽었습니다.")
                    break
        else:
            for table in nodes:
                current, body, extra = grid(table)
                notes.extend(extra)
                if columns is None:
                    columns = current
                elif current != columns:
                    notes.append("헤더가 다른 표는 제외하고 첫 표만 사용했습니다.")
                    break
                if uses_sections(table):
                    notes.append("thead와 tbody를 한 표로 읽었습니다.")
                rows.extend(body)
        fields = column_fields(columns)
    elif mode == "rows":
        columns, rows, notes = row_table(nodes)
        fields = column_fields(columns)
    elif mode == "option":
        options, seen = [], set()
        for node in nodes:
            found = [node] if node.name == "option" else node.find_all("option")
            for option in found:
                if id(option) not in seen:
                    seen.add(id(option))
                    options.append(option)
        columns = ["value", "text"]
        rows = [[option.get("value", option.get_text(" ", strip=True)), option.get_text(" ", strip=True)] for option in options]
        fields = column_fields(columns)
    else:
        supplied = fields is not None
        fields = check_fields(fields or suggest_fields(nodes))
        columns = [field["name"] for field in fields]
        rows = []
        missing = False
        for node in nodes:
            row = []
            for field in fields:
                try:
                    child = node.select_one(field["selector"]) if field["selector"] else node
                except SelectorSyntaxError:
                    raise ValueError("하위 CSS 선택자를 확인하세요.") from None
                if field["selector"] and child is None:
                    missing = True
                row.append(field_value(child, field["attribute"]))
            rows.append(row)
        if supplied:
            notes.append("지정한 하위 CSS 열만 남겼습니다.")
        if missing:
            notes.append("없는 하위 요소는 빈 칸입니다.")
    if not columns or len(rows) * len(columns) > MAX_CELLS:
        raise ValueError("표본 추출 결과가 없거나 너무 큽니다. 선택 범위를 좁혀 주세요.")
    return columns, rows, fields, list(dict.fromkeys(notes))


def option_selector(selector, nodes):
    if nodes and all(getattr(node, "name", None) == "select" for node in nodes) and not selector.endswith("option"):
        return f"{selector} option"
    return selector


CONTROLS = {"button", "input", "a", "select", "textarea"}
TOKEN = re.compile(r"[A-Za-z_][\w-]*\Z")


def control_locators(soup):
    """Propose id, class, name, CSS, and XPath from the pasted markup. No browser."""
    found = []
    seen = set()

    def add(by, value):
        key = (by, value)
        if not value or key in seen or len(found) >= 24 or DATA_SECRET.search(value):
            return
        seen.add(key)
        found.append({"by": by, "value": value})

    for tag in soup.find_all(list(CONTROLS)):
        ident = str(tag.get("id") or "")
        classes = [str(item) for item in (tag.get("class") or []) if TOKEN.fullmatch(str(item))]
        name = safe_name(tag)
        if TOKEN.fullmatch(ident):
            add("id", ident)
            add("css", f"{tag.name}#{escape(ident)}")
            add("xpath", f"//{tag.name}[@id='{ident}']")
        for item in classes[:2]:
            add("class", item)
            add("css", tag.name + "." + escape(item))
            add("xpath", f"//{tag.name}[contains(@class,'{item}')]")
        if name and TOKEN.fullmatch(name):
            add("name", name)
            add("css", f"{tag.name}[name={escape(name)}]")
            add("xpath", f"//{tag.name}[@name='{name}']")
    return found


def safe_name(tag):
    value = tag.get("name")
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][\w.-]{0,40}", value) or DATA_SECRET.search(value):
        return ""
    return value


def expected_rows(nodes):
    total = 0
    for node in nodes:
        if node.name == "table":
            rows = [tr for tr in node.find_all("tr") if tr.find_parent("table") is node]
            if not rows:
                continue
            header = rows[0].find_all(["th", "td"], recursive=False)
            total += len(rows) - (1 if header and all(cell.name == "th" for cell in header) else 0)
        elif node.name == "select":
            total += len(node.find_all("option"))
        elif node.name in {"ul", "ol"}:
            total += len(node.find_all("li", recursive=False))
        else:
            total += 1
    return total


def describe_candidates(soup, candidates):
    described = []
    for css in candidates:
        try:
            found = soup.select(css)
        except SelectorSyntaxError:
            continue
        if not found:
            continue
        sample = found[0].get_text(" ", strip=True)[:24]
        attrs = safe_data(found[0])
        attr = f"{attrs[0][0]}={attrs[0][1]}" if attrs and attrs[0][1] else attrs[0][0] if attrs else ""
        described.append({
            "selector": css,
            "kind": found[0].name,
            "count": len(found),
            "rows": expected_rows(found),
            "name": safe_name(found[0]),
            "sample": sample,
            "attr": attr,
        })
    return described


def parse(html, selector="", mode="auto", fields=None):
    if mode not in {"auto", "table", "option", "elements", "rows"}:
        raise ValueError("추출 유형을 확인하세요.")
    if not isinstance(selector, str) or len(selector) > 500:
        raise ValueError("CSS 선택자를 확인하세요.")
    soup = load_soup(html)
    for tag in soup.find_all(["script", "style", "noscript", "template"]):
        tag.decompose()
    candidates = candidates_for(soup)
    locators = control_locators(soup)
    for item in locators:
        if item["by"] == "css":
            add_candidate(soup, candidates, item["value"])
    notes = []
    selector = selector.strip()
    if selector:
        selector, nodes = select_nodes(soup, selector)
        if not nodes:
            raise ValueError("추출할 CSS 선택자 또는 요소를 입력하세요.")
    else:
        ranked = []
        for css in candidates:
            try:
                found = soup.select(css)
            except SelectorSyntaxError:
                continue
            if found:
                ranked.append((score_nodes(found), css, found))
        ranked.sort(key=lambda item: item[0], reverse=True)
        selector, nodes, failure = "", [], ""
        for _score, css, found in ranked:
            trial = mode
            if trial == "auto":
                if all(node.name == "table" for node in found):
                    trial = "table"
                elif all(node.name in {"select", "option"} for node in found):
                    trial = "option"
                elif all(node.name == "tr" for node in found):
                    trial = "rows"
                else:
                    trial = "elements"
            try:
                read_nodes(found, trial, fields)
            except ValueError as exc:
                failure = str(exc)
                continue
            selector, nodes = css, found
            break
        if not selector or not nodes:
            raise ValueError(failure or "추출할 CSS 선택자 또는 요소를 입력하세요.")
    if mode == "auto":
        if all(node.name == "table" for node in nodes):
            mode = "table"
        elif all(node.name in {"select", "option"} for node in nodes):
            mode = "option"
        elif all(node.name == "tr" for node in nodes):
            mode = "rows"
        else:
            mode = "elements"
    columns, rows, used, extra = read_nodes(nodes, mode, fields)
    if mode == "option":
        selector = option_selector(selector, nodes)
    notes.extend(extra)
    if not re.search(r"(?i)<(?:html|body)[\s>]", html):
        notes.insert(0, "일부 HTML 표본입니다. 생성 코드는 같은 선택자를 전체 문서에 적용합니다.")
    return {
        "selector": selector,
        "mode": mode,
        "columns": columns,
        "rows": rows,
        "candidates": candidates,
        "candidate_info": describe_candidates(soup, candidates),
        "suggestions": used,
        "fields": used,
        "notes": notes,
        "locators": locators,
        "reader": "read_html" if mode == "table" and all(plain_table(node) for node in nodes) else "grid",
    }


def table_rows(soup, selector):
    nodes = soup.select(selector)
    if not nodes:
        raise ValueError("선택자와 일치하는 요소가 없습니다.")
    columns = None
    rows = []
    for table in nodes:
        if table.name != "table":
            raise ValueError("표 모드에서는 table 요소를 선택하세요.")
        current, body, _notes = grid(table)
        if columns is None:
            columns = current
        elif current != columns:
            break
        rows.extend(body)
    return columns, rows


def combine_tables(left_columns, left_rows, right_columns, right_rows, key):
    import re

    secret = re.compile(r"api[_-]?key|password|token|secret|cookie", re.I)
    left_columns = [name for name in left_columns if not secret.search(name)]
    right_columns = [name for name in right_columns if not secret.search(name)]

    def records(cols, rows):
        found = []
        for row in rows:
            values = list(row) + [""] * max(0, len(cols) - len(row))
            found.append(dict(zip(cols, values)))
        return found

    columns = list(left_columns)
    for name in right_columns:
        if name not in columns:
            columns.append(name)
    left = records(left_columns, left_rows)
    right = records(right_columns, right_rows)
    if key:
        index = {}
        for row in right:
            value = str(row.get(key, "")).strip()
            if not value:
                continue
            if value in index:
                raise ValueError("맞출 열에 같은 값이 두 번 있습니다.")
            index[value] = row
        if not index or not any(str(row.get(key, "")).strip() for row in left):
            raise ValueError("맞출 열이 양쪽 표에 없습니다.")
        seen = set()
        merged = []
        for row in left:
            value = str(row.get(key, "")).strip()
            if value:
                if value in seen:
                    raise ValueError("맞출 열에 같은 값이 두 번 있습니다.")
                seen.add(value)
            item = dict(row)
            match = index.get(value, {})
            for name, cell in match.items():
                if name not in item or item[name] == "":
                    item[name] = cell
            merged.append(item)
        left = merged
    else:
        left = left + right
    return columns, [[str(row.get(name, "")) for name in columns] for row in left]


def option_code(selector, columns):
    cells = {
        "value": "option.get('value', option.get_text(' ', strip=True))",
        "text": "option.get_text(' ', strip=True)",
    }
    chosen = [name for name in columns if name in cells] or ["value", "text"]
    row = ", ".join(cells[name] for name in chosen)
    return (
        '"""PyNote HTML 파싱. 네트워크 접속과 AI 모델을 사용하지 않습니다."""\n'
        "import csv\nimport re\nfrom pathlib import Path\nfrom bs4 import BeautifulSoup\n\n"
        f"SELECTOR = {selector!r}\nCOLUMNS = {chosen!r}\n\n"
        + dedent(getsource(safe_cell))
        + "\ndef collect(html):\n"
        + "    soup = BeautifulSoup(html, 'html.parser')\n"
        + "    rows = []\n"
        + "    for option in soup.select(SELECTOR):\n"
        + f"        rows.append([{row}])\n"
        + "    import pandas as pd\n"
        + "    return pd.DataFrame(rows, columns=COLUMNS)\n\n"
        + "if __name__ == '__main__':\n"
        + "    import sys\n"
        + "    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('input.html')\n"
        + "    try:\n        html = path.read_text(encoding='utf-8-sig')\n"
        + "    except UnicodeDecodeError:\n        html = path.read_text(encoding='cp949')\n"
        + "    df = collect(html)\n"
        + "    with open('result.csv', 'w', encoding='utf-8-sig', newline='') as out:\n"
        + "        writer = csv.writer(out, lineterminator='\\n')\n"
        + "        writer.writerow([safe_cell(value) for value in df.columns])\n"
        + "        writer.writerows([safe_cell(value) for value in row] for row in df.itertuples(index=False, name=None))\n"
        + "    print(df)\n"
    )


def table_html_code(selector, columns):
    source = (
        '"""PyNote HTML 파싱. 네트워크 접속과 AI 모델을 사용하지 않습니다."""\n'
        "import csv\nimport re\nfrom pathlib import Path\nimport pandas as pd\nfrom bs4 import BeautifulSoup\n\n"
        f"SELECTOR = {selector!r}\nCOLUMNS = {columns!r}\n\n"
        + dedent(getsource(safe_cell))
        + "\n"
        + dedent(getsource(read_html_tables))
        + "\ndef collect(html):\n"
        + "    soup = BeautifulSoup(html, 'lxml')\n"
        + "    nodes = [node for node in soup.select(SELECTOR) if getattr(node, 'name', None) == 'table']\n"
        + "    if not nodes:\n"
        + "        raise ValueError('선택자와 일치하는 요소가 없습니다.')\n"
        + "    columns, rows, _stopped = read_html_tables(nodes)\n"
        + "    index = [columns.index(name) for name in COLUMNS]\n"
        + "    rows = [[row[i] for i in index] for row in rows]\n"
        + "    return pd.DataFrame(rows, columns=COLUMNS)\n\n"
        + "if __name__ == '__main__':\n"
        + "    import sys\n"
        + "    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('input.html')\n"
        + "    try:\n        html = path.read_text(encoding='utf-8-sig')\n"
        + "    except UnicodeDecodeError:\n        html = path.read_text(encoding='cp949')\n"
        + "    df = collect(html)\n"
        + "    with open('result.csv', 'w', encoding='utf-8-sig', newline='') as out:\n"
        + "        writer = csv.writer(out, lineterminator='\\n')\n"
        + "        writer.writerow([safe_cell(value) for value in df.columns])\n"
        + "        writer.writerows([safe_cell(value) for value in row] for row in df.itertuples(index=False, name=None))\n"
        + "    print(df)\n"
    )
    compile(source, "parse_html.py", "exec")
    return source


def render_code(selector, mode, fields, columns, join="", on="", reader="grid"):
    helpers = [dedent(getsource(read_soup)), dedent(getsource(safe_cell))]
    if mode == "table" and reader == "read_html" and not join:
        return table_html_code(selector, columns)
    if mode == "table":
        helpers.insert(1, dedent(getsource(split_headers)) + "\n" + dedent(getsource(cell_text)) + "\n" + dedent(getsource(grid)))
        body = (
            "    columns = None\n"
            "    rows = []\n"
            "    for table in nodes:\n"
            "        if table.name != 'table':\n"
            "            raise ValueError('표 모드에서는 table 요소를 선택하세요.')\n"
            "        current, body, _notes = grid(table)\n"
            "        if columns is None:\n"
            "            columns = current\n"
            "        elif current != columns:\n"
            "            break\n"
            "        rows.extend(body)\n"
            "    index = [columns.index(name) for name in COLUMNS]\n"
            "    rows = [[row[i] for i in index] for row in rows]\n"
        )
    elif mode == "rows":
        helpers.insert(1, dedent(getsource(split_headers)) + "\n" + dedent(getsource(cell_text)) + "\n" + dedent(getsource(row_table)))
        body = (
            "    columns, rows, _notes = row_table(nodes)\n"
            "    index = [columns.index(name) for name in COLUMNS]\n"
            "    rows = [[row[i] for i in index] for row in rows]\n"
        )
    elif mode == "option":
        source = option_code(selector, columns)
        compile(source, "parse_html.py", "exec")
        return source
    else:
        helpers.append(dedent(getsource(field_value)))
        body = (
            "    rows = []\n"
            "    for node in nodes:\n"
            "        row = []\n"
            "        for field in FIELDS:\n"
            "            child = node.select_one(field['selector']) if field['selector'] else node\n"
            "            row.append(field_value(child, field['attribute']))\n"
            "        rows.append(row)\n"
        )
    source = (
        '"""PyNote HTML 파싱. 네트워크 접속과 AI 모델을 사용하지 않습니다."""\n'
        "import csv\nimport re\nfrom pathlib import Path\nfrom bs4 import BeautifulSoup\n\n"
        f"SELECTOR = {selector!r}\nCOLUMNS = {columns!r}\n"
        f"FIELDS = {fields!r}\n\n"
        + "\n".join(helpers)
        + "\ndef collect(html):\n"
        + "    soup = read_soup(html)\n"
        + "    nodes = soup.select(SELECTOR)\n"
        + "    if not nodes:\n"
        + "        raise ValueError('선택자와 일치하는 요소가 없습니다.')\n"
        + body
        + "    import pandas as pd\n"
        + "    return pd.DataFrame(rows, columns=COLUMNS)\n\n"
        + "if __name__ == '__main__':\n"
        + "    import sys\n"
        + "    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('input.html')\n"
        + "    try:\n        html = path.read_text(encoding='utf-8-sig')\n"
        + "    except UnicodeDecodeError:\n        html = path.read_text(encoding='cp949')\n"
        + "    df = collect(html)\n"
        + "    with open('result.csv', 'w', encoding='utf-8-sig', newline='') as out:\n"
        + "        writer = csv.writer(out, lineterminator='\\n')\n"
        + "        writer.writerow([safe_cell(value) for value in df.columns])\n"
        + "        writer.writerows([safe_cell(value) for value in row] for row in df.itertuples(index=False, name=None))\n"
        + "    print(df)\n"
    )
    if join:
        if mode != "table":
            raise ValueError("표만 이어 붙일 수 있습니다.")
        source = (
            '"""PyNote HTML 파싱. 네트워크 접속과 AI 모델을 사용하지 않습니다."""\n'
            "import csv\nimport re\nfrom pathlib import Path\nfrom bs4 import BeautifulSoup\n\n"
            f"SELECTOR = {selector!r}\nJOIN = {join!r}\nON = {on!r}\nCOLUMNS = {columns!r}\n\n"
            + dedent(getsource(safe_cell))
            + "\n"
            + dedent(getsource(read_soup))
            + "\n"
            + dedent(getsource(split_headers))
            + "\n"
            + dedent(getsource(cell_text))
            + "\n"
            + dedent(getsource(grid))
            + "\n"
            + dedent(getsource(table_rows))
            + "\n"
            + dedent(getsource(combine_tables))
            + "\ndef collect(html):\n"
            + "    soup = read_soup(html)\n"
            + "    left_columns, left_rows = table_rows(soup, SELECTOR)\n"
            + "    right_columns, right_rows = table_rows(soup, JOIN)\n"
            + "    _columns, rows = combine_tables(left_columns, left_rows, right_columns, right_rows, ON)\n"
            + "    index = [_columns.index(name) for name in COLUMNS]\n"
            + "    rows = [[row[i] for i in index] for row in rows]\n"
            + "    import pandas as pd\n"
            + "    return pd.DataFrame(rows, columns=COLUMNS)\n\n"
            + "if __name__ == '__main__':\n"
            + "    import sys\n"
            + "    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('input.html')\n"
            + "    try:\n        html = path.read_text(encoding='utf-8-sig')\n"
            + "    except UnicodeDecodeError:\n        html = path.read_text(encoding='cp949')\n"
            + "    df = collect(html)\n"
            + "    with open('result.csv', 'w', encoding='utf-8-sig', newline='') as out:\n"
            + "        writer = csv.writer(out, lineterminator='\\n')\n"
            + "        writer.writerow([safe_cell(value) for value in df.columns])\n"
            + "        writer.writerows([safe_cell(value) for value in row] for row in df.itertuples(index=False, name=None))\n"
            + "    print(df)\n"
        )
    compile(source, "parse_html.py", "exec")
    return source


def limit_columns(result, columns):
    if columns is None:
        return result
    if not isinstance(columns, list) or not columns or any(not isinstance(name, str) for name in columns):
        raise ValueError("결과 컬럼을 한 개 이상 선택하세요.")
    missing = [name for name in columns if name not in result["columns"]]
    if missing or len(set(columns)) != len(columns):
        raise ValueError("선택한 컬럼명을 확인하세요.")
    index = [result["columns"].index(name) for name in columns]
    result["columns"] = list(columns)
    result["rows"] = [[row[i] for i in index] for row in result["rows"]]
    result["fields"] = [field for field in result["fields"] if field["name"] in set(columns)]
    return result


def build(html, selector="", mode="auto", fields=None, columns=None, join="", on=""):
    sample = html.lstrip("\ufeff \r\n\t") if isinstance(html, str) else ""
    if sample.startswith(("```", "{", "[")):
        raise ValueError("JSON 표본입니다. 작업을 JSON 파싱으로 바꾸면 CSV로 저장할 수 있습니다.")
    result = parse(html, selector, mode, fields)
    key = on.strip() if isinstance(on, str) else ""
    other_selector = ""
    if isinstance(join, str) and join.strip():
        other = parse(html, join.strip(), "auto", None)
        if result["mode"] != "table" or other["mode"] != "table":
            raise ValueError("표만 이어 붙일 수 있습니다.")
        if other["selector"] == result["selector"]:
            raise ValueError("같은 표는 이어 붙일 수 없습니다.")
        combined, rows = combine_tables(result["columns"], result["rows"], other["columns"], other["rows"], key)
        result["columns"] = combined
        result["rows"] = rows
        other_selector = other["selector"]
        result["notes"].append(
            f"{key} 값이 같은 행을 맞춥니다." if key else "두 표를 이어 붙입니다. 한쪽에만 있는 값은 빈 칸입니다."
        )
    elif key:
        raise ValueError("맞출 열을 쓰려면 이어 붙일 위치를 고르세요.")
    result = limit_columns(result, columns)
    if other_selector:
        result["suggestions"] = [{"name": name, "selector": "", "attribute": "text"} for name in result["columns"]]
        result["fields"] = list(result["suggestions"])
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow([safe_cell(value) for value in result["columns"]])
    writer.writerows([safe_cell(value) for value in row] for row in result["rows"])
    source = render_code(
        result["selector"], result["mode"], result["fields"], result["columns"], other_selector, key, result.get("reader", "grid")
    )
    if len(stream.getvalue().encode("utf-8")) > 4_000_000:
        raise ValueError("CSV 결과가 4MB를 초과합니다. 추출 범위를 좁혀 주세요.")
    result.update(code=source, csv=stream.getvalue(), count=len(result["rows"]), kind="html", join=other_selector, on=key)
    quoted = any(safe_cell(value) != str(value) for value in result["columns"]) or any(
        safe_cell(value) != str(value) for row in result["rows"] for value in row
    )
    if quoted:
        result["notes"].append("수식으로 읽힐 수 있는 글자는 CSV에만 따옴표를 붙입니다. 미리보기와 생성 데이터의 값은 바꾸지 않습니다.")
    result["notes"].append("표본은 2MB까지입니다. 생성 코드는 그 제한 없이 전체 문서를 읽습니다.")
    if result.get("locators"):
        result["notes"].append("버튼과 입력의 id, class, name, CSS, XPath 후보입니다. Chrome은 열지 않습니다.")
    if result["count"] > 200:
        result["notes"].append("미리보기는 200행까지입니다. CSV와 생성 코드는 전체 행을 유지합니다.")
    result["data_rows"] = result["rows"]
    result["rows"] = result["rows"][:200]
    return result
