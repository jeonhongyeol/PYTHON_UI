"""Rule classification. A lightweight model is consulted only when these rules stay ambiguous."""
from engine.planner import plan_request

EDIT = ("수정", "고쳐", "바꿔", "추가")
EXPLAIN = ("설명", "왜", "이유")


def classify(question, code="", symbols=0):
    planned = plan_request(question)
    lines = 0 if not str(code).strip() else str(code).count("\n") + 1
    text = str(question)
    wants_edit = any(word in text for word in EDIT)
    wants_explain = any(word in text for word in EXPLAIN)
    clear = bool(planned["steps"]) and not planned["unresolved"]
    ambiguous = (not clear and wants_edit and wants_explain) or (not clear and "모호" in text)
    if lines >= 400 or symbols >= 8:
        level, task = 3, "long-edit"
    elif lines >= 80 or symbols >= 3:
        level, task = 2, "edit"
    elif wants_edit or lines:
        level, task = 1, "edit"
    elif clear:
        level, task = 0, "plan"
    else:
        level, task = 0, "chat"
    if clear and lines < 40 and symbols < 3 and not ambiguous:
        level, task = 0, "plan"
    expected = min(1100, 250 + lines * 2)
    return {"level": level, "task": task, "ambiguous": ambiguous, "lines": lines, "symbols": symbols,
            "expected_tokens": expected, "clear_plan": clear}
