"""Static comparisons only. Never import or execute the editor buffer."""

import ast
import io
import re
import tokenize
from collections import Counter
from textwrap import dedent


def _leaf(node):
    return getattr(node, "attr", getattr(node, "id", ""))


def _shape(tree):
    csv, dates, columns, variables = [], [], [], set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            name = _leaf(n.func)
            if name in ("read_csv", "to_csv"):
                csv.append(
                    (
                        name,
                        tuple(ast.dump(x) for x in n.args),
                        tuple(sorted(ast.dump(x) for x in n.keywords)),
                    )
                )
            elif name == "day":
                dates.append(ast.dump(n))
            elif name == "rename":
                columns.extend(ast.dump(k) for k in n.keywords if k.arg == "columns")
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Attribute) and t.attr == "columns" for t in n.targets
        ):
            columns.append(ast.dump(n.value))
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            variables.add(n.id)
    return sorted(csv), sorted(dates), sorted(columns), variables


def _comments(code):
    return Counter(
        t.string
        for t in tokenize.generate_tokens(io.StringIO(code).readline)
        if t.type == tokenize.COMMENT
    )


def review(before, after, source, merged):
    csv, dates, columns, names = _shape(before)
    new_csv, new_dates, new_columns, new_names = _shape(after)
    if csv and csv != new_csv:
        yield "CSV 호출 경로·인코딩·구분자·열 또는 옵션 변경 확인"
    if columns and columns != new_columns:
        yield "컬럼명 지정 또는 변경 규칙 확인"
    if dates and dates != new_dates:
        yield "기존 day() 호출 변경 확인"
    if names - new_names and new_names - names:
        yield "기존 변수명 변경 가능성 확인"
    if "sample_value_" in merged and "sample_value_" not in source:
        yield "학습용 대체값이 남아 있습니다"
    if "#" in source and _comments(source) - _comments(merged):
        yield "기존 주석 변경 또는 삭제 확인"
    if any(x.startswith("\t") for x in merged.splitlines()) and not any(
        x.startswith("\t") for x in source.splitlines()
    ):
        yield "기존 공백 들여쓰기에 탭 추가 확인"


def local_date(source):
    if "day" not in source:
        return ""
    try:
        tree = ast.parse(dedent(source))
    except (SyntaxError, ValueError, RecursionError):
        return ""
    for n in ast.walk(tree):
        if (
            isinstance(n, ast.Call)
            and _leaf(n.func) == "day"
            and not n.args
            and not n.keywords
            and (
                isinstance(n.func, ast.Name)
                or isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name)
            )
        ):
            return ast.unparse(n)
    return ""


def local_csv(question, source):
    return bool(
        re.search("csv|인코딩|구분자|컬럼|열 이름", question, re.IGNORECASE)
        and re.search(r"\b(?:read_csv|to_csv)\s*\(", source)
    )


def formatting(source):
    """Infer only short, non-sensitive layout rules from the current file."""
    steps = Counter()
    quotes = Counter()
    levels = [""]
    try:
        for t in tokenize.generate_tokens(io.StringIO(source[:65536]).readline):
            if t.type == tokenize.INDENT:
                steps[t.string.removeprefix(levels[-1])] += 1
                levels.append(t.string)
            elif t.type == tokenize.DEDENT and len(levels) > 1:
                levels.pop()
            elif t.type == tokenize.STRING and t.string.startswith(("'", '"')):
                quotes[t.string[0]] += 1
    except (IndentationError, tokenize.TokenError, SyntaxError):
        return ""
    hints = []
    if len(steps) == 1:
        step = next(iter(steps))
        if step == "\t":
            hints.append("탭")
        elif step in ("  ", "    ", "        "):
            hints.append(f"공백 {len(step)}칸")
    if len(quotes) == 1 and quotes.total() >= 2:
        hints.append("작은따옴표" if "'" in quotes else "큰따옴표")
    return "·".join(hints)
