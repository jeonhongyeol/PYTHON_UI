"""Owned llama-server only. No browser-supplied command or remote host."""

import atexit
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

from app.offline import local_opener, require_local_url

from engine.adaptive import ThreadBudget
from engine import kv_policy
from engine.memory_manager import _cpu, snapshot
from engine.model_profiles import defaults, optional, QWEN_ID, QWEN4B_ID, QWEN6_ID, QWEN35_ID, GRANITE_8B_ID, MINISTRAL_ID

GIB = 1024**3
EMERGENCY_BYTES = GIB // 2
QWEN35_EMERGENCY_CPU = 95
GEMMA12_SETTINGS = {"threads": 1, "start": 65, "stop": 90, "seconds": 3,
                    "reserve": 0.5, "limit": 0, "context": 2048}
OPTIONS = {
    "threads": [1, 2, 3, 4, 6],
    "start": [65, 50, 55, 60, 70, 75, 0],
    "stop": [90, 80, 85, 95, 0],
    "seconds": [3, 2, 5, 8],
    "reserve": [2.5, 3, 3.5, 4, 0.25, 0.5],
    "limit": [4.5, 3.5, 4, 5, 5.5, 6, 8, 0],
    "context": [4096, 8192, 2048, 3072],
}
DEFAULTS = {key: values[0] for key, values in OPTIONS.items()}


def token_log(message):
    """Console only. Never include prompts, code, or generated text."""
    try:
        print(f"[AI {time.strftime('%H:%M:%S')}] {message}", flush=True)
    except (OSError, ValueError):
        pass  # A closed console must not interrupt inference.


class ResponseLimitError(ValueError):
    """A model response reached its output limit, not a download or RAM error."""

    def __init__(self, model, stage, context, input_tokens, output_limit, generated=None, partial="", available_output=None):
        self.output_limit = output_limit
        self.available_output = available_output
        self.partial = partial if isinstance(partial, str) else ""
        actual = str(input_tokens) if input_tokens is not None else "미제공"
        produced = f" · 생성 {generated}토큰" if type(generated) is int else ""
        super().__init__(
            f"AI 출력 토큰 제한 도달 · 모델 {model} · 단계 {stage or '답변'} · "
            f"컨텍스트 {context} · 입력 {actual}토큰 · 출력 한도 {output_limit}토큰{produced} "
            "(finish_reason=length). 요청 또는 참고 코드 범위를 줄여 다시 질문하세요. 원본은 유지됩니다."
        )


class StylePrompt(str):
    """Carry the unstyled alternative locally, never in the model's JSON."""
    def __new__(cls, text, baseline):
        obj = super().__new__(cls, text)
        obj.baseline = baseline
        obj.used = True
        return obj


class InputContextError(ValueError):
    """The tokenized prompt leaves insufficient room for a reply."""


def validated(values):
    if (
        not isinstance(values, dict)
        or values.keys() != OPTIONS.keys()
        or any(
            type(values[k]) not in (int, float) or values[k] not in options
            for k, options in OPTIONS.items()
        )
    ):
        raise ValueError("지원하지 않는 성능 설정입니다.")
    return {k: options[options.index(values[k])] for k, options in OPTIONS.items()}


def low_memory_mode(settings):
    # Explicit opt-in only. Old AI-focus profiles retain their existing guard.
    return settings["limit"] == 0 and settings["reserve"] == 0.25


