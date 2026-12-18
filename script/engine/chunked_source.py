"""Sequential bounded-context analysis and exact patch collection.

All original text is consumed in order. Chunk boundaries are chosen locally,
not by the model. Nothing is written to disk or executed.
"""
import ast
import bisect
import re
from collections import deque

from engine.long_input import cost
from engine.code_context import prepare_context, selection_context
from engine.file_merge import collect_changes, finalize_changes, review_candidates
from engine.phi import InputContextError, ResponseLimitError

from app.source_parse import parse_source


def boundaries(source, prepared=None):
    ends = [0, *(m.end() for m in re.finditer("\n", source))]
    if ends[-1] != len(source):
        ends.append(len(source))
    preferred = []
    try:
        tree = prepared[1] if prepared else parse_source(source)
        if tree is None:
            return ends, preferred
    except (SyntaxError, ValueError, RecursionError):
        return ends, preferred
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            line = min([node.lineno] + [d.lineno for d in node.decorator_list])
            if line - 1 < len(ends):
                preferred.append(ends[line - 1])
    return ends, sorted(set(preferred))


def ranges(source, lo, hi, budget, *, editing, edges=None):
    """Prefer definition boundaries, otherwise complete lines. Never omit bytes."""
    ends, preferred = edges or boundaries(source)
    cursor = lo
    while cursor < hi:
        # JSON bytes are only an estimate; actual tokenizer can request a split.
        left, right = cursor + 1, min(hi, cursor + max(1, budget))
        best = cursor
        while left <= right:
            mid = (left + right) // 2
            if cost(source[cursor:mid]) <= budget:
                best, left = mid, mid + 1
            else:
                right = mid - 1
        if best >= hi:
            end = hi
        else:
            at = bisect.bisect_right(ends, best) - 1
            end = ends[at] if at >= 0 else cursor
            if end <= cursor:
                # A single very long line is editable only if it fits in full.
                if editing:
                    next_at = bisect.bisect_right(ends, cursor)
                    end = min(hi, ends[next_at] if next_at < len(ends) else hi)
                else:
                    end = max(cursor + 1, best)
            else:
                at = bisect.bisect_right(preferred, end) - 1
                if at >= 0 and preferred[at] > cursor + (end - cursor) // 2:
                    end = preferred[at]
        yield cursor, end
        cursor = end


def subdivide(source, lo, hi, *, editing, edges):
    """Bisect at the nearest legal line boundary; prose can split a long line."""
    ends, preferred = edges
    middle = (lo + hi) // 2
    start, stop = bisect.bisect_right(ends, lo), bisect.bisect_left(ends, hi)
    candidates = ends[start:stop]
    if candidates:
        point = min(candidates, key=lambda p: abs(p - middle))
    elif not editing and hi - lo > 1:
        point = middle
    else:
        return None
    return (lo, point), (point, hi)


