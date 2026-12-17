"""Conservative comparison of request signatures, without evaluating code."""

import ast
import re
from textwrap import dedent

from app.source_parse import parse_source

METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
TOPIC = re.compile(
    r"api|입수|수집|요청|응답|requests|\b(?:get|post|put|patch|delete)\b", re.IGNORECASE
)


def signatures(tree, *, values=False):
    aliases = {"requests": "requests"}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            aliases.update(
                {
                    a.asname or a.name: "requests"
                    for a in n.names
                    if a.name == "requests"
                }
            )
        if isinstance(n, ast.ImportFrom) and n.module == "requests":
            aliases.update({a.asname or a.name: "requests." + a.name for a in n.names})
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        if isinstance(f, ast.Name):
            key = aliases.get(f.id, "")
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            owner = f.value.id
            key = aliases.get(owner, owner) + "." + f.attr
        else:
            continue
        owner, _, method = key.partition(".")
        if (
            owner not in {"requests", "session", "sess", "client"}
            or method not in METHODS
        ):
            continue
        if values:
            # Compare actual expressions locally. Never log URL or payload literals.
            out.append(
                (
                    ast.dump(f),
                    tuple(map(ast.dump, n.args)),
                    tuple(
                        sorted(ast.dump(k) for k in n.keywords if k.arg != "timeout")
                    ),
                )
            )
            continue
        out.append(
            (method, len(n.args), tuple(sorted(k.arg or "**" for k in n.keywords)))
        )
    return out


def parse_calls(source):
    try:
        return signatures(parse_source(dedent(source)))
    except (SyntaxError, ValueError, RecursionError):
        return []


def compatible(question, source, items):
    """None means no constraint, empty list means suppress conflicting hints."""
    if not source or not (
        TOPIC.search(question) or re.search("오류|에러|예외|수정|변경", question)
    ):
        return None
    calls = parse_calls(source)
    if not calls:
        return (
            [] if re.search(r"\.(?:get|post|put|delete|patch)\s*\(", source) else None
        )
    if len(calls) != 1:
        return []
    method, _, keys = calls[0]
    explicit = set(
        re.findall(
            r"(?<![a-z])(?:get|post|put|patch|delete)(?![a-z])", question.lower()
        )
    )
    if explicit and explicit != {method} or "**" in keys:
        return []
    result = []
    for row in items:
        if row["key"] != "requests." + method:
            continue
        if (
            "requests." + method + "(" in source
            and "requests." + method + "(" in row["direct"]
            and parse_calls(row["direct"]) == calls
        ):
            result.append(row)
    return result


def changed(before, after):
    return signatures(before, values=True) != signatures(after, values=True)
