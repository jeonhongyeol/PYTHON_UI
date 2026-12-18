"""Memory-first inference settings and small, local comparison records."""

import ast
import json
import re
import sqlite3
import time
from contextlib import closing, nullcontext

from engine.model_profiles import QWEN35_ID


def default_pair(model):
    return ("on", "f16") if model == QWEN35_ID else DEFAULT


DEFAULT = ("on", "q8_0")
MODES = ("auto", "on", "off")
TYPES = ("f16", "q8_0", "q4_0")
GEMMA = ("gemma4-e2b", "gemma4-e4b", "gemma4-12b")


def validate(flash, cache):
    if flash not in MODES or cache not in TYPES:
        raise ValueError("Flash Attention과 KV 형식을 확인하세요.")
    if flash == "off" and cache != "f16":
        raise ValueError("Flash Attention을 끄려면 KV를 FP16으로 선택하세요.")
    return flash, cache


def flags(pair):
    flash, cache = validate(*pair)
    return ["--flash-attn", flash, "--cache-type-k", cache, "--cache-type-v", cache]


def ollama_env(pair):
    flash, cache = validate(*pair)
    return {
        "OLLAMA_FLASH_ATTENTION": {"auto": "", "on": "1", "off": "0"}[flash],
        "OLLAMA_KV_CACHE_TYPE": cache,
        "OLLAMA_NUM_PARALLEL": "1",
        "OLLAMA_MAX_LOADED_MODELS": "1",
        "OLLAMA_HOST": "127.0.0.1:11434",
        "OLLAMA_NO_CLOUD": "1",
    }


def ollama_status():
    # Only report whitelisted fields of the local service. Never expose raw environment/logs.
    try:
        import psutil

        for c in psutil.net_connections(kind="tcp"):
            if (
                c.status != "LISTEN"
                or not c.pid
                or c.laddr.port != 11434
                or c.laddr.ip not in ("127.0.0.1", "0.0.0.0", "::")
            ):
                continue
            p = psutil.Process(c.pid)
            if p.name().lower() not in ("ollama", "ollama.exe"):
                continue
            env = p.environ()
            fa = {"1": "on", "true": "on", "0": "off", "false": "off"}.get(
                env.get("OLLAMA_FLASH_ATTENTION", "").lower(), "auto/기본"
            )
            kv = env.get("OLLAMA_KV_CACHE_TYPE", "f16").lower()
            return f"서버 환경 · FA {fa} · KV {kv if kv in TYPES else '미확인'} · 실제 연산 미확인"
    except ImportError:
        pass
    except (OSError, psutil.Error):
        pass
    return "Ollama 서버 설정 미확인 · 서버 로그를 확인하세요."


class Startup:
    def __init__(self, pair, fallback=False):
        self.pair = pair
        self.fallback = fallback
        self.flash = self.k = self.v = "?"
        self.mib = None
        self.ready = False
        self.legacy = False
        self.unsupported = False
        self.memory_error = False

    def inspect(self, line):
        s = line.lower()
        if re.search(
            r"(unknown|invalid|unrecognized).*?(--flash-attn|--cache-type-|-lv)", s
        ):
            self.legacy = True
        size = re.search(r"kv_cache: size\s*=\s*(\d+(?:\.\d+)?) mib", s)
        if size:
            self.mib = float(size[1])
        if re.search(
            r"out of memory|bad_alloc|failed to allocate|cannot allocate|not enough memory",
            s,
        ):
            self.memory_error = True
        if re.search(
            r"flash[ _-]?(?:attention|attn)|cache-type-[kv]|quantized [kv] cache|(?:kv|k|v) cache type|-lv\b|type_[kv]\b",
            s,
        ) and re.search(
            r"unsupported|not supported|invalid|unknown|unrecognized|requires|incompatible|cannot|not divisible|does not divide|failed to enable",
            s,
        ):
            self.unsupported = True
        m = re.search(
            r"flash[ _-]?(?:attention|attn)\s*(?:=|:|is|to|set to)\s*(enabled|disabled|on|off|true|false|1|0)\b",
            s,
        )
        if m:
            self.flash = "on" if m[1] in ("enabled", "on", "true", "1") else "off"
        for side, value in re.findall(r"\b([kv])\s*\(\s*(f16|q8_0|q4_0)\s*\)", s):
            setattr(self, side, value)

    def consume(self, stream):
        with stream:
            while line := stream.readline(8192):
                if not self.ready:
                    self.inspect(line.decode("utf8", "replace"))

    def describe(self):
        mode = "기본 FP16 복구" if self.fallback else "요청"
        size = f" · KV {self.mib:g} MiB" if self.mib is not None else ""
        return (
            f"{mode} {self.pair[0]} / {self.pair[1]} · 로그 FA {self.flash} · K {self.k} · V {self.v}"
            + size
        )


