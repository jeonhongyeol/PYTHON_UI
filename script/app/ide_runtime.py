"""Local interpreter diagnostics and explicit saved-script execution.

No project imports are performed during inspection. Execution is an explicit
user action, not a sandbox and not an AI tool.
"""
import ast
import importlib.machinery
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import secrets

from app.project import editor_file

def interpreter_path(executable):
    """Keep a virtualenv symlink. Resolving it would point at the base interpreter."""
    path = Path(executable)
    if path.is_symlink():
        return str(path.parent.resolve() / path.name)
    return str(path.resolve())


def interpreter():
    return interpreter_path(sys.executable)


def interpreter_choices(root):
    """Current Python and project virtualenvs. Packages are not imported."""
    current = interpreter()
    rows = []
    seen = set()
    candidates = [Path(current)]
    base = Path(root).absolute()
    for folder in (".venv", "venv"):
        for name in ("bin/python", "bin/python3", "Scripts/python.exe"):
            candidates.append(base / folder / name)
    for path in candidates:
        try:
            if not path.is_file():
                continue
            if path != Path(current):
                from engine.project_guide import safe_path
                safe_path(base, path.parent.relative_to(base))
                cfg = path.parent.parent / "pyvenv.cfg"
                safe_path(base, cfg.relative_to(base))
                if not cfg.is_file():
                    continue
            shown = interpreter_path(path)
        except (OSError, ValueError, RuntimeError):
            continue
        if shown in seen:
            continue
        seen.add(shown)
        version = ".".join(str(part) for part in sys.version_info[:3]) if shown == current else configured_version(shown)
        rows.append({"path": shown, "version": version})
    return rows


WATCHED_PACKAGES = ("pandas", "requests", "beautifulsoup4", "lxml")
_PACKAGE_NAME = re.compile(r"(?im)^Name:\s*([A-Za-z0-9_.-]+)\s*$")
_PACKAGE_VERSION = re.compile(r"(?im)^Version:\s*([A-Za-z0-9_.+-]+)\s*$")
_PY_VERSION = re.compile(r"^\d+\.\d+\.\d+$")


def configured_version(executable):
    """Read venv metadata, never execute a discovered executable."""
    path = Path(interpreter_path(executable)).parent.parent / "pyvenv.cfg"
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
            return ""
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = re.search(r"(?mi)^version\s*=\s*(\d+\.\d+\.\d+)\s*$", text)
    return match.group(1) if match else ""


def site_folders(executable):
    """Site-packages next to an interpreter. The packages themselves are not imported."""
    path = Path(interpreter_path(executable))
    root = path.parent.parent
    folders = []
    library = root / "lib"
    if library.is_dir():
        folders.extend(item for item in sorted(library.glob("python*/site-packages")) if item.is_dir())
    windows = root / "Lib" / "site-packages"
    if windows.is_dir():
        folders.append(windows)
    return folders


def read_package(metadata):
    path = Path(metadata)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
            return None
        text = path.read_text(encoding="utf-8", errors="replace")[:8000]
    except OSError:
        return None
    name = _PACKAGE_NAME.search(text)
    if name is None:
        return None
    version = _PACKAGE_VERSION.search(text)
    return {"name": name.group(1), "version": version.group(1) if version else ""}


def packages_in(directories):
    found = []
    seen = set()
    for folder in directories:
        root = Path(folder)
        if not root.is_dir():
            continue
        for metadata in sorted(root.glob("*.dist-info/METADATA")):
            item = read_package(metadata)
            if item is None:
                continue
            key = item["name"].lower().replace("_", "-")
            if key in seen:
                continue
            seen.add(key)
            found.append(item)
            if len(found) >= 200:
                return found
    return found


