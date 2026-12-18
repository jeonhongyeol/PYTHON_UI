"""Local syntax diagnostics for editor buffers and AI code blocks. Never executes code."""
import ast
import json
import symtable
from pathlib import Path, PurePosixPath

from app.edit_rules import syntax_error, LIMIT

from app.source_parse import parse_source


def diagnostics(source, path, *, names=False):
    if not isinstance(source, str) or len(source.encode("utf-8")) > LIMIT:
        raise ValueError("문법 검사 원문은 2 MB 이하의 텍스트여야 합니다.")
    if not isinstance(path, str) or len(path) > 1000:
        raise ValueError("검사할 파일 형식을 확인하세요.")
    ext = PurePosixPath(path).suffix.lower()
    if ext not in {".py", ".pyw", ".pyi", ".json", ".ipynb"}:
        return {"supported": False, "errors": []}
    error = None
    if ext in {".py", ".pyw", ".pyi"}:
        error = syntax_error(source)
    else:
        try:
            json.loads(source)
        except json.JSONDecodeError as exc:
            error = SyntaxError(exc.msg, (path, exc.lineno, exc.colno, ""))
        except (ValueError, RecursionError) as exc:
            error = SyntaxError(str(exc))
    if error is None:
        if names and ext in {".py", ".pyw", ".pyi"}:
            return name_diagnostics(source)
        return {"supported": True, "errors": []}
    lines = source.split("\n")
    line = min(max(error.lineno or 1, 1), len(lines))
    column = min(max(error.offset or 1, 1), len(lines[line - 1]) + 1)
    end_line = min(max(getattr(error, "end_lineno", None) or line, line), len(lines))
    end_column = min(max(getattr(error, "end_offset", None) or column + 1, 1), len(lines[end_line - 1]) + 1)
    start = sum(len(part) + 1 for part in lines[:line - 1]) + column - 1
    end = sum(len(part) + 1 for part in lines[:end_line - 1]) + end_column - 1
    if end <= start:
        end = min(len(source), start + 1)
    # At EOF, highlight the preceding character rather than an invisible range.
    if end <= start and start:
        start -= 1
    raw = str(error.msg)
    if isinstance(error, IndentationError):
        message = "들여쓰기를 확인하세요."
    elif "was never closed" in raw:
        message = "닫는 괄호가 누락되었습니다."
    elif "does not match opening parenthesis" in raw or "unmatched" in raw:
        message = "괄호 짝이 맞지 않습니다."
    elif "unterminated string" in raw or "unterminated triple-quoted" in raw:
        message = "문자열을 닫는 따옴표가 필요합니다."
    elif raw == "expected ':'":
        message = "문장 끝에 콜론(:)이 필요합니다."
    elif raw == "invalid syntax":
        message = "Python 문법을 확인하세요."
    else:
        message = "문법을 확인하세요."
    return {"supported": True, "errors": [{
        "line": line, "column": column,
        "start": len(source[:start].encode("utf-16-le")) // 2,
        "end": len(source[:end].encode("utf-16-le")) // 2,
        "message": message, "detail": raw[:240],
        "severity": "error", "kind": "syntax",
    }]}


# Fixed allowlist: never import/execute arbitrary modules to discover a fix.
IMPORTS = {
    "pd": "import pandas as pd", "np": "import numpy as np",
    "pandas": "import pandas", "numpy": "import numpy",
    "Path": "from pathlib import Path", "date": "from datetime import date",
    "timedelta": "from datetime import timedelta",
    "os": "import os", "sys": "import sys", "re": "import re",
    "json": "import json", "time": "import time", "csv": "import csv",
    "math": "import math", "glob": "import glob", "shutil": "import shutil",
    "requests": "import requests", "BeautifulSoup": "from bs4 import BeautifulSoup",
    "webdriver": "from selenium import webdriver",
    "By": "from selenium.webdriver.common.by import By",
    "WebDriverWait": "from selenium.webdriver.support.ui import WebDriverWait",
    "EC": "from selenium.webdriver.support import expected_conditions as EC",
    "Keys": "from selenium.webdriver.common.keys import Keys",
    "StringIO": "from io import StringIO", "BytesIO": "from io import BytesIO",
}


