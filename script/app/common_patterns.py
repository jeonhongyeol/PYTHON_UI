"""Project-local recipes. Persist only known API shapes, never source literals."""

import ast
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import PurePosixPath
from typing import NamedTuple

from engine.learning_domain import code_reference

from app import body_samples


class Recipe(NamedTuple):
    name: str
    label: str
    match: str
    args: str
    result: str
    options: str


# Each wrapper preserves the underlying return type and has no import-time work.
SPECS = {
    "requests.get": Recipe(
        "get_response",
        "GET 요청",
        r"\bget\b|api|입수|수집",
        "url",
        "response",
        "params headers timeout cookies stream",
    ),
    "requests.post": Recipe(
        "post_response",
        "POST 요청",
        r"\bpost\b",
        "url",
        "response",
        "data json headers timeout params",
    ),
    "pandas.read_csv": Recipe(
        "read_csv",
        "CSV 읽기",
        r"csv",
        "path",
        "df",
        "encoding sep header dtype usecols skiprows na_values",
    ),
    "pandas.read_html": Recipe(
        "read_tables",
        "HTML 표 읽기",
        r"read_html|html.*(?:표|테이블)|테이블.*html",
        "source",
        "tables",
        "encoding attrs header flavor skiprows",
    ),
    "pandas.read_json": Recipe(
        "read_json",
        "JSON 표 읽기",
        r"read_json|json.*(?:판다스|pandas)",
        "source",
        "df",
        "orient lines encoding dtype",
    ),
    "pandas.json_normalize": Recipe(
        "normalize_records",
        "JSON 펼치기",
        r"json_normalize|json.*(?:정규화|펼|평탄|파싱)",
        "records",
        "df",
        "record_path meta sep errors max_level",
    ),
    "pandas.concat": Recipe(
        "concat_frames",
        "표 이어붙이기",
        r"concat|이어붙|행.*합치",
        "frames",
        "df",
        "ignore_index axis sort join",
    ),
    "pandas.merge": Recipe(
        "merge_frames",
        "표 병합",
        r"merge|병합|조인",
        "left, right",
        "df",
        "on how left_on right_on validate suffixes",
    ),
    "pandas.to_datetime": Recipe(
        "parse_dates",
        "날짜 변환",
        r"to_datetime|날짜.*변환",
        "values",
        "dates",
        "format errors utc unit",
    ),
    "pandas.to_numeric": Recipe(
        "parse_numbers",
        "숫자 변환",
        r"to_numeric|숫자.*변환",
        "values",
        "numbers",
        "errors downcast",
    ),
    "pandas.date_range": Recipe(
        "date_range",
        "날짜 범위",
        r"date_range|월별.*기간|날짜.*범위",
        "start, end",
        "dates",
        "freq inclusive",
    ),
    "pandas.read_sql": Recipe(
        "read_query",
        "SQL 조회",
        r"read_sql|sql.*조회",
        "sql, connection",
        "df",
        "params index_col parse_dates",
    ),
    "json.loads": Recipe(
        "parse_json",
        "JSON 문자열 읽기",
        r"json\.loads|json.*문자열.*(?:읽|파싱)",
        "text",
        "data",
        "strict",
    ),
    "json.dumps": Recipe(
        "dump_json",
        "JSON 문자열 변환",
        r"json\.dumps|json.*문자열.*변환",
        "data",
        "text",
        "ensure_ascii indent sort_keys",
    ),
    "bs4.BeautifulSoup": Recipe(
        "parse_html",
        "HTML 파싱",
        r"beautifulsoup|html.*파싱",
        "html, parser",
        "soup",
        "from_encoding",
    ),
    "frame.to_csv": Recipe(
        "save_csv",
        "CSV 저장",
        r"to_csv|csv.*(?:저장|쓰기|출력)|(?:저장|쓰기).*csv",
        "df, path",
        "result",
        "index encoding sep header mode columns",
    ),
    "frame.drop_duplicates": Recipe(
        "deduplicate",
        "중복 제거",
        r"drop_duplicates|중복.*제거",
        "df",
        "result",
        "subset keep ignore_index",
    ),
    "frame.rename": Recipe(
        "rename_columns",
        "열 이름 변경",
        r"rename|(?:열|컬럼).*이름.*변경",
        "df",
        "result",
        "columns errors",
    ),
    "frame.sort_values": Recipe(
        "sort_rows",
        "행 정렬",
        r"sort_values|정렬",
        "df, by",
        "result",
        "ascending na_position ignore_index",
    ),
    "frame.fillna": Recipe(
        "fill_missing",
        "결측치 채우기",
        r"fillna|결측.*채우",
        "df, value",
        "result",
        "limit",
    ),
}
BY_NAME = {spec.name: key for key, spec in SPECS.items()}