def automatic_pair(model, rows):
    """Choose from verified equal-condition comparisons, with conservative defaults."""
    default = ("auto", "f16") if model.startswith(("gemma4-", "granite-", "ministral-")) else default_pair(model)
    verified = {}
    for row in rows:
        if (row.get("verified") and row.get("correct") and not row.get("fallback")
                and isinstance(row.get("speed"), (int, float)) and row["speed"] > 0):
            verified[row.get("flash"), row.get("cache")] = row
    baseline = verified.get(("on", "f16"))
    compact = verified.get(DEFAULT)
    if baseline and compact and (baseline.get("context"), baseline.get("threads")) == (
        compact.get("context"), compact.get("threads")
    ):
        return DEFAULT if compact["speed"] >= 0.85 * baseline["speed"] else ("on", "f16")
    return default


class Profiles:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS kv_preferences(model TEXT PRIMARY KEY,flash TEXT,cache TEXT);
                CREATE TABLE IF NOT EXISTS kv_tests(model TEXT PRIMARY KEY,results TEXT);
            """)

    def preference(self, model):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT flash,cache FROM kv_preferences WHERE model=?", (model,)
            ).fetchone()
        return validate(*row) if row else None

    def get(self, model, *, automatic=False):
        manual = self.preference(model)
        if manual:
            return manual
        if automatic:
            return automatic_pair(model, self.results(model))
        return default_pair(model)

    def reset(self, model):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM kv_preferences WHERE model=?", (model,))

    def save(self, model, pair):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO kv_preferences VALUES(?,?,?)",
                (model, *validate(*pair)),
            )

    def results(self, model, rows=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            if rows is not None:
                db.execute(
                    "INSERT OR REPLACE INTO kv_tests VALUES(?,?)",
                    (model, json.dumps(rows)),
                )
            row = db.execute(
                "SELECT results FROM kv_tests WHERE model=?", (model,)
            ).fetchone()
        return json.loads(row[0]) if row else []


def correct(text):
    # Compare syntax, never execute model output.
    src = text.strip().removeprefix("```python").removesuffix("```").strip()
    try:
        return ast.dump(ast.parse(src)) == ast.dump(
            ast.parse(
                "def collect(url, form):\n    return requests.post(url, data=form, timeout=30)"
            )
        )
    except (SyntaxError, ValueError, RecursionError):
        return False


def compare(studio, model):
    from engine.phi import ResponseLimitError

    phi = studio.phi
    if phi.ollama:
        raise ValueError(
            "외부 Ollama의 설정은 서버 재시작이 필요합니다. GGUF 모드에서 비교하세요."
        )
    if model not in GEMMA and model not in phi.available():
        raise ValueError("먼저 해당 모델을 설치하세요.")
    rows = []
    with (
        phi.manual(studio.models.gemma(model)) if model in GEMMA else nullcontext(),
        phi.workflow(chat_id="kv-test"),
    ):
        try:
            for pair in [("off", "f16"), ("on", "f16"), DEFAULT]:
                if phi.cancel.is_set():
                    raise ValueError("비교를 중단했습니다.")
                phi.close(switching=True)
                phi.cache_override = pair
                phi.peak = 0
                phi.stage = "AI 채팅 · KV 비교"
                started = time.monotonic()
                try:
                    answer = phi.run(
                        "Respond with only the requested Python code, no Markdown.",
                        "Write exactly def collect(url, form): with only return requests.post(url, data=form, timeout=30) in the body.",
                        model=model,
                        limit=128,
                    )
                except ResponseLimitError:
                    answer = ""
                metrics = phi.chat_metrics
                rows.append(
                    {
                        "flash": pair[0],
                        "cache": pair[1],
                        "context": phi.context,
                        "threads": phi.effective_threads,
                        "peak": phi.peak,
                        "seconds": round(time.monotonic() - started, 2),
                        "speed": metrics.get("tokens_s"),
                        "first": metrics.get("first_seconds"),
                        "load": metrics.get("load_seconds"),
                        "correct": correct(answer),
                        "status": phi.startup.describe(),
                        "fallback": phi.startup.fallback,
                        "verified": not phi.startup.fallback
                        and phi.startup.flash == pair[0]
                        and phi.startup.k == phi.startup.v == pair[1],
                    }
                )
        finally:
            phi.cache_override = None
            phi.close(switching=True)
    studio.kv.results(model, rows)
    return rows


def advice(rows):
    if len(rows) != 3:
        return ""
    baseline, q8 = rows[1], rows[2]
    if q8["fallback"]:
        return "Q8_0 호환성 문제로 기본 설정을 사용했습니다. FP16을 선택하세요."
    if (
        not all(r["verified"] and r["speed"] for r in (baseline, q8))
        or q8["threads"] != baseline["threads"]
        or q8["context"] != baseline["context"]
    ):
        return "실행 로그, 컨텍스트, 스레드 수 또는 속도 조건이 달라 자동 판단을 보류합니다."
    slowdown = 100 * (1 - q8["speed"] / baseline["speed"])
    warning = (
        f"Q8_0 생성 속도가 FA 사용 FP16 대비 {slowdown:.1f}% 낮았습니다(15% 초과). "
        if slowdown > 15
        else ""
    )
    if not all(r["correct"] for r in (baseline, q8)):
        return warning + "예제 불일치로 추천을 보류합니다."
    if warning:
        return warning + "메모리 절약과 속도 중 우선순위에 따라 선택하세요."
    return "이 예제에서 Q8_0 사용 가능 · 메모리 절감 우선이면 사용 / Q8_0 설정을 권장합니다."
