"""Local, incremental Python source catalogue. Never imports the target project."""
import ast
import codecs
import csv
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timezone
from pathlib import Path

from app.crawl_review import Program, dotted
from app.edit_rules import LIMIT, source_encoding
from app.facts import facts_from, file_style, period_entries
from app.layout import classify_projects
from app.minimal_edit import restore_endings
from app import common_patterns

from app.source_parse import check_source

SKIP = {".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules",
        ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "site-packages"}
HEAVY = {"model", "models", "weights", "gguf"}
PREVIEW = 96_000
DATA_PREVIEW = 2_000_000
EDITABLE_SUFFIXES = {".py", ".csv", ".json", ".txt", ".md", ".html", ".htm", ".css", ".js", ".ts", ".sql", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".toml", ".log", ".tsv", ".bat", ".cmd", ".ps1", ".sh", ".ipynb"}
TERMS = {
    "클릭": ("click", "click_element"), "입력": ("set_input_value", "send_keys"),
    "대기": ("wait", "sleep", "timeout"), "다운로드": ("download", "file_save"),
    "파일저장": ("file_save", "to_csv", "to_excel"), "csv저장": ("to_csv", "write_csv", "save_csv", "export_csv", "writerow"),
    "셀레늄": ("selenium", "das_common"),
    "셀리늄": ("selenium", "das_common"), "셀레니움": ("selenium", "das_common"),
    "드롭다운": ("dropdown", "select_by"), "엑셀": ("excel", "xlsx"),
    "판다스": ("pandas", "dataframe"), "스크린샷": ("screenshot",),
    "캡처": ("screenshot",), "공통함수": ("das_common",),
    "중복": ("duplicated", "drop_duplicates"), "결측": ("dropna", "fillna", "isna"),
    "파싱": ("beautifulsoup", "json", "read_html"), "요청": ("requests", "httpx"),
    "에러": ("exception",), "재시도": ("retry",), "로그": ("logging",),
    "유효성": ("valid",), "검증": ("valid", "check"), "병합": ("merge", "concat"),
}


def parameter_signature(args):
    """Required parameters only. * and / keep their Python calling rules."""
    nodes = [*args.posonlyargs, *args.args]
    if args.defaults:
        nodes = nodes[:-len(args.defaults)]
    first = [*args.posonlyargs, *args.args, *args.kwonlyargs][:1]
    if nodes and first and first[0] is nodes[0] and nodes[0].arg in {"self", "cls"}:
        nodes = nodes[1:]
    positional_only = {id(item) for item in args.posonlyargs}
    head = [item.arg for item in nodes if id(item) in positional_only]
    tail = [item.arg for item in nodes if id(item) not in positional_only]
    parts = [*head, *(["/"] if head else []), *tail]
    keyword = [item.arg for item, default in zip(args.kwonlyargs, args.kw_defaults) if default is None]
    if keyword and first and first[0].arg == keyword[0] and first[0].arg in {"self", "cls"}:
        keyword = keyword[1:]
    if keyword:
        parts.extend(["*", *keyword])
    return "(" + ", ".join(parts) + ")"


def _store_symbols(con, name, entries):
    """Keep function, class, and call names outside the full entry JSON."""
    con.execute("DELETE FROM symbols WHERE path=?", (name,))
    rows = [(name, kind, symbol, line, end, context)
            for kind, symbol, line, end, context in entries if kind in {"함수", "호출", "클래스"}]
    if rows:
        con.executemany(
            "INSERT INTO symbols(path, kind, name, line, end, context) VALUES (?, ?, ?, ?, ?, ?)", rows)


def _file_meta(name, entries):
    return {"uses_common": uses_common(name, entries), "facts": facts_from(entries),
            "functions": sum(item[0] == "함수" for item in entries),
            "calls": sum(item[0] == "호출" for item in entries),
            "styled": any(item[0] == "방식" for item in entries)}


def uses_common(name, entries):
    if Path(name).name.casefold() == "das_common.py":
        return True
    return any("das_common" in str(item[1]).casefold() or "selenium" in str(item[1]).casefold()
               for item in entries)


def linked(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def list_dir(root, relative="", limit=300, offset=0):
    """One folder level. The open window keeps only this level, not the whole project."""
    root = Path(root).resolve()
    relative = str(relative or "").replace("\\", "/")
    if Path(relative).is_absolute() or any(part in {".", ".."} or ":" in part for part in relative.split("/")):
        raise ValueError("잘못된 폴더 경로입니다.")
    relative = relative.strip("/")
    if type(offset) is not int or offset < 0:
        raise ValueError("잘못된 목록 위치입니다.")
    base = root
    if relative:
        base = root / relative
        if not base.is_relative_to(root):
            raise ValueError("잘못된 폴더 경로입니다.")
        part = root
        for component in Path(relative).parts:
            part = part / component
            if component.startswith(".") or component.casefold() in SKIP or linked(part):
                raise ValueError("숨김 또는 링크 경로")
        if not base.is_dir() or linked(base) or not base.resolve().is_relative_to(root):
            raise ValueError("폴더를 확인하세요.")
    dirs, files = [], []
    try:
        children = list(base.iterdir())
    except OSError as exc:
        raise ValueError("폴더를 열 수 없습니다.") from exc
    for child in children:
        name = child.name
        if name.startswith(".") or linked(child) or (child.is_dir() and name.casefold() in SKIP):
            continue
        rel = f"{relative}/{name}" if relative else name
        if child.is_dir():
            dirs.append({"path": rel, "kind": "dir"})
        elif child.is_file():
            files.append({"path": rel, "kind": "file"})
    dirs.sort(key=lambda item: item["path"].casefold())
    files.sort(key=lambda item: item["path"].casefold())
    entries = dirs + files
    return entries[offset:offset + limit], len(entries) > offset + limit


def list_tree(root, limit=4000):
    """List project folders and Python files. Hidden paths, links, and virtualenvs are skipped."""
    root = Path(root)
    entries = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP
                         and d.casefold() not in HEAVY and not linked(Path(base, d)))
        rel = Path(base).relative_to(root)
        prefix = "" if rel == Path(".") else rel.as_posix() + "/"
        for name in dirs:
            entries.append({"path": prefix + name, "kind": "dir"})
        for name in sorted(files):
            path = Path(base, name)
            if name.startswith(".") or path.suffix.lower() != ".py" or linked(path):
                continue
            entries.append({"path": prefix + name, "kind": "file"})
        if len(entries) >= limit:
            return entries[:limit], True
    return entries, False


