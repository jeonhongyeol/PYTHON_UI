"""Verify the selected interpreter and optionally exercise the offline editor."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def check(version, maxsize):
    if maxsize <= 2**32:
        raise SystemExit("32비트 Python입니다. 64비트 Python이 필요합니다.")
    minimum = {(3, 13): 5, (3, 14): 3}.get(tuple(version[:2]))
    if minimum is None or version[2] < minimum:
        actual = ".".join(map(str, version[:3]))
        raise SystemExit(
            f"버전 불일치 · 현재 Python {actual} · 필요 버전 3.13.5 이상 3.13.x 또는 3.14.3 이상 3.14.x 64비트. "
            "기존 환경을 유지하려면 Enter로 다른 호환 환경을 자동 검색하세요."
        )


def check_packages():
    import os
    import re
    from importlib.metadata import PackageNotFoundError, version

    packages = [
        ("beautifulsoup4", (4, 12), (5, 0)),
        ("ruff", (0, 14), None),
    ]
    if os.environ.get("PYNOTE_FETCHER_ONLINE") == "1":
        packages.extend([("playwright", (1, 51), (2, 0)), ("requests", (2, 32), (3, 0))])
    for name, minimum, maximum in packages:
        try:
            installed = version(name)
        except PackageNotFoundError:
            raise SystemExit(f"패키지 설치 정보 없음 · {name} · Python {sys.version.split()[0]}") from None
        match = re.match(r"^(\d+)\.(\d+)", installed)
        pair = tuple(map(int, match.groups())) if match else ()
        if pair < minimum or (maximum and pair >= maximum):
            raise SystemExit(f"패키지 버전 호환 확인 필요 · {name} {installed}")


def smoke():
    check_packages()
    import psutil
    from engine.code_validator import _ruff
    from engine.html_modules import parse
    from server import Workspace

    if not psutil.virtual_memory().total or parse("<p>한글</p>").p.text != "한글":
        raise SystemExit("Dependency check failed.")
    source = 'title = t"PyNote"\n' if sys.version_info >= (3, 14) else 'title = f"PyNote {1}"\n'
    compile(source, "check.py", "exec")
    if _ruff(source)["status"] != "통과":
        raise SystemExit("Ruff check failed. Run install_windows.bat.")
    with TemporaryDirectory() as temp:
        base = Path(temp)
        root = base / "source"
        root.mkdir()
        file = root / "example.py"
        file.write_bytes(b"value = 1\r\n")
        app = Workspace(root, base / "state", base / "out", model_dir=base / "models")
        app.save("example.py", "value = 2\n", app.view("example.py")["revision"])
        if file.read_bytes() != b"value = 2\r\n":
            raise SystemExit("Editor check failed.")
        app.journal.save({"question": "수집검사"}, {"text": "정상"})
        if not app.journal.search("수집검사"):
            raise SystemExit("History check failed.")
        print("History search:", "FTS5" if app.journal.fts else "SQL")
    print("PyNote offline checks passed.")


if __name__ == "__main__":
    print(f"PyNote Python {sys.version.split()[0]} ({sys.executable})")
    check(sys.version_info, sys.maxsize)
    try:
        import sqlite3
    except (ImportError, OSError) as exc:
        raise SystemExit(
            f"SQLite 로드 실패 · {exc} · Anaconda Prompt에서 환경을 활성화한 뒤 다시 실행하세요."
        ) from exc

    print(f"SQLite {sqlite3.sqlite_version}")
    if "--smoke" in sys.argv:
        try:
            smoke()
        except ModuleNotFoundError as exc:
            raise SystemExit(f"필수 모듈을 찾을 수 없습니다 · {exc.name}") from None