def scope(path):
    parts = PurePosixPath(path.replace("\\", "/")).parts
    valid = bool(parts and parts[0].casefold() == "valid")
    index = int(valid)
    if not code_reference(path) or len(parts) <= index + 1:
        return "", ""
    return ("VALID" if valid else "PY"), parts[index].casefold()


# Only retain method names and arities. Arguments become parameters; literals
# (including separators, codes, credentials and URLs) never enter the recipe DB.
TEXT_METHODS = {
    "strip": (0, 1),
    "lstrip": (0, 1),
    "rstrip": (0, 1),
    "lower": (0,),
    "upper": (0,),
    "casefold": (0,),
    "replace": (2, 3),
    "removeprefix": (1,),
    "removesuffix": (1,),
    "zfill": (1,),
}


def text_chain(node):
    steps = []
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        method = node.func.attr
        if (
            len(node.args) not in TEXT_METHODS.get(method, ())
            or node.keywords
            or len(steps) >= 4
        ):
            return None
        if not all(isinstance(x, (ast.Name, ast.Constant)) for x in node.args):
            return None
        steps.append(method + str(len(node.args)))
        node = node.func.value
    if len(steps) >= 2 and isinstance(node, ast.Name):
        return "text." + ".".join(reversed(steps))
    return None


def recipe_for(key):
    if key in SPECS:
        return SPECS[key]
    if not key.startswith("text."):
        return None
    steps = key.split(".")[1:]
    if not 2 <= len(steps) <= 4:
        return None
    args = ["text"]
    for i, step in enumerate(steps, 1):
        if (
            not step
            or step[-1] not in "0123"
            or int(step[-1]) not in TEXT_METHODS.get(step[:-1], ())
        ):
            return None
        names = {
            "replace": ["old", "new", "count"],
            "zfill": ["width"],
            "removeprefix": ["prefix"],
            "removesuffix": ["suffix"],
        }.get(step[:-1], ["chars"])
        for name in names[: int(step[-1])]:
            args.append(name if name not in args else name + str(i))
    # Only optional arities need a suffix to keep function names unambiguous.
    names = [
        step[:-1] if int(step[-1]) == TEXT_METHODS[step[:-1]][0] else step
        for step in steps
    ]
    return Recipe(
        "clean_" + "_".join(names),
        "문자열 정리 · " + " → ".join(x[:-1] for x in steps),
        r"(?:문자열|텍스트).*(?:정리|정제|정규화)|" + re.escape(steps[-1][:-1]),
        ", ".join(args),
        "result",
        "",
    )


def render_text(key, spec):
    expr = "text"
    args = iter(spec.args.split(", ")[1:])
    for step in key.split(".")[1:]:
        expr += (
            "."
            + step[:-1]
            + "("
            + ", ".join(next(args) for _ in range(int(step[-1])))
            + ")"
        )
    return (
        f"def {spec.name}({spec.args}):\n    return {expr}",
        f"from pynote_common import {spec.name}\nresult = {spec.name}({spec.args})",
        f"result = {expr}",
    )


