"""Cached current-file symbol retrieval. No model training or source execution."""
import ast
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import PurePosixPath
import re
import threading
from collections import OrderedDict

from engine.long_input import cost

from app.source_parse import parse_source


def question_lines(question):
    """Recognize explicit row labels or leading numeric edit requests only."""
    if not isinstance(question, str):
        return None
    question = question.split("참고 실행 오류 로그 (데이터):", 1)[0]
    patterns = (
        r"(?<![\w.])(\d{1,7})\s*(?:행|라인|줄)?\s*(?:~|–|—|-|부터)\s*(\d{1,7})\s*(?:행|라인|줄)(?:까지)?",
        r"(?:라인|행|줄|lines?\b)\s*(\d{1,7})\s*(?:~|–|—|-|부터)\s*(\d{1,7})(?:\s*(?:행|라인|줄|까지))*",
        r"^\s*(\d{1,7})\s*(?:~|–|—|-)\s*(\d{1,7})(?=\s*(?:$|수정|변경|고쳐|설명|분석|검토|추가|삭제|개선|:))",
        r"(?<![\w.])(\d{1,7})\s*(?:행|라인|줄)",
        r"(?:라인|행|줄|line\b)\s*(\d{1,7})(?![\d.])",
        r"^\s*(\d{1,7})(?=\s*(?:$|수정|변경|고쳐|설명|분석|검토|추가|삭제|개선|:))",
    )
    for pattern in patterns:
        match = re.search(pattern, question, re.I)
        if match:
            values = tuple(map(int, match.groups()))
            return values if len(values) == 2 else (values[0], values[0])
    return None


