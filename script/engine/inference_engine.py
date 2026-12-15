"""One inference path for every model. Generation stays a supplied callable and is not executed."""
from engine.patch import describe, propose
from engine.planner import plan_request, render
from engine.retry_manager import repair


def generate(question, code="", model="rule", source="mock"):
    if source == "llama":
        raise RuntimeError("설치된 llama.cpp 실행 결과가 없어 실제 추론으로 표시하지 않습니다.")
    if model == "rule" or not code.strip():
        planned = plan_request(question)
        text = "" if planned["unresolved"] else render(planned)
        return {"model": "rule", "source": "rule", "code": text, "plan": planned, "retries": 0}
    info = describe(code.encode())
    functions = [item for item in __import__("engine.patch", fromlist=["symbols"]).symbols(info) if item["kind"] != "class"]
    if len(functions) != 1:
        raise ValueError("모의 수정은 함수가 하나인 합성 코드만 받습니다.")
    result = propose(info, functions[0]["qualname"])
    return {"model": model, "source": "mock", "code": result["text"], "symbol": result["symbol"], "retries": 0,
            "base_hash": result["base_hash"]}


def regenerate(original, current, alternate, producer, start=1, end=None, expect_name=None, cancel=None):
    return repair(original, producer, current, alternate, start, end, expect_name, cancel)