def collect(program):
    result = {}
    nested = {
        id(n.func.value)
        for n, _ in program.calls
        if isinstance(n.func, ast.Attribute)
        and n.func.attr in TEXT_METHODS
        and isinstance(n.func.value, ast.Call)
    }
    for node, name in program.calls:
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in TEXT_METHODS
            and id(node) not in nested
        ):
            chain = text_chain(node)
            if chain:
                result.setdefault(chain, (node.lineno, []))
        key = name
        if name.startswith("pynote_common."):
            func = name.split(".")[-1]
            key = BY_NAME.get(func)
            if func.startswith("clean_"):
                steps = func[6:].split("_")
                chain = "text." + ".".join(
                    step + str(TEXT_METHODS[step][0]) if step in TEXT_METHODS else step
                    for step in steps
                )
                if recipe_for(chain):
                    result.setdefault(chain, (node.lineno, []))
        elif name.startswith(("df.", "dataframe.")):
            key = "frame." + name.split(".", 1)[1]
        if key not in SPECS:
            continue
        if any(k.arg == "inplace" for k in node.keywords):
            continue
        allowed = SPECS[key].options.split()
        options = [opt for opt in allowed if any(k.arg == opt for k in node.keywords)]
        if key in result:
            line, previous = result[key]
            result[key] = (line, sorted(set(previous) | set(options)))
        else:
            result[key] = (node.lineno, options)
    calls = {id(node): name for node, name in program.calls}
    for key, value in body_samples.blocks(program.tree, calls):
        result.setdefault(key, value)
    return result


def rebuild(db):
    """One vote per institution per operation, even across many scripts."""
    groups = defaultdict(dict)
    for path, raw in db.execute(
        "SELECT path,meta FROM files WHERE mode!='오류' AND lower(path) LIKE '%.py' ORDER BY path"
    ):
        role, agency = scope(path)
        if (
            not agency
            or not path.lower().endswith(".py")
            or path.lower().endswith("/pynote_common.py")
        ):
            continue
        for key, (line, options) in (
            json.loads(raw or "{}").get("recipes_v2", {}).items()
        ):
            if key.startswith("body:") or recipe_for(key):
                groups[role, key].setdefault(agency, []).append((path, line, options))
    db.execute("DELETE FROM common_recipes")
    for (role, key), votes in groups.items():
        if len(votes) < 2:
            continue
        spec = recipe_for(key)
        options = (
            next(iter(votes.values()))[0][2]
            if key.startswith("body:")
            else [
                opt
                for opt in spec.options.split()
                if 2
                * sum(
                    any(opt in opts for _, _, opts in rows) for rows in votes.values()
                )
                > len(votes)
            ]
        )
        sources = [f"{rows[0][0]}:{rows[0][1]}" for rows in list(votes.values())[:3]]
        db.execute(
            "INSERT INTO common_recipes VALUES(?,?,?,?,?,?)",
            (
                role,
                key,
                len(votes),
                sum(map(len, votes.values())),
                json.dumps(options),
                json.dumps(sources),
            ),
        )


def render(key, options):
    spec = recipe_for(key)
    if key.startswith("text."):
        return render_text(key, spec)
    module, method = key.split(".")
    receiver = {"pandas": "pd", "frame": "df", "bs4": "BeautifulSoup"}.get(
        module, module
    )
    dependency = {
        "pandas": "import pandas as pd",
        "frame": "",
        "bs4": "from bs4 import BeautifulSoup",
    }.get(module, "import " + module)
    call = receiver if module == "bs4" else f"{receiver}.{method}"
    args = spec.args.removeprefix("df, ") if module == "frame" else spec.args
    if args == "df" and module == "frame":
        args = ""
    body = f"{args}, " if args else ""
    definition = (
        f"def {spec.name}({spec.args}, **options):\n"
        f'    """{spec.label}. 추가 옵션은 {key}에 전달합니다."""\n'
        + (f"    {dependency}\n" if dependency else "")
        + f"    return {call}({body}**options)"
    )
    selected = [opt for opt in spec.options.split() if opt in options]
    keywords = "".join(f", {opt}={opt}" for opt in selected)
    example = f"from pynote_common import {spec.name}\n{spec.result} = {spec.name}({spec.args}{keywords})"
    direct = (
        dependency + "\n" if dependency else ""
    ) + f"{spec.result} = {call}({args}{keywords if args else keywords[2:]})"
    return definition, example, direct