class SourceIndex:
    """Persist symbol metadata for verified saved revisions, never draft source."""
    def __init__(self, db=None):
        self.db = db
        self.cache = OrderedDict()
        self.lock = threading.RLock()
        self.storage_error = False
        if db is not None:
            try:
                with closing(sqlite3.connect(db)) as con, con:
                    con.execute("""CREATE TABLE IF NOT EXISTS source_symbols
                        (path TEXT PRIMARY KEY, digest TEXT NOT NULL, metadata TEXT NOT NULL)""")
                    con.executescript("""
                        CREATE TABLE IF NOT EXISTS project_calls(
                            path TEXT NOT NULL, name TEXT NOT NULL, line INTEGER NOT NULL,
                            leaf TEXT NOT NULL, PRIMARY KEY(path,name));
                        CREATE INDEX IF NOT EXISTS project_calls_leaf ON project_calls(leaf);
                        CREATE TRIGGER IF NOT EXISTS forget_project_calls AFTER DELETE ON source_symbols
                        BEGIN DELETE FROM project_calls WHERE path=OLD.path; END;
                    """)
            except (OSError, sqlite3.Error):
                self.storage_error = True

    @staticmethod
    def analyze(source):
        definitions, imports, bindings, assignments, headers = [], [], [], [], {}
        try:
            tree = parse_source(source)
        except (SyntaxError, ValueError, RecursionError):
            tree = None
        if tree:
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                    definitions.append((node.name, start, node.end_lineno))
                    headers[str(start)] = max(node.lineno, node.body[0].lineno - 1)
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = []
                    for alias in node.names:
                        if isinstance(node, ast.Import):
                            local = alias.asname or alias.name.split(".")[0]
                            module = alias.name if alias.asname else local
                            member = ""
                            level = 0
                        else:
                            local = alias.asname or alias.name
                            module = node.module or ""
                            member = alias.name
                            level = node.level
                        names.append(local)
                        if member != "*":
                            bindings.append((local, module, member, level, node.lineno))
                    imports.append((node.lineno, node.end_lineno, names))
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    names = [t.id for t in targets if isinstance(t, ast.Name)]
                    if names:
                        assignments.append((node.lineno, node.end_lineno, names))
        from engine.project_style import call_rows
        return {"calls": call_rows(tree) if tree else {}, "definitions": definitions, "imports": imports, "bindings": bindings,
                "assignments": assignments, "headers": headers, "parsed": tree is not None}

    def sync(self, path, source, *, persist=False):
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        path = path.replace("\\", "/")
        key = (path, digest)
        with self.lock:
            previous = self.cache.get(key)
            reused = previous is not None
            if previous is not None:
                self.cache.move_to_end(key)
                metadata = previous["metadata"]
            else:
                metadata = None
                if persist and self.db is not None:
                    try:
                        with closing(sqlite3.connect(self.db)) as con:
                            row = con.execute("SELECT metadata FROM source_symbols WHERE path=? AND digest=?",
                                              (path, digest)).fetchone()
                        if row:
                            metadata = json.loads(row[0])
                            if not isinstance(metadata, dict) or not {"calls", "definitions", "imports", "bindings", "assignments", "headers", "parsed"} <= metadata.keys():
                                metadata = None
                    except (OSError, sqlite3.Error, ValueError, TypeError):
                        self.storage_error = True
                reused = metadata is not None
                if metadata is None:
                    metadata = self.analyze(source)
                lines = source.split("\n")
                offsets = [0]
                for line in lines[:-1]:
                    offsets.append(offsets[-1] + len(line) + 1)
                previous = {"digest": digest, "lines": lines, "offsets": offsets,
                            "metadata": metadata, **metadata}
                # Large full-file edits must not retain 20 whole versions of a long file.
                # Estimate text and per-line overhead separately from persisted symbols.
                previous["cache_weight"] = len(source) * 4 + len(lines) * 128
                self.cache[key] = previous
                while len(self.cache) > 20 or sum(
                    entry["cache_weight"] for entry in self.cache.values()
                ) > 16 * 1024**2:
                    self.cache.popitem(last=False)
            if persist and self.db is not None:
                try:
                    with closing(sqlite3.connect(self.db)) as con, con:
                        # Same digest needs no disk write. Drafts never enter this table.
                        changed = con.execute("""INSERT INTO source_symbols(path,digest,metadata) VALUES (?,?,?)
                            ON CONFLICT(path) DO UPDATE SET digest=excluded.digest,metadata=excluded.metadata
                            WHERE source_symbols.digest != excluded.digest OR source_symbols.metadata != excluded.metadata""",
                            (path, digest, json.dumps(metadata, ensure_ascii=False)))
                        if changed.rowcount:
                            con.execute("DELETE FROM project_calls WHERE path=?", (path,))
                            # An empty marker supersedes stale training rows even after the last call is removed.
                            con.executemany("INSERT INTO project_calls VALUES (?,?,?,?)",
                                            ((path, name, line, name.rsplit(".", 1)[-1].casefold())
                                             for name, line in (metadata["calls"] or {"": 0}).items()))
                    self.storage_error = False
                except (OSError, sqlite3.Error):
                    self.storage_error = True
            return previous, reused

    def clear(self):
        with self.lock:
            self.cache.clear()
            if self.db is not None:
                with closing(sqlite3.connect(self.db)) as con, con:
                    con.execute("DELETE FROM source_symbols")

    def forget_missing(self, paths):
        return self.prune_deleted(lambda name: name not in paths)

    def prune_deleted(self, missing):
        with self.lock:
            removed = {key[0] for key in self.cache if missing(key[0])}
            if self.db is not None:
                try:
                    with closing(sqlite3.connect(self.db)) as con, con:
                        removed.update(row[0] for row in con.execute("SELECT path FROM source_symbols")
                                       if missing(row[0]))
                        con.executemany("DELETE FROM source_symbols WHERE path=?", [(p,) for p in removed])
                except (OSError, sqlite3.Error):
                    self.storage_error = True
            for key in list(self.cache):
                if key[0] in removed:
                    del self.cache[key]
            return removed

    @staticmethod
    def text_at(source, entry, first, last):
        offsets = entry["offsets"]
        return source[offsets[first - 1]:offsets[last] if last < len(offsets) else len(source)]

    @staticmethod
    def visible_import(entry, line, first, last):
        owners = [(a, b) for _, a, b in entry["definitions"] if a <= line <= b]
        if not owners:
            return True
        a, b = min(owners, key=lambda item: item[1] - item[0])
        return not (b < first or a > last)

    def known_module_paths(self, module):
        """Fallback for explicitly imported modules in a previously synced tree."""
        if self.db is None:
            return []
        suffix = "/".join(module.split("."))
        endings = (suffix + ".py", suffix + "/__init__.py")
        try:
            with closing(sqlite3.connect(self.db)) as con:
                rows = con.execute("SELECT path FROM source_symbols")
                return [path for (path,) in rows if any(path == e or path.endswith("/" + e) for e in endings)]
        except (OSError, sqlite3.Error):
            return []

    def dependency_refs(self, path, source, entry, target, first, last, load, budget):
        """Resolve only explicitly imported local modules; never import/execute them."""
        if load is None or budget < 180:
            return []
        result, seen, loaded_cache = [], set(), {}
        names = set(re.findall(r"\b[^\W\d]\w*\b", target))
        parent = PurePosixPath(path.replace("\\", "/")).parent
        for local, module, member, level, line in entry["bindings"]:
            if local not in names or not self.visible_import(entry, line, first, last):
                continue
            if member:
                wanted = {member}
            else:
                wanted = set(re.findall(r"\b" + re.escape(local) + r"\s*\.\s*(\w+)", target))
            if not wanted or len(wanted) > 12:
                continue
            if level:
                if level > len(parent.parts) + 1:
                    continue
                base = parent
                for _ in range(level - 1):
                    base = base.parent
                roots = [base]
            else:
                roots = list(dict.fromkeys([parent, PurePosixPath(".")]))
            if not module and member:
                module, member = member, ""
                wanted = set(re.findall(r"\b" + re.escape(local) + r"\s*\.\s*(\w+)", target))
            if not module or not wanted or not all(p.isidentifier() for p in module.split(".")):
                continue
            candidates = set()
            for root in roots:
                stem = root.joinpath(*module.split("."))
                candidates.update([str(stem.with_suffix(".py")), str(stem / "__init__.py")])
            loaded = []
            for candidate in sorted(candidates):
                if candidate == path:
                    continue
                if candidate not in loaded_cache:
                    loaded_cache[candidate] = load(candidate)
                value = loaded_cache[candidate]
                if value is not None:
                    loaded.append((candidate, value))
            if not loaded and not level:
                extra = [p for p in self.known_module_paths(module) if p not in candidates and p != path]
                # Re-read each known candidate; deleted/stale rows cannot supply source.
                if len(extra) <= 12:
                    for candidate in extra:
                        if candidate not in loaded_cache:
                            loaded_cache[candidate] = load(candidate)
                        value = loaded_cache[candidate]
                        if value is not None:
                            loaded.append((candidate, value))
            # Ambiguous imports are not guessed.
            if len(loaded) != 1:
                continue
            candidate, code = loaded[0]
            dep, _ = self.sync(candidate, code, persist=True)
            for name in sorted(wanted):
                if (candidate, name) in seen:
                    continue
                seen.add((candidate, name))
                matches = [(n, a, b) for n, a, b in dep["definitions"] if n == name]
                matches.extend((name, a, b) for a, b, targets in dep["assignments"] if name in targets)
                if len(matches) != 1:
                    continue
                _, a, b = matches[0]
                item = {"path": candidate, "start_line": a, "end_line": b,
                        "code": self.text_at(code, dep, a, b), "reference": "로컬 import 후보 · 실행 경로 미검증"}
                from engine.journal import safe
                if not safe(item["code"]):
                    continue
                if cost([*result, item]) > budget:
                    if str(a) not in dep["headers"]:
                        continue
                    b = dep["headers"].get(str(a), a)
                    item = {"path": candidate, "start_line": a, "end_line": b,
                            "code": self.text_at(code, dep, a, b), "partial": "정의 헤더만",
                            "reference": "로컬 import 후보 · 실행 경로 미검증"}
                if cost([*result, item]) <= budget:
                    result.append(item)
        return result

    def retrieve(self, path, source, question, cursor, context, *, persist=False, load=None):
        entry, reused = self.sync(path, source, persist=persist)
        lines, offsets, definitions = entry["lines"], entry["offsets"], entry["definitions"]
        count = len(lines)
        if type(cursor) is not int or not 1 <= cursor <= count:
            raise ValueError("현재 커서 행 번호를 다시 확인하세요.")
        def region(first, last):
            start = offsets[first - 1]
            end = offsets[last] if last < count else len(source)
            return start, end
        def containing(line):
            matches = [d for d in definitions if d[1] <= line <= d[2]]
            return min(matches, key=lambda d: d[2] - d[1]) if matches else None
        # Explicit row requests are exact editable ranges. Neighboring code
        # remains read-only; never widen a user's single-line edit to a function.
        requested_lines = question_lines(question)
        reason = "커서 주변"
        anchor = cursor
        if requested_lines:
            first, last = requested_lines
            if not 1 <= first <= last <= count:
                raise ValueError("질문에 지정한 행 범위가 현재 파일을 벗어납니다.")
            reason, anchor = "지정 행" if first == last else "지정 행 범위", first
        else:
            terms = set(re.findall(r"\b[^\W\d]\w*\b", question))
            named = [d for d in definitions if d[0] in terms]
            if named:
                exact = [d for d in named if d[1] <= cursor <= d[2]]
                if len(named) != 1 and len(exact) != 1:
                    raise ValueError("여러 함수가 일치합니다. 함수의 행 번호를 지정하거나 전체 코드 모드를 사용하세요.")
                chosen = exact[0] if len(exact) == 1 else named[0]
                anchor, reason = chosen[1], "함수·클래스 이름"
            owner = containing(anchor)
            if owner:
                first, last = owner[1], owner[2]
            else:
                first, last = max(1, anchor - 8), min(count, anchor + 8)
        # A huge function gets a bounded neighborhood, not an unmarked truncation.
        requested = (first, last)
        budget = max(512, context * 2)
        if not requested_lines and cost(source[slice(*region(first, last))]) > budget:
            # Binary search an inclusive line radius around the requested row.
            # Do not repeatedly encode a large function one row at a time.
            left, right = 0, max(anchor - first, last - anchor)
            best = (anchor, anchor)
            while left <= right:
                middle = (left + right) // 2
                a, b = max(first, anchor - middle), min(last, anchor + middle)
                if cost(source[slice(*region(a, b))]) <= budget:
                    best = (a, b)
                    left = middle + 1
                else:
                    right = middle - 1
            first, last = best
        lo, hi = region(first, last)
        if not source[lo:hi].strip():
            raise ValueError("관련 코드가 없습니다. 코드가 있는 행을 선택하세요.")
        from engine.code_context import selection_context
        references = selection_context(source, (lo, hi), min(700, context // 4)) if requested_lines else []
        target = source[lo:hi]
        lookup_text = target + "\n" + question
        names = set(re.findall(r"\b[^\W\d]\w*\b", lookup_text))
        # Include related imports and global assignments, not every import.
        ref_budget = min(1800, context // 2)
        local_budget = min(900, ref_budget)
        def include(a, b, partial=None):
            if not (b < first or a > last):
                return
            item = {"start_line": a, "end_line": b, "code": self.text_at(source, entry, a, b)}
            if partial:
                item["partial"] = partial
            if any(ref["start_line"] <= a and b <= ref["end_line"] for ref in references):
                return
            if cost([*references, item]) <= local_budget and item not in references:
                references.append(item)
        for a, b, aliases in [*entry["imports"], *entry["assignments"]]:
            if not self.visible_import(entry, a, first, last):
                continue
            if names.intersection(aliases) or "*" in aliases:
                include(a, b)
        for name, a, b in definitions:
            if name in names:
                include(a, b)
            elif a < first <= b:
                include(a, entry["headers"].get(str(a), a), "상위 정의 헤더")
        remaining = max(0, ref_budget - cost(references))
        references.extend(self.dependency_refs(path, source, entry, lookup_text, first, last, load, remaining))
        status = f"빠른 코드 검색 · {reason} · {first}~{last}행 / 전체 {count}행 · " + ("색인 재사용" if reused else "현재 원문 색인 갱신")
        if persist and self.storage_error:
            status += " · DB 오류: 메모리 색인 사용"
        if not entry["parsed"]:
            status += " · 문법 오류: 행 기준 검색"
        if any("path" in ref for ref in references):
            status += " · 관련 모듈 정의 포함"
        if requested != (first,last):
            status += " · 큰 함수 일부(커서 주변)"
        return (lo, hi), references, status