class TooLarge(ValueError):
    pass


def read_file(root, name, max_bytes=LIMIT, *, data=False):
    file = root / name
    suffixes = {".csv", ".json"} if data else {".py"}
    if not file.is_relative_to(root) or file.suffix.lower() not in suffixes:
        raise ValueError("잘못된 파일 경로입니다.")
    part = root
    for component in file.relative_to(root).parts:
        part = part / component
        if component.startswith(".") or linked(part):
            raise ValueError("숨김 또는 링크 경로")
    info = file.stat()
    if not stat.S_ISREG(info.st_mode) or not file.resolve().is_relative_to(root):
        raise ValueError("일반 파일이 아닙니다.")
    if info.st_size > max_bytes:
        raise TooLarge("파일 크기 제한 초과")
    with file.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened):
            raise ValueError("읽는 동안 파일이 바뀌었습니다.")
        if opened.st_size > max_bytes:
            raise TooLarge("파일 크기 제한 초과")
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise TooLarge("파일 크기 제한 초과")
    return raw, hashlib.sha256(raw).hexdigest()


def python_file(root, name):
    """Resolve one project Python file. Links, hidden paths, and model folders are rejected."""
    root = Path(root).resolve()
    file = root / str(name or "")
    if not file.is_relative_to(root) or file.suffix.lower() != ".py":
        raise ValueError("잘못된 파일 경로입니다.")
    part = root
    for component in file.relative_to(root).parts:
        part = part / component
        if component.startswith(".") or component.casefold() in HEAVY or linked(part):
            raise ValueError("숨김 또는 링크 경로")
    if not file.is_file() or linked(file) or not file.resolve().is_relative_to(root):
        raise ValueError("일반 파일이 아닙니다.")
    info = file.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("일반 파일이 아닙니다.")
    return file, info


def read_preview(root, name, max_bytes=PREVIEW):
    """Read only the start of a source file for the open editor."""
    file, _info = python_file(root, name)
    with file.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    clipped = len(raw) > max_bytes
    if clipped:
        raw = raw[:max_bytes]
        cut = raw.rfind(b"\n")
        if cut > 0:
            raw = raw[:cut]
    return raw, clipped


def editor_file(root, name):
    """Resolve an existing regular project file, never an external or linked path."""
    root = Path(root).resolve()
    name = str(name or "").replace("\\", "/")
    relative = Path(name)
    if not name or relative.is_absolute() or any(
        component in {"", ".", ".."} or ":" in component
        for component in name.split("/")
    ):
        raise ValueError("잘못된 파일 경로입니다.")
    file = root / relative
    part = root
    for component in relative.parts:
        part = part / component
        if component.startswith(".") or component.casefold() in SKIP or linked(part):
            raise ValueError("숨김 또는 링크 경로")
    if not file.resolve().is_relative_to(root):
        raise ValueError("잘못된 파일 경로입니다.")
    info = file.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("일반 파일이 아닙니다.")
    return file, info


def editor_limit(file):
    return PREVIEW if file.suffix.lower() == ".py" else DATA_PREVIEW


def editable_file(file, root):
    return (file.suffix.lower() in EDITABLE_SUFFIXES
            and not any(part.casefold() in HEAVY for part in file.relative_to(Path(root).resolve()).parts[:-1]))


def editor_decode(raw, suffix):
    # Python coding cookies apply only to Python source, not CSV/JSON data.
    if b"\x00" in raw:
        raise ValueError("바이너리 파일은 텍스트 편집할 수 없습니다.")
    if suffix == ".py":
        try:
            encoding = source_encoding(raw)
            return raw.decode(encoding), encoding
        except (UnicodeDecodeError, SyntaxError):
            pass
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        return raw.decode(encoding), encoding
    except UnicodeDecodeError:
        return raw.decode("cp949"), "cp949"


