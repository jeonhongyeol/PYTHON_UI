"""Retrieve small, verified examples of conventions shared by project folders."""

import ast
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path, PurePosixPath

from app import body_samples, common_patterns
from app.crawl_review import dotted

from engine.journal import safe
from engine.knowledge import check

from app.source_parse import parse_source

CALENDAR = re.compile(
    r"오늘|어제|금일|전일|당일|날짜|일자|생성일|수정일|today|strftime|mtime|birthtime|\bday\b",
    re.IGNORECASE,
)
ELAPSED = re.compile(
    r"경과|타임아웃|timeout|지난\s*\d+\s*시간|최근\s*\d+\s*시간|\d+\s*(초|시간)\s*(이내|동안|전|간격|이상)|소요\s*시간",
    re.IGNORECASE,
)
IGNORE = re.compile(
    r"기존\s*(?:방식|스타일|코드|관례).{0,8}(?:제외|무시|쓰지|따르지)|표준\s*라이브러리만|공통\s*(?:함수|모듈|코드).{0,6}(?:제외|쓰지|없이|사용하지|무시)"
)
GROUPS = [
    (r"파일|저장|다운로드|존재", "exists isfile is_file glob makedirs mkdir listdir"),
    (r"csv|데이터프레임|판다스|pandas", "read_csv to_csv read_table dataframe"),
    (r"중복", "drop_duplicates duplicated"),
    (r"병합|합치", "concat merge join"),
    (r"예외처리|네트워크|시간 초과|Timeout|ConnectionError|HTTPError|상태 코드", "raise_for_status retry request get post exception warning"),
    (r"요청|입수|크롤|API|수집|재시도", "get post request session fetch retry"),
    (r"파싱|html|셀렉터", "beautifulsoup select select_one find_all"),
    (r"로그|로깅", "info warning error exception basicconfig"),
    (r"json", "json loads dumps load dump read_json"),
    (r"sql|쿼리", "read_sql read_sql_query execute executemany"),
]
DATE_NAMES = ["day", "today", "get_day", "get_today", "get_date", "now", "strftime"]
FILE_NAMES = [
    "is_file_downloaded_today",
    "is_any_file_downloaded_today",
    "is_today",
    "is_file_today",
    "check_file_today",
    "getmtime",
    "getctime",
    "fromtimestamp",
]


def topics(question, source):
    if IGNORE.search(question):
        return []
    groups = []
    if CALENDAR.search(question) and not ELAPSED.search(question):
        if re.search("파일|다운로드|수정일|생성일|mtime", question):
            groups.append(set(FILE_NAMES))
        groups.append(set(DATE_NAMES))
    for pattern, names in GROUPS:
        if re.search(pattern, question, re.IGNORECASE):
            groups.append(set(names.split()))
    explicit = set(re.findall(r"\b([A-Za-z_]\w{2,50})\s*\(", question[:4000])[:16])
    if explicit:
        groups.insert(0, {n.casefold() for n in explicit})
    if not groups:
        calls = re.findall(r"\b([A-Za-z_]\w{2,50})\s*\(", source[:3000])
        names = {
            n.casefold()
            for n in calls[:15]
            if n not in {"print", "str", "len", "range", "int", "list", "dict", "set"}
        }
        if names:
            groups.append(names)
    if ELAPSED.search(question):
        groups = [g - set(DATE_NAMES + FILE_NAMES) for g in groups]
    return groups[:4]


def call_rows(tree):
    """Canonicalize imported aliases but keep the actual spelling in the sample."""
    imports = {}
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if isinstance(node, ast.ImportFrom):
                    imports[alias.asname or alias.name] = (
                        f"{node.module or ''}.{alias.name}"
                    )
                else:
                    imports[alias.asname or alias.name.split(".")[0]] = (
                        alias.name if alias.asname else alias.name.split(".")[0]
                    )
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = dotted(node.func)
            head, sep, tail = name.partition(".")
            key = imports.get(head, head) + sep + tail
            if name and len(key) <= 160:
                found[key] = min(node.lineno, found.get(key, node.lineno))
    return found


