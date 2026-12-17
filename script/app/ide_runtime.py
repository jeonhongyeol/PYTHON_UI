"""Local interpreter diagnostics and explicit saved-script execution.

No project imports are performed during inspection. Execution is an explicit
user action, not a sandbox and not an AI tool.
"""
import ast
import importlib.machinery
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import secrets

from app.project import editor_file

def interpreter():
    return str(Path(sys.executable).resolve())

def import_diagnostics(source, root, relative):
    tree = ast.parse(source)
    folder = (Path(root) / relative).parent
    search = list(dict.fromkeys([str(folder), str(root), *sys.path]))
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line.encode("utf-16-le")) // 2)
    errors = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules = [node.module.split(".")[0]]
        else:
            continue
        for name in modules:
            try:
                exists = (name in sys.builtin_module_names
                          or importlib.machinery.FrozenImporter.find_spec(name) is not None
                          or importlib.machinery.PathFinder.find_spec(name, search) is not None)
            except (OSError, ImportError, ValueError):
                continue
            if exists:
                continue
            line = lines[node.lineno-1]
            prefix = line.encode("utf8")[:node.col_offset].decode("utf8")
            start = offsets[node.lineno-1] + len(prefix.encode("utf-16-le"))//2
            end = offsets[node.lineno-1] + len(line.rstrip("\r\n").encode("utf-16-le"))//2
            errors.append({"line":node.lineno,"column":len(prefix)+1,"start":start,"end":end,
                           "kind":"missing_import","code":612,"message":f"{name} 모듈을 찾지 못했습니다.",
                           "detail":"현재 PyNote Python 및 프로젝트 경로 기준 · 선택적 import일 수 있습니다."})
            if len(errors)>=50:
                return errors
    return errors

class ScriptRunner:
    def __init__(self, root):
        self.root = root
        self.lock = threading.RLock()
        self.process = None
        self.token = ""
        self.path = ""
        self.output = ""
        self.exit_code = None
        self.reason = ""
        self.started = 0
        self.done = True

    def start(self, path):
        import psutil
        with self.lock:
            if not self.done:
                raise ValueError("다른 실행 작업이 진행 중입니다.")
            file, _ = editor_file(self.root, path)
            if file.suffix.lower() != ".py":
                raise ValueError("Python 파일만 실행할 수 있습니다.")
            if psutil.virtual_memory().available <= 512*1024**2:
                raise ValueError("실행할 시스템 메모리가 부족합니다.")
            env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
            process = subprocess.Popen([interpreter(), "-u", str(file)], cwd=str(file.parent),
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, shell=False)
            self.process, self.token, self.path = process, secrets.token_hex(12), path
            self.output, self.exit_code, self.reason = "", None, ""
            self.started, self.done = time.monotonic(), False
            threading.Thread(target=self._read, args=(process,), daemon=True).start()
            threading.Thread(target=self._watch, args=(process,), daemon=True).start()
            return self.status()

    def _read(self, process):
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            while True:
                data = process.stdout.read1(4096)
                if not data:
                    break
                with self.lock:
                    self.output = (self.output + decoder.decode(data))[-160000:]
            code = process.wait()
            with self.lock:
                self.output = (self.output + decoder.decode(b"", final=True))[-160000:]
                self.exit_code, self.done = code, True
        finally:
            process.stdout.close()

    def _watch(self, process):
        import psutil
        while process.poll() is None:
            time.sleep(.25)
            if psutil.virtual_memory().available <= 512*1024**2:
                self.stop("메모리 보호 중단", expected=process)
                return

    def stop(self, reason="사용자 중지", expected=None):
        import psutil
        with self.lock:
            process = self.process
            if process is None or process.poll() is not None or (expected is not None and process is not expected):
                return self.status()
            self.reason = reason
            try:
                parent = psutil.Process(process.pid)
                children = parent.children(recursive=True)
                for child in reversed(children):
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
                process.kill()
            except (psutil.Error, OSError):
                pass
            return self.status()

    def status(self):
        with self.lock:
            return {"run_id":self.token,"path":self.path,"output":self.output,
                    "running":not self.done,"exit_code":self.exit_code,"reason":self.reason,
                    "interpreter":interpreter(),"seconds":round(time.monotonic()-self.started,1) if self.started else 0}
