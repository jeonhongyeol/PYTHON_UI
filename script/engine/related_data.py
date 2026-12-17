"""Read bounded local configuration samples for a selected Python expression."""

import ast
import csv
import io
import json
import os
import re
from pathlib import Path, PurePosixPath

from app.project import HEAVY, SKIP, editor_decode, editor_file, linked

from engine.journal import safe
from engine.long_input import cost

from app.source_parse import parse_source

EXTENSIONS = {".csv", ".tsv", ".json"}
PRIVATE = re.compile(
    r"passw|passwd|secret|token|auth|cookie|session|credential|signature|private|"
    r"api.?key|service.?key|access.?key|client.?id|^key$|비밀번호|인증|연락처|전화|이메일|주민|email|phone",
    re.IGNORECASE,
)
MAX_BYTES = 512 * 1024


def paths(source, first, last):
    """Follow only statically resolvable expressions and prior local assignments."""
    tree = parse_source(source)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    owners = [
        n
        for n in ast.walk(tree)
        if isinstance(n, functions) and n.lineno <= first <= last <= n.end_lineno
    ]
    owner = min(owners, key=lambda n: n.end_lineno - n.lineno, default=tree)
    assignments = {}
    for block in [tree, owner] if owner is not tree else [tree]:
        if block is owner and owner is not tree:
            for arg in (
                *owner.args.args,
                *owner.args.posonlyargs,
                *owner.args.kwonlyargs,
            ):
                assignments.pop(arg.arg, None)
        for stmt in block.body:
            if stmt.lineno > last:
                break
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                for target in (
                    stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                ):
                    if isinstance(target, ast.Name):
                        assignments.setdefault(target.id, []).append(stmt)

    def binding(node):
        return next(
            (
                s.value
                for s in reversed(assignments.get(node.id, ()))
                if s.lineno < node.lineno
            ),
            None,
        )

    remaining = 1000

    def literal(node, depth=0):
        nonlocal remaining
        remaining -= 1
        if remaining < 0:
            return None
        result = evaluate(node, depth)
        return result if result and len(result) <= 512 else None

    def evaluate(node, depth):
        if depth > 10:
            return None

        def sub(item):
            return literal(item, depth + 1)

        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value if len(node.value) <= 512 else None
        if isinstance(node, ast.Name):
            return "__file__" if node.id == "__file__" else sub(binding(node))
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "parent"
            and sub(node.value) == "__file__"
        ):
            return "."
        if isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            if (
                func in ("Path", "pathlib.Path", "os.path.join", "join")
                and 1 <= len(node.args) <= 12
            ):
                items = list(map(sub, node.args))
                if all(items) and not any(
                    item.startswith(("/", "\\")) for item in items[1:]
                ):
                    return "/".join(items)
            if (
                func == "os.path.dirname"
                and len(node.args) == 1
                and sub(node.args[0]) == "__file__"
            ):
                return "."
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "resolve"
                and not node.args
            ):
                return sub(node.func.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            a, b = sub(node.left), sub(node.right)
            if (
                a
                and b
                and not (isinstance(node.op, ast.Div) and b.startswith(("/", "\\")))
            ):
                return a + ("/" if isinstance(node.op, ast.Div) else "") + b
        if isinstance(node, ast.JoinedStr):
            values = [
                sub(v.value if isinstance(v, ast.FormattedValue) else v)
                for v in node.values
            ]
            if all(values):
                return "".join(values)
        return None

    for stmt in ast.walk(tree):
        if (
            isinstance(stmt, (ast.Assign, ast.AnnAssign))
            and first <= stmt.lineno <= last
        ):
            value = literal(stmt.value)
            if value and Path(value).suffix.lower() in EXTENSIONS:
                yield value
    # A selection may start on the argument line of a multiline reader or
    # inside a with-open block whose handle is used by the selection.
    enclosing = []
    for node in ast.walk(tree):
        if isinstance(node, ast.With) and node.lineno <= first <= node.end_lineno:
            enclosing.extend(item.context_expr for item in node.items)
        if isinstance(node, ast.Call) and node.lineno < first <= node.end_lineno:
            enclosing.append(node)
    pending = enclosing + [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.expr)
        and first <= n.lineno <= last
        and n.end_lineno <= last
    ]
    visited = set()
    while pending and len(visited) < 4000:
        node = pending.pop()
        if node is None or node in visited:
            continue
        visited.add(node)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            pending.append(binding(node))
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func).split(".")[-1]
            if name in (
                "read_csv",
                "read_table",
                "read_json",
                "open",
                "read_text",
                "read_bytes",
            ):
                if name in ("read_text", "read_bytes") or (
                    name == "open"
                    and isinstance(node.func, ast.Attribute)
                    and not node.args
                ):
                    arg = getattr(node.func, "value", None)
                else:
                    arg = (
                        node.args[0]
                        if node.args
                        else next(
                            (
                                k.value
                                for k in node.keywords
                                if k.arg
                                in ("file", "filepath_or_buffer", "path_or_buf")
                            ),
                            None,
                        )
                    )
                value = literal(arg)
                if value:
                    yield value
        pending.extend(ast.iter_child_nodes(node))