def probe_version(executable):
    """Ask the interpreter for its own version. This does not import project packages."""
    path = interpreter_path(executable)
    if not Path(path).is_file():
        return ""
    try:
        completed = subprocess.run(
            [path, "-c", "import sys; print(sys.version.split()[0], end='')"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    text = (completed.stdout or "").strip()
    return text if completed.returncode == 0 and _PY_VERSION.fullmatch(text) else ""


def environment_report(executable=None, directories=None):
    """Package names and versions from METADATA. Nothing is installed or imported."""
    path = interpreter_path(executable) if executable else interpreter()
    if directories is None:
        folders = list(sys.path) if path == interpreter() else site_folders(path)
    else:
        folders = list(directories)
    found = {}
    for item in packages_in(folders):
        found.setdefault(item["name"].lower().replace("_", "-"), item)
    packages = []
    for name in WATCHED_PACKAGES:
        item = found.get(name)
        packages.append({"name": name, "version": item["version"] if item else "", "present": item is not None})
    if executable is None or path == interpreter():
        version = ".".join(str(part) for part in sys.version_info[:3])
    else:
        version = configured_version(path)
    return {"path": path, "version": version, "packages": packages, "auto_install": False}

WINDOWS_MODULES = {"winreg", "msvcrt", "winsound", "nt", "_winapi"}
UNIX_MODULES = {"fcntl", "pwd", "grp", "termios", "resource", "syslog"}


def optional_import(tree, node):
    """An import inside try/except ImportError is optional. Do not warn about it."""
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    current = node
    while current in parents:
        parent = parents[current]
        if isinstance(parent, ast.Try) and current in parent.body:
            for handler in parent.handlers:
                caught = handler.type
                if caught is None:
                    return True
                names = []
                if isinstance(caught, ast.Name):
                    names = [caught.id]
                elif isinstance(caught, ast.Tuple):
                    names = [item.id for item in caught.elts if isinstance(item, ast.Name)]
                if any(name in {"ImportError", "ModuleNotFoundError", "Exception"} for name in names):
                    return True
        current = parent
    return False


def import_diagnostics(source, root, relative, executable=None):
    tree = ast.parse(source)
    folder = (Path(root) / relative).parent
    alternate = bool(executable and interpreter_path(executable) != interpreter())
    if alternate:
        # Do not execute the target interpreter or import its packages. Its
        # stdlib, .pth files and editable installs may differ; absence is uncertain.
        paths = [str(item) for item in site_folders(executable)]
    else:
        paths = list(sys.path)
    search = list(dict.fromkeys([str(folder), str(root), *paths]))
    lines = source.split("\n")
    lines = [line + "\n" for line in lines[:-1]] + [lines[-1]]
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line.encode("utf-16-le")) // 2)
    errors = []
    cache = {}
    def exists(module):
        if module in cache:
            return cache[module]
        parts = module.split(".")
        top = parts[0]
        try:
            spec = (importlib.machinery.BuiltinImporter.find_spec(top)
                    or importlib.machinery.FrozenImporter.find_spec(top)
                    or importlib.machinery.PathFinder.find_spec(top, search))
            for index in range(1, len(parts)):
                if spec is None or spec.submodule_search_locations is None:
                    spec = None
                    break
                spec = importlib.machinery.PathFinder.find_spec(
                    ".".join(parts[:index+1]), spec.submodule_search_locations)
            answer = spec is not None
        except (OSError, ImportError, ValueError, AttributeError):
            answer = None
        cache[module] = answer
        return answer
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules = [node.module]
        else:
            continue
        if optional_import(tree, node):
            continue
        for name in modules:
            if alternate or exists(name) is not False:
                continue
            line = lines[node.lineno-1]
            prefix = line.encode("utf8")[:node.col_offset].decode("utf8")
            start = offsets[node.lineno-1] + len(prefix.encode("utf-16-le"))//2
            end = offsets[node.lineno-1] + len(line.rstrip("\r\n").encode("utf-16-le"))//2
            top = name.split(".", 1)[0]
            if top in WINDOWS_MODULES:
                kind, message = "platform", "Windows 전용 모듈입니다. 이 환경에는 없을 수 있습니다."
            elif top in UNIX_MODULES:
                kind, message = "platform", "Linux 전용 모듈입니다. 이 환경에는 없을 수 있습니다."
            else:
                kind, message = "missing_import", f"{name} 모듈을 찾지 못했습니다."
            errors.append({"line":node.lineno,"column":len(prefix)+1,"start":start,"end":end,
                           "severity":"warning","kind":kind,"code":612,"message":message,
                           "detail":"현재 PyNote Python 및 프로젝트 경로 기준입니다. 정적 분석이며 실행 결과는 확인하지 않습니다."})
            if len(errors)>=50:
                return errors
    return errors


def run_guard(runner, path, confirmed, ai_busy):
    """Refuse a run that is unconfirmed, busy, or already executing the same file."""
    if confirmed is not True:
        raise ValueError("실행 확인이 필요합니다.")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("실행할 파일을 확인하세요.")
    if ai_busy:
        raise ValueError("AI 작업이 진행 중입니다. 완료 후 실행하세요.")
    if not runner.done:
        if runner.path == path:
            raise ValueError("이 파일은 이미 실행 중입니다.")
        raise ValueError("다른 실행 작업이 진행 중입니다.")
    return True


OUTPUT_LIMIT = 160000


def owned_process(process, expected=None):
    """The live process this run started. Nothing else is a stop target."""
    if process is None or (expected is not None and process is not expected):
        return None
    try:
        running = process.poll() is None
    except OSError:
        return None
    if not running:
        return None
    return process


def shutdown_runner(runner):
    """Stop only the run PyNote started when the server closes."""
    return runner.stop("PyNote 종료")


def descendant_pids(pid):
    """Child processes of one started run. Other pids are not included."""
    found = []
    seen = set()
    pending = [pid]
    while pending:
        current = pending.pop()
        for child in _child_pids(current):
            if child in seen:
                continue
            seen.add(child)
            found.append(child)
            pending.append(child)
    return found


def _child_pids(pid):
    root = Path("/proc")
    if not root.is_dir():
        return []
    children = []
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        end = stat.rfind(")")
        fields = stat[end + 2:].split()
        if len(fields) > 1 and fields[1] == str(pid):
            children.append(int(entry.name))
    return children


def stop_owned(process):
    """Kill the started process and its children, never a different pid."""
    try:
        import psutil
    except ImportError:
        psutil = None
    if psutil is not None:
        try:
            parent = psutil.Process(process.pid)
            for child in reversed(parent.children(recursive=True)):
                try:
                    child.kill()
                except psutil.Error:
                    pass
        except psutil.Error:
            pass
    for child in reversed(descendant_pids(process.pid)):
        try:
            os.kill(child, signal.SIGKILL)
        except OSError:
            pass
    try:
        process.kill()
    except OSError:
        pass


TRACE_FRAME = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+)')