def example(source, line, name):
    """Only copy the matched expression and its actual import, never a whole function."""
    tree = parse_source(source)
    matches = [
        n for n in ast.walk(tree) if isinstance(n, ast.Call) and n.lineno == line
    ]
    for call in matches:
        spelling = dotted(call.func)
        head, sep, tail = spelling.partition(".")
        origin = ""
        qualified = spelling
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if (alias.asname or alias.name.split(".")[0]) == head:
                        original = alias.name
                        if isinstance(node, ast.ImportFrom):
                            original = f"{node.module or ''}.{original}"
                        elif not alias.asname:
                            original = original.split(".")[0]
                        qualified = original + sep + tail
                        origin = ast.unparse(node)
        if name not in (qualified, spelling):
            continue
        expr = call
        for ancestor in ast.walk(tree):
            if (
                isinstance(ancestor, (ast.Assign, ast.Return, ast.If, ast.Compare))
                and ancestor.lineno == line
            ):
                candidate = ancestor.test if isinstance(ancestor, ast.If) else ancestor
                if any(child is call for child in ast.walk(candidate)):
                    expr = candidate
                    break
        code = ast.unparse(expr)
        if len(code) > 220 or len(origin) > 125 or not safe(code):
            continue
        if re.search(
            r"(?i)https?://|[A-Z]:[\\/]|password|secret|api.?key|token|cookie|authorization|\b\d{7,}\b",
            code,
        ):
            continue
        if any(
            isinstance(n, ast.Constant)
            and isinstance(n.value, (bytes, str))
            and len(n.value) > 36
            for n in ast.walk(expr)
        ):
            continue
        check(origin + "\n" + code)

        def argument(node):
            if isinstance(node, ast.Constant):
                return ("literal", repr(node.value))
            return type(node).__name__

        signature = (
            tuple(map(argument, call.args)),
            tuple(sorted((k.arg or "**", argument(k.value)) for k in call.keywords)),
        )
        return signature, (origin + "\n" + code).strip()
    return None


