"""Owned llama-server only. No browser-supplied command or remote host."""

import atexit
import json
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from engine.memory_manager import fits, snapshot
from engine.runtime.profiles import default_threads

GIB = 1024**3


class Qwen:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.context = 4096
        self.threads = default_threads()
        self.lock = threading.Lock()
        self.gate = threading.Lock()
        self.child = None
        self.idle = 120
        self.peak = 0
        self.client = build_opener(ProxyHandler({}))
        self.cancel = threading.Event()
        self.url = ""
        self.active = False

    def close(self):
        with self.lock:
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
        while child.poll() is None:
            time.sleep(1)
            with self.lock:
                if child is not self.child:
                    return
                mem = snapshot()
                self.peak = max(self.peak, mem["rss"] or 0)
                if (
                    self.peak >= 8 * GIB
                    or mem["reserve_ok"] is False
                    or (not self.active and time.monotonic() - self.used >= self.idle)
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
        with self.lock:
            if self.cancel.is_set():
                raise ValueError("모델 작업이 취소됐습니다.")
            if self.child and self.child.poll() is None:
                return
            root = Path(__file__).resolve().parents[2]
            binary = next(
                (root / "runtime").glob("**/llama-server.exe"), None
            ) or shutil.which("llama-server")
            model = self.folder / "Qwen3.5-4B-Q4_K_M.gguf"
            if not binary or not model.is_file():
                raise ValueError(
                    "로컬 Qwen 미설치. install_windows.bat 또는 Model 폴더를 확인하세요."
                )
            mem = snapshot()
            if (
                not fits(mem["available"], model.stat().st_size)
                or (mem["rss"] or 0) + model.stat().st_size > 7 * GIB
            ):
                raise ValueError("메모리 여유가 부족합니다. 규칙 편집을 사용하세요.")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            self.key = secrets.token_hex(24)
            self.url = f"http://127.0.0.1:{port}"
            self.used = time.monotonic()
            self.peak = 0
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
                "-ngl",
                "0",
                "-np",
                "1",
                "--jinja",
                "--reasoning",
                "off",
                "--no-webui",
                "--alias",
                "qwen35-4b",
            ]
            self.child = subprocess.Popen(
                args,
                creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
            )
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
        raise ValueError("Qwen 로딩 실패. 메모리와 llama.cpp 버전을 확인하세요.")

    def run(self, system, prompt):
        if not self.gate.acquire(False):
            raise ValueError("다른 AI 작업이 진행 중입니다.")
        self.active = True
        self.cancel.clear()
        try:
            self.start()
            if (snapshot()["rss"] or 0) >= 7.5 * GIB:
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
                raise ValueError(
                    "선택 범위가 큽니다. 함수를 나누거나 8192로 변경하세요."
                )
            response = self.request(
                "/v1/chat/completions",
                dict(**opts, model="qwen35-4b", temperature=0.15, max_tokens=budget),
                360,
            )
            item = response["choices"][0]
            if item["finish_reason"] != "stop" or not item["message"]["content"]:
                raise ValueError("AI 응답이 잘리거나 비어 있습니다. 원본을 유지합니다.")
            return item["message"]["content"]
        except (KeyError, OSError, IndexError) as err:
            self.close()
            raise ValueError(
                "모델이 중지됐거나 llama-server 응답을 읽지 못했습니다."
            ) from err
        finally:
            self.used = time.monotonic()
            self.active = False
            self.gate.release()
