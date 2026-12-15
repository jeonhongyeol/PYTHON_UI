"""Local operations used from trusted Python. No HTTP dispatcher for paths or SQL."""

import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from engine.records import chunks, pandas


def atomic(path, content):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        name.write_bytes(content)
        name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def allowed(path):
    p = Path(path).absolute()
    return not any(
        part.is_symlink()
        or part.name in {".venv", "venv", ".git", "__pycache__"}
        or (part / "pyvenv.cfg").is_file()
        for part in [p, *p.parents]
    )


def files(folder, extension):
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if allowed(Path(root, d))]
        for name in names:
            path = Path(root, name)
            if path.suffix.lower() == extension.lower() and allowed(path):
                yield path


def version(path):
    p = Path(path)
    candidate = p
    n = 1
    while candidate.exists():
        candidate = p.with_name(f"{p.stem}_{n}{p.suffix}")
        n += 1
    return candidate


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(obj, path):
    with open(path, "x", encoding="utf8") as out:
        json.dump(obj, out, ensure_ascii=False, allow_nan=False)


def lines(rows, path):
    with open(path, "x", encoding="utf8") as out:
        out.writelines(
            json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows
        )


def combine(paths, path):
    header = None
    with open(path, "x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        for src in paths:
            with open(src, encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream)
                first = next(reader)
                if header is None:
                    header = first
                    writer.writerow(header)
                if header != first:
                    raise ValueError("CSV 열 불일치")
                writer.writerows(reader)


def compress(src, path):
    with open(src, "rb") as f, gzip.open(path, "xb") as out:
        shutil.copyfileobj(f, out)


def manifest(paths):
    for path in paths:
        with open(path, encoding="utf-8-sig", newline="") as f:
            yield {"path": str(path), "rows": max(0, sum(1 for _ in csv.reader(f)) - 1)}


def partition(root, date):
    folder = Path(root) / date.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


FS = {
    1: files,
    2: allowed,
    3: lambda path: pandas().read_csv(path),
    4: lambda path, size: pandas().read_csv(path, chunksize=size),
    6: lambda sample: csv.Sniffer().sniff(sample, delimiters=",;|\t").delimiter,
    7: write_json,
    8: lines,
    9: atomic,
    10: version,
    11: digest,
    12: manifest,
    13: compress,
    14: partition,
    15: combine,
}


@contextmanager
def connect(path):
    with closing(sqlite3.connect(path)) as db, db:
        yield db


def transaction(db, operations):
    with db:
        for sql, params in operations:
            db.execute(sql, params)


def migrate(db, steps):
    current = db.execute("PRAGMA user_version").fetchone()[0]
    if current > len(steps):
        raise ValueError("DB 버전이 더 높습니다.")
    with db:
        db.execute("BEGIN")
        for sql in steps[current:]:
            db.execute(sql)
        db.execute(f"PRAGMA user_version={len(steps)}")


def backup(db, path):
    if db.in_transaction:
        raise ValueError("먼저 트랜잭션 종료")
    with open(path, "xb"):
        pass
    with connect(path) as other:
        db.backup(other)


DB = {
    1: connect,
    2: lambda db: db.execute(
        "CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,value TEXT)"
    ),
    3: lambda db, key: db.execute(
        "SELECT value FROM records WHERE id=?", (key,)
    ).fetchone(),
    4: lambda db, rows: db.executemany("INSERT INTO records VALUES (?,?)", rows),
    5: lambda db, rows: db.executemany(
        "INSERT INTO records VALUES (?,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value",
        rows,
    ),
    6: transaction,
    7: lambda db: db.execute("CREATE INDEX IF NOT EXISTS idx_value ON records(value)"),
    8: migrate,
    9: backup,
    10: lambda db, size: chunks(db.execute("SELECT * FROM records ORDER BY id"), size),
}


def sheet_name(name, used=()):
    base = re.sub(r"[\\/*?:\[\]]", "_", str(name)).strip("' ")[:31] or "Sheet"
    names = {s.casefold() for s in used}
    result = base
    i = 1
    while result.casefold() in names:
        suffix = "_" + str(i)
        result = base[: 31 - len(suffix)] + suffix
        i += 1
    return result


def safe(value):
    return (
        "'" + value
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
        else value
    )


def sheets(path):
    with pandas().ExcelFile(path, engine="openpyxl") as book:
        return book.sheet_names


def stream(path):
    from openpyxl import load_workbook

    with closing(load_workbook(path, read_only=True, data_only=True)) as book:
        yield from book.active.values


def multiple(frames, path):
    if not frames:
        raise ValueError("빈 통합문서")
    import openpyxl

    book = openpyxl.Workbook(write_only=True)
    for name, df in frames.items():
        ws = book.create_sheet(sheet_name(name, book.sheetnames))
        ws.append([safe(str(c)) for c in df.columns])
        for row in df.itertuples(index=False, name=None):
            ws.append([safe(x) if not pandas().isna(x) else None for x in row])
    with open(path, "xb") as out:
        book.save(out)


def split(df, folder, size):
    if not 1 <= size <= 1048575:
        raise ValueError("행 수 범위 확인")
    for i in range(0, len(df), size):
        multiple(
            {"data": df.iloc[i : i + size]}, Path(folder) / f"part_{i // size + 1}.xlsx"
        )


def width(ws, maximum=60):
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(
            maximum, max(len(str(c.value or "")) for c in col) + 2
        )


def style(ws, column, fmt):
    for cell in ws[column][1:]:
        cell.number_format = fmt


def append(path, rows, target):
    import openpyxl

    with closing(openpyxl.load_workbook(path)) as book:
        for row in rows:
            book.active.append([safe(x) for x in row])
        with open(target, "xb") as out:
            book.save(out)


def write_only(rows, path):
    import openpyxl

    with open(path, "xb") as out:
        book = openpyxl.Workbook(write_only=True)
        ws = book.create_sheet("data")
        for row in rows:
            ws.append([safe(x) for x in row])
        book.save(out)


def verify(path):
    import openpyxl

    with closing(openpyxl.load_workbook(path, read_only=True)) as book:
        return {ws.title: sum(1 for _ in ws.values) for ws in book}


XLS = {
    1: lambda path, sheet=0: pandas().read_excel(path, sheet_name=sheet),
    2: sheets,
    3: lambda path: pandas().concat(
        [
            frame.assign(_sheet=name)
            for name, frame in pandas().read_excel(path, sheet_name=None).items()
        ],
        ignore_index=True,
    ),
    4: lambda path, columns: pandas().read_excel(path, usecols=columns),
    5: lambda path, key: pandas().read_excel(
        path, dtype={key: str}, keep_default_na=False
    ),
    6: lambda path, row: pandas().read_excel(path, header=row),
    7: stream,
    9: multiple,
    10: split,
    11: lambda df, key, path: multiple(dict(list(df.groupby(key, dropna=False))), path),
    12: sheet_name,
    13: lambda ws: setattr(ws, "freeze_panes", "A2"),
    14: lambda ws: setattr(ws.auto_filter, "ref", ws.dimensions),
    15: width,
    16: style,
    17: safe,
    18: append,
    19: write_only,
    20: verify,
}
