"""Exact local edits: never regenerate or silently overwrite the open file."""
import ast
import difflib
import json
import re
from pathlib import PurePosixPath

from engine.long_input import cost

EDIT_REQUEST = re.compile(
    r"수정|고쳐|변경|바꿔|추가|삭제|제거|개선|최적화|리팩|보완|적용|머지|"
    r"주석.*(?:달아|넣어|작성)|(?:작성|구현|완성|만들어|짜)\s*(?:해|줘|주세요)|"
    r"\b(?:fix|refactor|modify|replace|remove|add|update|implement|optimize)\b", re.I
)
READ_ONLY = re.compile(r"수정하지\s*말|변경하지\s*말|코드\s*변경\s*없이|설명만|분석만|검토만|리뷰만|적용하지\s*말|(?:수정|변경|추가|삭제|개선)\s*(?:방법|여부|이유|사항|가능성)|(?:수정|변경)할\s*부분.*(?:알려|설명)|(?:수정|변경).*어떻게")


HARD_READ_ONLY = re.compile(r"수정하지\s*말|변경하지\s*말|코드\s*변경\s*없이|설명만|분석만|검토만|리뷰만|적용하지\s*말")


def wants_edit(question):
    # Explicit editing wins over question words, but never over a prohibition.
    if HARD_READ_ONLY.search(question):
        return False
    explicit = re.search(
        r"(?:수정|변경|추가|삭제|제거|개선|최적화|보완|적용|구현|작성|머지)\s*(?:해|하라|하세요|하여\s*줘|부탁)|"
        r"고쳐\s*(?:줘|주|라)|바꿔\s*(?:줘|주|라)|넣어\s*(?:줘|주|라)|"
        r"하도록\s*(?:수정|변경)|(?:수정|변경|추가|삭제|개선)\s*[.!]?\s*$", question, re.I
    )
    if explicit:
        return True
    if READ_ONLY.search(question):
        return False
    if re.search(r"왜|원인|무엇|뭐|어떤|어디|어떻게|설명|분석|검토|확인|알려|가능한가|가능할까|되는지|맞는지|\?", question):
        return False
    return bool(EDIT_REQUEST.search(question))


def wants_merge(question):
    """Code-scoped tasks produce a reviewable patch on the first answer.

    Clear explanations stay plain text. Ambiguous tasks receive the unified
    answer/changes schema, with an empty changes list when no edit is needed.
    """
    if HARD_READ_ONLY.search(question):
        return False
    if wants_edit(question):
        return True
    if READ_ONLY.search(question):
        return False
    if re.search(r"확인\s*(?:해|하|부탁|좀|$)|점검해|개선점|부족한\s*부분|(?:오류|에러)\s*로그야", question):
        return False
    if re.search(r"(?:설명|분석|검토|리뷰|해석|비교)(?:\s*(?:해|하|부탁|좀)|\s*$)|"
                 r"무슨\s*(?:뜻|역할)|어떤\s*(?:역할|의미)|왜\s|원인|어디(?:에|서)|어떻게|알려|"
                 r"(?:사용|작동|동작|처리|실행)\s*(?:방법|원리)|(?:뭐야|무엇인가|맞나요|맞는지|되는지)|"
                 r"\b(?:explain|describe|review)\b", question, re.I):
        return False
    return True


def should_prepare_patch(question, intent="auto", merge_request=False):
    """An explain-only question stays an answer. merge_request does not override it."""
    if intent == "edit":
        return True
    if not wants_merge(question):
        return False
    return intent == "auto" or merge_request is True


