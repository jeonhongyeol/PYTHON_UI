"""Facade over the shared engine. Models differ by profile, not by a copied business engine."""
import threading
from pathlib import Path

from engine.benchmark import run_mock, run_real
from engine.inference_engine import generate
from engine.memory_manager import snapshot
from engine.model_loader import Loader
from engine.model_profiles import catalog_entry, defaults, extra
from engine.model_router import route
from engine.performance_tracker import Tracker
from engine.registry import catalog, IMPLEMENTED
from engine.runtime.manager import probe_llama


class Hub:
    def __init__(self, state, model_dir=None):
        self.state = Path(state)
        self.loader = Loader(Path(model_dir) if model_dir else self.state / "weights")
        self.tracker = Tracker(self.state / "metrics.db")
        self.extra = []
        self.loaded = ""
        self.progress = "대기"
        self.lock = threading.Lock()

    def profiles(self):
        rows = defaults() + [catalog_entry(row) for row in self.extra]
        binary = probe_llama()
        return [{"preflight": self.loader.preflight(row, binary["found"]), "install": self.loader.status(row),
                 "level": row["level"]} for row in rows]

    def add(self, profile_id, name, repo, filename, sha256, size, architecture, level):
        row = extra(profile_id, name, repo, filename, sha256, size, architecture, level)
        self.extra.append(row)
        return row

    def resources(self):
        board = snapshot()
        board["loaded"] = self.loaded
        board["progress"] = self.progress
        board["priority"] = {"applied": False, "available": True}
        board["shared"] = {"modules_done": list(IMPLEMENTED), "modules_total": len(catalog()),
                           "ast": True, "patch": True, "versions": True, "fts5": getattr(self,"fts5",False),
                           "success_cases": getattr(self,"success_cases",False), "error_kb": False}
        board["model_dir"] = str(self.loader.directory)
        board["light"] = "lfm3-1.7b"
        return board

    def choose(self, question, code="", symbols=0, mode="auto", manual="", keep=False, tie_break=None):
        installed = [item["install"]["id"] for item in self.profiles() if item["install"]["state"] == "설치됨"]
        board = snapshot()
        return route(question, code, symbols, mode, manual, installed, board["available"], board["cpu"],
                     self.loaded, keep, self.tracker.prefer, tie_break)

    def start_light(self):
        chosen = "lfm3-1.7b"
        current = next(item for item in self.profiles() if item["preflight"]["id"] == chosen)
        if current["install"]["state"] == "설치됨":
            return {"started": False, "id": chosen, "state": "설치됨"}
        self.download(chosen)
        return {"started": True, "id": chosen, "state": "받는 중"}

    def download(self, model_id=None, everything=False):
        rows = [row for row in defaults() + self.extra if everything or row["id"] == model_id]
        if not rows:
            raise ValueError("받을 모델이 없습니다.")
        if self.progress.startswith("받는"):
            raise ValueError("이미 받는 중입니다.")
        for row in rows:
            self.loader.cancel.discard(row["id"])
        self.progress = "받는 중"

        def work():
            try:
                for row in rows:
                    if row["id"] in self.loader.cancel:
                        continue
                    self.progress = f"{row['id']} 받는 중"
                    try:
                        self.loader.download(row)
                    except ValueError:
                        continue
            finally:
                self.progress = "대기"

        threading.Thread(target=work, daemon=True).start()
        return [{"id": row["id"], "state": "받는 중"} for row in rows]

    def cancel(self, model_id):
        self.loader.stop(model_id)
        return {"id": model_id, "state": "중단 요청"}

    def remove(self, model_id):
        if self.loaded == model_id:
            raise ValueError("올라와 있는 모델은 지울 수 없습니다. 먼저 해제하세요.")
        row = next(item for item in defaults() + self.extra if item["id"] == model_id)
        return self.loader.remove(row)

    def release(self):
        with self.lock:
            self.loaded = ""
            self.progress = "대기"
        return {"loaded": ""}

    def draft(self, question, code="", model="rule"):
        self.progress = "생성 중"
        try:
            result = generate(question, code, model, "mock")
            self.tracker.record({"model": result["model"], "quant": "Q4_K_M" if result["model"] != "rule" else "",
                                 "task": "plan" if not code.strip() else "edit", "source": result["source"],
                                 "input_tokens": max(1, len(question) // 4), "output_tokens": max(1, len(result["code"]) // 4),
                                 "load_ms": None, "first_token_ms": None, "total_ms": None, "tokens_per_sec": None,
                                 "max_rss": snapshot()["rss"], "syntax_ok": 1 if result["code"] else 0,
                                 "task_ok": 1 if result["code"] else 0, "user_ok": None, "retries": result["retries"]})
            return result
        finally:
            self.progress = "대기"

    def compare(self):
        mock = run_mock(self.tracker)
        real = run_real(self.tracker, resident_ready=bool(self.loaded))
        return {"mock": mock, "llama": real}
