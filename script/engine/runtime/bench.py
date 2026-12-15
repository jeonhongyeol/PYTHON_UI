"""Same synthetic tasks for every backend. Missing measurements stay null."""
import ast
import json

from engine.patch import describe, propose
from engine.pipeline import product_rows
from engine.planner import plan_request, render

KOREAN = "상품번호 기준 중복을 제거하고 가격 1만원 이상인 상품을 가격 내림차순으로 엑셀 저장"
EXPECTED = ["JSN-14", "DF-09", "DF-10", "DF-17", "DF-19", "XLS-08"]
SAMPLE = """# 한글 설명
def retry(fn):
    return fn
class Other:
    def fetch(self, url):
        return '다른 fetch'
class Client:
    @retry
    async def fetch(self, url):
        return url
"""


class RuleBackend:
    def complete(self, kind):
        if kind == "korean":
            plan = plan_request(KOREAN)
            return {"text": json.dumps([step["id"] for step in plan["steps"]], ensure_ascii=False)}
        if kind == "syntax":
            return {"text": render(plan_request(KOREAN))}
        if kind == "task":
            return {"rows": product_rows()}
        info = describe(SAMPLE.encode())
        result = propose(info, "Client.fetch")
        return {"text": result["text"], "symbol": result["symbol"]}


def measure(backend, rss=None):
    korean_text = backend.complete("korean")["text"]
    try:
        korean_rate = 1.0 if json.loads(korean_text) == EXPECTED else 0.0
    except (TypeError, json.JSONDecodeError):
        korean_rate = 0.0
    syntax_text = backend.complete("syntax")["text"]
    try:
        ast.parse(syntax_text)
        compile(syntax_text, "<bench>", "exec")
        syntax_rate = 1.0
    except (SyntaxError, ValueError):
        syntax_rate = 0.0
    rows = backend.complete("task").get("rows")
    task_rate = 1.0 if rows == [{"id": "C", "price": 15000}, {"id": "A", "price": 12000}] else 0.0
    edited = backend.complete("edit")
    edit_rate, preserve_rate = _edit_scores(edited.get("text", ""))
    timings = getattr(backend, "timings", {}) or {}
    return {"status": "측정", "load_ms": timings.get("load_ms"), "first_token_ms": timings.get("first_token_ms"),
            "tokens_per_sec": timings.get("tokens_per_sec"), "max_rss_bytes": rss if isinstance(rss, int) and rss > 0 else _rss(),
            "syntax_rate": syntax_rate, "task_rate": task_rate, "korean_rate": korean_rate,
            "edit_rate": edit_rate, "preserve_rate": preserve_rate, "note": ""}


def _edit_scores(text):
    if "다른 fetch" not in text or "_retry = 3" not in text:
        return 0.0, 0.0
    try:
        ast.parse(text)
    except SyntaxError:
        return 0.0, 0.0
    before, after = SAMPLE.splitlines(), text.splitlines()
    start = next(index for index, line in enumerate(before, 1) if line.strip().startswith("@retry"))
    end = len(before)
    grown = len(after) - len(before)
    preserved = before[:start - 1] == after[:start - 1] and before[end:] == after[end + grown:]
    return 1.0, 1.0 if preserved else 0.0


def _rss():
    try:
        import psutil
        return int(psutil.Process().memory_info().rss)
    except Exception:
        return None