def reserve(mem, settings=DEFAULTS):
    total = mem.get("total")
    if settings["reserve"] == 0.5 and settings["limit"] == 0:
        return EMERGENCY_BYTES
    if low_memory_mode(settings) and mem.get("commit_available") is not None:
        return EMERGENCY_BYTES
    if settings["limit"] == 0:
        # Focus mode removes the app cap, not the OS emergency margin.
        return max(GIB, total // 20) if total else GIB
    return max(settings["reserve"] * GIB, total * 15 // 100) if total else 4 * GIB


def pressure_reason(mem, settings=DEFAULTS):
    free, rss = mem.get("available"), mem.get("rss")
    margin = reserve(mem, settings)
    if free is None:
        return "시스템 여유 메모리를 측정하지 못했습니다."
    commit = mem.get("commit_available")
    if commit is not None and commit <= EMERGENCY_BYTES:
        return f"Windows 커밋 여유 부족 · {commit / GIB:.2f} GiB · 최소 0.50 GiB"
    if free <= EMERGENCY_BYTES:
        return f"시스템 RAM 긴급 보호 · {free / GIB:.2f} GiB"
    if free < margin:
        return f"시스템 메모리 부족 · 여유 {free / GIB:.2f} GiB · 최소 {margin / GIB:.2f} GiB"
    cap = settings["limit"]
    if cap and (rss or 0) >= cap * GIB:
        return f"앱 메모리 한도 도달 · 사용 {rss / GIB:.2f} GiB · 한도 {cap} GiB"
    return ""


def pressure(mem, settings=DEFAULTS):
    return bool(pressure_reason(mem, settings))


def model_budget(size, context):
    return size + GIB * max(4096, context) // 4096


def check_budget(mem, size, context, settings=DEFAULTS):
    extra = model_budget(size, context)
    free = mem.get("available") or 0
    needed = extra + reserve(mem, settings)
    cap = settings["limit"]
    if settings["reserve"] == 0.5 and cap == 0:
        if not settings["start"] and not settings["stop"]:
            # The emergency profile uses live RAM/commit readings even at startup.
            reason = pressure_reason(mem, settings)
            if reason:
                raise ValueError(f"모델 시작 보류 · {reason}")
            return
        if free < extra + EMERGENCY_BYTES or (mem.get("commit_available") is not None and mem["commit_available"] < extra + EMERGENCY_BYTES):
            raise ValueError("Gemma 4 12B 로드 보류: 모델 예상 메모리와 512MiB 비상 여유를 확보하세요.")
        return
    if low_memory_mode(settings) and mem.get("commit_available") is not None:
        # Keep a conservative startup margin for model buffers/allocations.
        # A mapped GGUF can page in from disk rather than reside wholly in RAM.
        commit = mem["commit_available"]
        commit_needed = extra + GIB
        if free < 3 * GIB // 4 or commit < commit_needed:
            raise ValueError(
                f"대형 모델 로드 보류 · RAM 여유 {free / GIB:.2f} GiB (최소 0.75) · "
                f"Windows 커밋 여유 {commit / GIB:.2f} GiB (예상 필요 {commit_needed / GIB:.2f}) · "
                "가상 메모리 설정 또는 다른 프로그램을 확인하세요."
            )
        return
    if free < needed or (cap and (mem.get("rss") or 0) + extra >= cap * GIB):
        cap_label = f"{cap} GiB" if cap else "해제"
        raise ValueError(
            f"메모리 보호로 모델 로드 보류 · 여유 {free / GIB:.2f} GiB · "
            f"예상 필요 {needed / GIB:.2f} GiB · 앱 한도 {cap_label} · 컨텍스트 {context}. "
            "메모리 여유를 확보하거나 컨텍스트를 낮추세요."
        )


_cpu_sample = threading.local()


def cpu_busy(threshold=65):
    try:
        import psutil

        _cpu_sample.value = psutil.cpu_percent(interval=0.25)
        return _cpu_sample.value >= threshold
    except (ImportError, OSError):
        return False


def wait_for_headroom(cancel, threshold=65):
    _cpu_sample.value = None
    if not threshold:
        if cancel.is_set():
            raise ValueError("처리를 중지했습니다.")
        return
    for _ in range(12):
        if cancel.is_set():
            raise ValueError("처리를 중지했습니다.")
        if not cpu_busy(threshold):
            return
        if cancel.wait(1):
            raise ValueError("처리를 중지했습니다.")
    raise ValueError(
        "CPU 사용량이 계속 높아 AI 실행을 보류했습니다. 잠시 후 다시 시도하세요."
    )


class Phi:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.profiles = {row["id"]: row for row in defaults() + optional()}
        self.verified_optional = {}
        self.current = "phi4-mini"
        self.stage = ""
        self.workflow_active = False
        self.settings = DEFAULTS.copy()
        self.linux_low_ram = os.name != "nt" and os.environ.get("PYNOTE_LINUX_LOW_RAM") == "1"
        self.context = 4096
        self.threads = 1
        self.effective_threads = 1
        self.thread_budget = ThreadBudget()
        self.cpu_backoff = {}
        self.cpu_backoff_until = {}
        self.kv = None
        self.cache_override = None
        self.startup = None
        self.startup_model = ""
        self.ollama = False
        self.lock = threading.Lock()
        self.gate = threading.RLock()
        self.child = None
        self.idle = 10
        self.chat_id = ""
        self.chat_partial = ""
        self.chat_phase = ""
        self.chat_metrics = {}
        self.pressure_stop = False
        self.stop_reason = ""
        self.peak = 0
        self.client = local_opener()
        self.cancel = threading.Event()
        self.url = ""
        self.active = False
        self.override = threading.local()
        self.speed = None

    def configure(self, values, path=None):
        values = validated(values)
        if not self.gate.acquire(False):
            raise ValueError("AI 작업이 끝난 후 저장하세요.")
        try:
            if self.workflow_active or self.active:
                raise ValueError("AI 작업이 끝난 후 저장하세요.")
            if path is not None:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(values), encoding="utf8")
                tmp.replace(path)
            self.close(switching=True)
            self.settings = values
            self.threads = values["threads"]
            self.context = values["context"]
        finally:
            self.gate.release()

    @contextmanager
    def manual(self, row):
        if self.ollama:
            raise ValueError("Gemma GGUF는 기본 시작 모드에서 사용하세요.")
        if not self.gate.acquire(False):
            raise ValueError("다른 AI 작업이 진행 중입니다.")
        old = self.current, self.context, self.settings, self.threads
        try:
            self.close(switching=True)
            self.override.row = row
            self.context = min(4096, max(2048, row["context"]))
            self.threads = 1
            if self.linux_low_ram:
                self.context = min(self.context, self.settings["context"])
            elif row["id"] == "gemma4-12b":
                self.settings = GEMMA12_SETTINGS.copy()
                self.context = 2048
            self.peak = 0
            self.speed = None
            yield
        finally:
            try:
                self.close(switching=True)
            finally:
                self.current, self.context, self.settings, self.threads = old
                self.override.row = None
                self.gate.release()

    def available(self):
        if not self.ollama and os.environ.get("PYNOTE_RUNTIME_FAILED") == "1":
            return []
        manual = getattr(self.override, "row", None)
        if manual:
            return [manual["id"]]
        if self.ollama:
            return ["phi4-mini"]
        return [
            key
            for key, row in self.profiles.items()
            if (self.folder / row["filename"]).is_file()
            and (self.folder / row["filename"]).stat().st_size == row["bytes"]
        ]

    def _begin_request(self):
        if self.pressure_stop:
            self.close(switching=True)
            self.pressure_stop = False
            self.stop_reason = ""
        self.cancel.clear()


    @contextmanager
    def workflow(self, *, keep_warm=False, chat_id="", idle_seconds=None):
        if not self.gate.acquire(False):
            raise ValueError("다른 AI 작업이 진행 중입니다.")
        completed = False
        try:
            self._begin_request()
            self.workflow_active = True
            self.idle = (20 if low_memory_mode(self.settings) else 120) if keep_warm else 10
            if keep_warm and idle_seconds is not None:
                self.idle = min(self.idle, idle_seconds)
            self.chat_partial = ""
            self.chat_phase = ""
            self.chat_metrics = {}
            self.chat_id = chat_id
            yield
            completed = True
        finally:
            try:
                self.used = time.monotonic()
                if self.child is not None and keep_warm and idle_seconds is not None:
                    mem = snapshot()
                    if (mem.get("available") or 0) < max(2 * GIB, reserve(mem, self.settings) + GIB):
                        keep_warm = False
                if self.child is not None and (
                    not keep_warm or not completed or self.cancel.is_set() or self.pressure_stop
                ):
                    self.close(switching=True)
            finally:
                self.chat_id = ""
                self.chat_partial = ""
                self.chat_phase = ""
                self.chat_metrics = {}
                self.workflow_active = False
                self.stage = ""
                self.gate.release()

    def close(self, *, switching=False):
        with self.lock:
            if not switching:
                self.cancel.set()
            child, self.child = self.child, None
            if child and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()

    def _input_batches(self, mem, size):
        if self.linux_low_ram or self.current == "gemma4-12b":
            return 64, 32
        if self.current == QWEN35_ID or low_memory_mode(self.settings):
            return 128, 64
        if self.settings["limit"] == 0:
            return 256, 128
        if self.current in (QWEN4B_ID, QWEN6_ID) and self.current not in self.cpu_backoff:
            # Reserve room for model, context and extra prompt processing buffers.
            needed = model_budget(size, self.context) + GIB // 2
            if ((mem.get("available") or 0) >= reserve(mem, self.settings) + needed
                    and (mem.get("rss") or 0) + needed <= self.settings["limit"] * GIB
                    and (mem.get("commit_available") is None or mem["commit_available"] >= needed + EMERGENCY_BYTES)):
                return 256, 128
        return 64, 32

    def _thread_cap(self):
        if time.monotonic() >= self.cpu_backoff_until.get(self.current, float("inf")):
            self.cpu_backoff_until.pop(self.current, None)
            self.cpu_backoff.pop(self.current, None)
        return min(self.threads, self.cpu_backoff.get(self.current, self.threads))

    def _worker_monitor(self, child):
        if self.current not in (QWEN4B_ID, QWEN6_ID) or type(child.pid) is not int or child.pid <= 0:
            return None
        try:
            import psutil
        except ImportError:
            return None
        try:
            worker = psutil.Process(child.pid)
            worker.cpu_percent()
            count = psutil.cpu_count() or 1
        except (psutil.Error, OSError):
            return None
        # Bound helper threads too, without widening inherited CPU permissions.
        if os.name == "nt":
            try:
                allowed = worker.cpu_affinity()
                if len(allowed) > self.effective_threads:
                    worker.cpu_affinity((allowed[::2] + allowed[1::2])[:self.effective_threads])
            except (psutil.Error, OSError, ValueError, AttributeError):
                pass

        def sample():
            try:
                return worker.cpu_percent() / count
            except (psutil.Error, OSError):
                return None

        return sample

    def watch(self, child):
        monitor = self._worker_monitor(child)
        busy_samples = 0
        if self.current in (QWEN_ID, QWEN4B_ID, QWEN6_ID, QWEN35_ID):
            # psutil needs a baseline on the watcher thread before the first interval.
            _cpu()
        while child.poll() is None:
            time.sleep(0.25)
            with self.lock:
                if child is not self.child:
                    return
                mem = snapshot()
                worker_cpu = monitor() if monitor else None
                self.peak = max(self.peak, mem["rss"] or 0)
                busy_samples = (
                    busy_samples + 1
                    if self.settings["stop"] and (mem.get("cpu") or 0) >= self.settings["stop"]
                    else 0
                )
                self.stop_reason = pressure_reason(mem, self.settings)
                if (not self.stop_reason and self.current in (QWEN_ID, QWEN4B_ID, QWEN6_ID, QWEN35_ID)
                        and (mem.get("cpu") or 0) >= QWEN35_EMERGENCY_CPU):
                    self.stop_reason = f"시스템 CPU 긴급 보호 · {mem['cpu']}% · 기준 {QWEN35_EMERGENCY_CPU}%"
                if not self.stop_reason and busy_samples >= 4 * self.settings["seconds"]:
                    self.stop_reason = f"CPU 고부하 · {mem.get('cpu')}% · 기준 {self.settings['stop']}% · {self.settings['seconds']}초"
                self.pressure_stop = bool(self.stop_reason)
                if self.pressure_stop and "CPU" in self.stop_reason:
                    self.cpu_backoff[self.current] = max(1, min(2, self.effective_threads // 2))
                    if self.current in (QWEN4B_ID, QWEN6_ID):
                        self.cpu_backoff_until[self.current] = time.monotonic() + 300
                        if worker_cpu is not None:
                            self.stop_reason += f" · AI 실행기 약 {worker_cpu:.1f}%"
                        self.stop_reason += f" · {self.effective_threads}스레드 · 5분 내 재시작 시 최대 {self.cpu_backoff[self.current]}스레드"
                # Release an idle worker early when another app needs memory.
                idle = not self.active and not self.workflow_active
                low_headroom = (mem.get("available") or 0) < max(2 * GIB, reserve(mem, self.settings) + GIB)
                if self.pressure_stop or (idle and (low_headroom or time.monotonic() - self.used >= self.idle)):
                    self.cancel.set()
                    if self.pressure_stop:
                        child.kill()
                    else:
                        child.terminate()
                    return

    def request(self, path, data=None, timeout=5):
        req = Request(
            require_local_url(self.url + path),
            None if data is None else json.dumps(data).encode(),
            {"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
        )
        with self.client.open(req, timeout=timeout) as response:
            return json.loads(response.read(1_000_000))

    def start(self):
        pair = self.cache_override or (self.kv.get(self.current, automatic=True) if self.kv else kv_policy.default_pair(self.current))
        self._start_worker(pair)

    def _start_worker(self, pair, fallback=False, legacy=False):
        if os.environ.get("PYNOTE_RUNTIME_FAILED") == "1":
            raise ValueError("실행기 준비 실패. repair_windows.bat로 다시 진단하세요.")
        with self.lock:
            if self.cancel.is_set():
                raise ValueError("모델 작업이 취소됐습니다.")
            if self.child and self.child.poll() is None:
                return
            root = Path(__file__).resolve().parents[2]
            if os.name == "nt":
                bundled = next((root / "runtime").glob("**/llama-server.exe"), None)
                binary = bundled or (shutil.which("llama-server") if self.current not in (QWEN_ID, QWEN4B_ID, QWEN6_ID, QWEN35_ID, GRANITE_8B_ID, MINISTRAL_ID) else None)
            else:
                binary = shutil.which("llama-server")
            row = getattr(self.override, "row", None) or self.profiles[self.current]
            model = (
                Path(row["path"]) if "path" in row else self.folder / row["filename"]
            )
            if not model.is_file() or model.stat().st_size != row["bytes"]:
                raise ValueError(f"{self.current} 미설치 또는 GGUF 크기 불일치. Model 폴더를 확인하세요.")
            if not binary:
                instruction = "install_windows.bat를 실행하세요." if os.name == "nt" else "Linux용 llama-server를 설치하고 PATH에 추가하세요."
                raise ValueError(f"llama-server 미설치. {instruction}")
            mem = snapshot()
            check_budget(mem, model.stat().st_size, self.context, self.settings)
            if self.current in (QWEN_ID, QWEN4B_ID, QWEN6_ID, QWEN35_ID, GRANITE_8B_ID, MINISTRAL_ID):
                if model.is_symlink():
                    raise ValueError("선택 모델은 일반 로컬 GGUF 파일이어야 합니다.")
                stat = model.stat()
                stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                if self.verified_optional.get(model) != stamp:
                    self.chat_phase = f"{self.current} 모델 SHA-256 검증 중"
                    with model.open("rb") as stream:
                        actual = hashlib.file_digest(stream, "sha256").hexdigest()
                    after = model.stat()
                    if actual != row["sha256"] or stamp != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                        raise ValueError("선택 모델 파일 SHA-256 불일치. 수동 설치를 다시 진행하세요.")
                    self.verified_optional[model] = stamp
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            self.key = secrets.token_hex(24)
            self.url = f"http://127.0.0.1:{port}"
            self.used = time.monotonic()
            self.pressure_stop = False
            self.stop_reason = ""
            thread_cap = self._thread_cap()
            if self.linux_low_ram and model.stat().st_size < 2 * GIB:
                thread_cap = min(thread_cap, 2)
            self.effective_threads = self.thread_budget.choose(
                self.current, self.context, self.settings, thread_cap, mem, reserve(mem,self.settings),
                getattr(_cpu_sample, "value", None), cpu_priority=self.linux_low_ram)
            batch, ubatch = self._input_batches(mem, row["bytes"])
            args = [
                str(binary),
                "-m",
                str(model),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--api-key",
                self.key,
                "-c",
                str(self.context),
                "-t",
                str(self.effective_threads),
                "--threads-batch",
                str(self.effective_threads),
                "--batch-size", str(batch),
                "--ubatch-size", str(ubatch),
                "--poll",
                "0",
                "--poll-batch",
                "0",
                "-ngl",
                "0",
                "-np",
                "1",
                "--jinja",
                "--reasoning",
                "off",
                "--no-webui",
                "--offline",
                "--alias",
                self.current,
            ]
            startup = kv_policy.Startup(pair, fallback)
            self.startup = startup
            self.startup_model = self.current
            if not legacy:
                args.extend(kv_policy.flags(pair))
                args.extend(["-lv","4"])
            self.child = subprocess.Popen(
                args, stderr=subprocess.PIPE,
                env={
                    **{key: value for key, value in os.environ.items()
                       if not key.upper().startswith(("LLAMA_ARG_", "LLAMA_OFFLINE", "HF_", "HUGGING_FACE_", "HUGGINGFACE_"))
                       and key.upper() not in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}},
                    "LLAMA_OFFLINE": "1",
                    "LLAMA_ARG_OFFLINE": "1",
                    "HF_HUB_OFFLINE": "1",
                    "TRANSFORMERS_OFFLINE": "1",
                    "HF_HUB_DISABLE_TELEMETRY": "1",
                    "NO_PROXY": "127.0.0.1,::1",
                    "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "MKL_NUM_THREADS": "1",
                    "OMP_WAIT_POLICY": "PASSIVE",
                },
                creationflags=0 if self.settings["limit"] == 0 and self.current != "gemma4-12b" else getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
            )
            reader = threading.Thread(target=startup.consume, args=(self.child.stderr,), daemon=True)
            reader.start()
            atexit.unregister(self.close)
            atexit.register(self.close)
            threading.Thread(target=self.watch, args=(self.child,), daemon=True).start()
        for _ in range(240):
            if (
                self.cancel.wait(0.5)
                or self.child is None
                or self.child.poll() is not None
            ):
                break
            try:
                if self.request("/health", timeout=1).get("status") == "ok":
                    with self.lock:
                        if self.pressure_stop:
                            break
                        if self.current not in self.cpu_backoff_until:
                            self.cpu_backoff.pop(self.current, None)
                    startup.ready = True
                    return
            except OSError:
                pass
        self.close(switching=True)
        reader.join(timeout=1)
        if (not fallback and startup.unsupported and not startup.memory_error
                and not self.pressure_stop and not self.cancel.is_set()):
            self.chat_phase = "캐시 옵션 호환성 문제 · 기본 FP16으로 한 번 재시도"
            return self._start_worker(("off","f16"), fallback=True, legacy=startup.legacy)
        if self.pressure_stop:
            raise ValueError(f"모델 로딩 중단 · {self.current} · {self.stop_reason or '자원 보호'}")
        raise ValueError(
            f"{self.current} 로딩 실패. 메모리와 llama.cpp 버전을 확인하세요."
        )

    def ollama_run(self, system, prompt, limit=None):
        mem = snapshot()
        check_budget(mem, 2491874688, self.context, self.settings)
        self.effective_threads = self.thread_budget.choose(
            self.current, self.context, self.settings, self.threads, mem, reserve(mem,self.settings),
                getattr(_cpu_sample, "value", None))
        payload = {
            "model": "phi4-mini",
            "stream": False,
            "keep_alive": 0 if prompt else "10s",
            "options": {
                "num_ctx": self.context,
                "num_thread": self.effective_threads,
                "num_gpu": 0,
                "num_batch": 64,
                "temperature": 0.15,
                "num_predict": min(limit or self.context // 2, self.context // 2),
            },
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ]
            if prompt
            else [],
        }
        req = Request(
            "http://127.0.0.1:11434/api/chat",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        if prompt:
            token_log(f"Ollama 전송 · phi4-mini · 출력 한도 {payload['options']['num_predict']}토큰")
        try:
            with self.client.open(req, timeout=900) as response:
                body = json.loads(response.read(200001))
        except OSError as exc:
            raise ValueError(
                "Ollama에서 phi4-mini를 열 수 없습니다. 로컬 서비스와 ollama list를 확인하세요."
            ) from exc
        if self.cancel.is_set() or body.get("error") or not body.get("done"):
            raise ValueError("Ollama 요청이 중단됐습니다.")
        if not prompt:
            return "Ollama 준비 완료"
        content = body.get("message", {}).get("content", "")
        status = "출력 한도 도달" if body.get("done_reason") == "length" else "응답 수신"
        token_log(f"Ollama {status} · 입력 {body.get('prompt_eval_count', '미제공')} · 생성 {body.get('eval_count', '미제공')} 토큰")
        if body.get("done_reason") == "length":
            raise ResponseLimitError(self.current, self.stage, self.context,
                                     body.get("prompt_eval_count"), payload["options"]["num_predict"],
                                     body.get("eval_count"), partial=content)
        if not content.strip():
            raise ValueError("Ollama가 빈 응답을 반환했습니다. 원본은 유지됩니다.")
        return content

    def run(self, system, prompt, model="phi4-mini", limit=None):
        if not self.gate.acquire(False):
            raise ValueError("다른 AI 작업이 진행 중입니다.")
        self.active = True
        try:
            if not self.workflow_active:
                self._begin_request()
            if self.cancel.is_set():
                raise ValueError("자동 처리를 중지했습니다.")
            manual = getattr(self.override, "row", None)
            if manual:
                model = manual["id"]
            elif model not in self.profiles:
                raise ValueError("등록되지 않은 모델입니다.")
            if self.current != model:
                self.close(switching=True)
                self.current = model
            stage = self.stage
            self.stage = "CPU 여유 확인 · " + (stage or self.current)
            try:
                wait_for_headroom(self.cancel, self.settings["start"])
            finally:
                self.stage = stage
            if self.cancel.is_set():
                raise ValueError("처리를 중지했습니다.")
            if self.ollama:
                if model != "phi4-mini":
                    raise ValueError("Qwen 및 다른 GGUF는 로컬 llama.cpp 모드에서만 실행합니다.")
                return self.ollama_run(system, prompt, limit)
            for attempt in range(2):
                try:
                    result = self._generate(system, prompt, limit)
                    if self.cancel.is_set():
                        raise ValueError("작업이 중지되어 결과를 적용하지 않았습니다.")
                    return result
                except (ConnectionError, URLError, json.JSONDecodeError) as exc:
                    if (
                        attempt
                        or isinstance(exc, HTTPError)
                        and exc.code < 500
                        or self.cancel.is_set()
                        or self.pressure_stop
                        or bool(self.chat_partial)
                        or pressure(snapshot(), self.settings)
                    ):
                        raise
                    self.stage = "모델 연결 복구 · 1회 재시도"
                    self.close(switching=True)
                    wait_for_headroom(self.cancel, self.settings["start"])
                    if self.cancel.is_set():
                        raise ValueError("처리를 중지했습니다.") from exc
        except (KeyError, OSError, IndexError, ValueError, IncompleteRead) as err:
            # Streaming may notice cancellation before the killed worker closes its socket.
            if isinstance(err, ValueError) and not isinstance(err, json.JSONDecodeError):
                if not (self.pressure_stop and self.cancel.is_set()):
                    raise
            self.close()
            if self.pressure_stop:
                raise ValueError(
                    f"AI 추론 중단 · 모델 {self.current} · 단계 {self.stage or '답변'} · {self.stop_reason or '자원 보호'} · 원본 유지"
                ) from err
            raise ValueError(
                f"AI 통신 실패 · 모델 {self.current} · 단계 {self.stage or '답변'} · {type(err).__name__} · llama-server 콘솔을 확인하세요."
            ) from err
        finally:
            self.used = time.monotonic()
            self.active = False
            self.gate.release()

    def stream_completion(self, payload):
        """Read local OpenAI-compatible SSE; only the matching chat may poll its text."""
        req = Request(
            require_local_url(self.url + "/v1/chat/completions"),
            json.dumps({**payload, "stream": True}).encode(),
            {"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
        )
        parts, finish, timing, usage = [], None, {}, {}
        received = published = 0
        last_publish = 0.0
        last_log = None
        generation_started = None
        structured = bool(self.chat_metrics.get("structured"))
        try:
            response = self.client.open(req, timeout=900)
        except HTTPError as exc:
            if exc.code not in (400, 422):
                raise
            # Compatibility with older local runtimes; never repeat a partial stream.
            self.chat_phase = "입력 분석 및 답변 생성 중 · 일괄 응답"
            return self.request("/v1/chat/completions", payload, 900)
        with response:
            for line in response:
                if self.cancel.is_set():
                    raise ValueError("처리를 중지했습니다.")
                if len(line) > 1_000_000:
                    raise ValueError("로컬 AI 스트림 응답이 너무 큽니다.")
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                event = json.loads(data)
                if event.get("error"):
                    raise ValueError("로컬 AI 스트림에서 오류가 발생했습니다.")
                timing = event.get("timings") or timing
                usage = event.get("usage") or usage
                for choice in event.get("choices") or []:
                    delta = (choice.get("delta") or {}).get("content")
                    if isinstance(delta, str) and delta:
                        parts.append(delta)
                        received += len(delta)
                        if received > 200_000:
                            raise ValueError("로컬 AI 응답 크기 제한에 도달했습니다.")
                        now = time.monotonic()
                        if last_log is None or now - last_log >= 5:
                            last_log = now
                            tokens = usage.get("completion_tokens", timing.get("predicted_n"))
                            progress = f"{tokens}토큰" if isinstance(tokens, int) else f"{received}자 수신"
                            token_log(f"생성 중 · {progress}")
                        if generation_started is None:
                            generation_started = now
                            self.chat_metrics["first_seconds"] = round(now-self.chat_metrics.get("generation_id",now),3)
                        self.chat_phase = "수정안 생성 중" if structured else "답변 생성 중"
                        # Publish snapshots in batches, not once for every model token.
                        # The first delta is retained immediately for retry protection.
                        if not published or received - published >= 128 or now - last_publish >= 0.5:
                            self.chat_partial = "".join(parts)
                            published = received
                            last_publish = now
                            self.chat_metrics = {**self.chat_metrics, "generated_chars": received,
                                                 "live_generation_seconds": round(now - generation_started, 2)}
                    finish = choice.get("finish_reason") or finish
        self.chat_partial = "".join(parts)
        self.chat_metrics = {**self.chat_metrics, "generated_chars": received}
        if not finish:
            raise ValueError("로컬 AI 스트림이 완료 전에 끊겼습니다. 콘솔을 확인하세요.")
        return {"choices": [{"finish_reason": finish, "message": {"content": self.chat_partial}}],
                "timings": timing, "usage": usage}

    def _generate(self, system, prompt, limit):
        structured = self.stage.startswith("파일 부분 수정")
        live = bool(self.chat_id and (self.stage.startswith("AI 채팅") or structured))
        if live:
            self.chat_partial = ""
            self.chat_phase = "모델 준비"
        started = time.monotonic()
        self.start()
        if live:
            self.chat_metrics = {"load_seconds": round(time.monotonic() - started, 2), "structured": structured, "generation_id": started}
            if self.startup:
                self.chat_metrics["cache_status"] = self.startup.describe()
        reason = pressure_reason(snapshot(), self.settings)
        if reason:
            self.close()
            raise ValueError(f"AI 추론 보류 · 모델 {self.current} · 단계 {self.stage or '답변'} · {reason}")
        if not prompt:
            return "준비 완료"
        def measure(system, prompt):
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ]
            opts = {
                "messages": messages,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            rendered = self.request("/apply-template", opts)["prompt"]
            count = len(
                self.request("/tokenize", {"content": rendered, "parse_special": True})[
                    "tokens"
                ]
            )
            return opts, count

        opts, count = measure(system, prompt)
        if isinstance(prompt, StylePrompt):
            # Compare the complete rendered inputs before starting a single generation.
            original, ceiling = measure(*prompt.baseline)
            prompt.used = count <= ceiling
            if not prompt.used:
                opts, count = original, ceiling
        # User-facing code replies may use more than half the context, but
        # never exceed the actual remaining context or bypass memory checks.
        max_output = self.context * 3 // 4 if live or structured or self.stage.startswith("AI 채팅") else self.context // 2
        budget = min(max_output, self.context - count - 64)
        if budget < 256:
            raise InputContextError(f"AI 입력 컨텍스트 부족 · 모델 {self.current} · 단계 {self.stage or '답변'} · 컨텍스트 {self.context} · 입력 {count}토큰 · 남은 출력 예산 {budget}토큰. 선택 범위를 줄이거나 메모리가 충분할 때 8192로 변경하세요.")
        output_limit = min(limit or budget, budget)
        payload = dict(**opts, model=self.current, temperature=0.15, max_tokens=output_limit, cache_prompt=True)
        token_log(f"전송 · {self.current} · 입력 {count}토큰 · 출력 한도 {output_limit}토큰 · 컨텍스트 {self.context}")
        if live:
            self.chat_metrics = {**self.chat_metrics, "input_tokens": count, "output_limit": output_limit}
            self.chat_phase = f"입력 분석 중 · {count}토큰"
            response = self.stream_completion(payload)
        else:
            response = self.request("/v1/chat/completions", payload, 900)
        timing = response.get("timings") or {}
        if live:
            if self.cache_override is None:
                self.thread_budget.observe(self.current,self.context,self.effective_threads,timing)
            self.chat_metrics = {**self.chat_metrics,"effective_threads":self.effective_threads}
        self.speed = timing.get("predicted_per_second")
        if (
            self.speed is None
            and timing.get("predicted_ms")
            and timing.get("predicted_n")
        ):
            self.speed = timing["predicted_n"] * 1000 / timing["predicted_ms"]
        generated = (response.get("usage") or {}).get("completion_tokens", timing.get("predicted_n"))
        item = response["choices"][0]
        status = "출력 한도 도달" if item.get("finish_reason") == "length" else "응답 수신"
        amount = f"{generated}토큰" if isinstance(generated, int) else "토큰 수 미제공"
        speed = f" · {self.speed:.2f}토큰/초" if isinstance(self.speed, (int, float)) else ""
        token_log(f"{status} · 생성 {amount}{speed}")
        if live:
            self.chat_metrics = {**self.chat_metrics, "tokens_s": self.speed,
                                 "generated_tokens": generated,
                                 "prompt_seconds": timing["prompt_ms"] / 1000 if isinstance(timing.get("prompt_ms"), (int, float)) else None,
                                 "generation_seconds": timing["predicted_ms"] / 1000 if isinstance(timing.get("predicted_ms"), (int, float)) else None}
        if live:
            self.chat_metrics = {**self.chat_metrics, "finish_reason": item.get("finish_reason")}
        if item["finish_reason"] == "length":
            raise ResponseLimitError(self.current, self.stage, self.context, count, output_limit, generated,
                                     partial=item["message"].get("content") or "", available_output=budget)
        if item["finish_reason"] != "stop" or not item["message"]["content"]:
            raise ValueError(f"AI 응답 종료 이상 · 모델 {self.current} · 단계 {self.stage or '답변'} · 종료 사유 {item['finish_reason']} 또는 빈 응답. 원본을 유지합니다.")
        return item["message"]["content"]
