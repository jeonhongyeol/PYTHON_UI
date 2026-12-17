"""Read the workspace's actual common API without importing or executing it."""
import ast
import hashlib
import re
import tokenize
from pathlib import Path

from engine.journal import safe
from engine.project_guide import safe_path
from app.chrome_policy import preference

TOPICS = (
    (r"클릭|click", ("click_element",)),
    (r"입력|send_keys|set_input", ("set_input_value", "send_keys_to_element")),
    (r"드롭다운|콤보|select|선택", ("select_dropdown_by_text", "select_dropdown_by_value")),
    (r"다운로드|file_save|파일\s*저장", ("file_save", "wait_for_download_completion")),
    (r"대기|로딩|wait", ("wait_for_page_load", "wait_for_element_to_disappear")),
    (r"요소|element|xpath|selector", ("find_element", "find_elements")),
    (r"오늘|당일|금일", ("is_file_downloaded_today", "is_any_file_downloaded_today")),
    (r"로그|logging", ("setup_common_logging",)),
    (r"재시도|retry", ("retry_function",)),
)
SELENIUM = re.compile(r"selenium|셀리늄|셀레늄|셀레니움|크롬|webdriver|das_common|검증용", re.I)

def signature(node, bound=False):
    args = node.args
    names = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(names) - len(args.defaults)) + list(args.defaults)
    result = []
    for i, (arg, default) in enumerate(zip(names, defaults)):
        if not (bound and i == 0 and arg.arg in {"self", "cls"}):
            result.append(arg.arg + ("=…" if default is not None else ""))
        if args.posonlyargs and i == len(args.posonlyargs)-1 and result:
            result.append("/")
    if args.vararg:
        result.append("*" + args.vararg.arg)
    elif args.kwonlyargs:
        result.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        result.append(arg.arg + ("=…" if default is not None else ""))
    if args.kwarg:
        result.append("**" + args.kwarg.arg)
    return "(" + ", ".join(result) + ")"

BUNDLED = Path(__file__).resolve().parents[1] / "das_common.py"


def contract_candidates(root):
    """Project files only. Another machine /das directory is not a candidate."""
    if root is None:
        return []
    base = Path(root)
    found = [base / "VALID" / "das_common.py"]
    if base.name.lower() != "das":
        found.append(base / "das" / "VALID" / "das_common.py")
    return found


def contract_source(root=None):
    """Prefer the project's VALID/das_common.py. The bundled copy is example mode."""
    for path in contract_candidates(root):
        try:
            path = safe_path(Path(root), path.relative_to(Path(root)))
            if not path.is_file() or path.stat().st_size > 1024**2:
                continue
            return path, "valid"
        except (OSError, ValueError, RuntimeError):
            continue
    return BUNDLED, "script"


class CommonContract:
    def __init__(self, root):
        self.root = Path(root)
        self.digest = None
        self.path = None
        self.origin = "root"
        self.rows = {}

    def load(self, role="PY"):
        try:
            if role == "VALID":
                path, origin = contract_source(self.root)
            else:
                path, origin = safe_path(self.root, "das_common.py"), "root"
            self.origin = origin
            if not path.is_file() or path.stat().st_size > 1024**2:
                self.rows, self.digest, self.path = {}, None, path
                return {}
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if digest == self.digest and self.path == path:
                return self.rows
            with tokenize.open(path) as stream:
                tree = ast.parse(stream.read())
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                return {}
            rows = {}
            for cls in tree.body:
                if not isinstance(cls, ast.ClassDef) or cls.name != "das_common":
                    continue
                for fn in cls.body:
                    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if fn.name.startswith("_") and fn.name != "__init__":
                        continue
                    decorators = {ast.unparse(d) for d in fn.decorator_list}
                    if "property" in decorators:
                        continue
                    if fn.name in rows:
                        return {}
                    rows[fn.name] = (signature(fn, "staticmethod" not in decorators), fn.lineno)
            self.digest, self.path, self.rows = digest, path, rows
            return rows
        except (OSError, ValueError, SyntaxError, UnicodeError, RecursionError):
            self.digest, self.path, self.rows = None, None, {}
            return {}

    def suggest(self, question, source="", role="PY"):
        if not preference(question):
            return None
        text = question + "\n" + source[:2000]
        rows = self.load(role)
        if not rows:
            return None
        names = []
        for pattern, methods in TOPICS:
            if re.search(pattern, question, re.I):
                names.extend(methods)
        names.extend(n for n in rows if n != "__init__" and re.search(r"\b"+re.escape(n)+r"\b", question))
        selenium = bool(SELENIUM.search(text) or role == "VALID")
        if selenium:
            names = ["__init__", *names]
            if len(names) == 1:
                names.extend(("wait_for_page_load", "find_element", "click_element"))
        elif not re.search(r"das_common|공통\s*(?:함수|모듈)", question, re.I):
            names = [n for n in names if n in {"is_file_downloaded_today", "is_any_file_downloaded_today", "setup_common_logging", "retry_function"}]
        names = [n for n in dict.fromkeys(names) if n in rows][:5]
        if not names:
            return None
        if role == "VALID" and self.origin == "script":
            heading = "script/das_common.py 정의입니다. VALID/das_common.py는 없습니다."
        elif role == "VALID" and self.origin == "valid":
            heading = "VALID/das_common.py 실제 정의 (… = 기본값 있음; 호출에 …를 복사하지 말 것)"
        else:
            heading = "das_common.py 실제 정의 (… = 기본값 있음; 호출에 …를 복사하지 말 것)"
        lines = [heading]
        for name in names:
            sig, line = rows[name]
            lines.append(f"{'das_common' if name == '__init__' else name}{sig} · {line}행")
        example = "\n".join(lines)
        if not safe(example):
            return None
        return {"call": "das_common 실제 정의", "example": example, "local": True, "contract": True}
