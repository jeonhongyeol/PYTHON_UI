"""Bounded, read-only context around an exact editor selection."""
import ast
import re

from engine.long_input import cost

from app.source_parse import parse_source


def selection_bounds(base, selected, selection):
    """Translate browser UTF-16 offsets to Python string positions."""
    left, right = selection.get("from"), selection.get("to")
    raw = base.encode("utf-16-le")
    if type(left) is not int or type(right) is not int or not 0 <= left < right <= len(raw) // 2:
        raise ValueError("선택 위치를 다시 지정해 주세요.")
    try:
        before = raw[:left * 2].decode("utf-16-le")
        actual = raw[left * 2:right * 2].decode("utf-16-le")
    except UnicodeError as exc:
        raise ValueError("선택 문자 경계가 올바르지 않습니다.") from exc
    if actual != selected:
        raise ValueError("선택 이후 원문이 바뀌었습니다. 다시 선택해 주세요.")
    return len(before), len(before) + len(actual)


def prepare_context(source):
    try:
        tree = parse_source(source)
    except (SyntaxError, ValueError, RecursionError):
        tree = None
    return source.splitlines(keepends=True), tree


def selection_context(source, bounds, budget=1800, *, prepared=None):
    """Return exact neighboring lines and relevant definitions, not generated summaries.

    Do not repeat the selected lines; the selection is sent separately.
    Context is never an editable target. No source is executed.
    """
    if budget < 160:
        return []
    lo, hi = bounds
    lines, tree = prepared or prepare_context(source)
    start = source.count("\n", 0, lo) + 1
    end = source.count("\n", 0, max(lo, hi - 1)) + 1
    selected = set(range(start, end + 1))
    chosen = set()
    names = set(re.findall(r"\b[^\W\d]\w*\b", source[lo:hi]))
    owner = None
    if tree:
        containers = [node for node in ast.walk(tree)
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and node.lineno <= start and node.end_lineno >= end]
        if containers:
            owner = min(containers, key=lambda node: node.end_lineno - node.lineno)
    lower, upper = (owner.lineno, owner.end_lineno) if owner else (max(1, start - 8), min(len(lines), end + 6))

    def blocks(indices):
        groups = []
        for n in sorted(indices):
            if groups and groups[-1][-1] == n - 1:
                groups[-1].append(n)
            else:
                groups.append([n])
        return [{"start_line": group[0], "end_line": group[-1],
                 "code": "".join(lines[n - 1] for n in group)} for group in groups]

    def include(indices):
        candidates = {n for n in indices if 1 <= n <= len(lines) and n not in selected}
        if cost(blocks(chosen | candidates)) <= budget:
            chosen.update(candidates)

    if owner:
        # Definition header plus nearby statements; keep complete multiline headers.
        first_body = owner.body[0].lineno if owner.body else owner.lineno + 1
        include(range(owner.lineno, max(owner.lineno + 1, first_body)))
    if tree:
        # Resolve only unambiguous direct bindings in the enclosing scope.
        # Never borrow a variable from a different function or conditional branch.
        scope = owner.body if owner else tree.body
        shadowed = set()
        if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = owner.args
            shadowed.update(a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs])
        assignments = {}
        for node in scope:
            if node.lineno >= start:
                break
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        assignments[target.id] = node
        for name in sorted(names & assignments.keys()):
            node = assignments[name]
            shadowed.add(name)
            include(range(node.lineno, node.end_lineno + 1))
            names.update(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
        functions = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.setdefault(node.name, []).append(node)
        for name in sorted((names - shadowed) & functions.keys()):
            if len(functions[name]) != 1:
                continue
            node = functions[name][0]
            if node is owner or node.lineno <= end and node.end_lineno >= start:
                continue
            include(range(node.lineno, min(node.end_lineno + 1, max(node.lineno+1, node.body[0].lineno))))
            if node.end_lineno - node.lineno < 12:
                include(range(node.lineno, node.end_lineno + 1))
    for distance in range(1, 9):
        include([start - distance] if start - distance >= lower else [])
        include([end + distance] if end + distance <= upper else [])
    if tree:
        # Include module imports referenced by the selected code or its enclosing context.
        names.update(re.findall(r"\b[^\W\d]\w*\b", "".join(lines[n-1] for n in chosen)))
        names.difference_update(shadowed)
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                aliases = {alias.asname or alias.name.split(".")[0] for alias in node.names}
                if names & aliases or "*" in aliases:
                    include(range(node.lineno, node.end_lineno + 1))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.lineno < start:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id in names for t in targets):
                    include(range(node.lineno, node.end_lineno + 1))
    return blocks(chosen)
