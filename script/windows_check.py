"""Verify the selected interpreter and optionally exercise the offline editor."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def check(version, maxsize):
    if tuple(version[:2]) != (3, 14) or version[2] < 3 or maxsize <= 2**32:
        raise SystemExit(
            "Expected Python 3.14.3 x64 or a later 3.14 patch. "
            "Activate the correct environment in Anaconda Prompt."
        )


def check_packages():
    import re
    from importlib.metadata import version

    for name, minimum, maximum in (
        ("beautifulsoup4", (4, 12), (5, 0)),
        ("ruff", (0, 14), None),
    ):
        installed = version(name)
        match = re.match(r"^(\d+)\.(\d+)", installed)
        pair = tuple(map(int, match.groups())) if match else ()
        if pair < minimum or (maximum and pair >= maximum):
            raise SystemExit(f"{name} {installed} incompatible")


def smoke():
    check_packages()
    import psutil
    from engine.code_validator import _ruff
    from engine.html_modules import parse
    from server import Workspace

    if not psutil.virtual_memory().total or parse("<p>한글</p>").p.text != "한글":
        raise SystemExit("Dependency check failed.")
    source = 'title = t"PyNote"\n'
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
    import sqlite3

    print(f"SQLite {sqlite3.sqlite_version}")
    if "--smoke" in sys.argv:
        smoke()
