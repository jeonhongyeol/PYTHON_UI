"""Separate mock measurements from llama.cpp runs. A mock row is never stored as llama."""
from engine.performance_tracker import Tracker
from engine.runtime.bench import RuleBackend, measure


def run_mock(tracker):
    row = measure(RuleBackend())
    tracker.record({"model": "rule", "quant": "", "task": "plan", "source": "mock",
                    "input_tokens": 32, "output_tokens": 40, "load_ms": None, "first_token_ms": None,
                    "total_ms": None, "tokens_per_sec": None, "max_rss": row.get("max_rss_bytes"),
                    "syntax_ok": int(row["syntax_rate"] == 1), "task_ok": int(row["task_rate"] == 1),
                    "user_ok": None, "retries": 0})
    return tracker.rows("mock")


def run_real(tracker, resident_ready):
    if not resident_ready:
        return []
    raise RuntimeError("실제 모델 측정은 상주 프로세스가 있어도 이 환경에서 실행하지 않습니다.")
