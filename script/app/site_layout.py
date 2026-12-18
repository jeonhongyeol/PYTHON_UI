"""Local web and model folders."""
import platform
import shutil
from dataclasses import dataclass
from pathlib import Path

LIGHT_MODEL = "lfm3-1.7b"
WEB_FILES = ("index.html", "app.js", "style.css", "icon.svg")


@dataclass(frozen=True)
class Layout:
    program: Path
    web: Path
    model: Path
    system: str
    deployed: bool


def place(program_dir):
    home = Path(program_dir).resolve()
    if home.name == "script":
        home = home.parent
    return Layout(home / "script", home / "web", home / "Model", platform.system().lower(), True)


def prepare(program_dir, source_web, extras=(), port=8731):
    layout = place(program_dir)
    layout.model.mkdir(parents=True, exist_ok=True)
    layout.web.mkdir(parents=True, exist_ok=True)
    source = Path(source_web)
    for name in WEB_FILES:
        src = source / name
        dest = layout.web / name
        if src.is_file() and src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
    for extra in extras:
        src = Path(extra)
        dest = layout.web / src.name
        if src.is_file() and src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
    _write_config(layout.web / "config.js", port)
    return layout


def _write_config(path, port):
    port = int(port)
    if not 1024 <= port <= 65535:
        raise ValueError("포트는 1024~65535입니다.")
    path.write_text(
        f'window.PYNOTE_PORT = {port};\n'
        'window.PYNOTE_API = "";\n'
        f'window.PYNOTE_LOOPBACK = "http://127.0.0.1:{port}";\n',
        encoding="utf-8")
