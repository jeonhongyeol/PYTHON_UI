"""Owned llama-server only. No browser-supplied command or remote host."""

import atexit
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from engine.memory_manager import snapshot
from engine.model_profiles import defaults

GIB = 1024**3
OPTIONS = {
    "threads": [1, 2, 4, 6],
    "start": [65, 50, 55, 60, 70, 75],
    "stop": [90, 80, 85, 95],
    "seconds": [3, 2, 5, 8],
    "reserve": [2.5, 3, 3.5, 4],
    "limit": [4.5, 3.5, 4, 5, 5.5, 6],
    "context": [4096, 8192],
}
DEFAULTS = {key: values[0] for key, values in OPTIONS.items()}


class ResponseLimitError(ValueError):
    """A model response reached its output limit, not a download or RAM error."""

    def __init__(self, model, stage, context, input_tokens, output_limit, generated=None, partial=""):
        self.output_limit = output_limit
        self.partial = partial if isinstance(partial, str) else ""
        actual = str(input_tokens) if input_tokens is not None else "미제공"
        produced = f" · 생성 {generated}토큰" if type(generated) is int else ""
        super().__init__(
            f"AI 출력 토큰 제한 도달 · 모델 {model} · 단계 {stage or '답변'} · "
            f"컨텍스트 {context} · 입력 {actual}토큰 · 출력 한도 {output_limit}토큰{produced} "
            "(finish_reason=length). 요청 또는 참고 코드 범위를 줄여 다시 질문하세요. 원본은 유지됩니다."
        )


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


