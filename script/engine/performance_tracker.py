"""Performance rows. Raw code and credential-like text are not stored."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

SECRET = re.compile(r"(?i)(password|secret|token|api[_-]?key|authorization)\s*[:=]\s*\S+")
ENOUGH = 5


class Tracker:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS metrics(
                id INTEGER PRIMARY KEY, model TEXT, quant TEXT, task TEXT, source TEXT,
                input_tokens INTEGER, output_tokens INTEGER, load_ms REAL, first_token_ms REAL,
                total_ms REAL, tokens_per_sec REAL, max_rss INTEGER, syntax_ok INTEGER,
                task_ok INTEGER, user_ok INTEGER, retries INTEGER, created_at TEXT)""")

    def record(self, row):
        blob = " ".join(str(value) for value in row.values())
        if SECRET.search(blob) or "def " in blob or "import " in blob:
            raise ValueError("코드나 인증값이 포함된 기록은 저장하지 않습니다.")
        allowed = ("model", "quant", "task", "source", "input_tokens", "output_tokens", "load_ms",
                   "first_token_ms", "total_ms", "tokens_per_sec", "max_rss", "syntax_ok", "task_ok",
                   "user_ok", "retries")
        if row.get("source") not in {"mock", "rule", "llama"}:
            raise ValueError("기록 출처는 mock, rule, llama 중 하나여야 합니다.")
        values = [row.get(key) for key in allowed]
        stamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute(f"INSERT INTO metrics({','.join(allowed)}, created_at) VALUES({','.join('?' * len(allowed))},?)",
                        (*values, stamp))

    def rows(self, source=None):
        with closing(sqlite3.connect(self.path)) as con:
            con.row_factory = sqlite3.Row
            if source:
                found = con.execute("SELECT * FROM metrics WHERE source=? ORDER BY id", (source,)).fetchall()
            else:
                found = con.execute("SELECT * FROM metrics ORDER BY id").fetchall()
        return [dict(row) for row in found]

    def prefer(self, task):
        grouped = {}
        for row in self.rows():
            if row["task"] != task or row["model"] in {None, "", "rule"}:
                continue
            grouped.setdefault(row["model"], []).append(row)
        best, score = None, None
        for model, items in grouped.items():
            if len(items) < ENOUGH:
                continue
            success = sum(1 for item in items if item["task_ok"]) / len(items)
            speed = sum(item["total_ms"] or 0 for item in items) / len(items)
            memory = sum(item["max_rss"] or 0 for item in items) / len(items)
            rank = success - speed / 100000 - memory / 10**10
            if score is None or rank > score:
                best, score = model, rank
        return best
