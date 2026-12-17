"""Process every explicit input in order; never silently excerpt source."""
import hashlib
from collections import deque
from engine.chunked_source import boundaries, ranges, subdivide
from engine.phi import InputContextError, ResponseLimitError

def analyze_inputs(team, primary, payload, system):
    runtime = team.runtime
    fields = [(key, payload[key]) for key in ("request", "source", "sample") if payload.get(key)]
    reports = []
    count = 0
    complete = True
    for key, original in fields:
        edges = boundaries(original)
        pending = deque(ranges(original, 0, len(original), max(128, runtime.context//2), editing=False, edges=edges))
        digest = hashlib.sha256()
        cursor = 0
        while pending:
            if runtime.cancel.is_set():
                raise ValueError("자동 처리를 중지했습니다.")
            lo, hi = pending.popleft()
            if lo != cursor:
                raise ValueError("분할 입력 원문 위치 불일치")
            part = original[lo:hi]
            data = {"request": "원문 일부를 분석하고 사용자 요구와 관련된 코드 및 근거를 설명하세요.",
                    "input_field": key, "offset": lo, "end": hi, "total": len(original), "source": part}
            # A short original request is repeated as context, not replaced with a summary.
            if key != "request" and len(payload.get("request", "").encode()) <= runtime.context//3:
                data["request"] = payload["request"]
            try:
                answer = team.call("AI 채팅 · 입력 분할", [primary], system, data, limit=None)
            except (InputContextError, ResponseLimitError) as exc:
                smaller = subdivide(original, lo, hi, editing=False, edges=edges)
                if smaller and isinstance(exc, InputContextError):
                    pending.extendleft(reversed(smaller))
                    continue
                if isinstance(exc, ResponseLimitError) and exc.partial.strip():
                    answer = "미완성 답변:\n" + exc.partial
                    complete = False
                else:
                    raise
            if not answer.strip():
                complete = False
                answer = "응답 없음"
            reports.append(f"**{key} · 문자 {lo+1}~{hi} / {len(original)}**\n{answer}")
            digest.update(part.encode())
            cursor = hi
            count += 1
        if cursor != len(original) or digest.digest() != hashlib.sha256(original.encode()).digest():
            raise ValueError("분할 입력 원문 해시 불일치")
    return "\n\n".join(reports), count, complete
