"""Bounded continuation of plain-text/code replies; structured patches use chunked_source."""
import json
import re

from engine.phi import InputContextError, ResponseLimitError

MAX_PARTS = 8
MAX_CHARS = 160_000

def append_part(previous, fragment, anchor):
    """Only join at an exact repeated boundary; never guess missing code."""
    if not anchor or not previous.endswith(anchor):
        raise ValueError("이어쓰기 기준점 불일치")
    # Models sometimes repeat more than requested. Accept only a unique,
    # sufficiently long exact suffix/prefix match, never fuzzy code matching.
    overlap = len(anchor) if fragment.startswith(anchor) else 0
    for size in range(min(len(previous), len(fragment), 1024), max(24, overlap), -1):
        if previous.endswith(fragment[:size]) and fragment[:size].strip():
            overlap = size
            break
    if not overlap:
        raise ValueError("이어쓰기 응답의 기준점 불일치")
    suffix = fragment[overlap:]
    if not suffix.strip():
        raise ValueError("이어쓰기 진행 없음")
    return previous + suffix

def continue_reply(runtime, model, system, prompt, error, trace):
    """Preserve the original request, use a bounded tail, and keep RAM guards."""
    combined = error.partial
    if hasattr(prompt, "baseline") and not getattr(prompt, "used", False):
        system, prompt = prompt.baseline
    if not combined.strip():
        raise error
    try:
        original = json.loads(str(prompt))
    except (ValueError, TypeError):
        raise error
    if not isinstance(original, dict):
        raise error
    # Keep explicit source, question and common-function guidance; discard only
    # optional past conversation. Never substitute a summary for explicit code.
    payload = {k: v for k, v in original.items()
               if k not in {"conversation", "examples", "history_reference", "previous_report"}}
    def incomplete():
        runtime.chat_partial = combined
        runtime.chat_metrics = {**runtime.chat_metrics, "finish_reason": "length",
                                "continuation_parts": parts, "continuation_incomplete": True}
        exc = ResponseLimitError(model, runtime.stage, runtime.context, None,
                                 error.output_limit, partial=combined)
        exc.continuation_failed = True
        exc.unmatched_fragment = unmatched
        return exc
    parts = 1
    unmatched = ""
    generated_total = runtime.chat_metrics.get("generated_tokens")
    while parts < MAX_PARTS and len(combined) < MAX_CHARS:
        if runtime.cancel.is_set():
            raise ValueError("이어쓰기를 중지했습니다. 원본은 유지됩니다.")
        anchor = combined[-min(48, len(combined)):]
        tail = combined[-min(240, max(100, runtime.context // 8)):]
        continuation = {**payload, "continuation": {"tail": tail, "anchor": anchor,
            "instruction": "응답 첫 글자부터 anchor 문자열을 정확히 반복하고 바로 뒤부터 이어서 작성. 앞부분 재작성, 설명 추가, 새 코드 블록 시작 금지. 들여쓰기와 줄바꿈 유지."}}
        guidance = system + "\ncontinuation은 직전 답변의 끝이다. anchor를 문자 그대로 출력한 다음 남은 답변만 이어 쓴다. 답변 완료 시 정상 종료한다."
        runtime.chat_phase = f"답변 이어쓰기 {parts+1}/{MAX_PARTS}"
        trace.append(f"출력 분할 · {parts+1}차 이어쓰기")
        limited = False
        try:
            fragment = runtime.run(guidance, json.dumps(continuation, ensure_ascii=False, separators=(",", ":")), model=model, limit=None)
        except ResponseLimitError as exc:
            fragment = exc.partial
            limited = True
        except InputContextError:
            # Retry once with less optional context, never trim explicit source.
            for key in ("surrounding", "references", "sample", "examples", "conversation", "history_reference"):
                continuation.pop(key, None)
            continuation["continuation"]["tail"] = anchor
            try:
                fragment = runtime.run(guidance, json.dumps(continuation, ensure_ascii=False, separators=(",", ":")), model=model, limit=None)
            except ResponseLimitError as exc:
                fragment = exc.partial
                limited = True
            except InputContextError:
                raise incomplete()
        try:
            merged = append_part(combined, fragment, anchor)
        except ValueError:
            # Retry once with an even shorter exact boundary; retain the
            # original output and never concatenate an unverified fragment.
            unmatched = fragment
            anchor = combined[-min(32, len(combined)):]
            continuation["continuation"] = {"anchor": anchor,
                "instruction": "anchor를 정확히 반복한 직후 이어서 출력. 앞부분이나 설명을 다시 쓰지 말 것."}
            try:
                limited = False
                try:
                    fragment = runtime.run(guidance, json.dumps(continuation, ensure_ascii=False, separators=(",", ":")), model=model, limit=None)
                except ResponseLimitError as exc:
                    fragment, limited = exc.partial, True
                merged = append_part(combined, fragment, anchor)
                unmatched = ""
            except (InputContextError, ValueError):
                if runtime.cancel.is_set():
                    raise
                raise incomplete()
        if len(merged) > MAX_CHARS:
            raise incomplete()
        combined = merged
        generated = runtime.chat_metrics.get("generated_tokens")
        generated_total = generated_total + generated if isinstance(generated_total, int) and isinstance(generated, int) else None
        parts += 1
        runtime.chat_partial = combined
        if not limited:
            # Unclosed fenced code is never described as complete.
            if len(re.findall(r"(?m)^[ \t]*\x60\x60\x60", combined)) % 2:
                raise incomplete()
            runtime.chat_metrics = {**runtime.chat_metrics, "finish_reason": "stop",
                                    "continuation_parts": parts, "generated_tokens": generated_total}
            trace.append(f"출력 분할 {parts}개 · 답변 병합 완료")
            return combined
    raise incomplete()
