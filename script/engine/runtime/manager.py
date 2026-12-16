"""One resident model, profile settings, and a rule-engine fallback. No model weights are imported."""
import os
import re
import shutil
import sqlite3
import subprocess
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from engine.runtime.bench import RuleBackend, measure
from engine.runtime.gguf import inspect
from engine.runtime.profiles import PROFILES, default_threads, profile, render_chat

IDLE_SECONDS = 30
RESERVE_BYTES = 3 * 1024 ** 3


def verify_gemma(profile_id, header):
    size = re.search(r"(?<!\d)(?:e[24]|\d+)b(?![a-z0-9])", header["name"], re.I)
    if profile_id == "gemma4-12b" and not size:
        raise ValueError("GGUF 모델 이름에서 12B를 확인할 수 없습니다.")
    if header["architecture"] != "gemma4" or (size and size[0].lower() != profile_id.split("-")[-1]):
        raise ValueError("선택한 Gemma 4 모델과 GGUF 메타데이터가 다릅니다.")


class ModelManager:
    def __init__(self, database, clock=None, memory=None, spawner=None, probe=None):
        self.path = Path(database)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or _monotonic
        self.memory = memory or _available_bytes
        self.spawner = spawner or NullSpawner()
        self.probe = probe or probe_llama
        self.lock = threading.Lock()
        self.resident = None
        self.selected = "phi4-mini"
        self._prepare()

    def _prepare(self):
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS models(
                id TEXT PRIMARY KEY, profile_id TEXT, path TEXT, architecture TEXT,
                bytes INTEGER, prefix_sha256 TEXT, threads INTEGER, context INTEGER,
                thinking INTEGER, created_at TEXT)""")
            con.execute("""CREATE TABLE IF NOT EXISTS runs(
                id INTEGER PRIMARY KEY, model_id TEXT, backend TEXT, status TEXT,
                load_ms REAL, first_token_ms REAL, tokens_per_sec REAL, max_rss_bytes INTEGER,
                syntax_rate REAL, task_rate REAL, korean_rate REAL, edit_rate REAL,
                preserve_rate REAL, note TEXT, created_at TEXT)""")

    def summary(self):
        self.poll()
        with closing(sqlite3.connect(self.path)) as con:
            registered = [dict(zip(("id", "profile_id", "path", "architecture", "threads", "context", "thinking"), row))
                          for row in con.execute("SELECT id, profile_id, path, architecture, threads, context, thinking FROM models ORDER BY id")]
        resident = None if self.resident is None else {"id": self.resident["id"], "state": self.resident["state"]}
        return {"profiles": [{"id": key, **{name: value[name] for name in ("name", "thinking", "thinking_default", "context", "min_build")}}
                             for key, value in PROFILES.items()],
                "registered": registered, "selected": self.selected, "resident": resident,
                "backend": "llama" if resident and resident["state"] == "ready" else "rule",
                "memory_measured": self.memory() is not None}

    def register(self, profile_id, file, threads=None, context=None, thinking=None):
        item = profile(profile_id)
        header = inspect(file)
        if item["family"] == "gemma4":
            verify_gemma(profile_id, header)
        threads = default_threads() if threads is None else threads
        context = item["context"] if context is None else context
        thinking = item["thinking_default"] if thinking is None else thinking
        if isinstance(threads, bool) or not isinstance(threads, int) or not 1 <= threads <= 6:
            raise ValueError("스레드는 1~6입니다.")
        if isinstance(context, bool) or not isinstance(context, int) or not 512 <= context <= 8192:
            raise ValueError("컨텍스트는 512~8192입니다.")
        if not isinstance(thinking, bool):
            raise ValueError("thinking 값은 참 또는 거짓이어야 합니다.")
        if thinking and not item["thinking"]:
            raise ValueError("이 프로필은 thinking을 끄고 켤 수 없습니다.")
        if profile_id == "gemma4-12b":
            threads, context, thinking = 1, 2048, False
            if header["bytes"] > 10 * 1024**3:
                raise ValueError("16GB PC에서는 10GiB 이하의 양자화 GGUF를 등록하세요.")
        match = header["architecture"] in item["architectures"]
        model_id = profile_id
        stamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("""INSERT INTO models(id, profile_id, path, architecture, bytes, prefix_sha256, threads, context, thinking, created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(id) DO UPDATE SET path=excluded.path, architecture=excluded.architecture,
                           bytes=excluded.bytes, prefix_sha256=excluded.prefix_sha256, threads=excluded.threads,
                           context=excluded.context, thinking=excluded.thinking""",
                        (model_id, profile_id, str(Path(file)), header["architecture"], header["bytes"],
                         header["prefix_sha256"], threads, context, int(thinking), stamp))
        return {"id": model_id, "architecture_match": match, "header": header,
                "preview": render_chat(profile_id, [{"role": "user", "content": "안녕하세요"}], thinking),
                "compatibility": self.compatibility(profile_id, header["architecture"])}

    def compatibility(self, profile_id, architecture):
        item = profile(profile_id)
        binary = self.probe()
        reasons = []
        if architecture not in item["architectures"]:
            reasons.append("파일의 아키텍처가 이 프로필과 다릅니다.")
        if not binary["found"]:
            reasons.append("llama.cpp 실행 파일을 찾지 못했습니다.")
        elif not binary["jinja"] or not binary["context"] or not binary["threads"]:
            reasons.append("이 llama.cpp는 --jinja, -c, -t 중 일부를 확인하지 못했습니다.")
        thinking = "바이너리 미확인"
        if binary["found"]:
            thinking = "전환 가능" if binary["reasoning"] else "프로필은 지원하지만 이 바이너리에서 --reasoning을 확인하지 못했습니다."
        return {"ok": not reasons, "reasons": reasons, "thinking": thinking, "binary": binary["version"],
                "reported_build": item["min_build"]}

    def select(self, model_id):
        row = self._row(model_id)
        if self.resident and self.resident["id"] != model_id:
            raise ValueError("다른 모델이 올라와 있습니다. 먼저 해제하세요.")
        self.selected = row["profile_id"]
        return self.summary()

    def load(self, model_id):
        with self.lock:
            row = self._row(model_id)
            if self.resident and self.resident["id"] != model_id and self.resident["state"] in {"loading", "ready"}:
                raise ValueError("모델은 한 번에 하나만 올립니다.")
            if self.resident and self.resident["id"] == model_id and self.resident["state"] == "ready":
                self.resident["last_used"] = self.clock()
                return {"loaded": True, "backend": "llama", "id": model_id}
            available = self.memory()
            if available is None or available < RESERVE_BYTES:
                self.selected = row["profile_id"]
                reason = "메모리를 측정할 수 없어" if available is None else "시스템 여유 메모리가 3GiB 미만이라"
                return {"loaded": False, "backend": "rule", "reason": reason + " 규칙 엔진을 사용합니다."}
            report = self.compatibility(row["profile_id"], row["architecture"])
            if not report["ok"]:
                self.selected = row["profile_id"]
                return {"loaded": False, "backend": "rule", "reason": " ".join(report["reasons"])}
            command = llama_command(self.probe()["path"], row)
            try:
                handle = self.spawner.start(command)
            except (OSError, ValueError) as exc:
                self.selected = row["profile_id"]
                return {"loaded": False, "backend": "rule", "reason": str(exc)}
            self.resident = {"id": model_id, "state": "ready", "handle": handle, "busy": False, "last_used": self.clock()}
            self.selected = row["profile_id"]
            return {"loaded": True, "backend": "llama", "id": model_id, "command": command[1:]}

    def unload(self):
        with self.lock:
            if self.resident is None:
                return {"loaded": False, "backend": "rule"}
            self.spawner.stop(self.resident["handle"])
            self.resident = None
            return {"loaded": False, "backend": "rule"}

    def poll(self):
        with self.lock:
            if self.resident and not self.resident["busy"] and self.clock() - self.resident["last_used"] >= IDLE_SECONDS:
                self.spawner.stop(self.resident["handle"])
                self.resident = None

    def mark(self, busy):
        if self.resident:
            self.resident["busy"] = busy
            self.resident["last_used"] = self.clock()

    def compare(self):
        self.mark(True)
        try:
            rule = measure(RuleBackend())
            rule.update(model_id="", backend="rule", note="규칙 엔진입니다. 모델 가중치를 사용하지 않았습니다.")
            saved = [rule]
            self.save_run(rule)
            with closing(sqlite3.connect(self.path)) as con:
                ids = [row[0] for row in con.execute("SELECT id FROM models ORDER BY id")]
            for model_id in ids:
                skipped = {"model_id": model_id, "backend": "llama", "status": "미측정", "note": "GGUF를 실행하지 않아 로딩, 토큰, 메모리 수치는 비워 두었습니다."}
                self.save_run(skipped)
                saved.append(skipped)
            return saved
        finally:
            self.mark(False)

    def save_run(self, row):
        stamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.path)) as con, con:
            cursor = con.execute("""INSERT INTO runs(model_id, backend, status, load_ms, first_token_ms, tokens_per_sec,
                                    max_rss_bytes, syntax_rate, task_rate, korean_rate, edit_rate, preserve_rate, note, created_at)
                                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                 (row.get("model_id"), row["backend"], row["status"], row.get("load_ms"), row.get("first_token_ms"),
                                  row.get("tokens_per_sec"), row.get("max_rss_bytes"), row.get("syntax_rate"), row.get("task_rate"),
                                  row.get("korean_rate"), row.get("edit_rate"), row.get("preserve_rate"), row.get("note", ""), stamp))
            return cursor.lastrowid

    def runs(self):
        with closing(sqlite3.connect(self.path)) as con:
            con.row_factory = sqlite3.Row
            return [dict(row) for row in con.execute("SELECT * FROM runs ORDER BY id")]

    def gemma(self, model_id):
        if model_id not in ("gemma4-e2b", "gemma4-e4b", "gemma4-12b"):
            raise ValueError("Gemma 4 E2B, E4B 또는 12B를 선택하세요.")
        row = self._row(model_id)
        header = inspect(row["path"])
        verify_gemma(model_id, header)
        if (header["architecture"] != "gemma4" or header["bytes"] != row["bytes"]
                or header["prefix_sha256"] != row["prefix_sha256"]):
            raise ValueError("등록한 Gemma 4 GGUF가 변경됐거나 형식이 다릅니다. 다시 등록하세요.")
        return row

    def _row(self, model_id):
        with closing(sqlite3.connect(self.path)) as con:
            con.row_factory = sqlite3.Row
            row = con.execute("SELECT * FROM models WHERE id=?", (model_id,)).fetchone()
        if not row:
            raise ValueError("등록된 모델이 없습니다.")
        return dict(row)