def editor_preview(root, name, *, search=False):
    file, info = editor_file(root, name)
    editable = editable_file(file, root)
    if not editable:
        return {"code": "", "clipped": False, "editable": False, "bytes": info.st_size,
                "revision": None, "note": "텍스트 편집 미지원 또는 보호된 모델 폴더입니다."}
    limit = DATA_PREVIEW if search else editor_limit(file)
    if search and info.st_size > limit:
        return {"code": "", "clipped": True, "editable": False, "bytes": info.st_size,
                "revision": None, "note": "전체 검색 크기 제한 초과"}
    with file.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("읽는 동안 파일이 바뀌었습니다.")
        raw = stream.read(limit + 1)
    clipped = len(raw) > limit
    if clipped:
        raw = raw[:limit]
        cut = raw.rfind(b"\n")
        if cut > 0:
            raw = raw[:cut]
    try:
        text, encoding = editor_decode(raw, file.suffix.lower())
    except (UnicodeError, ValueError, SyntaxError):
        return {"code": "", "clipped": False, "editable": False, "bytes": info.st_size,
                "revision": None, "note": "지원하지 않는 인코딩 또는 바이너리 파일입니다."}
    return {"code": text, "clipped": clipped, "editable": not clipped,
            "bytes": info.st_size, "encoding": encoding,
            "revision": None if clipped else hashlib.sha256(raw).hexdigest()}


def write_file(root, name, text, max_bytes=None, *, expected=None):
    """Replace an existing source file that already fits in the editor."""
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("저장할 내용을 확인하세요.")
    file, info = editor_file(root, name)
    if not editable_file(file, root):
        raise ValueError("텍스트 편집 미지원 또는 보호된 모델 폴더입니다.")
    # A preview hash is never issued as a full-file revision. Large edits
    # require an exact match against the entire original byte stream.
    ceiling = DATA_PREVIEW if expected else editor_limit(file)
    max_bytes = ceiling if max_bytes is None else min(max_bytes, ceiling)
    if info.st_size > max_bytes:
        raise ValueError("파일 전체가 열려 있지 않아 저장하지 않습니다.")
    with file.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("읽는 동안 파일이 바뀌었습니다.")
        original = stream.read(max_bytes + 1)
    clipped = len(original) > max_bytes
    revision = hashlib.sha256(original).hexdigest()
    if clipped or (expected is not None and revision != expected):
        raise ValueError("PyCharm 등에서 원본이 변경됐습니다. 파일을 다시 열고 수정안을 요청하세요.")
    before, encoding = editor_decode(original, file.suffix.lower())
    if file.suffix.lower() in {".json", ".ipynb"}:
        json.loads(text)
    edited = restore_endings(before, text)
    try:
        data = edited.encode(encoding)
    except UnicodeEncodeError as exc:
        raise ValueError(f"{encoding}로 표현할 수 없는 문자가 있습니다. 원본은 유지됩니다.") from exc
    if file.suffix.lower() == ".py" and data != original:
        try:
            previous = source_encoding(original)
        except (ValueError, SyntaxError):
            previous = encoding
        try:
            declared = source_encoding(data)
        except (ValueError, SyntaxError) as exc:
            raise ValueError("Python 인코딩 선언을 확인하세요. 원본은 유지됩니다.") from exc
        if codecs.lookup(previous).name != codecs.lookup(declared).name:
            raise ValueError("Python 인코딩 선언만 변경할 수 없습니다. 원본 인코딩을 유지하세요.")
    if len(data) > max_bytes:
        raise ValueError(f"저장은 {max_bytes:,} 바이트 이하입니다.")
    if data == original:
        return len(data)
    with tempfile.NamedTemporaryFile(dir=file.parent,delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_bytes(data)
        os.chmod(temporary, stat.S_IMODE(info.st_mode))
        current, _ = editor_file(root, name)
        with current.open("rb") as stream:
            raw = stream.read(max_bytes + 1)
        if len(raw) > max_bytes or hashlib.sha256(raw).hexdigest() != revision:
            raise ValueError("PyCharm 등에서 원본이 변경됐습니다. 파일을 다시 열고 수정안을 요청하세요.")
        os.replace(temporary, file)
    finally:
        temporary.unlink(missing_ok=True)
    return len(data)


def list_python(root, limit=2000):
    """Paths only, for @ mentions. File contents stay on disk."""
    root = Path(root)
    paths = []
    if not root.is_dir():
        return paths
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP
                         and d.casefold() not in HEAVY and not linked(Path(base, d)))
        rel = Path(base).relative_to(root)
        prefix = "" if rel == Path(".") else rel.as_posix() + "/"
        for name in sorted(files):
            path = Path(base, name)
            if name.startswith(".") or path.suffix.lower() != ".py" or linked(path):
                continue
            paths.append(prefix + name)
            if len(paths) >= limit:
                return paths
    return paths


def project_files(root, folder="", suffixes=None):
    """Walk saved source files without following links or entering installed environments."""
    root = Path(root).resolve(strict=True)
    if not folder:
        base = root
    else:
        if not isinstance(folder, str) or "\\" in folder or any(
                not part or ":" in part or part.startswith(".") or part.casefold() in SKIP | HEAVY
                for part in folder.split("/")):
            raise ValueError("폴더 경로를 확인하세요.")
        base = root
        for part in folder.split("/"):
            base /= part
            if linked(base) or (base / "conda-meta").is_dir() or (base / "pyvenv.cfg").is_file():
                raise ValueError("환경 또는 링크 폴더는 제외됩니다.")
    def failed(error):
        raise error
    if not base.is_dir():
        if folder and not base.exists():
            # The selected folder itself may have been deleted. Each cached
            # path is still checked individually before pruning.
            return
        raise ValueError("폴더를 찾을 수 없습니다. 프로젝트 동기화를 실행하세요.")
    for current, dirs, files in os.walk(base, onerror=failed):
        here = Path(current)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP | HEAVY
                         and not linked(here / d) and not (here / d / "pyvenv.cfg").is_file()
                         and not (here / d / "conda-meta").is_dir())
        for name in sorted(files):
            path = here / name
            if not name.startswith(".") and path.suffix.lower() in (suffixes or EDITABLE_SUFFIXES) and not linked(path):
                yield path.relative_to(root).as_posix()


