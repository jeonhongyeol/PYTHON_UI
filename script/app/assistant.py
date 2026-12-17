"""Project-specific completion and conversation, based solely on local syntax."""
import ast
import re
from bisect import bisect_left
from difflib import get_close_matches
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.crawl_review import Program, dotted
from app.project import TERMS, Hit

from app.source_parse import parse_source

CALL_TARGET = re.compile(r"(?<![\w.])([^\W\d]\w*(?:\.[^\W\d]\w*)*)\(")
PY_PATH = re.compile(r"(?<![\w/.-])(?:[\w.-]+/)*[\w.-]+\.py(?![a-zA-Z0-9_])")


@dataclass(frozen=True)
class Candidate:
    text: str
    reference: str
    uses: int


def position(hit):
    return f"{hit.path}:{hit.line}"


def call_at(catalogue, hit):
    program = Program(catalogue.source(hit))
    for call, name in program.calls:
        if call.lineno == hit.line and name == hit.name:
            return call
    return None


def skeleton(call):
    """Reuse names, not literal values, from observed calls."""
    if not call:
        return "()"
    def placeholder(arg, fallback):
        if isinstance(arg, ast.Name):
            return arg.id
        if isinstance(arg, ast.Attribute) and dotted(arg).startswith("By."):
            return dotted(arg)
        return fallback
    args = [placeholder(arg, f"arg{i}") for i, arg in enumerate(call.args, 1)]
    args.extend(f"{kw.arg}={placeholder(kw.value, kw.arg)}" for kw in call.keywords if kw.arg)
    return "(" + ", ".join(args) + ")"


def as_call(signature):
    """Turn a definition signature into arguments that can be inserted as a call."""
    if not (signature.startswith("(") and signature.endswith(")")):
        return "()"
    keyword = False
    rendered = []
    for part in (item.strip() for item in signature[1:-1].split(",")):
        if part in {"", "/"}:
            continue
        if part == "*":
            keyword = True
            continue
        if not part.isidentifier():
            return "()"
        rendered.append(f"{part}={part}" if keyword else part)
    return "(" + ", ".join(rendered) + ")"


def request_imports(source):
    """Use unambiguous top-level requests bindings from the destination."""
    if "requests" not in source:
        return {}
    try:
        tree = parse_source(source.rstrip() + ("_" if source.rstrip().endswith(".") else ""))
    except (SyntaxError, ValueError, RecursionError):
        return {}
    bound = {}
    blocked = set()
    top_level = set(tree.body)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for item in node.names:
                key = item.asname or item.name.split(".")[0]
                if node not in top_level or key in bound:
                    blocked.add(key)
                if isinstance(node, ast.Import) and item.name == "requests":
                    bound[key] = "requests"
                elif isinstance(node, ast.ImportFrom) and node.module == "requests" and not node.level:
                    bound[key] = "requests." + item.name
                else:
                    blocked.add(key)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            blocked.add(node.id)
        elif isinstance(node, ast.arg):
            blocked.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            blocked.add(node.name)
    return {k: v for k, v in bound.items() if k not in blocked and k.isidentifier()}