class ProjectStyle:
    def __init__(self, catalogue, index, read, root):
        self.root = root
        self.catalogue = catalogue
        self.index = index
        self.read = read
        self.cache = {}
        self.recipe_cache = {}
        from engine.common_contract import CommonContract
        self.common_contract = CommonContract(root)

    @staticmethod
    def stamp(path):
        try:
            stat = Path(path).stat()
            return stat.st_mtime_ns, stat.st_size
        except OSError:
            return None

    def candidates(self, role):
        db = self.catalogue.db
        revision = tuple(self.stamp(str(db) + suffix) for suffix in ("", "-wal"))
        cached = self.recipe_cache.get(role)
        if cached and cached[0] == revision:
            return cached[1]
        items = common_patterns.catalogue(db, role)
        self.recipe_cache[role] = revision, items
        return items

    def suggest(self, question, source, path):
        from engine.edit_policy import local_csv, local_date
        if source and not IGNORE.search(question):
            if CALENDAR.search(question) and not ELAPSED.search(question):
                local = local_date(source)
                if local:
                    return [{"call":local,"local":True,"example":local}]
            if local_csv(question, source):
                return []
        from engine.learning_domain import code_reference
        from app.chrome_policy import preference
        if (path and not code_reference(path)) or IGNORE.search(question) or not preference(question):
            return []
        role = common_patterns.scope(path)[0] or ('VALID' if re.search(r'\bvalid\b|검증용', question, re.I) else 'PY')
        contract = self.common_contract.suggest(question, source, role)
        if contract:
            return [contract]
        row = self.recipe(question, source, path)
        if row:
            return [row]
        from engine.request_style import compatible

        if compatible(question, source, ()) is not None:
            return []
        return self.lookup(question, source, path)

    def recipe(self, question, source, path):
        if (
            IGNORE.search(question)
            or CALENDAR.search(question)
            and not re.search("변환|범위", question)
        ):
            return None
        role = common_patterns.scope(path)[0] or (
            "VALID" if re.search(r"\bvalid\b|검증", question, re.IGNORECASE) else "PY"
        )
        try:
            from engine.request_style import compatible

            items = self.candidates(role)
            constrained = compatible(question, source, items)
            if constrained is not None:
                if not constrained:
                    return None
                items = constrained
                question += " " + items[0]["key"]
            agency = common_patterns.scope(path)[1]
            row = common_patterns.choose(items, question, agency)
        except sqlite3.Error:
            return None
        if not row:
            return None
        key = row["key"]
        example = body_samples.adapt(row["direct"], source)
        return {
            "call": "코드 샘플 · " + role + " · " + key,
            "agencies": row["agencies"],
            "files": row["files"],
            "example": example,
        }

    def lookup(self, question, source="", path=""):
        groups = topics(question, source)
        if not any(groups):
            return []
        revision = tuple(
            self.stamp(str(db) + suffix)
            for db in (self.index.db, self.catalogue.db)
            for suffix in ("", "-wal")
        )
        calendar = bool(CALENDAR.search(question))
        role = common_patterns.scope(path)[0] or (
            "VALID" if re.search(r"\bvalid\b|검증", question, re.IGNORECASE) else "PY"
        )
        agency = common_patterns.scope(path)[1]
        key = (revision, calendar, role, agency, tuple(map(frozenset, groups)))
        cached = self.cache.get(key)
        if cached:
            result, files = cached
            if all(self.stamp(path) == stamp for path, stamp in files.items()):
                return result
        files = {}
        result = self._lookup(groups, calendar, files, role, agency)
        if result:
            if len(self.cache) >= 32:
                self.cache.clear()
            self.cache[key] = result, files
        return result

    def _lookup(self, groups, calendar, files, role, agency):
        names = set().union(*groups)
        candidates = defaultdict(dict)
        # Saved editor revisions take precedence over the older training snapshot.
        synced = set()
        try:
            with closing(sqlite3.connect(self.index.db, timeout=0.2)) as db:
                synced = {
                    row[0]
                    for row in db.execute("SELECT DISTINCT path FROM project_calls")
                }
                markers = ",".join("?" for _ in names)
                for path, name, line in db.execute(
                    f"SELECT path,name,line FROM project_calls WHERE leaf IN ({markers})",
                    tuple(names),
                ):
                    candidates[name][path] = line
            with closing(sqlite3.connect(self.catalogue.db, timeout=0.2)) as db:
                # Resolve matching names once, then use symbols_kind_name to retrieve only those calls.
                matching = [
                    name
                    for (name,) in db.execute(
                        "SELECT DISTINCT name FROM symbols WHERE kind='호출'"
                    )
                    if name.rsplit(".", 1)[-1].casefold() in names
                ]
                if matching:
                    selected = matching[:80]
                    slots = ",".join("?" for _ in selected)
                    for name, path, line in db.execute(
                        f"SELECT name,path,min(line) FROM symbols WHERE kind='호출' AND name IN ({slots}) GROUP BY name,path",
                        selected,
                    ):
                        if path not in synced:
                            candidates[name][path] = line
        except (sqlite3.Error, OSError):
            return []
        from engine.learning_domain import code_reference

        candidates = {
            name: {
                path: line
                for path, line in paths.items()
                if code_reference(path)
                and path.split("/")[-1].lower() != "pynote_common.py"
                and (common_patterns.scope(path)[0] or "PY") == role
            }
            for name, paths in candidates.items()
        }
        ranked = []
        for name, paths in candidates.items():
            paths = {
                path: line
                for path, line in paths.items()
                if path.replace("\\", "/").split("/")[0].casefold() != "dl"
            }
            if len(paths) < 2:
                continue
            folders = len({str(PurePosixPath(p).parent) for p in paths})
            leaf = name.rsplit(".", 1)[-1].casefold()
            priority = next(i for i, g in enumerate(groups) if leaf in g)
            agencies = {common_patterns.scope(path)[1] for path in paths}
            ranked.append(
                (
                    priority,
                    not (agency and agency in agencies),
                    -len(agencies),
                    -len(paths),
                    -folders,
                    name,
                )
            )
        result = []
        tried = set()
        reads = {}
        for group, _, _, count, dirs, name in sorted(ranked):
            if group in tried:
                continue
            # Sample across different directories before taking a second file
            # in any one directory. Treat variable renames as the same call shape.
            ordered = sorted(
                candidates[name].items(),
                key=lambda pair: (common_patterns.scope(pair[0])[1] != agency, pair[0]),
            )
            first = {}
            for item in ordered:
                first.setdefault(common_patterns.scope(item[0])[1], item)
            samples = list(dict.fromkeys([*first.values(), *ordered]))[:4]
            votes = Counter()
            examples = {}
            for path, line in samples:
                if path not in reads and len(reads) >= 8:
                    break
                try:
                    if path not in reads:
                        reads[path] = self.read(path)
                        if reads[path]:
                            file = self.root / path
                            files[file] = self.stamp(file)
                    text = reads[path]
                    sample = example(text, line, name) if text else None
                except (SyntaxError, ValueError, OSError, RecursionError):
                    continue
                if not sample:
                    continue
                shape, code = sample
                if calendar and re.search(r"\b(?:8600|86400)\b|time\.time\(", code):
                    continue
                votes[shape] += 1
                examples.setdefault(shape, code)
            if votes.total() < 2:
                continue
            code = examples[votes.most_common(1)[0][0]]
            result.append(
                {"call": name, "folders": -dirs, "files": -count, "example": code}
            )
            tried.add(group)
            if len(result) >= 2:
                break
        return result