def traceback_locations(text, root):
    """Project file and line pairs from a real traceback. Other output has none."""
    marker = "Traceback (most recent call last)"
    if marker not in text:
        return []
    base = Path(root).resolve()
    found = []
    seen = set()
    for match in TRACE_FRAME.finditer(text.rsplit(marker, 1)[1]):
        line = int(match.group("line"))
        if line < 1:
            continue
        relative = _project_file(base, match.group("path"))
        if not relative or (relative, line) in seen:
            continue
        seen.add((relative, line))
        found.append({"path": relative, "line": line})
    return found


def _project_file(root, path_text):
    candidate = Path(path_text)
    if not candidate.is_absolute():
        candidate = root / path_text
    try:
        relative = candidate.resolve().relative_to(root)
    except (OSError, ValueError):
        return ""
    if not (root / relative).is_file():
        return ""
    return relative.as_posix()


def run_log_question(output, error_code=None):
    """A question only from captured output. Blank output creates no text."""
    if not isinstance(output, str) or not output.strip():
        return {}
    failed = error_code == 613 or "Traceback (most recent call last)" in output
    question = "실행 결과의 오류 원인을 확인하고 필요한 부분만 수정해줘." if failed else "실행 결과를 확인해줘."
    return {"log": output[-24000:], "question": question}