def search_page(root, query, offset=0, limit=100):
    needle = str(query or "").strip()
    if not needle or len(needle) > 256 or "\x00" in needle:
        raise ValueError("검색어는 1~256자입니다.")
    if type(offset) is not int or offset < 0:
        raise ValueError("검색 위치를 확인하세요.")
    folded = needle.casefold()
    hits = []
    skipped = 0
    for name in project_files(root):
        try:
            data = editor_preview(root, name, search=True)
        except (OSError, ValueError, LookupError):
            skipped += 1
            continue
        if data.get("note") or data["clipped"]:
            skipped += 1
            continue
        for number, line in enumerate(data["code"].replace("\r\n", "\n").replace("\r","\n").split("\n"), 1):
            at = line.casefold().find(folded)
            if at < 0:
                continue
            if offset:
                offset -= 1
                continue
            if len(hits) == limit:
                return dict(hits=hits, more=True, skipped=skipped)
            start = max(0, at-48)
            hits.append(dict(path=name, line=number, text=line[start:at+len(needle)+100].strip()))
    return dict(hits=hits, more=False, skipped=skipped)


def grep_text(root, query, limit=40):
    return search_page(root, query, limit=limit)["hits"]


def decode(raw):
    try:
        return raw.decode(source_encoding(raw))
    except UnicodeDecodeError:
        return raw.decode("cp949")


class Symbols(ast.NodeVisitor):
    def __init__(self, program):
        self.program = program
        self.items = []
        self.scope = []
        self.alias_stack = [{}]
        self.in_class_body = False

    def definition(self, node):
        self.scope.append(node.name)
        signature = "" if isinstance(node, ast.ClassDef) else parameter_signature(node.args)
        self.items.append(("클래스" if isinstance(node, ast.ClassDef) else "함수",
                           ".".join(self.scope), node.lineno, node.end_lineno, signature))
        is_class = isinstance(node, ast.ClassDef)
        previous = self.in_class_body
        if is_class:
            self.in_class_body = True
        else:
            self.alias_stack.append({})
            self.in_class_body = False
        self.generic_visit(node)
        if not is_class:
            self.alias_stack.pop()
        self.in_class_body = previous
        self.scope.pop()

    visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = definition

    def visit_Import(self, node):
        self.bind_import(node)

    def visit_ImportFrom(self, node):
        self.bind_import(node)

    def bind_import(self, node):
        if not self.in_class_body:
            for item in node.names:
                key = item.asname or item.name.split(".")[0]
                if isinstance(node, ast.ImportFrom):
                    if node.level or not node.module:
                        continue
                    target = f"{node.module}.{item.name}"
                else:
                    target = item.name if item.asname else item.name.split(".")[0]
                self.alias_stack[-1][key] = target
        self.generic_visit(node)

    def lookup(self, node):
        first, dot, suffix = dotted(node).partition(".")
        for scope in reversed(self.alias_stack):
            if first in scope:
                return scope[first] + dot + suffix
        return first + dot + suffix

    def visit_Call(self, node):
        name = self.lookup(node.func) or dotted(node.func)
        if name:
            self.items.append(("호출", name, node.lineno, node.end_lineno, ".".join(self.scope)))
        self.generic_visit(node)


def analyze(raw, recipes=None):
    source = decode(raw)
    check_source(source)
    program = Program(source)
    if recipes is not None:
        recipes.update(common_patterns.collect(program))
    symbols = Symbols(program)
    symbols.visit(program.tree)
    mode = " + ".join(sorted(program.modes)) or "Python"
    items = [("파일", mode, 1, 1, "")]
    items += symbols.items
    items += [("검토", issue.message, issue.row, issue.row, issue.request) for issue in program.findings]
    items.append(("방식", file_style(source, mode) or "-", 1, 1, ""))
    items += period_entries(source, program.tree)
    return mode, items


MAX_FIELDS = 1000
MAX_PATH = 256
MAX_HEADER = 65536


def json_paths(document):
    # Deduplicate array elements by schema; never copy scalar values into entries.
    visited = 0

    def visit(value, prefix="", depth=0):
        nonlocal visited
        visited += 1
        if visited > 100_000 or depth > 32:
            raise ValueError("JSON 구조 제한 초과")
        if isinstance(value, dict):
            for key, child in value.items():
                path = f"{prefix}.{key}" if prefix else key
                if len(path) > MAX_PATH:
                    raise ValueError("JSON 경로 제한 초과")
                yield path
                yield from visit(child, path, depth + 1)
        elif isinstance(value, list):
            for child in value:
                yield from visit(child, prefix, depth + 1)

    yield from visit(document)


def csv_header(raw):
    # Decode only the first physical line. Reject multiline headers rather
    # than accidentally indexing body rows after an unterminated quote.
    line = re.split(rb"[\r\n]", raw[:MAX_HEADER + 1], maxsplit=1)[0]
    if not line or len(line) > MAX_HEADER:
        raise ValueError("CSV 헤더 크기 오류")
    try:
        text = line.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = line.decode("cp949")
    header = next(csv.reader([text], strict=True), [])
    if len(header) > MAX_FIELDS:
        raise ValueError("CSV 열 수 제한 초과")
    return header