def llama_command(binary, row):
    thinking = "on" if row["thinking"] else "off"
    context = min(int(row["context"]), 2048)
    threads = min(int(row["threads"]), 4)
    return [binary, "-m", row["path"], "--host", "127.0.0.1", "--port", "18088", "-c", str(context),
            "-t", str(threads), "-np", "1", "-b", "256", "-ngl", "0", "--jinja", "--reasoning", thinking]


def probe_llama():
    bundled = next((Path(__file__).resolve().parents[3] / "runtime").glob("**/llama-server.exe"), None)
    path = str(bundled) if bundled else shutil.which("llama-server") or shutil.which("llama-cli")
    if not path:
        return {"found": False, "path": "", "version": "", "jinja": False, "context": False, "threads": False, "reasoning": False}
    try:
        version = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=3, check=False)
        help_text = subprocess.run([path, "--help"], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {"found": False, "path": path, "version": "", "jinja": False, "context": False, "threads": False, "reasoning": False}
    text = (help_text.stdout or "") + (help_text.stderr or "")
    return {"found": True, "path": path, "version": ((version.stdout or version.stderr or "").splitlines() or [""])[0][:120],
            "jinja": "--jinja" in text, "context": "-c," in text or "--ctx-size" in text,
            "threads": "-t," in text or "--threads" in text, "reasoning": "--reasoning" in text}


def _monotonic():
    import time
    return time.monotonic()


def _available_bytes():
    try:
        import psutil
    except ImportError:
        return None
    try:
        return int(psutil.virtual_memory().available)
    except Exception:
        return None


class NullSpawner:
    def start(self, command):
        if not command or not command[0] or os.path.basename(command[0]) not in {"llama-server", "llama-cli"}:
            raise ValueError("llama.cpp 실행 파일만 시작할 수 있습니다.")
        raise ValueError("이 환경에서는 가중치를 올리지 않고 규칙 엔진을 사용합니다.")

    def stop(self, handle):
        return None
