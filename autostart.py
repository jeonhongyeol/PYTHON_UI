"""Windows startup and bounded recovery. Only app-owned packages and assets are repaired."""

import hashlib
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import install_model

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".pynote"
DEPS = CACHE / "deps"
WHEELS = CACHE / "wheels"
PY = [sys.executable, "-X", "utf8"]


def log(message):
    print(message, flush=True)
    with (CACHE / "startup.log").open("a", encoding="utf8") as stream:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), message, file=stream)


def environment(folder):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(folder)
    env["PATH"] = os.pathsep.join(
        [str(folder / "Scripts"), str(folder / "bin"), env["PATH"]]
    )
    env["PYTHONNOUSERSITE"] = "1"
    return env


def smoke(folder):
    try:
        return (
            subprocess.run(
                [*PY, "script/windows_check.py", "--smoke"],
                env=environment(folder),
                timeout=60,
                check=False,
            ).returncode
            == 0
        )
    except subprocess.TimeoutExpired:
        return False


def pip(*args):
    cmd = [*PY, "-m", "pip", "--disable-pip-version-check", "--no-input", *args]
    return subprocess.run(cmd, timeout=360, check=False).returncode == 0


def dependencies(offline=False):
    if smoke(DEPS):
        return
    log("편집기 진단 실패. 프로그램 전용 패키지 복구를 시작합니다.")
    WHEELS.mkdir(exist_ok=True)
    if not pip("--version"):
        subprocess.run([*PY, "-m", "ensurepip"], check=True, timeout=120)
    req = ["--only-binary=:all:", "-r", "requirements-dev.txt"]
    for local in (True, False):
        if not local:
            if offline:
                break
            log("설치 패키지를 내려받습니다.")
            if not pip(
                "download", "--retries", "2", "--timeout", "20", "-d", str(WHEELS), *req
            ):
                break
        elif not any(WHEELS.glob("*.whl")):
            continue
        with TemporaryDirectory(dir=CACHE) as tmp:
            candidate = Path(tmp) / "deps"
            if not pip(
                "install",
                "--ignore-installed",
                "--target",
                str(candidate),
                "--no-index",
                "--find-links",
                str(WHEELS),
                *req,
            ) or not smoke(candidate):
                if local:
                    install_model.backup(WHEELS)
                    WHEELS.mkdir()
                continue
            previous = install_model.backup(DEPS) if DEPS.exists() else None
            try:
                candidate.rename(DEPS)
            except OSError:
                if previous:
                    previous.rename(DEPS)
                raise
            log("패키지 복구와 자체 검사 완료")
            return
    raise RuntimeError("편집기 패키지 복구 실패. 디스크 공간과 네트워크를 확인하세요.")


def assets(mode):
    config = CACHE / "mode"
    if mode in ("single", "ollama", "full"):
        config.write_text(mode, encoding="ascii")
    profile = config.read_text(encoding="ascii").strip() if config.exists() else "full"
    if profile == "ollama":
        os.environ["PYNOTE_LOCAL_URL"] = "http://127.0.0.1:11434/api/chat"
        if mode != "offline":
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-File",
                    str(ROOT / "install_allama.ps1"),
                ],
                check=True,
            )
        return []
    return install_model.prepare(
        single=profile == "single", force=mode == "repair", offline=mode == "offline"
    )


def launch():
    root = (
        Path("D:/das")
        if os.name == "nt" and Path("D:/das").is_dir()
        else ROOT / "source"
    )
    root.mkdir(exist_ok=True)
    out = Path("D:/pynote-craweld") if root == Path("D:/das") else ROOT / "craweld"
    command = [
        *PY,
        "script/server.py",
        "--root",
        str(root),
        "--output",
        str(out),
        "--browser",
        "--auto-port",
    ]
    for attempt in range(2):
        code = subprocess.call(command, env=environment(DEPS))
        if code in (0, 130, 3221225786, -1073741510):
            return
        log(f"서버 종료 코드 {code}")
        if not attempt:
            log("서버를 한 번 다시 시작합니다.")
            time.sleep(1)
    raise RuntimeError(
        "재시작 후에도 오류가 발생했습니다. 원본 파일과 DB는 초기화하지 않습니다."
    )


@contextmanager
def exclusive():
    with (CACHE / "startup.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError(
                    "이미 설치 또는 실행 중입니다. 기존 창을 확인하세요."
                ) from exc
        yield


def recover_catalog():
    source = ROOT / "CursorKit" / "modules.csv"
    cached = CACHE / "modules.csv"
    digest = "2d3ccc14018472738b7932f8744725cadb19775ba19ee5ad8ac5bdaeb004418b"

    def verified(path):
        if not path.is_file() or path.stat().st_size > 100_000:
            return False
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha256(raw).hexdigest() == digest

    if verified(source):
        if not verified(cached):
            cached.write_bytes(source.read_bytes())
    elif (not source.exists() or source.stat().st_size == 0) and verified(cached):
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(cached.read_bytes())
        log("모듈 목록을 로컬 캐시에서 복구했습니다.")


def main(mode):
    os.chdir(ROOT)
    CACHE.mkdir(exist_ok=True)
    if mode == "check":
        return 0 if smoke(DEPS) else 1
    if mode not in ("", "single", "full", "ollama", "repair", "offline"):
        raise ValueError("지원 모드: full, single, ollama, offline, repair")
    with exclusive():
        log("PyNote 시작 검사 · " + (mode or "자동"))
        dependencies(mode == "offline")
        try:
            recover_catalog()
        except OSError as exc:
            log(f"모듈 목록 복구 보류 · {exc}")
        try:
            problems = assets(mode)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            problems = [str(exc)]
        os.environ["PYNOTE_STARTUP_WARNING"] = (
            "모델 일부 준비 실패 · .pynote/startup.log 확인" if problems else ""
        )
        os.environ["PYNOTE_RUNTIME_FAILED"] = (
            "1" if any(p.startswith("llama.cpp:") for p in problems) else "0"
        )
        for reason in problems:
            log("모델 준비 문제 · " + reason)
        if problems:
            log(
                "가능한 기능으로 편집기를 시작합니다. 다음 시작 시 복구를 재시도합니다."
            )
        launch()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main((sys.argv[1] if len(sys.argv) > 1 else "").lower()))
    except KeyboardInterrupt:
        sys.exit(0)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        log(f"시작 실패 · {exc}")
        sys.exit(1)
