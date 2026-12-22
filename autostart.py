"""Windows startup and bounded recovery. Only app-owned packages and assets are repaired."""

import hashlib
import json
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
DEPS = CACHE / ("deps313" if sys.version_info[:2] == (3, 13) else "deps")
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
    # Run pip in a child only. Do not bootstrap pip into the selected Conda env.
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONNOUSERSITE"] = "1"  # Match smoke() and launch() during dependency resolution.
    if subprocess.run(
        [*PY, "-c", "import pip"], env=env, capture_output=True, check=False, timeout=15
    ).returncode:
        import ensurepip

        bundle = Path(ensurepip.__file__).parent / "_bundled"
        wheel = next(bundle.glob("pip-*.whl"), None)
        if wheel is None:
            raise RuntimeError("선택한 Python에서 pip를 찾을 수 없습니다.")
        env["PYTHONPATH"] = str(wheel)
    cmd = [
        *PY,
        "-m",
        "pip",
        "--isolated",
        "--disable-pip-version-check",
        "--no-input",
        *args,
    ]
    return subprocess.run(cmd, env=env, timeout=360, check=False).returncode == 0


def required_packages(local):
    # Resolve against the selected interpreter without the private overlay.
    with TemporaryDirectory(dir=CACHE) as temp:
        report = Path(temp) / "plan.json"
        source = (
            ["--no-index", "--find-links", str(WHEELS)]
            if local
            else ["--retries", "2", "--timeout", "20"]
        )
        if not pip(
            "install",
            "--dry-run",
            "--report",
            str(report),
            "--only-binary=:all:",
            *source,
            "-r",
            "requirements-dev.txt",
        ):
            return None
        return [
            item["metadata"]["name"] + "==" + item["metadata"]["version"]
            for item in json.loads(report.read_text(encoding="utf8"))["install"]
        ]


def dependencies(offline=False):
    if smoke(DEPS):
        return
    log("시작 검사 미통과 · 프로그램 전용 패키지 자동 복구를 시작합니다.")
    WHEELS.mkdir(exist_ok=True)
    for local in (True, False):
        if not local and offline:
            break
        if local and not any(WHEELS.glob("*.whl")):
            continue
        missing = required_packages(local)
        if missing is None:
            continue
        log("추가 또는 호환 버전 필요 · " + (", ".join(missing) or "없음"))
        # A broken package can still have valid metadata. Retry in isolation.
        for specs in (missing, None):
            req = ["--only-binary=:all:"]
            if specs is None:
                log("호환성 검사 실패 · 앱 전용 환경에서 재검증합니다.")
                req += ["-r", "requirements-dev.txt"]
            else:
                req += ["--no-deps", *specs]
            if (
                specs != []
                and not local
                and not pip(
                    "download",
                    "--retries",
                    "2",
                    "--timeout",
                    "20",
                    "-d",
                    str(WHEELS),
                    *req,
                )
            ):
                break
            with TemporaryDirectory(dir=CACHE) as tmp:
                candidate = Path(tmp) / "deps"
                candidate.mkdir()
                if specs != [] and not pip(
                    "install",
                    "--ignore-installed",
                    "--target",
                    str(candidate),
                    "--no-index",
                    "--find-links",
                    str(WHEELS),
                    *req,
                ):
                    break
                if not smoke(candidate):
                    continue
                publish(candidate)
                return
    raise RuntimeError("편집기 패키지 복구 실패. 디스크 공간과 네트워크를 확인하세요.")


def publish(candidate):
    previous = install_model.backup(DEPS) if DEPS.exists() else None
    try:
        candidate.rename(DEPS)
    except OSError:
        if previous:
            previous.rename(DEPS)
        raise
    log(f"패키지 복구와 자체 검사 완료 · {DEPS}")


def assets(mode):
    config = CACHE / "mode"
    if mode in ("single", "ollama", "full"):
        config.write_text(mode, encoding="ascii")
    profile = config.read_text(encoding="ascii").strip() if config.exists() else "full"
    if mode == "qwen35" or profile == "qwen35":
        errors = install_model.prepare(qwen35=True, force=mode == "repair", offline=mode == "offline")
        if not errors:
            config.write_text("qwen35", encoding="ascii")
            os.environ.pop("PYNOTE_LOCAL_URL", None)
        return errors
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


def project_path(configure=False):
    saved = CACHE / "project.txt"
    default = (
        Path("D:/das")
        if os.name == "nt" and Path("D:/das").is_dir()
        else ROOT / "source"
    )
    if saved.exists():
        previous = Path(saved.read_text(encoding="utf8").strip())
        if previous.is_absolute() and previous.is_dir():
            if not configure:
                return previous
            default = previous
        elif not configure:
            raise RuntimeError(
                "저장된 소스 폴더를 찾지 못했습니다. install_windows.bat로 다시 지정하세요."
            )
    while True:
        answer = (
            input(f"업무 코드 폴더 또는 .py 파일 (예: D:/das, python.exe 제외) [Enter = {default}] : ")
            .strip()
            .strip('"')
            if configure
            else ""
        )
        root = Path(os.path.expandvars(answer)).expanduser() if answer else default
        if root.name.lower() == "python.exe":
            print("Python 실행 환경은 이미 선택됐습니다. 작업할 .py 파일이 있는 폴더를 입력하세요.")
            continue
        if root.is_file() and root.suffix.lower() == ".py":
            root = root.parent
        if not answer:
            root.mkdir(exist_ok=True)
        if root.is_dir():
            root = root.resolve()
            if configure:
                saved.write_text(str(root), encoding="utf8")
            return root
        print("기존 폴더 또는 .py 파일을 선택하세요.")


def launch():
    root = project_path()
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
    if mode == "fetcher":
        previous = os.environ.get("PYNOTE_FETCHER_ONLINE")
        os.environ["PYNOTE_FETCHER_ONLINE"] = "1"
        try:
            os.chdir(ROOT)
            CACHE.mkdir(exist_ok=True)
            with exclusive():
                log("입수 코드 작성 · 공개 URL 조회 사용 · AI 모델 설치 생략")
                dependencies(False)
                launch()
            return 0
        finally:
            if previous is None:
                os.environ.pop("PYNOTE_FETCHER_ONLINE", None)
            else:
                os.environ["PYNOTE_FETCHER_ONLINE"] = previous

    # Normal use is offline; only explicitly requested installation/repair may fetch assets.
    if not mode and os.environ.get("PYNOTE_CONFIGURE") != "1":
        mode = "offline"
    os.chdir(ROOT)
    CACHE.mkdir(exist_ok=True)
    if mode == "check":
        return 0 if smoke(DEPS) else 1
    if mode not in ("", "single", "full", "ollama", "repair", "offline", "qwen35"):
        raise ValueError("지원 모드: fetcher, full, single, ollama, offline, repair, qwen35")
    with exclusive():
        log("PyNote 시작 검사 · " + (mode or "자동"))
        if os.name == "nt" and mode != "offline":
            project_path(
                os.environ.get("PYNOTE_CONFIGURE") == "1"
                or not (CACHE / "project.txt").exists()
            )
            (CACHE / "python.txt").write_text(sys.executable, encoding="utf8")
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
