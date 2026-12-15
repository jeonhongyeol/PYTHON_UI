"""Load the module catalog and allow only implemented calls."""

import csv
from pathlib import Path

from engine.html_modules import HTML
from engine.p1 import P1
from engine.records import DF, JSON, PAG, TXT
from engine.requests_tools import ERR, REQ
from engine.storage import DB, FS, XLS

IMPLEMENTED = {**P1, **HTML}
for prefix, group in {
    "JSN": JSON,
    "DF": DF,
    "PAG": PAG,
    "TXT": TXT,
    "XLS": XLS,
    "DB": DB,
    "FS": FS,
    "REQ": REQ,
    "ERR": ERR,
}.items():
    for number, function in group.items():
        key = f"{prefix}-{number:02}"
        if key in IMPLEMENTED:
            raise ValueError(f"Duplicate module {key}")
        IMPLEMENTED[key] = function

CATALOG = Path(__file__).resolve().parents[2] / "CursorKit" / "modules.csv"


def catalog():
    rows = []
    with CATALOG.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if not row.get("id"):
                continue
            rows.append(row)
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)) or len(rows) != 200:
        raise ValueError("모듈 목록은 서로 다른 200개여야 합니다.")
    return rows


def priority(level="P1"):
    return [row["id"] for row in catalog() if row["priority"] == level]


def run(module_id, data, args=None):
    if module_id not in IMPLEMENTED:
        raise KeyError(f"준비 중: {module_id}")
    args = {} if args is None else args
    if not isinstance(args, dict):
        raise ValueError("모듈 인자는 객체여야 합니다.")  # noqa: TRY004 - public validation API
    return (
        IMPLEMENTED[module_id](data, **args) if args else IMPLEMENTED[module_id](data)
    )