def reference_parts(source, question, budget):
    """Use whole original lines, never numbered/rewritten text as a patch anchor."""
    if cost([source]) <= budget:
        return [source], False
    if budget < 256:
        raise ValueError("수정 요청이 너무 길어 코드 참고 공간이 부족합니다.")
    lines = source.splitlines(keepends=True)
    terms = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]{1,63}|[가-힣]{2,}", question.casefold()))
    terms -= {"python", "코드", "파일", "전체", "함수", "수정", "변경", "추가", "해주세요", "해줘", "고쳐줘", "개선"}
    ranked = sorted(
        ((len(terms & set(re.findall(r"[A-Za-z_][A-Za-z_0-9]{1,63}|[가-힣]{2,}", line.casefold()))), i)
         for i, line in enumerate(lines)), key=lambda row: (-row[0], row[1])
    )
    if not ranked or not ranked[0][0]:
        raise ValueError("긴 파일입니다. 수정할 함수명·변수명 또는 원문 일부를 질문에 지정해 주세요. 원본은 유지됩니다.")
    chosen = set()

    def grouped(indices):
        result = []
        previous = -2
        for i in sorted(indices):
            if i != previous + 1:
                result.append("")
            result[-1] += lines[i]
            previous = i
        return result

    # Matching lines first, then their local context. Include imports if space permits.
    for distance in range(9):
        for score, i in ranked[:12]:
            if not score:
                break
            for at in {i-distance, i+distance}:
                if 0 <= at < len(lines) and at not in chosen:
                    candidate = chosen | {at}
                    if cost(grouped(candidate)) <= budget:
                        chosen = candidate
    for i in range(min(8, len(lines))):
        candidate = chosen | {i}
        if cost(grouped(candidate)) <= budget:
            chosen = candidate
    if not chosen:
        raise ValueError("수정할 원문 구간이 너무 큽니다. 더 작은 범위를 지정해 주세요.")
    return grouped(chosen), True


MAX_MERGE_SPANS = 500


def collect_changes(source, reply, references, *, selection=None, chunk=None):
    """Validate anchors against a single immutable source range; do not compile partial edits."""
    if chunk is not None:
        outer_lo, outer_hi = selection if selection is not None else (0, len(source))
        if not outer_lo <= chunk[0] < chunk[1] <= outer_hi:
            raise ValueError("분할 수정 범위가 원본을 벗어났습니다.")
    clean = re.sub(r"^\s*\x60\x60\x60(?:json)?[ \t]*\r?\n|\r?\n\x60\x60\x60\s*$", "", reply.strip(), flags=re.I)
    try:
        result = json.loads(clean)
    except (TypeError, ValueError) as exc:
        raise ValueError("AI 수정안이 완전한 JSON이 아닙니다. 원본은 유지됩니다.") from exc
    if not isinstance(result, dict) or set(result) != {"message", "changes"}:
        raise ValueError("AI 수정안 형식 오류. 원본은 유지됩니다.")
    message, changes = result["message"], result["changes"]
    if not isinstance(message, str) or len(message) > 2000 or not isinstance(changes, list) or len(changes) > 20:
        raise ValueError("수정안의 설명 또는 변경 목록이 올바르지 않습니다.")
    lo, hi = chunk if chunk is not None else (selection if selection is not None else (0, len(source)))
    if not 0 <= lo < hi <= len(source):
        raise ValueError("선택 범위가 원본과 일치하지 않습니다.")
    anchor = source[lo:hi]
    operations = []
    for item in changes:
        if not isinstance(item, dict) or set(item) != {"old", "new"}:
            raise ValueError("수정안의 old/new 형식 오류.")
        old, new = item["old"], item["new"]
        if not isinstance(old, str) or not isinstance(new, str) or not old.strip() or "\x00" in new or "\ufffd" in new and "\ufffd" not in old:
            raise ValueError("수정안 문자열이 올바르지 않습니다.")
        if old == new:
            continue
        relative = anchor.find(old)
        if relative < 0 or anchor.find(old, relative + 1) != -1 or not any(old in ref for ref in references):
            raise ValueError("수정 원문이 없거나 중복됩니다. 함수명과 원문 범위를 지정해 다시 요청하세요.")
        start = lo + relative
        end = start + len(old)
        if selection is None and start == 0 and end == len(source) and len(source.splitlines()) > 1:
            raise ValueError("전체 파일 재작성은 자동 병합하지 않습니다. 변경 부분만 요청하세요.")
        # Anchor on complete lines to prevent accidental edits inside names/strings.
        if selection is None and ((start and source[start-1] != "\n") or (end < len(source) and source[end-1] != "\n" and source[end] != "\n")):
            raise ValueError("수정안은 원문 행 단위로 정확히 일치해야 합니다.")
        if end < len(source) and old.endswith("\n") and new and not new.endswith("\n"):
            # The exact old anchor includes the separator; preserve it locally.
            new += "\n"
        operations.append((start, end, old, new))
    return message, operations