def analyze_data(raw, mode):
    names = json_paths(json.loads(raw)) if mode == "JSON" else csv_header(raw)
    fields = {}
    for name in names:
        if len(name) > MAX_PATH or not name.isprintable():
            raise ValueError("필드 이름 오류")
        if name.strip():
            fields[name] = None
        if len(fields) > MAX_FIELDS:
            raise ValueError("필드 수 제한 초과")
    return mode, [("파일", mode, 1, 1, "")] + [("필드", name, 1, 1, "") for name in fields]


@dataclass(frozen=True)
class Hit:
    path: str
    mode: str
    kind: str
    name: str
    line: int
    end: int
    context: str
    digest: str

    def explain(self):
        where = f"{self.path}:{self.line}"
        if self.kind == "호출":
            return f"{where}의 {self.context or '파일 최상위'}에서 {self.name}을 호출합니다."
        if self.kind == "검토":
            return f"{where}  {self.name}  {self.context}"
        if self.kind == "오류":
            return f"{where}  분석 제외: {self.name}"
        if self.kind == "필드":
            return f"{self.path}의 {self.mode} 필드: {self.name}"
        if self.mode in {"JSON", "CSV"}:
            return f"{self.path} · {self.mode} 파일입니다."
        if self.kind == "파일":
            return f"{where}  {self.mode} 코드입니다."
        return f"{where}에 {self.kind} {self.name}{self.context}이 정의되어 있습니다. 끝: {self.end}행."