def chunked(team, primary, question, source, label, style, *, path=None, selection=None, system="", optional=None, source_scope="file"):
    """Analyze or edit every range. Only a fully validated result can be merged."""
    editing = path is not None
    lo, hi = selection if selection is not None else (0, len(source))
    runtime = team.runtime
    prepared = prepare_context(source)
    edges = boundaries(source, prepared)
    # Keep enough space for request/instructions, read-only context and output.
    budget = max(256, runtime.context - min(cost(question), runtime.context // 2))
    # cost() counts UTF-8 JSON bytes. Try larger windows for fast mode;
    # the actual tokenizer and subdivision still enforce the runtime limits.
    if style == "fast" and runtime.context >= 2048:
        budget += budget // 2
    pending = deque(ranges(source, lo, hi, budget, editing=editing, edges=edges))
    completed = 0
    cursor = lo
    reports, operations, candidates = [], [], []
    def failed(exc, extra=()):
        exc.manual_candidates = [*candidates, *extra][:100]
        return exc
    role = "파일 부분 수정" if editing else "AI 채팅 · 원문 분석"
    system += (
        " 현재 chunk는 전체 원문의 한 구간이다. 전체 파일을 한 번에 본 것으로 주장하지 않는다. "
        "chunk의 행 번호와 source/source_parts 원문만 근거로 현재 요청과 관련된 내용을 처리한다. "
        "surrounding은 수정 불가 참고 원문이고 previous_report는 이전 구간의 불완전한 참고 메모다. 다른 구간의 정의가 필요하면 명시한다. "
    )
    if editing:
        system += "현재 구간에 필요한 변경만 반환하고 관련 없는 구간은 changes=[]로 반환한다. 다른 구간을 재작성하지 않는다."
    else:
        system += "현재 구간에서 질문에 관련된 사실과 실제 함수명, 행 번호를 짧게 설명한다. 관련 없으면 관련 없음이라고만 답한다."
    while pending:
        if runtime.cancel.is_set():
            raise ValueError("분할 처리를 중지했습니다. 원본은 유지됩니다.")
        start, end = pending.popleft()
        if start != cursor or not lo <= start < end <= hi:
            raise ValueError("분할 순서 또는 원문 범위 불일치. 원본은 유지됩니다.")
        part = source[start:end]
        first = source.count("\n", 0, start) + 1
        last = source.count("\n", 0, end - 1) + 1
        meta = {"index": completed + 1, "lines": f"{first}~{last}행",
                "progress": int(100 * (start - lo) / (hi - lo))}
        payload = {"request": question, "chunk": meta,
                   "source_parts" if editing else "source": [part] if editing else part}
        if editing:
            payload.update(file=path, scope="selection" if selection is not None else "file")
        else:
            payload.update(source_label=label, source_scope=source_scope)
        context = selection_context(source, (start, end), min(1400, runtime.context // 3), prepared=prepared)
        if context:
            payload["surrounding"] = context
        if reports and cost(reports[-1]) <= 650:
            payload["previous_report"] = reports[-1]
        # Short optional information only, never replace the current source.
        for key, value in (optional or {}).items():
            if value and cost({**payload, key: value}) <= runtime.context * 2:
                payload[key] = value
        try:
            try:
                reply = team.call(role, [primary], system, payload, limit=None if editing else 512)
            except InputContextError:
                minimal = {k: v for k, v in payload.items() if k not in {"surrounding", "sample", "references", "conversation", "previous_report"}}
                if minimal == payload:
                    raise
                reply = team.call(role, [primary], system, minimal, limit=None if editing else 512)
        except (InputContextError, ResponseLimitError) as exc:
            smaller = subdivide(source, start, end, editing=editing, edges=edges)
            if smaller is None:
                if editing:
                    raise failed(exc, review_candidates(getattr(exc, "partial", ""), path))
                if reports:
                    return "\n\n".join(reports) + f"\n\n{first}~{last}행 이후 분석 미완료: {exc}", completed, "일부 구간 분석 · 전체 미완료"
                raise
            pending.extendleft(reversed(smaller))
            continue
        if not reply.strip():
            raise ValueError(f"{first}~{last}행 응답이 비었습니다. 원본은 유지됩니다.")
        if editing:
            recovered = review_candidates(reply, path)
            try:
                message, changes = collect_changes(source, reply, [part], selection=selection, chunk=(start, end))
            except ValueError as exc:
                raise failed(exc, recovered)
            candidates.extend(recovered)
            operations.extend(changes)
            if changes or message:
                reports.append(f"{first}~{last}행: {message or '변경안 생성'}")
        else:
            reports.append(f"**{first}~{last}행**\n{reply}")
        cursor = end
        completed += 1
    if cursor != hi or not completed:
        raise ValueError("처리되지 않은 원문 구간이 있습니다. 원본은 유지됩니다.")
    status = f"전체 요청 범위 {completed}개 구간 · 원문 생략 없이 순차 처리"
    if editing:
        try:
            patch = finalize_changes(source, path, "\n".join(reports), operations, request=question)
        except ValueError as exc:
            raise failed(exc)
        if patch["changes"]:
            patch["warnings"].append("분할 수정안: 여러 구간 사이의 의존성과 실제 동작은 직접 검토하세요.")
        return patch, completed, status
    # Retain every range report, not a potentially lossy final AI summary.
    text = status + "\n\n" + "\n\n".join(reports)
    return text, completed, status
