"""Replace one function in a copy. The bytes outside that span stay identical."""
import ast
import hashlib
import io
import re
import sqlite3
import textwrap
import tokenize
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def describe(raw):
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("원본 바이트가 필요합니다.")
    if raw.startswith(b"\xef\xbb\xbf"):
        encoding, bom = "utf-8-sig", True
    else:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        bom = False
    text = raw.decode(encoding)
    newline = "\r\n" if "\r\n" in text else "\n"
    return {"sha256": hashlib.sha256(raw).hexdigest(), "encoding": encoding, "bom": bom,
            "newline": "crlf" if newline == "\r\n" else "lf",
            "trailing_newline": text.endswith(("\n", "\r\n")), "text": text, "raw": bytes(raw)}


def symbols(info):
    try:
        tree = ast.parse(info["text"])
    except SyntaxError as exc:
        raise ValueError("구문 오류가 있어 수정하지 않습니다.") from exc
    found = []

    def visit(node, prefix):
        for child in node.body if hasattr(node, "body") else []:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}.{child.name}" if prefix else child.name
                if isinstance(child, ast.ClassDef):
                    found.append(_symbol(info, child, name, "class"))
                    visit(child, name)
                else:
                    found.append(_symbol(info, child, name, "async" if isinstance(child, ast.AsyncFunctionDef) else "function"))
                    visit(child, name)

    visit(tree, "")
    return found


def _symbol(info, node, qualname, kind):
    start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
    digest = info["sha256"][:12]
    return {"id": f"{digest}:{qualname}:{start}", "qualname": qualname, "kind": kind,
            "start": start, "end": node.end_lineno, "name": node.name}


def splice(text, start, end, replacement):
    lines = text.splitlines(keepends=True)
    if not 1 <= start <= end <= len(lines):
        raise ValueError("함수 범위를 벗어났습니다.")
    piece = replacement.splitlines(keepends=True)
    if piece and lines[end - 1].endswith("\n") and not piece[-1].endswith("\n"):
        piece[-1] += "\r\n" if lines[end - 1].endswith("\r\n") else "\n"
    updated = "".join(lines[:start - 1] + piece + lines[end:])
    try:
        tree = ast.parse(updated)
    except SyntaxError as exc:
        raise ValueError("수정안이 문법에 맞지 않습니다.") from exc
    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    if not functions:
        raise ValueError("수정안에 함수가 없습니다.")
    return updated


def only_span_changed(before, after, start, end):
    old = before.splitlines(keepends=True)
    new = after.splitlines(keepends=True)
    replaced = end - start + 1
    grown = len(new) - len(old)
    return old[:start - 1] == new[:start - 1] and old[end:] == new[end + grown:] and len(new) == len(old) - replaced + (end - start + 1 + grown)


def guard_replacement(snippet, name):
    tree = ast.parse(textwrap.dedent(snippet))
    defs = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(defs) != 1 or defs[0].name != name:
        raise ValueError("선택한 함수 하나만 바꿀 수 있습니다.")


def mock_edit(function_text):
    """Stand-in for Qwen. It inserts one assignment and keeps the rest of the function."""
    base = re.match(r"[ \t]*", function_text).group(0)
    lines = textwrap.dedent(function_text).splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in function_text else "\n"
    for index, line in enumerate(lines):
        if re.match(r"(?:async\s+def|def)\s+", line):
            following = lines[index + 1] if index + 1 < len(lines) else "    "
            indent = re.match(r"[ \t]*", following).group(0) or "    "
            lines.insert(index + 1, f"{indent}_retry = 3{newline}")
            updated = "".join(lines)
            ast.parse(updated)
            if not base:
                return updated
            return "".join(base + item if item.strip() else item for item in updated.splitlines(keepends=True))
    raise ValueError("함수 정의를 찾지 못했습니다.")


def propose(info, qualname):
    matches = [item for item in symbols(info) if item["qualname"] == qualname or item["id"] == qualname]
    if len(matches) != 1:
        raise ValueError("함수를 하나만 지정하세요.")
    symbol = matches[0]
    if symbol["kind"] == "class":
        raise ValueError("클래스 전체가 아니라 함수를 선택하세요.")
    lines = info["text"].splitlines(keepends=True)
    original = "".join(lines[symbol["start"] - 1:symbol["end"]])
    replacement = mock_edit(original)
    guard_replacement(replacement, symbol["name"])
    updated = splice(info["text"], symbol["start"], symbol["end"], replacement)
    if not only_span_changed(info["text"], updated, symbol["start"], symbol["end"]):
        raise ValueError("선택 범위 밖이 바뀌었습니다.")
    return {"symbol": symbol, "text": updated, "base_hash": info["sha256"],
            "diff": diff_lines(info["text"], updated)}


def diff_lines(before, after):
    import difflib
    return "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                        fromfile="원본", tofile="수정안"))


class Versions:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS versions(
                id INTEGER PRIMARY KEY, parent_id INTEGER, base_hash TEXT, file_hash TEXT,
                content TEXT, patch TEXT, created_at TEXT)""")

    def save(self, parent, base_hash, content, patch):
        digest = hashlib.sha256(content.encode()).hexdigest()
        stamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.path)) as con, con:
            cursor = con.execute("INSERT INTO versions(parent_id, base_hash, file_hash, content, patch, created_at) VALUES(?,?,?,?,?,?)",
                                 (parent, base_hash, digest, content, patch, stamp))
            return {"id": cursor.lastrowid, "file_hash": digest, "parent_id": parent}

    def get(self, version_id):
        with closing(sqlite3.connect(self.path)) as con:
            row = con.execute("SELECT id, parent_id, base_hash, file_hash, content, patch FROM versions WHERE id=?",
                              (version_id,)).fetchone()
        if not row:
            raise KeyError("버전이 없습니다.")
        return {"id": row[0], "parent_id": row[1], "base_hash": row[2], "file_hash": row[3],
                "content": row[4], "patch": row[5]}
