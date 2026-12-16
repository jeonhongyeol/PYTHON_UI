"""Cached current-file symbol retrieval. No model training or source execution."""
import ast
import hashlib
import re
import threading
from collections import OrderedDict

from engine.long_input import cost


class SourceIndex:
    def __init__(self):
        self.cache = OrderedDict()
        self.lock = threading.Lock()

    def sync(self, path, source):
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        with self.lock:
            previous = self.cache.get(path)
            if previous and previous["digest"] == digest:
                self.cache.move_to_end(path)
                return previous, True
            lines = source.split("\n")
            offsets = [0]
            for line in lines[:-1]:
                offsets.append(offsets[-1] + len(line) + 1)
            definitions, imports = [], []
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError, RecursionError):
                tree = None
            if tree:
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                        definitions.append((node.name, start, node.end_lineno))
                for node in tree.body:
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        imports.append((node.lineno, node.end_lineno))
            entry = {"digest": digest, "source": source, "lines": lines,
                     "offsets": offsets, "definitions": definitions, "imports": imports}
            self.cache[path] = entry
            self.cache.move_to_end(path)
            while len(self.cache) > 20:
                self.cache.popitem(last=False)
            return entry, False

    def retrieve(self, path, source, question, cursor, context):
        entry, reused = self.sync(path, source)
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
        # Explicit requested line takes priority over named symbols and cursor.
        match = re.search(r"(?<!\d)(\d{1,7})\s*(?:~|–|-)\s*(\d{1,7})\s*(?:행|라인|줄)", question)
        single = re.search(r"(?<!\d)(\d{1,7})\s*(?:행|라인|줄)|\bline\s+(\d{1,7})\b", question, re.I)
        reason = "커서 주변"
        anchor = cursor
        if match:
            first, last = map(int, match.groups())
            if not 1 <= first <= last <= count:
                raise ValueError("질문에 지정한 행 범위가 현재 파일을 벗어납니다.")
            reason, anchor = "지정 행 범위", first
        else:
            if single:
                anchor = int(single.group(1) or single.group(2))
                if not 1 <= anchor <= count:
                    raise ValueError("질문에 지정한 행이 현재 파일을 벗어납니다.")
                reason = "지정 행"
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
        if not match and cost(source[slice(*region(first, last))]) > budget:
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
        references = []
        names = set(re.findall(r"\b[^\W\d]\w*\b", source[lo:hi]))
        # Imports and referenced helper definitions from the current revision only.
        for name, a, b in [("", a, b) for a,b in entry["imports"]] + definitions:
            if name and name not in names:
                continue
            if not (b < first or a > last):
                continue
            start, end = region(a, b)
            item = {"start_line": a, "end_line": b, "code": source[start:end]}
            if cost([*references, item]) <= min(1400, context // 2):
                references.append(item)
        status = f"빠른 코드 검색 · {reason} · {first}~{last}행 / 전체 {count}행 · " + ("색인 재사용" if reused else "현재 원문 색인 갱신")
        if requested != (first,last):
            status += " · 큰 함수 일부(커서 주변)"
        return (lo, hi), references, status
