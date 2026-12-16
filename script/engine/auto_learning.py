"""Application-owned incremental learning worker. No crawler/model execution."""
import hashlib
import json
import os
from pathlib import Path
from app.project import SKIP, HEAVY, linked

INTERVAL = 120
MIN_FREE = 768 * 1024**2

def fingerprint(root):
    root = Path(root)
    if not root.is_dir() or root.resolve() != root:
        raise OSError("학습 루트 연결 확인 필요")
    digest = hashlib.sha256(b"source-learning-v1")
    count = 0
    def fail(error):
        raise error
    for current, dirs, files in os.walk(root, onerror=fail, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.casefold() not in SKIP
                         and d.casefold() not in HEAVY and d.casefold() not in {"dl", "python_ai", "python_ui"}
                         and not linked(base/d) and not (base/d/"pyvenv.cfg").is_file())
        for filename in sorted(files):
            path = base/filename
            if filename.startswith(".") or linked(path):
                continue
            relative = path.relative_to(root)
            guide = len(relative.parts) >= 3 and tuple(p.casefold() for p in relative.parts[:2]) == ("site_guide", "web")
            if path.suffix.lower() not in ({".txt", ".html", ".htm", ".png", ".jpg", ".jpeg", ".gif", ".webp"} if guide else {".py"}):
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

    def previous(self):
        try:
            return json.loads(self.marker.read_text(encoding="utf8")).get("fingerprint")
        except (OSError, ValueError, AttributeError):
            return None

    def tick(self):
        w = self.workspace
        if self.stop.is_set() or w.busy:
            return
        phi = w.studio.phi
        if phi.active or phi.workflow_active or (phi.child is not None and phi.child.poll() is None):
            return
        import psutil
        if psutil.virtual_memory().available < MIN_FREE:
            w.knowledge_stats = {**w.knowledge_stats, "auto": "RAM 여유 부족 · 자동 학습 보류"}
            return
        before, count = fingerprint(w.root)
        if before == self.previous() and w.stats.get("updated"):
            return
        # Do not run concurrently with Phi inference. Gate is reentrant in this worker.
        if not phi.gate.acquire(False):
            return
        try:
            if w.busy or self.stop.is_set():
                return
            stats = w.stats
            w.start({"include_json": bool(stats.get("include_json")),
                     "include_csv": bool(stats.get("include_csv")),
                     "max_bytes": stats.get("max_bytes") or 2_000_000}, background=False)
            if not w.error and not self.stop.is_set():
                after, _ = fingerprint(w.root)
                if before == after:
                    # OCR failures must not be silently treated as completed.
                    ocr = w.knowledge_stats.get("ocr", {})
                    complete = not any(k not in {"OCR 완료", "OCR 캐시"} and v for k,v in ocr.items())
                    if complete:
                        temp = self.marker.with_suffix(".tmp")
                        temp.write_text(json.dumps({"fingerprint": after, "files": count}), encoding="utf8")
                        temp.replace(self.marker)
                    else:
                        w.knowledge_stats = {**w.knowledge_stats, "auto": "OCR 미완료 자료 있음 · 재시도 예정"}
        finally:
            phi.gate.release()

    def run(self):
        if self.stop.wait(5):
            return
        while not self.stop.is_set():
            try:
                self.tick()
            except (OSError, ValueError, ImportError, RuntimeError) as exc:
                self.workspace.knowledge_stats = {**self.workspace.knowledge_stats, "auto": f"자동 학습 보류: {type(exc).__name__}"}
            if self.stop.wait(INTERVAL):
                break