def reserve(mem, settings=DEFAULTS):
    # Leave at least 15% free, retaining the conservative fallback if unknown.
    total = mem.get("total")
    return max(settings["reserve"] * GIB, total * 15 // 100) if total else 4 * GIB


def pressure(mem, settings=DEFAULTS):
    return (mem.get("available") or 0) < reserve(mem, settings) or (
        mem.get("rss") or 0
    ) >= settings["limit"] * GIB


def check_budget(mem, size, context, settings=DEFAULTS):
    # Include context/cache overhead once. Do not count already resident RAM twice.
    extra = size + GIB * max(4096, context) // 4096
    free = mem.get("available") or 0
    needed = extra + reserve(mem, settings)
    if free < needed or (mem.get("rss") or 0) + extra >= settings["limit"] * GIB:
        raise ValueError(
            f"메모리 보호로 추론 보류 · 여유 {free / GIB:.2f} GiB, 필요 {needed / GIB:.2f} GiB, "
            f"앱 한도 {settings['limit']} GiB. 다른 작업이 끝난 후 다시 요청하세요."
        )


def cpu_busy(threshold=65):
    try:
        import psutil

        return psutil.cpu_percent(interval=0.25) >= threshold
    except (ImportError, OSError):
        return False


def wait_for_headroom(cancel, threshold=65):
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
        self.profiles = {row["id"]: row for row in defaults()}
        self.current = "phi4-mini"
        self.stage = ""
        self.workflow_active = False
        self.settings = DEFAULTS.copy()
        self.context = 4096
        self.threads = 1
        self.ollama = False
        self.lock = threading.Lock()
        self.gate = threading.RLock()
        self.child = None
        self.idle = 10
        self.pressure_stop = False
        self.peak = 0
        self.client = build_opener(ProxyHandler({}))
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
        old = self.current, self.context
        try:
            self.close(switching=True)
            self.override.row = row
            self.context = min(4096, max(2048, row["context"]))
            self.peak = 0
            self.speed = None
            yield
        finally:
            try:
                self.close(switching=True)
            finally:
                self.current, self.context = old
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

    @contextmanager
    def workflow(self):
        if not self.gate.acquire(False):
            raise ValueError("다른 AI 작업이 진행 중입니다.")
        try:
            self.cancel.clear()
            self.workflow_active = True
            yield
        finally:
            try:
                if self.child is not None:
                    self.close(switching=True)
            finally:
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

    def watch(self, child):
        busy_samples = 0
        while child.poll() is None:
            time.sleep(0.5)
            with self.lock:
                if child is not self.child:
                    return
                mem = snapshot()
                self.peak = max(self.peak, mem["rss"] or 0)
                busy_samples = (
                    busy_samples + 1
                    if (mem.get("cpu") or 0) >= self.settings["stop"]
                    else 0
                )
                self.pressure_stop = (
                    pressure(mem, self.settings)
                    or busy_samples >= 2 * self.settings["seconds"]
                )
                if self.pressure_stop or (
                    not self.active and time.monotonic() - self.used >= self.idle
                ):
                    self.cancel.set()
                    child.terminate()
                    return

    def request(self, path, data=None, timeout=5):
        req = Request(
            self.url + path,
            None if data is None else json.dumps(data).encode(),
            {"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
        )
        with self.client.open(req, timeout=timeout) as response:
            return json.loads(response.read(1_000_000))

    def start(self):
        if os.environ.get("PYNOTE_RUNTIME_FAILED") == "1":
            raise ValueError("실행기 준비 실패. repair_windows.bat로 다시 진단하세요.")
        with self.lock:
            if self.cancel.is_set():
                raise ValueError("모델 작업이 취소됐습니다.")
            if self.child and self.child.poll() is None:
                return
            root = Path(__file__).resolve().parents[2]
            binary = next(
                (root / "runtime").glob("**/llama-server.exe"), None
            ) or shutil.which("llama-server")
            row = getattr(self.override, "row", None) or self.profiles[self.current]
            model = (
                Path(row["path"]) if "path" in row else self.folder / row["filename"]
            )
            if (
                not binary
                or not model.is_file()
                or model.stat().st_size != row["bytes"]
            ):
                raise ValueError(
                    f"{self.current} 미설치. install_windows.bat 또는 Model 폴더를 확인하세요."
                )
            mem = snapshot()
            check_budget(mem, model.stat().st_size, self.context, self.settings)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            self.key = secrets.token_hex(24)
            self.url = f"http://127.0.0.1:{port}"
            self.used = time.monotonic()
            self.pressure_stop = False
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
                str(self.threads),
                "--threads-batch",
                str(self.threads),
                "--batch-size",
                "64",
                "--ubatch-size",
                "32",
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
                "--alias",
                self.current,
            ]
            self.child = subprocess.Popen(
                args,
                env={
                    **os.environ,
                    "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "MKL_NUM_THREADS": "1",
                    "OMP_WAIT_POLICY": "PASSIVE",
                },
                creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
            )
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
                    return
            except OSError:
                pass
        self.close()
        if self.pressure_stop:
            raise ValueError("CPU 또는 메모리 보호로 모델 로딩을 중지했습니다.")
        raise ValueError(
            f"{self.current} 로딩 실패. 메모리와 llama.cpp 버전을 확인하세요."
        )

    def ollama_run(self, system, prompt, limit=None):
        check_budget(snapshot(), 2491874688, self.context, self.settings)
        payload = {
            "model": "phi4-mini",
            "stream": False,
            "keep_alive": 0 if prompt else "10s",
            "options": {
                "num_ctx": self.context,
                "num_thread": self.threads,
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
        try:
            with self.client.open(req, timeout=360) as response:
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
                self.cancel.clear()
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
                        or pressure(snapshot(), self.settings)
                    ):
                        raise
                    self.stage = "모델 연결 복구 · 1회 재시도"
                    self.close(switching=True)
                    wait_for_headroom(self.cancel, self.settings["start"])
                    if self.cancel.is_set():
                        raise ValueError("처리를 중지했습니다.") from exc
        except (KeyError, OSError, IndexError, json.JSONDecodeError) as err:
            self.close()
            if self.pressure_stop:
                raise ValueError(
                    "CPU 또는 메모리 보호를 위해 모델을 내렸습니다. 원본은 유지됩니다."
                ) from err
            raise ValueError(
                "모델이 중지됐거나 llama-server 응답을 읽지 못했습니다."
            ) from err
        finally:
            self.used = time.monotonic()
            self.active = False
            self.gate.release()

    def _generate(self, system, prompt, limit):
        self.start()
        if pressure(snapshot(), self.settings):
            self.close()
            raise ValueError("앱 메모리 사용량이 높아 추론을 보류합니다.")
        if not prompt:
            return "준비 완료"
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
        budget = min(self.context // 2, self.context - count - 64)
        if budget < 256:
            raise InputContextError(f"AI 입력 컨텍스트 부족 · 모델 {self.current} · 단계 {self.stage or '답변'} · 컨텍스트 {self.context} · 입력 {count}토큰 · 남은 출력 예산 {budget}토큰. 선택 범위를 줄이거나 메모리가 충분할 때 8192로 변경하세요.")
        output_limit = min(limit or budget, budget)
        response = self.request(
            "/v1/chat/completions",
            dict(
                **opts,
                model=self.current,
                temperature=0.15,
                max_tokens=output_limit,
            ),
            360,
        )
        timing = response.get("timings") or {}
        self.speed = timing.get("predicted_per_second")
        if (
            self.speed is None
            and timing.get("predicted_ms")
            and timing.get("predicted_n")
        ):
            self.speed = timing["predicted_n"] * 1000 / timing["predicted_ms"]
        item = response["choices"][0]
        if item["finish_reason"] == "length":
            generated = (response.get("usage") or {}).get("completion_tokens", timing.get("predicted_n"))
            raise ResponseLimitError(self.current, self.stage, self.context, count, output_limit, generated,
                                     partial=item["message"].get("content") or "")
        if item["finish_reason"] != "stop" or not item["message"]["content"]:
            raise ValueError(f"AI 응답 종료 이상 · 모델 {self.current} · 단계 {self.stage or '답변'} · 종료 사유 {item['finish_reason']} 또는 빈 응답. 원본을 유지합니다.")
        return item["message"]["content"]
