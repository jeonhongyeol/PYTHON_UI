"""Small, non-executable examples from repeated function bodies."""

import ast
import hashlib
import re
from copy import deepcopy
from textwrap import dedent

from app.source_parse import parse_source


class Mask(ast.NodeTransformer):
    def __init__(self):
        self.values = {}

    def visit_Constant(self, node):
        if node.value is None or isinstance(node.value, bool):
            return node
        name = self.values.setdefault(
            (type(node.value), node.value), f"sample_value_{len(self.values) + 1}"
        )
        return ast.Name(id=name, ctx=ast.Load())


def blocks(tree, calls):
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for i, stmt in enumerate(fn.body):
            if not isinstance(
                stmt, (ast.Assign, ast.Expr, ast.If, ast.For, ast.Return)
            ):
                continue
            if stmt.end_lineno - stmt.lineno > 7:
                continue
            nodes = list(ast.walk(stmt))
            anchor = next((n for n in nodes if isinstance(n, ast.Call)), None)
            if not anchor:
                continue
            name = calls.get(id(anchor), "")
            if not name or "pynote_common" in name:
                continue
            if name.startswith(("df.", "dataframe.")):
                name = "frame." + name.split(".", 1)[1]
            chunk = [stmt]
            bound = {
                n.id
                for n in nodes
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            }
            for line in fn.body[i + 1 : i + 4]:
                if (
                    not isinstance(line, (ast.Assign, ast.Expr, ast.Return))
                    or line.end_lineno - stmt.lineno > 7
                ):
                    break
                used = list(ast.walk(line))
                if not any(
                    isinstance(n, ast.Name)
                    and isinstance(n.ctx, ast.Load)
                    and n.id in bound
                    for n in used
                ):
                    break
                chunk.append(line)
                bound.update(
                    n.id
                    for n in used
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
                )
            block = ast.Module(body=chunk, type_ignores=[])
            unsafe = (
                ast.Import,
                ast.ImportFrom,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.JoinedStr,
                ast.Global,
                ast.Nonlocal,
                ast.Yield,
                ast.Await,
            )
            if any(
                isinstance(n, unsafe)
                or isinstance(n, ast.Name)
                and n.id.startswith("sample_value_")
                for n in ast.walk(block)
            ):
                continue
            try:
                masked = Mask().visit(deepcopy(block))
                code = ast.unparse(masked)
                if len(code) > 420 or "pynote_common" in code:
                    continue
                parse_source(code)
                names = {}
                for n in ast.walk(masked):
                    if isinstance(n, ast.Name) and not n.id.startswith("sample_value_"):
                        n.id = names.setdefault(n.id, f"v{len(names)}")
                shape = hashlib.sha256(ast.dump(masked).encode()).hexdigest()
            except (SyntaxError, ValueError, RecursionError):
                continue
            yield "body:" + shape + ":" + name, (stmt.lineno, code)


def adapt(code, source):
    """Map matching call arguments and result only when unambiguous."""
    if not source.strip():
        return code
    try:
        tree = parse_source(code)
        current = parse_source(dedent(source))

        def anchors(t):
            return [
                (n.targets[0], n.value)
                for n in ast.walk(t)
                if isinstance(n, ast.Assign)
                and len(n.targets) == 1
                and isinstance(n.value, ast.Call)
            ]

        pairs = anchors(tree)
        if not pairs:
            return code
        target, call = pairs[0]
        same = [
            (lhs, rhs)
            for lhs, rhs in anchors(current)
            if ast.unparse(rhs.func) == ast.unparse(call.func)
        ]
        if len(same) != 1:
            return code
        lhs, rhs = same[0]
        kw = {k.arg: k.value for k in rhs.keywords if k.arg}
        mapping = {}
        for old, new in [
            (target, lhs),
            *zip(call.args, rhs.args, strict=False),
            *((k.value, kw.get(k.arg)) for k in call.keywords),
        ]:
            if (
                isinstance(old, ast.Name)
                and isinstance(new, ast.Name)
                and mapping.setdefault(old.id, new.id) != new.id
            ):
                return code
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        if len({mapping.get(x, x) for x in names}) != len(names):
            return code
        for n in ast.walk(tree):
            if isinstance(n, ast.Name):
                n.id = mapping.get(n.id, n.id)
        return ast.unparse(tree)
    except (SyntaxError, ValueError, RecursionError):
        return code


def matches(name, question):
    token = name.split(".")[-1]
    return bool(
        re.search(
            r"(?<![a-z0-9_])" + re.escape(token) + r"(?![a-z0-9_])",
            question,
            re.IGNORECASE,
        )
    )


def enclosing_function(source, line):
    """Return the exact source of the innermost function covering a learned row."""
    tree = parse_source(source)
    functions = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.lineno <= line <= node.end_lineno
    ]
    if not functions:
        return None
    fn = min(functions, key=lambda node: node.end_lineno - node.lineno)
    start = min([fn.lineno, *(item.lineno for item in fn.decorator_list)])
    code = "".join(source.splitlines(keepends=True)[start - 1:fn.end_lineno])
    return {"name": fn.name, "start": start, "end": fn.end_lineno, "code": code}
