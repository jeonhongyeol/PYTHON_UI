"""Static checks only. The candidate source is never executed."""
import ast
import shutil
import subprocess
import sys
import textwrap

from engine.patch import only_span_changed

BUILTINS = set(__builtins__) if isinstance(__builtins__, dict) else set(dir(__builtins__))


def validate(before, after, start=1, end=None, expect_name=None):
    checks = []
    try:
        tree = ast.parse(after)
        compile(after, "<검증>", "exec")
        checks.append({"name": "문법", "status": "통과"})
    except SyntaxError as exc:
        return {"ok": False, "checks": [{"name": "문법", "status": "실패", "detail": str(exc)}]}
    checks.append(_ruff(after))
    missing = undefined(tree)
    checks.append({"name": "이름", "status": "통과" if not missing else "실패", "detail": ",".join(missing)})
    interface = _interface(before, after, expect_name)
    checks.append(interface)
    end = len(before.splitlines()) if end is None else end
    preserved = only_span_changed(before, after, start, end)
    checks.append({"name": "보존", "status": "통과" if preserved else "실패"})
    ok = all(item["status"] == "통과" or item["status"] == "미실행" for item in checks)
    return {"ok": ok, "checks": checks}


def undefined(tree):
    imported, assigned, used = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            assigned.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            assigned.add(node.id)
        elif isinstance(node, ast.arg):
            assigned.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
    return sorted(name for name in used if name not in imported and name not in assigned and name not in BUILTINS)


def _interface(before, after, expect_name):
    if not expect_name:
        return {"name": "인터페이스", "status": "미실행"}
    old, new = _find(before, expect_name), _find(after, expect_name)
    if old is None or new is None or type(old) is not type(new):
        return {"name": "인터페이스", "status": "실패", "detail": "함수 형태가 달라졌습니다."}
    same = ast.dump(old.args) == ast.dump(new.args) and old.name == new.name
    return {"name": "인터페이스", "status": "통과" if same else "실패"}


def _find(source, qualname):
    name = qualname.split(".")[-1]
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    found = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    return found[-1] if found else None


def _ruff(source):
    if not shutil.which("ruff"):
        return {"name": "Ruff", "status": "미실행"}
    try:
        result = subprocess.run(["ruff", "check", "--isolated", "--target-version", f"py{sys.version_info.major}{sys.version_info.minor}", "--select", "E9,F63,F7,F82", "--no-cache", "-"], input=source, text=True, encoding="utf-8",
                                capture_output=True, timeout=8, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {"name": "Ruff", "status": "미실행"}
    return {"name": "Ruff", "status": "통과" if result.returncode == 0 else "실패", "detail": (result.stdout or "")[:300]}


def changed_span(before, after):
    old, new = before.splitlines(), after.splitlines()
    start = 1
    while start <= len(old) and start <= len(new) and old[start - 1] == new[start - 1]:
        start += 1
    return start, len(old)
