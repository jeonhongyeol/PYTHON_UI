"""crawled JSON → parsed CSV. meta 파일은 매핑 규칙 확인 전까지 수정하지 않습니다."""
import csv
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
ENCODING = "utf-8-sig"


def unsafe_name(name):
    stem = name.casefold().split(".", 1)[0]
    return stem in {"con", "prn", "aux", "nul"} or (
        len(stem) == 4 and stem[:3] in {"com", "lpt"} and stem[3:].isdigit())


def cell(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def parse(target):
    name = target["name"]
    if not name.isidentifier() or unsafe_name(name):
        raise ValueError("잘못된 파일명")
    raw = (ROOT / "crawled" / (name + ".json")).read_bytes()
    if len(raw) > 5_000_000:
        raise ValueError("입수 파일이 5 MB를 초과합니다.")
    rows = json.loads(raw.decode("utf-8-sig"))
    if target.get("rows"):
        for key in target["rows"].split("."):
            rows = rows[key]
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError("비어 있거나 객체 배열이 아닙니다. rows 경로를 확인하세요.")
    columns = target.get("columns") or list(dict.fromkeys(k for row in rows for k in row))
    if not columns or any(not any(k in row for row in rows) for k in columns):
        raise ValueError("columns 확인 필요")
    folder = ROOT / "parsed"
    folder.mkdir(exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile("w", newline="", encoding=ENCODING, dir=folder, delete=False) as stream:
            temp = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(map(cell, columns))
            for row in rows:
                writer.writerow(cell(row.get(k)) for k in columns)
        os.replace(temp, folder / (name + ".csv"))
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    print(f"{name} 파싱 완료: {len(rows)}행")


def main():
    config = json.loads((ROOT / "url/config.json").read_text(encoding="utf-8-sig"))
    failures = 0
    for index, target in enumerate(config["targets"], 1):
        try:
            parse(target)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error) as exc:
            failures += 1
            logging.error("%d번째 대상 파싱 실패: %s", index, exc)
    return int(bool(failures))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"config.json 확인 필요: {type(exc).__name__}") from None