def append_output(current, piece, limit=OUTPUT_LIMIT):
    """Keep the tail once the captured text is too long. An empty piece adds nothing."""
    if not piece:
        return current, False
    combined = current + piece
    if len(combined) > limit:
        return combined[-limit:], True
    return combined, False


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
        self.truncated = False
        self.read_error = ""
        self.elapsed = 0
        self.selected = ""

    def chosen(self):
        return self.selected or interpreter()

    def use(self, path):
        with self.lock:
            if not self.done:
                raise ValueError("실행 중에는 Python 환경을 변경할 수 없습니다.")
            if not isinstance(path, str) or path not in {item["path"] for item in interpreter_choices(self.root)}:
                raise ValueError("프로젝트에서 찾은 Python만 선택할 수 있습니다.")
            self.selected = path
            return path

    def start(self, path):
        from engine.memory_manager import snapshot, emergency_reason
        with self.lock:
            run_guard(self, path, True, False)
            file, _ = editor_file(self.root, path)
            if file.suffix.lower() != ".py":
                raise ValueError("Python 파일만 실행할 수 있습니다.")
            reason = emergency_reason(snapshot())
            if reason:
                raise ValueError(reason)
            env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
            selected = self.chosen()
            if selected not in {item["path"] for item in interpreter_choices(self.root)}:
                raise ValueError("Python 실행 환경이 변경되었습니다. 다시 선택하세요.")
            process = subprocess.Popen([selected, "-u", str(file)], cwd=str(file.parent),
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, shell=False)
            self.run_interpreter = selected
            self.process, self.token, self.path = process, secrets.token_hex(12), path
            self.output, self.exit_code, self.reason = "", None, ""
            self.started, self.done = time.monotonic(), False
            self.truncated, self.read_error, self.elapsed = False, "", 0
            threading.Thread(target=self._read, args=(process,), daemon=True).start()
            threading.Thread(target=self._watch, args=(process,), daemon=True).start()
            return self.status()

    def _read(self, process):
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        read_error = ""
        try:
            while True:
                try:
                    data = process.stdout.read1(4096)
                except OSError:
                    read_error = "파이프 읽기에 실패했습니다."
                    break
                if not data:
                    break
                text = decoder.decode(data)
                with self.lock:
                    kept, cut = append_output(self.output, text)
                    self.output = kept
                    self.truncated = self.truncated or cut
            try:
                code = process.wait()
            except OSError:
                code = None
                if not read_error:
                    read_error = "파이프 읽기에 실패했습니다."
            with self.lock:
                kept, cut = append_output(self.output, decoder.decode(b"", final=True))
                self.output = kept
                self.truncated = self.truncated or cut
                self.exit_code, self.done = code, True
                self.read_error = read_error
                self.elapsed = round(time.monotonic()-self.started,1)
        finally:
            try:
                process.stdout.close()
            except OSError:
                pass

    def _watch(self, process):
        from engine.memory_manager import snapshot, emergency_reason
        while process.poll() is None:
            time.sleep(.25)
            reason = emergency_reason(snapshot())
            if reason:
                self.stop("메모리 보호 중단 · " + reason, expected=process)
                return

    def stop(self, reason="사용자 중지", expected=None):
        with self.lock:
            process = owned_process(self.process, expected)
            if process is None:
                return self.status()
            self.reason = reason
            stop_owned(process)
            return self.status()

    def status(self):
        with self.lock:
            if not self.token:
                return {"active": False, "running": False, "interpreter": self.chosen()}
            payload = {"active": True, "run_id":self.token,"path":self.path,"output":self.output,
                    "running":not self.done,"exit_code":self.exit_code,"reason":self.reason,
                    "interpreter":getattr(self, "run_interpreter", self.chosen()),"seconds":round(time.monotonic()-self.started,1) if not self.done else self.elapsed,
                    "truncated":self.truncated}
            if self.done and self.exit_code not in (0, None) and not self.reason:
                from engine.error_codes import ERRORS
                title, hint = ERRORS[613]
                payload["error_code"] = 613
                payload["error_title"] = title
                payload["error_hint"] = hint
            if self.read_error:
                payload["read_error"] = self.read_error
            locations = traceback_locations(self.output, self.root)
            if locations:
                payload["locations"] = locations
            return payload