def align_patch_indent(source, path, operations):
    """Align a single complete-line replacement without guessing block nesting."""
    if len(operations) != 1 or PurePosixPath(path).suffix.lower() not in {".py", ".pyw", ".pyi"}:
        return operations, False
    start, end, old, new = operations[0]
    if (not old.strip() or not new.strip() or not 0 <= start < end <= len(source)
            or source[start:end] != old or (start and source[start-1] != "\n")
            or (end < len(source) and source[end-1] != "\n" and source[end] != "\n")):
        return operations, False
    if "\t" in old + new or any(quote * 3 in old + new for quote in ("'", '"')):
        return operations, False
    try:
        compile(source, path, "exec")
    except SyntaxError:
        return operations, False
    try:
        compile(source[:start] + new + source[end:], path, "exec")
    except IndentationError:
        pass
    except SyntaxError:
        return operations, False
    else:
        return operations, False
    from textwrap import dedent
    old_lines = [line for line in old.splitlines() if line.strip()]
    new_lines = [line for line in new.splitlines() if line.strip()]
    old_indent = len(old_lines[0]) - len(old_lines[0].lstrip(" "))
    new_indent = len(new_lines[0]) - len(new_lines[0].lstrip(" "))
    if not old_indent or old_indent == new_indent:
        return operations, False
    # The first statement must be the outermost line in each fragment.
    if any(len(line) - len(line.lstrip(" ")) < indent
           for lines, indent in ((old_lines, old_indent), (new_lines, new_indent)) for line in lines):
        return operations, False
    try:
        ast.parse(dedent(old))
        ast.parse(dedent(new))
        aligned = "".join(" " * old_indent + line[new_indent:] if line.strip() else line
                          for line in new.splitlines(keepends=True))
        compile(source[:start] + aligned + source[end:], path, "exec")
    except (SyntaxError, ValueError):
        return operations, False
    return [(start, end, old, aligned)], True


def preserve_patch_layout(source, path, operations, request=""):
    """Restore original spelling inside validated edits, not outside them.

    Only accept formatting changes that preserve the complete proposed Python
    AST (including type comments). No model call or whole-file formatter.
    """
    if PurePosixPath(path).suffix.lower() not in {".py", ".pyw", ".pyi"}:
        return operations, 0
    if re.search(r"포매팅|포맷팅|자동 정렬|공백 정리|들여쓰기 수정|줄바꿈 변경|줄 간격 조정", request):
        return operations, 0
    from app.minimal_edit import minimal_edit
    def apply(items):
        out, cursor = [], 0
        for start, end, old, new in sorted(items):
            if start < cursor or not 0 <= start < end <= len(source) or source[start:end] != old:
                raise ValueError("수정 범위가 겹치거나 원본과 일치하지 않습니다. 원본은 유지됩니다.")
            out.extend((source[cursor:start], new))
            cursor = end
        return "".join(out) + source[cursor:]
    def tree(code):
        return ast.dump(ast.parse(code, type_comments=True), include_attributes=False)
    raw = apply(operations)
    try:
        expected = tree(raw)
    except (SyntaxError, ValueError, RecursionError):
        return operations, 0
    restored = []
    count = 0
    for start, end, old, new in operations:
        # Fragment layout inference is best-effort. Full-file AST is decisive.
        try:
            candidate = minimal_edit(old, new, request)
        except (ValueError, SyntaxError, IndexError, RecursionError):
            candidate = new
        if candidate != new:
            count += 1
        restored.append((start, end, old, candidate))
    if not count:
        return operations, 0
    try:
        if tree(apply(restored)) != expected:
            return operations, 0
    except (SyntaxError, ValueError, RecursionError):
        return operations, 0
    return [op for op in restored if op[2] != op[3]], count