def catalogue(path, role):
    if role not in ("PY", "VALID"):
        raise ValueError("PY 또는 VALID를 선택하세요.")
    with closing(sqlite3.connect(path, timeout=0.2)) as db:
        rows = db.execute(
            "SELECT api,agencies,files,options,sources FROM common_recipes WHERE role=? ORDER BY agencies DESC,files DESC,api",
            (role,),
        ).fetchall()
    items = []
    for key, agencies, files, opts, sources in rows:
        if key.startswith("body:"):
            name = key.split(":", 2)[2]
            code = json.loads(opts)
            items.append(
                {
                    "key": name,
                    "label": "def 본문 · " + name,
                    "agencies": agencies,
                    "files": files,
                    "sources": json.loads(sources),
                    "direct": code,
                    "body": True,
                }
            )
            continue
        if not recipe_for(key):
            continue
        definition, example, direct = render(key, json.loads(opts))
        items.append(
            {
                "key": key,
                "label": recipe_for(key).label,
                "agencies": agencies,
                "files": files,
                "sources": json.loads(sources),
                "definition": definition,
                "example": example,
                "direct": direct,
            }
        )
    return sorted(items, key=lambda row: not row.get("body"))


def library(items):
    definitions = {
        row["key"]: row["definition"] for row in items if not row.get("body")
    }
    if not definitions:
        return ""
    code = (
        '"""PyNote 공통 함수. 기관별 인자와 옵션은 호출부에서 지정합니다."""\n\n\n'
        + "\n\n\n".join(definitions[k] for k in sorted(definitions))
        + "\n"
    )
    compile(code, "pynote_common.py", "exec")
    return code


def choose(items, question, agency=""):
    matches = [
        r
        for r in items
        if (
            re.search(spec.match, question, re.IGNORECASE)
            if (spec := recipe_for(r["key"]))
            else body_samples.matches(r["key"], question)
        )
    ]
    # Specific API/operation names take precedence over generic acquisition words.
    matches.sort(
        key=lambda r: (
            r["key"].split(".")[-1].casefold() not in question.casefold(),
            r["key"] == "requests.get",
            bool(agency) and not any(scope(p.rsplit(":", 1)[0])[1] == agency for p in r["sources"]),
        )
    )

    for row in matches:
        key = row["key"]
        if key.startswith("text."):
            methods = [part[:-1] for part in key.split(".")[1:]]
            requested = re.findall(
                r"(?<![a-z_])(" + "|".join(TEXT_METHODS) + r")(?![a-z_])",
                question.casefold(),
            )
            if methods != requested:
                continue
        if key == "requests.get" and re.search(
            r"post|selenium|셀레니움|셀리늄|크롬", question, re.IGNORECASE
        ):
            continue
        if key == "pandas.read_csv" and re.search(
            r"저장|쓰기|출력|to_csv", question, re.IGNORECASE
        ):
            continue
        if (
            key.startswith("pandas.read_")
            and "read_" not in question.lower()
            and not re.search("읽|로드|불러|파싱|조회|테이블", question)
        ):
            continue
        return row
    return None


def answer(db, question):
    """Explicit, read-only catalogue queries need no local model."""
    if not re.search(
        r"(?:공통\s*(?:모듈|함수)|샘플(?:\s*코드)?)\s*(?:목록|후보|사용법|보기)",
        question,
    ):
        return None
    role = "VALID" if re.search(r"valid|검증", question, re.IGNORECASE) else "PY"
    rows = catalogue(db, role)
    if not rows:
        return {
            "text": f"{role}에서 두 기관 이상이 공유하는 후보가 없습니다. 폴더 학습을 확인하세요."
        }
    chosen = choose(rows, question)
    visible = [chosen] if chosen else rows[:20]
    lines = [
        f"{role} 코드 샘플 {len(rows)}개 · 값과 변수명을 확인한 후 필요한 부분만 사용하세요."
    ]
    for row in visible:
        lines.append(f"{row['label']} · {row['agencies']}개 기관")
    if chosen:
        lines.extend(
            [
                "대표 위치 · " + ", ".join(chosen["sources"]),
                "sample_value_N은 원본 값을 가린 자리입니다. 현재 코드에 맞춰 지정하세요.",
            ]
        )
    return {"text": "\n".join(lines), "example": chosen["direct"] if chosen else ""}