class Catalogue:
    def __init__(self, db):
        self.db = Path(db)
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as con:
            # Keep committed rows readable even when a large scan spills pages.
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS common_recipes(
                    role TEXT, api TEXT, agencies INTEGER, files INTEGER, options TEXT, sources TEXT,
                    PRIMARY KEY(role,api));
                CREATE TABLE IF NOT EXISTS config(root TEXT);
                CREATE TABLE IF NOT EXISTS scan_stats(data TEXT);
                CREATE TABLE IF NOT EXISTS files(
                    path TEXT PRIMARY KEY, digest TEXT, mode TEXT, entries TEXT, generation INTEGER);
                CREATE TABLE IF NOT EXISTS symbols(
                    path TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
                    line INTEGER NOT NULL, end INTEGER NOT NULL, context TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS symbols_kind_name ON symbols(kind, name);
                -- Find calls inside each function without scanning every project symbol.
                CREATE INDEX IF NOT EXISTS symbols_path_line ON symbols(path, line);
            """)
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version < 2:
                con.execute("UPDATE files SET digest=''")
                con.execute("PRAGMA user_version=2")
            columns = {row[1] for row in con.execute("PRAGMA table_info(files)")}
            if "bytes" not in columns:
                con.execute("ALTER TABLE files ADD COLUMN bytes INTEGER NOT NULL DEFAULT -1")
                con.execute("ALTER TABLE files ADD COLUMN mtime_ns INTEGER NOT NULL DEFAULT -1")
                con.execute("ALTER TABLE files ADD COLUMN meta TEXT NOT NULL DEFAULT ''")
            con.execute("PRAGMA user_version=3")
            con.commit()

    def root(self):
        with closing(sqlite3.connect(self.db)) as con:
            row = con.execute("SELECT root FROM config").fetchone()
            return Path(row[0]) if row else None

    def stats(self):
        with closing(sqlite3.connect(self.db)) as con:
            row = con.execute("SELECT data FROM scan_stats").fetchone()
        return json.loads(row[0]) if row else self._empty_stats()

    @staticmethod
    def _empty_stats():
        return dict(python=0, json=0, csv=0, large=0, disabled=0, errors=0, reused=0,
                    functions=0, calls=0, updated="", include_json=False, include_csv=False,
                    max_bytes=LIMIT, projects=[])

    def prune_deleted(self, missing):
        with closing(sqlite3.connect(self.db)) as con, con:
            removed = {row[0] for row in con.execute("SELECT path FROM files") if missing(row[0])}
            if not removed:
                return removed
            for table in ("symbols", "files"):
                con.executemany(f"DELETE FROM {table} WHERE path=?", [(p,) for p in removed])
            self._recount(con)
            return removed

    def refresh_learned(self, root, revisions):
        """Update already learned Python files only, in one transaction per sync."""
        if not revisions or root != self.root():
            return 0
        limit = self.stats()["max_bytes"]
        count = 0
        with closing(sqlite3.connect(self.db, timeout=0.5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT root FROM config").fetchone() != (str(root),):
                return 0
            for name, revision in revisions.items():
                old = con.execute("SELECT digest FROM files WHERE path=?", (name,)).fetchone()
                if not old or old[0] == revision:
                    continue
                info = (root/name).stat()
                try:
                    raw, digest = read_file(root, name, limit)
                    recipes = {}
                    mode, entries = analyze(raw, recipes)
                except (SyntaxError, ValueError, LookupError, RecursionError, OverflowError) as exc:
                    digest, mode, recipes = "", "오류", {}
                    line = getattr(exc, "lineno", None) or 1
                    entries = [("오류", type(exc).__name__, line, line, "")]
                meta = _file_meta(name, entries)
                meta["recipes_v2"] = recipes
                con.execute("UPDATE files SET digest=?,mode=?,entries=?,bytes=?,mtime_ns=?,meta=? WHERE path=?",
                            (digest,mode,json.dumps(entries,ensure_ascii=False),info.st_size,
                             info.st_mtime_ns,json.dumps(meta,ensure_ascii=False),name))
                _store_symbols(con, name, entries)
                count += 1
            if count:
                self._recount(con)
        return count

    def _recount(self, con):
        row = con.execute("SELECT data FROM scan_stats").fetchone()
        stats = json.loads(row[0]) if row else self._empty_stats()
        stats["updated"] = datetime.now(UTC).isoformat()
        stats.update(python=0, json=0, csv=0, functions=0, calls=0, errors=0)
        indexed = []
        for name, mode, payload in con.execute("SELECT path, mode, meta FROM files"):
            family = {".py":"python", ".csv":"csv", ".json":"json"}[Path(name).suffix.lower()]
            meta = json.loads(payload or "{}")
            stats[family] += 1
            stats["errors"] += int(mode == "오류")
            for field in ("functions", "calls"):
                stats[field] += meta.get(field, 0)
            indexed.append((name, family, mode, meta.get("uses_common", False), meta.get("facts", {})))
        common_patterns.rebuild(con)
        stats["projects"] = classify_projects(indexed)
        con.execute("UPDATE scan_stats SET data=?", (json.dumps(stats),))

    def forget(self):
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("PRAGMA secure_delete=ON")
            con.execute("DELETE FROM common_recipes")
            con.execute("DELETE FROM config")
            con.execute("DELETE FROM files")
            con.execute("DELETE FROM symbols")
            con.execute("DELETE FROM scan_stats")

    def scan(self, folder, progress=lambda _: None, cancelled=lambda: False, *,
             include_json=False, include_csv=False, max_bytes=LIMIT, allow_empty=False):
        if type(max_bytes) is not int or not 1 <= max_bytes <= LIMIT:
            raise ValueError(f"파일 크기 제한은 1~{LIMIT:,}바이트 정수여야 합니다.")
        folder = Path(folder).expanduser().absolute()
        if any(p.name.startswith(".") or linked(p) for p in (*reversed(folder.parents), folder)):
            raise ValueError("숨김 또는 링크 경로는 분석하지 않습니다.")
        root = folder.resolve(strict=True)
        if not root.is_dir() or root == Path(root.anchor):
            raise ValueError("드라이브 전체 대신 프로젝트 폴더를 선택하세요.")
        count = reused = errors = 0
        indexed = []
        stats = self._empty_stats()
        stats.update(include_json=bool(include_json), include_csv=bool(include_csv), max_bytes=max_bytes)
        formats = {".py": "python", ".json": "json", ".csv": "csv"}
        previous = self.root()
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("DELETE FROM config")
            con.execute("INSERT INTO config VALUES (?)", (str(root),))
            if root != previous:
                con.execute("DELETE FROM files")
                con.execute("DELETE FROM symbols")
            con.execute("UPDATE files SET generation=0")
            stored_map = {row[0]: row[1:] for row in con.execute(
                "SELECT path, mode, bytes, mtime_ns, meta, digest FROM files")}
            symbol_paths = {row[0] for row in con.execute("SELECT DISTINCT path FROM symbols")}

            def on_error(error):
                nonlocal errors
                if Path(error.filename) == root:
                    raise error
                errors += 1

            for base, dirs, files in os.walk(root, onerror=on_error):
                if cancelled():
                    raise InterruptedError("취소했습니다. 이전 색인을 유지합니다.")
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP
                                 and d.casefold() not in HEAVY and not (Path(base) == root and d.casefold() in {"dl", "site_guide", "checklist", "python_ai", "python_ui"}) and not linked(Path(base, d))
                                 and not Path(base, d, "pyvenv.cfg").is_file())
                for file in sorted(files):
                    path = Path(base, file)
                    family = formats.get(path.suffix.lower())
                    if not family or file.startswith(".") or linked(path):
                        continue
                    if cancelled():
                        raise InterruptedError("취소했습니다. 이전 색인을 유지합니다.")
                    if family != "python" and not stats["include_" + family]:
                        stats["disabled"] += 1
                        continue
                    name = path.relative_to(root).as_posix()
                    digest = ""
                    try:
                        info = path.stat()
                        size, mtime = info.st_size, info.st_mtime_ns
                        if size > max_bytes:
                            raise TooLarge("파일 크기 제한 초과")
                        stored = stored_map.get(name)
                        remembered = None
                        if (stored and stored[0] != "오류" and stored[1] == size and stored[2] == mtime
                                and stored[3] and stored[4]):
                            remembered = json.loads(stored[3])
                            if family == "python" and (not remembered.get("styled") or "recipes_v2" not in remembered):
                                remembered = None
                        if remembered is not None:
                            mode, meta = stored[0], remembered
                            con.execute("UPDATE files SET generation=1 WHERE path=?", (name,))
                            if name not in symbol_paths:
                                blob = con.execute("SELECT entries FROM files WHERE path=?", (name,)).fetchone()
                                if blob and blob[0]:
                                    _store_symbols(con, name, json.loads(blob[0]))
                                    symbol_paths.add(name)
                            reused += 1
                        else:
                            raw, digest = read_file(root, name, max_bytes, data=family != "python")
                            fresh = path.stat()
                            size, mtime = fresh.st_size, fresh.st_mtime_ns
                            cached_row = con.execute(
                                "SELECT entries, mode FROM files WHERE path=? AND digest=? AND mode!='오류'",
                                (name, digest)).fetchone()
                            previous_meta = json.loads(stored[3] or "{}") if stored else {}
                            recipes = {}
                            if cached_row:
                                entries, mode = json.loads(cached_row[0]), cached_row[1]
                                if family == "python" and ("recipes_v2" not in previous_meta or not previous_meta.get("styled")):
                                    mode, entries = analyze(raw, recipes)
                                    cached_row = None
                                else:
                                    reused += 1
                            elif family == "python":
                                mode, entries = analyze(raw, recipes)
                            else:
                                mode, entries = analyze_data(raw, family.upper())
                            meta = _file_meta(name, entries)
                            if family == "python":
                                meta["recipes_v2"] = previous_meta["recipes_v2"] if cached_row else recipes
                            payload = json.dumps(meta, ensure_ascii=False)
                            if cached_row:
                                con.execute("UPDATE files SET generation=1, bytes=?, mtime_ns=?, meta=? WHERE path=?",
                                            (size, mtime, payload, name))
                            else:
                                con.execute("""INSERT OR REPLACE INTO files
                                               (path, digest, mode, entries, generation, bytes, mtime_ns, meta)
                                               VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
                                            (name, digest, mode, json.dumps(entries, ensure_ascii=False),
                                             size, mtime, payload))
                            _store_symbols(con, name, entries)
                            symbol_paths.add(name)
                    except TooLarge:
                        stats["large"] += 1
                        continue
                    except (OSError, SyntaxError, ValueError, RecursionError, OverflowError, LookupError, csv.Error) as exc:
                        errors += 1
                        row = getattr(exc, "lineno", None) or 1
                        reason = ("Python 문법 오류" if isinstance(exc, SyntaxError) else
                                  str(exc) if type(exc) is ValueError else type(exc).__name__)
                        mode, entries = "오류", [("오류", reason[:80], row, row, "")]
                        meta = _file_meta(name, entries)
                        info = path.stat() if path.is_file() else None
                        con.execute("""INSERT OR REPLACE INTO files
                                       (path, digest, mode, entries, generation, bytes, mtime_ns, meta)
                                       VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
                                    (name, digest, mode, json.dumps(entries, ensure_ascii=False),
                                     info.st_size if info else -1, info.st_mtime_ns if info else -1,
                                     json.dumps(meta, ensure_ascii=False)))
                        _store_symbols(con, name, entries)
                        symbol_paths.add(name)
                    count += 1
                    indexed.append((name, family, mode, meta["uses_common"], meta["facts"]))
                    stats[family] += 1
                    stats["functions"] += meta["functions"]
                    stats["calls"] += meta["calls"]
                    if count == 1 or count % 25 == 0:
                        progress(count)
            if cancelled():
                raise InterruptedError("취소했습니다. 이전 색인을 유지합니다.")
            if not count and not allow_empty:
                raise ValueError("분석할 파일이 없습니다. 기존 색인은 유지했습니다.")
            con.execute("DELETE FROM symbols WHERE path IN (SELECT path FROM files WHERE generation=0)")
            con.execute("DELETE FROM files WHERE generation=0")
            common_patterns.rebuild(con)
            stats.update(errors=errors, reused=reused, projects=classify_projects(indexed),
                         updated=datetime.now(timezone.utc).isoformat())
            con.execute("DELETE FROM scan_stats")
            con.execute("INSERT INTO scan_stats VALUES (?)", (json.dumps(stats),))
        return count, reused, errors

    def python_file(self, name):
        if not isinstance(name, str) or not name.lower().endswith(".py"):
            raise ValueError("색인에 포함된 Python 파일만 열 수 있습니다.")
        with closing(sqlite3.connect(self.db)) as con:
            row = con.execute("SELECT mode, digest FROM files WHERE path=? AND digest!=''", (name,)).fetchone()
        if not row:
            raise ValueError("색인에 없는 파일입니다.")
        return Hit(name, row[0], "파일", row[0], 1, 1, "", row[1])

    def source(self, hit):
        root = self.root()
        if not root:
            raise ValueError("프로젝트를 먼저 분석하세요.")
        raw, digest = read_file(root, hit.path, self.stats()["max_bytes"])
        if digest != hit.digest:
            raise ValueError("원본이 변경되었습니다. 폴더를 다시 분석하세요.")
        return decode(raw)

    def symbols(self):
        with closing(sqlite3.connect(self.db)) as con:
            indexed = con.execute("SELECT 1 FROM symbols LIMIT 1").fetchone()
            if indexed:
                for path, mode, kind, name, line, end, context, digest in con.execute(
                    """SELECT s.path, f.mode, s.kind, s.name, s.line, s.end, s.context, f.digest
                       FROM symbols s JOIN files f ON f.path=s.path
                       WHERE f.digest!='' ORDER BY s.path, s.line, s.name"""
                ):
                    yield Hit(path, mode, kind, name, line, end, context, digest)
                return
            for path, digest, mode, data in con.execute(
                "SELECT path,digest,mode,entries FROM files WHERE digest!='' ORDER BY path"
            ):
                for kind, name, line, end, context in json.loads(data):
                    if kind in {"함수", "호출", "클래스"}:
                        yield Hit(path, mode, kind, name, line, end, context, digest)

    def _lookup_symbols(self, key, kind, mode, limit):
        """Name lookup without parsing every file's entry JSON."""
        import heapq
        escaped = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = """
            SELECT f.path, f.mode, s.kind, s.name, s.line, s.end, s.context, f.digest
            FROM symbols s JOIN files f ON f.path=s.path
            WHERE s.kind=? AND f.digest!='' AND lower(s.name) LIKE ? ESCAPE '\\'
        """
        params = [kind, f"%{escaped}%"]
        if mode:
            query += " AND instr(f.mode, ?) > 0"
            params.append(mode)
        scored = []
        with closing(sqlite3.connect(self.db)) as con:
            try:
                rows = con.execute(query, params)
            except sqlite3.OperationalError:
                return []
            for path, family, skind, name, line, end, context, digest in rows:
                symbol = name.casefold()
                last = symbol.rsplit(".", 1)[-1]
                if key == symbol or key == last:
                    score = 15
                elif key in symbol:
                    score = 8
                else:
                    continue
                score += {"함수": 3, "클래스": 2, "파일": 1}.get(skind, 0)
                scored.append((score, Hit(path, family, skind, name, line, end, context, digest)))
        if not scored:
            return []
        return [hit for _, hit in heapq.nlargest(limit, scored, key=lambda pair: pair[0])]

    def describe(self, hit, *, related=True):
        """Describe nearby declarations and calls in source order, not runtime order."""
        with closing(sqlite3.connect(self.db)) as con:
            row = con.execute("SELECT entries FROM files WHERE path=? AND digest=?",
                              (hit.path, hit.digest)).fetchone()
        answer = hit.explain()
        if not row:
            return answer
        entries = json.loads(row[0])
        if hit.kind in {"함수", "클래스", "파일"}:
            inside = [entry for entry in entries if hit.kind == "파일" or hit.line <= entry[2] <= hit.end]
            if hit.kind == "파일":
                fields = [entry[1] for entry in inside if entry[0] == "필드"]
                if fields:
                    answer += f"\n필드 {len(fields)}개: " + ", ".join(fields[:10])
                definitions = [entry[1] for entry in inside if entry[0] in {"함수", "클래스"}]
                if definitions:
                    answer += f"\n정의 {len(definitions)}개: " + ", ".join(definitions[:5])
            calls = sorted((line, name) for kind, name, line, _, context in inside
                           if kind == "호출" and (hit.kind != "함수" or context == hit.name))
            if calls:
                answer += "\n소스 순서: " + " → ".join(f"{name}({line}행)" for line, name in calls[:6])
        if related and hit.kind in {"함수", "호출"}:
            key = hit.name.split(".")[-1]
            related = self.search(key + (" 호출" if hit.kind == "함수" else " 정의"), limit=6)
            sites = [f"{item.path}:{item.line}" for item in related if item.name.split(".")[-1] == key]
            if sites:
                answer += ("\n같은 이름의 호출 위치: " if hit.kind == "함수" else "\n정의 후보: ") + ", ".join(sites[:3])
        return answer

    def search(self, query="", mode="", limit=100):
        import heapq
        q = re.sub(r"\s+", "", query.casefold())
        filename = q.endswith((".py", ".json", ".csv"))
        words = re.findall(r"[a-z_][a-z_0-9.]*", query.lower())
        groups = [(word,) for word in words if word != "py"]
        groups.extend(words for term, words in TERMS.items() if term in q)
        if "api" in q:
            groups.append(("requests.get", "httpx.get", "urlopen"))
        focus = ("오류" if "문법오류" in q or "분석실패" in q else
                 "검토" if "검토" in q or "개선" in q else
                 "호출" if re.search("호출|어디서|사용처|쓰는", q) else
                 "클래스" if "클래스" in q else "함수" if re.search("정의|함수목록", q) else "")
        korean = re.sub(r"내코드|프로젝트|내폴더|찾아줘|찾기|어디야|알려줘|보여줘|함수|구현|목록|검색", "", q)
        if not groups and not focus and korean:
            groups.append((korean,))
        if (len(words) == 1 and focus in {"함수", "호출"} and not filename
                and not any(term in q for term in TERMS)):
            found = self._lookup_symbols(words[0], focus, mode, limit)
            if found:
                return found

        def matches(con):
            for path, digest, family, entries in con.execute("SELECT path,digest,mode,entries FROM files ORDER BY path"):
                if mode and mode not in family:
                    continue
                basename = Path(path).name.casefold()
                if filename and query.strip().casefold() not in {basename, path.casefold()}:
                    continue
                for kind, name, line, end, context in json.loads(entries):
                    if filename:
                        if kind in {"파일", "오류"}:
                            yield 50, Hit(path, family, kind, name, line, end, context, digest)
                        continue
                    if q and kind == "필드":
                        field = re.sub(r"\s+", "", name.casefold())
                        if q in {field, field.rsplit(".", 1)[-1]}:
                            yield 40, Hit(path, family, kind, name, line, end, context, digest)
                            continue
                    if q and kind == "파일" and query.strip().casefold() == basename.rsplit(".", 1)[0]:
                        yield 35, Hit(path, family, kind, name, line, end, context, digest)
                        continue
                    if focus and kind != focus:
                        continue
                    if not groups and not focus and kind not in {"파일", "오류"}:
                        continue
                    symbol = name.casefold()
                    terms = path.casefold() + " " + family.casefold()
                    score = 0
                    for group in groups:
                        score += max(15 if key in {symbol, symbol.rsplit(".", 1)[-1]} else
                                     8 if key in symbol else 3 if key in terms else 0 for key in group)
                    if groups and not score:
                        continue
                    score += {"함수": 3, "클래스": 2, "파일": 1}.get(kind, 0)
                    if not focus and kind == "파일" and any(word == Path(path).name.lower() for word in words):
                        score += 30
                    yield score, Hit(path, family, kind, name, line, end, context, digest)

        with closing(sqlite3.connect(self.db)) as con:
            return [hit for _, hit in heapq.nlargest(limit, matches(con), key=lambda pair: pair[0])]