class LocalAssistant:
    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.focus = None
        self.definitions = defaultdict(list)
        self.calls = defaultdict(list)
        self.by_receiver = defaultdict(set)
        self.signatures = {}
        self.qualified = defaultdict(list)
        shared = {}

        def reuse(text):
            return shared.setdefault(text, text)

        for hit in catalogue.symbols():
            hit = Hit(reuse(hit.path), reuse(hit.mode), hit.kind, reuse(hit.name),
                      hit.line, hit.end, hit.context, hit.digest)
            name = hit.name.split(".")[-1]
            if "." in hit.name:
                self.qualified[hit.name].append(hit)
            if hit.kind == "호출":
                self.calls[name].append(hit)
                self.by_receiver[hit.name.rpartition(".")[0]].add(name)
            else:
                self.definitions[name].append(hit)
        self._names = sorted((name for name in set(self.definitions) | set(self.calls) if not name.startswith("__")),
                             key=str.lower)
        self._folded = [name.lower() for name in self._names]

    def names_starting(self, fragment):
        if not fragment:
            return self._names
        key = fragment.lower()
        start = bisect_left(self._folded, key)
        return self._names[start:bisect_left(self._folded, key + "\uffff")]

    def complete(self, prefix, source="", limit=15):
        receiver, _, fragment = prefix.rpartition(".")
        imports = request_imports(source)
        receiver = imports.get(receiver, receiver)
        # Use local assignments/with bindings to disambiguate same-name methods.
        types = set()
        if receiver:
            key = re.escape(receiver)
            types.update(re.findall(rf"\b{key}\s*=\s*(\w+)\(", source))
            types.update(re.findall(rf"\bwith\s+(\w+)\(.*?\)\s+as\s+{key}\b", source))
        choices = []
        programs = {}
        for name in self.names_starting(fragment):
            definitions = self.definitions.get(name, [])
            calls = self.calls.get(name, [])
            related = [h for h in calls if h.name.rpartition(".")[0] == receiver]
            matches = [h for h in definitions if h.name.rpartition(".")[0] in types]
            if receiver and not (matches or related):
                continue
            if not receiver and not (definitions or related):
                continue
            targets = matches or (definitions if len(definitions) == 1 else []) or related or definitions
            if receiver == "requests" and related:
                targets = related
            score = (bool(matches), bool(related), len(related), len(calls), name == fragment)
            choices.append((score, name, targets[0], len(calls)))
        results = []
        if not receiver and fragment:
            for alias, target in imports.items():
                if not alias.startswith(fragment) or target not in self.qualified:
                    continue
                _, sites = self.evidence(target)
                if not sites:
                    continue
                try:
                    signature = skeleton(call_at(self.catalogue, sites[0]))
                except (OSError, ValueError, SyntaxError):
                    continue
                results.append(Candidate(alias + signature, position(sites[0]), len(sites)))
                if len(results) >= limit:
                    return results
        for _, name, hit, count in sorted(choices, key=lambda c: (c[0], c[1]), reverse=True)[:limit]:
            signature = as_call(hit.context) if hit.kind == "함수" else "()"
            if hit.kind == "호출":
                try:
                    signature = self._signature(hit, programs)
                except (OSError, ValueError, SyntaxError):
                    continue
            results.append(Candidate(name + signature, position(hit), count))
        return results[:limit]

    def _signature(self, hit, programs):
        """Parse each source file once per completion, then reuse the call shape."""
        if hit in self.signatures:
            return self.signatures[hit]
        key = (hit.path, hit.digest)
        program = programs.get(key)
        if program is None:
            program = Program(self.catalogue.source(hit))
            programs[key] = program
        call = next((node for node, name in program.calls if node.lineno == hit.line and name == hit.name), None)
        self.signatures[hit] = skeleton(call)
        return self.signatures[hit]

    def evidence(self, name):
        if "::" in name:
            path, name = name.rsplit("::", 1)
            defs, calls = self.evidence(name)
            def scoped(hits):
                return [h for h in hits if h.path == path or
                        ("/" not in path and h.path.rsplit("/", 1)[-1] == path)]
            return scoped(defs), scoped(calls)
        if "." in name:
            hits = self.qualified.get(name, ())
            return ([h for h in hits if h.kind != "호출"],
                    [h for h in hits if h.kind == "호출"])
        return self.definitions.get(name, []), self.calls.get(name, [])

    def missing_target(self, query):
        """An explicit unknown symbol must not inherit a previous answer."""
        called = CALL_TARGET.search(query)
        if called:
            target = called[1]
        elif re.search("함수|메서드|정의|호출|인자|매개변수|사용처|어디서", query):
            names = re.findall(r"(?<![.#\w])[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*",
                               re.sub("[가-힣]", " ", PY_PATH.sub(" ", query)))
            names = [n for n in names if n.lower() not in {
                "api", "selenium", "pandas", "python", "json", "csv", "html", "css", "xpath"
            } and not n.endswith((".py", ".json", ".csv"))]
            if len(names) != 1:
                return None
            target = names[0]
        else:
            return None
        if not any(self.evidence(target)):
            return target

    def resolve(self, query):
        """Locate explicit names first; pronouns inherit the previous symbol."""
        path = PY_PATH.search(query)
        if path:
            rest = PY_PATH.sub(" ", query).strip()
            if not rest:
                return None
            name = self._resolve(rest)
            if name:
                return path[0] + "::" + name.rsplit("::", 1)[-1]
            return None
        return self._resolve(query)

    def _resolve(self, query):
        if self.missing_target(query):
            return None
        called = CALL_TARGET.search(query)
        if called:
            return called[1]
        quoted = re.search(r"""['"“`]([\w.]+)['"”`]""", query)
        if quoted and any(self.evidence(quoted[1])):
            return quoted[1]
        q = query.lower().replace(" ", "")
        stripped = re.sub(r"""['"“][^'"”]*['"”]|(?<!\w)[.#][a-zA-Z_][\w-]*""", "", query)
        explicit = re.findall(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", re.sub("[가-힣]", " ", stripped))
        for name in reversed(explicit):
            if "." in name:
                if name in self.qualified:
                    return name
                if name.rsplit(".", 1)[1] in self.calls or name.rsplit(".", 1)[1] in self.definitions:
                    return None
        for name in reversed(explicit):
            if name in self.definitions or name in self.calls:
                return name
        for term, aliases in TERMS.items():
            if term in q:
                for alias in sorted(aliases, key=len, reverse=True):
                    if alias in self.definitions or alias in self.calls:
                        return alias
        if "api" in q and "get" in self.calls:
            return next((key for key in ("requests.get", "httpx.get") if key in self.qualified), None)
        if not self.focus or explicit:
            return None
        ordinal = re.match(r"^(?:후보)?(?:(\d+)번(?:째)?|(첫|두|세|네|다섯|여섯|일곱|여덟)번째)", q)
        if ordinal:
            defs, _ = self.evidence(self.focus)
            words = ("첫", "두", "세", "네", "다섯", "여섯", "일곱", "여덟")
            number = int(ordinal[1]) if ordinal[1] else words.index(ordinal[2]) + 1
            if len(defs) < 2 or not 1 <= number <= min(len(defs), 8):
                raise ValueError("이전 답변에 표시된 후보 번호를 선택해 주세요.")
            hit = defs[number-1]
            return f"{hit.path}::{hit.name}"
        if re.match(r"^(?:그(?:함수|메서드|코드|거|건|걸|곳)|이거|거기|어디|인자|인수|매개|예시|호출|사용법|사용처|추가|바꿔|수정|다시|정의|실행순서|처리흐름|어떻게쓰|어떤인자|무슨인자|어느파일|몇번째줄)", q):
            return self.focus

    def answer(self, query):
        if missing := self.missing_target(query):
            self.focus = None
            return f"현재 색인에서 {missing}의 정확한 정의나 호출 근거를 찾지 못했습니다. 이름과 학습 범위를 확인하세요."
        name = self.resolve(query)
        if not name:
            hits = self.catalogue.search(query, limit=3)
            if not hits:
                return "내 코드에서 근거를 찾지 못했습니다. 함수명이나 파일명을 입력하세요."
            if hits[0].kind in {"함수", "호출"}:
                self.focus = hits[0].name.split(".")[-1]
            return self.catalogue.describe(hits[0])
        self.focus = name
        defs, calls = self.evidence(name)
        if not defs and not calls:
            self.focus = None
            return "지정한 파일에서 해당 정의나 호출 근거를 찾지 못했습니다."
        if len(defs) > 1:
            choices = "\n".join(f"{i}. {position(h)} · {h.name}{h.context}" for i, h in enumerate(defs[:8], 1))
            return (f"같은 이름의 정의 {len(defs)}개가 있습니다. ‘2번 인자는?’처럼 번호로 선택하거나 파일 경로와 함수명을 지정해 주세요.\n"
                    f"{choices}\n예: {defs[0].path} {defs[0].name} 인자는?")
        lines = []
        if "::" in name:
            lines.append("지정한 파일 범위에서 확인한 결과입니다.")
        alternatives = sorted({h.name for h in defs + calls})
        if len(alternatives) > 1 and not defs and "." not in name.rsplit("::", 1)[-1]:
            return "호출 대상이 여러 개입니다. 전체 이름으로 질문해 주세요: " + ", ".join(alternatives[:8])
        flow = bool(re.search("처리흐름|실행순서|동작순서|어떤순서", re.sub(r"\s+", "", query)))
        if defs:
            hit = defs[0]
            lines.append(f"{hit.name}{hit.context} · {position(hit)}")
            if re.search("인자|인수|매개", query) and not flow:
                lines.append("호출에 필요한 인자만 표시합니다. 기본값이 있는 인자는 생략했습니다.")
                if "*" in hit.context:
                    lines.append("별표 뒤는 키워드로만 전달하는 인자입니다.")
                if "/" in hit.context:
                    lines.append("빗금 앞은 위치로만 전달하는 인자입니다.")
            else:
                if flow:
                    lines.append("아래는 함수 본문에 적힌 소스 순서입니다. 조건에 따라 실제 실행은 달라질 수 있습니다.")
                lines.append(self.catalogue.describe(hit, related=False))
        if calls and not flow:
            lines.append(f"이름이 일치하는 호출 {len(calls)}곳:")
            for hit in calls[:4]:
                lines.append(f"• {position(hit)} · {hit.context or '최상위'} → {hit.name}")
            try:
                call = call_at(self.catalogue, calls[0])
                if call:
                    lines.append("기존 호출 형태 (상수는 자리표시자): " + calls[0].name + skeleton(call))
            except (ValueError, OSError, SyntaxError):
                lines.append("원본을 다시 분석하면 최신 호출 형태를 볼 수 있습니다.")
        else:
            lines.append("색인에 같은 이름의 호출이 없습니다.")
        return "\n".join(lines)

    def adapt(self, source, query):
        """Deterministic repairs supported by concrete project evidence."""
        program = Program(source)
        edits = []
        references = set()
        if re.search("타임아웃|timeout|대기", query, re.I):
            samples = defaultdict(list)
            for hit in self.calls.get("get", []):
                if hit.name != "requests.get":
                    continue
                try:
                    call = call_at(self.catalogue, hit)
                except (ValueError, SyntaxError, OSError):
                    continue
                if call:
                    for kw in call.keywords:
                        if kw.arg == "timeout" and isinstance(kw.value, ast.Constant):
                            number = kw.value.value
                            if type(number) in (float, int) and 0 < number <= 120:
                                samples[number].append(hit)
                if sum(map(len, samples.values())) >= 50:
                    break
            if not samples:
                raise ValueError("프로젝트에서 재사용할 GET 타임아웃을 찾지 못했습니다.")
            value = max(samples, key=lambda n: len(samples[n]))
            if sum(len(v) == len(samples[value]) for v in samples.values()) > 1:
                raise ValueError("가장 많이 쓰인 값이 여러 개입니다. 초 단위로 직접 지정하세요.")
            for call, name in program.calls:
                if name == "requests.get":
                    edits.append(program.keyword_edit(call, "timeout", str(value)))
            references.add(f"{position(samples[value][0])} 외 총 {len(samples[value])}건 · {value}초")
        else:
            for call, name in program.calls:
                if not isinstance(call.func, ast.Attribute):
                    continue
                receiver = dotted(call.func.value)
                if not receiver:
                    continue
                candidates = self.by_receiver.get(receiver, set())
                wrong = call.func.attr
                if wrong in self.definitions or len(wrong) < 5:
                    continue
                if wrong in candidates and len(self.calls[wrong]) > 1:
                    continue
                choices = get_close_matches(wrong, candidates - {wrong}, n=2, cutoff=.82)
                if len(choices) != 1:
                    continue
                corrected = choices[0]
                if wrong in candidates and corrected not in self.definitions:
                    continue
                hit = next(h for h in self.calls[corrected] if h.name == receiver + "." + corrected)
                self.catalogue.source(hit)
                references.add(f"{position(hit)} · {wrong} → {corrected}")
                end = program.end(call.func)
                edits.append((end-len(wrong.encode()), end, corrected))
        data = program.data
        for start, end, text in sorted(edits, reverse=True):
            data = data[:start] + text.encode() + data[end:]
        if data == program.data:
            raise ValueError("근거가 충분한 변경 항목이 없습니다.")
        compile(data.decode(), "<수정안>", "exec")
        return data.decode(), "기존 호출을 기준으로 제안합니다: " + "; ".join(sorted(references))

    def insert(self, source, query, line):
        name = self.resolve(query)
        if not name:
            raise ValueError("추가할 함수명을 알려주세요. 예: collect 호출 추가")
        if name.startswith("__"):
            raise ValueError("특수 메서드는 직접 작성하세요.")
        defs, calls = self.evidence(name)
        if len(defs) > 1:
            raise ValueError("같은 이름의 정의가 여러 개입니다. 파일 경로와 함수명을 지정하세요.")
        resolved = name
        name = name.rsplit("::", 1)[-1].rsplit(".", 1)[-1]
        identifiers = set(re.findall(r"\b[A-Za-z_]\w*\b", source))
        paths = Counter(h.name for h in calls)
        order = sorted(paths, key=lambda n: (n.split(".")[0] in identifiers, paths[n]), reverse=True)
        if not order and not defs:
            raise ValueError("호출 근거를 찾지 못했습니다.")
        if order:
            path = order[0]
            hit = next(h for h in calls if h.name == path)
            call = call_at(self.catalogue, hit)
            signature = skeleton(call)
            if path.startswith("requests."):
                imports = request_imports(source)
                aliases = [key for key, target in imports.items() if target == path]
                aliases += [key + path[len("requests"):] for key, target in imports.items()
                            if target == "requests"]
                if aliases:
                    path = aliases[0]
                elif "requests" in source:
                    raise ValueError("현재 코드에서 사용할 requests 별칭을 확인할 수 없습니다.")
            elif call and dotted(call.func):
                path = dotted(call.func)
            for definition in defs:
                owner = definition.name.rpartition(".")[0]
                if owner:
                    bound = re.search(rf"with\s+{re.escape(owner)}\(.*?\)\s+as\s+(\w+)", source)
                    if bound:
                        path = bound[1] + "." + name
                        break
        else:
            if len(defs) != 1:
                raise ValueError("같은 이름이 여러 곳에 정의돼 있습니다. 기존 호출을 먼저 선택하세요.")
            hit = defs[0]
            self.catalogue.source(hit)
            path = name
            signature = as_call(hit.context or "()")
            if "." in hit.name:
                owner = re.escape(hit.name.rsplit(".", 1)[0])
                bound = re.search(rf"with\s+{owner}\(.*?\)\s+as\s+(\w+)", source)
                if not bound:
                    raise ValueError("이 메서드를 호출하는 객체를 확인할 수 없습니다.")
                path = bound[1] + "." + name
        if not path or not all(part.isidentifier() for part in path.split(".")):
            raise ValueError("동적 호출은 직접 작성하세요.")
        if name in ("click_element", "find_element", "find_elements", "set_input_value",
                    "validate_element", "select_dropdown_by_text"):
            selector = re.search(r"(?<!\w)[.#][A-Za-z_][A-Za-z0-9_-]*", PY_PATH.sub(" ", query))
            if selector:
                args = ["By.CSS_SELECTOR", repr(selector[0])]
                if name in ("set_input_value", "select_dropdown_by_text", "validate_element"):
                    value = re.search(r"""['"“]([^'"”]*)['"”]""", query)
                    if value:
                        args.append(repr(value[1]))
                    elif name != "validate_element":
                        raise ValueError("입력할 값을 따옴표로 감싸 주세요.")
                signature = "(" + ", ".join(args) + ")"
        lines = source.split("\n")
        match = re.search(r"(\d+)행", query)
        if match:
            line = int(match[1])
        if not 1 <= line <= len(lines):
            raise ValueError("삽입할 행을 확인하세요.")
        current = lines[line-1]
        indent = current[:len(current)-len(current.lstrip())]
        if current.rstrip().endswith(":"):
            indent += "    "
        snippet = indent + path + signature
        if not current.strip() or current.strip() == "pass":
            lines[line-1] = snippet
        else:
            lines.insert(line, snippet)
        updated = "\n".join(lines)
        compile(updated, "<제안>", "exec", dont_inherit=True)
        self.focus = resolved
        return updated, f"{position(hit)}의 호출 형태를 반영했습니다. 객체·인자·import를 확인하세요."
