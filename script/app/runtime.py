"""Offline self-check for a real PC install. No network calls."""
import os
import sys
from pathlib import Path

VERSION = "1.0.0"
APP_BUDGET_MB = 200

REQUIRED_WEB = ("index.html", "app.js", "style.css", "config.js")


def _size_mb(path):
    total = 0
    path = Path(path)
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    for current, dirs, files in os.walk(path):
        # das_common stores browser session data outside the program payload.
        if path.name == "script" and Path(current) == path:
            dirs[:] = [d for d in dirs if d.casefold() != "profile"]
        for name in files:
            if ".pynote-tmp" not in name:
                try:
                    total += (Path(current) / name).stat().st_size
                except OSError:
                    continue
    return total


def program_bytes(home):
    home = Path(home)
    parts = [home / "script", home / "web"]
    return sum(_size_mb(part) for part in parts if part.is_dir())


def check_python():
    ok = sys.version_info >= (3, 10)
    environment = "Conda" if (Path(sys.prefix) / "conda-meta").is_dir() else "Python"
    bits = 64 if sys.maxsize > 2**32 else 32
    return {"name": "python", "ok": ok, "detail": f"{environment} {sys.version.split()[0]} · {bits}비트"}


def check_web(web_dir):
    web_dir = Path(web_dir)
    missing = [name for name in REQUIRED_WEB if not (web_dir / name).is_file()]
    return {"name": "web", "ok": not missing, "detail": "페이지 구성 완료" if not missing else "없음: " + ", ".join(missing)}


def check_root(root):
    root = Path(root)
    if not root.is_dir():
        return {"name": "project", "ok": False, "detail": "학습 폴더를 찾지 못했습니다."}
    try:
        probe = root / ".pynote-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        detail = str(root)
        ok = True
    except OSError as exc:
        ok = False
        detail = f"쓰기 불가 · {exc.__class__.__name__}"
    return {"name": "project", "ok": ok, "detail": detail}


def check_state(state_dir):
    state_dir = Path(state_dir)
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        probe = state_dir / ".pynote-state-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return {"name": "state", "ok": True, "detail": str(state_dir)}
    except OSError as exc:
        return {"name": "state", "ok": False, "detail": f"색인 저장 불가 · {exc.__class__.__name__}"}


def check_size(home):
    mebibytes = round(program_bytes(home) / (1024 * 1024), 2)
    ok = mebibytes <= APP_BUDGET_MB
    return {"name": "size", "ok": ok,
            "detail": f"프로그램 {mebibytes}MB · 목표 {APP_BUDGET_MB}MB 이하(GGUF 모델 제외)"}


def snapshot(home, root, web_dir, state_dir):
    checks = [check_python(), check_web(web_dir), check_root(root), check_state(state_dir), check_size(home)]
    return {"version": VERSION, "offline": True, "ok": all(item["ok"] for item in checks),
            "program_mb": round(program_bytes(home) / (1024 * 1024), 2), "budget_mb": APP_BUDGET_MB,
            "checks": checks}


def repair_hint(snapshot_data):
    failed = [item for item in snapshot_data["checks"] if not item["ok"]]
    if not failed:
        return "점검 통과 · 인터넷 없이 로컬에서만 동작합니다."
    lines = ["점검에서 다음을 확인하세요."]
    for item in failed:
        lines.append(f"- {item['name']}: {item['detail']}")
    return "\n".join(lines)