def name_diagnostics(source):
    """Conservative unresolved-global check; no source execution or dependency install."""
    from engine.code_validator import undefined
    tree = parse_source(source)
    result = {"supported": True, "errors": [], "fix": None}
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
           for n in ast.walk(tree)):
        return result
    candidates = set(undefined(tree))
    # Symtable recognizes exception bindings, comprehensions and lexical scopes.
    table = symtable.symtable(source, "<편집기>", "exec")
    global_names = set()
    def visit(scope):
        global_names.update(s.get_name() for s in scope.get_symbols()
                            if s.is_referenced() and s.is_global())
        for child in scope.get_children():
            visit(child)
    visit(table)
    bound = {s.get_name() for s in table.get_symbols()
             if s.is_assigned() or s.is_imported() or s.is_namespace()}
    implicit = {"__name__", "__file__", "__package__", "__spec__", "__loader__", "__cached__", "__builtins__", "__annotations__"}
    missing = (candidates & global_names) - bound - implicit
    if not missing:
        return result
    parts = source.split("\n")
    lines = [line + "\n" for line in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line.encode("utf-16-le")) // 2)
    uses = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in missing:
            uses.setdefault(n.id, []).append(n)
    imports = []
    for name, nodes in sorted(uses.items(), key=lambda item: min(n.lineno for n in item[1])):
        statement = IMPORTS.get(name)
        if name == "datetime":
            attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                     and isinstance(n.value, ast.Name) and n.value.id == name}
            module_attrs = {"datetime", "date", "timedelta", "timezone", "time", "tzinfo"}
            class_attrs = {"now", "today", "fromtimestamp", "strptime", "utcnow", "combine", "fromisoformat"}
            if attrs and attrs <= module_attrs:
                statement = "import datetime"
            elif attrs and attrs <= class_attrs:
                statement = "from datetime import datetime"
        if statement:
            imports.append(statement)
        for n in sorted(nodes, key=lambda n: (n.lineno, n.col_offset)):
            if len(result["errors"]) >= 50:
                break
            line = lines[n.lineno - 1]
            # Python AST columns are UTF-8 bytes; textarea offsets are UTF-16.
            prefix = line.encode("utf-8")[:n.col_offset].decode("utf-8")
            start = offsets[n.lineno - 1] + len(prefix.encode("utf-16-le")) // 2
            result["errors"].append({
                "line": n.lineno, "column": len(prefix) + 1,
                "start": start, "end": start + len(name.encode("utf-16-le")) // 2,
                "message": f"{name} 이름 미정의 가능성",
                "detail": statement or "정의 또는 import를 확인하세요.",
                "severity": "warning", "kind": "unresolved", "name": name,
            })
    if not imports:
        return result
    # Preserve shebang, coding cookie, module docstring and future imports.
    index = 0
    while index < len(lines) and (not lines[index].strip() or lines[index].lstrip().startswith("#")):
        index += 1
    body = list(tree.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        index = max(index, body.pop(0).end_lineno)
    for n in body:
        if isinstance(n, ast.ImportFrom) and n.module == "__future__":
            index = max(index, n.end_lineno)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            index = max(index, n.end_lineno)
        else:
            break
    point = sum(len(line) for line in lines[:index])
    addition = ("\n" if point and source[point - 1] != "\n" else "") + "\n".join(dict.fromkeys(imports)) + "\n"
    candidate = source[:point] + addition + source[point:]
    if syntax_error(candidate) is None:
        result["fix"] = {"offset": offsets[index], "text": addition, "imports": list(dict.fromkeys(imports))}
    return result


def project_syntax(root, limit=200):
    """Confirmed syntax errors in saved project files. Do not execute them."""
    from app.edit_rules import LIMIT
    from app.project import project_files

    suffixes = {".py", ".pyw", ".pyi", ".json", ".ipynb"}
    files = []
    checked = 0
    skipped = 0
    for relative in project_files(root, suffixes=suffixes):
        if checked + skipped >= limit:
            break
        path = Path(root) / relative
        try:
            if path.stat().st_size > LIMIT or not path.is_file():
                skipped += 1
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            skipped += 1
            continue
        try:
            result = diagnostics(text, relative)
        except ValueError:
            skipped += 1
            continue
        checked += 1
        if not result.get("supported"):
            continue
        errors = [item for item in result.get("errors") or [] if item.get("severity") == "error"]
        if errors:
            files.append({"path": relative, "errors": errors[:5]})
    return {"checked": checked, "skipped": skipped, "files": files, "count": sum(len(item["errors"]) for item in files)}
