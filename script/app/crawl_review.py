"""Offline AST inspection. No imports from or execution of the inspected program."""
import ast
import re
from dataclasses import dataclass

from app.source_parse import parse_source


@dataclass(frozen=True)
class Finding:
    row: int
    message: str
    request: str = ""


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


class Program:
    def __init__(self, source):
        self.tree = parse_source(source)
        self.data = source.encode()
        self.starts = [0] + [m.end() for m in re.finditer(b"\n", self.data)]
        self.aliases = {}
        self.modes = set()
        self.calls = []
        self.assignments = {}
        self.findings = []
        self._collect()
        nodes = list(ast.walk(self.tree))
        self.attributes = {dotted(n) for n in nodes if isinstance(n, ast.Attribute) and n.attr == "status_code"}
        self.contexts = {item.context_expr for n in nodes if isinstance(n, ast.With) for item in n.items}
        self.names = {name for _, name in self.calls}
        self.inspect()

    def _collect(self):
        """Resolve an alias only where it is visible. A later import or assignment does not rewrite earlier calls."""
        stack = [{}]
        in_class = False

        def shadow_name(name):
            if any(name in scope for scope in stack):
                stack[-1][name] = None

        def shadow_target(node):
            if isinstance(node, ast.Name):
                shadow_name(node.id)
            elif isinstance(node, (ast.Tuple, ast.List)):
                for item in node.elts:
                    shadow_target(item)
            elif isinstance(node, ast.Starred):
                shadow_target(node.value)

        def resolve(node):
            first, dot, suffix = dotted(node).partition(".")
            for scope in reversed(stack):
                if first in scope:
                    target = scope[first]
                    return first + dot + suffix if target is None else target + dot + suffix
            return first + dot + suffix

        def bind(node):
            if in_class:
                return
            for item in node.names:
                if item.name == "*":
                    continue
                key = item.asname or item.name.split(".")[0]
                if isinstance(node, ast.ImportFrom):
                    if node.level or not node.module:
                        continue
                    target = f"{node.module}.{item.name}"
                else:
                    target = item.name if item.asname else item.name.split(".")[0]
                stack[-1][key] = target
                self.aliases[key] = target

        program = self

        class Collector(ast.NodeVisitor):
            def visit_FunctionDef(self, node):
                nonlocal in_class
                for decorator in node.decorator_list:
                    self.visit(decorator)
                previous = in_class
                in_class = False
                stack.append({})
                arguments = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
                if node.args.vararg:
                    arguments.append(node.args.vararg)
                if node.args.kwarg:
                    arguments.append(node.args.kwarg)
                for argument in arguments:
                    shadow_name(argument.arg)
                for statement in node.body:
                    self.visit(statement)
                stack.pop()
                in_class = previous

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_ClassDef(self, node):
                nonlocal in_class
                for base in node.bases:
                    self.visit(base)
                previous = in_class
                in_class = True
                for statement in node.body:
                    self.visit(statement)
                in_class = previous

            def visit_Import(self, node):
                bind(node)

            def visit_ImportFrom(self, node):
                bind(node)

            def visit_Assign(self, node):
                self.visit(node.value)
                if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    program.assignments[node.value] = node
                for target in node.targets:
                    shadow_target(target)

            def visit_AnnAssign(self, node):
                if node.value:
                    self.visit(node.value)
                shadow_target(node.target)

            def visit_For(self, node):
                self.visit(node.iter)
                shadow_target(node.target)
                for statement in node.body:
                    self.visit(statement)
                for statement in node.orelse:
                    self.visit(statement)

            def visit_With(self, node):
                for item in node.items:
                    self.visit(item.context_expr)
                    if item.optional_vars:
                        shadow_target(item.optional_vars)
                for statement in node.body:
                    self.visit(statement)

            def visit_ExceptHandler(self, node):
                if node.type:
                    self.visit(node.type)
                if node.name:
                    shadow_name(node.name)
                for statement in node.body:
                    self.visit(statement)

            def visit_Call(self, node):
                program.calls.append((node, resolve(node.func)))
                self.generic_visit(node)

        Collector().visit(self.tree)
        self.calls.sort(key=lambda pair: (pair[0].lineno, pair[0].col_offset))

    def resolve(self, node):
        first, dot, suffix = dotted(node).partition(".")
        return self.aliases.get(first, first) + dot + suffix

    def inspect(self):
        roots = {v.split(".")[0] for v in self.aliases.values()}
        if roots & {"requests", "httpx", "aiohttp"} or any(
            name.startswith("urllib.request.") for name in self.names
        ):
            self.modes.add("API")
        if roots & {"selenium", "das_common"}:
            self.modes.add("Selenium")
        has_quit = any(n.endswith(".quit") for n in self.names)
        for call, name in self.calls:
            keys = {kw.arg: kw.value for kw in call.keywords}
            row = call.lineno
            if name == "requests.get":
                self.modes.add("API")
                timeout = keys.get("timeout")
                if timeout is None or isinstance(timeout, ast.Constant) and timeout.value is None:
                    self.findings.append(Finding(row, "GET 대기 제한이 없습니다. 응답이 지연되면 작업이 멈출 수 있습니다.",
                                                 "API 타임아웃 15초로 변경"))
                assignment = self.assignments.get(call)
                if assignment:
                    var = assignment.targets[0].id
                    if f"{var}.raise_for_status" not in self.names and f"{var}.status_code" not in self.attributes:
                        self.findings.append(Finding(row, "본문 처리 전에 HTTP 오류를 확인하세요.", "응답 상태 검사 추가"))
                verify = keys.get("verify")
                if isinstance(verify, ast.Constant) and verify.value is False:
                    self.findings.append(Finding(row, "TLS 인증서 검증이 꺼져 있습니다.", "인증서 검증 켜기"))
            elif name.endswith(".json") and "API" in self.modes:
                self.findings.append(Finding(row, "JSON 응답이 빈 본문이나 HTML이면 변환에 실패합니다. 응답 형식을 확인하세요."))
            elif name in ("selenium.webdriver.Chrome", "webdriver.Chrome"):
                self.modes.add("Selenium")
                if call not in self.contexts and not has_quit:
                    self.findings.append(Finding(row, "브라우저 종료 처리가 보이지 않습니다. with 또는 finally에서 종료하세요."))
            elif name.endswith(".find_element") and "Selenium" in self.modes and name.startswith("driver."):
                self.findings.append(Finding(row, "즉시 조회는 로딩 중 실패할 수 있습니다. 공통 함수의 대기 조건을 확인하세요."))
            elif name == "time.sleep" and "Selenium" in self.modes:
                self.findings.append(Finding(row, "고정 대기는 화면 상태를 반영하지 않습니다. 요소 표시·사라짐 조건으로 바꾸세요."))
            elif name.endswith(".to_csv") and "index" not in keys:
                self.findings.append(Finding(row, "기본 설정은 행 번호도 저장합니다.", "CSV 인덱스 빼줘"))
            elif name.endswith(".to_csv") and "encoding" not in keys:
                self.findings.append(Finding(row, "엑셀에서 한글이 깨지면 UTF-8 BOM으로 저장하세요.", "CSV 인코딩을 utf-8-sig로 변경"))
        self.findings.sort(key=lambda x: x.row)

    def summary(self):
        mode = " + ".join(sorted(self.modes)) or "일반 Python"
        lines = [f"{mode}   ·   함수 호출 {len(self.calls)}개   ·   검토 의견 {len(self.findings)}개"]
        steps = []
        for call, name in self.calls:
            if name and (name.startswith(("requests.", "bot.", "driver.", "das_common."))
                         or name.endswith((".json", ".to_csv", ".read_csv", ".raise_for_status", ".Chrome"))):
                steps.append(f"{call.lineno}행 {name}")
        if steps:
            lines.append("소스 순서: " + " → ".join(steps[:12]) + (" …" if len(steps) > 12 else ""))
        for issue in self.findings[:30]:
            lines.append(f"{issue.row}행  {issue.message}" + (f"  →  {issue.request}" if issue.request else ""))
        if not self.findings:
            lines.append("등록된 검사 규칙에서 지적할 사항이 없습니다. 실제 동작을 보장하지는 않습니다.")
        return "\n".join(lines)

    def start(self, node):
        return self.starts[node.lineno-1] + node.col_offset

    def end(self, node):
        return self.starts[node.end_lineno-1] + node.end_col_offset

    def keyword_edit(self, call, key, value):
        for arg in call.keywords:
            if arg.arg == key:
                return self.start(arg.value), self.end(arg.value), value
        if any(arg.arg is None for arg in call.keywords):
            raise ValueError("**옵션은 자동 변경하지 않습니다. 중복 여부를 확인하세요.")
        args = [*call.args, *call.keywords]
        if not args:
            pos = self.end(call)-1
            return pos, pos, f"{key}={value}"
        pos = max(self.end(arg) for arg in args)
        return pos, pos, f", {key}={value}"

    def modify(self, request):
        q = re.sub(r"\s+", "", request.lower())
        target = re.search(r"(\d+)행", q)
        edits = []
        for call, name in self.calls:
            if target and int(target[1]) != call.lineno:
                continue
            if re.search("타임아웃|timeout|대기", q):
                seconds = re.search(r"(\d+)초", q)
                if not seconds or not 1 <= int(seconds[1]) <= 120:
                    raise ValueError("1~120초로 입력하세요. 예: API 타임아웃 15초로 변경")
                value = str(int(seconds[1]))
                if name == "requests.get" and not re.search("selenium|셀레|셀리", q):
                    edits.append(self.keyword_edit(call, "timeout", value))
                elif "api" not in q and name in ("selenium.webdriver.support.ui.WebDriverWait", "WebDriverWait",
                                                 "selenium.webdriver.support.wait.WebDriverWait"):
                    if len(call.args) >= 2:
                        arg = call.args[1]
                        edits.append((self.start(arg), self.end(arg), value))
                    else:
                        edits.append(self.keyword_edit(call, "timeout", value))
                elif "api" not in q and name == "dict" and call in self.assignments and (
                    self.assignments[call].targets[0].id == "wait" and "Selenium" in self.modes
                ):
                    edits.append(self.keyword_edit(call, "timeout", value))
            elif re.search("상태검사|상태코드|raise_for_status", q) and name == "requests.get":
                stmt = self.assignments.get(call)
                if not stmt:
                    continue
                var = stmt.targets[0].id
                if var + ".raise_for_status" in self.names:
                    continue
                prefix = self.data[self.starts[stmt.lineno-1]:self.start(stmt)].decode()
                tail = self.data[self.end(stmt):].split(b"\n", 1)[0].strip()
                if prefix.strip() or (tail and not tail.startswith(b"#")):
                    raise ValueError("GET 할당문을 별도 줄에 작성한 후 다시 시도하세요.")
                pos = self.end(stmt) + len(self.data[self.end(stmt):].split(b"\n", 1)[0])
                edits.append((pos, pos, f"\n{prefix}{var}.raise_for_status()"))
            elif "인증서검증켜" in q and name == "requests.get":
                if any(kw.arg == "verify" and isinstance(kw.value, ast.Constant)
                       and kw.value.value is False for kw in call.keywords):
                    edits.append(self.keyword_edit(call, "verify", "True"))
            elif "선택자" in q and name.startswith(("bot.", "driver.")):
                parts = re.findall(r"""['"“]([^'"”]+)['"”]""", request)
                if len(parts) != 2:
                    raise ValueError("예: 선택자 '#old'를 '#new'로 변경")
                if len(call.args) >= 2 and dotted(call.args[0]).endswith(".CSS_SELECTOR"):
                    arg = call.args[1]
                    if isinstance(arg, ast.Constant) and arg.value == parts[0]:
                        edits.append((self.start(arg), self.end(arg), repr(parts[1])))
        if not edits:
            raise ValueError("변경 가능한 호출이 없습니다. 예시나 분석 결과의 수정 요청을 확인하세요.")
        data = self.data
        for start, end, text in sorted(edits, reverse=True):
            data = data[:start] + text.encode() + data[end:]
        result = data.decode()
        compile(result, "<수정안>", "exec")
        return result
