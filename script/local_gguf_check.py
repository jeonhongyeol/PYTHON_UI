"""Local GGUF measurement. Cursor and GitHub Actions never start a model."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen


def blocked():
    return os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI") == "true"


def report():
    return {
        "gguf_started": False,
        "scope": "user_pc",
        "measures": [
            "quality",
            "prompt_tokens",
            "completion_tokens",
            "elapsed_seconds",
            "tokens_per_sec",
            "max_rss_bytes",
        ],
        "command": "python script/local_gguf_check.py --run --model MODEL.gguf",
    }


def find_binary():
    bundled = next(Path(__file__).resolve().parents[1].glob("runtime/**/llama-server*"), None)
    if bundled and bundled.is_file():
        return bundled
    found = shutil.which("llama-server")
    return Path(found) if found else None


def read_completion(base, key, prompt, timeout=120):
    if not str(base).startswith("http://127.0.0.1:"):
        raise ValueError("로컬 주소만 사용합니다.")
    payload = {
        "model": "local",
        "temperature": 0,
        "max_tokens": 32,
        "messages": [
            {"role": "system", "content": "한 문장으로만 답합니다."},
            {"role": "user", "content": prompt},
        ],
    }
    req = Request(
        base.rstrip("/") + "/v1/chat/completions",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    started = time.monotonic()
    with urlopen(req, timeout=timeout) as response:
        body = json.loads(response.read(1_000_000))
    usage = body.get("usage") or {}
    choice = (body.get("choices") or [{}])[0]
    text = ((choice.get("message") or {}).get("content") or "")
    elapsed = round(time.monotonic() - started, 3)
    completion = usage.get("completion_tokens")
    speed = None
    if isinstance(completion, int) and elapsed > 0:
        speed = round(completion / elapsed, 3)
    return {
        "text": text,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": completion,
        "elapsed_seconds": elapsed,
        "tokens_per_sec": speed,
        "max_rss_bytes": _rss(),
    }


def _rss():
    try:
        import psutil
        return int(psutil.Process().memory_info().rss)
    except Exception:
        return None


def run_local(model, binary, prompt):
    if blocked():
        raise RuntimeError("이 환경에서는 GGUF를 실행하지 않습니다.")
    path = Path(model)
    if not path.is_file():
        raise FileNotFoundError("GGUF 파일이 없습니다.")
    if binary is None or not Path(binary).is_file():
        raise FileNotFoundError("llama-server가 없습니다.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = os.urandom(16).hex()
    base = f"http://127.0.0.1:{port}"
    child = subprocess.Popen(
        [
            str(binary), "-m", str(path), "--host", "127.0.0.1", "--port", str(port),
            "--api-key", key, "-c", "512", "-t", "1", "-ngl", "0", "-np", "1",
            "--no-webui", "--offline",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "LLAMA_OFFLINE": "1", "HF_HUB_OFFLINE": "1", "NO_PROXY": "127.0.0.1,::1"},
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("llama-server가 곧장 종료되었습니다.")
            try:
                with urlopen(base + "/health", timeout=1) as response:
                    if json.loads(response.read(10000)).get("status") == "ok":
                        break
            except OSError:
                time.sleep(0.3)
        else:
            raise RuntimeError("llama-server 연결에 실패했습니다.")
        measured = read_completion(base, key, prompt, timeout=120)
        measured["gguf_started"] = True
        measured["model"] = path.name
        return measured
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()


def main(argv=None):
    parser = argparse.ArgumentParser(description="사용자 PC의 GGUF 측정")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--model", default="")
    parser.add_argument("--prompt", default="한 줄로 준비 완료라고만 답하세요.")
    args = parser.parse_args(argv)
    if not args.run:
        print(json.dumps(report(), ensure_ascii=False))
        print("GGUF를 시작하지 않았습니다.")
        return 0
    if blocked():
        print("이 환경에서는 GGUF를 실행하지 않습니다. 사용자 PC에서 실행하세요.")
        return 2
    model = Path(args.model)
    if not args.model or not model.is_file():
        print("GGUF 파일이 없습니다. 모델을 시작하지 않았습니다.")
        return 2
    binary = find_binary()
    if binary is None:
        print("llama-server가 없습니다. 모델을 시작하지 않았습니다.")
        return 2
    try:
        print(json.dumps(run_local(model, binary, args.prompt), ensure_ascii=False))
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"로컬 GGUF 측정을 마치지 못했습니다. {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
