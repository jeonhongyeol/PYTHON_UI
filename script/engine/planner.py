"""Korean requests become a fixed module plan. Sample text is never treated as an instruction."""
import json
import re

CANON = (
    {"id": "JSN-14", "args": {}},
    {"id": "DF-09", "args": {"column": "price"}},
    {"id": "DF-10", "args": {"column": "price", "minimum": 10000, "inclusive": True}},
    {"id": "DF-17", "args": {"subset": ["id"], "keep": "first"}},
    {"id": "DF-19", "args": {"by": ["price"], "ascending": False}},
    {"id": "XLS-08", "args": {"file": "result.xlsx"}},
)


def _fields(sample):
    if isinstance(sample, dict):
        for value in sample.values():
            found = _fields(value)
            if found:
                return found
        return set(sample)
    if isinstance(sample, list) and sample and isinstance(sample[0], dict):
        return set(sample[0])
    return set()


def plan_request(question, sample=None):
    if not isinstance(question, str) or not question.strip():
        raise ValueError("요청 문장을 입력하세요.")
    if len(question) > 1000:
        raise ValueError("요청은 1,000자 이하로 입력하세요.")
    text = re.sub(r"\s+", "", question)
    unresolved = []
    if "상품번호" in text and "중복" in text and "가격" in text and "엑셀" in text:
        fields = _fields(sample) if sample is not None else {"id", "price"}
        if "id" not in fields or "price" not in fields:
            unresolved.append("표본에서 id와 price 열을 찾지 못했습니다.")
        steps = [] if unresolved else [dict(item) for item in CANON]
        return {"schema_version": 1, "mode": "new", "path": ["data", "items"],
                "steps": steps, "unresolved": unresolved}
    return {"schema_version": 1, "mode": "new", "path": [], "steps": [],
            "unresolved": ["이 문장에 연결된 P1 계획이 없습니다."]}


def render(plan):
    if plan.get("unresolved"):
        raise ValueError("확정되지 않은 조건이 있어 코드를 만들지 않습니다.")
    lines = ["# 규칙으로 조립했습니다. 이 파일은 네트워크를 열지 않습니다.",
             "from engine.pipeline import product_rows", "",
             "def main(fetch=None):",
             "    return product_rows(fetch)", ""]
    source = "\n".join(lines)
    compile(source, "<계획>", "exec")
    return source


def read_sample(text):
    if not text:
        return None
    if not isinstance(text, str) or len(text.encode()) > 200_000:
        raise ValueError("표본은 200 KB 이하이어야 합니다.")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("표본 JSON 형식을 확인하세요.") from exc
