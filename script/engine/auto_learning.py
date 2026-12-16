"""Application-owned incremental learning worker. No crawler/model execution."""
import hashlib
import json
import os
import time
import sqlite3
from pathlib import Path
from app.project import SKIP, HEAVY, linked

INTERVAL = 120
MIN_FREE = 768 * 1024**2

def fingerprint(root, settings=None):
    root = Path(root)
    if not root.is_dir() or root.resolve() != root:
        raise OSError("학습 루트 연결 확인 필요")
    settings = settings or {}
    digest = hashlib.sha256(("source-learning-v3:" + json.dumps(settings, sort_keys=True)).encode())
    source_suffixes = {".py"}
    if settings.get("include_json"):
        source_suffixes.add(".json")
    if settings.get("include_csv"):
        source_suffixes.add(".csv")
    count = 0
    def fail(error):
        raise error
    for current, dirs, files in os.walk(root, onerror=fail, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP
                         and d.casefold() not in HEAVY and not (base == root and d.casefold() in {"dl", "checklist", "python_ai", "python_ui"})
                         and not linked(base/d) and not (base/d/"pyvenv.cfg").is_file())
        for filename in sorted(files):
            path = base/filename
            if filename.startswith(".") or linked(path):
                continue
            relative = path.relative_to(root)
            guide = len(relative.parts) >= 3 and tuple(p.casefold() for p in relative.parts[:2]) == ("site_guide", "web")
            if relative.parts[0].casefold() == "site_guide" and not guide:
                continue
            if path.suffix.lower() not in ({".txt", ".html", ".htm", ".png", ".jpg", ".jpeg", ".gif", ".webp"} if guide else source_suffixes):
                continue
            stat = path.stat()
            digest.update(repr((relative.as_posix(), stat.st_size, stat.st_mtime_ns)).encode())
            count += 1
    return digest.hexdigest(), count

class AutoLearning:
    def __init__(self, workspace):
        self.workspace = workspace
        self.stop = workspace.learning_stop
        self.marker = workspace.project_knowledge.db.parent/"auto-learning.json"
        self.retry_after = 0
        self.retry_revision = None

    def previous(self):
        try:
            return json.loads(self.marker.read_text(encoding="utf8")).get("fingerprint")
        except (OSError, ValueError, AttributeError):
            return None

    def tick(self):
        w = self.workspace
        if self.stop.is_set() or w.busy or w.learning_paused.exists():
            return
        phi = w.studio.phi
        if phi.active or phi.workflow_active or (phi.child is not None and phi.child.poll() is None):
            return
        import psutil
        if psutil.virtual_memory().available < MIN_FREE:
            w.knowledge_stats = {**w.knowledge_stats, "auto": "RAM 여유 부족 · 자동 학습 보류"}
            return
        settings = {"include_json": bool(w.stats.get("include_json")), "include_csv": bool(w.stats.get("include_csv")), "max_bytes": w.stats.get("max_bytes") or 2_000_000}
        before, count = fingerprint(w.root, settings)
        if before == self.retry_revision and time.monotonic() < self.retry_after:
            return
        if before == self.previous() and w.stats.get("updated"):
            return
        # Do not run concurrently with Phi inference. Gate is reentrant in this worker.
        if not phi.gate.acquire(False):
            return
        try:
            if w.busy or self.stop.is_set():
                return
            w.start(settings, background=False, automatic=True)
            if not w.error and not self.stop.is_set() and not w.learning_paused.exists():
                after, _ = fingerprint(w.root, settings)
                if before == after:
                    # OCR failures must not be silently treated as completed.
                    ocr = w.knowledge_stats.get("ocr", {})
                    complete = not any(k not in {"OCR 완료", "OCR 캐시"} and v for k,v in ocr.items())
                    if complete:
                        temp = self.marker.with_suffix(".tmp")
                        temp.write_text(json.dumps({"fingerprint": after, "files": count}), encoding="utf8")
                        temp.replace(self.marker)
                    else:
                        self.retry_revision = before
                        self.retry_after = time.monotonic() + 1800
                        w.knowledge_stats = {**w.knowledge_stats, "auto": "OCR 미완료 자료 있음 · 30분 후 재시도"}
        finally:
            phi.gate.release()

    def run(self):
        if self.stop.wait(5):
            return
        while not self.stop.is_set():
            try:
                self.tick()
            except (OSError, ValueError, ImportError, RuntimeError, sqlite3.Error) as exc:
                self.workspace.knowledge_stats = {**self.workspace.knowledge_stats, "auto": f"자동 학습 보류: {type(exc).__name__}"}
            if self.stop.wait(INTERVAL):
                break