def finalize_changes(source, path, message, operations, *, request=""):
    """Apply all validated ranges together, then check the complete result once."""
    if len(operations) > MAX_MERGE_SPANS:
        raise ValueError("변경 구간이 500개를 초과했습니다. 요청을 나누어 주세요. 원본은 유지됩니다.")
    operations, indent_aligned = align_patch_indent(source, path, operations)
    operations, layout_count = preserve_patch_layout(source, path, operations, request)
    if not operations:
        return {"message": message or "변경할 부분을 찾지 못했습니다.", "changes": [], "diff": "", "spans": [], "warnings": [], "layout_restored": layout_count}
    output, last = [], 0
    for start, end, old, new in sorted(operations):
        if start < last or not 0 <= start < end <= len(source) or source[start:end] != old:
            raise ValueError("수정 범위가 겹치거나 원본과 일치하지 않습니다. 원본은 유지됩니다.")
        output.extend((source[last:start], new))
        last = end
    output.append(source[last:])
    merged = "".join(output)
    if not merged.strip():
        raise ValueError("빈 파일로 변경하지 않습니다.")
    ext = PurePosixPath(path).suffix.lower()
    warnings = ["원문 기준으로 수정 조각의 들여쓰기를 보정했습니다. 변경점을 검토하세요."] if indent_aligned else []
    try:
        if ext in {".py", ".pyw", ".pyi"}:
            tree = ast.parse(merged)
            compile(merged, "merged.py", "exec")
            # This is a heuristic, not a scope-aware proof. Flag only newly
            # unresolved names and leave the final decision to the user.
            from engine.code_validator import undefined
            try:
                baseline = ast.parse(source)
            except SyntaxError:
                warnings.append("원본 문법 오류로 변경 전후 동작을 비교할 수 없습니다. 직접 확인하세요.")
                baseline = None
            if baseline is not None:
                from engine.edit_policy import review
                from engine.request_style import changed
                warnings.extend(review(baseline, tree, source, merged))
                if changed(baseline, tree):
                    warnings.append("HTTP 호출·URL·전송 인자 변경 확인 필요")
                new_names = sorted(set(undefined(tree)) - set(undefined(baseline)))
                if new_names:
                    warnings.append("새로 추가된 미정의 이름 가능성: " + ", ".join(new_names[:12]))
        elif ext in {".json", ".ipynb"}:
            json.loads(merged)
    except (SyntaxError, ValueError) as exc:
        raise ValueError("병합 후 문법 검증 실패. 원본은 유지됩니다: " + str(exc)[:160]) from exc
    diff = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in difflib.unified_diff(source.splitlines(True), merged.splitlines(True),
                                                    fromfile="원본", tofile="수정", n=2))
    # Offsets use UTF-16 code units to match browser textarea indices.
    spans = [{"start": len(source[:start].encode("utf-16-le")) // 2,
              "end": len(source[:end].encode("utf-16-le")) // 2,
              "old": old, "new": new}
             for start, end, old, new in sorted(operations)]
    return {"message": message, "changes": [{"old": old, "new": new} for _, _, old, new in sorted(operations)],
            "spans": spans, "diff": diff, "warnings": warnings, "layout_restored": layout_count}


def merge_reply(source, reply, path, references, *, selection=None, request=""):
    """Return verified, non-overlapping text edits; no filesystem writes."""
    message, operations = collect_changes(source, reply, references, selection=selection)
    return finalize_changes(source, path, message, operations, request=request)


def review_candidates(reply, path, limit=20):
    """Recover complete old/new strings only. Never authorize applying them."""
    clean = re.sub(r"^\s*\x60\x60\x60(?:json)?[ \t]*\r?\n|\r?\n\x60\x60\x60\s*$", "", reply.strip(), flags=re.I)
    decoder = json.JSONDecoder()
    candidates = []
    try:
        obj = json.loads(clean)
        items = obj.get("changes", []) if isinstance(obj, dict) else []
    except (ValueError, RecursionError):
        items = []
        # A truncated outer array can still contain complete change objects.
        for match in re.finditer(r'\{\s*"old"\s*:', clean):
            try:
                item, _ = decoder.raw_decode(clean, match.start())
            except (ValueError, RecursionError):
                continue
            items.append(item)
            if len(items) >= limit:
                break
    if not isinstance(items, list):
        return []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        old, new = item.get("old"), item.get("new")
        if isinstance(old, str) and isinstance(new, str) and old != new and "\x00" not in new and len(old)+len(new)<=160000:
            candidates.append({"old": old, "new": new, "language": "python" if path.lower().endswith(".py") else PurePosixPath(path).suffix.lstrip(".")})
    return candidates