def resolve(root, focus, raw):
    raw = raw.replace("\\", "/")
    if not raw or len(raw) > 512 or raw.startswith("/") or ":" in raw or "\x00" in raw:
        return None
    parts = list(PurePosixPath(focus.replace("\\", "/")).parent.parts)
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
            continue
        if (
            part.startswith(".")
            or part.casefold() in SKIP | HEAVY
            or part.rstrip(" .") != part
        ):
            return None
        parts.append(part)
        component = root.joinpath(*parts)
        if (
            linked(component)
            or (component / "conda-meta").is_dir()
            or (component / "pyvenv.cfg").is_file()
        ):
            return None
    name = "/".join(parts)
    if Path(name).suffix.lower() not in EXTENSIONS or PRIVATE.search(Path(name).stem):
        return None
    return name


def clean(value):
    text = str(value)
    if (
        len(text) > 320
        or not safe(text)
        or re.search(
            r"(?i)[?&](?:key|sig|auth|token|api_key|access_token|servicekey)=", text
        )
    ):
        return "[제외]"
    return value


def sample(text, suffix, terms, budget):
    if suffix == ".json":

        def redact(obj, level=0):
            if level > 4:
                return "[생략]"
            if isinstance(obj, dict):
                return {
                    key: redact(v, level + 1)
                    for key, v in list(obj.items())[:20]
                    if not PRIVATE.search(key)
                }
            if isinstance(obj, list):
                return [redact(v, level + 1) for v in obj[:4]]
            return clean(obj)

        result = redact(json.loads(text))
        if cost(result) > budget:
            return None
    else:
        reader = csv.reader(
            io.StringIO(text, newline=""),
            delimiter="\t" if suffix == ".tsv" else ",",
            strict=True,
        )
        header = next(reader, [])
        if not header or len(header) > 100:
            return None
        pair_format = len(header) == 2 and [v.strip().casefold() for v in header] == [
            "key",
            "value",
        ]
        positions = [
            i
            for i, key in enumerate(header)
            if (pair_format or not PRIVATE.search(key)) and key.strip()
        ]
        if not positions:
            return None
        result = {
            "columns": [clean(header[i]) for i in positions],
            "rows_by_zero_based_index": {},
        }
        rows = result["rows_by_zero_based_index"]
        best = []
        for number, row in enumerate(reader):
            if number >= 2000:
                break
            if len(row) != len(header) or (len(header) == 2 and PRIVATE.search(row[0])):
                continue
            fields = [clean(row[i]) for i in positions]
            score = sum(str(v).casefold() in terms for v in fields)
            best.append((-score, number, fields))
            best.sort()
            del best[6:]
        for _, number, fields in best:
            rows[number] = fields
            if cost(result) > budget:
                del rows[number]
        if not rows:
            return None
    value = json.dumps(result, ensure_ascii=False)
    return value if safe(value) else None


def related_data(root, focus, source, first, last, question, budget):
    refs = []
    seen = set()
    try:
        editor_file(root, focus)
        terms = set(
            re.findall(
                r"[\w-]+",
                (
                    question[:4096]
                    + "\n"
                    + "".join(source.splitlines(True)[first - 1 : last])[:8192]
                ).casefold(),
            )
        )
        for raw in paths(source, first, last):
            if len(seen) >= 8 or len(refs) >= 3:
                break
            try:
                name = resolve(root, focus, raw)
                from engine.learning_domain import code_reference
                if not name or name in seen or not code_reference(name):
                    continue
                seen.add(name)
                file, info = editor_file(root, name)
                if info.st_size > MAX_BYTES:
                    continue
                with file.open("rb") as stream:
                    if not os.path.samestat(info, os.fstat(stream.fileno())):
                        continue
                    data = stream.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    continue
                suffix = file.suffix.lower()
                text, _ = editor_decode(data, suffix)
                code = sample(text, suffix, terms, min(1300, budget - cost(refs) - 220))
                ref = {
                    "path": name,
                    "reference": "설정 데이터 표본 · 일부 행과 열만 표시 · 읽기 전용",
                    "code": code,
                }
                if code and cost(refs + [ref]) <= budget:
                    refs.append(ref)
            except (OSError, ValueError, csv.Error, RecursionError):
                continue
    except (SyntaxError, ValueError, OSError, RecursionError):
        pass
    return refs
